"""Fernzugang über Cloudflare Access (ADR 0007): Prüfung des Nachweises, getrennte Eingänge, Sperre je Gerät, Startschalter.

Alle Schlüssel und Nachweise sind für den Test erzeugt; es gibt keinen Zugriff auf Cloudflare.
"""

import http.client
import io
import ipaddress
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from homebase import access, aenderungen, daten, geheim, server, speicher, zugang
from homebase.ansicht import ELTERN, FAMILIE
from homebase.quellen import google_kalender
from tests import test_familie, test_quellen
from tests.hilfen import HANDY_TIPP, beruehrhoehe
from tests.test_api import CODES
from tests.test_quellen import JETZT, familie_roh

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    sync_playwright = None

PFLICHT = os.environ.get("HOMEBASE_UI_PFLICHT") == "1"

TEAM = "testfamilie.cloudflareaccess.com"
AUSSTELLER = f"https://{TEAM}"
AUD = "a" * 64
PERSONEN = {"Mama@Example.org": "mama", "papa@example.org": "papa"}


def schluesselpaar():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


SCHLUESSEL = {"k1": schluesselpaar(), "k2": schluesselpaar()}
FREMD = schluesselpaar()


def jwk(kid, privat):
    eintrag = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(privat.public_key()))
    return {**eintrag, "kid": kid, "alg": "RS256", "use": "sig"}


class Schluesselserver:
    """Ersatz für https://<team>/cdn-cgi/access/certs: liefert die eingestellten Schlüssel und zählt die Abrufe."""

    def __init__(self, *kids):
        self.kids = list(kids)
        self.abrufe = 0
        self.fehler = False

    def __call__(self, adresse):
        self.abrufe += 1
        assert adresse == f"https://{TEAM}/cdn-cgi/access/certs"
        if self.fehler:
            raise OSError("nicht erreichbar")
        return json.dumps({"keys": [jwk(k, SCHLUESSEL[k]) for k in self.kids]}).encode()


class Uhr:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def nachweis(email="mama@example.org", kid="k1", privat=None, **felder):
    jetzt = int(time.time())
    inhalt = {"aud": [AUD], "email": email, "exp": jetzt + 300, "iat": jetzt, "nbf": jetzt, "iss": AUSSTELLER,
              "type": "app", "sub": "test-nutzer"}
    inhalt.update(felder)
    inhalt = {k: v for k, v in inhalt.items() if v is not None}
    return jwt.encode(inhalt, privat or SCHLUESSEL[kid], algorithm="RS256", headers={"kid": kid})


class Pruefung(unittest.TestCase):
    def setUp(self):
        self.schluessel = Schluesselserver("k1")
        self.uhr = Uhr()
        self.pruefer = access.Pruefer(TEAM, AUD, PERSONEN, holen=self.schluessel, uhr=self.uhr)

    def abgelehnt(self, token):
        with self.assertRaises(access.Abgelehnt):
            self.pruefer.pruefen(token)

    def test_gueltiger_nachweis_ergibt_die_zugeordnete_person(self):
        self.assertEqual(self.pruefer.pruefen(nachweis()), "mama")
        self.assertEqual(self.pruefer.pruefen(nachweis(email="PAPA@example.org")), "papa")  # Groß-/Kleinschreibung egal
        self.assertEqual(self.schluessel.abrufe, 1)  # Schlüssel werden vorgehalten

    def test_falscher_aussteller_und_falsche_anwendung(self):
        self.abgelehnt(nachweis(iss="https://fremd.cloudflareaccess.com"))
        self.abgelehnt(nachweis(aud=["b" * 64]))

    def test_abgelaufen_und_noch_nicht_gueltig(self):
        jetzt = int(time.time())
        self.abgelehnt(nachweis(exp=jetzt - access.SPIELRAUM - 5, iat=jetzt - 600, nbf=jetzt - 600))
        self.abgelehnt(nachweis(nbf=jetzt + access.SPIELRAUM + 60, iat=jetzt))
        # Kleine Uhrabweichung innerhalb des Spielraums wird toleriert
        self.assertEqual(self.pruefer.pruefen(nachweis(exp=jetzt - 5)), "mama")

    def test_pflichtangaben_fehlen(self):
        for feld in ("exp", "iat", "nbf", "iss", "aud", "email"):
            with self.subTest(feld=feld):
                self.abgelehnt(nachweis(**{feld: None}))

    def test_falsche_signatur_anderer_algorithmus_und_unlesbares(self):
        self.abgelehnt(nachweis(privat=FREMD))  # gleiche Kennung, falscher Schlüssel
        hs = jwt.encode({"email": "mama@example.org", "aud": [AUD], "iss": AUSSTELLER}, "geheim-geheim-geheim-geheim-1234",
                        algorithm="HS256", headers={"kid": "k1"})
        self.abgelehnt(hs)
        ohne = jwt.encode({"email": "mama@example.org"}, None, algorithm="none", headers={"kid": "k1"})
        self.abgelehnt(ohne)
        for kaputt in (None, "", "kein.jwt", "a" * (access.MAX_NACHWEIS + 1)):
            with self.subTest(kaputt=kaputt):
                self.abgelehnt(kaputt)
        ohne_kid = jwt.encode({"email": "mama@example.org"}, SCHLUESSEL["k1"], algorithm="RS256")
        self.abgelehnt(ohne_kid)

    def test_nicht_freigegebene_adresse(self):
        self.abgelehnt(nachweis(email="fremd@example.org"))

    def test_unbekannter_schluessel_laedt_hoechstens_einmal_pro_minute_nach(self):
        self.pruefer.pruefen(nachweis())
        # Innerhalb der Pause: nicht prüfbar (503), nicht „abgelehnt“ – die App behält ihren Stand
        with self.assertRaises(access.NichtPruefbar):
            self.pruefer.pruefen(nachweis(kid="k2"))
        self.assertEqual(self.schluessel.abrufe, 1)
        self.uhr.t += access.NACHLADEN_PAUSE
        self.abgelehnt(nachweis(kid="k2"))  # nachgeladen, Schlüssel gibt es bei Cloudflare nicht
        self.assertEqual(self.schluessel.abrufe, 2)
        with self.assertRaises(access.NichtPruefbar):
            self.pruefer.pruefen(nachweis(kid="k2"))
        self.assertEqual(self.schluessel.abrufe, 2)

    def test_schluesselwechsel(self):
        self.assertEqual(self.pruefer.pruefen(nachweis(kid="k1")), "mama")
        self.schluessel.kids = ["k1", "k2"]  # Cloudflare veröffentlicht den neuen Schlüssel, der alte gilt weiter
        self.uhr.t += access.NACHLADEN_PAUSE
        self.assertEqual(self.pruefer.pruefen(nachweis(kid="k2")), "mama")
        self.assertEqual(self.pruefer.pruefen(nachweis(kid="k1")), "mama")
        self.schluessel.kids = ["k2"]  # alter Schlüssel zurückgezogen: gilt nach dem stündlichen Auffrischen nicht mehr
        self.uhr.t += access.AUFFRISCHEN
        self.abgelehnt(nachweis(kid="k1"))
        self.assertEqual(self.pruefer.pruefen(nachweis(kid="k2")), "mama")

    def test_ohne_schluessel_wird_nicht_zugelassen(self):
        self.schluessel.fehler = True
        with self.assertRaises(access.NichtPruefbar):
            self.pruefer.pruefen(nachweis())
        self.uhr.t += access.FEHLER_PAUSE  # nach einem Fehler bald erneut versuchen
        self.schluessel.fehler = False
        self.assertEqual(self.pruefer.pruefen(nachweis()), "mama")

    def test_auffrischen_fehlgeschlagen_behaelt_die_vorhandenen_schluessel(self):
        self.pruefer.pruefen(nachweis())
        self.schluessel.fehler = True
        self.uhr.t += access.AUFFRISCHEN
        self.assertEqual(self.pruefer.pruefen(nachweis()), "mama")

    def test_unbrauchbare_schluesseldatei(self):
        for roh in (b"kein json", b"{}", b'{"keys": []}', json.dumps({"keys": [{"kty": "EC", "kid": "k1"}]}).encode(),
                    json.dumps({"keys": [{**jwk("k1", SCHLUESSEL["k1"]), "alg": "RS512"}]}).encode()):
            with self.subTest(roh=roh[:30]):
                pruefer = access.Pruefer(TEAM, AUD, PERSONEN, holen=lambda _a, r=roh: r, uhr=self.uhr)
                with self.assertRaises(access.NichtPruefbar):
                    pruefer.pruefen(nachweis())

    def test_konfiguration_wird_geprueft(self):
        for team, aud, personen in (("example.org", AUD, PERSONEN), ("http://x.cloudflareaccess.com", AUD, PERSONEN),
                                    (TEAM, "kurz", PERSONEN), (TEAM, AUD, {}), (TEAM, AUD, {"keine-adresse": "mama"}),
                                    (TEAM, AUD, {"a@example.org": ""}), (TEAM, AUD, ["mama"]),
                                    (TEAM, AUD, {"a@example.org": "mama", "A@example.org": "papa"})):
            with self.subTest(team=team, aud=aud, personen=personen), self.assertRaises(ValueError):
                access.Pruefer(team, aud, personen, holen=self.schluessel)

    def test_schluessel_nur_ueber_https(self):
        with self.assertRaises(access.NichtPruefbar):
            access.schluessel_holen("http://testfamilie.cloudflareaccess.com/cdn-cgi/access/certs")


class Eingaenge(unittest.TestCase):
    """Interner Eingang (Codes) und externer Eingang (nur Access-Nachweis) teilen den Zustand, nicht die Anmeldung."""

    def setUp(self):
        self.daten = daten.laden()
        self.schluessel = Schluesselserver("k1")
        self.pruefer = access.Pruefer(TEAM, AUD, PERSONEN, holen=self.schluessel)
        self.zustand = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], access=self.pruefer)
        self.intern = self._starten(extern=False)
        self.extern = self._starten(extern=True)

    def _starten(self, extern):
        sv = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False, extern=extern)
        threading.Thread(target=sv.serve_forever, daemon=True).start()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        return sv.server_address[1]

    def anfrage(self, port, methode, pfad, koerper=None, kopf=None):
        verbindung = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        kopfzeilen = dict(kopf or {})
        roh = None
        if koerper is not None:
            roh = json.dumps(koerper).encode()
            kopfzeilen.setdefault("Content-Type", "application/json")
        verbindung.request(methode, pfad, body=roh, headers=kopfzeilen)
        antwort = verbindung.getresponse()
        inhalt = antwort.read().decode("utf-8")
        verbindung.close()
        return antwort, inhalt

    def extern_mit(self, methode, pfad, koerper=None, token=None, kopf=None):
        k = {access.KOPF: token or nachweis(), **(kopf or {})}
        return self.anfrage(self.extern, methode, pfad, koerper, k)

    def keks(self, rolle):
        antwort, _ = self.anfrage(self.intern, "POST", "/api/anmelden", {"code": CODES[rolle]})
        self.assertEqual(antwort.status, 200)
        return antwort.getheader("Set-Cookie").split(";")[0]

    def test_ohne_nachweis_gibt_es_am_fernzugang_nichts(self):
        for pfad in ("/api/sitzung", "/api/tag", "/api/woche"):
            with self.subTest(pfad=pfad):
                antwort, inhalt = self.anfrage(self.extern, "GET", pfad)
                self.assertEqual(antwort.status, 401)
                self.assertEqual(json.loads(inhalt)["access"], "abgelehnt")
        antwort, inhalt = self.anfrage(self.extern, "GET", "/")
        self.assertEqual(antwort.status, 401)
        self.assertIn("Neu anmelden", inhalt)
        self.assertNotIn("app.js", inhalt)  # nicht einmal die Oberfläche
        for kopf in ({access.KOPF: "kaputt"}, {access.KOPF: nachweis(email="fremd@example.org")},
                     {access.KOPF: nachweis(privat=FREMD)}):
            with self.subTest(kopf=list(kopf.values())[0][:20]):
                self.assertEqual(self.anfrage(self.extern, "GET", "/api/tag", kopf=kopf)[0].status, 401)

    def test_mit_nachweis_ist_die_person_angemeldet(self):
        antwort, inhalt = self.extern_mit("GET", "/api/sitzung")
        self.assertEqual(antwort.status, 200, inhalt)
        sitzung = json.loads(inhalt)
        self.assertEqual((sitzung["rolle"], sitzung["person"]["id"], sitzung["zugang"]), (ELTERN, "mama", "access"))
        self.assertEqual(self.extern_mit("GET", "/api/tag")[0].status, 200)
        sitzung = json.loads(self.extern_mit("GET", "/api/sitzung", token=nachweis(email="papa@example.org"))[1])
        self.assertEqual(sitzung["person"]["id"], "papa")
        self.assertIsNotNone(self.extern_mit("GET", "/api/tag")[0].getheader("X-Homebase-Version"))

    def test_keine_code_anmeldung_und_kein_cookie_am_fernzugang(self):
        for code in CODES.values():
            antwort, _ = self.extern_mit("POST", "/api/anmelden", {"code": code})
            self.assertEqual(antwort.status, 403)
            self.assertIsNone(antwort.getheader("Set-Cookie"))
            # auch ohne Nachweis und mit vorgetäuschter Adresse kein Code-Login
            antwort, _ = self.anfrage(self.extern, "POST", "/api/anmelden", {"code": code}, {"Host": "localhost"})
            self.assertEqual(antwort.status, 401)
        familie = self.keks(FAMILIE)
        self.assertEqual(self.anfrage(self.extern, "GET", "/api/tag", kopf={"Cookie": familie})[0].status, 401)
        # Cookie des Familienbildschirms ändert nichts an der Person aus dem Nachweis
        sitzung = json.loads(self.extern_mit("GET", "/api/sitzung", kopf={"Cookie": familie})[1])
        self.assertEqual((sitzung["rolle"], sitzung["person"]["id"]), (ELTERN, "mama"))

    def test_nachweis_am_internen_eingang_zaehlt_nicht(self):
        antwort, _ = self.anfrage(self.intern, "GET", "/api/sitzung", kopf={access.KOPF: nachweis()})
        self.assertEqual(antwort.status, 401)

    def test_codes_nur_im_heimnetz_und_nie_lokal(self):
        self.assertEqual(self.extern_mit("GET", "/api/zugangscode")[0].status, 403)
        antwort, _ = self.extern_mit("PUT", "/api/zugangscode", {"aktuell": CODES[ELTERN], "neu": "neuer-code-1234"})
        self.assertEqual(antwort.status, 403)
        # Zugänge einrichten geht nur „am PC selbst“; der Fernzugang ist das nie, auch mit Host localhost
        antwort, _ = self.extern_mit("PUT", "/api/quellen/mensamax/anna", {"kennwort": "x"}, kopf={"Host": "localhost"})
        self.assertIn(antwort.status, (403, 409))

    def test_abmelden_nennt_die_cloudflare_abmeldung(self):
        antwort, inhalt = self.extern_mit("POST", "/api/abmelden")
        self.assertEqual(antwort.status, 200)
        self.assertEqual(json.loads(inhalt), {"ok": True, "weiter": "/cdn-cgi/access/logout"})
        self.assertIsNone(antwort.getheader("Set-Cookie"))

    def test_ohne_schluessel_antwortet_der_fernzugang_503_ohne_daten(self):
        self.schluessel.fehler = True
        antwort, inhalt = self.extern_mit("GET", "/api/tag")
        self.assertEqual(antwort.status, 503)
        self.assertNotIn("access", json.loads(inhalt))  # kein „abgelehnt“: die App behält ihren Stand als veraltet
        self.assertNotIn("kinder", inhalt)

    def test_oberflaeche_kennt_den_eingang(self):
        _, extern = self.extern_mit("GET", "/")
        _, intern = self.anfrage(self.intern, "GET", "/")
        self.assertIn('name="homebase-zugang" content="access"', extern)
        self.assertIn('name="homebase-zugang" content="code"', intern)
        self.assertIn('crossorigin="use-credentials"', extern)
        _, sw_extern = self.extern_mit("GET", "/sw.js")
        _, sw_intern = self.anfrage(self.intern, "GET", "/sw.js")
        self.assertIn('const ZUGANG = "access";', sw_extern)
        self.assertIn('const ZUGANG = "code";', sw_intern)

    def test_fremde_herkunft_bleibt_gesperrt(self):
        antwort, _ = self.extern_mit("POST", "/api/abmelden", kopf={"Origin": "https://fremde-seite.example"})
        self.assertEqual(antwort.status, 403)


class AppAnmeldung(Eingaenge):
    """Versuch der App-Anmeldung (ADR 0009, Schritt 1): eigene Access-Anwendung nur für /api/app. Erbt die Prüfungen des
    Fernzugangs: Der eingeschaltete Versuch ändert für die Web-App nichts."""

    AUD_APP = "c" * 64

    def setUp(self):
        super().setUp()
        self.schluessel_app = Schluesselserver("k1")
        self.zustand.access_app = access.Pruefer(TEAM, self.AUD_APP, PERSONEN, holen=self.schluessel_app)

    def test_nachweis_der_app_nennt_person_und_gueltigkeit(self):
        for email, person in (("mama@example.org", "mama"), ("papa@example.org", "papa")):
            jetzt = int(time.time())
            token = nachweis(email=email, aud=[self.AUD_APP], iat=jetzt, exp=jetzt + 900)
            antwort, inhalt = self.extern_mit("GET", "/api/app/versuch", token=token)
            self.assertEqual(antwort.status, 200, inhalt)
            daten_ = json.loads(inhalt)
            self.assertEqual((daten_["person"], daten_["ausgestellt"], daten_["gueltig_bis"]), (person, jetzt, jetzt + 900))
            self.assertNotIn("example.org", inhalt)

    def test_nachweis_der_app_oeffnet_nichts_ausserhalb_ihres_bereichs(self):
        token = nachweis(aud=[self.AUD_APP])
        for pfad in ("/", "/api/tag", "/api/sitzung", "/api/familie", "/api/quellen", "/api/apps", "/api/app/../tag", "/api//app/versuch"):
            with self.subTest(pfad=pfad):
                antwort, inhalt = self.extern_mit("GET", pfad, token=token)
                self.assertIn(antwort.status, (401, 404))
                self.assertNotIn("kinder", inhalt)
        for methode in ("POST", "PUT", "DELETE"):
            with self.subTest(methode=methode):
                self.assertEqual(self.extern_mit(methode, "/api/app/versuch", {}, token=token)[0].status, 405)
                self.assertEqual(self.extern_mit(methode, "/api/familie", {}, token=token)[0].status, 401)

    def test_nachweis_der_web_app_gilt_nicht_im_bereich_der_app(self):
        antwort, inhalt = self.extern_mit("GET", "/api/app/versuch")
        self.assertEqual(antwort.status, 401)
        self.assertEqual(json.loads(inhalt)["access"], "abgelehnt")
        for token in (nachweis(aud=[self.AUD_APP], email="fremd@example.org"), nachweis(aud=[self.AUD_APP], privat=FREMD),
                      nachweis(aud=[self.AUD_APP], exp=int(time.time()) - 600)):
            self.assertEqual(self.extern_mit("GET", "/api/app/versuch", token=token)[0].status, 401)
        self.assertEqual(self.anfrage(self.extern, "GET", "/api/app/versuch")[0].status, 401)

    def test_ohne_schluessel_ist_es_eine_stoerung_keine_ablehnung(self):
        self.schluessel_app.fehler = True
        antwort, inhalt = self.extern_mit("GET", "/api/app/versuch", token=nachweis(aud=[self.AUD_APP]))
        self.assertEqual(antwort.status, 503)
        self.assertNotIn("access", json.loads(inhalt))

    def test_am_internen_eingang_und_ohne_schalter_gibt_es_den_bereich_nicht(self):
        kopf = {access.KOPF: nachweis(aud=[self.AUD_APP]), "Cookie": self.keks(ELTERN)}
        self.assertEqual(self.anfrage(self.intern, "GET", "/api/app/versuch", kopf=kopf)[0].status, 404)
        self.zustand.access_app = None
        self.assertEqual(self.extern_mit("GET", "/api/app/versuch", token=nachweis(aud=[self.AUD_APP]))[0].status, 401)
        self.assertEqual(self.extern_mit("GET", "/api/app/versuch")[0].status, 404)


class Grenzen(unittest.TestCase):
    def setUp(self):
        self.daten = daten.laden()
        self.pruefer = access.Pruefer(TEAM, AUD, PERSONEN, holen=Schluesselserver("k1"))

    def test_externer_eingang_nie_ohne_pruefer(self):
        zustand = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"])
        with self.assertRaises(ValueError):
            server.erzeugen(zustand, "127.0.0.1", 0, protokoll=False, extern=True)

    def test_zuordnung_nur_zu_eltern(self):
        pruefer = access.Pruefer(TEAM, AUD, {"omi@example.org": "omi-opa"}, holen=Schluesselserver("k1"))
        with self.assertRaises(zugang.ZugangFehler):
            server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], access=pruefer)

    def test_vorerst_nicht_mit_echten_daten(self):
        with self.assertRaises(ValueError):
            server.Zustand(None, dict(CODES), None, None, basis_roh={}, echt=True, access=self.pruefer)


class FamilieMitFernzugang(unittest.TestCase):
    """Codex-Review PR #15: Die Zuordnung E-Mail → Elternteil gilt auch nach Änderungen an der Familie."""

    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        roh = familie_roh()
        for k in roh["kalender"]:
            k.update(abgerufen="2026-12-03T06:55:00", abgedeckt_von="2026-11-30", abgedeckt_bis="2026-12-13")
        pruefer = access.Pruefer(TEAM, AUD, PERSONEN, holen=Schluesselserver("k1"))
        self.zustand = server.Zustand(daten.pruefen(roh), dict(CODES), JETZT, ordner.name, basis_roh=roh, access=pruefer)
        self.ports = {}
        for extern in (False, True):
            sv = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False, extern=extern)
            threading.Thread(target=sv.serve_forever, daemon=True).start()
            self.addCleanup(sv.server_close)
            self.addCleanup(sv.shutdown)
            self.ports[extern] = sv.server_address[1]

    def anfrage(self, methode, pfad, koerper=None, kopf=None, extern=False):
        verbindung = http.client.HTTPConnection("127.0.0.1", self.ports[extern], timeout=10)
        roh = json.dumps(koerper).encode() if koerper is not None else None
        verbindung.request(methode, pfad, body=roh, headers={"Content-Type": "application/json", **(kopf or {})})
        antwort = verbindung.getresponse()
        inhalt = antwort.read().decode("utf-8")
        verbindung.close()
        return antwort, inhalt

    def test_zugeordnete_person_bleibt_elternteil(self):
        antwort, _ = self.anfrage("POST", "/api/anmelden", {"code": CODES[ELTERN]})
        keks = {"Cookie": antwort.getheader("Set-Cookie").split(";")[0]}
        f = json.loads(self.anfrage("GET", "/api/familie", kopf=keks)[1])
        for p in f["personen"]:
            if p["id"] == "papa":
                p["art"] = "grosseltern"
        koerper = {k: f[k] for k in ("stand", "personen", "kinder", "kalender")}
        antwort, inhalt = self.anfrage("PUT", "/api/familie", koerper, kopf=keks)
        self.assertEqual(antwort.status, 400, inhalt)
        self.assertIn("Fernzugang", json.loads(inhalt)["fehler"])
        papa = {access.KOPF: nachweis(email="papa@example.org")}
        self.assertEqual(self.anfrage("GET", "/api/sitzung", kopf=papa, extern=True)[0].status, 200)

    def test_familie_aendern_nie_am_fernzugang(self):
        # Codex-Review PR #15: mit und ohne intern noch eingerichteten gemeinsamen Eltern-Code
        papa = {access.KOPF: nachweis(email="papa@example.org")}
        f = json.loads(self.anfrage("GET", "/api/familie", kopf=papa, extern=True)[1])
        koerper = {k: f[k] for k in ("stand", "personen", "kinder", "kalender")}
        koerper["kinder"][0]["name"] = "Anders"
        for mit_gemeinsamem_code in (True, False):
            with self.subTest(gemeinsamer_code=mit_gemeinsamem_code):
                if not mit_gemeinsamem_code:
                    self.zustand.pruefer.pop(ELTERN)
                antwort, inhalt = self.anfrage("PUT", "/api/familie", koerper, kopf=papa, extern=True)
                self.assertEqual(antwort.status, 403, inhalt)
        self.assertNotEqual(json.loads(self.anfrage("GET", "/api/familie", kopf=papa, extern=True)[1])["kinder"][0]["name"], "Anders")

    def test_fernzugang_prueft_die_rolle_bei_jeder_anfrage(self):
        # Fällt die Rolle auf anderem Weg weg (z. B. Datenstand eines älteren Programms), lehnt der Eingang ab statt Elternrechte zu geben.
        self.zustand.daten["personen"]["papa"]["art"] = "grosseltern"
        antwort, inhalt = self.anfrage("GET", "/api/tag", kopf={access.KOPF: nachweis(email="papa@example.org")}, extern=True)
        self.assertEqual(antwort.status, 401)
        self.assertEqual(json.loads(inhalt)["access"], "abgelehnt")
        self.assertEqual(self.anfrage("GET", "/api/tag", kopf={access.KOPF: nachweis()}, extern=True)[0].status, 200)


class EinrichtenAufDemServer(unittest.TestCase):
    """Entscheidung des Nutzers vom 07.12.2026: Auf dem Home-Lab-Server richten Eltern Familie und Zugänge (MensaMax-Kennwort,
    Google) in der App ein, im Heimnetz hinter Traefik (HTTPS) und über den Fernzugang. Nur mit persönlichem Elternzugang,
    nie am Küchentablet, nie unverschlüsselt; Kennwörter werden nie zurückgegeben. Nur erfundene Daten."""

    HTTPS = {"Host": "homebase.example", "X-Forwarded-Proto": "https", "X-Forwarded-For": "192.0.2.10"}

    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.sim = test_quellen.GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        self.ablage = geheim.Speicherintern()
        pruefer = access.Pruefer(TEAM, AUD, PERSONEN, holen=Schluesselserver("k1"))
        self.zustand = server.Zustand(
            None, dict(CODES), JETZT, ordner.name, basis_roh=familie_roh(), echt=True, geheim_fabrik=lambda: self.ablage,
            google_urls={"auth": self.sim.basis + "/auth", "token": self.sim.basis + "/token", "api": self.sim.basis + "/calendar/v3"},
            personen_codes={"mama": "mama-code-0001", "papa": "papa-code-0001"}, iterationen=1000, access=pruefer,
            proxys=(ipaddress.ip_network("127.0.0.1/32"),), server_betrieb=True)
        self.ports = {}
        for extern in (False, True):
            sv = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False, extern=extern)
            threading.Thread(target=sv.serve_forever, daemon=True).start()
            self.addCleanup(sv.server_close)
            self.addCleanup(sv.shutdown)
            self.ports[extern] = sv.server_address[1]
        self.papa_intern = {**self.HTTPS, "Cookie": self.anmelden("papa-code-0001")}
        self.papa_fern = {"Host": "homebase.example", access.KOPF: nachweis(email="papa@example.org")}

    def anfrage(self, methode, pfad, koerper=None, kopf=None, extern=False):
        verbindung = http.client.HTTPConnection("127.0.0.1", self.ports[extern], timeout=10)
        roh = json.dumps(koerper).encode() if koerper is not None else None
        verbindung.request(methode, pfad, body=roh, headers={"Content-Type": "application/json", **(kopf or {})})
        antwort = verbindung.getresponse()
        inhalt = antwort.read().decode("utf-8")
        verbindung.close()
        return antwort, inhalt

    def anmelden(self, code, kopf=None):
        antwort, inhalt = self.anfrage("POST", "/api/anmelden", {"code": code}, kopf={**self.HTTPS, **(kopf or {})})
        self.assertEqual(antwort.status, 200, inhalt)
        return antwort.getheader("Set-Cookie").split(";")[0]

    def lesen(self, kopf, extern=False):
        antwort, inhalt = self.anfrage("GET", "/api/familie", kopf=kopf, extern=extern)
        self.assertEqual(antwort.status, 200, inhalt)
        return json.loads(inhalt)

    def kennwort(self, wert, kopf, extern=False):
        return self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": wert, "konto": test_familie.ANNA}, kopf=kopf,
                            extern=extern)

    def test_kennwort_im_heimnetz_und_ueber_den_fernzugang_nur_schreiben(self):
        for extern, kopf, wert in ((False, self.papa_intern, "erfunden-heim-1"), (True, self.papa_fern, "erfunden-fern-2")):
            with self.subTest(extern=extern):
                f = self.lesen(kopf, extern)
                self.assertTrue(f["einrichten"])
                self.assertTrue(f["familie_aendern"])
                antwort, inhalt = self.kennwort(wert, kopf, extern)
                self.assertEqual(antwort.status, 200, inhalt)
                self.assertEqual(geheim.fuer_datenordner(self.zustand.speicher, self.ablage).lesen(test_quellen.ANNA_KONTO), wert)
                roh = json.dumps(self.lesen(kopf, extern))
                self.assertNotIn(wert, roh)  # nie zurück angezeigt
                self.assertIn('"kennwort": "gespeichert"', roh)

    def test_nie_unverschluesselt_nie_tablet_nie_gemeinsamer_code(self):
        ohne_https = {**self.papa_intern, "X-Forwarded-Proto": "http"}
        f = self.lesen(ohne_https)
        self.assertFalse(f["einrichten"])
        self.assertIn("verschlüsselte", f["einrichten_hinweis"])
        antwort, inhalt = self.kennwort("erfunden-3", ohne_https)
        self.assertEqual(antwort.status, 403, inhalt)
        tablet = {**self.HTTPS, "Cookie": self.anmelden(CODES[FAMILIE])}
        self.assertEqual(self.kennwort("erfunden-4", tablet)[0].status, 403)
        self.assertEqual(self.anfrage("POST", "/api/quellen/google/verbinden", {"client": "x"}, kopf=tablet)[0].status, 403)
        self.assertEqual(self.anfrage("GET", "/api/familie", kopf=tablet)[0].status, 403)
        self.assertIsNone(geheim.fuer_datenordner(self.zustand.speicher, self.ablage).lesen(test_quellen.ANNA_KONTO))

    def test_familie_aendern_ueber_den_fernzugang(self):
        f = self.lesen(self.papa_fern, extern=True)
        koerper = {k: f[k] for k in ("stand", "personen", "kinder", "kalender")}
        koerper["kinder"][0]["name"] = "Anders"
        antwort, inhalt = self.anfrage("PUT", "/api/familie", koerper, kopf=self.papa_fern, extern=True)
        self.assertEqual(antwort.status, 200, inhalt)
        self.assertEqual(self.lesen(self.papa_intern)["kinder"][0]["name"], "Anders")

    def verbinden(self, kopf, extern):
        client = json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}})
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": client},
                                       kopf=kopf, extern=extern)
        self.assertEqual(antwort.status, 200, inhalt)
        return json.loads(inhalt)

    def test_google_mit_eingefuegter_adresse(self):
        for extern, kopf in ((True, self.papa_fern), (False, self.papa_intern)):
            with self.subTest(extern=extern):
                start = self.verbinden(kopf, extern)
                self.assertTrue(start["einfuegen"])
                werte = urllib.parse.parse_qs(urllib.parse.urlsplit(start["adresse"]).query)
                self.assertEqual(werte["redirect_uri"], ["http://127.0.0.1:8799/"])  # dort lauscht nichts
                g = self.lesen(kopf, extern)["google"][0]
                self.assertEqual((g["verbindung"], g["adresse"], g["einfuegen"]), ("wartet", start["adresse"], True))
                rueck = "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"code": "guter-code", "state": werte["state"][0]})
                # Falsche Adresse oder fremder state: nichts einlösen, die Anmeldung wartet weiter.
                # Auch eine unvollständig kopierte Adresse ohne Code (Review PR #31).
                ohne_code = "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"state": werte["state"][0]})
                for falsch in (rueck.replace("8799", "8800"), rueck.replace(werte["state"][0], "fremd"), "irgendwas", ohne_code):
                    antwort, inhalt = self.anfrage("POST", "/api/quellen/google/rueckleitung", {"konto": "standard", "adresse": falsch},
                                                   kopf=kopf, extern=extern)
                    self.assertEqual(antwort.status, 400, inhalt)
                    self.assertTrue(json.loads(inhalt)["weiter_warten"])
                self.assertEqual(self.lesen(kopf, extern)["google"][0]["verbindung"], "wartet")
                self.assertEqual([a for a in self.sim.anfragen if a[0] == "POST"], [])
                antwort, inhalt = self.anfrage("POST", "/api/quellen/google/rueckleitung", {"konto": "standard", "adresse": rueck},
                                               kopf=kopf, extern=extern)
                self.assertEqual(antwort.status, 200, inhalt)
                g = self.lesen(kopf, extern)["google"][0]
                self.assertEqual((g["status"], g["verbindung"]), ("verbunden", "verbunden"))
                self.assertNotIn("adresse", g)
                # Derselbe Code wird nicht ein zweites Mal eingelöst.
                antwort, _ = self.anfrage("POST", "/api/quellen/google/rueckleitung", {"konto": "standard", "adresse": rueck},
                                          kopf=kopf, extern=extern)
                self.assertEqual(antwort.status, 409)
                antwort, inhalt = self.anfrage("GET", "/api/quellen/google/kalender?konto=standard", kopf=kopf, extern=extern)
                self.assertEqual(antwort.status, 200, inhalt)
                self.assertNotIn("geheim", json.dumps(self.lesen(kopf, extern)))
                self.sim.anfragen.clear()

    def test_abgelehnt_bei_google_beendet_die_anmeldung(self):
        start = self.verbinden(self.papa_fern, True)
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(start["adresse"]).query)["state"][0]
        abgelehnt = "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"error": "access_denied", "state": state})
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/rueckleitung", {"adresse": abgelehnt}, kopf=self.papa_fern,
                                       extern=True)
        self.assertEqual(antwort.status, 400, inhalt)
        self.assertNotIn("weiter_warten", json.loads(inhalt))
        g = self.lesen(self.papa_fern, True)["google"][0]
        self.assertEqual((g["status"], g["verbindung"]), ("fehlt", "fehler"))
        self.verbinden(self.papa_fern, True)  # erneut verbinden geht sofort

    def rueckleitung_fuer(self, start, code="guter-code"):
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(start["adresse"]).query)["state"][0]
        return "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"code": code, "state": state})

    def einloesen_anhalten(self):
        """Hält das Einlösen des ersten Codes bei Google an, bis der Test es freigibt (weitere laufen sofort)."""
        echt, unterwegs, weiter = google_kalender.code_einloesen, threading.Event(), threading.Event()
        aufrufe = []

        def angehalten(*args, **kwargs):
            aufrufe.append(1)
            if len(aufrufe) == 1:
                unterwegs.set()
                weiter.wait(10)
            return echt(*args, **kwargs)
        self.enterContext(patch.object(google_kalender, "code_einloesen", angehalten))
        return unterwegs, weiter

    def abschliessen_im_hintergrund(self, adresse, ergebnis):
        def los():
            ergebnis.append(self.anfrage("POST", "/api/quellen/google/rueckleitung", {"adresse": adresse}, kopf=self.papa_fern,
                                         extern=True))
        faden = threading.Thread(target=los)
        faden.start()
        return faden

    def test_ersetzter_versuch_meldet_keinen_fremden_erfolg(self):
        # Review PR #31: Mama trennt und verbindet neu, während Papas Abschluss noch bei Google eingelöst wird.
        unterwegs, weiter = self.einloesen_anhalten()
        erster = self.verbinden(self.papa_fern, True)
        ergebnis = []
        faden = self.abschliessen_im_hintergrund(self.rueckleitung_fuer(erster, "erster-code"), ergebnis)
        self.assertTrue(unterwegs.wait(5))
        mama = {"Host": "homebase.example", access.KOPF: nachweis(email="mama@example.org")}
        self.assertEqual(self.anfrage("DELETE", "/api/quellen/google/standard", kopf=mama, extern=True)[0].status, 200)
        zweiter = self.verbinden(mama, True)
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/rueckleitung", {"adresse": self.rueckleitung_fuer(zweiter)},
                                       kopf=mama, extern=True)
        self.assertEqual(antwort.status, 200, inhalt)
        weiter.set()
        faden.join(10)
        antwort, inhalt = ergebnis[0]
        self.assertEqual(antwort.status, 409, inhalt)  # nicht „verbunden“: das war Mamas Verbindung
        self.assertIn("abgebrochen", json.loads(inhalt)["fehler"])
        self.assertEqual(self.lesen(mama, True)["google"][0]["status"], "verbunden")

    def test_frist_endet_mit_dem_einfuegen(self):
        # Review PR #31: Läuft die Frist ab, während der eingefügte Code bei Google eingelöst wird, gilt der Abschluss trotzdem.
        unterwegs, weiter = self.einloesen_anhalten()
        start = self.verbinden(self.papa_fern, True)
        ergebnis = []
        faden = self.abschliessen_im_hintergrund(self.rueckleitung_fuer(start), ergebnis)
        self.assertTrue(unterwegs.wait(5))
        with self.zustand.google_sperre:
            self.zustand.google_status["standard"]["bis"] = 0  # Frist abgelaufen
        self.assertEqual(self.lesen(self.papa_intern)["google"][0]["verbindung"], "wartet")  # Statusabruf von anderem Gerät
        weiter.set()
        faden.join(10)
        self.assertEqual(ergebnis[0][0].status, 200, ergebnis[0][1])
        self.assertEqual(self.lesen(self.papa_fern, True)["google"][0]["status"], "verbunden")

    def test_abgelaufener_code_nennt_den_weg_in_der_app(self):
        # Review PR #31: Lehnt Google den Code ab (invalid_grant), nennt die Meldung Profil → Quellen, nicht nur das Terminal.
        self.sim.token_fehler = "invalid_grant"
        start = self.verbinden(self.papa_fern, True)
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/rueckleitung", {"adresse": self.rueckleitung_fuer(start)},
                                       kopf=self.papa_fern, extern=True)
        self.assertEqual(antwort.status, 409, inhalt)
        self.assertIn("Profil → Google Kalender", json.loads(inhalt)["fehler"])
        self.assertIsNone(geheim.fuer_datenordner(self.zustand.speicher, self.ablage).lesen("google/standard"))

    def test_fehlgeschlagener_start_sperrt_nicht(self):
        # Review PR #31: Fällt die Datenbank beim Start kurz aus, bleibt keine Anmeldung im Wartestatus hängen.
        echt = self.zustand.speicher.widerruf_stand
        aufrufe = []

        def einmal_kaputt():
            aufrufe.append(1)
            if len(aufrufe) == 1:
                raise sqlite3.OperationalError("database is locked")
            return echt()
        with patch.object(self.zustand.speicher, "widerruf_stand", einmal_kaputt):
            client = json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}})
            antwort, inhalt = self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": client},
                                           kopf=self.papa_fern, extern=True)
            # Verständliche Meldung am Formular statt abgebrochener Anfrage (Review PR #31).
            self.assertEqual(antwort.status, 409, inhalt)
            self.assertIn("nicht gestartet", json.loads(inhalt)["fehler"])
            self.assertNotEqual(self.zustand.google_status.get("standard", {}).get("status"), "wartet")
            self.verbinden(self.papa_fern, True)  # erneut verbinden geht sofort

    def test_waehrend_des_einloesens_kein_zweites_formular(self):
        # Review PR #31: Solange ein Abschluss bei Google eingelöst wird, liefert der Status weder Link noch Einfügeformular.
        unterwegs, weiter = self.einloesen_anhalten()
        start = self.verbinden(self.papa_fern, True)
        self.assertTrue(self.lesen(self.papa_fern, True)["google"][0].get("einfuegen"))
        ergebnis = []
        faden = self.abschliessen_im_hintergrund(self.rueckleitung_fuer(start), ergebnis)
        try:
            self.assertTrue(unterwegs.wait(5))
            g = self.lesen(self.papa_fern, True)["google"][0]
            self.assertEqual(g["verbindung"], "wartet")
            self.assertNotIn("adresse", g)
            self.assertNotIn("einfuegen", g)
        finally:
            weiter.set()
            faden.join(10)
        self.assertEqual(ergebnis[0][0].status, 200, ergebnis[0][1])

    def test_abgelehnter_code_ohne_datenbank_sperrt_nicht(self):
        # Review PR #31: Lehnt Google den Code ab und ist gerade dann die Datenbank nicht erreichbar, endet der Versuch trotzdem.
        self.sim.token_fehler = "invalid_grant"
        start = self.verbinden(self.papa_fern, True)
        echt = self.zustand.speicher.widerruf_stand
        aufrufe = []

        def einmal_kaputt():
            aufrufe.append(1)
            if len(aufrufe) == 1:
                raise sqlite3.OperationalError("database is locked")
            return echt()
        with patch.object(self.zustand.speicher, "widerruf_stand", einmal_kaputt):
            antwort, inhalt = self.anfrage("POST", "/api/quellen/google/rueckleitung",
                                           {"adresse": self.rueckleitung_fuer(start)}, kopf=self.papa_fern, extern=True)
        self.assertEqual(antwort.status, 409, inhalt)
        self.assertIn("Profil → Google Kalender", json.loads(inhalt)["fehler"])
        self.assertEqual(aufrufe, [1])
        g = self.lesen(self.papa_fern, True)["google"][0]
        self.assertEqual(g["verbindung"], "fehler")
        self.sim.token_fehler = None
        self.verbinden(self.papa_fern, True)  # erneut verbinden geht sofort

    def test_wartende_anmeldung_verfaellt(self):
        with patch.object(server, "GOOGLE_EINFUEGEN_FRIST", -1):
            self.verbinden(self.papa_fern, True)
        g = self.lesen(self.papa_fern, True)["google"][0]
        self.assertEqual(g["verbindung"], "fehler")
        self.assertIn("abgelaufen", g["meldung"])
        self.verbinden(self.papa_fern, True)  # sperrt das erneute Verbinden nicht


class SperreJeGeraet(unittest.TestCase):
    """Hinter Traefik kommt jede Anfrage von derselben Adresse: Fehlversuche zählen je Gerät (X-Forwarded-For vom Proxy)."""

    def starten(self, proxys):
        d = daten.laden()
        self.zustand = server.Zustand(d, dict(CODES), d["demo_jetzt"], proxys=proxys)
        sv = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        threading.Thread(target=sv.serve_forever, daemon=True).start()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        self.port = sv.server_address[1]
        warten = patch.object(server.zeit, "sleep", lambda _: None)
        warten.start()
        self.addCleanup(warten.stop)

    def anmelden(self, code, kopf):
        verbindung = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        verbindung.request("POST", "/api/anmelden", body=json.dumps({"code": code}).encode(),
                           headers={"Content-Type": "application/json", **kopf})
        antwort = verbindung.getresponse()
        antwort.read()
        verbindung.close()
        return antwort

    def test_fehlversuche_eines_geraets_sperren_nur_dieses(self):
        self.starten((ipaddress.ip_network("127.0.0.1/32"),))
        for _ in range(server.FEHLVERSUCHE_LIMIT):
            self.assertEqual(self.anmelden("falsch-falsch", {"X-Forwarded-For": "192.0.2.10"}).status, 401)
        self.assertEqual(self.anmelden(CODES[ELTERN], {"X-Forwarded-For": "192.0.2.10"}).status, 429)
        # Ein anderes Gerät (z. B. das Küchentablet) bleibt unberührt; maßgeblich ist der letzte Eintrag (vom Proxy gesetzt)
        self.assertEqual(self.anmelden(CODES[FAMILIE], {"X-Forwarded-For": "192.0.2.10, 192.0.2.20"}).status, 200)

    def test_ohne_eingetragenen_proxy_zaehlt_x_forwarded_for_nicht(self):
        self.starten(())
        for i in range(server.FEHLVERSUCHE_LIMIT):
            self.anmelden("falsch-falsch", {"X-Forwarded-For": f"192.0.2.{i}"})  # wechselnde Angabe hebelt die Sperre nicht aus
        self.assertEqual(self.anmelden(CODES[ELTERN], {"X-Forwarded-For": "192.0.2.99"}).status, 429)

    def test_secure_cookie_nur_hinter_https_proxy(self):
        self.starten((ipaddress.ip_network("127.0.0.0/8"),))
        sicher = self.anmelden(CODES[ELTERN], {"X-Forwarded-For": "192.0.2.1", "X-Forwarded-Proto": "https"})
        self.assertIn("; Secure", sicher.getheader("Set-Cookie"))
        offen = self.anmelden(CODES[ELTERN], {"X-Forwarded-For": "192.0.2.1", "X-Forwarded-Proto": "http"})
        self.assertNotIn("Secure", offen.getheader("Set-Cookie"))

    def test_proxy_angabe_wird_geprueft(self):
        self.assertEqual(server.proxys_lesen(" 172.18.0.2, 10.0.0.0/24 "),
                         (ipaddress.ip_network("172.18.0.2/32"), ipaddress.ip_network("10.0.0.0/24")))
        for falsch in ("traefik", "10.0.0.0/8"):
            with self.subTest(falsch=falsch), self.assertRaises(ValueError):
                server.proxys_lesen(falsch)


class Startschalter(unittest.TestCase):
    BASIS = {"HOMEBASE_CODE_ELTERN": CODES[ELTERN], "HOMEBASE_CODE_FAMILIE": CODES[FAMILIE]}
    ACCESS = {"HOMEBASE_ACCESS": "ein", "HOMEBASE_ACCESS_TEAM": TEAM, "HOMEBASE_ACCESS_AUD": AUD,
              "HOMEBASE_ACCESS_PERSONEN": json.dumps(PERSONEN)}

    def starten(self, umgebung):
        ausgabe = io.StringIO()
        with patch.dict(os.environ, {**self.BASIS, **umgebung}, clear=True), patch.object(server, "erzeugen") as erzeugen, \
                patch.object(server.threading, "Thread"), redirect_stdout(ausgabe), redirect_stderr(ausgabe):
            code = server.main()
        return code, ausgabe.getvalue(), erzeugen

    def test_standardmaessig_aus(self):
        code, _, erzeugen = self.starten({})
        self.assertEqual(code, 0)
        self.assertEqual(erzeugen.call_count, 1)

    def test_eingeschaltet_startet_zwei_eingaenge(self):
        code, ausgabe, erzeugen = self.starten({**self.ACCESS, "HOMEBASE_ACCESS_PORT": "8090"})
        self.assertEqual(code, 0, ausgabe)
        self.assertEqual(erzeugen.call_count, 2)
        self.assertEqual(erzeugen.call_args_list[1].args[2], 8090)
        self.assertTrue(erzeugen.call_args_list[1].kwargs["extern"])
        self.assertIn("Fernzugang", ausgabe)
        self.assertNotIn("example.org", ausgabe)

    def test_fehlerhafte_einstellungen_verhindern_den_start(self):
        faelle = {
            "Schalter": {"HOMEBASE_ACCESS": "ja"},
            "Team fehlt": {**self.ACCESS, "HOMEBASE_ACCESS_TEAM": ""},
            "AUD fehlt": {**self.ACCESS, "HOMEBASE_ACCESS_AUD": ""},
            "Personen kein JSON": {**self.ACCESS, "HOMEBASE_ACCESS_PERSONEN": "mama"},
            "Personen fehlen": {**self.ACCESS, "HOMEBASE_ACCESS_PERSONEN": ""},
            "gleicher Port": {**self.ACCESS, "HOMEBASE_ACCESS_PORT": "8080"},
            "Port keine Zahl": {**self.ACCESS, "HOMEBASE_ACCESS_PORT": "abc"},
            "keine Eltern": {**self.ACCESS, "HOMEBASE_ACCESS_PERSONEN": json.dumps({"omi@example.org": "omi-opa"})},
            "Proxy": {"HOMEBASE_PROXY": "traefik"},
        }
        for name, umgebung in faelle.items():
            with self.subTest(fall=name):
                code, ausgabe, erzeugen = self.starten(umgebung)
                self.assertEqual(code, 2, ausgabe)
                self.assertIn("homebase startet nicht", ausgabe)
                erzeugen.assert_not_called()

    def test_app_anmeldung_nur_mit_eigener_kennung_und_beispieldaten(self):
        app = {"HOMEBASE_ACCESS_APP_AUD": "c" * 64}
        code, ausgabe, _ = self.starten({**self.ACCESS, **app})
        self.assertEqual(code, 0, ausgabe)
        self.assertIn("Versuch der App-Anmeldung", ausgabe)
        for name, umgebung in {"ohne Fernzugang": app, "gleiche Kennung": {**self.ACCESS, "HOMEBASE_ACCESS_APP_AUD": AUD},
                               "keine Kennung": {**self.ACCESS, "HOMEBASE_ACCESS_APP_AUD": "app"}}.items():
            with self.subTest(fall=name):
                code, ausgabe, erzeugen = self.starten(umgebung)
                self.assertEqual(code, 2, ausgabe)
                self.assertIn("HOMEBASE_ACCESS_APP_AUD", ausgabe)
                erzeugen.assert_not_called()
        with patch.dict(os.environ, app), self.assertRaises(ValueError):
            server.access_app_einrichten(True, access.Pruefer(TEAM, AUD, PERSONEN, holen=Schluesselserver("k1")))

    def test_nicht_mit_echten_daten(self):
        code, ausgabe, _ = self.starten({**self.ACCESS, "HOMEBASE_QUELLEN": "echt", "HOMEBASE_DATEN": "/tmp/familie.json"})
        self.assertEqual(code, 2)


class CloudflareSimulator:
    """Steht im Browsertest vor dem externen Eingang wie Cloudflare Access: Ist die Anmeldung gültig, hängt er den Nachweis an und
    leitet weiter. Ist sie abgelaufen, antwortet er auf Anfragen mit X-Requested-With mit 401, sonst mit einer Umleitung zur
    (hier nicht erreichbaren) Anmeldeseite. /cdn-cgi/access/logout beendet die Anmeldung. stoerung: Tunnel weg (502)."""

    def __init__(self, ziel_port):
        self.angemeldet = True
        self.stoerung = False
        simulator = self

        class Weiterleitung(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _antworten(self, status, kopf, roh=b""):
                self.send_response(status)
                for name, wert in kopf:
                    self.send_header(name, wert)
                self.send_header("Content-Length", str(len(roh)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(roh)

            def _weiter(self):
                laenge = int(self.headers.get("Content-Length") or 0)
                koerper = self.rfile.read(laenge) if laenge else None
                if self.path.startswith(access.ABMELDEN):
                    simulator.angemeldet = False
                    return self._antworten(200, [("Content-Type", "text/html; charset=utf-8")], "<p>Abgemeldet</p>".encode())
                if self.path == "/__leer":  # nur für den Test: leere Seite derselben Herkunft, ohne App (Browserspeicher lesen)
                    return self._antworten(200, [("Content-Type", "text/html; charset=utf-8")], b"<p>leer</p>")
                if simulator.stoerung:
                    return self._antworten(502, [("Content-Type", "text/html")], b"Bad gateway")
                if not simulator.angemeldet:
                    if self.headers.get("X-Requested-With") == "XMLHttpRequest":
                        return self._antworten(401, [("Content-Type", "text/html")], b"Unauthorized")
                    return self._antworten(302, [("Location", "http://127.0.0.1:9/cdn-cgi/access/login")])
                kopf = {k: v for k, v in self.headers.items() if k.lower() not in ("connection", "content-length")}
                kopf[access.KOPF] = nachweis()
                verbindung = http.client.HTTPConnection("127.0.0.1", ziel_port, timeout=10)
                verbindung.request(self.command, self.path, body=koerper, headers=kopf)
                antwort = verbindung.getresponse()
                roh = antwort.read()
                verbindung.close()
                self._antworten(antwort.status, [(k, v) for k, v in antwort.getheaders()
                                                 if k.lower() not in ("content-length", "connection", "transfer-encoding")], roh)

            do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = _weiter

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Weiterleitung)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.adresse = f"http://127.0.0.1:{self.server.server_address[1]}/"

    def beenden(self):
        self.server.shutdown()
        self.server.server_close()


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class FernzugangBrowser(unittest.TestCase):
    """Oberfläche am Fernzugang: keine Code-Anmeldung, Offline-Stand nur nach Einschalten, Löschen bei Ablehnung und Abmelden."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        eigener = os.environ.get("HOMEBASE_TEST_BROWSER")
        try:
            optionen = {"executable_path": eigener} if eigener and not PFLICHT else {"channel": "msedge"}
            cls.browser = cls.pw.chromium.launch(**optionen)
        except Exception as fehler:  # noqa: BLE001
            cls.pw.stop()
            if PFLICHT:
                raise
            raise unittest.SkipTest(f"Microsoft Edge nicht startbar: {fehler}") from None

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        # Zuerst angelegt und damit zuletzt entfernt: Bis der Server beendet ist, kann eine Anfrage der Seite noch in den Datenordner schreiben.
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        d = daten.laden()
        pruefer = access.Pruefer(TEAM, AUD, PERSONEN, holen=Schluesselserver("k1"))
        zustand = self.zustand = server.Zustand(d, dict(CODES), d["demo_jetzt"], access=pruefer)
        sv = server.erzeugen(zustand, "127.0.0.1", 0, protokoll=False, extern=True)
        threading.Thread(target=sv.serve_forever, daemon=True).start()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        self.cf = CloudflareSimulator(sv.server_address[1])
        self.addCleanup(self.cf.beenden)
        self.kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(self.kontext.close)
        self.seite = self.kontext.new_page()
        self.fehler = []
        self.seite.on("pageerror", lambda e: self.fehler.append(str(e)))

    def oeffnen(self):
        self.seite.goto(self.cf.adresse)
        self.seite.get_by_role("heading", name="Mein Tag").or_(self.seite.get_by_role("heading", name="Heute")).first.wait_for()
        self.seite.evaluate("navigator.serviceWorker.ready.then(() => true)")

    def stand(self):
        return self.seite.evaluate("localStorage.getItem('homebase-letzter-stand')")

    def offline_einschalten(self):
        self.seite.goto(self.cf.adresse + "#/profil/offline")
        self.seite.get_by_role("heading", name="Ohne Netz").wait_for()
        self.seite.get_by_label("Das ist mein Gerät: letzten Stand offline speichern").check()
        self.seite.goto(self.cf.adresse + "#/heute")
        self.seite.wait_for_function("localStorage.getItem('homebase-letzter-stand') !== null")

    def test_ohne_einschalten_wird_nichts_gespeichert_und_es_gibt_keine_code_anmeldung(self):
        self.oeffnen()
        self.assertEqual(self.seite.get_by_label("Zugangscode").count(), 0)
        self.seite.goto(self.cf.adresse + "#/profil/offline")
        self.seite.get_by_role("heading", name="Ohne Netz").wait_for()
        self.assertFalse(self.seite.get_by_label("Das ist mein Gerät: letzten Stand offline speichern").is_checked())
        self.assertEqual(self.seite.get_by_role("heading", name="Zugangscode").count(), 0)
        self.assertIsNone(self.stand())
        self.kontext.set_offline(True)
        self.seite.reload()
        self.seite.get_by_text("Keine Verbindung zum homebase-Server. Stand unbekannt.").wait_for()
        self.assertEqual(self.fehler, [])

    def test_eingeschaltet_bleibt_der_stand_offline_und_bei_stoerung_erhalten(self):
        self.oeffnen()
        self.offline_einschalten()
        self.kontext.set_offline(True)
        self.seite.reload()
        self.seite.get_by_text("angezeigt wird der Stand von").wait_for()
        self.kontext.set_offline(False)
        self.cf.stoerung = True  # Tunnel weg: 502 ist keine Ablehnung, der Stand bleibt
        self.seite.reload()
        self.seite.get_by_text("angezeigt wird der Stand von").or_(self.seite.get_by_text("Stand unbekannt")).first.wait_for()
        self.assertIsNotNone(self.stand())
        self.assertEqual(self.fehler, [])

    def test_abgelaufene_anmeldung_loescht_den_stand_statt_offline_zu_zeigen(self):
        self.oeffnen()
        self.offline_einschalten()
        self.cf.angemeldet = False
        self.seite.goto(self.cf.adresse + "#/woche")  # Abruf in der offenen App: Cloudflare antwortet 401
        self.seite.get_by_text("Anmeldung abgelaufen oder beendet. Bitte neu anmelden.").wait_for()
        self.assertIsNone(self.stand())
        self.assertEqual(self.seite.get_by_label("Zugangscode").count(), 0)
        self.assertEqual(self.fehler, [])

    def test_ablehnung_beim_laden_der_seite_verhindert_den_offline_start(self):
        self.oeffnen()
        self.offline_einschalten()
        self.cf.angemeldet = False
        try:  # Cloudflare leitet zur (hier nicht erreichbaren) Anmeldeseite um; der Service Worker merkt sich die Ablehnung
            self.seite.goto(self.cf.adresse)
        except Exception:  # noqa: BLE001 - Fehlerseite des Browsers
            pass
        self.kontext.set_offline(True)
        self.seite.goto(self.cf.adresse)
        self.seite.get_by_text("Keine Verbindung zum homebase-Server. Stand unbekannt.").wait_for()
        self.assertIsNone(self.stand())

    def test_ablehnung_beim_laden_der_seite_loescht_den_stand_sofort(self):
        # Codex-Review PR #15: Der Stand verschwindet schon bei der Ablehnung, nicht erst beim nächsten Start der App (die Löschseite
        # des Service Workers läuft vor der Umleitung zur Anmeldung).
        self.oeffnen()
        self.offline_einschalten()
        self.seite.evaluate("sessionStorage.setItem('homebase-essen-wahl', '{}')")  # gemerkte Filter in Essen (Review PR #88)
        self.cf.angemeldet = False
        with self.seite.expect_event("requestfailed", lambda r: r.url.startswith("http://127.0.0.1:9/")):
            try:
                self.seite.reload()
            except Exception:  # noqa: BLE001 - die Umleitung endet auf der Fehlerseite des Browsers
                pass
        self.seite.goto(self.cf.adresse + "__leer")  # dieselbe Herkunft, ohne app.js
        self.assertIsNone(self.stand())
        self.assertIsNone(self.seite.evaluate("sessionStorage.getItem('homebase-essen-wahl')"))
        self.assertEqual(self.seite.evaluate("localStorage.getItem('homebase-offline-erlaubt')"), "1")  # Gerät bleibt freigegeben

    def test_wiederverbinden_prueft_die_anmeldung_auch_im_profil(self):
        # Codex-Review PR #15: Der Aktualisierungstakt überspringt das Profil; die Sitzung wird beim Wiederverbinden trotzdem geprüft.
        self.oeffnen()
        self.offline_einschalten()
        self.seite.goto(self.cf.adresse + "#/profil/offline")
        self.seite.get_by_role("heading", name="Ohne Netz").wait_for()
        self.kontext.set_offline(True)
        self.cf.angemeldet = False  # inzwischen in Cloudflare widerrufen
        self.kontext.set_offline(False)
        self.seite.get_by_text("Anmeldung abgelaufen oder beendet. Bitte neu anmelden.").wait_for()
        self.assertIsNone(self.stand())
        self.assertEqual(self.fehler, [])

    def test_ohne_einschalten_zeigt_auch_ein_offener_tab_offline_keine_daten(self):
        # Codex-Review PR #15: Die Gerätefreigabe gilt auch für den Stand im Arbeitsspeicher eines schon geöffneten Tabs, auch für
        # einen offenen Dialog (hier die Essensdetails).
        self.oeffnen()
        self.seite.get_by_role("region", name="Tagesablauf").locator(".kuerzel").first.click()
        dialog = self.seite.locator("#essen-dialog")
        dialog.wait_for()
        self.kontext.set_offline(True)
        self.seite.get_by_text("Keine Verbindung. Stand unbekannt.").wait_for()
        dialog.wait_for(state="hidden")
        self.assertEqual(self.seite.get_by_text("angezeigt wird der Stand von").count(), 0)
        self.seite.goto(self.cf.adresse + "#/woche")
        self.seite.get_by_text("Keine Verbindung. Stand unbekannt.").wait_for()
        self.assertEqual(self.seite.get_by_text("angezeigt wird der Stand von").count(), 0)
        self.assertIsNone(self.stand())
        self.assertEqual(self.fehler, [])

    def test_abmelden_erreicht_cloudflare_auch_wenn_homebase_nicht_antwortet(self):
        # Codex-Review PR #15: Ein 502 von homebase hält die Cloudflare-Sitzung nicht offen.
        self.oeffnen()
        self.offline_einschalten()
        self.seite.goto(self.cf.adresse + "#/profil/offline")
        self.seite.get_by_role("heading", name="Ohne Netz").wait_for()
        self.seite.goto(self.cf.adresse + "#/profil/konto")
        self.seite.get_by_role("button", name="Abmelden").first.wait_for()
        self.cf.stoerung = True
        self.seite.get_by_role("button", name="Abmelden").first.click()
        self.seite.wait_for_url("**/cdn-cgi/access/logout")
        self.assertFalse(self.cf.angemeldet)
        self.assertIsNone(self.stand())

    def test_einschalten_datiert_einen_alten_stand_nicht_neu(self):
        # Codex-Review PR #15: Beim Einschalten gilt die ursprüngliche Abrufzeit; älter als 7 Tage wird nichts gespeichert.
        self.oeffnen()
        self.seite.goto(self.cf.adresse + "#/profil/offline")
        self.seite.get_by_role("heading", name="Ohne Netz").wait_for()
        self.seite.evaluate("zustand.letzterAbruf = new Date(Date.now() - 8 * 24 * 3600 * 1000)")
        self.seite.get_by_label("Das ist mein Gerät: letzten Stand offline speichern").check()
        self.assertIsNone(self.stand())
        vor_einer_stunde = self.seite.evaluate("zustand.letzterAbruf = new Date(Date.now() - 3600 * 1000); zustand.letzterAbruf.getTime()")
        feld = self.seite.get_by_label("Das ist mein Gerät: letzten Stand offline speichern")
        feld.uncheck()
        feld.check()
        gespeichert = json.loads(self.stand())
        self.assertEqual({e["abgerufen"] for e in gespeichert["eintraege"].values()}, {vor_einer_stunde})

    def test_ohne_einschalten_blendet_offline_auch_den_wochenrhythmus_aus(self):
        # Codex-Review PR #15: auch datenführende Ansichten außerhalb von Heute/Tag/Woche/Essen (hier der Wochenrhythmus)
        self.planen_einrichten()
        self.oeffnen()
        self.seite.goto(self.cf.adresse + "#/profil/einstellungen/wochenrhythmus")
        woche = self.seite.get_by_role("list", name="Tage der Woche")
        woche.wait_for()
        self.kontext.set_offline(True)
        self.seite.get_by_text("Keine Verbindung. Stand unbekannt.").wait_for()
        self.assertEqual(woche.count(), 0)
        self.kontext.set_offline(False)
        woche.wait_for()
        self.assertEqual(self.fehler, [])

    def test_ablehnung_in_einem_tab_gilt_fuer_alle_offenen_tabs(self):
        # Codex-Review PR #15: Ein zweiter Tab zeigt nach der Ablehnung auch offline keine Familiendaten mehr.
        self.oeffnen()
        self.offline_einschalten()
        zweiter = self.kontext.new_page()
        zweiter.goto(self.cf.adresse + "#/heute")
        zweiter.get_by_role("heading", name="Mein Tag").or_(zweiter.get_by_role("heading", name="Heute")).first.wait_for()
        self.cf.angemeldet = False
        self.seite.goto(self.cf.adresse + "#/woche")  # Abruf im ersten Tab: Cloudflare lehnt ab
        self.seite.get_by_text("Anmeldung abgelaufen oder beendet. Bitte neu anmelden.").wait_for()
        zweiter.get_by_text("Anmeldung abgelaufen oder beendet. Bitte neu anmelden.").wait_for()
        self.kontext.set_offline(True)
        zweiter.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.assertEqual(zweiter.get_by_text("angezeigt wird der Stand von").count(), 0)
        self.assertIsNone(zweiter.evaluate("zustand.letzteDaten"))
        self.assertIsNone(self.stand())
        self.assertEqual(self.fehler, [])

    def planen_einrichten(self):
        self.zustand.speicher = speicher.Speicher(self.ordner.name, daten.roh_laden())  # Planen braucht einen Datenordner
        self.zustand.daten = self.zustand.speicher.daten()

    def rhythmus_mit_entwurf(self):
        self.planen_einrichten()
        self.oeffnen()
        self.offline_einschalten()
        self.seite.goto(self.cf.adresse + "#/profil/einstellungen/wochenrhythmus")
        speichern = self.seite.get_by_role("button", name="Woche speichern")
        self.seite.get_by_role("button", name="Montag bearbeiten").click()
        zeit = self.seite.locator("main input.zeitfeld").first
        zeit.fill("06:45")  # ungespeicherter Entwurf
        return speichern, zeit

    def gesperrt(self):
        return self.seite.evaluate("document.querySelector('main').inert")

    def test_mit_einschalten_ist_der_wochenrhythmus_offline_gesperrt(self):
        # Codex-Review PR #15: Auch mit Gerätefreigabe ist die Planung ohne Verbindung nicht bedienbar und sagt das. Nach dem
        # Wiederverbinden ist sie wieder frei, ohne Neuladen: Der Entwurf bleibt erhalten.
        speichern, zeit = self.rhythmus_mit_entwurf()
        self.kontext.set_offline(True)
        self.seite.get_by_text("Änderungen sind erst wieder möglich, wenn homebase erreichbar ist").wait_for()
        self.assertTrue(self.gesperrt())
        self.kontext.set_offline(False)
        self.seite.wait_for_function("() => !document.querySelector('main').inert")
        self.assertTrue(speichern.is_enabled())
        self.assertEqual(zeit.input_value(), "06:45")
        self.assertTrue(self.seite.locator("#banner").is_hidden())
        self.assertEqual(self.fehler, [])

    def test_mit_einschalten_bleibt_die_planung_bei_serverfehler_bis_zum_erfolgreichen_abruf_gesperrt(self):
        # Codex-Review PR #15: Ein 502 beim Speichern (Tunnel weg) sperrt die Planung wie offline. Das Ende dieses Speicherns gibt
        # nichts frei, erst ein danach begonnener erfolgreicher Abruf. Der Entwurf bleibt erhalten.
        speichern, zeit = self.rhythmus_mit_entwurf()
        self.cf.stoerung = True
        with self.seite.expect_response(lambda r: "/api/wochenrhythmus" in r.url and r.status == 502):
            speichern.click()
        self.seite.get_by_text("Änderungen sind erst wieder möglich, wenn homebase erreichbar ist").wait_for()
        self.seite.wait_for_function("() => !document.querySelector('main button[type=submit]').disabled")  # Speichern beendet
        self.assertTrue(self.gesperrt())
        with self.seite.expect_response(lambda r: "/api/sitzung" in r.url and r.status == 502):
            self.seite.evaluate("aktualisieren()")  # Prüfabruf während der Störung: bleibt gesperrt
        self.assertTrue(self.gesperrt())
        self.cf.stoerung = False
        with self.seite.expect_response(lambda r: "/api/sitzung" in r.url and r.status == 200):
            self.seite.evaluate("aktualisieren()")
        self.seite.wait_for_function("() => !document.querySelector('main').inert")
        self.assertEqual(zeit.input_value(), "06:45")
        self.assertEqual(self.fehler, [])

    def test_verspaetete_planungsantwort_zeichnet_offline_nichts_mehr(self):
        # Codex-Review PR #15: Eine vor dem Abbruch begonnene Antwort bringt die ausgeblendete Planung nicht zurück.
        self.planen_einrichten()
        self.oeffnen()
        gehalten = []
        self.seite.route("**/api/planung*", lambda r: gehalten.append(r))
        with self.seite.expect_request("**/api/planung*"):
            self.seite.goto(self.cf.adresse + "#/profil/einstellungen/wochenrhythmus")
        self.seite.wait_for_function("() => document.querySelector('main')?.innerText.includes('Lädt')")
        self.kontext.set_offline(True)
        self.seite.get_by_text("Keine Verbindung. Stand unbekannt.").wait_for()
        antwort = gehalten[0].fetch()
        with self.seite.expect_event("requestfinished", lambda r: "/api/planung" in r.url):
            gehalten[0].fulfill(response=antwort)
        # Eine verworfene Antwort hat kein eigenes Ereignis: kurz warten, bis die Seite sie verarbeitet hätte.
        self.seite.evaluate("() => new Promise((fertig) => setTimeout(fertig, 100))")
        self.assertEqual(self.seite.get_by_role("list", name="Tage der Woche").count(), 0)
        self.seite.unroute("**/api/planung*")
        self.kontext.set_offline(False)

    def test_fehlendes_changelog_sperrt_das_profil_nicht(self):
        # Codex-Review PR #111: Ein 503 nur für das Changelog galt als „Keine Verbindung“ und sperrte Darstellung und Abmelden.
        self.enterContext(patch.object(aenderungen, "DATEI", Path(self.ordner.name) / "gibt-es-nicht.md"))
        self.oeffnen()
        self.seite.goto(self.cf.adresse + "#/profil/changelog")
        self.seite.get_by_role("region", name="Changelog").get_by_text("Nicht abrufbar: Die Änderungen sind gerade nicht lesbar.").wait_for()
        self.assertFalse(self.seite.evaluate("document.querySelector('main').inert"))
        self.assertEqual(self.seite.get_by_text("Keine Verbindung").count(), 0)
        self.seite.goto(self.cf.adresse + "#/profil/darstellung")
        self.seite.get_by_label("Dunkel").check(timeout=5000)
        self.assertEqual(self.fehler, [])

    def test_abmelden_beendet_auch_die_cloudflare_sitzung(self):
        self.oeffnen()
        self.offline_einschalten()
        self.seite.goto(self.cf.adresse + "#/profil/konto")
        self.seite.get_by_role("button", name="Abmelden").first.click()
        self.seite.wait_for_url("**/cdn-cgi/access/logout")
        self.assertFalse(self.cf.angemeldet)
        self.assertIsNone(self.stand())
        self.assertIsNone(self.seite.evaluate("localStorage.getItem('homebase-offline-erlaubt')"))
        self.assertEqual(self.fehler, [])


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class FernzugangEinrichtenBrowser(unittest.TestCase):
    """Entscheidung des Nutzers vom 07.12.2026: Am Fernzugang des Home-Lab-Servers trägt ein Elternteil das MensaMax-Kennwort
    ein und verbindet Google mit dem Einfüge-Schritt, am Handy. Nur erfundene Daten, Google simuliert."""

    setUpClass = classmethod(FernzugangBrowser.setUpClass.__func__)
    tearDownClass = classmethod(FernzugangBrowser.tearDownClass.__func__)

    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.sim = test_quellen.GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        self.ablage = geheim.Speicherintern()
        pruefer = access.Pruefer(TEAM, AUD, PERSONEN, holen=Schluesselserver("k1"))
        self.zustand = server.Zustand(
            None, dict(CODES), JETZT, ordner.name, basis_roh=familie_roh(), echt=True, geheim_fabrik=lambda: self.ablage,
            google_urls={"auth": self.sim.basis + "/auth", "token": self.sim.basis + "/token", "api": self.sim.basis + "/calendar/v3"},
            personen_codes={"mama": "mama-code-0001", "papa": "papa-code-0001"}, iterationen=1000, access=pruefer,
            server_betrieb=True)
        sv = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False, extern=True)
        threading.Thread(target=sv.serve_forever, daemon=True).start()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        self.port = sv.server_address[1]
        self.cf = CloudflareSimulator(self.port)
        self.addCleanup(self.cf.beenden)
        self.kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(self.kontext.close)
        self.seite = self.kontext.new_page()
        self.fehler = []
        self.seite.on("pageerror", lambda e: self.fehler.append(str(e)))

    def papa(self, methode, pfad, koerper=None):
        """Zweites Gerät: Papa über den Fernzugang, direkt an homebase."""
        verbindung = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        kopf = {"Content-Type": "application/json", "Host": "homebase.example", access.KOPF: nachweis(email="papa@example.org")}
        verbindung.request(methode, pfad, body=json.dumps(koerper).encode() if koerper is not None else None, headers=kopf)
        antwort = verbindung.getresponse()
        inhalt = json.loads(antwort.read().decode("utf-8"))
        verbindung.close()
        return antwort.status, inhalt

    def test_verbinden_sieht_aus_wie_ein_knopf(self):
        # Wunsch des Nutzers vom 08.12.2026: „Neu verbinden …“ war nicht als Knopf erkennbar (nur Überschriftenstil).
        s = self.seite
        s.goto(self.cf.adresse + "#/profil/quellen")
        zeile = s.get_by_text("Verbinden …")
        zeile.wait_for()
        stil = zeile.evaluate("""e => { const c = getComputedStyle(e);
            return { rand: c.borderTopWidth, ecke: c.borderTopLeftRadius, hoehe: c.height, fett: c.fontWeight }; }""")
        self.assertEqual(stil, {"rand": "1px", "ecke": "8px", "hoehe": "32px", "fett": "600"})
        self.assertGreaterEqual(beruehrhoehe(s, zeile), HANDY_TIPP)
        zeile.click()  # klappt auf
        s.get_by_label("oder Inhalt einfügen").wait_for()

    def test_markierung_am_i_ist_klein_und_knoepfe_haben_abstand(self):
        # Rückmeldung des Nutzers vom 27.12.2026: Die Markierung am „i“ überdeckte die Überschrift, Knöpfe klebten an Feld und Linie.
        s = self.seite
        s.goto(self.cf.adresse + "#/profil/quellen")
        s.get_by_text("Verbinden …").click()
        for breite in (375, 1366):
            with self.subTest(breite=breite):
                s.set_viewport_size({"width": breite, "height": 1000})
                masse = s.evaluate("""() => {
                    const kasten = (e) => e.getBoundingClientRect(), titel = document.getElementById("google-titel");
                    const info = titel.parentElement.querySelector(".info-knopf"), stil = getComputedStyle(info), rand = parseFloat(stil.paddingLeft);
                    const feld = document.querySelector(".familie-details textarea"), knopf = document.querySelector(".familie-details .primary");
                    return { flaeche: stil.backgroundClip, kreis: kasten(info).width - 2 * rand, luft: kasten(info).left + rand - kasten(titel).right,
                      unterFeld: kasten(knopf).top - kasten(feld).bottom, unterKnopf: kasten(knopf.closest(".panel")).bottom - kasten(knopf).bottom }; }""")
                self.assertEqual(masse["flaeche"], "content-box")
                self.assertAlmostEqual(masse["kreis"], 24, delta=0.5)
                self.assertGreaterEqual(masse["luft"], 3)
                self.assertGreaterEqual(masse["unterFeld"], 8)
                self.assertGreaterEqual(masse["unterKnopf"], 8)

    def test_abgebrochener_abschluss_bleibt_als_meldung_stehen(self):
        # Review PR #31: Papa trennt und verbindet neu, während Mamas Abschluss bei Google eingelöst wird. Mamas Ansicht zeigt
        # danach den Abbruch ihres Versuchs, nicht nur „Verbunden“ aus Papas Verbindung.
        echt, unterwegs, weiter = google_kalender.code_einloesen, threading.Event(), threading.Event()
        aufrufe = []

        def angehalten(*args, **kwargs):
            aufrufe.append(1)
            if len(aufrufe) == 1:
                unterwegs.set()
                weiter.wait(10)
            return echt(*args, **kwargs)
        self.enterContext(patch.object(google_kalender, "code_einloesen", angehalten))
        s = self.seite
        client = json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}})
        s.goto(self.cf.adresse + "#/profil/quellen")
        s.get_by_text("Verbinden …").click()
        s.get_by_label("oder Inhalt einfügen").fill(client)
        s.get_by_role("button", name="Mit Google verbinden").click()
        link = s.locator("#g-standard-link")
        link.wait_for()
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(link.get_attribute("href")).query)["state"][0]
        s.get_by_label("Adresse der Seite „nicht erreichbar“").fill(
            "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"code": "guter-code", "state": state}))
        s.get_by_role("button", name="Anmeldung abschließen").click()
        self.assertTrue(unterwegs.wait(5))
        self.assertEqual(self.papa("DELETE", "/api/quellen/google/standard")[0], 200)
        status, start = self.papa("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": client})
        self.assertEqual(status, 200, start)
        papas_state = urllib.parse.parse_qs(urllib.parse.urlsplit(start["adresse"]).query)["state"][0]
        status, inhalt = self.papa("POST", "/api/quellen/google/rueckleitung", {"adresse": "http://127.0.0.1:8799/?" + urllib.parse.urlencode(
            {"code": "guter-code", "state": papas_state})})
        self.assertEqual(status, 200, inhalt)
        weiter.set()
        s.get_by_role("heading", name="Zugang „standard“: verbunden").wait_for()
        s.get_by_text("Diese Anmeldung wurde inzwischen abgebrochen", exact=False).wait_for()
        self.assertEqual(self.fehler, [])

    def test_falsche_adresse_bleibt_nach_statusaktualisierung_stehen(self):
        # Review PR #31: Zeichnet „Status aktualisieren“ das Formular neu, während die Antwort zur falschen Adresse unterwegs
        # ist, steht der Hinweis danach am neuen Formular (nicht im entfernten alten).
        s = self.seite
        s.goto(self.cf.adresse + "#/profil/quellen")
        s.get_by_text("Verbinden …").click()
        s.get_by_label("oder Inhalt einfügen").fill(json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}}))
        s.get_by_role("button", name="Mit Google verbinden").click()
        link = s.locator("#g-standard-link")
        link.wait_for()
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(link.get_attribute("href")).query)["state"][0]
        angehalten = []
        s.route("**/api/quellen/google/rueckleitung", lambda route: angehalten.append(route))
        alt = s.locator("#g-standard-rueckleitung").element_handle()
        s.get_by_label("Adresse der Seite „nicht erreichbar“").fill("http://127.0.0.1:8800/?code=x")
        s.get_by_role("button", name="Anmeldung abschließen").click()
        for _ in range(100):
            if angehalten:
                break
            s.wait_for_timeout(50)
        self.assertTrue(angehalten, "Abschluss unterwegs")
        with s.expect_response("**/api/familie"):
            s.locator("#g-standard-status").click()
        s.wait_for_function("alt => !alt.isConnected", arg=alt)  # Formular wurde neu gezeichnet
        with s.expect_response("**/api/quellen/google/rueckleitung"):
            angehalten[0].continue_()
        s.locator("#g-standard-meldung", has_text="Das ist nicht die erwartete Adresse").wait_for()
        s.unroute("**/api/quellen/google/rueckleitung")
        # Die Anmeldung wartet weiter: mit der richtigen Adresse geht es am neuen Formular weiter.
        s.get_by_label("Adresse der Seite „nicht erreichbar“").fill(
            "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"code": "guter-code", "state": state}))
        s.get_by_role("button", name="Anmeldung abschließen").click()
        s.get_by_role("heading", name="Zugang „standard“: verbunden").wait_for()
        self.assertNotIn("nicht die erwartete Adresse", s.locator("#g-standard-meldung").inner_text())
        self.assertEqual(self.fehler, [])

    def test_alter_adressfehler_ueberschreibt_keine_neu_geoeffnete_ansicht(self):
        # Review PR #31: Kommt die Antwort zur falschen Adresse erst nach einem Wechsel der Ansicht und einem erfolgreichen
        # Abschluss in der neu geöffneten Ansicht an, bleibt dort die Bestätigung stehen.
        s = self.seite
        s.goto(self.cf.adresse + "#/profil/quellen")
        s.get_by_text("Verbinden …").click()
        s.get_by_label("oder Inhalt einfügen").fill(json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}}))
        s.get_by_role("button", name="Mit Google verbinden").click()
        link = s.locator("#g-standard-link")
        link.wait_for()
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(link.get_attribute("href")).query)["state"][0]
        angehalten = []
        s.route("**/api/quellen/google/rueckleitung",
                lambda route: angehalten.append(route) if not angehalten else route.continue_())
        s.get_by_label("Adresse der Seite „nicht erreichbar“").fill("http://127.0.0.1:8800/?code=x")
        s.get_by_role("button", name="Anmeldung abschließen").click()
        for _ in range(100):
            if angehalten:
                break
            s.wait_for_timeout(50)
        self.assertTrue(angehalten, "Abschluss unterwegs")
        s.goto(self.cf.adresse + "#/profil/familie")
        s.get_by_role("heading", name="Kinder und Erwachsene", exact=True).wait_for()
        s.goto(self.cf.adresse + "#/profil/quellen")
        s.get_by_label("Adresse der Seite „nicht erreichbar“").fill(
            "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"code": "guter-code", "state": state}))
        s.get_by_role("button", name="Anmeldung abschließen").click()
        s.get_by_role("heading", name="Zugang „standard“: verbunden").wait_for()
        with s.expect_response("**/api/quellen/google/rueckleitung"):
            angehalten[0].continue_()
        s.wait_for_timeout(200)  # kein Ereignis: Die verspätete Antwort darf gerade nichts mehr zeichnen
        self.assertEqual(s.locator("#g-standard-meldung").inner_text(), "Verbunden (nur Leserechte).")
        self.assertEqual(self.fehler, [])

    def test_waehrend_des_einloesens_kein_zweiter_abschluss(self):
        # Review PR #31: „Status aktualisieren“ während des Einlösens bietet keinen zweiten Abschluss an.
        echt, unterwegs, weiter = google_kalender.code_einloesen, threading.Event(), threading.Event()

        def angehalten(*args, **kwargs):
            unterwegs.set()
            weiter.wait(10)
            return echt(*args, **kwargs)
        self.enterContext(patch.object(google_kalender, "code_einloesen", angehalten))
        self.addCleanup(weiter.set)
        s = self.seite
        s.goto(self.cf.adresse + "#/profil/quellen")
        s.get_by_text("Verbinden …").click()
        s.get_by_label("oder Inhalt einfügen").fill(json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}}))
        s.get_by_role("button", name="Mit Google verbinden").click()
        link = s.locator("#g-standard-link")
        link.wait_for()
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(link.get_attribute("href")).query)["state"][0]
        s.get_by_label("Adresse der Seite „nicht erreichbar“").fill(
            "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"code": "guter-code", "state": state}))
        s.get_by_role("button", name="Anmeldung abschließen").click()
        self.assertTrue(unterwegs.wait(5))
        with s.expect_response("**/api/familie"):
            s.locator("#g-standard-status").click()
        s.get_by_role("heading", name="Zugang „standard“: Anmeldung läuft").wait_for()
        self.assertEqual(s.locator("#g-standard-abschliessen").count(), 0)
        weiter.set()
        s.get_by_role("heading", name="Zugang „standard“: verbunden").wait_for()
        self.assertNotIn("erneut verbinden", s.locator("#g-standard-meldung").inner_text())
        self.assertEqual(self.fehler, [])

    def test_verspaeteter_statusabruf_bietet_laufenden_abschluss_nicht_erneut_an(self):
        # Review PR #31: Eine Statusantwort von vor dem Abschluss kommt an, während der Abschluss noch läuft. Das neu gezeichnete
        # Formular bietet keinen zweiten Abschluss an, und danach steht keine Fehlermeldung neben „verbunden“.
        echt, unterwegs, weiter = google_kalender.code_einloesen, threading.Event(), threading.Event()

        def angehalten(*args, **kwargs):
            unterwegs.set()
            weiter.wait(10)
            return echt(*args, **kwargs)
        self.enterContext(patch.object(google_kalender, "code_einloesen", angehalten))
        self.addCleanup(weiter.set)
        s = self.seite
        s.goto(self.cf.adresse + "#/profil/quellen")
        s.get_by_text("Verbinden …").click()
        s.get_by_label("oder Inhalt einfügen").fill(json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}}))
        s.get_by_role("button", name="Mit Google verbinden").click()
        link = s.locator("#g-standard-link")
        link.wait_for()
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(link.get_attribute("href")).query)["state"][0]
        # Statusabruf vor dem Abschluss: Antwort vom Server holen (Stand „wartet“ mit Formular), aber noch nicht ausliefern.
        geholt, zurueck = [], []
        s.route("**/api/familie", lambda route: (zurueck.append(route), geholt.append(route.fetch())) if not zurueck
                else route.continue_())
        s.locator("#g-standard-status").click()
        for _ in range(100):
            if geholt:
                break
            s.wait_for_timeout(50)
        self.assertTrue(geholt, "Statusabruf beim Server")
        s.get_by_label("Adresse der Seite „nicht erreichbar“").fill(
            "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"code": "guter-code", "state": state}))
        s.get_by_role("button", name="Anmeldung abschließen").click()
        self.assertTrue(unterwegs.wait(5))
        alt = s.locator("#g-standard-abschliessen").element_handle()
        zurueck[0].fulfill(response=geholt[0])
        s.wait_for_function("alt => !alt.isConnected", arg=alt)  # mit der alten Antwort neu gezeichnet
        self.assertTrue(s.locator("#g-standard-abschliessen").is_disabled())
        self.assertEqual(s.locator("#g-standard-meldung").inner_text(), "Anmeldung wird abgeschlossen …")
        weiter.set()
        s.get_by_role("heading", name="Zugang „standard“: verbunden").wait_for()
        self.assertEqual(s.locator("#g-standard-meldung").inner_text(), "Verbunden (nur Leserechte).")
        self.assertEqual(self.fehler, [])

    def test_kennwort_und_google_am_handy_ueber_den_fernzugang(self):
        s = self.seite
        s.goto(self.cf.adresse + "#/profil/familie/kind/anna")
        s.get_by_label("Kennwort (fehlt)").wait_for()
        feld = s.locator("#fd-pw")
        feld.fill("erfunden-handy-1")
        s.get_by_role("button", name="Speichern", exact=True).click()
        s.get_by_label("Kennwort (gespeichert)").wait_for()
        self.assertEqual(feld.input_value(), "")
        self.assertEqual(geheim.fuer_datenordner(self.zustand.speicher, self.ablage).lesen(test_quellen.ANNA_KONTO), "erfunden-handy-1")

        s.goto(self.cf.adresse + "#/profil/quellen")
        s.get_by_text("Verbinden …").click()
        s.get_by_label("oder Inhalt einfügen").fill(json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}}))
        s.get_by_role("button", name="Mit Google verbinden").click()
        link = s.locator("#g-standard-link")
        link.wait_for()
        werte = urllib.parse.parse_qs(urllib.parse.urlsplit(link.get_attribute("href")).query)
        self.assertEqual(werte["redirect_uri"], ["http://127.0.0.1:8799/"])
        rueck = "http://127.0.0.1:8799/?" + urllib.parse.urlencode({"code": "guter-code", "state": werte["state"][0]})
        eingabe = s.get_by_label("Adresse der Seite „nicht erreichbar“")
        # „Status aktualisieren“, dessen Antwort erst nach dem Abschluss ankommt (angehalten bis unten).
        angehalten = []
        s.route("**/api/familie", lambda route: angehalten.append(route) if not angehalten else route.continue_())
        s.locator("#g-standard-status").click()
        for _ in range(100):
            if angehalten:
                break
            s.wait_for_timeout(50)
        self.assertTrue(angehalten, "Statusabruf unterwegs")
        eingabe.fill("http://127.0.0.1:8800/?code=x")
        s.get_by_role("button", name="Anmeldung abschließen").click()
        s.get_by_text("Das ist nicht die erwartete Adresse").wait_for()  # falsche Adresse: Anmeldung wartet weiter
        eingabe.fill(rueck)
        s.get_by_role("button", name="Anmeldung abschließen").click()
        s.get_by_role("heading", name="Zugang „standard“: verbunden").wait_for()
        self.assertEqual(s.evaluate("document.activeElement.id"), "g-standard-titel")
        # Eine ältere Statusantwort von vorher überschreibt den neuen Stand nicht (Review PR #31).
        with s.expect_response("**/api/familie"):
            angehalten[0].continue_()
        self.assertTrue(s.get_by_role("heading", name="Zugang „standard“: verbunden").is_visible())
        self.assertEqual(s.locator("#g-standard-rueckleitung").count(), 0)
        # Der Fokus bleibt sichtbar an der Bestätigung, nicht am Seitenanfang (Review PR #31).
        self.assertEqual(s.evaluate("document.activeElement.id"), "g-standard-titel")
        # Danach Kalender aus der Liste von Google wählen, auch über den Fernzugang (Wunsch des Nutzers, 08.12.2026).
        s.locator("#g-standard-zuordnen").click()
        s.get_by_role("link", name="Mama", exact=False).first.click()
        auswahl = s.get_by_role("combobox", name="Google-Kalender").first
        auswahl.wait_for()
        self.assertIn("Mama (Hauptkalender)", auswahl.locator("option").all_inner_texts())
        self.assertIn("Familie", auswahl.locator("option").all_inner_texts())
        self.assertEqual(self.fehler, [])


if __name__ == "__main__":
    unittest.main()
