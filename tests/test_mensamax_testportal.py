"""MensaMax-Lesedienst Ende zu Ende gegen ein erfundenes, lokales Portal (Anmeldung, Rahmen, Wochenseite, Buchen).

Anders als die übrigen Browsertests startet hier der Lesedienst selbst den Browser (``mensamax.lesen`` und
``mensamax.buchen`` mit dem Kanal aus ``HOMEBASE_BROWSER_KANAL``). So prüft die CI im Container-Image, dass der
dort installierte Chromium als Nutzer ohne Root-Rechte, mit schreibgeschütztem Dateisystem und nur ``/tmp`` als
beschreibbarem Ordner lesen, bestellen und abbestellen kann (``.github/workflows/qa.yml``, Job „Docker“).

Das Portal ist frei erfunden und bildet nur die Merkmale nach, auf die sich ``homebase/bestellkern/mensamax.py`` stützt.
Keine echten Konten, keine Netzwerkzugriffe nach außen.
"""
from __future__ import annotations

import html
import json
import os
import secrets
import socket
import threading
import unittest
from datetime import date, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from homebase import abruf, regeln
from homebase.bestellkern import automatik, mensamax, seitencheck
from homebase.quellen.konfiguration import MensaMaxKonto

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    sync_playwright = None

PFLICHT = os.environ.get("HOMEBASE_UI_PFLICHT") == "1"
MO = date(2026, 12, 7)
PREIS = 380
ANNA = MensaMaxKonto("anna", "Testprojekt", "Kita Sonnenschein", "anna-test")
BEN = MensaMaxKonto("ben", "Testprojekt", "Kita Sonnenschein", "ben-test")
KENNWOERTER = {"anna-test": "kennwort-anna", "ben-test": "kennwort-ben"}
GIF = "data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw=="


class Portal:
    """Zustand des erfundenen Portals: bestellte Tage je Benutzer und jeder Klick auf Bestellen/Stornieren."""

    def __init__(self):
        self.bestellt: dict[str, set[date]] = {b: set() for b in KENNWOERTER}
        self.klicks: list[tuple[str, date]] = []
        self.aenderung: set[str] = set()  # Änderungen der Seite (Seitencheck): ohne_loginfeld, ohne_menuepunkt, ohne_wochenanzeige, ohne_markierung, anderes_menue, ohne_aktionen, ohne_zellen
        self.dialogtexte: dict[str, str] = {}  # Benutzer -> abweichende Bestätigungsfrage
        self.hinweise: dict[str, str] = {}  # Benutzer -> schwebender Hinweis statt Rückfrage nach dem Klick (keine Änderung)
        self.rahmen_hinweise: dict[str, str] = {}  # Benutzer -> Hinweis in einem neuen eingebetteten Rahmen (iframe), keine Änderung
        self.vorfragen: dict[str, str] = {}  # Benutzer -> zusätzliche Frage vor der Bestätigungsfrage desselben Klicks (Antwort egal)
        self.aenderung_je: dict[str, set[str]] = {}  # Benutzer -> Änderungen nur auf dessen Wochenseite
        self.sitzungen: dict[str, str] = {}
        self.sperre = threading.Lock()


def _woche_text(start: date, anders: bool = False) -> str:
    if anders:
        return f"Woche ab {start:%Y-%m-%d}"
    return f"{start:%d.%m.%Y} - {start + timedelta(days=6):%d.%m.%Y}"


class Anfrage(BaseHTTPRequestHandler):
    portal: Portal

    def log_message(self, *args):  # Testausgabe ruhig halten
        pass

    def _senden(self, status: int, inhalt: str = "", kopf: dict | None = None):
        daten = inhalt.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(daten)))
        for name, wert in (kopf or {}).items():
            self.send_header(name, wert)
        self.end_headers()
        self.wfile.write(daten)

    def _benutzer(self) -> str | None:
        keks = SimpleCookie(self.headers.get("Cookie", ""))
        return self.portal.sitzungen.get(keks["sid"].value) if "sid" in keks else None

    def _anmeldeseite(self, hinweis: str = ""):
        felder = "".join(f'<label>{n}<input id="{n}" name="{n}"></label>' for n in ("tbxProjekt", "tbxEinrichtung", "tbxBenutzername")
                         if not (n == "tbxEinrichtung" and "ohne_loginfeld" in self.portal.aenderung))
        self._senden(200, f"""<!doctype html><html><body><form method="post" action="/Login.aspx">{felder}
            <label>Kennwort<input id="tbxKennwort" name="tbxKennwort" type="password"></label>
            <input type="submit" id="btnLogin" value="Anmelden"><p>{html.escape(hinweis)}</p></form></body></html>""")

    def do_GET(self):
        teile = urlsplit(self.path)
        if teile.path == "/Login.aspx":
            return self._anmeldeseite()
        if teile.path == "/Umleiten.aspx" and self.portal.umleiten:  # nur für den Test der Netzsperre
            return self._senden(302, kopf={"Location": self.portal.umleiten})
        benutzer = self._benutzer()
        if benutzer is None:
            return self._senden(303, kopf={"Location": "/Login.aspx"})
        if teile.path == "/Main.aspx":
            return self._senden(200, """<!doctype html><html><frameset rows="60,*">
                <frame name="logoFrame" src="/Logo.aspx"><frameset cols="180,*">
                <frame name="navigationFrame" src="/Nav.aspx"><frame name="contentFrame" src="/Start.aspx">
                </frameset></frameset></html>""")
        if teile.path == "/Logo.aspx":
            return self._senden(200, f"""<!doctype html><html><body><a href="/PlanForm.aspx" target="contentFrame">
                <img alt="{"Bestellen und Stornieren" if "ohne_menuepunkt" in self.portal.aenderung else "Essen bestellen / stornieren"}" src="{GIF}" width="40" height="40"></a></body></html>""")
        if teile.path == "/Nav.aspx":
            return self._senden(200, f"""<!doctype html><html><body><table><tr><td>Ihr Benutzername:</td></tr>
                <tr><td>{html.escape(benutzer)}</td></tr></table></body></html>""")
        if teile.path == "/Start.aspx":
            return self._senden(200, "<!doctype html><html><body>Willkommen</body></html>")
        if teile.path == "/PlanForm.aspx":
            woche = parse_qs(teile.query).get("woche", [MO.isoformat()])[0]
            return self._wochenseite(benutzer, mensamax.montag(date.fromisoformat(woche)))
        return self._senden(404, "nicht gefunden")

    def _wochenseite(self, benutzer: str, start: date):
        with self.portal.sperre:
            bestellt = set(self.portal.bestellt[benutzer])
            frage = self.portal.dialogtexte.get(benutzer)
            vorfrage = self.portal.vorfragen.get(benutzer)
            hinweis = self.portal.hinweise.get(benutzer)
            rahmen_hinweis = self.portal.rahmen_hinweise.get(benutzer)
            aenderung = set(self.portal.aenderung) | self.portal.aenderung_je.get(benutzer, set())
        zellen = ""
        for i in range(0 if "ohne_zellen" in aenderung else 5):
            tag = start + timedelta(days=i)
            gewaehlt = tag in bestellt
            zellen += (f'<td id="td{tag:%Y%m%d}_{i + 1}" class="speiseplan-menue{" tdSelected" if gewaehlt else ""}">'
                       f'<ul><li>Gemüsesuppe {i + 1}<sup class="zusatzstoffe">1</sup></li></ul>'
                       f'<span class="menue-preis">{PREIS // 100},{PREIS % 100:02d} €</span>'
                       f'<table><tr><td title="{"Aktion" if "ohne_aktionen" in aenderung else "Stornieren" if gewaehlt else "Bestellen"}" onclick="klick(this)">●</td></tr></table></td>')
        self._senden(200, f"""<!doctype html><html><body>
            <form method="get" action="/PlanForm.aspx">
              <button id="btnZurueck" name="woche" value="{start - timedelta(days=7)}">Zurück</button>
              <span id="{"lblZeitraum" if "ohne_wochenanzeige" in aenderung else "lblWoche"}">{_woche_text(start, "anderes_datumsformat" in aenderung)}</span>
              <button id="btnVor" name="woche" value="{start + timedelta(days=7)}">Vor</button>
            </form>
            <span class="{"nichts" if "ohne_markierung" in aenderung else "tdselected"}"></span><span>= bereits bestellt</span>
            <span id="lblKontostand">Guthaben 40,00 €</span>
            <table><tr><td class="menueCell">{"Mittagessen neu" if "anderes_menue" in aenderung else "Tagesessen Kita"}</td>{zellen}</tr></table>
            <script>
              async function klick(knopf) {{
                const zelle = knopf.closest('.speiseplan-menue');
                const bestellt = zelle.classList.contains('tdSelected');
                const hinweistext = {json.dumps(hinweis)};
                if (hinweistext) {{
                  const feld = document.createElement('div');
                  feld.style.position = 'fixed';
                  feld.textContent = hinweistext;
                  document.body.append(feld);
                  return;
                }}
                const rahmenText = {json.dumps(rahmen_hinweis)};
                if (rahmenText) {{
                  const rahmen = document.createElement('iframe');
                  rahmen.name = 'meldungFrame';
                  rahmen.style.position = 'fixed';
                  rahmen.srcdoc = '<p>' + rahmenText + '</p>';
                  document.body.append(rahmen);
                  return;
                }}
                const vorfrage = {json.dumps(vorfrage)};
                if (vorfrage) confirm(vorfrage);
                if (!confirm({json.dumps(frage)} || (bestellt ? 'Wollen Sie die Bestellung wirklich stornieren?' : 'Wollen Sie wirklich bestellen?'))) return;
                await fetch('/Klick.aspx?id=' + zelle.id, {{method: 'POST'}});
                location.reload();
              }}
            </script></body></html>""")

    def do_POST(self):
        teile = urlsplit(self.path)
        laenge = int(self.headers.get("Content-Length") or 0)
        roh = self.rfile.read(laenge).decode("utf-8") if laenge else ""
        if teile.path == "/Login.aspx":
            werte = {k: v[0] for k, v in parse_qs(roh).items()}
            benutzer = werte.get("tbxBenutzername", "")
            if (werte.get("tbxProjekt"), werte.get("tbxEinrichtung")) != ("Testprojekt", "Kita Sonnenschein") \
                    or KENNWOERTER.get(benutzer) != werte.get("tbxKennwort"):
                return self._anmeldeseite("Anmeldung fehlgeschlagen")
            sid = secrets.token_hex(16)
            self.portal.sitzungen[sid] = benutzer
            return self._senden(303, kopf={"Location": "/Main.aspx", "Set-Cookie": f"sid={sid}; Path=/; HttpOnly"})
        benutzer = self._benutzer()
        if teile.path == "/Klick.aspx" and benutzer:
            zelle = parse_qs(teile.query).get("id", [""])[0]
            tag = date(int(zelle[2:6]), int(zelle[6:8]), int(zelle[8:10]))
            with self.portal.sperre:
                self.portal.klicks.append((benutzer, tag))
                self.portal.bestellt[benutzer].symmetric_difference_update({tag})
            return self._senden(200, "ok")
        return self._senden(403, "verboten")


class Geheim:
    """Erfundener Kennwortspeicher: Namen wie im echten Speicher, Werte nur für das Testportal."""

    def __init__(self, werte: dict[str, str]):
        self.werte = werte

    def lesen(self, name: str) -> str | None:
        return self.werte.get(name)


def browser_kanal() -> str | None:
    """Wie im Betrieb (abruf.py, server.py): HOMEBASE_BROWSER_KANAL, Standard Microsoft Edge, leer = Chromium von Playwright."""
    return os.environ.get("HOMEBASE_BROWSER_KANAL", "msedge") or None


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class LesedienstGegenTestportal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        kanal = browser_kanal()
        with sync_playwright() as pw:
            try:
                pw.chromium.launch(channel=kanal, headless=True).close()
                cls.ersatz = None
            except Exception:  # noqa: BLE001
                # Lokal ohne Edge: ersatzweise ein angegebener Chromium (HOMEBASE_TEST_BROWSER). Im Image und in der CI Pflicht.
                eigener = os.environ.get("HOMEBASE_TEST_BROWSER")
                if PFLICHT or not eigener:
                    if PFLICHT:
                        raise
                    raise unittest.SkipTest("Kein Browser startbar")
                cls.ersatz = eigener

    def setUp(self):
        # Das Testportal antwortet in Millisekunden: Fälle ohne Zielzustand nach dem Klick warten nicht die vollen 10 s des Betriebs.
        kurz = patch.object(mensamax, "NACH_KLICK_SEKUNDEN", 3.0)
        kurz.start()
        self.addCleanup(kurz.stop)
        heute = patch.object(mensamax, "berliner_datum", lambda: MO - timedelta(days=1))  # die Beispielwochen liegen immer in der Zukunft
        heute.start()
        self.addCleanup(heute.stop)
        self.portal = Portal()
        handler = type("PortalAnfrage", (Anfrage,), {"portal": self.portal})
        self.web = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.web.daemon_threads = True
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.addCleanup(self.web.server_close)
        self.addCleanup(self.web.shutdown)
        self.start_url = f"http://127.0.0.1:{self.web.server_address[1]}/Login.aspx"
        self.geheim = Geheim({ANNA.geheimnis: KENNWOERTER["anna-test"], BEN.geheimnis: KENNWOERTER["ben-test"]})
        self.browser_sperren()
        self.netz_sperren()

    def browser_sperren(self):
        """Sperre im Browser selbst, unabhängig von Playwright-Routen (die Weiterleitungen nicht sehen, Review PR #17):
        Jede Verbindung außer zum Testportal geht an einen Proxy, der keine Verbindung annimmt, auch zu anderen lokalen
        Ports und nach einer HTTP-Weiterleitung. Gilt in jedem Lauf (lokal, Linux, Windows); der Docker-Job sperrt das Netz
        zusätzlich."""
        from playwright.sync_api._generated import BrowserType
        tot = socket.socket()  # gebunden, aber ohne listen(): jede Verbindung wird sofort abgelehnt
        tot.bind(("127.0.0.1", 0))
        self.addCleanup(tot.close)
        sperre = [f"--proxy-server=http://127.0.0.1:{tot.getsockname()[1]}",
                  f"--proxy-bypass-list=<-loopback>;127.0.0.1:{self.web.server_address[1]}"]
        original, ersatz = BrowserType.launch, self.ersatz

        def gesperrt(browsertyp, **optionen):
            optionen["args"] = [*optionen.get("args", []), *sperre]
            if ersatz:  # lokal ohne Edge: angegebener Chromium
                optionen.pop("channel", None)
                optionen["executable_path"] = ersatz
            return original(browsertyp, **optionen)

        muster = patch.object(BrowserType, "launch", gesperrt)
        muster.start()
        self.addCleanup(muster.stop)

    def netz_sperren(self):
        """Zweite Sperre mit Protokoll: Jeder Browserkontext des Lesedienstes darf von der ersten Anfrage an nur das lokale
        Testportal erreichen; alles andere wird abgebrochen und hier vermerkt (lässt den Test scheitern)."""
        from playwright.sync_api._generated import Browser
        erlaubt = f"http://127.0.0.1:{self.web.server_address[1]}/"
        self.fremd = []
        original = Browser.new_context

        def nur_portal(browser, **optionen):
            kontext = original(browser, **optionen)

            def pruefen(route):
                if route.request.url.startswith(erlaubt):
                    route.continue_()
                else:
                    self.fremd.append(route.request.url)
                    route.abort()

            kontext.route("**/*", pruefen)
            return kontext

        muster = patch.object(Browser, "new_context", nur_portal)
        muster.start()
        self.addCleanup(muster.stop)
        self.addCleanup(lambda: self.assertEqual(self.fremd, [], "Anfrage außerhalb des Testportals"))

    def test_fremde_adresse_wird_nie_erreicht(self):
        # Gegenprobe zur Sperre mit einer erfundenen Adresse (wie ein verlorenes start_url): Die Anfrage wird abgebrochen.
        with patch.object(mensamax, "ZEITLIMIT_MS", 2000):
            ergebnis = mensamax.lesen([ANNA], self.geheim, [MO], browser_kanal(), start_url="http://mensamax.invalid/Login.aspx")
        self.assertNotIsInstance(ergebnis["anna"]["wochen"][MO], dict)
        self.assertEqual(self.fremd, ["http://mensamax.invalid/Login.aspx"])
        self.assertEqual(self.portal.klicks, [])
        self.fremd.clear()

    def test_weiterleitung_zu_einem_anderen_ziel_wird_nie_erreicht(self):
        # Review PR #17: Routen sehen Weiterleitungen nicht. Das Testportal leitet auf einen zweiten lokalen Server um;
        # die Sperre im Browser lässt die Verbindung dorthin nicht zu.
        erreicht = []
        zweiter = ThreadingHTTPServer(("127.0.0.1", 0), type("Zweiter", (Anfrage,), {
            "portal": self.portal, "do_GET": lambda anfrage: (erreicht.append(anfrage.path), anfrage._senden(200, "fremd"))}))
        threading.Thread(target=zweiter.serve_forever, daemon=True).start()
        self.addCleanup(zweiter.server_close)
        self.addCleanup(zweiter.shutdown)
        self.portal.umleiten = f"http://127.0.0.1:{zweiter.server_address[1]}/Login.aspx"
        with patch.object(mensamax, "ZEITLIMIT_MS", 2000):
            ergebnis = mensamax.lesen([ANNA], self.geheim, [MO], browser_kanal(),
                                      start_url=self.start_url.replace("/Login.aspx", "/Umleiten.aspx"))
        self.assertNotIsInstance(ergebnis["anna"]["wochen"][MO], dict)
        self.assertEqual(erreicht, [])
        self.assertEqual(self.portal.klicks, [])

    def lesen(self, konten, wochen):
        return mensamax.lesen(konten, self.geheim, wochen, browser_kanal(), start_url=self.start_url)

    def buchen(self, kind_konto, tage, aktion):
        gesendet = []
        auftraege = {kind_konto.kind: {MO: {t: PREIS for t in tage}}}
        ergebnis = mensamax.buchen([kind_konto], self.geheim, auftraege, aktion, lambda kind, tag: gesendet.append((kind, tag)),
                                   browser_kanal(), start_url=self.start_url)
        return ergebnis[kind_konto.kind]["wochen"][MO], gesendet

    def test_liest_zwei_kinder_und_zwei_wochen(self):
        self.portal.bestellt["anna-test"] = {MO, MO + timedelta(days=2)}
        self.portal.bestellt["ben-test"] = {MO + timedelta(days=8)}
        ergebnis = self.lesen([ANNA, BEN], [MO, MO + timedelta(days=7)])
        anna = ergebnis["anna"]["wochen"][MO]
        B, N, K = regeln.BESTELLT, regeln.NICHT_BESTELLT, regeln.KEIN_ANGEBOT
        self.assertIsInstance(anna, dict, anna)
        self.assertEqual([t["status"] for t in anna["tage"]],
                         [B, N, B, N, N, K, K])
        self.assertEqual((anna["tage"][0]["gericht"], anna["tage"][0]["preis_cent"], anna["guthaben_cent"]), ("Gemüsesuppe 1", PREIS, 4000))
        ben = ergebnis["ben"]["wochen"]
        self.assertEqual(ben[MO]["tage"][1]["status"], regeln.NICHT_BESTELLT)
        self.assertEqual(ben[MO + timedelta(days=7)]["tage"][1]["status"], regeln.BESTELLT)
        self.assertEqual(self.portal.klicks, [])  # Lesen klickt nie auf Bestellen oder Stornieren

    def test_falsches_kennwort_betrifft_nur_dieses_kind(self):
        self.geheim.werte[BEN.geheimnis] = "falsch"
        with patch.object(mensamax, "ZEITLIMIT_MS", 2000):
            ergebnis = self.lesen([ANNA, BEN], [MO])
        self.assertIsInstance(ergebnis["anna"]["wochen"][MO], dict)
        self.assertIn("Anmeldung fehlgeschlagen", ergebnis["ben"]["wochen"][MO])

    AENDERUNGEN = {"ohne_loginfeld": "Anmeldefeld Einrichtung", "ohne_menuepunkt": "Menüpunkt", "ohne_wochenanzeige": "Wochenanzeige",
                   "ohne_markierung": "Markierung", "anderes_menue": "Menüzeile", "ohne_aktionen": "Aktionen",
                   "ohne_zellen": "Keine Menüzellen", "anderes_datumsformat": "Datumsformat"}

    def test_geaenderte_seite_stoppt_lesen_und_bestellen_und_pausiert_die_automatik(self):
        from .test_seitencheck import JETZT, speicher_mit_zwei_kindern
        dienstag = MO + timedelta(days=1)
        for aenderung, wort in self.AENDERUNGEN.items():
            with self.subTest(aenderung=aenderung):
                self.portal.aenderung = {aenderung}
                speicher, _ = speicher_mit_zwei_kindern(self)
                with patch.object(mensamax, "ZEITLIMIT_MS", 1500):
                    gelesen = self.lesen([ANNA], [MO])
                    gebucht = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {dienstag: PREIS}}}, "bestellen",
                                              lambda kind, tag: self.fail("gesendet"), browser_kanal(), start_url=self.start_url)
                text = gebucht["anna"]["wochen"][MO]
                self.assertTrue(seitencheck.ist_seitenfehler(text), text)
                self.assertIn(wort, text)
                self.assertTrue(seitencheck.ist_seitenfehler(gelesen["anna"]["wochen"][MO]), gelesen["anna"]["wochen"][MO])
                self.assertEqual((self.portal.klicks, self.portal.bestellt["anna-test"]), ([], set()))  # nie eine Buchung
                abruf.seite_pruefen(speicher, gebucht, JETZT)
                self.assertIn(wort, automatik.pause_grund(speicher))
                vorschau = {"anzahl": 1, "summe_cent": 380, "kinder": [{"kind": "anna", "tage": [
                    {"datum": dienstag.isoformat(), "art": "bestellen", "text": "", "preis_cent": 380}]}]}
                automatik.vorschau_begrenzen(vorschau, 450, set(), pause=automatik.pause_grund(speicher))
                self.assertEqual((vorschau["anzahl"], vorschau["kinder"][0]["tage"][0]["art"]), (0, "pruefen"))

    def test_seitenaenderung_stoppt_den_ganzen_lauf_auch_fuer_weitere_wochen_und_kinder(self):
        aufrufe = []

        class Portal(mensamax.Portal):
            def buchen_woche(self, start, tage, aktion, vor_senden, klick_sperre=None):
                aufrufe.append(start)
                raise mensamax.SeitenFehler([seitencheck.MARKIERUNG])  # nur die erste Woche des ersten Kindes sieht die Änderung

        naechste = MO + timedelta(days=7)
        auftraege = {"anna": {MO: {MO + timedelta(days=1): PREIS}, naechste: {naechste + timedelta(days=1): PREIS}},
                     "ben": {MO: {MO + timedelta(days=1): PREIS}}}
        ergebnis = mensamax.buchen([ANNA, BEN], self.geheim, auftraege, "bestellen", lambda kind, tag: self.fail("gesendet"),
                                   browser_kanal(), start_url=self.start_url, portal=Portal)
        self.assertEqual(aufrufe, [MO])  # nur ein Aufruf im ganzen Lauf
        for kind, woche in ((k, w) for k, d in auftraege.items() for w in d):
            text = ergebnis[kind]["wochen"][woche]
            self.assertTrue(seitencheck.ist_seitenfehler(text), (kind, woche, text))
        self.assertEqual(self.portal.klicks, [])

    def test_seite_aendert_sich_nach_dem_senden_pausiert_und_laesst_den_tag_unklar(self):
        from .test_seitencheck import JETZT, speicher_mit_zwei_kindern
        dienstag = MO + timedelta(days=1)
        speicher, _ = speicher_mit_zwei_kindern(self)
        gesendet = []

        def vor_senden(kind, tag):
            gesendet.append((kind, tag))
            self.portal.aenderung = {"ohne_markierung"}  # ab dem Nachlesen ist die Seite anders

        with patch.object(mensamax, "ZEITLIMIT_MS", 1500):
            ergebnis = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {dienstag: PREIS}}}, "bestellen", vor_senden,
                                       browser_kanal(), start_url=self.start_url)
        wert = ergebnis["anna"]["wochen"][MO]
        self.assertEqual(gesendet, [("anna", dienstag)])
        self.assertTrue(seitencheck.ist_seitenfehler(wert["woche"]), wert["woche"])
        self.assertNotEqual(wert["tage"][dienstag]["ergebnis"], "bestaetigt")
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {MO: wert["woche"]}}}, JETZT)
        self.assertIsNotNone(automatik.pause_grund(speicher))

    def test_aktionen_verschwinden_nach_dem_ersten_klick_pausiert_und_laesst_tage_nicht_bestaetigt(self):
        from .test_seitencheck import JETZT, speicher_mit_zwei_kindern
        dienstag, mittwoch = MO + timedelta(days=1), MO + timedelta(days=2)
        speicher, _ = speicher_mit_zwei_kindern(self)

        def vor_senden(kind, tag):
            self.portal.aenderung = {"ohne_aktionen"}  # ab dem Nachlesen bietet die Seite keine Aktionen mehr an

        with patch.object(mensamax, "ZEITLIMIT_MS", 1500):
            ergebnis = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {dienstag: PREIS, mittwoch: PREIS}}}, "bestellen", vor_senden,
                                       browser_kanal(), start_url=self.start_url)
        wert = ergebnis["anna"]["wochen"][MO]
        self.assertIn(seitencheck.AKTIONEN, wert["woche"])
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {MO: wert["woche"]}}}, JETZT)
        self.assertIn(seitencheck.AKTIONEN, automatik.pause_grund(speicher))

    def test_seitenfehler_zwischen_den_klicks_stoppt_die_restlichen_tage_und_bleibt_im_ergebnis(self):
        tage = [MO + timedelta(days=i) for i in (1, 2, 3)]
        original = mensamax.Portal._schnappschuss
        aufrufe = []

        def schnappschuss(portal, start):
            aufrufe.append(start)
            if len(aufrufe) == 2:  # erster Schnappschuss vor Tag 2 (nach dem ersten Klick): Seite geändert
                raise mensamax.SeitenFehler([seitencheck.MARKIERUNG])
            return original(portal, start)  # danach wieder lesbar

        gesendet = []
        with patch.object(mensamax.Portal, "_schnappschuss", schnappschuss):
            ergebnis = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {t: PREIS for t in tage}}}, "bestellen",
                                       lambda kind, tag: gesendet.append(tag), browser_kanal(), start_url=self.start_url)
        wert = ergebnis["anna"]["wochen"][MO]
        self.assertEqual(gesendet, [tage[0]])  # Tag 3 wird nicht mehr gesendet
        self.assertTrue(seitencheck.ist_seitenfehler(wert["woche"]), wert["woche"])
        self.assertEqual(self.portal.bestellt["anna-test"], {tage[0]})

    def test_seitenfehler_im_wochenergebnis_stoppt_weitere_kinder(self):
        from .test_seitencheck import JETZT  # noqa: F401
        dienstag = MO + timedelta(days=1)
        gesendet = []

        def vor_senden(kind, tag):
            gesendet.append(kind)
            self.portal.aenderung = {"ohne_markierung"}  # nach dem Klick von Anna ist die Seite anders

        with patch.object(mensamax, "ZEITLIMIT_MS", 1500):
            ergebnis = mensamax.buchen([ANNA, BEN], self.geheim,
                                       {"anna": {MO: {dienstag: PREIS}}, "ben": {MO: {dienstag: PREIS}}}, "bestellen", vor_senden,
                                       browser_kanal(), start_url=self.start_url)
        self.assertEqual(gesendet, ["anna"])  # für Ben wird nichts mehr gesendet
        self.assertTrue(seitencheck.ist_seitenfehler(ergebnis["anna"]["wochen"][MO]["woche"]))
        self.assertTrue(seitencheck.ist_seitenfehler(ergebnis["ben"]["wochen"][MO]))
        self.assertEqual(self.portal.bestellt["ben-test"], set())

    def test_seitenfehler_zwischen_den_klicks_bleibt_bei_timeout_im_schlussabruf_erhalten(self):
        tage = [MO + timedelta(days=i) for i in (1, 2)]
        original = mensamax.Portal._schnappschuss
        aufrufe = []

        def schnappschuss(portal, start):
            aufrufe.append(start)
            if len(aufrufe) == 2:
                raise mensamax.SeitenFehler([seitencheck.MARKIERUNG])  # zwischen den Klicks
            if len(aufrufe) == 3:
                raise TimeoutError("Schlussabruf")  # gewöhnlicher Fehler beim Nachlesen
            return original(portal, start)

        with patch.object(mensamax.Portal, "_schnappschuss", schnappschuss):
            ergebnis = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {t: PREIS for t in tage}}}, "bestellen",
                                       lambda kind, tag: None, browser_kanal(), start_url=self.start_url)
        self.assertTrue(seitencheck.ist_seitenfehler(ergebnis["anna"]["wochen"][MO]["woche"]), ergebnis["anna"]["wochen"][MO]["woche"])

    def test_voruebergehend_fehlende_aktionen_zwischen_den_klicks_stoppen_den_lauf(self):
        tage = [MO + timedelta(days=i) for i in (1, 2, 3)]
        original = mensamax.Portal._schnappschuss
        aufrufe = []

        def schnappschuss(portal, start):
            aufrufe.append(start)
            ergebnis = original(portal, start)
            if len(aufrufe) == 2:  # nur der frische Schnappschuss vor Tag 2: keine Aktionen
                for i in ergebnis[0]["items"]:
                    i["aktionen"] = []
            return ergebnis

        gesendet = []
        with patch.object(mensamax.Portal, "_schnappschuss", schnappschuss):
            ergebnis = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {t: PREIS for t in tage}}}, "bestellen",
                                       lambda kind, tag: gesendet.append(tag), browser_kanal(), start_url=self.start_url)
        self.assertEqual(gesendet, [tage[0]])  # Tag 3 wird trotz zurückgekehrter Aktionen nicht gesendet
        self.assertTrue(seitencheck.ist_seitenfehler(ergebnis["anna"]["wochen"][MO]["woche"]))

    def test_fehlende_aktionen_nur_beim_zweiten_kind_pausieren_schon_beim_abruf(self):
        from .test_seitencheck import JETZT, speicher_mit_zwei_kindern
        speicher, _ = speicher_mit_zwei_kindern(self)
        self.portal.aenderung_je["ben-test"] = {"ohne_aktionen"}
        gelesen = self.lesen([ANNA, BEN], [MO])
        self.assertIsInstance(gelesen["anna"]["wochen"][MO], dict)
        self.assertTrue(seitencheck.ist_seitenfehler(gelesen["ben"]["wochen"][MO]), gelesen["ben"]["wochen"][MO])
        self.assertIn(seitencheck.AKTIONEN, gelesen["ben"]["wochen"][MO])
        abruf.seite_pruefen(speicher, gelesen, JETZT)
        self.assertIn(seitencheck.AKTIONEN, automatik.pause_grund(speicher))  # die Automatik bestellt auch für Anna nicht
        self.assertEqual(self.portal.klicks, [])
        self.portal.aenderung_je.clear()  # wieder vollständig: die Pause endet mit dem nächsten Abruf
        abruf.seite_pruefen(speicher, self.lesen([ANNA, BEN], [MO]), JETZT)
        self.assertIsNone(automatik.pause_grund(speicher))

    def test_gesperrte_woche_ohne_aktionen_ist_beim_abruf_keine_seitenaenderung(self):
        auswertung = {"tage": [], "aktionen_sichtbar": None}
        schnappschuss = {"items": [{"id": f"td{MO:%Y%m%d}_1", "category": mensamax.MENUE, "classes": ["speiseplan-menue", "tddisabled"],
                                    "aktionen": []}]}
        portal = mensamax.Portal.__new__(mensamax.Portal)
        with patch.object(mensamax.Portal, "_schnappschuss", return_value=(schnappschuss, auswertung)):
            self.assertIs(portal.woche_lesen(MO), auswertung)

    def test_nach_unbekannter_frage_wird_auch_die_folgende_frage_desselben_klicks_abgebrochen(self):
        self.portal.vorfragen["anna-test"] = "Möchten Sie zusätzlich ein Getränk bestellen?"
        dienstag = MO + timedelta(days=1)
        woche, gesendet = self.buchen(ANNA, [dienstag], "bestellen")
        self.assertEqual(gesendet, [("anna", dienstag)])
        self.assertEqual((self.portal.klicks, self.portal.bestellt["anna-test"]), ([], set()))  # zweite (bekannte) Frage abgebrochen
        self.assertNotEqual(woche["tage"][dienstag]["ergebnis"], "bestaetigt")

    def test_unbekannter_hinweis_nach_dem_klick_wird_im_echten_frame_gelesen(self):
        # Review PR #50: Im echten Portal ist der Inhaltsframe ein FrameLocator; die Diagnose muss dort laufen, nicht nur auf einer Page.
        self.portal.hinweise["anna-test"] = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        self.portal.bestellt["anna-test"] = {MO + timedelta(days=1)}
        dienstag = MO + timedelta(days=1)
        woche, gesendet = self.buchen(ANNA, [dienstag], "abbestellen")
        self.assertEqual(gesendet, [("anna", dienstag)])
        self.assertEqual(woche["tage"][dienstag]["ergebnis"], "nicht_gebucht")
        self.assertIn("MensaMax zeigte nach dem Klick: „Eine Stornierung ist an diesem Tag nicht mehr möglich.“ (nicht ausgewertet)",
                      woche["tage"][dienstag]["grund"])
        self.assertEqual(self.portal.klicks, [])  # der Hinweis ersetzte den Klick auf dem Server
        self.assertEqual(self.portal.bestellt["anna-test"], {dienstag})

    def test_hinweis_in_einem_anderen_rahmen_wird_mit_rahmen_genannt(self):
        # Nutzer 16.12.2026 (abends): MensaMax zeigt die Fristmeldung, homebase fand im Inhaltsrahmen nichts. Die Diagnose liest
        # alle Rahmen der Seite; die festen Rahmen (Logo, Navigation) waren schon vorher da und fehlen in der Meldung.
        dienstag = MO + timedelta(days=1)
        self.portal.rahmen_hinweise["anna-test"] = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        self.portal.bestellt["anna-test"] = {dienstag}
        woche, gesendet = self.buchen(ANNA, [dienstag], "abbestellen")
        grund = woche["tage"][dienstag]["grund"]
        self.assertEqual(woche["tage"][dienstag]["ergebnis"], "nicht_gebucht")
        self.assertIn("MensaMax zeigte nach dem Klick: „(Rahmen meldungFrame) Eine Stornierung ist an diesem Tag nicht mehr möglich.“",
                      grund)
        self.assertNotIn("Benutzername", grund)
        self.assertEqual((self.portal.klicks, self.portal.bestellt["anna-test"]), ([], {dienstag}))

    def test_pause_endet_mit_der_naechsten_lesbaren_seite(self):
        from .test_seitencheck import JETZT, speicher_mit_zwei_kindern
        speicher, _ = speicher_mit_zwei_kindern(self)
        self.portal.aenderung = {"ohne_markierung"}
        with patch.object(mensamax, "ZEITLIMIT_MS", 1500):
            abruf.seite_pruefen(speicher, self.lesen([ANNA], [MO]), JETZT)
        self.assertIsNotNone(automatik.pause_grund(speicher))
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {MO: "Netzfehler"}}}, JETZT)  # anderer Fehler: Pause bleibt
        self.assertIsNotNone(automatik.pause_grund(speicher))
        self.portal.aenderung = set()
        abruf.seite_pruefen(speicher, self.lesen([ANNA], [MO]), JETZT)
        self.assertIsNone(automatik.pause_grund(speicher))

    def test_bestellen_abbestellen_und_wiederholen_ohne_zweiten_klick(self):
        dienstag, mittwoch = MO + timedelta(days=1), MO + timedelta(days=2)
        woche, gesendet = self.buchen(ANNA, [dienstag, mittwoch], "bestellen")
        self.assertEqual({t: e["ergebnis"] for t, e in woche["tage"].items()}, {dienstag: "bestaetigt", mittwoch: "bestaetigt"})
        self.assertEqual(gesendet, [("anna", dienstag), ("anna", mittwoch)])
        self.assertEqual(self.portal.bestellt["anna-test"], {dienstag, mittwoch})
        self.assertEqual(self.portal.bestellt["ben-test"], set())  # anderes Kind unberührt

        woche, gesendet = self.buchen(ANNA, [dienstag], "bestellen")  # wiederholt: schon bestellt, kein zweiter Klick
        self.assertEqual((woche["tage"][dienstag]["ergebnis"], gesendet), ("nicht_gebucht", []))
        self.assertIn("schon", woche["tage"][dienstag]["grund"])
        self.assertEqual(len(self.portal.klicks), 2)

        woche, gesendet = self.buchen(ANNA, [mittwoch], "abbestellen")
        self.assertEqual((woche["tage"][mittwoch]["ergebnis"], gesendet), ("bestaetigt", [("anna", mittwoch)]))
        self.assertEqual(self.portal.bestellt["anna-test"], {dienstag})
        self.assertEqual(len(self.portal.klicks), 3)

    def test_unbekannte_frage_stoppt_auch_die_uebrigen_kinder(self):
        self.portal.dialogtexte["anna-test"] = "Möchten Sie alle Bestellungen dieser Woche bestellen?"
        dienstag = MO + timedelta(days=1)
        gesendet = []
        auftraege = {k.kind: {MO: {dienstag: PREIS}} for k in (ANNA, BEN)}
        ergebnis = mensamax.buchen([ANNA, BEN], self.geheim, auftraege, "bestellen", lambda kind, tag: gesendet.append((kind, tag)),
                                   browser_kanal(), start_url=self.start_url)
        self.assertEqual(gesendet, [("anna", dienstag)])  # für Ben wird nicht einmal „gesendet“ gespeichert
        self.assertIsInstance(ergebnis["anna"]["wochen"][MO], dict)
        self.assertIn("unbekannte Bestätigungsfrage", ergebnis["ben"]["wochen"][MO])
        self.assertEqual((self.portal.bestellt["anna-test"], self.portal.bestellt["ben-test"], len(self.portal.klicks)), (set(), set(), 0))


if __name__ == "__main__":
    unittest.main()
