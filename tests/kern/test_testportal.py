# Herkunft: homebase tests/test_mensamax_testportal.py @ 8992995f8b05a3a8a94b32131ab6f118d0f7f2a6
# Angepasst für LunchLoop: Importe, Namen der Umgebungsvariablen (LUNCHLOOP_…), Texte; Portal.umleiten mit Standardwert.
"""MensaMax-Lesedienst Ende zu Ende gegen ein erfundenes, lokales Portal (Anmeldung, Rahmen, Wochenseite, Buchen).

Anders als die übrigen Browsertests startet hier der Lesedienst selbst den Browser (``mensamax.lesen`` und
``mensamax.buchen`` mit dem Kanal aus ``<APP>_BROWSER_KANAL`` (tests/kern/app.py), Standard Microsoft Edge). Die Tests prüfen Anmeldung,
Rahmen, Wochenseite, Bestellen und Abbestellen und, dass nie eine andere Adresse als das Testportal erreicht wird.

Das Portal ist frei erfunden und bildet nur die Merkmale nach, auf die sich ``bestellkern/mensamax.py`` stützt. Mit
``Portal.wie_mensamax`` entspricht die Wochenseite im Aufbau und Verhalten der echten (gelesen am 29.12.2026, siehe
``Anfrage._echte_wochenseite``); Namen, Gerichte und Preise bleiben erfunden. Keine echten Konten, keine Netzwerkzugriffe nach außen.
"""
from __future__ import annotations

import html
import json
import os
import secrets
import socket
import threading
import time
import unittest
from datetime import date, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, quote, urlsplit

from .app import UMGEBUNG, abruf, automatik, mensamax, regeln, seitencheck
from .hilfen import MensaMaxKonto

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    sync_playwright = None

PFLICHT = os.environ.get(f"{UMGEBUNG}_UI_PFLICHT") == "1"
MO = date(2026, 12, 7)
PREIS = 380
ANNA = MensaMaxKonto("anna", "Testprojekt", "Kita-Sonnenschein", "anna-test")
BEN = MensaMaxKonto("ben", "Testprojekt", "Kita-Sonnenschein", "ben-test")
KENNWOERTER = {"anna-test": "kennwort-anna", "ben-test": "kennwort-ben"}
GIF = "data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw=="


class Portal:
    """Zustand des erfundenen Portals: bestellte Tage je Benutzer und jeder Klick auf Bestellen/Stornieren."""

    def __init__(self):
        self.bestellt: dict[str, set[date]] = {b: set() for b in KENNWOERTER}
        self.klicks: list[tuple[str, date]] = []
        self.sitzungen: dict[str, str] = {}
        self.sperre = threading.Lock()
        self.umleiten = None
        self.aenderung: set[str] = set()  # Änderungen der Seite (Seitencheck): ohne_loginfeld, ohne_menuepunkt, ohne_wochenanzeige, ohne_markierung, anderes_menue, ohne_aktionen, ohne_zellen
        self.dialogtexte: dict[str, str] = {}  # Benutzer -> abweichende Bestätigungsfrage
        self.hinweise: dict[str, str] = {}  # Benutzer -> schwebender Hinweis statt Rückfrage nach dem Klick (keine Änderung)
        self.rahmen_hinweise: dict[str, str] = {}  # Benutzer -> Hinweis in einem neuen eingebetteten Rahmen (iframe), keine Änderung
        self.vorfragen: dict[str, str] = {}  # Benutzer -> zusätzliche Frage vor der Bestätigungsfrage desselben Klicks (Antwort egal)
        self.ohne_knopf: dict[str, set[date]] = {}  # Benutzer -> Tage ohne „Bestellen“/„Stornieren“ (z. B. nach Fristende)
        self.gesperrt: set[date] = set()  # Montage ganz gesperrter Wochen (z. B. Ferien): alle Zellen „tddisabled“, kein Knopf
        self.aenderung_je: dict[str, set[str]] = {}  # Benutzer -> Änderungen nur auf dessen Wochenseite
        # Ab hier nur mit wie_mensamax (Aufbau und Verhalten der echten Seite, siehe Anfrage._echte_wochenseite)
        self.wie_mensamax = False
        self.heute = MO - timedelta(days=1)
        self.andere_menues: dict[str, dict[date, str]] = {b: {} for b in KENNWOERTER}  # Benutzer -> Tag -> bestelltes anderes Menü
        self.geschlossen: dict[date, str] = {}  # Tage „Keine Ausgabe“ -> Grund
        self.frist_vorbei: set[date] = set()  # Abbestellen fragt erst nach („Ja“/„Nein“)
        self.antwortzeit = 0.0  # Sekunden bis zur Antwort auf eine Aktion (die Bestellung ist dann schon gespeichert)
        self.abreissen: str | None = None  # Aktionen bleiben ohne Antwort: "vorher" (nichts gespeichert) oder "nachher" (gespeichert)


def _woche_text(start: date, anders: bool = False) -> str:
    if anders:
        return f"Woche ab {start:%Y-%m-%d}"
    return f"{start:%d.%m.%Y} - {start + timedelta(days=6):%d.%m.%Y}"


WEITERE_MENUES = ("Tagesessen Krippe", "Allergikeressen", "Vegetarische Alternative")
FRISTFRAGE = ("Die Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für diesen Tag ist nicht mehr möglich."
              "<br>Wollen Sie diese Bestellung tatsächlich löschen?")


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
            werte = {k: v[0] for k, v in parse_qs(teile.query).items()}
            start = mensamax.montag(date.fromisoformat(werte.get("woche", MO.isoformat())))
            if self.portal.wie_mensamax:
                return self._echte_aktion(benutzer, start, werte) if "action" in werte else self._echte_wochenseite(benutzer, start)
            return self._wochenseite(benutzer, start)
        return self._senden(404, "nicht gefunden")

    def _wochenseite(self, benutzer: str, start: date):
        with self.portal.sperre:
            bestellt = set(self.portal.bestellt[benutzer])
            frage = self.portal.dialogtexte.get(benutzer)
            vorfrage = self.portal.vorfragen.get(benutzer)
            hinweis = self.portal.hinweise.get(benutzer)
            rahmen_hinweis = self.portal.rahmen_hinweise.get(benutzer)
            ohne_knopf = set(self.portal.ohne_knopf.get(benutzer, ()))
            gesperrt = start in self.portal.gesperrt
            aenderung = set(self.portal.aenderung) | self.portal.aenderung_je.get(benutzer, set())
        zellen = ""
        for i in range(0 if "ohne_zellen" in aenderung else 5):
            tag = start + timedelta(days=i)
            gewaehlt = tag in bestellt
            zellen += (f'<td id="td{tag:%Y%m%d}_{i + 1}" class="speiseplan-menue{" tdSelected" if gewaehlt else ""}{" tddisabled" if gesperrt else ""}">'
                       f'<ul><li>Gemüsesuppe {i + 1}<sup class="zusatzstoffe">1</sup></li></ul>'
                       f'<span class="menue-preis">{PREIS // 100},{PREIS % 100:02d} €</span>'
                       f'<table><tr><td title="{"Aktion" if "ohne_aktionen" in aenderung or gesperrt or tag in ohne_knopf else "Stornieren" if gewaehlt else "Bestellen"}" onclick="klick(this)">●</td></tr></table></td>')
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

    def _echte_aktion(self, benutzer: str, start: date, werte: dict[str, str]):
        """Bestellen („save“) und Abbestellen („delete“) wie bei MensaMax: ein Seitenaufruf, dessen Antwort die neue Wochenseite ist."""
        portal, tag, menue = self.portal, date.fromisoformat(werte["day"]), werte["menue"]
        frage = ""
        with portal.sperre:
            abreissen = portal.abreissen
            if werte["action"] == "delete" and tag in portal.frist_vorbei and werte.get("ja") != "1":
                adresse = f"PlanForm.aspx?woche={start}"
                ja = f"{adresse}&action=delete&menue={quote(menue)}&day={tag}&ja=1"
                frage = (f'<div role="dialog" style="position:absolute;top:80px;left:80px"><span>Meldung</span><div>{FRISTFRAGE}</div>'
                         f'<input type="button" value="Ja" onclick="document.location={html.escape(json.dumps(ja))}">'
                         f'<input type="button" value="Nein" onclick="document.location={html.escape(json.dumps(adresse))}"></div>')
            elif abreissen != "vorher":
                portal.klicks.append((benutzer, tag))
                # Je Tag gilt höchstens ein Menü: Ein Klick auf ein anderes ersetzt das bisherige ohne Rückfrage.
                portal.bestellt[benutzer].discard(tag)
                portal.andere_menues[benutzer].pop(tag, None)
                if werte["action"] == "save" and menue == mensamax.MENUE:
                    portal.bestellt[benutzer].add(tag)
                elif werte["action"] == "save":
                    portal.andere_menues[benutzer][tag] = menue
        time.sleep(portal.antwortzeit)
        if abreissen:  # Verbindung ohne Antwort beenden
            self.close_connection = True
            return self.connection.shutdown(socket.SHUT_RDWR)
        try:
            return self._echte_wochenseite(benutzer, start, frage)
        except (BrokenPipeError, ConnectionResetError):  # der Browser hat inzwischen neu geladen
            return None

    def _echte_wochenseite(self, benutzer: str, start: date, frage: str = ""):
        """Wochenseite mit Aufbau und Verhalten des echten MensaMax (Mensahaus, gelesen am 29.12.2026), Inhalte erfunden:

        - Auch ein bestelltes Gericht trägt den Knopf „Bestellen“; „Stornieren“ gibt es nicht. Nur die Klasse tdSelected unterscheidet es.
        - Der Klick fragt nicht nach. addMenu färbt die Zelle sofort um („tdSelected“ bzw. „tdSelected3“) und ruft die Seite neu auf.
        - Vergangene Tage behalten Gericht und Markierung, statt des Knopfs steht „bereits vergangener Tag“ ohne Klick.
        - Geschlossene Tage haben in jeder Menüzeile eine Zelle speiseplan-sperrtag mit „Keine Ausgabe“ und Grund, auch einzelne Tage.
        - Jede Menüzelle hat daneben den Knopf „Bestellhistorie“, und die Tabelle endet mit einer ausgeblendeten Fußzeile.
        """
        portal = self.portal
        with portal.sperre:
            bestellt = {**portal.andere_menues[benutzer], **{t: mensamax.MENUE for t in portal.bestellt[benutzer]}}
        tage = [start + timedelta(days=i) for i in range(5)]
        zeilen = ""
        for nr, menue in enumerate((mensamax.MENUE, *WEITERE_MENUES)):
            zellen = ""
            for i, tag in enumerate(tage):
                if tag in portal.geschlossen:
                    zellen += (f'<td title="gesperrter Tag" class="speiseplan-sperrtag">Keine Ausgabe<br><br>{html.escape(portal.geschlossen[tag])}'
                               f'<div><img src="{GIF}" width="16" height="16"></div></td>')
                    continue
                gewaehlt = bestellt.get(tag) == menue
                aufruf = html.escape(f"showBitteWarten();addMenu(this, {json.dumps(str(tag))}, {json.dumps(menue)})")
                knopf = ('<td title="bereits vergangener Tag">' if tag <= portal.heute else f'<td title="Bestellen" onclick="{aufruf}">')
                zellen += (f'<td id="td{tag:%Y%m%d}_{1000 + nr * 10 + i}" class="speiseplan-menue{" tdSelected" if gewaehlt else ""}"><table><tbody>'
                           f'<tr class="tdFooter3">{knopf}<ul><li>Gericht {nr + 1}.{i + 1}<sup class="zusatzstoffe">1,<span title="Weizen">a</span></sup></li></ul></td></tr>'
                           f'<tr class="tdFooter3 nowrap"><td><img src="{GIF}"></td><td title="Bestellhistorie" onclick="showMitteilungBox()"><img src="{GIF}"></td></tr>'
                           f'<tr class="tdFooter3 nowrap"><td class="menue-preis">{PREIS // 100},{PREIS % 100:02d} €</td><td></td></tr></tbody></table></td>')
            zeilen += f'<tr class="tdFooter no-hover"><td class="menueCell">{menue}</td>{zellen}</tr>'
        koepfe = "".join(f"<th>{'Mo Di Mi Do Fr'.split()[i]}, {t:%d.%m.%Y}</th>" for i, t in enumerate(tage))
        self._senden(200, f"""<html><body><form method="post" action="/PlanForm.aspx">
            <table id="MainTable" class="Outertable"><tbody><tr><td class="tdHeaderTop">
              <input type="submit" id="btnZurueck" class="button previous" value="Zurück" formaction="/PlanForm.aspx?woche={start - timedelta(days=7)}">
              <span id="lblWoche">{_woche_text(start)} KW {start.isocalendar().week}</span>
              <input type="submit" id="btnVor" class="button next" value="Vor" formaction="/PlanForm.aspx?woche={start + timedelta(days=7)}"></td></tr>
            <tr><td><span id="lblLegende1" class="tdselected">&nbsp;&nbsp;</span><span id="lblBereitsbestellt">= bereits bestellt</span></td>
              <td class="align-right"><span id="lblKontostand" class="label2">Guthaben 40,00 €</span></td></tr>
            <tr><td><span id="lblHinweis" class="hinweis" style="display:none"></span></td></tr>
            <tr><td><div id="divCon"><table class="dataform"><thead><tr class="tdHeader"><th></th>{koepfe}</tr></thead><tbody>{zeilen}
              <tr class="tdFooter" style="display:none">{'<td class="menuCell"></td>' * 6}</tr></tbody></table></div></td></tr></tbody></table>
            </form><iframe id="iAuswahlBox" style="display:none"></iframe>{frage}
            <script>
              function showBitteWarten() {{
                const warten = document.createElement('div');
                warten.style.position = 'absolute';
                warten.textContent = 'Bitte warten ...';
                document.body.append(warten);
              }}
              function showMitteilungBox() {{ throw new Error('Bestellhistorie darf nie geöffnet werden'); }}
              function addMenu(knopf, tag, menue) {{
                const zelle = knopf.closest('.speiseplan-menue');
                const loeschen = zelle.classList.contains('tdSelected');
                zelle.className = 'speiseplan-menue ' + (loeschen ? 'tdSelected3' : 'tdSelected');  // vorläufig, noch ohne Server
                document.location = 'PlanForm.aspx?woche={start}&action=' + (loeschen ? 'delete' : 'save') + '&menue=' + encodeURIComponent(menue) + '&day=' + tag;
              }}
            </script></body></html>""")

    def do_POST(self):
        teile = urlsplit(self.path)
        laenge = int(self.headers.get("Content-Length") or 0)
        roh = self.rfile.read(laenge).decode("utf-8") if laenge else ""
        if teile.path == "/Login.aspx":
            werte = {k: v[0] for k, v in parse_qs(roh).items()}
            benutzer = werte.get("tbxBenutzername", "")
            if (werte.get("tbxProjekt"), werte.get("tbxEinrichtung")) != ("Testprojekt", "Kita-Sonnenschein") \
                    or KENNWOERTER.get(benutzer) != werte.get("tbxKennwort"):
                return self._anmeldeseite("Anmeldung fehlgeschlagen")
            sid = secrets.token_hex(16)
            self.portal.sitzungen[sid] = benutzer
            return self._senden(303, kopf={"Location": "/Main.aspx", "Set-Cookie": f"sid={sid}; Path=/; HttpOnly"})
        benutzer = self._benutzer()
        if teile.path == "/PlanForm.aspx" and benutzer and self.portal.wie_mensamax:  # Blättern schickt das Formular ab
            return self._echte_wochenseite(benutzer, mensamax.montag(date.fromisoformat(parse_qs(teile.query)["woche"][0])))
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
    """Standard Microsoft Edge; <APP>_BROWSER_KANAL überschreibt ihn (leer = Chromium von Playwright)."""
    return os.environ.get(f"{UMGEBUNG}_BROWSER_KANAL", "msedge") or None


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
                # Lokal ohne Edge: ersatzweise ein angegebener Chromium (LUNCHLOOP_TEST_BROWSER). Im Image und in der CI Pflicht.
                eigener = os.environ.get(f"{UMGEBUNG}_TEST_BROWSER")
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
        heute = patch.object(mensamax, "berliner_datum", lambda: self.heute)  # die Beispielwochen liegen immer in der Zukunft
        heute.start()
        self.addCleanup(heute.stop)
        self.heute = MO - timedelta(days=1)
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
        # (homebase Review PR #17) Routen sehen Weiterleitungen nicht. Das Testportal leitet auf einen zweiten lokalen Server um;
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

    AENDERUNGEN = {"ohne_loginfeld": "Anmeldefeld Einrichtung", "ohne_menuepunkt": "Menüpunkt", "ohne_wochenanzeige": "Wochenanzeige",
                   "ohne_markierung": "Markierung", "anderes_menue": "Menüzeile", "ohne_aktionen": "Aktionen",
                   "ohne_zellen": "Keine Menüzellen", "anderes_datumsformat": "Datumsformat"}

    def test_geaenderte_seite_stoppt_lesen_und_bestellen_und_pausiert_die_automatik(self):
        from .hilfen import JETZT, speicher_mit_zwei_kindern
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
        from .hilfen import JETZT, speicher_mit_zwei_kindern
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
        from .hilfen import JETZT, speicher_mit_zwei_kindern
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
        from .hilfen import JETZT  # noqa: F401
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
        from .hilfen import JETZT, speicher_mit_zwei_kindern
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

    def test_woche_ohne_aktionen_pausiert_nicht_wenn_eine_andere_woche_desselben_kindes_sie_anbietet(self):
        from .hilfen import JETZT, speicher_mit_zwei_kindern
        speicher, _ = speicher_mit_zwei_kindern(self)
        naechste = MO + timedelta(days=7)
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(7)}
        self.portal.ohne_knopf["ben-test"] = self.portal.ohne_knopf["anna-test"]
        gelesen = self.lesen([ANNA, BEN], [MO, naechste])
        for kind in ("anna", "ben"):
            woche = gelesen[kind]["wochen"][MO]
            self.assertIsInstance(woche, dict, woche)
            self.assertEqual(woche["tage"][1]["status"], regeln.NICHT_BESTELLT)  # der Stand bleibt lesbar
        abruf.seite_pruefen(speicher, gelesen, JETZT)
        self.assertIsNone(automatik.pause_grund(speicher))

    def test_einzelne_woche_ohne_aktionen_sieht_in_der_nachbarwoche_nach(self):
        # Automatik und Abrufknopf lesen oft nur eine Woche (Review PR #52, Runde 1)
        from .hilfen import JETZT, speicher_mit_zwei_kindern
        speicher, _ = speicher_mit_zwei_kindern(self)
        self.heute = MO  # Montag: Die Woche davor ist vergangen und wird nicht gelesen
        woche = {MO + timedelta(days=i) for i in range(7)}
        self.portal.ohne_knopf["anna-test"] = {t + timedelta(weeks=i) for t in woche for i in range(mensamax.NACHSEHEN_WOCHEN + 1)}
        gelesen = self.lesen([ANNA], [MO])  # keine Woche bis zur Grenze bietet etwas an (die davor ist vergangen): Seitenänderung
        abruf.seite_pruefen(speicher, gelesen, JETZT)
        self.assertIn("Woche ab 07.12.2026", automatik.pause_grund(speicher))
        self.portal.ohne_knopf["anna-test"] = woche
        gelesen = self.lesen([ANNA], [MO])
        self.assertIsInstance(gelesen["anna"]["wochen"][MO], dict)
        self.assertEqual(list(gelesen["anna"]["wochen"]), [MO])  # die Nachbarwoche gehört nicht zum Ergebnis
        abruf.seite_pruefen(speicher, gelesen, JETZT)
        self.assertIsNone(automatik.pause_grund(speicher))
        self.assertEqual(self.portal.klicks, [])

    def test_bestellen_in_einer_woche_ohne_aktionen_sendet_nichts_und_stoppt_andere_wochen_nicht(self):
        naechste = MO + timedelta(days=7)
        tag, spaeter = MO + timedelta(days=1), naechste + timedelta(days=1)
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(7)}
        gesendet = []
        ergebnis = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {tag: PREIS}, naechste: {spaeter: PREIS}}}, "bestellen",
                                   lambda kind, t: gesendet.append(t), browser_kanal(), start_url=self.start_url)["anna"]["wochen"]
        self.assertEqual(gesendet, [spaeter])
        self.assertEqual(ergebnis[MO]["tage"][tag], {"gesendet": False, "ergebnis": "nicht_gebucht", "grund": mensamax.WOCHE_OHNE_AKTIONEN})
        self.assertIsInstance(ergebnis[MO]["woche"], dict)
        self.assertEqual(ergebnis[naechste]["tage"][spaeter]["ergebnis"], "bestaetigt")
        self.assertEqual(self.portal.bestellt["anna-test"], {spaeter})

    def test_mehrere_wochen_ohne_aktionen_hintereinander_sind_keine_seitenaenderung(self):
        # Review PR #52, Runde 4: Die Suche endete bei der ersten Nachbarwoche ohne Knöpfe, obwohl die Woche danach sie zeigt.
        danach = MO + timedelta(days=14)
        tag, spaeter = MO + timedelta(days=1), danach + timedelta(days=1)
        self.heute = MO
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(14)}
        self.assertIsInstance(self.lesen([ANNA], [MO])["anna"]["wochen"][MO], dict)
        gesendet = []
        ergebnis = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {tag: PREIS}, danach: {spaeter: PREIS}}}, "bestellen",
                                   lambda kind, t: gesendet.append(t), browser_kanal(), start_url=self.start_url)["anna"]["wochen"]
        self.assertEqual(gesendet, [spaeter])
        self.assertEqual(ergebnis[MO]["tage"][tag]["grund"], mensamax.WOCHE_OHNE_AKTIONEN)
        self.assertEqual(ergebnis[danach]["tage"][spaeter]["ergebnis"], "bestaetigt")

    def test_zwischenstand_je_woche_nie_fuer_eine_woche_ohne_knoepfe(self):
        # Kern 1.20.0: Eine Woche ohne Knöpfe kann am Ende noch als geänderte Seite zählen und wird vorher nicht gemeldet.
        danach, tag = MO + timedelta(days=7), MO + timedelta(days=1)
        self.heute = MO
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(7)}
        gemeldet = []
        ergebnis = mensamax.lesen([ANNA, BEN], self.geheim, [MO, danach], browser_kanal(), start_url=self.start_url,
                                  nach_woche=lambda kind, w, wert: gemeldet.append((kind, w, wert)))
        self.assertEqual([g[:2] for g in gemeldet], [("anna", danach), ("ben", MO), ("ben", danach)])
        self.assertTrue(all(ergebnis[kind]["wochen"][w] is wert for kind, w, wert in gemeldet))
        gemeldet.clear()
        ergebnis = mensamax.buchen([ANNA, BEN], self.geheim, {"anna": {danach: {danach: PREIS}}, "ben": {MO: {tag: PREIS}}}, "bestellen", lambda kind, t: None,
                                   browser_kanal(), start_url=self.start_url, nach_woche=lambda kind, w, wert: gemeldet.append((kind, w, wert)))
        self.assertEqual([(kind, w, [t["ergebnis"] for t in wert["tage"].values()]) for kind, w, wert in gemeldet],
                         [("anna", danach, ["bestaetigt"]), ("ben", MO, ["bestaetigt"])])

    def test_alte_pause_endet_auch_wenn_die_gelesene_woche_vorbei_ist(self):
        # Meldung des Nutzers vom 27.12.2026: Am Sonntag sagte die laufende Woche nichts mehr über die Knöpfe, die Pause blieb für immer.
        from .hilfen import JETZT, speicher_mit_zwei_kindern
        speicher, geheim_ = speicher_mit_zwei_kindern(self)
        self.heute = MO + timedelta(days=6)
        self.portal.gesperrt = {MO + timedelta(days=7)}  # danach Ferien, erst dann wieder Knöpfe
        laufende = {MO + timedelta(days=i) for i in range(7)}
        abrufen = lambda **zusatz: abruf.mensamax_abrufen(  # noqa: E731
            speicher, geheim_, JETZT, browser_kanal(), [MO], anbieter=None, **zusatz)
        echt = mensamax.lesen
        with patch.object(mensamax, "lesen", lambda *a, **k: echt(*a, **{**k, "start_url": self.start_url})):
            for alle_wochen, bleibt in ((True, True), (False, False)):
                with self.subTest(knoepfe_fehlen_ueberall=alle_wochen):
                    speicher.seitencheck_setzen(seitencheck.meldung([seitencheck.AKTIONEN]), JETZT)
                    tage = {MO + timedelta(days=i) for i in range(7 * (mensamax.NACHSEHEN_WOCHEN + 1))} if alle_wochen else laufende
                    self.portal.ohne_knopf = {**self.portal.ohne_knopf, "anna-test": set(tage), "ben-test": set(tage)}
                    meldungen = abrufen()
                    self.assertEqual(len(meldungen), 2)
                    self.assertFalse([m for m in meldungen if seitencheck.SEITE_GEAENDERT in m], meldungen)
                    self.assertEqual(automatik.pause_grund(speicher) is not None, bleibt)
            gezeigt, schnappschuss = [], mensamax.Portal._schnappschuss

            def zaehlen(portal, start):
                gezeigt.append(start)
                return schnappschuss(portal, start)
            with patch.object(mensamax.Portal, "_schnappschuss", zaehlen):
                abrufen()  # ohne Pause liest der Abruf nur, was verlangt ist
                self.assertEqual(gezeigt, [MO, MO])
                speicher.seitencheck_setzen(seitencheck.meldung([seitencheck.AKTIONEN]), JETZT)
                gezeigt.clear()
                abrufen(abbruch=lambda: len(gezeigt) >= 1)
            self.assertIsNotNone(automatik.pause_grund(speicher))  # abgebrochen: nichts belegt
        self.assertEqual(self.portal.klicks, [])

    def test_alte_pause_bleibt_solange_ein_kind_nicht_belegt_ist(self):
        # Review PR #69, Runde 1: Annas Knöpfe hoben die Pause auf, obwohl sie bei Ben fehlten oder Ben gar nicht gelesen wurde.
        from .hilfen import JETZT, speicher_mit_zwei_kindern
        speicher, _ = speicher_mit_zwei_kindern(self)
        self.heute = MO + timedelta(days=6)
        alle = {MO + timedelta(days=i) for i in range(7 * (mensamax.NACHSEHEN_WOCHEN + 1))}
        schnappschuss, gezeigt, seite_anders = mensamax.Portal._schnappschuss, [], False

        def zaehlen(portal, start):
            gezeigt.append(start)
            if seite_anders and gezeigt.count(MO) == 2 and start > MO:  # erst Bens Folgewochen
                self.portal.aenderung = {"ohne_markierung"}
            return schnappschuss(portal, start)

        def pause_danach(**zusatz):
            gezeigt.clear()
            speicher.seitencheck_setzen(seitencheck.meldung([seitencheck.AKTIONEN]), JETZT)
            with patch.object(mensamax.Portal, "_schnappschuss", zaehlen):
                gelesen = mensamax.lesen([ANNA, BEN], self.geheim, [MO], browser_kanal(), start_url=self.start_url, aktionen_suchen=True, **zusatz)
            self.assertTrue(gelesen["anna"]["wochen"][MO]["aktionen_sichtbar"])
            abruf.seite_pruefen(speicher, gelesen, JETZT)
            return automatik.pause_grund(speicher) is not None

        vorbei = {MO + timedelta(days=i) for i in range(7)}
        self.portal.ohne_knopf["anna-test"] = vorbei  # Sonntag: Die laufende Woche ist vorbei, erst die nächste hat Knöpfe
        self.portal.ohne_knopf["ben-test"] = alle
        self.assertTrue(pause_danach())  # bei Ben fehlen sie überall
        self.portal.ohne_knopf["ben-test"] = vorbei
        self.assertTrue(pause_danach(abbruch=lambda: len(gezeigt) >= 2))  # abgebrochen, bevor Ben an der Reihe war

        def ohne_netz(seite, konto, *angaben):
            kennwort, adresse, menue = angaben
            return mensamax.Portal(seite, konto, kennwort, "http://127.0.0.1:9/" if konto.kind == "ben" else adresse, menue)
        self.assertTrue(pause_danach(portal=ohne_netz))  # die Verbindung fällt vor Bens Anmeldung aus
        self.assertEqual(self.fremd, ["http://127.0.0.1:9/"])  # genau diese Adresse war gewollt nicht erreichbar
        self.fremd.clear()
        seite_anders = True
        self.assertTrue(pause_danach())  # Bens Folgewoche sieht geändert aus
        seite_anders, self.portal.aenderung = False, set()
        self.portal.gesperrt = {MO + timedelta(weeks=i) for i in range(1, mensamax.NACHSEHEN_WOCHEN + 1)} - {MO + timedelta(days=14)}
        self.assertFalse(pause_danach())  # beide Kinder belegt
        self.geheim.werte.pop(BEN.geheimnis)
        self.assertFalse(pause_danach())  # ohne hinterlegtes Kennwort ist Ben nie lesbar und hält die Pause nicht fest

    def test_geaenderte_seite_beim_nachsehen_haelt_die_pause_trotz_knoepfen_davor(self):
        # Review PR #69, Runde 3: Die Woche danach sah bei Ben geändert aus, die Knöpfe der Woche davor hoben die Pause trotzdem auf.
        from .hilfen import JETZT, speicher_mit_zwei_kindern
        speicher, _ = speicher_mit_zwei_kindern(self)
        mitte, danach = MO + timedelta(weeks=1), MO + timedelta(weeks=2)
        schnappschuss = mensamax.Portal._schnappschuss
        for ohne_knoepfe in (False, True):  # die gelesene Woche: ganz gesperrt (sagt nichts) oder offene Tage ohne Knöpfe
            for geaendert in (True, False):
                with self.subTest(ohne_knoepfe=ohne_knoepfe, geaendert=geaendert):
                    self.portal.gesperrt = set() if ohne_knoepfe else {mitte}
                    tage = {mitte + timedelta(days=i) for i in range(7)} if ohne_knoepfe else set()
                    self.portal.ohne_knopf = {"anna-test": tage, "ben-test": tage}

                    def lesen(portal, start):
                        self.portal.aenderung_je = {"ben-test": {"ohne_markierung"}} if geaendert and start == danach else {}
                        return schnappschuss(portal, start)
                    speicher.seitencheck_setzen(seitencheck.meldung([seitencheck.AKTIONEN]), JETZT)
                    with patch.object(mensamax.Portal, "_schnappschuss", lesen):
                        gelesen = mensamax.lesen([ANNA, BEN], self.geheim, [mitte], browser_kanal(), start_url=self.start_url, aktionen_suchen=True)
                    abruf.seite_pruefen(speicher, gelesen, JETZT)
                    # Ohne geänderte Seite belegt die Woche davor oder danach die Knöpfe, und die Pause endet.
                    self.assertEqual(automatik.pause_grund(speicher) is not None, geaendert)

    def test_einzelabruf_sucht_nicht_nach_knoepfen(self):
        # Review homebase PR #100, Runde 1: Annas Einzelabruf hob die Pause auf, ohne dass etwas über Ben bekannt war.
        from .hilfen import JETZT, speicher_mit_zwei_kindern
        speicher, geheim_ = speicher_mit_zwei_kindern(self)
        speicher.seitencheck_setzen(seitencheck.meldung([seitencheck.AKTIONEN]), JETZT)
        for kind, gesucht in (("anna", False), (None, True)):
            with self.subTest(kind=kind), patch.object(mensamax, "lesen", return_value={}) as lesen:
                abruf.mensamax_abrufen(speicher, geheim_, JETZT, None, [MO], kind)
                self.assertEqual(lesen.call_args.kwargs.get("aktionen_suchen", False), gesucht)

    def test_abbrechen_beendet_auch_das_nachsehen_in_nachbarwochen(self):
        from .hilfen import JETZT, speicher_mit_zwei_kindern
        speicher, _ = speicher_mit_zwei_kindern(self)
        self.heute = MO
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(7 * (mensamax.NACHSEHEN_WOCHEN + 1))}
        schnappschuss, gezeigt = mensamax.Portal._schnappschuss, []

        def zaehlen(portal, start):
            gezeigt.append(start)
            return schnappschuss(portal, start)

        with patch.object(mensamax.Portal, "_schnappschuss", zaehlen):
            gelesen = mensamax.lesen([ANNA], self.geheim, [MO], browser_kanal(), start_url=self.start_url, abbruch=lambda: len(gezeigt) >= 2)
        self.assertEqual(gezeigt, [MO, MO + timedelta(days=7)])  # nach dem Abbruch keine weitere Woche
        self.assertIsInstance(gelesen["anna"]["wochen"][MO], dict)  # nicht zu Ende geprüft: keine Seitenänderung gemeldet
        abruf.seite_pruefen(speicher, gelesen, JETZT)
        self.assertIsNone(automatik.pause_grund(speicher))
        speicher.seitencheck_setzen(mensamax.seitencheck.meldung([seitencheck.AKTIONEN]), JETZT)
        abruf.seite_pruefen(speicher, gelesen, JETZT)
        self.assertIsNotNone(automatik.pause_grund(speicher))  # eine bestehende Pause endet dadurch nicht

    def test_abbruch_beim_nachsehen_beendet_die_pause_auch_mit_knoepfen_beim_anderen_kind_nicht(self):
        # Review PR #52, Runde 5: Bens Knöpfe hoben die Pause auf, obwohl für Anna offen blieb, ob sie fehlen.
        from .hilfen import JETZT, speicher_mit_zwei_kindern
        speicher, _ = speicher_mit_zwei_kindern(self)
        speicher.seitencheck_setzen(seitencheck.meldung([seitencheck.AKTIONEN]), JETZT)
        self.heute = MO
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(7 * (mensamax.NACHSEHEN_WOCHEN + 1))}
        schnappschuss, gezeigt = mensamax.Portal._schnappschuss, []

        def zaehlen(portal, start):
            gezeigt.append(start)
            return schnappschuss(portal, start)

        with patch.object(mensamax.Portal, "_schnappschuss", zaehlen):  # Ben, Anna und eine Nachbarwoche, dann Abbruch
            gelesen = mensamax.lesen([BEN, ANNA], self.geheim, [MO], browser_kanal(), start_url=self.start_url, abbruch=lambda: len(gezeigt) >= 3)
        self.assertTrue(gelesen["ben"]["wochen"][MO]["aktionen_sichtbar"])
        abruf.seite_pruefen(speicher, gelesen, JETZT)
        self.assertIsNotNone(automatik.pause_grund(speicher))

    def test_nicht_erreichbar_beim_nachsehen_ist_keine_seitenaenderung(self):
        from playwright.sync_api import Error as BrowserFehler
        self.heute = MO
        tag = MO + timedelta(days=1)
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(7)}
        schnappschuss = mensamax.Portal._schnappschuss

        def nur_erste(portal, start):
            if start != MO:
                raise BrowserFehler("Timeout")
            return schnappschuss(portal, start)

        with patch.object(mensamax.Portal, "_schnappschuss", nur_erste):
            self.assertTrue(self.lesen([ANNA], [MO])["anna"]["wochen"][MO]["aktionen_offen"])
            woche, gesendet = self.buchen(ANNA, [tag], "bestellen")
        self.assertEqual(gesendet, [])
        self.assertEqual(woche, "MensaMax nicht eindeutig erreichbar. Nichts gesendet.")

    def test_woche_ohne_aktionen_nennt_schon_erreichten_stand(self):
        # Review PR #52, Runde 5: Ein schon bestelltes Essen erschien als „Nicht gebucht“ statt als übersprungen.
        dienstag, mittwoch = MO + timedelta(days=1), MO + timedelta(days=2)
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(7)}
        self.portal.bestellt["anna-test"] = {dienstag}
        for aktion, gruende in (("bestellen", (mensamax.SCHON_BESTELLT, mensamax.WOCHE_OHNE_AKTIONEN)),
                                ("abbestellen", (mensamax.WOCHE_OHNE_AKTIONEN, "MensaMax zeigt schon „nicht bestellt“ – nichts gesendet."))):
            woche, gesendet = self.buchen(ANNA, [dienstag, mittwoch], aktion)
            self.assertEqual(gesendet, [])
            self.assertEqual((woche["tage"][dienstag]["grund"], woche["tage"][mittwoch]["grund"]), gruende)

    def test_ferienwoche_dazwischen_sagt_nichts_aus_und_die_woche_danach_zaehlt(self):
        # Weihnachten: Woche ohne Knöpfe, dann eine ganz gesperrte Woche, erst danach wieder eine normale (Review PR #52, Runde 3)
        ferien, danach = MO + timedelta(days=7), MO + timedelta(days=14)
        tag, spaeter = MO + timedelta(days=1), danach + timedelta(days=1)
        woche = {MO + timedelta(days=i) for i in range(7)}
        self.heute = MO
        self.portal.gesperrt = {ferien}
        self.portal.ohne_knopf["anna-test"] = set(woche)
        for wochen in ([MO], [MO, ferien]):
            for wert in self.lesen([ANNA], wochen)["anna"]["wochen"].values():
                self.assertIsInstance(wert, dict, wert)
        gesendet = []
        ergebnis = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {tag: PREIS}, danach: {spaeter: PREIS}}}, "bestellen",
                                   lambda kind, t: gesendet.append(t), browser_kanal(), start_url=self.start_url)["anna"]["wochen"]
        self.assertEqual(gesendet, [spaeter])
        self.assertEqual(ergebnis[MO]["tage"][tag]["grund"], mensamax.WOCHE_OHNE_AKTIONEN)
        self.assertEqual(ergebnis[danach]["tage"][spaeter]["ergebnis"], "bestaetigt")
        # Fehlen die Knöpfe auch nach den Ferien, bleibt es eine Seitenänderung.
        self.portal.ohne_knopf["anna-test"] |= {t + timedelta(weeks=i) for t in woche for i in range(2, mensamax.NACHSEHEN_WOCHEN + 1)}
        self.assertTrue(seitencheck.ist_seitenfehler(self.lesen([ANNA], [MO])["anna"]["wochen"][MO]))

    def test_letzten_aenderbaren_tag_nach_fristende_abbestellen_ist_keine_seitenaenderung(self):
        freitag = MO + timedelta(days=4)
        self.heute = MO + timedelta(days=3)

        def abbestellen(trotz_frist):
            self.portal.bestellt["anna-test"] = {freitag}
            self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(4)}
            return mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {freitag: PREIS}}}, "abbestellen",
                                   lambda kind, t: self.portal.ohne_knopf["anna-test"].add(freitag),
                                   browser_kanal(), start_url=self.start_url, trotz_frist=trotz_frist)["anna"]["wochen"][MO]

        wert = abbestellen(frozenset({freitag}))
        self.assertIsInstance(wert["woche"], dict, wert["woche"])
        self.assertEqual(wert["tage"][freitag]["ergebnis"], "bestaetigt")
        self.assertTrue(seitencheck.ist_seitenfehler(abbestellen(frozenset())["woche"]))  # ohne Fristende bleibt es eine Seitenänderung

    def test_zweites_abbestellen_nach_fristende_in_derselben_woche_ist_keine_seitenaenderung(self):
        # Review PR #52: Der Donnerstag verlor seinen Knopf schon im ersten Lauf und zählte im zweiten als Beleg für eine Seitenänderung.
        donnerstag, freitag, folgewoche = MO + timedelta(days=3), MO + timedelta(days=4), MO + timedelta(days=7)
        self.heute = MO + timedelta(days=2)
        self.portal.bestellt["anna-test"] = {donnerstag, freitag, folgewoche}
        self.portal.ohne_knopf["anna-test"] = {MO + timedelta(days=i) for i in range(3)}

        def abbestellen(auftrag, trotz_frist):
            def vor_senden(kind, tag):
                if tag in trotz_frist:
                    self.portal.ohne_knopf["anna-test"].add(tag)
            return mensamax.buchen([ANNA], self.geheim, {"anna": auftrag}, "abbestellen", vor_senden, browser_kanal(),
                                   start_url=self.start_url, trotz_frist=trotz_frist)["anna"]["wochen"]

        abbestellen({MO: {donnerstag: PREIS}}, frozenset({donnerstag}))
        wochen = abbestellen({MO: {freitag: PREIS}, folgewoche: {folgewoche: PREIS}}, frozenset({freitag}))
        self.assertIsInstance(wochen[MO]["woche"], dict, wochen[MO]["woche"])
        self.assertEqual(wochen[MO]["tage"][freitag]["ergebnis"], "bestaetigt")
        self.assertEqual(wochen[folgewoche]["tage"][folgewoche]["ergebnis"], "bestaetigt")  # der Rest des Laufs geht weiter
        self.assertEqual(self.portal.bestellt["anna-test"], set())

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
        # Nutzer 16.12.2026 (abends): MensaMax zeigt die Fristmeldung, LunchLoop fand im Inhaltsrahmen nichts. Die Diagnose liest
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
        from .hilfen import JETZT, speicher_mit_zwei_kindern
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

    # --- Aufbau und Verhalten der echten Seite (Portal.wie_mensamax) ---------------------------------------------------------------

    def echt(self, heute: date | None = None) -> None:
        self.portal.wie_mensamax = True
        if heute:
            self.heute = self.portal.heute = heute

    def test_wie_mensamax_liest_ferien_einzelne_schliesstage_und_vergangene_tage(self):
        B, N, K = regeln.BESTELLT, regeln.NICHT_BESTELLT, regeln.KEIN_ANGEBOT
        ferien, danach = MO + timedelta(days=7), MO + timedelta(days=14)
        self.echt(heute=MO + timedelta(days=1))  # Montag und Dienstag sind vorbei
        self.portal.geschlossen = {**{MO + timedelta(days=i): "Weihnachts-Betriebsferien" for i in (3, 4)},
                                   **{ferien + timedelta(days=i): "Weihnachts-Betriebsferien" for i in range(5)}}
        self.portal.bestellt["anna-test"] = {MO, MO + timedelta(days=2)}
        self.portal.bestellt["ben-test"] = {danach}
        self.portal.andere_menues["ben-test"] = {danach + timedelta(days=1): "Vegetarische Alternative"}
        ergebnis = self.lesen([ANNA, BEN], [MO, ferien, danach])
        anna, ben = ergebnis["anna"]["wochen"], ergebnis["ben"]["wochen"]
        for woche in (*anna.values(), *ben.values()):
            self.assertIsInstance(woche, dict, woche)
        self.assertEqual([t["status"] for t in anna[MO]["tage"]], [B, N, B, K, K, K, K])
        self.assertEqual((anna[MO]["tage"][0]["gericht"], anna[MO]["tage"][0]["preis_cent"], anna[MO]["guthaben_cent"]), ("Gericht 1.1", PREIS, 4000))
        self.assertEqual({(t["status"], t["hinweis"]) for t in anna[ferien]["tage"]}, {(K, "Keine Ausgabe (Weihnachts-Betriebsferien)")})
        self.assertEqual([t["status"] for t in ben[danach]["tage"]], [B, B, N, N, N, K, K])
        self.assertEqual(ben[danach]["tage"][1]["bestellt_menue"], "Vegetarische Alternative")
        self.assertEqual(self.portal.klicks, [])

    def test_wie_mensamax_bestellen_abbestellen_und_wiederholen(self):
        self.echt()
        dienstag, mittwoch = MO + timedelta(days=1), MO + timedelta(days=2)
        self.portal.bestellt["ben-test"] = {dienstag}
        woche, _ = self.buchen(ANNA, [dienstag, mittwoch], "bestellen")
        self.assertEqual({t: e["ergebnis"] for t, e in woche["tage"].items()}, {dienstag: "bestaetigt", mittwoch: "bestaetigt"})
        # Der Knopf heißt weiter „Bestellen“, ein zweiter Klick würde abbestellen: Eine Wiederholung darf nie klicken.
        woche, gesendet = self.buchen(ANNA, [dienstag], "bestellen")
        self.assertEqual((woche["tage"][dienstag]["ergebnis"], gesendet, len(self.portal.klicks)), ("nicht_gebucht", [], 2))
        woche, _ = self.buchen(ANNA, [mittwoch], "abbestellen")
        self.assertEqual(woche["tage"][mittwoch]["ergebnis"], "bestaetigt")
        woche, gesendet = self.buchen(ANNA, [mittwoch], "abbestellen")  # hier würde ein Klick wieder bestellen
        self.assertEqual((woche["tage"][mittwoch]["ergebnis"], gesendet, len(self.portal.klicks)), ("nicht_gebucht", [], 3))
        self.assertEqual((self.portal.bestellt["anna-test"], self.portal.bestellt["ben-test"]), ({dienstag}, {dienstag}))

    def test_wie_mensamax_bestelltes_anderes_menue_wird_nie_ersetzt(self):
        # Ein Klick auf „Tagesessen Kita“ würde die vegetarische Bestellung ohne Rückfrage ersetzen.
        self.echt()
        dienstag, mittwoch = MO + timedelta(days=1), MO + timedelta(days=2)
        self.portal.andere_menues["anna-test"] = {dienstag: "Vegetarische Alternative"}
        woche, gesendet = self.buchen(ANNA, [dienstag, mittwoch], "bestellen")
        self.assertEqual({t: e["ergebnis"] for t, e in woche["tage"].items()}, {dienstag: "nicht_gebucht", mittwoch: "bestaetigt"})
        self.assertEqual(gesendet, [("anna", mittwoch)])
        self.assertEqual(self.portal.andere_menues["anna-test"], {dienstag: "Vegetarische Alternative"})

    def test_wie_mensamax_vergangener_und_geschlossener_tag_werden_nicht_geklickt(self):
        self.echt(heute=MO + timedelta(days=1))
        dienstag, mittwoch, freitag = (MO + timedelta(days=i) for i in (1, 2, 4))
        self.portal.geschlossen = {freitag: "Teamtag"}
        woche, gesendet = self.buchen(ANNA, [dienstag, mittwoch, freitag], "bestellen")
        self.assertIsInstance(woche["woche"], dict, woche["woche"])  # keine Seitenänderung, der offene Tag geht durch
        self.assertEqual({t: e["ergebnis"] for t, e in woche["tage"].items()},
                         {dienstag: "nicht_gebucht", mittwoch: "bestaetigt", freitag: "nicht_gebucht"})
        self.assertEqual((gesendet, self.portal.bestellt["anna-test"]), ([("anna", mittwoch)], {mittwoch}))

    def test_wie_mensamax_abgerissene_oder_langsame_antwort_zaehlt_nur_nach_dem_nachlesen(self):
        self.echt()
        dienstag = MO + timedelta(days=1)
        for fall, ergebnis, stand in (("vorher", "nicht_gebucht", set()), ("nachher", "bestaetigt", {dienstag}), ("langsam", "bestaetigt", {dienstag})):
            with self.subTest(fall=fall):
                self.portal.bestellt["anna-test"] = set()
                self.portal.abreissen = fall if fall != "langsam" else None
                self.portal.antwortzeit = 2.0 if fall == "langsam" else 0.0  # länger als das hier verkürzte Warten nach dem Klick
                with patch.object(mensamax, "NACH_KLICK_SEKUNDEN", 1.0):
                    woche, gesendet = self.buchen(ANNA, [dienstag], "bestellen")
                self.assertEqual(woche["tage"][dienstag]["ergebnis"], ergebnis, woche["tage"][dienstag]["grund"])
                # Chromium ruft eine abgerissene Seite von selbst noch einmal auf. Das schadet nicht, weil die Adresse „save“ nennt statt
                # umzuschalten; LunchLoop bzw. homebase selbst sendet genau einmal.
                self.assertEqual((gesendet, self.portal.bestellt["anna-test"]), ([("anna", dienstag)], stand))

    def test_wie_mensamax_nach_fristende_nur_mit_ausdruecklichem_trotzdem(self):
        self.echt()
        dienstag = MO + timedelta(days=1)
        self.portal.frist_vorbei = {dienstag}
        self.portal.bestellt = {"anna-test": {dienstag}, "ben-test": {dienstag}}
        for trotz, ergebnis, stand in ((frozenset(), "nicht_gebucht", {dienstag}), (frozenset({dienstag}), "bestaetigt", set())):
            woche = mensamax.buchen([ANNA], self.geheim, {"anna": {MO: {dienstag: PREIS}}}, "abbestellen", lambda kind, tag: None,
                                    browser_kanal(), start_url=self.start_url, trotz_frist=trotz)["anna"]["wochen"][MO]
            self.assertEqual((woche["tage"][dienstag]["ergebnis"], self.portal.bestellt["anna-test"]), (ergebnis, stand))
        self.assertEqual(self.portal.bestellt["ben-test"], {dienstag})


if __name__ == "__main__":
    unittest.main()
