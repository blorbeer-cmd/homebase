# Herkunft: homebase tests/test_planen.py @ c6956083eb4034806f3462d0a48732bf44a184a1 (Simulator und ansicht.bestellen), sinngemäß
"""MensaMax-Simulator: Bestätigung nur nach erneutem Lesen, wiederholte Ausführung bucht nie doppelt."""

import unittest
from datetime import date, datetime, timedelta, timezone

from .app import regeln
from .app import sim as mensamax_sim, vorschau as ansicht

from .hilfen import JETZT, speicher_mit_zwei_kindern

MONTAG, DIENSTAG = date(2026, 12, 7), date(2026, 12, 8)
EINST = regeln.Einstellungen()


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.speicher, _ = speicher_mit_zwei_kindern(self)
        self.sim = mensamax_sim.Simulator(self.speicher)

    def daten(self, sim=None):
        sim = sim or {}
        d = self.speicher.daten()
        d["essen"]["eintraege"] = [{"kind": k, "datum": t, "status": "bestellt" if (k, t) in self.bestellt else "nicht_bestellt",
                                    "abruf_fehler": False, **sim.get((k, t), {})} for k in ("anna", "ben") for t in (MONTAG, DIENSTAG)]
        return d

    bestellt = {("anna", MONTAG), ("ben", MONTAG)}  # nach dem Senden gelesen

    def test_bestaetigung_nur_nach_erneutem_lesen(self):
        ergebnis = ansicht.bestellen(self.speicher, self.sim, self.speicher.daten(), [("anna", MONTAG)], "sim-1", JETZT, EINST,
                                     nur=frozenset({("anna", "2026-12-07")}))
        # Der Simulator speichert nur seine Buchung; ohne gelesenen Stand „bestellt“ gilt nichts als gebucht.
        self.assertEqual(ergebnis["gebucht"], [])

    def test_lesen_zeigt_bestaetigt_abgelehnt_und_unklar(self):
        d = self.daten({("anna", DIENSTAG): {"sim": "abgelehnt"}, ("ben", DIENSTAG): {"sim": "keine_antwort"}})
        self.assertEqual(self.sim.lesen(d, "anna", MONTAG)["bestaetigt"], True)
        abgelehnt = self.sim.lesen(d, "anna", DIENSTAG)
        self.assertEqual((abgelehnt["bestaetigt"], "abgelehnt" in abgelehnt["grund"]), (False, True))
        self.assertIsNone(self.sim.lesen(d, "ben", DIENSTAG)["bestaetigt"])  # keine Antwort heißt unklar, nie gebucht
        self.assertFalse(self.sim.lesen(d, "ben", DIENSTAG, "abbestellen")["bestaetigt"] is True)

    def test_wiederholte_buchung_aendert_nichts(self):
        d = self.speicher.daten()
        for _ in range(2):
            self.sim.bestellen(d, "anna", MONTAG, "sim-1", JETZT)
        with self.speicher._verbindung() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_bestellungen").fetchone()[0], 1)
        self.sim.abbestellen(d, "anna", MONTAG, "sim-2", JETZT)
        self.sim.abbestellen(d, "anna", MONTAG, "sim-2", JETZT)
        with self.speicher._verbindung() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_bestellungen").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_abbestellt").fetchone()[0], 1)

    def test_bestellen_und_abbestellen_rundlauf_mit_gelesenem_stand(self):
        """Frischer, bestellbarer Stand: Der Simulator bucht, das erneute Lesen zeigt es, Wiederholung bucht nie doppelt."""
        ziel = date(2026, 12, 28)
        for kind in ("anna", "ben"):
            tage = [{"datum": ziel + timedelta(days=i), "status": regeln.NICHT_BESTELLT, "gericht": "Nudeln", "preis_cent": 380,
                     "hinweis": None} for i in range(2)]
            self.speicher.essen_speichern(kind, tage, None, JETZT, self.speicher.mensamax_kennzeichen()[kind])
        nur = frozenset({("anna", "2026-12-28")})
        for _ in range(2):
            ergebnis = ansicht.bestellen(self.speicher, self.sim, self.speicher.daten(), [("anna", ziel)], "sim-r", JETZT, EINST, nur=nur)
        self.assertEqual(ergebnis["gebucht"], [])  # zweiter Lauf: schon bestellt, nichts erneut gesendet
        eintraege = {(e["kind"], e["datum"]): e["status"] for e in self.speicher.daten()["essen"]["eintraege"]}
        self.assertEqual(eintraege[("anna", ziel)], regeln.BESTELLT)
        self.assertEqual(eintraege[("ben", ziel)], regeln.NICHT_BESTELLT)  # anderes Kind unberührt
        with self.speicher._verbindung() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_bestellungen").fetchone()[0], 1)
        ab = ansicht.bestellen(self.speicher, self.sim, self.speicher.daten(), [("anna", ziel)], "sim-a", JETZT, EINST, "abbestellen", nur)
        self.assertEqual(len(ab["gebucht"]), 1)
        wieder = ansicht.bestellen(self.speicher, self.sim, self.speicher.daten(), [("anna", ziel)], "sim-w", JETZT, EINST, nur=nur)
        self.assertEqual(len(wieder["gebucht"]), 1)  # nach bestätigter Abbestellung wieder bestellbar

    def test_erster_lauf_meldet_gebucht(self):
        ziel = date(2026, 12, 28)
        self.speicher.essen_speichern("anna", [{"datum": ziel, "status": regeln.NICHT_BESTELLT, "gericht": "Nudeln", "preis_cent": 380,
                                                "hinweis": None}], None, JETZT, self.speicher.mensamax_kennzeichen()["anna"])
        ergebnis = ansicht.bestellen(self.speicher, self.sim, self.speicher.daten(), [("anna", ziel)], "sim-1", JETZT, EINST,
                                     nur=frozenset({("anna", "2026-12-28")}))
        self.assertEqual([(g["kind"], g["datum"]) for g in ergebnis["gebucht"]], [("anna", "2026-12-28")])

    def test_ungeklaertes_senden_macht_den_alten_stand_unbekannt(self):
        ziel = date(2026, 12, 28)
        konto = self.speicher.mensamax_kennzeichen()
        self.speicher.essen_speichern("anna", [{"datum": ziel, "status": regeln.NICHT_BESTELLT, "gericht": "Nudeln", "preis_cent": 380,
                                                "hinweis": None}], None, JETZT, konto["anna"])
        self.assertIsNone(self.speicher.buchung_planen("u-1", "bestellen", [("anna", ziel.isoformat(), 380)], JETZT, konto))
        spaeter = JETZT + timedelta(minutes=5)
        self.speicher.buchung_senden("u-1", "anna", ziel.isoformat(), spaeter)
        self.speicher.buchung_setzen("u-1", "anna", ziel.isoformat(), "unklar", "Speichern gescheitert", spaeter)
        eintrag = self.speicher.daten()["essen"]["eintraege"][0]
        self.assertEqual(regeln.essensstatus(eintrag, spaeter, EINST), regeln.UNBEKANNT)  # nie „nicht bestellt“
        self.speicher.essen_speichern("anna", [{"datum": ziel, "status": regeln.BESTELLT, "gericht": "Nudeln", "preis_cent": 380,
                                                "hinweis": None}], None, spaeter + timedelta(minutes=1), konto["anna"])
        eintrag = self.speicher.daten()["essen"]["eintraege"][0]
        self.assertEqual(regeln.essensstatus(eintrag, spaeter + timedelta(minutes=1), EINST), regeln.BESTELLT)  # späterer Abruf gilt

    def test_simulierte_sendung_ohne_antwort_macht_den_stand_unbekannt(self):
        ziel = date(2026, 12, 28)
        konto = self.speicher.mensamax_kennzeichen()
        self.speicher.essen_speichern("anna", [{"datum": ziel, "status": regeln.NICHT_BESTELLT, "gericht": "Nudeln", "preis_cent": 380,
                                                "hinweis": None, "sim": "keine_antwort"}], None, JETZT, konto["anna"])
        daten = self.speicher.daten()
        daten["essen"]["eintraege"][0]["sim"] = "keine_antwort"  # so gibt der Simulator „keine Antwort“ vor
        self.sim.bestellen(daten, "anna", ziel, "sim-k", JETZT + timedelta(minutes=1))
        ergebnis = ansicht.bestellen(self.speicher, self.sim, daten, [("anna", ziel)], "sim-k2", JETZT + timedelta(minutes=1), EINST,
                                     nur=frozenset({("anna", "2026-12-28")}))
        self.assertEqual(ergebnis["gebucht"], [])
        neu = self.speicher.daten()
        self.assertEqual(regeln.essensstatus(neu["essen"]["eintraege"][0], JETZT + timedelta(minutes=2), EINST), regeln.UNBEKANNT)
        vorschau = ansicht.bestell_vorschau(neu, [("anna", ziel)], JETZT + timedelta(minutes=2), EINST, "bestellen")
        self.assertEqual(vorschau["anzahl"], 0)  # keine erneute Bestellung angeboten

    def test_ungeklaertes_senden_in_der_doppelten_herbststunde(self):
        """Abruf 02:55+02:00 liegt zeitlich vor dem Senden 02:05+01:00, obwohl die Wanduhr später zeigt."""
        ziel = date(2026, 10, 26)
        konto = self.speicher.mensamax_kennzeichen()
        abruf = datetime(2026, 10, 25, 2, 55, tzinfo=timezone(timedelta(hours=2)))
        senden = datetime(2026, 10, 25, 2, 5, tzinfo=timezone(timedelta(hours=1)))
        self.speicher.essen_speichern("anna", [{"datum": ziel, "status": regeln.NICHT_BESTELLT, "gericht": "Nudeln", "preis_cent": 380,
                                                "hinweis": None}], None, abruf, konto["anna"])
        self.assertIsNone(self.speicher.buchung_planen("h-1", "bestellen", [("anna", ziel.isoformat(), 380)], senden, konto))
        self.speicher.buchung_senden("h-1", "anna", ziel.isoformat(), senden)
        eintrag = self.speicher.daten()["essen"]["eintraege"][0]
        self.assertEqual(regeln.essensstatus(eintrag, senden + timedelta(minutes=1), EINST), regeln.UNBEKANNT)


if __name__ == "__main__":
    unittest.main()
