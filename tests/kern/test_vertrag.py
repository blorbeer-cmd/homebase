# Neu in Paket 2: Vertragstests für den Speicher der App (docs/bestellkern-abgleich.md, Abschnitt 5.2).
"""Die Speicherklasse der App bietet jede Methode an, die der Kern nutzt, mit denselben Parametern wie in schnittstellen.py."""

import inspect
import unittest

from .app import Ablage, Speicher, schnittstellen
from .hilfen import ANNA, JETZT, speicher_mit_zwei_kindern


def methoden(protokoll) -> dict:
    return {name: wert for name, wert in vars(protokoll).items() if callable(wert) and not name.startswith("_")}


class SpeicherVertrag(unittest.TestCase):
    def test_jede_methode_des_vertrags_gibt_es_mit_denselben_parametern(self):
        vertrag = {**methoden(schnittstellen.Speicher), **methoden(schnittstellen.SimSpeicher)}
        self.assertIn("buchung_senden", vertrag)
        for name, soll in vertrag.items():
            with self.subTest(methode=name):
                ist = getattr(Speicher, name, None)
                self.assertTrue(callable(ist), f"{name} fehlt im Speicher der App")
                self.assertEqual(list(inspect.signature(ist).parameters), list(inspect.signature(soll).parameters))

    def test_anmeldespeicher_fuer_tests_liest_und_kennt_fehlende_kennwoerter(self):
        ablage = Ablage({ANNA.geheimnis: "kennwort-anna"})
        self.assertEqual(ablage.lesen(ANNA.geheimnis), "kennwort-anna")
        self.assertIsNone(ablage.lesen("mensamax/" + "0" * 64))

    def test_eine_transaktion_ist_verschachtelt_nutzbar_und_rollt_gemeinsam_zurueck(self):
        # Review PR #38: geprüft wird genau, was innen geschrieben wurde; ein vorzeitiges Speichern ließe den Test scheitern.
        speicher, _ = speicher_mit_zwei_kindern(self)
        ergebnis = {"aktion": "bestellen", "gebucht": [], "nicht_gebucht": [], "unklar": [], "summe_cent": 0}
        with self.assertRaises(RuntimeError):
            with speicher.eine_transaktion():
                speicher.bestellanfrage_speichern("auftrag-aussen", ergebnis, JETZT)
                with speicher.eine_transaktion():
                    speicher.bestellanfrage_speichern("auftrag-innen", ergebnis, JETZT)
                raise RuntimeError("Abbruch")
        self.assertIsNone(speicher.bestellanfrage_laden("auftrag-innen"))
        self.assertIsNone(speicher.bestellanfrage_laden("auftrag-aussen"))
        with speicher.eine_transaktion():  # Gegenprobe: ohne Fehler bleibt beides gespeichert
            with speicher.eine_transaktion():
                speicher.bestellanfrage_speichern("auftrag-innen", ergebnis, JETZT)
        self.assertIsNotNone(speicher.bestellanfrage_laden("auftrag-innen"))

if __name__ == "__main__":
    unittest.main()
