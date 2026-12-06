"""Betrieb auf dem Home-Lab-Server (ADR 0007, Schritt 6): Zugangsdaten auf eigenem Datenträger, Google-Einrichtung ohne
Browser auf dem Server, geplante Abrufe. Nur erfundene Daten und Simulatoren."""
from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from homebase import abruf, einrichten, geheim, regeln, speicher as speicher_modul, zeitplan
from homebase.quellen import google_kalender

from .test_quellen import GoogleSimulator, familie_roh

Z = regeln.ZEITZONE


# ---------------------------------------------------------------- Zugangsdaten auf eigenem Datenträger
@unittest.skipIf(os.name == "nt", "Dateiablage gibt es nur außerhalb von Windows")
class EigenerDatentraeger(unittest.TestCase):
    def setUp(self):
        basis = tempfile.TemporaryDirectory()
        self.addCleanup(basis.cleanup)
        self.geheim_ordner = Path(basis.name) / "geheim"
        self.daten_ordner = Path(basis.name) / "daten"
        self.geheim_ordner.mkdir(mode=0o700)
        self.daten_ordner.mkdir()
        self.umgebung = {"HOMEBASE_SERVER": "ein", "HOMEBASE_GEHEIMORDNER": str(self.geheim_ordner),
                         "HOMEBASE_DATENORDNER": str(self.daten_ordner)}

    def standard(self, **zusatz):
        with patch.dict(os.environ, {**self.umgebung, **zusatz}):
            return geheim.standard()

    def test_ohne_server_betrieb_reicht_ein_ordner(self):
        self.assertIsInstance(self.standard(HOMEBASE_SERVER=""), geheim.Ordner)

    def test_nur_ein_ordner_ist_kein_datentraeger(self):
        with self.assertRaisesRegex(geheim.GeheimFehler, "kein eingehängter Datenträger"):
            self.standard()

    def test_eingehaengt_aber_derselbe_datentraeger_wie_der_datenordner(self):
        with patch.object(geheim.os.path, "ismount", lambda p: Path(p) == self.geheim_ordner):
            with self.assertRaisesRegex(geheim.GeheimFehler, "demselben Datenträger"):
                self.standard()

    def test_eigener_datentraeger_wird_angenommen(self):
        echt_stat = Path.stat

        def stat(pfad, *a, **k):
            ergebnis = echt_stat(pfad, *a, **k)
            if pfad == self.geheim_ordner:
                return os.stat_result((*ergebnis[:2], ergebnis.st_dev + 1, *ergebnis[3:]))
            return ergebnis

        with patch.object(geheim.os.path, "ismount", lambda p: Path(p) == self.geheim_ordner), \
                patch.object(Path, "stat", stat):
            self.assertIsInstance(self.standard(), geheim.Ordner)

    def test_fehlender_ordner_und_fehlende_angaben(self):
        with self.assertRaisesRegex(geheim.GeheimFehler, "fehlt"):
            self.standard(HOMEBASE_GEHEIMORDNER=str(self.geheim_ordner / "nicht-da"))
        with self.assertRaisesRegex(geheim.GeheimFehler, "braucht HOMEBASE_GEHEIMORDNER"):
            self.standard(HOMEBASE_GEHEIMORDNER="")
        with self.assertRaisesRegex(geheim.GeheimFehler, "'ein' oder 'aus'"):
            self.standard(HOMEBASE_SERVER="ja")

    def test_abruf_bricht_ohne_datentraeger_verstaendlich_ab(self):
        datei = self.daten_ordner / "familie.json"
        datei.write_text(json.dumps(familie_roh()), encoding="utf-8")
        fehler = io.StringIO()
        with patch.dict(os.environ, {**self.umgebung, "HOMEBASE_DATEN": str(datei)}), redirect_stderr(fehler):
            self.assertEqual(abruf.main(["google"]), 2)
        self.assertIn("kein eingehängter Datenträger", fehler.getvalue())


# ---------------------------------------------------------------- Google-Einrichtung mit eingefügter Adresse
class GoogleEinfuegen(unittest.TestCase):
    def setUp(self):
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        self.geheim = geheim.Speicherintern()

    def einrichten(self, antwort):
        """antwort(adresse) liefert, was die Person aus der Adresszeile einfügt."""
        ausgabe = io.StringIO()

        def oeffnen(_):
            raise AssertionError("Auf dem Server wird kein Browser geöffnet")

        def eingabe(_frage):
            adresse = ausgabe.getvalue().split("\n")[1]
            return antwort(adresse)

        with redirect_stdout(ausgabe):
            einrichten.google_einrichten("id", "geheim", "standard", self.geheim, oeffnen, einfuegen=True, eingabe=eingabe,
                                         auth_url=self.sim.basis + "/auth", token_url=self.sim.basis + "/token")
        return ausgabe.getvalue()

    @staticmethod
    def rueckleitung(adresse, **ueberschreiben):
        werte = urllib.parse.parse_qs(urllib.parse.urlsplit(adresse).query)
        ziel = werte["redirect_uri"][0]
        abfrage = {"state": werte["state"][0], "code": "guter-code", "scope": " ".join(google_kalender.SCOPES), **ueberschreiben}
        return ziel + "?" + urllib.parse.urlencode({k: v for k, v in abfrage.items() if v is not None})

    def test_eingefuegte_adresse_speichert_den_zugang(self):
        text = self.einrichten(lambda a: "  " + self.rueckleitung(a) + "  ")
        self.assertIn("Seite nicht erreichbar", text)
        zugang = google_kalender.Zugang.aus_text(self.geheim.lesen("google/standard"))
        self.assertEqual(zugang.refresh_token, "erneuern")
        token = [a for a in self.sim.anfragen if a[0] == "POST"][0]
        self.assertEqual(token[2]["redirect_uri"], ["http://127.0.0.1:8799/"])  # dieselbe Rückleitung wie bei Google

    def test_falsche_oder_fremde_adresse_speichert_nichts(self):
        faelle = {
            "state": lambda a: self.rueckleitung(a, state="fremd"),
            "abgelehnt": lambda a: self.rueckleitung(a, code=None, error="access_denied"),
            "kein Code": lambda a: self.rueckleitung(a, code=None),
            "nicht die erwartete Adresse": lambda a: self.rueckleitung(a).replace("127.0.0.1", "angreifer.example"),
            "nicht die erwartete Adresse ": lambda a: self.rueckleitung(a).replace(":8799", ":8800"),
            "nicht die erwartete Adresse  ": lambda a: "irgendwas",
        }
        for erwartet, antwort in faelle.items():
            with self.subTest(erwartet=erwartet.strip()):
                muster = {"abgelehnt": "abgelehnt", "kein Code": "keinen Code"}.get(erwartet, erwartet.strip())
                with self.assertRaisesRegex(google_kalender.KalenderFehler, muster):
                    self.einrichten(antwort)
                self.assertIsNone(self.geheim.lesen("google/standard"))
        self.assertEqual([a for a in self.sim.anfragen if a[0] == "POST"], [])  # nie ein Code eingelöst


# ---------------------------------------------------------------- Zeitplan
def berlin(tag, stunde, minute=0):
    return datetime(2026, 12, tag, stunde, minute, tzinfo=Z)


class ZeitplanRechnung(unittest.TestCase):
    def test_mensamax_zeiten(self):
        self.assertEqual(zeitplan.naechste_mensamax_zeit(berlin(7, 5, 59)), berlin(7, 6))
        self.assertEqual(zeitplan.naechste_mensamax_zeit(berlin(7, 6)), berlin(7, 14))
        self.assertEqual(zeitplan.naechste_mensamax_zeit(berlin(7, 14, 1)), berlin(8, 6))
        self.assertEqual(zeitplan.letzte_mensamax_zeit(berlin(7, 5)), berlin(6, 14))
        self.assertEqual(zeitplan.letzte_mensamax_zeit(berlin(7, 13, 59)), berlin(7, 6))

    def test_utc_eingabe_zaehlt_in_berliner_zeit(self):
        utc = datetime(2026, 12, 7, 5, 30, tzinfo=regeln.ZEITZONE).astimezone(__import__("datetime").timezone.utc)
        self.assertEqual(zeitplan.naechste_mensamax_zeit(utc), berlin(7, 6))

    def test_nachholen_nur_ohne_abruf_seit_der_letzten_zeit(self):
        jetzt = berlin(7, 9)
        self.assertTrue(zeitplan.mensamax_nachholen([], jetzt))
        alt = {"quelle": "mensamax", "zeit": berlin(6, 14, 5).isoformat()}
        neu = {"quelle": "mensamax", "zeit": berlin(7, 6, 2).isoformat()}
        google = {"quelle": "google", "zeit": berlin(7, 8).isoformat()}
        self.assertTrue(zeitplan.mensamax_nachholen([google, alt], jetzt))
        self.assertFalse(zeitplan.mensamax_nachholen([google, neu, alt], jetzt))
        self.assertTrue(zeitplan.mensamax_nachholen([{"quelle": "mensamax", "zeit": "kaputt"}], jetzt))

    def test_plan_google_alle_zehn_minuten_und_wiederholen_bei_belegter_sperre(self):
        plan = zeitplan.Plan(berlin(7, 9), mensamax_sofort=False)
        self.assertEqual(plan.faellig(berlin(7, 9)), ["google"])
        plan.erledigt("google", berlin(7, 9), belegt=False)
        self.assertEqual(plan.faellig(berlin(7, 9, 9)), [])
        self.assertEqual(plan.faellig(berlin(7, 9, 10)), ["google"])
        plan.erledigt("google", berlin(7, 9, 10), belegt=True)
        self.assertEqual(plan.google, berlin(7, 9, 11))
        self.assertEqual(plan.mensamax, berlin(7, 14))
        self.assertEqual(plan.faellig(berlin(7, 14)), ["google", "mensamax"])
        plan.erledigt("mensamax", berlin(7, 14, 3), belegt=False)
        self.assertEqual(plan.mensamax, berlin(8, 6))


class ZeitplanPuls(unittest.TestCase):
    def test_gesund_nur_mit_frischem_puls(self):
        with tempfile.TemporaryDirectory() as ordner:
            puls = Path(ordner) / "puls"
            self.assertFalse(zeitplan.gesund(puls))
            zeitplan.puls_setzen(puls)
            self.assertTrue(zeitplan.gesund(puls))
            self.assertFalse(zeitplan.gesund(puls, jetzt=puls.stat().st_mtime + zeitplan.PULS_GRENZE + 1))


class ZeitplanDienst(unittest.TestCase):
    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        datei = Path(ordner.name) / "familie.json"
        datei.write_text(json.dumps(familie_roh()), encoding="utf-8")
        self.ordner = Path(ordner.name)
        muster = patch.dict(os.environ, {"HOMEBASE_QUELLEN": "echt", "HOMEBASE_DATEN": str(datei),
                                         "HOMEBASE_DATENORDNER": ordner.name})
        muster.start()
        self.addCleanup(muster.stop)

    def starten(self, uhrzeiten, ergebnisse=None, protokoll=()):
        """Lässt den Dienst laufen, bis alle Uhrzeiten verbraucht sind. Gibt die ausgeführten Abrufe zurück."""
        ende = threading.Event()
        zeiten = list(uhrzeiten)
        aufrufe = []
        ergebnisse = list(ergebnisse or [])

        def uhr():
            if len(zeiten) > 1:
                return zeiten.pop(0)
            ende.set()
            return zeiten[0]

        def ausfuehren(was):
            aufrufe.append((was, regeln.lokal(zeiten[0]).strftime("%d. %H:%M")))
            return ergebnisse.pop(0) if ergebnisse else 0

        with patch.object(zeitplan, "protokoll_lesen", lambda: list(protokoll)), patch.object(ende, "wait", lambda t: None), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(zeitplan.main([], uhr=uhr, ende=ende, ausfuehren=ausfuehren), 0)
        return aufrufe

    def test_start_holt_den_verpassten_mensamax_abruf_nach(self):
        # Neustart um 9 Uhr ohne MensaMax-Abruf seit 6 Uhr: sofort Google und MensaMax.
        t = berlin(7, 9)
        aufrufe = self.starten([t, t, t, t, t, t])
        self.assertEqual([a[0] for a in aufrufe], ["google", "mensamax"])

    def test_ohne_verpassten_lauf_nur_google_und_belegt_heisst_gleich_nochmal(self):
        schon = [{"quelle": "mensamax", "zeit": berlin(7, 6, 1).isoformat()}]
        zeiten = [berlin(7, 9)] * 4 + [berlin(7, 9, 1)] * 3
        aufrufe = self.starten(zeiten, ergebnisse=[zeitplan.BELEGT, 0], protokoll=schon)
        self.assertEqual(aufrufe, [("google", "07. 09:00"), ("google", "07. 09:01")])

    def test_dienst_startet_nicht_im_beispielbetrieb(self):
        with patch.dict(os.environ, {"HOMEBASE_QUELLEN": "beispiel"}), redirect_stderr(io.StringIO()) as fehler:
            self.assertEqual(zeitplan.main([]), 2)
        self.assertIn("nur im Lesebetrieb", fehler.getvalue())

    def test_belegte_sperre_ergibt_eigenen_rueckgabewert(self):
        speicher_modul.Speicher(self.ordner, familie_roh(), echt=True)
        with patch.dict(os.environ, {"HOMEBASE_GEHEIMORDNER": str(self.ordner)}):
            with abruf.allein(self.ordner), redirect_stderr(io.StringIO()):
                if os.name == "nt":
                    self.skipTest("Windows sperrt innerhalb desselben Prozesses anders")
                self.assertEqual(zeitplan.lauf("google"), zeitplan.BELEGT)


if __name__ == "__main__":
    unittest.main()
