"""Lesen und Schreiben gegen das Google-Testkonto (docs/google-testkonto.md). Nur erfundene Daten.

Läuft nur, wenn HOMEBASE_GOOGLE_TEST_ZUGANG, HOMEBASE_GOOGLE_TEST_KALENDER und HOMEBASE_GOOGLE_TEST_KONTO gesetzt
sind (CI-Ablauf „Google-Testkonto“). Jeder Lauf legt seine Termine selbst an und räumt nur markierte Termine auf.
"""

import os
import sys
import unittest
from datetime import date, datetime, timedelta

from homebase import abruf, regeln
from homebase.quellen import google_kalender, konfiguration

from . import google_test as gt

UMGEBUNG = ("HOMEBASE_GOOGLE_TEST_ZUGANG", "HOMEBASE_GOOGLE_TEST_KALENDER", "HOMEBASE_GOOGLE_TEST_KONTO")
EMAILS = {"anna@example.org": "anna", "ben@example.org": "ben", "mama@example.org": "mama"}


@unittest.skipUnless(all(os.environ.get(n) for n in UMGEBUNG), "Google-Testkonto nicht eingerichtet")
class GoogleTestkonto(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        zugang = google_kalender.Zugang.aus_text(os.environ["HOMEBASE_GOOGLE_TEST_ZUGANG"])
        cls.token = google_kalender.zugriffstoken(zugang)
        cls.kal = gt.Testkalender(cls.token, os.environ["HOMEBASE_GOOGLE_TEST_KALENDER"], os.environ["HOMEBASE_GOOGLE_TEST_KONTO"])
        cls.kal.pruefen()  # Schutzregel 1: sonst bricht der ganze Lauf ohne Schreiben ab
        cls.kal.aufraeumen()  # Reste abgebrochener Läufe (nur markierte Termine)
        heute = regeln.lokal(datetime.now(regeln.ZEITZONE)).date()
        cls.von, cls.bis = google_kalender.zeitraum(heute)
        cls.dienstag = cls.von + timedelta(days=8)  # Dienstag der nächsten Woche, sicher im Abrufzeitraum

    @classmethod
    def tearDownClass(cls):
        cls.kal.aufraeumen()

    def lesen_wie_im_abruf(self):
        """Genau der Lesecode des Familienbetriebs (homebase/quellen/google_kalender.py)."""
        kal = konfiguration.GoogleKalender("familie", self.kal.kalender_id, "standard")
        roh = google_kalender.termine_lesen(kal, self.token, self.von, self.bis)
        return google_kalender.umwandeln(roh, "familie", EMAILS, self.von, self.bis)

    def test_lesen_ungewoehnlicher_termine(self):
        d = self.dienstag
        normal = self.kal.anlegen({"summary": "Schwimmkurs (erfunden)", "start": gt.zeitpunkt(d, 15), "end": gt.zeitpunkt(d, 16),
                                   "attendees": [{"email": "anna@example.org", "responseStatus": "accepted"},
                                                 {"email": "mama@example.org", "responseStatus": "declined"}]})
        privat = self.kal.anlegen({"summary": "Privat (erfunden)", "visibility": "private",
                                   "start": gt.zeitpunkt(d, 9), "end": gt.zeitpunkt(d, 10)})
        frei = self.kal.anlegen({"summary": "Erinnerung (erfunden)", "transparency": "transparent",
                                 "start": gt.zeitpunkt(d, 11), "end": gt.zeitpunkt(d, 11, 30)})
        ganztags = self.kal.anlegen({"summary": "Ausflug (erfunden)", "start": {"date": d.isoformat()},
                                     "end": {"date": (d + timedelta(days=3)).isoformat()}})
        serie = self.kal.anlegen({"summary": "Turnen (erfunden)", "start": gt.zeitpunkt(self.von + timedelta(days=7), 17),
                                  "end": gt.zeitpunkt(self.von + timedelta(days=7), 18),
                                  "recurrence": ["RRULE:FREQ=DAILY;COUNT=5"],
                                  "attendees": [{"email": "ben@example.org"}]})
        instanzen = self.kal.instanzen(serie["id"])
        self.assertEqual(len(instanzen), 5)
        self.kal.absagen(instanzen[2]["id"])  # eine Ausnahme in der Serie

        for _ in range(2):  # wiederholtes Lesen liefert dasselbe
            termine, uebersprungen = self.lesen_wie_im_abruf()
            self.assertEqual(uebersprungen, 0)
            nach_titel = {}
            for t in termine:
                nach_titel.setdefault(t["titel"], []).append(t)
            (schwimmen,) = nach_titel["Schwimmkurs (erfunden)"]
            self.assertEqual((schwimmen["teilnehmer"], schwimmen["abgesagt"]), (["anna"], ["mama"]))
            self.assertEqual(datetime.fromisoformat(schwimmen["start"]).hour, 15)
            self.assertTrue([t for t in termine if t["vertraulich"]], "privater Termin fehlt")
            self.assertFalse(nach_titel["Erinnerung (erfunden)"][0]["beschaeftigt"])
            self.assertEqual([t["datum"] for t in nach_titel["Ausflug (erfunden)"]],
                             [(d + timedelta(days=i)).isoformat() for i in range(3)])
            turnen = nach_titel["Turnen (erfunden)"]
            self.assertEqual(len(turnen), 4)  # fünf Termine, einer abgesagt
            self.assertTrue(all(t["teilnehmer"] == ["ben"] for t in turnen))
        for t in (normal, privat, frei, ganztags, serie):
            self.assertTrue(gt.markiert(self.kal.lesen(t["id"])))

    def roh_lesen(self):
        kal = konfiguration.GoogleKalender("familie", self.kal.kalender_id, "standard")
        roh = google_kalender.termine_lesen(kal, self.token, self.von, self.bis)
        return kal, roh

    def test_abgesagtes_serienvorkommen_entfaellt(self):
        """PR #11: ein abgesagtes Vorkommen kommt als "Entfällt" mit Titel, ohne als Termin zu zählen (Lesecode wie im Abruf)."""
        start = self.von + timedelta(days=14)  # Montag der übernächsten Woche, im Standardzeitraum
        offen = self.kal.anlegen({"summary": "Chor (erfunden)", "start": gt.zeitpunkt(start, 15), "end": gt.zeitpunkt(start, 16),
                                  "recurrence": ["RRULE:FREQ=DAILY;COUNT=3"]})
        privat = self.kal.anlegen({"summary": "Arzt (erfunden)", "visibility": "private",
                                   "start": gt.zeitpunkt(start, 9), "end": gt.zeitpunkt(start, 10),
                                   "recurrence": ["RRULE:FREQ=DAILY;COUNT=2"]})
        einzeln = self.kal.anlegen({"summary": "Nur einmal (erfunden)", "start": gt.zeitpunkt(start, 12),
                                    "end": gt.zeitpunkt(start, 13), "recurrence": ["RRULE:FREQ=DAILY;COUNT=1"]})
        abgesagt = {}
        for name, serie, nr in (("chor", offen, 1), ("arzt", privat, 0), ("einzeln", einzeln, 0)):
            instanz = self.kal.instanzen(serie["id"])[nr]
            abgesagt[name] = (instanz["id"], serie["id"])
            self.kal.absagen(instanz["id"])

        for _ in range(2):  # wiederholtes Lesen liefert dasselbe
            kal, roh = self.roh_lesen()
            ids = {e.get("id"): e for e in roh}
            # Was Google für abgesagte Vorkommen tatsächlich liefert (Felder, nicht Inhalte), im Protokoll des Laufs:
            for name, (instanz_id, serie_id) in abgesagt.items():
                e = ids.get(instanz_id)
                felder = sorted(e) if e else None
                print(f"[Google liefert für abgesagtes Vorkommen '{name}'] Felder: {felder}; "
                      f"summary={'ja' if e and e.get('summary') else 'nein'}, "
                      f"visibility={(e or {}).get('visibility', 'fehlt')}, recurringEventId={'ja' if e and e.get('recurringEventId') else 'nein'}, "
                      f"originalStartTime={sorted((e or {}).get('originalStartTime') or {})}", file=sys.stderr)
            termine, _ = self.lesen_wie_im_abruf()
            self.assertEqual(len([t for t in termine if t["titel"] == "Chor (erfunden)"]), 2)  # drei, einer abgesagt
            entfaellt = abruf.abgesagte_vorkommen_lesen(kal, self.token, roh, self.von, self.bis, google_kalender.API_URL,
                                                        [google_kalender.MAX_SERIENABFRAGEN])
            nach_datum = {(v["datum"], v["start"]): v for v in entfaellt}
            chor = nach_datum.get(((start + timedelta(days=1)).isoformat(), "15:00"))
            self.assertIsNotNone(chor, f"abgesagtes Chor-Vorkommen fehlt; geliefert: {sorted(nach_datum)}")
            self.assertEqual(chor["titel"], "Chor (erfunden)")
            self.assertFalse(chor["vertraulich"])
            arzt = nach_datum.get((start.isoformat(), "09:00"))
            self.assertIsNotNone(arzt, f"abgesagtes Arzt-Vorkommen fehlt; geliefert: {sorted(nach_datum)}")
            self.assertTrue(arzt["vertraulich"], "privates Vorkommen muss vertraulich bleiben")
            # Eine Serie mit nur einem Vorkommen: der Titel kommt nur über events.get der Serie. Bleibt er aus, gilt
            # "Termin" und vertraulich; ein falscher Titel oder ein Termin in der Terminliste wäre ein Fehler.
            einzelnes = nach_datum.get((start.isoformat(), "12:00"))
            if einzelnes is not None:
                if einzelnes["titel"] == "Termin":
                    self.assertTrue(einzelnes["vertraulich"], "ohne bekannten Titel muss das Vorkommen vertraulich sein")
                else:
                    self.assertEqual(einzelnes["titel"], "Nur einmal (erfunden)")
            print(f"[Ergebnis] Vorkommen einer Serie mit nur einem Termin: "
                  f"{'nicht geliefert' if einzelnes is None else repr(einzelnes['titel'])}", file=sys.stderr)
            # Abgesagte Vorkommen sind nie Termine. Die Kennung in "entfaellt" trägt den Zusatz "-x"; verglichen wird
            # deshalb die normale Terminkennung derselben Google-Instanz (wie umwandeln_mit_wochen sie bildet).
            termin_ids = {t["id"] for t in termine}
            for name, (instanz_id, _) in abgesagt.items():
                self.assertNotIn(google_kalender._kennung("familie", instanz_id), termin_ids,
                                 f"abgesagtes Vorkommen '{name}' steht zugleich in der Terminliste")
            for v in entfaellt:
                self.assertNotIn(v["id"], termin_ids)

    def test_umplanen_und_erneut_lesen(self):
        d = self.dienstag + timedelta(days=1)
        t = self.kal.anlegen({"summary": "Elterngespräch (erfunden)", "start": gt.zeitpunkt(d, 8), "end": gt.zeitpunkt(d, 9)})
        verschoben = self.kal.aendern(t["id"], {"start": gt.zeitpunkt(d, 14), "end": gt.zeitpunkt(d, 15)})
        self.assertEqual(verschoben["id"], t["id"])
        # Nach jeder Änderung erneut lesen, wie später im Betrieb: Erfolg nur, wenn Google den neuen Stand zeigt.
        for _ in range(2):
            termine, _ = self.lesen_wie_im_abruf()
            (gefunden,) = [x for x in termine if x["titel"] == "Elterngespräch (erfunden)"]
            self.assertEqual(datetime.fromisoformat(gefunden["start"]).hour, 14)
        self.kal.absagen(t["id"])
        self.kal.absagen(t["id"])  # wiederholtes Absagen ist folgenlos
        termine, _ = self.lesen_wie_im_abruf()
        self.assertFalse([x for x in termine if x["titel"] == "Elterngespräch (erfunden)"])

    def test_fremde_kalender_bleiben_unberuehrt(self):
        falsch = gt.Testkalender(self.token, "primary", os.environ["HOMEBASE_GOOGLE_TEST_KONTO"])
        with self.assertRaises(gt.TestkontoFehler):
            falsch.pruefen()
        with self.assertRaises(gt.TestkontoFehler):
            falsch.anlegen({"summary": "darf nie entstehen"})

    def test_kalenderliste_wie_in_den_einstellungen(self):
        liste = google_kalender.kalenderliste(self.token)
        self.assertIn(self.kal.kalender_id, [k["google_id"] for k in liste])
        self.assertTrue(liste[0]["primaer"])


if __name__ == "__main__":
    unittest.main()
