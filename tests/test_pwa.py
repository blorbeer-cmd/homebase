"""PWA: Manifest, Icons und Service Worker. Der Service Worker hält nur die Oberfläche vor, nie Daten.

Die Browsertests brauchen Playwright und Microsoft Edge (lokal ersatzweise HOMEBASE_TEST_BROWSER); in der CI
(HOMEBASE_UI_PFLICHT=1) sind sie Pflicht.
"""

import http.client
import json
import os
import re
import threading
import unittest
from pathlib import Path
from unittest import mock

from homebase import daten, server
from homebase.ansicht import ELTERN, FAMILIE

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    sync_playwright = None

CODE = "pwa-test-eltern-01"
PFLICHT = os.environ.get("HOMEBASE_UI_PFLICHT") == "1"


def server_starten():
    d = daten.laden()
    zustand = server.Zustand(d, {ELTERN: CODE, FAMILIE: "pwa-test-familie-01"}, d["demo_jetzt"])
    sv = server.erzeugen(zustand, "127.0.0.1", 0, protokoll=False)
    threading.Thread(target=sv.serve_forever, daemon=True).start()
    return sv


STAND_AUF_HEUTE = """(tage) => {
    // Beispieldaten haben ein festes Datum: Der gespeicherte Stand wird so verschoben, dass sein „heute“ dem echten heute
    // (Berlin) plus tage entspricht.
    const schluessel = 'homebase-letzter-stand';
    const tag = (iso, n) => { const d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
    const echt = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin' }).format(new Date());
    const roh = localStorage.getItem(schluessel);
    const gespeichert = Object.values(JSON.parse(roh).eintraege)[0].daten.heute;
    const diff = Math.round((new Date(tag(echt, tage) + 'T12:00:00Z') - new Date(gespeichert + 'T12:00:00Z')) / 864e5);
    localStorage.setItem(schluessel, roh.replace(/\\d{4}-\\d{2}-\\d{2}/g, (d) => tag(d, diff)));
}"""


class PwaDateien(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = server_starten()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def holen(self, pfad):
        verbindung = http.client.HTTPConnection("127.0.0.1", self.port)
        self.addCleanup(verbindung.close)
        verbindung.request("GET", pfad)
        antwort = verbindung.getresponse()
        return antwort.status, antwort.getheader("Content-Type"), antwort.getheader("Cache-Control"), antwort.read()

    def test_startseite_traegt_die_version_der_oberflaeche_selbst(self):
        verbindung = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(verbindung.close)
        verbindung.request("GET", "/")
        antwort = verbindung.getresponse()
        version = antwort.getheader("X-Homebase-Version")
        html = antwort.read().decode()
        self.assertTrue(version)
        self.assertIn(f'<meta name="homebase-version" content="{version}">', html)

    def test_manifest_ist_gueltig_und_alle_icons_sind_erreichbar(self):
        status, typ, _, koerper = self.holen("/manifest.webmanifest")
        self.assertEqual((status, typ), (200, "application/manifest+json"))
        manifest = json.loads(koerper)
        self.assertEqual((manifest["display"], manifest["start_url"], manifest["scope"]), ("standalone", "/", "/"))
        self.assertEqual({i["purpose"] for i in manifest["icons"]}, {"any", "maskable"})
        for icon in manifest["icons"]:
            groesse = int(icon["sizes"].split("x")[0])
            status, typ, _, bild = self.holen(icon["src"])
            self.assertEqual((status, typ), (200, "image/png"), icon["src"])
            self.assertEqual(bild[:8], b"\x89PNG\r\n\x1a\n")
            breite, hoehe = int.from_bytes(bild[16:20], "big"), int.from_bytes(bild[20:24], "big")
            self.assertEqual((breite, hoehe), (groesse, groesse), icon["src"])

    def test_startseite_verweist_auf_manifest_und_farben(self):
        _, _, _, seite = self.holen("/")
        text = seite.decode()
        for erwartet in ('rel="manifest" href="manifest.webmanifest"', 'rel="apple-touch-icon"', 'name="theme-color"'):
            self.assertIn(erwartet, text)
        # Hinter Cloudflare Access lädt der Browser das Manifest sonst ohne Anmelde-Cookie: Access leitet zur
        # Anmeldeseite um und die App lässt sich nicht installieren (Versuch ADR 0007, 06.12.2026).
        self.assertIn('href="manifest.webmanifest" crossorigin="use-credentials"', text)
        # Die Kopfzeile zeigt dasselbe Logo wie das App-Symbol.
        self.assertIn('<img class="brand-icon" src="icon.svg" alt=""', text)

    def test_service_worker_wird_ohne_langes_zwischenspeichern_ausgeliefert(self):
        status, typ, cache, koerper = self.holen("/sw.js")
        self.assertEqual((status, typ, cache), (200, "text/javascript; charset=utf-8", "no-cache"))
        text = koerper.decode()
        self.assertNotIn("/api", text.replace("(/api/…)", ""), "der Service Worker darf die API nicht anfassen")
        # Jede Datei der Hülle existiert; sonst scheitert die Installation.
        pfade = re.findall(r'"(/[^"]*)"', text.split("const HUELLE")[1].split("];")[0])
        self.assertIn("/app.js", pfade)
        for pfad in pfade:
            self.assertEqual(self.holen(pfad)[0], 200, pfad)
        # Umgekehrt fehlt kein Modul der Bestelloberfläche (Review PR #77): Ohne eines davon lädt die Essen-Ansicht nach einem Start ohne Netz nicht.
        ordner = Path(server.__file__).parent / "static" / "bestellung"
        module = {f"/bestellung/{d.name}" for d in ordner.iterdir() if d.suffix in (".js", ".css")}
        self.assertTrue(module)
        self.assertEqual(module - set(pfade), set())

    def test_daten_der_api_bleiben_ohne_zwischenspeicher(self):
        status, _, cache, _ = self.holen("/api/sitzung")
        self.assertEqual(cache, "no-store", f"Status {status}")


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class PwaBrowser(unittest.TestCase):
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

    def test_ohne_netz_startet_die_huelle_mit_letztem_stand_und_ohne_daten_im_zwischenspeicher(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        eintraege = seite.evaluate("""async () => {
            const namen = await caches.keys();
            const urls = [];
            for (const n of namen) for (const a of await (await caches.open(n)).keys()) urls.push(new URL(a.url).pathname);
            return { namen, urls };
        }""")
        self.assertEqual(len(eintraege["namen"]), 1)
        self.assertTrue(eintraege["namen"][0].startswith("homebase-huelle-"))
        self.assertTrue(eintraege["urls"], "Hülle nicht zwischengespeichert")
        self.assertFalse([u for u in eintraege["urls"] if u.startswith("/api/")], "Daten dürfen nie im Zwischenspeicher liegen")

        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        keine_verbindung = seite.get_by_text("Keine Verbindung zum homebase-Server. Stand unbekannt.")
        letzter_stand = seite.get_by_text("angezeigt wird der Stand von")
        # 1. Gerät ohne Netz: Oberfläche aus dem Zwischenspeicher, letzter Stand mit Zeitpunkt, als Offline gekennzeichnet
        kontext.set_offline(True)
        seite.reload()
        letzter_stand.wait_for()
        self.assertIn("Aktuelle Angaben: Stand unbekannt", seite.locator("#banner").inner_text())
        self.assertEqual(seite.title(), "homebase")
        kontext.set_offline(False)
        # 2. Server nicht erreichbar (Verbindung verweigert): ebenso
        sv.shutdown()
        sv.server_close()
        seite.reload()
        letzter_stand.wait_for()
        # 3. Ohne gespeicherten Stand steht nur „Stand unbekannt“ (nichts erfunden)
        seite.evaluate("localStorage.removeItem('homebase-letzter-stand')")
        seite.reload()
        keine_verbindung.wait_for()
        self.assertEqual(seite.get_by_role("button", name="Erneut versuchen").count(), 1)
        self.assertEqual(fehler, [])

    def test_abmelden_loescht_den_letzten_stand(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        kontext = self.browser.new_context(viewport={"width": 1366, "height": 900}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(f"http://127.0.0.1:{sv.server_address[1]}/")
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.wait_for_function("localStorage.getItem('homebase-letzter-stand') !== null")
        gespeichert = seite.evaluate("localStorage.getItem('homebase-letzter-stand')")
        self.assertNotIn(CODE, gespeichert, "keine Zugangsdaten im Speicher")
        seite.get_by_role("link", name="Profil").first.click()
        seite.locator("[data-zeile=konto]").click()
        seite.get_by_role("button", name="Abmelden").first.click()
        seite.get_by_label("Zugangscode").wait_for()
        self.assertIsNone(seite.evaluate("localStorage.getItem('homebase-letzter-stand')"))

    def test_unterbrochenes_update_laesst_den_vollstaendigen_alten_satz_fuer_den_start_ohne_netz(self):
        """Neues HTML, aber JavaScript fällt aus (503): Offline startet weiter der vollständige alte Satz, nicht Mischmasch."""
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        original = server.Anfrage._statisch
        zustand = {"neue_version": False}

        def statisch(selbst, pfad):
            if zustand["neue_version"] and pfad == "/app.js":
                return selbst._fehler(503, "Dienst nicht verfügbar")
            if zustand["neue_version"] and pfad in ("/", "/index.html"):  # neues HTML, zu dem das alte JavaScript nicht passt
                html = (server.STATIC / "index.html").read_bytes().replace(b'id="inhalt"', b'id="inhalt-v2"')
                selbst._kopfzeilen(200, server.STATIC_TYPEN[".html"], len(html), {"Cache-Control": "no-cache"})
                return selbst.wfile.write(html)
            return original(selbst, pfad)

        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        with mock.patch.object(server.Anfrage, "_statisch", statisch):
            zustand["neue_version"] = True
            seite.reload()  # neues HTML kommt an, app.js scheitert: das Update des Satzes bricht ab
            # Zum frisch geladenen Dokument darf keine Datei aus dem alten Satz kommen (kein neues HTML mit altem JavaScript).
            self.assertEqual(seite.evaluate("fetch('/app.js').then(r => r.status)"), 503)
            seite.wait_for_timeout(500)  # kein Ereignis, auf das sich warten ließe: der Abbruch hinterlässt nichts Sichtbares
        kontext.set_offline(True)
        seite.reload()
        # Die Oberfläche läuft (altes, zusammengehörendes HTML und JavaScript): Sie zeigt den letzten Stand als Offline.
        seite.get_by_text("angezeigt wird der Stand von").wait_for()
        namen = seite.evaluate("caches.keys()")
        self.assertEqual(len(namen), 1, "genau ein vollständiger Satz, keine Reste des abgebrochenen Updates")

    def test_abgelaufener_stand_wird_aus_dem_speicher_entfernt(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(f"http://127.0.0.1:{sv.server_address[1]}/")
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.wait_for_function("localStorage.getItem('homebase-letzter-stand') !== null")
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        # Alle Einträge auf 8 Tage zurückdatieren, dann ohne Netz starten: Es wird nichts gezeigt, der Speicher wird geleert.
        seite.evaluate("""() => {
            const roh = JSON.parse(localStorage.getItem('homebase-letzter-stand'));
            for (const e of Object.values(roh.eintraege)) e.abgerufen -= 8 * 24 * 3600 * 1000;
            localStorage.setItem('homebase-letzter-stand', JSON.stringify(roh));
        }""")
        kontext.set_offline(True)
        seite.reload()
        seite.get_by_text("Keine Verbindung zum homebase-Server. Stand unbekannt.").wait_for()
        self.assertIsNone(seite.evaluate("localStorage.getItem('homebase-letzter-stand')"))

    def test_aufraeumen_loescht_nur_aeltere_saetze(self):
        """Ein neuerer, noch unvollständiger Satz (gleichzeitiges Update) bleibt beim Aufräumen eines fertigen Updates erhalten."""
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(f"http://127.0.0.1:{sv.server_address[1]}/")
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        ersatz = seite.evaluate("caches.keys()")
        self.assertEqual(len(ersatz), 1)
        seite.evaluate("caches.open('homebase-huelle-9999999999999-noch-unvollstaendig').then(() => true)")
        seite.reload()  # startet im Service Worker ein neues Update
        # Abwarten, bis alle laufenden Updates fertig aufgeräumt haben: übrig bleiben der neue vollständige und der fremde, neuere Satz.
        seite.wait_for_function(f"caches.keys().then(n => n.length === 2 && !n.includes({ersatz[0]!r}))")
        namen = seite.evaluate("caches.keys()")
        self.assertIn("homebase-huelle-9999999999999-noch-unvollstaendig", namen)

    def test_dokument_aus_dem_speicher_laedt_dateien_aus_demselben_satz(self):
        """Startseite fällt aus (503), app.js ist erreichbar und neu: Zum alten HTML aus dem Satz gehört das alte JavaScript."""
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        original = server.Anfrage._statisch
        zustand = {"aktiv": False}

        def statisch(selbst, pfad):
            if zustand["aktiv"] and pfad in ("/", "/index.html"):
                return selbst._fehler(503, "Dienst nicht verfügbar")
            if zustand["aktiv"] and pfad == "/app.js":  # neues JavaScript, zum alten HTML aus dem Satz unpassend
                js = b"document.body.setAttribute('data-neues-js', '1');"
                selbst._kopfzeilen(200, server.STATIC_TYPEN[".js"], len(js), {"Cache-Control": "no-cache"})
                return selbst.wfile.write(js)
            return original(selbst, pfad)

        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(f"http://127.0.0.1:{sv.server_address[1]}/")
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        with mock.patch.object(server.Anfrage, "_statisch", statisch):
            zustand["aktiv"] = True
            seite.reload()  # Startseite 503 → Satz; app.js käme neu vom Server, darf aber nicht verwendet werden
            # Die App läuft mit dem alten, zum Satz gehörenden JavaScript (sie zeigt die angemeldete Ansicht), das neue läuft nicht.
            seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
            self.assertIsNone(seite.evaluate("document.body.dataset.neuesJs ?? null"))

    def test_vorheriger_satz_bleibt_fuer_fenster_mit_altem_dokument_erhalten(self):
        """Nach einem Update bleiben die zwei neuesten, vollständigen Sätze: Ein Fenster mit Startseite aus dem alten Satz findet dort seine Dateien."""
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(f"http://127.0.0.1:{sv.server_address[1]}/")
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        seite.reload()  # startet ein weiteres Update
        seite.wait_for_function("""async () => {
            const namen = await caches.keys();
            if (namen.length !== 2) return false;
            for (const n of namen) if (!(await (await caches.open(n)).match('/__vollstaendig'))) return false;
            return true;
        }""")
        # Die Bedingung der Wartefunktion ist die Aussage: zwei Sätze, beide vollständig (spätere Updates ändern daran nichts Wesentliches).

    def test_update_mit_wechselnder_serverversion_bricht_ab_und_behaelt_den_alten_satz(self):
        """Wird mitten im Laden eine neue Version ausgeliefert (HTML alt, JavaScript neu), entsteht kein neuer Satz."""
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(f"http://127.0.0.1:{sv.server_address[1]}/")
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        # Alle früheren Updates (Installation, Seitenaufruf) sind abgeschlossen, bevor die Version zu wechseln beginnt.
        seite.wait_for_function("caches.keys().then(n => n.length >= 1)")
        vorher = seite.evaluate("caches.keys()")
        aufrufe = {"n": 0}

        def version():
            aufrufe["n"] += 1
            return "v1" if aufrufe["n"] % 10 < 5 else "v2"  # innerhalb jedes Satzes von 10 Dateien wechselt die Version

        with mock.patch.object(server, "oberflaeche_version", version):
            seite.reload()
            seite.wait_for_function("true")
            seite.wait_for_timeout(1000)  # ein abgebrochenes Update hinterlässt nichts Sichtbares, auf das sich warten ließe
        self.assertEqual(seite.evaluate("caches.keys()"), vorher, "kein neuer Satz aus gemischten Versionen")

    def test_ausfall_des_startskripts_zeigt_stand_unbekannt_mit_erneut_versuchen(self):
        """Startseite 200, app.js 503: Statt "Lädt …" erscheint eine verständliche Meldung mit Knopf."""
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        original = server.Anfrage._statisch
        zustand = {"aus": False}

        def statisch(selbst, pfad):
            if zustand["aus"] and pfad == "/app.js":
                return selbst._fehler(503, "Dienst nicht verfügbar")
            return original(selbst, pfad)

        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        with mock.patch.object(server.Anfrage, "_statisch", statisch):
            zustand["aus"] = True
            seite.reload()
            seite.get_by_text("Stand unbekannt").wait_for()
            seite.get_by_role("button", name="Erneut versuchen").wait_for()
        zustand["aus"] = False
        seite.get_by_role("button", name="Erneut versuchen").click()
        seite.get_by_label("Zugangscode").wait_for()

    def test_hinweis_auf_neue_version_vergleicht_mit_der_geladenen_oberflaeche(self):
        """Oberfläche v1 aus dem Satz (Startseite 503), API schon v2: Der Hinweis erscheint nach Wiederherstellung sofort."""
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        original_statisch = server.Anfrage._statisch
        zustand = {"startseite_aus": False}

        def statisch(selbst, pfad):
            if zustand["startseite_aus"] and pfad in ("/", "/index.html"):
                return selbst._fehler(503, "Dienst nicht verfügbar")
            return original_statisch(selbst, pfad)

        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        with mock.patch.object(server.Anfrage, "_statisch", statisch), \
                mock.patch.object(server, "oberflaeche_version", return_value="v2-neu"):
            # Der Satz im Zwischenspeicher trägt die echte (alte) Version; die API meldet bereits v2.
            zustand["startseite_aus"] = True
            seite.reload()  # Startseite 503 → Dokument und Dateien aus dem Satz
            seite.get_by_text("Neue Version von homebase verfügbar.").wait_for()


    def test_stand_vom_vortag_gilt_nach_mitternacht_nicht_als_heute(self):
        """Der gespeicherte Tag richtet sich nach dem heutigen Datum: Der gestrige Plan steht nicht unter „Heute“."""
        sv = server_starten()
        self.addCleanup(sv.server_close)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 1366, "height": 800}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill("pwa-test-familie-01")
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute", exact=True).wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        seite.evaluate(STAND_AUF_HEUTE, -1)  # der Stand stammt von gestern
        kontext.set_offline(True)
        seite.reload()
        seite.get_by_text("angezeigt wird der Stand von").wait_for()
        self.assertEqual(seite.get_by_role("heading", name="Heute", exact=True).count(), 0)
        self.assertEqual(seite.locator("h2", has_text="Morgen ·").count(), 0)

    def test_serverfehler_beim_zurueckwechseln_zeigt_den_vorhandenen_stand(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 1366, "height": 800}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.get_by_role("link", name="Profil").first.click()
        seite.get_by_role("heading", name="Profil").first.wait_for()
        kontext.route("**/api/tag**", lambda route: route.fulfill(status=503, content_type="application/json", body='{"fehler":"Dienst nicht verfügbar"}'))
        kontext.route("**/api/woche**", lambda route: route.fulfill(status=503, content_type="application/json", body='{"fehler":"Dienst nicht verfügbar"}'))
        seite.get_by_role("link", name="Übersicht").first.click()
        seite.get_by_text("angezeigt wird der Stand von").wait_for()
        self.assertEqual(seite.get_by_text("Laden fehlgeschlagen").count(), 0)


    def test_tageswechsel_im_offenen_offline_fenster_ordnet_heute_und_morgen_neu_zu(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 1366, "height": 800}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill("pwa-test-familie-01")
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute", exact=True).wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        seite.evaluate(STAND_AUF_HEUTE, 0)
        kontext.set_offline(True)
        seite.reload()
        seite.get_by_text("angezeigt wird der Stand von").wait_for()
        self.assertEqual(seite.get_by_role("heading", name="Heute", exact=True).count(), 1)
        # Mitternacht im offenen Fenster: die Uhr der Seite geht einen Tag vor, das Fenster zeichnet den Stand neu.
        seite.evaluate("""() => {
            const Echt = Date;
            window.Date = class extends Echt {
                constructor(...a) { if (a.length) super(...a); else super(Echt.now() + 864e5); }
                static now() { return Echt.now() + 864e5; }
            };
            window.dispatchEvent(new Event('offline'));
        }""")
        seite.wait_for_function("document.querySelectorAll('h1').length && ![...document.querySelectorAll('h1')].some(h => h.textContent.trim() === 'Heute')")
        self.assertEqual(seite.locator("h2", has_text="Morgen ·").count(), 0)

    def test_zugangswechsel_in_zweitem_tab_speichert_nichts_unter_dem_falschen_zugang(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 1366, "height": 800}, locale="de-DE")
        self.addCleanup(kontext.close)
        eins = kontext.new_page()
        eins.goto(basis)
        eins.get_by_label("Zugangscode").fill(CODE)
        eins.get_by_role("button", name="Anmelden").click()
        eins.get_by_role("heading", name="Mein Tag").or_(eins.get_by_role("heading", name="Heute")).first.wait_for()
        zwei = kontext.new_page()
        zwei.goto(basis)
        zwei.evaluate("""() => fetch('/api/anmelden', { method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: 'pwa-test-familie-01' }) }).then(r => r.status)""")
        # Tab 1 kennt nur den alten Zugang; sein nächster Abruf liefert Daten des neuen. Gespeichert wird davon nichts unter „eltern“.
        eins.evaluate("window.dispatchEvent(new Event('online'))")
        eins.wait_for_function("""() => {
            const roh = localStorage.getItem('homebase-letzter-stand');
            if (!roh) return true;
            const s = JSON.parse(roh);
            return Object.values(s.eintraege).every(e => e.daten.rolle === s.sitzung.rolle);
        }""")
        eins.get_by_role("heading", name="Heute", exact=True).wait_for()  # die Seite hat die Sitzung neu eingelesen (Küchentablet)

    def test_fehlendes_startskript_404_zeigt_stand_unbekannt_mit_erneut_versuchen(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        original = server.Anfrage._statisch

        def statisch(selbst, pfad):
            if pfad == "/app.js":
                return selbst._fehler(404, "Nicht gefunden")
            return original(selbst, pfad)

        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        with mock.patch.object(server.Anfrage, "_statisch", statisch):
            seite.reload()
            seite.get_by_text("Stand unbekannt").wait_for()
            seite.get_by_role("button", name="Erneut versuchen").wait_for()

    def test_startseite_und_startskript_aus_verschiedenen_versionen_zeigen_startfehler(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        original = server.Anfrage._statisch

        def statisch(selbst, pfad):
            if pfad == "/app.js":  # der Server wurde zwischen Startseite und Skript ausgetauscht
                with mock.patch.object(server, "oberflaeche_version", return_value="andere-version"):
                    return original(selbst, pfad)
            return original(selbst, pfad)

        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        with mock.patch.object(server.Anfrage, "_statisch", statisch):
            seite.reload()
            seite.get_by_text("Stand unbekannt").wait_for()
            seite.get_by_role("button", name="Erneut versuchen").wait_for()

    def test_hinweis_nutzt_die_version_der_geladenen_startseite_auch_online(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        seite.reload()  # frisch vom Server, nicht aus dem Zwischenspeicher
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        with mock.patch.object(server, "oberflaeche_version", return_value="v2-neu"):
            # Ein erneuter Abruf von app.js würde jetzt schon v2 melden; maßgeblich ist die Version der geladenen Seite.
            seite.evaluate("window.dispatchEvent(new Event('online'))")
            seite.get_by_text("Neue Version von homebase verfügbar.").wait_for()


    def test_abgebrochene_uebertragung_des_startskripts_zeigt_startfehler(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        original = server.Anfrage._statisch

        def statisch(selbst, pfad):
            if pfad == "/app.js":  # Kopfzeilen mit HTTP 200, danach bricht die Verbindung mitten im Inhalt ab
                inhalt = (server.STATIC / "app.js").read_bytes()
                selbst._kopfzeilen(200, server.STATIC_TYPEN[".js"], len(inhalt), {"Cache-Control": "no-cache"})
                selbst.wfile.write(inhalt[:200])
                selbst.wfile.flush()
                selbst.close_connection = True
                return selbst.connection.shutdown(2)
            return original(selbst, pfad)

        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 375, "height": 812}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        with mock.patch.object(server.Anfrage, "_statisch", statisch):
            seite.reload()
            seite.get_by_text("Stand unbekannt").wait_for()
            seite.get_by_role("button", name="Erneut versuchen").wait_for()


    def test_woche_ist_offline_unter_jedem_datum_der_woche_verfuegbar(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 1366, "height": 800}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill(CODE)
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag").or_(seite.get_by_role("heading", name="Heute")).first.wait_for()
        seite.goto(basis + "#/woche/2026-12-01")
        seite.get_by_role("heading", name="Woche").first.wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        kontext.set_offline(True)
        seite.goto(basis + "#/woche/2026-12-02")
        seite.get_by_text("angezeigt wird der Stand von").wait_for()
        self.assertEqual(seite.get_by_text("Keine Verbindung. Stand unbekannt.").count(), 0)

    def test_offene_ansicht_verwirft_den_stand_nach_sieben_tagen(self):
        sv = server_starten()
        self.addCleanup(sv.server_close)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        kontext = self.browser.new_context(viewport={"width": 1366, "height": 800}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        seite.goto(basis)
        seite.get_by_label("Zugangscode").fill("pwa-test-familie-01")
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute", exact=True).wait_for()
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        kontext.set_offline(True)
        seite.reload()
        seite.get_by_text("angezeigt wird der Stand von").wait_for()
        # Die Seitenuhr geht acht Tage vor; das offene Fenster zeichnet den Stand neu.
        seite.evaluate("""() => {
            const Echt = Date;
            window.Date = class extends Echt {
                constructor(...a) { if (a.length) super(...a); else super(Echt.now() + 8 * 864e5); }
                static now() { return Echt.now() + 8 * 864e5; }
            };
            window.dispatchEvent(new Event('offline'));
        }""")
        seite.get_by_text("Keine Verbindung. Stand unbekannt.").wait_for()
        self.assertIsNone(seite.evaluate("localStorage.getItem('homebase-letzter-stand')"))


if __name__ == "__main__":
    unittest.main()
