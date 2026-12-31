"""„MensaMax abrufen“ in der Webansicht: Hintergrundabruf der angezeigten Woche (nur Simulatoren, erfundene Daten)."""

import importlib.util
import json
import re
import threading
import time
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from homebase import abruf, regeln, server, speicher as speicher_modul
from homebase.bestellkern import mensamax
from homebase.quellen import konfiguration

from . import test_api
from .hilfen import ansicht_oeffnen, beruehrhoehe
from .test_abrufzeitraum import GROESSEN, PFLICHT, AbrufenBasis
from .test_quellen import JETZT, MO, woche, woche_geschlossen, zelle

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # lokal ohne Playwright werden die Browsertests übersprungen (in der CI sind sie Pflicht)
    sync_playwright = None

ERSTE_WOCHE = date(2026, 11, 30)  # Montag der laufenden Woche (JETZT ist Donnerstag, 03.12.2026)
NAECHSTE = ERSTE_WOCHE + timedelta(weeks=1)


class Lesesimulator:
    """Ersatz für mensamax.lesen: liefert je Kind und Woche eine Auswertung (Montag bestellt) oder einen Fehlertext."""

    def __init__(self):
        self.aufrufe: list[list[date]] = []
        self.konten: list[list[str]] = []
        self.fehler: dict[tuple[str, date], str] = {}  # (Kind, Wochenmontag) -> Fehlertext
        self.geschlossen: set[tuple[str, date]] = set()  # (Kind, Wochenmontag): MensaMax zeigt "Keine Ausgabe" (Betriebsferien)
        self.schritt = None  # optional: wird vor jeder gelesenen Woche (Kind, Montag) aufgerufen
        self.vorher = None  # optional: wird vor dem Ergebnis aufgerufen (z. B. blockieren oder Zuordnung ändern)

    def __call__(self, konten, geheim, wochen, kanal, fortschritt=None, abbruch=None, nach_woche=None):
        self.aufrufe.append(list(wochen))
        self.konten.append([k.kind for k in konten])
        if self.vorher:
            self.vorher()
        ergebnis = {}
        for kind_nr, konto in enumerate(konten, 1):
            if abbruch and abbruch():
                break
            je_woche = {}
            ergebnis[konto.kind] = {"wochen": je_woche}
            for woche_nr, w in enumerate(wochen, 1):
                if abbruch and abbruch():
                    break
                if fortschritt:
                    fortschritt(kind_nr, len(konten), woche_nr, len(wochen))
                if self.schritt:
                    self.schritt(konto.kind, w)
                if (konto.kind, w) in self.fehler:
                    je_woche[w] = self.fehler[(konto.kind, w)]
                    continue
                if (konto.kind, w) in self.geschlossen:
                    je_woche[w] = mensamax.woche_auswerten(woche_geschlossen(w), w)
                    if nach_woche:
                        nach_woche(konto.kind, w, je_woche[w])
                    continue
                zellen = [zelle(w + timedelta(i), i + 1, klassen=("speiseplan-menue", "tdselected") if i == 0 else ("speiseplan-menue",))
                          for i in range(5)]
                je_woche[w] = mensamax.woche_auswerten(woche(*zellen), w)
                if nach_woche:
                    nach_woche(konto.kind, w, je_woche[w])
        return ergebnis


class MensaMaxBasis(AbrufenBasis):
    """Lesebetrieb mit Lesesimulator statt Browser."""

    PRUEFUNG_ERSETZEN = True  # Abhängigkeitsprüfung (Playwright) ersetzen; die Klasse Abhaengigkeiten prüft sie echt

    def setUp(self):
        super().setUp()
        self.lesen = Lesesimulator()
        ersetzt = [(mensamax, "lesen", self.lesen)] + ([(abruf, "playwright_pruefen", lambda: None), (abruf._kern, "playwright_pruefen", lambda: None)]
                                                           if self.PRUEFUNG_ERSETZEN else [])
        for gegenstand, name, ersatz in ersetzt:
            muster = patch.object(gegenstand, name, ersatz)
            muster.start()
            self.addCleanup(muster.stop)
        # Cleanups laufen in umgekehrter Reihenfolge: erst den Hintergrundabruf beenden lassen, dann die Simulatoren abbauen
        # und den Datenordner löschen.
        self.addCleanup(self.hintergrund_abwarten)

    def hintergrund_abwarten(self):
        """Ein Abruf im Hintergrund hält die Sperrdatei im Datenordner offen. Unter Windows lässt sich der Ordner erst löschen,
        wenn er beendet ist (sonst PermissionError WinError 32 beim Aufräumen und ein Folgefehler im Test)."""
        ende = time.monotonic() + 15
        while time.monotonic() < ende:
            with self.zustand.mensamax_sperre:
                if self.zustand._mensamax_abruf.get("zustand") != "laeuft":
                    return
            time.sleep(0.02)
        self.fail("Der MensaMax-Abruf im Hintergrund endet nicht")

    def starten(self, datum, keks="eltern", koerper=None):
        keks = self.eltern if keks == "eltern" else keks
        antwort, inhalt = self.anfrage("POST", "/api/quellen/mensamax/abrufen", {"woche": datum} if koerper is None else koerper, keks=keks)
        return antwort.status, json.loads(inhalt)

    def status(self, keks="eltern"):
        keks = self.eltern if keks == "eltern" else keks
        antwort, inhalt = self.anfrage("GET", "/api/quellen/mensamax/abruf", keks=keks)
        return antwort.status, json.loads(inhalt)

    def abwarten(self, sekunden=10):
        ende = time.monotonic() + sekunden
        while time.monotonic() < ende:
            status, antwort = self.status()
            self.assertEqual(status, 200)
            if antwort["zustand"] != "laeuft":
                return antwort
            time.sleep(0.02)
        self.fail("Abruf endet nicht")

    def freigeben_mensamax(self):
        self.zustand._letzter_mensamax -= server.ABRUF_PAUSE + 1

    def freigeben_nach_start(self):
        if self.zustand._letzter_mensamax is not None:
            self.freigeben_mensamax()

    def essen(self, kind, tag, woche_ab=None):
        antwort, inhalt = self.anfrage("GET", f"/api/woche?datum={woche_ab or tag}", keks=self.eltern)
        self.assertEqual(antwort.status, 200, inhalt)
        for t in json.loads(inhalt)["tage"]:
            if t["datum"] == tag:
                return next(k["essen"] for k in t["kinder"] if k["id"] == kind)
        self.fail("Tag fehlt")

    def zeilen(self):
        with closing(speicher_modul.sqlite3.connect(self.zustand.speicher.pfad)) as db:
            return db.execute("SELECT COUNT(*) FROM abruf_essen").fetchone()[0]

    def blockieren(self):
        """Der Lesesimulator wartet, bis `weiter` gesetzt ist; `laeuft` meldet, dass er gestartet ist."""
        laeuft, weiter = threading.Event(), threading.Event()
        self.lesen.vorher = lambda: (laeuft.set(), weiter.wait(10))
        self.addCleanup(weiter.set)
        return laeuft, weiter


class Rechte(MensaMaxBasis):
    def test_eltern_starten_und_lesen_das_ergebnis(self):
        status, antwort = self.starten("2026-12-04")  # Freitag der laufenden Woche -> Montag 30.11.
        self.assertEqual(status, 202, antwort)
        self.assertEqual((antwort["zustand"], antwort["woche"]), ("laeuft", "2026-11-30"))
        ende = self.abwarten()
        self.assertEqual((ende["zustand"], ende["ok"]), ("fertig", True))
        self.assertIn("abgerufen für die Woche ab 30.11.2026", ende["text"])
        self.assertEqual(self.lesen.aufrufe, [[ERSTE_WOCHE]])
        self.assertEqual(self.lesen.konten, [["anna", "ben"]])

    def test_ohne_anmeldung_nie(self):
        self.assertEqual(self.starten("2026-12-04", keks=None)[0], 401)
        self.assertEqual(self.status(keks=None)[0], 401)
        self.assertEqual(self.lesen.aufrufe, [])
        self.assertEqual(self.zustand._mensamax_abruf, {"zustand": "leer"})

    def test_kuechentablet_darf_abrufen(self):
        familie = self.anmelden(test_api.FAMILIE)  # Entscheidung vom 07.12.2026: Alltag wie Eltern
        self.assertEqual(self.status(keks=familie)[0], 200)
        self.assertNotIn(self.starten("2026-12-04", keks=familie)[0], (401, 403))

    def test_fremde_herkunft_wird_abgelehnt(self):
        antwort, _ = self.anfrage("POST", "/api/quellen/mensamax/abrufen", {"woche": "2026-12-04"}, keks=self.eltern,
                                  kopf={"Origin": "http://fremd.example"})
        self.assertEqual(antwort.status, 403)
        self.assertEqual(self.lesen.aufrufe, [])


class Beispielbetrieb(MensaMaxBasis):
    echt = False

    def test_beispielbetrieb_ist_gesperrt(self):
        self.assertEqual(self.starten("2026-12-04")[0], 409)
        self.assertEqual(self.status()[0], 409)
        self.assertEqual(self.lesen.aufrufe, [])


class Eingabe(MensaMaxBasis):
    def test_ungueltige_eingaben_lesen_nichts(self):
        faelle = [
            ({"woche": 20261204}, "Format"), ({"woche": None}, "Format"), ({"woche": ["2026-12-04"]}, "Format"),
            ({"woche": ""}, "Format"), ({"woche": "04.12.2026"}, "Format"), ({"woche": "2026-12-04T00:00"}, "Format"),
            ({"woche": "2026-1-4"}, "Format"), ({"woche": " 2026-12-04"}, "Format"),
            ({"woche": "２０２６-１２-０４"}, "Format"),  # Ziffern anderer Schriften
            ({"woche": "2026-13-01"}, "gibt es nicht"), ({"woche": "2027-02-29"}, "gibt es nicht"),
            ({}, "genau eine Woche"), ({"woche": "2026-12-04", "wochen": 2}, "genau eine Woche"),
            ({"datum": "2026-12-04"}, "genau eine Woche"), ([], "genau eine Woche"), ("2026-12-04", "genau eine Woche"),
        ]
        for koerper, text in faelle:
            with self.subTest(koerper=koerper):
                status, antwort = self.starten(None, koerper=koerper)
                self.assertEqual(status, 400, antwort)
                self.assertIn(text, antwort["fehler"])
        self.assertEqual(self.lesen.aufrufe, [])
        self.assertEqual(self.zustand._mensamax_abruf, {"zustand": "leer"})

    def test_grenzen_vergangenheit_und_zukunft(self):
        letzter_montag = ERSTE_WOCHE + timedelta(weeks=abruf.MENSAMAX_MAX_WOCHEN_VORAUS)  # 22.02.2027
        zulaessig = ["2026-11-30", "2026-12-06", str(letzter_montag), str(letzter_montag + timedelta(days=6))]
        for datum in zulaessig:
            with self.subTest(zulaessig=datum):
                self.freigeben_nach_start()
                self.assertEqual(self.starten(datum)[0], 202)
                self.abwarten()
        unzulaessig = [("2026-11-29", "Vergangene"), ("2025-01-01", "Vergangene"), ("0001-01-01", "Vergangene"),
                       (str(letzter_montag + timedelta(days=7)), "Zu weit"), ("2099-01-01", "Zu weit"), ("9999-12-31", "Zu weit")]
        for datum, text in unzulaessig:
            with self.subTest(unzulaessig=datum):
                status, antwort = self.starten(datum)
                self.assertEqual(status, 400, antwort)
                self.assertIn(text, antwort["fehler"])
        self.assertEqual(len(self.lesen.aufrufe), len(zulaessig))

    def test_berliner_zeit_entscheidet_ueber_die_laufende_woche(self):
        # Sonntag 06.12.2026, 23:30 UTC ist in Berlin schon Montag, 07.12., 00:30: Die Woche ab 30.11. ist vergangen.
        self.zustand.jetzt_fest = datetime(2026, 12, 6, 23, 30, tzinfo=timezone.utc)
        self.assertEqual(self.starten("2026-12-06")[0], 400)
        self.assertEqual(self.starten("2026-11-30")[0], 400)
        self.assertEqual(self.starten("2026-12-07")[0], 202)
        self.abwarten()
        self.assertEqual(self.lesen.aufrufe, [[date(2026, 12, 7)]])
        # Genauso am Ende des erlaubten Bereichs: Ab Montag, 25.01.2027 (Berlin) reicht er bis Sonntag, 25.04.
        self.zustand.jetzt_fest = datetime(2027, 1, 24, 23, 30, tzinfo=timezone.utc)  # Berlin: Montag, 25.01., 00:30
        self.freigeben_mensamax()
        self.assertEqual(self.starten("2027-04-25")[0], 202)  # Sonntag der Woche "laufende + 12"
        self.abwarten()
        self.freigeben_mensamax()
        self.assertEqual(self.starten("2027-04-26")[0], 400)

    def test_ohne_zugeordnetes_konto_gibt_es_nichts_zu_lesen(self):
        f = self.zustand.speicher.familie()
        f["kinder"] = [{k: v for k, v in kind.items() if k != "mensamax"} for kind in f["kinder"]]
        self.zustand.speicher.familie_speichern(f, f["stand"])
        status, antwort = self.starten("2026-12-04")
        self.assertEqual(status, 409)
        self.assertIn("kein MensaMax-Konto", antwort["fehler"])
        self.assertEqual(self.lesen.aufrufe, [])


class Ablauf(MensaMaxBasis):
    def test_laeuft_im_hintergrund_und_zweiter_start_bekommt_eine_meldung(self):
        laeuft, weiter = self.blockieren()
        status, antwort = self.starten("2026-12-04")
        self.assertEqual((status, antwort["zustand"]), (202, "laeuft"))  # die Antwort wartet nicht auf MensaMax
        self.assertTrue(laeuft.wait(10))
        self.assertEqual(self.status()[1]["zustand"], "laeuft")
        self.assertEqual(self.essen("anna", "2026-11-30")["status"], "unbekannt")  # noch nichts gespeichert
        status, antwort = self.starten("2026-12-11")
        self.assertEqual(status, 409)
        self.assertIn("läuft gerade", antwort["fehler"])
        self.assertEqual(antwort["abruf"]["zustand"], "laeuft")
        weiter.set()
        self.assertEqual(self.abwarten()["zustand"], "fertig")
        self.assertEqual(len(self.lesen.aufrufe), 1)  # nur der erste Abruf hat gelesen
        self.assertEqual(self.essen("anna", "2026-11-30")["status"], "bestellt")
        self.assertEqual(self.essen("ben", "2026-11-30")["status"], "bestellt")
        self.assertEqual(self.essen("anna", "2026-12-01")["status"], "nicht_bestellt")

    def test_drosselung_einmal_je_minute(self):
        self.assertEqual(self.starten("2026-12-04")[0], 202)
        self.abwarten()
        status, antwort = self.starten("2026-12-04")
        self.assertEqual(status, 429)
        self.assertIn("gerade erst abgerufen", antwort["fehler"])
        self.assertEqual(len(self.lesen.aufrufe), 1)
        self.freigeben_mensamax()
        self.assertEqual(self.starten("2026-12-11")[0], 202)
        self.abwarten()
        self.assertEqual(len(self.lesen.aufrufe), 2)

    def test_wiederholter_abruf_erzeugt_keine_doppelten_eintraege(self):
        self.starten("2026-12-04")
        self.abwarten()
        zeilen = self.zeilen()
        self.assertEqual(zeilen, 14)  # zwei Kinder mal sieben Tage
        self.freigeben_mensamax()
        self.starten("2026-12-04")
        self.abwarten()
        self.assertEqual(self.zeilen(), zeilen)
        self.assertEqual(self.essen("anna", "2026-11-30")["status"], "bestellt")

    def test_laeuft_ein_kommandozeilenabruf_gibt_es_eine_meldung_statt_wartezeit(self):
        with abruf.allein(self.zustand.datenordner):  # wie 'python -m homebase.abruf mensamax'
            beginn = time.monotonic()
            status, antwort = self.starten("2026-12-04")
            self.assertLess(time.monotonic() - beginn, 5)
        self.assertEqual(status, 409)
        self.assertIn("Ein anderer Abruf läuft gerade", antwort["fehler"])
        self.assertEqual(self.lesen.aufrufe, [])
        self.assertEqual(self.status()[1]["zustand"], "leer")
        self.assertEqual(self.starten("2026-12-04")[0], 202)  # danach geht es, die Pause wurde nicht verbraucht
        self.abwarten()

    def test_waehrend_der_webabruf_laeuft_sperrt_er_die_kommandozeile_und_endet_mit_freigabe(self):
        laeuft, weiter = self.blockieren()
        self.starten("2026-12-04")
        self.assertTrue(laeuft.wait(10))
        with self.assertRaisesRegex(abruf.AbrufFehler, "Ein anderer Abruf läuft gerade"):
            with abruf.allein(self.zustand.datenordner):
                pass
        self.assertEqual(self.abrufen()[0], 409)  # auch der Google-Knopf bekommt die Meldung
        weiter.set()
        self.abwarten()
        with abruf.allein(self.zustand.datenordner):  # Sperre ist wieder frei
            pass

    def test_fehler_einer_woche_macht_nur_diese_woche_unbekannt(self):
        self.starten("2026-12-04")
        self.abwarten()
        self.freigeben_mensamax()
        self.starten("2026-12-11")
        self.abwarten()
        self.assertEqual(self.essen("anna", "2026-12-07")["status"], "bestellt")
        # Zweiter Abruf der nächsten Woche: Anna scheitert, Ben nicht. Die Woche davor bleibt unberührt.
        self.lesen.fehler[("anna", NAECHSTE)] = "Keine Menüzellen im Speiseplan gefunden – Seitenaufbau unbekannt."
        self.freigeben_mensamax()
        self.starten("2026-12-11")
        ende = self.abwarten()
        self.assertEqual((ende["zustand"], ende["ok"]), ("fehler", False))
        self.assertIn("1 von 2 Kindern", ende["text"])
        self.assertTrue(any("anna" in m and "Stand unbekannt" in m for m in ende["meldungen"]), ende["meldungen"])
        self.assertFalse(any("ben" in m and "Stand unbekannt" in m for m in ende["meldungen"]))
        for tag in range(7):
            datum = (NAECHSTE + timedelta(days=tag)).isoformat()
            anna = self.essen("anna", datum)
            self.assertEqual((anna["status"], anna["abruf_fehler"]), ("unbekannt", True), datum)  # nie "nicht bestellt"
        self.assertEqual(self.essen("ben", "2026-12-07")["status"], "bestellt")
        self.assertEqual(self.essen("anna", "2026-11-30")["status"], "bestellt")  # andere Woche unverändert

    def test_betriebsferien_sind_kein_angebot_fuer_beide_kinder(self):
        # Bens Meldung 12/2026: Woche ohne Ausgabe war "Stand unbekannt". Jetzt "kein Angebot", auch beim zweiten Abruf.
        self.lesen.geschlossen.update({("anna", NAECHSTE), ("ben", NAECHSTE)})
        for runde in range(2):
            with self.subTest(runde=runde):
                if runde:
                    self.freigeben_mensamax()
                self.starten("2026-12-08")
                ende = self.abwarten()
                self.assertEqual((ende["zustand"], ende["ok"]), ("fertig", True), ende)
                self.assertFalse(any("Stand unbekannt" in m for m in ende["meldungen"]), ende["meldungen"])
                for kind in ("anna", "ben"):
                    for tag in range(7):
                        essen = self.essen(kind, (NAECHSTE + timedelta(days=tag)).isoformat())
                        # Kita-Tage zeigen "kein Angebot", Tage ohne Kita "kein Essen geplant" – nie unbekannt oder nicht bestellt.
                        self.assertIn(essen["status"], ("kein_angebot", "kein_essen_geplant"))
                        self.assertFalse(essen["abruf_fehler"])
                    montag = self.essen(kind, NAECHSTE.isoformat())
                    self.assertEqual(montag["status"], "kein_angebot")
                    # Review PR #32: Der Grund ist der Status (auch für zugängliche Namen), kein Gericht.
                    self.assertEqual((montag["text"], montag["gericht"], montag.get("keine_ausgabe")),
                                     ("Keine Ausgabe (Weihnachts-Betriebsferien)", None, True))
        # Review PR #32: Ist der Stand veraltet, bleibt nur "Stand unbekannt", ohne Schließungsgrund.
        self.zustand.jetzt_fest = self.zustand.jetzt() + timedelta(hours=40)
        for kind in ("anna", "ben"):
            montag = self.essen(kind, NAECHSTE.isoformat())
            self.assertEqual((montag["status"], montag["text"], montag["gericht"]), ("unbekannt", "Stand unbekannt", None))
            self.assertNotIn("keine_ausgabe", montag)

    def test_fehler_ohne_vorheriger_stand_ist_nie_nicht_bestellt(self):
        self.lesen.fehler.update({("anna", NAECHSTE): "MensaMax nicht eindeutig erreichbar.",
                                  ("ben", NAECHSTE): "Anmeldung fehlgeschlagen. Kontodaten und Erreichbarkeit prüfen."})
        self.starten("2026-12-08")
        ende = self.abwarten()
        self.assertEqual(ende["zustand"], "fehler")
        self.assertIn("2 von 2 Kindern", ende["text"])
        for kind in ("anna", "ben"):
            for tag in range(7):
                essen = self.essen(kind, (NAECHSTE + timedelta(days=tag)).isoformat())
                self.assertEqual(essen["status"], "unbekannt")
                self.assertNotIn(essen["status"], ("nicht_bestellt", "kein_angebot"))

    def test_zuordnung_waehrend_des_abrufs_geaendert_speichert_nichts(self):
        def aendern():
            f = self.zustand.speicher.familie()
            f["kinder"] = [{k: v for k, v in kind.items() if k != "mensamax"} for kind in f["kinder"]]
            self.zustand.speicher.familie_speichern(f, f["stand"])
        self.lesen.vorher = aendern
        self.starten("2026-12-04")
        ende = self.abwarten()
        self.assertEqual((ende["zustand"], ende["ok"]), ("fehler", False))
        self.assertTrue(all("nicht gespeichert" in m for m in ende["meldungen"]), ende["meldungen"])
        self.assertEqual(self.zeilen(), 0)

    def test_unerwarteter_fehler_ist_kein_erfolg_und_gibt_die_sperre_frei(self):
        with patch.object(abruf, "mensamax_abrufen", side_effect=RuntimeError("kaputt")):
            self.starten("2026-12-04")
            ende = self.abwarten()
        self.assertEqual((ende["zustand"], ende["ok"]), ("fehler", False))
        self.assertIn("unerwartet fehlgeschlagen", ende["text"])
        self.assertNotIn("kaputt", ende["text"])
        with abruf.allein(self.zustand.datenordner):
            pass

    def test_lesedienst_wirft_ausnahme_gilt_als_stand_unbekannt(self):
        def kaputt():
            raise OSError("Browser weg")
        self.lesen.vorher = kaputt
        self.starten("2026-12-04")
        ende = self.abwarten()
        self.assertEqual(ende["zustand"], "fehler")
        self.assertEqual(self.essen("anna", "2026-11-30")["status"], "unbekannt")
        self.assertTrue(any("nicht startbar" in m for m in ende["meldungen"]), ende["meldungen"])


class Zeitraum(MensaMaxBasis):
    """Wählbarer Zeitraum: 1 bis 13 Wochen ab der angezeigten Woche, nie über die Grenze hinaus."""

    def test_anzahl_der_wochen_wird_gelesen(self):
        for anzahl in (1, 2, 4, 13):
            with self.subTest(anzahl=anzahl):
                self.freigeben_nach_start()
                status, antwort = self.starten(None, koerper={"woche": "2026-12-04", "anzahl": anzahl})
                self.assertEqual(status, 202, antwort)
                self.assertEqual(antwort["wochen"], [str(ERSTE_WOCHE + timedelta(weeks=i)) for i in range(anzahl)])
                ende = self.abwarten(60)  # 13 Wochen sind über 50 Schreibvorgänge: auf einer langsamen Platte mehr als 10 Sekunden
                self.assertEqual(ende["zustand"], "fertig", ende)
                self.assertEqual(self.lesen.aufrufe[-1], [ERSTE_WOCHE + timedelta(weeks=i) for i in range(anzahl)])
        self.assertIn("13 Wochen ab 30.11.2026", ende["text"])
        self.assertEqual(self.essen("anna", "2027-02-23", "2027-02-22")["status"], "nicht_bestellt")  # letzte Woche gespeichert

    def test_ohne_anzahl_wird_eine_woche_gelesen(self):
        self.assertEqual(self.starten("2026-12-04")[0], 202)
        self.abwarten()
        self.assertEqual(self.lesen.aufrufe, [[ERSTE_WOCHE]])

    def test_ungueltige_anzahl_und_zu_weit_liest_nichts(self):
        faelle = [(0, "Wochen wählen"), (14, "Wochen wählen"), (-1, "Wochen wählen"), (True, "Wochen wählen"),
                  ("2", "Wochen wählen"), (1.5, "Wochen wählen"), (None, "Wochen wählen"), ([2], "Wochen wählen")]
        for anzahl, text in faelle:
            with self.subTest(anzahl=anzahl):
                status, antwort = self.starten(None, koerper={"woche": "2026-12-04", "anzahl": anzahl})
                self.assertEqual(status, 400, antwort)
                self.assertIn(text, antwort["fehler"])
        # Auch die letzte gelesene Woche muss im erlaubten Bereich liegen: nie stillschweigend kürzen.
        for datum, anzahl in (("2026-12-04", 14), ("2026-12-07", 13), (str(ERSTE_WOCHE + timedelta(weeks=12)), 2)):
            with self.subTest(datum=datum, anzahl=anzahl):
                status, antwort = self.starten(None, koerper={"woche": datum, "anzahl": anzahl})
                self.assertEqual(status, 400, antwort)
        self.assertEqual(self.lesen.aufrufe, [])
        self.assertEqual(self.zustand._mensamax_abruf, {"zustand": "leer"})
        self.assertEqual(self.starten(None, koerper={"woche": "2026-12-07", "anzahl": 12})[0], 202)  # genau bis zur Grenze
        self.abwarten()

    def test_sehr_weit_entfernte_startwoche_ergibt_400_nicht_500(self):
        for anzahl in (1, 2, 9):
            status, antwort = self.starten(None, koerper={"woche": "9999-12-31", "anzahl": anzahl})
            self.assertEqual(status, 400, antwort)
            self.assertIn("Zu weit", antwort["fehler"])
        self.assertEqual(self.lesen.aufrufe, [])

    def test_explizites_kind_null_wird_abgelehnt(self):
        # Review PR #14 (Codex-Skill, Runde 3): fehlendes Feld ist ein Sammelabruf, ein ausdrückliches null nicht.
        for kind in (None, "", 5):
            with self.subTest(kind=kind):
                status, antwort = self.starten(None, koerper={"woche": "2026-12-04", "kind": kind})
                self.assertEqual(status, 400, antwort)
        self.assertEqual(self.lesen.aufrufe, [])
        self.assertEqual(self.starten(None, koerper={"woche": "2026-12-04"})[0], 202)  # ohne Feld weiter Sammelabruf
        self.abwarten()

    def test_zuordnung_nach_dem_start_entfernt_wird_nie_als_erfolg_gemeldet(self):
        # Review PR #14 (Codex-Skill, Runde 3): Der Lauf findet kein Konto mehr -> Stand unbekannt, kein Erfolg.
        s = self.zustand.speicher
        quellen = konfiguration.lesen(s.familie())
        meldungen = abruf.mensamax_abrufen(s, quellen, None, JETZT, None, [ERSTE_WOCHE], kind="unbekannt")
        self.assertEqual(len(meldungen), 1)
        self.assertIn("Stand unbekannt", meldungen[0])
        self.assertEqual(self.lesen.aufrufe, [])

    def test_vergangene_startwoche_bleibt_abgelehnt_auch_mit_anzahl(self):
        status, antwort = self.starten(None, koerper={"woche": "2026-11-29", "anzahl": 3})
        self.assertEqual(status, 400)
        self.assertIn("Vergangene", antwort["fehler"])

    def test_fehler_einer_woche_im_langen_lauf_macht_nur_diese_unbekannt(self):
        self.lesen.fehler[("ben", NAECHSTE)] = "MensaMax nicht eindeutig erreichbar."
        self.starten(None, koerper={"woche": "2026-12-04", "anzahl": 3})
        ende = self.abwarten()
        self.assertEqual(ende["zustand"], "fehler")
        self.assertIn("1 von 6 Kind-Wochen", ende["text"])
        self.assertEqual(self.essen("ben", "2026-12-08", "2026-12-07")["status"], "unbekannt")
        self.assertEqual(self.essen("anna", "2026-12-08", "2026-12-07")["status"], "nicht_bestellt")
        self.assertEqual(self.essen("ben", "2026-12-15", "2026-12-14")["status"], "nicht_bestellt")


class Einzelabruf(MensaMaxBasis):
    """Ein Kind und eine Woche neu lesen (aus „Mittagessen prüfen“ / „Stand unbekannt“)."""

    def test_nur_dieses_kind_und_diese_woche(self):
        self.starten("2026-12-04")
        self.abwarten()
        vorher_ben = self.essen("ben", "2026-12-01")
        self.zustand.jetzt_fest = JETZT + timedelta(hours=2)
        self.freigeben_mensamax()
        status, antwort = self.starten(None, koerper={"woche": "2026-12-01", "kind": "anna"})
        self.assertEqual((status, antwort["kind"]), (202, "anna"))
        ende = self.abwarten()
        self.assertEqual(ende["zustand"], "fertig", ende)
        self.assertIn("Kinder: 1", ende["text"])
        self.assertEqual(self.lesen.konten[-1], ["anna"])
        self.assertEqual(self.lesen.aufrufe[-1], [ERSTE_WOCHE])
        self.assertEqual(self.essen("ben", "2026-12-01"), vorher_ben)  # Bens Stand und Abrufzeit unverändert
        self.assertNotEqual(self.essen("anna", "2026-12-01")["abgerufen"], vorher_ben["abgerufen"])

    def test_fehler_bei_einem_kind_bleibt_unbekannt_und_trifft_das_andere_nicht(self):
        self.starten("2026-12-04")
        self.abwarten()
        self.lesen.fehler[("anna", ERSTE_WOCHE)] = "MensaMax nicht eindeutig erreichbar."
        self.freigeben_mensamax()
        self.starten(None, koerper={"woche": "2026-12-01", "kind": "anna"})
        ende = self.abwarten()
        self.assertEqual((ende["zustand"], ende["ok"]), ("fehler", False))
        self.assertIn("bei 1 von 1 Kindern", ende["text"])
        self.assertEqual(self.essen("anna", "2026-12-01")["status"], "unbekannt")  # nie "nicht bestellt" aus einem Fehler
        self.assertEqual(self.essen("ben", "2026-12-01")["status"], "nicht_bestellt")

    def test_ungueltiges_kind_liest_nichts(self):
        for kind in ("unbekannt", "", 5, ["anna"], {"id": "anna"}):
            with self.subTest(kind=kind):
                status, antwort = self.starten(None, koerper={"woche": "2026-12-04", "kind": kind})
                self.assertEqual(status, 400, antwort)
        self.assertEqual(self.lesen.aufrufe, [])
        self.assertEqual(self.zustand._mensamax_abruf, {"zustand": "leer"})
        self.assertEqual(self.zustand.abruf_sperre.locked(), False)
        with abruf.allein(self.zustand.datenordner):  # Sperre ist nach der Ablehnung frei
            pass

    def test_kind_ohne_konto_wird_nicht_gelesen(self):
        f = self.zustand.speicher.familie()
        f["kinder"] = [{k: v for k, v in kind.items() if k != "mensamax"} if kind["id"] == "ben" else kind for kind in f["kinder"]]
        self.zustand.speicher.familie_speichern(f, f["stand"])
        status, antwort = self.starten(None, koerper={"woche": "2026-12-04", "kind": "ben"})
        self.assertEqual(status, 400)
        self.assertIn("kein MensaMax-Konto", antwort["fehler"])
        self.assertEqual(self.lesen.aufrufe, [])

    def test_wiederholter_einzelabruf_erzeugt_keine_doppelten_eintraege(self):
        self.starten(None, koerper={"woche": "2026-12-01", "kind": "anna"})
        self.abwarten()
        zeilen = self.zeilen()
        self.assertEqual(zeilen, 7)  # nur Anna, sieben Tage
        for _ in range(2):
            self.freigeben_mensamax()
            self.starten(None, koerper={"woche": "2026-12-01", "kind": "anna"})
            self.abwarten()
        self.assertEqual(self.zeilen(), zeilen)

    def test_laeuft_schon_ein_abruf_gibt_es_sofort_eine_meldung(self):
        laeuft, weiter = self.blockieren()
        self.starten("2026-12-04")
        self.assertTrue(laeuft.wait(10))
        beginn = time.monotonic()
        status, antwort = self.starten(None, koerper={"woche": "2026-12-01", "kind": "anna"})
        self.assertLess(time.monotonic() - beginn, 5)
        self.assertEqual(status, 409)
        self.assertIn("läuft gerade", antwort["fehler"])
        weiter.set()
        self.abwarten()
        self.assertEqual(self.lesen.konten, [["anna", "ben"]])  # der Einzelabruf hat nichts gelesen

    def test_kommandozeilenlauf_sperrt_auch_den_einzelabruf(self):
        with abruf.allein(self.zustand.datenordner):
            status, antwort = self.starten(None, koerper={"woche": "2026-12-01", "kind": "anna"})
        self.assertEqual(status, 409)
        self.assertIn("anderer Abruf", antwort["fehler"])
        self.assertEqual(self.lesen.aufrufe, [])


class FortschrittUndAbbruch(MensaMaxBasis):
    def test_fortschritt_wird_als_zaehler_gemeldet(self):
        gesehen = []
        weiter = threading.Event()
        self.addCleanup(weiter.set)

        def schritt(kind, woche_):
            if (kind, woche_) == ("ben", NAECHSTE):
                gesehen.append(self.status()[1]["fortschritt"])
                weiter.set()

        self.lesen.schritt = schritt
        self.starten(None, koerper={"woche": "2026-12-04", "anzahl": 3})
        ende = self.abwarten()
        self.assertTrue(weiter.wait(10))
        self.assertEqual(gesehen, [{"kind_nr": 2, "kinder": 2, "woche_nr": 2, "wochen": 3}])
        self.assertEqual(ende["zustand"], "fertig")

    def test_abbruch_beendet_nach_dem_aktuellen_schritt_und_laesst_den_rest_unveraendert(self):
        # Erst ein vollständiger Lauf für zwei Wochen, danach ein langer Lauf, der in der zweiten Woche abgebrochen wird.
        self.starten(None, koerper={"woche": "2026-12-04", "anzahl": 2})
        self.abwarten()
        alt = self.essen("anna", "2026-12-08", "2026-12-07")
        self.zustand.jetzt_fest = JETZT + timedelta(hours=3)
        self.freigeben_mensamax()
        erreicht, weiter = threading.Event(), threading.Event()
        self.addCleanup(weiter.set)

        def schritt(kind, woche_):
            if (kind, woche_) == ("anna", NAECHSTE):
                erreicht.set()
                weiter.wait(10)

        self.lesen.schritt = schritt
        self.starten(None, koerper={"woche": "2026-12-04", "anzahl": 2})
        self.assertTrue(erreicht.wait(10))
        status, antwort = self.anfrage_abbrechen()
        self.assertEqual((status, antwort["abbruch"], antwort["zustand"]), (200, True, "laeuft"))
        weiter.set()
        ende = self.abwarten()
        self.assertEqual((ende["zustand"], ende["ok"]), ("abgebrochen", False))
        self.assertIn("2 von 4 Kind-Wochen gelesen", ende["text"])
        self.assertIn("bisherigen Stand", ende["text"])
        # gelesen: Anna Woche 1 und 2 (zweite Woche lief zu Ende), Ben nichts mehr. Bens alter Stand bleibt, nicht "unbekannt".
        self.assertNotEqual(self.essen("anna", "2026-12-01")["abgerufen"], alt["abgerufen"])
        self.assertEqual(self.essen("ben", "2026-12-08", "2026-12-07")["status"], "nicht_bestellt")
        self.assertEqual(self.essen("ben", "2026-12-08", "2026-12-07")["abgerufen"], alt["abgerufen"])
        with abruf.allein(self.zustand.datenordner):  # Sperre ist frei
            pass

    def test_abbrechen_ohne_laufenden_abruf_und_ohne_recht(self):
        status, antwort = self.anfrage_abbrechen(nr=1)
        self.assertEqual(status, 409)
        self.assertIn("kein MensaMax-Abruf", antwort["fehler"])
        for keks, erwartet in ((None, 401), (self.anmelden(test_api.FAMILIE), 409)):
            antwort_, _ = self.anfrage("POST", "/api/quellen/mensamax/abbrechen", {"nr": 1}, keks=keks)
            self.assertEqual(antwort_.status, erwartet)

    def test_abbrechen_im_beispielbetrieb_ist_gesperrt(self):
        self.zustand.echt = False
        status, _ = self.anfrage_abbrechen(nr=1)
        self.assertEqual(status, 409)

    def anfrage_abbrechen(self, nr="aktuell", keks=None):
        if nr == "aktuell":
            nr = self.status()[1].get("nr")
        antwort, inhalt = self.anfrage("POST", "/api/quellen/mensamax/abbrechen", {} if nr is None else {"nr": nr},
                                       keks=keks or self.eltern)
        return antwort.status, json.loads(inhalt)

    def test_abbruch_gilt_nur_fuer_den_angezeigten_lauf(self):
        # Review PR #14 (Codex-Skill): Ein Tab mit veralteter Anzeige darf einen neueren Lauf nicht beenden.
        self.starten("2026-12-04")
        lauf1 = self.abwarten()["nr"]
        self.freigeben_mensamax()
        laeuft, weiter = self.blockieren()
        self.assertEqual(self.starten("2026-12-04")[0], 202)
        self.assertTrue(laeuft.wait(10))
        status, antwort = self.anfrage_abbrechen(nr=lauf1)  # Tab zeigt noch Lauf 1
        self.assertEqual(status, 409)
        self.assertIn("schon beendet", antwort["fehler"])
        self.assertFalse(self.zustand._mensamax_abbruch.is_set())
        self.assertFalse(self.status()[1]["abbruch"])
        weiter.set()
        self.assertEqual(self.abwarten()["zustand"], "fertig")  # Lauf 2 wurde nicht abgebrochen

    def test_abbruch_braucht_eine_gueltige_laufnummer(self):
        laeuft, weiter = self.blockieren()
        self.starten("2026-12-04")
        self.assertTrue(laeuft.wait(10))
        for nr in (None, "1", 1.5, True, -1, [1]):
            with self.subTest(nr=nr):
                antwort, _ = self.anfrage("POST", "/api/quellen/mensamax/abbrechen", {} if nr is None else {"nr": nr}, keks=self.eltern)
                self.assertEqual(antwort.status, 400)
        self.assertFalse(self.zustand._mensamax_abbruch.is_set())
        weiter.set()
        self.abwarten()

    def test_abbruch_vor_dem_ersten_schritt_speichert_nichts(self):
        laeuft, weiter = self.blockieren()
        self.starten(None, koerper={"woche": "2026-12-04", "anzahl": 2})
        self.assertTrue(laeuft.wait(10))
        self.anfrage_abbrechen()
        weiter.set()
        ende = self.abwarten()
        self.assertEqual(ende["zustand"], "abgebrochen")
        self.assertEqual(self.zeilen(), 0)
        self.assertEqual(self.essen("anna", "2026-11-30")["status"], "unbekannt")


class LesedienstMitFortschritt(unittest.TestCase):
    """mensamax.lesen selbst: Fortschritt je Woche, Abbruch lässt nicht gelesene Wochen weg."""

    def lesen(self, abbruch=None, anmeldung=None, ablage_klasse=None):
        from homebase import geheim

        konten = [konfiguration.MensaMaxKonto(k, "P1", "Kita", f"{k}-test") for k in ("anna", "ben")]
        ablage = (ablage_klasse or geheim.Speicherintern)({k.geheimnis: "erfunden" for k in konten})
        gelesen, fortschritt = [], []

        class Portal:
            def __init__(self, seite, konto, kennwort, start_url, menue=None):
                self.kind = konto.kind
                if anmeldung:
                    anmeldung(konto.kind)

            def woche_lesen(self, w):
                gelesen.append((self.kind, w))
                return {"tage": [], "guthaben_cent": None}

        class Kontext:
            def new_page(self):
                return None

            def close(self):
                pass

        class Browser:
            def new_context(self, **_):
                return Kontext()

            def close(self):
                pass

        class Treiber:
            chromium = type("C", (), {"launch": staticmethod(lambda **_: Browser())})()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        fake = type("pw", (), {"sync_playwright": staticmethod(Treiber), "Error": Exception})
        wochen = [ERSTE_WOCHE + timedelta(weeks=i) for i in range(3)]
        with patch.dict("sys.modules", {"playwright": type("p", (), {})(), "playwright.sync_api": fake}):
            ergebnis = mensamax.lesen(konten, ablage, wochen, portal=Portal, abbruch=abbruch,
                                      fortschritt=lambda *a: fortschritt.append(a))
        return ergebnis, gelesen, fortschritt, wochen

    def test_fortschritt_vor_jeder_woche(self):
        ergebnis, gelesen, fortschritt, wochen = self.lesen()
        self.assertEqual(fortschritt, [(1, 2, 1, 3), (1, 2, 2, 3), (1, 2, 3, 3), (2, 2, 1, 3), (2, 2, 2, 3), (2, 2, 3, 3)])
        self.assertEqual(len(gelesen), 6)
        self.assertEqual(set(ergebnis["ben"]["wochen"]), set(wochen))

    def test_abbruch_laesst_nicht_gelesene_wochen_und_kinder_weg(self):
        # Abbruch wird nach der zweiten gelesenen Woche gemeldet.
        zaehler = {"n": 0}

        def abbruch2():
            zaehler["n"] += 1
            return zaehler["n"] > 4  # Abfragen: Kind 1, nach dem Anmeldespeicher, Woche 1, Woche 2 erlaubt; vor Woche 3 abgebrochen

        ergebnis, gelesen, _, wochen = self.lesen(abbruch=abbruch2)
        self.assertEqual([w for _, w in gelesen], wochen[:2])
        self.assertEqual(set(ergebnis["anna"]["wochen"]), set(wochen[:2]))
        self.assertNotIn("ben", ergebnis)

    def test_abbruch_waehrend_der_anmeldung_laesst_auch_bei_fehler_alle_wochen_unveraendert(self):
        # Codex-Review PR #14 (Runde 2): Eine fehlgeschlagene Anmeldung nach dem Abbruch darf keine Woche als Fehler eintragen.
        ist_abbruch = {"an": False}

        def anmeldung(kind):
            if kind == "anna":
                ist_abbruch["an"] = True  # Eltern brechen während der Anmeldung ab
                raise mensamax.MensaMaxFehler("Anmeldung fehlgeschlagen.")

        ergebnis, gelesen, _, wochen = self.lesen(abbruch=lambda: ist_abbruch["an"], anmeldung=anmeldung)
        self.assertEqual(gelesen, [])
        self.assertEqual(ergebnis["anna"]["wochen"], {})  # kein Fehler für die ungelesenen Wochen
        self.assertNotIn("ben", ergebnis)

    def test_anmeldefehler_ohne_abbruch_gilt_weiter_fuer_alle_wochen(self):
        def anmeldung(kind):
            if kind == "anna":
                raise mensamax.MensaMaxFehler("Anmeldung fehlgeschlagen.")

        ergebnis, _, _, wochen = self.lesen(abbruch=lambda: False, anmeldung=anmeldung)
        self.assertEqual(set(ergebnis["anna"]["wochen"]), set(wochen))
        self.assertEqual(set(ergebnis["anna"]["wochen"].values()), {"Anmeldung fehlgeschlagen."})
        self.assertEqual(set(ergebnis["ben"]["wochen"]), set(wochen))  # das andere Kind wird gelesen

    def test_abbruch_waehrend_des_anmeldespeichers_laesst_die_wochen_unveraendert(self):
        # Review PR #14 (Codex-Skill, Runde 2): Auch ein Fehler oder fehlendes Kennwort nach dem Abbruch trägt keine Fehler ein.
        from homebase import geheim

        for modus in ("fehler", "leer"):
            with self.subTest(modus=modus):
                ist_abbruch = {"an": False}

                class Ablage(geheim.Speicherintern):
                    def lesen(self, name):
                        ist_abbruch["an"] = True  # Eltern brechen ab, während der Speicher abgefragt wird
                        if modus == "fehler":
                            raise geheim.GeheimFehler("Anmeldespeicher nicht lesbar.")
                        return None

                ergebnis, gelesen, _, _ = self.lesen(abbruch=lambda: ist_abbruch["an"], ablage_klasse=Ablage)
                self.assertEqual(gelesen, [])
                self.assertEqual(ergebnis["anna"]["wochen"], {})
                self.assertNotIn("ben", ergebnis)

    def test_anmeldespeicherfehler_ohne_abbruch_gilt_weiter_fuer_alle_wochen(self):
        from homebase import geheim

        class Ablage(geheim.Speicherintern):
            def lesen(self, name):
                raise geheim.GeheimFehler("Anmeldespeicher nicht lesbar.")

        ergebnis, _, _, wochen = self.lesen(abbruch=lambda: False, ablage_klasse=Ablage)
        self.assertEqual(set(ergebnis["anna"]["wochen"]), set(wochen))
        self.assertEqual(set(ergebnis["anna"]["wochen"].values()), {"Anmeldespeicher nicht lesbar."})

    def test_zu_weit_entfernte_startwoche_mit_mehreren_wochen_ergibt_eine_meldung_statt_eines_absturzes(self):
        # Review PR #14 (Codex-Skill, Runde 2): date + timedelta darf nicht über das größte Datum hinauslaufen (OverflowError).
        for datum in ("9999-12-31", "9999-12-25", "2027-04-05"):
            for anzahl in (1, 2, 9):
                with self.subTest(datum=datum, anzahl=anzahl), self.assertRaises(ValueError) as fehler:
                    abruf.mensamax_wochen(datum, date(2026, 12, 3), anzahl)
                self.assertIn("Zu weit", str(fehler.exception))
        letzte = date(2026, 11, 30) + timedelta(weeks=abruf.MENSAMAX_MAX_WOCHEN_VORAUS)
        self.assertEqual(abruf.mensamax_wochen(str(letzte), date(2026, 12, 3), 1), [letzte])
        with self.assertRaises(ValueError):
            abruf.mensamax_wochen(str(letzte), date(2026, 12, 3), 2)  # auch die letzte gelesene Woche zählt

    def test_fehler_beim_schliessen_des_browsers_verliert_gelesene_wochen_nicht(self):
        # Review PR #14 (Codex-Skill, Runde 3): Schlägt close() nach dem Lesen fehl, bleibt das Ergebnis erhalten.
        from homebase import geheim

        konten = [konfiguration.MensaMaxKonto("anna", "P1", "Kita", "anna-test")]
        ablage = geheim.Speicherintern({konten[0].geheimnis: "erfunden"})

        class Portal:
            def __init__(self, seite, konto, kennwort, start_url, menue=None):
                pass

            def woche_lesen(self, w):
                return {"tage": [], "guthaben_cent": None}

        class Kontext:
            def new_page(self):
                return None

            def close(self):
                raise RuntimeError("Kontext lässt sich nicht schließen")

        class Browser:
            def new_context(self, **_):
                return Kontext()

            def close(self):
                raise RuntimeError("Browser lässt sich nicht schließen")

        class Treiber:
            chromium = type("C", (), {"launch": staticmethod(lambda **_: Browser())})()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        fake = type("pw", (), {"sync_playwright": staticmethod(Treiber), "Error": Exception})
        wochen = [ERSTE_WOCHE, NAECHSTE]
        with patch.dict("sys.modules", {"playwright": type("p", (), {})(), "playwright.sync_api": fake}):
            ergebnis = mensamax.lesen(konten, ablage, wochen, portal=Portal)
        self.assertEqual(set(ergebnis["anna"]["wochen"]), set(wochen))
        self.assertTrue(all(isinstance(w, dict) for w in ergebnis["anna"]["wochen"].values()))  # gelesen, kein Fehlertext


class StandBleibtBeiAbbruch(MensaMaxBasis):
    def test_speichern_nach_abbruch_ueberschreibt_vorhandene_staende_nicht(self):
        # Ergebnis von mensamax.lesen() nach Abbruch während der Anmeldung: Kind vorhanden, keine Woche gelesen.
        self.starten(None, koerper={"woche": "2026-12-04", "anzahl": 2})
        self.abwarten()
        vorher = self.essen("anna", "2026-12-08", "2026-12-07")
        s = self.zustand.speicher
        konten, kennzeichen = s.mensamax_stand()
        wochen = [ERSTE_WOCHE, NAECHSTE]
        spaeter = JETZT + timedelta(hours=3)
        meldungen = abruf.mensamax_speichern(s, konten, {"anna": {"wochen": {}}, "ben": {"wochen": {}}}, wochen, spaeter,
                                             kennzeichen, abgebrochen=True)
        self.assertEqual(meldungen, [])
        self.assertEqual(self.essen("anna", "2026-12-08", "2026-12-07"), vorher)
        # Gegenprobe ohne Abbruch: dasselbe Ergebnis wäre ein Fehler je Woche (Stand unbekannt).
        abruf.mensamax_speichern(s, konten, {"anna": {"wochen": {}}}, wochen, spaeter, kennzeichen)
        self.assertEqual(self.essen("anna", "2026-12-08", "2026-12-07")["status"], "unbekannt")


class AbbruchBeiStartfehler(MensaMaxBasis):
    def test_abbruch_waehrend_eines_fehlgeschlagenen_browserstarts_erhaelt_die_staende(self):
        # Review PR #14 (Codex-Skill): Der gemeinsame Fehlerpfad in abruf.mensamax_abrufen beachtet den Abbruch.
        self.starten(None, koerper={"woche": "2026-12-04", "anzahl": 2})
        self.abwarten()
        vorher = self.essen("anna", "2026-12-08", "2026-12-07")
        s = self.zustand.speicher
        for fehler in (RuntimeError("Edge startet nicht"), ImportError("playwright")):
            with self.subTest(fehler=type(fehler).__name__), patch.object(mensamax, "lesen", side_effect=fehler):
                quellen = konfiguration.lesen(s.familie())
                meldungen = abruf.mensamax_abrufen(s, quellen, None, JETZT + timedelta(hours=3), "msedge",
                                                   [ERSTE_WOCHE, NAECHSTE], abbruch=lambda: True)
            self.assertEqual(meldungen, [])  # keine Woche gelesen, nichts gemeldet
            self.assertEqual(self.essen("anna", "2026-12-08", "2026-12-07"), vorher)

    def test_ohne_abbruch_bleibt_der_startfehler_stand_unbekannt(self):
        self.starten(None, koerper={"woche": "2026-12-04", "anzahl": 2})
        self.abwarten()
        s = self.zustand.speicher
        with patch.object(mensamax, "lesen", side_effect=RuntimeError("Edge startet nicht")):
            meldungen = abruf.mensamax_abrufen(s, konfiguration.lesen(s.familie()), None, JETZT + timedelta(hours=3), "msedge",
                                               [ERSTE_WOCHE, NAECHSTE], abbruch=lambda: False)
        self.assertEqual(len(meldungen), 4)
        self.assertEqual(self.essen("anna", "2026-12-08", "2026-12-07")["status"], "unbekannt")


class Abhaengigkeiten(MensaMaxBasis):
    PRUEFUNG_ERSETZEN = False

    def test_fehlendes_playwright_wird_sofort_und_mit_befehl_gemeldet(self):
        with patch.object(importlib.util, "find_spec", return_value=None):
            status, antwort = self.starten("2026-12-04")
            self.assertEqual(status, 409)
            self.assertIn("Playwright fehlt", antwort["fehler"])
            self.assertIn("python -m pip install -r requirements.txt", antwort["fehler"])
            self.assertEqual(self.status()[1]["zustand"], "leer")  # kein Abruf gestartet
        self.assertEqual(self.lesen.aufrufe, [])
        with abruf.allein(self.zustand.datenordner):  # Sperre nicht belegt geblieben
            pass
        with patch.object(importlib.util, "find_spec", return_value=object()):
            self.assertEqual(self.starten("2026-12-04")[0], 202)  # keine Pause durch den Fehlstart
        self.abwarten()

    def test_fehlendes_pywin32_wird_sofort_gemeldet(self):
        def ohne_pywin32():
            raise abruf.geheim_modul.GeheimFehler("pywin32 fehlt. Bitte 'python -m pip install -r requirements.txt' ausführen.")
        self.zustand.geheim_fabrik = ohne_pywin32
        with patch.object(importlib.util, "find_spec", return_value=object()):
            status, antwort = self.starten("2026-12-04")
        self.assertEqual(status, 409)
        self.assertIn("pywin32 fehlt", antwort["fehler"])
        self.assertEqual(self.lesen.aufrufe, [])

    def test_kommandozeile_meldet_fehlendes_playwright_vor_dem_lesen(self):
        with patch.object(importlib.util, "find_spec", return_value=None):
            with self.assertRaisesRegex(abruf.AbrufFehler, "python -m pip install -r requirements.txt"):
                abruf.playwright_pruefen()

    def test_importfehler_im_lesedienst_nennt_den_befehl_je_woche(self):
        self.lesen.vorher = lambda: (_ for _ in ()).throw(ImportError("playwright"))
        muster = patch.object(abruf, "playwright_pruefen", lambda: None)
        muster.start()
        self.addCleanup(muster.stop)
        self.starten("2026-12-04")
        ende = self.abwarten()
        self.assertEqual(ende["zustand"], "fehler")
        self.assertTrue(all("pip install -r requirements.txt" in m for m in ende["meldungen"]), ende["meldungen"])


class Hilfsfunktion(unittest.TestCase):
    def test_wochen_aus_eingabe(self):
        heute = date(2026, 12, 3)
        self.assertEqual(abruf.mensamax_wochen("2026-12-13", heute), [date(2026, 12, 7)])
        self.assertEqual(abruf.mensamax_wochen("2026-12-01", heute), [ERSTE_WOCHE])
        with self.assertRaises(ValueError):
            abruf.mensamax_wochen("2026-11-29", heute)

    def test_geplanter_abruf_liest_weiter_zwei_wochen(self):
        self.assertEqual(abruf.MENSAMAX_WOCHEN, 2)


# ---------------------------------------------------------------- Oberfläche (Handybreite und PC)
@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class MensaMaxImBrowser(MensaMaxBasis):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        # Microsoft Edge wie in der CI; lokal ersatzweise der von Playwright installierte oder ein angegebener Chromium.
        eigener = __import__("os").environ.get("HOMEBASE_TEST_BROWSER")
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

    def seite(self, rolle, groesse, adresse="#/woche/2026-11-30"):
        kontext = self.browser.new_context(viewport=dict(zip(("width", "height"), GROESSEN[groesse])), locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        self.fehler = []
        seite.on("pageerror", lambda e: self.fehler.append(str(e)))
        seite.goto(f"http://127.0.0.1:{self.port}/{adresse}")
        seite.get_by_label("Zugangscode").fill(test_api.CODES[rolle])
        seite.get_by_role("button", name="Anmelden").click()
        return seite

    def ohne_seitliches_scrollen(self, seite, breite):
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), breite)
        kasten = seite.locator("#stand-mensa-abrufen").bounding_box()
        self.assertLessEqual(kasten["x"] + kasten["width"], breite)
        self.assertGreaterEqual(kasten["x"], 0)
        self.assertGreaterEqual(beruehrhoehe(seite, seite.locator("#stand-mensa-abrufen")), 44)  # Berührungsfläche

    def test_knopf_ladezustand_ergebnis_und_neue_daten_per_tastatur(self):
        for groesse in ("handy", "pc"):
            with self.subTest(groesse=groesse):
                self.freigeben_nach_start()
                self.lesen.aufrufe.clear()
                seite = self.seite(test_api.ELTERN, groesse)
                self.datenstand_oeffnen(seite)
                knopf = seite.locator("#stand-mensa-abrufen")
                self.assertEqual(knopf.inner_text(), "MensaMax abrufen")
                self.assertEqual(knopf.get_attribute("aria-disabled"), None)
                self.ohne_seitliches_scrollen(seite, GROESSEN[groesse][0])
                laeuft, weiter = self.blockieren()
                knopf.focus()
                seite.keyboard.press("Enter")  # Tastatur, kein Mausklick
                self.assertTrue(laeuft.wait(10))
                seite.locator("#stand-mensa-abruf").get_by_role("button", name="Wird abgerufen …").wait_for()
                self.assertEqual(knopf.get_attribute("aria-busy"), "true")
                self.assertEqual(knopf.get_attribute("aria-disabled"), "true")
                self.assertIn("wird gelesen", seite.locator("#stand-mensa-abruf-status").inner_text())  # Ladezustand als Text
                self.assertEqual(seite.evaluate("document.activeElement.id"), "stand-mensa-abrufen")  # Fokus bleibt
                # Ein zweites Drücken während des Abrufs wirkt nicht. Mit der Tastatur: Ein Mausklick träfe den Inhalt daneben, wenn die Ansicht dabei neu zeichnet.
                seite.keyboard.press("Enter")
                self.ohne_seitliches_scrollen(seite, GROESSEN[groesse][0])
                weiter.set()
                status = seite.locator("#stand-mensa-abruf-status")
                seite.locator("#stand-mensa-abruf-status").get_by_text("abgerufen für die Woche ab 30.11.2026").wait_for()
                self.assertRegex(status.inner_text(), r"^MensaMax um \d\d:\d\d Uhr abgerufen")
                self.assertEqual(knopf.inner_text(), "MensaMax abrufen")
                self.assertEqual(self.lesen.aufrufe, [[ERSTE_WOCHE]])  # genau ein Abruf
                self.assertEqual(seite.evaluate("document.activeElement.id"), "stand-mensa-abrufen")
                # Die Daten sind neu geladen: Montag zeigt jetzt "bestellt" statt "Stand unbekannt".
                seite.get_by_role("button", name=re.compile("^Anna, Montag, 30. November.*estellt")).first.wait_for()
                self.ohne_seitliches_scrollen(seite, GROESSEN[groesse][0])
                self.assertEqual(self.fehler, [])

    def test_fehler_ist_als_text_erkennbar_und_andere_woche_wird_gelesen(self):
        self.lesen.fehler[("anna", NAECHSTE)] = "Keine Menüzellen im Speiseplan gefunden – Seitenaufbau unbekannt."
        seite = self.seite(test_api.ELTERN, "handy", adresse="#/woche/2026-12-09")
        self.datenstand_oeffnen(seite)
        seite.locator("#stand-mensa-abrufen").click()
        seite.locator("#stand-mensa-abruf-status").get_by_text("mit Problemen").wait_for()
        text = seite.locator("#stand-mensa-abruf-status").inner_text()
        self.assertIn("Stand unbekannt", text)  # nicht nur Farbe
        self.assertIn("Seitenaufbau unbekannt", text)
        self.assertEqual(self.lesen.aufrufe, [[NAECHSTE]])  # die angezeigte, nicht die laufende Woche
        self.assertEqual(seite.get_by_role("button", name=re.compile("^Anna, .*: Bestellt")).count(), 0)
        self.ohne_seitliches_scrollen(seite, GROESSEN["handy"][0])

    def test_zu_weit_entfernte_woche_zeigt_die_meldung_des_servers(self):
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/woche/2027-06-02")
        self.datenstand_oeffnen(seite)
        seite.locator("#stand-mensa-abruf").get_by_text("Diese Woche kann nicht abgerufen werden").wait_for()  # als Text, nicht nur ein inaktiver Knopf
        self.assertEqual(seite.locator("#stand-mensa-abrufen").get_attribute("aria-disabled"), "true")
        seite.locator("#stand-mensa-abrufen").click(force=True)
        self.assertEqual(self.lesen.aufrufe, [])  # nichts wird gelesen; der Server lehnt solche Wochen ebenfalls ab

    def test_laufender_abruf_ist_nach_neuem_laden_der_seite_sichtbar(self):
        laeuft, weiter = self.blockieren()
        self.starten("2026-12-04")
        self.assertTrue(laeuft.wait(10))
        seite = self.seite(test_api.ELTERN, "handy")
        self.datenstand_oeffnen(seite)
        seite.locator("#stand-mensa-abruf").get_by_role("button", name="Wird abgerufen …").wait_for()
        weiter.set()
        seite.locator("#stand-mensa-abruf-status").get_by_text("abgerufen für die Woche ab 30.11.2026").wait_for()

    # ---- beide Abrufe beim Datenstand, Zeitraum, Fortschritt, Abbruch
    def datenstand_oeffnen(self, seite):
        seite.locator("#stand-knopf").click()
        seite.locator("#stand-mensa-abrufen").wait_for()

    def test_datenstand_hat_beide_abrufe_und_passt_auf_das_handy(self):
        for groesse in ("handy", "pc"):
            with self.subTest(groesse=groesse):
                seite = self.seite(test_api.ELTERN, groesse, adresse="#/heute")
                self.datenstand_oeffnen(seite)
                kalender, mensa = seite.locator("#stand-abrufen"), seite.locator("#stand-mensa-abrufen")
                self.assertEqual((kalender.inner_text(), mensa.inner_text()), ("Kalender abrufen", "MensaMax abrufen"))
                for knopf in (kalender, mensa, seite.locator("#stand-mensa-zeitraum")):
                    kasten = knopf.bounding_box()
                    self.assertGreaterEqual(kasten["height"], 44)  # Berührungsfläche
                    self.assertGreaterEqual(kasten["x"], 0)
                    self.assertLessEqual(kasten["x"] + kasten["width"], GROESSEN[groesse][0])
                self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN[groesse][0])
                optionen = seite.locator("#stand-mensa-zeitraum option").all_inner_texts()
                self.assertEqual(optionen, ["1 Woche", "2 Wochen", "4 Wochen", "13 Wochen (alles Abrufbare)"])
                self.assertEqual(self.fehler, [])

    def test_datenstand_ruft_ab_der_angezeigten_woche_ab_und_zeigt_kein_null(self):
        # Meldung des Nutzers vom 14.12.2026: Abruf beim Datenstand lief ab der laufenden Woche, angesehen war eine spätere;
        # unter „MensaMax“ stand außerdem „null“.
        seite = self.seite(test_api.ELTERN, "handy", adresse=f"#/woche/{NAECHSTE + timedelta(days=2)}")
        self.datenstand_oeffnen(seite)
        self.assertIn(f"Ab {NAECHSTE:%d.%m.%Y}", seite.locator("#stand-mensa-abruf").inner_text())
        self.assertNotIn("null", seite.locator("#stand-info").inner_text())
        seite.locator("#stand-mensa-abrufen").click()
        seite.locator("#stand-mensa-abruf-status").get_by_text(f"abgerufen für die Woche ab {NAECHSTE:%d.%m.%Y}").wait_for()
        self.assertEqual(self.lesen.aufrufe, [[NAECHSTE]])
        # Eine vergangene Woche ruft ab der laufenden Woche ab (frühere Wochen sind nicht abrufbar).
        ansicht_oeffnen(seite, "#/woche/2026-11-25")
        seite.locator("#stand-knopf").click()
        self.assertIn(f"Ab {ERSTE_WOCHE:%d.%m.%Y}", seite.locator("#stand-mensa-abruf").inner_text())

    def test_kuechentablet_sieht_beim_datenstand_beide_abrufe(self):
        seite = self.seite(test_api.FAMILIE, "pc", adresse="#/heute")
        self.datenstand_oeffnen(seite)
        self.assertTrue(seite.locator("#stand-aktion").is_visible())
        self.assertTrue(seite.locator("#stand-mensa-abrufen").is_visible())

    def test_zeitraum_fortschritt_als_text_und_abbruch(self):
        seite = self.seite(test_api.ELTERN, "handy", adresse="#/heute")
        self.datenstand_oeffnen(seite)
        seite.locator("#stand-mensa-zeitraum").select_option("4")
        erreicht, weiter = threading.Event(), threading.Event()
        self.addCleanup(weiter.set)
        self.lesen.schritt = lambda kind, w: (erreicht.set(), weiter.wait(10)) if (kind, w) == ("anna", ERSTE_WOCHE + timedelta(weeks=1)) else None
        seite.locator("#stand-mensa-abrufen").click()
        self.assertTrue(erreicht.wait(10))
        status = seite.locator("#stand-mensa-abruf-status")
        seite.get_by_text("Kind 1 von 2, Woche 2 von 4").wait_for()  # Fortschritt als Text
        self.assertIn("4 Wochen ab 30.11.2026", status.inner_text())
        self.assertEqual(seite.locator("#stand-mensa-zeitraum").is_disabled(), True)
        seite.locator("#stand-mensa-abbrechen").click()
        seite.get_by_text("Abbruch angefordert").wait_for()  # sofort lokal sichtbar, der Server weiß es noch nicht unbedingt
        self.assertEqual(seite.locator("#stand-mensa-abbrechen").get_attribute("aria-disabled"), "true")
        ende = time.monotonic() + 10
        while not self.zustand._mensamax_abbruch.is_set() and time.monotonic() < ende:
            time.sleep(0.02)
        self.assertTrue(self.zustand._mensamax_abbruch.is_set())  # erst dann den blockierten Schritt freigeben
        weiter.set()
        seite.get_by_text("Nicht gelesene Wochen bleiben auf ihrem bisherigen Stand").wait_for()
        self.assertIn("abgebrochen", status.inner_text())
        self.assertEqual(seite.locator("#stand-mensa-abrufen").inner_text(), "MensaMax abrufen")  # wieder bedienbar
        self.assertTrue(seite.locator("#stand-mensa-abbrechen").is_hidden())
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN["handy"][0])
        self.assertEqual(self.fehler, [])

    def test_zeitraum_nur_im_abrufbaren_bereich(self):
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/woche/2027-02-24")  # Woche "laufende + 12"
        self.datenstand_oeffnen(seite)
        self.assertEqual(seite.locator("#stand-mensa-zeitraum option").all_inner_texts(), ["1 Woche"])
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/woche/2026-12-09")  # eine Woche später
        self.datenstand_oeffnen(seite)
        self.assertEqual(seite.locator("#stand-mensa-zeitraum option").all_inner_texts(), ["1 Woche", "2 Wochen", "4 Wochen"])

    # ---- einzelnen Wert neu abrufen
    def test_mittagessen_pruefen_ruft_diese_woche_neu_ab(self):
        # Wunsch des Nutzers vom 14.12.2026: Ein gemeinsamer Hinweis beider Kinder hat einen Knopf (für beide), nicht zwei.
        # Je Größe eine andere Woche, damit der zweite Durchlauf nicht schon bekannte Werte vorfindet.
        for groesse, woche_ab, tag in (("handy", NAECHSTE, "2026-12-08"), ("pc", NAECHSTE + timedelta(weeks=1), "2026-12-15")):
            with self.subTest(groesse=groesse):
                self.freigeben_nach_start()
                self.lesen.aufrufe.clear()
                self.lesen.konten.clear()
                datum = f"{tag[8:]}.{tag[5:7]}.{tag[:4]}"
                seite = self.seite(test_api.ELTERN, groesse, adresse=f"#/woche/{woche_ab + timedelta(days=2)}")
                knopf = seite.get_by_role("button", name=f"Essen von Anna & Ben am {datum} neu abrufen")
                knopf.wait_for()
                self.assertEqual(seite.get_by_role("button", name=re.compile(f"Essen von (Anna|Ben) am {re.escape(datum)}")).count(), 0)
                self.assertGreaterEqual(knopf.bounding_box()["height"], 40)
                knopf.click()
                # Das Ergebnis steht beim Datenstand (geteilter Zustand); die Hinweise des Kindes verschwinden, weil der Wert
                # nun bekannt ist (die Ansicht zeigt den neuen Stand). Ein Fehler bliebe am Knopf stehen (nächster Test).
                seite.locator("#stand-mensa-abruf-status").get_by_text(
                    f"abgerufen für die Woche ab {woche_ab:%d.%m.%Y} (Kinder: 2)").wait_for(state="attached")
                self.assertEqual((self.lesen.konten, self.lesen.aufrufe), ([["anna", "ben"]], [[woche_ab]]))  # nur diese Woche
                knopf.wait_for(state="detached")
                self.assertEqual(self.essen("ben", tag, tag)["status"], "nicht_bestellt")
                self.assertEqual(self.essen("anna", tag, tag)["status"], "nicht_bestellt")
                self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN[groesse][0])
                self.assertEqual(self.fehler, [])

    def test_fehler_beim_einzelabruf_bleibt_stand_unbekannt_mit_text(self):
        self.lesen.fehler[("anna", NAECHSTE)] = "MensaMax nicht eindeutig erreichbar."
        seite = self.seite(test_api.ELTERN, "handy", adresse="#/woche/2026-12-09")
        seite.get_by_role("button", name="Essen von Anna & Ben am 08.12.2026 neu abrufen").click()
        seite.locator("main").get_by_text("mit Problemen").locator("visible=true").first.wait_for()  # Text am Knopf, nicht nur Farbe
        self.assertIn("Stand unbekannt", seite.locator("main").inner_text())
        self.assertEqual(self.essen("anna", "2026-12-08", "2026-12-07")["status"], "unbekannt")  # nie "nicht bestellt"

    def test_details_und_tag_bearbeiten_bieten_den_einzelabruf(self):
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/tag/2026-12-08")
        seite.get_by_role("button", name=re.compile("Anna, .*Details öffnen")).first.click()
        dialog = seite.locator("#essen-dialog")
        dialog.get_by_role("button", name="Essen von Anna am 08.12.2026 neu abrufen").click()
        dialog.get_by_text("abgerufen für die Woche ab 07.12.2026 (Kinder: 1)").wait_for()  # Ergebnis bleibt im Fenster
        self.assertEqual(self.lesen.konten, [["anna"]])
        dialog.get_by_role("button", name="Schließen").click()
        self.freigeben_mensamax()
        seite.get_by_role("button", name="Tag bearbeiten").click()
        bearbeiten = seite.locator("#tag-dialog")
        bearbeiten.get_by_role("button", name="Essen von Ben am 08.12.2026 neu abrufen").click()
        bearbeiten.get_by_text("abgerufen für die Woche ab 07.12.2026 (Kinder: 1)").wait_for()
        self.assertEqual(self.lesen.konten, [["anna"], ["ben"]])

    def test_abruf_sendet_den_angezeigten_zeitraum_auch_nach_13_wochen_beim_datenstand(self):
        # Codex-Review PR #14 (Runde 1): "13 Wochen" beim Datenstand gewählt, dann die letzte abrufbare Woche öffnen.
        letzte = ERSTE_WOCHE + timedelta(weeks=abruf.MENSAMAX_MAX_WOCHEN_VORAUS)
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/heute")
        self.datenstand_oeffnen(seite)
        seite.locator("#stand-mensa-zeitraum").select_option("13")
        seite.locator("#stand-knopf").click()
        ansicht_oeffnen(seite, f"#/woche/{letzte}")
        self.datenstand_oeffnen(seite)
        self.assertEqual(seite.locator("#stand-mensa-zeitraum option").all_inner_texts(), ["1 Woche"])
        seite.locator("#stand-mensa-abrufen").click()
        seite.locator("#stand-mensa-abruf-status").get_by_text(f"abgerufen für die Woche ab {letzte:%d.%m.%Y}").wait_for()
        self.assertEqual(self.lesen.aufrufe, [[letzte]])  # sichtbar gewählt war 1 Woche, nicht der alte Wert 13

    def test_offenes_detailfenster_zeigt_nach_dem_einzelabruf_den_neuen_stand(self):
        # Codex-Review PR #14 (Runde 1): Status, Gericht und Abrufzeit im offenen Fenster bleiben nicht auf dem alten Stand.
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/tag/2026-12-08")
        seite.get_by_role("button", name=re.compile("Anna, .*Details öffnen")).first.click()
        dialog = seite.locator("#essen-dialog")
        self.assertIn("Stand unbekannt", dialog.inner_text())
        dialog.get_by_role("button", name="Essen von Anna am 08.12.2026 neu abrufen").click()
        dialog.get_by_text("abgerufen für die Woche ab 07.12.2026 (Kinder: 1)").wait_for()
        ende = time.monotonic() + 10
        while "Stand unbekannt" in dialog.inner_text() and time.monotonic() < ende:
            time.sleep(0.1)
        self.assertIn("Nicht bestellt", dialog.inner_text())
        self.assertNotIn("kein Stand", dialog.inner_text())

    def test_kalenderabruf_auch_bei_eintraegen_im_tagesablauf(self):
        # Review PR #14 (Codex-Skill): Der Knopf hängt am unklaren Kalenderstand, nicht am leeren Tagesablauf.
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/tag/2026-12-08")
        seite.locator("#inhalt .zeitachse, #inhalt .kompakt").first.wait_for()
        self.assertGreater(seite.locator("#inhalt .zeitachse li, #inhalt .kompakt li").count(), 0)  # Einträge vorhanden
        self.assertEqual(seite.locator("#inhalt").get_by_role("button", name="Kalender abrufen").count(), 1)

    def test_ergebnis_des_einzelabrufs_bleibt_in_der_uebersicht_beim_kind_sichtbar(self):
        # Review PR #14 (Codex-Skill): Auch wenn der Hinweis verschwindet, steht die Rückmeldung am selben Ort.
        seite = self.seite(test_api.ELTERN, "handy", adresse="#/woche/2026-12-09")
        seite.get_by_role("button", name="Essen von Anna & Ben am 08.12.2026 neu abrufen").click()
        seite.get_by_role("button", name="Essen von Anna & Ben am 08.12.2026 neu abrufen").wait_for(state="detached")
        ergebnis = seite.locator("#inhalt").get_by_text("abgerufen für die Woche ab 07.12.2026 (Kinder: 2)").locator("visible=true")
        ergebnis.first.wait_for()
        self.assertEqual(ergebnis.count(), 1)  # nur am angeklickten Tag, nicht an allen Tagen der Woche
        self.assertIn("Anna & Ben", seite.locator("#inhalt .hinweis", has_text="abgerufen für die Woche").inner_text())
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN["handy"][0])

    def test_ergebnis_des_kalenderabrufs_bleibt_am_ausgangspunkt_sichtbar(self):
        # Review PR #14 (Codex-Skill, Runde 2): Auch wenn der Kalender danach aktuell ist und der Knopf entfällt.
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/tag/2026-12-08")
        knopf = seite.locator("#inhalt").get_by_role("button", name="Kalender abrufen")
        knopf.click()
        seite.locator("#inhalt").get_by_text("Kalender abgerufen um").locator("visible=true").wait_for()
        ende = time.monotonic() + 10
        while "Termine" not in seite.locator("#stand-abrufen-status").inner_text() and "Kalender abgerufen" not in seite.locator("#stand-abrufen-status").inner_text() and time.monotonic() < ende:
            time.sleep(0.1)
        seite.wait_for_timeout(1500)  # Daten sind neu geladen; die Rückmeldung bleibt an ihrem Platz stehen
        self.assertEqual(seite.locator("#inhalt").get_by_text("Kalender abgerufen um").locator("visible=true").count(), 1)
        # Wer die Ansicht wechselt, sieht die Rückmeldung nicht mehr (sie gilt für diesen Abruf an diesem Ort).
        ansicht_oeffnen(seite, "#/tag/2026-12-09")
        self.assertEqual(seite.locator("#inhalt").get_by_text("Kalender abgerufen um").locator("visible=true").count(), 0)

    def test_tastaturfokus_im_essensdialog_bleibt_beim_nachladen_erhalten(self):
        # Review PR #14 (Codex-Skill, Runde 2): essenDetailsInhalt ersetzt den Inhalt, der Fokus geht zum Nachfolger.
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/tag/2026-12-08")
        seite.get_by_role("button", name=re.compile("Anna, .*Details öffnen")).first.click()
        knopf = seite.locator("#essen-dialog").get_by_role("button", name="Essen von Anna am 08.12.2026 neu abrufen")
        knopf.focus()
        self.assertEqual(seite.evaluate("document.activeElement.dataset.fokus"), "mensa-neu-anna-2026-12-08")
        seite.evaluate("route({ hintergrund: true })")  # Nachladen im Hintergrund
        self.assertEqual(seite.evaluate("document.activeElement.dataset.fokus"), "mensa-neu-anna-2026-12-08")
        self.assertTrue(seite.evaluate("document.getElementById('essen-dialog').contains(document.activeElement)"))

    def test_zweiter_tab_uebernimmt_den_laufenden_abruf(self):
        # Review PR #14 (Codex-Skill, Runde 3): 409 mit laufendem Lauf -> Fortschritt, Abbruchknopf und Ergebnis auch hier.
        # Erst wenn der Server diesem Tab „kein Abruf“ gemeldet hat, startet der andere. Sonst kennt dieser den Lauf schon und sperrt den Knopf.
        gefragt, status = threading.Event(), self.zustand.mensamax_abruf_status

        def status_melden():
            try:
                return status()
            finally:
                gefragt.set()
        self.zustand.mensamax_abruf_status = status_melden
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/heute")
        self.datenstand_oeffnen(seite)
        self.assertTrue(gefragt.wait(10))
        laeuft, weiter = self.blockieren()
        self.addCleanup(weiter.set)
        self.assertEqual(self.starten("2026-12-04")[0], 202)  # Start in einem anderen Tab
        self.assertTrue(laeuft.wait(10))
        seite.locator("#stand-mensa-abrufen").click()
        seite.locator("#stand-mensa-abbrechen").wait_for()  # Abbruchknopf und Fortschritt kommen vom laufenden Lauf
        self.assertIn("MensaMax wird gelesen", seite.locator("#stand-mensa-abruf-status").inner_text())
        weiter.set()
        seite.locator("#stand-mensa-abruf-status").get_by_text("abgerufen für die Woche ab 30.11.2026").wait_for()
        self.assertNotIn("Bitte kurz warten", seite.locator("#stand-mensa-abruf-status").inner_text())

    def test_datenstand_ohne_geladenes_datum_zeigt_einen_hinweis_statt_eines_fehlers(self):
        # Review PR #14 (Codex-Skill, Runde 3): Tagesansicht nicht ladbar -> kein JavaScript-Fehler beim Klick.
        kontext = self.browser.new_context(viewport={"width": 1280, "height": 900}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        seite.route("**/api/tag**", lambda r: r.fulfill(status=503, body="{}", content_type="application/json"))
        seite.goto(f"http://127.0.0.1:{self.port}/#/heute")
        seite.get_by_label("Zugangscode").fill(test_api.CODES["eltern"])
        seite.get_by_role("button", name="Anmelden").click()
        self.datenstand_oeffnen(seite)
        seite.locator("#stand-mensa-abrufen").click(force=True)
        seite.locator("#stand-mensa-abruf-status").get_by_text("Datum ist noch nicht geladen").wait_for()
        self.assertEqual(fehler, [])
        self.assertEqual(self.lesen.aufrufe, [])

    def test_fokus_geht_beim_ausblenden_des_abbruchknopfs_an_mensamax_abrufen(self):
        # Review PR #14 (Codex-Skill, Runde 3)
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/heute")
        self.datenstand_oeffnen(seite)
        laeuft, weiter = self.blockieren()
        self.addCleanup(weiter.set)
        seite.locator("#stand-mensa-abrufen").click()
        self.assertTrue(laeuft.wait(10))
        seite.locator("#stand-mensa-abbrechen").wait_for()
        ende = time.monotonic() + 10
        while not seite.evaluate("!!document.getElementById('stand-mensa-abbrechen') && document.getElementById('stand-mensa-abruf-status').innerText.includes('Kind')") and time.monotonic() < ende:
            time.sleep(0.1)
        seite.locator("#stand-mensa-abbrechen").focus()
        weiter.set()
        seite.locator("#stand-mensa-abruf-status").get_by_text("abgerufen für die Woche").wait_for()
        self.assertEqual(seite.evaluate("document.activeElement.id"), "stand-mensa-abrufen")

    def test_fokus_bleibt_in_der_uebersicht_nach_dem_einzelabruf(self):
        # Review PR #14 (Codex-Skill, Runde 3): Der Knopf verschwindet (Wert bekannt); der Fokus fällt nicht auf den Seitenkörper.
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/woche/2026-12-09")
        knopf = seite.get_by_role("button", name="Essen von Anna & Ben am 08.12.2026 neu abrufen")
        knopf.focus()
        seite.keyboard.press("Enter")
        knopf.wait_for(state="detached")
        self.assertNotEqual(seite.evaluate("document.activeElement.tagName"), "BODY")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "inhalt")

    def test_kuechentablet_hat_den_einzelabruf_wie_eltern(self):
        seite = self.seite(test_api.FAMILIE, "pc", adresse="#/woche/2026-12-09")
        seite.locator(".woche").wait_for()
        self.assertGreater(seite.get_by_role("button", name=re.compile("neu abrufen")).count(), 0)

    def test_vergangene_woche_hat_keinen_einzelabruf(self):
        seite = self.seite(test_api.ELTERN, "pc", adresse="#/woche/2026-11-25")
        seite.locator(".woche").wait_for()
        self.assertEqual(seite.get_by_role("button", name=re.compile("neu abrufen")).count(), 0)


if __name__ == "__main__":
    unittest.main()
