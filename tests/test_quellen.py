"""Tests des lesenden Pilots: Google Kalender und MensaMax gegen Simulatoren, nur erfundene Daten.

Kein Test spricht Google oder MensaMax an. Google wird durch einen lokalen HTTP-Server simuliert,
MensaMax durch erfundene Seitenauszüge ("Snapshots") und eine lokale Testseite.
"""

import copy
import io
import json
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from homebase import abruf, ansicht, daten, einrichten, geheim, regeln, server, speicher as speicher_modul
from homebase.bestellkern import mensamax
from homebase.quellen import google_kalender, konfiguration

from . import test_api
from .hilfen import ansicht_oeffnen, roh_mit

JETZT = datetime(2026, 12, 3, 7, 0, tzinfo=regeln.ZEITZONE)  # Donnerstag
VON, BIS = date(2026, 11, 30), date(2026, 12, 13)
ANNA_KONTO = konfiguration.MensaMaxKonto("anna", "P1", "Kita", "anna-test").geheimnis  # erfundenes MensaMax-Konto von Anna


def familie_roh() -> dict:
    """Erfundene Familiendatei für den Lesebetrieb: zwei Kinder, zwei Kalender, zwei MensaMax-Konten."""
    roh = roh_mit()
    roh["personen"][0]["emails"] = ["mama@example.org"]
    roh["personen"][1]["emails"] = ["Papa@Example.org"]
    roh["kinder"][0]["emails"] = ["anna@example.org"]
    roh["kinder"][0]["mensamax"] = {"projekt": "P1", "einrichtung": "Kita", "benutzer": "anna-test"}
    roh["kinder"][1]["mensamax"] = {"projekt": "P1", "einrichtung": "Kita", "benutzer": "ben-test"}
    roh["kalender"] = [
        {"id": "familie", "name": "Familienkalender", "art": "familie", "google_id": "familie@group.calendar.google.com"},
        {"id": "mama-privat", "name": "Kalender Mama", "art": "persoenlich", "person": "mama", "google_id": "mama@example.org"},
    ]
    roh["essen"] = {"eintraege": [{"kind": "anna", "datum": "2026-12-03", "status": "bestellt", "abgerufen": "2026-12-03T06:00:00"}]}
    roh["termine"] = [{"kalender": "familie", "titel": "aus der Datei", "datum": "2026-12-03", "ganztaegig": True,
                       "vertraulich": False}]
    return roh


# ---------------------------------------------------------------- Konfiguration
class Konfiguration(unittest.TestCase):
    def test_zuordnung_aus_familiendatei(self):
        q = konfiguration.lesen(familie_roh())
        self.assertEqual([k.id for k in q.kalender], ["familie", "mama-privat"])
        self.assertEqual(q.google_konten, ["standard"])
        self.assertEqual(q.emails["papa@example.org"], "papa")  # Groß/klein egal
        self.assertEqual(q.mensamax[1].geheimnis, konfiguration.MensaMaxKonto("x", "p1", "KITA", " Ben-Test").geheimnis)
        self.assertNotEqual(q.mensamax[0].geheimnis, q.mensamax[1].geheimnis)

    def test_jede_zulaessige_mensamax_angabe_ergibt_einen_gueltigen_zugangsnamen(self):
        # Claude-Review PR #7 (Schleife, Runde 3): Umlaute, "+", ":" und lange Angaben sind erlaubt und
        # müssen im Anmeldespeicher ablegbar sein.
        ablage = geheim.Speicherintern()
        for benutzer in ("Jöns", "max+kita@example.org", "name:1", "x" * 80):
            with self.subTest(benutzer=benutzer):
                roh = familie_roh()
                roh["kinder"][0]["mensamax"] = {"projekt": "P" * 80, "einrichtung": "Kita-Süd", "benutzer": benutzer}
                konto = konfiguration.lesen(roh).mensamax[0]
                ablage.schreiben(konto.geheimnis, "erfunden")
                self.assertEqual(ablage.lesen(konto.geheimnis), "erfunden")
                self.assertNotIn(benutzer.casefold(), konto.geheimnis)  # Angaben stehen nicht im Namen

    def test_vorlage_im_repo_ist_gueltig(self):
        roh = daten.roh_laden(Path(daten.__file__).parent / "beispieldaten" / "familie-vorlage.json")
        q = konfiguration.lesen(roh)
        self.assertEqual(len(q.kalender), 4)
        self.assertEqual(len(q.mensamax), 2)

    def test_fehler(self):
        for aendern, text in [
            (lambda r: r["personen"][1].update(emails=["mama@example.org"]), "schon einer anderen"),
            (lambda r: r["personen"][1].update(emails="papa@example.org"), "Liste"),
            (lambda r: r["kinder"][0].update(mensamax={"projekt": "P1"}), "genau"),
            (lambda r: r["kinder"][0].update(mensamax={"projekt": "P 1", "einrichtung": "K", "benutzer": "a"}), "ungültig"),
            # Codex-Review PR #7: dasselbe Konto (auch in anderer Schreibweise) für zwei Kinder
            (lambda r: r["kinder"][1].update(mensamax={"projekt": " p1", "einrichtung": "KITA", "benutzer": "Anna-Test "}),
             "schon einem anderen Kind"),
            (lambda r: r["kalender"][0].update(google_id="a b"), "google_id"),
            (lambda r: r["kalender"][0].update(google_konto="Mama!"), "google_konto"),
        ]:
            roh = familie_roh()
            aendern(roh)
            with self.subTest(text=text), self.assertRaisesRegex(daten.DatenFehler, text):
                konfiguration.lesen(roh)


# ---------------------------------------------------------------- Google: Umwandlung
def ereignis(**felder):
    basis = {"id": "e1", "status": "confirmed", "summary": "Schwimmkurs",
             "start": {"dateTime": "2026-12-03T15:00:00+01:00"}, "end": {"dateTime": "2026-12-03T16:00:00+01:00"},
             "htmlLink": "https://www.google.com/calendar/event?eid=abc"}
    basis.update(felder)
    return basis


class GoogleUmwandeln(unittest.TestCase):
    EMAILS = {"mama@example.org": "mama", "anna@example.org": "anna"}

    def umwandeln(self, *eintraege):
        return google_kalender.umwandeln(list(eintraege), "familie", self.EMAILS, VON, BIS)

    def test_normaler_termin_mit_gaesten(self):
        (t,), weg = self.umwandeln(ereignis(attendees=[
            {"email": "Anna@example.org", "responseStatus": "accepted"},
            {"email": "mama@example.org", "responseStatus": "declined"},  # abgesagt: nicht zugeordnet
            {"email": "fremd@example.org"}]))
        self.assertEqual(weg, 0)
        self.assertEqual(t["titel"], "Schwimmkurs")
        self.assertEqual(t["teilnehmer"], ["anna"])
        self.assertFalse(t["vertraulich"])
        self.assertTrue(t["beschaeftigt"])
        self.assertTrue(t["id"].startswith("g") and len(t["id"]) <= 40)
        self.assertEqual(datetime.fromisoformat(t["start"]).hour, 15)

    def test_utc_wird_nach_berlin_umgerechnet(self):
        (t,), _ = self.umwandeln(ereignis(start={"dateTime": "2026-12-03T14:00:00Z"}, end={"dateTime": "2026-12-03T15:00:00Z"}))
        self.assertEqual(t["start"], "2026-12-03T15:00:00+01:00")

    def test_google_kann_ein_ende_liefern_das_nicht_festgelegt_ist(self):
        termine, weg = self.umwandeln(ereignis(endTimeUnspecified=True))
        self.assertEqual(weg, 0)
        roh = daten.roh_laden()
        roh["termine"] = termine
        d = daten.pruefen(roh)
        self.assertEqual(d["termine"][0]["ende"].hour, 16)
        tag = ansicht.tag(d, JETZT.date(), d["demo_jetzt"], regeln.Einstellungen(), ansicht.ELTERN, "mama")
        self.assertTrue(tag["termine"][0]["ende_nicht_festgelegt"])

    def test_vertraulich_abgesagt_ohne_titel_frei(self):
        termine, _ = self.umwandeln(
            ereignis(id="a", visibility="private"),
            ereignis(id="b", visibility="confidential"),
            ereignis(id="c", status="cancelled"),
            ereignis(id="d", summary=None),
            ereignis(id="e", transparency="transparent"))
        self.assertEqual(len(termine), 4)
        self.assertEqual([t["vertraulich"] for t in termine], [True, True, True, False])
        self.assertEqual(termine[2]["titel"], "Termin")
        self.assertFalse(termine[3]["beschaeftigt"])

    def test_mehrtaegig_ganztaegig_je_tag_im_zeitraum(self):
        termine, _ = self.umwandeln(ereignis(start={"date": "2026-11-28"}, end={"date": "2026-12-02"}))
        self.assertEqual([t["datum"] for t in termine], ["2026-11-30", "2026-12-01"])
        self.assertEqual(len({t["id"] for t in termine}), 2)
        (eintaegig,), _ = self.umwandeln(ereignis(start={"date": "2026-12-05"}, end={"date": "2026-12-06"}))
        self.assertTrue(eintaegig["ganztaegig"])

    def test_termin_in_der_doppelten_stunde_bleibt_lesbar(self):
        # Codex-Review PR #7: 02:45 Sommerzeit bis 02:15 Winterzeit (25.10.2026) dauert 30 Minuten.
        dst = ereignis(start={"dateTime": "2026-10-25T02:45:00+02:00"}, end={"dateTime": "2026-10-25T02:15:00+01:00"})
        (t,), weg = self.umwandeln(dst)
        self.assertEqual(weg, 0)
        self.assertEqual(datetime.fromisoformat(t["ende"]) - datetime.fromisoformat(t["start"]), timedelta(minutes=30))
        # Auch die Prüfung der Familiendaten nimmt den Termin an; wirklich verkehrte Zeiten bleiben abgelehnt.
        roh = roh_mit()
        roh["kalender"] = [{"id": "familie", "name": "Familienkalender", "art": "familie",
                            "abgedeckt_von": "2026-10-19", "abgedeckt_bis": "2026-11-01"}]
        roh["termine"] = [{**t, "id": "dst1"}]
        self.assertEqual(len(daten.pruefen(roh)["termine"]), 1)
        roh["termine"] = [{**t, "id": "dst1", "ende": "2026-10-25T02:15:00+02:00"}]
        with self.assertRaisesRegex(daten.DatenFehler, "Ende liegt vor"):
            daten.pruefen(roh)
        _, weg = self.umwandeln(ereignis(start={"dateTime": "2026-10-25T02:45:00+01:00"},
                                         end={"dateTime": "2026-10-25T02:15:00+01:00"}))
        self.assertEqual(weg, 1)

    def test_unlesbare_eintraege_werden_gezaehlt_nicht_geraten(self):
        termine, weg = self.umwandeln(
            ereignis(id="a", start={"dateTime": "kaputt"}),
            ereignis(id="b", end={"dateTime": "2026-12-03T14:00:00+01:00"}),  # Ende vor Beginn
            {"summary": "ohne Kennung"}, "kein Objekt",
            ereignis(id="c", htmlLink="javascript:alert(1)", summary="x" * 500 + "\x07"))
        self.assertEqual(weg, 4)
        self.assertIsNone(termine[0]["link"])
        self.assertEqual(len(termine[0]["titel"]), google_kalender.MAX_TITEL)

    def test_ergebnis_passt_zur_datenpruefung(self):
        termine, _ = self.umwandeln(ereignis(id="a"), ereignis(id="b", start={"date": "2026-12-04"}, end={"date": "2026-12-05"}))
        roh = familie_roh()
        for k in roh["kalender"]:
            k.update(abgerufen="2026-12-03T07:00:00", abgedeckt_von="2026-11-30", abgedeckt_bis="2026-12-13")
        roh["termine"] = termine
        geprueft = daten.pruefen(roh)
        self.assertEqual(len(geprueft["termine"]), 2)


# ---------------------------------------------------------------- Google: Simulator über HTTP
class GoogleSimulator:
    """Lokaler Ersatz für Token-Endpunkt und Calendar API. Zeichnet Anfragen auf."""

    def __init__(self):
        self.kalender = {"familie@group.calendar.google.com": [ereignis(id=f"f{i}", attendees=[{"email": "anna@example.org"}])
                                                               for i in range(3)]}
        self.token_fehler = None
        self.serien = {}  # Serienkennung -> Ereignis der Serie (events.get)
        self.anfragen = []
        self.scope = " ".join(google_kalender.SCOPES)
        self.liste = [{"id": "familie@group.calendar.google.com", "summary": "Familie"},
                      {"id": "mama@example.org", "summary": "mama@example.org", "primary": True, "summaryOverride": "Mama"}]
        sim = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def antworten(self, code, inhalt):
                roh = json.dumps(inhalt).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(roh)))
                self.end_headers()
                self.wfile.write(roh)

            def do_POST(self):  # noqa: N802
                werte = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                sim.anfragen.append(("POST", self.path, werte))
                if sim.token_fehler:
                    return self.antworten(400, {"error": sim.token_fehler})
                if werte["grant_type"] == ["authorization_code"]:
                    if werte.get("code_verifier", [""])[0] == "" or werte["code"] != ["guter-code"]:
                        return self.antworten(400, {"error": "invalid_grant"})
                    return self.antworten(200, {"access_token": "zugriff", "refresh_token": "erneuern", "scope": sim.scope})
                if werte["refresh_token"] != ["erneuern"]:
                    return self.antworten(400, {"error": "invalid_grant"})
                return self.antworten(200, {"access_token": "zugriff", "expires_in": 3600})

            def do_GET(self):  # noqa: N802
                teile = urllib.parse.urlsplit(self.path)
                sim.anfragen.append(("GET", teile.path, urllib.parse.parse_qs(teile.query)))
                if self.headers.get("Authorization") != "Bearer zugriff":
                    return self.antworten(401, {"error": {"code": 401}})
                if teile.path.endswith("/users/me/calendarList"):
                    if " " not in sim.scope:
                        return self.antworten(403, {"error": {"code": 403}})
                    return self.antworten(200, {"items": sim.liste})
                if "/events/" in teile.path:  # events.get einer Serie
                    kal_roh, serie_id = teile.path.split("/calendars/")[1].split("/events/")
                    serie = sim.serien.get(urllib.parse.unquote(serie_id))
                    if urllib.parse.unquote(kal_roh) not in sim.kalender or serie is None:
                        return self.antworten(404, {"error": {"code": 404}})
                    return self.antworten(200, serie)
                kal_id = urllib.parse.unquote(teile.path.split("/calendars/")[1].removesuffix("/events"))
                if kal_id not in sim.kalender:
                    return self.antworten(404, {"error": {"code": 404}})
                eintraege = sim.kalender[kal_id]
                seite = int(urllib.parse.parse_qs(teile.query).get("pageToken", ["0"])[0])
                antwort = {"items": eintraege[seite * 2:seite * 2 + 2]}
                if seite * 2 + 2 < len(eintraege):
                    antwort["nextPageToken"] = str(seite + 1)
                return self.antworten(200, antwort)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.basis = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def schliessen(self):
        self.server.shutdown()
        self.server.server_close()


class LesebetriebMitSpeicher(unittest.TestCase):
    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.roh = familie_roh()
        self.speicher = speicher_modul.Speicher(self.ordner.name, self.roh, echt=True)
        self.quellen = konfiguration.lesen(self.roh)
        self.geheim = geheim.Speicherintern({"google/standard": google_kalender.Zugang("id", "geheim", "erneuern", "v1").als_text()})
        self.speicher.google_verbindung_setzen("standard", "v1")  # wie nach "Mit Google verbinden"


class GoogleAbruf(LesebetriebMitSpeicher):
    def setUp(self):
        super().setUp()
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)

    def abrufen(self, jetzt=JETZT):
        return abruf.google_abrufen(self.speicher, self.quellen, self.geheim, jetzt,
                                    token_url=self.sim.basis + "/token", api_url=self.sim.basis + "/calendar/v3")

    def test_vor_dem_ersten_abruf_ist_alles_unbekannt_und_nichts_aus_der_datei(self):
        d = self.speicher.daten()
        self.assertEqual(d["termine"], [])
        self.assertEqual(d["essen"]["eintraege"], [])
        for kal in d["kalender"].values():
            self.assertEqual(regeln.kalenderstand(kal, JETZT.date(), JETZT, regeln.Einstellungen()), regeln.STAND_UNBEKANNT)

    def test_abruf_mit_seiten_und_ein_kalender_fehlt(self):
        meldungen = self.abrufen()
        self.assertIn("Kalender familie: 3 Termine", meldungen)
        self.assertIn("Stand unbekannt", meldungen[1])  # mama@example.org gibt es im Simulator nicht (404)
        d = self.speicher.daten()
        self.assertEqual(len(d["termine"]), 3)
        self.assertEqual(d["termine"][0]["teilnehmer"], ["anna"])
        e = regeln.Einstellungen()
        self.assertEqual(regeln.kalenderstand(d["kalender"]["familie"], JETZT.date(), JETZT, e), regeln.AKTUELL)
        self.assertEqual(regeln.kalenderstand(d["kalender"]["mama-privat"], JETZT.date(), JETZT, e), regeln.STAND_UNBEKANNT)
        # Zeitraum: 12 Monate ab Montag der laufenden Woche, Serien aufgelöst, nur lesend (GET)
        get = [a for a in self.sim.anfragen if a[0] == "GET"]
        self.assertEqual(get[0][2]["singleEvents"], ["true"])
        self.assertTrue(get[0][2]["timeMin"][0].startswith("2026-11-30T00:00:00+01:00"))
        self.assertTrue(get[0][2]["timeMax"][0].startswith("2027-11-30T00:00:00+01:00"))
        self.assertEqual({a[0] for a in self.sim.anfragen}, {"GET", "POST"})
        self.assertTrue(all(a[1] == "/token" for a in self.sim.anfragen if a[0] == "POST"))
        protokoll = self.speicher.protokoll()
        self.assertEqual({(p["ziel"], p["ok"]) for p in protokoll}, {("familie", True), ("mama-privat", False)})

    def test_zugang_ohne_passende_verbindung_meldet_nie_erfolg(self):
        # Claude-Review PR #7 (Runde 1): Zugang aus älterer Version oder zu einer anderen Datenbank.
        for verbindung in ("", "andere-datenbank"):
            with self.subTest(verbindung=verbindung):
                self.geheim.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", verbindung).als_text())
                for _ in range(2):  # wiederholter Abruf bleibt bei derselben Meldung
                    meldungen = self.abrufen()
                    self.assertEqual(len(meldungen), 2)
                    for m in meldungen:
                        self.assertIn("Stand unbekannt", m)
                        self.assertIn("neu verbinden", m)
                self.assertEqual(self.speicher.daten()["termine"], [])
                self.assertFalse(any(p["ok"] for p in self.speicher.protokoll()))
        self.assertEqual(self.sim.anfragen, [])  # ohne passende Verbindung wird Google gar nicht gefragt

    def test_unbekannter_aufbau_der_terminliste_ist_ein_abruffehler(self):
        # Codex-Review PR #7 (8451a43): Ein Objekt ohne "items" ist kein leerer Kalender.
        self.abrufen()
        vorher = self.speicher.daten()["termine"]
        self.assertEqual(len(vorher), 3)
        original = google_kalender._anfrage

        def fremder_aufbau(adresse, *args, **kwargs):  # Token wie gewohnt, Terminliste ohne "items"
            return {"irgendwas": 1} if "/events" in adresse else original(adresse, *args, **kwargs)

        with patch.object(google_kalender, "_anfrage", side_effect=fremder_aufbau):
            meldungen = self.abrufen(JETZT + timedelta(minutes=30))
        self.assertIn("unbekannten Aufbau", meldungen[0])
        d = self.speicher.daten()
        self.assertEqual(d["termine"], vorher)  # letzter Stand bleibt …
        self.assertEqual(regeln.kalenderstand(d["kalender"]["familie"], JETZT.date(), JETZT + timedelta(minutes=30),
                                              regeln.Einstellungen()), regeln.STAND_UNBEKANNT)  # … gilt aber als unbekannt
        # Eine ausdrücklich leere Terminliste von Google ist ein gültiger, leerer Kalender.
        with patch.object(google_kalender, "_anfrage", return_value={"kind": "calendar#events"}):
            self.assertEqual(google_kalender.termine_lesen(self.quellen.kalender[0], "t", VON, BIS), [])

    def test_doppelte_terminkennung(self):
        # Codex-Review PR #7 (8451a43): Dubletten aus dem seitenweisen Lesen dürfen den Stand nicht unbrauchbar machen.
        self.abrufen()
        vorher = self.speicher.daten()["termine"]
        gleich = [ereignis(id="d1"), ereignis(id="d1")]
        with patch.object(google_kalender, "termine_lesen", return_value=gleich):
            meldungen = self.abrufen(JETZT + timedelta(minutes=30))
        self.assertIn("Kalender familie: 1 Termine", meldungen)  # gleiche Einträge zählen einmal
        widerspruch = [ereignis(id="d1"), ereignis(id="d1", summary="Anderer Titel")]
        with patch.object(google_kalender, "termine_lesen", return_value=widerspruch):
            meldungen = self.abrufen(JETZT + timedelta(minutes=60))
        self.assertTrue(all("Stand unbekannt" in m for m in meldungen), meldungen)
        self.assertIn("Widersprüchliche Termine", meldungen[0])
        d = self.speicher.daten()  # Daten bleiben ladbar, der letzte gültige Stand bleibt
        self.assertEqual([t["titel"] for t in d["termine"] if t["kalender"] == "familie"], ["Schwimmkurs"])
        self.assertNotEqual(d["termine"], vorher)

    def test_lesefehler_im_anmeldespeicher_betrifft_nur_diesen_zugang(self):
        # Codex-Review PR #7 (nach Runde 4): Ein zweiter Google-Zugang wird trotzdem gelesen.
        roh = familie_roh()
        roh["kalender"][1]["google_konto"] = "zweit"
        with tempfile.TemporaryDirectory() as ordner:
            s = speicher_modul.Speicher(ordner, roh, echt=True)
            s.google_verbindung_setzen("standard", "v1")
            s.google_verbindung_setzen("zweit", "w1")

            class Ablage(geheim.Speicherintern):
                def lesen(self, name):
                    if name == "google/standard":
                        raise geheim.GeheimFehler("Windows-Anmeldespeicher nicht lesbar.")
                    return super().lesen(name)

            ablage = Ablage({"google/zweit": google_kalender.Zugang("id", "geheim", "erneuern", "w1").als_text()})
            meldungen = abruf.google_abrufen(s, konfiguration.lesen(roh), ablage, JETZT,
                                             token_url=self.sim.basis + "/token", api_url=self.sim.basis + "/calendar/v3")
            self.assertEqual(len(meldungen), 2)
            self.assertIn("Kalender familie: Stand unbekannt – Windows-Anmeldespeicher nicht lesbar.", meldungen)
            self.assertTrue(any(a[0] == "POST" for a in self.sim.anfragen))  # der zweite Zugang wurde gefragt
            kal = s.daten()["kalender"]["familie"]
            self.assertEqual(regeln.kalenderstand(kal, JETZT.date(), JETZT, regeln.Einstellungen()), regeln.STAND_UNBEKANNT)
            self.assertEqual({(p["ziel"], p["ok"]) for p in s.protokoll()}, {("familie", False), ("mama-privat", False)})

    def test_waehrend_des_abrufs_geaenderte_verbindung_ist_kein_erfolg(self):
        original = self.speicher.kalender_speichern

        def neu_verbunden(*args, **kwargs):  # "Neu verbinden" läuft genau zwischen Lesen und Speichern
            self.speicher.google_verbindung_setzen("standard", "v2")
            return original(*args, **kwargs)

        with patch.object(self.speicher, "kalender_speichern", side_effect=neu_verbunden):
            meldungen = self.abrufen()
        self.assertTrue(all("Stand unbekannt" in m for m in meldungen), meldungen)
        self.assertIn("nicht gespeichert", meldungen[0])
        self.assertEqual(self.speicher.daten()["termine"], [])
        self.assertFalse(any(p["ok"] for p in self.speicher.protokoll()))

    def test_fehler_nach_erfolg_behaelt_letzten_stand_als_unbekannt(self):
        self.abrufen()
        self.sim.kalender.clear()  # Kalender nicht mehr freigegeben
        self.abrufen(JETZT + timedelta(minutes=10))
        d = self.speicher.daten()
        self.assertEqual(len(d["termine"]), 3)  # letzter bekannter Stand bleibt sichtbar …
        self.assertTrue(d["kalender"]["familie"]["abruf_fehler"])  # … gilt aber als "Stand unbekannt"
        self.assertEqual(regeln.kalenderstand(d["kalender"]["familie"], JETZT.date(), JETZT, regeln.Einstellungen()),
                         regeln.STAND_UNBEKANNT)

    def test_wiederholter_abruf_erzeugt_keine_doppelten_termine(self):
        self.abrufen()
        self.abrufen(JETZT + timedelta(minutes=10))
        self.assertEqual(len(self.speicher.daten()["termine"]), 3)

    def test_abgelaufener_zugang_und_fehlender_zugang(self):
        self.sim.token_fehler = "invalid_grant"
        meldungen = self.abrufen()
        self.assertTrue(all("Profil → Google Kalender" in m and "einrichten google" in m for m in meldungen))
        self.assertEqual(len([a for a in self.sim.anfragen if a[0] == "POST"]), 1)  # Token nur einmal je Konto versucht
        self.geheim = geheim.Speicherintern()
        self.assertTrue(all("Google-Zugang fehlt" in m for m in self.abrufen()))

    def test_veralteter_kalender_nach_15_minuten(self):
        self.abrufen()
        kal = self.speicher.daten()["kalender"]["familie"]
        self.assertEqual(regeln.kalenderstand(kal, JETZT.date(), JETZT + timedelta(minutes=16), regeln.Einstellungen()),
                         regeln.VERALTET)


class GoogleEinrichtung(unittest.TestCase):
    def setUp(self):
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        self.geheim = geheim.Speicherintern()

    def einrichten(self, code="guter-code", state=None):
        def browser(adresse):
            werte = urllib.parse.parse_qs(urllib.parse.urlsplit(adresse).query)
            self.assertEqual(werte["scope"], [" ".join((*google_kalender.SCOPES, google_kalender.SCOPE_EIGENE))])  # das dritte ist freiwillig
            self.assertEqual(werte["code_challenge_method"], ["S256"])
            self.assertTrue(werte["redirect_uri"][0].startswith("http://127.0.0.1:"))
            ziel = werte["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": code, "state": state or werte["state"][0]})
            threading.Thread(target=lambda: urllib.request.urlopen(ziel, timeout=5).read(), daemon=True).start()

        with redirect_stdout(io.StringIO()):
            einrichten.google_einrichten("id", "geheim", "standard", self.geheim, browser,
                                         auth_url=self.sim.basis + "/auth", token_url=self.sim.basis + "/token")

    def test_einrichtung_speichert_nur_im_anmeldespeicher(self):
        self.einrichten()
        zugang = google_kalender.Zugang.aus_text(self.geheim.lesen("google/standard"))
        self.assertEqual(zugang.refresh_token, "erneuern")

    def test_widerruf_waehrend_der_terminal_einrichtung_verwirft_den_zugang(self):
        # Codex-Review PR #7: "einrichten loeschen", während "einrichten google" auf die Zustimmung wartet.
        with tempfile.TemporaryDirectory() as ordner:
            s = speicher_modul.Speicher(ordner, familie_roh(), echt=True)

            def browser(adresse):
                with redirect_stdout(io.StringIO()):
                    einrichten.widerrufen(self.geheim, s, Path(ordner))
                werte = urllib.parse.parse_qs(urllib.parse.urlsplit(adresse).query)
                ziel = werte["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": "guter-code", "state": werte["state"][0]})
                threading.Thread(target=lambda: urllib.request.urlopen(ziel, timeout=5).read(), daemon=True).start()

            for _ in range(2):
                with redirect_stdout(io.StringIO()), self.assertRaisesRegex(google_kalender.KalenderFehler, "verworfen"):
                    einrichten.google_einrichten("id", "geheim", "standard", self.geheim, browser, speicher=s,
                                                 auth_url=self.sim.basis + "/auth", token_url=self.sim.basis + "/token")
                self.assertIsNone(self.geheim.lesen("google/standard"))
                self.assertEqual(s.google_verbindungen(), {})
            # Ohne Widerruf speichert dieselbe Einrichtung Zugang und Verbindung.
            with redirect_stdout(io.StringIO()):
                einrichten.google_einrichten("id", "geheim", "standard", self.geheim, lambda a: self._zurueck(a), speicher=s,
                                             auth_url=self.sim.basis + "/auth", token_url=self.sim.basis + "/token")
            self.assertIsNotNone(self.geheim.lesen("google/standard"))
            self.assertIn("standard", s.google_verbindungen())

    def test_widerruf_waehrend_der_mensamax_kennworteingabe_verwirft_sie(self):
        # Codex-Review PR #7: "einrichten loeschen", während "einrichten mensamax" auf das Kennwort wartet.
        with tempfile.TemporaryDirectory() as ordner:
            datei = Path(ordner) / "familie.json"
            datei.write_text(json.dumps(familie_roh()), encoding="utf-8")
            umgebung = {"HOMEBASE_DATEN": str(datei), "HOMEBASE_DATENORDNER": ordner}

            def eingabe_mit_widerruf(_frage):
                with redirect_stdout(io.StringIO()):
                    einrichten.widerrufen(self.geheim, speicher_modul.Speicher(ordner, familie_roh(), echt=True), Path(ordner))
                return "erfunden-123"

            with patch.dict("os.environ", umgebung), patch.object(geheim, "standard", return_value=self.geheim):
                for _ in range(2):
                    with patch.object(einrichten.getpass, "getpass", side_effect=eingabe_mit_widerruf), \
                            redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as fehler:
                        self.assertEqual(einrichten.main(["mensamax", "--kind", "anna"]), 2)
                    self.assertIn("verworfen", fehler.getvalue())
                    self.assertEqual(self.geheim.werte, {})
                # Ohne Widerruf wird das Kennwort gespeichert.
                with patch.object(einrichten.getpass, "getpass", return_value="erfunden-123"), redirect_stdout(io.StringIO()):
                    self.assertEqual(einrichten.main(["mensamax", "--kind", "anna"]), 0)
                ablage = geheim.fuer_datenordner(speicher_modul.Speicher(ordner, familie_roh(), echt=True), self.geheim)
                self.assertEqual(ablage.lesen(ANNA_KONTO), "erfunden-123")  # im Bereich dieses Datenordners

    def _zurueck(self, adresse):
        werte = urllib.parse.parse_qs(urllib.parse.urlsplit(adresse).query)
        ziel = werte["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": "guter-code", "state": werte["state"][0]})
        threading.Thread(target=lambda: urllib.request.urlopen(ziel, timeout=5).read(), daemon=True).start()

    def test_falscher_state_und_mehr_rechte_werden_abgelehnt(self):
        with self.assertRaisesRegex(google_kalender.KalenderFehler, "state"):
            self.einrichten(state="fremd")
        self.sim.scope = " ".join(google_kalender.SCOPES) + " https://www.googleapis.com/auth/calendar"
        with self.assertRaisesRegex(google_kalender.KalenderFehler, "Leserechte"):
            self.einrichten()
        self.sim.scope = google_kalender.SCOPE  # Häkchen für die Kalenderliste nicht gesetzt
        with self.assertRaisesRegex(google_kalender.KalenderFehler, "Leserechte"):
            self.einrichten()
        self.assertIsNone(self.geheim.lesen("google/standard"))


# ---------------------------------------------------------------- MensaMax: Auswertung (L15)
def zelle(tag: date, nummer: int, kategorie=mensamax.MENUE, klassen=("speiseplan-menue",), text=("Nudeln",), preis="3,80 €"):
    return {"id": f"td{tag:%Y%m%d}_{nummer}", "category": kategorie, "classes": list(klassen), "text": list(text), "price": preis}


def woche(*zellen, marker="tdselected", konto="Kontostand: 23,50 €"):
    return {"marker": marker, "items": list(zellen), "accounts": [konto, ""]}


def woche_geschlossen(start: date, grund="Weihnachts-Betriebsferien", tage=5, je_kopf=1, fremd=0, konto="Kontostand: 23,50 €"):
    """Woche ohne Ausgabe wie bei MensaMax: keine Menüzelle, je Tageskopf eine Meldung "Keine Ausgabe" mit Grund darunter."""
    koepfe = [{"text": f"{'Mo Di Mi Do Fr Sa So'.split()[i]}, {start + timedelta(i):%d.%m.%Y}",
               "geschlossen": [{"text": f"Keine Ausgabe {grund}".strip(), "zeile": 0}] * je_kopf} for i in range(tage)]
    return {**woche(konto=konto), "koepfe": koepfe, "fremd": fremd, "zeilen": [mensamax.MENUE, "Frühstück"]}


MO = date(2026, 11, 30)


class MensaMaxAuswertung(unittest.TestCase):
    def test_status_je_tag(self):
        snap = woche(
            zelle(MO, 1, klassen=("speiseplan-menue", "tdselected")),
            zelle(MO + timedelta(1), 2),
            zelle(MO + timedelta(2), 3, klassen=("speiseplan-menue", "tddisabled")),
            zelle(MO + timedelta(3), 4), zelle(MO + timedelta(3), 5, kategorie="Frühstück", klassen=("speiseplan-menue", "tdselected")),
            zelle(MO + timedelta(4), 6, klassen=("speiseplan-menue", "neu-unbekannt")))
        ergebnis = mensamax.woche_auswerten(snap, MO)
        status = [t["status"] for t in ergebnis["tage"]]
        self.assertEqual(status, [regeln.BESTELLT, regeln.NICHT_BESTELLT, regeln.NICHT_BESTELLT, None, None,
                                  regeln.KEIN_ANGEBOT, regeln.KEIN_ANGEBOT])
        self.assertEqual(ergebnis["guthaben_cent"], 2350)
        self.assertEqual(ergebnis["tage"][0]["gericht"], "Nudeln")
        self.assertEqual(ergebnis["tage"][0]["preis_cent"], 380)
        self.assertIn("Anderes Menü", ergebnis["tage"][3]["hinweis"])

    def test_geaenderte_seite_ist_unbekannt_nie_kein_angebot(self):
        for snap, text in [
            (woche(), "Keine Menüzellen"),  # L15: umbenannte oder leere Speiseplan-Tabelle
            (woche(zelle(MO, 1, kategorie="Mittag neu")), "Menüzeile"),
            (woche(zelle(MO, 1), marker="anders"), "Bestellmarkierung"),
            ({"items": "kaputt"}, "nicht lesbar"),
        ]:
            with self.subTest(text=text), self.assertRaisesRegex(mensamax.MensaMaxFehler, text):
                mensamax.woche_auswerten(snap, MO)

    def test_woche_ohne_ausgabe_ist_kein_angebot(self):
        # Bens Meldung 12/2026: Betriebsferien zeigt MensaMax mit "Keine Ausgabe" statt Menüzellen.
        ergebnis = mensamax.woche_auswerten(woche_geschlossen(MO), MO)
        self.assertEqual([t["status"] for t in ergebnis["tage"]], [regeln.KEIN_ANGEBOT] * 7)
        self.assertEqual([t["datum"] for t in ergebnis["tage"]], [MO + timedelta(i) for i in range(7)])
        self.assertEqual(ergebnis["tage"][0]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        self.assertEqual(ergebnis["guthaben_cent"], 2350)
        self.assertEqual({t["status"] for t in mensamax.woche_auswerten(woche_geschlossen(MO, tage=7), MO)["tage"]},
                         {regeln.KEIN_ANGEBOT})  # mit Wochenende
        # Review PR #32: Gründe je Tag; ohne Grund nur der Kurztext; das Wochenende nur bei gleichem Grund mit Grund.
        gemischt = woche_geschlossen(MO)
        gemischt["koepfe"][1]["geschlossen"] = [{"text": "Keine Ausgabe Inventur", "zeile": 0}]
        gemischt["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 0}]
        tage = mensamax.woche_auswerten(gemischt, MO)["tage"]
        self.assertEqual({t["status"] for t in tage}, {regeln.KEIN_ANGEBOT})
        self.assertEqual([t["hinweis"] for t in tage], ["Keine Ausgabe (Weihnachts-Betriebsferien)", "Keine Ausgabe (Inventur)",
                                                        "Keine Ausgabe", "Keine Ausgabe (Weihnachts-Betriebsferien)",
                                                        "Keine Ausgabe (Weihnachts-Betriebsferien)", "Keine Ausgabe", "Keine Ausgabe"])
        self.assertEqual([t["hinweis"] for t in mensamax.woche_auswerten(woche_geschlossen(MO, grund=""), MO)["tage"]],
                         ["Keine Ausgabe"] * 7)
        self.assertEqual(mensamax.woche_auswerten(woche_geschlossen(MO), MO)["tage"][6]["hinweis"],
                         "Keine Ausgabe (Weihnachts-Betriebsferien)")

    def test_woche_ohne_ausgabe_mit_mehreren_menuezeilen(self):
        # Bens Meldung 16.12.2026: In den Weihnachtsferien steht "Keine Ausgabe" je Tag in jeder Menüzeile (Kita und Tagesessen).
        # Das ist kein Seitenwechsel: die Meldung der Kita-Zeile zählt, die der anderen Zeile wird nicht gewertet.
        snap = woche_geschlossen(MO)
        for kopf in snap["koepfe"]:
            kopf["geschlossen"] = [{"text": "Keine Ausgabe Weihnachts-Betriebsferien", "zeile": 0},
                                   {"text": "Keine Ausgabe Weihnachts-Betriebsferien", "zeile": 1}]
        tage = mensamax.woche_auswerten(snap, MO)["tage"]
        self.assertEqual({t["status"] for t in tage}, {regeln.KEIN_ANGEBOT})
        self.assertEqual(tage[0]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        # Reihenfolge egal; der Grund kommt aus der Kita-Zeile.
        snap["koepfe"][1]["geschlossen"] = [{"text": "Keine Ausgabe Inventur Frühstück", "zeile": 1},
                                            {"text": "Keine Ausgabe Inventur", "zeile": 0}]
        self.assertEqual(mensamax.woche_auswerten(snap, MO)["tage"][1]["hinweis"], "Keine Ausgabe (Inventur)")

    def test_woche_ohne_ausgabe_nur_bei_eindeutiger_seite(self):
        # Fehlt einem Tag seine Meldung, steht eine Meldung ohne Tag, liegt ein Kopf außerhalb der Woche oder fehlt ein Werktag,
        # bleibt die Woche "Seitenaufbau unbekannt" (L15) – nie "kein Angebot". Review PR #32: Zuordnung je Tag, nicht nur Anzahl.
        ein_tag_ohne = woche_geschlossen(MO)
        ein_tag_ohne["koepfe"][4]["geschlossen"] = []
        fremder_kopf = woche_geschlossen(MO)
        fremder_kopf["koepfe"][4]["text"] = "Fr, 11.12.2026"
        doppelter_kopf = woche_geschlossen(MO)
        doppelter_kopf["koepfe"][4]["text"] = doppelter_kopf["koepfe"][3]["text"]
        unlesbar = woche_geschlossen(MO)
        unlesbar["koepfe"][0]["text"] = "Montag"
        andere_zeile = woche_geschlossen(MO)
        andere_zeile["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 1}]
        ohne_zeile = woche_geschlossen(MO)
        ohne_zeile["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": None}]
        nur_andere_zeile_mit_fremder = woche_geschlossen(MO)
        nur_andere_zeile_mit_fremder["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 1}, {"text": "Keine Ausgabe", "zeile": 1}]
        zweite_ohne_zeile = woche_geschlossen(MO)
        zweite_ohne_zeile["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 0}, {"text": "Keine Ausgabe", "zeile": None}]
        zeile_ausserhalb = woche_geschlossen(MO)
        zeile_ausserhalb["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 0}, {"text": "Keine Ausgabe", "zeile": 5}]
        alte_form = woche_geschlossen(MO)
        alte_form["koepfe"][2]["geschlossen"] = ["Keine Ausgabe"]
        for name, snap in [("ein Tag ohne Meldung", ein_tag_ohne),
                           ("vier Meldungen und eine fremde", {**ein_tag_ohne, "fremd": 1}),
                           ("zwei Meldungen unter einem Kopf", woche_geschlossen(MO, je_kopf=2)),
                           ("Meldung ohne Tag", woche_geschlossen(MO, fremd=1)),
                           ("nur Montag", woche_geschlossen(MO, tage=1)),
                           ("andere Menüzeile", andere_zeile), ("ohne Menüzeile", ohne_zeile), ("Text statt Meldung", alte_form),
                           ("zwei Meldungen nur in anderer Zeile", nur_andere_zeile_mit_fremder),
                           ("zweite Meldung ohne Zeile", zweite_ohne_zeile), ("zweite Meldung in unbekannter Zeile", zeile_ausserhalb),
                           # Review PR #32: Die Kita-Zeile muss sichtbar beschriftet (None = unsichtbar) und eindeutig sein.
                           ("Kita-Zeile unsichtbar", {**woche_geschlossen(MO), "zeilen": [None, "Frühstück"]}),
                           ("Kita-Zeile doppelt", {**woche_geschlossen(MO), "zeilen": [mensamax.MENUE, mensamax.MENUE]}),
                           ("Zeilen fehlen", {k: v for k, v in woche_geschlossen(MO).items() if k != "zeilen"}),
                           ("Zeile als Wahrheitswert", {**woche_geschlossen(MO), "zeilen": ["Frühstück", mensamax.MENUE],
                                                        "koepfe": [{**k, "geschlossen": [{"text": "Keine Ausgabe", "zeile": True}]}
                                                                   for k in woche_geschlossen(MO)["koepfe"]]}),
                           ("Kopf außerhalb", fremder_kopf), ("Kopf doppelt", doppelter_kopf), ("Kopf unlesbar", unlesbar),
                           ("keine Köpfe", {**woche_geschlossen(MO), "koepfe": []}),
                           ("kaputte Werte", {**woche_geschlossen(MO), "koepfe": ["Mo, 30.11.2026"]}),
                           ("fremd fehlt", {k: v for k, v in woche_geschlossen(MO).items() if k != "fremd"}),
                           ("ohne Felder", woche())]:
            with self.subTest(name), self.assertRaisesRegex(mensamax.MensaMaxFehler, "Keine Menüzellen"):
                mensamax.woche_auswerten(snap, MO)
        # Mit Menüzellen gilt die bisherige Auswertung je Tag; "Keine Ausgabe" an einzelnen Tagen ändert daran nichts.
        teilweise = {**woche(zelle(MO, 1, klassen=("speiseplan-menue", "tdselected"))), "koepfe": [], "fremd": 3}
        self.assertEqual(mensamax.woche_auswerten(teilweise, MO)["tage"][0]["status"], regeln.BESTELLT)

    def test_doppelte_menues_sind_unbekannt(self):
        ergebnis = mensamax.woche_auswerten(woche(zelle(MO, 1), zelle(MO, 2)), MO)
        self.assertIsNone(ergebnis["tage"][0]["status"])

    def test_menuezelle_ohne_zeile_ist_unbekannt(self):
        # Codex-Review PR #7: Fehlt die Zeilenbeschriftung einer Zelle, darf der Tag nie "Kein Angebot" zeigen.
        for kategorie in (None, ""):
            with self.subTest(kategorie=kategorie):
                snap = woche(zelle(MO, 1), zelle(MO + timedelta(1), 2, kategorie=kategorie),
                             zelle(MO + timedelta(2), 3, kategorie=kategorie, klassen=("speiseplan-menue", "tdselected")),
                             zelle(MO + timedelta(3), 4), zelle(MO + timedelta(3), 5, kategorie=kategorie))
                tage = mensamax.woche_auswerten(snap, MO)["tage"]
                self.assertEqual(tage[0]["status"], regeln.NICHT_BESTELLT)
                for i in (1, 2, 3):
                    self.assertIsNone(tage[i]["status"], i)
                    self.assertIn("Menüzeile", tage[i]["hinweis"])
                self.assertEqual(tage[4]["status"], regeln.KEIN_ANGEBOT)
        # Ein erkanntes, bestelltes Kita-Menü bleibt bestellt, auch neben einer Zelle ohne Zeile.
        bestellt = woche(zelle(MO, 1, klassen=("speiseplan-menue", "tdselected")), zelle(MO, 2, kategorie=None))
        self.assertEqual(mensamax.woche_auswerten(bestellt, MO)["tage"][0]["status"], regeln.BESTELLT)
        # Wiederholte Auswertung liefert dasselbe.
        self.assertEqual(mensamax.woche_auswerten(bestellt, MO), mensamax.woche_auswerten(bestellt, MO))

    def test_unplausibler_preis_macht_nur_den_tag_unbekannt(self):
        # Codex-Review PR #7: 120,00 € wurde gespeichert und blockierte danach alle Datenansichten.
        snap = woche(zelle(MO, 1, klassen=("speiseplan-menue", "tdselected"), preis="120,00 €"),
                     zelle(MO + timedelta(1), 2, preis="-3,80 €"), zelle(MO + timedelta(2), 3))
        for _ in range(2):
            tage = mensamax.woche_auswerten(snap, MO)["tage"]
            for i in (0, 1):
                self.assertIsNone(tage[i]["status"])
                self.assertIsNone(tage[i]["preis_cent"])
                self.assertIn("Preis", tage[i]["hinweis"])
            self.assertEqual((tage[2]["status"], tage[2]["preis_cent"]), (regeln.NICHT_BESTELLT, 380))

    def test_nicht_lesbarer_preis_betrifft_nur_diesen_tag(self):
        # Codex-Review PR #7 (8451a43): kein ValueError für die ganze Woche, kein "Browser nicht startbar".
        for preis in ("1..2,00 €", ".,50 €", "1.2.3,00 €"):
            with self.subTest(preis=preis):
                with self.assertRaises(ValueError):
                    mensamax.cents(preis)
                w = mensamax.woche_auswerten(woche(zelle(MO, 1, preis=preis, klassen=("speiseplan-menue", "tdselected")),
                                                   zelle(MO + timedelta(1), 2, klassen=("speiseplan-menue", "tdselected")),
                                                   konto=f"Kontostand: {preis}"), MO)
                self.assertIsNone(w["tage"][0]["status"])
                self.assertIn("nicht plausibel", w["tage"][0]["hinweis"])
                self.assertEqual(w["tage"][1]["status"], regeln.BESTELLT)  # anderer Tag bleibt gelesen
                self.assertIsNone(w["guthaben_cent"])  # Guthaben unbekannt statt Fehler

    def test_cents(self):
        self.assertEqual(mensamax.cents("Guthaben 1.234,50 €"), 123450)
        self.assertEqual(mensamax.cents("-3,80 €"), -380)
        self.assertIsNone(mensamax.cents("kein Betrag"))


class MensaMaxSpeichern(LesebetriebMitSpeicher):
    WOCHEN = [MO, MO + timedelta(7)]

    @staticmethod
    def essen(d, kind, tag, jetzt):
        plan = regeln.gueltiger_plan(d, kind, tag)
        return regeln.essensstatus(plan, regeln.essen_eintrag(d, kind, tag), jetzt, regeln.Einstellungen())

    def speichern(self, ergebnis, jetzt=JETZT):
        return abruf.mensamax_speichern(self.speicher, self.quellen.mensamax, ergebnis, self.WOCHEN, jetzt)

    def ergebnis(self, ben_fehler="MensaMax nicht eindeutig erreichbar."):
        anna = mensamax.woche_auswerten(woche(*[zelle(MO + timedelta(i), i, klassen=("speiseplan-menue", "tdselected"))
                                                 for i in range(5)]), MO)
        anna2 = mensamax.woche_auswerten(woche(*[zelle(MO + timedelta(7 + i), i) for i in range(5)]), MO + timedelta(7))
        return {"anna": {"wochen": {MO: anna, MO + timedelta(7): anna2}},
                "ben": {"wochen": {MO: ben_fehler, MO + timedelta(7): ben_fehler}}}

    def test_neuester_abruf_auch_nach_der_herbst_zeitumstellung(self):
        # Codex-Review PR #7 (nach Runde 4): 02:05+01:00 ist neuer als 02:55+02:00, als Text aber kleiner.
        frueher = datetime(2026, 10, 25, 2, 55, tzinfo=regeln.ZEITZONE)            # erstes 02:55 (Sommerzeit)
        spaeter = datetime(2026, 10, 25, 2, 5, fold=1, tzinfo=regeln.ZEITZONE)     # zweites 02:05 (Winterzeit)
        self.assertLess(frueher.timestamp(), spaeter.timestamp())  # gleiche Zone: Python vergleicht sonst die Wanduhrzeit
        tag = date(2026, 10, 26)
        for reihenfolge in ((frueher, spaeter), (spaeter, frueher)):  # Speicherreihenfolge spielt keine Rolle
            with self.subTest(reihenfolge=[z.isoformat() for z in reihenfolge]), tempfile.TemporaryDirectory() as ordner:
                s = speicher_modul.Speicher(ordner, self.roh, echt=True)
                for zeit in reihenfolge:
                    if zeit is frueher:
                        tage = [{"datum": tag, "status": regeln.NICHT_BESTELLT}]
                        guthaben = 1000
                    else:
                        tage = [{"datum": tag, "status": None, "hinweis": "MensaMax nicht eindeutig erreichbar."}]
                        guthaben = 500
                    self.assertTrue(s.essen_speichern("anna", tage, guthaben, zeit, ANNA_KONTO))
                d = s.daten()
                eintrag = regeln.essen_eintrag(d, "anna", tag)
                self.assertTrue(eintrag.get("abruf_fehler"), eintrag)  # nie das ältere "nicht bestellt"
                self.assertEqual([g["betrag_cent"] for g in d["essen"]["guthaben"]], [500])

    def test_fehler_eines_kindes_ist_stand_unbekannt_nie_nicht_bestellt(self):
        meldungen = self.speichern(self.ergebnis())
        self.assertEqual(sum("Stand unbekannt" in m for m in meldungen), 2)
        d = self.speicher.daten()
        anna = regeln.essen_eintrag(d, "anna", JETZT.date())
        self.assertEqual(anna["status"], regeln.BESTELLT)
        ben = regeln.essen_eintrag(d, "ben", JETZT.date())
        self.assertTrue(ben["abruf_fehler"])
        self.assertNotIn("status", ben)
        self.assertEqual(d["essen"]["guthaben"], [{"kind": "anna", "betrag_cent": 2350, "abgerufen": JETZT}])
        # Regel: Kita und Essen geplant, Abruf fehlgeschlagen -> "Mittagessen prüfen", nie "Essen fehlt"
        ergebnis = self.essen(d, "ben", JETZT.date(), JETZT)
        self.assertEqual((ergebnis.status, ergebnis.hinweis), (regeln.UNBEKANNT, regeln.MITTAGESSEN_PRUEFEN))
        self.assertEqual(self.essen(d, "anna", MO + timedelta(7), JETZT).hinweis, regeln.ESSEN_FEHLT)

    def test_unplausibler_preis_blockiert_die_ansichten_nicht(self):
        # Codex-Review PR #7: Nach dem Abruf muss speicher.daten() weiter funktionieren.
        teuer = mensamax.woche_auswerten(woche(zelle(date(2026, 12, 3), 1, klassen=("speiseplan-menue", "tdselected"),
                                                     preis="120,00 €")), MO)
        meldungen = self.speichern({"anna": {"wochen": {MO: teuer}}, "ben": {"wochen": {MO: teuer}}})
        self.assertTrue(any("Stand unbekannt" in m for m in meldungen), meldungen)
        d = self.speicher.daten()
        self.assertTrue(regeln.essen_eintrag(d, "anna", date(2026, 12, 3))["abruf_fehler"])

    def test_verworfenes_speichern_ist_kein_erfolg(self):
        # Claude-Review PR #7 (Runde 1): Zuordnung während des Abrufs geändert -> nichts gespeichert, kein "gelesen".
        f = self.speicher.familie()
        f["kinder"] = [{k: v for k, v in kind.items() if k != "mensamax"} for kind in f["kinder"]]
        self.speicher.familie_speichern(f, f["stand"])
        for _ in range(2):
            meldungen = self.speichern(self.ergebnis())
            self.assertEqual(len(meldungen), 4)
            self.assertTrue(all("Stand unbekannt" in m and "nicht gespeichert" in m for m in meldungen), meldungen)
        self.assertEqual(self.speicher.daten()["essen"]["eintraege"], [])
        self.assertFalse(any(p["ok"] for p in self.speicher.protokoll()))

    def test_neuer_abruf_ersetzt_den_stand_und_der_verlauf_bleibt(self):
        self.speichern(self.ergebnis())
        ok = mensamax.woche_auswerten(woche(*[zelle(MO + timedelta(i), i) for i in range(5)]), MO)
        self.speichern({"anna": {"wochen": {MO: "Fehler"}}, "ben": {"wochen": {MO: ok, MO + timedelta(7): ok}}},
                       JETZT + timedelta(hours=1))
        d = self.speicher.daten()
        self.assertTrue(regeln.essen_eintrag(d, "anna", JETZT.date())["abruf_fehler"])
        self.assertEqual(regeln.essen_eintrag(d, "ben", JETZT.date())["status"], regeln.NICHT_BESTELLT)
        with closing(speicher_modul.sqlite3.connect(self.speicher.pfad)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM abruf_essen WHERE kind='anna' AND datum='2026-12-03'").fetchone()[0], 2)

    def test_zu_alter_stand_nach_30_stunden(self):
        self.speichern(self.ergebnis())
        d = self.speicher.daten()
        self.assertEqual(self.essen(d, "anna", JETZT.date(), JETZT + timedelta(hours=31)).hinweis, regeln.MITTAGESSEN_PRUEFEN)

    def test_aufbewahrung_ein_jahr_und_loeschen(self):
        alt = JETZT - timedelta(days=400)
        self.speichern(self.ergebnis(), alt)
        self.speicher.protokollieren("google", "familie", True, "1 Termine", alt)
        self.speichern(self.ergebnis())
        self.assertGreater(self.speicher.aufraeumen(JETZT), 0)
        with closing(speicher_modul.sqlite3.connect(self.speicher.pfad)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM abruf_essen WHERE abgerufen < '2026-01-01'").fetchone()[0], 0)
        self.assertTrue(self.speicher.protokoll())
        self.speicher.abrufe_loeschen()
        d = self.speicher.daten()
        self.assertEqual((d["essen"]["eintraege"], d["essen"]["guthaben"], self.speicher.protokoll()), ([], [], []))

    def test_simulator_buchungen_gelten_im_lesebetrieb_nicht(self):
        self.speicher.sim_buchen("ben", "2026-12-03", "anfrage-1", JETZT)
        self.assertIsNone(regeln.essen_eintrag(self.speicher.daten(), "ben", JETZT.date()))

    def test_lesen_ohne_kennwort_meldet_fehler_ohne_browserklick(self):
        class KeinPortal:
            def __init__(self, *args):
                raise AssertionError("ohne Kennwort darf keine Anmeldung versucht werden")

        class Browser:
            def new_context(self, **_):
                raise AssertionError("kein Kontext ohne Kennwort")

            def close(self):
                pass

        class Treiber:
            chromium = type("C", (), {"launch": staticmethod(lambda **_: Browser())})()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        fake = type("pw", (), {"sync_playwright": staticmethod(Treiber), "Error": Exception})
        with patch.dict("sys.modules", {"playwright": type("p", (), {})(), "playwright.sync_api": fake}):
            ergebnis = mensamax.lesen(self.quellen.mensamax, geheim.Speicherintern(), self.WOCHEN, portal=KeinPortal)
        self.assertIn("Kennwort fehlt", ergebnis["anna"]["wochen"][MO])

        # Claude-Review PR #7 (Schleife, Runde 3): Ein Fehler des Anmeldespeichers betrifft nur dieses Kind.
        class Ablage(geheim.Speicherintern):
            def lesen(self, name):
                if name == ANNA_KONTO:
                    raise geheim.GeheimFehler("Windows-Anmeldespeicher nicht lesbar.")
                return super().lesen(name)

        with patch.dict("sys.modules", {"playwright": type("p", (), {})(), "playwright.sync_api": fake}):
            ergebnis = mensamax.lesen(self.quellen.mensamax, Ablage(), self.WOCHEN, portal=KeinPortal)
        self.assertEqual(set(ergebnis["anna"]["wochen"].values()), {"Windows-Anmeldespeicher nicht lesbar."})
        self.assertIn("Kennwort fehlt", ergebnis["ben"]["wochen"][MO])  # das andere Kind wird weiter bearbeitet


# ---------------------------------------------------------------- Server im Lesebetrieb
class LesebetriebServer(test_api.ServerTest):
    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.zustand = server.Zustand(None, dict(test_api.CODES), JETZT, self.ordner.name, basis_roh=familie_roh(), echt=True)
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        # Ein Abruf in einem anderen Prozess schreibt über einen eigenen Speicher in dieselbe Datenbank.
        self.abruf = speicher_modul.Speicher(self.ordner.name, familie_roh(), echt=True)

    def json(self, pfad, keks):
        antwort, inhalt = self.anfrage("GET", pfad, keks=keks)
        self.assertEqual(antwort.status, 200, inhalt)
        return json.loads(inhalt)

    def test_kennzeichnung_und_keine_daten_aus_datei_oder_simulator(self):
        keks = self.anmelden(test_api.ELTERN)
        self.assertEqual(self.json("/api/sitzung", keks)["lesebetrieb"], True)
        tag = self.json("/api/tag?datum=2026-12-03", keks)
        self.assertEqual((tag["beispieldaten"], tag["lesebetrieb"]), (False, True))
        self.assertNotIn("aus der Datei", json.dumps(tag))
        self.assertEqual({k["essen"]["status"] for k in tag["tag"]["kinder"]}, {regeln.UNBEKANNT})

    def test_bestellen_abbestellen_umplanen_gesperrt(self):
        eltern, familie = self.anmelden(test_api.ELTERN), self.anmelden(test_api.FAMILIE)
        tage = {"aktion": "bestellen", "tage": [{"kind": "anna", "datum": "2026-12-04"}]}
        for methode, pfad in [("POST", "/api/essen/vorschau"), ("POST", "/api/essen/bestellen"),
                              ("POST", "/api/termine/gabc/vorschau"), ("PUT", "/api/termine/gabc")]:
            with self.subTest(pfad=pfad):
                antwort, inhalt = self.anfrage(methode, pfad, tage, keks=eltern)
                self.assertEqual(antwort.status, 409)
                self.assertIn("Lesebetrieb", json.loads(inhalt)["fehler"])
                antwort, _ = self.anfrage(methode, pfad, tage, keks=familie)  # Küchentablet: ebenso gesperrt
                self.assertEqual(antwort.status, 409)
                antwort, _ = self.anfrage(methode, pfad, tage)
                self.assertEqual(antwort.status, 401)
        with closing(speicher_modul.sqlite3.connect(self.abruf.pfad)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_bestellungen").fetchone()[0], 0)

    def test_neuer_abruf_wird_ohne_neustart_angezeigt_kuechentablet_ohne_private_titel(self):
        familie = self.anmelden(test_api.FAMILIE)
        termine, _ = google_kalender.umwandeln([
            ereignis(id="a", summary="Zahnarzt Mama", visibility="private"),
            ereignis(id="b", summary="Elternabend")], "mama-privat", {}, VON, BIS)
        self.abruf.google_verbindung_setzen("standard", "v1")
        self.abruf.kalender_speichern("mama-privat", JETZT, termine, VON, BIS, quelle=self.abruf.kalender_kennzeichen()["mama-privat"])
        anna = mensamax.woche_auswerten(woche(zelle(JETZT.date(), 1, klassen=("speiseplan-menue", "tdselected"))), MO)
        self.abruf.essen_speichern("anna", anna["tage"], anna["guthaben_cent"], JETZT, ANNA_KONTO)
        roh = json.dumps(self.json("/api/tag?datum=2026-12-03", familie))
        self.assertIn("Elternabend", roh)
        self.assertIn("Privater Termin", roh)
        self.assertNotIn("Zahnarzt", roh)
        self.assertIn("2350", roh)  # Guthaben sieht das Küchentablet seit 07.12.2026 wie die Eltern
        eltern = self.json("/api/tag?datum=2026-12-03", self.anmelden(test_api.ELTERN))
        self.assertEqual({k["id"]: k["essen"]["status"] for k in eltern["tag"]["kinder"]},
                         {"anna": regeln.BESTELLT, "ben": regeln.UNBEKANNT})

    def test_start_ohne_datenordner_verweigert(self):
        with self.assertRaisesRegex(server.zugang.ZugangFehler, "Datenordner"):
            server.Zustand(None, dict(test_api.CODES), JETZT, None, basis_roh=familie_roh(), echt=True)


# ---------------------------------------------------------------- Zugangsdaten-Ablage
class Geheimablage(unittest.TestCase):
    def test_ordner_ablage(self):
        with tempfile.TemporaryDirectory() as ordner:
            Path(ordner).chmod(0o700)
            ablage = geheim.Ordner(ordner)
            self.assertIsNone(ablage.lesen("mensamax/p1/kita/anna-test"))
            ablage.schreiben("mensamax/p1/kita/anna-test", "erfunden")
            self.assertEqual(ablage.lesen("MensaMax/P1/Kita/anna-test"), "erfunden")
            dateien = list(Path(ordner).iterdir())
            self.assertEqual(len(dateien), 1)
            self.assertNotIn("anna", dateien[0].name)  # Dateiname verrät das Konto nicht
            self.assertTrue(ablage.loeschen("mensamax/p1/kita/anna-test"))
            with self.assertRaises(geheim.GeheimFehler):
                ablage.lesen("../x")

    def test_zwei_datenordner_teilen_sich_keine_zugaenge(self):
        # Codex-Review PR #7 (8451a43): Widerruf, Trennen und wartende Anmeldungen bleiben in ihrem Datenordner.
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b, tempfile.TemporaryDirectory() as g:
            Path(g).chmod(0o700)
            for gemeinsam in (geheim.Speicherintern(), geheim.Ordner(g)):
                with self.subTest(ablage=type(gemeinsam).__name__):
                    sa = speicher_modul.Speicher(a, familie_roh(), echt=True)
                    sb = speicher_modul.Speicher(b, familie_roh(), echt=True)
                    ga, gb = geheim.fuer_datenordner(sa, gemeinsam), geheim.fuer_datenordner(sb, gemeinsam)
                    self.assertNotEqual(ga.kennung, gb.kennung)
                    self.assertEqual(ga.kennung, geheim.fuer_datenordner(sa, gemeinsam).kennung)  # bleibt gleich
                    for bereich, wert in ((ga, "a"), (gb, "b")):
                        bereich.schreiben("google/standard", wert)
                        bereich.schreiben(ANNA_KONTO, wert)
                    self.assertEqual((ga.lesen("google/standard"), gb.lesen("google/standard")), ("a", "b"))
                    self.assertTrue(gb.loeschen("google/standard"))  # "Trennen" in B
                    self.assertEqual(ga.lesen("google/standard"), "a")
                    with redirect_stdout(io.StringIO()):
                        einrichten.widerrufen(ga, sa, Path(a))  # vollständiger Widerruf in A
                    self.assertIsNone(ga.lesen(ANNA_KONTO))
                    self.assertEqual(gb.lesen(ANNA_KONTO), "b")  # B bleibt unberührt
                    # Eine in B wartende Einrichtung speichert in B; A bleibt nach seinem Widerruf leer.
                    self.assertTrue(einrichten.schreiben_ohne_widerruf(gb, sb, "google/standard", "b2", sb.widerruf_stand()))
                    self.assertIsNone(ga.lesen("google/standard"))
                    self.assertEqual(gemeinsam.alle_loeschen(), 2)  # beide Einträge von B

    def test_unter_windows_nur_der_anmeldespeicher(self):
        # Codex-Review PR #7: HOMEBASE_GEHEIMORDNER darf unter Windows keine Klartext-Dateiablage wählen.
        with tempfile.TemporaryDirectory() as ordner:
            Path(ordner).chmod(0o700)
            with patch.object(geheim.os, "name", "nt"), patch.dict("os.environ", {"HOMEBASE_GEHEIMORDNER": ordner}):
                for _ in range(2):
                    with self.assertRaisesRegex(geheim.GeheimFehler, "Windows-Anmeldespeicher"):
                        geheim.standard()
            self.assertEqual(list(Path(ordner).iterdir()), [])
            with patch.object(geheim.os, "name", "nt"), patch.dict("os.environ", {}, clear=True), \
                    patch.object(geheim, "Windows", return_value="windows-ablage"):
                self.assertEqual(geheim.standard(), "windows-ablage")
            if __import__("os").name != "nt":  # Ordnerrechte 700 lassen sich nur unter Linux/macOS setzen
                with patch.dict("os.environ", {"HOMEBASE_GEHEIMORDNER": ordner}):
                    self.assertIsInstance(geheim.standard(), geheim.Ordner)

    def test_schreibfehler_der_ordnerablage_werden_verstaendlich(self):
        with tempfile.TemporaryDirectory() as ordner:
            Path(ordner).chmod(0o700)
            ablage = geheim.Ordner(ordner)
            with patch.object(geheim.os, "replace", side_effect=PermissionError("verweigert")), \
                    self.assertRaisesRegex(geheim.GeheimFehler, "nicht gespeichert"):
                ablage.schreiben("mensamax/p1/kita/anna-test", "erfunden")
            self.assertIsNone(ablage.lesen("mensamax/p1/kita/anna-test"))

    def test_ordner_ohne_zugriff_fuer_homebase_wird_beim_start_abgelehnt(self):
        # Codex-Review PR #18: z. B. nach einem Umzug gehört der Ordner noch root; nicht erst beim ersten Abruf scheitern.
        with tempfile.TemporaryDirectory() as ordner:
            Path(ordner).chmod(0o700)
            with patch.object(geheim.os, "access", return_value=False), \
                    self.assertRaisesRegex(geheim.GeheimFehler, "nicht les- und beschreibbar.*chown"):
                geheim.Ordner(ordner)

    @unittest.skipIf(__import__("os").name == "nt", "Dateirechte nur unter Linux/macOS")
    def test_offener_ordner_wird_abgelehnt(self):
        with tempfile.TemporaryDirectory() as ordner:
            Path(ordner).chmod(0o755)
            with self.assertRaisesRegex(geheim.GeheimFehler, "700"):
                geheim.Ordner(ordner)


# ---------------------------------------------------------------- Befehl "abruf"
class AbrufBefehl(unittest.TestCase):
    def test_beispieldaten_sind_fuer_echte_quellen_gesperrt(self):
        with tempfile.TemporaryDirectory() as ordner, redirect_stderr(io.StringIO()) as fehler, \
                patch.dict("os.environ", {"HOMEBASE_DATEN": str(daten.STANDARD_DATEI), "HOMEBASE_DATENORDNER": ordner}):
            self.assertEqual(abruf.main(["google"]), 2)
        self.assertIn("eigene Familiendatei", fehler.getvalue())

    def test_unbekannter_befehl(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(abruf.main(["bestellen"]), 2)

    def test_protokoll_ohne_inhalte(self):
        with tempfile.TemporaryDirectory() as ordner:
            datei = Path(ordner) / "familie.json"
            datei.write_text(json.dumps(familie_roh()), encoding="utf-8")
            s = speicher_modul.Speicher(ordner, familie_roh(), echt=True)
            s.protokollieren("google", "familie", True, "3 Termine", JETZT)
            with redirect_stdout(io.StringIO()) as aus, \
                    patch.dict("os.environ", {"HOMEBASE_DATEN": str(datei), "HOMEBASE_DATENORDNER": ordner}):
                self.assertEqual(abruf.main(["protokoll"]), 0)
            self.assertIn("3 Termine", aus.getvalue())

    def mensamax_main(self, lesen):
        """abruf.main(["mensamax"]) mit erfundener Familie; lesen ersetzt den Lesedienst (kein Browser)."""
        with tempfile.TemporaryDirectory() as ordner:
            datei = Path(ordner) / "familie.json"
            datei.write_text(json.dumps(familie_roh()), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as aus, \
                    patch.dict("os.environ", {"HOMEBASE_DATEN": str(datei), "HOMEBASE_DATENORDNER": ordner}), \
                    patch.object(abruf, "playwright_pruefen"), \
                    patch.object(abruf.geheim_modul, "fuer_datenordner", return_value=geheim.Speicherintern()), \
                    patch.object(mensamax, "lesen", side_effect=lesen):
                return abruf.main(["mensamax"]), aus.getvalue()

    def test_mensamax_ohne_gelesene_woche_ist_kein_teilabruf(self):
        # Codex-Review PR #18: Startet der Browser gar nicht, ist das kein Teilabruf (1), sondern 4: Der Zeitplan holt nach.
        def kaputt(*_a, **_k):
            raise RuntimeError("Browser startet nicht")
        rc, aus = self.mensamax_main(kaputt)
        self.assertEqual(rc, abruf.NICHTS_GELESEN, aus)
        self.assertIn("nicht startbar", aus)

        # Eine Woche gelesen, die andere unbekannt: Teilabruf (1).
        def teils(konten, _geheim, wochen, _kanal, **_k):
            tage = [{"datum": wochen[0] + timedelta(days=i), "status": "bestellt"} for i in range(7)]
            return {k.kind: {"wochen": {wochen[0]: {"tage": tage, "guthaben_cent": None},
                                        wochen[1]: "Speiseplan nicht lesbar."}} for k in konten}
        rc, aus = self.mensamax_main(teils)
        self.assertEqual(rc, 1, aus)
        self.assertIn(": gelesen", aus)

    def test_zweiter_abruf_gleichzeitig_wird_abgelehnt(self):
        with tempfile.TemporaryDirectory() as ordner:
            with abruf.allein(Path(ordner)):
                with self.assertRaisesRegex(abruf.AbrufFehler, "anderer Abruf"):
                    with abruf.allein(Path(ordner)):
                        pass


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------- MensaMax: Lesecode im Browser (lokale Testseite)
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    sync_playwright = None

PFLICHT = __import__("os").environ.get("HOMEBASE_UI_PFLICHT") == "1"


class LokalesPortal(mensamax.Portal):
    """Überspringt die Anmeldung; die Wochenseite ist eine erfundene lokale Seite wie in test_mensa.py."""

    def __init__(self, page):
        self.page = self.frame = page


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class LesebetriebImBrowser(unittest.TestCase):
    SEITE = """
        <span id="lblWoche">30.11.2026 - 06.12.2026</span>
        <span class="tdselected"></span><span>= bereits bestellt</span>
        <span id="lblKontostand">Guthaben 40,00 €</span>
        <table>
          <tr><td class="menueCell">Tagesessen Kita</td>
            <td id="td20261130_1" class="{klasse} tdSelected"><ul><li>Reis<sup class="zusatzstoffe">1</sup></li></ul>
              <span class="menue-preis">4,00 €</span><table><tr><td title="Stornieren">●</td></tr></table></td>
            <td id="td20261201_2" class="{klasse}"><ul><li>Suppe</li></ul><span class="menue-preis">3,50 €</span>
              <table><tr><td title="Bestellen">●</td></tr></table></td>
          </tr>
        </table>"""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        # Microsoft Edge wie in der CI; lokal ersatzweise der von Playwright installierte oder ein angegebener Chromium.
        eigener = __import__("os").environ.get("HOMEBASE_TEST_BROWSER")
        versuche = [{"channel": "msedge"}] + ([] if PFLICHT else [{}] + ([{"executable_path": eigener}] if eigener else []))
        for optionen in versuche:
            try:
                cls.browser = cls.pw.chromium.launch(**optionen)
                return
            except Exception as fehler:  # noqa: BLE001
                letzter = fehler
        cls.pw.stop()
        if PFLICHT:
            raise letzter
        raise unittest.SkipTest("Kein Browser startbar")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def lesen(self, klasse):
        seite = self.browser.new_page()
        self.addCleanup(seite.close)
        seite.set_content(self.SEITE.format(klasse=klasse))
        return LokalesPortal(seite).woche_lesen(MO)

    def test_liest_bestellt_und_nicht_bestellt(self):
        ergebnis = self.lesen("speiseplan-menue")
        self.assertEqual([t["status"] for t in ergebnis["tage"][:3]], [regeln.BESTELLT, regeln.NICHT_BESTELLT, regeln.KEIN_ANGEBOT])
        self.assertEqual(ergebnis["tage"][0]["gericht"], "Reis")  # Zusatzstoffe entfernt
        self.assertEqual((ergebnis["tage"][0]["preis_cent"], ergebnis["guthaben_cent"]), (400, 4000))

    def geschlossene_seite(self, tage=5, zusatz="", feld='Keine Ausgabe<br><br>Weihnachts-Betriebsferien<br><img alt="">',
                           zeile="Tagesessen Kita", weitere_zeilen="", kopf="<th>{}</th>"):
        """Aufbau wie bei MensaMax (Bens Screenshot 12/2026): Tagesköpfe, je Tag "Keine Ausgabe", Grund und Bild, keine Menüzelle."""
        felder = "".join(f"<td>{feld}</td>" for _ in range(tage))
        koepfe = "".join(kopf.format(f"{t}, {MO + timedelta(i):%d.%m.%Y}") for i, t in enumerate("Mo Di Mi Do Fr".split()[:tage]))
        seite = self.browser.new_page()
        self.addCleanup(seite.close)
        seite.set_content(f"""
            <span id="lblWoche">30.11.2026 - 06.12.2026</span>
            <span class="tdselected"></span><span>= bereits bestellt</span>
            <span id="lblKontostand">Guthaben 40,00 €</span>
            <table><tr><th></th>{koepfe}</tr><tr><td class="menueCell">{zeile}</td>{felder}</tr>{weitere_zeilen}</table>{zusatz}""")
        return seite

    def test_liest_woche_ohne_ausgabe(self):
        seite = self.geschlossene_seite()
        ergebnis = LokalesPortal(seite).woche_lesen(MO)
        self.assertEqual({t["status"] for t in ergebnis["tage"]}, {regeln.KEIN_ANGEBOT})
        self.assertEqual(ergebnis["tage"][2]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        self.assertEqual(ergebnis["guthaben_cent"], 4000)
        # Review PR #32: Grund unter einer formatierten Überschrift gehört dazu.
        seite = self.geschlossene_seite(feld="<strong>Keine Ausgabe</strong><br>Weihnachts-Betriebsferien")
        self.assertEqual(LokalesPortal(seite).woche_lesen(MO)["tage"][0]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        # Bens Speiseplan 16.12.2026: zweite Menüzeile mit eigener "Keine Ausgabe"-Meldung je Tag.
        zweite = "<tr><td class=\"menueCell\">Tagesessen</td>" + "<td>Keine Ausgabe<br><br>Weihnachts-Betriebsferien</td>" * 5 + "</tr>"
        ergebnis = LokalesPortal(self.geschlossene_seite(weitere_zeilen=zweite)).woche_lesen(MO)
        self.assertEqual({t["status"] for t in ergebnis["tage"]}, {regeln.KEIN_ANGEBOT})
        self.assertEqual(ergebnis["tage"][4]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        # Ausgeblendete Meldungen zählen nicht (weder als Tag noch als fremd).
        seite = self.geschlossene_seite(zusatz='<div style="display:none">Keine Ausgabe</div>')
        self.assertEqual({t["status"] for t in LokalesPortal(seite).woche_lesen(MO)["tage"]}, {regeln.KEIN_ANGEBOT})
        # Review PR #32: Ein formatiertes Datum in einer breiten Kopfzelle zählt mit der ganzen Zelle.
        # Review PR #32: Grund direkt hinter einer Überschrift als Block
        seite = self.geschlossene_seite(feld="<div>Keine Ausgabe</div>Inventur")
        self.assertEqual(LokalesPortal(seite).woche_lesen(MO)["tage"][0]["hinweis"], "Keine Ausgabe (Inventur)")
        # Datum mit Inline-Formatierung im Kopf
        seite = self.geschlossene_seite(kopf='<th>{}</th>'.replace("{}", "<b>{}</b>"))
        self.assertEqual({t["status"] for t in LokalesPortal(seite).woche_lesen(MO)["tage"]}, {regeln.KEIN_ANGEBOT})
        seite = self.geschlossene_seite(kopf='<th style="width:220px;text-align:left"><span>{}</span></th>',
                                        feld='<div style="text-align:center">Keine Ausgabe<br>Weihnachts-Betriebsferien</div>')
        self.assertEqual({t["status"] for t in LokalesPortal(seite).woche_lesen(MO)["tage"]}, {regeln.KEIN_ANGEBOT})

    def test_woche_ohne_ausgabe_unklar_bleibt_unbekannt(self):
        # Review PR #32: Ein Tag ohne Meldung darf nicht durch einen Text außerhalb des Speiseplans "aufgefüllt" werden, ein
        # ausgeblendeter Text nicht als Meldung zählen und eine verkürzte Tabelle (nur Montag) nicht die ganze Woche schließen.
        def ohne_freitag(seite):
            seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate("n => n.textContent = ''")
            return seite

        def freitag_mit_gericht(seite):
            seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate(
                """n => n.innerHTML = '<span style="opacity:0">Keine Ausgabe</span><br>Reis'""")
            return seite

        def freitag_html(html):
            def anwenden(seite):
                seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate("(n, html) => n.innerHTML = html", html)
                return seite
            return anwenden

        def versteckt_am_freitag(stil):
            def anwenden(seite):
                seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate(
                    f"""n => n.innerHTML = '<span style="{stil}">Keine Ausgabe</span><br>Reis'""")
                return seite
            return anwenden

        def durchsichtiger_freitag(seite):
            seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate("n => n.style.opacity = '0'")
            return seite
        faelle = {
            "Text außerhalb": ohne_freitag(self.geschlossene_seite(zusatz="<p>Keine Ausgabe</p>")),
            "ausgeblendet": ohne_freitag(self.geschlossene_seite(zusatz='<p style="visibility:hidden">Keine Ausgabe</p>')),
            # Review PR #32: Eine durchsichtige Meldung (opacity:0) am Freitag zählt nicht.
            "durchsichtig": durchsichtiger_freitag(self.geschlossene_seite()),
            # Review PR #32: durchsichtige Überschrift in einer sichtbaren Freitagszelle mit Gericht.
            "durchsichtige Überschrift": freitag_mit_gericht(self.geschlossene_seite()),
            # Review PR #32: abgeschnitten, winzig oder in durchsichtiger Farbe am Freitag, daneben sichtbar ein Gericht.
            "abgeschnitten": versteckt_am_freitag("display:inline-block;clip-path:inset(50%)")(self.geschlossene_seite()),
            "alte Abschneidung": versteckt_am_freitag("position:absolute;clip:rect(0 0 0 0)")(self.geschlossene_seite()),
            "winzige Schrift": versteckt_am_freitag("font-size:1px")(self.geschlossene_seite()),
            "durchsichtige Farbe": versteckt_am_freitag("color:transparent")(self.geschlossene_seite()),
            "vom Container abgeschnitten": freitag_html(
                '<div style="height:0;overflow:hidden"><span style="display:block;height:18px">Keine Ausgabe</span></div>Reis')(
                self.geschlossene_seite()),
            # Review PR #32: Box sichtbar, ihr Text liegt aber unterhalb der eigenen abgeschnittenen Fläche.
            "Text unter der eigenen Box": freitag_html(
                '<div style="height:8px;line-height:50px;overflow:hidden">Keine Ausgabe</div>Reis')(self.geschlossene_seite()),
            "Rollbereich ohne Fläche": freitag_html(
                '<div style="height:0;overflow:auto"><span style="display:block;height:18px">Keine Ausgabe</span></div>Reis')(
                self.geschlossene_seite()),
            "Nullbreite": versteckt_am_freitag("display:inline-block;width:0;overflow:hidden")(self.geschlossene_seite()),
            "nur Montag": self.geschlossene_seite(tage=1),
            "Meldung ohne Tag": self.geschlossene_seite(zusatz="<p>Keine Ausgabe – Hinweis der Küche</p>"),
            # Review PR #32: unsichtbare Beschriftung der Kita-Zeile; zweite Kita-Zeile mit Gerichten in unbekannten Zellen.
            "Beschriftung durchsichtig": self.geschlossene_seite(zeile='<span style="opacity:0">Tagesessen Kita</span>'),
            "zweite Kita-Zeile": self.geschlossene_seite(weitere_zeilen=(
                '<tr><td class="menueCell">Tagesessen Kita</td>'
                + "".join(f'<td class="speiseplan-neu">Nudeln</td>' for i in range(5)) + "</tr>")),
            # Review PR #32: Meldungen einer anderen Menüzeile, die Kita-Zeile mit umbenannten Menüzellen.
            "andere Menüzeile": self.geschlossene_seite(zeile="Frühstück", weitere_zeilen=(
                '<tr><td class="menueCell">Tagesessen Kita</td>'
                + "".join(f'<td id="td{MO + timedelta(i):%Y%m%d}_{i + 1}" class="speiseplan-neu">Nudeln</td>' for i in range(5)) + "</tr>")),
        }
        for name, seite in faelle.items():
            with self.subTest(name), self.assertRaisesRegex(mensamax.MensaMaxFehler, "Keine Menüzellen"):
                LokalesPortal(seite).woche_lesen(MO)

    def test_umbenannte_menuezellen_ergeben_stand_unbekannt(self):
        with self.assertRaisesRegex(mensamax.MensaMaxFehler, "Keine Menüzellen"):
            self.lesen("speiseplan-menue-neu")

    def test_oberflaeche_im_lesebetrieb_ohne_bestellknoepfe(self):
        with tempfile.TemporaryDirectory() as ordner:
            zustand = server.Zustand(None, dict(test_api.CODES), JETZT, ordner, basis_roh=familie_roh(), echt=True)
            anna = mensamax.woche_auswerten(woche(*[zelle(MO + timedelta(i), i) for i in range(5)]), MO)
            zustand.speicher.essen_speichern("anna", anna["tage"], anna["guthaben_cent"], JETZT, ANNA_KONTO)
            zustand.auffrischen()
            web = server.erzeugen(zustand, "127.0.0.1", 0, protokoll=False)
            threading.Thread(target=web.serve_forever, daemon=True).start()
            try:
                kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
                seite = kontext.new_page()
                fehler = []
                seite.on("pageerror", lambda e: fehler.append(str(e)))
                seite.goto(f"http://127.0.0.1:{web.server_address[1]}/#/organisieren/essen")
                seite.get_by_label("Zugangscode").fill(test_api.CODES[test_api.ELTERN])
                seite.get_by_role("button", name="Anmelden").click()
                seite.get_by_text("homebase liest MensaMax hier nur").wait_for()
                self.assertEqual(seite.get_by_role("button", name="Bestellen", exact=True).count(), 0)
                self.assertFalse(seite.locator("#aktion").is_visible())
                ansicht_oeffnen(seite, "#/woche")
                seite.locator("#stand-info").get_by_text("Echte Daten").first.wait_for(state="attached")
                self.assertNotIn("Beispieldaten", seite.locator("#stand-info").inner_text())
                self.assertEqual(fehler, [])
                kontext.close()
            finally:
                web.shutdown()
                web.server_close()


class ReviewBefundeQuellen(LesebetriebMitSpeicher):
    abrufen = GoogleAbruf.abrufen

    def setUp(self):
        super().setUp()
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
    def test_unlesbarer_termin_behaelt_letzten_stand(self):
        self.abrufen()
        self.sim.kalender["familie@group.calendar.google.com"] = [ereignis(id="neu"), ereignis(id="kaputt", start={"dateTime": "?"})]
        meldungen = self.abrufen(JETZT + timedelta(minutes=10))
        self.assertIn("nicht lesbar", meldungen[0])
        d = self.speicher.daten()
        self.assertEqual(len([t for t in d["termine"] if t["kalender"] == "familie"]), 3)  # alter Stand erhalten …
        self.assertEqual(regeln.kalenderstand(d["kalender"]["familie"], JETZT.date(), JETZT, regeln.Einstellungen()),
                         regeln.STAND_UNBEKANNT)  # … aber als unbekannt markiert

    def test_menuezelle_ohne_tageszuordnung_ist_unbekannt(self):
        bestellt = zelle(MO, 1, klassen=("speiseplan-menue", "tdselected"))
        for kennung in ("menue_20261130_1", "td20261207_1", "td2026113_1"):
            with self.subTest(kennung=kennung), self.assertRaisesRegex(mensamax.MensaMaxFehler, "keinem Tag"):
                mensamax.woche_auswerten(woche(zelle(MO + timedelta(1), 2), {**bestellt, "id": kennung}), MO)
