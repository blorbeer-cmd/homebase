# Neu in Paket 2: Grenzen des gemeinsamen Bestellkerns.
"""Der Kern importiert nichts aus der App, nur die Standardbibliothek und (beim Lesen) Playwright; Angaben der App sind gesetzt."""

import ast
import re
import sys
import unittest
from pathlib import Path

from .app import KERN_ORDNER, app, kern

WURZEL = Path(__file__).resolve().parents[2]
ERLAUBT = set(sys.stdlib_module_names) | {"playwright"}


class Grenzen(unittest.TestCase):
    def dateien(self):
        dateien = sorted((WURZEL / KERN_ORDNER).glob("*.py"))
        self.assertGreater(len(dateien), 10)
        return dateien

    def test_kern_importiert_nur_standardbibliothek_playwright_und_sich_selbst(self):
        for datei in self.dateien():
            baum = ast.parse(datei.read_text(encoding="utf-8"))
            for knoten in ast.walk(baum):
                with self.subTest(datei=datei.name, zeile=getattr(knoten, "lineno", None)):
                    if isinstance(knoten, ast.Import):
                        for name in knoten.names:
                            self.assertIn(name.name.split(".")[0], ERLAUBT)
                    elif isinstance(knoten, ast.ImportFrom):
                        if knoten.level == 0:
                            self.assertIn((knoten.module or "").split(".")[0], ERLAUBT | {"__future__"})
                        else:
                            self.assertEqual(knoten.level, 1, "nur Module im Kernordner selbst")

    def test_kern_liegt_ohne_unterordner_und_nur_mit_erwarteten_dateien_vor(self):
        ordner = WURZEL / KERN_ORDNER
        andere = sorted(p.name for p in ordner.iterdir() if p.name != "__pycache__" and p.suffix not in (".py", ".md") and p.name not in ("VERSION", "LICENSE"))
        self.assertEqual(andere, [])

    def test_version_hat_die_form_x_y_z_und_steht_in_den_aenderungen(self):
        self.assertRegex(kern.VERSION, r"^\d+\.\d+\.\d+$")
        aenderungen = (WURZEL / KERN_ORDNER / "AENDERUNGEN.md").read_text(encoding="utf-8")
        self.assertRegex(aenderungen, rf"(?m)^## {re.escape(kern.VERSION)}\b")

    def test_angaben_der_app_sind_gesetzt_und_lassen_sich_nicht_mehr_aendern(self):
        angaben = app.angaben()
        self.assertTrue(angaben.name and angaben.einrichtung and angaben.kennwort_fehlt and angaben.installieren)
        app.setzen(angaben)  # dieselben Werte: erlaubt
        with self.assertRaises(RuntimeError):
            app.setzen(app.Angaben(**{**angaben.__dict__, "name": "Andere App"}))
        self.assertEqual(app.angaben(), angaben)

    def test_texte_des_kerns_nennen_den_namen_der_app(self):
        from .app import buchungen, mensamax  # noqa: F401 - geladen nach dem Setzen der Angaben
        self.assertIn(app.angaben().name, mensamax.FRIST_NEIN)
        self.assertEqual(mensamax.KENNWORT_FEHLT, app.angaben().kennwort_fehlt)


if __name__ == "__main__":
    unittest.main()
