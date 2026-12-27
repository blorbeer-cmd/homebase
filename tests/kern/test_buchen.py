# Herkunft: homebase tests/test_buchen.py @ 7183be85ea73ad5f394b61692d779ea577dc9793: Funktion auswertung und Klasse Anbieter (simulierter MensaMax-Dienst)
# Neu für LunchLoop: Tests von Planen, Ausführen und Klären ohne Server, mit zwei erfundenen Kindern gegen den Simulator.
"""Buchungsweg: Vorschau, Planen, Senden, erneut Lesen und Klären. Mensamax wird simuliert (Anbieter), nie angesprochen."""

import contextlib
import sqlite3
import sys
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from .app import Speicher, abruf, anbieter as anbieter_modul, automatik, kind_speichern, mensamax, regeln, seitencheck
from .app import buchungen as buchen, vorschau as ansicht
from .hilfen import MensaMaxKonto

from .hilfen import JETZT, speicher_mit_zwei_kindern, woche, woche_geschlossen, zelle

FREITAG, MONTAG, DIENSTAG = date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)
EINST = regeln.Einstellungen()


def auswertung(start: date, bestellt: set, preise: dict | None = None, kind: str = "anna", zeilen: dict | None = None,
               gewaehlt: dict | None = None, menue: str = mensamax.MENUE, ohne_standard: frozenset | set = frozenset(),
               fremd_markiert: frozenset | set = frozenset()) -> dict:
    """Wochenseite eines Kindes als Auswertung: Montag bis Freitag mit Menü, bestellte Tage markiert.

    zeilen: weitere Menüzeilen, die MensaMax jeden Tag anbietet (Name -> (Gericht, Preis in Cent oder None für den Tagespreis));
    gewaehlt: (Kind, Tag) -> Name des bestellten Menüs (sonst das Menü des Kindes); menue: Menüzeile des Kindes; ohne_standard: Tage, an denen das Menü des Kindes fehlt (nur die weiteren Zeilen);
    fremd_markiert: (Tag, Menüname) mit unbekannter Markierung der Zelle."""
    zellen = []
    for i in range(5):
        tag = start + timedelta(days=i)
        tagespreis = (preise or {}).get(tag, 380)
        alle = {**({} if tag in ohne_standard else {menue: ("Nudeln", tagespreis)}), **{n: (g, tagespreis if p is None else p) for n, (g, p) in (zeilen or {}).items()}}
        bestellt_name = (gewaehlt or {}).get((kind, tag), menue)
        for nr, (name, (gericht, preis)) in enumerate(alle.items()):
            ausgewaehlt = (kind, tag) in bestellt and name == bestellt_name
            klassen = ("speiseplan-menue", "tdselected") if ausgewaehlt else ("speiseplan-menue",)
            if (tag, name) in fremd_markiert:
                klassen += ("tdwarnung",)
            zellen.append(zelle(tag, i * 10 + nr + 1, kategorie=name, klassen=klassen, text=(gericht,), preis="" if preis is None else f"{preis // 100},{preis % 100:02d} €"))
    if all(start + timedelta(days=i) in ohne_standard for i in range(5)):
        # Standardzeile sichtbar, aber die ganze Woche „Keine Ausgabe“; nur die weiteren Zeilen haben Zellen
        return mensamax.woche_auswerten({**woche_geschlossen(start, tage=5), "items": zellen, "zeilen": [menue, *(zeilen or {})]}, start, menue)
    return mensamax.woche_auswerten(woche(*zellen), start, menue)


class Anbieter:
    """Simulierter MensaMax-Dienst: ersetzt `mensamax.buchen` (Bestellen) und `mensamax.lesen` (Nachlesen).

    Kennt je Kind und Tag, ob bestellt ist. Verhalten wie der Portalcode: prüft Ausgangszustand und Preis, ruft vor dem Senden
    `vor_senden` auf und liest danach die Woche erneut."""

    def __init__(self):
        self.bestellt: set[tuple[str, date]] = set()
        self.preise: dict[date, int] = {}
        self.ablehnen: set[tuple[str, date]] = set()  # MensaMax führt den Klick nicht aus (z. B. Frist, Guthaben)
        self.seitenfehler: str | None = None  # unbekannter Seitenaufbau vor dem Senden
        self.seitenfehler_kinder: set[str] = set()  # dasselbe ab diesem Kind: wie mensamax.buchen stoppt es auch alle weiteren Kinder
        self.anmeldefehler_kinder: set[str] = set()  # Anmeldung nur dieses Kindes scheitert (kein Seitenfehler): die anderen laufen weiter
        self.nach_senden_defekt: set[tuple[str, date]] = set()  # Wochenseite danach nicht lesbar (Tag des Kindes)
        self.absturz_nach_senden: bool = False  # Prozess/Verbindung bricht nach "gesendet" ab
        self.aufrufe: list[dict] = []
        self.gesendet: list[tuple[str, date, str]] = []
        self.lesen_aufrufe: list[list[date]] = []
        self.lesen_fehler: str | None = None
        self.nebenwirkung: set[tuple[str, date]] = set()  # Klick ändert auch andere Tage: Ergebnis "unklar" mit Warnung (manuell)
        self.vor_hook = None  # optional: wird unmittelbar vor dem Speichern von "gesendet" gerufen (Kind, Tag)
        self.nach_woche = None  # optional: wenn eine Woche gesendet oder gelesen und der Zwischenstand gemeldet ist (Kind, Montag)
        self.beim_klick = None  # optional: nach dem Speichern von "gesendet", unmittelbar vor dem Klick (Kind, Tag)
        self.frist_meldung: set[tuple[str, date]] = set()  # Stornieren nur nach „Ja“ auf die Fristmeldung (trotz_frist, aus homebase)
        self.trotz: list[list[date]] = []  # trotz_frist (Tage) je Aufruf
        self.menue_je_kind: dict[str, str] = {}  # leer: jede Menüzeile passt; sonst die einzige Zeile, die MensaMax für dieses Kind hat
        self.menue_gesendet: dict[tuple[str, date], str] = {}  # Menüzeile, aus der gesendet wurde (Kind, Tag)
        self.zeilen: dict[str, tuple[str, int | None]] = {}  # weitere Menüzeilen, die jeden Tag angeboten werden (siehe auswertung)
        self.bestellt_menue: dict[tuple[str, date], str] = {}  # bestelltes Menü (Kind, Tag); ohne Eintrag das Menü des Kindes
        self.fremd_markiert: set[tuple[date, str]] = set()  # (Tag, Menü) mit unbekannter Markierung der Zelle
        self.ohne_standard: set[date] = set()  # Tage, an denen MensaMax das Menü des Kindes nicht anbietet (nur die weiteren Zeilen)

    def _zeile_fehlt(self, kind: str, menue) -> bool:
        """Wie das Portal: Hat die Seite die gewünschte Menüzeile nicht, wird nicht gelesen und nichts gesendet."""
        return bool(self.menue_je_kind) and self.menue_je_kind.get(kind, mensamax.MENUE) != mensamax.menue_von(menue if menue is not None else mensamax.MENUE, kind)

    def __call__(self, konten, geheim_, auftraege, aktion, vor_senden, kanal=None, klick_sperre=None, start_url=None, menue=None,
                 trotz_frist=frozenset(), menue_je_tag=None, preis_offen=False, nach_woche=None):
        self.aufrufe.append({"aktion": aktion, "auftraege": auftraege, "start_url": start_url, "menue": menue, "menue_je_tag": menue_je_tag,
                             "preis_offen": preis_offen})
        self.trotz.append(sorted(trotz_frist))
        frist_nein: set[tuple[str, date]] = set()
        ergebnis = {}
        seitenstopp = None  # wie mensamax.buchen: eine geänderte Seite stoppt auch alle weiteren Wochen und Kinder
        for konto in konten:
            je_woche = {}
            ergebnis[konto.kind] = {"wochen": je_woche}
            if konto.kind in self.seitenfehler_kinder and not seitenstopp:
                seitenstopp = f"{self.seitenfehler or 'Unbekannter Seitenaufbau.'} Nichts gesendet."
            for montag, tage in auftraege[konto.kind].items():
                if konto.kind in self.anmeldefehler_kinder:
                    je_woche[montag] = "Anmeldung bei MensaMax fehlgeschlagen. Nichts gesendet."
                    continue
                if self._zeile_fehlt(konto.kind, menue):
                    je_woche[montag] = "Menüzeile im Speiseplan nicht erkennbar. Nichts gesendet."
                    continue
                if self.seitenfehler or seitenstopp:
                    je_woche[montag] = seitenstopp or f"{self.seitenfehler} Nichts gesendet."
                    continue
                ziel_bestellt = aktion == "bestellen"
                ergebnis_tage, gesendet = {}, []
                eigenes = mensamax.menue_von(menue if menue is not None else mensamax.MENUE, konto.kind)
                for tag, preis in sorted(tage.items()):
                    schluessel = (konto.kind, tag)
                    bestellt = schluessel in self.bestellt
                    menue_tag = (menue_je_tag or {}).get(konto.kind, {}).get(tag, eigenes)
                    tagespreis = self.preise.get(tag, 380)
                    aktuell_preis = tagespreis if menue_tag == eigenes else (self.zeilen[menue_tag][1] if menue_tag in self.zeilen and self.zeilen[menue_tag][1] is not None else tagespreis)
                    if bestellt == ziel_bestellt:
                        ergebnis_tage[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht", "grund": mensamax.SCHON_BESTELLT if ziel_bestellt else "MensaMax zeigt schon den Zielzustand – nichts gesendet."}
                    elif (menue_tag != eigenes and menue_tag not in self.zeilen) or (menue_tag == eigenes and tag in self.ohne_standard):
                        ergebnis_tage[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht", "grund": f"MensaMax bietet „{menue_tag}“ nicht an – nichts gesendet."}
                    elif not ziel_bestellt and self.bestellt_menue.get(schluessel, eigenes) != menue_tag:
                        ergebnis_tage[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht", "grund": "Ein anderes Menü ist bestellt – nichts gesendet."}
                    elif aktuell_preis != preis and not (preis_offen and ziel_bestellt):
                        ergebnis_tage[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht",
                                              "grund": "Der Preis hat sich seit der Vorschau geändert – nichts gesendet."}
                    else:
                        if self.vor_hook:
                            self.vor_hook(konto.kind, tag)
                        # wie Portal.buchen_woche: klick_sperre umschließt Prüfung, Speichern von „gesendet“ und den Klick
                        with klick_sperre if klick_sperre is not None else contextlib.nullcontext():
                            try:  # Scheitert das Speichern des Zustands, wird nicht gesendet
                                vor_senden(konto.kind, tag, *((aktuell_preis,) if preis_offen and ziel_bestellt else ()))
                            except mensamax.NichtSenden as grund:
                                ergebnis_tage[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht", "grund": str(grund)}
                                continue
                            except Exception:  # noqa: BLE001
                                ergebnis_tage[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht",
                                                      "grund": "Der Auftrag konnte nicht gespeichert werden – nichts gesendet."}
                                continue
                            if self.beim_klick:
                                self.beim_klick(konto.kind, tag)
                            self.gesendet.append((konto.kind, tag, aktion))
                            self.menue_gesendet[(konto.kind, tag)] = menue_tag
                            gesendet.append(tag)
                            if self.absturz_nach_senden:
                                raise ConnectionResetError("Verbindung abgebrochen")
                            if schluessel in self.frist_meldung and not (tag in trotz_frist and aktion == "abbestellen"):
                                frist_nein.add(schluessel)  # wie das Portal: Meldung mit „Nein“ geschlossen
                            elif schluessel not in self.ablehnen:
                                (self.bestellt.add if ziel_bestellt else self.bestellt.discard)(schluessel)
                                if ziel_bestellt:
                                    self.bestellt_menue[schluessel] = menue_tag
                                else:
                                    self.bestellt_menue.pop(schluessel, None)
                        ergebnis_tage[tag] = {"gesendet": True, "ergebnis": "unklar", "grund": "Nach dem Senden nicht bestätigt.",
                                              **({"preis_cent": aktuell_preis} if preis_offen and ziel_bestellt else {})}
                woche_ = auswertung(montag, self.bestellt, self.preise, konto.kind, self.zeilen, self.bestellt_menue, eigenes, self.ohne_standard,
                                    self.fremd_markiert)
                for tag in gesendet:
                    if (konto.kind, tag) in self.nach_senden_defekt:
                        woche_ = "MensaMax nach dem Senden nicht lesbar."
                        ergebnis_tage[tag]["grund"] = "Nach dem Senden war die Seite nicht lesbar – bitte in MensaMax prüfen."
                    else:
                        gebucht = ((konto.kind, tag) in self.bestellt) == ziel_bestellt
                        ergebnis_tage[tag].update(ergebnis="bestaetigt" if gebucht else "nicht_gebucht",
                                                  grund=None if gebucht else mensamax.FRIST_NEIN if (konto.kind, tag) in frist_nein
                                                  else "MensaMax zeigt nach dem Senden keine Änderung.")
                        if (konto.kind, tag) in self.nebenwirkung:
                            ergebnis_tage[tag].update(ergebnis="unklar", manuell=True,
                                                      grund="In MensaMax haben sich auch nicht gesendete Tage geändert (08.12.) – bitte dort prüfen.")
                je_woche[montag] = {"woche": woche_, "tage": ergebnis_tage}
                if nach_woche:
                    nach_woche(konto.kind, montag, je_woche[montag])
                if self.nach_woche:
                    self.nach_woche(konto.kind, montag)
        return ergebnis

    def lesen(self, konten, geheim_, wochen, kanal=None, fortschritt=None, abbruch=None, start_url=None, menue=None, aktionen_suchen=False, nach_woche=None):
        """Ersatz für mensamax.lesen: liest den Stand dieses Anbieters."""
        self.lesen_aufrufe.append(list(wochen))
        self.menue_gelesen = {k.kind: mensamax.menue_von(menue if menue is not None else mensamax.MENUE, k.kind) for k in konten}
        ergebnis = {}
        for nr, k in enumerate(konten, 1):
            je_woche = {}
            for woche_nr, w in enumerate(wochen, 1):
                if abbruch and abbruch():
                    break
                if fortschritt:
                    fortschritt(nr, len(konten), woche_nr, len(wochen))
                je_woche[w] = ("Menüzeile im Speiseplan nicht erkennbar." if self._zeile_fehlt(k.kind, menue)
                               else self.lesen_fehler or auswertung(w, self.bestellt, self.preise, k.kind, self.zeilen, self.bestellt_menue,
                                                                    self.menue_gelesen[k.kind], self.ohne_standard, self.fremd_markiert))
                if nach_woche and isinstance(je_woche[w], dict):
                    nach_woche(k.kind, w, je_woche[w])
                if self.nach_woche:
                    self.nach_woche(k.kind, w)
            if je_woche or not (abbruch and abbruch()):
                ergebnis[k.kind] = {"wochen": je_woche}
        return ergebnis


class BuchenBasis(unittest.TestCase):
    def setUp(self):
        self.speicher, self.geheim = speicher_mit_zwei_kindern(self)
        self.anbieter = Anbieter()
        self.jetzt = JETZT
        patcher = patch.object(mensamax, "lesen", self.anbieter.lesen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.nummer = 0

    def jetzt_fn(self):
        return self.jetzt

    def abrufen(self, wochen=None):
        meldungen = abruf.mensamax_abrufen(self.speicher, self.geheim, self.jetzt, None, wochen or [mensamax.montag(FREITAG), MONTAG])
        return meldungen

    def vorschau(self, paare, aktion="bestellen", einst=EINST):
        return ansicht.bestell_vorschau(self.speicher.daten(), paare, self.jetzt, einst, aktion)

    def senden(self, *paare, aktion="bestellen", frist_fn=None, nur=None):
        """Der Weg der Oberfläche: Vorschau, Planen (Aktionsprotokoll), Senden, Nachlesen. Zurück: (Kennung, Ergebnis)."""
        self.nummer += 1
        kennung = f"auftrag-{self.nummer:04d}"
        vorschau = self.vorschau(list(paare), aktion)
        auswahl = ansicht.bestell_auswahl(vorschau)[0] if nur is None else nur
        ergebnis, senden = buchen.planen(self.speicher, kennung, aktion, vorschau, auswahl, self.jetzt, self.speicher.mensamax_kennzeichen())
        if senden:
            ergebnis = buchen.ausfuehren(self.speicher, self.geheim, kennung, aktion, ergebnis, senden, self.jetzt_fn, None,
                                         self.anbieter, frist_fn)
        return kennung, ergebnis

    def zustaende(self):
        return {(b["kind"], b["datum"]): b["zustand"] for b in self.speicher.buchungen()}


class Normalfall(BuchenBasis):
    def test_speicherfehler_im_letzten_teil_behaelt_bestaetigte_essen(self):
        wochen = [MONTAG + timedelta(weeks=i) for i in range(5)]
        self.abrufen(wochen)
        paare = [(kind, w + timedelta(days=t)) for w in wochen for t in range(5) for kind in ("anna", "ben")][:41]
        original = Speicher.bestellanfrage_ersetzen

        def speichern(*args, **kwargs):
            if len(self.anbieter.aufrufe) == 2:
                raise sqlite3.OperationalError("disk full")
            return original(*args, **kwargs)

        with patch.object(Speicher, "bestellanfrage_ersetzen", speichern):
            _, e = self.senden(*paare)
        self.assertEqual((len(e["gebucht"]), len(e["unklar"]), e["summe_cent"]), (40, 1, 15200))
        self.assertEqual({(z["kind"], z["datum"]) for z in e["gebucht"] + e["unklar"]},
                         {(k, t.isoformat()) for k, t in paare})

    def test_fehler_beim_41_essen_behaelt_bestaetigungen_und_stoppt_letzten_block(self):
        # Aus homebase PR #57: Bricht die Verbindung beim ersten Essen des zweiten Browserlaufs ab, bleiben die 40 bestätigten Essen
        # samt Kosten im Ergebnis; der Rest dieses Laufs wird nicht mehr gesendet.
        wochen = [MONTAG + timedelta(weeks=i) for i in range(9)]
        self.abrufen(wochen)
        paare = [(kind, w + timedelta(days=t)) for kind in ("anna", "ben") for w in wochen for t in range(5)]

        def unterbrechen(kind, tag):
            if len(self.anbieter.gesendet) == 40:
                self.anbieter.absturz_nach_senden = True

        self.anbieter.beim_klick = unterbrechen
        _, e = self.senden(*paare)
        self.assertEqual((len(e["gebucht"]), len(e["unklar"]), len(e["nicht_gebucht"])), (40, 1, 49))
        self.assertEqual(e["summe_cent"], 40 * 380)
        self.assertEqual(len(self.anbieter.aufrufe), 2)

    def test_grosser_auftrag_wiederholt_sendet_nichts(self):
        # Aus homebase PR #57: 50 Essen laufen unter einer Kennung in zwei Browserläufen; dieselbe Kennung noch einmal sendet nichts.
        wochen = [MONTAG + timedelta(weeks=i) for i in range(5)]
        self.abrufen(wochen)
        paare = [(kind, w + timedelta(days=t)) for kind in ("anna", "ben") for w in wochen for t in range(5)]
        vorschau = self.vorschau(paare)
        auswahl = ansicht.bestell_auswahl(vorschau)[0]
        konten = self.speicher.mensamax_kennzeichen()
        ergebnis, senden = buchen.planen(self.speicher, "gross-0001", "bestellen", vorschau, auswahl, self.jetzt, konten)
        e = buchen.ausfuehren(self.speicher, self.geheim, "gross-0001", "bestellen", ergebnis, senden, self.jetzt_fn, None, self.anbieter)
        self.assertEqual((len(e["gebucht"]), e["summe_cent"], len(self.anbieter.aufrufe)), (50, 50 * 380, 2))
        with self.assertRaisesRegex(buchen.BuchungAbgelehnt, "schon verwendet"):
            buchen.planen(self.speicher, "gross-0001", "bestellen", vorschau, auswahl, self.jetzt, konten)
        self.assertEqual((len(self.anbieter.gesendet), len(self.anbieter.aufrufe)), (50, 2))
        self.assertEqual(buchen.fortschritt(self.speicher, "gross-0001"), {"gesamt": 50, "bearbeitet": 50, "abgeschlossen": 50})

    def test_drei_bloecke_eine_kennung(self):
        wochen = [MONTAG + timedelta(weeks=i) for i in range(12)]
        self.abrufen(wochen)
        paare = [(kind, w + timedelta(days=t)) for kind in ("anna", "ben") for w in wochen for t in range(5)]
        for aktion in ("bestellen", "abbestellen"):
            kennung, e = self.senden(*paare, aktion=aktion)
            self.assertEqual((len(e["gebucht"]), e["summe_cent"]), (120, 120 * 380))
            self.assertEqual(buchen.fortschritt(self.speicher, kennung), {"gesamt": 120, "bearbeitet": 120, "abgeschlossen": 120})
        self.assertEqual(len(self.anbieter.aufrufe), 6)
        self.assertEqual(len(set(self.anbieter.gesendet)), 240)

    def test_unklarer_erster_block_stoppt_den_rest(self):
        wochen = [MONTAG + timedelta(weeks=i) for i in range(5)]
        self.abrufen(wochen)
        self.anbieter.absturz_nach_senden = True
        _, e = self.senden(*[(kind, w + timedelta(days=t)) for kind in ("anna", "ben") for w in wochen for t in range(5)])
        self.assertEqual(len(self.anbieter.aufrufe), 1)
        self.assertEqual((len(e["unklar"]), len(e["nicht_gebucht"])), (1, 49))
        self.assertEqual(sum("vorherige Teil" in z["grund"] for z in e["nicht_gebucht"]), 10)

    def test_bestellt_nur_das_gewaehlte_kind_und_den_gewaehlten_tag(self):
        self.abrufen()
        _, ergebnis = self.senden(("anna", MONTAG))
        self.assertEqual([(g["kind"], g["datum"]) for g in ergebnis["gebucht"]], [("anna", "2026-12-07")])
        self.assertEqual((ergebnis["summe_cent"], ergebnis["unklar"], ergebnis["nicht_gebucht"]), (380, [], []))
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})  # Ben und der Dienstag bleiben unberührt
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "bestaetigt"})

    def test_zwei_kinder_mehrere_tage_in_einem_auftrag(self):
        self.abrufen()
        _, ergebnis = self.senden(("anna", MONTAG), ("anna", DIENSTAG), ("ben", MONTAG))
        self.assertEqual(len(ergebnis["gebucht"]), 3)
        self.assertEqual(ergebnis["summe_cent"], 3 * 380)
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG), ("anna", DIENSTAG), ("ben", MONTAG)})
        self.assertEqual(set(self.zustaende().values()), {"bestaetigt"})

    def test_abbestellen_nur_das_gewaehlte_kind(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.abrufen()
        _, ergebnis = self.senden(("anna", MONTAG), aktion="abbestellen")
        self.assertEqual([g["kind"] for g in ergebnis["gebucht"]], ["anna"])
        self.assertEqual(self.anbieter.bestellt, {("ben", MONTAG)})

    def test_adresse_und_menue_aus_den_einstellungen_gehen_an_den_dienst(self):
        self.abrufen()
        anbieter = {"start_url": anbieter_modul.START_URL, "menue": "Mittag Kita"}
        kennung = "auftrag-menue"
        vorschau = self.vorschau([("anna", MONTAG)])
        ergebnis, senden = buchen.planen(self.speicher, kennung, "bestellen", vorschau, ansicht.bestell_auswahl(vorschau)[0], self.jetzt,
                                         self.speicher.mensamax_kennzeichen())
        buchen.ausfuehren(self.speicher, self.geheim, kennung, "bestellen", ergebnis, senden, self.jetzt_fn, None, self.anbieter,
                          anbieter=anbieter)
        self.assertEqual((self.anbieter.aufrufe[-1]["start_url"], self.anbieter.aufrufe[-1]["menue"]),
                         ("https://mensahaus.de/Login.aspx", "Mittag Kita"))

    def test_nicht_gewaehlter_wochentag_wird_nie_bestellt(self):
        kind_speichern(self.speicher, "anna", "Anna", MensaMaxKonto("anna", "Testprojekt", "Kita-Sonnenschein", "anna-test"),
                                     ("mo", "mi"))
        self.abrufen()
        vorschau = self.vorschau([("anna", MONTAG), ("anna", DIENSTAG)])
        tage = {t["datum"]: t for t in vorschau["kinder"][0]["tage"]}
        self.assertEqual((tage["2026-12-07"]["art"], tage["2026-12-08"]["art"]), ("bestellen", "ausgelassen"))
        self.assertEqual(vorschau["anzahl"], 1)


class Zwischenstand(BuchenBasis):
    """Jede fertige Woche gilt sofort, während die übrigen noch laufen (Kern 1.20.0, Wunsch des Nutzers vom 27.12.2026)."""
    ZWEITE = MONTAG + timedelta(weeks=1)

    def stand(self, kind, tag):
        eintrag = regeln.essen_eintrag(self.speicher.daten(), kind, tag)
        return None if eintrag is None or eintrag.get("abruf_fehler") else eintrag["status"]

    def guthaben(self):
        return {g["kind"]: g["betrag_cent"] for g in self.speicher.daten()["essen"]["guthaben"]}

    def test_abruf_speichert_jede_gelesene_woche_sofort_und_guthaben_erst_am_ende(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        staende = []
        self.anbieter.nach_woche = lambda kind, woche: staende.append((kind, [self.stand(k, w) for k in ("anna", "ben") for w in (MONTAG, self.ZWEITE)],
                                                                       self.guthaben(), len(self.speicher.protokoll())))
        self.assertEqual(len(self.abrufen([MONTAG, self.ZWEITE])), 4)
        B, N = regeln.BESTELLT, regeln.NICHT_BESTELLT
        self.assertEqual([s[1] for s in staende], [[B, None, None, None], [B, N, None, None], [B, N, N, None], [B, N, N, N]])
        self.assertTrue(all(s[2] == {} and s[3] == 0 for s in staende))  # Guthaben und Protokoll einmal, am Ende
        self.assertEqual(set(self.guthaben()), {"anna", "ben"})
        self.assertEqual(len(self.speicher.protokoll()), 4)

    def test_browser_faellt_beim_abruf_aus_gelesene_wochen_bleiben(self):
        for abgebrochen in (False, True):
            with self.subTest(abgebrochen=abgebrochen):
                self.anbieter.nach_woche = None
                self.abrufen([MONTAG, self.ZWEITE])  # bisheriger Stand
                self.jetzt += timedelta(minutes=5)
                self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
                ende = []

                def ausfall(kind, woche):
                    ende.append(kind)
                    raise ConnectionResetError
                self.anbieter.nach_woche = ausfall
                self.speicher.seitencheck_setzen(seitencheck.meldung([seitencheck.AKTIONEN]), self.jetzt)
                meldungen = abruf.mensamax_abrufen(self.speicher, self.geheim, self.jetzt, None, [MONTAG, self.ZWEITE], abbruch=lambda: abgebrochen and bool(ende))
                self.assertEqual(self.stand("anna", MONTAG), regeln.BESTELLT)
                for kind, tag in (("anna", self.ZWEITE), ("ben", MONTAG)):  # nie gelesen: unbekannt, nach einem Abbruch der bisherige Stand
                    self.assertEqual(self.stand(kind, tag), regeln.NICHT_BESTELLT if abgebrochen else None)
                self.assertEqual(len(meldungen), 1 if abgebrochen else 4)
                self.assertIsNotNone(automatik.pause_grund(self.speicher))  # über Ben sagt der Abruf nichts: die Pause bleibt
                self.anbieter.bestellt = set()
                self.speicher.seitencheck_setzen(None, self.jetzt)
                self.jetzt += timedelta(minutes=5)

    def test_ausfall_beim_abruf_hebt_keine_pause_auf(self):
        def ausfall(kind, woche):
            raise ConnectionResetError
        self.speicher.seitencheck_setzen(seitencheck.meldung(["Speiseplan-Tabelle"]), self.jetzt)
        self.anbieter.nach_woche = ausfall
        self.abrufen([MONTAG, self.ZWEITE])
        self.assertEqual(self.stand("anna", MONTAG), regeln.NICHT_BESTELLT)  # gelesen und gespeichert
        self.assertIn("Speiseplan-Tabelle", automatik.pause_grund(self.speicher))
        self.anbieter.nach_woche = None
        self.abrufen([MONTAG, self.ZWEITE])  # der nächste vollständige Abruf hebt sie auf
        self.assertIsNone(automatik.pause_grund(self.speicher))

    def test_bestellte_woche_ohne_lesbares_guthaben_wartet_auf_das_ende(self):
        self.abrufen([MONTAG, self.ZWEITE])
        paare = [("anna", MONTAG), ("ben", MONTAG)]
        for aktion, erwartet in (("bestellen", ["gesendet", "gesendet"]), ("abbestellen", ["bestaetigt", "bestaetigt"])):
            with self.subTest(aktion=aktion):
                self.jetzt += timedelta(minutes=5)
                staende = []
                self.anbieter.nach_woche = lambda kind, woche: staende.append(self.zustaende()[(kind, woche.isoformat())])
                with self.ohne_guthaben(*paare):
                    _, ergebnis = self.senden(*paare, aktion=aktion)
                self.assertEqual(staende, erwartet)  # sonst wären die Kosten weder abgebucht noch vorgemerkt
                self.assertEqual(len(ergebnis["gebucht"]), 2)

    def ohne_guthaben(self, *ohne):
        """Das Guthaben dieser (Kind, Montag) ist nicht lesbar, sonst 10,00 € weniger 3,80 € je Bestellung des Kindes."""
        original = auswertung

        def lesen(start, bestellt, preise=None, kind="anna", *rest):
            cent = None if (kind, start) in ohne else 1000 - 380 * sum(k == kind for k, _ in bestellt)
            return {**original(start, bestellt, preise, kind, *rest), "guthaben_cent": cent}
        return patch.object(sys.modules[__name__], "auswertung", lesen)

    def test_wieder_lesbares_guthaben_schliesst_auch_die_woche_davor_ab(self):
        # Review PR #70: Das zweite Guthaben enthält schon beide Abbuchungen; die erste Woche darf dann nicht mehr vorgemerkt sein.
        paare = [("anna", MONTAG), ("anna", self.ZWEITE), ("ben", MONTAG)]
        staende = []

        def fertig(kind, woche):
            z = self.zustaende()
            offen = sum(z[(k, t.isoformat())] in ("geplant", "gesendet") for k, t in paare if k == "anna")
            staende.append((z[("anna", MONTAG.isoformat())], self.guthaben()["anna"] - 380 * offen))
        with self.ohne_guthaben(("anna", MONTAG)):
            self.abrufen([MONTAG, self.ZWEITE])
            self.anbieter.nach_woche = fertig
            _, ergebnis = self.senden(*paare)
        self.assertEqual(staende, [("gesendet", 240), ("bestaetigt", 240), ("bestaetigt", 240)])  # verfügbar bleibt durchgehend 2,40 €
        self.assertEqual(len(ergebnis["gebucht"]), 3)
        zeilen = [p["ziel"] for p in self.speicher.protokoll(200) if p["quelle"] == "mensamax-buchen"]
        self.assertEqual(len(zeilen), 3)

    def test_nachgelesene_woche_ohne_guthaben_ueberlebt_den_ausfall(self):
        def ausfall(kind, woche):
            raise ConnectionResetError
        with self.ohne_guthaben(("anna", MONTAG)):
            self.abrufen([MONTAG])
            self.anbieter.nach_woche = ausfall
            _, ergebnis = self.senden(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual(([z["kind"] for z in ergebnis["gebucht"]], ergebnis["unklar"]), (["anna"], []))
        self.assertEqual([z["kind"] for z in ergebnis["nicht_gebucht"]], ["ben"])
        self.assertEqual(self.stand("anna", MONTAG), regeln.BESTELLT)

    def test_kontowechsel_waehrend_des_abrufs_speichert_nichts_mehr(self):
        def wechseln(kind, woche):
            if (kind, woche) == ("anna", MONTAG):
                kind_speichern(self.speicher, "anna", "Anna", MensaMaxKonto("anna", "Testprojekt", "Kita-Sonnenschein", "anna-neu"))
        self.anbieter.nach_woche = wechseln
        meldungen = self.abrufen([MONTAG, self.ZWEITE])
        self.assertIsNone(self.stand("anna", self.ZWEITE))
        self.assertEqual(self.stand("ben", self.ZWEITE), regeln.NICHT_BESTELLT)
        self.assertEqual(sum("Zuordnung" in m for m in meldungen), 2)

    def test_bestellen_und_abbestellen_schliessen_jede_bestaetigte_woche_sofort_ab(self):
        self.abrufen([MONTAG, self.ZWEITE])
        paare = [("anna", MONTAG), ("anna", self.ZWEITE), ("ben", MONTAG)]
        for aktion, ziel in (("bestellen", regeln.BESTELLT), ("abbestellen", regeln.NICHT_BESTELLT)):
            with self.subTest(aktion=aktion):
                self.jetzt += timedelta(minutes=5)
                staende = []

                def fertig(kind, woche):
                    kennung = f"auftrag-{self.nummer:04d}"
                    ergebnis = self.speicher.bestellanfrage_laden(kennung)
                    self.assertFalse([p for p in self.speicher.protokoll(200) if p["ziel"].endswith(" " + aktion)])
                    staende.append(({(b["kind"], b["datum"]): b["zustand"] for b in self.speicher.buchungen(kennung)}, self.stand(kind, woche),
                                    len(ergebnis["gebucht"]), buchen.fortschritt(self.speicher, kennung)["abgeschlossen"]))
                self.anbieter.nach_woche = fertig
                kennung, ergebnis = self.senden(*paare, aktion=aktion)
                self.assertEqual([[z for z in s[0].values()].count("bestaetigt") for s in staende], [1, 2, 3])
                self.assertEqual([s[1:] for s in staende], [(ziel, 1, 1), (ziel, 2, 2), (ziel, 3, 3)])
                self.assertEqual(len(ergebnis["gebucht"]), 3)
                self.assertEqual(self.speicher.protokoll(1)[0]["quelle"], "mensamax-buchen")  # immer nach dem gelesenen Stand: So unterscheidet homebase Bestellung und Abruf
                zeilen = [p for p in self.speicher.protokoll(200) if p["quelle"] == "mensamax-buchen" and p["ziel"].endswith(" " + aktion)]
                self.assertEqual(len(zeilen), 3)  # je Tag eine Zeile, auch wenn am Ende noch einmal gespeichert wird
        self.assertEqual(len(self.anbieter.gesendet), 6)

    def test_nicht_bestaetigte_und_unlesbare_woche_wird_nie_vorzeitig_bestellt(self):
        self.abrufen([MONTAG, self.ZWEITE])
        self.anbieter.ablehnen = {("anna", MONTAG)}
        self.anbieter.nach_senden_defekt = {("ben", MONTAG)}
        staende = []
        self.anbieter.nach_woche = lambda kind, woche: staende.append(self.zustaende()[(kind, woche.isoformat())])
        _, ergebnis = self.senden(("anna", MONTAG), ("ben", MONTAG), ("ben", self.ZWEITE))
        self.assertEqual(staende, ["nicht_gebucht", "gesendet", "bestaetigt"])  # die unlesbare Woche wartet auf das Ende
        self.assertEqual((len(ergebnis["gebucht"]), len(ergebnis["unklar"]), len(ergebnis["nicht_gebucht"])), (1, 1, 1))
        self.assertEqual(self.zustaende()[("ben", MONTAG.isoformat())], "unklar")

    def test_bestaetigte_woche_ueberlebt_ausfall_und_vollen_datentraeger(self):
        for datentraeger_voll in (False, True):
            with self.subTest(datentraeger_voll=datentraeger_voll):
                self.anbieter.nach_woche = None
                self.jetzt += timedelta(minutes=5)
                self.abrufen([MONTAG])
                self.jetzt += timedelta(minutes=5)
                aus = []

                def ausfall(kind, woche):
                    aus.append(kind)
                    raise ConnectionResetError
                self.anbieter.nach_woche = ausfall
                original = Speicher.bestellanfrage_ersetzen

                def speichern(*args, **kwargs):
                    if datentraeger_voll and aus:
                        raise sqlite3.OperationalError("disk full")
                    return original(*args, **kwargs)
                tag = MONTAG + timedelta(days=int(datentraeger_voll))
                with patch.object(Speicher, "bestellanfrage_ersetzen", speichern):
                    kennung, ergebnis = self.senden(("anna", tag), ("ben", tag))
                self.assertEqual([(z["kind"], z["preis_cent"]) for z in ergebnis["gebucht"]], [("anna", 380)])
                self.assertEqual([z["kind"] for z in ergebnis["nicht_gebucht"]], ["ben"])
                self.assertEqual((ergebnis["summe_cent"], ergebnis["unklar"]), (380, []))
                self.assertEqual({b["kind"]: b["zustand"] for b in self.speicher.buchungen(kennung)}, {"anna": "bestaetigt", "ben": "nicht_gebucht"})
                self.assertEqual(self.stand("anna", tag), regeln.BESTELLT)  # der Ausfall danach macht den gelesenen Stand nicht wieder unbekannt


class Wiederholung(BuchenBasis):
    def test_dieselbe_kennung_sendet_nie_ein_zweites_mal(self):
        self.abrufen()
        vorschau = self.vorschau([("anna", MONTAG)])  # vor dem ersten Senden aufgenommen
        auswahl = ansicht.bestell_auswahl(vorschau)[0]
        konten = self.speicher.mensamax_kennzeichen()
        ergebnis, senden = buchen.planen(self.speicher, "einmal-0001", "bestellen", vorschau, auswahl, self.jetzt, konten)
        buchen.ausfuehren(self.speicher, self.geheim, "einmal-0001", "bestellen", ergebnis, senden, self.jetzt_fn, None, self.anbieter)
        with self.assertRaisesRegex(buchen.BuchungAbgelehnt, "schon verwendet"):  # z. B. doppelter Klick auf „Bestellen“
            buchen.planen(self.speicher, "einmal-0001", "bestellen", vorschau, auswahl, self.jetzt, konten)
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "bestellen")])

    def test_zweiter_auftrag_fuer_denselben_bestellten_tag_sendet_nichts(self):
        self.abrufen()
        self.senden(("anna", MONTAG))
        self.abrufen()  # frischer Stand: der Tag ist bestellt
        _, ergebnis = self.senden(("anna", MONTAG), ("anna", DIENSTAG))
        self.assertEqual(ergebnis["schon_bestellt"], 1)
        self.assertEqual([g["datum"] for g in ergebnis["gebucht"]], ["2026-12-08"])
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "bestellen"), ("anna", DIENSTAG, "bestellen")])

    def test_zweiter_auftrag_waehrend_ein_erster_offen_ist_wird_abgelehnt(self):
        self.abrufen()
        self.speicher.buchung_planen("offen-0001", "bestellen", [("anna", "2026-12-07", 380)], self.jetzt, self.speicher.mensamax_kennzeichen())
        vorschau = self.vorschau([("anna", MONTAG)])
        with self.assertRaisesRegex(buchen.BuchungAbgelehnt, "noch eine Bestellung oder Abbestellung offen"):
            buchen.planen(self.speicher, "zweiter-0002", "bestellen", vorschau, frozenset({("anna", "2026-12-07")}), self.jetzt,
                          self.speicher.mensamax_kennzeichen())
        self.assertEqual(self.anbieter.gesendet, [])


class Fehlerfaelle(BuchenBasis):
    def test_unbekannte_seite_sendet_nichts(self):
        self.abrufen()
        self.anbieter.seitenfehler = "Die Bestellmarkierung hat sich geändert."
        _, ergebnis = self.senden(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual((ergebnis["gebucht"], len(ergebnis["nicht_gebucht"])), ([], 2))
        self.assertEqual((self.anbieter.gesendet, self.anbieter.bestellt), ([], set()))
        self.assertEqual(set(self.zustaende().values()), {"nicht_gebucht"})

    def test_seitenfehler_eines_kindes_trifft_das_andere_nicht(self):
        self.abrufen()
        self.anbieter.seitenfehler_kinder = {"ben"}
        _, ergebnis = self.senden(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual([g["kind"] for g in ergebnis["gebucht"]], ["anna"])
        self.assertEqual([g["kind"] for g in ergebnis["nicht_gebucht"]], ["ben"])

    def test_seitenfehler_des_ersten_kindes_stoppt_auch_das_zweite(self):
        # wie mensamax.buchen (seitenstopp): Nach einer geänderten Seite wird für kein weiteres Kind mehr geklickt.
        self.abrufen()
        self.anbieter.seitenfehler_kinder = {"anna"}
        _, ergebnis = self.senden(("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual((ergebnis["gebucht"], sorted(g["kind"] for g in ergebnis["nicht_gebucht"])), ([], ["anna", "ben"]))
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ablehnung_durch_mensamax_ist_nie_gebucht(self):
        self.abrufen()
        self.anbieter.ablehnen = {("anna", MONTAG)}
        _, ergebnis = self.senden(("anna", MONTAG), ("anna", DIENSTAG))
        self.assertEqual([g["datum"] for g in ergebnis["gebucht"]], ["2026-12-08"])
        self.assertEqual([g["datum"] for g in ergebnis["nicht_gebucht"]], ["2026-12-07"])
        self.assertEqual(self.zustaende()[("anna", "2026-12-07")], "nicht_gebucht")

    def test_seite_nach_dem_senden_nicht_lesbar_ist_unklar_nie_gebucht(self):
        self.abrufen()
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        _, ergebnis = self.senden(("anna", MONTAG))
        self.assertEqual((ergebnis["gebucht"], [u["datum"] for u in ergebnis["unklar"]]), ([], ["2026-12-07"]))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "unklar"})

    def test_abbruch_nach_dem_senden_heisst_unklar_und_wird_nie_wiederholt(self):
        self.abrufen()
        self.anbieter.absturz_nach_senden = True
        _, ergebnis = self.senden(("anna", MONTAG))
        self.assertEqual((ergebnis["gebucht"], len(ergebnis["unklar"])), ([], 1))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "unklar"})
        # Eine neue Vorschau zeigt den Tag als „Stand unbekannt“ und sendet nichts, bis ein Abruf ihn geklärt hat.
        self.anbieter.absturz_nach_senden = False
        _, ergebnis = self.senden(("anna", MONTAG))
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def _unklar_mit_menue(self, menue):
        self.anbieter.zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}
        self.abrufen()
        vorschau = ansicht.bestell_vorschau(self.speicher.daten(), [("anna", MONTAG)], self.jetzt, EINST, "bestellen", menues={("anna", MONTAG): menue})
        ergebnis, senden = buchen.planen(self.speicher, "menue-0001", "bestellen", vorschau, ansicht.bestell_auswahl(vorschau)[0], self.jetzt,
                                         self.speicher.mensamax_kennzeichen())
        self.assertEqual([b["menue"] for b in self.speicher.buchungen("menue-0001")], [menue])  # dauerhaft gespeichert
        self.anbieter.absturz_nach_senden = True
        buchen.ausfuehren(self.speicher, self.geheim, "menue-0001", "bestellen", ergebnis, senden, self.jetzt_fn, None, self.anbieter)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "unklar"})
        self.anbieter.absturz_nach_senden = False

    def test_spaetere_klaerung_bestaetigt_nur_das_gesendete_menue(self):
        self._unklar_mit_menue("Vegetarische Alternative")
        self.anbieter.bestellt, self.anbieter.bestellt_menue = {("anna", MONTAG)}, {("anna", MONTAG): "Vegetarische Alternative"}
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "bestaetigt"})

    def test_spaetere_klaerung_meldet_kein_erfolg_bei_anderem_bestelltem_menue(self):
        self._unklar_mit_menue("Vegetarische Alternative")
        self.anbieter.bestellt, self.anbieter.bestellt_menue = {("anna", MONTAG)}, {("anna", MONTAG): "Allergikeressen"}  # in MensaMax ist etwas anderes bestellt
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "nicht_gebucht"})
        self.assertIn("Allergikeressen", self.speicher.buchungen("menue-0001")[0]["grund"])

    def _abbestellung_unklar_ohne_standard(self, standard_vorhanden=False):
        """Allergikeressen ist das einzige Menü des Tages (Standardmenü fehlt) und bestellt; die Abbestellung bricht nach dem Senden ab."""
        self.anbieter.ohne_standard = set() if standard_vorhanden else {MONTAG}
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.anbieter.bestellt, self.anbieter.bestellt_menue = {("anna", MONTAG)}, {("anna", MONTAG): "Allergikeressen"}
        self.abrufen()
        vorschau = self.vorschau([("anna", MONTAG)], "abbestellen")
        ergebnis, senden = buchen.planen(self.speicher, "ab-0001", "abbestellen", vorschau, ansicht.bestell_auswahl(vorschau)[0], self.jetzt,
                                         self.speicher.mensamax_kennzeichen())
        self.assertEqual([b["menue"] for b in self.speicher.buchungen("ab-0001")], ["Allergikeressen"])
        self.anbieter.absturz_nach_senden = True
        buchen.ausfuehren(self.speicher, self.geheim, "ab-0001", "abbestellen", ergebnis, senden, self.jetzt_fn, None, self.anbieter)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "unklar"})
        self.anbieter.absturz_nach_senden = False
        self.anbieter.bestellt.discard(("anna", MONTAG))  # die Verbindung brach ab, MensaMax hat die Abbestellung aber ausgeführt
        self.anbieter.bestellt_menue.pop(("anna", MONTAG), None)

    def test_spaetere_klaerung_bestaetigt_abbestellung_ohne_standardmenue(self):
        self._abbestellung_unklar_ohne_standard()
        self.jetzt += timedelta(minutes=5)
        self.abrufen()  # der Tag zeigt jetzt „kein Angebot“ für das Standardmenü, Allergikeressen bleibt angeboten und ist nicht bestellt
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "bestaetigt"})

    def test_klaerung_bleibt_offen_wenn_die_markierung_des_abbestellten_menues_unbekannt_ist(self):
        self._abbestellung_unklar_ohne_standard()
        self.anbieter.fremd_markiert = {(MONTAG, "Allergikeressen")}  # der neue Abruf zeigt die Zelle mit unbekannter Markierung
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 0)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "unklar"})  # nie „bestätigt“ ohne eindeutig gelesenen Stand
        self.anbieter.fremd_markiert = set()  # ein späterer, eindeutiger Abruf klärt es
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "bestaetigt"})

    def test_klaerung_bleibt_auch_mit_standardmenue_offen_wenn_die_markierung_des_abbestellten_menues_unbekannt_ist(self):
        # Review PR #17 (Codex): Das ungewählte Standardmenü zeigt „nicht bestellt“, belegt aber nichts über das abbestellte Menü.
        self._abbestellung_unklar_ohne_standard(standard_vorhanden=True)
        self.anbieter.fremd_markiert = {(MONTAG, "Allergikeressen")}
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 0)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "unklar"})
        self.anbieter.fremd_markiert = set()
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "bestaetigt"})

    def test_spaetere_klaerung_meldet_keinen_erfolg_wenn_das_menue_noch_bestellt_ist(self):
        self._abbestellung_unklar_ohne_standard()
        self.anbieter.bestellt, self.anbieter.bestellt_menue = {("anna", MONTAG)}, {("anna", MONTAG): "Allergikeressen"}  # doch noch bestellt
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "nicht_gebucht"})

    def test_abgelaufene_frist_unmittelbar_vor_dem_senden_stoppt_den_tag(self):
        self.abrufen()
        _, ergebnis = self.senden(("anna", MONTAG), ("anna", DIENSTAG),
                                  frist_fn=lambda kind, tag: "Die Bestellfrist ist inzwischen abgelaufen – nichts gesendet." if tag == MONTAG else None)
        self.assertEqual([g["datum"] for g in ergebnis["gebucht"]], ["2026-12-08"])
        self.assertIn("Bestellfrist", ergebnis["nicht_gebucht"][0]["grund"])
        self.assertEqual(self.anbieter.gesendet, [("anna", DIENSTAG, "bestellen")])

    def test_preisaenderung_nach_der_vorschau_sendet_nichts(self):
        self.abrufen()
        self.anbieter.preise[MONTAG] = 420
        vorschau = self.vorschau([("anna", MONTAG)])  # Preis 380 laut gelesenem Stand
        self.anbieter.preise[MONTAG] = 420  # MensaMax erhöht nach der Vorschau
        ergebnis, senden = buchen.planen(self.speicher, "preis-0001", "bestellen", vorschau, ansicht.bestell_auswahl(vorschau)[0], self.jetzt,
                                         self.speicher.mensamax_kennzeichen())
        ergebnis = buchen.ausfuehren(self.speicher, self.geheim, "preis-0001", "bestellen", ergebnis, senden, self.jetzt_fn, None, self.anbieter)
        self.assertEqual((ergebnis["gebucht"], self.anbieter.gesendet), ([], []))
        self.assertIn("Preis", ergebnis["nicht_gebucht"][0]["grund"])

    def test_kontowechsel_nach_der_vorschau_sendet_nichts(self):
        self.abrufen()
        vorschau = self.vorschau([("anna", MONTAG)])
        ergebnis, senden = buchen.planen(self.speicher, "konto-0001", "bestellen", vorschau, ansicht.bestell_auswahl(vorschau)[0], self.jetzt,
                                         self.speicher.mensamax_kennzeichen())
        kind_speichern(self.speicher, "anna", "Anna", MensaMaxKonto("anna", "Testprojekt", "Kita-Sonnenschein", "anna-neu"))
        ergebnis = buchen.ausfuehren(self.speicher, self.geheim, "konto-0001", "bestellen", ergebnis, senden, self.jetzt_fn, None, self.anbieter)
        self.assertEqual((ergebnis["gebucht"], self.anbieter.gesendet), ([], []))
        self.assertIn("Konto", ergebnis["nicht_gebucht"][0]["grund"])

    def test_geplanter_abruf_liest_nur_die_laufende_und_die_naechste_woche(self):
        # Review PR #19: Die zwölf Wochen gelten für den Abruf auf Knopfdruck und die Automatik, nicht für den geplanten Abruf.
        abruf.mensamax_abrufen(self.speicher, self.geheim, self.jetzt, None)
        self.assertEqual(self.anbieter.lesen_aufrufe, [[mensamax.montag(self.jetzt.date()), mensamax.montag(self.jetzt.date()) + timedelta(days=7)]])
        self.assertEqual(abruf.MENSAMAX_WOCHEN, 2)

    def test_nicht_lesbarer_abruf_ist_stand_unbekannt_nie_nicht_bestellt(self):
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."
        self.abrufen()
        vorschau = self.vorschau([("anna", MONTAG)])
        tag = vorschau["kinder"][0]["tage"][0]
        self.assertEqual((tag["art"], vorschau["anzahl"]), ("pruefen", 0))
        self.assertIn("Stand unbekannt", tag["text"])
        buchen_stand = regeln.essensstatus(regeln.essen_eintrag(self.speicher.daten(), "anna", MONTAG), self.jetzt, EINST)
        self.assertEqual(buchen_stand, regeln.UNBEKANNT)

    def test_zu_alter_stand_ist_unbekannt_aber_genau_die_grenze_noch_nicht(self):
        self.abrufen()
        eintrag = regeln.essen_eintrag(self.speicher.daten(), "anna", MONTAG)
        grenze = self.jetzt + timedelta(hours=30)
        self.assertEqual(regeln.essensstatus(eintrag, grenze, EINST), regeln.NICHT_BESTELLT)
        self.assertEqual(regeln.essensstatus(eintrag, grenze + timedelta(minutes=1), EINST), regeln.UNBEKANNT)
        vorschau = ansicht.bestell_vorschau(self.speicher.daten(), [("anna", MONTAG)], grenze + timedelta(minutes=1), EINST)
        self.assertEqual((vorschau["kinder"][0]["tage"][0]["art"], vorschau["anzahl"]), ("pruefen", 0))


class Klaeren(BuchenBasis):
    def offen_machen(self):
        self.abrufen()
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))
        self.anbieter.nach_senden_defekt = set()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})

    def test_klaeren_liest_laufende_auftraege_erst_nach_den_zeilen(self):
        # Aus homebase: Sonst könnte ein gerade begonnener Auftrag als „nie gesendet“ abgeschlossen werden.
        self.speicher.buchung_planen("beginnt-0001", "bestellen", [("anna", "2026-12-04", 380)], self.jetzt, self.speicher.mensamax_kennzeichen())
        original = Speicher.buchungen
        reihenfolge = []

        def beobachten(selbst, *args, **kwargs):
            reihenfolge.append("zeilen")
            return original(selbst, *args, **kwargs)

        def laufend():
            reihenfolge.append("laufend")
            return {"beginnt-0001"}

        with patch.object(Speicher, "buchungen", beobachten):
            geklaert = buchen.klaeren(self.speicher, self.speicher.daten(), laufend, self.jetzt)
        self.assertEqual((geklaert, reihenfolge[:2]), (0, ["zeilen", "laufend"]))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "geplant"})

    def test_klaeren_speichert_zeile_und_ergebnis_gemeinsam(self):
        # Aus homebase: Scheitert das Speichern des Ergebnisses, bleibt auch der Eintrag offen; der nächste Versuch klärt beides.
        self.offen_machen()
        self.jetzt += timedelta(minutes=5)
        self.abrufen()

        def kaputt(*args, **kwargs):
            raise sqlite3.OperationalError("disk I/O error")

        with patch.object(Speicher, "bestellanfrage_ersetzen", kaputt):
            with self.assertRaises(sqlite3.OperationalError):
                buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        self.assertEqual(len(self.speicher.bestellanfrage_laden("auftrag-0001")["gebucht"]), 1)

    def test_ohne_neuen_abruf_bleibt_der_eintrag_offen(self):
        self.offen_machen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 0)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})

    def test_lesbarer_abruf_nach_dem_senden_bestaetigt(self):
        self.offen_machen()
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 0)  # wiederholt: nichts mehr offen

    def test_zeigt_mensamax_den_zielzustand_nicht_ist_es_nicht_gebucht(self):
        self.offen_machen()
        self.anbieter.bestellt.discard(("anna", FREITAG))
        self.jetzt += timedelta(minutes=5)
        self.abrufen()
        buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht"})

    def test_fehlgeschlagener_abruf_klaert_nichts(self):
        self.offen_machen()
        self.jetzt += timedelta(minutes=5)
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."
        self.abrufen()
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 0)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})

    def test_geplant_ohne_laufenden_auftrag_wurde_nie_gesendet(self):
        self.speicher.buchung_planen("beginnt-0001", "bestellen", [("ben", "2026-12-07", 380)], self.jetzt, self.speicher.mensamax_kennzeichen())
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), lambda: {"beginnt-0001"}, self.jetzt), 0)
        self.assertEqual(buchen.klaeren(self.speicher, self.speicher.daten(), set, self.jetzt), 1)
        self.assertEqual(self.zustaende(), {("ben", "2026-12-07"): "nicht_gebucht"})

    def test_offene_wochen(self):
        self.offen_machen()
        self.assertEqual(buchen.offene_wochen(self.speicher, date(2026, 12, 3)), [date(2026, 11, 30)])

    def test_offene_wochen_reichen_zwoelf_wochen_voraus(self):
        self.offen_machen()
        self.assertEqual(buchen.offene_wochen(self.speicher, date(2026, 9, 7)), [date(2026, 11, 30)])  # genau zwölf Wochen nach der laufenden Woche
        self.assertEqual(buchen.offene_wochen(self.speicher, date(2026, 8, 31)), [])  # eine Woche weiter: MensaMax zeigt sie noch nicht


if __name__ == "__main__":
    unittest.main()
