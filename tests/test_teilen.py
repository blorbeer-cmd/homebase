"""Die Aufteilung der Tests auf parallele CI-Läufe (tests/teilen.py) lässt keinen Test aus und doppelt keinen."""
import collections
import contextlib
import io
import subprocess
import sys
import unittest
from unittest.mock import patch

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
        for argumente in ([], ["1"], ["x", "3"], ["4", "3"], ["4", "3", "3"], ["1", "3", "0"], ["1", "3", "3", "tests.test_teilen", "x"]):
            with self.subTest(argumente=argumente), contextlib.redirect_stderr(io.StringIO()) as meldung:
                self.assertEqual(teilen.main(argumente), 2)
                self.assertIn("Aufruf: python -m tests.teilen", meldung.getvalue())

    def test_unterteile_enthalten_genau_die_tests_des_teils(self):
        alle = list(range(797))
        for nummer in (1, 2, 3):
            stuecke = [teilen.teil(alle, *unter) for unter in teilen.unterteile(nummer, 3, 3)]
            self.assertEqual(sorted(sum(stuecke, [])), teilen.teil(alle, nummer, 3))

    def test_ein_fehlgeschlagener_prozess_macht_den_ganzen_teil_rot(self):
        echt = subprocess.Popen
        for enden, erwartet in (((0, 0, 0), 0), ((0, 1, 0), 1), ((0, 0, -9), 1)):
            offen = list(enden)

            def starten(befehl, **optionen):
                ende = offen.pop(0)
                code = f"print('Ausgabe {befehl[3]}', flush=True); import os; os.kill(os.getpid(), 9) if {ende} < 0 else os._exit({ende})"
                return echt([sys.executable, "-c", code], **optionen)

            ausgabe = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
            with self.subTest(enden=enden), patch.object(teilen.subprocess, "Popen", starten), contextlib.redirect_stdout(ausgabe):
                self.assertEqual(teilen.main(["2", "3", "3"]), erwartet)
                ausgabe.flush()
                text = ausgabe.buffer.getvalue().decode()
                for nummer in (2, 5, 8):
                    self.assertIn(f"Ausgabe {nummer}", text)

    def test_abbruch_zeigt_die_ausgaben_und_beendet_alle_prozesse(self):
        echt, gestartet = subprocess.Popen, []

        def starten(befehl, **optionen):
            optionen["stdout"].write(f"Ausgabe {len(gestartet) + 1}\n".encode())
            optionen["stdout"].flush()
            prozess = echt([sys.executable, "-c", "import time; time.sleep(60)"], **optionen)
            warten = prozess.wait

            def abbruch():
                prozess.wait = warten
                raise KeyboardInterrupt

            if not gestartet:
                prozess.wait = abbruch
            gestartet.append(prozess)
            return prozess

        ausgabe = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with patch.object(teilen.subprocess, "Popen", starten), contextlib.redirect_stdout(ausgabe):
            with self.assertRaises(KeyboardInterrupt):
                teilen.main(["2", "3", "3"])
            ausgabe.flush()
        self.assertEqual(ausgabe.buffer.getvalue().decode().split("\n")[:3], ["Ausgabe 1", "Ausgabe 2", "Ausgabe 3"])
        self.assertTrue(all(prozess.poll() is not None for prozess in gestartet))

    def test_kein_test_wird_zweimal_gefunden(self):
        """Eine Testklasse, die ein anderes Testmodul mit ``from … import`` holt, findet unittest dort noch einmal."""
        namen = [test.id() for test in teilen.einzeltests(unittest.defaultTestLoader.discover("tests", top_level_dir="."))]
        self.assertEqual(sorted(name for name, anzahl in collections.Counter(namen).items() if anzahl > 1), [])

    def test_mit_modul_zaehlen_nur_dessen_tests(self):
        ausgabe = io.StringIO()
        with contextlib.redirect_stdout(ausgabe), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(teilen.main(["1", "1", "1", "tests.test_feste_beispiele_gibt_es_nicht"]), 1)  # unbekanntes Modul: rot, nie leer grün
        self.assertIn("1 von 1 Tests", ausgabe.getvalue())
