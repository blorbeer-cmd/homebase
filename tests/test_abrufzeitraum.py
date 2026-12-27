"""Abrufzeitraum der Kalender, unlesbare Termine je Woche und "Kalender abrufen" (nur Simulatoren, erfundene Daten)."""

import json
import re
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import date, timedelta
from unittest.mock import patch

from homebase import abruf, daten, geheim, regeln, server, speicher as speicher_modul
from homebase.quellen import google_kalender, konfiguration

from . import test_api
from .hilfen import ansicht_oeffnen
from .test_quellen import JETZT, GoogleSimulator, LesebetriebMitSpeicher, ereignis, familie_roh

EINSTELLUNG = regeln.Einstellungen()
FAMILIE_KAL = "familie@group.calendar.google.com"


def roh_zwei_kinder() -> dict:
    roh = familie_roh()
    roh["kinder"][1]["emails"] = ["ben@example.org"]
    return roh


def serie(anzahl: int, start: date = date(2026, 12, 3)) -> list[dict]:
    """Wöchentlicher Termin für Anna und Ben, einzeln aufgelöst (wie singleEvents=true)."""
    ergebnis = []
    for i in range(anzahl):
        tag = (start + timedelta(weeks=i)).isoformat()
        ergebnis.append(ereignis(id=f"serie_{i}", summary="Schwimmkurs",
                                 start={"dateTime": f"{tag}T15:00:00+01:00"}, end={"dateTime": f"{tag}T16:00:00+01:00"},
                                 attendees=[{"email": "anna@example.org"}, {"email": "ben@example.org"}]))
    return ergebnis


class Zeitraum(unittest.TestCase):
    def test_standard_sind_12_monate_ab_montag_der_laufenden_woche(self):
        self.assertEqual(EINSTELLUNG.kalender_zeitraum, "12m")
        von, bis = google_kalender.zeitraum(date(2026, 12, 3))
        self.assertEqual((von, bis), (date(2026, 11, 30), date(2027, 11, 29)))  # ein Jahr: bis zum Tag vor dem Jahrestag

    def test_alle_auswahlwerte(self):
        # Review PR #10 (Codex): "1 Monat" reicht bis zur Monatsgrenze, nicht nur 28 Tage (Termin am 29.12. ist enthalten).
        erwartet = {"2w": date(2026, 12, 13), "1m": date(2026, 12, 29), "3m": date(2027, 2, 27),
                    "6m": date(2027, 5, 29), "12m": date(2027, 11, 29)}
        self.assertEqual(tuple(erwartet), regeln.KALENDER_ZEITRAEUME)
        for code, bis in erwartet.items():
            with self.subTest(zeitraum=code):
                von, ende = google_kalender.zeitraum(date(2026, 12, 6), code)  # Sonntag gehört zur Woche ab 30.11.
                self.assertEqual((von, ende), (date(2026, 11, 30), bis))

    def test_monatsende_wird_begrenzt(self):
        self.assertEqual(regeln.zeitraum_ende(date(2027, 1, 31), "1m"), date(2027, 2, 27))  # Februar hat nur 28 Tage
        self.assertEqual(regeln.zeitraum_ende(date(2028, 1, 31), "1m"), date(2028, 2, 28))  # Schaltjahr: 29 Tage, Tag davor
        self.assertEqual(regeln.zeitraum_ende(date(2026, 11, 30), "3m"), date(2027, 2, 27))
        with self.assertRaises(ValueError):
            regeln.zeitraum_ende(date(2026, 11, 30), "5m")

    def test_einstellung_pruefen(self):
        neu = server.einstellungen_pruefen(EINSTELLUNG, {"kalender_zeitraum": "3m"})
        self.assertEqual(neu.kalender_zeitraum, "3m")
        self.assertEqual(server.einstellungen_als_json(neu)["kalender_zeitraum"], "3m")
        for gueltig in regeln.KALENDER_ZEITRAEUME:
            self.assertEqual(server.einstellungen_pruefen(EINSTELLUNG, {"kalender_zeitraum": gueltig}).kalender_zeitraum, gueltig)
        for ungueltig in (0, 1, 52, 13.0, "52", "", "5m", "1M", "12 m", None, True, ["3m"], {"a": 1}):
            with self.subTest(wert=ungueltig), self.assertRaisesRegex(ValueError, "Abrufzeitraum"):
                server.einstellungen_pruefen(EINSTELLUNG, {"kalender_zeitraum": ungueltig})


class Abrufzeitraum(LesebetriebMitSpeicher):
    def setUp(self):
        self.roh = None
        super().setUp()
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        self.sim.kalender[FAMILIE_KAL] = serie(30)  # Dezember 2026 bis Juni 2027
        self.sim.kalender["mama@example.org"] = []

    def abrufen(self, jetzt=JETZT, **optionen):
        return abruf.google_abrufen(self.speicher, self.quellen, self.geheim, jetzt,
                                    token_url=self.sim.basis + "/token", api_url=self.sim.basis + "/calendar/v3", **optionen)

    def stand(self, tag, kal="familie", jetzt=JETZT):
        return regeln.kalenderstand(self.speicher.daten()["kalender"][kal], tag, jetzt, EINSTELLUNG)

    def test_serie_ueber_monate_ist_nach_einem_abruf_bekannt(self):
        meldungen = self.abrufen()
        self.assertIn("Kalender familie: 30 Termine", meldungen)
        d = self.speicher.daten()
        self.assertEqual(len([t for t in d["termine"] if t["kalender"] == "familie"]), 30)
        self.assertEqual(self.stand(date(2027, 5, 27)), regeln.AKTUELL)  # 25. Termin der Serie, fast ein halbes Jahr später
        self.assertEqual(self.stand(date(2027, 11, 29)), regeln.AKTUELL)  # letzter Tag des Zeitraums
        self.assertEqual(self.stand(date(2027, 11, 30)), regeln.STAND_UNBEKANNT)  # dahinter weiß homebase nichts
        get = [a for a in self.sim.anfragen if a[0] == "GET" and "familie" in a[1]]
        self.assertTrue(get[0][2]["timeMin"][0].startswith("2026-11-30T00:00:00+01:00"))
        self.assertTrue(get[0][2]["timeMax"][0].startswith("2027-11-30T00:00:00+01:00"))
        self.assertEqual(len(get), 15)  # mit 2 Terminen je Seite des Simulators: alle Seiten gelesen

    def test_kurzer_zeitraum_laesst_spaetere_termine_unbekannt(self):
        self.abrufen(zeitraum="2w")
        self.assertEqual(self.stand(date(2026, 12, 13)), regeln.AKTUELL)
        self.assertEqual(self.stand(date(2026, 12, 14)), regeln.STAND_UNBEKANNT)  # kein "keine Termine"

    def test_einstellung_gilt_fuer_den_abruf_ueber_die_kommandozeile(self):
        self.assertEqual(abruf.abrufzeitraum(self.speicher), "12m")  # nichts gespeichert: Standard
        self.speicher.einstellungen_speichern({"kalender_zeitraum": "1m"})
        self.assertEqual(abruf.abrufzeitraum(self.speicher), "1m")
        self.abrufen()  # ohne Angabe: Einstellung aus dem Datenordner
        self.assertEqual(self.stand(date(2026, 12, 29)), regeln.AKTUELL)  # ein Monat ab 30.11.: bis einschließlich 29.12.
        self.assertEqual(self.stand(date(2026, 12, 30)), regeln.STAND_UNBEKANNT)
        for kaputt in (7, "52", "5m", None, True, ["1m"]):
            self.speicher.einstellungen_speichern({"kalender_zeitraum": kaputt})
            self.assertEqual(abruf.abrufzeitraum(self.speicher), "12m", kaputt)

    def test_wiederholter_abruf_erzeugt_keine_dubletten(self):
        self.abrufen()
        erste = self.speicher.daten()["termine"]
        self.abrufen(JETZT + timedelta(minutes=10))
        self.abrufen(JETZT + timedelta(minutes=20))
        self.assertEqual(self.speicher.daten()["termine"], erste)
        self.assertEqual(len({t["id"] for t in erste}), len(erste))

    def test_mehr_termine_als_die_obergrenze_brechen_ab(self):
        self.abrufen()
        vorher = self.speicher.daten()["termine"]
        with patch.object(google_kalender, "MAX_TERMINE", 20):
            meldungen = self.abrufen(JETZT + timedelta(minutes=10))
        self.assertIn("Mehr als 20 Termine", meldungen[0])
        self.assertIn("Stand unbekannt", meldungen[0])
        self.assertEqual(self.stand(date(2026, 12, 3), jetzt=JETZT + timedelta(minutes=10)), regeln.STAND_UNBEKANNT)
        self.assertEqual(self.speicher.daten()["termine"], vorher)  # letzter Stand bleibt, gilt aber als unbekannt
        with patch.object(google_kalender, "MAX_SEITEN", 3):
            meldungen = self.abrufen(JETZT + timedelta(minutes=20))
        self.assertIn("Zu viele Seiten", meldungen[0])
        self.assertGreaterEqual(google_kalender.MAX_TERMINE, 5000)  # Familienmengen über ein Jahr passen hinein


class UnlesbareTermine(LesebetriebMitSpeicher):
    """Zwei Kinder mit einer Terminserie; ein unlesbarer Termin macht nur seine Woche unbekannt."""

    def setUp(self):
        super().setUp()
        self.roh = roh_zwei_kinder()
        self.speicher = speicher_modul.Speicher(tempfile.mkdtemp(), self.roh, echt=True)
        self.addCleanup(lambda: __import__("shutil").rmtree(self.speicher.pfad.parent, ignore_errors=True))
        self.speicher.google_verbindung_setzen("standard", "v1")
        self.quellen = konfiguration.lesen(self.roh)
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        self.sim.kalender[FAMILIE_KAL] = serie(8)  # 03.12.2026 bis 21.01.2027
        self.sim.kalender["mama@example.org"] = []

    def abrufen(self, jetzt=JETZT):
        return abruf.google_abrufen(self.speicher, self.quellen, self.geheim, jetzt,
                                    token_url=self.sim.basis + "/token", api_url=self.sim.basis + "/calendar/v3")

    def stand(self, tag, jetzt=JETZT):
        return regeln.kalenderstand(self.speicher.daten()["kalender"]["familie"], tag, jetzt, EINSTELLUNG)

    def test_nur_die_woche_des_unlesbaren_termins_ist_unbekannt(self):
        # Beginn am Donnerstag 17.12.2026 lesbar, Ende vor dem Beginn: Der Eintrag ist unlesbar, sein Datum erkennbar.
        kaputt = ereignis(id="kaputt", start={"dateTime": "2026-12-17T15:00:00+01:00"}, end={"dateTime": "2026-12-17T14:00:00+01:00"})
        self.sim.kalender[FAMILIE_KAL].append(kaputt)
        for e in self.sim.kalender[FAMILIE_KAL][1:3]:  # 10. und 17.12.: auch Mama ist eingeladen
            e["attendees"].append({"email": "mama@example.org"})
        meldungen = self.abrufen()
        self.assertIn("Stand unbekannt für einzelne Wochen", meldungen[0])
        self.assertIn("1 Woche(n) unklar", meldungen[0])
        self.assertNotIn("Schwimmkurs", meldungen[0])  # keine Termintitel in Meldungen
        for tag, erwartet in [(date(2026, 12, 3), regeln.AKTUELL), (date(2026, 12, 13), regeln.AKTUELL),
                              (date(2026, 12, 14), regeln.STAND_UNBEKANNT), (date(2026, 12, 17), regeln.STAND_UNBEKANNT),
                              (date(2026, 12, 20), regeln.STAND_UNBEKANNT), (date(2026, 12, 21), regeln.AKTUELL),
                              (date(2027, 1, 21), regeln.AKTUELL)]:
            with self.subTest(tag=tag):
                self.assertEqual(self.stand(tag), erwartet)
        self.assertEqual(self.stand(date(2026, 12, 17), JETZT), regeln.STAND_UNBEKANNT)
        d = self.speicher.daten()
        self.assertEqual(len([t for t in d["termine"] if t["kalender"] == "familie"]), 8)  # lesbare Termine gespeichert
        self.assertFalse(d["kalender"]["familie"]["abruf_fehler"])
        self.assertEqual({(p["ziel"], p["ok"]) for p in self.speicher.protokoll()}, {("familie", False), ("mama-privat", True)})
        # Konflikte: ein Termin in der unklaren Woche zählt nicht als bekannt, die übrigen schon (beide Kinder).
        serie_termine = {t["start"].date(): t for t in d["termine"] if t["kalender"] == "familie"}
        self.assertEqual(sorted(serie_termine[date(2026, 12, 17)]["teilnehmer"]), ["anna", "ben", "mama"])
        self.assertFalse(regeln.kalender_bekannt(d, serie_termine[date(2026, 12, 17)], date(2026, 12, 17)))
        self.assertTrue(regeln.kalender_bekannt(d, serie_termine[date(2026, 12, 10)], date(2026, 12, 10)))
        self.assertEqual([g["person"] for g in regeln.nicht_verfuegbar(d, date(2026, 12, 10))], ["mama"])
        self.assertEqual(regeln.nicht_verfuegbar(d, date(2026, 12, 17)), [])  # unbekannte Woche: kein bestimmter Konflikt

    def test_mehrtaegiger_unlesbarer_termin_betrifft_alle_seine_wochen(self):
        # Ohne Kennung unlesbar; Freitag 11.12. bis Mittwoch 16.12.2026: Wochen ab 07.12. und 14.12.
        self.sim.kalender[FAMILIE_KAL].append({"summary": "Ferien", "start": {"date": "2026-12-11"}, "end": {"date": "2026-12-17"}})
        meldungen = self.abrufen()
        self.assertIn("2 Woche(n) unklar", meldungen[0])
        self.assertEqual(self.stand(date(2026, 12, 6)), regeln.AKTUELL)
        self.assertEqual(self.stand(date(2026, 12, 9)), regeln.STAND_UNBEKANNT)
        self.assertEqual(self.stand(date(2026, 12, 20)), regeln.STAND_UNBEKANNT)
        self.assertEqual(self.stand(date(2026, 12, 21)), regeln.AKTUELL)

    def test_unlesbares_ende_macht_alle_folgewochen_unklar(self):
        # Review PR #10 (Runde 2): Ganztägig ab 07.12.2026, Ende nicht lesbar: Der Termin kann bis zum Zeitraumende reichen.
        for ende in ({"date": "kaputt"}, {"date": 20261228}):
            with self.subTest(ende=ende):
                eintrag = {"id": "lang", "summary": "Ferien", "start": {"date": "2026-12-07"}, "end": ende}
                _, uebersprungen, wochen, ohne_datum = google_kalender.umwandeln_mit_wochen(
                    [eintrag], "familie", {}, date(2026, 11, 30), date(2027, 11, 29))
                self.assertEqual((uebersprungen, ohne_datum), (1, 0))
                self.assertEqual((min(wochen), max(wochen), len(wochen)), (date(2026, 12, 7), date(2027, 11, 29), 52))
        self.sim.kalender[FAMILIE_KAL].append({"id": "lang", "summary": "Ferien", "start": {"date": "2026-12-07"},
                                               "end": {"date": "kaputt"}})
        self.abrufen()
        for tag, erwartet in [(date(2026, 12, 6), regeln.AKTUELL), (date(2026, 12, 28), regeln.STAND_UNBEKANNT),
                              (date(2027, 6, 1), regeln.STAND_UNBEKANNT), (date(2027, 11, 29), regeln.STAND_UNBEKANNT)]:
            with self.subTest(tag=tag):
                self.assertEqual(self.stand(tag), erwartet)

    def test_ganztaegig_ohne_ende_ist_unklar_und_nicht_eintaegig(self):
        # Review PR #10 (Codex, P1): fehlendes end oder end ohne Datum darf nicht als eintägig gelesen werden.
        for eintrag in ({"id": "a", "summary": "Ferien", "start": {"date": "2026-12-07"}},
                        {"id": "b", "summary": "Ferien", "start": {"date": "2026-12-07"}, "end": {}}):
            with self.subTest(eintrag=eintrag):
                termine, uebersprungen, wochen, ohne_datum = google_kalender.umwandeln_mit_wochen(
                    [eintrag], "familie", {}, date(2026, 11, 30), date(2027, 11, 29))
                self.assertEqual((termine, uebersprungen, ohne_datum), ([], 1, 0))
                self.assertEqual((min(wochen), max(wochen)), (date(2026, 12, 7), date(2027, 11, 29)))
        for ende in ({}, None):  # im Abruf: Folgewochen gelten nicht als "aktuell"
            eintrag = {"id": "ferien", "summary": "Ferien", "start": {"date": "2026-12-07"}}
            if ende is not None:
                eintrag["end"] = ende
            self.sim.kalender[FAMILIE_KAL] = serie(8) + [eintrag]
            self.abrufen(JETZT + timedelta(minutes=len(str(ende))))
            self.assertEqual(self.stand(date(2026, 12, 15), JETZT + timedelta(minutes=len(str(ende)))), regeln.STAND_UNBEKANNT)
            self.assertEqual(self.stand(date(2026, 12, 6), JETZT + timedelta(minutes=len(str(ende)))), regeln.AKTUELL)

    def test_exklusives_enddatum_ganztaegiger_termine_bei_unklaren_wochen(self):
        # Review PR #10 (Codex, P2): Beginn So 13.12., end.date Mo 14.12. (exklusiv) betrifft nur den Sonntag.
        so = {"summary": "Ausflug", "start": {"date": "2026-12-13"}, "end": {"date": "2026-12-14"}}  # ohne id: unlesbar
        _, _, wochen, _ = google_kalender.umwandeln_mit_wochen([so], "familie", {}, date(2026, 11, 30), date(2027, 11, 29))
        self.assertEqual(wochen, {date(2026, 12, 7)})
        zwei = {**so, "end": {"date": "2026-12-15"}}  # bis einschließlich Montag 14.12.
        _, _, wochen, _ = google_kalender.umwandeln_mit_wochen([zwei], "familie", {}, date(2026, 11, 30), date(2027, 11, 29))
        self.assertEqual(wochen, {date(2026, 12, 7), date(2026, 12, 14)})
        # Im Abruf: Der lesbare Termin am 15.12. (Dienstag der Folgewoche) bleibt bekannt und sichtbar.
        self.sim.kalender[FAMILIE_KAL] = serie(8) + [so]
        self.abrufen()
        d = self.speicher.daten()
        self.assertEqual(self.stand(date(2026, 12, 13)), regeln.STAND_UNBEKANNT)
        self.assertEqual(self.stand(date(2026, 12, 15)), regeln.AKTUELL)
        self.assertTrue(any(t["start"].date() == date(2026, 12, 17) for t in d["termine"]))
        self.assertTrue(regeln.kalender_bekannt(d, next(t for t in d["termine"] if t["start"].date() == date(2026, 12, 17)),
                                                date(2026, 12, 17)))

    def test_unlesbare_termine_mit_uhrzeit_gehoeren_zur_berliner_woche(self):
        # Review PR #10 (Codex, Runde 2): Das Datum aus dem Text ist UTC; maßgeblich ist Europe/Berlin.
        def wochen(start, ende):
            _, _, w, _ = google_kalender.umwandeln_mit_wochen(
                [{"summary": "ohne Kennung", "start": {"dateTime": start}, "end": {"dateTime": ende}}], "familie", {},
                date(2026, 11, 30), date(2027, 11, 29))
            return w
        # 23:15 UTC am Sonntag 13.12. ist Montag 14.12., 00:15 Uhr in Berlin: Woche ab 14.12.
        self.assertEqual(wochen("2026-12-13T23:15:00Z", "2026-12-13T23:45:00Z"), {date(2026, 12, 14)})
        # Ende genau Montag 00:00 Uhr Berlin (exklusiv): Der Termin belegt nur noch den Sonntag.
        self.assertEqual(wochen("2026-12-13T22:00:00+01:00", "2026-12-14T00:00:00+01:00"), {date(2026, 12, 7)})
        self.assertEqual(wochen("2026-12-13T21:00:00Z", "2026-12-13T23:00:00Z"), {date(2026, 12, 7)})
        # Läuft er über Mitternacht hinaus, gehören beide Wochen dazu.
        self.assertEqual(wochen("2026-12-13T22:00:00+01:00", "2026-12-14T00:30:00+01:00"), {date(2026, 12, 7), date(2026, 12, 14)})
        # Im Abruf bleibt die Folgewoche bekannt.
        kaputt = {"summary": "ohne Kennung", "start": {"dateTime": "2026-12-13T22:00:00+01:00"},
                  "end": {"dateTime": "2026-12-14T00:00:00+01:00"}}
        self.sim.kalender[FAMILIE_KAL] = serie(8) + [kaputt]
        self.abrufen()
        self.assertEqual(self.stand(date(2026, 12, 13)), regeln.STAND_UNBEKANNT)
        self.assertEqual(self.stand(date(2026, 12, 14)), regeln.AKTUELL)
        self.assertEqual(self.stand(date(2026, 12, 17)), regeln.AKTUELL)

    def test_termin_ohne_erkennbares_datum_macht_den_ganzen_kalender_unbekannt(self):
        self.abrufen()
        vorher = self.speicher.daten()["termine"]
        for kaputt in ({"id": "x", "summary": "?"}, ereignis(id="y", start={"dateTime": "?"}, end={"dateTime": "?"}),
                       ereignis(id="z", start={}, end={}), "kein Objekt"):
            with self.subTest(kaputt=kaputt):
                self.sim.kalender[FAMILIE_KAL] = serie(8) + [kaputt]
                jetzt = JETZT + timedelta(minutes=10)
                meldungen = self.abrufen(jetzt)
                self.assertIn("ohne erkennbares Datum", meldungen[0])
                self.assertIn("Stand unbekannt", meldungen[0])
                for tag in (date(2026, 12, 3), date(2026, 12, 17), date(2027, 1, 21)):
                    self.assertEqual(self.stand(tag, jetzt), regeln.STAND_UNBEKANNT)
                self.assertEqual(self.speicher.daten()["termine"], vorher)  # letzter Stand bleibt

    def test_unklare_woche_verschwindet_nach_lesbarem_abruf_und_wiederholung_aendert_nichts(self):
        kaputt = ereignis(id="kaputt", start={"dateTime": "2026-12-17T15:00:00+01:00"}, end={"dateTime": "2026-12-17T14:00:00+01:00"})
        self.sim.kalender[FAMILIE_KAL].append(kaputt)
        self.abrufen()
        zweimal = self.abrufen(JETZT + timedelta(minutes=10))
        self.assertIn("1 Woche(n) unklar", zweimal[0])
        self.assertEqual(self.stand(date(2026, 12, 17), JETZT + timedelta(minutes=10)), regeln.STAND_UNBEKANNT)
        self.sim.kalender[FAMILIE_KAL].remove(kaputt)
        self.abrufen(JETZT + timedelta(minutes=20))
        self.assertEqual(self.stand(date(2026, 12, 17), JETZT + timedelta(minutes=20)), regeln.AKTUELL)
        self.assertEqual(len(self.speicher.daten()["termine"]), 8)

    def test_fehler_nach_unklarer_woche_gilt_fuer_den_ganzen_kalender(self):
        self.sim.kalender[FAMILIE_KAL].append(ereignis(id="kaputt", start={"dateTime": "2026-12-17T15:00:00+01:00"},
                                                       end={"dateTime": "2026-12-17T14:00:00+01:00"}))
        self.abrufen()
        self.sim.kalender.pop(FAMILIE_KAL)  # nicht mehr freigegeben (404)
        self.abrufen(JETZT + timedelta(minutes=10))
        self.assertEqual(self.stand(date(2026, 12, 3), JETZT + timedelta(minutes=10)), regeln.STAND_UNBEKANNT)

    def test_alte_datenbank_ohne_spalte_wird_ergaenzt(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as ordner:
            s = speicher_modul.Speicher(ordner, self.roh, echt=True)
            with closing(sqlite3.connect(s.pfad)) as db:
                db.execute("ALTER TABLE abruf_kalender DROP COLUMN unklar")
                db.commit()
            s = speicher_modul.Speicher(ordner, self.roh, echt=True)
            with closing(sqlite3.connect(s.pfad)) as db:
                self.assertIn("unklar", {z[1] for z in db.execute("PRAGMA table_info(abruf_kalender)")})


class AbrufenBasis(test_api.ServerTest):
    """Server mit Google-Simulator; echt=True: Lesebetrieb, sonst Beispielbetrieb."""

    echt = True

    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        self.sim.kalender[FAMILIE_KAL] = serie(6)
        self.sim.kalender["mama@example.org"] = []
        self.ablage = geheim.Speicherintern()
        roh = roh_zwei_kinder()
        if not self.echt:  # Beispieldaten bringen ihren Kalenderstand mit
            for k in roh["kalender"]:
                k.update(abgerufen="2026-12-03T06:55:00", abgedeckt_von="2026-11-30", abgedeckt_bis="2026-12-13")
        self.zustand = server.Zustand(None if self.echt else daten.pruefen(roh), dict(test_api.CODES), JETZT,
                                      self.ordner.name, basis_roh=roh, echt=self.echt, geheim_fabrik=lambda: self.ablage,
                                      google_urls={"auth": self.sim.basis + "/auth", "token": self.sim.basis + "/token",
                                                   "api": self.sim.basis + "/calendar/v3"})
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.eltern = self.anmelden(test_api.ELTERN)
        if self.echt:
            self.verbinden()

    def verbinden(self):
        self.zustand.speicher.google_verbindung_setzen("standard", "v1")
        self.zustand.geheim().schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", "v1").als_text())

    def abrufen(self, keks="eltern"):
        keks = self.eltern if keks == "eltern" else keks
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/abrufen", {}, keks=keks)
        return antwort.status, json.loads(inhalt)

    def tag(self, datum="2027-01-14"):
        antwort, inhalt = self.anfrage("GET", f"/api/tag?datum={datum}", keks=self.eltern)
        self.assertEqual(antwort.status, 200, inhalt)
        return json.loads(inhalt)

    def freigeben(self):
        self.zustand._letzter_handabruf -= server.ABRUF_PAUSE + 1


class JetztAbrufen(AbrufenBasis):
    """POST /api/quellen/google/abrufen: nur Eltern, nur im Lesebetrieb, eine Sperre, höchstens einmal je Minute."""

    def test_eltern_koennen_abrufen_und_der_stand_erscheint_sofort(self):
        self.assertNotIn("Schwimmkurs", json.dumps(self.tag("2027-01-07")))  # vorher: Stand unbekannt, keine Termine
        status, antwort = self.abrufen()
        self.assertEqual(status, 200, antwort)
        self.assertTrue(antwort["ok"])
        self.assertEqual((antwort["kalender"], antwort["probleme"]), (2, 0))
        self.assertEqual(antwort["abgerufen"], JETZT.isoformat(timespec="seconds"))
        self.assertEqual(len([t for t in self.zustand.daten["termine"] if t["kalender"] == "familie"]), 6)
        self.assertIn("Schwimmkurs", json.dumps(self.tag("2027-01-07")))  # Termin im Januar 2027, nicht in zwei Wochen

    def test_rechte_und_betriebsart(self):
        self.assertEqual(self.abrufen(keks=None)[0], 401)
        self.assertEqual(self.sim.anfragen, [])  # abgelehnte Anfragen erreichen Google nie
        self.assertEqual(self.zustand.daten["termine"], [])
        # Das Küchentablet ruft im Alltag ab wie die Eltern (Entscheidung vom 07.12.2026).
        self.assertEqual(self.abrufen(keks=self.anmelden(test_api.FAMILIE))[0], 200)

    def test_abrufen_gesperrt_ohne_google_kalender_oder_zugang(self):
        self.zustand.speicher.google_verbindung_setzen("standard", None)
        self.ablage = geheim.Speicherintern()  # kein Zugang gespeichert
        status, antwort = self.abrufen()
        self.assertEqual(status, 200)  # Kalender werden einzeln gemeldet, nie als Erfolg
        self.assertFalse(antwort["ok"])
        self.assertEqual(antwort["probleme"], 2)
        self.assertEqual(self.sim.anfragen, [])

    def test_drosselung_einmal_je_minute(self):
        self.assertEqual(self.abrufen()[0], 200)
        status, antwort = self.abrufen()
        self.assertEqual(status, 429)
        self.assertIn("Bitte in", antwort["fehler"])
        anzahl = len(self.sim.anfragen)
        self.abrufen()
        self.assertEqual(len(self.sim.anfragen), anzahl)  # gedrosselt: Google wird nicht gefragt
        self.freigeben()
        self.assertEqual(self.abrufen()[0], 200)
        # Wiederholung erzeugt keine doppelten Termine.
        self.assertEqual(len(self.zustand.daten["termine"]), 6)
        self.assertEqual(len({t["id"] for t in self.zustand.daten["termine"]}), 6)

    def test_laeuft_schon_ein_abruf_gibt_es_eine_meldung_statt_wartezeit(self):
        with self.zustand.abruf_sperre:  # ein Abruf dieses Servers läuft
            status, antwort = self.abrufen()
        self.assertEqual(status, 409)
        self.assertIn("läuft gerade", antwort["fehler"])
        with abruf.allein(self.zustand.datenordner):  # die geplante Aufgabe oder Kommandozeile läuft
            status, antwort = self.abrufen()
        self.assertEqual(status, 409)
        self.assertIn("anderer Abruf", antwort["fehler"])
        self.assertEqual(self.sim.anfragen, [])
        self.assertEqual(self.abrufen()[0], 200)  # abgelehnte Versuche drosseln nicht

    def test_parallele_klicks_lesen_einmal(self):
        gelesen, weiter = threading.Event(), threading.Event()
        echt = abruf.google_abrufen

        def langsam(*args, **kwargs):
            gelesen.set()
            weiter.wait(10)
            return echt(*args, **kwargs)

        ergebnisse = []
        with patch.object(abruf, "google_abrufen", side_effect=langsam):
            erster = threading.Thread(target=lambda: ergebnisse.append(self.abrufen()))
            erster.start()
            self.assertTrue(gelesen.wait(10))
            zweiter = self.abrufen()
            weiter.set()
            erster.join(10)
        self.assertEqual(zweiter[0], 409)
        self.assertEqual(ergebnisse[0][0], 200)
        self.assertEqual(len(self.zustand.daten["termine"]), 6)

    def test_lesefehler_eines_kalenders_ist_kein_erfolg(self):
        self.sim.kalender.pop(FAMILIE_KAL)
        status, antwort = self.abrufen()
        self.assertEqual(status, 200)
        self.assertFalse(antwort["ok"])
        self.assertGreaterEqual(antwort["probleme"], 1)
        self.assertTrue(any("Stand unbekannt" in m for m in antwort["meldungen"]))

    def test_einstellung_im_profil_bestimmt_den_zeitraum(self):
        antwort, inhalt = self.anfrage("GET", "/api/einstellungen", keks=self.eltern)
        self.assertEqual(json.loads(inhalt)["kalender_zeitraum"], "12m")
        antwort, inhalt = self.anfrage("PUT", "/api/einstellungen", {"kalender_zeitraum": "1m"}, keks=self.eltern)
        self.assertEqual((antwort.status, json.loads(inhalt)["kalender_zeitraum"]), (200, "1m"))
        for ungueltig in (3, "4", 4, 0, "13m", None, True):
            antwort, _ = self.anfrage("PUT", "/api/einstellungen", {"kalender_zeitraum": ungueltig}, keks=self.eltern)
            self.assertEqual(antwort.status, 400, ungueltig)
        self.assertEqual(self.zustand.einstellungen.kalender_zeitraum, "1m")
        self.assertEqual(self.abrufen()[0], 200)
        self.assertEqual(self.zustand.daten["kalender"]["familie"]["abgedeckt_bis"], date(2026, 12, 29))
        familie_keks = self.anmelden(test_api.FAMILIE)
        antwort, _ = self.anfrage("PUT", "/api/einstellungen", {"kalender_zeitraum": "2w"}, keks=familie_keks)
        self.assertEqual(antwort.status, 403)
        # Neustart: gespeicherte Einstellung bleibt, und die Kommandozeile liest sie ebenfalls.
        self.assertEqual(abruf.abrufzeitraum(self.zustand.speicher), "1m")
        neu = server.Zustand(None, dict(test_api.CODES), JETZT, self.ordner.name, basis_roh=roh_zwei_kinder(), echt=True)
        self.assertEqual(neu.einstellungen.kalender_zeitraum, "1m")


class JetztAbrufenBeispielbetrieb(AbrufenBasis):
    echt = False

    def test_beispielbetrieb_ist_gesperrt(self):
        status, antwort = self.abrufen()
        self.assertEqual(status, 409)
        self.assertIn("Lesebetrieb", antwort["fehler"])
        self.assertEqual(self.abrufen(keks=None)[0], 401)
        self.assertEqual(self.abrufen(keks=self.anmelden(test_api.FAMILIE))[0], 409)
        self.assertEqual(self.sim.anfragen, [])


try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    sync_playwright = None

PFLICHT = __import__("os").environ.get("HOMEBASE_UI_PFLICHT") == "1"
GROESSEN = {"handy": (375, 812), "pc": (1280, 800)}


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class AbrufenImBrowser(AbrufenBasis):
    """Knopf "Kalender abrufen" beim Datenstand und Einstellung des Abrufzeitraums (Handybreite und PC)."""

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

    def seite(self, rolle, groesse, zeitzone=None):
        kontext = self.browser.new_context(viewport=dict(zip(("width", "height"), GROESSEN[groesse])), locale="de-DE",
                                           **({"timezone_id": zeitzone} if zeitzone else {}))
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        self.fehler = []
        seite.on("pageerror", lambda e: self.fehler.append(str(e)))
        seite.goto(f"http://127.0.0.1:{self.port}/#/heute")
        seite.get_by_label("Zugangscode").fill(test_api.CODES[rolle])
        seite.get_by_role("button", name="Anmelden").click()
        seite.locator("#stand-knopf").wait_for()
        return seite

    def ohne_seitliches_scrollen(self, seite, breite):
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), breite)
        kasten = seite.locator("#stand-abrufen").bounding_box()
        self.assertLessEqual(kasten["x"] + kasten["width"], breite)
        self.assertGreaterEqual(kasten["x"], 0)
        self.assertGreaterEqual(kasten["height"], 44)  # Berührungsfläche

    def test_knopf_ladezustand_ergebnis_und_neue_daten(self):
        for groesse in ("handy", "pc"):
            with self.subTest(groesse=groesse):
                erster = self.zustand._letzter_handabruf is None
                if not erster:
                    self.freigeben()  # zweiter Durchlauf: Pause seit dem ersten Abruf abgelaufen
                seite = self.seite(test_api.ELTERN, groesse)
                if erster:  # vor dem Abruf kennt homebase keine Termine, auch nicht aus der Datei
                    seite.locator("#stand-wrap[data-stand=unbekannt]").wait_for()  # Warnsymbol, Text nur im Namen
                    self.assertIn("Stand unklar", seite.locator("#stand-knopf").get_attribute("aria-label"))
                    self.assertNotIn("Schwimmkurs", seite.locator("#inhalt").inner_text())
                seite.locator("#stand-knopf").click()
                knopf = seite.locator("#stand-abrufen")
                knopf.wait_for()
                self.ohne_seitliches_scrollen(seite, GROESSEN[groesse][0])
                echt, weiter, laeuft = abruf.google_abrufen, threading.Event(), threading.Event()

                def langsam(*args, **kwargs):
                    laeuft.set()
                    weiter.wait(10)
                    return echt(*args, **kwargs)

                with patch.object(abruf, "google_abrufen", side_effect=langsam):
                    knopf.click()
                    self.assertTrue(laeuft.wait(10))
                    gesperrt = seite.locator("#stand-info").get_by_role("button", name="Wird abgerufen …")
                    gesperrt.wait_for()
                    self.assertTrue(gesperrt.is_disabled())
                    self.assertEqual(gesperrt.get_attribute("aria-busy"), "true")
                    self.assertIn("wird gelesen", seite.locator("#stand-abrufen-status").inner_text())  # Ladezustand als Text
                    weiter.set()
                    seite.locator("#stand-abrufen:not([aria-busy])").wait_for()  # Abruf beendet, Knopf wieder frei
                status = seite.locator("#stand-abrufen-status")
                self.assertRegex(status.inner_text(), r"^Kalender abgerufen um \d\d:\d\d Uhr")
                self.assertTrue(seite.locator("#stand-info").is_visible())  # Ergebnis bleibt sichtbar
                self.assertFalse(seite.locator("#stand-abrufen").is_disabled())
                seite.get_by_text("Schwimmkurs").first.wait_for()  # Daten neu geladen, ohne Seite zu laden
                self.ohne_seitliches_scrollen(seite, GROESSEN[groesse][0])
                # Zweiter Klick innerhalb einer Minute: verständliche Meldung statt Abruf.
                seite.locator("#stand-abrufen").click()
                seite.locator("#stand-abrufen-status").get_by_text("gerade erst abgerufen").wait_for()
                self.assertIn("Bitte in", status.inner_text())
                self.assertEqual(self.fehler, [])

    def test_knopf_ist_nach_abmeldung_waehrend_des_abrufs_wieder_frei(self):
        # Review PR #10: Endet die Sitzung während des Abrufs, darf der Knopf nicht gesperrt bleiben.
        seite = self.seite(test_api.ELTERN, "pc")
        seite.locator("#stand-knopf").click()
        echt, weiter, laeuft = abruf.google_abrufen, threading.Event(), threading.Event()

        def langsam(*args, **kwargs):
            laeuft.set()
            weiter.wait(10)
            return echt(*args, **kwargs)

        with patch.object(abruf, "google_abrufen", side_effect=langsam):
            seite.locator("#stand-abrufen").click()
            self.assertTrue(laeuft.wait(10))
            seite.locator("#stand-info").get_by_role("button", name="Wird abgerufen …").wait_for()
            ansicht_oeffnen(seite, "#/profil")
            seite.get_by_role("button", name="Abmelden").click()
            seite.get_by_label("Zugangscode").wait_for()
            weiter.set()
        seite.get_by_label("Zugangscode").fill(test_api.CODES[test_api.ELTERN])
        seite.get_by_role("button", name="Anmelden").click()
        seite.locator("#stand-knopf").wait_for()
        seite.locator("#stand-knopf").click()
        knopf = seite.locator("#stand-abrufen")
        self.assertEqual(knopf.inner_text(), "Kalender abrufen")
        self.assertTrue(knopf.is_enabled())
        self.assertIsNone(knopf.get_attribute("aria-busy"))
        self.assertEqual(seite.locator("#stand-abrufen-status").inner_text(), "")

    def test_escape_schliesst_den_datenstand_bei_tastaturbedienung(self):
        # Review PR #10 (Codex, Runde 2): Sichtbarkeit und aria-expanded müssen zusammen gesteuert werden.
        for groesse in ("handy", "pc"):
            with self.subTest(groesse=groesse):
                seite = self.seite(test_api.ELTERN, groesse)
                seite.mouse.move(2, 600)
                knopf, info = seite.locator("#stand-knopf"), seite.locator("#stand-info")
                knopf.focus()
                seite.keyboard.press("Enter")
                self.assertEqual(knopf.get_attribute("aria-expanded"), "true")
                self.assertTrue(info.is_visible())
                seite.keyboard.press("Tab")  # Fokus wandert zum Knopf im Fenster
                self.assertEqual(seite.evaluate("document.activeElement.id"), "stand-abrufen")
                self.assertTrue(info.is_visible())
                seite.keyboard.press("Escape")
                self.assertEqual(knopf.get_attribute("aria-expanded"), "false")
                self.assertEqual(seite.evaluate("document.activeElement.id"), "stand-knopf")
                info.wait_for(state="hidden")
                self.assertEqual(self.fehler, [])

    def test_escape_schliesst_den_datenstand_auch_unter_dem_mauszeiger(self):
        # Review PR #10 (Codex, Runde 3): Hover und Escape steuern denselben Zustand.
        seite = self.seite(test_api.ELTERN, "pc")
        knopf, info = seite.locator("#stand-knopf"), seite.locator("#stand-info")
        knopf.hover()
        info.wait_for(state="visible")
        seite.locator("#stand-abrufen").hover()  # Mauszeiger bleibt im Fenster
        seite.keyboard.press("Escape")
        info.wait_for(state="hidden")
        self.assertEqual(knopf.get_attribute("aria-expanded"), "false")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "stand-knopf")
        seite.mouse.move(2, 600)  # Verlassen und erneutes Betreten öffnet wieder
        knopf.hover()
        info.wait_for(state="visible")
        seite.mouse.move(2, 600)
        info.wait_for(state="hidden")  # Hover schließt beim Verlassen weiterhin
        self.assertEqual(self.fehler, [])

    def test_waehrend_des_abrufs_geschlossenes_fenster_bleibt_zu(self):
        # Review PR #10 (Codex, Runde 3): Das Ergebnis darf das Fenster nicht erneut öffnen.
        seite = self.seite(test_api.ELTERN, "pc")
        seite.mouse.move(2, 600)
        knopf, info = seite.locator("#stand-knopf"), seite.locator("#stand-info")
        knopf.click()
        echt, weiter, laeuft = abruf.google_abrufen, threading.Event(), threading.Event()

        def langsam(*args, **kwargs):
            laeuft.set()
            weiter.wait(10)
            return echt(*args, **kwargs)

        with patch.object(abruf, "google_abrufen", side_effect=langsam):
            seite.locator("#stand-abrufen").click()
            self.assertTrue(laeuft.wait(10))
            seite.keyboard.press("Escape")
            info.wait_for(state="hidden")
            weiter.set()
            status = seite.locator("#stand-abrufen-status")
            for _ in range(100):  # das Fenster ist zu: Text nur lesen (nicht inner_text, das den sichtbaren Text meint)
                if (status.text_content() or "").startswith("Kalender abgerufen"):
                    break
                seite.wait_for_timeout(100)
            self.assertTrue((status.text_content() or "").startswith("Kalender abgerufen"))
        seite.wait_for_timeout(300)
        self.assertTrue(info.is_hidden())
        self.assertEqual(knopf.get_attribute("aria-expanded"), "false")
        knopf.click()  # beim nächsten Öffnen steht das Ergebnis da
        self.assertIn("Kalender abgerufen um", seite.locator("#stand-abrufen-status").inner_text())

    def test_escape_waehrend_des_nachladens_bleibt_wirksam(self):
        # Review PR #10 (Codex, Runde 4): Das Neuladen der Ansicht darf den Öffnungszustand nicht ändern.
        seite = self.seite(test_api.ELTERN, "pc")
        seite.mouse.move(2, 600)
        knopf, info = seite.locator("#stand-knopf"), seite.locator("#stand-info")
        knopf.click()
        gehalten = []
        seite.route(re.compile(r"/api/(tag|woche)(\?|$)"), lambda route: gehalten.append(route))  # Antwort der Tagesansicht verzögern
        seite.locator("#stand-abrufen").click()
        seite.locator("#stand-abrufen-status").get_by_text("Kalender abgerufen um").wait_for()  # Ergebnis steht da, die Tagesansicht fehlt noch
        for _ in range(100):
            if gehalten:
                break
            seite.wait_for_timeout(50)
        self.assertTrue(gehalten)
        seite.keyboard.press("Escape")
        info.wait_for(state="hidden")
        for route in gehalten:
            route.continue_()
        seite.wait_for_timeout(500)  # Antwort kommt an, Ansicht wird neu gezeichnet
        self.assertTrue(info.is_hidden())
        self.assertEqual(knopf.get_attribute("aria-expanded"), "false")
        self.assertEqual(self.fehler, [])

    def test_hintergrund_nachladen_laesst_ein_offenes_fenster_und_den_fokus(self):
        seite = self.seite(test_api.ELTERN, "pc")
        seite.mouse.move(2, 600)
        knopf, info = seite.locator("#stand-knopf"), seite.locator("#stand-info")
        knopf.focus()
        seite.keyboard.press("Enter")
        seite.keyboard.press("Tab")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "stand-abrufen")
        seite.evaluate("route({ hintergrund: true })")
        seite.wait_for_timeout(500)
        self.assertTrue(info.is_visible())
        self.assertEqual(knopf.get_attribute("aria-expanded"), "true")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "stand-abrufen")
        self.assertEqual(self.fehler, [])

    def test_abrufzeit_in_berliner_zeit_auch_in_anderer_zeitzone(self):
        # Review PR #10 (Codex, Runde 3): Server-Zeit 07:00 Berlin, Gerät in New York (01:00).
        seite = self.seite(test_api.ELTERN, "pc", zeitzone="America/New_York")
        seite.locator("#stand-knopf").click()
        seite.locator("#stand-abrufen").click()
        seite.locator("#stand-abrufen-status").get_by_text("Kalender abgerufen um").wait_for()
        self.assertIn("Kalender abgerufen um 07:00 Uhr", seite.locator("#stand-abrufen-status").inner_text())
        # Die Zeile im Datenstand ändert sich erst, wenn die Ansicht nach dem Abruf neu geladen ist: darauf warten.
        seite.locator("#stand-info").get_by_text("aktuell · 3.12. 07:00", exact=False).first.wait_for()

    def test_abrufgrenze_nennt_die_handlung(self):
        # Review PR #10 (Codex, Runde 2): Bei beiden Grenzen (Seiten, Termine) steht im Ergebnis, was zu tun ist.
        for grenze, wert in (("MAX_SEITEN", 1), ("MAX_TERMINE", 2)):
            with self.subTest(grenze=grenze):
                self.freigeben() if self.zustand._letzter_handabruf is not None else None
                seite = self.seite(test_api.ELTERN, "handy")
                seite.locator("#stand-knopf").click()
                with patch.object(google_kalender, grenze, wert):
                    seite.locator("#stand-abrufen").click()
                    seite.locator("#stand-abrufen-status").get_by_text("mit Problemen").wait_for()
                text = seite.locator("#stand-abrufen-status").inner_text()
                self.assertIn("Stand unbekannt", text)
                self.assertIn("Abrufzeitraum verkürzen", text)
                self.assertIn("Einstellungen", text)

    def test_ein_knopf_oben_ruft_kalender_und_mensamax_ab(self):
        # Entscheidung des Nutzers vom 26.12.2026: derselbe Abrufknopf wie in Essen, daneben kurz der älteste Stand.
        for groesse in ("handy", "pc"):
            with self.subTest(groesse=groesse):
                self.freigeben() if self.zustand._letzter_handabruf is not None else None
                seite = self.seite(test_api.ELTERN, groesse)
                neu, text = seite.locator("#stand-neu"), seite.locator("#stand-text")
                laeufe, lauf = [], {"zustand": "laeuft", "nr": 7, "woche": "2026-11-30", "wochen": ["2026-11-30"], "kind": None, "meldungen": []}

                def starten(route):
                    laeufe.append(route.request.post_data_json)
                    route.fulfill(json=lauf)
                seite.route("**/api/quellen/mensamax/abrufen", starten)
                seite.route("**/api/quellen/mensamax/abruf", lambda route: route.fulfill(
                    json={**lauf, "zustand": "fehler", "ok": False, "text": "MensaMax antwortet nicht (erfunden)."}))
                self.assertGreaterEqual(neu.bounding_box()["height"], 36)
                with seite.expect_response("**/api/quellen/google/abrufen") as antwort:
                    neu.click()
                    seite.locator("#stand-text", has_text="Wird abgerufen").wait_for()
                    neu.click(force=True)  # ein zweiter Tipp startet nichts
                self.assertTrue(antwort.value.json()["ok"])
                self.assertEqual([lauf["woche"] for lauf in laeufe], ["2026-11-30"])
                # Der Kalender klappt, MensaMax nicht: Das darf oben nicht nach Erfolg aussehen.
                seite.locator("#stand-text", has_text="Abruf fehlgeschlagen").wait_for()
                self.assertEqual(seite.locator("#stand-wrap").get_attribute("data-stand"), "unbekannt")
                self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN[groesse][0])
                # Eine vergangene Woche liest nur den Kalender: Der frühere Fehler von MensaMax gehört nicht zu diesem Abruf (Review PR #92).
                self.freigeben()
                ansicht_oeffnen(seite, "#/woche/2026-11-16")
                with seite.expect_response("**/api/quellen/google/abrufen") as antwort:
                    neu.click()
                self.assertTrue(antwort.value.json()["ok"])
                seite.wait_for_function("() => !kalenderAbruf.laeuft")
                self.assertEqual(len(laeufe), 1)
                self.assertNotIn("fehlgeschlagen", text.inner_text())
                self.assertEqual(self.fehler, [])

    def test_kopf_nennt_den_aeltesten_stand(self):
        seite = self.seite(test_api.ELTERN, "pc")
        kurz = "(s) => { zustand.gezeichneteDaten = { heute: '2026-12-03' }; return standKurz(s); }"
        for stand, erwartet in (({"status": "aktuell", "aeltester": "2026-12-03T06:40:00+01:00"}, "Stand 06:40"),
                                ({"status": "aktuell", "aeltester": "2026-12-02T18:05:00+01:00"}, "Stand 2.12. 18:05"),
                                ({"status": "veraltet", "aeltester": "2026-12-02T06:40:00+01:00"}, "Veraltet: 2.12. 06:40"),
                                ({"status": "aktuell", "aeltester": None}, "Stand unklar"),
                                ({"status": "unbekannt", "aeltester": "2026-12-03T06:40:00+01:00"}, "Stand unklar")):
            with self.subTest(stand=stand):
                self.assertEqual(seite.evaluate(kurz, stand), erwartet)

    def test_kuechentablet_hat_den_knopf_wie_eltern(self):
        seite = self.seite(test_api.FAMILIE, "handy")  # Alltag wie Eltern (Entscheidung vom 07.12.2026)
        seite.locator("#stand-knopf").click()
        self.assertTrue(seite.locator("#stand-abrufen").is_visible())

    def test_einstellung_abrufzeitraum_im_profil(self):
        for groesse in ("handy", "pc"):
            with self.subTest(groesse=groesse):
                seite = self.seite(test_api.ELTERN, groesse)
                ansicht_oeffnen(seite, "#/profil/einstellungen")
                auswahl = seite.get_by_label("Kalender abrufen für den Zeitraum ab dieser Woche")
                auswahl.wait_for()
                seite.locator("form[aria-labelledby=einstellungen-titel]:not([aria-busy])").wait_for()  # Werte geladen
                self.assertEqual(auswahl.input_value(), self.zustand.einstellungen.kalender_zeitraum)
                self.assertEqual(auswahl.locator("option").all_inner_texts(),
                                 ["2 Wochen", "1 Monat", "3 Monate", "6 Monate", "12 Monate"])
                neu = "3m" if self.zustand.einstellungen.kalender_zeitraum != "3m" else "6m"
                auswahl.select_option(neu)
                seite.get_by_role("button", name="Speichern", exact=True).first.click()
                seite.get_by_text("Gespeichert.").wait_for()
                self.assertEqual(self.zustand.einstellungen.kalender_zeitraum, neu)
                self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN[groesse][0])
                self.assertEqual(self.fehler, [])


if __name__ == "__main__":
    unittest.main()
