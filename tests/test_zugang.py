"""Gemeinsamer Eltern-Code: ändern, als Hash speichern, nach Neustart prüfen, Rechte und Fehlerfälle."""

import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from homebase import daten, server, zugang
from homebase.ansicht import ELTERN, FAMILIE
from tests.test_api import CODES, ServerTest

NEU = "neuer-eltern-code-42"


class MitDatenordner(ServerTest):
    def setUp(self):
        self._ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self._ordner.cleanup)
        self.ordner = Path(self._ordner.name)
        self.daten = daten.laden()
        self.zustand = self.neuer_zustand()
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        warten = patch.object(server.zeit, "sleep", lambda _: None)  # Wartezeit bei Fehlversuchen überspringen
        warten.start()
        self.addCleanup(warten.stop)

    def neuer_zustand(self):
        return server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], self.ordner, iterationen=1000)

    def aendern(self, keks, aktuell, neu, kopf=None):
        return self.anfrage("PUT", "/api/zugangscode", {"aktuell": aktuell, "neu": neu}, keks=keks, kopf=kopf)

    def anmeldung_status(self, code):
        antwort, _ = self.anfrage("POST", "/api/anmelden", {"code": code})
        return antwort.status


class CodeAendern(MitDatenordner):
    def test_aendern_speichert_nur_hash_und_gilt_sofort_und_nach_neustart(self):
        eigene = self.anmelden(ELTERN)
        andere = self.anmelden(ELTERN)
        familie = self.anmelden(FAMILIE)
        antwort, inhalt = self.aendern(eigene, CODES[ELTERN], NEU)
        self.assertEqual(antwort.status, 200, inhalt)
        self.assertTrue(json.loads(inhalt)["geaendert"])

        datei = (self.ordner / zugang.DATEI).read_text(encoding="utf-8")
        self.assertNotIn(NEU, datei)
        self.assertNotIn(CODES[ELTERN], datei)
        self.assertEqual(set(json.loads(datei)), {ELTERN})
        self.assertEqual(json.loads(datei)[ELTERN]["verfahren"], "pbkdf2_sha256")

        # Eigene Sitzung bleibt, andere Eltern-Geräte sind abgemeldet, Familienbildschirm bleibt.
        self.assertEqual(self.anfrage("GET", "/api/tag", keks=eigene)[0].status, 200)
        self.assertEqual(self.anfrage("GET", "/api/tag", keks=andere)[0].status, 401)
        self.assertEqual(self.anfrage("GET", "/api/tag", keks=familie)[0].status, 200)

        self.assertEqual(self.anmeldung_status(CODES[ELTERN]), 401)
        self.assertEqual(self.anmeldung_status(NEU), 200)
        self.assertEqual(self.anmeldung_status(CODES[FAMILIE]), 200)

        neu_gestartet = self.neuer_zustand()
        self.assertIsNotNone(neu_gestartet.anmelden(NEU, "127.0.0.2"))
        self.assertIsNone(neu_gestartet.anmelden(CODES[ELTERN], "127.0.0.2"))
        self.assertEqual(neu_gestartet.rolle(neu_gestartet.anmelden(CODES[FAMILIE], "127.0.0.2")), FAMILIE)

    def test_falscher_bisheriger_code_wird_abgelehnt_und_zaehlt_als_fehlversuch(self):
        keks = self.anmelden(ELTERN)
        for _ in range(server.FEHLVERSUCHE_LIMIT):
            antwort, _ = self.aendern(keks, "falsch-falsch", NEU)
            self.assertEqual(antwort.status, 403)
        antwort, _ = self.aendern(keks, CODES[ELTERN], NEU)
        self.assertEqual(antwort.status, 429)
        self.assertFalse((self.ordner / zugang.DATEI).exists())

    def test_ungueltige_neue_codes(self):
        keks = self.anmelden(ELTERN)
        faelle = {"zu kurz": "kurz", "zu lang": "x" * 201, "gleich": CODES[ELTERN], "Familiencode": CODES[FAMILIE]}
        for name, neu in faelle.items():
            with self.subTest(fall=name):
                antwort, _ = self.aendern(keks, CODES[ELTERN], neu)
                self.assertEqual(antwort.status, 400)
        for koerper in ({"aktuell": CODES[ELTERN]}, {"aktuell": CODES[ELTERN], "neu": 12345678},
                        {"aktuell": CODES[ELTERN], "neu": NEU, "rolle": FAMILIE}, []):
            with self.subTest(koerper=koerper):
                antwort, _ = self.anfrage("PUT", "/api/zugangscode", koerper, keks=keks)
                self.assertEqual(antwort.status, 400)
        self.assertFalse((self.ordner / zugang.DATEI).exists())
        self.assertEqual(self.anmeldung_status(CODES[ELTERN]), 200)

    def test_rechte_pruefen_server(self):
        self.assertEqual(self.aendern(None, CODES[ELTERN], NEU)[0].status, 401)
        familie = self.anmelden(FAMILIE)
        self.assertEqual(self.aendern(familie, CODES[ELTERN], NEU)[0].status, 403)
        self.assertEqual(self.anfrage("GET", "/api/zugangscode", keks=familie)[0].status, 403)
        eltern = self.anmelden(ELTERN)
        fremd = self.aendern(eltern, CODES[ELTERN], NEU, kopf={"Origin": "https://fremde-seite.example"})
        self.assertEqual(fremd[0].status, 403)
        self.assertEqual(self.anmeldung_status(CODES[ELTERN]), 200)

    def test_schreibfehler_laesst_bisherigen_code_gelten(self):
        keks = self.anmelden(ELTERN)
        with patch.object(zugang, "speichern", side_effect=OSError("voll")):
            antwort, inhalt = self.aendern(keks, CODES[ELTERN], NEU)
        self.assertEqual(antwort.status, 500)
        self.assertIn("bisherige gilt weiter", inhalt)
        self.assertEqual(self.anmeldung_status(CODES[ELTERN]), 200)
        self.assertEqual(self.anmeldung_status(NEU), 401)

    def test_wiederholtes_aendern_mit_altem_code_scheitert(self):
        keks = self.anmelden(ELTERN)
        self.assertEqual(self.aendern(keks, CODES[ELTERN], NEU)[0].status, 200)
        self.assertEqual(self.aendern(keks, CODES[ELTERN], NEU)[0].status, 403)
        self.assertEqual(self.anmeldung_status(NEU), 200)


class OhneDatenordner(ServerTest):
    def test_aendern_ist_abgeschaltet(self):
        keks = self.anmelden(ELTERN)
        _, inhalt = self.anfrage("GET", "/api/zugangscode", keks=keks)
        self.assertEqual(json.loads(inhalt), {"aenderbar": False, "geaendert": None})
        antwort, _ = self.anfrage("PUT", "/api/zugangscode", {"aktuell": CODES[ELTERN], "neu": NEU}, keks=keks)
        self.assertEqual(antwort.status, 409)


class Startpruefung(unittest.TestCase):
    def test_beschaedigte_datei_oder_fehlender_ordner_verhindert_start(self):
        d = daten.laden()
        with tempfile.TemporaryDirectory() as ordner:
            for inhalt in ("kein json", json.dumps({ELTERN: {"verfahren": "md5", "salz": "00", "hash": "00"}})):
                with self.subTest(inhalt=inhalt):
                    (Path(ordner) / zugang.DATEI).write_text(inhalt, encoding="utf-8")
                    with self.assertRaises(zugang.ZugangFehler):
                        server.Zustand(d, dict(CODES), None, ordner)
            umgebung = {"HOMEBASE_CODE_ELTERN": CODES[ELTERN], "HOMEBASE_CODE_FAMILIE": CODES[FAMILIE],
                        "HOMEBASE_DATENORDNER": ordner}
            meldung = io.StringIO()
            with patch.dict(os.environ, umgebung, clear=True), patch.object(server, "erzeugen") as erzeugen, redirect_stderr(meldung):
                self.assertEqual(server.main(), 2)
                erzeugen.assert_not_called()
            self.assertIn("homebase startet nicht", meldung.getvalue())
        with self.assertRaises(zugang.ZugangFehler):
            server.Zustand(d, dict(CODES), None, Path(ordner) / "fehlt")

    def test_hash_ist_gesalzen(self):
        a, b = zugang.hash_erzeugen(NEU, 1000), zugang.hash_erzeugen(NEU, 1000)
        self.assertNotEqual(a["hash"], b["hash"])
        self.assertTrue(zugang.Pruefer(eintrag=a).passt(NEU))
        self.assertFalse(zugang.Pruefer(eintrag=a).passt(NEU + "x"))


if __name__ == "__main__":
    unittest.main()


class AnmeldungWaehrendCodewechsel(MitDatenordner):
    """Review PR #5: Eine mit dem alten Code geprüfte Anmeldung bekommt nach dem Codewechsel keine Sitzung mehr."""

    def test_geprueft_vor_dem_wechsel_angelegt_danach(self):
        z = self.zustand
        geprueft, weiter = threading.Event(), threading.Event()
        alter_pruefer = z.pruefer[ELTERN]
        echte_pruefung = alter_pruefer.passt

        def langsam(code):
            ergebnis = echte_pruefung(code)
            if ergebnis:
                geprueft.set()
                weiter.wait(5)  # Codewechsel passiert genau jetzt
            return ergebnis

        alter_pruefer.passt = langsam
        ergebnis = []
        faden = threading.Thread(target=lambda: ergebnis.append(z.anmelden(CODES[ELTERN], "10.0.0.9")))
        faden.start()
        self.assertTrue(geprueft.wait(5))
        alter_pruefer.passt = echte_pruefung
        token = z.anmelden(CODES[ELTERN], "10.0.0.8")
        status, _ = z.eltern_code_aendern(token, CODES[ELTERN], NEU, "10.0.0.8")
        self.assertEqual(status, 200)
        weiter.set()
        faden.join(5)
        self.assertEqual(ergebnis, [None])
        self.assertEqual([r for r, _ in z.sitzungen.values()], [ELTERN])  # nur die Sitzung, die den Code geändert hat
