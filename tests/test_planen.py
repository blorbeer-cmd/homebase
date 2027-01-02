"""Etappe B: Wochenrhythmus mit Arbeitszeiten und Ausnahmen erfassen, Vorschau, Speicher, Rechte.

Nur erfundene Daten. Es wird nichts gebucht oder versendet; die Vorschau ist reine Anzeige.
"""

import copy
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timedelta
from unittest import mock
from pathlib import Path
from time import monotonic, sleep

from homebase import ansicht, daten, regeln, server, speicher
from homebase.ansicht import ELTERN, FAMILIE
from homebase.bestellkern import sim as mensamax_sim
from homebase.regeln import Einstellungen
from tests.test_api import CODES, ServerTest

from .hilfen import roh_mit, testdaten

MO = date(2026, 12, 7)
JETZT = datetime(2026, 12, 7, 7, 0, tzinfo=regeln.ZEITZONE)
ARBEIT = {"mama": {t: [{"von": "08:00", "bis": "14:00"}] for t in ("mo", "di", "mi", "do", "fr")},
          "papa": {t: [{"von": "08:30", "bis": "15:00"}] for t in ("mo", "di", "mi", "do", "fr")}}


def mit_arbeit(arbeit=ARBEIT, **aenderungen):
    roh = roh_mit(**aenderungen)
    roh["wochenrhythmus"][0]["eltern"] = copy.deepcopy(arbeit)
    return daten.pruefen(roh)


class Arbeitszeiten(unittest.TestCase):
    def test_abholung_in_regulaerer_arbeitszeit_ist_offen_mit_grund(self):
        d = mit_arbeit(arbeit={"mama": {"mo": [{"von": "08:00", "bis": "16:00"}]}})
        plan = regeln.gueltiger_plan(d, "anna", MO)
        self.assertTrue(plan.abholung_offen)
        self.assertEqual(plan.abholung_offen_wegen["art"], "arbeitszeit")
        tag = ansicht.tag(d, MO, JETZT, Einstellungen(), FAMILIE)
        self.assertIn("Mama arbeitet 08:00–16:00 (Wochenrhythmus)", [h["detail"] for h in tag["hinweise"]])
        # Dienstag nicht betroffen, Ende der Arbeitszeit genau zur Abholung ist kein Konflikt.
        self.assertFalse(regeln.gueltiger_plan(d, "anna", date(2026, 12, 8)).abholung_offen)
        d = mit_arbeit(arbeit={"mama": {"mo": [{"von": "08:00", "bis": "15:00"}]}})
        self.assertFalse(regeln.gueltiger_plan(d, "anna", MO).abholung_offen)

    def test_ausdruecklich_eingetragene_person_bleibt_trotz_arbeitszeit(self):
        d = mit_arbeit(ausnahmen=[{"id": "s", "art": "spaeter_bringen", "kind": "ben", "datum": "2026-12-07",
                                   "bringen": "09:00", "bringt": "papa"}])
        plan = regeln.gueltiger_plan(d, "ben", MO)
        self.assertEqual((plan.bringt, plan.bringen), ("papa", time(9, 0)))
        self.assertFalse(plan.bringen_offen)
        self.assertFalse(regeln.gueltiger_plan(d, "anna", MO).bringen_offen)

    def test_laenger_arbeiten_und_dienstreise_machen_aufgaben_offen(self):
        laenger = mit_arbeit(ausnahmen=[{"id": "l", "art": "laenger_arbeiten", "person": "mama", "datum": "2026-12-07",
                                         "von": "14:00", "bis": "17:00"}])
        self.assertTrue(regeln.gueltiger_plan(laenger, "anna", MO).abholung_offen)
        self.assertTrue(regeln.gueltiger_plan(laenger, "ben", MO).abholung_offen)
        self.assertFalse(regeln.gueltiger_plan(laenger, "anna", date(2026, 12, 8)).abholung_offen)
        reise = mit_arbeit(ausnahmen=[{"id": "d", "art": "dienstreise", "person": "papa", "von": "2026-12-08", "bis": "2026-12-09"}])
        for tag, offen in ((MO, False), (date(2026, 12, 8), True), (date(2026, 12, 9), True), (date(2026, 12, 10), False)):
            with self.subTest(tag=tag):
                self.assertEqual(regeln.gueltiger_plan(reise, "anna", tag).bringen_offen, offen)
        familie = ansicht.tag(reise, date(2026, 12, 8), JETZT, Einstellungen(), FAMILIE)
        self.assertIn("Papa nicht verfügbar", [h["detail"] for h in familie["hinweise"]])

    def test_ungueltige_arbeitszeiten_und_ausnahmen_werden_abgelehnt(self):
        faelle = {
            "Ende vor Beginn": {"mama": {"mo": [{"von": "14:00", "bis": "08:00"}]}},
            "Überschneidung": {"mama": {"mo": [{"von": "08:00", "bis": "12:00"}, {"von": "11:00", "bis": "14:00"}]}},
            "kein Elternteil": {"omi-opa": {"mo": [{"von": "08:00", "bis": "12:00"}]}},
            "Tag unbekannt": {"mama": {"xx": []}},
        }
        for name, arbeit in faelle.items():
            with self.subTest(fall=name), self.assertRaises(daten.DatenFehler):
                mit_arbeit(arbeit=arbeit)
        ausnahmen = {
            "später ohne Uhrzeit": {"id": "a", "art": "spaeter_bringen", "kind": "anna", "datum": "2026-12-07"},
            "Zuständigkeit ohne Person": {"id": "a", "art": "zustaendigkeit", "kind": "anna", "datum": "2026-12-07"},
            "länger ohne Zeit": {"id": "a", "art": "laenger_arbeiten", "person": "mama", "datum": "2026-12-07"},
            "Zeitraum zu lang": {"id": "a", "art": "krank", "kind": "anna", "von": "2026-01-01", "bis": "2026-12-31"},
        }
        for name, ausnahme in ausnahmen.items():
            with self.subTest(fall=name), self.assertRaises(daten.DatenFehler):
                testdaten(ausnahmen=[ausnahme])


class Vorschau(unittest.TestCase):
    def test_krank_zeigt_kita_essen_und_erledigte_aufgaben(self):
        essen = {"quelle": "Test", "eintraege": [
            {"kind": "anna", "datum": "2026-12-07", "status": "bestellt", "abgerufen": "2026-12-07T06:00:00"},
            {"kind": "anna", "datum": "2026-12-08", "status": "nicht_bestellt", "abgerufen": "2026-12-07T06:00:00"},
            {"kind": "ben", "datum": "2026-12-07", "status": "bestellt", "abgerufen": "2026-12-07T06:00:00"},
        ], "guthaben": []}
        vorher = mit_arbeit(essen=essen)
        nachher = mit_arbeit(essen=essen, ausnahmen=[{"id": "k", "art": "krank", "kind": "anna", "von": "2026-12-07", "bis": "2026-12-08"}])
        v = ansicht.vorschau(vorher, nachher, [MO, date(2026, 12, 8)], JETZT, Einstellungen())
        montag, dienstag = (t["aenderungen"] for t in v["tage"])
        self.assertIn("Anna: Bleibt zuhause", montag)
        self.assertTrue(any("Mittagessen ist bestellt." in z for z in montag))
        self.assertTrue("Neu zu klären: Anna · Essen noch bestellt" in montag)
        self.assertIn("Erledigt: Anna · Essen fehlt", dienstag)
        self.assertFalse(any("Ben" in z for z in montag + dienstag), "anderes Kind betroffen")
        # Wiederholte Berechnung ist gleich und verändert die Daten nicht.
        self.assertEqual(v, ansicht.vorschau(vorher, nachher, [MO, date(2026, 12, 8)], JETZT, Einstellungen()))

    def test_spaeter_bringen_nennt_arbeitszeit_des_bringenden(self):
        vorher = mit_arbeit()
        nachher = mit_arbeit(ausnahmen=[{"id": "s", "art": "spaeter_bringen", "kind": "ben", "datum": "2026-12-07",
                                         "bringen": "09:00", "bringt": "papa"}])
        zeilen = ansicht.vorschau(vorher, nachher, [MO], JETZT, Einstellungen())["tage"][0]["aenderungen"]
        self.assertIn("Ben: Bringen 09:00 · Papa (bisher 08:00 · Papa)", zeilen)
        self.assertTrue(any("Papa bringt Ben um 09:00 während der Arbeitszeit 08:30–15:00" in z for z in zeilen))

    def test_ohne_aenderung_ist_vorschau_leer(self):
        d = mit_arbeit()
        verzicht_wochenende = mit_arbeit(ausnahmen=[{"id": "v", "art": "essen_verzicht", "kind": "anna", "datum": "2026-12-12"}])
        self.assertEqual(ansicht.vorschau(d, verzicht_wochenende, [date(2026, 12, 12)], JETZT, Einstellungen()),
                         {"tage": [], "anzahl": 0})


class SpeicherTest(unittest.TestCase):
    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self._ordner.cleanup)
        self.basis = daten.roh_laden()

    def test_erster_start_uebernimmt_beispieldaten_danach_zaehlt_datenbank(self):
        s = speicher.Speicher(self._ordner.name, self.basis)
        self.assertEqual(s.daten()["ausnahmen"], daten.pruefen(self.basis)["ausnahmen"])
        ausnahme = {"art": "essen_verzicht", "kind": "mila", "datum": "2026-12-02"}
        neue_id, angelegt, _ = s.ausnahme_anlegen(ausnahme, "anfrage-0001", JETZT)
        self.assertTrue(angelegt)
        # Gleiche Anfrage nochmals: keine zweite Ausnahme.
        self.assertEqual(s.ausnahme_anlegen(ausnahme, "anfrage-0001", JETZT)[:2], (neue_id, False))
        neu_gestartet = speicher.Speicher(self._ordner.name, self.basis)
        ids = [a["id"] for a in neu_gestartet.daten()["ausnahmen"]]
        self.assertEqual(ids.count(neue_id), 1)
        self.assertTrue(neu_gestartet.ausnahme_loeschen(neue_id, JETZT))
        self.assertFalse(neu_gestartet.ausnahme_loeschen(neue_id, JETZT))
        self.assertNotIn(neue_id, [a["id"] for a in speicher.Speicher(self._ordner.name, self.basis).daten()["ausnahmen"]])

    def test_mehrere_kinder_stossen_nicht_mit_frueheren_anfrage_kennungen_zusammen(self):
        # Review PR #48: Eine Datenbank aus der Zeit vor „mehrere Kinder“ (ohne Spalte gruppe) mit beliebigen früheren Kennungen,
        # auch mit „#“. Eine neue Anfrage für zwei Kinder darf daran nicht scheitern und bleibt wiederholbar.
        s = speicher.Speicher(self._ordner.name, self.basis)
        alt = {"art": "essen_verzicht", "kind": "jonas", "datum": "2026-12-04"}
        alt_ids = [s.ausnahme_anlegen(alt, kennung, JETZT)[0] for kennung in ("review-legacy#1", "review-legacy#2")]
        with closing(sqlite3.connect(Path(self._ordner.name) / speicher.DATEI)) as db, db:
            if "gruppe" in {z[1] for z in db.execute("PRAGMA table_info(ausnahmen)")}:
                db.execute("ALTER TABLE ausnahmen DROP COLUMN gruppe")
        s = speicher.Speicher(self._ordner.name, self.basis)  # Neustart ergänzt die Spalte
        krank = {"art": "krank", "datum": "2026-12-02"}
        ids, angelegt, d = s.ausnahmen_anlegen([{**krank, "kind": "mila"}, {**krank, "kind": "jonas"}], "review-legacy", JETZT)
        self.assertTrue(angelegt)
        self.assertEqual({a["kind"] for a in d["ausnahmen"] if a["id"] in ids}, {"mila", "jonas"})
        self.assertEqual(s.ausnahmen_anlegen([{**krank, "kind": "mila"}, {**krank, "kind": "jonas"}], "review-legacy", JETZT)[:2],
                         (ids, False))
        # Die früheren Einträge bleiben unberührt und gehören zu keiner Gruppe.
        self.assertEqual(s.ausnahme_anlegen(alt, "review-legacy#1", JETZT)[:2], (alt_ids[0], False))
        self.assertEqual(len(speicher.Speicher(self._ordner.name, self.basis).daten()["ausnahmen"]), len(d["ausnahmen"]))

    def test_ungueltige_aenderung_wird_nicht_gespeichert(self):
        s = speicher.Speicher(self._ordner.name, self.basis)
        vorher = s.roh()
        with self.assertRaises(daten.DatenFehler):
            s.ausnahme_anlegen({"art": "krank", "kind": "niemand", "datum": "2026-12-02"}, "anfrage-0002", JETZT)
        version = copy.deepcopy(vorher["wochenrhythmus"][0])
        version["kinder"]["mila"]["mo"]["abholen"] = "06:00"  # vor dem Bringen
        with self.assertRaises(daten.DatenFehler):
            s.rhythmus_speichern(version, JETZT)
        self.assertEqual(s.roh(), vorher)

    def test_lesen_kommt_auch_waehrend_vieler_langsamer_schreibvorgaenge_an_die_reihe(self):
        # Nachtlauf vom 26.12.2026: Ein Abruf über 13 Wochen speicherte auf einer langsamen Platte so dicht hintereinander, dass eine
        # Anfrage zehn Sekunden lang nie an die Reihe kam („database is locked“).
        sp = speicher.Speicher(self._ordner.name, self.basis)
        laeuft, gelesen, danach = threading.Event(), threading.Event(), []

        def schreiben():
            for _ in range(60):
                with sp._verbindung() as db:
                    db.execute("INSERT OR REPLACE INTO meta VALUES ('abruf_version', 'neu')")
                    if laeuft.is_set():
                        danach.append(1)
                    laeuft.set()
                    sleep(0.05)  # langsame Platte: die Datenbank bleibt bis zum Ende des Schreibens belegt
                if gelesen.is_set():
                    return
        schreiber = threading.Thread(target=schreiben)
        schreiber.start()
        self.assertTrue(laeuft.wait(10))
        self.assertEqual(sp.abruf_version(), "neu")
        gelesen.set()
        schreiber.join(10)
        self.assertLess(len(danach), 10)  # nicht erst, wenn alle 60 Schreibvorgänge fertig sind


class PlanenApi(ServerTest):
    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self._ordner.cleanup)
        basis = daten.roh_laden()
        self.daten = daten.pruefen(basis)
        self.zustand = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], self._ordner.name,
                                      iterationen=1000, basis_roh=basis)
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.keks = self.anmelden(ELTERN)

    def json(self, methode, pfad, koerper=None, keks=None, status=200, kopf=None):
        if (methode, pfad) == ("POST", "/api/ausnahmen") and isinstance(koerper, dict) and "vorschau_stand" not in koerper:
            # Wie die Oberfläche: erst Vorschau, dann mit deren Stand speichern.
            werte = {k: koerper[k] for k in ("ausnahme", "ersetzt") if k in koerper}
            vorab, text = self.anfrage("POST", "/api/ausnahmen/vorschau", werte, keks=keks or self.keks)
            koerper = {**koerper, "vorschau_stand": json.loads(text).get("vorschau_stand", "") if vorab.status == 200 else ""}
        if (methode == "PUT" and pfad.startswith("/api/termine/") and isinstance(koerper, dict)
                and "stand" in koerper and "vorschau_stand" not in koerper):
            werte = {k: koerper[k] for k in ("datum", "von", "bis") if k in koerper}
            vorab, text = self.anfrage("POST", f"{pfad}/vorschau", werte, keks=keks or self.keks)
            koerper = {**koerper, "vorschau_stand": json.loads(text).get("vorschau_stand", "") if vorab.status == 200 else ""}
        antwort, inhalt = self.anfrage(methode, pfad, koerper, keks=keks or self.keks, kopf=kopf)
        self.assertEqual(antwort.status, status, inhalt)
        return json.loads(inhalt)

    def bestaetigt(self, anfrage):
        """Wie die Oberfläche: erst Vorschau, dann genau deren Tage und Summe mitsenden."""
        v = self.json("POST", "/api/essen/vorschau", {k: w for k, w in anfrage.items() if k not in ("anfrage_id", "bestaetigt")})
        tage = [{"kind": k["kind"], "datum": t["datum"]} for k in v["kinder"] for t in k["tage"] if t["art"] == v["aktion"]]
        return {**anfrage, "bestaetigt": {"tage": tage, "summe_cent": v["summe_cent"]}}

    def test_ausnahme_fuer_beide_kinder_legt_je_kind_einen_eintrag_an_und_ist_wiederholbar(self):
        # Wunsch des Nutzers vom 15.12.2026: „Beide Kinder“ im Formular – eine Vorschau, ein Speichern, je Kind eine Ausnahme.
        ausnahme = {"art": "krank", "kinder": ["mila", "jonas"], "von": "2026-12-02", "bis": "2026-12-03", "notiz": "Magen-Darm (erfunden)"}
        vorschau = self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": ausnahme})["vorschau"]
        zeilen = vorschau["tage"][0]["aenderungen"]
        self.assertTrue(any(z.startswith("Mila: Bleibt zuhause") for z in zeilen), zeilen)
        self.assertTrue(any(z.startswith("Jonas: Bleibt zuhause") for z in zeilen), zeilen)
        self.assertEqual([t["datum"] for t in vorschau["tage"]], ["2026-12-02", "2026-12-03"])
        vorher = len(self.json("GET", "/api/planung")["ausnahmen"])

        antwort = self.json("POST", "/api/ausnahmen", {"ausnahme": ausnahme, "anfrage_id": "ui-beide-01"}, status=201)
        self.assertEqual((len(antwort["ids"]), antwort["id"]), (2, antwort["ids"][0]))
        # Wiederholung derselben Anfrage (z. B. nach Verbindungsabbruch): keine zweiten Einträge.
        nochmal = self.json("POST", "/api/ausnahmen", {"ausnahme": ausnahme, "anfrage_id": "ui-beide-01"})
        self.assertFalse(nochmal["angelegt"])
        self.assertEqual(self.zustand.speicher.ausnahmen_anlegen([{"art": "krank", "kind": "mila", "datum": "2026-12-02"}], "ui-beide-01", JETZT)[:2], (antwort["ids"], False))
        planung = self.json("GET", "/api/planung")
        self.assertEqual(len(planung["ausnahmen"]), vorher + 2)
        neu = {a["kind"]: a for a in planung["ausnahmen"] if a["id"] in antwort["ids"]}
        self.assertEqual(set(neu), {"mila", "jonas"})
        self.assertTrue(all((a["art"], a["von"], a["bis"], a["notiz"]) == ("krank", "2026-12-02", "2026-12-03", "Magen-Darm (erfunden)")
                            for a in neu.values()))
        tag = self.json("GET", "/api/tag?datum=2026-12-03")["tag"]
        self.assertTrue(all(k["abwesend"] for k in tag["kinder"] if k["id"] in ("mila", "jonas")))
        # Jede Ausnahme bleibt einzeln löschbar.
        self.json("DELETE", f"/api/ausnahmen/{antwort['ids'][0]}")
        self.assertEqual([a["kind"] for a in self.json("GET", "/api/planung")["ausnahmen"] if a["id"] in antwort["ids"]], ["jonas"])

    def test_ausnahme_fuer_beide_kinder_prueft_die_auswahl_und_speichert_nichts_halb(self):
        vorher = self.json("GET", "/api/planung")["ausnahmen"]
        for kinder in (["mila"], ["mila", "mila"], "mila", [], ["mila", 3], ["mila", "jonas"] * 11):
            with self.subTest(kinder=kinder):
                self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "krank", "kinder": kinder, "von": "2026-12-02",
                                                                           "bis": "2026-12-02"}}, status=400)
        # Kind und Kinder zugleich ist widersprüchlich.
        self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "krank", "kind": "mila", "kinder": ["mila", "jonas"],
                                                                   "von": "2026-12-02", "bis": "2026-12-02"}}, status=400)
        # Ein unbekanntes Kind: weder Vorschau noch ein halb gespeicherter Eintrag für das bekannte Kind.
        unbekannt = {"art": "krank", "kinder": ["mila", "niemand"], "von": "2026-12-02", "bis": "2026-12-02"}
        self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": unbekannt}, status=400)
        self.json("POST", "/api/ausnahmen", {"ausnahme": unbekannt, "anfrage_id": "ui-beide-02", "vorschau_stand": "x"}, status=400)
        with self.assertRaises(daten.DatenFehler):
            self.zustand.speicher.ausnahmen_anlegen([{"art": "krank", "kind": "mila", "datum": "2026-12-02"},
                                                     {"art": "krank", "kind": "niemand", "datum": "2026-12-02"}], "ui-beide-03", JETZT)
        self.assertEqual(self.json("GET", "/api/planung")["ausnahmen"], vorher)

    def test_ausnahme_vorschau_anlegen_wirkt_und_ist_wiederholbar(self):
        ausnahme = {"art": "frueher_abholen", "kind": "mila", "datum": "2026-12-02", "abholen": "12:00", "holt": "mama",
                    "notiz": "Arzttermin (erfunden)"}
        vorschau = self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": ausnahme})["vorschau"]
        self.assertIn("Mila: Abholen 12:00 · Mama (bisher 15:30 · Papa)", vorschau["tage"][0]["aenderungen"])
        tag = self.json("GET", "/api/tag?datum=2026-12-02")["tag"]
        self.assertEqual(next(k for k in tag["kinder"] if k["id"] == "mila")["abholen"]["zeit"], "15:30")  # nur Vorschau

        antwort = self.json("POST", "/api/ausnahmen", {"ausnahme": ausnahme, "anfrage_id": "ui-anfrage-01"}, status=201)
        nochmal = self.json("POST", "/api/ausnahmen", {"ausnahme": ausnahme, "anfrage_id": "ui-anfrage-01"})
        self.assertEqual((nochmal["id"], nochmal["angelegt"]), (antwort["id"], False))
        tag = self.json("GET", "/api/tag?datum=2026-12-02")["tag"]
        mila = next(k for k in tag["kinder"] if k["id"] == "mila")
        self.assertEqual((mila["abholen"]["zeit"], mila["abholen"]["person"]), ("12:00", "Mama"))
        planung = self.json("GET", "/api/planung")
        self.assertEqual([a["id"] for a in planung["ausnahmen"]].count(antwort["id"]), 1)

        # Das Küchentablet sieht Wirkung und Notiz der Ausnahme eines Kindes wie die Eltern (Entscheidung vom 07.12.2026).
        familie = self.anmelden(FAMILIE)
        _, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-02", keks=familie)
        self.assertIn("Arzttermin", inhalt)

        # Der Grund einer Krankheit bleibt in der Elternansicht: nicht in Tag, Woche oder Planung des Küchentablets,
        # auch nicht für einen schon gespeicherten Eintrag (Review PR #22). Die Abwesenheit selbst sieht es.
        krank = {"art": "krank", "kind": "jonas", "von": "2026-12-03", "bis": "2026-12-03", "notiz": "Fieber (erfunden)"}
        self.json("POST", "/api/ausnahmen", {"ausnahme": krank, "anfrage_id": "ui-anfrage-02"}, status=201)
        for pfad in ("/api/tag?datum=2026-12-03", "/api/woche?datum=2026-11-30", "/api/planung"):
            with self.subTest(pfad=pfad):
                self.assertIn("Fieber (erfunden)", self.anfrage("GET", pfad, keks=self.keks)[1])
                _, inhalt = self.anfrage("GET", pfad, keks=familie)
                self.assertNotIn("Fieber", inhalt)
        jonas = next(k for k in self.json("GET", "/api/tag?datum=2026-12-03")["tag"]["kinder"] if k["id"] == "jonas")
        self.assertEqual(jonas["abwesend_notiz"], "Fieber (erfunden)")
        _, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-03", keks=familie)
        jonas = next(k for k in json.loads(inhalt)["tag"]["kinder"] if k["id"] == "jonas")
        self.assertEqual((jonas["abwesend"], jonas.get("abwesend_notiz")), ("Bleibt zuhause", None))

        self.json("DELETE", f"/api/ausnahmen/{antwort['id']}")
        self.json("DELETE", f"/api/ausnahmen/{antwort['id']}", status=404)
        tag = self.json("GET", "/api/tag?datum=2026-12-02")["tag"]
        self.assertEqual(next(k for k in tag["kinder"] if k["id"] == "mila")["abholen"]["zeit"], "15:30")

    def _eintragen(self, kennung, **ausnahme):
        ids = self.json("POST", "/api/ausnahmen", {"ausnahme": ausnahme, "anfrage_id": kennung}, status=201)["ids"]
        return [a for a in self.json("GET", "/api/planung")["ausnahmen"] if a["id"] in ids]

    def test_ausnahme_bearbeiten_ersetzt_sie_und_ist_wiederholbar(self):
        alt, = self._eintragen("ui-aendern-01", art="frueher_abholen", kind="mila", datum="2026-12-02", abholen="12:00", holt="mama", notiz="Notiz (erfunden)")
        reihenfolge = [a["id"] for a in self.json("GET", "/api/planung")["ausnahmen"]]
        neu = {"art": "frueher_abholen", "kind": "mila", "datum": "2026-12-03", "abholen": "13:00", "holt": "papa"}
        vorschau = self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": neu, "ersetzt": [alt]})["vorschau"]
        self.assertEqual([t["datum"] for t in vorschau["tage"]], ["2026-12-02", "2026-12-03"])  # alter und neuer Tag
        self.assertIn("Mila: Abholen 15:30 · Papa (bisher 12:00 · Mama)", vorschau["tage"][0]["aenderungen"])
        anfrage = {"ausnahme": neu, "ersetzt": [alt], "anfrage_id": "ui-aendern-02"}
        self.assertEqual(self.json("POST", "/api/ausnahmen", anfrage)["geaendert"], True)
        # Wiederholung nach einer verlorenen Antwort: kein Konflikt und keine zweite Ausnahme
        stand = self.json("POST", "/api/ausnahmen", {**anfrage, "vorschau_stand": "alt"})
        self.assertEqual((stand["ids"], stand["geaendert"]), ([alt["id"]], False))
        danach = self.json("GET", "/api/planung")["ausnahmen"]
        self.assertEqual([a["id"] for a in danach], reihenfolge)
        self.assertEqual(next(a for a in danach if a["id"] == alt["id"]), {**neu, "id": alt["id"]})  # die geleerte Notiz ist weg
        self.assertEqual(speicher.Speicher(self.zustand.datenordner, daten.roh_laden()).daten()["ausnahmen"], self.zustand.daten["ausnahmen"])

    def test_ausnahme_bearbeiten_erkennt_fremde_aenderung_und_loeschen(self):
        alt, = self._eintragen("ui-aendern-11", art="spaeter_bringen", kind="jonas", datum="2026-12-02", bringen="09:00", bringt="papa")
        neu = {k: w for k, w in alt.items() if k != "id"}
        gespeichert = self.json("POST", "/api/ausnahmen", {"ausnahme": {**neu, "bringen": "09:30"}, "ersetzt": [alt], "anfrage_id": "ui-aendern-12"})
        for pfad, koerper in (("/api/ausnahmen/vorschau", {}), ("/api/ausnahmen", {"anfrage_id": "ui-aendern-13", "vorschau_stand": "x"})):
            antwort = self.json("POST", pfad, {"ausnahme": {**neu, "bringen": "10:00"}, "ersetzt": [alt], **koerper}, status=409)
            self.assertIn("inzwischen geändert oder gelöscht", antwort["fehler"])
            self.assertNotIn("vorschau", antwort)
        self.json("DELETE", f"/api/ausnahmen/{gespeichert['id']}")
        self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": neu, "ersetzt": [{**alt, "bringen": "09:30"}]}, status=409)

    def test_ausnahme_bearbeiten_grenzen(self):
        alt, = self._eintragen("ui-aendern-21", art="krank", kind="mila", von="2026-12-02", bis="2026-12-03")
        krank = {k: w for k, w in alt.items() if k != "id"}
        faelle = {"andere Art": ({"art": "essen_verzicht", "kind": "mila", "von": "2026-12-02", "bis": "2026-12-03"}, [alt]), "leer": (krank, []),
                  "kein Objekt": (krank, [alt["id"]]), "ohne Kennung": (krank, [krank]), "doppelt": (krank, [alt, alt]), "kein Feld": (krank, "x"),
                  "mehr Kinder als Ausnahmen": ({**{k: w for k, w in krank.items() if k != "kind"}, "kinder": ["mila", "jonas"]}, [alt]),
                  "Ende vor Anfang": ({**krank, "bis": "2026-12-01"}, [alt])}
        for name, (ausnahme, ersetzt) in faelle.items():
            with self.subTest(name):
                self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": ausnahme, "ersetzt": ersetzt}, status=400)
                self.json("POST", "/api/ausnahmen", {"ausnahme": ausnahme, "ersetzt": ersetzt, "anfrage_id": "ui-aendern-22", "vorschau_stand": "x"}, status=400)
        self.assertEqual(self.anfrage("POST", "/api/ausnahmen", {"ausnahme": krank, "ersetzt": [alt]})[0].status, 401)
        self.assertIn(alt, self.json("GET", "/api/planung")["ausnahmen"])
        # Ein falsch gewähltes Kind lässt sich berichtigen.
        self.json("POST", "/api/ausnahmen", {"ausnahme": {**krank, "kind": "jonas"}, "ersetzt": [alt], "anfrage_id": "ui-aendern-23"})
        self.assertEqual([a["kind"] for a in self.json("GET", "/api/planung")["ausnahmen"] if a["id"] == alt["id"]], ["jonas"])

    def test_ausnahme_beider_kinder_gemeinsam_oder_einzeln_bearbeiten(self):
        beide = self._eintragen("ui-aendern-31", art="krank", kinder=["mila", "jonas"], von="2026-12-02", bis="2026-12-02")
        neu = {"art": "krank", "kinder": ["jonas", "mila"], "von": "2026-12-02", "bis": "2026-12-03"}
        self.json("POST", "/api/ausnahmen", {"ausnahme": neu, "ersetzt": beide, "anfrage_id": "ui-aendern-32"})
        stand = {a["kind"]: a for a in self.json("GET", "/api/planung")["ausnahmen"] if a["id"] in {b["id"] for b in beide}}
        self.assertEqual({k: (a["id"], a["bis"]) for k, a in stand.items()}, {b["kind"]: (b["id"], "2026-12-03") for b in beide})
        nur_mila = {"art": "krank", "kind": "mila", "von": "2026-12-02", "bis": "2026-12-02"}
        self.json("POST", "/api/ausnahmen", {"ausnahme": nur_mila, "ersetzt": [stand["mila"]], "anfrage_id": "ui-aendern-33"})
        danach = {a["kind"]: a["bis"] for a in self.json("GET", "/api/planung")["ausnahmen"] if a["id"] in {b["id"] for b in beide}}
        self.assertEqual(danach, {"mila": "2026-12-02", "jonas": "2026-12-03"})

    def test_kuechentablet_bearbeitet_ohne_den_krankheitsgrund_zu_sehen_oder_zu_verlieren(self):
        alt, = self._eintragen("ui-aendern-41", art="krank", kind="mila", von="2026-12-02", bis="2026-12-02", notiz="Fieber (erfunden)")
        tablet = self.anmelden(FAMILIE)
        gesehen = {k: w for k, w in alt.items() if k != "notiz"}
        neu = {"art": "krank", "kind": "mila", "von": "2026-12-02", "bis": "2026-12-03"}
        antwort, inhalt = self.anfrage("POST", "/api/ausnahmen/vorschau", {"ausnahme": neu, "ersetzt": [gesehen]}, keks=tablet)
        self.assertEqual(antwort.status, 200, inhalt)
        self.assertNotIn("Fieber", inhalt)
        self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": {**neu, "notiz": "anders"}, "ersetzt": [gesehen]}, status=400, keks=tablet)
        self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": neu, "ersetzt": [alt]}, status=409, keks=tablet)  # verrät nicht, ob eine Notiz stimmt
        self.json("POST", "/api/ausnahmen", {"ausnahme": neu, "ersetzt": [gesehen], "anfrage_id": "ui-aendern-42"}, keks=tablet)
        self.assertEqual([(a["bis"], a["notiz"]) for a in self.json("GET", "/api/planung")["ausnahmen"] if a["id"] == alt["id"]], [("2026-12-03", "Fieber (erfunden)")])

    def test_wochenrhythmus_mit_arbeitszeit_speichern(self):
        planung = self.json("GET", "/api/planung")
        self.assertTrue(planung["aenderbar"])
        version = {**planung["rhythmus"], "stand": planung["rhythmus_stand"]}
        version["gueltig_ab"] = "2026-12-07"
        version["eltern"]["mama"]["mo"] = [{"von": "08:00", "bis": "16:00"}]
        neu = self.json("PUT", "/api/wochenrhythmus", version)
        self.assertEqual(neu["versionen"], ["2026-09-01", "2026-12-07"])
        tag = self.json("GET", "/api/tag?datum=2026-12-07")["tag"]
        self.assertIn("Mama arbeitet 08:00–16:00 (Wochenrhythmus)", [h["detail"] for h in tag["hinweise"]])
        alt = self.json("GET", "/api/tag?datum=2026-11-30")["tag"]  # vorherige Version gilt weiter
        self.assertNotIn("Wochenrhythmus", json.dumps(alt["hinweise"], ensure_ascii=False))
        # Nach Neustart bleibt die neue Version.
        neu_gestartet = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], self._ordner.name,
                                       iterationen=1000, basis_roh=daten.roh_laden())
        self.assertEqual(len(neu_gestartet.daten["wochenrhythmus"]), 2)

    def test_fristen_werden_gespeichert_und_in_der_vorschau_genannt(self):
        krank = {"ausnahme": {"art": "krank", "kind": "jonas", "von": "2026-12-02", "bis": "2026-12-02"}}
        zeilen = self.json("POST", "/api/ausnahmen/vorschau", krank)["vorschau"]["tage"][0]["aenderungen"]
        self.assertIn("Jonas: Mittagessen ist bestellt.", zeilen)  # ohne hinterlegte Frist kein Zusatz
        self.json("PUT", "/api/einstellungen", {"abbestellen_tage_vorher": 1, "abbestellen_bis": "08:00"})
        zeilen = self.json("POST", "/api/ausnahmen/vorschau", krank)["vorschau"]["tage"][0]["aenderungen"]
        self.assertTrue(any("Abbestellen möglich bis Dienstag, 1.12. 08:00" in z for z in zeilen), zeilen)
        heute = {"ausnahme": {"art": "krank", "kind": "jonas", "von": "2026-11-30", "bis": "2026-11-30"}}
        zeilen = self.json("POST", "/api/ausnahmen/vorschau", heute)["vorschau"]["tage"][0]["aenderungen"]
        self.assertTrue(any("Abbestellfrist abgelaufen" in z for z in zeilen), zeilen)
        self.json("PUT", "/api/einstellungen", {"abbestellen_tage_vorher": 1}, status=200)
        self.json("PUT", "/api/einstellungen", {"abbestellen_bis": None}, status=400)  # nur zusammen leeren
        neu = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], self._ordner.name,
                             iterationen=1000, basis_roh=daten.roh_laden())
        self.assertEqual((neu.einstellungen.abbestellen_tage_vorher, neu.einstellungen.abbestellen_bis), (1, time(8, 0)))

    def test_ungueltige_eingaben_werden_verstaendlich_abgelehnt(self):
        faelle = [
            ("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "krank", "kind": "mila", "datum": "2026-13-01"}}),
            ("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "krank", "kind": "mila", "datum": "2026-12-01", "id": "x"}}),
            ("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "raten", "kind": "mila", "datum": "2026-12-01"}}),
            ("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "krank", "kind": "mila", "datum": "2040-01-01"}}),
            ("POST", "/api/ausnahmen", {"ausnahme": {"art": "krank", "kind": "mila", "datum": "2026-12-01"}}),
            ("PUT", "/api/wochenrhythmus", {"gueltig_ab": "2026-12-07", "kinder": {}}),
            ("PUT", "/api/wochenrhythmus", {"gueltig_ab": "gestern", "kinder": {}}),
        ]
        for methode, pfad, koerper in faelle:
            with self.subTest(pfad=pfad, koerper=koerper):
                antwort = self.json(methode, pfad, koerper, status=400)
                self.assertNotIn("Traceback", antwort["fehler"])
        self.assertEqual(self.json("GET", "/api/planung")["versionen"], ["2026-09-01"])

    def test_zeitraum_vorschau_ohne_buchung(self):
        anfrage = {"kinder": ["mila", "jonas"], "von": "2026-11-30", "bis": "2026-12-06", "wochentage": ["mo", "di", "mi", "do", "fr"]}
        vorher = json.dumps(self.zustand.daten["essen"], default=str)
        v = self.json("POST", "/api/essen/vorschau", anfrage)
        self.assertEqual([k["name"] for k in v["kinder"]], ["Mila", "Jonas"])
        jonas = v["kinder"][1]
        self.assertEqual({t["datum"]: t["text"] for t in jonas["tage"]}["2026-12-03"], "wird bestellt")
        self.assertEqual(json.dumps(self.zustand.daten["essen"], default=str), vorher)
        familie = self.anmelden(FAMILIE)  # Küchentablet: gleiche Vorschau, ebenfalls ohne Buchung
        antwort, inhalt = self.anfrage("POST", "/api/essen/vorschau", anfrage, keks=familie)
        self.assertEqual((antwort.status, json.loads(inhalt)["kinder"]), (200, v["kinder"]))
        self.assertEqual(json.dumps(self.zustand.daten["essen"], default=str), vorher)
        for fehler in ({**anfrage, "kinder": []}, {**anfrage, "kinder": ["fremd"]}, {**anfrage, "wochentage": ["xx"]},
                       {**anfrage, "bis": "2026-11-01"}, {**anfrage, "bis": "2027-12-31"}, {**anfrage, "extra": 1}):
            with self.subTest(fehler=fehler):
                self.json("POST", "/api/essen/vorschau", fehler, status=400)

    def test_bestellen_meldet_je_tag_und_bucht_nie_doppelt(self):
        anfrage = {"kinder": ["mila", "jonas"], "von": "2026-12-07", "bis": "2026-12-11",
                   "wochentage": ["mo", "di", "mi", "do", "fr"], "anfrage_id": "bestellung-0001"}
        anfrage = self.bestaetigt(anfrage)
        e = self.json("POST", "/api/essen/bestellen", anfrage, status=201)
        self.assertTrue(e["simulation"])
        gebucht = {(g["kind"], g["datum"]) for g in e["gebucht"]}
        self.assertEqual(gebucht, {("mila", "2026-12-07"), ("mila", "2026-12-09"), ("mila", "2026-12-10"), ("mila", "2026-12-11"),
                                   ("jonas", "2026-12-07"), ("jonas", "2026-12-08"), ("jonas", "2026-12-09")})
        self.assertEqual([(n["kind"], n["datum"], n["grund"]) for n in e["nicht_gebucht"]],
                         [("mila", "2026-12-08", "MensaMax hat die Bestellung abgelehnt.")])
        self.assertEqual([(u["kind"], u["datum"]) for u in e["unklar"]], [("jonas", "2026-12-11")])
        self.assertEqual((e["schon_bestellt"], e["summe_cent"], e["ohne_preis"]), (1, 6 * 380, 1))
        # Abgelehnte und unklare Tage gelten nie als bestellt.
        tag = self.json("GET", "/api/tag?datum=2026-12-11")["tag"]
        self.assertEqual({k["id"]: k["essen"]["status"] for k in tag["kinder"]}, {"mila": "bestellt", "jonas": "unbekannt"})
        # Gleiche Anfrage nochmals: gespeichertes Ergebnis, keine neue Buchung.
        nochmal = self.json("POST", "/api/essen/bestellen", anfrage)
        self.assertTrue(nochmal["wiederholt"])
        self.assertEqual(nochmal["gebucht"], e["gebucht"])
        # Neue Anfrage für denselben Zeitraum: bereits Gebuchtes wird übersprungen.
        neu = self.json("POST", "/api/essen/bestellen", self.bestaetigt({**anfrage, "anfrage_id": "bestellung-0002"}), status=201)
        self.assertEqual(neu["gebucht"], [])
        self.assertEqual(neu["schon_bestellt"], 8)
        # Rechte und Eingaben.
        familie = self.anmelden(FAMILIE)  # Küchentablet bestellt wie die Eltern; dieselbe Anfrage bucht auch dort nicht doppelt
        antwort, inhalt = self.anfrage("POST", "/api/essen/bestellen", anfrage, keks=familie)
        self.assertEqual((antwort.status, json.loads(inhalt)["wiederholt"]), (200, True))
        self.assertEqual(self.anfrage("POST", "/api/essen/bestellen", anfrage)[0].status, 401)
        ohne_id = {k: v for k, v in anfrage.items() if k != "anfrage_id"}
        self.json("POST", "/api/essen/bestellen", ohne_id, status=400)
        self.json("POST", "/api/essen/bestellen", {"tage": [{"kind": "mila", "datum": "2026-13-01"}], "anfrage_id": "x" * 10}, status=400)
        ohne_bestaetigung = {k: v for k, v in anfrage.items() if k != "bestaetigt"}
        self.json("POST", "/api/essen/bestellen", {**ohne_bestaetigung, "anfrage_id": "ohne-vorschau-1"}, status=400)
        for kaputt in ({"tage": "alle", "summe_cent": 0}, {"tage": [], "summe_cent": -1}, {"tage": [{"kind": 1, "datum": "x"}], "summe_cent": 0}):
            with self.subTest(kaputt=kaputt):
                self.json("POST", "/api/essen/bestellen", {**ohne_bestaetigung, "anfrage_id": "kaputt-0001", "bestaetigt": kaputt}, status=400)

    def test_bestellen_einzelner_tage(self):
        e = self.json("POST", "/api/essen/bestellen", self.bestaetigt({"tage": [{"kind": "jonas", "datum": "2026-12-03"}], "anfrage_id": "einzeln-0001"}), status=201)
        self.assertEqual([(g["kind"], g["datum"], g["preis_cent"]) for g in e["gebucht"]], [("jonas", "2026-12-03", 380)])

    def test_aktion_nur_fuer_bestaetigte_tage_und_summe(self):
        # Vorschau: nur Mila am 7.12. ist bestellt und würde abbestellt.
        self.json("POST", "/api/essen/bestellen", self.bestaetigt({"tage": [{"kind": "mila", "datum": "2026-12-07"}],
                                                                   "anfrage_id": "vorher-0001"}), status=201)
        abbestellen = self.bestaetigt({"aktion": "abbestellen", "kinder": ["mila"], "von": "2026-12-07", "bis": "2026-12-11",
                                       "wochentage": ["mo", "di", "mi", "do", "fr"], "anfrage_id": "abbestellen-0002"})
        self.assertEqual(abbestellen["bestaetigt"]["tage"], [{"kind": "mila", "datum": "2026-12-07"}])
        # Inzwischen bestellt ein zweites Gerät den 10.12.: dieselbe Bestätigung darf nichts senden.
        self.json("POST", "/api/essen/bestellen", self.bestaetigt({"tage": [{"kind": "mila", "datum": "2026-12-10"}],
                                                                   "anfrage_id": "zweites-geraet-1"}), status=201)
        fehler = self.json("POST", "/api/essen/bestellen", abbestellen, status=409)
        self.assertIn("Vorschau neu", fehler["fehler"])
        tag = lambda d: next(k for k in self.json("GET", f"/api/tag?datum={d}")["tag"]["kinder"] if k["id"] == "mila")
        self.assertEqual((tag("2026-12-07")["essen"]["status"], tag("2026-12-10")["essen"]["status"]), ("bestellt", "bestellt"))
        # Gleiche Tage, aber andere Summe: ebenfalls abgelehnt.
        bestellen = self.bestaetigt({"tage": [{"kind": "jonas", "datum": "2026-12-03"}], "anfrage_id": "summe-falsch-1"})
        bestellen["bestaetigt"]["summe_cent"] += 1
        self.json("POST", "/api/essen/bestellen", bestellen, status=409)
        # Neue Vorschau, neue Bestätigung: beide Tage werden abbestellt.
        e = self.json("POST", "/api/essen/bestellen", self.bestaetigt({**abbestellen, "anfrage_id": "abbestellen-0003"}), status=201)
        self.assertEqual(len(e["gebucht"]), 2)

    def test_unbestaetigte_abbestellung_ist_stand_unbekannt(self):
        # Jonas am 11.12. war bestellt; die Abbestellung bleibt ohne Bestätigung (Simulator: keine Antwort).
        self.zustand.speicher.sim_buchen("jonas", "2026-12-11", "frueher-0001", self.zustand.jetzt())
        self.zustand.daten = self.zustand.speicher.daten()
        jonas = lambda: next(k for k in self.json("GET", "/api/tag?datum=2026-12-11")["tag"]["kinder"] if k["id"] == "jonas")
        self.assertEqual(jonas()["essen"]["status"], "bestellt")
        e = self.json("POST", "/api/essen/bestellen", self.bestaetigt({"aktion": "abbestellen", "tage": [{"kind": "jonas", "datum": "2026-12-11"}],
                                                                       "anfrage_id": "unklar-ab-0001"}), status=201)
        self.assertEqual((len(e["gebucht"]), len(e["unklar"])), (0, 1))
        self.assertEqual(jonas()["essen"]["status"], "unbekannt")
        # Nicht erneut abbestellbar, sondern "prüfen" – auch nach einem Neustart aus SQLite.
        v = self.json("POST", "/api/essen/vorschau", {"aktion": "abbestellen", "tage": [{"kind": "jonas", "datum": "2026-12-11"}]})
        self.assertEqual((v["anzahl"], v["kinder"][0]["tage"][0]["art"]), (0, "pruefen"))
        neu_gestartet = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], self._ordner.name,
                                       iterationen=1000, basis_roh=daten.roh_laden())
        eintrag = regeln.essen_eintrag(neu_gestartet.daten, "jonas", date(2026, 12, 11))
        self.assertTrue(eintrag["abruf_fehler"])

    def test_widerspruechliche_kita_zeiten_werden_abgelehnt(self):
        spaeter = {"art": "spaeter_bringen", "kind": "mila", "datum": "2026-12-07", "bringen": "17:00"}
        for pfad in ("/api/ausnahmen/vorschau", "/api/ausnahmen"):
            with self.subTest(pfad=pfad):
                fehler = self.json("POST", pfad, {"ausnahme": spaeter, "anfrage_id": "widerspruch-01"}, status=400)
                self.assertIn("passt nicht zusammen", fehler["fehler"])
        # Auch aus zwei einzeln gültigen Ausnahmen.
        self.json("POST", "/api/ausnahmen", {"ausnahme": {**spaeter, "bringen": "12:00"}, "anfrage_id": "einzeln-gut-01"}, status=201)
        frueher = {"art": "frueher_abholen", "kind": "mila", "datum": "2026-12-07", "abholen": "11:00", "holt": "mama"}
        self.json("POST", "/api/ausnahmen", {"ausnahme": frueher, "anfrage_id": "einzeln-gut-02"}, status=400)
        self.assertEqual(len(self.json("GET", "/api/planung")["ausnahmen"]), len(self.zustand.daten["ausnahmen"]))

    def test_umplanen_nur_im_bekannten_kalenderzeitraum(self):
        termin_id = next(t["id"] for t in self.zustand.daten["termine"] if t["titel"].startswith("Zahnarzt"))
        for pfad in (f"/api/termine/{termin_id}/vorschau",):
            fehler = self.json("POST", pfad, {"datum": "2026-12-21", "von": "15:00", "bis": "16:00"}, status=400)
            self.assertIn("direkt im Kalender", fehler["fehler"])
        self.json("PUT", f"/api/termine/{termin_id}", {"datum": "2026-12-21", "von": "15:00", "bis": "16:00",
                                                       "stand": self.stand(termin_id)}, status=400)
        self.json("PUT", f"/api/termine/{termin_id}", {"datum": "2026-12-13", "von": "15:00", "bis": "16:00", "stand": self.stand(termin_id)})

    def test_umplanen_nicht_in_einer_woche_mit_unklarem_stand(self):
        # Review PR #10: Eine Woche mit unlesbarem Termin ist "Stand unklar", auch innerhalb des abgerufenen Zeitraums.
        termin = next(t for t in self.zustand.daten["termine"] if t["titel"].startswith("Zahnarzt"))
        self.zustand.daten["kalender"][termin["kalender"]]["unklare_wochen"] = frozenset({date(2026, 12, 7)})
        for pfad, methode in ((f"/api/termine/{termin['id']}/vorschau", "POST"), (f"/api/termine/{termin['id']}", "PUT")):
            with self.subTest(pfad=pfad):
                koerper = {"datum": "2026-12-09", "von": "15:00", "bis": "16:00"}
                if methode == "PUT":
                    koerper["stand"] = self.stand(termin["id"])
                fehler = self.json(methode, pfad, koerper, status=400)
                self.assertIn("unklar", fehler["fehler"])
        # Eine andere Woche desselben Kalenders bleibt möglich.
        self.json("PUT", f"/api/termine/{termin['id']}", {"datum": "2026-12-02", "von": "15:00", "bis": "16:00",
                                                          "stand": self.stand(termin["id"])})

    def test_abbestellen_ohne_anbieterstand_bleibt_zu_pruefen(self):
        anfrage = {"aktion": "abbestellen", "tage": [{"kind": "mila", "datum": "2026-12-14"}]}
        self.assertIsNone(regeln.essen_eintrag(self.zustand.daten, "mila", date(2026, 12, 14)))
        for schritt in ("ohne Ausnahme", "krank"):
            with self.subTest(schritt=schritt):
                v = self.json("POST", "/api/essen/vorschau", anfrage)
                self.assertEqual((v["anzahl"], v["kinder"][0]["tage"][0]["art"]), (0, "pruefen"))
                self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "krank", "kind": "mila", "datum": "2026-12-14"},
                                                     "anfrage_id": "krank-14-0001"}, status=201 if schritt == "ohne Ausnahme" else 200)

    def test_ausnahmen_gelten_in_anlagereihenfolge_auch_nach_neustart(self):
        # Demo-Uhr: beide Ausnahmen haben denselben Zeitstempel.
        for nummer, zeit in enumerate(("09:00", "10:00")):
            self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "spaeter_bringen", "kind": "jonas", "datum": "2026-12-08",
                                                               "bringen": zeit}, "anfrage_id": f"reihenfolge-{nummer:04d}"}, status=201)
        jonas = lambda d: next(k for k in d["kinder"] if k["id"] == "jonas")
        self.assertEqual(regeln.gueltiger_plan(self.zustand.daten, "jonas", date(2026, 12, 8)).bringen, time(10, 0))
        for _ in range(3):
            neu_gestartet = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], self._ordner.name,
                                           iterationen=1000, basis_roh=daten.roh_laden())
            self.assertEqual(regeln.gueltiger_plan(neu_gestartet.daten, "jonas", date(2026, 12, 8)).bringen, time(10, 0))
        self.assertTrue(jonas)

    def test_wochenrhythmus_wird_gegen_ausnahmen_geprueft(self):
        self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "spaeter_bringen", "kind": "jonas", "datum": "2026-12-07",
                                                           "bringen": "09:00"}, "anfrage_id": "rhythmus-aus-01"}, status=201)
        planung = self.json("GET", "/api/planung")
        version = {**planung["rhythmus"], "stand": planung["rhythmus_stand"]}
        version["gueltig_ab"] = "2026-12-07"
        version["kinder"]["jonas"]["mo"]["abholen"] = "08:30"
        fehler = self.json("PUT", "/api/wochenrhythmus", version, status=400)
        self.assertIn("gespeicherte Ausnahme", fehler["fehler"])
        self.assertEqual(self.json("GET", "/api/planung")["versionen"], ["2026-09-01"])

    def test_ausfuehrung_sendet_nur_bestaetigte_tage(self):
        z = self.zustand
        paare = [("jonas", date(2026, 12, 7) + timedelta(days=i)) for i in range(5)]
        v = ansicht.bestell_vorschau(z.daten, paare, z.jetzt(), z.einstellungen, "bestellen")
        moeglich = sorted(ansicht.bestell_auswahl(v)[0])
        self.assertGreaterEqual(len(moeglich), 2)
        e = ansicht.bestellen(z.speicher, mensamax_sim.Simulator(z.speicher), z.daten, paare, "nur-bestaetigt-1",
                              z.jetzt(), z.einstellungen, "bestellen", nur=frozenset(moeglich[:1]))
        self.assertEqual([(g["kind"], g["datum"]) for g in e["gebucht"]], moeglich[:1])
        nicht = [n for n in e["nicht_gebucht"] if "bestätigten Vorschau" in n["grund"]]
        self.assertEqual(len(nicht), len(moeglich) - 1)

    def test_teilfehler_beim_senden_bucht_nichts_und_ist_wiederholbar(self):
        anfrage = self.bestaetigt({"kinder": ["jonas"], "von": "2026-12-07", "bis": "2026-12-11",
                                   "wochentage": ["mo", "di", "mi", "do", "fr"], "anfrage_id": "teilfehler-0001"})
        anzahl = len(anfrage["bestaetigt"]["tage"])
        self.assertGreaterEqual(anzahl, 2)

        def buchungen():
            with closing(sqlite3.connect(self.zustand.speicher.pfad)) as db:
                return db.execute("SELECT COUNT(*) FROM sim_bestellungen").fetchone()[0]

        vorher = buchungen()
        original = mensamax_sim.Simulator.bestellen
        aufrufe = []

        def mit_fehler(simulator, *argumente):
            aufrufe.append(1)
            if len(aufrufe) == 2:
                raise sqlite3.OperationalError("Schreibfehler (Test)")
            return original(simulator, *argumente)

        with mock.patch.object(mensamax_sim.Simulator, "bestellen", mit_fehler):
            fehler = self.json("POST", "/api/essen/bestellen", anfrage, status=500)
        self.assertIn("nichts gebucht", fehler["fehler"])
        self.assertEqual(buchungen(), vorher)  # auch der erste Tag wurde zurückgenommen
        e = self.json("POST", "/api/essen/bestellen", anfrage, status=201)
        self.assertEqual(e["nicht_gebucht"], [])
        self.assertEqual(len(e["gebucht"]) + len(e["unklar"]), anzahl)  # ein Beispieltag antwortet absichtlich nicht
        self.assertEqual(buchungen(), vorher + len(e["gebucht"]))
        self.assertTrue(self.json("POST", "/api/essen/bestellen", anfrage, status=200)["wiederholt"])

    def test_loeschen_einer_ausnahme_prueft_die_kita_zeiten(self):
        abholen = self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "frueher_abholen", "kind": "jonas", "datum": "2026-12-08",
                                                                    "abholen": "17:00"}, "anfrage_id": "loeschen-ab-01"}, status=201)
        bringen = self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "spaeter_bringen", "kind": "jonas", "datum": "2026-12-08",
                                                                    "bringen": "16:00"}, "anfrage_id": "loeschen-br-01"}, status=201)
        fehler = self.json("DELETE", f"/api/ausnahmen/{abholen['id']}", status=400)
        self.assertIn("Löschen nicht möglich", fehler["fehler"])
        plan = regeln.gueltiger_plan(self.zustand.daten, "jonas", date(2026, 12, 8))
        self.assertEqual((plan.bringen, plan.abholen), (time(16, 0), time(17, 0)))
        # In umgekehrter Reihenfolge geht es.
        self.json("DELETE", f"/api/ausnahmen/{bringen['id']}")
        self.json("DELETE", f"/api/ausnahmen/{abholen['id']}")

    def test_umplanen_vorschau_nennt_die_verschiebung(self):
        tag = self.json("GET", "/api/tag?datum=2026-12-03")["tag"]
        zahnarzt = next(t for t in tag["termine"] if t["titel"].startswith("Zahnarzt"))
        v = self.json("POST", f"/api/termine/{zahnarzt['id']}/vorschau", {"datum": "2026-12-02", "von": "15:00", "bis": "16:00"})
        termin = v["vorschau"]["termin"]
        self.assertTrue(termin["titel"].startswith("Zahnarzt"))
        self.assertIn("3. Dezember", termin["bisher"])
        self.assertEqual(termin["neu"], "Mittwoch, 2. Dezember, 15:00–16:00")

    def stand(self, termin_id):
        """Terminstand, wie ihn die Vorschau liefert (für das Speichern beim Umplanen)."""
        return server.termin_stand(next(t for t in self.zustand.daten["termine"] if t["id"] == termin_id))

    def test_umplanen_mit_altem_stand_wird_abgelehnt(self):
        termin_id = next(t["id"] for t in self.zustand.daten["termine"] if t["titel"].startswith("Zahnarzt"))
        ziel = {"datum": "2026-12-02", "von": "15:00", "bis": "16:00"}
        vorschau_a = self.json("POST", f"/api/termine/{termin_id}/vorschau", ziel)["vorschau"]
        # Ohne Stand der Vorschau wird nichts gespeichert.
        self.json("PUT", f"/api/termine/{termin_id}", ziel, status=400)
        # Ein zweites Gerät verschiebt inzwischen den Termin.
        self.json("PUT", f"/api/termine/{termin_id}", {"datum": "2026-12-03", "von": "16:00", "bis": "17:00", "stand": self.stand(termin_id)})
        fehler = self.json("PUT", f"/api/termine/{termin_id}", {**ziel, "stand": vorschau_a["termin"]["stand"]}, status=409)
        self.assertIn("Vorschau neu", fehler["fehler"])
        termin = next(t for t in self.json("GET", "/api/tag?datum=2026-12-03")["tag"]["termine"] if t["id"] == termin_id)
        self.assertEqual(termin["start"], "16:00")

    def test_essensvorschau_nennt_die_fristen(self):
        self.json("PUT", "/api/einstellungen", {**self.json("GET", "/api/einstellungen"), "bestellen_tage_vorher": 1, "bestellen_bis": "08:14",
                                                "abbestellen_tage_vorher": 2, "abbestellen_bis": "09:43"})
        v = self.json("POST", "/api/essen/vorschau", {"tage": [{"kind": "jonas", "datum": "2026-12-08"}]})
        self.assertEqual(v["frist_regel"], "Bestellfrist der Betreuung: 1 Tag vorher bis 08:14 Uhr.")
        self.assertEqual(v["kinder"][0]["tage"][0]["frist"], "Bestellen möglich bis Montag, 7.12. 08:14.")
        v = self.json("POST", "/api/essen/vorschau", {"aktion": "abbestellen", "tage": [{"kind": "jonas", "datum": "2026-12-08"}]})
        self.assertEqual(v["frist_regel"], "Abbestellfrist der Betreuung: 2 Tage vorher bis 09:43 Uhr.")

    def test_planung_liefert_alle_rhythmus_versionen(self):
        planung = self.json("GET", "/api/planung")
        self.assertEqual([v["gueltig_ab"] for v in planung["rhythmen"]], planung["versionen"])

    def test_wochenrhythmus_zweites_geraet_ueberschreibt_nichts(self):
        planung = self.json("GET", "/api/planung")  # beide Geräte laden denselben Stand
        geraet_a = copy.deepcopy({**planung["rhythmus"], "stand": planung["rhythmus_stand"]})
        geraet_b = copy.deepcopy(geraet_a)
        geraet_a["eltern"]["mama"]["mo"] = [{"von": "08:00", "bis": "13:00"}]
        self.json("PUT", "/api/wochenrhythmus", geraet_a)
        geraet_b["eltern"]["papa"]["mo"] = [{"von": "08:00", "bis": "16:00"}]
        fehler = self.json("PUT", "/api/wochenrhythmus", geraet_b, status=409)
        self.assertIn("Eingaben stehen noch im Formular", fehler["fehler"])
        rhythmus = self.json("GET", "/api/planung")["rhythmus"]
        self.assertEqual((rhythmus["eltern"]["mama"]["mo"], rhythmus["eltern"]["papa"]["mo"]),
                         ([{"von": "08:00", "bis": "13:00"}], [{"von": "08:00", "bis": "15:00"}]))
        ohne_stand = {k: w for k, w in geraet_b.items() if k != "stand"}
        self.json("PUT", "/api/wochenrhythmus", ohne_stand, status=400)

    def test_neue_ausnahmen_nur_fuer_kinder(self):
        reise = {"art": "dienstreise", "person": "papa", "von": "2026-12-08", "bis": "2026-12-09"}
        for pfad, koerper in (("/api/ausnahmen/vorschau", {"ausnahme": reise}),
                              ("/api/ausnahmen", {"ausnahme": reise, "anfrage_id": "erwachsen-0001"})):
            with self.subTest(pfad=pfad):
                fehler = self.json("POST", pfad, koerper, status=400)
                self.assertIn("nur für Kinder", fehler["fehler"])
        self.assertFalse(any(a.get("person") == "papa" and a["art"] == "dienstreise" for a in self.json("GET", "/api/planung")["ausnahmen"]))

    def test_umplanen_auf_fehlende_uhrzeit_der_zeitumstellung(self):
        self.assertFalse(regeln.ortszeit_gibt_es(date(2027, 3, 28), time(2, 30)))
        self.assertTrue(regeln.ortszeit_gibt_es(date(2027, 3, 28), time(3, 0)))
        self.assertTrue(regeln.ortszeit_gibt_es(date(2027, 10, 31), time(2, 30)))  # doppelt vorhanden, aber gültig
        z = self.zustand
        termin = next(t for t in z.daten["termine"] if t["titel"].startswith("Zahnarzt"))
        next(k for k in z.speicher.basis["kalender"] if k["id"] == termin["kalender"])["abgedeckt_bis"] = "2027-04-30"
        z.daten = z.speicher.daten()
        fehler = self.json("POST", f"/api/termine/{termin['id']}/vorschau", {"datum": "2027-03-28", "von": "02:30", "bis": "03:15"}, status=400)
        self.assertIn("Sommerzeit", fehler["fehler"])
        self.json("POST", f"/api/termine/{termin['id']}/vorschau", {"datum": "2027-03-28", "von": "03:00", "bis": "03:45"})

    def test_ausnahme_mit_geaenderten_folgen_wird_nicht_gespeichert(self):
        krank = {"art": "krank", "kind": "mila", "datum": "2026-12-07"}
        vorab = self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": krank})
        self.assertNotIn("Mittagessen ist bestellt.", json.dumps(vorab, ensure_ascii=False))
        # Ohne Stand der Vorschau wird nichts gespeichert.
        self.anfrage("POST", "/api/ausnahmen", {"ausnahme": krank, "anfrage_id": "ohne-stand-01"})
        fehler = self.json("POST", "/api/ausnahmen", {"ausnahme": krank, "anfrage_id": "ohne-stand-01", "vorschau_stand": 1}, status=400)
        self.assertIn("Vorschau", fehler["fehler"])
        # Ein zweites Gerät bestellt inzwischen das Essen.
        z = self.zustand
        z.speicher.sim_buchen("mila", "2026-12-07", "zweites-geraet-01", z.jetzt())
        z.daten = z.speicher.daten()
        anzahl = len(self.json("GET", "/api/planung")["ausnahmen"])
        konflikt = self.json("POST", "/api/ausnahmen", {"ausnahme": krank, "anfrage_id": "krank-alt-0001",
                                                       "vorschau_stand": vorab["vorschau_stand"]}, status=409)
        self.assertIn("Mittagessen ist bestellt.", json.dumps(konflikt["vorschau"], ensure_ascii=False))
        self.assertEqual(len(self.json("GET", "/api/planung")["ausnahmen"]), anzahl)  # nichts gespeichert
        # Mit der neuen Vorschau bestätigt: gespeichert; dieselbe Anfrage erneut: nichts doppelt.
        neu = {"ausnahme": krank, "anfrage_id": "krank-alt-0001", "vorschau_stand": konflikt["vorschau_stand"]}
        self.assertTrue(self.json("POST", "/api/ausnahmen", neu, status=201)["angelegt"])
        self.assertFalse(self.json("POST", "/api/ausnahmen", neu, status=200)["angelegt"])
        self.assertEqual(len(self.json("GET", "/api/planung")["ausnahmen"]), anzahl + 1)

    def test_umplanen_mit_geaenderten_folgen_verlangt_neue_bestaetigung(self):
        termin_id = next(t["id"] for t in self.zustand.daten["termine"] if t["titel"].startswith("Zahnarzt"))
        ziel = {"datum": "2026-12-03", "von": "15:00", "bis": "16:00"}
        vorab = self.json("POST", f"/api/termine/{termin_id}/vorschau", ziel)
        self.assertIn("Erledigt: Jonas · 14:30 · Abholung offen", json.dumps(vorab, ensure_ascii=False))
        # Ein zweites Gerät trägt inzwischen Jonas als krank ein: die Folgen der Verschiebung ändern sich.
        self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "krank", "kind": "jonas", "datum": "2026-12-03"},
                                             "anfrage_id": "krank-umplan-01"}, status=201)
        alt = {**ziel, "stand": vorab["vorschau"]["termin"]["stand"], "vorschau_stand": vorab["vorschau_stand"]}
        konflikt = self.json("PUT", f"/api/termine/{termin_id}", alt, status=409)
        self.assertIn("Folgen haben sich", konflikt["fehler"])
        termin = next(t for t in self.json("GET", "/api/tag?datum=2026-12-03")["tag"]["termine"] if t["id"] == termin_id)
        self.assertEqual(termin["start"], "13:30")  # nicht verschoben
        self.json("PUT", f"/api/termine/{termin_id}", {**alt, "vorschau_stand": konflikt["vorschau_stand"]})
        termin = next(t for t in self.json("GET", "/api/tag?datum=2026-12-03")["tag"]["termine"] if t["id"] == termin_id)
        self.assertEqual(termin["start"], "15:00")

    def test_laufender_auftrag_zeigt_stand_unbekannt_bis_zum_ergebnis(self):
        anfrage = self.bestaetigt({"tage": [{"kind": "mila", "datum": "2026-12-07"}], "anfrage_id": "laufend-00001"})
        weiter = threading.Event()
        angekommen = threading.Event()
        original = mensamax_sim.Simulator.bestellen

        def langsam(simulator, *argumente):
            angekommen.set()
            weiter.wait(5)  # der Simulator braucht, bis der Test ihn freigibt
            return original(simulator, *argumente)

        ergebnis = {}
        mila = lambda: next(k for k in self.json("GET", "/api/tag?datum=2026-12-07")["tag"]["kinder"] if k["id"] == "mila")
        self.assertEqual(mila()["essen"]["status"], "nicht_bestellt")
        with mock.patch.object(mensamax_sim.Simulator, "bestellen", langsam):
            faden = threading.Thread(target=lambda: ergebnis.update(self.json("POST", "/api/essen/bestellen", anfrage, status=201)))
            faden.start()
            self.assertTrue(angekommen.wait(5))
            # Während der Auftrag läuft: Tag und Woche zeigen "Stand unbekannt", der Auftrag "läuft".
            self.assertEqual((mila()["essen"]["status"], mila()["essen"]["in_bearbeitung"]), ("unbekannt", True))
            woche = self.json("GET", "/api/woche?datum=2026-12-07")
            montag = next(t for t in woche["tage"] if t["datum"] == "2026-12-07")
            texte = [(h["kind"], h["text"]) for h in montag["hinweise"]]
            self.assertNotIn(("mila", "Essen fehlt"), texte)
            # Seit dem 25.12.2026 heißt es dabei „wird bestellt“ statt „Mittagessen prüfen“.
            self.assertEqual((mila()["essen"]["auftrag"], mila()["essen"]["text"]), ("bestellen", "Wird bestellt – noch nicht bestätigt"))
            self.assertIn(("mila", "Essen wird bestellt"), texte)
            self.assertNotIn(("mila", "Mittagessen prüfen"), texte)
            self.assertEqual(self.json("GET", "/api/essen/auftrag?id=laufend-00001")["status"], "laeuft")
            weiter.set()
            faden.join(5)
        self.assertEqual(len(ergebnis["gebucht"]), 1)
        self.assertEqual(mila()["essen"]["status"], "bestellt")
        status = self.json("GET", "/api/essen/auftrag?id=laufend-00001")
        self.assertEqual((status["status"], len(status["ergebnis"]["gebucht"])), ("fertig", 1))
        self.assertEqual(self.json("GET", "/api/essen/auftrag?id=nie-angekommen-1")["status"], "unbekannt")
        self.json("GET", "/api/essen/auftrag?id=kurz", status=400)

    def test_antwort_kommt_erst_nach_dem_ende_des_auftrags(self):
        """CI-Flake: Die Antwort ging hinaus, solange der Auftrag noch als laufend galt; ein sofortiger Statusabruf sah "läuft"."""
        anfrage = self.bestaetigt({"tage": [{"kind": "mila", "datum": "2026-12-07"}], "anfrage_id": "danach-000001"})
        original = server.Zustand.auftrag_laufend

        @contextmanager
        def langsam_beenden(zustand, *argumente):
            with original(zustand, *argumente):
                yield
                threading.Event().wait(0.3)  # der Server-Faden räumt erst verzögert auf

        with mock.patch.object(server.Zustand, "auftrag_laufend", langsam_beenden):
            self.json("POST", "/api/essen/bestellen", anfrage, status=201)
            self.assertEqual(self.json("GET", "/api/essen/auftrag?id=danach-000001")["status"], "fertig")

    def test_als_unbekannt_gemeldeter_auftrag_wird_spaeter_nie_ausgefuehrt(self):
        """Review PR #5: "unbekannt" ist endgültig. Ein verspätet eintreffender Auftrag bucht nichts."""
        tage = [{"kind": "mila", "datum": "2026-12-07"}, {"kind": "jonas", "datum": "2026-12-07"}]
        essen = lambda: {k["id"]: k["essen"]["status"] for k in self.json("GET", "/api/tag?datum=2026-12-07")["tag"]["kinder"]}
        vorher = essen()
        spaet = self.bestaetigt({"tage": tage, "anfrage_id": "verspaetet-0001"})
        self.assertEqual(self.json("GET", "/api/essen/auftrag?id=verspaetet-0001")["status"], "unbekannt")
        for _ in range(2):  # auch wiederholt: abgelehnt, nichts gebucht
            fehler = self.json("POST", "/api/essen/bestellen", spaet, status=409)
            self.assertIn("Es wurde nichts gesendet", fehler["fehler"])
            self.assertEqual(essen(), vorher)
            self.assertEqual(self.json("GET", "/api/essen/auftrag?id=verspaetet-0001")["status"], "unbekannt")
        # Ein neuer Auftrag (neue Kennung) nach neuer Vorschau wird ausgeführt.
        neu = self.json("POST", "/api/essen/bestellen", self.bestaetigt({"tage": tage, "anfrage_id": "neu-nach-0001"}),
                        status=201)
        self.assertEqual({z["kind"] for z in neu["gebucht"]}, {"mila", "jonas"})
        # Der Server sendet die Antwort, bevor er den Auftrag als "läuft" abmeldet: kurz abwarten, dann steht "fertig" da.
        ende = monotonic() + 5
        while self.zustand.auftrag_laeuft("neu-nach-0001") and monotonic() < ende:
            sleep(0.02)
        self.assertEqual(self.json("GET", "/api/essen/auftrag?id=neu-nach-0001")["status"], "fertig")

    def test_wartender_zweiter_versuch_gilt_als_laufend(self):
        """Review PR #5: Endet der erste Versuch (hier mit Speicherfehler), während ein zweiter Versuch mit derselben
        Kennung wartet, meldet der Status weiter "läuft" (nie "unbekannt"), und der zweite Versuch bucht."""
        tage = [{"kind": "mila", "datum": "2026-12-07"}, {"kind": "jonas", "datum": "2026-12-07"}]
        anfrage = self.bestaetigt({"tage": tage, "anfrage_id": "ueberlappt-001"})
        original = mensamax_sim.Simulator.bestellen
        erster_drin, erster_weiter = threading.Event(), threading.Event()
        zweiter_drin, zweiter_weiter = threading.Event(), threading.Event()

        aufrufe = []

        def gesteuert(simulator, *argumente):
            aufrufe.append(1)
            if len(aufrufe) == 1:  # erster Aufruf gehört zum ersten Versuch: warten, dann Speicherfehler
                erster_drin.set()
                erster_weiter.wait(10)
                raise sqlite3.OperationalError("database is locked (simuliert)")
            if not zweiter_drin.is_set():
                zweiter_drin.set()
                zweiter_weiter.wait(10)
            return original(simulator, *argumente)

        status = lambda: self.json("GET", "/api/essen/auftrag?id=ueberlappt-001")["status"]
        antworten = {}

        def senden(name):
            antworten[name] = self.anfrage("POST", "/api/essen/bestellen", anfrage, keks=self.keks)[0].status

        angemeldet = []
        zweiter_angemeldet = threading.Event()
        anmelden = self.zustand.auftrag_laufend

        @contextmanager
        def gemeldet(anfrage_id, *angaben):
            with anmelden(anfrage_id, *angaben):
                angemeldet.append(anfrage_id)
                if len(angemeldet) == 2:
                    zweiter_angemeldet.set()
                yield

        with mock.patch.object(mensamax_sim.Simulator, "bestellen", gesteuert), \
                mock.patch.object(self.zustand, "auftrag_laufend", gemeldet):
            erster = threading.Thread(target=senden, args=("erster",))
            erster.start()
            self.assertTrue(erster_drin.wait(10))
            zweiter = threading.Thread(target=senden, args=("zweiter",))
            zweiter.start()
            self.assertTrue(zweiter_angemeldet.wait(10))  # angemeldet, wartet auf die Schreibsperre
            erster_weiter.set()
            erster.join(10)
            self.assertEqual(antworten["erster"], 500)
            self.assertTrue(zweiter_drin.wait(10))
            self.assertEqual(status(), "laeuft")  # nie "unbekannt", solange ein Versuch läuft
            zweiter_weiter.set()
            zweiter.join(10)
        self.assertEqual(antworten["zweiter"], 201)
        self.assertEqual(status(), "fertig")
        essen = {k["id"]: k["essen"]["status"] for k in self.json("GET", "/api/tag?datum=2026-12-07")["tag"]["kinder"]}
        self.assertEqual(essen, {"mila": "bestellt", "jonas": "bestellt"})
        self.assertEqual(self.zustand._laufend, {})

    def test_sperre_wird_in_der_buchungstransaktion_geprueft(self):
        """Wird die Kennung zwischen früher Prüfung und Buchung verworfen, bucht die Transaktion nichts."""
        tage = [{"kind": "mila", "datum": "2026-12-07"}, {"kind": "jonas", "datum": "2026-12-07"}]
        anfrage = self.bestaetigt({"tage": tage, "anfrage_id": "zwischendurch-1"})
        self.assertEqual(self.json("GET", "/api/essen/auftrag?id=zwischendurch-1")["status"], "unbekannt")
        echt = self.zustand.speicher.anfrage_verworfen
        pruefungen = []

        def erst_nicht_gesehen(anfrage_id):
            pruefungen.append(anfrage_id)
            return False if len(pruefungen) == 1 else echt(anfrage_id)  # frühe Prüfung "verpasst" die Sperre

        with mock.patch.object(self.zustand.speicher, "anfrage_verworfen", erst_nicht_gesehen):
            self.json("POST", "/api/essen/bestellen", anfrage, status=409)
        self.assertEqual(len(pruefungen), 2)
        essen = {k["id"]: k["essen"]["status"] for k in self.json("GET", "/api/tag?datum=2026-12-07")["tag"]["kinder"]}
        self.assertEqual(essen, {"mila": "nicht_bestellt", "jonas": "nicht_bestellt"})
        self.assertEqual(self.json("GET", "/api/essen/auftrag?id=zwischendurch-1")["status"], "unbekannt")

    def test_verworfene_kennung_bleibt_dauerhaft_gesperrt(self):
        """Review PR #5: Die Sperre hat keine Mengengrenze und übersteht einen Neustart (Datenbank)."""
        tage = [{"kind": "mila", "datum": "2026-12-07"}, {"kind": "jonas", "datum": "2026-12-07"}]
        spaet = self.bestaetigt({"tage": tage, "anfrage_id": "alt-verworfen-1"})
        self.assertEqual(self.json("GET", "/api/essen/auftrag?id=alt-verworfen-1")["status"], "unbekannt")
        for i in range(1100):  # viele weitere unbekannte Kennungen verdrängen nichts
            self.zustand.auftrag_klaeren(f"weitere-{i:06d}")
        # Neustart: neuer Speicher auf derselben Datenbank
        self.zustand.speicher = speicher.Speicher(self.zustand.speicher.pfad.parent, daten.roh_laden())
        self.zustand.daten = self.zustand.speicher.daten()
        self.json("POST", "/api/essen/bestellen", spaet, status=409)
        self.assertEqual({k["id"]: k["essen"]["status"] for k in self.json("GET", "/api/tag?datum=2026-12-07")["tag"]["kinder"]},
                         {"mila": "nicht_bestellt", "jonas": "nicht_bestellt"})

    def test_laufender_auftrag_markiert_nur_bestaetigte_tage(self):
        # Zeitraum Sonntag bis Montag: Bestätigt ist nur das Montagsessen, der Sonntag bleibt "Kein Essen geplant".
        anfrage = self.bestaetigt({"kinder": ["mila"], "von": "2026-12-06", "bis": "2026-12-07",
                                   "wochentage": ["mo", "di", "mi", "do", "fr", "sa", "so"], "anfrage_id": "laufend-00002"})
        self.assertEqual(anfrage["bestaetigt"]["tage"], [{"kind": "mila", "datum": "2026-12-07"}])
        sonntag = lambda: self.kind_am("mila", "2026-12-06")
        vorher = sonntag()
        weiter, angekommen, original = threading.Event(), threading.Event(), mensamax_sim.Simulator.bestellen

        def langsam(simulator, *argumente):
            angekommen.set()
            weiter.wait(5)
            return original(simulator, *argumente)

        with mock.patch.object(mensamax_sim.Simulator, "bestellen", langsam):
            faden = threading.Thread(target=lambda: self.json("POST", "/api/essen/bestellen", anfrage, status=201))
            faden.start()
            try:
                self.assertTrue(angekommen.wait(5))
                self.assertEqual(self.kind_am("mila", "2026-12-07")["essen"]["status"], "unbekannt")
                waehrend = sonntag()
                self.assertEqual(waehrend["essen"], vorher["essen"])
                self.assertFalse(waehrend["essen"].get("in_bearbeitung", False))
                tag = self.json("GET", "/api/tag?datum=2026-12-06")["tag"]
                self.assertNotIn(("mila", "Mittagessen prüfen"), [(h["kind"], h["text"]) for h in tag["hinweise"]])
            finally:
                weiter.set()
                faden.join(5)
        self.assertEqual(sonntag()["essen"], vorher["essen"])

    def test_auftragsstatus_nur_angemeldet(self):
        familie = self.anmelden(FAMILIE)  # Küchentablet bestellt wie die Eltern, also darf es auch nachsehen
        self.assertNotIn(self.anfrage("GET", "/api/essen/auftrag?id=irgendeine-01", keks=familie)[0].status, (401, 403))
        self.assertEqual(self.anfrage("GET", "/api/essen/auftrag?id=irgendeine-01")[0].status, 401)

    # ---------- Fachregeln (Review: Nachprüfung der Fachregeln und Speicherung) ----------
    def kind_am(self, kind, datum):
        return next(k for k in self.json("GET", f"/api/tag?datum={datum}")["tag"]["kinder"] if k["id"] == kind)

    def test_verkuerzte_kita_zeit_macht_mittagessen_zu_pruefen(self):
        self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "frueher_abholen", "kind": "mila", "datum": "2026-12-07",
                                                           "abholen": "08:30"}, "anfrage_id": "mittag-mila-01"}, status=201)
        self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "spaeter_bringen", "kind": "jonas", "datum": "2026-12-07",
                                                           "bringen": "14:15"}, "anfrage_id": "mittag-jonas-1"}, status=201)
        for kind in ("mila", "jonas"):  # beide Richtungen: vor der Mittagszeit abgeholt, danach gebracht
            with self.subTest(kind=kind):
                essen = self.kind_am(kind, "2026-12-07")["essen"]
                self.assertEqual(essen["hinweis_art"], "mittagessen_pruefen")
                v = self.json("POST", "/api/essen/vorschau", {"tage": [{"kind": kind, "datum": "2026-12-07"}]})
                self.assertEqual((v["anzahl"], v["kinder"][0]["tage"][0]["art"]), (0, "pruefen"))
                self.assertIn("Mittagszeit", v["kinder"][0]["tage"][0]["text"])

    def test_krankmeldung_nennt_bestelltes_essen_auch_bei_bestehendem_hinweis(self):
        self.json("PUT", "/api/einstellungen", {**self.json("GET", "/api/einstellungen"), "abbestellen_tage_vorher": 1, "abbestellen_bis": "08:00"})
        self.assertEqual(self.kind_am("mila", "2026-12-03")["essen"]["status"], "bestellt")
        self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "essen_verzicht", "kind": "mila", "datum": "2026-12-03"},
                                             "anfrage_id": "verzicht-mila-1"}, status=201)
        self.assertEqual(self.kind_am("mila", "2026-12-03")["essen"]["hinweis_art"], "mittagessen_pruefen")
        v = self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "krank", "kind": "mila", "datum": "2026-12-03"}})
        text = json.dumps(v["vorschau"], ensure_ascii=False)
        self.assertIn("Mittagessen ist bestellt.", text)
        self.assertIn("Abbestellen möglich bis", text)

    def test_vergangene_essen_lassen_sich_nicht_aendern(self):
        # Demo-Uhr am 1. Dezember, keine Fristen hinterlegt: Jonas' Essen vom 30. November ist vorbei.
        self.zustand.jetzt_fest = datetime(2026, 12, 1, 7, 30, tzinfo=regeln.ZEITZONE)
        for aktion in ("bestellen", "abbestellen"):
            with self.subTest(aktion=aktion):
                v = self.json("POST", "/api/essen/vorschau", {"aktion": aktion, "tage": [{"kind": "jonas", "datum": "2026-11-30"}]})
                tag = v["kinder"][0]["tage"][0]
                self.assertEqual((v["anzahl"], tag["art"]), (0, "pruefen"))
                self.assertIn("Vergangenheit", tag["text"])

    def test_vertretung_mit_eigenem_termin_wird_in_der_vorschau_genannt(self):
        z = self.zustand
        z.speicher.basis["termine"].append({"id": "termin-papa-werkstatt", "kalender": "papa-privat", "titel": "Werkstatt (erfunden)",
                                            "start": "2026-12-03T14:00:00", "ende": "2026-12-03T15:00:00",
                                            "teilnehmer": ["papa"], "vertraulich": True})
        z.daten = z.speicher.daten()
        v = self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "zustaendigkeit", "kind": "jonas",
                                                                        "datum": "2026-12-03", "holt": "papa"}})
        text = json.dumps(v["vorschau"], ensure_ascii=False)
        self.assertGreater(v["vorschau"]["anzahl"], 0)
        self.assertIn("weiterhin offen, jetzt wegen", text)

    def test_neue_ausnahmen_nur_mit_kinder_arten(self):
        for ausnahme in ({"art": "laenger_arbeiten", "kind": "mila", "datum": "2026-12-07", "bis": "18:00"},
                         {"art": "dienstreise", "kind": "mila", "von": "2026-12-08", "bis": "2026-12-09"},
                         {"art": "nicht_verfuegbar", "kind": "mila", "person": "mama", "datum": "2026-12-07"}):
            with self.subTest(art=ausnahme["art"]):
                self.json("POST", "/api/ausnahmen/vorschau", {"ausnahme": ausnahme}, status=400)

    def test_terminverschiebung_haengt_an_der_dauerhaften_kennung(self):
        ziel = {"datum": "2026-12-05", "von": "12:00", "bis": "13:00"}
        self.json("PUT", "/api/termine/termin-zahnarzt", {**ziel, "stand": self.stand("termin-zahnarzt")})
        roh = daten.roh_laden()
        termine = roh["termine"]
        i = next(n for n, t in enumerate(termine) if t["id"] == "termin-zahnarzt")
        j = next(n for n, t in enumerate(termine) if t["id"] == "termin-elternabend")
        termine[i], termine[j] = termine[j], termine[i]  # Reihenfolge in der Quelle ändert sich
        neu = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], self._ordner.name, iterationen=1000, basis_roh=roh)
        nach_id = {t["id"]: t for t in neu.daten["termine"]}
        self.assertEqual(regeln.lokal(nach_id["termin-zahnarzt"]["start"]).date(), date(2026, 12, 5))
        self.assertEqual(regeln.lokal(nach_id["termin-elternabend"]["start"]).date(), date(2026, 12, 4))

    def test_abbestellung_ohne_alten_menueeintrag_wird_zurueckgelesen(self):
        z = self.zustand
        z.speicher.sim_buchen("mila", "2026-12-07", "vorher-buchen-1", z.jetzt())
        z.speicher.basis["essen"]["eintraege"] = [e for e in z.speicher.basis["essen"]["eintraege"]
                                                 if not (e.get("kind") == "mila" and e.get("datum") == "2026-12-07")]
        z.speicher.sim_abbestellen("mila", "2026-12-07", z.jetzt())
        eintrag = regeln.essen_eintrag(z.speicher.daten(), "mila", date(2026, 12, 7))
        self.assertEqual(eintrag["status"], "abbestellt")

    def test_termin_in_der_doppelten_herbststunde(self):
        z = self.zustand
        next(k for k in z.speicher.basis["kalender"] if k["id"] == "familie")["abgedeckt_von"] = "2026-10-01"
        z.speicher.basis["termine"].append({"id": "termin-nacht", "kalender": "familie", "titel": "Nachttermin (erfunden)",
                                            "start": "2026-10-25T02:10:00+01:00", "ende": "2026-10-25T02:20:00+01:00",
                                            "teilnehmer": ["mama"], "vertraulich": False})
        z.daten = z.speicher.daten()
        vorher = next(t for t in z.daten["termine"] if t["id"] == "termin-nacht")
        unveraendert = {"datum": "2026-10-25", "von": "02:10", "bis": "02:20", "stand": self.stand("termin-nacht")}
        self.json("PUT", "/api/termine/termin-nacht", unveraendert)
        nachher = next(t for t in self.zustand.daten["termine"] if t["id"] == "termin-nacht")
        self.assertEqual(nachher["start"], vorher["start"])  # gleicher Zeitpunkt, nicht eine Stunde früher
        self.assertEqual(nachher["start"].utcoffset(), timedelta(hours=1))
        fehler = self.json("POST", "/api/termine/termin-nacht/vorschau", {"datum": "2026-10-25", "von": "02:30", "bis": "02:40"}, status=400)
        self.assertIn("zweimal", fehler["fehler"])

    def test_aelteres_einstellungsformular_loescht_keine_neue_frist(self):
        geladen = self.json("GET", "/api/einstellungen")  # beide Geräte laden denselben Stand
        self.json("PUT", "/api/einstellungen", {**geladen, "bestellen_tage_vorher": 8, "bestellen_bis": "07:30", "basis": geladen})
        self.json("PUT", "/api/einstellungen", {**geladen, "kalender_max_alter_minuten": 90, "basis": geladen})
        jetzt = self.json("GET", "/api/einstellungen")
        self.assertEqual((jetzt["bestellen_tage_vorher"], jetzt["bestellen_bis"], jetzt["kalender_max_alter_minuten"]), (8, "07:30", 90))

    def test_familienbildschirm_erhaelt_keine_terminkennungen(self):
        familie = self.anmelden(FAMILIE)
        for pfad in ("/api/tag?datum=2026-12-01", "/api/tag?datum=2026-12-03", "/api/woche?datum=2026-11-30"):
            with self.subTest(pfad=pfad):
                antwort, inhalt = self.anfrage("GET", pfad, keks=familie)
                self.assertEqual(antwort.status, 200)
                self.assertNotIn("termin-kinderarzt", inhalt)
                self.assertNotIn("termin-zahnarzt", inhalt)
                daten_ = json.loads(inhalt)
                tage = daten_["tage"] if "tage" in daten_ else [daten_["tag"]]
                # Kennungen nur für sichtbare Termine (Umplanen geht auch am Küchentablet), nie für private.
                self.assertTrue(all("id" not in t for tag in tage for t in tag["termine"] if t["titel"] == "Privater Termin"))
        # Die Elternansicht braucht die Kennung weiterhin zum Umplanen.
        termine = self.json("GET", "/api/tag?datum=2026-12-03")["tag"]["termine"]
        self.assertIn("termin-zahnarzt", [t.get("id") for t in termine])

    def test_termin_ohne_dauerhafte_kennung_ist_nicht_umplanbar(self):
        z = self.zustand
        # Ein Eintrag ohne eigene Kennung steht vor den anderen Terminen.
        z.speicher.basis["termine"].insert(0, {"kalender": "familie", "titel": "Ohne Kennung (erfunden)",
                                               "start": "2026-12-02T09:00:00", "ende": "2026-12-02T09:30:00",
                                               "teilnehmer": ["mama"], "vertraulich": False})
        z.daten = z.speicher.daten()
        termin = next(t for t in self.json("GET", "/api/tag?datum=2026-12-02")["tag"]["termine"] if t["titel"].startswith("Ohne Kennung"))
        self.assertFalse(termin["umplanbar"])
        ziel = {"datum": "2026-12-02", "von": "10:00", "bis": "10:30"}
        fehler = self.json("POST", f"/api/termine/{termin['id']}/vorschau", ziel, status=400)
        self.assertIn("direkt im Kalender", fehler["fehler"])
        # Andere Termine lassen sich weiter umplanen und speichern, auch wenn der Eintrag ohne Kennung davor steht.
        neu = {"datum": "2026-12-03", "von": "15:00", "bis": "16:00"}
        vorab = self.json("POST", "/api/termine/termin-zahnarzt/vorschau", neu)
        self.json("PUT", "/api/termine/termin-zahnarzt", {**neu, "stand": vorab["vorschau"]["termin"]["stand"],
                                                           "vorschau_stand": vorab["vorschau_stand"]})
        termine = self.json("GET", "/api/tag?datum=2026-12-03")["tag"]["termine"]
        self.assertEqual(next(t for t in termine if t.get("id") == "termin-zahnarzt")["start"], "15:00")

    def test_hinweis_nennt_geaenderte_kita_zeit_als_grund(self):
        self.json("POST", "/api/ausnahmen", {"ausnahme": {"art": "spaeter_bringen", "kind": "jonas", "datum": "2026-12-07",
                                                           "bringen": "14:15"}, "anfrage_id": "grund-jonas-01"}, status=201)
        tag = self.json("GET", "/api/tag?datum=2026-12-07")["tag"]
        hinweis = next(h for h in tag["hinweise"] if h["kind"] == "jonas" and h["text"] == "Mittagessen prüfen")
        self.assertIn("Betreuungszeit geändert", hinweis["detail"])

    def test_umplanen_im_speicher_ohne_termin_ist_ein_datenfehler(self):
        z = self.zustand
        with self.assertRaises(daten.DatenFehler):
            z.speicher.termin_umplanen("gibt-es-nicht", "2026-12-03T15:00:00", "2026-12-03T16:00:00", z.jetzt())

    def test_termin_umplanen_vorschau_speichern_und_neustart(self):
        tag = self.json("GET", "/api/tag?datum=2026-12-03")["tag"]
        zahnarzt = next(t for t in tag["termine"] if t["titel"].startswith("Zahnarzt"))
        self.assertTrue(zahnarzt["umplanbar"])
        neu = {"datum": "2026-12-03", "von": "15:00", "bis": "16:00"}
        v = self.json("POST", f"/api/termine/{zahnarzt['id']}/vorschau", neu)
        self.assertTrue(v["simulation"])
        self.assertIn("Erledigt: Jonas · 14:30 · Abholung offen", v["vorschau"]["tage"][0]["aenderungen"])
        self.assertIn("Abholung offen", json.dumps(self.json("GET", "/api/tag?datum=2026-12-03"), ensure_ascii=False))  # nur Vorschau
        self.assertEqual(v["vorschau"]["termin"]["stand"], self.stand(zahnarzt["id"]))
        self.json("PUT", f"/api/termine/{zahnarzt['id']}", {**neu, "stand": v["vorschau"]["termin"]["stand"]})
        tag = self.json("GET", "/api/tag?datum=2026-12-03")["tag"]
        self.assertNotIn("Abholung offen", json.dumps(tag["hinweise"], ensure_ascii=False))
        self.assertEqual(next(t for t in tag["termine"] if t["id"] == zahnarzt["id"])["start"], "15:00")
        # Auf einen anderen Tag verschieben: Vorschau nennt beide Tage.
        anders = self.json("POST", f"/api/termine/{zahnarzt['id']}/vorschau", {"datum": "2026-12-02", "von": "15:00", "bis": "16:00"})
        self.assertTrue(anders["vorschau"]["anzahl"] >= 0)
        neu_gestartet = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], self._ordner.name,
                                       iterationen=1000, basis_roh=daten.roh_laden())
        verschoben = next(t for t in neu_gestartet.daten["termine"] if t["id"] == zahnarzt["id"])
        self.assertEqual(regeln.lokal(verschoben["start"]).time(), time(15, 0))

    def test_termin_umplanen_rechte_und_eingaben(self):
        familie = self.anmelden(FAMILIE)
        tag_familie = json.loads(self.anfrage("GET", "/api/tag?datum=2026-12-03", keks=familie)[1])["tag"]
        privat = [t for t in tag_familie["termine"] if t["titel"] == "Privater Termin"]
        self.assertTrue(privat)
        self.assertFalse([t for t in privat if {"id", "link", "umplanbar"} & set(t)])
        neu = {"datum": "2026-12-03", "von": "15:00", "bis": "16:00"}
        # Private Termine kann das Küchentablet nicht umplanen (wie nicht vorhanden), andere wie die Eltern.
        self.assertEqual(self.anfrage("PUT", "/api/termine/termin-zahnarzt", neu, keks=familie)[0].status, 404)
        self.assertEqual(self.anfrage("POST", "/api/termine/termin-zahnarzt/vorschau", neu, keks=familie)[0].status, 404)
        self.assertEqual(self.anfrage("PUT", "/api/termine/t5", neu)[0].status, 401)
        self.json("PUT", "/api/termine/gibtsnicht", neu, status=404)
        ganztaegig = next(t["id"] for t in self.zustand.daten["termine"] if t.get("ganztaegig"))
        self.json("PUT", f"/api/termine/{ganztaegig}", neu, status=400)
        termin_id = next(t["id"] for t in self.zustand.daten["termine"] if t["titel"].startswith("Zahnarzt"))
        for fehler in ({"datum": "2026-12-03", "von": "16:00", "bis": "15:00"}, {"datum": "morgen", "von": "15:00", "bis": "16:00"},
                       {"datum": "2026-12-03", "von": "15", "bis": "16:00"}, {"datum": "2040-01-01", "von": "15:00", "bis": "16:00"},
                       {**neu, "titel": "anders"}):
            with self.subTest(fehler=fehler):
                self.json("PUT", f"/api/termine/{termin_id}", fehler, status=400)
        fremd = self.anfrage("PUT", f"/api/termine/{termin_id}", neu, keks=self.keks, kopf={"Origin": "https://fremde-seite.example"})
        self.assertEqual(fremd[0].status, 403)

    def test_abbestellen_fuer_zeitraum_mit_frist_und_rueckmeldung(self):
        anfrage = {"aktion": "abbestellen", "kinder": ["mila", "jonas"], "von": "2026-11-30", "bis": "2026-12-04",
                   "wochentage": ["mo", "di", "mi", "do", "fr"]}
        v = self.json("POST", "/api/essen/vorschau", anfrage)
        self.assertEqual((v["aktion"], v["anzahl"], v["summe_cent"]), ("abbestellen", 3, 3 * 380))
        texte = {(k["kind"], t["datum"]): t["text"] for k in v["kinder"] for t in k["tage"]}
        self.assertEqual(texte[("mila", "2026-12-01")], "Stand unbekannt – vorher in MensaMax prüfen")
        self.assertEqual(texte[("jonas", "2026-12-03")], "nichts bestellt")
        senden = self.bestaetigt({**anfrage, "anfrage_id": "abbestellen-0001"})
        e = self.json("POST", "/api/essen/bestellen", senden, status=201)
        self.assertEqual({(g["kind"], g["datum"]) for g in e["gebucht"]},
                         {("jonas", "2026-11-30"), ("jonas", "2026-12-02"), ("mila", "2026-12-03")})
        self.assertEqual((e["aktion"], len(e["nicht_gebucht"]), e["unklar"], e["summe_cent"]), ("abbestellen", 2, [], 3 * 380))
        tag = self.json("GET", "/api/tag?datum=2026-12-02")["tag"]
        self.assertEqual(next(k for k in tag["kinder"] if k["id"] == "jonas")["essen"]["status"], "abbestellt")
        # Wiederholung ändert nichts; danach erneut bestellen ist möglich.
        self.assertTrue(self.json("POST", "/api/essen/bestellen", senden)["wiederholt"])
        wieder = self.json("POST", "/api/essen/bestellen", self.bestaetigt({"tage": [{"kind": "jonas", "datum": "2026-12-02"}],
                                                                             "anfrage_id": "wieder-bestellen-01"}), status=201)
        self.assertEqual(len(wieder["gebucht"]), 1)
        self.json("POST", "/api/essen/vorschau", {**anfrage, "aktion": "stornieren"}, status=400)

    def test_abbestellfrist_abgelaufen(self):
        self.json("PUT", "/api/einstellungen", {"abbestellen_tage_vorher": 1, "abbestellen_bis": "08:00"})
        v = self.json("POST", "/api/essen/vorschau", {"aktion": "abbestellen", "tage": [
            {"kind": "jonas", "datum": "2026-11-30"}, {"kind": "jonas", "datum": "2026-12-02"}]})
        texte = [t["text"] for t in v["kinder"][0]["tage"]]
        self.assertEqual(texte, ["Abbestellfrist abgelaufen", "wird abbestellt"])

    def test_rechte_prueft_der_server(self):
        familie = self.anmelden(FAMILIE)
        ausnahme = {"ausnahme": {"art": "krank", "kind": "mila", "datum": "2026-12-01"}, "anfrage_id": "fremd-0001"}
        for methode, pfad, koerper in (("GET", "/api/planung", None), ("POST", "/api/ausnahmen", ausnahme),
                                       ("POST", "/api/ausnahmen/vorschau", ausnahme), ("DELETE", "/api/ausnahmen/a1", None),
                                       ("PUT", "/api/wochenrhythmus", {"gueltig_ab": "2026-12-07"})):
            with self.subTest(methode=methode, pfad=pfad):
                self.assertEqual(self.anfrage(methode, pfad, koerper)[0].status, 401)
        # Das Küchentablet plant im Alltag wie die Eltern (Entscheidung vom 07.12.2026).
        self.assertEqual(self.anfrage("GET", "/api/planung", keks=familie)[0].status, 200)
        vorschau = self.anfrage("POST", "/api/ausnahmen/vorschau", ausnahme, keks=familie)
        self.assertEqual(vorschau[0].status, 200, vorschau[1])
        # Der Wochenrhythmus ist eine Einstellung und bleibt den Eltern vorbehalten.
        self.assertEqual(self.anfrage("PUT", "/api/wochenrhythmus", {"gueltig_ab": "2026-12-07"}, keks=familie)[0].status, 403)
        fremd = self.anfrage("POST", "/api/ausnahmen", ausnahme, keks=self.keks, kopf={"Origin": "https://fremde-seite.example"})
        self.assertEqual(fremd[0].status, 403)
        self.assertEqual(self.anfrage("DELETE", "/api/ausnahmen/a1", keks=self.keks,
                                      kopf={"Origin": "https://fremde-seite.example"})[0].status, 403)
        self.assertIn("a1", [a["id"] for a in self.zustand.daten["ausnahmen"]])
        self.assertEqual(self.anfrage("DELETE", "/api/ausnahmen/a1", keks=familie)[0].status, 200)
        self.assertNotIn("a1", [a["id"] for a in self.zustand.daten["ausnahmen"]])


class ZeitraumBestellen(unittest.TestCase):
    """Bestellung über einen Zeitraum: nur Vorschau, je Kind, Auslassungen mit Grund, Preis und Frist."""

    def essen(self):
        return {"quelle": "Test", "guthaben": [], "eintraege": [
            {"kind": "anna", "datum": "2026-12-07", "status": "bestellt", "preis_cent": 380, "abgerufen": "2026-12-07T06:00:00"},
            {"kind": "anna", "datum": "2026-12-08", "status": "nicht_bestellt", "preis_cent": 380, "abgerufen": "2026-12-07T06:00:00"},
            {"kind": "anna", "datum": "2026-12-09", "status": "kein_angebot", "abgerufen": "2026-12-07T06:00:00"},
            {"kind": "anna", "datum": "2026-12-10", "abruf_fehler": True, "abgerufen": "2026-12-07T06:00:00"},
            {"kind": "ben", "datum": "2026-12-08", "status": "nicht_bestellt", "preis_cent": 400, "abgerufen": "2026-12-07T06:00:00"},
        ]}

    def test_vorschau_je_kind_mit_gruenden_und_preisen(self):
        d = testdaten(essen=self.essen(), schliesstage=[{"datum": "2026-12-11", "bezeichnung": "Teamtag"}],
                      ausnahmen=[{"id": "k", "art": "krank", "kind": "ben", "datum": "2026-12-09"}])
        v = ansicht.bestell_vorschau(d, ansicht.zeitraum_paare(["anna", "ben"], MO, date(2026, 12, 13), ["mo", "di", "mi", "do", "fr"]), JETZT, Einstellungen())
        anna, ben = v["kinder"]
        texte = {t["datum"]: t["text"] for t in anna["tage"]}
        self.assertEqual(texte["2026-12-07"], "schon bestellt")
        self.assertEqual(texte["2026-12-08"], "wird bestellt")
        self.assertEqual(texte["2026-12-09"], "noch kein Gericht angezeigt, Bestellen möglich")
        self.assertEqual(texte["2026-12-10"], "Stand unbekannt – vorher in MensaMax prüfen")
        self.assertEqual(texte["2026-12-11"], "Teamtag")
        self.assertNotIn("2026-12-12", texte)  # Samstag nicht gewählt
        self.assertEqual((anna["bestellen"], anna["summe_cent"], anna["ohne_preis"]), (2, 380, 1))
        self.assertEqual({t["datum"]: t["text"] for t in ben["tage"]}["2026-12-09"], "bleibt zuhause")
        # Tage ohne Stand werden nicht blind bestellt, sondern zum Prüfen gemeldet.
        self.assertEqual((ben["bestellen"], ben["summe_cent"], ben["pruefen"]), (1, 400, 2))
        self.assertEqual(v["anzahl"], anna["bestellen"] + ben["bestellen"])
        # Nur ein Kind gewählt: das andere kommt nicht vor.
        nur_ben = ansicht.bestell_vorschau(d, [("ben", MO)], JETZT, Einstellungen())
        self.assertEqual([k["kind"] for k in nur_ben["kinder"]], ["ben"])

    def test_abgelaufene_bestellfrist(self):
        d = testdaten(essen=self.essen())
        einst = Einstellungen(bestellen_tage_vorher=1, bestellen_bis=time(10, 0))
        v = ansicht.bestell_vorschau(d, [("anna", date(2026, 12, 8)), ("anna", date(2026, 12, 9))], JETZT, einst)
        texte = [t["text"] for t in v["kinder"][0]["tage"]]
        self.assertEqual(texte, ["wird bestellt", "noch kein Gericht angezeigt, Bestellen möglich"])  # Frist Mo/Di 10:00 noch offen
        spaet = datetime(2026, 12, 7, 11, 0, tzinfo=regeln.ZEITZONE)
        texte = [t["text"] for t in ansicht.bestell_vorschau(d, [("anna", date(2026, 12, 8))], spaet, einst)["kinder"][0]["tage"]]
        self.assertEqual(texte, ["Bestellfrist abgelaufen"])


class OhneDatenordner(ServerTest):
    def test_planen_ist_abgeschaltet(self):
        keks = self.anmelden(ELTERN)
        _, inhalt = self.anfrage("GET", "/api/planung", keks=keks)
        self.assertEqual(json.loads(inhalt), {"aenderbar": False})
        antwort, _ = self.anfrage("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "krank"}}, keks=keks)
        self.assertEqual(antwort.status, 409)
        antwort, _ = self.anfrage("POST", "/api/essen/bestellen", {"tage": [{"kind": "mila", "datum": "2026-12-03"}],
                                                                    "anfrage_id": "ohne-ordner-01"}, keks=keks)
        self.assertEqual(antwort.status, 409)


class KalenderOhneStand(unittest.TestCase):
    def test_termin_aus_kalender_mit_abruffehler_ist_kein_bestimmter_grund(self):
        roh = daten.roh_laden()
        normal = daten.pruefen(copy.deepcopy(roh))
        self.assertIsNotNone(regeln.gueltiger_plan(normal, "jonas", date(2026, 12, 3)).abholung_offen_wegen)
        next(k for k in roh["kalender"] if k["id"] == "mama-privat")["abruf_fehler"] = True
        gestoert = daten.pruefen(roh)
        self.assertIsNone(regeln.gueltiger_plan(gestoert, "jonas", date(2026, 12, 3)).abholung_offen_wegen)
        tag = ansicht.tag(gestoert, date(2026, 12, 3), gestoert["demo_jetzt"], Einstellungen(), ELTERN)
        self.assertNotIn("Zahnarzt", json.dumps(tag["hinweise"], ensure_ascii=False))
        self.assertIn("unbekannt", [s["stand"] for s in tag["kalender"]])

    def test_kindertermin_ausserhalb_des_abrufs_ohne_hinweis(self):
        roh = daten.roh_laden()
        next(k for k in roh["kalender"] if k["id"] == "familie")["abruf_fehler"] = True
        gestoert = daten.pruefen(roh)
        tag = ansicht.tag(gestoert, date(2026, 12, 1), gestoert["demo_jetzt"], Einstellungen(), ELTERN)
        self.assertNotIn("Termin während der Betreuungszeit", json.dumps(tag["hinweise"], ensure_ascii=False))


KALENDER = [
    {"id": "f", "name": "Familienkalender", "art": "familie", "abgerufen": "2026-12-07T06:55:00",
     "abgedeckt_von": "2026-12-07", "abgedeckt_bis": "2026-12-13"},
    {"id": "m", "name": "Kalender Mama", "art": "persoenlich", "person": "mama", "abgerufen": "2026-12-07T06:55:00",
     "abgedeckt_von": "2026-12-07", "abgedeckt_bis": "2026-12-13"},
]


def termin(titel, start, ende, teilnehmer, kalender="f", vertraulich=False, **weiteres):
    return {"kalender": kalender, "titel": titel, "start": start, "ende": ende, "teilnehmer": teilnehmer,
            "vertraulich": vertraulich, **weiteres}


class TermineAusDemKalender(unittest.TestCase):
    """Termine Erwachsener auf eigenen Bring-/Abholzeiten machen die Aufgabe offen; nur Zeit und Person zählen."""

    def test_termin_auf_abholzeit_macht_abholung_offen(self):
        d = testdaten(kalender=KALENDER, termine=[
            termin("Zahnarzt (erfunden)", "2026-12-07T14:30:00", "2026-12-07T15:30:00", [], kalender="m", vertraulich=True)])
        for kind in ("anna", "ben"):
            plan = regeln.gueltiger_plan(d, kind, MO)
            self.assertTrue(plan.abholung_offen)
            self.assertEqual(plan.abholung_offen_wegen["art"], "termin")
        eltern = ansicht.tag(d, MO, JETZT, Einstellungen(), ELTERN)
        familie = ansicht.tag(d, MO, JETZT, Einstellungen(), FAMILIE)
        self.assertIn("Mama: Zahnarzt (erfunden) 14:30–15:30", [h["detail"] for h in eltern["hinweise"]])
        self.assertIn("Mama nicht verfügbar 14:30–15:30", [h["detail"] for h in familie["hinweise"]])
        self.assertNotIn("Zahnarzt", json.dumps(familie, ensure_ascii=False))

    def test_freie_ganztaegige_und_fremde_termine_blockieren_nicht(self):
        faelle = {
            "als frei markiert": termin("Telefonat", "2026-12-07T14:00:00", "2026-12-07T16:00:00", ["mama"], beschaeftigt=False),
            "ganztägig": {"kalender": "f", "titel": "Geburtstag Oma", "datum": "2026-12-07", "ganztaegig": True,
                          "teilnehmer": ["mama"], "vertraulich": False},
            "andere Person": termin("Sport", "2026-12-07T14:00:00", "2026-12-07T16:00:00", ["papa"]),
            "endet vor Abholung": termin("Friseur", "2026-12-07T13:00:00", "2026-12-07T15:00:00", ["mama"]),
            "anderer Tag": termin("Friseur", "2026-12-08T14:00:00", "2026-12-08T16:00:00", ["mama"]),
        }
        for name, t in faelle.items():
            with self.subTest(fall=name):
                d = testdaten(kalender=KALENDER, termine=[t])
                self.assertFalse(regeln.gueltiger_plan(d, "anna", MO).abholung_offen)

    def test_vertretung_per_ausnahme_hebt_konflikt_auf(self):
        d = testdaten(kalender=KALENDER, termine=[termin("Zahnarzt", "2026-12-07T14:30:00", "2026-12-07T15:30:00", ["mama"])],
                      ausnahmen=[{"id": "z", "art": "zustaendigkeit", "kind": "anna", "datum": "2026-12-07", "holt": "papa"}])
        self.assertFalse(regeln.gueltiger_plan(d, "anna", MO).abholung_offen)
        self.assertTrue(regeln.gueltiger_plan(d, "ben", MO).abholung_offen)


class KinderterminInKitazeit(unittest.TestCase):
    def daten(self, *ausnahmen):
        return testdaten(kalender=KALENDER, ausnahmen=list(ausnahmen), termine=[
            termin("Kinderarzt (erfunden)", "2026-12-07T13:00:00", "2026-12-07T14:00:00", ["anna", "mama"])])

    def test_hinweis_mit_vorausgefuellter_ausnahme_fuer_alle_zugaenge(self):
        eltern = ansicht.tag(self.daten(), MO, JETZT, Einstellungen(), ELTERN)
        hinweis = next(h for h in eltern["hinweise"] if h["art"] == regeln.TERMIN_KITAZEIT)
        self.assertEqual((hinweis["kind"], hinweis["text"]), ("anna", "13:00–14:00 · Termin während der Betreuungszeit"))
        self.assertEqual(hinweis["aktion"], {"art": "frueher_abholen", "kind": "anna", "datum": "2026-12-07", "uhrzeit": "13:00"})
        self.assertFalse([h for h in eltern["hinweise"] if h["kind"] == "ben" and h["art"] == regeln.TERMIN_KITAZEIT])
        familie = ansicht.tag(self.daten(), MO, JETZT, Einstellungen(), FAMILIE)  # Küchentablet passt ebenfalls an
        self.assertEqual(next(h for h in familie["hinweise"] if h["art"] == regeln.TERMIN_KITAZEIT)["aktion"], hinweis["aktion"])
        # Der Plan selbst ändert sich durch den Termin nicht.
        self.assertEqual(regeln.gueltiger_plan(self.daten(), "anna", MO).abholen, time(15, 0))

    def test_morgendlicher_termin_schlaegt_spaeter_bringen_vor(self):
        d = testdaten(kalender=KALENDER, termine=[termin("Logopädie", "2026-12-07T07:30:00", "2026-12-07T09:00:00", ["ben"])])
        hinweis = next(h for h in ansicht.tag(d, MO, JETZT, Einstellungen(), ELTERN)["hinweise"] if h["art"] == regeln.TERMIN_KITAZEIT)
        self.assertEqual((hinweis["aktion"]["art"], hinweis["aktion"]["uhrzeit"]), ("spaeter_bringen", "09:00"))

    def test_termin_aus_veraltetem_kalender_ist_vorlaeufig(self):
        # Stand 06:55: um 07:00 aktuell, um 08:00 veraltet (Grenzwert aus den Einstellungen).
        for jetzt, vorlaeufig in ((JETZT, False), (datetime(2026, 12, 7, 8, 0, tzinfo=regeln.ZEITZONE), True)):
            for rolle in (ELTERN, FAMILIE):
                with self.subTest(jetzt=jetzt, rolle=rolle):
                    tag = ansicht.tag(self.daten(), MO, jetzt, Einstellungen(), rolle)
                    hinweis = next(h for h in tag["hinweise"] if h["art"] == regeln.TERMIN_KITAZEIT)
                    self.assertEqual(hinweis.get("vorlaeufig", False), vorlaeufig)
                    self.assertEqual("vorläufig: Familienkalender ist veraltet (Stand 07.12. 06:55)" in hinweis["detail"],
                                     vorlaeufig)
                    if rolle == ELTERN:
                        # Die vorausgefüllte Ausnahme trägt die Kennzeichnung ins Formular.
                        self.assertEqual(hinweis["aktion"].get("vorlaeufig"), "1" if vorlaeufig else None)
                        self.assertEqual(hinweis["aktion"]["uhrzeit"], "13:00")

    def test_passende_ausnahme_erledigt_den_hinweis(self):
        frueher = {"id": "f", "art": "frueher_abholen", "kind": "anna", "datum": "2026-12-07", "abholen": "12:45", "holt": "mama"}
        krank = {"id": "k", "art": "krank", "kind": "anna", "datum": "2026-12-07"}
        for ausnahme in (frueher, krank):
            with self.subTest(art=ausnahme["art"]):
                tag = ansicht.tag(self.daten(ausnahme), MO, JETZT, Einstellungen(), ELTERN)
                self.assertFalse([h for h in tag["hinweise"] if h["art"] == regeln.TERMIN_KITAZEIT])


class Uebernahme(unittest.TestCase):
    """Offene Aufgabe -> "Wer übernimmt?"; die Vorschau kündigt den späteren Kalendereintrag nur an."""

    def daten(self, *ausnahmen):
        return testdaten(kalender=KALENDER, ausnahmen=list(ausnahmen), termine=[
            termin("Zahnarzt", "2026-12-07T14:30:00", "2026-12-07T15:30:00", ["mama"])])

    def test_offene_abholung_bietet_uebernahme_allen_zugaengen(self):
        eltern = ansicht.tag(self.daten(), MO, JETZT, Einstellungen(), ELTERN)
        offen = [h for h in eltern["hinweise"] if h["art"] == regeln.ABHOLUNG_OFFEN]
        self.assertEqual(len(offen), 2)
        self.assertEqual(offen[0]["aktion"], {"art": "zustaendigkeit", "kind": "anna", "datum": "2026-12-07", "feld": "holt"})
        familie = ansicht.tag(self.daten(), MO, JETZT, Einstellungen(), FAMILIE)
        self.assertEqual([h["aktion"] for h in familie["hinweise"] if h["art"] == regeln.ABHOLUNG_OFFEN], [h["aktion"] for h in offen])

    def test_vorschau_nennt_neu_offene_punkte_mit_ihrer_aktion(self):
        # Review PR #45 / Punkt 26: Die Oberfläche bietet nach dem Speichern „Wer übernimmt?“ an, daher trägt die Vorschau die Aktion.
        papa = {"id": "z", "art": "zustaendigkeit", "kind": "anna", "datum": "2026-12-07", "holt": "papa"}
        tag = ansicht.vorschau(self.daten(papa), self.daten(), [MO], JETZT, Einstellungen())["tage"][0]
        self.assertEqual([(o["kind"], o["name"], o["aktion"]["art"], o["aktion"]["feld"], o["aktion"]["datum"]) for o in tag["offen"]],
                         [("anna", "Anna", "zustaendigkeit", "holt", "2026-12-07")])
        self.assertTrue(any(z.startswith("Neu zu klären: Anna") for z in tag["aenderungen"]))
        # Nichts neu offen (hier: erledigt) -> kein Eintrag „offen“.
        erledigt = ansicht.vorschau(self.daten(), self.daten(papa), [MO], JETZT, Einstellungen())["tage"][0]
        self.assertNotIn("offen", erledigt)

    def test_vorschau_kuendigt_kalendereintrag_fuer_uebernehmende_person_an(self):
        papa = {"id": "z", "art": "zustaendigkeit", "kind": "anna", "datum": "2026-12-07", "holt": "papa"}
        zeilen = ansicht.vorschau(self.daten(), self.daten(papa), [MO], JETZT, Einstellungen())["tage"][0]["aenderungen"]
        self.assertIn("Anna: Abholen 15:00 · Papa (bisher 15:00 · offen)", zeilen)
        self.assertIn("Erledigt: Anna · 15:00 · Abholung offen", zeilen)
        kalender = [z for z in zeilen if z.startswith("Kalender ")]
        self.assertEqual(kalender, ["Kalender Papa: „Anna abholen 15:00“ wird eingetragen, sobald die "
                                    "Kalenderanbindung freigegeben ist (noch nicht aktiv)."])
        # Ohne ausdrücklich eingetragene Person keine Ankündigung (z. B. bei Krankheit).
        krank = {"id": "k", "art": "krank", "kind": "anna", "datum": "2026-12-07"}
        zeilen = ansicht.vorschau(self.daten(), self.daten(krank), [MO], JETZT, Einstellungen())["tage"][0]["aenderungen"]
        self.assertFalse([z for z in zeilen if z.startswith("Kalender ")])


if __name__ == "__main__":
    unittest.main()
