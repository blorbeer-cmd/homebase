"""Blocker im Arbeitskalender (docs/arbeitskalender.md): Regeln, API und Rechte, Versand gegen ein nachgebautes Google, Oberfläche.

Kein Test spricht Google an oder verschickt etwas; alle Personen und Adressen sind erfunden."""

import json
import tempfile
import threading
import unittest
import unittest.mock
import urllib.parse
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from homebase import arbeitskalender, geheim, regeln, server
from homebase.quellen import google_kalender, konfiguration

from . import test_api, test_buchen, test_quellen
from .hilfen import ansicht_oeffnen, ausnahme_formular, ausnahme_kinder_waehlen, ausnahme_loeschen, ausnahme_tage_waehlen, testdaten

JETZT = test_quellen.JETZT  # Donnerstag, 3.12.2026, 7:00
MONTAG, DIENSTAG = date(2026, 12, 7), date(2026, 12, 8)
ADRESSE = "papa@firma.example.org"
PERSONEN_CODES = {"mama": "demo-persoenlich-mama", "papa": "demo-persoenlich-papa"}
ARBEIT = {tag: [{"von": "08:30", "bis": "16:30"}] for tag in ("mo", "di", "mi", "do", "fr")}


def mit_arbeitszeit(roh: dict, **eltern) -> dict:
    roh["wochenrhythmus"][0]["eltern"] = eltern or {"papa": ARBEIT}
    return roh


def uebernahme(kinder=("anna", "ben"), datum=DIENSTAG, **rest) -> dict:
    wer = {"kinder": list(kinder)} if len(kinder) > 1 else {"kind": kinder[0]}
    return {"art": "zustaendigkeit", **wer, "datum": datum.isoformat(), **(rest or {"holt": "papa"})}


class NachgebautesGoogle:
    """Token und die Teile der Calendar API, die der eigene Kalender braucht. Hält Termine und zeichnet Änderungen mit sendUpdates auf."""

    def __init__(self):
        self.kalender: dict[str, dict] = {"familie@group.calendar.google.com": {"summary": "Familie"}}
        self.termine: dict[tuple[str, str], dict] = {}
        self.aenderungen: list[tuple[str, str, dict]] = []  # (Methode, sendUpdates, Inhalt)
        self.fehler: dict[str, int] = {}  # Methode -> HTTP-Status
        self.besitzer: dict[str, str] = {}  # Kalender -> Zugriffstoken; jedes Konto sieht nur seine eigenen
        self.antwort_verlieren = False  # führt aus, antwortet aber mit 500
        g = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def antworten(self, code, inhalt=None):
                roh = b"" if inhalt is None else json.dumps(inhalt).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(roh)))
                self.end_headers()
                self.wfile.write(roh)

            def bearbeiten(self):
                teile = urllib.parse.urlsplit(self.path)
                roh = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if teile.path == "/token":
                    erneuern = urllib.parse.parse_qs(roh.decode())["refresh_token"][0]
                    return self.antworten(200, {"access_token": erneuern.replace("erneuern", "zugriff")})
                token = self.headers["Authorization"].removeprefix("Bearer ")
                sichtbar = {i: k for i, k in g.kalender.items() if g.besitzer.get(i, token) == token}
                pfad = [urllib.parse.unquote(t) for t in teile.path.removeprefix("/calendar/v3/").split("/")]
                if pfad[-1] == "calendarList":
                    return self.antworten(200, {"items": [{"id": i, **k} for i, k in sichtbar.items()]})
                if self.command != "GET" and self.command in g.fehler:
                    return self.antworten(g.fehler[self.command], {"error": {}})
                inhalt = json.loads(roh) if roh else {}
                if pfad == ["calendars"]:
                    kennung = f"eigen{len(g.kalender)}@group.calendar.google.com"
                    g.kalender[kennung], g.besitzer[kennung] = inhalt, token
                    return self.antworten(200, {"id": kennung, **inhalt})
                kalender = pfad[1]
                if kalender not in sichtbar:
                    return self.antworten(404, {"error": {}})
                if self.command == "GET" and len(pfad) == 3:
                    return self.antworten(200, {"items": [t for (k, _), t in g.termine.items() if k == kalender and t["status"] != "cancelled"]})
                schluessel = (kalender, pfad[3] if len(pfad) > 3 else inhalt.get("id"))
                vorhanden = g.termine.get(schluessel)
                if self.command == "GET":
                    return self.antworten(200, vorhanden) if vorhanden else self.antworten(404, {"error": {}})
                g.aenderungen.append((self.command, urllib.parse.parse_qs(teile.query).get("sendUpdates", [""])[0], inhalt))
                if self.command == "POST":
                    if vorhanden:
                        return self.antworten(409, {"error": {}})
                    g.termine[schluessel] = {**inhalt, "status": "confirmed"}
                elif vorhanden is None or vorhanden["status"] == "cancelled":
                    return self.antworten(410 if vorhanden else 404, {"error": {}})
                elif self.command == "PATCH":
                    vorhanden.update(inhalt)
                else:
                    vorhanden["status"] = "cancelled"
                if g.antwort_verlieren:
                    return self.antworten(500, {"error": {}})
                return self.antworten(204) if self.command == "DELETE" else self.antworten(200, g.termine[schluessel])

            do_GET = do_POST = do_PATCH = do_DELETE = bearbeiten

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.basis = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def schliessen(self):
        self.server.shutdown()
        self.server.server_close()

    def gueltig(self) -> list[tuple[str, str]]:
        return sorted((t["start"]["dateTime"], t["end"]["dateTime"]) for t in self.termine.values() if t["status"] != "cancelled")


class Regeln(unittest.TestCase):
    def daten(self, *ausnahmen, **mehr):
        roh = mit_arbeitszeit({"wochenrhythmus": json.loads(json.dumps(test_quellen.familie_roh()["wochenrhythmus"]))})
        einzeln = [{**{f: w for f, w in a.items() if f != "kinder"}, "kind": k} for a in ausnahmen for k in a.get("kinder") or [a["kind"]]]
        return testdaten(**roh, ausnahmen=[{"id": f"a{i}", **a} for i, a in enumerate(einzeln)], **mehr)

    def test_nur_abweichungen_vom_wochenrhythmus(self):
        self.assertEqual(arbeitskalender.bedarf(self.daten(), DIENSTAG), {})
        d = self.daten(uebernahme(("anna",)), {"art": "frueher_abholen", "kind": "ben", "datum": DIENSTAG.isoformat(), "abholen": "12:00", "holt": "papa"})
        self.assertEqual(arbeitskalender.bedarf(d, DIENSTAG), {("papa", "holt"): ("12:00", "15:00")})  # zwei Kinder, ein Weg
        # Großeltern haben keine Arbeitszeit; ein Kind, das zuhause bleibt, holt niemand ab
        self.assertEqual(arbeitskalender.bedarf(self.daten(uebernahme(), {"art": "krank", "kind": "anna", "von": DIENSTAG.isoformat(), "bis": DIENSTAG.isoformat()},
                                                           {"art": "krank", "kind": "ben", "von": DIENSTAG.isoformat(), "bis": DIENSTAG.isoformat()}), DIENSTAG), {})

    def test_neuer_stand_verschiebt_oder_entfaellt(self):
        b = {"person": "papa", "datum": DIENSTAG.isoformat(), "richtung": "holt", "zeiten": ["15:00"], "von": "14:20", "bis": "15:45"}
        self.assertEqual(arbeitskalender.neuer_stand(self.daten(uebernahme()), b), {"zeiten": ["15:00"], "von": "14:20", "bis": "15:45"})
        frueher = self.daten(*({"art": "frueher_abholen", "kind": k, "datum": DIENSTAG.isoformat(), "abholen": "13:00", "holt": "papa"} for k in ("anna", "ben")))
        self.assertEqual(arbeitskalender.neuer_stand(frueher, b), {"zeiten": ["13:00"], "von": "12:20", "bis": "13:45"})
        self.assertIsNone(arbeitskalender.neuer_stand(self.daten(), b))
        self.assertIsNone(arbeitskalender.neuer_stand(self.daten(uebernahme(holt="omi-opa")), b))

    def test_einstellung_wird_geprueft(self):
        gut = {"ein": True, "adresse": f" {ADRESSE} ", "vorher": 45, "nachher": 0}
        self.assertEqual(arbeitskalender.einstellung_pruefen(gut)["adresse"], ADRESSE)
        for falsch in ({"adresse": ""}, {"adresse": "papa"}, {"adresse": "a@b.de\nBcc: x@y.de"}, {"vorher": -1}, {"vorher": 241}, {"vorher": True},
                       {"vorher": "30"}, {"vorher": 5, "nachher": 5}, {"ein": 1}, {"mehr": 1}):
            with self.subTest(falsch=falsch), self.assertRaises(ValueError):
                arbeitskalender.einstellung_pruefen({**gut, **falsch})


class Basis(test_api.ServerTest):
    SCHREIBEN = True

    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.google = NachgebautesGoogle()
        self.addCleanup(self.google.schliessen)
        self.ablage = geheim.Speicherintern()
        self.zustand = server.Zustand(
            None, dict(test_api.CODES), JETZT, ordner.name, basis_roh=mit_arbeitszeit(test_buchen.roh_zwei_kinder()), echt=True, iterationen=1000,
            geheim_fabrik=lambda: self.ablage, personen_codes=PERSONEN_CODES,
            google_urls={"auth": self.google.basis, "token": self.google.basis + "/token", "api": self.google.basis + "/calendar/v3"})
        self.verbinden(self.SCHREIBEN)
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.papa, self.mama = (self.persoenlich(p) for p in ("papa", "mama"))
        self.tablet = self.anmelden(test_api.FAMILIE)
        status, antwort = self.api("PUT", "/api/arbeitskalender", {"ein": True, "adresse": ADRESSE, "vorher": 30, "nachher": 45})
        self.assertEqual(status, 200, antwort)

    def verbinden(self, schreiben, kennung="v1", konto="standard"):
        self.zustand.geheim().schreiben(konfiguration.google_geheimnis(konto), google_kalender.Zugang(
            "id", "geheim", "erneuern" if konto == "standard" else f"erneuern-{konto}", kennung, schreiben).als_text())
        self.zustand.speicher.google_verbindung_setzen(konto, kennung)

    def persoenlich(self, person):
        antwort, inhalt = self.anfrage("POST", "/api/anmelden", {"code": PERSONEN_CODES[person]})
        self.assertEqual(antwort.status, 200, inhalt)
        return antwort.getheader("Set-Cookie").split(";")[0].split("=", 1)[1]

    def api(self, methode, pfad, koerper=None, keks=None):
        antwort, inhalt = self.anfrage(methode, pfad, koerper, keks=keks or self.papa)
        return antwort.status, json.loads(inhalt)

    def vorschau(self, ausnahme):
        status, antwort = self.api("POST", "/api/ausnahmen/vorschau", {"ausnahme": ausnahme})
        self.assertEqual(status, 200, antwort)
        return antwort

    def speichern(self, ausnahme, anfrage_id="anfrage-0001", blocker="alle", keks=None, **aenderung):
        v = self.vorschau(ausnahme)
        koerper = {"ausnahme": ausnahme, "anfrage_id": anfrage_id, "vorschau_stand": v["vorschau_stand"]}
        if blocker == "alle":
            felder = ("person", "datum", "richtung", "von", "bis")
            blocker = [{**{f: b[f] for f in felder}, **aenderung} for b in v["vorschau"].get("arbeitskalender", {}).get("vorschlaege", [])]
        if blocker is not None:
            koerper["arbeitskalender"] = blocker
        return self.api("POST", "/api/ausnahmen", koerper, keks)

    def eintragen(self, ausnahme, anfrage_id="anfrage-0001", **rest):
        status, antwort = self.speichern(ausnahme, anfrage_id, **rest)
        self.assertEqual(status, 201, antwort)
        return antwort["ids"]

    def spaeter(self, **zeit):
        self.zustand.jetzt_fest = self.zustand.jetzt() + timedelta(**zeit)

    def zustaende(self):
        return [b["zustand"] for b in self.zustand.speicher.blocker()]

    def anzeige(self):
        return self.api("GET", "/api/planung")[1]["arbeitskalender"]


class Einstellung(Basis):
    def test_jeder_elternteil_nur_die_eigene(self):
        self.assertEqual(self.api("GET", "/api/arbeitskalender")[1], {"ein": True, "adresse": ADRESSE, "vorher": 30, "nachher": 45, "hindernis": None})
        self.assertEqual(self.api("GET", "/api/arbeitskalender", keks=self.mama)[1]["adresse"], "")
        for methode, koerper in (("GET", None), ("PUT", {"ein": False, "adresse": "", "vorher": 30, "nachher": 30})):
            self.assertEqual(self.api(methode, "/api/arbeitskalender", koerper, self.tablet)[0], 403)
            self.assertEqual(self.anfrage(methode, "/api/arbeitskalender", koerper)[0].status, 401)
        self.assertEqual(self.api("PUT", "/api/arbeitskalender", {"ein": True, "adresse": "kaputt", "vorher": 30, "nachher": 30})[0], 400)
        self.assertEqual(self.api("GET", "/api/arbeitskalender")[1]["adresse"], ADRESSE)

    def test_zugaenge_loeschen_entfernt_adresse_und_blocker(self):
        self.eintragen(uebernahme())
        self.zustand.speicher.abrufe_loeschen()
        self.assertEqual((self.zustand.speicher.blocker(), self.zustand.speicher.arbeitskalender_laden()), ([], {}))


class Vorschlagen(Basis):
    def test_vorschlag_mit_eingestellten_minuten_und_ohne_adresse(self):
        v = self.vorschau(uebernahme())
        arbeit = v["vorschau"]["arbeitskalender"]
        self.assertEqual([(b["person"], b["richtung"], b["von"], b["bis"]) for b in arbeit["vorschlaege"]], [("papa", "holt", "14:30", "15:45")])
        self.assertIsNone(arbeit["hindernis"])
        self.assertNotIn(ADRESSE, json.dumps(v))
        self.assertEqual(self.google.aenderungen, [])

    def test_kein_vorschlag(self):
        faelle = {"andere Person ohne Einstellung": uebernahme(holt="omi-opa"), "außerhalb der Arbeitszeit": uebernahme(datum=date(2026, 12, 12)),
                  "schon vorbei": uebernahme(datum=date(2026, 12, 2))}
        for name, ausnahme in faelle.items():
            with self.subTest(name):
                self.assertNotIn("arbeitskalender", self.vorschau(ausnahme)["vorschau"])
        self.api("PUT", "/api/arbeitskalender", {"ein": False, "adresse": ADRESSE, "vorher": 30, "nachher": 30})
        self.assertNotIn("arbeitskalender", self.vorschau(uebernahme())["vorschau"])

    def test_ohne_haken_und_bei_aelterer_oberflaeche_geht_nichts_hinaus(self):
        self.eintragen(uebernahme(), blocker=[])
        self.eintragen(uebernahme(datum=MONTAG), "anfrage-0002", blocker=None)
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustand.speicher.blocker(), self.google.aenderungen), ([], []))

    def test_falsche_auswahl_speichert_auch_die_ausnahme_nicht(self):
        gut = {"person": "papa", "datum": DIENSTAG.isoformat(), "richtung": "holt", "von": "14:30", "bis": "15:30"}
        for falsch in ({"person": "mama"}, {"datum": MONTAG.isoformat()}, {"von": "15:30"}, {"von": "25:00"}, {"bis": "15:3"}, {"von": "18:00", "bis": "19:00"},
                       {"von": None}, {"adresse": "fremd@example.org"}):
            with self.subTest(falsch=falsch):
                self.assertEqual(self.speichern(uebernahme(), blocker=[{**gut, **falsch}])[0], 400)
        self.assertEqual(self.speichern(uebernahme(), blocker=[gut, gut])[0], 400)
        self.assertEqual((self.zustand.speicher.blocker(), self.zustand.daten["ausnahmen"]), ([], []))

    def test_geaenderte_adresse_macht_die_vorschau_ungueltig(self):
        alt = self.vorschau(uebernahme())
        self.assertNotIn(ADRESSE, json.dumps(alt))
        neu = {"ein": True, "adresse": "neu@firma.example", "vorher": 30, "nachher": 45}
        self.assertEqual(self.api("PUT", "/api/arbeitskalender", neu)[0], 200)
        felder = ("person", "datum", "richtung", "von", "bis")
        koerper = {"ausnahme": uebernahme(), "anfrage_id": "anfrage-0001", "vorschau_stand": alt["vorschau_stand"],
                   "arbeitskalender": [{f: b[f] for f in felder} for b in alt["vorschau"]["arbeitskalender"]["vorschlaege"]]}
        status, antwort = self.api("POST", "/api/ausnahmen", koerper)
        self.assertEqual((status, self.zustand.speicher.blocker(), self.zustand.daten["ausnahmen"]), (409, [], []))
        self.assertEqual(self.api("PUT", "/api/arbeitskalender", neu)[0], 200)  # unverändert gespeichert: die neue Vorschau gilt weiter
        self.assertEqual(self.api("POST", "/api/ausnahmen", {**koerper, "vorschau_stand": antwort["vorschau_stand"]})[0], 201)
        self.assertEqual([b["adresse"] for b in self.zustand.speicher.blocker()], ["neu@firma.example"])

    def test_vergangene_zeit_wird_fuer_neue_blocker_abgelehnt(self):
        self.zustand.jetzt_fest = datetime(2026, 12, 8, 12, 0, tzinfo=regeln.ZEITZONE)
        status, antwort = self.speichern(uebernahme(), von="09:00", bis="10:00")
        self.assertEqual((status, self.zustand.daten["ausnahmen"]), (400, []))
        self.assertIn("in der Vergangenheit", antwort["fehler"])
        self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        frueher = {"art": "frueher_abholen", "kind": "anna", "datum": DIENSTAG.isoformat(), "abholen": "14:00", "holt": "papa"}
        self.eintragen(frueher, "anfrage-0002", von="09:00", bis="10:00")  # schon verschickt: die alte Zeit muss frei werden können
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(self.google.gueltig(), [("2026-12-08T09:00:00", "2026-12-08T10:00:00")])

    def test_kuechentablet_darf_mit_blocker_speichern(self):
        status, _ = self.speichern(uebernahme(), keks=self.tablet)
        self.assertEqual((status, self.zustaende()), (201, ["senden"]))


class OhneRecht(Basis):
    SCHREIBEN = False

    def test_zeit_zum_selbst_eintragen_statt_haken(self):
        arbeit = self.vorschau(uebernahme())["vorschau"]["arbeitskalender"]
        self.assertIn("neu verbinden", arbeit["hindernis"])
        self.assertEqual(arbeit["vorschlaege"][0]["von"], "14:30")
        self.assertEqual(self.speichern(uebernahme())[0], 400)  # der Server lehnt den Haken ab
        self.eintragen(uebernahme(), blocker=None)
        self.assertIn("neu verbinden", self.api("GET", "/api/arbeitskalender")[1]["hindernis"])


class Versand(Basis):
    def test_einladung_ist_neutral_und_geht_genau_einmal_hinaus(self):
        self.eintragen({**uebernahme(), "notiz": "geheime Notiz"})
        for _ in range(3):
            self.zustand.arbeitskalender_pruefen()
            self.spaeter(minutes=1)
        self.assertEqual([(m, s) for m, s, _ in self.google.aenderungen], [("POST", "all")])
        gesendet = self.google.aenderungen[0][2]
        self.assertEqual((gesendet["summary"], gesendet["attendees"], gesendet["visibility"], gesendet["transparency"]),
                         ("Privat – nicht verfügbar", [{"email": ADRESSE}], "private", "opaque"))
        self.assertEqual(self.google.gueltig(), [("2026-12-08T14:30:00", "2026-12-08T15:45:00")])
        for wort in ("Anna", "Ben", "Notiz", "Papa", "holt"):
            self.assertNotIn(wort, json.dumps(gesendet, ensure_ascii=False))
        self.assertEqual(list(self.google.kalender.values())[1]["summary"], "Privat")
        eintrag, = self.anzeige()
        self.assertEqual((eintrag["zustand"], eintrag["problem"], len(eintrag["ausnahmen"])), ("gesendet", False, 2))
        self.assertIn("Arbeitskalender Papa · Di 08.12. 14:30–15:45: Einladung gesendet", eintrag["text"])
        self.assertNotIn(ADRESSE, json.dumps(eintrag))

    def test_geaenderte_zeit_wandert_mit_und_loeschen_sagt_ab(self):
        erste = self.eintragen(uebernahme(), von="14:00", bis="15:30")
        self.zustand.arbeitskalender_pruefen()
        for i, kind in enumerate(("anna", "ben")):  # erst Anna, dann Ben eine Stunde früher
            self.eintragen({"art": "frueher_abholen", "kind": kind, "datum": DIENSTAG.isoformat(), "abholen": "14:00", "holt": "papa"}, f"anfrage-001{i}")
            self.zustand.arbeitskalender_pruefen()
            self.assertEqual(self.google.gueltig(), [("2026-12-08T13:00:00", "2026-12-08T15:30:00" if i == 0 else "2026-12-08T14:30:00")])
        for kennung in [a["id"] for a in self.zustand.daten["ausnahmen"]]:
            self.assertEqual(self.api("DELETE", f"/api/ausnahmen/{kennung}")[0], 200)
        self.assertTrue(erste)
        self.assertEqual(self.zustaende(), ["absagen"])
        self.assertEqual(self.anzeige()[0]["ausnahmen"], [])
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), self.google.gueltig(), self.anzeige()), (["abgesagt"], [], []))
        self.assertEqual([(m, s) for m, s, _ in self.google.aenderungen], [("POST", "all"), ("PATCH", "all"), ("PATCH", "all"), ("DELETE", "all")])

    def test_andere_person_uebernimmt_und_wieder_zurueck(self):
        self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        v = self.vorschau(uebernahme(holt="omi-opa"))["vorschau"]["arbeitskalender"]
        self.assertEqual(v["vorschlaege"], [])
        self.assertIn("Blocker im Arbeitskalender von Papa (14:30–15:45) wird abgesagt.", v["absagen"][0]["text"])
        self.eintragen(uebernahme(holt="omi-opa"), "anfrage-0002")
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(self.google.gueltig(), [])
        self.eintragen(uebernahme(), "anfrage-0003")  # neue Einladung mit neuer Kennung
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((sorted(self.zustaende()), len(self.google.gueltig())), (["abgesagt", "gesendet"], 1))

    def test_absage_vor_dem_senden_braucht_google_nicht(self):
        kennungen = self.eintragen(uebernahme())
        for kennung in kennungen:
            self.api("DELETE", f"/api/ausnahmen/{kennung}")
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), self.google.aenderungen), (["abgesagt"], []))

    def test_rhythmus_ohne_arbeitszeit_sagt_ab(self):
        self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        self.zustand.daten = {**self.zustand.daten, "wochenrhythmus": [{**v, "eltern": {}} for v in self.zustand.daten["wochenrhythmus"]]}
        self.zustand.arbeitskalender.abgleichen(self.zustand.daten)
        self.assertEqual(self.zustaende(), ["absagen"])

    def test_verlorene_antwort_erzeugt_keine_zweite_einladung(self):
        self.eintragen(uebernahme())
        self.google.antwort_verlieren = True
        self.zustand.arbeitskalender_pruefen()
        eintrag, = self.anzeige()
        self.assertTrue(eintrag["problem"])
        self.assertIn("Einladung ungeklärt", eintrag["text"])
        self.assertNotIn("selbst eintragen", eintrag["text"])
        self.google.antwort_verlieren = False
        self.spaeter(minutes=3)
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(([m for m, _, _ in self.google.aenderungen], self.zustaende()), (["POST"], ["gesendet"]))

    def test_sicher_abgelehnte_einladung_geht_spaeter_von_selbst_hinaus(self):
        google_kalender.kalender_anlegen("zugriff", self.google.basis + "/calendar/v3")
        self.eintragen(uebernahme())
        self.google.fehler = {"POST": 429}
        self.zustand.arbeitskalender_pruefen()
        text = self.anzeige()[0]["text"]
        self.assertIn("Einladung noch nicht gesendet", text)
        self.assertIn("homebase versucht es weiter, bitte nicht zusätzlich selbst eintragen", text)
        self.google.fehler = {}
        self.spaeter(minutes=3)
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), len(self.google.gueltig())), (["gesendet"], 1))

    def test_sicher_abgelehnte_einladung_braucht_keine_absage(self):
        google_kalender.kalender_anlegen("zugriff", self.google.basis + "/calendar/v3")
        kennungen = self.eintragen(uebernahme())
        self.google.fehler = {"POST": 403}
        self.zustand.arbeitskalender_pruefen()
        for kennung in kennungen:
            self.api("DELETE", f"/api/ausnahmen/{kennung}")
        self.assertEqual(self.zustaende(), ["abgesagt"])  # bei Google steht sicher nichts

    def test_fehler_wartet_meldet_einmal_und_gibt_nach_dem_termin_auf(self):
        gemeldet = []
        self.zustand.push.senden = lambda meldung, kennung: gemeldet.append(meldung)
        self.zustand.arbeitskalender.push = self.zustand.push
        self.eintragen(uebernahme())
        self.google.fehler = {"POST": 503}
        self.zustand.arbeitskalender_pruefen()
        self.zustand.arbeitskalender_pruefen()  # noch nicht wieder fällig
        self.assertEqual(self.zustand.speicher.blocker()[0]["versuche"], 1)
        for _ in range(5):
            self.spaeter(minutes=31)
            self.zustand.arbeitskalender_pruefen()
        self.assertEqual(len(gemeldet), 1)
        self.assertNotIn("Papa", json.dumps(gemeldet))
        self.zustand.jetzt_fest = datetime(2026, 12, 8, 16, 0, tzinfo=regeln.ZEITZONE)
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), self.anzeige()), (["abgelaufen"], []))

    def test_auf_vergangene_uhrzeit_vorgezogen_kommt_bei_google_noch_an(self):
        self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        self.zustand.jetzt_fest = datetime(2026, 12, 8, 12, 0, tzinfo=regeln.ZEITZONE)
        self.google.fehler = {"PATCH": 503}
        for i, kind in enumerate(("anna", "ben")):
            self.eintragen({"art": "frueher_abholen", "kind": kind, "datum": DIENSTAG.isoformat(), "abholen": "10:00", "holt": "papa"}, f"anfrage-001{i}")
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), self.google.gueltig()), (["senden"], [("2026-12-08T14:30:00", "2026-12-08T15:45:00")]))
        eintrag, = self.anzeige()
        self.assertTrue(eintrag["problem"])
        self.assertIn("9:30–10:45: Änderung noch nicht gesendet", eintrag["text"])
        self.assertIn("Im Arbeitskalender kann noch 14:30–15:45 stehen", eintrag["text"])
        self.assertNotIn("selbst eintragen", eintrag["text"])
        self.google.fehler = {}
        self.spaeter(minutes=3)
        for _ in range(2):  # der zweite Lauf ändert nichts mehr
            self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), self.google.gueltig(), self.anzeige()),
                         (["gesendet"], [("2026-12-08T09:30:00", "2026-12-08T10:45:00")], []))
        self.assertEqual([m for m, _, _ in self.google.aenderungen], ["POST", "PATCH"])

    def test_nie_angekommene_einladung_geht_nach_ihrer_zeit_nicht_mehr_hinaus(self):
        google_kalender.kalender_anlegen("zugriff", self.google.basis + "/calendar/v3")  # nur die Einladung selbst scheitert
        self.eintragen(uebernahme())
        self.google.fehler = {"POST": 503}
        self.zustand.arbeitskalender_pruefen()
        self.zustand.jetzt_fest = datetime(2026, 12, 8, 12, 0, tzinfo=regeln.ZEITZONE)
        for i, kind in enumerate(("anna", "ben")):
            self.eintragen({"art": "frueher_abholen", "kind": kind, "datum": DIENSTAG.isoformat(), "abholen": "10:00", "holt": "papa"}, f"anfrage-001{i}")
        self.google.fehler = {}
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), self.google.aenderungen), (["abgelaufen"], []))

    def test_weiteres_konto_mit_recht_uebernimmt_verschickte_blocker_nicht(self):
        self.zustand.speicher.google_verbindung_setzen("standard", None)
        self.verbinden(True, "z1", "zweit")
        kennungen = self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(self.zustaende(), ["gesendet"])
        self.verbinden(True, "v2")
        for kennung in kennungen:
            self.api("DELETE", f"/api/ausnahmen/{kennung}")
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustand.speicher.blocker_kalender()["konto"], self.zustaende(), self.google.gueltig()), ("zweit", ["abgesagt"], []))

    def test_kurzer_kontowechsel_laesst_verschickte_blocker_bei_ihrem_konto(self):
        kennungen = self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        self.verbinden(False, "v2")  # ohne Schreibrecht neu verbunden
        self.verbinden(True, "z1", "zweit")
        self.eintragen(uebernahme(datum=MONTAG), "anfrage-0002")
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), len(self.google.gueltig())), (["gesendet", "gesendet"], 2))
        for kennung in kennungen:
            self.api("DELETE", f"/api/ausnahmen/{kennung}")
        self.zustand.arbeitskalender_pruefen()
        self.assertIn("früheren Google-Verbindung", " ".join(b["text"] for b in self.anzeige()))
        self.verbinden(True, "v3")  # Recht wieder da: über das ursprüngliche Konto absagen, der andere Blocker bleibt
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((sorted(self.zustaende()), self.google.gueltig()), (["abgesagt", "gesendet"], [("2026-12-07T14:30:00", "2026-12-07T15:45:00")]))

    def test_trennen_waehrend_des_lesens_bricht_die_quellen_nicht_ab(self):
        lesen, gelesen = self.ablage.lesen, []

        def nur_einmal(name):
            gelesen.append(name)
            return lesen(name) if gelesen.count(name) == 1 else None

        with unittest.mock.patch.object(self.ablage, "lesen", nur_einmal):
            status, antwort = self.api("GET", "/api/familie")
        self.assertEqual((status, antwort["google"][0]["status"], antwort["google"][0]["blocker"]), (200, "verbunden", True))

    def test_gescheiterte_absage_bleibt_sichtbar_bis_sie_gelingt(self):
        kennungen = self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        self.google.fehler = {"DELETE": 503}
        for kennung in kennungen:
            self.api("DELETE", f"/api/ausnahmen/{kennung}")
        self.zustand.arbeitskalender_pruefen()
        self.assertIn("Absage noch nicht gesendet", self.anzeige()[0]["text"])
        self.google.fehler = {}
        self.spaeter(minutes=3)
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), self.google.gueltig()), (["abgesagt"], []))

    def test_404_bei_der_absage_gilt_erst_wenn_der_termin_sicher_fehlt(self):
        kennungen = self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        for kennung in kennungen:
            self.api("DELETE", f"/api/ausnahmen/{kennung}")
        self.google.fehler = {"DELETE": 404}  # Termin steht noch da
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(self.zustaende(), ["absagen"])
        self.google.fehler = {}
        name = "eigen1@group.calendar.google.com"
        kalender = self.google.kalender.pop(name)  # Kalender nicht erreichbar
        self.spaeter(minutes=3)
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(self.zustaende(), ["absagen"])
        self.assertIn("Google findet den Kalender", self.anzeige()[0]["text"])
        self.google.kalender[name] = kalender
        self.google.termine.clear()  # jetzt sicher: Kalender da, Termin fehlt
        self.spaeter(minutes=5)
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(self.zustaende(), ["abgesagt"])

    def test_nicht_erreichbarer_kalender_laedt_verschickte_blocker_nicht_neu_ein(self):
        self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        kalender = self.google.kalender.pop("eigen1@group.calendar.google.com")
        for i, kind in enumerate(("anna", "ben")):
            self.eintragen({"art": "frueher_abholen", "kind": kind, "datum": DIENSTAG.isoformat(), "abholen": "14:00", "holt": "papa"}, f"anfrage-001{i}")
        for _ in range(2):
            self.zustand.arbeitskalender_pruefen()
            self.spaeter(minutes=5)
        self.assertEqual((self.zustaende(), [m for m, _, _ in self.google.aenderungen]), (["senden"], ["POST"]))
        self.google.kalender["eigen1@group.calendar.google.com"] = kalender
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((self.zustaende(), self.google.gueltig()), (["gesendet"], [("2026-12-08T13:30:00", "2026-12-08T14:45:00")]))

    def test_aenderung_waehrend_des_sendens_geht_nicht_verloren(self):
        kennungen = self.eintragen(uebernahme())
        original = google_kalender.blocker_anlegen

        def dazwischen(*args):
            antwort = original(*args)
            for kennung in kennungen:
                self.api("DELETE", f"/api/ausnahmen/{kennung}")
            return antwort

        with unittest.mock.patch.object(google_kalender, "blocker_anlegen", dazwischen):
            self.zustand.arbeitskalender.versenden()
        self.assertEqual(self.zustaende(), ["absagen"])
        self.assertEqual(self.zustand.speicher.blocker()[0]["bestaetigt"], "14:30–15:45")
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(self.google.gueltig(), [])

    def test_neue_verbindung_nutzt_denselben_kalender_und_geloeschter_kalender_wird_neu_angelegt(self):
        self.eintragen(uebernahme())
        self.zustand.arbeitskalender_pruefen()
        self.verbinden(True, "v2")
        self.eintragen(uebernahme(datum=MONTAG), "anfrage-0002")
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual((len(self.google.kalender), len(self.google.gueltig())), (2, 2))
        del self.google.kalender["eigen1@group.calendar.google.com"]
        self.eintragen(uebernahme(datum=date(2026, 12, 9)), "anfrage-0003")
        self.zustand.arbeitskalender_pruefen()
        self.spaeter(minutes=3)
        self.zustand.arbeitskalender_pruefen()
        self.assertEqual(self.zustaende(), ["gesendet"] * 3)

    def test_geloeschter_kalender_waehrend_zeitaenderung_oder_loeschen(self):
        original = google_kalender.blocker_anlegen
        for nr, loeschen in enumerate((False, True)):
            with self.subTest(loeschen=loeschen):
                tag = (DIENSTAG, MONTAG)[nr]
                self.zustand.speicher.blocker_kalender_setzen({"konto": "standard", "verbindung": "v1", "google_id": "weg@group.calendar.google.com"})
                kennungen = self.eintragen(uebernahme(datum=tag), f"anfrage-00{nr}1")

                def dazwischen(*args):
                    if loeschen:
                        for kennung in kennungen:
                            self.api("DELETE", f"/api/ausnahmen/{kennung}")
                    else:
                        self.eintragen({"art": "frueher_abholen", "kind": "anna", "datum": tag.isoformat(), "abholen": "14:00", "holt": "papa"}, "anfrage-0009")
                    return original(*args)

                with unittest.mock.patch.object(google_kalender, "blocker_anlegen", dazwischen):
                    self.zustand.arbeitskalender.versenden()
                self.spaeter(minutes=3)
                self.zustand.arbeitskalender_pruefen()
                self.assertEqual(self.google.gueltig(), [("2026-12-08T13:30:00", "2026-12-08T15:45:00")])
                self.assertEqual(sorted(self.zustaende()), ["abgesagt", "gesendet"] if loeschen else ["gesendet"])

    def test_alte_blocker_werden_geloescht(self):
        self.eintragen(uebernahme())
        self.zustand.speicher.aufraeumen(datetime(2027, 1, 8, 7, 0, tzinfo=regeln.ZEITZONE))
        self.assertEqual(self.zustand.speicher.blocker(), [])


class GoogleRecht(unittest.TestCase):
    def test_eigener_kalender_ist_keine_quelle_und_recht_ist_freiwillig(self):
        google = NachgebautesGoogle()
        self.addCleanup(google.schliessen)
        api = google.basis + "/calendar/v3"
        google_kalender.kalender_anlegen("zugriff", api)
        self.assertEqual([k["google_id"] for k in google_kalender.kalenderliste("zugriff", api)], ["familie@group.calendar.google.com"])
        sim = test_quellen.GoogleSimulator()
        self.addCleanup(sim.schliessen)
        for scope, schreiben in ((google_kalender.SCOPES, False), ((*google_kalender.SCOPES, google_kalender.SCOPE_EIGENE), True)):
            sim.scope = " ".join(scope)
            zugang = google_kalender.code_einloesen("id", "geheim", "guter-code", "http://127.0.0.1/", "pruefwert", sim.basis + "/token")
            self.assertEqual((zugang.schreiben, google_kalender.Zugang.aus_text(zugang.als_text())), (schreiben, zugang))
        alt = json.loads(zugang.als_text())
        del alt["schreiben"]
        self.assertFalse(google_kalender.Zugang.aus_text(json.dumps(alt)).schreiben)


@unittest.skipIf(test_buchen.sync_playwright is None and not test_buchen.PFLICHT, "Playwright nicht installiert")
class Oberflaeche(Basis):
    @classmethod
    def setUpClass(cls):
        cls.pw = test_buchen.sync_playwright().start()
        try:
            cls.browser = test_buchen.browser_starten(cls.pw)
        except BaseException:
            cls.pw.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def seite(self, groesse, uhr=False):
        kontext = self.browser.new_context(viewport={"width": groesse[0], "height": groesse[1]}, locale="de-DE")
        self.addCleanup(kontext.close)
        if uhr:
            kontext.clock.install()
        seite, fehler = kontext.new_page(), []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(fehler, []))
        seite.goto(f"http://127.0.0.1:{self.port}/")
        seite.get_by_label("Zugangscode").fill(PERSONEN_CODES["papa"])
        seite.get_by_role("button", name="Anmelden").click()
        seite.locator("#inhalt[data-route]").wait_for()
        return seite

    def ohne_ueberlauf(self, seite):
        self.assertTrue(seite.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth "
                                       "&& [...document.querySelectorAll('dialog[open]')].every(d => d.scrollWidth <= d.clientWidth)"))

    def bis_vorschau(self, seite):
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.get_by_label("Was ist los?").select_option("zustaendigkeit")
        ausnahme_kinder_waehlen(seite, "anna", "ben")
        ausnahme_tage_waehlen(seite, DIENSTAG.isoformat())
        seite.locator("#a-holt").select_option("papa")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        gruppe = seite.get_by_role("group", name="Arbeitskalender von Papa")
        gruppe.wait_for()
        return gruppe

    def test_einstellen_anhaken_anpassen_und_absagen(self):
        for nr, groesse in enumerate((test_buchen.HANDY, test_buchen.PC)):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse)
                ansicht_oeffnen(seite, "#/profil/einstellungen")
                karte = seite.locator("#arbeitskalender")
                seite.wait_for_function("() => document.querySelector('#ak-adresse').value")
                karte.get_by_label("Beginnt früher (Minuten)").fill("60")
                karte.get_by_role("button", name="Arbeitskalender speichern").click()
                karte.get_by_text("Gespeichert.").wait_for()
                self.ohne_ueberlauf(seite)
                gruppe = self.bis_vorschau(seite)
                self.assertTrue(gruppe.get_by_role("checkbox").is_checked())
                self.assertEqual(gruppe.get_by_label("Von", exact=True).input_value(), "14:00")
                self.ohne_ueberlauf(seite)
                gruppe.get_by_label("Bis", exact=True).fill("15:20")
                seite.get_by_role("button", name="Speichern", exact=True).click()
                zeile = seite.locator("ul.ausnahmen > li").first
                zeile.get_by_text("14:00–15:20: Einladung wird gesendet").wait_for()
                self.ohne_ueberlauf(seite)
                self.zustand.arbeitskalender_pruefen()
                self.assertEqual(self.google.gueltig(), [("2026-12-08T14:00:00", "2026-12-08T15:20:00")])
                ausnahme_loeschen(seite, zeile)
                seite.get_by_text("Ausnahme gelöscht.").wait_for()
                seite.locator("ul.ausnahmen").get_by_role("button", name="Ausnahme löschen", exact=False).first.click()
                seite.get_by_text("homebase sagt den Blocker im Arbeitskalender von Papa (14:00–15:20) ab.").wait_for()
                seite.get_by_role("dialog").get_by_role("button", name="Löschen", exact=True).click()
                seite.get_by_text("Absage wird gesendet").wait_for()
                self.zustand.arbeitskalender_pruefen()
                self.assertEqual(self.google.gueltig(), [])
                self.assertEqual(len(self.google.aenderungen), 2 * (nr + 1))

    def test_offene_liste_folgt_dem_stand_bis_zur_bestaetigung(self):
        self.eintragen(uebernahme())
        seite = self.seite(test_buchen.HANDY, uhr=True)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        liste = seite.locator("ul.ausnahmen")

        def uhr_bis(text):
            """Stellt die Uhr der Seite schrittweise vor, bis der Text erscheint (das Nachlesen selbst braucht echte Zeit)."""
            for _ in range(60):
                seite.clock.run_for(5000)
                if liste.get_by_text(text).count():
                    return
                seite.evaluate("() => fetch('/api/status').then(() => null, () => null)")  # eine echte Anfrage lang warten
            self.fail(f"{text} erscheint nicht")

        liste.get_by_text("Einladung wird gesendet").first.wait_for()
        with seite.expect_response("**/api/planung"):  # noch unterwegs: Das erste Nachlesen ändert nichts
            seite.clock.run_for(5000)
        self.google.antwort_verlieren = True
        self.zustand.arbeitskalender_pruefen()
        uhr_bis("Einladung ungeklärt")
        self.google.antwort_verlieren = False
        self.spaeter(minutes=3)
        self.zustand.arbeitskalender_pruefen()
        uhr_bis("Einladung gesendet")

    def test_neue_vorschau_uebernimmt_nur_von_hand_geaenderte_zeiten(self):
        seite = self.seite(test_buchen.HANDY)
        gruppe = self.bis_vorschau(seite)
        gruppe.get_by_label("Bis", exact=True).fill("16:00")
        frueher = {"art": "frueher_abholen", "kind": "anna", "datum": DIENSTAG.isoformat(), "abholen": "14:00", "holt": "papa"}
        self.assertEqual(self.speichern(frueher, "anfrage-0009", blocker=None)[0], 201)  # anderes Gerät
        seite.get_by_role("button", name="Speichern", exact=True).click()
        gruppe.get_by_text("Neuer Vorschlag: 13:30–15:45 statt 14:30–15:45. Deine geänderte Zeit ist noch eingetragen.").wait_for()
        self.assertEqual([gruppe.get_by_label(f, exact=True).input_value() for f in ("Von", "Bis")], ["13:30", "16:00"])
        self.ohne_ueberlauf(seite)
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.locator("ul.ausnahmen > li").get_by_text("13:30–16:00", exact=False).first.wait_for()

    def test_ohne_haken_und_ohne_google_recht(self):
        seite = self.seite(test_buchen.HANDY)
        gruppe = self.bis_vorschau(seite)
        gruppe.get_by_role("checkbox").uncheck()
        self.assertFalse(gruppe.get_by_label("Von", exact=True).is_visible())
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("✓ Gespeichert.", exact=False).wait_for()
        self.assertEqual(self.zustand.speicher.blocker(), [])
        for a in list(self.zustand.daten["ausnahmen"]):
            self.api("DELETE", f"/api/ausnahmen/{a['id']}")
        self.verbinden(False)
        seite.reload()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.get_by_label("Was ist los?").select_option("zustaendigkeit")
        ausnahme_tage_waehlen(seite, DIENSTAG.isoformat())
        seite.locator("#a-holt").select_option("papa")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.get_by_text("bitte selbst eintragen", exact=False).wait_for()
        self.assertEqual(seite.locator("#blocker-0").count(), 0)
