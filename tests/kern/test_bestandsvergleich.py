# Neu für LunchLoop (Etappe 3): Bestandsvergleich zwischen zwei Abrufen, erfundene Daten für zwei Kinder.
"""Bestandsvergleich: bestelltes Essen weg, ganze Woche „Keine Ausgabe“, Preisänderung; kein Alarm bei eigener Abbestellung
oder unbekanntem Stand."""

import unittest
from datetime import date, timedelta

from .app import bestandsvergleich, regeln

from .hilfen import JETZT, speicher_mit_zwei_kindern

MO = date(2026, 12, 7)
SPAETER = JETZT + timedelta(hours=6)


def woche(status=regeln.NICHT_BESTELLT, preis=380, bestellt=(), hinweis=None):
    tage = []
    for i in range(7):
        tag = MO + timedelta(days=i)
        if i >= 5:
            tage.append({"datum": tag, "status": regeln.KEIN_ANGEBOT, "gericht": None, "preis_cent": None, "hinweis": None})
        else:
            s = regeln.BESTELLT if i in bestellt else status
            tage.append({"datum": tag, "status": s, "gericht": "Nudeln", "preis_cent": preis, "hinweis": hinweis})
    return tage


def keine_ausgabe():
    return [{**t, "status": regeln.KEIN_ANGEBOT, "gericht": None, "preis_cent": None,
             "hinweis": "Keine Ausgabe (Betriebsferien)" if t["datum"].weekday() < 5 else None} for t in woche()]


class BestandsvergleichTests(unittest.TestCase):
    def setUp(self):
        self.speicher, _ = speicher_mit_zwei_kindern(self)
        self.konto = self.speicher.mensamax_kennzeichen()

    def lesen(self, kind, tage, jetzt):
        self.speicher.essen_speichern(kind, tage, None, jetzt, self.konto[kind])

    def arten(self, **filter):
        return sorted((h["kind"], h["art"]) for h in self.speicher.hinweise())

    def test_erster_abruf_und_unveraenderter_stand_melden_nichts(self):
        self.lesen("anna", woche(bestellt=(0, 1)), JETZT)
        self.lesen("anna", woche(bestellt=(0, 1)), SPAETER)
        self.assertEqual(self.speicher.hinweise(), [])

    def test_bestelltes_essen_nicht_mehr_bestellt_wird_gemeldet_nur_fuer_dieses_kind(self):
        self.lesen("anna", woche(bestellt=(0, 1)), JETZT)
        self.lesen("ben", woche(bestellt=(0, 1)), JETZT)
        self.lesen("anna", woche(bestellt=(1,)), SPAETER)
        self.lesen("ben", woche(bestellt=(0, 1)), SPAETER)
        hinweise = self.speicher.hinweise()
        self.assertEqual([(h["kind"], h["art"], h["datum"]) for h in hinweise], [("anna", bestandsvergleich.NICHT_MEHR_BESTELLT, "2026-12-07")])
        self.lesen("anna", woche(bestellt=(1,)), SPAETER + timedelta(hours=1))  # derselbe Stand: nicht noch einmal
        self.assertEqual(len(self.speicher.hinweise()), 1)
        self.assertTrue(self.speicher.hinweis_quittieren(hinweise[0]["id"]))
        self.assertEqual(self.speicher.hinweise(), [])

    def test_gleiches_ereignis_nach_quittierung_wird_erneut_gemeldet(self):
        self.lesen("anna", woche(bestellt=(0,)), JETZT)
        self.lesen("anna", woche(), SPAETER)
        self.speicher.hinweis_quittieren(self.speicher.hinweise()[0]["id"])
        self.lesen("anna", woche(bestellt=(0,)), SPAETER + timedelta(hours=1))  # wieder bestellt
        self.assertEqual(self.speicher.hinweise(), [])
        self.lesen("anna", woche(), SPAETER + timedelta(hours=2))  # erneut verschwunden: neues Ereignis
        self.assertEqual(len(self.speicher.hinweise()), 1)
        self.assertEqual(len(self.speicher.hinweise(offen=False)), 1)

    def test_eigene_bestellung_erklaert_spaeter_verschwundenes_essen_nicht(self):
        self.lesen("anna", woche(), JETZT)
        self.assertIsNone(self.speicher.buchung_planen("be-1", "bestellen", [("anna", "2026-12-07", 380)], JETZT, self.konto))
        self.speicher.buchung_senden("be-1", "anna", "2026-12-07", JETZT)
        self.lesen("anna", woche(bestellt=(0,)), JETZT)  # Nachlesen in derselben Sekunde
        self.lesen("anna", woche(), SPAETER)  # später ohne eigenes Zutun verschwunden
        self.assertEqual([h["art"] for h in self.speicher.hinweise()], [bestandsvergleich.NICHT_MEHR_BESTELLT])

    def test_eigene_abbestellung_ist_kein_alarm(self):
        self.lesen("anna", woche(bestellt=(0, 1)), JETZT)
        self.assertIsNone(self.speicher.buchung_planen("ab-1", "abbestellen", [("anna", "2026-12-07", 380)], JETZT, self.konto))
        self.speicher.buchung_senden("ab-1", "anna", "2026-12-07", JETZT + timedelta(hours=1))
        self.lesen("anna", woche(bestellt=(1,)), SPAETER)
        self.assertEqual(self.speicher.hinweise(), [])

    def test_unbekannter_stand_wird_nicht_verglichen(self):
        self.lesen("anna", woche(bestellt=(0,)), JETZT)
        self.lesen("anna", [{"datum": MO + timedelta(days=i), "status": None, "hinweis": "nicht erreichbar"} for i in range(7)], SPAETER)
        self.lesen("anna", woche(bestellt=(0,)), SPAETER + timedelta(hours=1))
        self.assertEqual(self.speicher.hinweise(), [])

    def test_ganze_woche_keine_ausgabe_wird_gemeldet_einzelner_tag_nicht(self):
        self.lesen("anna", woche(), JETZT)
        einzeln = woche()
        einzeln[2] = {**einzeln[2], "status": regeln.KEIN_ANGEBOT, "gericht": None, "preis_cent": None, "hinweis": "Keine Ausgabe (Feiertag)"}
        self.lesen("anna", einzeln, SPAETER)
        self.assertEqual(self.speicher.hinweise(), [])
        self.lesen("anna", keine_ausgabe(), SPAETER + timedelta(hours=1))
        self.assertEqual(self.arten(), [("anna", bestandsvergleich.KEINE_AUSGABE_WOCHE)])

    def test_unbekannter_vorbestand_loest_keine_wochenwarnung_aus(self):
        self.lesen("anna", keine_ausgabe(), JETZT)
        self.lesen("anna", woche(status=None), SPAETER)  # fehlgeschlagener Abruf: Stand unbekannt
        self.lesen("anna", keine_ausgabe(), SPAETER + timedelta(hours=1))  # unverändert wieder gelesen
        self.assertEqual(self.speicher.hinweise(), [])

    def test_preisaenderung_wird_gemeldet(self):
        self.lesen("ben", woche(preis=380), JETZT)
        self.lesen("ben", woche(preis=420), SPAETER)
        hinweise = self.speicher.hinweise()
        self.assertEqual({h["art"] for h in hinweise}, {bestandsvergleich.PREIS})
        self.assertEqual(len(hinweise), 5)
        self.assertIn("3,80 € → 4,20 €", hinweise[0]["text"])

    def test_anderes_konto_wird_nicht_mit_dem_alten_verglichen(self):
        from .hilfen import MensaMaxKonto, kind_speichern
        self.lesen("anna", woche(bestellt=(0,)), JETZT)
        kind_speichern(self.speicher, "anna", "Anna", MensaMaxKonto("anna", "Testprojekt", "Kita-Sonnenschein", "anna-neu"))
        self.konto = self.speicher.mensamax_kennzeichen()
        self.lesen("anna", woche(), SPAETER)
        self.assertEqual(self.speicher.hinweise(), [])


if __name__ == "__main__":
    unittest.main()
