"""scripts/kern_abgleich.py --neuere: Ein Fund (Exitcode 3) ist von einer ausgefallenen Prüfung (Exitcode 1) unterscheidbar.

Der wöchentliche Ablauf `.github/workflows/kern-neuere.yml` wertet genau diese Exitcodes aus. Nur lokale Git-Repos, kein Netz.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
SKRIPT = WURZEL / "scripts" / "kern_abgleich.py"


def git(ordner: Path, *argumente: str) -> None:
    subprocess.run(["git", "-C", str(ordner), "-c", "user.name=Test", "-c", "user.email=test@example.org", *argumente],
                   check=True, capture_output=True)


class Neuere(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        git(self.tmp, "init", "-q")
        git(self.tmp, "commit", "-q", "--allow-empty", "-m", "start")

    def neuere(self, quelle: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SKRIPT), "--neuere", "--quelle", str(quelle)], capture_output=True, text=True)

    def test_kein_neuerer_tag_ist_null(self):
        git(self.tmp, "tag", "kern-v1.0.0")
        git(self.tmp, "tag", "v9.9.9")  # App-Release-Tags zählen nicht
        ergebnis = self.neuere(self.tmp)
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertIn("Kein neuerer Kern", ergebnis.stdout)

    def test_neuerer_tag_ist_drei_mit_meldung(self):
        git(self.tmp, "tag", "kern-v99.0.0")
        ergebnis = self.neuere(self.tmp)
        self.assertEqual(ergebnis.returncode, 3, ergebnis.stderr)
        self.assertIn("Neuere Kern-Stände in LunchLoop", ergebnis.stdout)
        self.assertIn("kern-v99.0.0", ergebnis.stdout)

    def test_nicht_lesbare_quelle_ist_eins_ohne_fundmeldung(self):
        ergebnis = self.neuere(self.tmp / "fehlt")
        self.assertEqual(ergebnis.returncode, 1)
        self.assertIn("FEHLER", ergebnis.stderr)
        self.assertNotIn("Neuere Kern-Stände", ergebnis.stdout + ergebnis.stderr)


if __name__ == "__main__":
    unittest.main()
