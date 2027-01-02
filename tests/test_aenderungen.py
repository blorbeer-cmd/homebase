"""„Changelog“ im Profil (homebase/aenderungen.py) aus CHANGELOG.md."""

import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from homebase import aenderungen
from homebase.ansicht import ELTERN, FAMILIE

from . import test_api, test_oberflaeche

WURZEL = Path(__file__).parent.parent


class Lesen(unittest.TestCase):
    def test_eintraege_fuer_alle_und_technisch_je_tag(self):
        text = ("# Änderungen\n\nVorwort\n\n### Technisch\n\n- Zählt nicht\n\n## 02.01.2027\n\n- Erster Satz\n  geht weiter.\n  ([#2](https://example.org/2))\n\n"
                "### Technisch\n\n- Umbau. ([#2](https://example.org/2))\n\n## 01.01.2027\n\n### Technisch\n\n- Nur Tests. ([#1](https://example.org/1))\n\n"
                "## 31.12.2026\n\n## Davor\n\n- Zählt nicht\n")
        self.assertEqual(aenderungen.lesen(text), [
            {"datum": "2027-01-02", "eintraege": ["Erster Satz geht weiter."], "technisch": ["Umbau. (#2)"]},
            {"datum": "2027-01-01", "eintraege": [], "technisch": ["Nur Tests. (#1)"]}])

    def test_alte_eintraege_bleiben_erreichbar(self):
        """Codex-Review PR #111: Eine Grenze nach Tagen ließ ältere Einträge aus „Frühere Änderungen“ verschwinden."""
        anfang = date(2027, 6, 30)
        text = "".join(f"## {anfang - timedelta(days=n):%d.%m.%Y}\n\n" + ("### Technisch\n\n" if n % 2 else "") + f"- Eintrag {n}\n\n" for n in range(400))
        tage = aenderungen.lesen(text)
        self.assertEqual([(t["eintraege"] + t["technisch"])[0] for t in tage], [f"Eintrag {n}" for n in range(400)])

    def test_echte_datei_haelt_die_form_ein(self):
        """Ein falsch geschriebener Eintrag fiele sonst erst in der App auf."""
        text = aenderungen.DATEI.read_text(encoding="utf-8")
        kopf = [z for z in text.splitlines() if z.startswith("## ")]
        self.assertLessEqual({z for z in text.splitlines() if z.startswith("###")}, {aenderungen.TECHNISCH})
        tage = aenderungen.lesen(text)
        self.assertEqual(len(tage), len(kopf) - 1, "Jede Überschrift außer „Davor“ ist ein Datum (TT.MM.JJJJ) mit Einträgen")
        daten = [t["datum"] for t in tage]
        self.assertEqual(daten, sorted(set(daten), reverse=True), "neuester Tag oben, jeder Tag einmal")
        for eintrag in (e for t in tage for e in t["eintraege"] + t["technisch"]):
            self.assertNotRegex(eintrag, r"[\[\]`*]|https?:", "nur einfacher Text, PR-Nummer als ([#N](…))")

    def test_datei_kommt_ins_image(self):
        self.assertIn("COPY CHANGELOG.md /app/CHANGELOG.md", (WURZEL / "Dockerfile").read_text(encoding="utf-8"))
        self.assertIn("!CHANGELOG.md", (WURZEL / ".dockerignore").read_text(encoding="utf-8").splitlines())


class Api(test_api.ServerTest):
    def test_nur_angemeldet_und_fuer_jeden_zugang(self):
        self.assertEqual(self.anfrage("GET", "/api/aenderungen")[0].status, 401)
        for rolle in (ELTERN, FAMILIE):
            antwort, inhalt = self.anfrage("GET", "/api/aenderungen", keks=self.anmelden(rolle))
            self.assertEqual((antwort.status, json.loads(inhalt)["tage"]), (200, aenderungen.laden()))

    def test_fehlende_datei_ist_ein_verstaendlicher_fehler(self):
        with patch.object(aenderungen, "DATEI", WURZEL / "gibt-es-nicht.md"):
            antwort, inhalt = self.anfrage("GET", "/api/aenderungen", keks=self.anmelden(ELTERN))
        self.assertEqual((antwort.status, json.loads(inhalt)["fehler"]), (503, "Die Änderungen sind gerade nicht lesbar."))


@unittest.skipUnless(test_oberflaeche.sync_playwright or test_oberflaeche.PFLICHT, "Playwright nicht installiert")
class Browser(unittest.TestCase):
    setUpClass = classmethod(test_oberflaeche.OberflaecheA6.setUpClass.__func__)
    tearDownClass = classmethod(test_oberflaeche.OberflaecheA6.tearDownClass.__func__)
    seite = test_oberflaeche.OberflaecheA6.seite

    def test_fruehere_eingeklappt_und_technisches_nur_mit_haken(self):
        tage = [{"datum": "2027-01-03", "eintraege": [], "technisch": ["Nur Tests geändert. (#3)"]},
                {"datum": "2027-01-02", "eintraege": ["Neuer Knopf."], "technisch": ["Umbau. (#2)"]},
                {"datum": "2027-01-01", "eintraege": ["Älterer Eintrag."], "technisch": []}]
        self.enterContext(patch.object(aenderungen, "laden", lambda: tage))
        for rolle, breite, hoehe, schema in ((ELTERN, 320, 640, "dark"), (FAMILIE, 1280, 800, "light")):
            with self.subTest(rolle=rolle):
                seite = self.seite(rolle, breite, hoehe, schema)
                seite.goto(self.basis + ("/#/profil/changelog" if rolle == ELTERN else "/#/profil"))  # Küchentablet: eine Seite für alles
                karte = seite.get_by_role("region", name="Changelog")
                karte.get_by_text("Neuer Knopf.").wait_for()
                self.assertEqual(karte.get_by_text("Technisch", exact=True).count(), 0)
                self.assertEqual(karte.get_by_text("3. Januar 2027").count(), 0, "ein Tag nur mit Technischem fehlt ohne Schalter")
                aelter = karte.get_by_text("Älterer Eintrag.")
                self.assertFalse(aelter.is_visible())
                karte.get_by_text("Frühere Änderungen").click()
                aelter.wait_for()
                karte.get_by_role("switch", name="Technische Änderungen anzeigen").check()
                karte.get_by_text("Nur Tests geändert. (#3)").wait_for()
                self.assertTrue(karte.get_by_text("Umbau. (#2)").is_visible(), "Aufgeklapptes bleibt offen")
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                karte.get_by_role("switch", name="Technische Änderungen anzeigen").uncheck()
                self.assertEqual(karte.get_by_text("Umbau. (#2)").count(), 0)


if __name__ == "__main__":
    unittest.main()
