"""API-Tests: Anmeldung (A5), Datenumfang des Familienbildschirms (A4) und Rechte der Eltern (E1)."""

import http.client
import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from unittest.mock import patch

from homebase import daten, server, zugang
from homebase.ansicht import ELTERN, FAMILIE

CODES = {ELTERN: "test-eltern-0001", FAMILIE: "test-familie-0001"}
def alle_schluessel(wert):
    if isinstance(wert, dict):
        for schluessel, inhalt in wert.items():
            yield schluessel
            yield from alle_schluessel(inhalt)
    elif isinstance(wert, list):
        for inhalt in wert:
            yield from alle_schluessel(inhalt)


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.daten = daten.laden()
        self.zustand = server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"])
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def anfrage(self, methode, pfad, koerper=None, keks=None, kopf=None):
        verbindung = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        kopfzeilen = dict(kopf or {})
        if keks:
            kopfzeilen["Cookie"] = f"{server.COOKIE}={keks}"
        roh = None
        if koerper is not None:
            roh = json.dumps(koerper).encode()
            kopfzeilen.setdefault("Content-Type", "application/json")
        verbindung.request(methode, pfad, body=roh, headers=kopfzeilen)
        antwort = verbindung.getresponse()
        inhalt = antwort.read().decode("utf-8")
        verbindung.close()
        return antwort, inhalt

    def anmelden(self, rolle):
        antwort, _ = self.anfrage("POST", "/api/anmelden", {"code": CODES[rolle]})
        self.assertEqual(antwort.status, 200)
        keks = antwort.getheader("Set-Cookie")
        self.assertIn("HttpOnly", keks)
        self.assertIn("SameSite=Strict", keks)
        return keks.split(";")[0].split("=", 1)[1]


class PersoenlicheZugaenge(ServerTest):
    PERSONEN_CODES = {"mama": "demo-persoenlich-mama", "papa": "demo-persoenlich-papa"}

    def setUp(self):
        super().setUp()
        self.ordner = self.enterContext(tempfile.TemporaryDirectory())
        self.roh = daten.roh_laden()
        self.roh["ausnahmen"].append({
            "id": "test-vertretung", "art": "zustaendigkeit", "kind": "jonas", "datum": "2026-11-30", "holt": "papa",
        })
        self.aktiviere(self.PERSONEN_CODES)

    def aktiviere(self, codes=None):
        self.zustand = server.Zustand(daten.pruefen(self.roh), dict(CODES), self.daten["demo_jetzt"], self.ordner,
                                      iterationen=1000, basis_roh=self.roh, personen_codes=codes)
        self.server.RequestHandlerClass.zustand = self.zustand

    def persoenlich_anmelden(self, code, person):
        antwort, inhalt = self.anfrage("POST", "/api/anmelden", {"code": code, "person": "fremde-auswahl"})
        self.assertEqual(antwort.status, 200, inhalt)
        self.assertEqual(json.loads(inhalt)["person"]["id"], person)
        return antwort.getheader("Set-Cookie").split(";")[0].split("=", 1)[1]

    def test_datumsmarken_gehoeren_zum_angemeldeten_elternteil(self):
        pfad = "/api/persoenliche-aenderungen?datum=2026-11-30&tage=14&person=mama"
        self.assertEqual(self.anfrage("GET", pfad)[0].status, 401)
        self.assertEqual(self.anfrage("GET", pfad, keks=self.anmelden(FAMILIE))[0].status, 403)
        for kalender in self.zustand.daten["kalender"].values():
            kalender["abgerufen"] = self.zustand.jetzt()
        for person, tage in (
            ("mama", ["2026-11-30", "2026-12-02", "2026-12-03", "2026-12-04"]),
            ("papa", ["2026-11-30", "2026-12-02", "2026-12-04"]),
        ):
            with self.subTest(person=person):
                keks = self.persoenlich_anmelden(self.PERSONEN_CODES[person], person)
                antwort, inhalt = self.anfrage("GET", pfad, keks=keks)
                self.assertEqual(antwort.status, 200)
                self.assertEqual(json.loads(inhalt), {"tage": tage, "unklar": []})
        for parameter in ("datum=2026-11-30&tage=43", "datum=2035-12-31&tage=2", "datum=2026-11-30&tage=0"):
            self.assertEqual(self.anfrage("GET", f"/api/persoenliche-aenderungen?{parameter}", keks=keks)[0].status, 400)

    def test_datumsmarken_melden_unklaren_kalenderstand_getrennt_von_aenderungen(self):
        keks = self.persoenlich_anmelden(self.PERSONEN_CODES["mama"], "mama")
        for kalender in self.zustand.daten["kalender"].values():
            kalender["abgerufen"] = self.zustand.jetzt()
        privat = self.zustand.daten["kalender"]["mama-privat"]

        def marken(tag, anzahl=1):
            antwort, inhalt = self.anfrage("GET", f"/api/persoenliche-aenderungen?datum={tag}&tage={anzahl}", keks=keks)
            self.assertEqual(antwort.status, 200)
            return json.loads(inhalt)

        self.assertEqual(marken("2026-12-03"), {"tage": ["2026-12-03"], "unklar": []})
        privat["abruf_fehler"] = True
        self.assertEqual(marken("2026-12-02", 2), {"tage": ["2026-12-02"], "unklar": ["2026-12-02", "2026-12-03"]})
        privat["abruf_fehler"] = False
        privat["unklare_wochen"] = [date(2026, 11, 30)]
        self.assertEqual(marken("2026-12-03"), {"tage": [], "unklar": ["2026-12-03"]})
        privat["unklare_wochen"] = []
        privat["abgerufen"] -= timedelta(days=1)
        self.assertEqual(marken("2026-12-03")["unklar"], ["2026-12-03"])
        self.assertEqual(marken("2026-12-14"), {"tage": [], "unklar": ["2026-12-14"]})

    def test_umstellung_bleibt_nach_neustart_aktiv(self):
        self.aktiviere()
        self.assertEqual(set(zugang.laden(self.ordner)), {"person:mama", "person:papa"})
        self.assertEqual(self.anfrage("POST", "/api/anmelden", {"code": CODES[ELTERN]})[0].status, 401)
        self.persoenlich_anmelden(self.PERSONEN_CODES["papa"], "papa")
        self.anmelden(FAMILIE)

    def test_unvollstaendige_einrichtung_ueberschreibt_nichts(self):
        ordner = self.enterContext(tempfile.TemporaryDirectory())
        with self.assertRaises(zugang.ZugangFehler):
            server.Zustand(self.daten, dict(CODES), self.daten["demo_jetzt"], ordner,
                           personen_codes={"mama": self.PERSONEN_CODES["mama"]})
        self.assertEqual(zugang.laden(ordner), {})

    def test_eigene_aufgaben_und_gemeinsamer_plan(self):
        for person, erwartet in (("mama", "Papa holt ab"), ("papa", "Du holst ab")):
            with self.subTest(person=person):
                keks = self.persoenlich_anmelden(self.PERSONEN_CODES[person], person)
                antwort, inhalt = self.anfrage("GET", "/api/tag?person=fremd", keks=keks)
                self.assertEqual(antwort.status, 200)
                tag = json.loads(inhalt)["tag"]
                self.assertTrue(any(a["kind"] == "Jonas" and a["text"] == erwartet for a in tag["meine_aufgaben"]))
                self.assertEqual(next(k for k in tag["kinder"] if k["id"] == "jonas")["abholen"]["person"], "Papa")
                self.assertEqual(self.anfrage("GET", "/api/planung", keks=keks)[0].status, 200)

    def test_neutraler_konflikt_und_leserechte(self):
        pfade = ("/api/tag?datum=2026-12-03", "/api/woche")
        for person in ("mama", "papa", FAMILIE):
            keks = self.anmelden(FAMILIE) if person == FAMILIE else self.persoenlich_anmelden(self.PERSONEN_CODES[person], person)
            for pfad in pfade:
                with self.subTest(person=person, pfad=pfad):
                    antwort, inhalt = self.anfrage("GET", pfad, keks=keks)
                    self.assertEqual(antwort.status, 200)
                    self.assertIn("Abholung offen", inhalt)
                    self.assertEqual("Zahnarzt Praxis Beispiel" in inhalt, person == "mama")
                    if person == FAMILIE:
                        self.assertNotIn("meine_aufgaben", inhalt)
            if person == "papa":
                termin = next(t for t in self.zustand.daten["termine"] if t["titel"] == "Zahnarzt Praxis Beispiel")
                self.assertEqual(self.anfrage("POST", f"/api/termine/{termin['id']}/vorschau", {}, keks=keks)[0].status, 404)
            if person == FAMILIE:  # Küchentablet legt Ausnahmen an wie Eltern; hier scheitert nur die leere Eingabe
                self.assertEqual(self.anfrage("POST", "/api/ausnahmen", {}, keks=keks)[0].status, 400)
                termin = next(t for t in self.zustand.daten["termine"] if t["titel"] == "Zahnarzt Praxis Beispiel")
                self.assertEqual(self.anfrage("POST", f"/api/termine/{termin['id']}/vorschau", {}, keks=keks)[0].status, 404)

    def test_privater_abwesenheitsgrund_ist_nur_im_eigenen_konto_sichtbar(self):
        z = self.zustand
        faelle = (
            ("2026-12-09", "papa", {"mila", "jonas"}, "laenger_arbeiten", None,
             "Papa arbeitet länger 13:30–16:30", "Papa nicht verfügbar 13:30–16:30"),
            ("2026-12-10", "mama", {"jonas"}, "nicht_verfuegbar", "Privater Grund (erfunden)",
             "Mama: Privater Grund (erfunden) 13:30–16:30", "Mama nicht verfügbar 13:30–16:30"),
        )
        sitzungen = {person: self.persoenlich_anmelden(code, person) for person, code in self.PERSONEN_CODES.items()}
        sitzungen[FAMILIE] = self.anmelden(FAMILIE)
        for tag, betroffen, kinder, art, notiz, privat, neutral in faelle:
            _, _, z.daten = z.speicher.ausnahme_anlegen(
                {"datum": tag, "person": betroffen, "art": art, "notiz": notiz, "von": "13:30", "bis": "16:30"},
                f"abwesenheit-{tag}", z.jetzt(),
            )
            for person, keks in sitzungen.items():
                with self.subTest(tag=tag, person=person):
                    antwort, inhalt = self.anfrage("GET", f"/api/tag?datum={tag}", keks=keks)
                    self.assertEqual(antwort.status, 200)
                    hinweise = json.loads(inhalt)["tag"]["hinweise"]
                    details = {h["kind"]: h["detail"] for h in hinweise if h["art"] == "abholung_offen"}
                    erwartet = privat if person == betroffen else neutral
                    self.assertEqual(details, {kind: erwartet for kind in kinder})
                    if person != betroffen:
                        self.assertNotIn(privat, inhalt)

    def test_planung_schuetzt_private_abwesenheiten_beim_lesen_und_speichern(self):
        z = self.zustand
        notiz = "Privater Grund (erfunden)"
        ausnahme = {"person": "mama", "art": "dienstreise", "von": "2026-12-09", "bis": "2026-12-10", "notiz": notiz}
        kennung, _, z.daten = z.speicher.ausnahme_anlegen(ausnahme, "test-reise", z.jetzt())
        mama = self.persoenlich_anmelden(self.PERSONEN_CODES["mama"], "mama")
        papa = self.persoenlich_anmelden(self.PERSONEN_CODES["papa"], "papa")
        antwort, inhalt = self.anfrage("GET", "/api/planung", keks=mama)
        self.assertEqual(antwort.status, 200)
        eigene = next(a for a in json.loads(inhalt)["ausnahmen"] if a["id"] == kennung)
        self.assertEqual(eigene, {"id": kennung, **ausnahme})

        # Papa und das Küchentablet (plant Ausnahmen wie Eltern, den Wochenrhythmus nicht) sehen Mamas Abwesenheit nur neutral.
        for wer, keks in (("papa", papa), ("tablet", self.anmelden(FAMILIE))):
            antwort, inhalt = self.anfrage("GET", "/api/planung", keks=keks)
            self.assertEqual(antwort.status, 200)
            datenstaende = [inhalt]
            if wer == "papa":
                planung = json.loads(inhalt)
                version = {**planung["rhythmus"], "stand": planung["rhythmus_stand"], "gueltig_ab": "2026-12-07"}
                gespeichert, aktualisiert = self.anfrage("PUT", "/api/wochenrhythmus", version, keks=keks)
                self.assertEqual(gespeichert.status, 200, aktualisiert)
                datenstaende.append(aktualisiert)
            for datenstand in datenstaende:
                with self.subTest(wer=wer, versionen=json.loads(datenstand)["versionen"]):
                    fremde = next(a for a in json.loads(datenstand)["ausnahmen"] if a["id"] == kennung)
                    self.assertEqual(fremde, {
                        "id": kennung, "person": "mama", "art": "nicht_verfuegbar", "von": "2026-12-09", "bis": "2026-12-10",
                    })
                    self.assertNotIn(notiz, datenstand)
                    self.assertIn("Frühstück zu Hause", datenstand)  # Gemeinsame Notiz zur Kita-Planung.

    def test_vorschau_zeigt_den_fremden_abwesenheitsgrund_neutral(self):
        z = self.zustand
        notiz = "Privater Grund (erfunden)"
        _, _, z.daten = z.speicher.ausnahme_anlegen(
            {"person": "mama", "art": "nicht_verfuegbar", "datum": "2026-12-09", "von": "15:00", "bis": "16:30", "notiz": notiz},
            "test-abwesend", z.jetzt(),
        )
        a = {"art": "zustaendigkeit", "kind": "jonas", "datum": "2026-12-09", "holt": "mama"}
        for person, code in (*self.PERSONEN_CODES.items(), (FAMILIE, None)):
            with self.subTest(person=person):
                keks = self.anmelden(FAMILIE) if person == FAMILIE else self.persoenlich_anmelden(code, person)
                antwort, inhalt = self.anfrage("POST", "/api/ausnahmen/vorschau", {"ausnahme": a}, keks=keks)
                self.assertEqual(antwort.status, 200, inhalt)
                self.assertIn("Abholung offen", inhalt)
                self.assertEqual(notiz in inhalt, person == "mama")
                if person in ("papa", FAMILIE):
                    self.assertIn("Mama nicht verfügbar", inhalt)

    def test_essensvorschau_zeigt_keinen_fremden_abwesenheitsgrund(self):
        """Bestellen (PR #16) und persönliche Zugänge: Die Essens-Vorschau gibt keine private Notiz eines Elternteils aus."""
        z = self.zustand
        notiz = "Privater Grund (erfunden)"
        _, _, z.daten = z.speicher.ausnahme_anlegen(
            {"person": "mama", "art": "nicht_verfuegbar", "datum": "2026-12-09", "von": "11:00", "bis": "16:30", "notiz": notiz},
            "test-abwesend-essen", z.jetzt(),
        )
        koerper = {"aktion": "bestellen", "kinder": ["mila", "jonas"], "wochentage": ["mi"], "von": "2026-12-09", "bis": "2026-12-09"}
        keks = self.persoenlich_anmelden(self.PERSONEN_CODES["papa"], "papa")
        antwort, inhalt = self.anfrage("POST", "/api/essen/vorschau", koerper, keks=keks)
        self.assertEqual(antwort.status, 200, inhalt)
        self.assertNotIn(notiz, inhalt)

    def test_codewechsel_betrifft_nur_das_eigene_konto(self):
        mama = self.persoenlich_anmelden(self.PERSONEN_CODES["mama"], "mama")
        anderes_geraet = self.persoenlich_anmelden(self.PERSONEN_CODES["mama"], "mama")
        papa = self.persoenlich_anmelden(self.PERSONEN_CODES["papa"], "papa")
        neu = "demo-neuer-code-mama"
        self.assertEqual(self.anfrage("PUT", "/api/zugangscode",
                                     {"aktuell": self.PERSONEN_CODES["mama"], "neu": neu}, keks=mama)[0].status, 200)
        self.assertEqual(self.anfrage("GET", "/api/sitzung", keks=anderes_geraet)[0].status, 401)
        self.assertEqual(self.anfrage("GET", "/api/sitzung", keks=papa)[0].status, 200)
        self.aktiviere(self.PERSONEN_CODES)  # ein übrig gebliebener Startwert überschreibt keinen geänderten Code
        self.persoenlich_anmelden(neu, "mama")


class UngelesenerKoerper(ServerTest):
    def test_frueh_abgelehnte_anfrage_liest_den_koerper_vor_dem_schliessen(self):
        """CI-Flake (Windows, WinError 10053): Lehnt der Server ab, bevor er den Körper liest, und schließt die Verbindung mit
        ungelesenen Daten, setzt Windows sie zurück; der Browser bzw. Test verliert dann auch die schon gesendete Antwort."""
        rest = []
        original = server.Anfrage.finish

        def finish(handler):
            handler.connection.setblocking(False)
            try:
                rest.append(len(handler.connection.recv(1 << 20, socket.MSG_PEEK)))
            except BlockingIOError:
                rest.append(0)  # nichts mehr ungelesen
            finally:
                handler.connection.setblocking(True)
            original(handler)

        faelle = (("PUT", "/api/wochenrhythmus", None, 401), ("PUT", "/api/einstellungen", None, 403),
                  ("POST", "/api/essen/vorschau", None, 401), ("POST", "/api/anmelden", None, 400))
        with patch.object(server.Anfrage, "finish", finish):
            # Die Anmeldung läuft schon mit dem Ersatz: Ihr Server-Faden schließt erst nach der Antwort ab und zählte sonst
            # mitunter in die Fälle unten (CI 12/2026: fünf statt vier Einträge). Erst nach ihrem Abschluss zählen.
            familie = self.anmelden(FAMILIE)
            ende = time.monotonic() + 5
            while not rest and time.monotonic() < ende:
                time.sleep(0.01)
            rest.clear()
            faelle = tuple((m, p, familie if s == 403 else k, s) for m, p, k, s in faelle)
            for nr, (methode, pfad, keks, status) in enumerate(faelle, 1):
                with self.subTest(methode=methode, pfad=pfad, status=status):
                    koerper = {"x": "a" * 12_000} if status != 400 else {"code": "a" * (server.MAX_KOERPER + 10)}
                    antwort, _ = self.anfrage(methode, pfad, koerper, keks=keks)
                    self.assertEqual(antwort.status, status)
                    ende = time.monotonic() + 5  # der Server-Faden schließt erst nach der Antwort ab
                    while len(rest) < nr and time.monotonic() < ende:
                        time.sleep(0.01)
        self.assertEqual(rest, [0] * len(faelle))


    def test_nachlesen_endet_nach_hoechstens_zwei_sekunden(self):
        """Review PR #20: Das Zeitbudget gilt für das ganze Nachlesen, auch wenn der Körper langsam, aber stetig eintrifft."""
        dauer = []
        original = server.Anfrage._rest_verwerfen

        def messen(handler):
            beginn = time.monotonic()
            original(handler)
            dauer.append(time.monotonic() - beginn)

        with patch.object(server.Anfrage, "_rest_verwerfen", messen), \
                socket.create_connection(("127.0.0.1", self.port), timeout=10) as verbindung:
            verbindung.sendall(b"PUT /api/wochenrhythmus HTTP/1.0\r\nContent-Type: application/json\r\n"
                               b"Content-Length: 500000\r\n\r\n")
            ende = time.monotonic() + 4
            while not dauer and time.monotonic() < ende:
                try:
                    verbindung.sendall(b"a" * 500)  # alle 0,2 Sekunden ein Stück: jeder einzelne Lesevorgang wäre schnell
                except OSError:
                    break
                time.sleep(0.2)
            while not dauer and time.monotonic() < ende + 2:
                time.sleep(0.05)
        self.assertEqual(len(dauer), 1)
        self.assertLess(dauer[0], 2.5)


class OhneAnmeldungA5(ServerTest):
    def test_api_liefert_ohne_anmeldung_nichts(self):
        for pfad in ("/api/sitzung", "/api/tag", "/api/woche", "/api/tag?datum=2026-12-03", "/api/einstellungen"):
            with self.subTest(pfad=pfad):
                antwort, inhalt = self.anfrage("GET", pfad)
                self.assertEqual(antwort.status, 401)
                self.assertEqual(json.loads(inhalt), {"fehler": "Bitte anmelden."})

    def test_version_der_oberflaeche_nur_nach_anmeldung(self):
        antwort, _ = self.anfrage("GET", "/api/sitzung")
        self.assertIsNone(antwort.getheader("X-Homebase-Version"))
        antwort, _ = self.anfrage("GET", "/api/sitzung", keks=self.anmelden(FAMILIE))
        self.assertRegex(antwort.getheader("X-Homebase-Version"), r"^[0-9a-f]{16}$")

    def test_falsche_oder_abgemeldete_sitzung_liefert_nichts(self):
        antwort, _ = self.anfrage("GET", "/api/tag", keks="ausgedacht")
        self.assertEqual(antwort.status, 401)
        keks = self.anmelden(ELTERN)
        self.anfrage("POST", "/api/abmelden", keks=keks)
        antwort, _ = self.anfrage("GET", "/api/tag", keks=keks)
        self.assertEqual(antwort.status, 401)

    def test_abgelehnte_anfrage_mit_inhalt_endet_ohne_verbindungsabbruch(self):
        # CI PR #17 (Windows, WinError 10053): http.client sendet Kopf und Inhalt getrennt. Antwortet der Server schon
        # nach dem Kopf und schließt, trifft der Inhalt auf eine geschlossene Verbindung; das Betriebssystem bricht sie
        # hart ab und verwirft die bereits empfangene Antwort. Der Test erzwingt diese Reihenfolge.
        import socket
        familie = self.anmelden(FAMILIE)
        roh = json.dumps({"gueltig_ab": "2026-12-07", "fuellung": "x" * 2000}).encode()
        # Das Küchentablet darf planen; abgelehnt wird es nur noch bei Einstellungen.
        for keks, status, pfad in ((None, b" 401 ", "/api/wochenrhythmus"), (familie, b" 403 ", "/api/einstellungen")):
            for _ in range(3):
                zeilen = [f"PUT {pfad} HTTP/1.1", "Host: 127.0.0.1", "Content-Type: application/json",
                          f"Content-Length: {len(roh)}"] + ([f"Cookie: {server.COOKIE}={keks}"] if keks else [])
                kopf = "\r\n".join(zeilen) + "\r\n\r\n"
                with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
                    s.sendall(kopf.encode())
                    time.sleep(0.3)
                    s.sendall(roh)
                    time.sleep(0.3)
                    antwort = b""
                    while chunk := s.recv(65536):
                        antwort += chunk
                self.assertIn(status, antwort.split(b"\r\n", 1)[0])

    def test_einstellungen_aendern_ohne_anmeldung_abgelehnt(self):
        antwort, _ = self.anfrage("PUT", "/api/einstellungen", {"kalender_max_alter_minuten": 60})
        self.assertEqual(antwort.status, 401)

    def test_startseite_enthaelt_keine_familiendaten(self):
        antwort, inhalt = self.anfrage("GET", "/")
        self.assertEqual(antwort.status, 200)
        for name in ("Mila", "Jonas", "Mama", "Zahnarzt"):
            self.assertNotIn(name, inhalt)
        self.assertIn("default-src 'self'", antwort.getheader("Content-Security-Policy"))

    def test_falscher_code_wird_abgelehnt_und_nach_zehn_versuchen_gesperrt(self):
        server_zeit = server.zeit.sleep
        server.zeit.sleep = lambda _: None  # Wartezeit im Test überspringen
        try:
            for _ in range(server.FEHLVERSUCHE_LIMIT):
                antwort, _ = self.anfrage("POST", "/api/anmelden", {"code": "falsch-falsch"})
                self.assertEqual(antwort.status, 401)
            antwort, _ = self.anfrage("POST", "/api/anmelden", {"code": CODES[ELTERN]})
            self.assertEqual(antwort.status, 429)
        finally:
            server.zeit.sleep = server_zeit

    def test_ungueltige_anmeldung(self):
        antwort, _ = self.anfrage("POST", "/api/anmelden", {"code": 123})
        self.assertEqual(antwort.status, 400)
        antwort, _ = self.anfrage("POST", "/api/anmelden", "kein json", kopf={"Content-Type": "text/plain"})
        self.assertEqual(antwort.status, 400)


class FamilienbildschirmA4(ServerTest):
    def private_texte(self):
        texte = [a["notiz"] for a in self.daten["ausnahmen"] if a.get("notiz")]
        texte += [t["titel"] for t in self.daten["termine"] if t["vertraulich"]]
        self.assertTrue(texte)
        return texte

    def test_kuechentablet_sieht_alltag_aber_keine_privaten_termine(self):
        # Entscheidung vom 07.12.2026: Das Küchentablet kann im Alltag alles, was Eltern können, und sieht deshalb
        # Guthaben, Preise und Notizen zu Ausnahmen der Kinder. Private Termine, Notizen der Erwachsenen und den Grund einer
        # Krankheit (FAMILIENALLTAG-REGELN, geschützte Elternansicht; Review PR #22) nie.
        keks = self.anmelden(FAMILIE)
        kinder = {k["id"] for k in self.daten["kinder"]}
        privat = [t["titel"] for t in self.daten["termine"] if t["vertraulich"]]
        privat += [a["notiz"] for a in self.daten["ausnahmen"]
                   if a.get("notiz") and (a.get("kind") not in kinder or a["art"] == "krank")]
        self.assertTrue(any(a["art"] == "krank" and a.get("notiz") for a in self.daten["ausnahmen"]))
        felder = set()
        for pfad in ("/api/woche?datum=2026-11-30", *(f"/api/tag?datum=2026-12-0{t}" for t in range(1, 7)), "/api/tag"):
            with self.subTest(pfad=pfad):
                antwort, inhalt = self.anfrage("GET", pfad, keks=keks)
                self.assertEqual(antwort.status, 200)
                self.assertEqual(antwort.getheader("Cache-Control"), "no-store")
                felder |= set(alle_schluessel(json.loads(inhalt)))
                for text in privat:
                    self.assertNotIn(text, inhalt)
        self.assertTrue({"guthaben", "preis_cent"} <= felder)
        self.assertNotIn("abwesend_notiz", felder)

    def test_eltern_sehen_dieselben_angaben_vollstaendig(self):
        keks = self.anmelden(ELTERN)
        _, inhalt = self.anfrage("GET", "/api/woche?datum=2026-11-30", keks=keks)
        felder = set(alle_schluessel(json.loads(inhalt)))
        self.assertTrue({"guthaben", "preis_cent", "abwesend_notiz"} <= felder)
        for text in self.private_texte():
            self.assertIn(text, inhalt)

    def test_familienbildschirm_sieht_privaten_termin_neutral(self):
        keks = self.anmelden(FAMILIE)
        _, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-03", keks=keks)
        termine = json.loads(inhalt)["tag"]["termine"]
        self.assertEqual([(t["titel"], t["kalender"], t["personen"]) for t in termine],
                         [("Privater Termin", "Kalender Mama", ["Mama"])])
        # Vertraulicher Kindertermin (Gesundheitsanlass): neutral in Terminliste und Hinweis.
        _, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-01", keks=keks)
        tag = json.loads(inhalt)["tag"]
        self.assertIn("Privater Termin", [t["titel"] for t in tag["termine"]])
        self.assertTrue(any(h["detail"].startswith("Privater Termin") for h in tag["hinweise"]))
        self.assertNotIn("Kinderarzt", inhalt)


    def test_nicht_vertraulicher_termin_aus_elternkalender_mit_titel(self):
        keks = self.anmelden(FAMILIE)
        _, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-04", keks=keks)
        termine = json.loads(inhalt)["tag"]["termine"]
        self.assertEqual([(t["titel"], t["kalender"]) for t in termine], [("Elternabend Schule", "Kalender Papa")])


class EinstellungenE1(ServerTest):
    def test_familienbildschirm_darf_einstellungen_weder_lesen_noch_aendern(self):
        keks = self.anmelden(FAMILIE)
        antwort, _ = self.anfrage("GET", "/api/einstellungen", keks=keks)
        self.assertEqual(antwort.status, 403)
        antwort, _ = self.anfrage("PUT", "/api/einstellungen", {"mensamax_max_alter_stunden": 99}, keks=keks)
        self.assertEqual(antwort.status, 403)
        self.assertEqual(self.zustand.einstellungen.mensamax_max_alter_stunden, 30)

    def test_eltern_aendern_grenzwert_mit_wirkung(self):
        keks = self.anmelden(ELTERN)
        _, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-01", keks=keks)
        jonas = next(k for k in json.loads(inhalt)["tag"]["kinder"] if k["id"] == "jonas")
        self.assertEqual(jonas["essen"]["status"], "unbekannt")  # 37,5 h alt
        antwort, inhalt = self.anfrage("PUT", "/api/einstellungen", {"mensamax_max_alter_stunden": 48}, keks=keks)
        self.assertEqual(antwort.status, 200)
        self.assertEqual(json.loads(inhalt)["mensamax_max_alter_stunden"], 48)
        _, inhalt = self.anfrage("GET", "/api/tag?datum=2026-12-01", keks=keks)
        jonas = next(k for k in json.loads(inhalt)["tag"]["kinder"] if k["id"] == "jonas")
        self.assertEqual(jonas["essen"]["status"], "bestellt")

    def test_ungueltige_einstellungen_werden_abgelehnt(self):
        keks = self.anmelden(ELTERN)
        for koerper in ({"mensamax_max_alter_stunden": 0}, {"mensamax_max_alter_stunden": "30"},
                        {"kalender_max_alter_minuten": True}, {"erinnerung_vortag": "25:00"}, {"unbekannt": 1}, {}):
            with self.subTest(koerper=koerper):
                antwort, _ = self.anfrage("PUT", "/api/einstellungen", koerper, keks=keks)
                self.assertEqual(antwort.status, 400)
        self.assertEqual(self.zustand.einstellungen.mensamax_max_alter_stunden, 30)

    def test_fremde_herkunft_wird_abgelehnt(self):
        keks = self.anmelden(ELTERN)
        antwort, _ = self.anfrage("PUT", "/api/einstellungen", {"kalender_max_alter_minuten": 60}, keks=keks,
                                  kopf={"Origin": "https://fremde-seite.example"})
        self.assertEqual(antwort.status, 403)


class Eingaben(ServerTest):
    def test_bestellfortschritt_ohne_datenordner(self):
        antwort, inhalt = self.anfrage("GET", "/api/essen/auftrag?fortschritt=1&id=auftrag-0001", keks=self.anmelden(ELTERN))
        self.assertEqual(antwort.status, 200)
        self.assertEqual(json.loads(inhalt), {"bearbeitet": 0, "gesamt": 0, "abgeschlossen": 0})

    def test_ungueltiges_datum(self):
        keks = self.anmelden(ELTERN)
        for wert in ("2026-13-01", "morgen", "1999-01-01", "2026-12-1"):
            with self.subTest(wert=wert):
                antwort, _ = self.anfrage("GET", f"/api/tag?datum={wert}", keks=keks)
                self.assertEqual(antwort.status, 400)

    def test_kein_dateizugriff_ausserhalb_static(self):
        for pfad in ("/../server.py", "/%2e%2e/server.py", "/beispieldaten/demo-woche.json", "/app.py"):
            with self.subTest(pfad=pfad):
                antwort, _ = self.anfrage("GET", pfad)
                self.assertEqual(antwort.status, 404)

    def test_zweiter_server_auf_demselben_port_scheitert(self):
        # Sonst landen Anfragen zufällig bei einem alten, noch laufenden homebase.
        with self.assertRaises(OSError):
            zweiter = server.erzeugen(self.zustand, "127.0.0.1", self.port, protokoll=False)
            zweiter.server_close()

    def test_start_bei_belegtem_port_meldet_klaren_fehler(self):
        umgebung = {"HOMEBASE_CODE_ELTERN": CODES[ELTERN], "HOMEBASE_CODE_FAMILIE": CODES[FAMILIE],
                    "HOMEBASE_PORT": str(self.port)}
        meldung = io.StringIO()
        with patch.dict(os.environ, umgebung, clear=True), redirect_stdout(io.StringIO()), redirect_stderr(meldung):
            self.assertEqual(server.main(), 2)
        self.assertIn(f"Port {self.port} ist schon belegt", meldung.getvalue())

    def test_bei_belegtem_port_startet_keine_hintergrundpruefung(self):
        # Eine zweite Instanz (Port belegt) darf offene Buchungen im selben Datenordner nicht nachlesen; die Prüfung startet
        # erst, wenn der Server steht.
        umgebung = {"HOMEBASE_CODE_ELTERN": CODES[ELTERN], "HOMEBASE_CODE_FAMILIE": CODES[FAMILIE],
                    "HOMEBASE_PORT": str(self.port)}
        with patch.dict(os.environ, umgebung, clear=True), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                patch.object(server.Zustand, "hintergrund_starten") as starten:
            self.assertEqual(server.main(), 2)
        starten.assert_not_called()
        with patch.dict(os.environ, umgebung, clear=True), redirect_stdout(io.StringIO()), \
                patch.object(server, "erzeugen") as erzeugen, patch.object(server.Zustand, "hintergrund_starten") as starten:
            self.assertEqual(server.main(), 0)
        erzeugen.return_value.serve_forever.assert_called_once_with()
        starten.assert_called_once_with()

    def test_codes_muessen_lang_und_verschieden_sein(self):
        for codes in ({ELTERN: "kurz", FAMILIE: "test-familie-0001"}, {ELTERN: "gleich-gleich", FAMILIE: "gleich-gleich"}):
            with self.subTest(codes=codes), self.assertRaises(ValueError):
                server.Zustand(self.daten, codes)


class Startkonfiguration(unittest.TestCase):
    def test_start_ohne_codes_meldet_fehlende_konfiguration(self):
        meldung = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), patch.object(server, "erzeugen") as erzeugen, redirect_stderr(meldung):
            self.assertEqual(server.main(), 2)
            erzeugen.assert_not_called()
        self.assertIn("HOMEBASE_CODE_ELTERN und HOMEBASE_CODE_FAMILIE setzen", meldung.getvalue())

    def test_start_gibt_konfigurierte_codes_nicht_aus(self):
        umgebung = {"HOMEBASE_CODE_ELTERN": CODES[ELTERN], "HOMEBASE_CODE_FAMILIE": CODES[FAMILIE]}
        ausgabe = io.StringIO()
        with patch.dict(os.environ, umgebung, clear=True), patch.object(server, "erzeugen") as erzeugen:
            with redirect_stdout(ausgabe), redirect_stderr(ausgabe):
                self.assertEqual(server.main(), 0)
            erzeugen.return_value.serve_forever.assert_called_once_with()
        self.assertIn("homebase läuft", ausgabe.getvalue())
        for code in CODES.values():
            self.assertNotIn(code, ausgabe.getvalue())


if __name__ == "__main__":
    unittest.main()
