"""Familie und Quellen (Profil → Familie, Quellen): Regeln, API, Rechte und Zugänge (nur erfundene Daten)."""

import ipaddress
import json
import re
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from datetime import date, timedelta
from unittest.mock import patch

from homebase import ansicht, daten, familie, geheim, regeln, server, speicher as speicher_modul
from homebase.quellen import google_kalender, konfiguration

from . import test_api
from .hilfen import ansicht_oeffnen, roh_mit
from .test_quellen import ANNA_KONTO, JETZT, GoogleSimulator, familie_roh

DONNERSTAG = date(2026, 12, 3)
ANNA = {"projekt": "P1", "einrichtung": "Kita", "benutzer": "anna-test"}


def eingabe(roh: dict) -> dict:
    return json.loads(json.dumps(familie.familie_aus(roh)))


class Regeln(unittest.TestCase):
    def setUp(self):
        self.roh = roh_mit(ausnahmen=[
            {"id": "a1", "art": "krank", "kind": "ben", "von": "2026-12-03", "bis": "2026-12-04"},
            {"id": "a2", "art": "zustaendigkeit", "kind": "anna", "datum": "2026-12-03", "holt": "papa"}])
        self.alt = familie.familie_aus(self.roh)

    def speichern(self, e):
        neu = familie.eingabe_pruefen(e, self.alt)
        return neu, daten.pruefen(familie.anwenden(self.roh, neu))

    def test_drittes_kind_beginnt_ohne_kita(self):
        e = eingabe(self.roh)
        e["kinder"].append({"id": "neu-1", "name": "Carla", "kuerzel": "C", "emails": "carla@example.org"})
        neu, d = self.speichern(e)
        carla = neu["kinder"][2]
        self.assertTrue(carla["id"].startswith("k-"))
        self.assertEqual(carla["emails"], ["carla@example.org"])
        plan = regeln.gueltiger_plan(d, carla["id"], DONNERSTAG)
        self.assertFalse(plan.kita)
        tag = ansicht.tagesansicht(d, DONNERSTAG, JETZT, regeln.Einstellungen(), ansicht.ELTERN)
        self.assertEqual(len(tag["tag"]["kinder"]), 3)

    def test_essen_je_kind_wird_gespeichert_und_wirkt(self):
        # Paket 8: Alt-Daten ohne Angabe gelten als Essen über MensaMax; ohne Essen über MensaMax wird das Kind nie abgerufen.
        e = eingabe(self.roh)
        self.assertTrue(self.alt["kinder"][0]["essen"])  # auch ohne Angabe in der Datei
        self.assertNotIn("essen", self.roh["kinder"][0])
        e["kinder"][1].update(essen=False, mensamax={"projekt": "P1", "einrichtung": "Schule", "benutzer": "ben-test"})
        neu, d = self.speichern(e)
        self.assertEqual((neu["kinder"][0]["essen"], neu["kinder"][1]["essen"]), (True, False))
        self.assertFalse(regeln.gueltiger_plan(d, "ben", DONNERSTAG).essen_geplant)
        self.assertTrue(regeln.gueltiger_plan(d, "anna", DONNERSTAG).essen_geplant)
        roh = familie.anwenden(self.roh, neu)
        roh["kinder"][0]["mensamax"] = dict(ANNA)
        quellen = konfiguration.lesen(roh)
        self.assertEqual([k.kind for k in quellen.mensamax], ["anna"])  # ben hat ein Konto, aber kein Essen über MensaMax

    def test_ein_kind_genuegt_und_entfernt_ausnahmen_und_rhythmus(self):
        e = eingabe(self.roh)
        e["kinder"] = [k for k in e["kinder"] if k["id"] == "anna"]
        neu, d = self.speichern(e)
        self.assertEqual([k["id"] for k in d["kinder"]], ["anna"])
        self.assertEqual([a["id"] for a in d["ausnahmen"]], ["a2"])
        self.assertEqual(set(d["wochenrhythmus"][0]["kinder"]), {"anna"})
        texte = familie.wirkung(self.alt, neu, self.roh)
        self.assertEqual(len(texte), 1)
        self.assertIn("Ben wird entfernt", texte[0])
        self.assertIn("1 Ausnahme", texte[0])
        tag = ansicht.wochenansicht(d, DONNERSTAG, JETZT, regeln.Einstellungen(), ansicht.FAMILIE)
        self.assertEqual({len(t["kinder"]) for t in tag["tage"]}, {1})

    def test_entfernte_person_macht_dienste_offen(self):
        e = eingabe(self.roh)
        e["personen"] = [p for p in e["personen"] if p["id"] != "mama"]
        neu, d = self.speichern(e)
        plan = regeln.gueltiger_plan(d, "ben", date(2026, 12, 7))
        self.assertIsNone(plan.holt)  # Mama holte laut Wochenrhythmus ab: jetzt offen
        self.assertIn("10 Bring- oder Abholdienst", " ".join(familie.wirkung(self.alt, neu, self.roh)))
        e = eingabe(self.roh)
        e["personen"] = [p for p in e["personen"] if p["id"] != "papa"]
        neu, d = self.speichern(e)
        self.assertEqual([a["id"] for a in d["ausnahmen"]], ["a1"])  # Ausnahme nannte Papa

    def test_neue_person_im_neuen_kalender(self):
        e = eingabe(self.roh)
        e["personen"].append({"id": "neu-7", "name": "Tante", "art": "grosseltern", "emails": []})
        e["kalender"].append({"id": "neu-8", "name": "Tante", "art": "grosseltern", "person": "neu-7",
                              "google_id": "tante@example.org"})
        neu, d = self.speichern(e)
        tante = neu["personen"][-1]["id"]
        self.assertEqual(neu["kalender"][-1]["person"], tante)
        kal = d["kalender"][neu["kalender"][-1]["id"]]
        self.assertEqual(regeln.kalenderstand(kal, DONNERSTAG, JETZT, regeln.Einstellungen()), regeln.STAND_UNBEKANNT)

    def test_ungueltige_eingaben(self):
        faelle = [
            (lambda e: e.update(kinder=[]), "Mindestens ein Kind"),
            (lambda e: e["kinder"][1].update(kuerzel="a"), "eigenes Kürzel"),
            (lambda e: e["kinder"][0].update(kuerzel="ABCD"), "Kürzel"),
            (lambda e: e["kinder"][0].update(id="fremd"), "unbekannte Kennung"),
            (lambda e: e["kinder"][0].update(name=" "), "Text fehlt"),
            (lambda e: e["kinder"][0].update(essen="ja"), "Essen über MensaMax muss ja oder nein"),
            (lambda e: e["kinder"][0].update(mensamax={"projekt": "P"}), "Projekt, Einrichtung und Benutzer"),
            (lambda e: e.update(personen=[p for p in e["personen"] if p["art"] != "elternteil"]), "Elternteil"),
            (lambda e: e["personen"][0].update(art="chef"), "Art"),
            (lambda e: e["kalender"].append({"name": "X", "art": "persoenlich"}), "Person wählen"),
            (lambda e: e["kalender"].extend([{"name": "A", "art": "familie", "google_id": "x@example.org"},
                                             {"name": "B", "art": "familie", "google_id": "x@example.org"}]), "zweimal"),
            (lambda e: e.update(kinder=[{"name": f"K{i}", "kuerzel": str(i)} for i in range(7)]), "höchstens"),
        ]
        for aendern, text in faelle:
            e = eingabe(self.roh)
            aendern(e)
            with self.subTest(text=text), self.assertRaisesRegex(daten.DatenFehler, text):
                familie.eingabe_pruefen(e, self.alt)


class FamilieApi(test_api.ServerTest):
    """Demo-Familie mit Datenordner; Zugänge über eine Ablage im Arbeitsspeicher."""

    echt = False
    zusatz: dict = {}

    def setUp(self):
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        self.ablage = geheim.Speicherintern()
        roh = familie_roh()
        if not self.echt:  # Beispieldaten bringen ihren Kalenderstand mit
            for k in roh["kalender"]:
                k.update(abgerufen="2026-12-03T06:55:00", abgedeckt_von="2026-11-30", abgedeckt_bis="2026-12-13")
        self.zustand = server.Zustand(None if self.echt else daten.pruefen(roh), dict(test_api.CODES), JETZT, self.ordner.name,
                                      basis_roh=roh, echt=self.echt, geheim_fabrik=lambda: self.ablage,
                                      google_urls={"auth": self.sim.basis + "/auth", "token": self.sim.basis + "/token",
                                                   "api": self.sim.basis + "/calendar/v3"}, **self.zusatz)
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.eltern = self.anmelden(test_api.ELTERN)

    @property
    def bereich(self):
        """Zugänge dieses Datenordners, wie der Server sie liest (geheim.Bereich über self.ablage)."""
        return geheim.fuer_datenordner(self.zustand.speicher, self.ablage)

    def lesen(self, kopf=None):
        antwort, inhalt = self.anfrage("GET", "/api/familie", keks=self.eltern, kopf=kopf)
        self.assertEqual(antwort.status, 200, inhalt)
        return json.loads(inhalt)

    def speichern(self, f, **extra):
        koerper = {"stand": f["stand"], "personen": f["personen"], "kinder": f["kinder"], "kalender": f["kalender"], **extra}
        return self.anfrage("PUT", "/api/familie", koerper, keks=self.eltern)

    def test_rechte(self):
        familie_keks = self.anmelden(test_api.FAMILIE)
        for methode, pfad in [("GET", "/api/familie"), ("PUT", "/api/familie"), ("PUT", "/api/quellen/mensamax/anna"),
                              ("POST", "/api/quellen/google/verbinden"), ("GET", "/api/quellen/google/kalender"),
                              ("DELETE", "/api/quellen/google/standard")]:
            with self.subTest(pfad=pfad):
                self.assertEqual(self.anfrage(methode, pfad, {} if methode != "GET" else None, keks=familie_keks)[0].status, 403)
                self.assertEqual(self.anfrage(methode, pfad, {} if methode != "GET" else None)[0].status, 401)

    def test_kind_hinzufuegen_und_entfernen_mit_bestaetigung(self):
        f = self.lesen()
        self.assertEqual([k["kennwort"] for k in f["kinder"]], ["fehlt", "fehlt"] if self.echt else [None, None])
        f["kinder"].append({"id": "neu-1", "name": "Carla", "kuerzel": "C"})
        antwort, inhalt = self.speichern(f)
        self.assertEqual(antwort.status, 200, inhalt)
        f = json.loads(inhalt)
        self.assertEqual([k["name"] for k in f["kinder"]], ["Anna", "Ben", "Carla"])
        antwort, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-03", keks=self.eltern)
        self.assertEqual(len(json.loads(inhalt)["tag"]["kinder"]), 3)
        f["kinder"] = f["kinder"][:1]
        antwort, inhalt = self.speichern(f)
        self.assertEqual(antwort.status, 409)
        self.assertEqual(len(json.loads(inhalt)["wirkung"]), 2)
        self.assertEqual(len(self.lesen()["kinder"]), 3)  # ohne Bestätigung nichts gespeichert
        wirkung = json.loads(inhalt)["wirkung"]
        antwort, _ = self.speichern(f, bestaetigt=True)  # pauschale Zustimmung reicht nicht
        self.assertEqual(antwort.status, 409)
        # Codex-Review PR #7: Die Bestätigung gilt nur für genau die angezeigten Folgen. Kommt eine weitere Entfernung
        # hinzu, wird nichts gespeichert und die neue Vorschau gezeigt.
        mehr = {**f, "personen": [p for p in f["personen"] if p["id"] != "papa"]}
        antwort, inhalt = self.speichern(mehr, bestaetigt=wirkung)
        self.assertEqual(antwort.status, 409)
        self.assertEqual(len(json.loads(inhalt)["wirkung"]), 3)
        self.assertEqual(len(self.lesen()["kinder"]), 3)
        self.assertIn("papa", [p["id"] for p in self.lesen()["personen"]])
        antwort, _ = self.speichern(f, bestaetigt=wirkung)
        self.assertEqual(antwort.status, 200)
        antwort, _ = self.speichern({**self.lesen(), "kinder": f["kinder"]}, bestaetigt=wirkung)  # wiederholt: nichts mehr zu bestätigen
        self.assertEqual(antwort.status, 200)
        antwort, inhalt = self.anfrage("GET", "/api/woche?datum=2026-12-03", keks=self.anmelden(test_api.FAMILIE))
        self.assertEqual({len(t["kinder"]) for t in json.loads(inhalt)["tage"]}, {1})

    def test_doppeltes_mensamax_konto_wird_abgelehnt(self):
        # Codex-Review PR #7: Zwei Kinder dürfen nicht dasselbe MensaMax-Konto erhalten.
        f = self.lesen()
        f["kinder"][1]["mensamax"] = dict(f["kinder"][0]["mensamax"])
        for _ in range(2):
            antwort, inhalt = self.speichern(f)
            self.assertEqual(antwort.status, 400)
            self.assertIn("schon einem anderen Kind", json.loads(inhalt)["fehler"])
        self.assertNotEqual(self.lesen()["kinder"][1].get("mensamax"), f["kinder"][0]["mensamax"])

    def test_veralteter_stand_wird_abgelehnt(self):
        f = self.lesen()
        f["kinder"][0]["name"] = "Anni"
        self.assertEqual(self.speichern(f)[0].status, 200)
        f["kinder"][0]["name"] = "Annika"
        antwort, inhalt = self.speichern(f)
        self.assertEqual(antwort.status, 409)
        self.assertIn("inzwischen geändert", inhalt)

    def test_fehler_wird_verstaendlich_gemeldet(self):
        f = self.lesen()
        f["kinder"][1]["kuerzel"] = "a"
        antwort, inhalt = self.speichern(f)
        self.assertEqual(antwort.status, 400)
        self.assertIn("Kürzel", json.loads(inhalt)["fehler"])

    def nur_im_lesebetrieb(self):
        if not self.echt:
            self.skipTest("Zugänge nur im Lesebetrieb (FamilieImLesebetrieb)")

    def test_zugaenge_nur_im_lesebetrieb(self):
        # Claude-Review PR #7 (Schleife, Runde 1): Der Beispielbetrieb richtet keine echten Zugänge ein.
        if self.echt:
            self.skipTest("gilt für den Beispielbetrieb")
        client = json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}})
        for _ in range(2):
            for methode, pfad, koerper in [
                ("PUT", "/api/quellen/mensamax/anna", {"kennwort": "erfunden-123", "konto": ANNA}),
                ("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": client}),
                ("GET", "/api/quellen/google/kalender?konto=standard", None),
                ("DELETE", "/api/quellen/google/standard", None),
            ]:
                with self.subTest(pfad=pfad):
                    antwort, inhalt = self.anfrage(methode, pfad, koerper, keks=self.eltern)
                    self.assertEqual(antwort.status, 409, inhalt)
                    self.assertIn("Lesebetrieb", json.loads(inhalt)["fehler"])
        self.assertEqual(self.ablage.werte, {})
        self.assertEqual(self.zustand.speicher.google_verbindungen(), {})
        f = self.lesen()
        self.assertFalse(f["lesebetrieb"])
        self.assertIsNone(f["ablage_fehler"])
        # Der Datenordner bleibt ein Beispiel-Datenordner und startet weiter im Beispielbetrieb.
        speicher_modul.Speicher(self.ordner.name, familie_roh(), echt=False)

    def test_kennwort_nur_am_pc_und_nie_zurueck(self):
        self.nur_im_lesebetrieb()
        fremd = {"Host": "homebase.example:8080"}
        antwort, _ = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "erfunden-123", "konto": ANNA}, keks=self.eltern, kopf=fremd)
        self.assertEqual(antwort.status, 403)
        self.assertIsNone(self.bereich.lesen(ANNA_KONTO))
        antwort, _ = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "erfunden-123", "konto": ANNA}, keks=self.eltern,
                                  kopf={"Host": f"localhost:{self.port}"})
        self.assertEqual(antwort.status, 200)
        self.assertEqual(self.bereich.lesen(ANNA_KONTO), "erfunden-123")
        roh = json.dumps(self.lesen())
        self.assertNotIn("erfunden-123", roh)
        self.assertEqual(self.lesen()["kinder"][0]["kennwort"], "gespeichert")
        self.assertFalse(self.lesen(kopf=fremd)["lokal"])
        self.assertEqual(self.anfrage("DELETE", "/api/quellen/mensamax/anna", keks=self.eltern)[0].status, 200)
        self.assertIsNone(self.bereich.lesen(ANNA_KONTO))
        antwort, _ = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "x" * 201}, keks=self.eltern)
        self.assertEqual(antwort.status, 400)
        antwort, _ = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "x"}, keks=self.eltern,
                                  kopf={"Origin": "https://fremde-seite.example"})
        self.assertEqual(antwort.status, 403)

    def test_ohne_ablage_verstaendliche_meldung(self):
        self.nur_im_lesebetrieb()
        def fehlt():
            raise geheim.GeheimFehler("Keine Ablage für Zugangsdaten.")
        self.zustand.geheim_fabrik = fehlt
        f = self.lesen()
        self.assertEqual(f["ablage_fehler"], "Keine Ablage für Zugangsdaten.")
        self.assertEqual(f["kinder"][0]["kennwort"], "unbekannt")
        antwort, inhalt = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "x"}, keks=self.eltern)
        self.assertEqual(antwort.status, 409)

    def test_google_verbinden_und_kalenderliste(self):
        self.nur_im_lesebetrieb()
        client = json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}})
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": "kaputt"},
                                       keks=self.eltern)
        self.assertEqual(antwort.status, 400)
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": client},
                                       keks=self.eltern)
        self.assertEqual(antwort.status, 200, inhalt)
        adresse = json.loads(inhalt)["adresse"]
        self.assertEqual(self.lesen()["google"][0]["verbindung"], "wartet")
        # Codex-Review PR #7: Der Anmeldelink bleibt abrufbar, solange die Anmeldung wartet (Neuzeichnen, Neuladen).
        for _ in range(2):
            self.assertEqual(self.lesen()["google"][0]["adresse"], adresse)
        werte = urllib.parse.parse_qs(urllib.parse.urlsplit(adresse).query)
        ziel = werte["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": "guter-code", "state": werte["state"][0]})
        urllib.request.urlopen(ziel, timeout=5).read()  # der Browser kehrt von Google zurück
        for _ in range(50):
            g = self.lesen()["google"][0]
            if g["status"] == "verbunden":
                break
            time.sleep(0.05)
        self.assertEqual((g["konto"], g["status"], g["verbindung"]), ("standard", "verbunden", "verbunden"))
        self.assertNotIn("adresse", g)  # nach Abschluss kein Anmeldelink mehr
        antwort, inhalt = self.anfrage("GET", "/api/quellen/google/kalender?konto=standard", keks=self.eltern)
        self.assertEqual(antwort.status, 200, inhalt)
        liste = json.loads(inhalt)["kalender"]
        self.assertEqual([k["name"] for k in liste], ["Mama", "Familie"])  # Hauptkalender zuerst
        self.assertNotIn("geheim", json.dumps(self.lesen()))
        # Neu verbinden ohne die Client-Datei: Der gespeicherte Client gilt weiter, sein Geheimnis verlässt den Server nicht.
        self.assertIs(g["client"], True)
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard"}, keks=self.eltern)
        self.assertEqual(antwort.status, 200, inhalt)
        self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(json.loads(inhalt)["adresse"]).query)["client_id"], ["id"])
        self.assertNotIn("geheim", json.dumps([json.loads(inhalt), self.lesen()["google"]]))
        self.assertEqual(self.anfrage("DELETE", "/api/quellen/google/standard", keks=self.eltern)[0].status, 200)
        self.assertEqual(self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard"}, keks=self.eltern)[0].status, 400)
        self.assertIs(self.lesen()["google"][0]["client"], False)
        self.assertEqual(self.lesen()["google"][0]["status"], "fehlt")

    def test_alter_zugang_ohne_kalenderliste(self):
        self.nur_im_lesebetrieb()
        self.zustand.speicher.google_verbindung_setzen("standard", "v1")
        self.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", "v1").als_text())
        self.sim.scope = google_kalender.SCOPE  # Zugang aus der ersten Version: nur Termine
        antwort, inhalt = self.anfrage("GET", "/api/quellen/google/kalender", keks=self.eltern)
        self.assertEqual(antwort.status, 502)
        self.assertIn("neu verbinden", json.loads(inhalt)["fehler"])


class FamilieImLesebetrieb(FamilieApi):
    echt = True

    def test_abruf_nutzt_die_gespeicherte_zuordnung(self):
        f = self.lesen()
        f["kalender"] = [k for k in f["kalender"] if k["id"] == "familie"]
        f["kinder"][1].pop("mensamax")
        self.assertEqual(self.speichern(f)[0].status, 200)
        s = speicher_modul.Speicher(self.ordner.name, familie_roh(), echt=True)
        from homebase.quellen import konfiguration
        quellen = konfiguration.lesen(s.familie())
        self.assertEqual([k.id for k in quellen.kalender], ["familie"])
        self.assertEqual([k.kind for k in quellen.mensamax], ["anna"])
        # Stände eines entfernten Kalenders erscheinen nicht mehr
        s.kalender_speichern("mama-privat", JETZT, [{"id": "gx", "kalender": "mama-privat", "titel": "Alt", "datum": "2026-12-03",
                                                    "ganztaegig": True, "teilnehmer": ["mama"], "vertraulich": False}],
                             JETZT.date() - timedelta(days=3), JETZT.date() + timedelta(days=10))
        self.assertNotIn("Alt", json.dumps(self.anfrage("GET", "/api/tag?datum=2026-12-03", keks=self.eltern)[1]))


class GemeinsamerCodeAufDemServer(FamilieApi):
    """Auf dem Home-Lab-Server richtet nur ein persönlicher Elternzugang Zugänge ein, nicht der gemeinsame Eltern-Code
    (Entscheidung des Nutzers vom 07.12.2026). Familie ändern darf er im Heimnetz weiter, solange es ihn gibt."""

    echt = True
    zusatz = {"server_betrieb": True, "proxys": (ipaddress.ip_network("127.0.0.1/32"),)}

    def test_kein_kennwort_mit_gemeinsamem_code(self):
        https = {"Host": "homebase.example", "X-Forwarded-Proto": "https"}
        f = self.lesen(kopf=https)
        self.assertFalse(f["einrichten"])
        self.assertIn("persönlichen Elternzugang", f["einrichten_hinweis"])
        self.assertTrue(f["familie_aendern"])
        antwort, _ = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "erfunden-123", "konto": ANNA}, keks=self.eltern,
                                  kopf=https)
        self.assertEqual(antwort.status, 403)
        self.assertIsNone(self.bereich.lesen(ANNA_KONTO))
        # Am PC selbst bleibt es wie bisher.
        self.assertTrue(self.lesen()["einrichten"])


if __name__ == "__main__":
    unittest.main()


try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    sync_playwright = None

from . import test_quellen  # noqa: E402

PFLICHT = test_quellen.PFLICHT


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class FamilieImBrowser(unittest.TestCase):
    setUpClass = classmethod(test_quellen.LesebetriebImBrowser.setUpClass.__func__)
    tearDownClass = classmethod(test_quellen.LesebetriebImBrowser.tearDownClass.__func__)

    def setUp(self):
        api = FamilieApi("test_rechte")
        api.echt = True
        api.setUp()
        self.addCleanup(api.doCleanups)
        self.addCleanup(api.tearDown)
        self.basis = f"http://localhost:{api.port}"
        self.api = api

    def seite(self, breite, schema="light", pfad="/#/profil/familie"):
        kontext = self.browser.new_context(viewport={"width": breite, "height": 900}, color_scheme=schema, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(fehler, [], "JavaScript-Fehler auf der Seite"))
        seite.goto(self.basis + pfad)
        seite.get_by_label("Zugangscode").fill(test_api.CODES[test_api.ELTERN])
        seite.get_by_role("button", name="Anmelden").click()
        seite.locator("h1").first.wait_for()
        return seite

    def oeffnen(self, seite, name, titel=None):
        """Eintrag in der Liste öffnen und warten, bis seine Seite steht."""
        seite.locator(".familie-liste a.familie-zeile").filter(has_text=name).first.click()
        seite.locator("#detail-titel").filter(has_text=titel or name).wait_for()

    def zur_liste(self, seite):
        """Zur Liste der Familie und warten, bis die Liste ohne geöffneten Eintrag neu gezeichnet ist."""
        seite.evaluate("location.hash = '#/profil/familie'")
        seite.locator(".familie-layout:not(.mit-detail)").wait_for()

    def zeile(self, seite, name):
        return seite.locator(".familie-liste a.familie-zeile").filter(has_text=name)

    def ohne_waagerechtes_scrollen(self, seite):
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), seite.evaluate("window.innerWidth"))

    def test_eintrag_waehlen_laedt_nicht_neu_und_springt_nicht_nach_oben(self):
        # Am PC stehen Liste und Eintrag nebeneinander: Ein Eintrag zu wählen oder zu wechseln darf weder „Lädt …“ zeigen noch die
        # Seite nach oben springen lassen (Wunsch des Nutzers vom 08.12.2026).
        seite = self.seite(1366)
        seite.set_viewport_size({"width": 1366, "height": 500})
        seite.get_by_role("heading", name="Kinder und Erwachsene", exact=True).wait_for()
        seite.locator(".familie-liste a.familie-zeile").first.wait_for()
        seite.wait_for_function("() => document.documentElement.scrollHeight > window.innerHeight + 300")
        seite.evaluate("window.scrollTo(0, 300)")
        seite.wait_for_function("() => window.scrollY === 300")
        hoehe = seite.evaluate("window.scrollY")
        self.assertGreater(hoehe, 0, "die Seite muss für diesen Test länger als das Fenster sein")
        seite.evaluate("""() => { window.__laedt = 0;
            new MutationObserver((m) => { if (document.getElementById("inhalt").textContent.includes("Lädt …")) window.__laedt += 1; })
              .observe(document.getElementById("inhalt"), { childList: true, subtree: true }); }""")
        for name in ("Anna", "Mama"):
            # Klick per Skript: Playwright würde ein nicht sichtbares Ziel erst in den Blick scrollen und den Test verfälschen.
            seite.locator(".familie-liste a.familie-zeile").filter(has_text=name).first.evaluate("e => e.click()")
            seite.locator("#detail-titel").filter(has_text=name).wait_for()
            self.assertEqual(seite.evaluate("window.scrollY"), hoehe, f"Seite sprang beim Wählen von {name}")
        self.assertEqual(seite.evaluate("window.__laedt"), 0, "„Lädt …“ erschien beim Wechsel des Eintrags")

    def test_scrollen_waehrend_des_abrufs_wird_nicht_zurueckgesetzt(self):
        # Antwort kommt verzögert: Die weiterhin sichtbare Seite darf beim Eintreffen nicht auf die alte Position zurückspringen.
        seite = self.seite(1366)
        seite.set_viewport_size({"width": 1366, "height": 400})
        seite.get_by_role("heading", name="Kinder und Erwachsene", exact=True).wait_for()
        seite.locator(".familie-liste a.familie-zeile").first.wait_for()
        seite.wait_for_function("() => document.documentElement.scrollHeight > window.innerHeight + 500")
        seite.evaluate("""() => { const f = window.fetch;
            window.fetch = (...a) => String(a[0]).includes("/api/familie") ? new Promise((r) => setTimeout(r, 700)).then(() => f(...a)) : f(...a);
            window.scrollTo(0, 200); }""")
        seite.wait_for_function("() => window.scrollY === 200")
        seite.locator(".familie-liste a.familie-zeile").filter(has_text="Anna").first.evaluate("e => e.click()")
        seite.evaluate("window.scrollTo(0, 450)")  # während der Abruf noch läuft
        seite.wait_for_function("() => window.scrollY === 450")
        seite.locator("#detail-titel").filter(has_text="Anna").wait_for()
        self.assertEqual(seite.evaluate("window.scrollY"), 450)

    def test_profil_ist_eine_liste_mit_aktuellem_stand(self):
        # Entscheidung des Nutzers vom 02.01.2027: eine Liste aller Themen mit Stand statt vier Reitern, je Thema eine Seite.
        for breite in (320, 1366):
            with self.subTest(breite=breite):
                seite = self.seite(breite, pfad="/#/profil")
                zeile = lambda name: seite.locator(f"[data-zeile={name}]")
                zeile("mensamax").get_by_text("2 Kennwörter fehlen").wait_for()
                self.assertIn("2 Kinder", zeile("familie").inner_text())
                self.assertIn("Nicht gesetzt", zeile("fristen").inner_text())
                self.assertEqual(seite.locator(".unter-reiter").count(), 0)
                self.ohne_waagerechtes_scrollen(seite)
                zeile("fristen").click()
                seite.get_by_role("heading", name="Bestellfristen", level=1).wait_for()
                seite.get_by_role("link", name="Profil", exact=True).last.click()
                zeile("fristen").wait_for()
        # Die Seite ist mit und ohne Scrollleiste gleich breit (kein Springen beim Wechsel der Seiten).
        self.assertEqual(seite.evaluate("getComputedStyle(document.documentElement).scrollbarGutter"), "stable")

    def test_profilliste_nennt_einen_unlesbaren_stand(self):
        seite = self.seite(375, pfad="/#/heute")
        seite.route("**/api/einstellungen", lambda r: r.fulfill(status=500, content_type="application/json", body='{"fehler": "Testfehler"}'))
        ansicht_oeffnen(seite, "#/profil")
        seite.locator("[data-zeile=fristen]").get_by_text("Stand unbekannt").wait_for()
        self.assertNotIn("Nicht gesetzt", seite.locator("main").inner_text())

    def test_ungespeicherte_eingaben_bleiben_beim_verlassen_der_seite(self):
        seite = self.seite(375, pfad="/#/profil/fristen")
        seite.locator("form:not([aria-busy]) #e-best-tage").wait_for()
        leiste = seite.locator(".speicherleiste")
        self.assertTrue(leiste.is_hidden())  # erst nach einer Änderung
        seite.locator("#e-best-tage").fill("5")
        leiste.get_by_text("Geändert").wait_for()
        ansicht_oeffnen(seite, "#/profil")
        seite.locator("[data-zeile=fristen]").get_by_text("Nicht gespeichert").wait_for()
        ansicht_oeffnen(seite, "#/profil/fristen")
        seite.locator("form:not([aria-busy]) #e-best-tage").wait_for()
        self.assertEqual(seite.locator("#e-best-tage").input_value(), "5")
        self.assertIsNone(self.api.zustand.einstellungen.bestellen_tage_vorher)
        # Eine ungültige Zahl nennt das Feld mit seinem sichtbaren Namen und bekommt den Fokus.
        seite.locator("#e-best-tage").fill("99")
        leiste.get_by_role("button", name="Speichern").click()
        seite.locator(".form-meldung", has_text="Tage vorher").wait_for()
        self.assertEqual(seite.evaluate("document.activeElement.id"), "e-best-tage")
        leiste.get_by_role("button", name="Verwerfen").click()
        seite.locator("form:not([aria-busy]) #e-best-tage").wait_for()
        self.assertEqual(seite.locator("#e-best-tage").input_value(), "")
        self.assertTrue(leiste.is_hidden())

    def test_liste_mit_status(self):
        for breite in (375, 1366):
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                seite.get_by_role("heading", name="Kinder und Erwachsene", exact=True).wait_for()
                self.assertEqual(seite.get_by_role("link", name="Profil", exact=True).last.get_attribute("href"), "#/profil")
                liste = seite.locator(".familie-liste")
                # Status steht als Text in der Zeile: Kennwörter fehlen noch.
                self.assertIn("Kennwort fehlt", liste.locator("a.familie-zeile").filter(has_text="Anna").inner_text())
                # Kalender zugeordnet, aber Google noch nicht verbunden: offen, als Text.
                self.assertIn("Google nicht verbunden", liste.locator("a.familie-zeile").filter(has_text="Familienkalender").inner_text())
                self.assertIn("Elternteil · 1 Kalender", liste.locator("a.familie-zeile").filter(has_text="Mama").inner_text())
                self.ohne_waagerechtes_scrollen(seite)
                # Handy: der Eintrag ersetzt die Liste, „Zurück“ führt zurück. PC: Liste und Eintrag nebeneinander.
                self.oeffnen(seite, "Anna")
                self.assertEqual(liste.is_visible(), breite > 900)
                self.ohne_waagerechtes_scrollen(seite)
                if breite < 900:
                    seite.get_by_role("link", name="‹ Zurück zur Familie").click()
                    liste.wait_for()

    def test_unlesbare_ablage_zeigt_google_stand_unbekannt(self):
        # Claude-Review PR #17 (a3928a4): Ohne lesbaren Anmeldespeicher ist Google nicht „nicht verbunden“, sondern unbekannt.
        def fehlt():
            raise geheim.GeheimFehler("Keine Ablage für Zugangsdaten.")
        self.api.zustand.geheim_fabrik = fehlt
        seite = self.seite(375)
        for name in ("Mama", "Familienkalender"):
            text = self.zeile(seite, name).inner_text()
            self.assertIn("Google: Stand unbekannt", text)
            self.assertNotIn("Google nicht verbunden", text)

    def test_familienbestaetigung_bleibt_nach_einer_stoerung_bedienbar(self):
        # Codex-Review PR #10: Die Sperre nach einer Störung gilt nur für Essensvorschauen. Die Bestätigung im Profil (Familie)
        # bleibt bedienbar und trägt keinen Hinweis auf eine gesperrte Bestellvorschau.
        seite = self.seite(375, pfad="/#/heute")
        seite.get_by_role("heading", name="Heute").wait_for()
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        seite.locator("#banner").filter(has_text="Offline").wait_for()
        self.assertTrue(seite.evaluate("zustand.standUngeprueft"))
        seite.context.set_offline(False)
        ansicht_oeffnen(seite, "#/profil/familie")
        self.oeffnen(seite, "Ben")
        seite.get_by_role("button", name="Kind entfernen").click()
        knopf = seite.get_by_role("button", name="So entfernen")
        knopf.wait_for()
        self.assertTrue(knopf.is_enabled())
        self.assertEqual(seite.locator(".vorschau-ungeprueft").count(), 0)
        self.assertNotIn("Stand unbekannt", seite.locator(".vorschau-box").inner_text())
        knopf.click()
        seite.get_by_text("Ben entfernt.").wait_for()
        self.assertNotIn("Ben", [k["name"] for k in self.api.lesen()["kinder"]])

    def test_kind_ohne_essen_ueber_mensamax_blendet_essen_aus(self):
        # Paket 8: Betreuung (Kita, Schule, Hort) ist Beschriftung; ohne „Essen über MensaMax“ keine Essensanzeige für das Kind.
        seite = self.seite(1366)
        self.oeffnen(seite, "Ben")
        self.assertTrue(seite.locator("#fd-essen").is_checked())
        self.assertGreater(seite.locator("#fd-projekt").count(), 0)
        self.assertEqual(seite.locator("#fd-betreuung").count(), 0)  # keine Auswahl der Betreuungsart (Wunsch vom 09.12.2026)
        seite.locator("#fd-essen").uncheck()
        seite.locator("#fd-projekt").wait_for(state="detached")  # die MensaMax-Felder verschwinden
        self.assertIn("kein Essen", seite.locator("main").inner_text())
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        ben = next(k for k in self.api.lesen()["kinder"] if k["name"] == "Ben")
        self.assertFalse(ben["essen"])
        # Übersicht: nur noch Annas Essenskürzel; der Wochenrhythmus fragt kein Mittagessen ab.
        ansicht_oeffnen(seite, "#/woche/2026-12-03")
        seite.locator("li.tag").nth(3).wait_for()
        self.assertEqual(seite.locator("li.tag").nth(3).locator("button.kuerzel").count(), 1)
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("button", name="Montag bearbeiten").click()
        ben_feld = seite.get_by_role("group", name="Ben")
        self.assertEqual(ben_feld.get_by_label("Betreuung", exact=True).count(), 1)
        self.assertEqual(ben_feld.get_by_label("Isst mittags mit").count(), 0)
        anna_feld = seite.get_by_role("group", name="Anna")
        self.assertEqual(anna_feld.get_by_label("Isst mittags mit").count(), 1)
        # Fehlt bei einem Kind die Mittagszeile, stehen die Felder beider Kinder trotzdem auf gleicher Höhe (Ben, 09.12.2026).
        for feld in ("bringen", "abholen"):
            oben = [seite.locator(f"#r-{k}-{feld}").bounding_box()["y"] for k in ("anna", "ben")]
            self.assertEqual(oben[0], oben[1], feld)

    def test_kind_anlegen_und_entfernen(self):
        seite = self.seite(375)
        seite.get_by_role("link", name="Kind hinzufügen").click()
        seite.locator("#detail-titel").filter(has_text="Neues Kind").wait_for()
        self.assertEqual(seite.get_by_role("button", name="Kind entfernen").count(), 0)
        seite.locator("#fd-name").fill("Carla")
        seite.locator("#fd-kuerzel").fill("C")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        self.assertRegex(seite.url, r"#/profil/familie/kind/k-[0-9a-f]+$")  # gleich die Seite des neuen Kindes
        self.assertIn("Carla", [k["name"] for k in self.api.lesen()["kinder"]])
        seite.get_by_role("link", name="‹ Zurück zur Familie").click()
        self.oeffnen(seite, "Ben")
        seite.get_by_role("button", name="Kind entfernen").click()
        seite.get_by_text("Ben wird entfernt").wait_for()  # Wirkung vor dem Entfernen
        self.assertEqual(seite.evaluate("document.activeElement.textContent"), "So entfernen")
        # Jede weitere Änderung verwirft die angezeigte Bestätigung (Codex-Review PR #7).
        seite.locator("#fd-name").fill("Benno")
        self.assertEqual(seite.get_by_role("button", name="So entfernen").count(), 0)
        seite.get_by_role("button", name="Verwerfen").click()
        seite.locator("#fd-name").and_(seite.locator("[value=Ben]")).wait_for()
        seite.get_by_role("button", name="Kind entfernen").click()
        seite.get_by_role("button", name="Abbrechen").click()
        self.assertIn("Ben", [k["name"] for k in self.api.lesen()["kinder"]])  # nichts gespeichert
        seite.get_by_role("button", name="Kind entfernen").click()
        seite.get_by_role("button", name="So entfernen").click()
        seite.get_by_text("Ben entfernt.").wait_for()
        self.assertTrue(seite.url.endswith("#/profil/familie"))
        self.assertNotIn("Ben", [k["name"] for k in self.api.lesen()["kinder"]])
        ansicht_oeffnen(seite, "#/heute")
        seite.get_by_role("heading", name="Heute").wait_for()
        self.assertGreater(seite.get_by_text("Carla").count(), 0)
        self.assertEqual(seite.get_by_text("Ben", exact=True).count(), 0)

    def test_kalender_bei_der_person(self):
        seite = self.seite(1366)
        self.oeffnen(seite, "Papa")
        seite.get_by_text("Noch kein eigener Kalender", exact=False).wait_for()
        seite.get_by_role("button", name="Kalender zuordnen").click()
        self.assertEqual(seite.evaluate("document.activeElement.id"), "fd-k0-name")  # Fokus im neuen Feld
        self.assertEqual(seite.locator("#fd-k0-name").input_value(), "Papa privat")
        seite.locator("#fd-k0-google").fill("papa@example.org")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        kalender = {k["id"]: k for k in self.api.lesen()["kalender"]}
        neu = [k for k in kalender.values() if k.get("person") == "papa"]
        self.assertEqual([(k["name"], k["art"], k["google_id"]) for k in neu], [("Papa privat", "persoenlich", "papa@example.org")])
        self.assertIn("Elternteil · 1 Kalender", self.zeile(seite, "Papa").inner_text())
        # Kalender einer Person entfernen: erst die Wirkung (Codex-Review PR #17), dann nur dieser Kalender.
        seite.get_by_role("button", name="Papa privat entfernen").click()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Papa privat wird entfernt: homebase liest seine Termine nicht mehr.").wait_for()
        self.assertEqual(seite.evaluate("document.activeElement.textContent"), "So speichern")
        self.assertEqual(len([k for k in self.api.lesen()["kalender"] if k.get("person") == "papa"]), 1)  # noch nichts
        seite.get_by_role("button", name="Abbrechen").click()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_role("button", name="So speichern").click()
        seite.get_by_text("Gespeichert.").wait_for()
        f = self.api.lesen()
        self.assertEqual([k for k in f["kalender"] if k.get("person") == "papa"], [])
        self.assertIn("papa", [p["id"] for p in f["personen"]])

    def test_person_entfernen_nimmt_ihre_kalender_mit(self):
        seite = self.seite(1366)
        self.oeffnen(seite, "Mama")
        seite.get_by_role("button", name="Person entfernen").click()
        seite.get_by_text(re.compile("^Mama wird entfernt")).wait_for()
        seite.get_by_text("Kalender Mama wird entfernt: homebase liest seine Termine nicht mehr.").wait_for()
        seite.get_by_role("button", name="So entfernen").click()
        seite.get_by_text("Mama entfernt.").wait_for()
        f = self.api.lesen()
        self.assertNotIn("mama", [p["id"] for p in f["personen"]])
        self.assertEqual([k["id"] for k in f["kalender"]], ["familie"])

    def test_person_entfernen_nennt_gespeicherte_kalender_auch_ohne_entwurf(self):
        # Codex-Review PR #17 (4ec3ef3): Ist der Kalender nur im Entwurf schon entfernt, wird er mit der Person trotzdem
        # gelöscht; die Vorschau muss ihn deshalb nennen.
        seite = self.seite(1366)
        self.oeffnen(seite, "Mama")
        seite.get_by_role("button", name="Kalender Mama entfernen").click()
        seite.get_by_role("button", name="Person entfernen").click()
        seite.get_by_text(re.compile("^Mama wird entfernt")).wait_for()
        seite.get_by_text("Kalender Mama wird entfernt: homebase liest seine Termine nicht mehr.").wait_for()

    def test_familienkalender_entfernen_zeigt_vorher_die_wirkung(self):
        seite = self.seite(375)
        self.oeffnen(seite, "Familienkalender")
        seite.get_by_role("button", name="Kalender entfernen").click()
        seite.get_by_text("homebase liest seine Termine nicht mehr", exact=False).wait_for()
        self.assertEqual(len(self.api.lesen()["kalender"]), 2)  # noch nichts gespeichert
        seite.get_by_role("button", name="So entfernen").click()
        seite.get_by_text("Familienkalender entfernt.").wait_for()
        self.assertEqual([k["id"] for k in self.api.lesen()["kalender"]], ["mama-privat"])

    def test_neue_version_laedt_nicht_neu_solange_ein_entwurf_offen_ist(self):
        # Review PR #83: Das automatische Neuladen verwarf ungespeicherte Angaben unter Profil → Familie.
        seite = self.seite(1366)
        self.oeffnen(seite, "Anna")
        seite.locator("#fd-name").fill("Annika")
        ansicht_oeffnen(seite, "#/heute")
        seite.evaluate("() => { window.altesProgramm = true; }")
        with patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("async () => { await aktualisierenMitVersion(); }")
            seite.locator("#neue-version").wait_for()
            self.assertTrue(seite.evaluate("() => window.altesProgramm"))
            seite.evaluate("() => { familieEntwurfsliste().clear(); aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_entwurf_bleibt_und_ueberschreibt_keine_fremde_aenderung(self):
        seite = self.seite(1366)
        self.oeffnen(seite, "Anna")
        seite.locator("#fd-name").fill("Annika")
        # Wechsel zu „Quellen“ und zurück: die Eingabe bleibt als Entwurf und ist in der Liste markiert.
        seite.evaluate("location.hash = '#/profil/quellen'")
        seite.get_by_role("heading", name="Google Kalender", level=1).wait_for()
        self.zur_liste(seite)
        self.assertIn("Nicht gespeichert", self.zeile(seite, "Anna").inner_text())
        self.oeffnen(seite, "Anna", "Annika")
        self.assertEqual(seite.locator("#fd-name").input_value(), "Annika")
        # Inzwischen ändert ein anderes Gerät Anna: der Entwurf wird nicht darüber gespeichert.
        f = self.api.lesen()
        f["kinder"][0]["kuerzel"] = "AN"
        self.assertEqual(self.api.speichern(f)[0].status, 200)
        self.zur_liste(seite)
        self.oeffnen(seite, "Anna", "Annika")
        seite.get_by_text("an einem anderen Gerät geändert", exact=False).first.wait_for()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        self.assertEqual([k["name"] for k in self.api.lesen()["kinder"]][0], "Anna")
        seite.get_by_role("button", name="Verwerfen").click()
        seite.locator("#fd-kuerzel").and_(seite.locator("[value=AN]")).wait_for()
        self.assertEqual(seite.get_by_text("an einem anderen Gerät geändert", exact=False).count(), 0)

    def test_fremde_aenderung_an_anderem_eintrag_behaelt_den_entwurf(self):
        # Claude-Review PR #17 (331b2b7): Speichert ein anderes Gerät einen anderen Eintrag, scheiterte „Speichern“ dauerhaft
        # mit „Bitte neu laden“, und Neuladen verwarf den Entwurf. Jetzt lädt homebase neu und behält die Eingaben.
        seite = self.seite(1366)
        self.oeffnen(seite, "Anna")
        seite.locator("#fd-name").fill("Annika")
        f = self.api.lesen()
        f["personen"][0]["emails"] = ["neu@example.org"]
        self.assertEqual(self.api.speichern(f)[0].status, 200)
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("deine Eingaben sind erhalten", exact=False).wait_for()
        self.assertEqual(seite.locator("#fd-name").input_value(), "Annika")
        self.assertEqual([k["name"] for k in self.api.lesen()["kinder"]][0], "Anna")  # noch nicht gespeichert
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        f = self.api.lesen()
        self.assertEqual(f["kinder"][0]["name"], "Annika")
        self.assertEqual(f["personen"][0]["emails"], ["neu@example.org"])  # fremde Änderung bleibt

    def test_speichern_waehrend_ansichtswechsel_raeumt_entwurf_auf(self):
        # Codex-Review PR #17: Endet das Speichern erst nach einem Wechsel der Ansicht, darf der Entwurf nicht
        # liegen bleiben (neue Person sonst doppelt, bestehender Eintrag als fremd geändert).
        seite = self.seite(1366)
        gehalten = []
        seite.route("**/api/familie", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        for name, titel, felder in (("Person hinzufügen", "Neue Person", {"#fd-name": "Tante Erna"}),
                                    ("Anna", "Anna", {"#fd-name": "Annika"})):
            with self.subTest(eintrag=name):
                if name.endswith("hinzufügen"):
                    seite.get_by_role("link", name=name).click()
                    seite.locator("#detail-titel").filter(has_text=titel).wait_for()
                else:
                    self.oeffnen(seite, name)
                for feld, wert in felder.items():
                    seite.locator(feld).fill(wert)
                seite.get_by_role("button", name="Speichern", exact=True).click()
                seite.wait_for_function("() => document.getElementById('familie-speichern').matches(':disabled')")
                while not gehalten:
                    seite.wait_for_timeout(50)
                self.zur_liste(seite)
                with seite.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/api/familie")):
                    gehalten.pop().continue_()
                seite.evaluate("location.hash = '#/profil/quellen'")
                seite.get_by_role("heading", name="Google Kalender", level=1).wait_for()
                self.zur_liste(seite)
                self.assertNotIn("Nicht gespeichert", seite.locator(".familie-liste").inner_text())
        self.assertEqual([p["name"] for p in self.api.lesen()["personen"]].count("Tante Erna"), 1)
        seite.get_by_role("link", name="Person hinzufügen").click()
        seite.locator("#detail-titel").filter(has_text="Neue Person").wait_for()
        self.assertEqual(seite.locator("#fd-name").input_value(), "")  # kein alter Entwurf
        self.oeffnen(seite, "Annika")
        self.assertEqual(seite.get_by_text("an einem anderen Gerät geändert", exact=False).count(), 0)

    def test_eintrag_ist_waehrend_des_speicherns_nur_lesbar(self):
        # Codex-Review PR #17 (Runde 2): Eingaben in einem wieder geöffneten Eintrag, dessen Speichern noch läuft,
        # gingen beim Abschluss verloren. Jetzt ist er bis dahin nur lesbar und zeigt danach den gespeicherten Stand.
        seite = self.seite(1366)
        gehalten = []
        seite.route("**/api/familie", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        self.oeffnen(seite, "Anna")
        seite.locator("#fd-name").fill("Annika")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        while not gehalten:
            seite.wait_for_timeout(50)
        self.assertTrue(seite.locator("#fd-name").is_disabled())  # auch auf der eigenen Seite
        self.zur_liste(seite)
        self.oeffnen(seite, "Anna", "Annika")
        seite.get_by_text("Wird gerade gespeichert", exact=False).wait_for()
        self.assertTrue(seite.locator("#fd-name").is_disabled())
        self.assertTrue(seite.get_by_role("button", name="Speichern", exact=True).is_disabled())
        gehalten.pop().continue_()
        seite.wait_for_function("() => document.getElementById('fd-name') && !document.getElementById('fd-name').matches(':disabled')")
        self.assertEqual(seite.locator("#fd-name").input_value(), "Annika")
        self.assertEqual(seite.get_by_text("Wird gerade gespeichert", exact=False).count(), 0)
        self.assertEqual([k["name"] for k in self.api.lesen()["kinder"]][0], "Annika")
        self.zur_liste(seite)
        self.assertNotIn("Nicht gespeichert", seite.locator(".familie-liste").inner_text())

    def verbinden(self):
        self.api.zustand.speicher.google_verbindung_setzen("standard", "v1")
        self.api.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", "v1").als_text())

    def test_kalenderliste_waehrend_des_speicherns_hebt_die_sperre_nicht_auf(self):
        # Codex-Review PR #17 (4ec3ef3): Trifft die Kalenderliste ein, während gespeichert wird, zeichnet sich der
        # Google-Teil neu (seit Codex-Review PR #1 nur er, nicht die ganze Seite); alles muss dabei gesperrt bleiben,
        # sonst gingen Eingaben danach verloren.
        self.verbinden()
        seite = self.seite(1366)
        liste, gehalten = [], []
        seite.route("**/api/quellen/google/kalender*", lambda route: liste.append(route))
        seite.route("**/api/familie", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        self.oeffnen(seite, "Mama")
        seite.get_by_text("Lädt die Kalenderliste von Google …").wait_for()
        seite.locator("#fd-name").fill("Mara")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        while not gehalten or not liste:
            seite.wait_for_timeout(50)
        liste.pop().continue_()
        auswahl = seite.get_by_role("combobox", name="Google-Kalender")
        auswahl.wait_for()  # neu gezeichnet
        self.assertTrue(auswahl.is_disabled())
        self.assertTrue(seite.locator("#fd-name").is_disabled())
        self.assertTrue(seite.get_by_role("button", name="Speichern", exact=True).is_disabled())
        gehalten.pop().continue_()
        seite.get_by_text("Gespeichert.").wait_for()
        seite.wait_for_function("() => document.getElementById('fd-name') && !document.getElementById('fd-name').matches(':disabled')")
        self.assertEqual(seite.get_by_text("Wird gerade gespeichert", exact=False).count(), 0)
        self.assertEqual([p["name"] for p in self.api.lesen()["personen"] if p["id"] == "mama"], ["Mara"])

    def test_wechsel_des_google_zugangs_zeigt_dessen_kalender(self):
        # Codex-Review PR #17 (4ec3ef3): Nach dem Wechsel des Zugangs blieb die Liste des bisherigen Zugangs stehen.
        self.verbinden()
        seite = self.seite(1366)
        self.oeffnen(seite, "Mama")
        seite.get_by_role("combobox", name="Google-Kalender").wait_for()
        seite.locator("summary", has_text="Erweitert").first.click()
        seite.locator("#fd-k0-konto").fill("zweites")
        seite.locator("#fd-k0-konto").press("Tab")
        # Der Zugang „zweites“ ist nicht verbunden: keine Auswahl aus der Liste von „standard“ mehr, die Kennung bleibt sichtbar.
        seite.get_by_label("Google-Kalender-ID").wait_for()
        self.assertEqual(seite.get_by_role("combobox", name="Google-Kalender").count(), 0)
        self.assertEqual(seite.locator("#fd-k0-google").input_value(), "mama@example.org")
        # Zurück zu „standard“ und gleich speichern: Der Klick geht beim Neuzeichnen nicht verloren.
        seite.locator("#fd-k0-konto").fill("standard")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()

    def test_neuer_familienkalender_ersetzt_keinen_mit_kennung_neu(self):
        # Codex-Review PR #1: „neu“ ist eine gültige Kennung. Der Link „Familienkalender hinzufügen“ öffnete dieselbe
        # Seite wie dieser Kalender, und Speichern ersetzte ihn ohne Rückfrage.
        f = familie.familie_aus(self.api.zustand.speicher.roh())
        f["kalender"][0]["id"] = "neu"
        self.api.zustand.speicher.familie_speichern(f, None)
        seite = self.seite(1366)
        seite.get_by_role("link", name="Familienkalender hinzufügen").click()
        seite.locator("#detail-titel").filter(has_text="Neuer Familienkalender").wait_for()
        seite.locator("#fd-name").fill("Ferien")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        kalender = {k["id"]: k["name"] for k in self.api.lesen()["kalender"] if k["art"] == "familie"}
        self.assertEqual(kalender.get("neu"), "Familienkalender")
        self.assertIn("Ferien", kalender.values())
        # Der bestehende Kalender öffnet weiterhin seine eigene Seite.
        self.oeffnen(seite, "Familienkalender")
        self.assertEqual(seite.locator("#fd-name").input_value(), "Familienkalender")

    def test_kalender_umhaengen_behaelt_die_kennung(self):
        # Codex-Review PR #1: Ein Kalender ließ sich nicht mehr einer anderen Person zuordnen oder zwischen gemeinsam
        # und persönlich umstellen, nur entfernen und neu anlegen (neue Kennung, gespeicherte Termine weg).
        seite = self.seite(1366)
        self.oeffnen(seite, "Mama")
        seite.get_by_label("Gehört zu").select_option("papa")
        seite.get_by_text("Wird beim Speichern Papa zugeordnet.").wait_for()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        kalender = {k["id"]: k for k in self.api.lesen()["kalender"]}
        self.assertEqual((kalender["mama-privat"]["person"], kalender["mama-privat"]["art"]), ("papa", "persoenlich"))
        self.assertIn("Elternteil · 1 Kalender", self.zeile(seite, "Papa").inner_text())
        # Gemeinsamer Kalender wird persönlich: danach steht er bei der Person.
        self.oeffnen(seite, "Familienkalender")
        seite.get_by_label("Gehört zu").select_option("mama")
        seite.get_by_role("group", name="Art").wait_for()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        self.assertTrue(seite.url.endswith("#/profil/familie/person/mama"))
        kalender = {k["id"]: k for k in self.api.lesen()["kalender"]}
        self.assertEqual((kalender["familie"]["art"], kalender["familie"]["person"]), ("persoenlich", "mama"))
        # Und zurück: vom persönlichen zum gemeinsamen Kalender.
        seite.locator("#fd-k0-person").select_option("")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        kalender = {k["id"]: k for k in self.api.lesen()["kalender"]}
        self.assertEqual(kalender["familie"]["art"], "familie")
        self.assertNotIn("person", kalender["familie"])

    def test_kalenderliste_einer_alten_verbindung_wird_nicht_angeboten(self):
        # Codex-Review PR #1: Wird der Zugang verbunden, während die Liste noch lädt, gehört die Antwort zur neuen
        # Verbindung. Sie darf nicht als Liste der bisherigen angeboten werden.
        self.verbinden()
        seite = self.seite(1366)
        gehalten = []
        seite.route("**/api/quellen/google/kalender*", lambda route: gehalten.append(route))
        self.oeffnen(seite, "Mama")
        while not gehalten:
            seite.wait_for_timeout(50)
        self.api.zustand.speicher.google_verbindung_setzen("standard", "v2")  # anderes Gerät oder anderer Tab
        self.api.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", "v2").als_text())
        gehalten.pop().continue_()
        seite.get_by_text("Der Google-Zugang wurde inzwischen neu verbunden", exact=False).wait_for()
        self.assertEqual(seite.get_by_role("combobox", name="Google-Kalender").count(), 0)
        seite.unroute("**/api/quellen/google/kalender*")
        seite.get_by_role("button", name="Kalenderliste neu laden").click()  # lädt den Stand mit der neuen Verbindung
        seite.get_by_role("combobox", name="Google-Kalender").wait_for()

    def test_kalenderliste_laesst_cursor_und_markierung_stehen(self):
        # Codex-Review PR #1: Die eintreffende Liste zeichnete die ganze Seite neu; Cursor und Markierung im gerade
        # bearbeiteten Feld gingen verloren.
        self.verbinden()
        seite = self.seite(1366)
        gehalten = []
        seite.route("**/api/quellen/google/kalender*", lambda route: gehalten.append(route))
        self.oeffnen(seite, "Mama")
        while not gehalten:
            seite.wait_for_timeout(50)
        name = seite.locator("#fd-name")
        name.fill("Abcdef")
        name.evaluate("e => e.setSelectionRange(2, 4)")
        gehalten.pop().continue_()
        seite.get_by_role("combobox", name="Google-Kalender").wait_for()
        seite.keyboard.press("X")
        self.assertEqual(name.input_value(), "AbXef")

    def test_waehrend_die_kalenderliste_laedt_gibt_es_kein_eingabefeld(self):
        # Codex-Review PR #1 (Runde 6): Die eintreffende Liste ersetzte das Textfeld mitten in der Eingabe und übernahm den
        # Teiltext als Kalender.
        self.verbinden()
        seite = self.seite(1366)
        gehalten = []
        seite.route("**/api/quellen/google/kalender*", lambda route: gehalten.append(route))
        self.oeffnen(seite, "Familienkalender")
        while not gehalten:
            seite.wait_for_timeout(50)
        seite.get_by_text("Lädt die Kalenderliste von Google", exact=False).wait_for()
        self.assertEqual(seite.locator("#fd-google").count(), 0)
        gehalten.pop().continue_()
        seite.get_by_role("combobox", name="Google-Kalender").wait_for()

    def test_kalender_einer_person_zugeordnet_entwurf_bleibt_sichtbar(self):
        # Codex-Review PR #1 (Runde 6): Ein anderes Gerät ordnete den gemeinsamen Kalender einer Person zu. Der offene
        # Entwurf wurde gelöscht und der Kalender als entfernt gemeldet.
        seite = self.seite(1366)
        self.oeffnen(seite, "Familienkalender")
        seite.locator("#fd-name").fill("Ferien und Schule")
        f = self.api.lesen()
        k = next(k for k in f["kalender"] if k["id"] == "familie")
        k.update(art="persoenlich", person="papa")
        self.assertEqual(self.api.speichern(f)[0].status, 200)
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("gehört inzwischen zu Papa", exact=False).wait_for()
        self.assertIn("Ferien und Schule", seite.locator(".familie-detail").inner_text())
        self.assertEqual(seite.get_by_text("gibt es nicht mehr", exact=False).count(), 0)
        seite.get_by_role("link", name="Zu Papa").click()
        seite.locator("#detail-titel").filter(has_text="Papa").wait_for()
        self.assertEqual(next(k for k in self.api.lesen()["kalender"] if k["id"] == "familie")["name"], "Familienkalender")

    def test_entfernen_mit_veraltetem_entwurf_ist_gesperrt(self):
        # Codex-Review PR #1 (Runde 2): Die Vorschau nannte den Entwurf, entfernt wurde der inzwischen geänderte Kalender.
        seite = self.seite(1366)
        self.oeffnen(seite, "Familienkalender")
        seite.locator("#fd-name").fill("Entwurf")
        f = self.api.lesen()
        next(k for k in f["kalender"] if k["id"] == "familie")["name"] = "Umbenannt"
        self.assertEqual(self.api.speichern(f)[0].status, 200)
        self.zur_liste(seite)
        self.oeffnen(seite, "Umbenannt", "Entwurf")
        seite.get_by_role("button", name="Kalender entfernen").click()
        seite.get_by_text("danach lässt er sich entfernen", exact=False).wait_for()
        self.assertEqual(seite.get_by_role("button", name="So entfernen").count(), 0)
        self.assertIn("familie", [k["id"] for k in self.api.lesen()["kalender"]])

    def test_entfernen_nennt_den_gespeicherten_kalender(self):
        # Codex-Review PR #1 (Runde 4): Nach einer Umbenennung im offenen Formular nannten Vorschau und Rückmeldung den
        # ungespeicherten Namen; entfernt wird der gespeicherte Kalender. Dazu (P3): Die Zeile der Liste daneben zeigt den
        # Entwurf sofort, und der Fokus bleibt im Eingabefeld.
        seite = self.seite(1366)
        self.oeffnen(seite, "Familienkalender")
        seite.locator("#fd-name").press_sequentially("x")
        self.assertEqual(self.zeile(seite, "Familienkalender").locator(".chip").inner_text(), "Nicht gespeichert")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "fd-name")
        seite.locator("#fd-name").fill("Entwurf")
        seite.get_by_role("button", name="Kalender entfernen").click()
        vorschau = seite.locator(".vorschau-box")
        vorschau.get_by_text("Familienkalender wird entfernt", exact=False).wait_for()
        self.assertNotIn("Entwurf", vorschau.inner_text())
        seite.get_by_role("button", name="So entfernen").click()
        seite.get_by_text("Familienkalender entfernt.").wait_for()
        self.assertNotIn("familie", [k["id"] for k in self.api.lesen()["kalender"]])

    def test_eingetippte_kalender_id_ohne_lesbaren_anmeldespeicher(self):
        # Codex-Review PR #1 (Runde 5): Ohne lesbaren Anmeldespeicher fehlt die Kennung der Verbindung. Eine eingetippte
        # Kalender-ID stammt aus keiner Liste und ließ sich trotz unveränderter Verbindung nie speichern.
        self.api.zustand.speicher.google_verbindung_setzen("standard", "v1")

        def fehlt():
            raise geheim.GeheimFehler("Keine Ablage für Zugangsdaten.")
        self.api.zustand.geheim_fabrik = fehlt
        seite = self.seite(1366)
        self.oeffnen(seite, "Familienkalender")
        seite.locator("#fd-google").fill("manuell@example.org")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        kalender = next(k for k in self.api.lesen()["kalender"] if k["id"] == "familie")
        self.assertEqual(kalender["google_id"], "manuell@example.org")

    def test_kalender_ohne_person_laesst_sich_zuordnen(self):
        # Codex-Review PR #1 (Runde 5): Ein persönlicher Kalender ohne vorhandene Person (ältere Familiendatei) stand
        # nirgends im Profil, und jedes Speichern scheiterte an ihm.
        s = self.api.zustand.speicher
        f = familie.familie_aus(s.roh())
        next(k for k in f["kalender"] if k["id"] == "mama-privat")["person"] = "gibt-es-nicht"
        with s._verbindung() as db:  # ohne Prüfung, wie aus einer alten Datei
            db.execute("INSERT OR REPLACE INTO meta VALUES ('familie', ?)", (json.dumps(f),))
        seite = self.seite(1366)
        zeile = self.zeile(seite, "Kalender Mama")
        self.assertIn("Person wählen", zeile.inner_text())
        self.oeffnen(seite, "Kalender Mama")
        self.assertEqual(seite.locator("#fd-person").input_value(), "_ohne")
        seite.locator("#fd-person").select_option("mama")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        seite.wait_for_url("**#/profil/familie/person/mama")  # steht jetzt bei seiner Person
        kalender = next(k for k in self.api.lesen()["kalender"] if k["id"] == "mama-privat")
        self.assertEqual(kalender["person"], "mama")

    def test_verlorene_antwort_beim_anlegen_legt_nicht_doppelt_an(self):
        # Codex-Review PR #1 (Runde 2): Gespeichert, aber die Antwort ging verloren. Der nächste Versuch lud neu, der
        # übernächste legte denselben Kalender ein zweites Mal an.
        seite = self.seite(1366)
        verloren = []

        def antwort(route):
            if route.request.method == "PUT" and not verloren:
                verloren.append(route.fetch())  # beim Server gespeichert …
                return route.abort()  # … aber die Antwort kommt nicht an
            route.continue_()
        seite.route("**/api/familie", antwort)
        seite.get_by_role("link", name="Familienkalender hinzufügen").click()
        seite.locator("#detail-titel").filter(has_text="Neuer Familienkalender").wait_for()
        seite.locator("#fd-name").fill("Ferien")
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        speichern.click()
        seite.locator(".form-meldung").filter(has_text=re.compile(".+")).wait_for()
        speichern.click()  # alter Stand: homebase lädt neu und behält die Eingaben
        seite.get_by_text("Inzwischen wurde an einem anderen Gerät etwas gespeichert", exact=False).wait_for()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("„Ferien“ ist schon gespeichert").wait_for()
        namen = [k["name"] for k in self.api.lesen()["kalender"]]
        self.assertEqual(namen.count("Ferien"), 1)
        seite.get_by_role("link", name="Gespeicherten Eintrag öffnen").click()
        seite.get_by_role("button", name="Kalender entfernen").wait_for()  # die Seite des gespeicherten Eintrags
        self.assertRegex(seite.url, r"#/profil/familie/kalender/c-[0-9a-f]+$")
        self.assertNotIn("Nicht gespeichert", seite.locator(".familie-liste").inner_text())  # kein Entwurf mehr
        self.assertEqual([k["name"] for k in self.api.lesen()["kalender"]].count("Ferien"), 1)

    def test_kalenderwahl_aus_der_liste_einer_alten_verbindung_wird_nicht_gespeichert(self):
        # Codex-Review PR #1 (Runde 2): Die Liste kam noch über die alte Verbindung, dann wurde neu verbunden; „Speichern“
        # übernahm eine Kalender-ID der alten Liste unter der neuen Verbindung.
        f = self.api.lesen()
        next(k for k in f["kalender"] if k["id"] == "familie")["google_id"] = "alt@group.calendar.google.com"
        self.assertEqual(self.api.speichern(f)[0].status, 200)
        self.verbinden()
        seite = self.seite(1366)
        self.oeffnen(seite, "Familienkalender")
        auswahl = seite.get_by_role("combobox", name="Google-Kalender")
        auswahl.wait_for()
        self.api.zustand.speicher.google_verbindung_setzen("standard", "v2")  # anderes Gerät verbindet neu
        self.api.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", "v2").als_text())
        auswahl.select_option("familie@group.calendar.google.com")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Der Google-Zugang wurde inzwischen neu verbunden", exact=False).first.wait_for()
        gespeichert = {k["id"]: k for k in self.api.lesen()["kalender"]}
        self.assertEqual(gespeichert["familie"]["google_id"], "alt@group.calendar.google.com")
        # Neu geladen mit der neuen Verbindung (Codex-Review PR #1, Runde 3): Die alte Auswahl gilt nicht weiter, auch
        # ein erneuter Klick auf „Speichern“ übernimmt sie nicht. Erst eine Wahl aus der neuen Liste wird gespeichert.
        auswahl = seite.get_by_role("combobox", name="Google-Kalender")
        auswahl.wait_for()
        self.assertEqual(auswahl.input_value(), "")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.locator(".form-meldung").filter(has_text="Bitte den Google-Kalender aus der neuen Liste wählen").first.wait_for()
        gespeichert = {k["id"]: k for k in self.api.lesen()["kalender"]}
        self.assertEqual(gespeichert["familie"]["google_id"], "alt@group.calendar.google.com")
        auswahl.select_option("familie@group.calendar.google.com")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.").wait_for()
        gespeichert = {k["id"]: k for k in self.api.lesen()["kalender"]}
        self.assertEqual(gespeichert["familie"]["google_id"], "familie@group.calendar.google.com")

    def test_verlorene_antwort_beim_anlegen_eines_persoenlichen_kalenders(self):
        # Codex-Review PR #1 (Runde 3): Über „Gehört zu“ schon vor dem ersten Speichern einer Person zugeordnet; die
        # Wiedererkennung suchte nur unter den gemeinsamen Kalendern.
        seite = self.seite(1366)
        verloren = []

        def antwort(route):
            if route.request.method == "PUT" and not verloren:
                verloren.append(route.fetch())
                return route.abort()
            route.continue_()
        seite.route("**/api/familie", antwort)
        seite.get_by_role("link", name="Familienkalender hinzufügen").click()
        seite.locator("#detail-titel").filter(has_text="Neuer Familienkalender").wait_for()
        seite.locator("#fd-name").fill("Sport")
        seite.get_by_label("Gehört zu").select_option("papa")
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        speichern.click()
        seite.locator(".form-meldung").filter(has_text=re.compile(".+")).wait_for()
        speichern.click()
        seite.get_by_text("Inzwischen wurde an einem anderen Gerät etwas gespeichert", exact=False).wait_for()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("„Sport“ ist schon gespeichert").wait_for()
        self.assertEqual([(k["name"], k.get("person")) for k in self.api.lesen()["kalender"]].count(("Sport", "papa")), 1)
        seite.get_by_role("link", name="Gespeicherten Eintrag öffnen").click()
        seite.locator("#detail-titel").filter(has_text="Papa").wait_for()  # er steht bei seiner Person

    def test_sperre_endet_mit_der_sitzung(self):
        # Codex-Review PR #17 (584eab1): Abmelden während des Speicherns ließ den Eintrag nach der nächsten Anmeldung
        # gesperrt, weil die Antwort der alten Sitzung nie ausgewertet wird.
        seite = self.seite(1366)
        gehalten = []
        seite.route("**/api/familie", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        self.oeffnen(seite, "Anna")
        seite.locator("#fd-name").fill("Annika")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        while not gehalten:
            seite.wait_for_timeout(50)
        seite.evaluate("location.hash = '#/profil/konto'")
        seite.get_by_role("button", name="Abmelden").click()
        seite.get_by_label("Zugangscode").fill(test_api.CODES[test_api.ELTERN])
        seite.get_by_role("button", name="Anmelden").click()
        seite.locator("h1").first.wait_for()
        seite.evaluate("location.hash = '#/profil/familie'")  # ohne Neuladen: der Zustand der Seite bleibt
        seite.locator(".familie-layout:not(.mit-detail)").wait_for()
        self.oeffnen(seite, "Anna")
        self.assertEqual(seite.get_by_text("Wird gerade gespeichert", exact=False).count(), 0)
        self.assertFalse(seite.locator("#fd-name").is_disabled())
        seite.locator("#fd-name").fill("Annika")
        self.assertFalse(seite.get_by_role("button", name="Speichern", exact=True).is_disabled())
        gehalten.pop().abort()

    def test_kalenderliste_wird_beim_naechsten_oeffnen_neu_geladen(self):
        # Codex-Review PR #17 (584eab1): Eine fertige Liste blieb auch nach neuem Verbinden in einem anderen Tab
        # stehen. Sie gilt jetzt nur für den Stand, mit dem die Seite geöffnet wurde.
        self.verbinden()
        seite = self.seite(1366)
        anfragen = []
        seite.on("request", lambda a: anfragen.append(a.url) if "/api/quellen/google/kalender" in a.url else None)
        self.oeffnen(seite, "Mama")
        seite.get_by_role("combobox", name="Google-Kalender").wait_for()
        seite.locator("#fd-name").fill("Mama")  # Neuzeichnen derselben Seite lädt nicht neu
        self.assertEqual(len(anfragen), 1)
        self.oeffnen(seite, "Familienkalender")
        seite.get_by_role("combobox", name="Google-Kalender").wait_for()
        self.assertEqual(len(anfragen), 2)

    def test_geoeffneter_eintrag_hat_den_fokus(self):
        # Codex-Review PR #17 (584eab1): Nach dem Öffnen per Tastatur blieb der Fokus am Anfang des Hauptbereichs.
        for breite in (375, 1366):
            with self.subTest(breite=breite):
                seite = self.seite(breite)
                self.zeile(seite, "Anna").focus()
                seite.keyboard.press("Enter")
                seite.locator("#detail-titel:focus", has_text="Anna").wait_for()
                seite.keyboard.press("Tab")
                self.assertIn(seite.evaluate("document.activeElement.id"), ("fd-name",))

    def test_kalenderliste_erscheint_auch_nach_wechsel_des_eintrags(self):
        # Codex-Review PR #17: Lädt die Liste noch, während zu einem anderen Kalender desselben Zugangs gewechselt
        # wird, zeigt auch die neue Seite die Auswahl, sobald die Liste da ist.
        api = self.api
        api.zustand.speicher.google_verbindung_setzen("standard", "v1")
        api.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", "v1").als_text())
        seite = self.seite(1366)
        gehalten = []
        seite.route("**/api/quellen/google/kalender*", lambda route: gehalten.append(route))
        self.oeffnen(seite, "Mama")
        seite.get_by_text("Lädt die Kalenderliste von Google …").wait_for()
        self.oeffnen(seite, "Familienkalender")
        seite.get_by_text("Lädt die Kalenderliste von Google …").wait_for()
        while not gehalten:
            seite.wait_for_timeout(50)
        self.assertEqual(len(gehalten), 1)  # eine Anfrage je Google-Zugang
        gehalten[0].continue_()
        auswahl = seite.get_by_role("combobox", name="Google-Kalender")
        auswahl.wait_for()
        self.assertEqual(auswahl.input_value(), "familie@group.calendar.google.com")

    def test_google_status_aktualisieren_behaelt_fokus(self):
        seite = self.seite(375, pfad="/#/profil/quellen")
        seite.get_by_role("heading", name="Google Kalender", level=1).wait_for()
        seite.get_by_text("Verbinden …").first.click()
        for _ in range(2):
            seite.get_by_role("button", name="Status aktualisieren").first.click()
            seite.locator("button:focus", has_text="Status aktualisieren").wait_for()  # neu gezeichnet, Fokus bleibt
        self.ohne_waagerechtes_scrollen(seite)
        # Die Seite „MensaMax-Konten“ führt zum Kind, wo Konto und Kennwort stehen.
        seite.evaluate("location.hash = '#/profil/mensamax'")
        seite.locator(".familie-zeile").filter(has_text="Anna").click()
        seite.locator("#detail-titel").filter(has_text="Anna").wait_for()

    def test_anmeldelink_bleibt_beim_aktualisieren(self):
        # Codex-Review PR #7: „Status aktualisieren“ vor dem Öffnen des Links darf ihn nicht entfernen.
        seite = self.seite(375, pfad="/#/profil/quellen")
        seite.get_by_text("Verbinden …").first.click()
        seite.get_by_label("oder Inhalt einfügen").first.fill(json.dumps({"installed": {"client_id": "id", "client_secret": "x"}}))
        seite.get_by_role("button", name="Mit Google verbinden").first.click()
        seite.get_by_role("link", name="Google-Anmeldung öffnen").wait_for()
        for _ in range(2):
            seite.get_by_role("button", name="Status aktualisieren").first.click()
            seite.locator("button:focus", has_text="Status aktualisieren").wait_for()
            self.assertEqual(seite.get_by_role("link", name="Google-Anmeldung öffnen").count(), 1)
        seite.reload()
        seite.get_by_role("link", name="Google-Anmeldung öffnen").wait_for()  # auch nach dem Neuladen
        # Codex-Review PR #7 (nach Runde 4): Die wartende erste Anmeldung lässt sich mit „Trennen“ abbrechen.
        seite.once("dialog", lambda dialog: dialog.accept())
        seite.get_by_role("button", name="Trennen").first.click()
        seite.get_by_role("link", name="Google-Anmeldung öffnen").wait_for(state="detached")
        self.assertTrue(seite.get_by_role("button", name="Trennen").first.is_disabled())

    def test_erste_anmeldung_sofort_abbrechbar(self):
        # Codex-Review PR #7 (8451a43): „Trennen“ gleich nach „Mit Google verbinden“, ohne Statusaktualisierung.
        seite = self.seite(375, pfad="/#/profil/quellen")
        seite.get_by_text("Verbinden …").first.wait_for()
        self.assertTrue(seite.get_by_role("button", name="Trennen").first.is_disabled())
        seite.get_by_text("Verbinden …").first.click()
        seite.get_by_label("oder Inhalt einfügen").first.fill(json.dumps({"installed": {"client_id": "id", "client_secret": "x"}}))
        seite.get_by_role("button", name="Mit Google verbinden").first.click()
        seite.locator("a:focus", has_text="Google-Anmeldung öffnen").wait_for()  # Fokus auf dem Anmeldelink
        self.assertIn("Warte auf die Anmeldung", seite.locator("section:has(#google-titel)").inner_text())
        seite.once("dialog", lambda dialog: dialog.accept())
        seite.get_by_role("button", name="Trennen").first.click()
        seite.get_by_role("link", name="Google-Anmeldung öffnen").wait_for(state="detached")

    def test_kalenderliste_verschwindet_nach_trennen(self):
        # Codex-Review PR #7 (8451a43): Keine Kalender eines getrennten Zugangs mehr zur Auswahl.
        api = self.api
        api.zustand.speicher.google_verbindung_setzen("standard", "v1")
        api.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", "v1").als_text())
        seite = self.seite(1366)
        self.oeffnen(seite, "Mama")
        # Verbunden: die Liste von Google lädt von selbst, Auswahl statt Kennung.
        auswahl = seite.get_by_role("combobox", name="Google-Kalender")
        auswahl.wait_for()
        self.assertEqual(auswahl.input_value(), "mama@example.org")
        self.assertIn("Mama (Hauptkalender)", auswahl.locator("option").all_inner_texts())
        seite.evaluate("location.hash = '#/profil/quellen'")
        seite.once("dialog", lambda dialog: dialog.accept())
        seite.get_by_role("button", name="Trennen").first.click()
        seite.get_by_text("Zugang „standard“: nicht verbunden").wait_for()
        self.zur_liste(seite)
        self.assertIn("Google nicht verbunden", self.zeile(seite, "Mama").inner_text())
        self.oeffnen(seite, "Mama")
        seite.get_by_label("Google-Kalender-ID").wait_for()
        self.assertEqual(seite.get_by_role("combobox", name="Google-Kalender").count(), 0)
        self.assertGreater(seite.get_by_role("link", name="Zu Google Kalender").count(), 0)

    def test_kennwortfeld_am_pc_und_pc_breite_dunkel(self):
        seite = self.seite(1366, "dark")
        self.ohne_waagerechtes_scrollen(seite)
        self.oeffnen(seite, "Anna")
        seite.get_by_label("Kennwort (fehlt)").wait_for()
        feld = seite.locator("#fd-pw")
        feld.fill("erfunden-123")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.locator("#familie-status", has_text="Gespeichert.").wait_for()
        self.assertEqual(feld.input_value(), "")
        # Codex-Review PR #1 (Runde 6): Beschriftung und Zeile der Liste daneben zeigen den neuen Stand sofort.
        seite.get_by_label("Kennwort (gespeichert)").wait_for()
        self.assertIn("Bereit", self.zeile(seite, "Anna").inner_text())
        self.zur_liste(seite)
        self.assertIn("Bereit", self.zeile(seite, "Anna").inner_text())

    def test_speichern_uebernimmt_kennwort_und_andere_felder_zusammen(self):
        # Fund vom 02.01.2027: „Speichern“ meldete „Gespeichert.“ und verwarf das eingegebene Kennwort.
        seite = self.seite(375)
        self.oeffnen(seite, "Anna")
        seite.locator("#fd-name").fill("Annika")
        seite.locator("#fd-pw").fill("erfunden-123")
        muster = "**/api/quellen/mensamax/anna"
        seite.route(muster, lambda r: r.fulfill(status=503, content_type="application/json", body='{"fehler": "Testfehler."}'))
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.locator("main").get_by_text("Testfehler.", exact=False).first.wait_for()
        self.assertEqual(seite.locator("#familie-status", has_text=re.compile("^Gespeichert\\.$")).count(), 0)  # kein falscher Erfolg
        self.assertIn("Annika", [k["name"] for k in self.api.lesen()["kinder"]])
        self.assertEqual(seite.locator("#fd-pw").input_value(), "erfunden-123")  # nicht verloren
        seite.unroute(muster)
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_label("Kennwort (gespeichert)").wait_for()
        self.assertEqual(seite.locator("#fd-pw").input_value(), "")


# ---------------------------------------------------------------- Befunde aus dem Review von PR #7
class ReviewBefunde(FamilieApi):
    """Je Befund ein Test (Lesebetrieb, erfundene Daten für zwei Kinder)."""

    echt = True

    def abruf_speicher(self):
        s = speicher_modul.Speicher(self.ordner.name, familie_roh(), echt=True)
        s.google_verbindung_setzen("standard", "v1")  # wie nach "Mit Google verbinden"
        return s

    def tag(self, keks=None):
        antwort, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-03", keks=keks or self.eltern)
        self.assertEqual(antwort.status, 200, inhalt)
        return json.loads(inhalt)

    def test_lesebetrieb_startet_nur_lokal(self):
        import io
        import os
        from contextlib import redirect_stderr
        from pathlib import Path
        from unittest.mock import patch
        datei = Path(self.ordner.name) / "familie.json"
        datei.write_text(json.dumps(familie_roh()), encoding="utf-8")
        umgebung = {"HOMEBASE_QUELLEN": "echt", "HOMEBASE_DATEN": str(datei), "HOMEBASE_DATENORDNER": self.ordner.name,
                    "HOMEBASE_CODE_ELTERN": test_api.CODES[test_api.ELTERN], "HOMEBASE_CODE_FAMILIE": test_api.CODES[test_api.FAMILIE],
                    "HOMEBASE_HOST": "0.0.0.0"}
        with patch.dict(os.environ, umgebung), redirect_stderr(io.StringIO()) as fehler:
            self.assertEqual(server.main(), 2)
        self.assertIn("nur eine lokale Adresse", fehler.getvalue())
        # Codex-Review PR #7 (8451a43): "::1" bindet der Webserver nicht; nicht anbieten. Andere Fehler beim Start
        # sind kein "Port belegt".
        self.assertNotIn("::1", server.LOKALE_ADRESSEN)
        with patch.dict(os.environ, {**umgebung, "HOMEBASE_HOST": "::1"}), redirect_stderr(io.StringIO()) as fehler:
            self.assertEqual(server.main(), 2)
        self.assertIn("nur eine lokale Adresse", fehler.getvalue())
        import errno
        for fehlerobjekt, erwartet in ((OSError(errno.EADDRINUSE, "belegt"), "schon belegt"),
                                       (OSError(errno.EADDRNOTAVAIL, "nicht verfügbar"), "nicht nutzbar")):
            with patch.dict(os.environ, {**umgebung, "HOMEBASE_HOST": "127.0.0.1"}), redirect_stderr(io.StringIO()) as fehler, \
                    patch.object(server, "erzeugen", side_effect=fehlerobjekt):
                self.assertEqual(server.main(), 2)
            self.assertIn(erwartet, fehler.getvalue())

    def test_pilot_datenordner_nie_im_beispielbetrieb(self):
        # Codex-Review PR #7: Ohne HOMEBASE_QUELLEN=echt darf der Pilot-Datenordner weder geladen noch ins Netz.
        import io
        import os
        from contextlib import redirect_stderr
        from unittest.mock import patch
        self.abruf_speicher()  # Datenordner des Lesebetriebs (wie nach dem ersten Start mit echten Quellen)
        for _ in range(2):
            with self.assertRaisesRegex(daten.DatenFehler, "eigenen Datenordner"):
                speicher_modul.Speicher(self.ordner.name, familie_roh(), echt=False)
        umgebung = {"HOMEBASE_DATENORDNER": self.ordner.name, "HOMEBASE_HOST": "0.0.0.0",
                    "HOMEBASE_CODE_ELTERN": test_api.CODES[test_api.ELTERN], "HOMEBASE_CODE_FAMILIE": test_api.CODES[test_api.FAMILIE]}
        with patch.dict(os.environ, umgebung), redirect_stderr(io.StringIO()) as fehler, \
                patch.object(server, "erzeugen", side_effect=AssertionError("darf nicht starten")):
            os.environ.pop("HOMEBASE_QUELLEN", None)
            os.environ.pop("HOMEBASE_DATEN", None)
            self.assertEqual(server.main(), 2)
        self.assertIn("eigenen Datenordner", fehler.getvalue())
        # Ein neuer, leerer Datenordner für die Beispieldaten funktioniert weiter.
        with tempfile.TemporaryDirectory() as anderer:
            speicher_modul.Speicher(anderer, familie_roh(), echt=False)

    def test_quellwechsel_und_entfernen_ist_sofort_unbekannt(self):
        from homebase.bestellkern import mensamax
        from .test_quellen import MO, ANNA_KONTO, woche, zelle
        s = self.abruf_speicher()
        termine, _ = google_kalender.umwandeln([{"id": "e1", "summary": "Elternabend", "start": {"date": "2026-12-03"},
                                                 "end": {"date": "2026-12-04"}}], "familie", {}, MO, MO + timedelta(13))
        alte_quelle = s.kalender_kennzeichen()["familie"]
        s.kalender_speichern("familie", JETZT, termine, MO, MO + timedelta(13), quelle=alte_quelle)
        anna = mensamax.woche_auswerten(woche(zelle(DONNERSTAG, 1, klassen=("speiseplan-menue", "tdselected"))), MO)
        s.essen_speichern("anna", anna["tage"], anna["guthaben_cent"], JETZT, ANNA_KONTO)
        tag = self.tag()
        self.assertIn("Elternabend", json.dumps(tag))
        self.assertEqual(tag["tag"]["kinder"][0]["essen"]["status"], regeln.BESTELLT)
        self.assertTrue(tag["guthaben"])
        f = self.lesen()
        f["kalender"][0]["google_id"] = "anderer@group.calendar.google.com"
        f["kinder"][0].pop("mensamax")
        self.assertEqual(self.speichern(f)[0].status, 200)
        tag = self.tag()
        self.assertNotIn("Elternabend", json.dumps(tag))
        self.assertEqual(tag["tag"]["kinder"][0]["essen"]["status"], regeln.UNBEKANNT)
        self.assertEqual(tag["guthaben"], [])
        # Ein verspätetes Ergebnis der alten Zuordnung bleibt unsichtbar.
        s.essen_speichern("anna", anna["tage"], anna["guthaben_cent"], JETZT + timedelta(minutes=5), ANNA_KONTO)
        self.assertFalse(s.kalender_speichern("familie", JETZT, termine, MO, MO + timedelta(13), quelle=alte_quelle))
        tag = self.tag()
        self.assertNotIn("Elternabend", json.dumps(tag))
        self.assertEqual(tag["tag"]["kinder"][0]["essen"]["status"], regeln.UNBEKANNT)

    def test_erneut_zugeordnetes_konto_braucht_neuen_abruf(self):
        # Codex-Review PR #7: Konto entfernen und wieder zuordnen darf alte Stände nicht zurückbringen.
        from homebase import abruf
        from homebase.bestellkern import mensamax
        from .test_quellen import MO, ANNA_KONTO, woche, zelle
        s = self.abruf_speicher()
        anna = mensamax.woche_auswerten(woche(zelle(DONNERSTAG, 1, klassen=("speiseplan-menue", "tdselected"))), MO)
        self.assertTrue(s.essen_speichern("anna", anna["tage"], anna["guthaben_cent"], JETZT, ANNA_KONTO))
        self.assertEqual(self.tag()["tag"]["kinder"][0]["essen"]["status"], regeln.BESTELLT)
        vorher = s.mensamax_kennzeichen()  # ein Abruf beginnt mit der alten Zuordnung
        f = self.lesen()
        konto = f["kinder"][0].pop("mensamax")
        self.assertEqual(self.speichern(f)[0].status, 200)
        f = self.lesen()
        f["kinder"][0]["mensamax"] = konto
        self.assertEqual(self.speichern(f)[0].status, 200)
        for _ in range(2):
            tag = self.tag()
            self.assertEqual(tag["tag"]["kinder"][0]["essen"]["status"], regeln.UNBEKANNT)
            self.assertEqual(tag["guthaben"], [])
        # Verspätetes Ergebnis des Abrufs von vor dem Wechsel: nicht gespeichert, nicht als Erfolg gemeldet.
        konten = konfiguration.lesen(s.familie()).mensamax
        meldungen = abruf.mensamax_speichern(s, konten, {"anna": {"wochen": {MO: anna}}}, [MO], JETZT, vorher)
        self.assertTrue(all("nicht gespeichert" in m for m in meldungen if m.startswith("anna")), meldungen)
        self.assertEqual(self.tag()["tag"]["kinder"][0]["essen"]["status"], regeln.UNBEKANNT)
        # Ein neuer Abruf ab der neuen Zuordnung zählt wieder.
        self.assertTrue(s.essen_speichern("anna", anna["tage"], anna["guthaben_cent"], JETZT, s.mensamax_kennzeichen()["anna"]))
        self.assertEqual(self.tag()["tag"]["kinder"][0]["essen"]["status"], regeln.BESTELLT)

    def test_kontowechsel_waehrend_des_abrufs_ordnet_nie_falsch_zu(self):
        # Codex-Review PR #7: Konto A durch B ersetzt, während der Abruf noch die Zuordnung von A kennt.
        from unittest.mock import patch
        from homebase import abruf
        from homebase.bestellkern import mensamax
        from .test_quellen import MO, woche, zelle
        s = self.abruf_speicher()
        veraltet = konfiguration.lesen(s.familie())  # main() hat die Konten vor dem Google-Abruf geladen (Konto A)
        f = self.lesen()
        f["kinder"][0]["mensamax"]["benutzer"] = "anna-neu"  # Konto B
        self.assertEqual(self.speichern(f)[0].status, 200)
        bestellt = mensamax.woche_auswerten(woche(zelle(DONNERSTAG, 1, klassen=("speiseplan-menue", "tdselected"))), MO)
        gelesen = []

        def lesen(konten, geheim, wochen, kanal, nach_woche):
            gelesen.append({k.kind: k.benutzer for k in konten})
            for k in konten:
                for w in wochen:
                    nach_woche(k.kind, w, bestellt)
            return {k.kind: {"wochen": {w: bestellt for w in wochen}} for k in konten}

        with patch.object(mensamax, "lesen", side_effect=lesen):
            abruf.mensamax_abrufen(s, veraltet, None, JETZT, None)
        self.assertEqual(gelesen[0]["anna"], "anna-neu")  # gelesen wird das aktuelle Konto B, nicht A
        self.assertEqual(self.tag()["tag"]["kinder"][0]["essen"]["status"], regeln.BESTELLT)

        # Wechsel genau während des Lesens: nichts wird gespeichert, der Stand bleibt beim neuen Konto unbekannt.
        def lesen_und_wechseln(konten, geheim, wochen, kanal, nach_woche):
            neu = self.lesen()
            alt = neu["kinder"][0]["mensamax"]["benutzer"]
            neu["kinder"][0]["mensamax"]["benutzer"] = "anna-dritt" if alt != "anna-dritt" else "anna-viert"
            self.assertEqual(self.speichern(neu)[0].status, 200)
            return lesen(konten, geheim, wochen, kanal, nach_woche)

        for _ in range(2):
            with patch.object(mensamax, "lesen", side_effect=lesen_und_wechseln):
                meldungen = abruf.mensamax_abrufen(s, veraltet, None, JETZT, None)
            self.assertTrue(all("nicht gespeichert" in m for m in meldungen if m.startswith("anna")), meldungen)
            self.assertEqual(self.tag()["tag"]["kinder"][0]["essen"]["status"], regeln.UNBEKANNT)

    def test_widerruf_loescht_alle_zugaenge_ausser_bei_laufendem_abruf(self):
        import io
        from contextlib import redirect_stdout
        from pathlib import Path
        from homebase import abruf, einrichten
        for name in ("mensamax/p1/kita/anna-test", "mensamax/alt/kita/frueher", "google/standard", "google/frueher"):
            self.bereich.schreiben(name, "erfunden")
        s = self.abruf_speicher()
        s.protokollieren("google", "familie", True, "1 Termine", JETZT)
        with abruf.allein(Path(self.ordner.name)):
            with self.assertRaises(abruf.AbrufFehler):
                einrichten.widerrufen(self.bereich, s, Path(self.ordner.name))
        self.assertEqual(len(self.ablage.werte), 4)  # nichts gelöscht, solange ein Abruf läuft
        with redirect_stdout(io.StringIO()):
            einrichten.widerrufen(self.bereich, s, Path(self.ordner.name))
        self.assertEqual(self.ablage.werte, {})
        self.assertEqual(s.protokoll(), [])

    def test_trennen_macht_wartende_anmeldung_ungueltig(self):
        client = json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}})
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": client}, keks=self.eltern)
        self.assertEqual(antwort.status, 200)
        self.assertEqual(self.anfrage("DELETE", "/api/quellen/google/standard", keks=self.eltern)[0].status, 200)
        werte = urllib.parse.parse_qs(urllib.parse.urlsplit(json.loads(inhalt)["adresse"]).query)
        ziel = werte["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": "guter-code", "state": werte["state"][0]})
        urllib.request.urlopen(ziel, timeout=5).read()
        time.sleep(0.5)  # Hintergrundvorgang hätte jetzt gespeichert
        self.assertIsNone(self.bereich.lesen("google/standard"))
        self.assertEqual(self.lesen()["google"][0]["status"], "fehlt")

    def test_widerruf_verwirft_wartende_anmeldung(self):
        # Codex-Review PR #7: "einrichten loeschen" (anderer Prozess) während einer wartenden Google-Anmeldung.
        import io
        from contextlib import redirect_stdout
        from pathlib import Path
        from homebase import einrichten
        client = json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}})
        antwort, inhalt = self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": client}, keks=self.eltern)
        self.assertEqual(antwort.status, 200)
        with redirect_stdout(io.StringIO()):
            einrichten.widerrufen(self.bereich, self.abruf_speicher(), Path(self.ordner.name))
        werte = urllib.parse.parse_qs(urllib.parse.urlsplit(json.loads(inhalt)["adresse"]).query)
        ziel = werte["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": "guter-code", "state": werte["state"][0]})
        urllib.request.urlopen(ziel, timeout=5).read()
        for _ in range(50):
            g = self.lesen()["google"][0]
            if g["verbindung"] != "wartet":
                break
            time.sleep(0.05)
        self.assertIsNone(self.bereich.lesen("google/standard"))
        self.assertEqual((g["status"], g["verbindung"]), ("fehlt", "fehler"))
        self.assertIn("Anmeldung verworfen", g["meldung"])

    def test_trennen_oder_neu_verbinden_macht_termine_sofort_unbekannt(self):
        # Codex-Review PR #7: Abrufstand gilt nur für die Verbindung, mit der er gelesen wurde.
        from .test_quellen import MO
        s = self.abruf_speicher()
        quelle = s.kalender_kennzeichen()["familie"]  # Verbindung v1
        termine, _ = google_kalender.umwandeln([{"id": "e1", "summary": "Elternabend", "start": {"date": "2026-12-03"},
                                                 "end": {"date": "2026-12-04"}}], "familie", {}, MO, MO + timedelta(13))
        self.assertTrue(s.kalender_speichern("familie", JETZT, termine, MO, MO + timedelta(13), quelle=quelle))
        self.assertIn("Elternabend", json.dumps(self.tag()))
        self.bereich.schreiben("google/standard", "erfunden")
        self.assertEqual(self.anfrage("DELETE", "/api/quellen/google/standard", keks=self.eltern)[0].status, 200)
        self.assertNotIn("Elternabend", json.dumps(self.tag()))
        # Neue Verbindung unter demselben Namen: der alte Stand und verspätete Ergebnisse der alten bleiben unsichtbar.
        s.google_verbindung_setzen("standard", "v2")
        self.assertFalse(s.kalender_speichern("familie", JETZT, termine, MO, MO + timedelta(13), quelle=quelle))
        self.assertNotIn("Elternabend", json.dumps(self.tag()))
        self.assertTrue(s.kalender_speichern("familie", JETZT, termine, MO, MO + timedelta(13),
                                             quelle=s.kalender_kennzeichen()["familie"]))  # jetzt v2
        self.assertIn("Elternabend", json.dumps(self.tag()))

    def test_zugang_zu_anderer_datenbank_heisst_neu_verbinden(self):
        # Claude-Review PR #7 (Runde 1): nicht "verbunden" anzeigen, wenn der Abruf ihn nie nutzen würde.
        s = self.abruf_speicher()  # Verbindung "v1" in dieser Datenbank
        for verbindung, erwartet in (("", "neu_verbinden"), ("alt", "neu_verbinden"), ("v1", "verbunden")):
            with self.subTest(verbindung=verbindung):
                self.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "x", verbindung).als_text())
                self.assertEqual(self.lesen()["google"][0]["status"], erwartet)
        self.bereich.schreiben("google/standard", "kaputt")
        self.assertEqual(self.lesen()["google"][0]["status"], "neu_verbinden")
        s.google_verbindung_setzen("standard", None)
        self.assertEqual(self.anfrage("DELETE", "/api/quellen/google/standard", keks=self.eltern)[0].status, 200)
        self.assertEqual(self.lesen()["google"][0]["status"], "fehlt")

    def test_ablagefehler_lassen_nichts_haengen(self):
        # Claude-Review PR #7 (Schleife, Runde 1): Fehler beim Speichern ergeben eine Meldung, nie dauerhaft „wartet“.
        from unittest.mock import patch
        client = json.dumps({"installed": {"client_id": "id", "client_secret": "geheim"}})
        for fehler in (geheim.GeheimFehler("Windows-Anmeldespeicher nicht änderbar; Zugang nicht gespeichert."),
                       OSError("unerwartet")):
            with self.subTest(fehler=type(fehler).__name__), patch.object(self.ablage, "schreiben", side_effect=fehler):
                antwort, inhalt = self.anfrage("POST", "/api/quellen/google/verbinden", {"konto": "standard", "client": client},
                                               keks=self.eltern)
                self.assertEqual(antwort.status, 200, inhalt)
                werte = urllib.parse.parse_qs(urllib.parse.urlsplit(json.loads(inhalt)["adresse"]).query)
                ziel = werte["redirect_uri"][0] + "?" + urllib.parse.urlencode({"code": "guter-code", "state": werte["state"][0]})
                urllib.request.urlopen(ziel, timeout=5).read()
                for _ in range(50):
                    g = self.lesen()["google"][0]
                    if g["verbindung"] != "wartet":
                        break
                    time.sleep(0.05)
                self.assertEqual((g["status"], g["verbindung"]), ("fehlt", "fehler"))
                self.assertIn("nicht gespeichert", g["meldung"])
                if isinstance(fehler, geheim.GeheimFehler):  # die Ablagen melden Schreibfehler als GeheimFehler
                    antwort, inhalt = self.anfrage("PUT", "/api/quellen/mensamax/anna",
                                                   {"kennwort": "erfunden-123", "konto": ANNA}, keks=self.eltern)
                    self.assertEqual(antwort.status, 409)
                    self.assertIn("nicht gespeichert", json.loads(inhalt)["fehler"])
        self.assertEqual(self.ablage.werte, {})

    def test_loeschfehler_beim_trennen_ergeben_eine_meldung(self):
        # Claude-Review PR #7 (Schleife, Runde 2): Ablagefehler beim Trennen nie als Abbruch ohne Antwort.
        from unittest.mock import patch
        self.abruf_speicher()  # Verbindung "v1" in dieser Datenbank
        zugang = google_kalender.Zugang("id", "geheim", "x", "v1").als_text()
        self.bereich.schreiben("google/standard", zugang)
        self.bereich.schreiben(ANNA_KONTO, "erfunden")
        vorher = dict(self.ablage.werte)
        fehler = geheim.GeheimFehler("Windows-Anmeldespeicher nicht änderbar; Zugang nicht gelöscht.")
        with patch.object(self.ablage, "loeschen", side_effect=fehler):
            for pfad in ("/api/quellen/google/standard", "/api/quellen/mensamax/anna"):
                with self.subTest(pfad=pfad):
                    antwort, inhalt = self.anfrage("DELETE", pfad, keks=self.eltern)
                    self.assertEqual(antwort.status, 409, inhalt)
                    self.assertIn("nicht gelöscht", json.loads(inhalt)["fehler"])
        self.assertEqual(self.ablage.werte, vorher)
        self.assertEqual(self.lesen()["google"][0]["status"], "verbunden")  # Verbindung bleibt gültig
        self.assertEqual(self.anfrage("DELETE", "/api/quellen/google/standard", keks=self.eltern)[0].status, 200)
        self.assertEqual(self.lesen()["google"][0]["status"], "fehlt")

    def test_geaenderte_gastadressen_machen_den_stand_unbekannt(self):
        # Codex-Review PR #7 (8451a43): Gespeicherte Termine enthalten die Zuordnung der Gäste.
        from .test_quellen import MO
        s = self.abruf_speicher()
        kennzeichen = s.kalender_kennzeichen()
        roh = [{"id": "e1", "summary": "Schwimmkurs", "start": {"dateTime": "2026-12-03T10:00:00+01:00"},
                "end": {"dateTime": "2026-12-03T11:00:00+01:00"}, "attendees": [{"email": "kind@example.org"}]}]
        f = self.lesen()
        f["kinder"][0]["emails"] = ["kind@example.org"]
        f["kinder"][1]["emails"] = []
        self.assertEqual(self.speichern(f)[0].status, 200)
        quelle = s.kalender_kennzeichen()["familie"]
        self.assertNotEqual(quelle, kennzeichen["familie"])  # neue Zuordnung, neues Kennzeichen
        termine, _ = google_kalender.umwandeln(roh, "familie", konfiguration.lesen(s.familie()).emails, MO, MO + timedelta(13))
        self.assertEqual(termine[0]["teilnehmer"], ["anna"])
        self.assertTrue(s.kalender_speichern("familie", JETZT, termine, MO, MO + timedelta(13), quelle=quelle))
        self.assertIn("Schwimmkurs", json.dumps(self.tag()))
        f = self.lesen()
        f["kinder"][0]["emails"], f["kinder"][1]["emails"] = [], ["kind@example.org"]  # Adresse gehört jetzt Ben
        self.assertEqual(self.speichern(f)[0].status, 200)
        tag = self.tag()
        self.assertNotIn("Schwimmkurs", json.dumps(tag))  # nicht mehr bei Anna, bis zum nächsten Abruf unbekannt
        self.assertEqual(next(k for k in tag["tag"]["kalender"] if k["id"] == "familie")["stand"], "unbekannt")
        # Ein Abruf, der noch mit der alten Zuordnung begonnen hat, speichert nichts.
        self.assertFalse(s.kalender_speichern("familie", JETZT, termine, MO, MO + timedelta(13), quelle=quelle))

    def test_loeschfrist_auch_ohne_weitere_abrufe(self):
        # Codex-Review PR #7 (8451a43): Die Webansicht liefert nach einem Jahr keine alten Stände mehr.
        from .test_quellen import MO, woche, zelle
        from homebase.bestellkern import mensamax
        s = self.abruf_speicher()
        alt = JETZT - timedelta(days=366)
        termine, _ = google_kalender.umwandeln([{"id": "e1", "summary": "Alter Termin", "start": {"date": "2026-12-03"},
                                                 "end": {"date": "2026-12-04"}}], "familie", {}, MO, MO + timedelta(13))
        self.assertTrue(s.kalender_speichern("familie", alt, termine, MO, MO + timedelta(13), quelle=s.kalender_kennzeichen()["familie"]))
        anna = mensamax.woche_auswerten(woche(zelle(DONNERSTAG, 1, klassen=("speiseplan-menue", "tdselected"))), MO)
        self.assertTrue(s.essen_speichern("anna", anna["tage"], anna["guthaben_cent"], alt, ANNA_KONTO))
        for _ in range(2):
            tag = self.tag()
            self.assertNotIn("Alter Termin", json.dumps(tag))
            self.assertEqual(tag["guthaben"], [])
        with speicher_modul.closing(speicher_modul.sqlite3.connect(s.pfad)) as db:
            self.assertEqual([db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                              for t in ("abruf_kalender", "abruf_essen", "abruf_guthaben")], [0, 0, 0])

    def test_kalenderliste_nur_mit_verbindung_dieser_datenbank(self):
        # Codex-Review PR #7 (nach Runde 4): Der Anmeldespeicher ist für alle Datenordner gemeinsam.
        self.abruf_speicher()  # Verbindung "v1" in dieser Datenbank
        for verbindung in ("", "andere-datenbank"):
            with self.subTest(verbindung=verbindung):
                self.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "x", verbindung).als_text())
                antwort, inhalt = self.anfrage("GET", "/api/quellen/google/kalender", keks=self.eltern)
                self.assertEqual(antwort.status, 409, inhalt)
                self.assertIn("neu verbinden", json.loads(inhalt)["fehler"])
                self.assertNotIn("Mama", inhalt.decode() if isinstance(inhalt, bytes) else inhalt)
        self.assertEqual(self.sim.anfragen, [])  # Google wurde gar nicht gefragt
        self.bereich.schreiben("google/standard", google_kalender.Zugang("id", "geheim", "erneuern", "v1").als_text())
        antwort, inhalt = self.anfrage("GET", "/api/quellen/google/kalender", keks=self.eltern)
        self.assertEqual(antwort.status, 200, inhalt)
        # Codex-Review PR #1: Liste und Status tragen dieselbe abgeleitete Kennung der Verbindung, nie die Verbindung selbst.
        kennung = json.loads(inhalt)["kennung"]
        self.assertEqual(kennung, server.verbindungs_kennung("v1"))
        self.assertNotEqual(kennung, "v1")
        self.assertEqual(self.lesen()["google"][0]["kennung"], kennung)
        self.zustand.speicher.google_verbindung_setzen("standard", "v2")
        self.assertNotEqual(self.lesen()["google"][0]["kennung"], kennung)

    def test_neu_verbinden_zwischen_pruefung_und_schreiben_speichert_nichts(self):
        # Codex-Review PR #1 (Runde 4): Die Verbindung wird in derselben Transaktion geprüft, in der geschrieben wird.
        from unittest.mock import patch
        self.abruf_speicher()  # Verbindung "v1"
        f = self.lesen()
        f["kalender"][0].update(google_id="neu@example.org", google_konto="standard")
        original = server.familie_modul.wirkung

        def neu_verbinden_dazwischen(*argumente):
            self.zustand.speicher.google_verbindung_setzen("standard", "v2")  # anderes Konto, nach der Eingabeprüfung
            return original(*argumente)

        with patch.object(server.familie_modul, "wirkung", neu_verbinden_dazwischen):
            antwort, inhalt = self.speichern(f, google_verbindungen={"standard": server.verbindungs_kennung("v1")})
        self.assertEqual(antwort.status, 409, inhalt)
        self.assertTrue(json.loads(inhalt)["google_neu"])
        self.assertNotIn("neu@example.org", {k.get("google_id") for k in self.lesen()["kalender"]})
        # Gegenprobe: Mit der Kennung der aktuellen Verbindung wird gespeichert.
        f = self.lesen()
        f["kalender"][0].update(google_id="neu@example.org", google_konto="standard")
        antwort, inhalt = self.speichern(f, google_verbindungen={"standard": server.verbindungs_kennung("v2")})
        self.assertEqual(antwort.status, 200, inhalt)
        self.assertIn("neu@example.org", {k.get("google_id") for k in self.lesen()["kalender"]})

    def test_widerruf_waehrend_der_kennworteingabe_speichert_nichts(self):
        # Codex-Review PR #7 (nach Runde 4): Der Widerruf überholt eine bereits laufende Kennwortspeicherung.
        import io
        from contextlib import redirect_stdout
        from pathlib import Path
        from unittest.mock import patch
        from homebase import einrichten
        original = server.Anfrage._koerper

        def widerruf_dazwischen(anfrage):
            with redirect_stdout(io.StringIO()):
                einrichten.widerrufen(self.bereich, self.abruf_speicher(), Path(self.ordner.name))
            return original(anfrage)

        with patch.object(server.Anfrage, "_koerper", widerruf_dazwischen):
            antwort, inhalt = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "erfunden-123", "konto": ANNA},
                                           keks=self.eltern)
        self.assertEqual(antwort.status, 409, inhalt)
        self.assertIn("widerrufen", json.loads(inhalt)["fehler"])
        self.assertEqual(self.ablage.werte, {})
        # Eine neue Eingabe nach dem Widerruf ist eine neue Einrichtung und wird gespeichert.
        antwort, _ = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "erfunden-123", "konto": ANNA}, keks=self.eltern)
        self.assertEqual(antwort.status, 200)
        self.assertEqual(self.bereich.lesen(ANNA_KONTO), "erfunden-123")

    def test_kennwort_nur_fuer_das_angezeigte_konto(self):
        f = self.lesen()
        alt = dict(f["kinder"][0]["mensamax"])
        f["kinder"][0]["mensamax"]["benutzer"] = "anna-neu"  # zweiter Tab ändert das Konto
        self.assertEqual(self.speichern(f)[0].status, 200)
        antwort, inhalt = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "erfunden-123", "konto": alt}, keks=self.eltern)
        self.assertEqual(antwort.status, 409)
        self.assertEqual(self.ablage.werte, {})
        antwort, _ = self.anfrage("PUT", "/api/quellen/mensamax/anna", {"kennwort": "erfunden-123"}, keks=self.eltern)
        self.assertEqual(antwort.status, 409)

    def test_entfernter_kalender_und_alte_termine_werden_geloescht(self):
        from .test_quellen import MO
        s = self.abruf_speicher()
        eintrag = [{"id": "gx", "kalender": "mama-privat", "titel": "Alt", "datum": "2026-12-03", "ganztaegig": True,
                    "teilnehmer": [], "vertraulich": False}]
        kennzeichen = s.kalender_kennzeichen()  # Quellen, mit denen ein laufender Abruf begonnen hat
        s.kalender_speichern("mama-privat", JETZT, eintrag, MO, MO + timedelta(13), quelle=kennzeichen["mama-privat"])
        s.kalender_speichern("familie", JETZT - timedelta(days=400), [], MO, MO, quelle=kennzeichen["familie"])
        s.kalender_speichern("familie", JETZT, fehler="Google nicht erreichbar.", quelle=kennzeichen["familie"])
        s.aufraeumen(JETZT)  # Familienkalender: seit über einem Jahr nur noch Fehler
        with speicher_modul.closing(speicher_modul.sqlite3.connect(s.pfad)) as db:
            self.assertEqual(sorted(z[0] for z in db.execute("SELECT id FROM abruf_kalender")), ["mama-privat"])
        f = self.lesen()
        f["kalender"] = [k for k in f["kalender"] if k["id"] != "mama-privat"]
        self.assertEqual(self.speichern(f)[0].status, 200)
        with speicher_modul.closing(speicher_modul.sqlite3.connect(s.pfad)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM abruf_kalender").fetchone()[0], 0)
        # Codex-Review PR #7: Ein danach eintreffendes Ergebnis des laufenden Abrufs schreibt die Termine nicht zurück.
        self.assertFalse(s.kalender_speichern("mama-privat", JETZT, eintrag, MO, MO + timedelta(13), quelle=kennzeichen["mama-privat"]))
        with speicher_modul.closing(speicher_modul.sqlite3.connect(s.pfad)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM abruf_kalender").fetchone()[0], 0)


class VorlagenSpeichern(unittest.TestCase):
    """Die ausgelieferte Vorlage und die Beispieldaten lassen sich unverändert speichern (Kalender "omi-opa"
    heißt wie die Person "omi-opa")."""

    def test_unveraendert_speichern(self):
        from pathlib import Path
        for datei, echt in ((Path(daten.__file__).parent / "beispieldaten" / "familie-vorlage.json", True),
                            (daten.STANDARD_DATEI, False)):
            with self.subTest(datei=datei.name), tempfile.TemporaryDirectory() as ordner:
                s = speicher_modul.Speicher(ordner, daten.roh_laden(datei), echt=echt)
                f = s.familie()
                neu = familie.eingabe_pruefen({k: f[k] for k in ("personen", "kinder", "kalender")}, f)
                self.assertEqual([k["id"] for k in neu["kalender"]], [k["id"] for k in f["kalender"]])
                s.familie_speichern(neu, f["stand"])


class AbgesagteEinladung(unittest.TestCase):
    def test_absage_im_eigenen_kalender_ohne_hinterlegte_adresse(self):
        # Codex-Review PR #7 (nach Runde 4): Google markiert die Besitzerin auf ihrer Kopie mit "self".
        roh_termine = [
            {"id": "a", "summary": "Elternabend", "start": {"dateTime": "2026-12-03T14:45:00+01:00"},
             "end": {"dateTime": "2026-12-03T16:00:00+01:00"},
             "attendees": [{"email": "unbekannt@example.org", "self": True, "responseStatus": "declined"}]},
            {"id": "b", "summary": "Sport", "start": {"dateTime": "2026-12-03T14:45:00+01:00"},
             "end": {"dateTime": "2026-12-03T16:00:00+01:00"},
             "attendees": [{"email": "unbekannt@example.org", "self": True, "responseStatus": "accepted"}]}]
        termine, _ = google_kalender.umwandeln(roh_termine, "mama-privat", {}, date(2026, 11, 30), date(2026, 12, 13), "mama")
        roh = roh_mit(kalender=[{"id": "mama-privat", "name": "Kalender Mama", "art": "persoenlich", "person": "mama",
                                 "abgerufen": "2026-12-03T06:55:00", "abgedeckt_von": "2026-11-30", "abgedeckt_bis": "2026-12-13"}],
                      termine=termine)
        d = daten.pruefen(roh)
        abgesagt, zugesagt = d["termine"]
        self.assertEqual(regeln.termin_personen(d, abgesagt), [])
        self.assertEqual(regeln.termin_personen(d, zugesagt), ["mama"])
        # Ohne "self" bleibt eine unbekannte Absage ohne Wirkung auf die Zuordnung (wie bisher).
        ohne_self = [dict(roh_termine[0], attendees=[{"email": "unbekannt@example.org", "responseStatus": "declined"}])]
        termine, _ = google_kalender.umwandeln(ohne_self, "mama-privat", {}, date(2026, 11, 30), date(2026, 12, 13), "mama")
        self.assertEqual((termine[0]["teilnehmer"], termine[0]["abgesagt"]), ([], []))
        # Der Abruf übergibt die Person des Kalenders.
        self.assertEqual({k.id: k.person for k in konfiguration.lesen(familie_roh()).kalender},
                         {"familie": None, "mama-privat": "mama"})

    def test_absage_im_eigenen_kalender_bindet_nicht(self):
        termine, _ = google_kalender.umwandeln([
            {"id": "a", "summary": "Elternabend", "start": {"dateTime": "2026-12-03T14:45:00+01:00"},
             "end": {"dateTime": "2026-12-03T16:00:00+01:00"}, "attendees": [{"email": "mama@example.org", "responseStatus": "declined"}]},
            {"id": "b", "summary": "Zahnarzt", "start": {"dateTime": "2026-12-03T14:45:00+01:00"},
             "end": {"dateTime": "2026-12-03T16:00:00+01:00"}}],
            "mama-privat", {"mama@example.org": "mama"}, date(2026, 11, 30), date(2026, 12, 13))
        roh = roh_mit(kalender=[{"id": "mama-privat", "name": "Kalender Mama", "art": "persoenlich", "person": "mama",
                                 "abgerufen": "2026-12-03T06:55:00", "abgedeckt_von": "2026-11-30", "abgedeckt_bis": "2026-12-13"}],
                      termine=termine)
        d = daten.pruefen(roh)
        abgesagt, ohne_gaeste = d["termine"]
        self.assertEqual(regeln.termin_personen(d, abgesagt), [])
        self.assertEqual(regeln.termin_personen(d, ohne_gaeste), ["mama"])  # Ersatzzuordnung bleibt
        # Mama holt beide Kinder um 15:00 ab: nur der Zahnarzttermin macht die Abholung offen.
        for kind in ("anna", "ben"):
            plan = regeln.gueltiger_plan(d, kind, DONNERSTAG)
            self.assertEqual(plan.abholung_offen_wegen["art"] if plan.abholung_offen_wegen else None, "termin")
        roh["termine"] = [termine[0]]
        d = daten.pruefen(roh)
        for kind in ("anna", "ben"):
            self.assertIsNone(regeln.gueltiger_plan(d, kind, DONNERSTAG).abholung_offen_wegen)
