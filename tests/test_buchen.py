"""Bestellen und Abbestellen bei echtem MensaMax (nur Simulatoren und erfundene Daten, zwei Kinder).

Kein Test spricht MensaMax an. Der Lesedienst `mensamax.buchen` wird durch einen Anbieter-Simulator ersetzt; der
Klickablauf selbst (`Portal.buchen_woche`) läuft im Browsertest gegen eine lokale Testseite.
"""

import contextlib
import html
import json
import os
import re
import tempfile
import threading
import types
import time
import unittest
from contextlib import closing
from datetime import date, timedelta
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from homebase import abruf, buchen, geheim, regeln, server, speicher as speicher_modul
from homebase.quellen import konfiguration, mensamax

from . import test_api
from .hilfen import ansicht_oeffnen
from .test_abrufzeitraum import roh_zwei_kinder
from .test_quellen import JETZT, MO, woche, woche_geschlossen, zelle

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # lokal ohne Playwright werden die Browsertests übersprungen (in der CI sind sie Pflicht)
    sync_playwright = None

PFLICHT = os.environ.get("HOMEBASE_UI_PFLICHT") == "1"
FREITAG = date(2026, 12, 4)
MONTAG, DIENSTAG = date(2026, 12, 7), date(2026, 12, 8)


def auswertung(start: date, bestellt: set, preise: dict | None = None, kind: str = "anna") -> dict:
    """Wochenseite eines Kindes als Auswertung: Montag bis Freitag mit Menü, bestellte Tage markiert."""
    zellen = []
    for i in range(5):
        tag = start + timedelta(days=i)
        klassen = ("speiseplan-menue", "tdselected") if (kind, tag) in bestellt else ("speiseplan-menue",)
        preis = (preise or {}).get(tag, 380)
        zellen.append(zelle(tag, i + 1, klassen=klassen, preis=f"{preis // 100},{preis % 100:02d} €"))
    return mensamax.woche_auswerten(woche(*zellen), start)


class Anbieter:
    """Simulierter MensaMax-Dienst: ersetzt `mensamax.buchen` (Bestellen) und `mensamax.lesen` (Nachlesen).

    Kennt je Kind und Tag, ob bestellt ist. Verhalten wie der Portalcode: prüft Ausgangszustand und Preis, ruft vor dem Senden
    `vor_senden` auf und liest danach die Woche erneut."""

    def __init__(self):
        self.bestellt: set[tuple[str, date]] = set()
        self.preise: dict[date, int] = {}
        self.ablehnen: set[tuple[str, date]] = set()  # MensaMax führt den Klick nicht aus (z. B. Frist, Guthaben)
        self.seitenfehler: str | None = None  # unbekannter Seitenaufbau vor dem Senden
        self.seitenfehler_kinder: set[str] = set()  # dasselbe nur für diese Kinder
        self.nach_senden_defekt: set[tuple[str, date]] = set()  # Wochenseite danach nicht lesbar (Tag des Kindes)
        self.absturz_nach_senden: bool = False  # Prozess/Verbindung bricht nach "gesendet" ab
        self.aufrufe: list[dict] = []
        self.gesendet: list[tuple[str, date, str]] = []
        self.lesen_aufrufe: list[list[date]] = []
        self.lesen_fehler: str | None = None
        self.nebenwirkung: set[tuple[str, date]] = set()  # Klick ändert auch andere Tage: Ergebnis "unklar" mit Warnung (manuell)
        self.vor_hook = None  # optional: wird unmittelbar vor dem Speichern von "gesendet" gerufen (Kind, Tag)
        self.beim_klick = None  # optional: nach dem Speichern von "gesendet", unmittelbar vor dem Klick (Kind, Tag)
        self.frist_meldung: set[tuple[str, date]] = set()  # Stornieren nur nach „Ja“ auf die Fristmeldung (trotz_frist)
        self.trotz: list[list[date]] = []  # trotz_frist (Tage) je Aufruf
        self.nach_klick = None  # optional: nach den Klicks einer Woche, vor dem Nachlesen (z. B. Uhr weiterstellen)

    def __call__(self, konten, geheim_, auftraege, aktion, vor_senden, kanal=None, klick_sperre=None, trotz_frist=frozenset(),
                 start_url=None, menue=None, menue_je_tag=None):
        self.aufrufe.append({"aktion": aktion, "auftraege": auftraege})
        self.trotz.append(sorted(trotz_frist))
        frist_nein: set[tuple[str, date]] = set()
        ergebnis = {}
        for konto in konten:
            je_woche = {}
            ergebnis[konto.kind] = {"wochen": je_woche}
            for montag, tage in auftraege[konto.kind].items():
                if self.seitenfehler or konto.kind in self.seitenfehler_kinder:
                    je_woche[montag] = f"{self.seitenfehler or 'Unbekannter Seitenaufbau.'} Nichts gesendet."
                    continue
                ziel_bestellt = aktion == "bestellen"
                ergebnis_tage, gesendet = {}, []
                for tag, preis in sorted(tage.items()):
                    schluessel = (konto.kind, tag)
                    bestellt = schluessel in self.bestellt
                    aktuell_preis = self.preise.get(tag, 380)
                    if bestellt == ziel_bestellt:
                        ergebnis_tage[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht",  # Texte wie mensamax.buchen_woche
                                              "grund": mensamax.SCHON_BESTELLT if ziel_bestellt else "MensaMax zeigt schon den Zielzustand – nichts gesendet."}
                    elif aktuell_preis != preis:
                        ergebnis_tage[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht",
                                              "grund": "Der Preis hat sich seit der Vorschau geändert – nichts gesendet."}
                    else:
                        if self.vor_hook:
                            self.vor_hook(konto.kind, tag)
                        # wie Portal.buchen_woche: klick_sperre umschließt Prüfung, Speichern von „gesendet“ und den Klick
                        with klick_sperre if klick_sperre is not None else contextlib.nullcontext():
                            try:  # Scheitert das Speichern des Zustands, wird nicht gesendet
                                vor_senden(konto.kind, tag)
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
                            gesendet.append(tag)
                            if self.absturz_nach_senden:
                                raise ConnectionResetError("Verbindung abgebrochen")
                            if schluessel in self.frist_meldung and not (tag in trotz_frist and aktion == "abbestellen"):
                                frist_nein.add(schluessel)  # wie das Portal: Meldung mit „Nein“ geschlossen
                            elif schluessel not in self.ablehnen:
                                (self.bestellt.add if ziel_bestellt else self.bestellt.discard)(schluessel)
                        ergebnis_tage[tag] = {"gesendet": True, "ergebnis": "unklar", "grund": "Nach dem Senden nicht bestätigt."}
                if gesendet and self.nach_klick:
                    self.nach_klick()
                woche_ = auswertung(montag, self.bestellt, self.preise, konto.kind)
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
        return ergebnis

    def lesen(self, konten, geheim_, wochen, kanal=None, fortschritt=None, abbruch=None):
        """Ersatz für mensamax.lesen: liest den Stand dieses Anbieters."""
        self.lesen_aufrufe.append(list(wochen))
        return {k.kind: {"wochen": {w: (self.lesen_fehler or auswertung(w, self.bestellt, self.preise, k.kind)) for w in wochen}}
                for k in konten}


class BuchenBasis(test_api.ServerTest):
    """Lesebetrieb mit eingeschaltetem Buchen und Anbieter-Simulator; Stand: alles nicht bestellt, Preis 3,80 €."""

    BUCHEN = True

    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.anbieter = Anbieter()
        # Wie im Betrieb liegt das Nachlesen nach dem Klick zeitlich hinter dem gespeicherten „gesendet“ (sonst gälte ein
        # geschlossener Tag ohne neueren Abruf als „Stand unbekannt“, Kern 1.2.0).
        self.anbieter.nach_klick = lambda: setattr(self.zustand, "jetzt_fest", self.zustand.jetzt() + timedelta(seconds=2))
        self.ablage = geheim.Speicherintern()
        self.roh = roh_zwei_kinder()
        self.zustand = server.Zustand(None, dict(test_api.CODES), JETZT, self.ordner.name, basis_roh=self.roh, echt=True,
                                      geheim_fabrik=lambda: self.ablage, buchen=self.BUCHEN, buchen_fn=self.anbieter)
        for ziel, name, ersatz in ((mensamax, "lesen", self.anbieter.lesen), (abruf, "playwright_pruefen", lambda: None),
                                   (abruf._kern, "playwright_pruefen", lambda: None)):
            muster = patch.object(ziel, name, ersatz)
            muster.start()
            self.addCleanup(muster.stop)
        self.addCleanup(self.hintergrund_beenden)  # läuft vor dem Entfernen der Ersatzfunktionen oben
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.eltern = self.anmelden(test_api.ELTERN)
        self.konten = {k.kind: k.geheimnis for k in konfiguration.lesen(self.roh).mensamax}
        self.stand_lesen(JETZT - timedelta(hours=1))

    def hintergrund_beenden(self):
        """Wartet auf ein noch laufendes Nachlesen (Hintergrundabruf), damit es nie über das Testende hinaus läuft."""
        ende = time.monotonic() + 15
        while self.zustand._mensamax_abruf.get("zustand") == "laeuft" and time.monotonic() < ende:
            time.sleep(0.02)

    def stand_lesen(self, zeitpunkt, wochen=(MO, MO + timedelta(weeks=1), MO + timedelta(weeks=2))):
        """Speichert den Stand des Anbieters wie ein Abruf (Voraussetzung jeder Vorschau)."""
        for kind in ("anna", "ben"):
            for w in wochen:
                a = auswertung(w, self.anbieter.bestellt, self.anbieter.preise, kind)
                self.zustand.speicher.essen_speichern(kind, a["tage"], a["guthaben_cent"], zeitpunkt, self.konten[kind])
        self.zustand.auffrischen()

    def api(self, methode, pfad, koerper=None, keks="eltern"):
        keks = self.eltern if keks == "eltern" else keks
        antwort, inhalt = self.anfrage(methode, pfad, koerper, keks=keks)
        return antwort.status, json.loads(inhalt)

    def tage(self, *paare, aktion="bestellen"):
        return {"aktion": aktion, "tage": [{"kind": k, "datum": d.isoformat()} for k, d in paare]}

    def vorschau(self, *paare, aktion="bestellen"):
        status, v = self.api("POST", "/api/essen/vorschau", self.tage(*paare, aktion=aktion))
        self.assertEqual(status, 200, v)
        return v

    def senden(self, *paare, aktion="bestellen", anfrage_id="auftrag-0001", vorschau=None, nur=None, zusatz=None):
        """Vorschau holen und genau diese bestätigen (nur: Teilmenge der bestätigten Paare)."""
        v = vorschau or self.vorschau(*paare, aktion=aktion)
        tage = [{"kind": k["kind"], "datum": t["datum"], "preis_cent": t["preis_cent"], **({"menue": t["menue"]} if "menue" in t else {})}
                for k in v["kinder"] for t in k["tage"] if t["art"] == aktion]  # wie bestaetigungAus in app.js
        if nur is not None:
            tage = [t for t in tage if (t["kind"], date.fromisoformat(t["datum"])) in nur]
        koerper = {**self.tage(*paare, aktion=aktion), "anfrage_id": anfrage_id,
                   "bestaetigt": {"tage": tage, "konto_stand": v.get("konto_stand"), "summe_cent": v["summe_cent"] if nur is None else sum(
                       t["preis_cent"] or 0 for k in v["kinder"] for t in k["tage"] if (k["kind"], date.fromisoformat(t["datum"])) in nur)}}
        return self.api("POST", "/api/essen/bestellen", {**koerper, **(zusatz or {})})

    def zeilen(self, anfrage_id=None):
        return self.zustand.speicher.buchungen(anfrage_id)

    def zustaende(self, anfrage_id=None):
        return {(b["kind"], b["datum"]): b["zustand"] for b in self.zeilen(anfrage_id)}

    def essen(self, kind, tag):
        status, antwort = self.api("GET", f"/api/tag?datum={tag.isoformat()}")
        self.assertEqual(status, 200)
        return next(k["essen"] for k in antwort["tag"]["kinder"] if k["id"] == kind)

    def spaeter(self, minuten=1):
        self.zustand.jetzt_fest = self.zustand.jetzt() + timedelta(minutes=minuten)

    def abwarten(self):
        ende = time.monotonic() + 10
        while time.monotonic() < ende:
            _, antwort = self.api("GET", "/api/quellen/mensamax/abruf")
            if antwort["zustand"] != "laeuft":
                return antwort
            time.sleep(0.02)
        self.fail("Abruf endet nicht")


class Normalfall(BuchenBasis):
    def test_speicherfehler_im_letzten_teil_behaelt_bestaetigte_essen(self):
        wochen = [MONTAG + timedelta(weeks=i) for i in range(5)]
        self.stand_lesen(JETZT - timedelta(minutes=30), wochen=wochen)
        paare = [(kind, w + timedelta(days=t)) for w in wochen for t in range(5) for kind in ("anna", "ben")][:41]
        original = speicher_modul.Speicher.bestellanfrage_ersetzen

        def speichern(*args, **kwargs):
            if len(self.anbieter.aufrufe) == 2:
                raise speicher_modul.sqlite3.OperationalError("disk full")
            return original(*args, **kwargs)

        with patch.object(speicher_modul.Speicher, "bestellanfrage_ersetzen", speichern):
            _, e = self.senden(*paare)
        self.assertEqual((len(e["gebucht"]), len(e["unklar"]), e["summe_cent"]), (40, 1, 15200))
        self.assertEqual({(z["kind"], z["datum"]) for z in e["gebucht"] + e["unklar"]},
                         {(k, t.isoformat()) for k, t in paare})

    def test_einzelner_tag_zwei_kinder_wird_bestaetigt_gebucht(self):
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual(sorted((g["kind"], g["datum"]) for g in e["gebucht"]), [("anna", "2026-12-04"), ("ben", "2026-12-04")])
        self.assertEqual((e["nicht_gebucht"], e["unklar"], e["summe_cent"], e["simulation"], e["wiederholt"]), ([], [], 760, False, False))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt", ("ben", "2026-12-04"): "bestaetigt"})
        self.assertEqual(self.anbieter.bestellt, {("anna", FREITAG), ("ben", FREITAG)})
        # Der nachgelesene Stand ist ein normaler Abruf: Ansicht und Wochenübersicht zeigen "bestellt".
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.BESTELLT)
        self.assertEqual(self.essen("ben", FREITAG)["status"], regeln.BESTELLT)

    def test_zeitraum_mit_wochentagen_fuer_beide_kinder(self):
        koerper = {"aktion": "bestellen", "kinder": ["anna", "ben"], "von": "2026-12-07", "bis": "2026-12-11", "wochentage": ["mo", "mi"]}
        status, v = self.api("POST", "/api/essen/vorschau", koerper)
        self.assertEqual((status, v["anzahl"], v["summe_cent"]), (200, 4, 1520))
        tage = [{"kind": k["kind"], "datum": t["datum"], "preis_cent": t["preis_cent"]} for k in v["kinder"] for t in k["tage"]
                if t["art"] == "bestellen"]
        status, e = self.api("POST", "/api/essen/bestellen", {**koerper, "anfrage_id": "zeitraum-0001",
                                                              "bestaetigt": {"tage": tage, "summe_cent": 1520, "konto_stand": v["konto_stand"]}})
        self.assertEqual(status, 201, e)
        self.assertEqual(len(e["gebucht"]), 4)
        self.assertEqual(self.anbieter.bestellt, {(k, MONTAG + timedelta(days=d)) for k in ("anna", "ben") for d in (0, 2)})
        self.assertEqual(len(self.anbieter.aufrufe), 1)  # ein Browserlauf für beide Kinder

    def test_abbestellen(self):
        self.anbieter.bestellt = {("anna", FREITAG), ("ben", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        status, e = self.senden(("anna", FREITAG), aktion="abbestellen")
        self.assertEqual(status, 201, e)
        self.assertEqual([(g["kind"], g["datum"]) for g in e["gebucht"]], [("anna", "2026-12-04")])
        self.assertEqual(e["aktion"], "abbestellen")
        self.assertEqual(self.anbieter.bestellt, {("ben", FREITAG)})  # nur das gewählte Kind
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.NICHT_BESTELLT)
        self.assertEqual(self.essen("ben", FREITAG)["status"], regeln.BESTELLT)

    def test_nur_das_gewaehlte_kind_und_der_gewaehlte_tag_werden_gesendet(self):
        v = self.vorschau(("anna", FREITAG), ("ben", FREITAG), ("anna", MONTAG))
        self.assertEqual(v["anzahl"], 3)
        # Bestätigt wird nur Anna am Freitag; Ben und der Montag stehen in der Auswahl, wurden aber nicht bestätigt.
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG), ("anna", MONTAG), vorschau=v, nur={("anna", FREITAG)})
        self.assertEqual(status, 409, e)  # Auswahl und Bestätigung passen nicht zusammen: nichts gesendet
        self.assertEqual((self.anbieter.aufrufe, self.zeilen()), ([], []))

    def test_ausgelassene_und_schon_bestellte_tage_werden_nicht_gesendet(self):
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual((e["schon_bestellt"], [g["kind"] for g in e["gebucht"]]), (1, ["ben"]))
        self.assertEqual(self.anbieter.gesendet, [("ben", FREITAG, "bestellen")])


class Vorschau(BuchenBasis):
    def test_ohne_menuezelle_nicht_bestellbar(self):
        samstag = date(2026, 12, 5)
        v = self.vorschau(("anna", samstag), ("anna", FREITAG))
        arten = {t["datum"]: t["art"] for t in v["kinder"][0]["tage"]}
        self.assertEqual(arten, {"2026-12-04": "bestellen", "2026-12-05": "ausgelassen"})
        # Tag ohne Menü bei MensaMax (kein Angebot): im Lesebetrieb nicht bestellbar.
        a = mensamax.woche_auswerten(woche(*[zelle(MO + timedelta(i), i + 1) for i in range(4)]), MO)  # Freitag ohne Zelle
        self.zustand.speicher.essen_speichern("anna", a["tage"], None, JETZT - timedelta(minutes=5), self.konten["anna"])
        self.zustand.auffrischen()
        v = self.vorschau(("anna", FREITAG))
        tag = v["kinder"][0]["tage"][0]
        self.assertEqual((tag["art"], v["anzahl"]), ("pruefen", 0))
        self.assertIn("kein Menü", tag["text"])

    def test_woche_ohne_ausgabe_nicht_bestellbar(self):
        # Betriebsferien ("Keine Ausgabe" bei MensaMax, Hinweis des Nutzers 12/2026): an keinem Tag bestellbar, für beide Kinder.
        a = mensamax.woche_auswerten(woche_geschlossen(MO), MO)
        for kind in ("anna", "ben"):
            self.zustand.speicher.essen_speichern(kind, a["tage"], None, JETZT - timedelta(minutes=5), self.konten[kind])
        self.zustand.auffrischen()
        v = self.vorschau(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual(v["anzahl"], 0)
        # Review PR #32: bestätigte Schließtage sind ausgelassen, mit Grund (DESIGN.md), nicht "zu prüfen".
        self.assertEqual({(t["art"], t["text"]) for k in v["kinder"] for t in k["tage"]},
                         {("ausgelassen", "Keine Ausgabe (Weihnachts-Betriebsferien)")})
        # Veraltet: Stand unbekannt, wieder zu prüfen.
        self.zustand.jetzt_fest = JETZT + timedelta(hours=40)
        v = self.vorschau(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual((v["anzahl"], {t["art"] for k in v["kinder"] for t in k["tage"]}), (0, {"pruefen"}))
        self.assertIn("Stand unbekannt", v["kinder"][0]["tage"][0]["text"])

    def test_menuezelle_mit_preis_aber_noch_ohne_gericht_ist_bestellbar(self):
        # Weit in der Zukunft zeigt MensaMax nur "Tagesessen", bestellen geht trotzdem (Hinweis des Nutzers, 03.12.2026).
        zellen = [zelle(MO + timedelta(i), i + 1, text=()) if i == 4 else zelle(MO + timedelta(i), i + 1) for i in range(5)]
        a = mensamax.woche_auswerten(woche(*zellen), MO)
        self.assertEqual((a["tage"][4]["status"], a["tage"][4]["gericht"]), (regeln.NICHT_BESTELLT, None))
        self.zustand.speicher.essen_speichern("anna", a["tage"], None, JETZT - timedelta(minutes=5), self.konten["anna"])
        self.zustand.auffrischen()
        status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual([g["datum"] for g in e["gebucht"]], ["2026-12-04"])
        self.assertEqual(self.anbieter.gesendet, [("anna", FREITAG, "bestellen")])

    def test_abgelaufene_frist_wird_gemeldet_und_nicht_gesendet(self):
        self.zustand.einstellungen = server.einstellungen_pruefen(self.zustand.einstellungen, {
            "bestellen_tage_vorher": 1, "bestellen_bis": "08:00", "abbestellen_tage_vorher": 1, "abbestellen_bis": "08:00"})
        # Jetzt: Donnerstag 07:00. Freitag: Frist war Donnerstag 08:00 -> noch offen. Montag: Frist Freitag 08:00 -> offen.
        self.spaeter(120)  # 09:00: die Frist für Freitag ist abgelaufen
        v = self.vorschau(("anna", FREITAG), ("anna", MONTAG))
        arten = {t["datum"]: (t["art"], t["text"]) for t in v["kinder"][0]["tage"]}
        self.assertEqual(arten["2026-12-04"], ("pruefen", "Bestellfrist abgelaufen"))
        self.assertEqual(arten["2026-12-07"][0], "bestellen")
        status, e = self.senden(("anna", FREITAG), ("anna", MONTAG), vorschau=v)
        self.assertEqual(status, 201, e)
        self.assertEqual([g["datum"] for g in e["gebucht"]], ["2026-12-07"])
        self.assertEqual([(n["datum"], n["grund"]) for n in e["nicht_gebucht"]], [("2026-12-04", "Bestellfrist abgelaufen")])
        self.assertEqual(self.anbieter.gesendet, [("anna", MONTAG, "bestellen")])

    def test_trotzdem_abbestellen_nur_mit_flag_und_nur_beim_abbestellen(self):
        # Entscheidung des Nutzers vom 14.12.2026: Nach Ablauf der Bestellfrist darf homebase abbestellen, aber nur nach Warnung.
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        status, e = self.senden(("anna", FREITAG), aktion="abbestellen")
        self.assertEqual(status, 201, e)
        self.assertEqual(e["nicht_gebucht"][0]["grund"], mensamax.FRIST_NEIN)
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[]], {("anna", FREITAG)}))
        for zusatz, aktion in (({"trotz_frist": "ja"}, "abbestellen"), ({"trotz_frist": True}, "abbestellen"),
                               ({"trotz_frist": ["2026-12-07"]}, "abbestellen"), ({"trotz_frist": ["2026-12-04"]}, "bestellen")):
            status, e = self.senden(("anna", FREITAG), aktion=aktion, anfrage_id=f"auftrag-{aktion}-x", zusatz=zusatz)
            self.assertEqual(status, 400, e)
        self.assertEqual(self.anbieter.trotz, [[]])  # nichts gesendet
        status, e = self.senden(("anna", FREITAG), aktion="abbestellen", anfrage_id="auftrag-0002", zusatz={"trotz_frist": ["2026-12-04"]})
        self.assertEqual(status, 201, e)
        self.assertEqual([g["kind"] for g in e["gebucht"]], ["anna"])
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[], [FREITAG]], set()))

    def test_nachfrage_von_mensamax_warnt_beim_naechsten_mal_auch_ohne_frist(self):
        # Nutzer 15.12.2026: Ohne hinterlegte Fristen fragte MensaMax nach, homebase wählte „Nein“; beim nächsten Öffnen kam wieder
        # die Bestätigung ohne Warnung (wieder „Nein“). Die Nachfrage gilt jetzt für dieses Kind und diesen Tag als bekannt.
        self.assertTrue(mensamax.FRIST_NEIN.startswith(server.FRIST_NEIN_ANFANG))
        self.anbieter.bestellt = {("anna", FREITAG), ("ben", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        v = self.vorschau(("anna", FREITAG), ("ben", FREITAG), aktion="abbestellen")
        self.assertEqual([t["bestellfrist_vorbei"] for k in v["kinder"] for t in k["tage"]], [False, False])
        status, e = self.senden(("anna", FREITAG), aktion="abbestellen")
        self.assertEqual((status, e["nicht_gebucht"][0]["grund"]), (201, mensamax.FRIST_NEIN))
        v = self.vorschau(("anna", FREITAG), ("ben", FREITAG), aktion="abbestellen")
        self.assertEqual({k["kind"]: k["tage"][0]["bestellfrist_vorbei"] for k in v["kinder"]}, {"anna": True, "ben": False})
        status, e = self.senden(("anna", FREITAG), aktion="abbestellen", anfrage_id="auftrag-0002", zusatz={"trotz_frist": ["2026-12-04"]})
        self.assertEqual(status, 201, e)
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[], [FREITAG]], {("ben", FREITAG)}))

    def test_ja_ohne_wirkung_beendet_die_empfehlung_trotzdem(self):
        # Codex-Review PR #49 (P2): Bleibt nach „Nein“ auch ein späteres „Ja“ ohne Wirkung, zählt der letzte Versuch: keine weitere
        # Empfehlung „Trotzdem abbestellen“, sondern ein Blick in MensaMax (docs/mensamax-buchen.md).
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        self.senden(("anna", FREITAG), aktion="abbestellen")
        self.assertTrue(self.vorschau(("anna", FREITAG), aktion="abbestellen")["kinder"][0]["tage"][0]["bestellfrist_vorbei"])
        self.anbieter.ablehnen = {("anna", FREITAG)}  # „Ja“ ohne Wirkung
        status, e = self.senden(("anna", FREITAG), aktion="abbestellen", anfrage_id="auftrag-0002", zusatz={"trotz_frist": ["2026-12-04"]})
        self.assertEqual((status, [n["kind"] for n in e["nicht_gebucht"] + e["unklar"]]), (201, ["anna"]))
        self.assertFalse(self.vorschau(("anna", FREITAG), aktion="abbestellen")["kinder"][0]["tage"][0]["bestellfrist_vorbei"])

    def test_ohne_datenordner_keine_gemerkte_nachfrage(self):
        # Codex-Review PR #49 (P2): Im Beispielbetrieb ohne Datenordner gibt es kein Protokoll; die Vorschau darf nicht abbrechen.
        self.assertEqual(server.Zustand.frist_gemeldet(types.SimpleNamespace(speicher=None)), frozenset())

    def test_vorschau_kennzeichnet_abgelaufene_bestellfrist_beim_abbestellen(self):
        self.zustand.einstellungen = server.einstellungen_pruefen(self.zustand.einstellungen, {
            "bestellen_tage_vorher": 1, "bestellen_bis": "06:00", "abbestellen_tage_vorher": 0, "abbestellen_bis": "08:00"})
        self.anbieter.bestellt = {("anna", FREITAG), ("anna", MONTAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        v = self.vorschau(("anna", FREITAG), ("anna", MONTAG), aktion="abbestellen")
        vorbei = {t["datum"]: (t["art"], t["bestellfrist_vorbei"]) for t in v["kinder"][0]["tage"]}
        # Jetzt Donnerstag 07:00: Bestellfrist für Freitag (Do 06:00) vorbei, für Montag (Fr 06:00) nicht.
        self.assertEqual(vorbei, {"2026-12-04": ("abbestellen", True), "2026-12-07": ("abbestellen", False)})

    def test_abgelaufene_frist_zwischen_vorschau_und_senden_stoppt_alles(self):
        self.zustand.einstellungen = server.einstellungen_pruefen(self.zustand.einstellungen, {
            "bestellen_tage_vorher": 1, "bestellen_bis": "08:00", "abbestellen_tage_vorher": 1, "abbestellen_bis": "08:00"})
        v = self.vorschau(("anna", FREITAG))
        self.assertEqual(v["anzahl"], 1)
        self.spaeter(120)
        status, e = self.senden(("anna", FREITAG), vorschau=v)
        self.assertEqual(status, 409, e)
        self.assertIn("seit der Vorschau geändert", e["fehler"])
        self.assertEqual((self.anbieter.aufrufe, self.zeilen()), ([], []))

    def test_frist_laeuft_waehrend_des_auftrags_ab_dann_wird_dieser_tag_nicht_gesendet(self):
        self.zustand.einstellungen = server.einstellungen_pruefen(self.zustand.einstellungen, {
            "bestellen_tage_vorher": 1, "bestellen_bis": "08:00", "abbestellen_tage_vorher": 1, "abbestellen_bis": "08:00"})
        self.zustand.jetzt_fest = JETZT.replace(hour=7, minute=59)  # Freitag-Frist: Donnerstag 08:00
        v = self.vorschau(("anna", FREITAG), ("ben", FREITAG), ("anna", MONTAG))
        self.assertEqual(v["anzahl"], 3)

        def spaeter(kind, tag):  # der Auftrag dauert: vor dem Versand von Ben ist es 08:01
            if kind == "ben":
                self.zustand.jetzt_fest = JETZT.replace(hour=8, minute=1)

        self.anbieter.vor_hook = spaeter
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG), ("anna", MONTAG), vorschau=v)
        self.assertEqual(status, 201, e)
        self.assertEqual(sorted((g["kind"], g["datum"]) for g in e["gebucht"]), [("anna", "2026-12-04"), ("anna", "2026-12-07")])
        self.assertEqual([(n["kind"], n["datum"]) for n in e["nicht_gebucht"]], [("ben", "2026-12-04")])
        self.assertIn("Bestellfrist ist inzwischen abgelaufen", e["nicht_gebucht"][0]["grund"])
        self.assertNotIn(("ben", FREITAG), self.anbieter.bestellt)

    def test_stand_unbekannt_oder_veraltet_ist_nicht_bestellbar(self):
        self.spaeter(60 * 40)  # 40 Stunden später: der Stand ist älter als 30 Stunden
        v = self.vorschau(("anna", FREITAG))
        self.assertEqual((v["kinder"][0]["tage"][0]["art"], v["anzahl"]), ("pruefen", 0))
        self.assertIn("Stand unbekannt", v["kinder"][0]["tage"][0]["text"])

    def test_gegenlaeufige_preisaenderung_bei_gleicher_summe_wird_nicht_gebucht(self):
        v = self.vorschau(("anna", FREITAG), ("ben", FREITAG))  # beide 3,80 €, Summe 7,60 €
        self.anbieter.preise = {}
        for kind, preis in (("anna", 480), ("ben", 280)):  # zwischenzeitlicher Abruf: Preise gegenläufig geändert, Summe gleich
            a = auswertung(MO, self.anbieter.bestellt, {FREITAG: preis}, kind)
            self.zustand.speicher.essen_speichern(kind, a["tage"], None, JETZT - timedelta(minutes=2), self.konten[kind])
        self.zustand.auffrischen()
        self.assertEqual(self.vorschau(("anna", FREITAG), ("ben", FREITAG))["summe_cent"], 760)  # Summe unverändert
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG), vorschau=v)
        self.assertEqual(status, 409, e)
        self.assertIn("seit der Vorschau geändert", e["fehler"])
        self.assertEqual((self.anbieter.aufrufe, self.zeilen()), ([], []))

    def test_vorschau_gilt_nur_fuer_die_zuordnung_zur_zeit_der_vorschau(self):
        v = self.vorschau(("anna", FREITAG))
        self.assertTrue(v["konto_stand"])
        speicher = self.zustand.speicher
        echt = speicher.mensamax_kennzeichen
        # Ein zweiter Tab ordnet Anna ein anderes MensaMax-Konto zu; Preis und Bestellstand bleiben gleich.
        speicher.mensamax_kennzeichen = lambda: {**echt(), "anna": "mensamax/neues-konto"}
        status, e = self.senden(("anna", FREITAG), vorschau=v)
        self.assertEqual(status, 409, e)
        self.assertIn("seit der Vorschau geändert", e["fehler"])
        self.assertEqual((self.anbieter.aufrufe, self.zeilen()), ([], []))

    def test_bestaetigung_ohne_einzelpreise_wird_im_lesebetrieb_abgelehnt(self):
        v = self.vorschau(("anna", FREITAG))
        koerper = {**self.tage(("anna", FREITAG)), "anfrage_id": "auftrag-0007",
                   "bestaetigt": {"tage": [{"kind": "anna", "datum": "2026-12-04"}], "summe_cent": v["summe_cent"]}}
        status, e = self.api("POST", "/api/essen/bestellen", koerper)
        self.assertEqual(status, 400)
        self.assertIn("Einzelpreise", e["fehler"])
        self.assertEqual((self.anbieter.aufrufe, self.zeilen()), ([], []))

    def test_grosser_auftrag_einmal_bestaetigt(self):
        self.stand_lesen(JETZT - timedelta(minutes=30), wochen=[MO + timedelta(weeks=i) for i in range(1, 7)])
        zeitraum = {"aktion": "bestellen", "kinder": ["anna", "ben"], "wochentage": ["mo", "di", "mi", "do", "fr"], "von": "2026-12-07"}
        status, v = self.api("POST", "/api/essen/vorschau", {**zeitraum, "bis": "2027-01-01"})  # vier Wochen, zwei Kinder
        self.assertEqual((status, v["anzahl"]), (200, 40))
        status, e = self.api("POST", "/api/essen/vorschau", {**zeitraum, "bis": "2027-01-08"})  # fünf Wochen: 50 Essen
        self.assertEqual((status, e["anzahl"]), (200, 50))
        paare = [(kind, MONTAG + timedelta(weeks=w, days=t)) for kind in ("anna", "ben") for w in range(5) for t in range(5)]
        status, ergebnis = self.senden(*paare, vorschau=e)
        self.assertEqual((status, len(ergebnis["gebucht"]), ergebnis["summe_cent"]), (201, 50, 19000))
        self.assertEqual(self.anbieter.bestellt, set(paare))
        self.assertTrue(self.senden(*paare, vorschau=e)[1]["wiederholt"])
        self.assertEqual(len(self.anbieter.aufrufe), 2)
        self.assertEqual(self.api("GET", "/api/essen/auftrag?fortschritt=1&id=auftrag-0001")[1],
                         {"gesamt": 50, "bearbeitet": 50})


class Fehlerfaelle(BuchenBasis):
    def test_fehler_beim_41_essen_behaelt_bestaetigungen_und_stoppt_letzten_block(self):
        wochen = [MONTAG + timedelta(weeks=i) for i in range(9)]
        self.stand_lesen(JETZT - timedelta(minutes=30), wochen=wochen)
        paare = [(kind, w + timedelta(days=t)) for kind in ("anna", "ben") for w in wochen for t in range(5)]

        def unterbrechen(kind, tag):
            if len(self.anbieter.gesendet) == 40:
                self.anbieter.absturz_nach_senden = True

        self.anbieter.beim_klick = unterbrechen
        status, e = self.senden(*paare)
        self.assertEqual(status, 201)
        # Gemeinsamer Kern: Ungesendete Tage der Wochen, die nach dem Abbruch nicht mehr lesbar sind, heißen „Stand unbekannt“.
        self.assertEqual((len(e["gebucht"]), len(e["unklar"]) + len(e["nicht_gebucht"])), (40, 50))
        self.assertTrue(all(u["grund"].startswith("Stand unbekannt") for u in e["unklar"][1:]), e["unklar"])
        self.assertEqual(sum(1 for b in self.zeilen() if b["gesendet"]), 41)
        self.assertEqual(e["summe_cent"], 40 * 380)
        self.assertEqual(len(self.anbieter.aufrufe), 2)

    def test_geaenderter_preis_stoppt_den_tag(self):
        v = self.vorschau(("anna", FREITAG), ("anna", MONTAG))
        self.anbieter.preise[FREITAG] = 420  # MensaMax hat den Preis nach der Vorschau geändert
        status, e = self.senden(("anna", FREITAG), ("anna", MONTAG), vorschau=v)
        self.assertEqual(status, 201, e)
        self.assertEqual([g["datum"] for g in e["gebucht"]], ["2026-12-07"])
        self.assertIn("Preis", e["nicht_gebucht"][0]["grund"])
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht", ("anna", "2026-12-07"): "bestaetigt"})
        self.assertNotIn(("anna", FREITAG), self.anbieter.bestellt)

    def test_unbekannte_seite_stoppt_alles_ohne_senden(self):
        self.anbieter.seitenfehler = "Die Bestellmarkierung hat sich geändert."
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual(status, 201, e)
        # Gemeinsamer Kern: Nichts gesendet und der Stand nicht lesbar heißt im Ergebnis „Stand unbekannt“, nie „nicht gebucht“.
        self.assertEqual((e["gebucht"], e["nicht_gebucht"]), ([], []))
        self.assertEqual(len(e["unklar"]), 2)
        self.assertTrue(all(u["grund"].startswith("Stand unbekannt") and "Nichts gesendet" in u["grund"] for u in e["unklar"]), e)
        self.assertEqual(set(self.zustaende().values()), {"nicht_gebucht"})
        self.assertEqual(self.anbieter.gesendet, [])
        # Das gescheiterte Lesen macht den Stand unbekannt (Review-Finding Codex): nie der alte Stand, nie "nicht bestellt".
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.UNBEKANNT)
        self.assertEqual(self.essen("ben", FREITAG)["status"], regeln.UNBEKANNT)

    def test_teilfehler_ein_tag_ok_einer_nicht(self):
        self.anbieter.ablehnen = {("ben", FREITAG)}
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual([g["kind"] for g in e["gebucht"]], ["anna"])
        self.assertEqual([n["kind"] for n in e["nicht_gebucht"]], ["ben"])
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt", ("ben", "2026-12-04"): "nicht_gebucht"})
        self.assertEqual(e["summe_cent"], 380)
        self.assertEqual(self.essen("ben", FREITAG)["status"], regeln.NICHT_BESTELLT)

    def test_unlesbare_seite_nach_dem_senden_ist_unklar_nie_bestellt(self):
        self.anbieter.nach_klick = None  # stehende Uhr: das Nachlesen im Hintergrund klärt den Tag hier nicht gleich
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual((e["gebucht"], e["nicht_gebucht"], [u["kind"] for u in e["unklar"]]), ([], [], ["anna"]))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})
        zustand = self.essen("anna", FREITAG)
        self.assertEqual((zustand["status"], zustand["text"]), (regeln.UNBEKANNT, "Auftrag unklar – Stand unbekannt"))
        # Auch die Woche zeigt "Stand unbekannt", nicht "nicht bestellt".
        status, antwort = self.api("GET", "/api/woche?datum=2026-12-04")
        tag = next(t for t in antwort["tage"] if t["datum"] == "2026-12-04")
        self.assertEqual(next(k["essen"]["status"] for k in tag["kinder"] if k["id"] == "anna"), regeln.UNBEKANNT)

    def test_fehlende_zugangsdaten_oder_programme_werden_vor_dem_planen_gemeldet(self):
        with patch.object(abruf._kern, "playwright_pruefen", side_effect=abruf.AbrufFehler("Playwright fehlt.")):
            status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 409)
        self.assertIn("Playwright fehlt", e["fehler"])
        self.assertIn("Es wurde nichts gesendet", e["fehler"])
        self.assertEqual((self.zeilen(), self.anbieter.aufrufe), ([], []))

    def test_browserabsturz_nach_dem_senden_ist_unklar(self):
        self.anbieter.absturz_nach_senden = True
        status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual([u["kind"] for u in e["unklar"]], ["anna"])
        self.assertEqual(e["gebucht"], [])
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})

    def test_speicherfehler_nach_dem_senden_laesst_den_eintrag_offen_und_den_tag_unbekannt(self):
        original = speicher_modul.Speicher.essen_speichern

        def kaputt(selbst, *args, **kwargs):
            raise speicher_modul.sqlite3.OperationalError("disk I/O error")

        self.zustand._nachlesen_zeit = time.monotonic()  # kein Nachlesen im Hintergrund: geprüft wird der Stand direkt nach dem Auftrag
        with patch.object(speicher_modul.Speicher, "essen_speichern", kaputt):
            status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 201, e)
        # MensaMax hat bestellt, gespeichert ist nichts davon: kein "gebucht", der Eintrag bleibt offen.
        self.assertEqual((e["gebucht"], [u["kind"] for u in e["unklar"]]), ([], ["anna"]))
        self.assertEqual(self.anbieter.bestellt, {("anna", FREITAG)})
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.UNBEKANNT)  # nicht "nicht bestellt"
        self.assertIs(original, speicher_modul.Speicher.essen_speichern)

    def test_warnung_ueber_weitere_geaenderte_tage_wird_nie_zum_erfolg(self):
        self.anbieter.nebenwirkung = {("anna", FREITAG)}
        status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual((e["gebucht"], [u["kind"] for u in e["unklar"]]), ([], ["anna"]))
        self.assertIn("nicht gesendete Tage", e["unklar"][0]["grund"])
        # Ein späterer, lesbarer Abruf zeigt den Zielzustand des gewählten Tages: Das ist kein Erfolg dieser Aktion.
        self.spaeter()
        self.stand_lesen(self.zustand.jetzt())
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht"})
        e = self.api("GET", "/api/essen/auftrag?id=auftrag-0001")[1]["ergebnis"]
        self.assertEqual(e["gebucht"], [])
        self.assertIn("nicht gesendete Tage", e["nicht_gebucht"][0]["grund"])  # die Warnung bleibt stehen

    def test_kontozuordnung_aendert_sich_waehrend_des_browserlaufs_dann_wird_nicht_gesendet(self):
        speicher = self.zustand.speicher
        echt = speicher.mensamax_kennzeichen

        def wechseln(kind, tag):  # ein anderer Tab ändert die Zuordnung, nachdem das Portal geladen ist
            speicher.mensamax_kennzeichen = lambda: {**echt(), "anna": "mensamax/anderes-konto"}

        self.anbieter.vor_hook = wechseln
        status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual((e["gebucht"], e["unklar"], [n["kind"] for n in e["nicht_gebucht"]]), ([], [], ["anna"]))
        self.assertEqual((self.anbieter.bestellt, self.anbieter.gesendet), (set(), []))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht"})

    def test_browserabsturz_vor_dem_senden_ist_nicht_gebucht(self):
        def kaputt(*args, **kwargs):
            raise RuntimeError("Browser startet nicht")

        self.zustand.buchen_fn = kaputt
        status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 201, e)
        # Gemeinsamer Kern: Nichts gesendet und der Stand nicht lesbar heißt im Ergebnis „Stand unbekannt“, nie „nicht gebucht“.
        self.assertEqual((e["gebucht"], e["nicht_gebucht"], len(e["unklar"])), ([], [], 1))
        self.assertTrue(e["unklar"][0]["grund"].startswith("Stand unbekannt"), e)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht"})


class Rueckfallstand(BuchenBasis):
    """Rückweg und Übernahme in Paket 3 (docs/bestellkern-abgleich.md 5.5): Der gemeinsame Bestellkern ergänzt Spalten in `abruf_essen`
    und `buchungen`. Der Stand vor Paket 3 (homebase PR #63) beschreibt so eine Datenbank mit benannten Spalten weiter; dieser Stand
    ergänzt die Spalten einer älteren Datenbank beim Start selbst und bestellt danach ohne Wiederholung."""

    def test_aeltere_datenbank_wird_ergaenzt_und_bestellt_ohne_wiederholung(self):
        spalten = (("abruf_essen", "menues"), ("buchungen", "menue"), ("buchungen", "preis_hinweis"))
        with closing(speicher_modul.sqlite3.connect(self.zustand.speicher.pfad)) as db, db:
            for tabelle, spalte in spalten:  # Stand vor Paket 3
                db.execute(f"ALTER TABLE {tabelle} DROP COLUMN {spalte}")
        neu = speicher_modul.Speicher(self.zustand.speicher.pfad.parent, self.zustand.speicher.basis, echt=True)
        with closing(speicher_modul.sqlite3.connect(neu.pfad)) as db:
            for tabelle, spalte in spalten:
                self.assertIn(spalte, {z[1] for z in db.execute(f"PRAGMA table_info({tabelle})")})
        self.stand_lesen(JETZT - timedelta(minutes=30))
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt", ("ben", "2026-12-04"): "bestaetigt"})
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.BESTELLT)
        status, zweite = self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual((status, zweite["wiederholt"]), (200, True))
        self.assertEqual(len(self.anbieter.gesendet), 2)


class Wiederholung(BuchenBasis):
    def test_wiederholte_ausfuehrung_bucht_nicht_doppelt(self):
        status, erste = self.senden(("anna", FREITAG))
        self.assertEqual(status, 201)
        status, zweite = self.senden(("anna", FREITAG), anfrage_id="auftrag-0001")
        self.assertEqual(status, 200, zweite)
        self.assertTrue(zweite["wiederholt"])
        self.assertEqual({k: v for k, v in zweite.items() if k != "wiederholt"}, {k: v for k, v in erste.items() if k != "wiederholt"})
        self.assertEqual(len(self.anbieter.aufrufe), 1)
        self.assertEqual(self.anbieter.gesendet, [("anna", FREITAG, "bestellen")])

    def test_wiederholung_mit_alter_vorschau_wird_nicht_ausgefuehrt(self):
        v = self.vorschau(("anna", FREITAG))
        self.senden(("anna", FREITAG), vorschau=v)
        status, zweite = self.senden(("anna", FREITAG), anfrage_id="auftrag-0001", vorschau=v)
        self.assertEqual((status, zweite["wiederholt"]), (200, True))
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_bekannte_kennung_wird_genau_einmal_beantwortet_und_nie_mit_anderer_auswahl_ausgefuehrt(self):
        # Auftrag ohne sendbare Tage (Tag ist ausgelassen): Ergebnis wird gespeichert, es gibt keine Protokollzeilen.
        samstag = date(2026, 12, 5)
        status, erste = self.senden(("anna", samstag), anfrage_id="auftrag-leer1")
        self.assertEqual((status, erste["gebucht"], self.zeilen()), (201, [], []))
        # Dieselbe Kennung mit einer anderen, gültig bestätigten Auswahl: nur das gespeicherte Ergebnis, nichts wird gesendet.
        antworten = []
        original = server.Anfrage._json

        def zaehlen(selbst, status, inhalt, extra=None):
            antworten.append(status)
            return original(selbst, status, inhalt, extra)

        with patch.object(server.Anfrage, "_json", zaehlen), patch.object(server.Anfrage, "_fehler",
                lambda selbst, status, text, extra=None: antworten.append(("fehler", status))):
            status, zweite = self.senden(("anna", FREITAG), anfrage_id="auftrag-leer1")
        self.assertEqual((status, zweite["wiederholt"]), (200, True))
        self.assertEqual(zweite["gebucht"], [])
        ende = time.monotonic() + 5  # der Server darf nach der Antwort nicht weiterarbeiten: erst abwarten, dann prüfen
        while self.zustand.auftrag_versuche("auftrag-leer1") and time.monotonic() < ende:
            time.sleep(0.02)
        self.assertEqual(antworten, [200, 200])  # Vorschau und genau eine Antwort auf den Auftrag, keine Fehlerantwort danach
        self.assertEqual((self.anbieter.aufrufe, self.zeilen(), self.anbieter.bestellt), ([], [], set()))

    def test_neue_kennung_fuer_bereits_bestellten_tag_sendet_nichts(self):
        self.senden(("anna", FREITAG))
        status, e = self.senden(("anna", FREITAG), anfrage_id="auftrag-0002")
        self.assertEqual(status, 201, e)
        self.assertEqual((e["schon_bestellt"], e["gebucht"]), (1, []))
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_offene_aktion_sperrt_denselben_tag_fuer_einen_zweiten_auftrag(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))  # bleibt "unklar"
        self.anbieter.nach_senden_defekt = set()
        status, e = self.senden(("anna", FREITAG), anfrage_id="auftrag-0002", vorschau={
            "kinder": [{"kind": "anna", "tage": [{"datum": "2026-12-04", "art": "bestellen", "preis_cent": 380}]}], "summe_cent": 380,
            "konto_stand": buchen.konto_stand(self.zustand.speicher.mensamax_kennzeichen(), ["anna"])})
        self.assertEqual(status, 409, e)
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_verlorene_antwort_wird_ueber_die_kennung_geklaert(self):
        self.senden(("anna", FREITAG))
        status, antwort = self.api("GET", "/api/essen/auftrag?id=auftrag-0001")
        self.assertEqual((status, antwort["status"], len(antwort["ergebnis"]["gebucht"])), (200, "fertig", 1))
        # Eine nie angekommene Kennung bleibt "unbekannt" und wird verworfen (wie im Simulator).
        status, antwort = self.api("GET", "/api/essen/auftrag?id=nie-angekommen")
        self.assertEqual(antwort["status"], "unbekannt")

    def test_auftragsabfrage_prueft_zeilen_und_verwirft_in_derselben_transaktion(self):
        sp = self.zustand.speicher
        original = speicher_modul.Speicher.anfrage_klaeren
        offen = []

        def pruefen(selbst, *args, **kwargs):
            offen.append(getattr(selbst._offen, "db", None) is not None)  # läuft die Prüfung in der Transaktion der Zeilenabfrage?
            return original(selbst, *args, **kwargs)

        with patch.object(speicher_modul.Speicher, "anfrage_klaeren", pruefen):
            self.assertEqual(self.api("GET", "/api/essen/auftrag?id=nie-gesehen-01")[1]["status"], "unbekannt")
        self.assertEqual(offen, [True])
        # Wer danach planen will, sieht die verworfene Kennung und sendet nichts.
        status, e = self.senden(("anna", FREITAG), anfrage_id="nie-gesehen-01")
        self.assertEqual(status, 409, e)
        self.assertEqual((self.anbieter.aufrufe, self.zeilen(), sp.anfrage_verworfen("nie-gesehen-01")), ([], [], True))

    def test_auftrag_mit_aktionsprotokoll_wird_nie_als_unbekannt_verworfen(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))
        status, antwort = self.api("GET", "/api/essen/auftrag?id=auftrag-0001")
        self.assertEqual((antwort["status"], len(antwort["ergebnis"]["unklar"])), ("fertig", 1))
        self.assertFalse(self.zustand.speicher.anfrage_verworfen("auftrag-0001"))

    def test_zwei_gleichzeitige_sendungen_derselben_kennung_laufen_einmal(self):
        laeuft, weiter = threading.Event(), threading.Event()
        original = self.anbieter.__call__

        def blockiert(*args, **kwargs):
            laeuft.set()
            weiter.wait(10)
            return original(*args, **kwargs)

        self.zustand.buchen_fn = blockiert
        self.addCleanup(weiter.set)
        v = self.vorschau(("anna", FREITAG))
        ergebnisse = []
        erster = threading.Thread(target=lambda: ergebnisse.append(self.senden(("anna", FREITAG), vorschau=v)))
        erster.start()
        self.assertTrue(laeuft.wait(10))
        status, antwort = self.senden(("anna", FREITAG), vorschau=v)  # erneutes Senden, während der erste noch läuft
        self.assertEqual((status, antwort["status"]), (202, "laeuft"))
        status, stand = self.api("GET", "/api/essen/auftrag?id=auftrag-0001")
        self.assertEqual(stand["status"], "laeuft")
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.UNBEKANNT)  # während des Auftrags: Stand unbekannt
        weiter.set()
        erster.join(10)
        self.assertEqual(ergebnisse[0][0], 201)
        self.assertEqual(len(self.anbieter.gesendet), 1)


class Neustart(BuchenBasis):
    def neuer_zustand(self):
        """Neustart: neuer Zustand auf demselben Datenordner."""
        zustand = server.Zustand(None, dict(test_api.CODES), self.zustand.jetzt(), self.ordner.name, basis_roh=roh_zwei_kinder(), echt=True,
                                 geheim_fabrik=lambda: self.ablage, buchen=True, buchen_fn=self.anbieter)
        self.server.shutdown()
        self.server.server_close()
        self.zustand = zustand
        self.server = server.erzeugen(zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.eltern = self.anmelden(test_api.ELTERN)

    def test_neustart_mit_gesendet_liest_nach_und_wiederholt_nie(self):
        # Zustand wie nach einem Absturz: gesendet gespeichert, kein Ergebnis. MensaMax hat die Bestellung angenommen.
        self.assertIsNone(self.zustand.speicher.buchung_planen("absturz-0001", "bestellen", [("anna", "2026-12-04", 380)], JETZT, self.zustand.speicher.mensamax_kennzeichen()))
        self.zustand.speicher.buchung_senden("absturz-0001", "anna", "2026-12-04", JETZT)
        self.anbieter.bestellt.add(("anna", FREITAG))
        self.spaeter()  # der Neustart passiert später als das Senden
        self.neuer_zustand()
        self.zustand._nachlesen_zeit = time.monotonic()  # erst prüfen, was ohne Nachlesen angezeigt wird
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "gesendet"})
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.UNBEKANNT)  # offen: nie "nicht bestellt"
        self.zustand._nachlesen_zeit = None
        self.zustand.auffrischen()  # stößt das Nachlesen an (nur lesen)
        self.abwarten()
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        self.assertEqual((self.anbieter.aufrufe, self.anbieter.gesendet), ([], []))  # nie erneut gesendet
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.BESTELLT)
        status, antwort = self.api("GET", "/api/essen/auftrag?id=absturz-0001")
        self.assertEqual(len(antwort["ergebnis"]["gebucht"]), 1)

    def test_neustart_mit_gesendet_ohne_wirkung_wird_nicht_gebucht(self):
        self.zustand.speicher.buchung_planen("absturz-0002", "bestellen", [("anna", "2026-12-04", 380)], JETZT, self.zustand.speicher.mensamax_kennzeichen())
        self.zustand.speicher.buchung_senden("absturz-0002", "anna", "2026-12-04", JETZT)
        self.spaeter()
        self.neuer_zustand()
        self.zustand.auffrischen()
        self.abwarten()
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht"})
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.NICHT_BESTELLT)

    def test_nachlesen_ohne_lesbare_seite_laesst_den_tag_unklar(self):
        self.zustand.speicher.buchung_planen("absturz-0003", "bestellen", [("anna", "2026-12-04", 380)], JETZT, self.zustand.speicher.mensamax_kennzeichen())
        self.zustand.speicher.buchung_senden("absturz-0003", "anna", "2026-12-04", JETZT)
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."
        self.spaeter()
        self.neuer_zustand()
        self.zustand.auffrischen()
        self.abwarten()
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "gesendet"})
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.UNBEKANNT)

    def test_kontowechsel_nach_dem_senden_klaert_nicht_mit_dem_stand_des_neuen_kontos(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})
        self.anbieter.nach_senden_defekt = set()
        self.spaeter()
        original = self.zustand.speicher.mensamax_kennzeichen
        self.zustand.speicher.mensamax_kennzeichen = lambda: {**original(), "anna": "anderes-konto"}  # Zuordnung geändert
        self.zustand._nachlesen_zeit = time.monotonic()
        self.stand_lesen(self.zustand.jetzt())  # frischer, lesbarer Abruf (Anbieter hat bestellt)
        self.zustand.auffrischen()
        # Der Eintrag schließt ohne Erfolgsmeldung (nie "bestätigt" mit dem Stand des neuen Kontos) und sperrt den Tag nicht ewig.
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht"})
        self.assertIn("Konto des Kindes wurde nach dem Senden geändert", self.zeilen()[0]["grund"])
        self.assertEqual(self.zustand.speicher.buchungen(nur_offen=True), [])
        self.assertEqual(buchen.offene_wochen(self.zustand.speicher, date(2026, 12, 4)), [])
        self.assertNotEqual(self.essen("anna", FREITAG)["status"], regeln.UNBEKANNT)

    def test_klaerung_laeuft_nach_dem_start_ohne_dass_jemand_die_app_oeffnet(self):
        sp = self.zustand.speicher
        sp.buchung_planen("absturz-0010", "bestellen", [("anna", "2026-12-04", 380)], JETZT, sp.mensamax_kennzeichen())
        sp.buchung_senden("absturz-0010", "anna", "2026-12-04", JETZT)
        self.anbieter.bestellt.add(("anna", FREITAG))
        self.spaeter()
        self.neuer_zustand()
        self.zustand.hintergrund_starten(intervall=0.05)
        self.addCleanup(self.zustand.hintergrund_beenden)  # läuft vor dem Entfernen der Ersatzfunktionen
        ende = time.monotonic() + 15
        while self.zustaende().get(("anna", "2026-12-04")) != "bestaetigt" and time.monotonic() < ende:
            time.sleep(0.05)  # keine einzige Anfrage an den Server: nur der Hintergrundlauf arbeitet
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        self.assertEqual((self.anbieter.aufrufe, self.anbieter.gesendet), ([], []))  # nur gelesen, nie gesendet

    def test_neustart_mit_geplant_war_nie_gesendet(self):
        self.zustand.speicher.buchung_planen("absturz-0004", "bestellen", [("anna", "2026-12-04", 380)], JETZT, self.zustand.speicher.mensamax_kennzeichen())
        self.neuer_zustand()
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht"})
        self.assertEqual(self.anbieter.gesendet, [])
        antwort = self.api("GET", "/api/essen/auftrag?id=absturz-0004")[1]
        self.assertEqual(len(antwort["ergebnis"]["nicht_gebucht"]), 1)

    def test_unklar_wird_durch_den_naechsten_abruf_geklaert(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})
        self.spaeter()
        self.anbieter.nach_senden_defekt = set()
        self.zustand._nachlesen_zeit = time.monotonic()  # kein automatisches Nachlesen: hier stößt der Abruf es an
        status, antwort = self.api("POST", "/api/quellen/mensamax/abrufen", {"woche": "2026-11-30"})
        self.assertEqual(status, 202, antwort)
        self.abwarten()
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})  # der Anbieter hatte bestellt
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.BESTELLT)

    def test_ohne_nachweis_geschlossene_sendung_bleibt_stand_unbekannt(self):
        # Review PR #64: Bleibt eine Sendung bis zum Wochenwechsel offen, schließt die Klärung sie als „nicht gebucht“ (manuell). Der Abruf
        # von VOR dem Senden darf den Tag danach nicht als „nicht bestellt“ zeigen; erst ein späterer Abruf belegt ihn.
        self.zustand.speicher.buchung_planen("absturz-0005", "bestellen", [("anna", "2026-12-04", 380)], JETZT, self.zustand.speicher.mensamax_kennzeichen())
        self.zustand.speicher.buchung_senden("absturz-0005", "anna", "2026-12-04", JETZT)  # Absturz nach dem Senden, kein Abruf danach
        self.zustand.jetzt_fest = JETZT + timedelta(days=4)  # Montag: die Woche ist vorbei, das erlaubte Höchstalter des Abrufs gilt noch
        self.neuer_zustand()
        self.zustand._nachlesen_zeit = time.monotonic()  # kein automatisches Nachlesen
        status, _ = self.api("PUT", "/api/einstellungen", {"mensamax_max_alter_stunden": 168})
        self.assertEqual(status, 200)
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "nicht_gebucht"})
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.UNBEKANNT)
        status, antwort = self.api("GET", "/api/woche?datum=2026-12-04")
        tag = next(t for t in antwort["tage"] if t["datum"] == "2026-12-04")
        self.assertEqual(next(k["essen"]["status"] for k in tag["kinder"] if k["id"] == "anna"), regeln.UNBEKANNT)
        self.assertEqual(self.anbieter.gesendet, [])
        # Ein Abruf nach dem Senden belegt den Stand wieder.
        self.stand_lesen(self.zustand.jetzt())
        self.assertEqual(self.essen("anna", FREITAG)["status"], regeln.NICHT_BESTELLT)

    def test_nachlesen_per_knopf(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))
        self.anbieter.nach_senden_defekt = set()
        self.spaeter()
        self.zustand._nachlesen_zeit = time.monotonic()  # kein automatisches Nachlesen: hier stößt der Knopf es an
        status, antwort = self.api("POST", "/api/essen/nachlesen", {})
        self.assertEqual(status, 202, antwort)
        self.abwarten()
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        status, antwort = self.api("POST", "/api/essen/nachlesen", {})
        self.assertEqual((status, antwort["offen"]), (200, False))


class RechteUndSchalter(BuchenBasis):
    def test_ohne_anmeldung_401(self):
        for pfad in ("/api/essen/vorschau", "/api/essen/bestellen", "/api/essen/nachlesen"):
            with self.subTest(pfad=pfad):
                koerper = {**self.tage(("anna", FREITAG)), "anfrage_id": "auftrag-0001"}
                self.assertEqual(self.api("POST", pfad, koerper, keks="")[0], 401)
        self.assertEqual(self.api("GET", "/api/essen/auftrag?id=auftrag-0001", keks="")[0], 401)
        self.assertEqual((self.anbieter.aufrufe, self.zeilen()), ([], []))

    def test_kuechentablet_bestellt_wie_eltern_und_nie_doppelt(self):
        # Entscheidung vom 07.12.2026: Das Küchentablet bestellt mit derselben Vorschau und Bestätigung wie die Eltern.
        self.eltern = self.anmelden(test_api.FAMILIE)
        ohne_bestaetigung = {**self.tage(("anna", FREITAG)), "anfrage_id": "tablet-0001"}
        self.assertEqual(self.api("POST", "/api/essen/bestellen", ohne_bestaetigung)[0], 400)
        self.assertEqual(self.anbieter.aufrufe, [])
        status, e = self.senden(("anna", FREITAG), anfrage_id="tablet-0002")
        self.assertEqual(status, 201, e)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        aufrufe = len(self.anbieter.aufrufe)
        status, e = self.senden(("anna", FREITAG), anfrage_id="tablet-0002")  # doppelt gedrückt
        self.assertEqual((status, e["wiederholt"]), (200, True))
        self.assertEqual(len(self.anbieter.aufrufe), aufrufe)
        status, auftrag = self.api("GET", "/api/essen/auftrag?id=tablet-0002")
        self.assertEqual((status, auftrag["status"]), (200, "fertig"))

    def test_sitzung_meldet_buchen(self):
        self.assertTrue(self.api("GET", "/api/sitzung")[1]["buchen"])

    def test_belegte_sperre_meldet_sofort_und_plant_nichts(self):
        with abruf.allein(self.zustand.datenordner):
            status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 409, e)
        self.assertIn("Abruf läuft", e["fehler"])
        self.assertEqual((self.zeilen(), self.anbieter.aufrufe), ([], []))
        # Gemeinsamer Kern: Eine Ablehnung ohne Versand ist endgültig; dieselbe Kennung sendet nie, eine neue läuft normal.
        status, e = self.senden(("anna", FREITAG))
        self.assertEqual(status, 409, e)
        self.assertIn("nichts gesendet", e["fehler"])
        status, e = self.senden(("anna", FREITAG), anfrage_id="auftrag-0002")
        self.assertEqual(status, 201, e)

    def test_umplanen_bleibt_im_lesebetrieb_gesperrt(self):
        status, e = self.api("POST", "/api/termine/gabc/vorschau", {})
        self.assertEqual(status, 409)

    def test_unvollstaendige_oder_falsche_eingaben(self):
        for koerper in ({"aktion": "bestellen", "tage": [{"kind": "anna", "datum": "2026-12-04"}]},  # ohne Kennung und Bestätigung
                        {"aktion": "loeschen", "tage": [{"kind": "anna", "datum": "2026-12-04"}], "anfrage_id": "auftrag-0001"},
                        {"aktion": "bestellen", "tage": [{"kind": "fremd", "datum": "2026-12-04"}], "anfrage_id": "auftrag-0001",
                         "bestaetigt": {"tage": [], "summe_cent": 0}}):
            with self.subTest(koerper=koerper):
                self.assertEqual(self.api("POST", "/api/essen/bestellen", koerper)[0], 400)
        self.assertEqual((self.zeilen(), self.anbieter.aufrufe), ([], []))


class NachlesenImBeispielbetrieb(test_api.ServerTest):
    def test_ohne_datenordner_verstaendlich_abgelehnt(self):
        # Codex-Review PR #15: Nachlesen ist auch ohne Buchen erlaubt, aber der Beispielbetrieb hat keinen Speicher.
        antwort, inhalt = self.anfrage("POST", "/api/essen/nachlesen", {}, keks=self.anmelden(test_api.ELTERN))
        self.assertEqual(antwort.status, 409, inhalt)
        self.assertIn("Lesebetrieb", json.loads(inhalt)["fehler"])


class Ausgeschaltet(BuchenBasis):
    BUCHEN = False

    def test_ohne_schalter_bleibt_alles_gesperrt_wie_im_lesebetrieb(self):
        self.assertFalse(self.api("GET", "/api/sitzung")[1]["buchen"])
        for pfad in ("/api/essen/vorschau", "/api/essen/bestellen"):
            status, e = self.api("POST", pfad, {**self.tage(("anna", FREITAG)), "anfrage_id": "auftrag-0001"})
            self.assertEqual(status, 409, pfad)
            self.assertIn("Lesebetrieb", e["fehler"])
            self.assertEqual(self.api("POST", pfad, {}, keks=self.anmelden(test_api.FAMILIE))[0], 409)
        # Nachlesen sendet nie und bleibt erlaubt, auch fürs Küchentablet; ohne offene Aufträge gibt es nichts zu tun.
        status, e = self.api("POST", "/api/essen/nachlesen", {})
        self.assertEqual((status, e["offen"]), (200, False), e)
        status, e = self.api("POST", "/api/essen/nachlesen", {}, keks=self.anmelden(test_api.FAMILIE))
        self.assertEqual((status, e["offen"]), (200, False), e)
        self.assertEqual((self.zeilen(), self.anbieter.aufrufe), ([], []))

    def test_offener_auftrag_wird_ohne_schalter_nur_lesend_geklaert(self):
        """Rückweg zu Windows (ADR 0007): Buchen aus, offene Aufträge trotzdem nachlesen. Gesendet wird dabei nie etwas."""
        sp = self.zustand.speicher
        sp.buchung_planen("absturz-0010", "bestellen", [("anna", "2026-12-04", 380)], JETZT, sp.mensamax_kennzeichen())
        sp.buchung_senden("absturz-0010", "anna", "2026-12-04", JETZT)  # Absturz nach dem Senden, danach Neustart ohne Schalter
        self.anbieter.bestellt.add(("anna", FREITAG))  # MensaMax hat den Klick ausgeführt
        self.spaeter()
        self.zustand._nachlesen_zeit = time.monotonic()  # kein automatisches Nachlesen: hier stößt der Knopf es an
        status, antwort = self.api("POST", "/api/essen/nachlesen", {})
        self.assertEqual(status, 202, antwort)
        self.abwarten()
        self.zustand.auffrischen()
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        self.assertEqual(self.anbieter.aufrufe, [])  # nur gelesen, nichts gesendet
        self.assertTrue(self.anbieter.lesen_aufrufe)

    def test_offene_aktion_bleibt_auch_ohne_schalter_stand_unbekannt(self):
        sp = self.zustand.speicher
        sp.buchung_planen("absturz-0009", "bestellen", [("anna", "2026-12-04", 380)], JETZT, sp.mensamax_kennzeichen())
        sp.buchung_senden("absturz-0009", "anna", "2026-12-04", JETZT)  # Absturz nach dem Senden, danach Neustart ohne Schalter
        status, antwort = self.api("GET", "/api/tag?datum=2026-12-04")
        essen = next(k["essen"] for k in antwort["tag"]["kinder"] if k["id"] == "anna")
        self.assertEqual((status, essen["status"]), (200, regeln.UNBEKANNT))
        self.assertEqual(self.api("GET", "/api/essen/auftrag?id=absturz-0009")[1]["status"], "fertig")
        self.assertEqual(self.anbieter.aufrufe, [])  # ohne Schalter wird nichts gesendet (nachgelesen wird nur lesend)

    def test_buchen_gibt_es_nicht_ohne_lesebetrieb(self):
        with self.assertRaisesRegex(ValueError, "nur im Lesebetrieb"):
            server.Zustand(None, dict(test_api.CODES), JETZT, None, buchen=True)


class Aktionsprotokoll(BuchenBasis):
    def test_protokoll_enthaelt_zustand_zeiten_und_keine_zugangsdaten(self):
        self.senden(("anna", FREITAG), ("ben", FREITAG))
        zeilen = self.zeilen()
        self.assertEqual([(z["zustand"], z["aktion"], z["preis_cent"]) for z in zeilen], [("bestaetigt", "bestellen", 380)] * 2)
        for z in zeilen:
            self.assertTrue(z["geplant"] and z["gesendet"] and z["beendet"])
        text = json.dumps(zeilen) + json.dumps(self.zustand.speicher.protokoll(100), default=str)
        self.assertNotIn("kennwort", text.lower())
        self.assertNotIn("anna-test", text)  # Benutzername des Kontos

    def test_loeschfrist_nach_einem_jahr_nur_fuer_abgeschlossene(self):
        self.senden(("anna", FREITAG))
        self.zustand.speicher.buchung_planen("offen-0001", "bestellen", [("ben", "2026-12-04", 380)], JETZT)
        spaeter = JETZT + timedelta(days=400)
        self.zustand.speicher.aufraeumen(spaeter)
        self.assertEqual(self.zustaende(), {("ben", "2026-12-04"): "geplant"})  # offene bleiben, abgeschlossene sind gelöscht

    def test_loeschfrist_behaelt_teilweise_offenen_auftrag_ganz(self):
        # Review LunchLoop PR #37 (P2): Ein alter Auftrag mit einer bestätigten und einer offenen Zeile bleibt ganz, sonst verlöre
        # klaeren beim Neuaufbau des Ergebnisses die bestätigten Tage. Nach der Klärung wird er als Ganzes gelöscht.
        sp = self.zustand.speicher
        sp.buchung_planen("gemischt-0001", "bestellen", [("anna", "2026-12-04", 380), ("ben", "2026-12-04", 380)], JETZT)
        sp.buchung_setzen("gemischt-0001", "anna", "2026-12-04", "bestaetigt", None, JETZT)
        sp.buchung_senden("gemischt-0001", "ben", "2026-12-04", JETZT)
        spaeter = JETZT + timedelta(days=400)
        sp.aufraeumen(spaeter)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt", ("ben", "2026-12-04"): "gesendet"})
        sp.bestellanfrage_speichern("gemischt-0001", {"gebucht": []}, JETZT)
        sp.buchung_setzen("gemischt-0001", "ben", "2026-12-04", "nicht_gebucht", "x", spaeter)
        sp.bestellanfrage_ersetzen("gemischt-0001", {"gebucht": ["anna"]}, spaeter)  # wie ergebnis_erneuern beim Klären
        # Review LunchLoop PR #37 (P2): Ein spät geklärter Auftrag zählt ab seiner Klärung; Zeilen und Ergebnis bleiben gemeinsam ...
        sp.aufraeumen(spaeter + timedelta(days=1))
        self.assertEqual(len(self.zustaende()), 2)
        self.assertIsNotNone(sp.bestellanfrage_laden("gemischt-0001"))
        # ... und verschwinden gemeinsam ein Jahr nach der Klärung.
        sp.aufraeumen(spaeter + timedelta(days=366))
        self.assertEqual(self.zustaende(), {})
        self.assertIsNone(sp.bestellanfrage_laden("gemischt-0001"))


class BuchenKlaerenTests(BuchenBasis):
    def test_klaeren_liest_laufende_auftraege_erst_nach_den_zeilen(self):
        sp = self.zustand.speicher
        sp.buchung_planen("beginnt-0001", "bestellen", [("anna", "2026-12-04", 380)], JETZT, sp.mensamax_kennzeichen())
        original = speicher_modul.Speicher.buchungen
        reihenfolge = []

        def beobachten(selbst, *args, **kwargs):
            reihenfolge.append("zeilen")
            return original(selbst, *args, **kwargs)

        def laufend():
            reihenfolge.append("laufend")
            return {"beginnt-0001"}  # der Auftrag ist (inzwischen) als laufend gemeldet

        with patch.object(speicher_modul.Speicher, "buchungen", beobachten):
            geklaert = buchen.klaeren(sp, sp.daten(), laufend, JETZT)
        self.assertEqual((geklaert, reihenfolge[:2]), (0, ["zeilen", "laufend"]))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "geplant"})  # nicht als liegen geblieben abgeschlossen

    def test_klaeren_speichert_zeile_und_ergebnis_gemeinsam(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})
        self.anbieter.nach_senden_defekt = set()
        self.spaeter()
        self.zustand._nachlesen_zeit = time.monotonic()
        original = speicher_modul.Speicher.bestellanfrage_ersetzen

        def kaputt(selbst, *args, **kwargs):
            raise speicher_modul.sqlite3.OperationalError("disk I/O error")

        with patch.object(speicher_modul.Speicher, "bestellanfrage_ersetzen", kaputt):
            with self.assertRaises(speicher_modul.sqlite3.OperationalError):
                self.stand_lesen(self.zustand.jetzt())  # lesbarer Abruf nach dem Senden: der Tag ist bestellt; das Klären scheitert
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})  # nichts halb gespeichert: bleibt offen
        self.zustand.auffrischen()  # nächster Versuch klärt beides
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        self.assertEqual(len(self.api("GET", "/api/essen/auftrag?id=auftrag-0001")[1]["ergebnis"]["gebucht"]), 1)
        self.assertIs(original, speicher_modul.Speicher.bestellanfrage_ersetzen)

    def test_mensamax_zuordnung_aendert_sich_nicht_waehrend_ein_auftrag_laeuft(self):
        laeuft, weiter = threading.Event(), threading.Event()
        original = self.anbieter.__call__

        def gebremst(*args, **kwargs):
            laeuft.set()  # der Browser ist angemeldet, der Klick steht noch aus
            weiter.wait(10)
            return original(*args, **kwargs)

        self.zustand.buchen_fn = gebremst
        self.addCleanup(weiter.set)
        faden = threading.Thread(target=lambda: self.senden(("anna", FREITAG)))
        faden.start()
        self.assertTrue(laeuft.wait(10))
        status, f = self.api("GET", "/api/familie")
        self.assertEqual(status, 200)
        f["kinder"][0]["mensamax"] = {**f["kinder"][0]["mensamax"], "benutzer": "anna-neues-konto"}
        koerper = {"stand": f["stand"], "personen": f["personen"], "kinder": f["kinder"], "kalender": f["kalender"]}
        status, e = self.api("PUT", "/api/familie", koerper)
        self.assertEqual(status, 409, e)
        self.assertIn("Bestellung bei MensaMax", e["fehler"])
        # Andere Änderungen am Profil bleiben möglich (hier: Name geändert, Zuordnung unverändert).
        f["kinder"][0]["mensamax"]["benutzer"] = "anna-test"
        f["kinder"][0]["name"] = "Anna S."
        status, e = self.api("PUT", "/api/familie", {**koerper, "kinder": f["kinder"]})
        self.assertEqual(status, 200, e)
        weiter.set()
        faden.join(15)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})
        # Nach dem Auftrag ist der Wechsel erlaubt.
        status, f = self.api("GET", "/api/familie")
        f["kinder"][0]["mensamax"]["benutzer"] = "anna-neues-konto"
        status, e = self.api("PUT", "/api/familie", {"stand": f["stand"], "personen": f["personen"], "kinder": f["kinder"],
                                                     "kalender": f["kalender"]})
        self.assertEqual(status, 200, e)

    def test_abschluss_und_profil_speichern_blockieren_sich_nicht(self):
        """Sperrreihenfolge: erst die Speichersperre, dann die Datenbank (sonst warten Buchungsabschluss und Profil aufeinander)."""
        sp = self.zustand.speicher
        fertig, weiter = threading.Event(), threading.Event()
        original = self.anbieter.__call__

        def gebremst(*args, **kwargs):
            ergebnis = original(*args, **kwargs)
            fertig.set()  # der Browserlauf ist vorbei, der Abschluss steht an
            weiter.wait(10)
            return ergebnis

        self.zustand.buchen_fn = gebremst
        self.addCleanup(weiter.set)
        ergebnisse = []
        faden = threading.Thread(target=lambda: ergebnisse.append(self.senden(("anna", FREITAG))))
        faden.start()
        self.assertTrue(fertig.wait(10))
        with sp.sperre:  # wie das Speichern von "Familie und Quellen": erst die Sperre, dann die Datenbank
            weiter.set()
            time.sleep(0.3)  # der Abschluss will jetzt die Sperre
            start = time.monotonic()
            with sp._verbindung() as db:  # die Datenbank darf der Abschluss nicht schon festhalten
                db.execute("INSERT OR REPLACE INTO meta VALUES ('test-profil', '1')")
            self.assertLess(time.monotonic() - start, 3)
        faden.join(15)
        self.assertEqual(ergebnisse[0][0], 201)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt"})

    def test_abruf_vor_dem_senden_klaert_nichts(self):
        self.zustand.speicher.buchung_planen("a-0001", "bestellen", [("anna", "2026-12-04", 380)], JETZT, self.zustand.speicher.mensamax_kennzeichen())
        self.zustand.speicher.buchung_senden("a-0001", "anna", "2026-12-04", JETZT)
        self.zustand.speicher.buchung_setzen("a-0001", "anna", "2026-12-04", "unklar", None, JETZT)
        daten = self.zustand.speicher.daten()  # Stand von JETZT - 1 Stunde: vor dem Senden gelesen
        self.assertEqual(buchen.klaeren(self.zustand.speicher, daten, set, JETZT), 0)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "unklar"})


# ---------------------------------------------------------------- Klickablauf im Browser (lokale Testseite)
class LokalerAnbieterPortal(mensamax.Portal):
    """Erfundene MensaMax-Wochenseite mit Bestätigungsdialog. "Server" ist ein Python-Dict; ein Neuladen zeichnet die Seite daraus."""

    def __init__(self, page, start: date, bestellt: set | None = None, preise: dict | None = None):
        self.page = self.frame = page
        self.start = start
        self.bestellt = set(bestellt or ())
        self.preise = dict(preise or {})
        self.ablehnen: set[date] = set()
        self.gesperrt: set[date] = set()
        self.ohne_knopf: set[date] = set()
        self.titel_bestellt = "Stornieren"  # Aufschrift der Aktion an einem bestellten Tag
        self.ohne_gericht: set[date] = set()
        self.dialogtext: str | None = None
        self.nach_senden_defekt = False
        self.klicks: list[str] = []
        self.markierung = "tdselected"
        self.mitaendern: set[date] = set()  # Seite ändert beim Klick auch andere Tage (z. B. Sammelstorno)
        self.preise_nach_klick: dict[date, int] = {}  # Preisänderungen, die MensaMax nach dem ersten Klick vornimmt
        self.neu_geladen = False
        self.frist_vorbei: set[date] = set()  # Klick zeigt die Meldung „Bestellfrist ist bereits abgelaufen …“ im Fenster der Seite
        self.meldung_roh: str | None = None  # eigener Aufbau der Meldung (Knöpfe #ja/#nein), ohne äußeres Dialogelement
        self.ja_ohne_wirkung = False  # „Ja“ schließt die Meldung, MensaMax ändert aber nichts
        self.fremder_ja = False  # ein weiterer sichtbarer „Ja“-Knopf außerhalb der Meldung (zählt seine Klicks)
        self.vorab_html = ""  # zusätzliches HTML vor der Tabelle (z. B. ausgeblendete Meldungsvorlage)
        self.meldung_bleibt = False  # „Nein“ schließt die Meldung nicht
        self.nach_neuladen = False  # wie echtes MensaMax über das Internet: Seite lädt erst nach über 2,5 s neu, dann die Meldung
        self.hinweis_nach_klick: str | None = None  # Klick zeigt nur einen schwebenden Hinweis ohne Rückfrage und ändert nichts
        self.hinweis_nach_rueckfrage: str | None = None  # erst die bekannte Rückfrage (confirm), dann nur dieser Hinweis, keine Änderung
        self.hinweis_ort: str | None = None  # CSS-Auswahl des vorhandenen Bereichs, in den der Hinweis kommt (sonst body)
        self.hinweis_schwebend = True
        self.anfrage_nach_klick = False  # Klick schickt eine Anfrage (POST PlanForm.aspx) an einen erfundenen Server
        self.skriptfehler_nach_klick = False  # Klick löst einen Skriptfehler der Seite aus (Funktion fehlt)
        self.portaltext_fehler_nach_klick = False  # Klick löst Skript- und Konsolenfehler mit freiem Text der Seite aus (Namen, Beträge)
        self.hinweis_fenster_html: str | None = None  # Klick öffnet nur dieses neue Fenster (HTML), ändert nichts  # Hinweis selbst position: fixed (sonst schlichter Text im Bereich)
        self.meldung_text = ("Die Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für diesen Tag ist nicht mehr möglich."
                             "<br>Wollen Sie diese Bestellung tatsächlich löschen?")
        # Wie echtes MensaMax (Seitencode gelesen am 16.12.2026): Der Knopf ruft „showBitteWarten();addMenu(…)“. addMenu färbt die
        # Zelle sofort selbst um (abbestellen: „tdSelected3“, rot) und lädt dann die Seite mit der Aktion neu. Erst die Antwort des
        # Servers zeigt das Ergebnis oder, nach Ablauf der Bestellfrist, das Fenster „Meldung“ mit „Ja“/„Nein“ (beide laden neu).
        self.wie_mensamax = False
        self.antwortzeit = 1.0  # Sekunden bis zur Antwort des Servers auf eine Aktion (echtes MensaMax über das Internet)
        self._server: ThreadingHTTPServer | None = None
        page.expose_function("server_klick", self._klick)
        self.zeichnen()

    def _seite_ausliefern(self, adresse: str) -> str:
        """Erfundener Server für wie_mensamax: führt Aktionen aus der Adresse aus und liefert die neu gezeichnete Seite."""
        werte = {k: v[0] for k, v in parse_qs(urlsplit(adresse).query).items()}
        meldung = ""
        if werte.get("action") in ("save", "delete") and (zelle_id := werte.get("zelle", "")):
            tag = date(int(zelle_id[2:6]), int(zelle_id[6:8]), int(zelle_id[8:10]))
            if werte["action"] == "delete" and tag in self.frist_vorbei and werte.get("ja") != "1":
                ja = f"PlanForm.aspx?action=delete&zelle={zelle_id}&ja=1"
                meldung = (f'<div role="dialog" id="meldung" style="position:absolute;top:80px;left:80px"><span>Meldung</span>'
                           f'<div>{self.meldung_text}</div><input type="button" value="Ja" id="ja" '
                           f'onclick="document.location = {html.escape(json.dumps(ja))}">'
                           f'<input type="button" value="Nein" id="nein" onclick="document.location = \'PlanForm.aspx\'"></div>')
            elif not (werte.get("ja") == "1" and self.ja_ohne_wirkung):
                self._klick(zelle_id)
        return self._html(meldung)

    def _server_starten(self) -> None:
        portal = self

        class Antwort(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if "action=" in self.path:
                    time.sleep(portal.antwortzeit)  # die alte Seite bleibt so lange stehen, mit vorläufig gefärbter Zelle
                if self.path == "/":
                    daten = (b'<!doctype html><html><body><iframe name="contentFrame" src="/mensamax/PlanForm.aspx" '
                             b'style="width:1000px;height:700px"></iframe></body></html>')
                else:
                    daten = portal._seite_ausliefern(self.path).encode() if self.path.startswith("/mensamax/") else b""
                try:
                    self.send_response(200 if daten else 404)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(daten)))
                    self.end_headers()
                    self.wfile.write(daten)
                except (BrokenPipeError, ConnectionResetError):  # Browser hat die Anfrage abgebrochen (z. B. Neuladen der Woche)
                    pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Antwort)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def schliessen(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    def _klick(self, zelle_id: str) -> dict:
        tag = date(int(zelle_id[2:6]), int(zelle_id[6:8]), int(zelle_id[8:10]))
        self.klicks.append(zelle_id)
        if tag in self.ablehnen:
            return {}
        self.bestellt.symmetric_difference_update({tag} | self.mitaendern)
        self.preise.update(self.preise_nach_klick)
        aenderungen = {f"td{t:%Y%m%d}_{(t - self.start).days + 1}": f"{p // 100},{p % 100:02d} €" for t, p in self.preise_nach_klick.items()}
        self.preise_nach_klick = {}
        return aenderungen

    def zeichnen(self, defekt: bool = False):
        if not self.wie_mensamax:
            self.page.set_content(self._html(defekt=defekt))
            return
        self._defekt = defekt
        if self._server is None:  # wie echtes MensaMax: Wochenseite im Inhaltsrahmen, dort wartet Playwrights Klick nicht auf das Neuladen
            self._server_starten()
            self.page.goto(f"http://127.0.0.1:{self._server.server_port}/")
            self.frame = self.page.frame_locator('iframe[name="contentFrame"]')
        else:
            self.page.frame(name="contentFrame").goto(f"http://127.0.0.1:{self._server.server_port}/mensamax/PlanForm.aspx")
        self.frame.locator("#lblWoche").wait_for()

    def _html(self, meldung: str = "", defekt: bool | None = None) -> str:
        if defekt is None:
            defekt = getattr(self, "_defekt", False)
        zeilen = ""
        for i in range(5):
            tag = self.start + timedelta(days=i)
            preis = self.preise.get(tag, 380)
            bestellt = tag in self.bestellt
            klassen = "speiseplan-menue" + (" tdSelected" if bestellt else "") + (" tdDisabled" if tag in self.gesperrt else "")
            aufruf = "showBitteWarten();addMenu(this)" if self.wie_mensamax else "klick(this)"
            knopf = "" if tag in self.ohne_knopf else (
                f'<tr><td title="{self.titel_bestellt if bestellt else "Bestellen"}" onclick="{aufruf}">Auswählen</td></tr>')
            zeilen += (f'<td id="td{tag:%Y%m%d}_{i + 1}" class="{klassen}"><table>{knopf}<tr><td><ul>{"" if tag in self.ohne_gericht else "<li>Nudeln</li>"}</ul></td></tr></table>'
                       f'<span class="menue-preis">{preis // 100},{preis % 100:02d} €</span></td>')
        text = self.dialogtext
        tabelle = "" if defekt else f'<table><tr><td class="menueCell">Tagesessen Kita</td>{zeilen}</tr></table>'
        return (f"""<!doctype html><html><body>{meldung}
            <span id="lblWoche">{self.start:%d.%m.%Y} - {(self.start + timedelta(6)):%d.%m.%Y}</span>
            <span class="{self.markierung}"></span><span>= bereits bestellt</span>
            <span id="lblKontostand">Guthaben 40,00 €</span>{self.vorab_html}{tabelle}
            {'<input type="button" value="Ja" id="fremd-ja" onclick="window.fremdeKlicks = (window.fremdeKlicks || 0) + 1">' if self.fremder_ja else ''}
            <script>
              async function klick(knopf) {{
                const zelle = knopf.closest('.speiseplan-menue');
                const bestellt = zelle.classList.contains('tdSelected');
                if ({json.dumps(self.anfrage_nach_klick)}) await fetch('https://mensa.test/sub/PlanForm.aspx?kind=1', {{method: 'POST'}}).catch(() => null);
                if ({json.dumps(self.skriptfehler_nach_klick)}) setTimeout(() => zeigeMeldung(), 0);
                if ({json.dumps(self.portaltext_fehler_nach_klick)}) {{
                  console.error('Kontostand von Erika Beispiel: 3,20 EUR');
                  console.error('Moritzbeispiel is not defined');
                  setTimeout(() => {{ throw new TypeError('Moritz Beispiel, Kita Sonnenschein, 12,50 EUR'); }}, 0);
                }}
                const hinweisZeigen = (text) => {{
                  const hinweis = document.createElement('span');
                  if ({json.dumps(self.hinweis_schwebend)}) hinweis.style.position = 'fixed';
                  hinweis.textContent = text;
                  const ort = {json.dumps(self.hinweis_ort)};
                  const bereich = ort ? document.querySelector(ort) : document.body;
                  bereich.insertBefore(hinweis, ort ? bereich.firstChild.nextSibling : null);
                }};
                if ({json.dumps(self.hinweis_fenster_html)}) {{
                  document.body.insertAdjacentHTML('beforeend', {json.dumps(self.hinweis_fenster_html)});
                  return;
                }}
                if ({json.dumps(self.hinweis_nach_klick)}) {{
                  hinweisZeigen({json.dumps(self.hinweis_nach_klick)});
                  return;
                }}
                if ({json.dumps([f"td{t:%Y%m%d}_{(t - self.start).days + 1}" for t in sorted(self.frist_vorbei)])}.includes(zelle.id)) {{
                  // wie MensaMax nach Ablauf der Bestellfrist: Meldung im Fenster der Seite statt confirm()
                  if ({json.dumps(self.nach_neuladen)}) {{  // Seite neu aufgebaut: Zelle ersetzt, Meldung kommt später
                    const neu = zelle.cloneNode(true);
                    zelle.replaceWith(neu);
                    await new Promise((weiter) => setTimeout(weiter, 3500));
                  }}
                  const fenster = document.createElement('div');
                  fenster.id = 'meldung';
                  const roh = {json.dumps(self.meldung_roh)};
                  if (roh === null) fenster.setAttribute('role', 'dialog');
                  fenster.innerHTML = roh ?? ('<span>Meldung</span><div>' + {json.dumps(self.meldung_text)} + '</div><input type="button" value="Ja" id="ja"><input type="button" value="Nein" id="nein">');
                  document.body.append(fenster);
                  fenster.querySelector('#nein').onclick = () => {{ if (!{json.dumps(self.meldung_bleibt)}) fenster.remove(); }};
                  fenster.querySelector('#ja').onclick = async () => {{
                    fenster.remove();
                    if ({json.dumps(self.ja_ohne_wirkung)}) return;
                    await window.server_klick(zelle.id); document.getElementById(zelle.id).classList.toggle('tdSelected');
                  }};
                  return;
                }}
                const frage = {json.dumps(text)} || (bestellt ? 'Wollen Sie die Bestellung wirklich stornieren?' : 'Wollen Sie wirklich bestellen?');
                if (!confirm(frage)) return;
                if ({json.dumps(self.hinweis_nach_rueckfrage)}) {{
                  hinweisZeigen({json.dumps(self.hinweis_nach_rueckfrage)});
                  return;
                }}
                const neuePreise = await window.server_klick(zelle.id);
                for (const [id, text] of Object.entries(neuePreise || {{}})) document.querySelector('#' + id + ' .menue-preis').textContent = text;
                zelle.classList.toggle('tdSelected');
                knopf.setAttribute('title', bestellt ? 'Bestellen' : 'Stornieren');
              }}
              function showBitteWarten() {{
                const warten = document.createElement('div');
                warten.style.position = 'absolute';
                warten.textContent = 'Bitte warten ...';
                document.body.append(warten);
              }}
              function addMenu(knopf) {{
                const zelle = knopf.closest('.speiseplan-menue');
                const bestellt = zelle.className.indexOf('tdSelected') >= 0;
                zelle.className = bestellt ? 'speiseplan-menue tdSelected3' : 'speiseplan-menue tdSelected';  // vorläufig, ohne Server
                document.location = 'PlanForm.aspx?action=' + (bestellt ? 'delete' : 'save') + '&zelle=' + zelle.id;
              }}
            </script></body></html>""")

    def neu_laden(self, start):
        self.neu_geladen = True
        self.zeichnen(defekt=self.nach_senden_defekt)

    def oeffnen(self):
        self.zeichnen()


class BestaetigungsfrageTests(unittest.TestCase):
    """Nur die bekannte Frage zur Einzelaktion wird bestätigt: keine Mengen, höchstens ein Tag, und zwar der gewählte."""

    def test_mengenangaben_werden_abgelehnt(self):
        self.assertFalse(mensamax.dialog_passt("Möchten Sie 10 Essen bestellen?", True))
        self.assertFalse(mensamax.dialog_passt("Wollen Sie 2 Essen stornieren?", False))
        self.assertFalse(mensamax.dialog_passt("Wollen Sie wirklich 3 Tage bestellen?", True))

    def test_bekannte_einzelfrage_mit_datum_bleibt_gueltig(self):
        self.assertTrue(mensamax.dialog_passt("Möchten Sie die Bestellung für Montag, 07.12.2026 wirklich stornieren?", False))
        self.assertTrue(mensamax.dialog_passt("Wollen Sie wirklich bestellen?", True))

    def test_mehrere_tage_oder_fremdes_datum_werden_abgelehnt(self):
        self.assertFalse(mensamax.dialog_passt("Möchten Sie die Essen für 07.12.2026, 08.12.2026 bestellen?", True, MONTAG))
        self.assertFalse(mensamax.dialog_passt("Möchten Sie die Essen für 07.12.2026, 08.12.2026 bestellen?", True))
        self.assertFalse(mensamax.dialog_passt("Wollen Sie die Bestellung für Dienstag, 08.12.2026 wirklich stornieren?", False, MONTAG))
        self.assertFalse(mensamax.dialog_passt("Wollen Sie die Bestellung für den 07.12.2025 wirklich stornieren?", False, MONTAG))
        self.assertTrue(mensamax.dialog_passt("Wollen Sie die Bestellung für Montag, 07.12.2026 wirklich stornieren?", False, MONTAG))
        self.assertTrue(mensamax.dialog_passt("Wollen Sie die Bestellung für Montag, 07.12.26 wirklich stornieren?", False, MONTAG))

    def test_wochentage_muessen_zum_gewaehlten_tag_passen(self):
        self.assertFalse(mensamax.dialog_passt("Möchten Sie die Essen für Montag, Dienstag bestellen?", True, MONTAG))
        self.assertFalse(mensamax.dialog_passt("Möchten Sie das Essen für Dienstag bestellen?", True, MONTAG))
        self.assertTrue(mensamax.dialog_passt("Möchten Sie das Essen für Montag bestellen?", True, MONTAG))


class Fristmeldung(unittest.TestCase):
    def test_nur_der_vollstaendige_wortlaut_zaehlt(self):
        self.assertTrue(mensamax.ist_fristmeldung(mensamax.FRIST_WORTLAUT))
        self.assertTrue(mensamax.ist_fristmeldung("Meldung\n Die Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für "
                                                  "diesen Tag ist nicht mehr möglich.\nWollen Sie diese Bestellung tatsächlich löschen?\nJa Nein"))
        for anders in ("Die Bestellfrist ist bereits abgelaufen. Wollen Sie alle Bestellungen dieser Woche löschen?",
                       mensamax.FRIST_WORTLAUT + " Auch alle weiteren Tage?", "Wollen Sie diese Bestellung tatsächlich löschen?", ""):
            self.assertFalse(mensamax.ist_fristmeldung(anders), anders)


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class KlickablaufImBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        eigener = os.environ.get("HOMEBASE_TEST_BROWSER")
        versuche = [{"channel": "msedge"}] + ([] if PFLICHT else [{}] + ([{"executable_path": eigener}] if eigener else []))
        for optionen in versuche:
            try:
                cls.browser = cls.pw.chromium.launch(**optionen)
                return
            except Exception as fehler:  # noqa: BLE001
                letzter = fehler
        cls.pw.stop()
        if PFLICHT:
            raise letzter
        raise unittest.SkipTest("Kein Browser startbar")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        # Fehlerfälle warten sonst bis zum vollen Zeitlimit (10–12 s je Test); die lokale Seite antwortet in Millisekunden.
        for name, wert in (("NACH_KLICK_SEKUNDEN", 3.0), ("ZEITLIMIT_MS", 3000)):
            schalter = patch.object(mensamax, name, wert)
            schalter.start()
            self.addCleanup(schalter.stop)

    def portal(self, **optionen):
        seite = self.browser.new_page()
        self.addCleanup(seite.close)
        return LokalerAnbieterPortal(seite, MO + timedelta(weeks=1), **optionen)

    def buchen(self, portal, tage, aktion="bestellen", vor=None, trotz_frist=False):
        gesendet = []

        def vor_senden(tag):
            gesendet.append((tag, len(portal.klicks)))  # wie viele Klicks gab es bis dahin?
            if vor:
                vor(tag)

        if trotz_frist is True:
            trotz_frist = frozenset(tage)
        ergebnis = portal.buchen_woche(MO + timedelta(weeks=1), tage, aktion, vor_senden, trotz_frist=frozenset(trotz_frist or ()))
        return ergebnis, gesendet

    def test_bestellen_klickt_nach_dem_speichern_und_bestaetigt_nach_dem_neuladen(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "bestaetigt"})
        self.assertEqual(gesendet, [(MONTAG, 0), (DIENSTAG, 1)])  # "gesendet" wird gespeichert, bevor der Klick passiert
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})
        self.assertTrue(portal.neu_geladen)
        self.assertEqual([t["status"] for t in ergebnis["woche"]["tage"][:3]], [regeln.BESTELLT, regeln.BESTELLT, regeln.NICHT_BESTELLT])

    def test_abbestellen(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, {DIENSTAG})  # nur der gewählte Tag

    def test_meldung_nach_ablauf_der_bestellfrist_wird_mit_nein_geschlossen(self):
        # Screenshot des Nutzers vom 14.12.2026: Nach Ablauf der Bestellfrist fragt MensaMax im Fenster der Seite (kein confirm()).
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        montag = ergebnis["tage"][MONTAG]
        self.assertEqual((montag["gesendet"], montag["ergebnis"]), (True, "nicht_gebucht"))
        self.assertIn("Bestellfrist in MensaMax abgelaufen", montag["grund"])
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")  # „Nein“ schließt die Meldung, der nächste Tag geht durch
        self.assertEqual(portal.bestellt, {MONTAG})  # nie selbst „Ja“
        self.assertEqual(portal.page.locator("#meldung").count(), 0)

    def test_meldung_erst_nach_neuladen_der_seite_wird_erkannt(self):
        # Nutzer 15.12.2026 (echtes MensaMax): „Nicht abbestellt – MensaMax zeigt nach dem Senden keine Änderung“ ohne „MensaMax
        # fragte“: Der Klick lädt die Seite langsam neu, die Meldung erscheint erst nach den bisherigen 2,5 Sekunden.
        verlaengert = patch.object(mensamax, "NACH_KLICK_SEKUNDEN", 10.0)  # die Seite lädt hier absichtlich 3,5 s lang neu
        verlaengert.start()
        self.addCleanup(verlaengert.stop)
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.nach_neuladen = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["grund"], mensamax.FRIST_NEIN)
        self.assertEqual(portal.bestellt, {MONTAG})
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def wie_mensamax(self, **optionen):
        portal = self.portal(**optionen)
        portal.wie_mensamax = True
        self.addCleanup(portal.schliessen)
        return portal

    def test_wie_mensamax_vorlaeufig_rote_zelle_ist_kein_ergebnis_die_fristmeldung_kommt_nach_dem_neuladen(self):
        # Nutzer 16.12.2026 (Seitencode im echten MensaMax gelesen, zwei Screenshots): Der Klick färbt die Zelle sofort rot
        # („tdSelected3“, ohne Server) und lädt die Seite neu; erst die neue Seite zeigt die Fristmeldung, der Tag ist dort wieder
        # bestellt. homebase hielt die rote Zelle für das Ergebnis, lud die Woche neu und meldete „keine Änderung“.
        portal = self.wie_mensamax(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["grund"], mensamax.FRIST_NEIN)
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")  # „Nein“ lädt neu, der nächste Tag geht durch
        self.assertEqual(portal.bestellt, {MONTAG})  # nie selbst „Ja“
        self.assertEqual(portal.frame.locator("#meldung").count(), 0)
        # „Trotzdem abbestellen“: genau diese Meldung mit „Ja“, danach lädt MensaMax erneut und zeigt den Tag als nicht bestellt.
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def test_wie_mensamax_ja_ohne_wirkung_bleibt_nicht_bestaetigt(self):
        portal = self.wie_mensamax(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.ja_ohne_wirkung = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("homebase hat „Ja“ gewählt", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_wie_mensamax_bestellen_und_abbestellen_vor_der_frist(self):
        portal = self.wie_mensamax(bestellt={DIENSTAG})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380})
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], portal.bestellt), ("bestaetigt", {MONTAG, DIENSTAG}))
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "bestaetigt"})
        self.assertEqual((portal.bestellt, len(portal.klicks)), (set(), 3))  # je Tag genau ein Klick

    def test_klickskripte_nennen_alle_aufgerufenen_funktionen(self):
        # Echtes MensaMax: onclick="showBitteWarten();addMenu(this, …)". Die Diagnose nannte nur „showBitteWarten“.
        portal = self.wie_mensamax(bestellt={MONTAG})
        portal.ablehnen = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertIn("Klickskripte: der Knopf: „showBitteWarten, addMenu“; die Zelle: kein onclick.", grund)
        self.assertIn("Anfragen der Seite danach: GET PlanForm.aspx (200).", grund)  # die Anfrage des Neuladens wird jetzt gesehen

    def test_trotzdem_abbestellen_bestaetigt_nur_die_fristmeldung_mit_ja(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())
        self.assertEqual(portal.page.locator("#meldung").count(), 0)

    def test_trotzdem_abbestellen_sagt_bei_unbekannter_meldung_nein(self):
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = "Wollen Sie wirklich alle Bestellungen der Woche löschen?"
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("MensaMax fragte: „Wollen Sie wirklich alle", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})  # nie „Ja“ ohne genau die Fristmeldung

    def test_unbekannter_hinweis_ohne_rueckfrage_steht_in_der_meldung_ohne_etwas_zu_klicken(self):
        # Nutzer 16.12.2026: „keine Änderung“ ohne jede erkannte Meldung. Ein sichtbarer Hinweis nach dem Klick wird nur gelesen und
        # genannt (zur Fehlersuche), nie bestätigt; der Tag bleibt „nicht gebucht“, ein Folge-Klick entsteht nicht.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.hinweis_nach_klick = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        tag = ergebnis["tage"][MONTAG]
        self.assertEqual(tag["ergebnis"], "nicht_gebucht")
        self.assertIn("MensaMax zeigte nach dem Klick: „Eine Stornierung ist an diesem Tag nicht mehr möglich.“ (nicht ausgewertet)",
                      tag["grund"])
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})
        self.assertEqual(len(portal.klicks), 0)  # der Hinweis kam vor dem Server; es wurde nichts geändert
        # Ohne Hinweis bleibt die bisherige Meldung ohne Zusatz.
        portal2 = self.portal(bestellt={MONTAG})
        portal2.ablehnen = {MONTAG}
        ergebnis2, _ = self.buchen(portal2, {MONTAG: 380}, "abbestellen")
        self.assertNotIn("zeigte nach dem Klick", ergebnis2["tage"][MONTAG]["grund"])
        # Nutzer 16.12.2026 (abends): auch ohne jeden Zusatz muss die Meldung sagen, dass der Klick ausgeführt wurde und nichts kam.
        self.assertRegex(ergebnis2["tage"][MONTAG]["grund"], r"Der Klick auf „(Bestellen|Stornieren)“ wurde ausgeführt\..* homebase "
                                                            r"fand danach kein neues Fenster und keinen neuen Hinweis \(gelesen: [^)]*\)\. ")
        self.assertIn("Danach schickte die Seite keine Anfrage an MensaMax.", ergebnis2["tage"][MONTAG]["grund"])

    def test_dauerhafte_seitenteile_gelten_nicht_als_hinweis_des_klicks(self):
        # Review-Finding Claude: ein dauerhaft sichtbarer, absolut positionierter Seitenteil (Kopf, Rahmen) steht schon vor dem Klick da
        # und darf nicht als „MensaMax zeigte nach dem Klick“ erscheinen; ein neuer Hinweis daneben schon.
        dauerhaft = '<div style="position:absolute;top:0;left:0">Angemeldet als Erfundener Elternteil, Guthaben 40,00 €</div>'
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.vorab_html = dauerhaft
        portal.hinweis_nach_klick = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertIn("Eine Stornierung ist an diesem Tag nicht mehr möglich.", grund)
        self.assertNotIn("Angemeldet als", grund)
        portal2 = self.portal(bestellt={MONTAG})
        portal2.vorab_html = dauerhaft
        portal2.ablehnen = {MONTAG}
        portal2.zeichnen()
        ergebnis2, _ = self.buchen(portal2, {MONTAG: 380}, "abbestellen")
        self.assertNotIn("zeigte nach dem Klick", ergebnis2["tage"][MONTAG]["grund"])
        self.assertNotIn("Angemeldet als", ergebnis2["tage"][MONTAG]["grund"])

    def test_hinweis_nach_bestaetigter_rueckfrage_steht_in_der_meldung(self):
        # Review-Finding Claude (Runde 1): MensaMax fragt erst „wirklich stornieren?“, homebase bestätigt, danach zeigt die Seite nur
        # einen Hinweis. Die Meldung nennt beides; geklickt wird nichts weiter.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.hinweis_nach_rueckfrage = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("homebase hat die Rückfrage von MensaMax bestätigt. MensaMax zeigte nach dem Klick: „Eine Stornierung ist an "
                      "diesem Tag nicht mehr möglich.“ (nicht ausgewertet)", grund)
        self.assertEqual((portal.bestellt, len(portal.klicks)), ({MONTAG, DIENSTAG}, 0))

    def test_hinweis_in_einem_vorhandenen_bereich_ohne_den_bereich(self):
        # Review-Finding Claude (Runde 1): Erscheint der Hinweis in einem schon vorhandenen, positionierten Bereich mit Namen oder
        # Guthaben, nennt die Meldung nur den Hinweis, ob er selbst schwebt oder schlichter Text ist.
        for schwebend in (True, False):
            with self.subTest(schwebend=schwebend):
                portal = self.portal(bestellt={MONTAG})
                # Bereich länger als 1000 Zeichen (Review Runde 2: vorher gekürzter Text verdeckte den eingefügten Teil)
                portal.vorab_html = ('<div id="kopf" style="position:absolute;top:0;left:-5000px;width:4000px">Angemeldet als Erfundener Elternteil '
                                     + "Speiseplan der Woche " * 80 + '<b>Guthaben 40,00 €</b></div>')
                portal.hinweis_ort = "#kopf"
                portal.hinweis_schwebend = schwebend
                portal.hinweis_nach_klick = "Stornierung ist an diesem Tag nicht mehr möglich."  # wie der folgende Text mit „S“ (Runde 3)
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
                grund = ergebnis["tage"][MONTAG]["grund"]
                self.assertIn("MensaMax zeigte nach dem Klick: „Stornierung ist an diesem Tag nicht mehr möglich.“ (nicht", grund)
                self.assertNotIn("Angemeldet", grund)
                self.assertNotIn("40,00", grund)
                self.assertEqual(grund.count("nicht mehr möglich"), 1)

    def test_neues_fenster_mit_schliessknopf_wird_ganz_genannt(self):
        # Review-Finding Claude (Runde 4): Ein neues Meldungsfenster mit eigenem positioniertem Schließknopf darf nicht auf „Close“
        # schrumpfen; sein Text muss in der Meldung stehen.
        portal = self.portal(bestellt={MONTAG})
        portal.hinweis_fenster_html = ('<div role="dialog" style="position:fixed;top:40px;left:40px">'
                                       '<span style="position:absolute;right:0;top:0">Close</span>'
                                       '<p>Eine Stornierung ist an diesem Tag nicht mehr möglich.</p></div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertIn("Eine Stornierung ist an diesem Tag nicht mehr möglich.", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_ohne_lesbaren_stand_vor_dem_klick_wird_kein_hinweis_genannt(self):
        # Hinweis aus Review Runde 4: Scheitert das Lesen vor dem Klick, fehlt der Vergleich; dann lieber nichts nennen als den
        # dauerhaften Kopf mit Namen und Guthaben.
        portal = self.portal(bestellt={MONTAG})
        portal.vorab_html = '<div style="position:absolute;left:-5000px;width:4000px">Angemeldet als Erfundener Elternteil</div>'
        portal.hinweis_nach_klick = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        original = mensamax.Portal._hinweise_roh
        aufrufe = []

        def erst_nicht_lesbar(selbst):
            aufrufe.append(1)
            return None if len(aufrufe) == 1 else original(selbst)

        with patch.object(mensamax.Portal, "_hinweise_roh", erst_nicht_lesbar):
            ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(len(aufrufe), 1)
        self.assertNotIn("zeigte nach dem Klick", ergebnis["tage"][MONTAG]["grund"])
        self.assertIn("Die Seite war vor dem Klick nicht lesbar, Hinweise danach wurden nicht verglichen.",
                      ergebnis["tage"][MONTAG]["grund"])

    def test_nach_dem_klick_nicht_lesbare_seite_heisst_nicht_kein_hinweis(self):
        # Review Claude (PR #51, Runde 2): Ist die Seite nach dem Klick nicht lesbar, darf die Meldung nicht „kein neues Fenster“ sagen.
        portal = self.portal(bestellt={MONTAG})
        portal.hinweis_nach_rueckfrage = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        original = mensamax.Portal._hinweise_roh
        aufrufe = []

        def danach_nicht_lesbar(selbst):
            aufrufe.append(1)
            return original(selbst) if len(aufrufe) == 1 else None

        with patch.object(mensamax.Portal, "_hinweise_roh", danach_nicht_lesbar):
            ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertEqual(len(aufrufe), 2)
        self.assertIn("Die Seite war nach dem Klick nicht lesbar, Hinweise wurden nicht verglichen.", grund)
        self.assertNotIn("kein neues Fenster", grund)

    def test_meldung_nennt_klickskripte_anfragen_und_skriptfehler_nach_dem_klick(self):
        # Nutzer 16.12.2026 (spät): Klick ausgeführt, aber homebase sah weder Fenster noch Änderung, im Browser des Nutzers erscheint
        # die Fristmeldung. Die Meldung nennt deshalb, welches Skript der Knopf auslöst, welche Anfragen die Seite danach schickte
        # (nur Seitenname und Status, keine Parameter) und welche Skriptfehler auftraten. Gebucht wird nichts.
        portal = self.portal(bestellt={MONTAG})
        portal.page.route("https://mensa.test/**", lambda r: r.fulfill(status=200, body="ok",
                                                                        headers={"Access-Control-Allow-Origin": "*"}))
        portal.ablehnen = {MONTAG}
        portal.anfrage_nach_klick = portal.skriptfehler_nach_klick = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Klickskripte: der Knopf: „klick“; die Zelle: kein onclick.", grund)
        self.assertIn("Anfragen der Seite danach: POST PlanForm.aspx (200).", grund)
        self.assertNotIn("kind=1", grund)
        self.assertIn("Skriptfehler der Seite: „ReferenceError“.", grund)
        self.assertNotIn("zeigeMeldung", grund.split("Skriptfehler")[1])  # auch kein Bezeichner aus dem Text der Seite
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_anfrage_ohne_antwort_steht_als_gesendet_in_der_meldung(self):
        # Review LunchLoop PR #37 (P2): Eine gesendete Anfrage, auf die bis zum Ende der Beobachtung keine Antwort kommt, ist nicht „keine Anfrage“.
        portal = self.portal(bestellt={MONTAG})
        portal.page.route("https://mensa.test/**", lambda r: None)  # die Antwort bleibt aus
        portal.ablehnen = {MONTAG}
        portal.anfrage_nach_klick = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertIn("Anfragen der Seite danach: POST PlanForm.aspx (ohne Antwort).", grund)
        self.assertNotIn("keine Anfrage", grund)
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_verspaetete_antwort_bleibt_beim_eigenen_klick(self):
        # Review homebase PR #60 (P2): Die Antwort auf den Montags-POST kommt erst, während der Dienstag beobachtet wird. Sie darf in der Meldung
        # des Dienstags nicht als Antwort erscheinen; der Dienstag nennt nur seine eigene, noch offene Anfrage.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        wartend = []

        def antworten(route):
            if wartend:  # zweite Anfrage (Dienstag): jetzt erst die erste beantworten, die zweite bleibt offen
                wartend.pop().fulfill(status=201, body="ok", headers={"Access-Control-Allow-Origin": "*"})
            else:
                wartend.append(route)

        portal.page.route("https://mensa.test/**", antworten)
        portal.ablehnen = {MONTAG, DIENSTAG}
        portal.anfrage_nach_klick = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        dienstag = ergebnis["tage"][DIENSTAG]["grund"]
        self.assertIn("Anfragen der Seite danach: POST PlanForm.aspx (ohne Antwort).", dienstag)
        self.assertNotIn("201", dienstag)
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_skriptfehler_stehen_nur_als_datenfreie_fehlerart_in_der_meldung(self):
        # Review LunchLoop PR #37 (P1): Der Grund landet in Protokoll und Auftragsergebnis. Freier Text der Portalseite (Namen, Beträge) aus Skript-
        # oder Konsolenfehlern darf dort nie stehen, nur die Fehlerart.
        portal = self.portal(bestellt={MONTAG})
        portal.ablehnen = {MONTAG}
        portal.portaltext_fehler_nach_klick = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertTrue(grund.endswith(" Skriptfehler der Seite: „Fehler ohne bekannte Art“; „ReferenceError“; „TypeError“."), grund)
        for privat in ("Erika", "Moritz", "Beispiel", "Sonnenschein", "Kontostand", "12,50", "3,20"):
            self.assertNotIn(privat, grund)

    def test_verdeckter_knopf_steht_als_nicht_ausgefuehrter_klick_in_der_meldung(self):
        # Nutzer 16.12.2026 (abends): „keine Änderung“ ohne jeden Zusatz. Scheitert der Klick selbst (hier liegt ein unsichtbares
        # Element über der Seite), sagt die Meldung das, statt den Fehler still zu verschlucken; gebucht wird nichts.
        portal = self.portal(bestellt={MONTAG})
        portal.vorab_html = '<div style="position:fixed;inset:0;z-index:9"></div>'
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Der Klick wurde nicht ausgeführt (ein anderes Element der Seite lag über dem Knopf).", grund)
        self.assertNotIn("wurde ausgeführt.", grund)
        self.assertEqual((portal.bestellt, len(portal.klicks)), ({MONTAG}, 0))

    def test_klickgrund_nennt_nur_feste_texte(self):
        self.assertEqual(mensamax._klick_grund(Exception("Timeout 4000ms exceeded. <div> intercepts pointer events")),
                         "ein anderes Element der Seite lag über dem Knopf")
        self.assertEqual(mensamax._klick_grund(Exception("Timeout 4000ms exceeded. element is not visible")),
                         "der Knopf war nicht sichtbar")
        self.assertEqual(mensamax._klick_grund(Exception("Timeout 4000ms exceeded. Erfundener Name")), "Zeitüberschreitung")
        self.assertEqual(mensamax._klick_grund(ValueError("Erfundener Name")), "Fehler ValueError")

    def test_neuer_teil_schneidet_an_wortgrenzen(self):
        # Review-Finding Claude (Runde 3): gleiche Anfangsbuchstaben an der Einfügestelle verschoben den Schnitt mitten ins Wort.
        kopf = "Angemeldet als Erfundener Elternteil Speiseplan der Woche Guthaben 40,00 €"
        self.assertEqual(mensamax._neuer_teil(kopf.replace("Speiseplan", "Stornierung nicht möglich. Speiseplan"), [kopf]),
                         "Stornierung nicht möglich.")
        self.assertEqual(mensamax._neuer_teil("Ganz neuer Hinweis", [kopf]), "Ganz neuer Hinweis")
        self.assertEqual(mensamax._neuer_teil(kopf + " Ende", ["Anderer Text"]), kopf + " Ende")  # kein Bezug: ganzer Text

    def test_hinweislesen_hat_eine_kurze_frist(self):
        # Review-Finding Claude: das Lesen darf auf einer langsamen Seite nicht die üblichen 30 Sekunden je Tag warten.
        aufrufe = []

        class Koerper:
            def evaluate(self, skript, arg=None, **kwargs):
                aufrufe.append(kwargs)
                return ["Ein Hinweis"]

        class Rahmen:
            def locator(self, _auswahl):
                return Koerper()

        anbieter = mensamax.Portal.__new__(mensamax.Portal)
        anbieter.frame = Rahmen()
        self.assertEqual(anbieter.sichtbare_hinweise(), ["Ein Hinweis"])
        self.assertEqual(aufrufe, [{"timeout": 2000}])

    def test_unbekannte_rueckfrage_in_der_seite_stoppt_die_uebrigen_tage(self):
        # Review-Finding Codex: wie ein unbekannter Browserdialog stoppt sie den ganzen Lauf (docs/mensamax-buchen.md, Abschnitt 3).
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = "Wollen Sie wirklich alle Bestellungen der Woche löschen?"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        self.assertEqual([t for t, _ in gesendet], [MONTAG])
        self.assertEqual(ergebnis["tage"][DIENSTAG]["gesendet"], False)
        self.assertIn("unbekannte Bestätigungsfrage", ergebnis["tage"][DIENSTAG]["grund"])
        self.assertTrue(portal.unbekannte_frage)  # buchen() stoppt damit auch weitere Wochen und Kinder
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_trotzdem_abbestellen_sagt_bei_fristmeldung_mit_zusatz_nein(self):
        # Review-Finding Codex: dieselbe Fristangabe mit einer Sammelfrage darf nie „Ja“ bekommen.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = "Die Bestellfrist ist bereits abgelaufen. Wollen Sie alle Bestellungen dieser Woche löschen?"
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertNotEqual(ergebnis["tage"][MONTAG]["grund"], mensamax.FRIST_NEIN)  # kein „Trotzdem abbestellen“ dafür
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_fristmeldung_mit_weiterem_absatz_bekommt_nein_und_stoppt(self):
        # Review des Nutzers (Codex, P1): der erste Absatz passt genau, das Fenster enthält aber noch eine Sammelfrage.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = f"<p>{mensamax.FRIST_WORTLAUT}</p><p>Auch alle weiteren Tage?</p>"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Auch alle weiteren Tage", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual([t for t, _ in gesendet], [MONTAG])  # unbekannte Rückfrage: danach nichts mehr gesendet
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_trotzdem_klickt_nur_den_ja_knopf_der_meldung(self):
        # Review des Nutzers (Codex, P1): ein weiterer sichtbarer „Ja“-Knopf auf der Seite wird nie ausgelöst.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.fremder_ja = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())  # der Knopf in der Meldung wurde geklickt
        self.assertIsNone(portal.page.evaluate("() => window.fremdeKlicks"))

    def test_mehrdeutiges_meldungsfenster_bekommt_keinen_klick(self):
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = f"{mensamax.FRIST_WORTLAUT}<input type='button' value='Ja'>"  # zwei „Ja“ im selben Fenster
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("nicht eindeutig", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_zusatz_ausserhalb_des_inneren_blocks_bekommt_kein_ja(self):
        # Review des Nutzers (Codex, P1): Der Zusatz steht im äußeren Dialog, Text und Knöpfe in einem inneren Block.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_roh = ('<div role="dialog"><p>Dies gilt für alle Bestellungen der Woche.</p><div>' + mensamax.FRIST_WORTLAUT
                              + '<div><button id="ja">Ja</button> <button id="nein">Nein</button></div></div></div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("alle Bestellungen der Woche", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_positionierter_innenblock_im_dialog_mit_zusatz_bekommt_kein_ja(self):
        # Review des Nutzers (Codex, P1): Der Innenblock ist absolut positioniert, der Zusatz steht im äußeren Dialog.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_roh = ('<div role="dialog"><p>Dies gilt für alle Bestellungen der Woche.</p><div style="position:absolute">'
                              + mensamax.FRIST_WORTLAUT + '<input type="button" value="Ja" id="ja"><input type="button" value="Nein" id="nein">'
                              '</div></div>')
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("nicht eindeutig", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual([t for t, _ in gesendet], [MONTAG])  # kein weiterer Versand
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_trotzdem_gilt_nur_fuer_die_freigegebenen_tage(self):
        # Review des Nutzers (Codex, P2): Fragt MensaMax unerwartet auch für einen nicht gewarnten Tag nach, bekommt er „Nein“.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG, DIENSTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist={MONTAG})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual(ergebnis["tage"][DIENSTAG]["grund"], mensamax.FRIST_NEIN)
        self.assertEqual(portal.bestellt, {DIENSTAG})

    def test_knoepfe_eines_anderen_dialogs_werden_nie_geklickt(self):
        # Review des Nutzers (Codex, P1): Text und Knöpfe in zwei benachbarten Dialogen.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_roh = (f'<div role="dialog">{mensamax.FRIST_WORTLAUT}</div>'
                              '<div role="dialog"><input type="button" value="Ja" id="ja"><input type="button" value="Nein" id="nein"></div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("nicht eindeutig", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_offen_gebliebene_rueckfrage_stoppt_vor_dem_naechsten_klick(self):
        # Review des Nutzers (Codex, P1): Die Montagsmeldung bleibt nach „Nein“ stehen; freigegeben ist nur Dienstag. Sie darf nie
        # als Meldung des Dienstags „Ja“ bekommen.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_bleibt = True
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist={DIENSTAG})
        self.assertEqual([t for t, _ in gesendet], [MONTAG])
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((ergebnis["tage"][DIENSTAG]["gesendet"], ergebnis["tage"][DIENSTAG]["grund"]),
                         (False, mensamax.OFFENE_RUECKFRAGE))
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})
        # Codex-Review (P2): Der Stopp gilt für den ganzen Lauf, auch wenn die Meldung danach verschwindet (andere Woche, Kind).
        self.assertTrue(portal.unbekannte_frage)
        self.assertIn("Rückfrage offen", mensamax._stopp_text(portal))
        portal.meldung_bleibt = False
        portal.frist_vorbei = set()
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {DIENSTAG: 380}, "abbestellen")
        self.assertEqual((gesendet, ergebnis["tage"][DIENSTAG]["grund"]), ([], mensamax.OFFENE_RUECKFRAGE))
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_ausgeblendete_vorlage_verdeckt_die_sichtbare_meldung_nicht(self):
        # Review des Nutzers (Codex, P2): Eine versteckte Meldungsvorlage steht vor der sichtbaren Rückfrage.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.vorab_html = (f'<div role="dialog" style="display:none">{mensamax.FRIST_WORTLAUT}'
                             '<input type="button" value="Ja"><input type="button" value="Nein"></div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def test_zweite_sichtbare_rueckfrage_in_anderem_fenster_ist_nicht_eindeutig(self):
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_roh = (f'<div role="dialog">{mensamax.FRIST_WORTLAUT}<input type="button" value="Ja" id="ja">'
                              '<input type="button" value="Nein" id="nein"></div>'
                              '<div role="dialog">Wollen Sie alle Bestellungen der Woche löschen?</div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("nicht eindeutig", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_ja_ohne_wirkung_empfiehlt_nicht_noch_einmal_trotzdem(self):
        # Review des Nutzers (Codex, P2): Nach „Ja“ ohne Änderung nicht erneut „Trotzdem abbestellen“ empfehlen.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.ja_ohne_wirkung = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        montag = ergebnis["tage"][MONTAG]
        self.assertEqual(montag["ergebnis"], "nicht_gebucht")
        self.assertNotEqual(montag["grund"], mensamax.FRIST_NEIN)
        self.assertIn("„Ja“ gewählt", montag["grund"])

    def test_trotzdem_gilt_nie_beim_bestellen(self):
        portal = self.portal()
        portal.frist_vorbei = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "bestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual(portal.bestellt, set())

    def test_zielzustand_schon_erreicht_sendet_nichts(self):
        portal = self.portal(bestellt={MONTAG})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380})
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][MONTAG]["gesendet"]), ("nicht_gebucht", False))
        self.assertIn("schon", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual((gesendet, portal.klicks, portal.neu_geladen), ([], [], False))

    def test_geaenderter_preis_stoppt_den_tag_vor_dem_klick(self):
        portal = self.portal(preise={MONTAG: 420})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Preis", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")  # Teilfehler: der andere Tag geht durch
        self.assertEqual(portal.bestellt, {DIENSTAG})
        self.assertEqual([t for t, _ in gesendet], [DIENSTAG])

    def test_fehlender_preis_in_der_vorschau_stoppt_das_bestellen(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: None})
        self.assertEqual((ergebnis["tage"][MONTAG]["gesendet"], gesendet, portal.klicks), (False, [], []))

    def test_preis_eines_weiteren_tages_wird_vor_dessen_klick_neu_geprueft(self):
        portal = self.portal()
        portal.preise_nach_klick = {DIENSTAG: 480}  # nach dem Montagsklick steigt der Dienstagspreis
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "nicht_gebucht"})
        self.assertIn("Preis", ergebnis["tage"][DIENSTAG]["grund"])
        self.assertEqual(([t for t, _ in gesendet], portal.bestellt), ([MONTAG], {MONTAG}))

    def test_sammeldialog_wird_nie_bestaetigt(self):
        for text in ("Möchten Sie alle Bestellungen dieser Woche stornieren?", "Wollen Sie die Bestellungen der Woche stornieren?",
                     "Möchten Sie alle bestellten Tage stornieren?"):
            with self.subTest(text=text):
                portal = self.portal(bestellt={MONTAG, DIENSTAG})
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
                self.assertEqual((portal.klicks, portal.bestellt), ([], {MONTAG, DIENSTAG}))  # nichts geändert

    def test_nur_bekannte_einzelfragen_werden_bestaetigt(self):
        for text in ("Möchten Sie die Bestellung einschließlich der Folgetermine stornieren?",
                     "Möchten Sie die Bestellung dieses Tages und alle Folgetage stornieren?",
                     "Möchten Sie die Bestellung stornieren und das Guthaben auszahlen?"):
            with self.subTest(text=text):
                portal = self.portal(bestellt={MONTAG, DIENSTAG})
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
                self.assertEqual((portal.klicks, portal.bestellt), ([], {MONTAG, DIENSTAG}))
                self.assertIn("MensaMax fragte", ergebnis["tage"][MONTAG]["grund"])  # der Wortlaut wird gemeldet, damit er bekannt wird
        for text, bestellen in (("Möchten Sie die Bestellung für Montag, 07.12.2026 wirklich stornieren?", False),
                                ("Wollen Sie wirklich bestellen?", True)):
            with self.subTest(erlaubt=text):
                portal = self.portal(bestellt={MONTAG} if not bestellen else set())
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "bestellen" if bestellen else "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")

    def test_aenderung_nicht_gewaehlter_tage_ist_nie_bestaetigt(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.mitaendern = {DIENSTAG}  # die Seite storniert beim Klick auf Montag auch Dienstag
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "unklar")
        self.assertIn("nicht gesendete Tage", ergebnis["tage"][MONTAG]["grund"])
        self.assertIn("08.12.", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, set())  # passiert ist es, bestätigt wird es nie

    def test_geaendert_wird_auch_ein_gewaehlter_aber_nicht_gesendeter_tag_gemeldet(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.mitaendern = {DIENSTAG}  # die Seite ändert beim Klick auf Montag auch Dienstag
        spaeter = []

        def vor(tag):
            if tag == DIENSTAG:
                raise mensamax.NichtSenden("Die Abbestellfrist ist inzwischen abgelaufen – nichts gesendet.")
            spaeter.append(tag)

        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", vor=vor)
        self.assertEqual(portal.bestellt, set())  # beide storniert, obwohl Dienstag nicht gesendet wurde
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][DIENSTAG]["ergebnis"]), ("unklar", "unklar"))
        self.assertIn("nicht gesendet, hat sich in MensaMax aber geändert", ergebnis["tage"][DIENSTAG]["grund"])
        self.assertIn("Abbestellfrist", ergebnis["tage"][DIENSTAG]["grund"])

    def test_ablehnung_durch_mensamax_ist_nicht_gebucht(self):
        portal = self.portal()
        portal.ablehnen = {MONTAG}
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "nicht_gebucht", DIENSTAG: "bestaetigt"})
        self.assertTrue(ergebnis["tage"][MONTAG]["gesendet"])
        self.assertEqual(portal.bestellt, {DIENSTAG})

    def test_tag_ohne_gerichtstext_ist_bestellbar_und_abbestellbar(self):
        portal = self.portal()
        portal.ohne_gericht = {MONTAG, DIENSTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def test_gesperrter_tag_und_fehlender_knopf_werden_nicht_geklickt(self):
        portal = self.portal()
        portal.gesperrt, portal.ohne_knopf = {MONTAG}, {DIENSTAG}
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({e["ergebnis"] for e in ergebnis["tage"].values()}, {"nicht_gebucht"})
        self.assertEqual((gesendet, portal.klicks), ([], []))

    def test_abbestellen_wie_im_echten_mensamax_ueber_bestellen_knopf(self):
        # Echtes MensaMax (Hinweis des Nutzers 12/2026): Auch das bestellte Gericht trägt „Bestellen“, ein Klick storniert.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.titel_bestellt = "Bestellen"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual((len(gesendet), len(portal.klicks), portal.bestellt), (1, 1, {DIENSTAG}))  # nur der gewählte Tag
        # Wiederholt: Montag ist schon abbestellt, es wird nichts mehr gesendet (kein erneutes Bestellen durch den Umschalter).
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], gesendet, len(portal.klicks)), ("nicht_gebucht", [], 1))
        self.assertEqual(portal.bestellt, {DIENSTAG})

    def test_unbekannte_aufschrift_beim_abbestellen_wird_nicht_geklickt_und_genannt(self):
        # Bens Meldung 12/2026: Abbestellen scheiterte mit „bietet Stornieren nicht eindeutig an“. Die Meldung nennt jetzt die
        # Aufschrift, die MensaMax tatsächlich zeigt, damit sie geprüft und ergänzt werden kann. Geklickt wird sie nie.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.titel_bestellt = "Neu unbekannt"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        for tag in (MONTAG, DIENSTAG):
            self.assertEqual(ergebnis["tage"][tag]["ergebnis"], "nicht_gebucht")
            self.assertIn("(gefunden: „Neu unbekannt“)", ergebnis["tage"][tag]["grund"])
        self.assertEqual((gesendet, portal.klicks, portal.bestellt), ([], [], {MONTAG, DIENSTAG}))
        portal.ohne_knopf = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertIn("(gefunden: keine Aufschrift)", ergebnis["tage"][MONTAG]["grund"])

    def test_tag_ohne_menue_wird_nicht_gesendet(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {date(2026, 12, 12): 380})  # Samstag: kein Menü
        self.assertEqual((ergebnis["tage"][date(2026, 12, 12)]["gesendet"], gesendet), (False, []))

    def test_unbekannte_seite_wirft_vor_dem_senden(self):
        portal = self.portal()
        portal.markierung = "neue-klasse"
        portal.zeichnen()
        with self.assertRaisesRegex(mensamax.SeitenFehler, "Markierung „= bereits bestellt“"):
            self.buchen(portal, {MONTAG: 380})
        self.assertEqual(portal.klicks, [])

    def test_nach_unbekannter_frage_wird_nichts_mehr_gesendet(self):
        portal = self.portal()

        def vor(tag):
            portal.dialogtext = "Möchten Sie alle Bestellungen dieser Woche bestellen?" if tag == MONTAG else None
            portal.zeichnen()

        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, vor=vor)
        self.assertEqual([t for t, _ in gesendet], [MONTAG])  # für den Dienstag wird nicht einmal „gesendet“ gespeichert
        self.assertEqual(portal.bestellt, set())
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "nicht_gebucht")
        self.assertTrue(portal.unbekannte_frage)

    def test_unpassender_dialog_wird_abgebrochen_und_nicht_als_bestellt_gemeldet(self):
        portal = self.portal()
        portal.dialogtext = "Möchten Sie Ihr Kind für diesen Tag abmelden?"  # falscher Dialog beim Bestellen
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((portal.klicks, portal.bestellt), ([], set()))

    def test_seite_nach_dem_senden_nicht_lesbar_ist_unklar(self):
        portal = self.portal()
        portal.nach_senden_defekt = True
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][MONTAG]["gesendet"]), ("unklar", True))
        self.assertIsInstance(ergebnis["woche"], str)
        self.assertEqual(portal.bestellt, {MONTAG})  # gesendet wurde es, bestätigt ist es nicht

    def test_speichern_des_zustands_scheitert_dann_wird_nicht_gesendet(self):
        portal = self.portal()

        def kaputt(tag):
            raise RuntimeError("Datenbank gesperrt")

        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, vor=kaputt)
        self.assertEqual((ergebnis["tage"][MONTAG]["gesendet"], ergebnis["tage"][MONTAG]["ergebnis"]), (False, "nicht_gebucht"))
        self.assertEqual((portal.klicks, portal.bestellt), ([], set()))


# ---------------------------------------------------------------- Oberfläche (Browser, 375 px und PC)
def browser_starten(pw):
    """Microsoft Edge wie in der CI; lokal ersatzweise Chromium von Playwright oder ein angegebener."""
    eigener = os.environ.get("HOMEBASE_TEST_BROWSER")
    versuche = [{"channel": "msedge"}] + ([] if PFLICHT else [{}] + ([{"executable_path": eigener}] if eigener else []))
    letzter = None
    for optionen in versuche:
        try:
            return pw.chromium.launch(**optionen)
        except Exception as fehler:  # noqa: BLE001
            letzter = fehler
    if PFLICHT:
        raise letzter
    raise unittest.SkipTest("Kein Browser startbar")


HANDY, PC = (375, 812), (1366, 900)


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class OberflaecheBuchen(BuchenBasis):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cls.browser = browser_starten(cls.pw)
        except BaseException:
            cls.pw.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def seite(self, groesse):
        kontext = self.browser.new_context(viewport={"width": groesse[0], "height": groesse[1]}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(fehler, [], "JavaScript-Fehler auf der Seite"))
        seite.goto(f"http://127.0.0.1:{self.port}/")
        seite.get_by_label("Zugangscode").fill(test_api.CODES[test_api.ELTERN])
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute").wait_for()
        return seite

    def ohne_ueberlauf(self, seite, name):
        breite = seite.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")
        self.assertLessEqual(breite[0], breite[1], f"{name}: waagerechtes Scrollen")
        ueberstand = seite.evaluate("() => [...document.querySelectorAll('main *')].filter(e => e.getBoundingClientRect().right > "
                                    "document.documentElement.clientWidth + 1).length")
        self.assertEqual(ueberstand, 0, f"{name}: Inhalt ragt über den Rand")

    def test_fortschritt_grosser_auftrag(self):
        weiter = threading.Event()
        self.anbieter.beim_klick = lambda kind, tag: weiter.wait(25) if len(self.anbieter.gesendet) == 40 else None
        self.stand_lesen(JETZT - timedelta(minutes=30), wochen=[MONTAG + timedelta(weeks=i) for i in range(12)])
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/essen/2026-12-07")
        seite.locator("#z-von").fill("2026-12-07")
        seite.locator("#z-bis").fill("2027-02-26")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        seite.get_by_role("button", name="120 Essen bestellen").click()
        try:
            seite.get_by_role("button", name="41 von 120 bearbeitet").wait_for(timeout=20000)
        finally:
            weiter.set()
        seite.locator(".ergebnis").get_by_text("120 gebucht · 0 nicht gebucht · 0 unklar").wait_for()
        self.assertEqual(len(self.anbieter.aufrufe), 3)
        self.assertEqual(len(set(self.anbieter.gesendet)), 120)

    def test_organisieren_essen_zeitraum_bestellen_und_abbestellen_am_handy(self):
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/essen/2026-12-07")
        seite.get_by_role("heading", name="Für einen Zeitraum bestellen oder abbestellen").wait_for()
        seite.get_by_role("button", name="Hinweis anzeigen").first.click()
        self.assertIn("Echtes MensaMax", seite.locator("main").inner_text())
        seite.locator("#z-von").fill("2026-12-07")
        seite.locator("#z-bis").fill("2026-12-09")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        box = seite.locator(".zeitraum-ergebnis")
        box.get_by_text("Anna: 3 zu bestellen", exact=False).wait_for()
        self.assertIn("Ben: 3 zu bestellen", box.inner_text())
        self.assertNotIn("Simulation", box.inner_text())
        self.assertNotIn("frist ist nicht hinterlegt", box.inner_text())  # Wunsch des Nutzers vom 14.12.2026: ohne Frist kein Satz
        self.ohne_ueberlauf(seite, "Zeitraum Vorschau (Handy)")
        seite.get_by_role("button", name="6 Essen bestellen").click()
        karte = seite.locator(".ergebnis")
        karte.get_by_text("6 gebucht · 0 nicht gebucht · 0 unklar").wait_for()
        self.assertIn("Echtes MensaMax", karte.inner_text())
        self.assertNotIn("Simulation", karte.inner_text())
        self.ohne_ueberlauf(seite, "Bestellergebnis (Handy)")
        self.assertEqual(len(self.anbieter.bestellt), 6)
        # Abbestellen: nur Anna, nur Montag
        seite.locator("#z-aktion-abbestellen").check()
        seite.get_by_label("Ben", exact=True).uncheck()
        seite.locator("#z-von").fill("2026-12-07")
        seite.locator("#z-bis").fill("2026-12-07")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        seite.locator(".zeitraum-ergebnis").get_by_text("Anna: 1 abzubestellen", exact=False).wait_for()
        self.assertNotIn("Simulation", seite.locator(".zeitraum-ergebnis").inner_text())
        seite.get_by_role("button", name="1 Essen abbestellen").click()
        seite.locator(".ergebnis").get_by_text("1 abbestellt · 0 nicht abbestellt · 0 unklar").wait_for()
        self.assertEqual(self.anbieter.bestellt, {(k, MONTAG + timedelta(days=d)) for k in ("anna", "ben") for d in range(3)} - {("anna", MONTAG)})
        liste = seite.locator(".essen-liste")
        liste.get_by_text("Anna: Nicht bestellt").first.wait_for()

    def test_zeitraum_abbestellen_warnt_bei_abgelaufener_bestellfrist(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review-Finding Codex: jeder Abbestellweg nennt die Warnung und sendet erst danach trotz_frist.
        status, _ = self.api("PUT", "/api/einstellungen", {
            "bestellen_tage_vorher": 1, "bestellen_bis": "06:00", "abbestellen_tage_vorher": 0, "abbestellen_bis": "08:00"})
        self.assertEqual(status, 200)
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/essen/2026-11-30")
        seite.get_by_role("heading", name="Für einen Zeitraum bestellen oder abbestellen").wait_for()
        seite.locator("#z-aktion-abbestellen").check()
        seite.get_by_label("Ben", exact=True).uncheck()
        seite.locator("#z-von").fill("2026-12-04")
        seite.locator("#z-bis").fill("2026-12-04")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        box = seite.locator(".zeitraum-ergebnis")
        box.get_by_text(re.compile("Bestellfrist vorbei für .*kein erneutes Bestellen")).wait_for()
        self.assertEqual(self.anbieter.trotz, [])
        seite.get_by_role("button", name="1 Essen trotzdem abbestellen").click()
        seite.locator(".ergebnis").get_by_text("1 abbestellt · 0 nicht abbestellt · 0 unklar").wait_for()
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[FREITAG]], set()))

    def test_zeitraum_warnt_nur_fuer_die_tage_mit_abgelaufener_bestellfrist(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review des Nutzers (Codex, P2): Freitag ist vorbei, Montag nicht. Die Warnung nennt nur Freitag, und nur dafür gilt „Ja“.
        status, _ = self.api("PUT", "/api/einstellungen", {
            "bestellen_tage_vorher": 1, "bestellen_bis": "06:00", "abbestellen_tage_vorher": 0, "abbestellen_bis": "08:00"})
        self.assertEqual(status, 200)
        self.anbieter.bestellt = {("anna", FREITAG), ("anna", MONTAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG), ("anna", MONTAG)}  # Montag fragt MensaMax unerwartet ebenfalls
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/essen/2026-11-30")
        seite.get_by_role("heading", name="Für einen Zeitraum bestellen oder abbestellen").wait_for()
        seite.locator("#z-aktion-abbestellen").check()
        seite.get_by_label("Ben", exact=True).uncheck()
        seite.locator("#z-von").fill("2026-12-04")
        seite.locator("#z-bis").fill("2026-12-07")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        warnung = seite.locator(".zeitraum-ergebnis .warnung-frist")
        warnung.wait_for()
        self.assertIn("Freitag, 4. Dezember", warnung.inner_text())
        self.assertNotIn("Montag", warnung.inner_text())
        self.assertIn("für diesen Tag", warnung.inner_text())
        seite.get_by_role("button", name="2 Essen trotzdem abbestellen").click()
        seite.locator(".ergebnis").get_by_text("1 abbestellt · 1 nicht abbestellt · 0 unklar").wait_for()
        self.assertEqual(self.anbieter.trotz, [[FREITAG]])
        self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)})

    def test_ergebniskarte_zeigt_nach_dem_nachlesen_den_endgueltigen_ausgang(self):
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/essen/2026-12-07")
        seite.get_by_role("heading", name="Für einen Zeitraum bestellen oder abbestellen").wait_for()
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        seite.get_by_label("Ben", exact=True).uncheck()
        seite.locator("#z-von").fill("2026-12-07")
        seite.locator("#z-bis").fill("2026-12-07")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        seite.get_by_role("button", name="1 Essen bestellen").click()
        karte = seite.locator(".ergebnis")
        karte.get_by_text("0 gebucht · 0 nicht gebucht · 1 unklar").wait_for()
        # MensaMax ist wieder lesbar; das Nachlesen des Servers klärt den Auftrag (bestellt war er).
        self.anbieter.nach_senden_defekt = set()
        self.hintergrund_beenden()
        self.spaeter()
        self.zustand._nachlesen_zeit = None
        self.zustand._letzter_mensamax = None
        self.zustand.auffrischen()  # startet das Nachlesen
        self.hintergrund_beenden()
        self.zustand.auffrischen()  # klärt den Eintrag
        self.assertEqual(self.zustaende(), {("anna", "2026-12-07"): "bestaetigt"})
        seite.evaluate("offeneAuftraegeKlaeren()")  # sonst nach höchstens 20 Sekunden von selbst
        karte.get_by_text("1 gebucht · 0 nicht gebucht · 0 unklar").wait_for()

    def test_inzwischen_in_mensamax_bestellter_tag_steht_im_ergebnis(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review des Nutzers (Codex, P2): Seit der Vorschau direkt in MensaMax bestellt. Der Kern führt den Tag als „übersprungen“;
        # die Ergebniskarte nennt ihn, statt nur „0 gebucht · 0 nicht gebucht · 0 unklar“ zu zeigen.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/essen/2026-12-07")
        seite.get_by_role("heading", name="Für einen Zeitraum bestellen oder abbestellen").wait_for()
        seite.get_by_label("Ben", exact=True).uncheck()
        seite.locator("#z-von").fill("2026-12-07")
        seite.locator("#z-bis").fill("2026-12-07")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        knopf = seite.get_by_role("button", name="1 Essen bestellen")
        knopf.wait_for()
        self.anbieter.bestellt.add(("anna", MONTAG))
        knopf.click()
        karte = seite.locator(".ergebnis")
        karte.get_by_text("0 gebucht · 0 nicht gebucht · 0 unklar · 1 übersprungen").wait_for()
        gruppe = karte.locator(".ergebnis-gruppe.ueber")
        self.assertIn("Übersprungen: 1", gruppe.inner_text())
        self.assertIn("Anna: schon bestellt", gruppe.inner_text())
        self.assertEqual(self.anbieter.gesendet, [])

    def test_schliesstag_ohne_bestellknopf_und_vorschau_folgt_dem_server(self):
        # Review PR #32: Schließtag laut MensaMax („Keine Ausgabe“) zeigt den Grund, aber keinen Bestellknopf.
        a = mensamax.woche_auswerten(woche_geschlossen(MO), MO)
        self.zustand.speicher.essen_speichern("anna", a["tage"], None, JETZT - timedelta(minutes=5), self.konten["anna"])
        self.zustand.auffrischen()
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
        anna = dialog.locator(".schnell > li", has_text="Anna:")
        anna.get_by_text("Anna: Keine Ausgabe (Weihnachts-Betriebsferien)").wait_for()  # Status, nicht "Noch kein Gericht"
        self.assertNotIn("Noch kein Gericht", anna.inner_text())
        self.assertEqual(anna.get_by_role("button", name="Bestellen", exact=True).count(), 0)
        self.assertEqual(dialog.locator(".schnell > li", has_text="Ben:").get_by_role("button", name="Bestellen", exact=True).count(), 1)
        dialog.get_by_role("button", name="Schließen").click()
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Keine Ausgabe \(Weihnachts-Betriebsferien\)")).wait_for()
        # Review PR #32: Der Hinweis der Vorschau folgt dem Server, auch wenn die Seite einen veralteten Modus kennt.
        ansicht_oeffnen(seite, "#/essen/2026-12-07")
        seite.get_by_role("heading", name="Für einen Zeitraum bestellen oder abbestellen").wait_for()
        seite.evaluate("() => { zustand.buchen = false; }")
        seite.locator("#z-von").fill("2026-12-07")
        seite.locator("#z-bis").fill("2026-12-08")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        box = seite.locator(".zeitraum-ergebnis")
        box.get_by_text("Anna: 2 zu bestellen", exact=False).wait_for()
        self.assertNotIn("Simulation", box.inner_text())  # der Server bucht echt; die Seite hält sich noch für Simulation

    def test_tag_bearbeiten_bestellen_am_handy_und_unklarer_ausgang(self):
        # Geprüft wird die Anzeige des unklaren Ausgangs. Mit stehender Uhr klärt das Nachlesen im Hintergrund ihn nicht gleich
        # (das prüft Neustart.test_unklar_wird_durch_den_naechsten_abruf_geklaert).
        self.anbieter.nach_klick = None
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
        self.assertNotIn("liest MensaMax nur", dialog.inner_text())
        zeile = dialog.locator(".schnell > li", has_text="Anna: Nicht bestellt")
        zeile.get_by_role("button", name="Bestellen", exact=True).click()
        dialog.get_by_text("Anna · Freitag, 4. Dezember · 3,80 €", exact=True).wait_for()
        self.ohne_ueberlauf(seite, "Tag bearbeiten Bestätigung (Handy)")
        dialog.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("✓ Gebucht (von MensaMax bestätigt)").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("anna", FREITAG)})
        # Ben: MensaMax-Seite danach nicht lesbar -> unklar, Stand unbekannt, keine Bestellung behauptet
        self.anbieter.nach_senden_defekt = {("ben", FREITAG)}
        zeile = dialog.locator(".schnell > li", has_text="Ben: Nicht bestellt")
        zeile.get_by_role("button", name="Bestellen", exact=True).click()
        zeile.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("Unklar:").wait_for()
        text = dialog.inner_text()
        self.assertRegex(text, r"Ben: (Auftrag unklar – )?Stand unbekannt")  # sofort oder nach dem Nachladen des Servers
        self.assertNotIn("Ben: Bestellt", text)
        self.assertEqual(self.zustaende(), {("anna", "2026-12-04"): "bestaetigt", ("ben", "2026-12-04"): "unklar"})
        self.ohne_ueberlauf(seite, "Tag bearbeiten unklar (Handy)")

    def test_tagesdialog_vorschau_folgt_dem_server(self):
        # Review PR #32: Hat die Seite einen veralteten Modus (Simulation), zählt im Tagesdialog die Antwort der Vorschau.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
        seite.evaluate("() => { zustand.buchen = false; }")
        zeile = dialog.locator(".schnell > li", has_text="Anna: Nicht bestellt")
        zeile.get_by_role("button", name="Bestellen", exact=True).click()
        dialog.get_by_text("Anna · Freitag, 4. Dezember · 3,80 €", exact=True).wait_for()
        self.assertNotIn("(Simulation)", dialog.inner_text())

    def test_tipp_auf_das_essen_der_handy_woche_bestellt_direkt_und_bestellt_ab(self):
        # Ben 08.12.2026: Ein Tipp aufs Essen bietet Bestellen bzw. Abbestellen je Kind direkt an (ohne Umweg über „Details“);
        # Vorschau, Bestätigung und Nachlesen laufen wie im Tagesdialog.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/woche/2026-11-30")
        # Wie der Essensknopf der Handy-Woche (persönlicher Zugang): das Essen des Tages für alle Kinder
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember")).wait_for()
        seite.evaluate("""() => essenTagDetails(zustand.gezeichneteDaten.tage.find((t) => t.datum === "2026-12-04"), document.body)""")
        fenster = seite.get_by_role("dialog", name="Essen · Freitag, 4. Dezember")
        fenster.get_by_role("button", name="Essen für Ben bestellen").wait_for()
        self.ohne_ueberlauf(seite, "Essen des Tages mit Bestellknöpfen (Handy)")
        fenster.get_by_role("button", name="Essen für Anna bestellen").click()
        bestaetigen = seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember")
        bestaetigen.get_by_text("Anna bestellen · 3,80 €", exact=True).wait_for()
        self.assertEqual(self.anbieter.gesendet, [], "Vor der Bestätigung wird nichts gesendet")
        bestaetigen.get_by_role("button", name="Bestellen", exact=True).click()
        bestaetigen.get_by_text("✓ Anna: Bestellt").wait_for()
        bestaetigen.get_by_role("button", name="Fertig").click()
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).wait_for()  # Woche zeigt den neuen Stand
        seite.evaluate("""() => essenTagDetails(zustand.gezeichneteDaten.tage.find((t) => t.datum === "2026-12-04"), document.body)""")
        fenster.get_by_role("button", name="Essen für Anna abbestellen").click()
        bestaetigen = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        bestaetigen.get_by_text("Anna abbestellen · Erstattung 3,80 €", exact=True).wait_for()
        bestaetigen.get_by_role("button", name="Abbestellen", exact=True).click()
        bestaetigen.get_by_text("✓ Anna: Abbestellt").wait_for()
        self.assertEqual((self.anbieter.bestellt, self.anbieter.gesendet), (set(), [("anna", FREITAG, "bestellen"), ("anna", FREITAG, "abbestellen")]))

    def test_fuer_beide_abbestellen_mit_einer_bestaetigung(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Wunsch des Nutzers vom 14.12.2026: Essenssymbol, „Abbestellen: beide“, eine Bestätigung – fertig.
        self.anbieter.bestellt = {("anna", FREITAG), ("ben", FREITAG)}
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/woche/2026-11-30")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).wait_for()
        seite.evaluate("""() => essenTagDetails(zustand.gezeichneteDaten.tage.find((t) => t.datum === "2026-12-04"), document.body)""")
        fenster = seite.get_by_role("dialog", name="Essen · Freitag, 4. Dezember")
        self.assertEqual(fenster.get_by_role("button", name="Für beide bestellen").count(), 0)
        fenster.get_by_role("button", name="Für beide abbestellen").click()
        bestaetigen = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        bestaetigen.get_by_text("Anna & Ben abbestellen · Erstattung 7,60 €", exact=True).wait_for()
        self.ohne_ueberlauf(seite, "Bestätigung für beide (Handy)")
        self.assertEqual(self.anbieter.gesendet, [])
        bestaetigen.get_by_role("button", name="Abbestellen", exact=True).click()
        bestaetigen.get_by_text("✓ Ben: Abbestellt").wait_for()
        bestaetigen.get_by_text("✓ Anna: Abbestellt").wait_for()
        self.assertEqual(self.anbieter.bestellt, set())
        self.assertEqual(sorted(self.anbieter.gesendet), [("anna", FREITAG, "abbestellen"), ("ben", FREITAG, "abbestellen")])
        # Abbrechen sendet nichts: erneut öffnen, „Bestellen: beide“, dann Abbrechen.
        bestaetigen.get_by_role("button", name="Fertig").click()
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Nicht bestellt")).wait_for()
        seite.evaluate("""() => essenTagDetails(zustand.gezeichneteDaten.tage.find((t) => t.datum === "2026-12-04"), document.body)""")
        fenster.get_by_role("button", name="Für beide bestellen").click()
        seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember").get_by_role("button", name="Abbrechen").click()
        self.assertEqual(len(self.anbieter.gesendet), 2)

    def test_trotzdem_abbestellen_nach_nein_auf_die_fristmeldung(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Bestellfrist nicht hinterlegt: MensaMax fragt nach, homebase sagt „Nein“ und bietet „Trotzdem abbestellen“ an.
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        fenster = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        self.assertEqual(fenster.get_by_text("Bestellfrist vorbei").count(), 0)
        fenster.get_by_role("button", name="Abbestellen", exact=True).click()
        fenster.get_by_text(re.compile(r"✕ Anna: Nicht abbestellt – Bestellfrist in MensaMax abgelaufen")).wait_for()
        self.assertEqual(self.anbieter.bestellt, {("anna", FREITAG)})
        fenster.get_by_role("button", name="Trotzdem abbestellen").click()
        fenster.get_by_text(re.compile("Bestellfrist vorbei für .*kein erneutes Bestellen")).wait_for()
        self.assertEqual(self.anbieter.trotz, [[]])  # erst die Warnung, dann senden
        fenster.get_by_role("button", name="Trotzdem abbestellen").click()
        fenster.get_by_text("✓ Anna: Abbestellt").wait_for()
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[], [FREITAG]], set()))
        self.assertEqual(fenster.get_by_role("button", name="Trotzdem abbestellen").count(), 0)

    def test_nach_nein_warnt_auch_das_neu_geoeffnete_essen(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Nutzer 15.12.2026 (keine Fristen hinterlegt): Nach „Nein“ das Fenster schließen und das Essen neu öffnen – die
        # Bestätigung warnt jetzt gleich und bietet „Trotzdem abbestellen“ an, statt wieder „Nein“ zu bekommen.
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        fenster = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        fenster.get_by_role("button", name="Abbestellen", exact=True).click()
        fenster.get_by_text(re.compile(r"✕ Anna: Nicht abbestellt – Bestellfrist in MensaMax abgelaufen")).wait_for()
        fenster.get_by_role("button", name="Fertig").click()
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        fenster.get_by_text(re.compile("Bestellfrist vorbei für .*kein erneutes Bestellen")).wait_for()
        fenster.get_by_role("button", name="Trotzdem abbestellen").click()
        fenster.get_by_text("✓ Anna: Abbestellt").wait_for()
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[], [FREITAG]], set()))

    def test_bekannte_bestellfrist_warnt_schon_in_der_bestaetigung(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        status, _ = self.api("PUT", "/api/einstellungen", {
            "bestellen_tage_vorher": 1, "bestellen_bis": "06:00", "abbestellen_tage_vorher": 0, "abbestellen_bis": "08:00"})
        self.assertEqual(status, 200)
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        fenster = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        fenster.get_by_text(re.compile("Bestellfrist vorbei für .*kein erneutes Bestellen")).wait_for()
        self.ohne_ueberlauf(seite, "Warnung Bestellfrist (Handy)")
        fenster.get_by_role("button", name="Trotzdem abbestellen").click()
        fenster.get_by_text("✓ Anna: Abbestellt").wait_for()
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[FREITAG]], set()))

    def test_schnellbestaetigung_offline_gesperrt(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review-Finding Codex: auch die Schnellbestätigung wird bei einer Verbindungsstörung „Stand unbekannt“ und gesperrt.
        self.anbieter.bestellt = {("anna", FREITAG), ("ben", FREITAG)}
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/woche/2026-11-30")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).wait_for()
        seite.evaluate("""() => essenTagDetails(zustand.gezeichneteDaten.tage.find((t) => t.datum === "2026-12-04"), document.body)""")
        seite.get_by_role("dialog", name="Essen · Freitag, 4. Dezember").get_by_role("button", name="Für beide abbestellen").click()
        fenster = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        ja = fenster.get_by_role("button", name="Abbestellen", exact=True)
        ja.wait_for()
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        seite.wait_for_function("() => document.querySelector('.essen-schnell .actions .primary')?.disabled === true")
        self.assertIn("Stand unbekannt", fenster.inner_text())
        seite.context.set_offline(False)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_schnellergebnis_uebernimmt_den_nachgelesenen_ausgang(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review-Finding Codex: Geht die Antwort verloren, zeigt das offene Fenster den beim Server nachgelesenen Ausgang.
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.route("**/api/essen/bestellen", lambda r: (r.fetch(), r.abort()))  # Server führt aus, die Antwort geht verloren
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        fenster = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        fenster.get_by_role("button", name="Abbestellen", exact=True).click()
        fenster.get_by_text("✓ Anna: Abbestellt · beim Server nachgelesen").wait_for()
        self.assertEqual(fenster.get_by_text(re.compile("Keine lesbare Rückmeldung")).count(), 0)
        self.assertEqual(self.anbieter.bestellt, set())

    def test_schnellzugriff_nennt_einen_inzwischen_bestellten_tag(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review des Nutzers (Codex, P2): Nach dem Öffnen der Bestätigung direkt in MensaMax bestellt. Der Kern führt den Tag als
        # „übersprungen“; der Schnellzugriff nennt ihn mit Grund statt einer leeren Liste.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Nicht bestellt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna bestellen").click()
        fenster = seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember")
        knopf = fenster.get_by_role("button", name="Bestellen", exact=True)
        knopf.wait_for()
        self.anbieter.bestellt.add(("anna", FREITAG))
        knopf.click()
        fenster.get_by_text("– Anna: Übersprungen – schon bestellt").wait_for()
        self.assertEqual(self.anbieter.gesendet, [])
        # Derselbe Fall im Tagesdialog (Tag bearbeiten) für Ben: „Übersprungen“ statt „Nicht gebucht: –“.
        seite.keyboard.press("Escape")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
        dialog.locator(".schnell > li", has_text="Ben: Nicht bestellt").get_by_role("button", name="Bestellen", exact=True).click()
        jetzt = dialog.get_by_role("button", name="Jetzt bestellen")
        jetzt.wait_for()
        self.anbieter.bestellt.add(("ben", FREITAG))
        jetzt.click()
        dialog.get_by_text("– Übersprungen: schon bestellt").wait_for()
        self.assertEqual(self.anbieter.gesendet, [])

    def zu_alt(self):
        """Der gespeicherte Stand gilt danach als zu alt (Stand unbekannt), ohne dass der Tag vergeht."""
        status, _ = self.api("PUT", "/api/einstellungen", {"mensamax_max_alter_stunden": 1})
        self.assertEqual(status, 200)
        self.spaeter(minuten=60)

    def test_unklarer_stand_liest_vor_dem_abbestellen_nach(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Wunsch des Nutzers vom 14.12.2026: Auch bei zu altem Stand gleich abbestellen; homebase liest vorher selbst nach.
        self.anbieter.bestellt = {("anna", FREITAG), ("ben", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        self.zu_alt()
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        symbol = seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Stand unbekannt"))
        symbol.click()
        details = seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember")
        details.get_by_role("button", name="Essen für Anna bestellen").wait_for()  # Stand unklar: beide Wege
        details.get_by_role("button", name="Essen für Anna abbestellen").click()
        bestaetigen = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        bestaetigen.get_by_text("Anna abbestellen · Erstattung 3,80 €", exact=True).wait_for()
        self.assertTrue(self.anbieter.lesen_aufrufe, "vorher bei MensaMax gelesen")
        self.assertEqual(self.anbieter.gesendet, [])
        bestaetigen.get_by_role("button", name="Abbestellen", exact=True).click()
        bestaetigen.get_by_text("✓ Anna: Abbestellt").wait_for()
        self.assertEqual(self.anbieter.bestellt, {("ben", FREITAG)})
        # Schon im Zielzustand: nichts gesendet, der Grund steht da.
        bestaetigen.get_by_role("button", name="Fertig").click()
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Nicht bestellt")).click()
        details.get_by_role("button", name="Essen für Anna bestellen").wait_for()
        self.assertEqual(details.get_by_role("button", name="Essen für Anna abbestellen").count(), 0)

    def test_trotzdem_nach_nachlesen_nutzt_den_frischen_stand(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review des Nutzers (Codex, P2): Nach dem Nachlesen bei „Stand unbekannt“ und „Nein“ auf die Fristfrage darf der
        # Folgeknopf nicht erneut abrufen (Abrufpause), sondern zeigt die Warnung mit dem frisch gelesenen Stand.
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        self.zu_alt()
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Stand unbekannt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        fenster = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        fenster.get_by_role("button", name="Abbestellen", exact=True).click()
        fenster.get_by_text(re.compile(r"✕ Anna: Nicht abbestellt – Bestellfrist in MensaMax abgelaufen")).wait_for()
        aufrufe = len(self.anbieter.lesen_aufrufe)
        fenster.get_by_role("button", name="Trotzdem abbestellen").click()
        fenster.get_by_text(re.compile("Bestellfrist vorbei für .*kein erneutes Bestellen")).wait_for()
        self.assertEqual(len(self.anbieter.lesen_aufrufe), aufrufe, "kein zweiter Abruf")
        fenster.get_by_role("button", name="Trotzdem abbestellen").click()
        fenster.get_by_text("✓ Anna: Abbestellt").wait_for()
        self.assertEqual((self.anbieter.trotz[-1], self.anbieter.bestellt), ([FREITAG], set()))

    def test_trotzdem_nach_dem_schliessen_oeffnet_nichts_mehr(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review des Nutzers (Codex, P2): Langsames Neuladen, „Trotzdem abbestellen“, dann „Fertig“: Das Fenster bleibt zu.
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.frist_meldung = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(hours=1))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.evaluate("""() => { const alt = route; window.__freigabe = null;
            route = (o) => new Promise((fertig) => { window.__freigabe = () => alt(o).then(fertig); }); }""")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        fenster = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        fenster.get_by_role("button", name="Abbestellen", exact=True).click()
        fenster.get_by_text(re.compile(r"✕ Anna: Nicht abbestellt – Bestellfrist in MensaMax abgelaufen")).wait_for()
        fenster.get_by_role("button", name="Trotzdem abbestellen").click()
        fenster.get_by_role("button", name="Fertig").click()
        seite.wait_for_function("() => typeof window.__freigabe === 'function'")
        # Codex-Review (P2): Inzwischen sind die Essensdetails des Tages wieder offen; die alte Folgeaktion ersetzt sie nicht.
        seite.evaluate("""() => essenTagDetails(zustand.gezeichneteDaten.tag, document.body)""")
        details = seite.get_by_role("dialog", name="Essen · Freitag, 4. Dezember")
        details.wait_for()
        seite.evaluate("() => window.__freigabe()")
        seite.wait_for_function("() => typeof route === 'function'")
        seite.wait_for_timeout(500)  # kein Ereignis für „ersetzt nichts“: kurz abwarten
        details.wait_for()
        self.assertEqual(seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember").count(), 0)
        self.assertEqual((self.anbieter.trotz, self.anbieter.bestellt), ([[]], {("anna", FREITAG)}))

    def test_fremder_abruf_eines_anderen_tabs_gilt_nicht_als_nachgelesen(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        # Review des Nutzers (Codex, P2): Ein anderer Tab liest gerade Ben in der Folgewoche (409). Dessen Abschluss deckt Annas
        # Freitag nicht ab: Stand unbekannt, keine Vorschau, nichts gesendet.
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        self.zu_alt()
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        fremd = {"nr": 999, "woche": "2026-12-07", "wochen": ["2026-12-07"], "kind": "ben", "fortschritt": None,
                 "abbruch": False, "meldungen": []}
        seite.route("**/api/quellen/mensamax/abrufen", lambda r: r.fulfill(status=409, content_type="application/json",
                    body=json.dumps({"fehler": "Ein MensaMax-Abruf läuft gerade.", "abruf": {**fremd, "zustand": "laeuft"}})))
        seite.route("**/api/quellen/mensamax/abruf", lambda r: r.fulfill(status=200, content_type="application/json",
                    body=json.dumps({**fremd, "zustand": "fertig", "ok": True, "text": "Fertig."})))
        vorschauen = []
        seite.on("request", lambda a: vorschauen.append(a.url) if "/api/essen/vorschau" in a.url else None)
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Stand unbekannt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        fenster = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        fenster.get_by_text(re.compile("Stand unbekannt – MensaMax wurde gerade für eine andere Auswahl gelesen")).wait_for()
        self.assertEqual(fenster.get_by_text("Nichts abzubestellen").count(), 0)
        self.assertEqual((vorschauen, self.anbieter.gesendet), ([], []))

    def test_unklarer_stand_meldet_einen_fehler_beim_nachlesen(self):
        if not self.BUCHEN:
            self.skipTest("nur mit eingeschaltetem Buchen")
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        self.zu_alt()
        self.anbieter.lesen_fehler = "MensaMax nicht erreichbar."
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Stand unbekannt")).click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        bestaetigen = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        bestaetigen.locator(".problem").first.wait_for()
        self.assertEqual(bestaetigen.get_by_role("button", name="Abbestellen", exact=True).count(), 0)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ohne_moegliche_aktion_nennt_der_tag_den_grund(self):
        # Kein Menü bei echtem MensaMax: kein Bestellknopf, der sicher scheitert, sondern der Grund.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.evaluate("""() => {
            const tag = JSON.parse(JSON.stringify(zustand.gezeichneteDaten.tag));
            const anna = tag.kinder.find((k) => k.id === "anna");
            Object.assign(anna.essen, { status: "kein_angebot", text: "Kein Angebot", hinweis: null, hinweis_art: null });
            tag.hinweise = tag.hinweise.filter((h) => h.kind !== "anna");
            const ben = tag.kinder.find((k) => k.id === "ben");
            Object.assign(ben.essen, { status: "kein_essen_geplant", text: "Kein Essen geplant", hinweis: null, hinweis_art: null });
            tag.hinweise = tag.hinweise.filter((h) => h.kind !== "ben");
            tagBearbeiten(tag);
        }""")
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
        dialog.get_by_text("MensaMax bietet für diesen Tag noch kein Menü an").wait_for()
        dialog.get_by_text("Für diesen Tag ist kein Essen geplant.").wait_for()
        self.assertEqual(dialog.locator(".essen-aktion").count(), 0)

    def test_tipp_auf_das_essens_symbol_bestellt_und_bestellt_ab_am_pc(self):
        seite = self.seite(PC)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("heading", name="Freitag", exact=True).wait_for()
        symbol = seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember.*Details öffnen"))
        symbol.click()
        details = seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember")
        details.get_by_role("button", name="Essen für Anna bestellen").click()
        dialog = seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember")
        dialog.get_by_text("Anna bestellen · 3,80 €", exact=True).wait_for()
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        dialog.get_by_text("✓ Anna: Bestellt").wait_for()
        dialog.get_by_role("button", name="Fertig").click()
        symbol = seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Bestellt.*Details öffnen"))
        symbol.click()
        seite.get_by_role("dialog", name="Anna · Freitag, 4. Dezember").get_by_role("button", name="Essen für Anna abbestellen").click()
        dialog = seite.get_by_role("dialog", name="Abbestellen · Freitag, 4. Dezember")
        dialog.get_by_role("button", name="Abbestellen", exact=True).click()
        dialog.get_by_text("✓ Anna: Abbestellt").wait_for()
        self.assertEqual((self.anbieter.bestellt, self.anbieter.gesendet), (set(), [("anna", FREITAG, "bestellen"), ("anna", FREITAG, "abbestellen")]))


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class OberflaecheOhneBuchen(OberflaecheBuchen):
    test_fortschritt_grosser_auftrag = None
    BUCHEN = False

    def test_ohne_schalter_keine_bestellknoepfe_wie_bisher(self):
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/essen/2026-12-07")
        seite.get_by_text("homebase liest MensaMax nur").wait_for()
        hilfe = seite.get_by_text("Bestellungen ändern Sie in MensaMax oder Familienmensa.", exact=False)
        info = seite.get_by_label("Hilfe zu MensaMax")
        self.assertFalse(hilfe.is_visible())
        info.focus()
        seite.keyboard.press("Enter")
        hilfe.wait_for()
        seite.evaluate("() => route({hintergrund: true})")
        self.assertTrue(hilfe.is_visible())
        self.assertTrue(info.evaluate("e => e === document.activeElement"))
        self.assertEqual(seite.get_by_role("button", name="Bestellen", exact=True).count(), 0)
        self.assertEqual(seite.get_by_text("Für einen Zeitraum bestellen").count(), 0)
        ansicht_oeffnen(seite, "#/tag/2026-12-04")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
        self.assertEqual(dialog.get_by_role("button", name="Bestellen", exact=True).count(), 0)
        dialog.get_by_role("button", name="Schließen").click()
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember.*Details öffnen")).click()
        self.assertEqual(seite.get_by_role("button", name="Essen für Anna bestellen").count(), 0)
        self.assertEqual(seite.get_by_text("Zum Bestellen erst").count(), 0)  # ohne Buchen auch kein Grund
        seite.keyboard.press("Escape")
        ansicht_oeffnen(seite, "#/woche/2026-11-30")
        seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember")).wait_for()
        seite.evaluate("""() => essenTagDetails(zustand.gezeichneteDaten.tage.find((t) => t.datum === "2026-12-04"), document.body)""")
        fenster = seite.get_by_role("dialog", name="Essen · Freitag, 4. Dezember")
        fenster.get_by_role("button", name="Details zu Anna").wait_for()
        self.assertEqual(fenster.locator(".essen-aktion").count(), 0)

    def test_buchen_nach_neustart_eingeschaltet_zeigt_echte_vorschau(self):
        # Bens Meldung 12/2026: Angemeldet vor dem Einschalten, danach stand in der Vorschau „Simulation“, gebucht wurde aber echt.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/essen/2026-12-07")
        seite.get_by_text("homebase liest MensaMax nur").wait_for()
        self.zustand.buchen = True  # Server mit HOMEBASE_BUCHEN=ein neu gestartet, die Seite bleibt angemeldet
        seite.evaluate("() => route({hintergrund: true})")
        seite.get_by_role("heading", name="Für einen Zeitraum bestellen oder abbestellen").wait_for()
        seite.locator("#z-von").fill("2026-12-07")
        seite.locator("#z-bis").fill("2026-12-08")
        seite.get_by_role("button", name="Vorschau berechnen").click()
        box = seite.locator(".zeitraum-ergebnis")
        box.get_by_text("Anna: 2 zu bestellen", exact=False).wait_for()
        self.assertNotIn("Simulation", box.inner_text())  # der Server bucht echt; die Seite hält sich noch für Simulation

    # Die geerbten Tests laufen nur mit eingeschaltetem Buchen.
    test_organisieren_essen_zeitraum_bestellen_und_abbestellen_am_handy = None
    test_tag_bearbeiten_bestellen_am_handy_und_unklarer_ausgang = None
    test_tipp_auf_das_essens_symbol_bestellt_und_bestellt_ab_am_pc = None
    test_tipp_auf_das_essen_der_handy_woche_bestellt_direkt_und_bestellt_ab = None
    test_ohne_moegliche_aktion_nennt_der_tag_den_grund = None
    test_ergebniskarte_zeigt_nach_dem_nachlesen_den_endgueltigen_ausgang = None
    test_schliesstag_ohne_bestellknopf_und_vorschau_folgt_dem_server = None
    test_tagesdialog_vorschau_folgt_dem_server = None


class OffeneWochen(unittest.TestCase):
    """Wochen mit offenen Einträgen, die MensaMax noch zeigen kann: laufende Woche bis zwölf Wochen danach."""

    def test_reicht_zwoelf_wochen_voraus(self):
        heute = date(2026, 12, 3)  # Donnerstag; laufende Woche ab Montag 30.11.2026
        montag = date(2026, 11, 30)
        tage = [montag + timedelta(weeks=n, days=1) for n in (0, 8, 12, 13)]
        speicher = types.SimpleNamespace(buchungen=lambda nur_offen: [{"datum": str(tag)} for tag in tage])
        self.assertEqual(buchen.offene_wochen(speicher, heute), [montag + timedelta(weeks=n) for n in (0, 8, 12)])


if __name__ == "__main__":
    unittest.main()
