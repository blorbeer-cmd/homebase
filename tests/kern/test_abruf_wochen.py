"""Abrufbare Wochen: laufende Woche und zwölf Wochen danach (Teil 2 der Essen-Ansicht)."""

import unittest
from datetime import date

from .app import abruf


class AbrufWochen(unittest.TestCase):
    HEUTE = date(2026, 11, 30)  # ein Montag

    def test_zwoelf_wochen_voraus_sind_abrufbar(self):
        wochen = abruf.mensamax_wochen("2026-11-30", self.HEUTE, 13)
        self.assertEqual((wochen[0], wochen[-1]), (date(2026, 11, 30), date(2027, 2, 22)))
        self.assertEqual(abruf.mensamax_wochen("2027-02-22", self.HEUTE, 1), [date(2027, 2, 22)])

    def test_dreizehn_wochen_voraus_und_mehr_als_dreizehn_wochen_werden_abgelehnt(self):
        with self.assertRaises(ValueError):
            abruf.mensamax_wochen("2027-03-01", self.HEUTE, 1)  # die dreizehnte Woche nach der laufenden
        with self.assertRaises(ValueError):
            abruf.mensamax_wochen("2026-11-30", self.HEUTE, 14)
        with self.assertRaises(ValueError):
            abruf.mensamax_wochen("2026-12-07", self.HEUTE, 13)  # die letzte Woche läge hinter der Grenze: nie stillschweigend kürzen


if __name__ == "__main__":
    unittest.main()
