# Paket 3 (Kern 1.2.0): Steuerung des Bestellens aus lunchloop/dienst.py (Paket 2) in den Kern gezogen, damit homebase sie nicht doppelt baut.
"""Steuerung des Bestellens: laufende Aufträge, Vorschau, Bestellen, Durchgang mit ungelesenen Tagen, kombinierte Aktion und Abbrechen.

Die App erbt von `Bestellsteuerung` (LunchLoop: `Dienst`, homebase: `Zustand`) und ruft einmal `_steuerung_starten()` auf. Rechte,
HTTP und Oberfläche bleiben in der App; jede Methode hier antwortet mit (HTTP-Status, Inhalt). Was die App angeben muss:

- `speicher`: Speicher der App (schnittstellen.Speicher, dazu `anfrage_klaeren`, `anfrage_verworfen`),
- `jetzt()`, `einstellungen` (Fristen, Höchstalter des Stands), `geheim()` (Anmeldespeicher), `kanal`, `buchen_fn`,
- `bestell_kinder()`: Kennungen der Kinder, für die bestellt werden darf, in der Reihenfolge der App,
- `bestell_einordnen()`: Plan-Haken für die Vorschau (vorschau.bestell_vorschau) oder None für die Wochentage je Kind,
- `vor_klick_plan(kind, tag)`: Grund, warum der Plan den Tag unmittelbar vor dem Klick nicht mehr vorsieht, sonst None,
- `MENUEWAHL`: ob ein Menü je Tag gewählt werden darf (homebase: nein, immer das Standardmenü),
- optional `browser_belegen()` (ein Browserlauf gleichzeitig; Standard: Sperre im Prozess, sonst `Belegt`) und `BELEGT`, wenn sie dafür eine
  andere Ausnahme meldet,
- nach dem Start einmal `wartende_abschliessen()`, nur im Prozess, der Bestellungen annimmt.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import ExitStack, contextmanager, nullcontext, suppress
from datetime import date, datetime
from http import HTTPStatus

from . import ablauf, mensamax, regeln
from . import abruf as abruf_modul
from . import automatik as automatik_modul
from . import buchungen as buchen_modul
from . import vorschau as ansicht
from .ablauf import (ANBIETER_GEAENDERT, FRIST_NEIN_ANFANG, bestaetigte_menues, bestaetigte_preise, bestaetigung_eingabe,
                     bestell_aktion, ist_automatik_kennung, trotz_frist_eingabe)
from .app import angaben
from .warteschlange import ANGEHALTEN, MAX_WARTEND, NEUSTART, VOLL, VOLL_ANGEHALTEN, Eintrag, Warteschlange, WarteschlangeVoll
from .schnittstellen import GeheimFehler

AUTO_KENNUNG = "Kennungen, die mit „auto-“ beginnen, sind dem automatischen Bestellen vorbehalten."
STAND_GEAENDERT = ("Der Stand hat sich seit der Vorschau geändert. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und "
                   "erneut bestätigen.")
ERGEBNIS_LISTEN = ("gebucht", "nicht_gebucht", "unklar", "stand_unbekannt", "uebersprungen")
OHNE_MENUEWAHL = "Bestellt wird immer das Standardmenü. Ein anderes Menü je Tag lässt sich hier nicht wählen."


class WirdBeendet(Exception):
    """Die App wird beendet (LunchLoop: „LunchLoop beenden“): Nichts Neues wird mehr gesendet."""


def beendet_text() -> str:
    return f"{angaben().name} wird gerade beendet. Es wurde nichts gesendet."


class AuftragVerworfen(Exception):
    """Ein Auftrag kam erst an, nachdem seine Kennung als „nicht angekommen“ verworfen wurde: nichts senden."""


class Belegt(Exception):
    """Ein anderer Browserlauf (Abruf, Bestellung, Automatik) läuft gerade."""


def antwort(status: HTTPStatus, inhalt: dict) -> tuple[HTTPStatus, dict]:
    return status, inhalt


def fehler(status: HTTPStatus, text: str) -> tuple[HTTPStatus, dict]:
    return status, {"fehler": text}


def ergebnis_zahlen(ergebnis: dict) -> dict:
    """Aktion und Zahl der Essen je Ausgang, ohne Namen und Tage."""
    return {"aktion": ergebnis.get("aktion"), **{liste: len(ergebnis.get(liste) or []) for liste in ERGEBNIS_LISTEN}}


class Bestellsteuerung:
    MENUEWAHL = True
    BELEGT: tuple[type[Exception], ...] = (Belegt,)  # was browser_belegen meldet, wenn schon ein Browserlauf läuft

    def _steuerung_starten(self) -> None:
        """Sperren und Merker der Steuerung; die App ruft das einmal in ihrem __init__ auf."""
        self.schreib_sperre = threading.RLock()
        self.browser_sperre = threading.Lock()
        self._laufend_sperre = threading.Lock()
        self._vorgemerkt: dict[str, int] = {}  # Kennung -> Anzahl: zweiter Teil einer kombinierten Aktion, gilt bis zum Senden als laufend
        # Gesamtkennungen laufender kombinierter Aktionen (eine parallele Kopie hört „läuft“) mit ihren geprüften Teilen (Kennung, Aktion, Tage)
        self._beides: dict[str, list[tuple[str, str, list[tuple[str, str]]]]] = {}
        self._laufend: dict[str, list[list[tuple[str, str]]]] = {}
        self._laufend_aktion: dict[str, str] = {}  # Kennung eines laufenden Auftrags -> „bestellen“ oder „abbestellen“
        self._abschluesse: dict[str, dict] = {}  # Kennung -> Abschluss ohne Eintrag unter „Meldungen“, bis die Oberfläche ihn gezeigt hat
        self._fertige: dict[str, dict] = {}  # Kennung -> fertiger Auftrag, dessen Ergebnis noch keine Seite gezeigt hat (bestellungen)
        self._stopp: set[str] = set()  # Kennungen laufender Aufträge, die auf Wunsch abgebrochen werden: kein weiterer Klick
        self._reihe = Warteschlange()  # Bestellungen von Hand nacheinander (Kern 1.16.0)
        self._beenden_angefordert = False  # nach dem Beenden der App: keine neue Bestellung mehr

    # --- Angaben der App (Standard wie LunchLoop) -------------------------------------------------------------------
    def bestell_einordnen(self):
        """Plan-Haken für die Vorschau; None heißt Wochentage je Kind (daten["kinder"][..]["wochentage"])."""
        return None

    def vor_klick_plan(self, kind: str, tag: date) -> str | None:
        """Ohne Plan-Haken: Der Tag muss noch ein Wochentag des Kindes sein."""
        wochentage = next((k.get("wochentage", []) for k in self.speicher.daten()["kinder"] if k["id"] == kind), [])
        if regeln.wochentag_kuerzel(tag) not in wochentage:
            return "Die Wochentage des Kindes wurden inzwischen geändert – nichts gesendet."
        return None

    # --- Aufträge ---------------------------------------------------------------------------------------------------
    @contextmanager
    def auftrag_laufend(self, anfrage_id: str, paare: list[tuple[str, date]], aktion: str = "bestellen"):
        """Markiert einen Versuch als laufend, bis er beendet ist (auch bei Fehlern)."""
        with self._laufend_sperre:
            if self._beenden_angefordert:
                raise WirdBeendet(anfrage_id)
            versuch = [(kind, tag.isoformat()) for kind, tag in paare]
            self._laufend.setdefault(anfrage_id, []).append(versuch)
            if versuch:
                self._laufend_aktion.setdefault(anfrage_id, aktion)
        try:
            yield versuch
        finally:
            if versuch and ist_automatik_kennung(anfrage_id):
                self._automatik_beendet(anfrage_id)  # vor dem Austragen: Eine wartende Bestellung sieht „fertig“ nie ohne den Halt
            with self._laufend_sperre:
                versuche = self._laufend[anfrage_id]
                versuche[:] = [v for v in versuche if v is not versuch]  # nach Identität, nie den ersten wertgleichen Eintrag
                if not versuche:
                    del self._laufend[anfrage_id]
                    self._laufend_aktion.pop(anfrage_id, None)
                self._stopp_aufraeumen(anfrage_id)

    @contextmanager
    def auftrag_vorgemerkt(self, anfrage_id: str):
        """Der zweite Teil einer kombinierten Aktion gilt schon als laufend, bevor er gesendet wird: Ein Nachlesen in dieser Zeit
        hört „läuft“ und verwirft ihn nicht. Anders als auftrag_laufend zählt das nicht als Versuch (ist_erster_versuch)."""
        with self._laufend_sperre:
            self._vorgemerkt[anfrage_id] = self._vorgemerkt.get(anfrage_id, 0) + 1
        try:
            yield
        finally:
            with self._laufend_sperre:
                self._vorgemerkt[anfrage_id] -= 1
                if not self._vorgemerkt[anfrage_id]:
                    del self._vorgemerkt[anfrage_id]
                self._stopp_aufraeumen(anfrage_id)

    # --- Warteschlange (Kern 1.16.0, Wunsch des Nutzers vom 25.12.2026) --------------------------------------------------
    @contextmanager
    def _an_der_reihe(self, anfrage_id: str, kennungen: tuple[str, ...], preise: dict | None = None):
        """Wartet, bis die vorigen Bestellungen und eine laufende Automatik fertig sind. Ein Abbruch in dieser Zeit verwirft den Auftrag endgültig
        (AuftragVerworfen). Ein Teil der kombinierten Aktion, die schon an der Reihe ist, wartet nicht noch einmal."""
        reihe = self._reihe
        if (eintrag := reihe.dran(anfrage_id)) is not None:
            yield eintrag
            return
        kosten: dict[str, int] = {}
        for (kind, _), preis in (preise or {}).items():
            kosten[kind] = kosten.get(kind, 0) + (preis or 0)
        eintrag = Eintrag(anfrage_id, kennungen, kosten)
        with reihe.bedingung:
            if sum(not e.dran for e in reihe.eintraege) >= MAX_WARTEND:  # auch wenn sie auf die Automatik warten oder die Reihe steht
                raise WarteschlangeVoll(VOLL_ANGEHALTEN if reihe.angehalten else VOLL)
            reihe.eintraege.append(eintrag)
            self._reihe_sichern()
        try:
            with reihe.bedingung:
                while not (reihe.eintraege[0] is eintrag and not self._automatik_sendet() and not reihe.angehalten):
                    if any(self._gestoppt(k) for k in kennungen):
                        break
                    eintrag.gewartet = True
                    reihe.bedingung.wait(0.3)
                else:
                    eintrag.dran = True
            if not eintrag.dran:
                self._wartend_verwerfen(eintrag)
            yield eintrag
        finally:
            offen = eintrag.dran and self._bestaetigung_fehlt(kennungen)
            with reihe.bedingung:
                reihe.eintraege.remove(eintrag)
                reihe.angehalten = bool(reihe.eintraege) and (reihe.angehalten or offen)
                self._reihe_sichern()
                reihe.bedingung.notify_all()

    @contextmanager
    def _browser_an_der_reihe(self, anfrage_id: str, preise: dict | None = None):
        """An der Reihe und mit belegtem Browser. Wer schon gewartet hat, wartet auch einen Abruf ab, der dazwischenkam; sonst meldet ein
        belegter Browser das wie bisher sofort. Hielt dabei eine Automatik den Browser und blieb unklar, steht die Reihe auch für eine
        Bestellung, die schon dran ist: Geprüft wird deshalb noch einmal mit belegtem Browser, dann kann keine Automatik mehr senden."""
        reihe = self._reihe
        with self._an_der_reihe(anfrage_id, (anfrage_id,), preise) as eintrag, ExitStack() as offen:
            while True:
                try:
                    offen.enter_context(self.browser_belegen())
                except self.BELEGT:
                    if not eintrag.gewartet:
                        raise
                    pause = 0.5
                else:
                    with reihe.bedingung:
                        if not (self._automatik_sendet() or reihe.angehalten):
                            eintrag.laeuft = True
                            break
                        eintrag.gewartet, eintrag.laeuft = True, False  # beim zweiten Teil einer kombinierten Aktion lief der erste schon
                    offen.close()
                    pause = 0.3
                if any(self._gestoppt(k) for k in eintrag.kennungen):
                    self._wartend_verwerfen(eintrag)
                with reihe.bedingung:
                    reihe.bedingung.wait(pause)
            yield

    def _wartend_verwerfen(self, eintrag: Eintrag) -> None:
        with self.schreib_sperre:
            for k in eintrag.kennungen:
                self._ungesendet_endgueltig(k)
        raise AuftragVerworfen(eintrag.id)

    def _automatik_sendet(self) -> bool:
        with self._laufend_sperre:
            return any(ist_automatik_kennung(k) and any(versuche) for k, versuche in self._laufend.items())

    def _automatik_beendet(self, kennung: str) -> None:
        """Fehlt der Automatik eine Bestätigung, hält sie alle Bestellungen an, die gerade warten. Wartet keine, bleibt nichts zurück."""
        reihe = self._reihe
        with reihe.bedingung:
            if reihe.eintraege and self._bestaetigung_fehlt((kennung,)):
                reihe.angehalten = True

    def _bestaetigung_fehlt(self, kennungen: tuple[str, ...]) -> bool:
        """Ob nach diesem Auftrag ein gesendeter Tag ohne Bestätigung blieb (dieselbe Regel wie zwischen den Teilen eines großen Auftrags)."""
        try:
            return any(buchen_modul.ohne_bestaetigung(b) for k in kennungen for b in self.speicher.buchungen(k))
        except sqlite3.Error:
            return True

    def _reihe_sichern(self) -> None:
        """Unter reihe.bedingung: Kennungen für die Meldung nach einem Neustart. Ohne sie fehlt nur diese Meldung."""
        with suppress(sqlite3.Error):
            self.speicher.warteschlange_setzen(self._reihe.nachzumelden + [[e.id, *(k for k in e.kennungen if k != e.id)] for e in self._reihe.eintraege])

    def wartende_abschliessen(self) -> None:
        """Nach dem Start: Bestellungen, die beim Ende der App noch warteten, werden nie nachgeholt. Jede erscheint als „nicht gesendet“;
        hat eine schon gesendet, klärt das Aktionsprotokoll sie wie bisher. Gespeichert bleibt die Meldung, bis eine Seite sie gezeigt hat: Der
        erste Start danach kann ein Hintergrundlauf ohne Fenster sein."""
        offen = []
        for kennungen in self.speicher.warteschlange_laden():
            if not kennungen or any(self.speicher.buchungen(k) or self.speicher.bestellanfrage_laden(k) is not None for k in kennungen):
                continue
            for k in kennungen:
                self._verwerfen(k)
            self.abschluss_merken(kennungen[0], HTTPStatus.CONFLICT, {"fehler": NEUSTART.format(name=angaben().name)})
            offen.append(kennungen)
        with self._reihe.bedingung:
            self._reihe.nachzumelden = offen
            self._reihe_sichern()

    def bestellung_fortsetzen(self, anfrage_id) -> tuple[HTTPStatus, dict]:
        """Setzt die angehaltene Reihe fort, wenn die genannte Bestellung noch wartet."""
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        return antwort(HTTPStatus.OK, {"fortgesetzt": self._reihe.fortsetzen(anfrage_id)})

    def abschluss_merken(self, anfrage_id, status: HTTPStatus, daten: dict) -> None:
        """Hält den Ausgang eines Auftrags der Oberfläche vor, der nichts gesendet hat und deshalb nicht unter „Meldungen“ steht
        (abgelehnt oder abgebrochen, bevor etwas gesendet wurde, oder nichts zu bestellen). So erscheint er auch nach dem Schließen und erneuten Öffnen
        des App-Fensters als Hinweis, bis die Oberfläche ihn gezeigt hat (abschluss_quittieren; Review PR #38). Hat der Auftrag etwas
        gesendet, merkt sich der Dienst nur, dass er fertig ist; das Ergebnis selbst steht im Aktionsprotokoll (bestellungen)."""
        if not isinstance(anfrage_id, str) or not isinstance(daten, dict):
            return
        if status == HTTPStatus.CONFLICT and isinstance(daten.get("fehler"), str):
            text = daten["fehler"]
        elif status in (HTTPStatus.OK, HTTPStatus.CREATED) and "abbestellen" not in daten and not self.speicher.buchungen(anfrage_id):
            text = "Es war kein Tag zu bestellen oder abzubestellen. Es wurde nichts gesendet."
        elif status in (HTTPStatus.OK, HTTPStatus.CREATED):
            if not daten.get("wiederholt"):  # eine Wiederholung liest nur ein früheres Ergebnis
                self._fertig_merken(anfrage_id, daten)
            return
        else:
            return
        with self._laufend_sperre:
            self._abschluesse.pop(anfrage_id, None)
            self._abschluesse[anfrage_id] = {"id": anfrage_id, "zeit": self.jetzt().isoformat(timespec="seconds"), "text": text}
            while len(self._abschluesse) > 20:
                del self._abschluesse[next(iter(self._abschluesse))]

    def _fertig_merken(self, anfrage_id: str, daten: dict) -> None:
        eintrag = {"id": anfrage_id, "zeit": self.jetzt().isoformat(timespec="seconds"), "beides": "abbestellen" in daten,
                   "abgebrochen": bool(daten.get("abgebrochen")), "stopp": daten.get("stopp"),
                   "teile": [ergebnis_zahlen(teil) for teil in ([daten["abbestellen"], daten.get("bestellen")] if "abbestellen" in daten else [daten]) if teil]}
        with self._laufend_sperre:
            self._fertige.pop(anfrage_id, None)
            self._fertige[anfrage_id] = eintrag
            while len(self._fertige) > 20:
                del self._fertige[next(iter(self._fertige))]

    def abschluesse(self) -> list[dict]:
        with self._laufend_sperre:
            return [dict(a) for a in self._abschluesse.values()]

    def abschluss_quittieren(self, anfrage_id) -> tuple[HTTPStatus, dict]:
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        with self._laufend_sperre:
            self._abschluesse.pop(anfrage_id, None)
            self._fertige.pop(anfrage_id, None)
        with self._reihe.bedingung:
            if any(e[0] == anfrage_id for e in self._reihe.nachzumelden):
                self._reihe.nachzumelden = [e for e in self._reihe.nachzumelden if e[0] != anfrage_id]
                self._reihe_sichern()
        return antwort(HTTPStatus.OK, {"quittiert": True})

    # --- Fortschritt für jede Seite (Kern 1.15.0, Wunsch des Nutzers vom 25.12.2026) ------------------------------------
    def bestellungen(self) -> dict:
        """Laufende Aufträge mit Fortschritt und fertige, deren Ergebnis noch keine Seite gezeigt hat. Nur lesen, für jede Seite und jedes
        Gerät: So bleiben Fortschritt und „Abbrechen“ erreichbar, wenn das Bestellfenster oder die App geschlossen war. Eine kombinierte
        Aktion ist ein Eintrag (Gesamtkennung). „kinder“, „von“ und „bis“ sagen, worum es geht. „gesamt“ zählt die gewählten Tage, nach dem Planen die geplanten.
        „abgeschlossen“ zählt die Tage, deren Ausgang feststeht: Steigt die Zahl, haben sich Tage der Ansicht geändert. „wartet“: noch nicht an der
        Reihe, „angehalten“: Grund, warum die Reihe steht (nur beim ersten wartenden)."""
        reihe, angehalten = self._reihe.stand()
        with self._laufend_sperre:
            auftraege = [(k, "beides", [(teil, paare) for teil, _, paare in teile], any(teil in self._stopp for teil, _, _ in teile))
                         for k, teile in self._beides.items() if teile]
            enthalten = {teil for _, _, teile, _ in auftraege for teil, _ in teile}
            for k, versuche in self._laufend.items():
                paare = next((v for v in versuche if v), None)  # ohne Tage: nur eine Nachfrage zu einer bekannten Kennung
                if paare and k not in enthalten:
                    auftraege.append((k, self._laufend_aktion[k], [(k, paare)], k in self._stopp))
            fertige = [dict(f) for f in self._fertige.values()]
        laufend = []
        for k, aktion, teile, stopp in auftraege:  # ohne _laufend_sperre: Der Speicher hat seine eigene Sperre
            staende = [(self.fortschritt(teil), paare) for teil, paare in teile]
            tage = sorted(datum for _, paare in teile for _, datum in paare)
            laufend.append({"id": k, "aktion": aktion, "automatik": ist_automatik_kennung(k), "abbruch": stopp,
                            "kinder": sorted({kind for _, paare in teile for kind, _ in paare}), "von": tage[0], "bis": tage[-1],
                            "bearbeitet": sum(s["bearbeitet"] for s, _ in staende),
                            "abgeschlossen": sum(s["abgeschlossen"] for s, _ in staende),
                            "gesamt": sum(s["gesamt"] or len(paare) for s, paare in staende)})
        platz = {e.id: nr for nr, e in enumerate(reihe)}
        for b in laufend:
            eintrag = reihe[platz[b["id"]]] if b["id"] in platz else None
            # Ohne Eintrag wird der Auftrag gerade angenommen (das kann einen Klick der vorigen Bestellung lang dauern)
            b["wartet"] = eintrag.wartet if eintrag else bool(reihe) and not b["automatik"]
        laufend.sort(key=lambda b: platz.get(b["id"], len(reihe)) if b["wartet"] else -1)  # stabil: erst was läuft, dann die Reihe
        if angehalten and (erste := next((b for b in laufend if b["wartet"]), None)):
            erste["angehalten"] = ANGEHALTEN
        return {"laufend": laufend, "fertig": [self._zahlen_auffrischen(f) for f in fertige]}

    def _zahlen_auffrischen(self, fertig: dict) -> dict:
        """Ein späterer Abruf kann einen unklaren Tag klären: Dann nennt die Meldung den neuen Ausgang (Review PR #75)."""
        if not any(t["unklar"] or t["stand_unbekannt"] for t in fertig["teile"]):
            return fertig
        endungen = (ablauf.BEIDES_ENDUNG_AB, ablauf.BEIDES_ENDUNG_BE) if fertig["beides"] else ("",)
        return {**fertig, "teile": [ergebnis_zahlen(self.buchung_ergebnis(fertig["id"] + endung)) for _, endung in zip(fertig["teile"], endungen)]}

    def eingereihte(self) -> list[Eintrag]:
        """Laufende und wartende Bestellungen von Hand für `vorgemerkte_kosten`. Vor einer Transaktion des Speichers holen: Die Reihe wird sonst
        in umgekehrter Reihenfolge der Sperren gelesen."""
        return self._reihe.stand()[0]

    def vorgemerkte_kosten(self, eintraege: list[Eintrag]) -> dict[str, int]:
        """Kind -> Cent, die diese Bestellungen vom Guthaben noch verbrauchen (soweit bekannt). In derselben Transaktion wie das Guthaben lesen,
        damit nichts doppelt oder gar nicht zählt: Vor dem Planen gelten die bestätigten Kosten, danach nur die noch nicht bestätigten Tage."""
        kosten: dict[str, int] = {}
        for eintrag in eintraege:
            zeilen = [b for k in eintrag.kennungen for b in self.speicher.buchungen(k) if b["aktion"] == "bestellen"]
            posten = [(b["kind"], b["preis_cent"]) for b in zeilen if b["zustand"] in ("geplant", "gesendet")] if zeilen else eintrag.kosten.items()
            for kind, cent in posten:
                kosten[kind] = kosten.get(kind, 0) + (cent or 0)
        return kosten

    def laufende_tage(self) -> dict[tuple[str, str], str]:
        """(Kind, ISO-Datum) -> „bestellen“ oder „abbestellen“ für jeden Tag, den ein laufender Auftrag noch bearbeitet. Der Stand bleibt
        „unbekannt“, bis MensaMax ihn bestätigt; die Oberfläche nennt damit nur den Grund („wird bestellt“). Bei der kombinierten Aktion
        zählen von Anfang an beide Teile."""
        return {paar: aktion for _, aktion, paare in self._offene_teile() for paar in paare}

    def _laufende_teile(self) -> list[tuple[str, str, list[tuple[str, str]]]]:
        """(Kennung, Aktion, gewählte Tage) jedes laufenden Auftrags, bei der kombinierten Aktion für beide Teile."""
        with self._laufend_sperre:
            return [teil for teile in self._beides.values() for teil in teile] + \
                   [(k, self._laufend_aktion[k], list(v)) for k, versuche in self._laufend.items() for v in versuche if v]

    def _offene_teile(self) -> list[tuple[str, str, list[tuple[str, str]]]]:
        """Wie _laufende_teile ohne die Tage, deren Ausgang schon gespeichert ist (Kern 1.20.0): Sie zeigen den gelesenen Stand, während der
        Auftrag mit den übrigen Wochen weiterläuft. Vor dem gelesenen Stand oder in derselben Transaktion lesen."""
        offen = []
        for k, aktion, paare in self._laufende_teile():  # ohne _laufend_sperre: Der Speicher hat seine eigene Sperre
            fertig = {(b["kind"], b["datum"]) for b in self.speicher.buchungen(k) if b["zustand"] not in ("geplant", "gesendet")}
            offen.append((k, aktion, [paar for paar in paare if paar not in fertig]))
        return offen

    def _abbruch_sichern(self, kennungen) -> None:
        """In einer Transaktion, vor jeder Bestätigung eines Abbruchs (Review PR #38, Runden 6 bis 9): Jede betroffene Kennung, die noch
        nichts geplant oder gespeichert hat, wird dauerhaft verworfen, ob vorgemerkt oder schon als Versuch eingetragen. Eine Wiederholung
        nach einer Unterbrechung holt sie so nie nach. Die Planung prüft in derselben Speichersperre, ob die Kennung verworfen ist; ein
        Teil mit Buchungszeilen stoppt über _stopp vor dem nächsten Klick."""
        for k in kennungen:
            if not self.speicher.buchungen(k) and self.speicher.bestellanfrage_laden(k) is None:
                self.speicher.anfrage_klaeren(k, self.jetzt())

    def _stopp_aufraeumen(self, anfrage_id: str) -> None:
        """Unter _laufend_sperre: Der Abbruchwunsch gilt, solange die Kennung läuft oder vorgemerkt ist."""
        if anfrage_id not in self._laufend and anfrage_id not in self._vorgemerkt:
            self._stopp.discard(anfrage_id)

    def _gestoppt(self, anfrage_id: str) -> bool:
        with self._laufend_sperre:
            return anfrage_id in self._stopp

    def ist_erster_versuch(self, anfrage_id: str, versuch) -> bool:
        """Von mehreren gleichzeitigen Versuchen derselben Kennung führt nur der zuerst eingetragene aus."""
        with self._laufend_sperre:
            versuche = self._laufend.get(anfrage_id, [])
            return bool(versuche) and versuche[0] is versuch

    def _anbieter_geaendert(self, anbieter: dict, kind: str) -> bool:
        """Vor dem Klick: Gilt für dieses Kind noch dieselbe Adresse und dasselbe Menü wie beim Lesen? Das Menü eines anderen Kindes
        betrifft den Klick nicht (Review PR #37)."""
        jetzt = self.speicher.anbieter_parameter()
        return jetzt["start_url"] != anbieter.get("start_url") or jetzt["menue"].get(kind) != (anbieter.get("menue") or {}).get(kind)

    def bestellung_laeuft(self) -> bool:
        """Ob gerade irgendein Auftrag (von Hand oder Automatik) läuft oder wartet, auch eine kombinierte Aktion vor ihrem ersten Teil."""
        with self._laufend_sperre:
            return bool(self._laufend or self._vorgemerkt or self._beides)

    def kind_bestellt_gerade(self, kind: str) -> bool:
        """Ob ein laufender oder wartender Auftrag (von Hand oder Automatik) Tage dieses Kindes enthält."""
        return any(k == kind for _, _, paare in self._laufende_teile() for k, _ in paare)  # auch schon fertige Tage: Das Konto gilt für den ganzen Auftrag

    def reihe_steht(self) -> bool:
        """Ob wartende Bestellungen erst nach „Fortsetzen“ starten: Dann hilft Warten allein nicht. Ohne Sperre lesbar, auch in einer Transaktion."""
        return self._reihe.angehalten

    def auftrag_laeuft(self, anfrage_id: str) -> bool:
        with self._laufend_sperre:
            return anfrage_id in self._laufend or anfrage_id in self._vorgemerkt

    def laufende_auftraege(self) -> set[str]:
        with self._laufend_sperre:
            return set(self._laufend) | set(self._vorgemerkt)

    def auftrag_versuche(self, anfrage_id: str) -> int:
        with self._laufend_sperre:
            return len(self._laufend.get(anfrage_id, []))

    def laufende_paare(self) -> set[tuple[str, str]]:
        """Tage mit unbekanntem Stand: noch nicht abgeschlossene Tage laufender Aufträge und offene Einträge des Aktionsprotokolls."""
        paare = {paar for _, _, tage in self._offene_teile() for paar in tage}
        return paare | {(b["kind"], b["datum"]) for b in self.speicher.buchungen(nur_offen=True)}

    def _ohne_nachweis(self, daten: dict) -> set[tuple[str, str]]:
        """Tage, an denen gesendet wurde, der Eintrag aber ohne belastbaren Abruf NACH dem Senden geschlossen wurde (z. B. Woche vorbei):
        Der ältere Abruf zeigt den Stand vor dem Senden und darf nie als „nicht bestellt“ gelten."""
        paare = set()
        for b in self.speicher.buchungen():
            if b["zustand"] != "nicht_gebucht" or not b["gesendet"]:
                continue
            eintrag = regeln.essen_eintrag(daten, b["kind"], date.fromisoformat(b["datum"]))
            if eintrag is None or eintrag.get("abruf_fehler") or "status" not in eintrag or eintrag["abgerufen"] <= datetime.fromisoformat(b["gesendet"]):
                paare.add((b["kind"], b["datum"]))
        return paare

    def _daten_belegt(self) -> dict:
        """Der gelesene Stand für Vorschau und Bestätigung: Ein Tag, dessen gesendete Aktion ohne Nachweis nach dem Senden geschlossen wurde,
        gilt wie in der Wochenübersicht als „Stand unbekannt“, bis ein neuer Abruf ihn belegt."""
        with self.speicher.eine_transaktion():
            daten = self.speicher.daten()
            for kind, datum in self._ohne_nachweis(daten):
                eintrag = regeln.essen_eintrag(daten, kind, date.fromisoformat(datum))
                if eintrag is not None:
                    eintrag["abruf_fehler"] = "Kein Abruf nach dem Senden – der Stand ist nur in MensaMax zu klären."
        return daten

    def buchung_ergebnis(self, anfrage_id: str) -> dict:
        ergebnis = self.speicher.bestellanfrage_laden(anfrage_id)
        if ergebnis is None or any(b["zustand"] in ("geplant", "gesendet") for b in self.speicher.buchungen(anfrage_id)):
            ergebnis = buchen_modul.ergebnis_erneuern(self.speicher, self.speicher.daten(), anfrage_id, ergebnis, self.jetzt())
        return self._einordnen(anfrage_id, ergebnis)

    @staticmethod
    def _eindeutig(ergebnis: dict) -> dict:
        """Ein Kind-Tag steht in genau einer Liste: gebucht vor unklar/Stand unbekannt vor „schon bestellt“ vor „nicht gebucht“."""
        def paare(*namen):
            return {(z["kind"], z["datum"]) for name in namen for z in ergebnis.get(name, [])}
        belegt = paare("gebucht")
        ergebnis = {**ergebnis, "unklar": [z for z in ergebnis.get("unklar", []) if (z["kind"], z["datum"]) not in belegt]}
        if "stand_unbekannt" in ergebnis:
            ergebnis["stand_unbekannt"] = [z for z in ergebnis["stand_unbekannt"] if (z["kind"], z["datum"]) not in belegt]
        belegt |= paare("unklar", "stand_unbekannt", "uebersprungen")
        ergebnis["nicht_gebucht"] = [z for z in ergebnis.get("nicht_gebucht", []) if (z["kind"], z["datum"]) not in belegt]
        return ergebnis

    def _einordnen(self, anfrage_id: str, ergebnis: dict) -> dict:
        """Ein Tag, dessen Stand nur in MensaMax zu klären oder nicht lesbar ist, ist nie „nicht gebucht“, sondern „Stand unbekannt“."""
        zeilen = self.speicher.buchungen(anfrage_id)
        daten = self.speicher.daten()
        # Gesendete Einträge, deren Ausgang nur in MensaMax zu klären ist, sind nie „nicht gebucht“ (auch nicht nach einem Kontowechsel).
        gesendet = {(b["kind"], b["datum"]) for b in zeilen if b["gesendet"] and b["manuell"]}
        ungelesen = set()  # nichts gesendet, aber der Tagesstand ist nicht lesbar (auch schon vor der Vorschau, ohne Buchungseintrag)
        for z in ergebnis.get("nicht_gebucht", []):
            eintrag = regeln.essen_eintrag(daten, z["kind"], date.fromisoformat(z["datum"]))
            if regeln.essensstatus(eintrag, self.jetzt(), self.einstellungen) == regeln.UNBEKANNT:  # dieselbe Prüfung wie die Wochenübersicht
                ungelesen.add((z["kind"], z["datum"]))
        verschoben = [z for z in ergebnis.get("nicht_gebucht", []) if (z["kind"], z["datum"]) in gesendet | ungelesen]
        # Beim Klick schon bestellt (vor allem im Durchgang mit ungelesenen Tagen): kein Fehlschlag, sondern übersprungen.
        schon = [z for z in ergebnis.get("nicht_gebucht", []) if z.get("grund") == mensamax.SCHON_BESTELLT and z not in verschoben]
        if schon:
            ergebnis = {**ergebnis, "nicht_gebucht": [z for z in ergebnis["nicht_gebucht"] if z not in schon],
                        "uebersprungen": list(ergebnis.get("uebersprungen", [])) + [{**z, "grund": "schon bestellt"} for z in schon]}
        if verschoben:
            ergebnis = {**ergebnis, "nicht_gebucht": [z for z in ergebnis["nicht_gebucht"] if z not in verschoben],
                        "unklar": list(ergebnis.get("unklar", [])) + [{**z, "grund": f"{automatik_modul.UNLESBAR} – {z['grund']}"} for z in verschoben]}
        return self._eindeutig(ergebnis)

    def auftrag_klaeren(self, anfrage_id: str) -> tuple[str, dict | None]:
        """Stand eines Auftrags: ("laeuft", None), ("fertig", Ergebnis) oder ("unbekannt", None). „unbekannt“ ist endgültig: Die
        Kennung wird verworfen, ein später eintreffender Versuch wird nie ausgeführt (auch nach einem Neustart)."""
        with self._laufend_sperre:
            if anfrage_id in self._laufend or anfrage_id in self._vorgemerkt:
                return "laeuft", None
        with self.speicher.eine_transaktion():
            if self.speicher.buchungen(anfrage_id):
                return "fertig", self.buchung_ergebnis(anfrage_id)
            ergebnis = self.speicher.anfrage_klaeren(anfrage_id, self.jetzt())
        # Auch ein gespeichertes Ergebnis ohne Buchungszeilen läuft durch dieselbe Einordnung wie die Bestellantwort (ungelesener Tag = unklar)
        return ("fertig", self._einordnen(anfrage_id, ergebnis)) if ergebnis is not None else ("unbekannt", None)

    def auftrag_status(self, anfrage_id) -> tuple[HTTPStatus, dict]:
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        if ist_automatik_kennung(anfrage_id):
            return fehler(HTTPStatus.BAD_REQUEST, AUTO_KENNUNG)
        status, ergebnis = self.auftrag_klaeren(anfrage_id)
        return antwort(HTTPStatus.OK, {"status": status, **({"ergebnis": ergebnis} if status == "fertig" else {})})

    def bestell_paare(self, eingabe, extra: set[str] = frozenset()) -> list[tuple[str, date]]:
        """Kind-Tag-Paare aus einem Zeitraum (kinder, von, bis, wochentage) oder einer Auswahl (tage); Prüfung im Kern."""
        return ablauf.bestell_paare(eingabe, self.bestell_kinder(), extra)

    def bestell_menues(self, eingabe) -> dict:
        """Menü je (Kind, Tag) aus der Auswahl. Ohne Menüwahl der App (MENUEWAHL False, homebase) wird jedes angegebene Menü abgelehnt:
        bestellt wird dann immer das Standardmenü des Kindes (Entscheidung des Nutzers vom 20.12.2026)."""
        menues = ablauf.bestell_menues(eingabe)
        if menues and not self.MENUEWAHL:
            raise ValueError(OHNE_MENUEWAHL)
        return menues

    def vorschau(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Nur Vorschau: Kinder, Tage, Preise und Summe; sendet nichts. Die bestätigte Vorschau bindet Einzelpreise und Konto."""
        try:
            aktion = bestell_aktion(eingabe)
            paare = self.bestell_paare(eingabe, extra={"aktion", "konten"})
            menues = self.bestell_menues(eingabe) if aktion == "bestellen" else None
            erwartet = eingabe.get("konten")
            if not isinstance(erwartet, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in erwartet.items()):
                raise ValueError("Bitte die Auswahl mit der Kontozuordnung der Kinder senden.")
            if {kind for kind, _ in paare} - set(erwartet):
                raise ValueError("Für jedes gewählte Kind fehlt die Kontozuordnung. Bitte die Ansicht neu laden und die Tage neu ankreuzen.")
        except ValueError as problem:
            return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        with self.speicher.eine_transaktion():  # Essensdaten und Kontokennung aus demselben Datenbankstand
            kennzeichen = self.speicher.mensamax_kennzeichen()
            # Die beim Ankreuzen gemerkte Zuordnung muss noch gelten, sonst gehörte die Auswahl zu einem anderen Konto.
            geaendert = sorted(k for k, erwartet_stand in erwartet.items()
                               if buchen_modul.konto_stand(kennzeichen, [k]) != erwartet_stand)
            if geaendert:
                return antwort(HTTPStatus.CONFLICT, {"fehler": "Das MensaMax-Konto eines gewählten Kindes wurde geändert. Die Auswahl dafür "
                                                     "wurde verworfen. Bitte die Tage neu ankreuzen.", "verworfen": geaendert})
            vorschau = ansicht.bestell_vorschau(self._daten_belegt(), paare, self.jetzt(), self.einstellungen, aktion, echt=True,
                                                frist_gemeldet=self.frist_gemeldet(), menues=menues,
                                                einordnen=self.bestell_einordnen())
        vorschau["konto_stand"] = buchen_modul.konto_stand(kennzeichen, [k["kind"] for k in vorschau["kinder"]])
        pause = automatik_modul.pause_grund(self.speicher)
        vorschau["pause"] = pause
        return antwort(HTTPStatus.OK, vorschau)

    def bestellen(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Bestellt oder bestellt ab: nur, was die bestätigte Vorschau zeigte, einzeln je Tag geprüft und nachgelesen. Dieselbe
        Kennung liefert das gespeicherte Ergebnis und sendet nie ein zweites Mal."""
        if isinstance(eingabe, dict) and eingabe.get("lesen"):
            return self._durchgang(eingabe)
        anfrage_id = eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None
        try:
            aktion, bestaetigt, preise, konto, trotz_frist, paare, menues, menues_bestaetigt = self._bestell_eingabe(eingabe)
        except ValueError as problem:
            # Eine schon bekannte Kennung liefert ihr gespeichertes Ergebnis, auch wenn ein Kind inzwischen entfernt wurde.
            if isinstance(anfrage_id, str) and 8 <= len(anfrage_id) <= 64 and not ist_automatik_kennung(anfrage_id):
                try:
                    with self.auftrag_laufend(anfrage_id, []) as versuch, self.schreib_sperre:
                        bekannt = self._frueherer_auftrag(anfrage_id, versuch)
                except AuftragVerworfen:
                    return fehler(HTTPStatus.CONFLICT, "Dieser Auftrag kam zu spät an und wurde bereits als nicht angekommen gemeldet. "
                                  "Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen.")
                except WirdBeendet:
                    return fehler(HTTPStatus.CONFLICT, beendet_text())
                if bekannt:
                    return bekannt
            return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        betroffen = [(kind, tag) for kind, tag in paare if (kind, tag.isoformat()) in bestaetigt[0]]
        try:
            with self.auftrag_laufend(anfrage_id, betroffen, aktion) as versuch:
                try:
                    return self._bestellen_echt(anfrage_id, aktion, bestaetigt, paare, preise, konto, versuch, trotz_frist,
                                                menues, menues_bestaetigt)
                except AuftragVerworfen:
                    # Noch im Versuch (der Abbruchwunsch gilt nur, solange die Kennung läuft): bestellung_abbrechen hat die Kennung vor dem
                    # ersten Klick dauerhaft verworfen (Review PR #38, Runden 6 bis 9)
                    if self._gestoppt(anfrage_id):
                        return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
                    raise
        except AuftragVerworfen:
            if self._gestoppt(anfrage_id):  # vor dem Start abgebrochen (vorgemerkter Teil der kombinierten Aktion)
                return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
            return fehler(HTTPStatus.CONFLICT, "Dieser Auftrag kam zu spät an und wurde bereits als nicht angekommen gemeldet. Es wurde "
                          "nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen.")
        except WirdBeendet:
            return fehler(HTTPStatus.CONFLICT, beendet_text())

    def _bestell_eingabe(self, eingabe):
        """Prüft einen Auftrag vollständig, ohne etwas zu senden (auch beide Teile der kombinierten Aktion vor dem ersten Klick)."""
        anfrage_id = eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
            raise ValueError("Anfrage-Kennung fehlt.")
        if ist_automatik_kennung(anfrage_id):
            raise ValueError(AUTO_KENNUNG)
        aktion = bestell_aktion(eingabe)
        bestaetigt = bestaetigung_eingabe(eingabe)
        preise = bestaetigte_preise(eingabe)
        konto = eingabe["bestaetigt"].get("konto_stand")
        if preise is None or konto is None:
            raise ValueError("Bitte die Vorschau neu anzeigen und bestätigen (Einzelpreise oder Konto fehlen).")
        trotz_frist = trotz_frist_eingabe(eingabe, aktion, bestaetigt[0])
        paare = self.bestell_paare(eingabe, extra={"anfrage_id", "aktion", "bestaetigt", "trotz_frist", "lesen"})
        if not any((k, t.isoformat()) in bestaetigt[0] for k, t in paare):  # stünde sonst ohne Tage in der Reihe, unsichtbar und nicht abbrechbar
            raise ValueError("Bitte die Vorschau neu anzeigen und bestätigen (kein bestätigter Tag).")
        menues = self.bestell_menues(eingabe) if aktion == "bestellen" else {}
        menues_bestaetigt = bestaetigte_menues(eingabe)
        return aktion, bestaetigt, preise, konto, trotz_frist, paare, menues, menues_bestaetigt

    VERWORFEN_TEXT = ("Dieser Auftrag kam zu spät an und wurde bereits als nicht angekommen gemeldet. Es wurde nichts gesendet. "
                      "Bitte die Vorschau neu anzeigen und erneut bestätigen.")

    def _bekannte_kennung(self, anfrage_id) -> tuple[HTTPStatus, dict] | None:
        """Antwort für eine schon bekannte Kennung bei ungültiger Eingabe (gespeichertes Ergebnis, „läuft“ oder verworfen)."""
        if not (isinstance(anfrage_id, str) and 8 <= len(anfrage_id) <= 64 and not ist_automatik_kennung(anfrage_id)):
            return None
        try:
            with self.auftrag_laufend(anfrage_id, []) as versuch, self.schreib_sperre:
                return self._frueherer_auftrag(anfrage_id, versuch)
        except AuftragVerworfen:
            return fehler(HTTPStatus.CONFLICT, self.VERWORFEN_TEXT)
        except WirdBeendet:
            return fehler(HTTPStatus.CONFLICT, beendet_text())

    def _verwerfen(self, anfrage_id: str) -> None:
        """Nichts wurde gesendet: Die Kennung wird endgültig verworfen, eine Wiederholung sendet nie (gespeichertes Ergebnis bleibt)."""
        self.speicher.anfrage_klaeren(anfrage_id, self.jetzt())

    def _durchgang(self, eingabe: dict) -> tuple[HTTPStatus, dict]:
        """Bestellen mit ungelesenen Tagen in einem Durchgang (Konzept: „Ungelesene Tage“, Entscheidung des Nutzers vom 21.12.2026):
        „Bestelle alles, was geht. Preisabweichungen etc. sind akzeptabel, weise nur danach darauf hin.“ Je Woche liest der Browser die
        Seite und klickt gleich jeden offenen gewählten Tag, auch die schon bestätigten sicheren Tage; jeder Preis vor dem Klick gilt,
        Abweichungen und unbekannte Preise stehen danach als Hinweis im Ergebnis. Was MensaMax nicht anbietet oder schon bestellt zeigt,
        bleibt mit Grund ungesendet. Ein Abbruch vor dem ersten Klick sendet nichts, danach bleiben gesendete Tage (Bericht)."""
        anfrage_id = eingabe.get("anfrage_id")
        try:
            if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
                raise ValueError("Anfrage-Kennung fehlt.")
            if ist_automatik_kennung(anfrage_id):
                raise ValueError(AUTO_KENNUNG)
            aktion = bestell_aktion(eingabe)
            if aktion != "bestellen" or "trotz_frist" in eingabe:
                raise ValueError("Ungelesene Tage gibt es nur beim Bestellen.")
            bekannt = self.bestell_kinder()
            tage = eingabe.get("tage")
            sicher = ablauf.bestell_paare({"tage": tage}, bekannt) if tage else []
            if tage:
                bestaetigt = bestaetigung_eingabe(eingabe)
                preise = bestaetigte_preise(eingabe)
                if preise is None or not isinstance(eingabe["bestaetigt"].get("konto_stand"), str):
                    raise ValueError("Bitte die Vorschau neu anzeigen und bestätigen (Einzelpreise oder Konto fehlen).")
                menues_bestaetigt = bestaetigte_menues(eingabe)
                # Genau ein Preis je bestätigtem Tag, keine fremden Einträge, und die Summe passt dazu; die erst zu lesenden Tage zählen
                # noch nicht mit (Review PR #38).
                if set(preise) != set(bestaetigt[0]) or sum(p or 0 for p in preise.values()) != bestaetigt[1] \
                        or any(p is not None and p < 0 for p in preise.values()):
                    raise ValueError("Die bestätigten Einzelpreise passen nicht zur Auswahl. Bitte die Vorschau neu anzeigen.")
            elif "bestaetigt" in eingabe or ("tage" in eingabe and tage != []):
                raise ValueError("Ungültige Auswahl.")
            else:
                bestaetigt, preise, menues_bestaetigt = (frozenset(), 0), {}, {}
            konto_bestaetigt = eingabe["bestaetigt"]["konto_stand"] if tage else None
            if set(eingabe) - {"anfrage_id", "aktion", "tage", "bestaetigt", "lesen", "konten"}:
                raise ValueError("Ungültige Angaben.")
            lesen = ablauf.lesen_eingabe(eingabe, bekannt, aktion, sicher)
            menues = self.bestell_menues({"tage": (tage or []) + eingabe["lesen"]})  # gewähltes Menü auch für ungelesene Tage
            # Nur Wochen, die MensaMax zeigt, für alle Kind-Tage: Auch ein als bekannt übermittelter Tag wird im Durchgang ohne neue
            # Vorschau geplant, also gilt die Grenze auch für ihn (Review PR #39).
            ablauf.lesen_wochen(lesen + sicher, regeln.lokal(self.jetzt()).date(), abruf_modul.MENSAMAX_MAX_WOCHEN_VORAUS)
            konten = eingabe.get("konten")
            kinder = {k for k, _ in lesen} | {k for k, _ in sicher}
            if not isinstance(konten, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in konten.items()) \
                    or kinder - set(konten):
                raise ValueError("Bitte die Auswahl mit der Kontozuordnung der Kinder senden.")
        except ValueError as problem:
            return self._bekannte_kennung(anfrage_id) or fehler(HTTPStatus.BAD_REQUEST, str(problem))
        bestaetigte_tage = {(k, d): (preise.get((k, d)), menues_bestaetigt.get((k, d))) for k, d in bestaetigt[0]}
        # Das Menü jedes bekannten Tages gehört zur Bestätigung (wie im Weg ohne ungelesene Tage): gewählt und bestätigt müssen
        # übereinstimmen, auch ein fehlendes Menü (Standardmenü) gegenüber einem bestätigten anderen. Sonst wird nichts gesendet.
        sichere = set(sicher)
        gewaehlte_menues = {(k, d.isoformat()): m for (k, d), m in menues.items() if (k, d) in sichere}
        # Auch die Einzelpreise gehören genau zu den bestätigten Tagen (Review PR #39): ein Preis für einen anderen Kind-Tag hieße sonst
        # „ungelesen“ und ließe eine Abweichung ohne Hinweis durch.
        if (set(bestaetigte_tage) != {(k, d.isoformat()) for k, d in sicher} or set(preise) != set(bestaetigte_tage)
                or gewaehlte_menues != menues_bestaetigt):
            return fehler(HTTPStatus.BAD_REQUEST, "Die Bestätigung passt nicht zur Auswahl. Bitte die Vorschau neu anzeigen.")
        alle = list(dict.fromkeys(sicher + lesen))
        try:
            with self.auftrag_laufend(anfrage_id, alle) as versuch:  # ab hier wirkt „Bestellung abbrechen“ (bestellung_abbrechen)
                try:
                    return self._durchgang_echt(anfrage_id, versuch, alle, sicher, kinder, konten, konto_bestaetigt, menues,
                                                {schluessel: preis for schluessel, (preis, _) in bestaetigte_tage.items()})
                except AuftragVerworfen:
                    # Noch im Versuch (der Abbruchwunsch gilt nur, solange die Kennung läuft): bestellung_abbrechen hat die Kennung vor dem
                    # Planen dauerhaft verworfen (Review PR #38, Runde 9); der Durchgang sendet dann nie.
                    if self._gestoppt(anfrage_id):
                        return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
                    raise
        except AuftragVerworfen:
            return fehler(HTTPStatus.CONFLICT, self.VERWORFEN_TEXT)
        except WirdBeendet:
            return fehler(HTTPStatus.CONFLICT, beendet_text())

    def _durchgang_echt(self, anfrage_id, versuch, alle, sicher, kinder, konten, konto_bestaetigt, menues, preise) -> tuple[HTTPStatus, dict]:
        with self.schreib_sperre:
            beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
        if beantwortet:
            return beantwortet
        # Wie beim Bestellen ohne ungelesene Tage (Review PR #38, Runde 5): Ab hier führt nur dieser (erste) Versuch aus, und jede Ablehnung
        # ohne Versand ist endgültig. Die Kennung wird verworfen, damit eine verspätete oder parallele Kopie nie ohne neue Bestätigung sendet.
        status, daten = self._durchgang_erster_versuch(anfrage_id, versuch, alle, sicher, kinder, konten, konto_bestaetigt, menues, preise)
        if 400 <= status < 500:
            self._ungesendet_endgueltig(anfrage_id)
        return status, daten

    def _durchgang_erster_versuch(self, anfrage_id, versuch, alle, sicher, kinder, konten, konto_bestaetigt, menues,
                                  preise) -> tuple[HTTPStatus, dict]:
        try:
            abruf_modul.playwright_pruefen()
            geheim = self.geheim()
            with self._browser_an_der_reihe(anfrage_id, preise):
                with self.schreib_sperre:
                    beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
                    if beantwortet:
                        return beantwortet
                    if self._gestoppt(anfrage_id):  # vor dem ersten Klick abgebrochen: nichts senden, nie nachholen
                        self._verwerfen(anfrage_id)
                        return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
                    # Jede Ablehnung vor dem Senden ist endgültig: Die Kennung wird verworfen, damit eine verspätete Kopie derselben
                    # Anfrage nach Ende der Pause oder Rückkehr des Kontos nie ohne neue Bestätigung sendet (Review PR #38, Runden 3 und 4).
                    pause = automatik_modul.pause_grund(self.speicher)
                    if pause:
                        self._verwerfen(anfrage_id)
                        return fehler(HTTPStatus.CONFLICT, f"{pause} Es wurde nichts gesendet.")
                    kennzeichen = self.speicher.mensamax_kennzeichen()
                    # Die bestätigte Vorschau der bekannten Tage gehört zu den Konten von damals (Review PR #38, Runde 4)
                    if sicher and buchen_modul.konto_stand(kennzeichen, [k for k, _ in sicher]) != konto_bestaetigt:
                        self._verwerfen(anfrage_id)
                        return fehler(HTTPStatus.CONFLICT, STAND_GEAENDERT)
                    geaendert = sorted(k for k in kinder if buchen_modul.konto_stand(kennzeichen, [k]) != konten[k])
                    if geaendert:
                        self._verwerfen(anfrage_id)
                        return antwort(HTTPStatus.CONFLICT, {
                            "fehler": "Das MensaMax-Konto eines gewählten Kindes wurde geändert. Die Auswahl dafür wurde verworfen. "
                                      "Es wurde nichts gesendet. Bitte die Tage neu ankreuzen.", "verworfen": geaendert})
                    anbieter = self.speicher.anbieter_parameter()
                    offen = {(b["kind"], b["datum"]) for b in self.speicher.buchungen(nur_offen=True)}  # ein offener Tag hält die übrigen nicht auf
                    plan = ansicht.durchgang_vorschau(self._daten_belegt(), alle, self.jetzt(), self.einstellungen, preise=preise,
                                                      menues=menues or None, offen=offen, einordnen=self.bestell_einordnen())
                    with self.speicher.eine_transaktion():
                        if self.speicher.anfrage_verworfen(anfrage_id):
                            raise AuftragVerworfen(anfrage_id)
                        ergebnis, senden = buchen_modul.planen(self.speicher, anfrage_id, "bestellen", plan, None, self.jetzt(), kennzeichen)
                        ergebnis["uebersprungen"] = automatik_modul.ergebnis_zusatz(plan, ergebnis)["uebersprungen"]
                        ergebnis["durchgang"] = True  # die Oberfläche nennt dann je Tag den Preis laut MensaMax, auch beim erneuten Öffnen
                        # Die Grundlage (ausgelassene Tage mit Grund, Kennzeichen des Durchgangs) gleich mit den geplanten Zeilen sichern:
                        # Endet die App vor dem Abschluss des ersten Teils, baut die spätere Klärung den Bericht daraus (Review PR #39).
                        self.speicher.bestellanfrage_ersetzen(anfrage_id, ergebnis, self.jetzt())
                if senden:  # ohne Schreibsperre: der Browserlauf dauert
                    ergebnis = buchen_modul.ausfuehren(
                        self.speicher, geheim, anfrage_id, "bestellen", ergebnis, senden, self.jetzt, self.kanal,
                        self.buchen_fn or mensamax.buchen,
                        lambda kind, tag: self._vor_klick_manuell("bestellen", kind, tag, anbieter, anfrage_id), sperre=self.schreib_sperre,
                        anbieter=anbieter, durchgang=True)
        except buchen_modul.BuchungAbgelehnt as problem:
            return fehler(HTTPStatus.CONFLICT, f"{problem} Es wurde nichts gesendet.")
        except (abruf_modul.AbrufFehler, GeheimFehler) as problem:
            return fehler(HTTPStatus.CONFLICT, f"{problem} Es wurde nichts gesendet.")
        except WarteschlangeVoll as problem:
            return fehler(HTTPStatus.CONFLICT, str(problem))
        except Belegt:
            return fehler(HTTPStatus.CONFLICT, "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet. Bitte kurz warten.")
        return antwort(HTTPStatus.CREATED, {**self._einordnen(anfrage_id, ergebnis), "wiederholt": False,
                                            **({"abgebrochen": True} if self._gestoppt(anfrage_id) else {})})

    def _ungesendet_endgueltig(self, anfrage_id: str) -> None:
        """Im eigenen (ersten) Versuch: verwirft die Kennung, wenn nichts gesendet oder gespeichert wurde; „nichts gesendet“ ist endgültig."""
        with self.schreib_sperre:
            if not self.speicher.buchungen(anfrage_id) and self.speicher.bestellanfrage_laden(anfrage_id) is None:
                self._verwerfen(anfrage_id)

    def bestellung_abbrechen(self, anfrage_id) -> tuple[HTTPStatus, dict]:
        """Bricht einen laufenden Auftrag von Hand ab (Entscheidung des Nutzers vom 20.12.2026), auch die kombinierte Aktion (Kennung
        ohne Endung): Vor dem ersten Klick wird nichts gesendet; beim Senden bleiben schon gesendete Tage, jeder weitere Tag wird vor
        seinem Klick mit ablauf.ABGEBROCHEN_GRUND übersprungen, und das Ergebnis ist der Bericht. Ein noch nicht eingetroffener
        Auftrag wird verworfen und sendet nie. Ein fertiger Auftrag bleibt unberührt ({"abgebrochen": False})."""
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64 or ist_automatik_kennung(anfrage_id):
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        kennungen = [anfrage_id] + ([anfrage_id + ablauf.BEIDES_ENDUNG_AB, anfrage_id + ablauf.BEIDES_ENDUNG_BE]
                                    if len(anfrage_id) <= 61 else [])
        with self._laufend_sperre:  # sofort vormerken: Jede weitere Prüfung vor einem Klick sieht den Abbruch
            getroffen = self._stoppen(kennungen)
        # Bestätigt wird erst unter der Schreibsperre, die der Browser von der letzten Prüfung vor einem Klick bis nach dem Klick hält
        # (klick_sperre): Ein Klick, dessen Prüfung den Abbruch noch nicht sah, liegt damit ganz vor der Bestätigung und steht im
        # Bericht; nach der Bestätigung sendet kein Klick mehr (Review PR #38, Runde 10).
        with self.schreib_sperre, self.speicher.eine_transaktion():
            with self._laufend_sperre:  # inzwischen eingetroffen? Dann gilt der Abbruch für den laufenden Auftrag
                getroffen = self._stoppen(kennungen) or getroffen
            if getroffen:  # erst dauerhaft sperren, dann bestätigen (Review PR #38, Runden 7 und 9)
                self._abbruch_sichern(kennungen)
                return antwort(HTTPStatus.OK, {"abgebrochen": True})
            if any(self.speicher.buchungen(k) or self.speicher.bestellanfrage_laden(k) is not None for k in kennungen):
                return antwort(HTTPStatus.OK, {"abgebrochen": False})
            for k in kennungen:
                self.speicher.anfrage_klaeren(k, self.jetzt())
        return antwort(HTTPStatus.OK, {"abgebrochen": True})

    def _stoppen(self, kennungen: list[str]) -> bool:
        """Unter _laufend_sperre: merkt den Abbruch für jede laufende oder vorgemerkte Kennung vor."""
        getroffen = False
        for k in kennungen:
            if k in self._laufend or k in self._vorgemerkt:
                self._stopp.add(k)
                getroffen = True
        return getroffen

    def fortschritt(self, anfrage_id: str) -> dict:
        """Nur lesen: Stand der gesendeten Teile (bearbeitet von gesamt). Verwirft nie eine Kennung."""
        return buchen_modul.fortschritt(self.speicher, anfrage_id)

    def beides(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Bestellen und abbestellen in einem Zug (Konzept: „Kombinierte Aktion“): erst der Auftrag <Kennung>-ab, und nur wenn MensaMax
        jede Abbestellung bestätigt hat, der Auftrag <Kennung>-be. Ungelesene Tage sind ausgeschlossen. Beide Kennungen gelten von
        Anfang an als laufend; bleibt der Bestellteil ungesendet, wird seine Kennung verworfen. Eine Wiederholung derselben Kennung
        liefert die gespeicherten Ergebnisse und sendet nie ein zweites Mal."""
        anfrage_id = eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None
        if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 61 or ist_automatik_kennung(anfrage_id):
            return fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        teile = {}
        for aktion, endung in (("abbestellen", ablauf.BEIDES_ENDUNG_AB), ("bestellen", ablauf.BEIDES_ENDUNG_BE)):
            teil = eingabe.get(aktion)
            if not isinstance(teil, dict) or "anfrage_id" in teil or teil.get("lesen") or ("aktion" in teil and teil["aktion"] != aktion):
                return fehler(HTTPStatus.BAD_REQUEST, "Bitte beide Teile der bestätigten Vorschau senden.")
            teile[aktion] = {**teil, "anfrage_id": anfrage_id + endung, "aktion": aktion}
        if set(eingabe) != {"anfrage_id", "abbestellen", "bestellen"}:
            return fehler(HTTPStatus.BAD_REQUEST, "Ungültige Angaben.")
        id_ab, id_be = teile["abbestellen"]["anfrage_id"], teile["bestellen"]["anfrage_id"]
        with self._laufend_sperre:  # parallele Kopien derselben Gesamtkennung: nur eine führt aus, die anderen lesen nach (Review PR #38, Runde 5)
            if anfrage_id in self._beides:
                return antwort(HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": anfrage_id})
            self._beides[anfrage_id] = []
        try:
            # Beide Teile sind schon vor der ersten Prüfung vorgemerkt und bleiben es bis zum Ende: Ein Abbruch in dieser Zeit gilt und wird
            # nicht weggeräumt (Review PR #38, Runde 4); wer einen Teil nachfragt, hört „läuft“, bis er gesendet oder verworfen ist.
            with self.auftrag_vorgemerkt(id_ab), self.auftrag_vorgemerkt(id_be):
                return self._beides_lauf(anfrage_id, teile, id_ab, id_be)
        except WirdBeendet:
            return fehler(HTTPStatus.CONFLICT, beendet_text())
        finally:
            with self._laufend_sperre:
                del self._beides[anfrage_id]

    def _beides_lauf(self, anfrage_id, teile, id_ab, id_be) -> tuple[HTTPStatus, dict]:
        """Teil von beides ab der geprüften Form der Eingabe, mit beiden Teilen vorgemerkt."""
        try:  # beide Teile vollständig vor dem ersten Klick (Review PR #38): eine unvollständige Anfrage storniert nie
            gepruefte = [self._bestell_eingabe(teil) for teil in teile.values()]
            if sum(len(set(g[1][0])) for g in gepruefte) > ablauf.MAX_KIND_TAGE:
                raise ValueError(f"Bitte die Auswahl auf höchstens {ablauf.MAX_KIND_TAGE} Tage über alle Kinder verkleinern.")
        except ValueError as problem:
            # Eine schon bekannte Kennung (gespeichertes Ergebnis, läuft, verworfen) beantwortet der Ablauf unten; er sendet nie ein zweites Mal.
            if self._bekannte_kennung(teile["abbestellen"]["anfrage_id"]) is None:
                return fehler(HTTPStatus.BAD_REQUEST, str(problem))
        else:
            with self._laufend_sperre:  # ab hier nennen Fortschritt und Tage beide Teile
                self._beides[anfrage_id] = [
                    (teil["anfrage_id"], aktion, [(k, t.isoformat()) for k, t in g[5] if (k, t.isoformat()) in g[1][0]])
                    for (aktion, teil), g in zip(teile.items(), gepruefte)]
            with self.schreib_sperre:
                neu = self._bekannte_kennung(id_ab) is None and self._bekannte_kennung(id_be) is None
            if neu:  # eine schon bekannte Kennung beantwortet der Ablauf unten, ohne zu warten
                return self._beides_an_der_reihe(anfrage_id, teile, id_ab, id_be, gepruefte)
        return self._beides_senden(anfrage_id, teile, id_ab, id_be)

    def _beides_an_der_reihe(self, anfrage_id, teile, id_ab, id_be, gepruefte) -> tuple[HTTPStatus, dict]:
        """Beide Teile teilen sich einen Platz in der Warteschlange: Dazwischen läuft keine andere Bestellung."""
        try:
            with self._an_der_reihe(anfrage_id, (id_ab, id_be), gepruefte[1][2]):
                # Beide bestätigten Vorschauen müssen jetzt noch gelten, bevor abbestellt wird (Review PR #38); jeder Teil prüft vor seinem
                # Senden erneut.
                with self.schreib_sperre:
                    if any(self._vorschau_passt(a, b, pa, pr, ko, me, mb)[0] is None for a, b, pr, ko, _, pa, me, mb in gepruefte):
                        # Abgelehnt heißt endgültig (Review PR #38, Runde 3): Beide ungesendeten Teile werden verworfen, damit eine verspätete
                        # Kopie derselben Anfrage auch nach Rückkehr zum alten Stand nie ohne neue Bestätigung sendet.
                        for kennung in (id_ab, id_be):
                            self._ungesendet_verwerfen(kennung)
                        return fehler(HTTPStatus.CONFLICT, STAND_GEAENDERT)
                return self._beides_senden(anfrage_id, teile, id_ab, id_be)
        except AuftragVerworfen:  # beim Warten abgebrochen
            return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
        except WarteschlangeVoll as problem:
            with self.schreib_sperre:
                for kennung in (id_ab, id_be):
                    self._ungesendet_verwerfen(kennung)
            return fehler(HTTPStatus.CONFLICT, str(problem))

    def _beides_senden(self, anfrage_id, teile, id_ab, id_be) -> tuple[HTTPStatus, dict]:
        with self.schreib_sperre:
            # Beide Teile gemeinsam auswerten (Review PR #38, Runde 3): Ist der Bestellteil schon bekannt (verworfen, gespeichert oder
            # laufend), der Abbestellteil aber nie begonnen, wird nicht mehr abbestellt; der Abbestellteil wird ebenfalls verworfen.
            if self._bekannte_kennung(id_ab) is None and self._bekannte_kennung(id_be) is not None:
                self._ungesendet_verwerfen(id_ab)
                return fehler(HTTPStatus.CONFLICT, self.VERWORFEN_TEXT)
        status_ab, ab = self.bestellen(teile["abbestellen"])
        if status_ab not in (HTTPStatus.OK, HTTPStatus.CREATED, HTTPStatus.ACCEPTED):
            # Endgültig abgelehnt (etwa Seitenpause): Beide Teile sind ungesendet und werden gesperrt, damit eine Wiederholung derselben
            # Kennung nie nur abbestellt (Review PR #38). Ein gleichzeitig laufender Versuch bleibt unberührt.
            with self.schreib_sperre:
                for kennung in (id_ab, id_be):
                    self._ungesendet_verwerfen(kennung)
            return status_ab, ab
        if status_ab == HTTPStatus.ACCEPTED:  # derselbe Auftrag läuft schon in einer anderen Anfrage
            return antwort(HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": anfrage_id})
        # Ein schon gespeicherter Bestellteil wird immer zurückgegeben, auch nach einem späten Abbruch: Er ist bestätigt, und eine Meldung
        # „nicht gesendet“ wäre falsch (Review PR #38, Runde 8). bestellen sendet für ihn nie ein zweites Mal.
        be_gespeichert = bool(self.speicher.buchungen(id_be)) or self.speicher.bestellanfrage_laden(id_be) is not None
        if not ablauf.beides_weiter(ab) or (self._gestoppt(id_be) and not be_gespeichert):
            with self.schreib_sperre:
                self._ungesendet_verwerfen(id_be)
            abgebrochen = self._gestoppt(id_be)
            return antwort(status_ab, {"abbestellen": ab, "bestellen": None, "wiederholt": ab.get("wiederholt", False),
                                       "stopp": ablauf.BEIDES_ABGEBROCHEN if abgebrochen else ablauf.BEIDES_GESTOPPT,
                                       **({"abgebrochen": True} if abgebrochen else {})})
        status_be, be = self.bestellen(teile["bestellen"])
        if status_be == HTTPStatus.ACCEPTED:  # der Bestellteil läuft in einer anderen Anfrage: die Oberfläche liest beide nach
            return antwort(HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": anfrage_id})
        if status_be not in (HTTPStatus.OK, HTTPStatus.CREATED):
            with self.schreib_sperre:  # endgültig ungesendet: eine Wiederholung darf ihn nie nachholen
                self._ungesendet_verwerfen(id_be)
        abgebrochen = (self._gestoppt(id_be) and not be_gespeichert) or bool(ab.get("abgebrochen") or be.get("abgebrochen"))
        zusatz = {"abgebrochen": True} if abgebrochen else {}
        if status_be not in (HTTPStatus.OK, HTTPStatus.CREATED):
            stopp = ablauf.BEIDES_ABGEBROCHEN if be.get("abgebrochen") else \
                f"Das Bestellen wurde nicht gesendet: {be.get('fehler') or 'Der Auftrag läuft noch.'}"
            return antwort(status_ab, {"abbestellen": ab, "bestellen": None, "wiederholt": ab.get("wiederholt", False), "stopp": stopp,
                                       **zusatz})
        return antwort(max(status_ab, status_be), {"abbestellen": ab, "bestellen": be, **zusatz,
                                                   "wiederholt": ab.get("wiederholt", False) and be.get("wiederholt", False)})

    def _vorschau_passt(self, aktion, bestaetigt, paare, preise, konto, menues, menues_bestaetigt):
        """Unter der Schreibsperre: die aktuelle Vorschau und die Kontokennzeichen, wenn sie genau der bestätigten Vorschau entsprechen
        (Tage, Summe, Einzelpreise, Menüs, Konten), sonst (None, None)."""
        vorschau = ansicht.bestell_vorschau(self._daten_belegt(), paare, self.jetzt(), self.einstellungen, aktion, echt=True,
                                            frist_gemeldet=self.frist_gemeldet(), menues=menues or None,
                                            einordnen=self.bestell_einordnen())
        aktuelle_preise = {(k["kind"], t["datum"]): t["preis_cent"] for k in vorschau["kinder"] for t in k["tage"] if t["art"] == aktion}
        konten = self.speicher.mensamax_kennzeichen()
        # Das Menü je Tag gehört zur bestätigten Vorschau: gewähltes (beim Bestellen) bzw. gelesenes bestelltes Menü (beim Abbestellen).
        aktuelle_menues = {(k["kind"], t["datum"]): t["menue"] for k in vorschau["kinder"] for t in k["tage"]
                           if t["art"] == aktion and t.get("menue")}
        if (ansicht.bestell_auswahl(vorschau) != bestaetigt or aktuelle_preise != preise or aktuelle_menues != (menues_bestaetigt or {})
                or buchen_modul.konto_stand(konten, [k["kind"] for k in vorschau["kinder"]]) != konto):
            return None, None
        return vorschau, konten

    def _ungesendet_verwerfen(self, kennung: str) -> None:
        """Unter der Schreibsperre: verwirft eine Kennung, die nie gesendet hat und gerade in keinem Versuch läuft."""
        with self._laufend_sperre:
            if kennung in self._laufend:
                return
        if not self.speicher.buchungen(kennung) and self.speicher.bestellanfrage_laden(kennung) is None:
            self._verwerfen(kennung)

    def frist_gemeldet(self) -> frozenset[tuple[str, str]]:
        """(Kind, ISO-Datum), für die MensaMax beim Abbestellen nach der abgelaufenen Bestellfrist gefragt hat: Die Vorschau warnt
        dann auch ohne hinterlegte Bestellfrist und bietet „Trotzdem abbestellen“ an."""
        try:
            return self.speicher.frist_gemeldet(FRIST_NEIN_ANFANG)
        except sqlite3.Error:  # ohne lesbares Protokoll nur keine zusätzliche Warnung; die Prüfung beim Senden bleibt
            return frozenset()

    def _frueherer_auftrag(self, anfrage_id, versuch=None) -> tuple[HTTPStatus, dict] | None:
        """Antwort auf eine schon bekannte Kennung (sendet nie ein zweites Mal), sonst None."""
        if self.speicher.anfrage_verworfen(anfrage_id):
            raise AuftragVerworfen(anfrage_id)
        if (not self.ist_erster_versuch(anfrage_id, versuch)) if versuch is not None else self.auftrag_versuche(anfrage_id) > 1:
            return antwort(HTTPStatus.ACCEPTED, {"status": "laeuft", "anfrage_id": anfrage_id})
        if self.speicher.buchungen(anfrage_id) or self.speicher.bestellanfrage_laden(anfrage_id) is not None:
            return antwort(HTTPStatus.OK, {**self.buchung_ergebnis(anfrage_id), "wiederholt": True})
        return None

    def _bestellen_echt(self, anfrage_id, aktion, bestaetigt, paare, preise, konto, versuch,
                        trotz_frist: frozenset = frozenset(), menues: dict | None = None,
                        menues_bestaetigt: dict | None = None, belegt: bool = False) -> tuple[HTTPStatus, dict]:
        """belegt: Der Aufrufer hält den Browser schon (Lesen vor dem Bestellen); dann ohne zweites Belegen."""
        with self.schreib_sperre:
            beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
        if beantwortet:
            return beantwortet
        # Ab hier führt nur dieser (erste) Versuch aus. Jede Ablehnung ohne Versand ist endgültig: Die Kennung wird noch während dieses
        # Versuchs verworfen, damit eine verspätete oder parallele Kopie nie ohne neue Bestätigung sendet (Review PR #38, Runde 5).
        status, daten = self._bestellen_erster_versuch(anfrage_id, aktion, bestaetigt, paare, preise, konto, versuch, trotz_frist,
                                                       menues, menues_bestaetigt, belegt)
        if 400 <= status < 500:
            self._ungesendet_endgueltig(anfrage_id)
        return status, daten

    def _bestellen_erster_versuch(self, anfrage_id, aktion, bestaetigt, paare, preise, konto, versuch, trotz_frist, menues,
                                  menues_bestaetigt, belegt) -> tuple[HTTPStatus, dict]:
        try:
            abruf_modul.playwright_pruefen()
            geheim = self.geheim()
            with nullcontext() if belegt else self._browser_an_der_reihe(anfrage_id, preise if aktion == "bestellen" else None):
                with self.schreib_sperre:
                    beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
                    if beantwortet:
                        return beantwortet
                    if self._gestoppt(anfrage_id):  # vor dem ersten Klick abgebrochen: nichts senden, nie nachholen
                        self._verwerfen(anfrage_id)
                        return antwort(HTTPStatus.CONFLICT, {"fehler": ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True})
                    pause = automatik_modul.pause_grund(self.speicher)
                    if pause:
                        return fehler(HTTPStatus.CONFLICT, f"{pause} Es wurde nichts gesendet.")
                    anbieter = self.speicher.anbieter_parameter()  # dieselbe Konfiguration für Planung, Kennzeichen und Browser
                    vorschau, konten = self._vorschau_passt(aktion, bestaetigt, paare, preise, konto, menues, menues_bestaetigt)
                    if vorschau is None:  # endgültig: eine verspätete Kopie derselben Kennung sendet nie (Review PR #38, Runde 3)
                        self._verwerfen(anfrage_id)
                        return fehler(HTTPStatus.CONFLICT, STAND_GEAENDERT)
                    with self.speicher.eine_transaktion():
                        if self.speicher.anfrage_verworfen(anfrage_id):
                            raise AuftragVerworfen(anfrage_id)
                        ergebnis, senden = buchen_modul.planen(self.speicher, anfrage_id, aktion, vorschau, bestaetigt[0], self.jetzt(), konten)
                        # Tage, die die Vorschau kannte, aber nicht sendete (schon bestellt, bereits unbestellt, kein Essen), stehen mit Grund im Ergebnis
                        ergebnis["uebersprungen"] = automatik_modul.ergebnis_zusatz(vorschau, ergebnis)["uebersprungen"]
                        if not senden:
                            self.speicher.bestellanfrage_ersetzen(anfrage_id, ergebnis, self.jetzt())
                if senden:  # ohne Schreibsperre: der Browserlauf dauert
                    ergebnis = buchen_modul.ausfuehren(
                        self.speicher, geheim, anfrage_id, aktion, ergebnis, senden, self.jetzt, self.kanal,
                        self.buchen_fn or mensamax.buchen,
                        lambda kind, tag: self._vor_klick_manuell(aktion, kind, tag, anbieter, anfrage_id), sperre=self.schreib_sperre,
                        anbieter=anbieter, trotz_frist=trotz_frist)
        except buchen_modul.BuchungAbgelehnt as problem:
            return fehler(HTTPStatus.CONFLICT, f"{problem} Es wurde nichts gesendet.")
        except (abruf_modul.AbrufFehler, GeheimFehler) as problem:
            return fehler(HTTPStatus.CONFLICT, f"{problem} Es wurde nichts gesendet.")
        except WarteschlangeVoll as problem:
            return fehler(HTTPStatus.CONFLICT, str(problem))
        except Belegt:
            return fehler(HTTPStatus.CONFLICT, "Ein anderer MensaMax-Abruf läuft gerade. Es wurde nichts gesendet. Bitte kurz warten.")
        return antwort(HTTPStatus.CREATED, {**self._einordnen(anfrage_id, ergebnis), "wiederholt": False,
                                            **({"abgebrochen": True} if self._gestoppt(anfrage_id) else {})})

    def _vor_klick_manuell(self, aktion: str, kind: str, tag: date, anbieter: dict | None = None,
                           anfrage_id: str | None = None) -> str | None:
        """Unmittelbar vor jedem Klick: Abbruch auf Wunsch, Anbieter, Frist, Pause und (nur beim Bestellen) der aktuelle Plan des Kindes
        (vor_klick_plan). Läuft unter der Schreibsperre: Eine gleichzeitig gespeicherte Änderung des Plans wirkt entweder vor dem Klick
        oder danach."""
        if anfrage_id is not None and self._gestoppt(anfrage_id):
            return ablauf.ABGEBROCHEN_GRUND
        if anbieter is not None and self._anbieter_geaendert(anbieter, kind):
            return ANBIETER_GEAENDERT
        grund = buchen_modul.frist_grund(self.einstellungen, aktion, tag, self.jetzt())
        if grund:
            return grund
        if automatik_modul.pause_grund(self.speicher):  # der Seitencheck stoppt alle Klicks, auch Abbestellungen
            return "Die Mensahaus-Seite hat sich geändert – nichts gesendet."
        if aktion != "bestellen":
            return None
        return self.vor_klick_plan(kind, tag)

    @contextmanager
    def browser_belegen(self):
        """Ein Browserlauf gleichzeitig: Läuft schon einer, gibt es sofort eine Meldung statt einer Wartezeit."""
        if not self.browser_sperre.acquire(blocking=False):
            raise Belegt()
        try:
            yield
        finally:
            self.browser_sperre.release()

