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
import warnings
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from homebase import abruf, einrichten, geheim, regeln, server, speicher as speicher_modul, zeitplan
from homebase.quellen import google_kalender

from .test_api import CODES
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


# ---------------------------------------------------------------- Startregel für echte Daten im Netz
@unittest.skipIf(os.name == "nt", "Server-Betrieb gibt es nur außerhalb von Windows")
class Startregel(unittest.TestCase):
    """Statt „echte Daten nur auf localhost“: auf dem Server nur mit HOMEBASE_SERVER, Proxy, persönlichen Codes, eigenem Datenträger."""

    def setUp(self):
        basis = tempfile.TemporaryDirectory()
        self.addCleanup(basis.cleanup)
        self.geheim_ordner = Path(basis.name) / "geheim"
        self.geheim_ordner.mkdir(mode=0o700)
        daten_ordner = Path(basis.name) / "daten"
        daten_ordner.mkdir()
        datei = daten_ordner / "familie.json"
        datei.write_text(json.dumps(familie_roh()), encoding="utf-8")
        self.umgebung = {
            "HOMEBASE_QUELLEN": "echt", "HOMEBASE_DATEN": str(datei), "HOMEBASE_DATENORDNER": str(daten_ordner),
            "HOMEBASE_HOST": "0.0.0.0", "HOMEBASE_SERVER": "ein", "HOMEBASE_PROXY": "172.18.0.0/16",
            "HOMEBASE_GEHEIMORDNER": str(self.geheim_ordner), "HOMEBASE_CODE_FAMILIE": CODES["familie"],
            "HOMEBASE_CODE_PERSONEN": json.dumps({"mama": "mama-code-123", "papa": "papa-code-123"}),
        }

    def eigener_datentraeger(self):
        """Simuliert eine eingehängte eigene Platte für den Geheimordner (anderes Gerät als der Datenordner)."""
        echt_stat = Path.stat
        geheim_ordner = self.geheim_ordner

        def stat(pfad, *a, **k):
            ergebnis = echt_stat(pfad, *a, **k)
            if Path(pfad) == geheim_ordner:
                return os.stat_result((*ergebnis[:2], ergebnis.st_dev + 1, *ergebnis[3:]))
            return ergebnis

        for muster in (patch.object(geheim.os.path, "ismount", lambda p: Path(p) == geheim_ordner), patch.object(Path, "stat", stat)):
            muster.start()
            self.addCleanup(muster.stop)

    def starten(self, **zusatz):
        ausgabe = io.StringIO()
        umgebung = {k: v for k, v in {**self.umgebung, **zusatz}.items() if v is not None}
        with patch.dict(os.environ, umgebung, clear=True), patch.object(server, "erzeugen") as erzeugen, \
                patch.object(server.threading, "Thread"), redirect_stdout(ausgabe), redirect_stderr(ausgabe):
            code = server.main()
        return code, ausgabe.getvalue(), erzeugen

    def test_ohne_server_betrieb_nur_lokal(self):
        code, ausgabe, erzeugen = self.starten(HOMEBASE_SERVER=None)
        self.assertEqual(code, 2)
        self.assertIn("nur eine lokale Adresse", ausgabe)
        erzeugen.assert_not_called()

    def test_ohne_proxy_kein_start(self):
        self.eigener_datentraeger()
        code, ausgabe, erzeugen = self.starten(HOMEBASE_PROXY=None)
        self.assertEqual(code, 2)
        self.assertIn("HOMEBASE_PROXY", ausgabe)
        erzeugen.assert_not_called()

    def test_ohne_eigenen_datentraeger_kein_start(self):
        code, ausgabe, erzeugen = self.starten()
        self.assertEqual(code, 2)
        self.assertIn("kein eingehängter Datenträger", ausgabe)
        erzeugen.assert_not_called()

    def test_auch_auf_lokaler_adresse_kein_start_ohne_eigenen_datentraeger(self):
        # Codex-Review PR #18: Serverbetrieb prüft die Ablage unabhängig von der Adresse des Webservers (ADR 0007).
        code, ausgabe, erzeugen = self.starten(HOMEBASE_HOST="127.0.0.1")
        self.assertEqual(code, 2)
        self.assertIn("kein eingehängter Datenträger", ausgabe)
        erzeugen.assert_not_called()

    def test_gemeinsamer_eltern_code_reicht_nicht(self):
        self.eigener_datentraeger()
        code, ausgabe, erzeugen = self.starten(HOMEBASE_CODE_PERSONEN=None, HOMEBASE_CODE_ELTERN=CODES["eltern"])
        self.assertEqual(code, 2)
        self.assertIn("persönlichen Elternzugängen", ausgabe)
        erzeugen.assert_not_called()

    def test_alles_erfuellt_startet_mit_proxy(self):
        self.eigener_datentraeger()
        code, ausgabe, erzeugen = self.starten()
        self.assertEqual(code, 0, ausgabe)
        zustand = erzeugen.call_args.args[0]
        self.assertTrue(zustand.echt)
        self.assertFalse(zustand.buchen)
        self.assertEqual([str(n) for n in zustand.proxys], ["172.18.0.0/16"])

    def test_lokal_bleibt_wie_auf_dem_windows_pc(self):
        code, ausgabe, _ = self.starten(HOMEBASE_HOST="127.0.0.1", HOMEBASE_SERVER=None, HOMEBASE_PROXY=None, HOMEBASE_GEHEIMORDNER=None)
        self.assertEqual(code, 0, ausgabe)

    def test_fernzugang_mit_echten_daten_nur_im_server_betrieb(self):
        try:
            from . import test_access
        except ImportError:  # PyJWT fehlt
            self.skipTest("PyJWT nicht installiert")
        self.eigener_datentraeger()
        code, ausgabe, erzeugen = self.starten(**test_access.Startschalter.ACCESS)
        self.assertEqual(code, 0, ausgabe)
        self.assertEqual(erzeugen.call_count, 2)
        code, ausgabe, _ = self.starten(**test_access.Startschalter.ACCESS, HOMEBASE_SERVER=None, HOMEBASE_HOST="127.0.0.1")
        self.assertEqual(code, 2)
        self.assertIn("nur auf dem Home-Lab-Server", ausgabe)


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
            "nicht die erwartete Adresse   ": lambda a: self.rueckleitung(a).replace(":8799", ":abc"),  # Review PR #18
            "nicht die erwartete Adresse    ": lambda a: self.rueckleitung(a).replace(":8799", ":99999"),
            "nicht die erwartete Adresse     ": lambda a: self.rueckleitung(a) + "&x=" + "y" * 4000,
        }
        for erwartet, antwort in faelle.items():
            with self.subTest(erwartet=erwartet.strip()):
                muster = {"abgelehnt": "abgelehnt", "kein Code": "keinen Code"}.get(erwartet, erwartet.strip())
                with self.assertRaisesRegex(google_kalender.KalenderFehler, muster):
                    self.einrichten(antwort)
                self.assertIsNone(self.geheim.lesen("google/standard"))
        self.assertEqual([a for a in self.sim.anfragen if a[0] == "POST"], [])  # nie ein Code eingelöst

    def test_eingaben_erscheinen_nicht_im_terminal(self):
        # Review PR #18: Client-Datei (mit client_secret) und Rückleitungsadresse (mit Code) ohne Anzeige einlesen.
        gelesen = []

        def verdeckt(frage):
            gelesen.append(frage)
            return "eingabe"

        with patch.object(einrichten.getpass, "getpass", verdeckt), \
                patch("builtins.input", side_effect=AssertionError("sichtbare Eingabe")):
            _, abwarten = einrichten.rueckleitung_einfuegen("zustand")
            with self.assertRaises(google_kalender.KalenderFehler):
                abwarten()
            with self.assertRaises(Exception):
                einrichten.client_aus_text(einrichten.verdeckt("Client: "))
        self.assertEqual(len(gelesen), 2)

    def test_ohne_verdeckte_eingabe_wird_vor_dem_lesen_abgebrochen(self):
        # Review PR #18: getpass liest nach GetPassWarning sichtbar weiter (Terminal ohne abschaltbare Anzeige).
        def getpass_ohne_terminal(frage, stream=None):
            warnings.warn("Can not control echo on the terminal.", einrichten.getpass.GetPassWarning)
            return input(frage)  # so liest Python im Ausweichweg weiter

        with patch.object(einrichten.getpass, "getpass", getpass_ohne_terminal), \
                patch("builtins.input", side_effect=AssertionError("sichtbare Eingabe")):
            with self.assertRaisesRegex(geheim.GeheimFehler, "nicht verdeckt"):
                einrichten.verdeckt("Client: ")
            _, abwarten = einrichten.rueckleitung_einfuegen("zustand")
            with self.assertRaisesRegex(geheim.GeheimFehler, "ohne '-T'"):
                abwarten()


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

    def test_nachholen_nur_ohne_geplanten_lauf_seit_der_letzten_zeit(self):
        jetzt = berlin(7, 9)
        self.assertTrue(zeitplan.mensamax_nachholen(None, jetzt))
        self.assertTrue(zeitplan.mensamax_nachholen(berlin(6, 14, 5), jetzt))
        self.assertFalse(zeitplan.mensamax_nachholen(berlin(7, 6), jetzt))

    def test_vermerk_im_datenordner(self):
        with tempfile.TemporaryDirectory() as ordner:
            ordner = Path(ordner)
            self.assertIsNone(zeitplan.letzter_lauf(ordner))
            zeitplan.lauf_merken(ordner, berlin(7, 6, 1))
            self.assertEqual(zeitplan.letzter_lauf(ordner), berlin(7, 6, 1))
            (ordner / zeitplan.MARKE).write_text("kaputt", encoding="utf-8")
            self.assertIsNone(zeitplan.letzter_lauf(ordner))
            (ordner / zeitplan.MARKE).write_text("2026-12-07T06:00:00", encoding="utf-8")  # ohne Zeitzone
            self.assertIsNone(zeitplan.letzter_lauf(ordner))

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


    def test_zehn_minuten_auch_bei_der_zeitumstellung(self):
        # Codex-Review PR #18: 31.10.2027 02:50 Sommerzeit + 10 Minuten ist 02:00 Winterzeit (fold), nicht 03:00.
        ende_sommerzeit = datetime(2027, 10, 31, 0, 50, tzinfo=timezone.utc).astimezone(Z)
        plan = zeitplan.Plan(ende_sommerzeit, mensamax_sofort=False)
        plan.erledigt("google", ende_sommerzeit, belegt=False)
        self.assertEqual(plan.google - ende_sommerzeit, timedelta(minutes=10))
        self.assertEqual(plan.faellig(datetime(2027, 10, 31, 1, 0, tzinfo=timezone.utc).astimezone(Z)), ["google"])
        self.assertEqual(plan.faellig(datetime(2027, 10, 31, 0, 59, tzinfo=timezone.utc).astimezone(Z)), [])
        # Vorstellen auf Sommerzeit: 01:55 + 10 Minuten ist 03:05, nicht 02:05 (gibt es nicht).
        vor = datetime(2027, 3, 28, 0, 55, tzinfo=timezone.utc).astimezone(Z)
        plan.erledigt("google", vor, belegt=False)
        self.assertEqual(regeln.lokal(plan.google).strftime("%H:%M"), "03:05")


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

    def starten(self, uhrzeiten, ergebnisse=None, letzter=None):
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

        if letzter is not None:
            zeitplan.lauf_merken(self.ordner, letzter)
        # Die Ablage selbst prüft test_startet_nicht_ohne_ablage_fuer_zugangsdaten (unter Windows wäre es der Anmeldespeicher).
        with patch.object(zeitplan.geheim_modul, "standard", lambda: None), patch.object(ende, "wait", lambda t: None), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(zeitplan.main([], uhr=uhr, ende=ende, ausfuehren=ausfuehren), 0)
        return aufrufe

    def test_start_holt_den_verpassten_mensamax_abruf_nach(self):
        # Neustart um 9 Uhr ohne MensaMax-Abruf seit 6 Uhr: sofort Google und MensaMax.
        t = berlin(7, 9)
        aufrufe = self.starten([t, t, t, t, t, t])
        self.assertEqual([a[0] for a in aufrufe], ["google", "mensamax"])

    def test_ohne_verpassten_lauf_nur_google_und_belegt_heisst_gleich_nochmal(self):
        zeiten = [berlin(7, 9)] * 4 + [berlin(7, 9, 1)] * 3
        aufrufe = self.starten(zeiten, ergebnisse=[zeitplan.BELEGT, 0], letzter=berlin(7, 6, 1))
        self.assertEqual(aufrufe, [("google", "07. 09:00"), ("google", "07. 09:01")])

    def test_einzelner_abruf_aus_der_app_verhindert_das_nachholen_nicht(self):
        # Codex-Review PR #18: Ein Abruf für ein Kind und eine spätere Woche um 8 Uhr steht im Protokoll, ersetzt aber
        # nicht den verpassten 6-Uhr-Lauf. Nach dem Lauf ist er vermerkt; ein zweiter Neustart holt nicht erneut nach.
        sp = speicher_modul.Speicher(self.ordner, familie_roh(), echt=True)
        sp.protokollieren("mensamax", "Kind 2026-12-21", True, "gelesen", berlin(7, 8))
        t = berlin(7, 9)
        self.assertEqual([a[0] for a in self.starten([t] * 6)], ["google", "mensamax"])
        self.assertEqual(zeitplan.letzter_lauf(self.ordner), t)
        self.assertEqual([a[0] for a in self.starten([berlin(7, 10)] * 6)], ["google"])

    def test_vor_dem_lesen_gescheiterter_lauf_wird_nicht_vermerkt(self):
        # Review PR #18: rc 2 (z. B. Zugänge nicht lesbar) zählt nicht als Lauf; rc 1 (teils „Stand unbekannt“) schon.
        t = berlin(7, 9)
        self.starten([t] * 6, ergebnisse=[0, 2])
        self.assertIsNone(zeitplan.letzter_lauf(self.ordner))
        self.starten([t] * 6, ergebnisse=[0, abruf.NICHTS_GELESEN])  # Browser startet nicht: keine Woche gelesen
        self.assertIsNone(zeitplan.letzter_lauf(self.ordner))
        self.starten([t] * 6, ergebnisse=[0, 1])
        self.assertEqual(zeitplan.letzter_lauf(self.ordner), t)

    @unittest.skipIf(os.name == "nt", "Windows nutzt den Anmeldespeicher")
    def test_startet_nicht_ohne_ablage_fuer_zugangsdaten(self):
        # Review PR #18: Nach einer Wiederherstellung ohne Geheimplatte nicht weiterlaufen und gesund wirken.
        faelle = {"Keine Ablage": {},
                  "kein eingehängter Datenträger": {"HOMEBASE_SERVER": "ein", "HOMEBASE_GEHEIMORDNER": str(self.ordner)}}
        for erwartet, umgebung in faelle.items():
            with self.subTest(erwartet=erwartet), patch.dict(os.environ, umgebung), \
                    redirect_stderr(io.StringIO()) as fehler:
                self.assertEqual(zeitplan.main([], ausfuehren=lambda was: self.fail("kein Abruf")), 2)
                self.assertIn(erwartet, fehler.getvalue())

    def mit_dauer(self, start, dauer, runden=3):
        """Dienst mit einer Uhr, die nur während eines Abrufs vorrückt (dauer: Minuten je Quelle)."""
        jetzt, aufrufe, ende = [start], [], threading.Event()
        warten = []

        def ausfuehren(was):
            aufrufe.append((was, regeln.lokal(jetzt[0]).strftime("%H:%M")))
            jetzt[0] += timedelta(minutes=dauer.get(was, 0))
            return 0

        def nicht_warten(_):
            warten.append(1)
            if len(warten) >= runden:
                ende.set()

        zeitplan.lauf_merken(self.ordner, berlin(6, 14))  # 6-Uhr-Lauf von heute verpasst
        with patch.object(zeitplan.geheim_modul, "standard", lambda: None), patch.object(ende, "wait", nicht_warten), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(zeitplan.main([], uhr=lambda: jetzt[0], ende=ende, ausfuehren=ausfuehren), 0)
        return aufrufe

    def test_nachholabruf_ueber_den_naechsten_termin_laesst_ihn_faellig(self):
        # Codex-Review PR #18: Der verpasste 6-Uhr-Lauf läuft von 13:57 bis 14:02. Der 14-Uhr-Lauf bleibt fällig (wie bei
        # einem Neustart: Vermerk 13:57 < 14:00), statt bis zum nächsten Morgen übersprungen zu werden.
        aufrufe = self.mit_dauer(berlin(7, 13, 57), {"mensamax": 5})
        self.assertEqual([a for a in aufrufe if a[0] == "mensamax"], [("mensamax", "13:57"), ("mensamax", "14:02")])
        self.assertTrue(zeitplan.mensamax_nachholen(berlin(7, 13, 57), berlin(7, 14, 2)))  # Neustart: dieselbe Regel

    def test_langer_google_abruf_davor_fuehrt_nicht_zu_doppeltem_mensamax(self):
        # Codex-Review PR #18: Google läuft von 13:57 bis 14:02, der Nachholabruf startet erst um 14:02 und deckt 14 Uhr ab.
        aufrufe = self.mit_dauer(berlin(7, 13, 57), {"google": 5})
        self.assertEqual([a for a in aufrufe if a[0] == "mensamax"], [("mensamax", "14:02")])
        self.assertEqual(zeitplan.letzter_lauf(self.ordner), berlin(7, 14, 2))

    def test_belegter_mensamax_lauf_wird_nicht_vermerkt(self):
        t = berlin(7, 9)
        self.starten([t] * 6, ergebnisse=[0, zeitplan.BELEGT])
        self.assertIsNone(zeitplan.letzter_lauf(self.ordner))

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
