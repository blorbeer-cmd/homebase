"""Die Aufteilung der Tests auf parallele CI-Läufe (tests/teilen.py) lässt keinen Test aus und doppelt keinen."""
import contextlib
import io
import unittest

from tests import teilen


class Aufteilung(unittest.TestCase):
    def test_jeder_test_laeuft_in_genau_einem_teil(self):
        alle = list(range(797))
        for anzahl in (1, 2, 3, 4):
            teile = [teilen.teil(alle, nummer, anzahl) for nummer in range(1, anzahl + 1)]
            self.assertEqual(sorted(sum(teile, [])), alle, anzahl)
            self.assertLessEqual(max(map(len, teile)) - min(map(len, teile)), 1, anzahl)

    def test_reihenfolge_bleibt_erhalten(self):
        self.assertEqual(teilen.teil(list("abcdefg"), 2, 3), ["b", "e"])

    def test_unbekannter_teil_ist_ein_fehler(self):
        for nummer, anzahl in ((0, 3), (4, 3), (1, 0)):
            with self.assertRaises(ValueError):
                teilen.teil([1, 2], nummer, anzahl)

    def test_falscher_aufruf_meldet_sich_verstaendlich(self):
        for argumente in ([], ["1"], ["x", "3"], ["4", "3"]):
            with self.subTest(argumente=argumente), contextlib.redirect_stderr(io.StringIO()) as meldung:
                self.assertEqual(teilen.main(argumente), 2)
                self.assertIn("Aufruf: python -m tests.teilen", meldung.getvalue())
