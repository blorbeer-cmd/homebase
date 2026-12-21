# Herkunft: homebase tests/test_buchen.py @ 7183be85ea73ad5f394b61692d779ea577dc9793: Klassen LokalerAnbieterPortal und KlickablaufImBrowser
# Angepasst für LunchLoop: Importe, gemeinsame Hilfen in tests/hilfen.py; Test zum Stopp nach unbekannter Bestätigungsfrage; Meldung der fehlenden Markierung als Seitenänderung. Simulator-Modus wie_mensamax und seine Tests aus homebase PR #54 (ohne den Test der Klickskripte aus PR #53).
"""Klickablauf von Bestellen und Abbestellen gegen eine erfundene lokale Wochenseite mit Bestätigungsdialog (nie das echte Portal)."""

import html
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import date, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from .app import app, mensamax, regeln

from .hilfen import MO, PFLICHT, browser_starten, sync_playwright

MONTAG, DIENSTAG, MITTWOCH = date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)


class LokalerAnbieterPortal(mensamax.Portal):
    """Erfundene MensaMax-Wochenseite mit Bestätigungsdialog. "Server" ist ein Python-Dict; ein Neuladen zeichnet die Seite daraus."""

    def __init__(self, page, start: date, bestellt: set | None = None, preise: dict | None = None):
        self.page = self.frame = page
        self.menue = mensamax.MENUE
        self.start = start
        self.bestellt = set(bestellt or ())
        self.preise = dict(preise or {})
        self.weitere_zeilen: dict[str, tuple[str, int]] = {}  # weitere Menüzeilen: Name -> (Gericht, Preis in Cent), Zellen td<Datum>_<Zeile*10+Tag>
        self.zeilen_bestellt: dict[str, set[date]] = {}  # je weiterer Menüzeile die bestellten Tage
        self.ablehnen: set[date] = set()
        self.gesperrt: set[date] = set()
        self.fremde_zellen: set[tuple[str, date]] = set()  # (weitere Menüzeile, Tag) mit unbekannter Markierung (Klasse tdWarnung)
        self.fremde_klasse: set[date] = set()  # Zelle des Menüs des Portals mit unbekannter Markierung (Klasse tdWarnung)
        self.ohne_knopf: set[date] = set()
        self.titel_bestellt = "Stornieren"  # Aufschrift der Aktion an einem bestellten Tag
        self.ohne_gericht: set[date] = set()
        self.dialogtext: str | None = None
        self.nach_senden_defekt = False
        self.klicks: list[str] = []
        self.markierung = "tdselected"
        self.menue_wechsel: dict[date, str] = {}  # Seite stellt beim Klick das bestellte Menü eines anderen Tages um (Tag -> neues Menü)
        self.mitaendern: set[date] = set()  # Seite ändert beim Klick auch andere Tage (z. B. Sammelstorno)
        self.preise_nach_klick: dict[date, int] = {}  # Preisänderungen, die MensaMax nach dem ersten Klick vornimmt
        self.neu_geladen = False
        self.frist_vorbei: set[date] = set()  # Klick zeigt die Meldung „Bestellfrist ist bereits abgelaufen …“ im Fenster der Seite
        self.meldung_roh: str | None = None  # eigener Aufbau der Meldung (Knöpfe #ja/#nein), ohne äußeres Dialogelement
        self.ja_ohne_wirkung = False  # „Ja“ schließt die Meldung, MensaMax ändert aber nichts
        self.fremder_ja = False  # ein weiterer sichtbarer „Ja“-Knopf außerhalb der Meldung (zählt seine Klicks)
        self.vorab_html = ""  # zusätzliches HTML vor der Tabelle (z. B. ausgeblendete Meldungsvorlage)
        self.meldung_bleibt = False  # „Nein“ schließt die Meldung nicht
        self.nach_neuladen = False  # wie echtes MensaMax über das Internet: Seite lädt erst nach über 2,5 s neu, dann die Meldung
        self.hinweis_nach_klick: str | None = None  # Klick zeigt nur einen schwebenden Hinweis ohne Rückfrage und ändert nichts
        self.hinweis_nach_rueckfrage: str | None = None  # erst die bekannte Rückfrage (confirm), dann nur dieser Hinweis, keine Änderung
        self.hinweis_ort: str | None = None  # CSS-Auswahl des vorhandenen Bereichs, in den der Hinweis kommt (sonst body)
        self.hinweis_schwebend = True
        self.anfrage_nach_klick = False  # Klick schickt eine Anfrage (POST PlanForm.aspx) an einen erfundenen Server (aus homebase PR #53)
        self.skriptfehler_nach_klick = False  # Klick löst einen Skriptfehler der Seite aus (Funktion fehlt)
        self.portaltext_fehler_nach_klick = False  # Klick löst Skript- und Konsolenfehler mit freiem Text der Seite aus (Namen, Beträge)
        self.hinweis_fenster_html: str | None = None  # Klick öffnet nur dieses neue Fenster (HTML), ändert nichts  # Hinweis selbst position: fixed (sonst schlichter Text im Bereich)
        self.meldung_text = ("Die Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für diesen Tag ist nicht mehr möglich."
                             "<br>Wollen Sie diese Bestellung tatsächlich löschen?")
        # Wie echtes MensaMax (Seitencode gelesen am 16.12.2026): Der Knopf ruft „showBitteWarten();addMenu(…)“. addMenu färbt die
        # Zelle sofort selbst um (abbestellen: „tdSelected3“, rot) und lädt dann die Seite mit der Aktion neu. Erst die Antwort des
        # Servers zeigt das Ergebnis oder, nach Ablauf der Bestellfrist, das Fenster „Meldung“ mit „Ja“/„Nein“ (beide laden neu).
        self.wie_mensamax = False
        self.antwortzeit = 1.0  # Sekunden bis zur Antwort des Servers auf eine Aktion (echtes MensaMax über das Internet)
        self._server: ThreadingHTTPServer | None = None
        page.expose_function("server_klick", self._klick)
        self.zeichnen()

    def _seite_ausliefern(self, adresse: str) -> str:
        """Erfundener Server für wie_mensamax: führt Aktionen aus der Adresse aus und liefert die neu gezeichnete Seite."""
        werte = {k: v[0] for k, v in parse_qs(urlsplit(adresse).query).items()}
        meldung = ""
        if werte.get("action") in ("save", "delete") and (zelle_id := werte.get("zelle", "")):
            tag = date(int(zelle_id[2:6]), int(zelle_id[6:8]), int(zelle_id[8:10]))
            if werte["action"] == "delete" and tag in self.frist_vorbei and werte.get("ja") != "1":
                ja = f"PlanForm.aspx?action=delete&zelle={zelle_id}&ja=1"
                meldung = (f'<div role="dialog" id="meldung" style="position:absolute;top:80px;left:80px"><span>Meldung</span>'
                           f'<div>{self.meldung_text}</div><input type="button" value="Ja" id="ja" '
                           f'onclick="document.location = {html.escape(json.dumps(ja))}">'
                           f'<input type="button" value="Nein" id="nein" onclick="document.location = \'PlanForm.aspx\'"></div>')
            elif not (werte.get("ja") == "1" and self.ja_ohne_wirkung):
                self._klick(zelle_id)
        return self._html(meldung)

    def _server_starten(self) -> None:
        portal = self

        class Antwort(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if "action=" in self.path:
                    time.sleep(portal.antwortzeit)  # die alte Seite bleibt so lange stehen, mit vorläufig gefärbter Zelle
                if self.path == "/":
                    daten = (b'<!doctype html><html><body><iframe name="contentFrame" src="/mensamax/PlanForm.aspx" '
                             b'style="width:1000px;height:700px"></iframe></body></html>')
                else:
                    daten = portal._seite_ausliefern(self.path).encode() if self.path.startswith("/mensamax/") else b""
                try:
                    self.send_response(200 if daten else 404)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(daten)))
                    self.end_headers()
                    self.wfile.write(daten)
                except (BrokenPipeError, ConnectionResetError):  # Browser hat die Anfrage abgebrochen (z. B. Neuladen der Woche)
                    pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Antwort)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def schliessen(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    def _klick(self, zelle_id: str) -> dict:
        tag = date(int(zelle_id[2:6]), int(zelle_id[6:8]), int(zelle_id[8:10]))
        self.klicks.append(zelle_id)
        if tag in self.ablehnen:
            return {}
        zeile = (int(zelle_id.split("_")[1]) - 1) // 10  # 0 = Menü des Portals, sonst die Nummer der weiteren Zeile
        if zeile:
            name = list(self.weitere_zeilen)[zeile - 1]
            self.zeilen_bestellt.setdefault(name, set()).symmetric_difference_update({tag})
            return {}
        self.bestellt.symmetric_difference_update({tag} | self.mitaendern)
        for anderer, ziel in self.menue_wechsel.items():
            self.bestellt.discard(anderer)
            for tage in self.zeilen_bestellt.values():
                tage.discard(anderer)
            if ziel == mensamax.MENUE:
                self.bestellt.add(anderer)
            else:
                self.zeilen_bestellt.setdefault(ziel, set()).add(anderer)
        self.preise.update(self.preise_nach_klick)
        aenderungen = {f"td{t:%Y%m%d}_{(t - self.start).days + 1}": f"{p // 100},{p % 100:02d} €" for t, p in self.preise_nach_klick.items()}
        self.preise_nach_klick = {}
        return aenderungen

    def zeichnen(self, defekt: bool = False):
        if not self.wie_mensamax:
            self.page.set_content(self._html(defekt=defekt))
            return
        self._defekt = defekt
        if self._server is None:  # wie echtes MensaMax: Wochenseite im Inhaltsrahmen, dort wartet Playwrights Klick nicht auf das Neuladen
            self._server_starten()
            self.page.goto(f"http://127.0.0.1:{self._server.server_port}/")
            self.frame = self.page.frame_locator('iframe[name="contentFrame"]')
        else:
            self.page.frame(name="contentFrame").goto(f"http://127.0.0.1:{self._server.server_port}/mensamax/PlanForm.aspx")
        self.frame.locator("#lblWoche").wait_for()

    def _html(self, meldung: str = "", defekt: bool | None = None) -> str:
        if defekt is None:
            defekt = getattr(self, "_defekt", False)
        zeilen = ""
        for i in range(5):
            tag = self.start + timedelta(days=i)
            preis = self.preise.get(tag, 380)
            bestellt = tag in self.bestellt
            klassen = "speiseplan-menue" + (" tdSelected" if bestellt else "") + (" tdDisabled" if tag in self.gesperrt else "") + (" tdWarnung" if tag in self.fremde_klasse else "")
            aufruf = "showBitteWarten();addMenu(this)" if self.wie_mensamax else "klick(this)"
            knopf = "" if tag in self.ohne_knopf else (
                f'<tr><td title="{self.titel_bestellt if bestellt else "Bestellen"}" onclick="{aufruf}">Auswählen</td></tr>')
            zeilen += (f'<td id="td{tag:%Y%m%d}_{i + 1}" class="{klassen}"><table>{knopf}<tr><td><ul>{"" if tag in self.ohne_gericht else "<li>Nudeln</li>"}</ul></td></tr></table>'
                       f'<span class="menue-preis">{preis // 100},{preis % 100:02d} €</span></td>')
        weitere = ""
        for nr, (name, (gericht, preis)) in enumerate(self.weitere_zeilen.items(), 1):
            zellen = ""
            for i in range(5):
                tag = self.start + timedelta(days=i)
                bestellt = tag in self.zeilen_bestellt.get(name, ())
                aufruf = "showBitteWarten();addMenu(this)" if self.wie_mensamax else "klick(this)"
                zellen += (f'<td id="td{tag:%Y%m%d}_{nr * 10 + i + 1}" class="speiseplan-menue{" tdSelected" if bestellt else ""}{" tdWarnung" if (name, tag) in self.fremde_zellen else ""}"><table>'
                           f'<tr><td title="{self.titel_bestellt if bestellt else "Bestellen"}" onclick="{aufruf}">Auswählen</td></tr>'
                           f'<tr><td><ul><li>{gericht}</li></ul></td></tr></table>'
                           f'<span class="menue-preis">{preis // 100},{preis % 100:02d} €</span></td>')
            weitere += f'<tr><td class="menueCell">{name}</td>{zellen}</tr>'
        text = self.dialogtext
        tabelle = "" if defekt else f'<table><tr><td class="menueCell">Tagesessen Kita</td>{zeilen}</tr>{weitere}</table>'
        return (f"""<!doctype html><html><body>{meldung}
            <span id="lblWoche">{self.start:%d.%m.%Y} - {(self.start + timedelta(6)):%d.%m.%Y}</span>
            <span class="{self.markierung}"></span><span>= bereits bestellt</span>
            <span id="lblKontostand">Guthaben 40,00 €</span>{self.vorab_html}{tabelle}
            {'<input type="button" value="Ja" id="fremd-ja" onclick="window.fremdeKlicks = (window.fremdeKlicks || 0) + 1">' if self.fremder_ja else ''}
            <script>
              async function klick(knopf) {{
                const zelle = knopf.closest('.speiseplan-menue');
                const bestellt = zelle.classList.contains('tdSelected');
                if ({json.dumps(self.anfrage_nach_klick)}) await fetch('https://mensa.test/sub/PlanForm.aspx?kind=1', {{method: 'POST'}}).catch(() => null);
                if ({json.dumps(self.skriptfehler_nach_klick)}) setTimeout(() => zeigeMeldung(), 0);
                if ({json.dumps(self.portaltext_fehler_nach_klick)}) {{
                  console.error('Kontostand von Erika Beispiel: 3,20 EUR');
                  console.error('Moritzbeispiel is not defined');
                  setTimeout(() => {{ throw new TypeError('Moritz Beispiel, Kita-Sonnenschein, 12,50 EUR'); }}, 0);
                }}
                const hinweisZeigen = (text) => {{
                  const hinweis = document.createElement('span');
                  if ({json.dumps(self.hinweis_schwebend)}) hinweis.style.position = 'fixed';
                  hinweis.textContent = text;
                  const ort = {json.dumps(self.hinweis_ort)};
                  const bereich = ort ? document.querySelector(ort) : document.body;
                  bereich.insertBefore(hinweis, ort ? bereich.firstChild.nextSibling : null);
                }};
                if ({json.dumps(self.hinweis_fenster_html)}) {{
                  document.body.insertAdjacentHTML('beforeend', {json.dumps(self.hinweis_fenster_html)});
                  return;
                }}
                if ({json.dumps(self.hinweis_nach_klick)}) {{
                  hinweisZeigen({json.dumps(self.hinweis_nach_klick)});
                  return;
                }}
                if ({json.dumps([f"td{t:%Y%m%d}_{(t - self.start).days + 1}" for t in sorted(self.frist_vorbei)])}.includes(zelle.id)) {{
                  // wie MensaMax nach Ablauf der Bestellfrist: Meldung im Fenster der Seite statt confirm()
                  if ({json.dumps(self.nach_neuladen)}) {{  // Seite neu aufgebaut: Zelle ersetzt, Meldung kommt später
                    const neu = zelle.cloneNode(true);
                    zelle.replaceWith(neu);
                    await new Promise((weiter) => setTimeout(weiter, 3500));
                  }}
                  const fenster = document.createElement('div');
                  fenster.id = 'meldung';
                  const roh = {json.dumps(self.meldung_roh)};
                  if (roh === null) fenster.setAttribute('role', 'dialog');
                  fenster.innerHTML = roh ?? ('<span>Meldung</span><div>' + {json.dumps(self.meldung_text)} + '</div><input type="button" value="Ja" id="ja"><input type="button" value="Nein" id="nein">');
                  document.body.append(fenster);
                  fenster.querySelector('#nein').onclick = () => {{ if (!{json.dumps(self.meldung_bleibt)}) fenster.remove(); }};
                  fenster.querySelector('#ja').onclick = async () => {{
                    fenster.remove();
                    if ({json.dumps(self.ja_ohne_wirkung)}) return;
                    await window.server_klick(zelle.id); document.getElementById(zelle.id).classList.toggle('tdSelected');
                  }};
                  return;
                }}
                const frage = {json.dumps(text)} || (bestellt ? 'Wollen Sie die Bestellung wirklich stornieren?' : 'Wollen Sie wirklich bestellen?');
                if (!confirm(frage)) return;
                if ({json.dumps(self.hinweis_nach_rueckfrage)}) {{
                  hinweisZeigen({json.dumps(self.hinweis_nach_rueckfrage)});
                  return;
                }}
                const neuePreise = await window.server_klick(zelle.id);
                for (const [id, text] of Object.entries(neuePreise || {{}})) document.querySelector('#' + id + ' .menue-preis').textContent = text;
                zelle.classList.toggle('tdSelected');
                knopf.setAttribute('title', bestellt ? 'Bestellen' : 'Stornieren');
              }}
              function showBitteWarten() {{
                const warten = document.createElement('div');
                warten.style.position = 'absolute';
                warten.textContent = 'Bitte warten ...';
                document.body.append(warten);
              }}
              function addMenu(knopf) {{
                const zelle = knopf.closest('.speiseplan-menue');
                const bestellt = zelle.className.indexOf('tdSelected') >= 0;
                zelle.className = bestellt ? 'speiseplan-menue tdSelected3' : 'speiseplan-menue tdSelected';  // vorläufig, ohne Server
                document.location = 'PlanForm.aspx?action=' + (bestellt ? 'delete' : 'save') + '&zelle=' + zelle.id;
              }}
            </script></body></html>""")

    def neu_laden(self, start):
        self.neu_geladen = True
        self.zeichnen(defekt=self.nach_senden_defekt)

    def oeffnen(self):
        self.zeichnen()


class Fristmeldung(unittest.TestCase):
    def test_nur_der_vollstaendige_wortlaut_zaehlt(self):
        self.assertTrue(mensamax.ist_fristmeldung(mensamax.FRIST_WORTLAUT))
        self.assertTrue(mensamax.ist_fristmeldung("Meldung\n Die Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für "
                                                  "diesen Tag ist nicht mehr möglich.\nWollen Sie diese Bestellung tatsächlich löschen?\nJa Nein"))
        for anders in ("Die Bestellfrist ist bereits abgelaufen. Wollen Sie alle Bestellungen dieser Woche löschen?",
                       mensamax.FRIST_WORTLAUT + " Auch alle weiteren Tage?", "Wollen Sie diese Bestellung tatsächlich löschen?", ""):
            self.assertFalse(mensamax.ist_fristmeldung(anders), anders)


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class KlickablaufImBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cls.browser = browser_starten(cls.pw)
        except BaseException:
            cls.pw.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        # Fehlerfälle warten sonst bis zum vollen Zeitlimit (10–12 s je Test); die lokale Seite antwortet in Millisekunden.
        for name, wert in (("NACH_KLICK_SEKUNDEN", 3.0), ("ZEITLIMIT_MS", 3000)):
            schalter = patch.object(mensamax, name, wert)
            schalter.start()
            self.addCleanup(schalter.stop)

    def portal(self, **optionen):
        seite = self.browser.new_page()
        self.addCleanup(seite.close)
        return LokalerAnbieterPortal(seite, MO + timedelta(weeks=1), **optionen)

    def buchen(self, portal, tage, aktion="bestellen", vor=None, trotz_frist=False, menues=None, preis_offen=False):
        gesendet = []
        self.preis_vor_klick = {}

        def vor_senden(tag, *preis):
            gesendet.append((tag, len(portal.klicks)))  # wie viele Klicks gab es bis dahin?
            if preis:  # nur mit preis_offen: der Preis, den MensaMax vor dem Klick zeigt (wird mit „gesendet“ gespeichert)
                self.preis_vor_klick[tag] = preis[0]
            if vor:
                vor(tag)

        if trotz_frist is True:
            trotz_frist = frozenset(tage)
        zusatz = {"menues": menues} if menues else {}
        if preis_offen:
            zusatz["preis_offen"] = True
        ergebnis = portal.buchen_woche(MO + timedelta(weeks=1), tage, aktion, vor_senden, trotz_frist=frozenset(trotz_frist or ()), **zusatz)
        return ergebnis, gesendet

    def test_bestellen_klickt_nach_dem_speichern_und_bestaetigt_nach_dem_neuladen(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "bestaetigt"})
        self.assertEqual(gesendet, [(MONTAG, 0), (DIENSTAG, 1)])  # "gesendet" wird gespeichert, bevor der Klick passiert
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})
        self.assertTrue(portal.neu_geladen)
        self.assertEqual([t["status"] for t in ergebnis["woche"]["tage"][:3]], [regeln.BESTELLT, regeln.BESTELLT, regeln.NICHT_BESTELLT])

    def portal_mit_menues(self, bestellt_menues=None, **optionen):
        portal = self.portal(**optionen)
        portal.weitere_zeilen = {"Vegetarische Alternative": ("Gemüsebratling", 360), "Allergikeressen": ("Seelachs", 420)}
        portal.zeilen_bestellt = {k: set(v) for k, v in (bestellt_menues or {}).items()}
        portal.zeichnen()
        return portal

    def test_menue_je_tag_klickt_die_zelle_des_gewaehlten_menues(self):
        portal = self.portal_mit_menues()
        wahl = {MONTAG: "Vegetarische Alternative"}
        ergebnis, _ = self.buchen(portal, {MONTAG: 360, DIENSTAG: 380}, menues=wahl)
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "bestaetigt"})
        self.assertEqual(portal.zeilen_bestellt, {"Vegetarische Alternative": {MONTAG}})
        self.assertEqual(portal.bestellt, {DIENSTAG})  # das Standardmenü nur an dem Tag ohne Wahl
        self.assertEqual(portal.klicks, ["td20261207_11", "td20261208_2"])
        montag = ergebnis["woche"]["tage"][0]
        self.assertEqual((montag["status"], montag["bestellt_menue"], montag["gericht"], montag["preis_cent"]),
                         (regeln.BESTELLT, "Vegetarische Alternative", "Gemüsebratling", 360))

    def test_menue_je_tag_bestaetigt_nur_das_gesendete_menue(self):
        portal = self.portal_mit_menues({"Allergikeressen": {MONTAG}})  # schon ein anderes Menü bestellt
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 360}, menues={MONTAG: "Vegetarische Alternative"})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((gesendet, portal.klicks), ([], []))
        self.assertEqual(portal.zeilen_bestellt, {"Allergikeressen": {MONTAG}})

    def test_menue_je_tag_abbestellen_nur_das_bestellte_menue(self):
        portal = self.portal_mit_menues({"Allergikeressen": {MONTAG}})
        ergebnis, _ = self.buchen(portal, {MONTAG: 420}, "abbestellen", menues={MONTAG: "Allergikeressen"})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.zeilen_bestellt, {"Allergikeressen": set()})
        # Ein anderes bestelltes Menü als das bestätigte wird nie storniert.
        portal = self.portal_mit_menues({"Allergikeressen": {MONTAG}})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 360}, "abbestellen", menues={MONTAG: "Vegetarische Alternative"})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((gesendet, portal.klicks, portal.zeilen_bestellt), ([], [], {"Allergikeressen": {MONTAG}}))

    def test_menuewechsel_an_einem_nicht_gesendeten_tag_ist_unklar_und_manuell(self):
        portal = self.portal_mit_menues()
        portal.bestellt = {DIENSTAG}
        portal.menue_wechsel = {DIENSTAG: "Allergikeressen"}  # der Klick auf Montag stellt Dienstag von Tagesessen Kita auf Allergikeressen um
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        montag = ergebnis["tage"][MONTAG]
        self.assertEqual((montag["ergebnis"], montag.get("manuell")), ("unklar", True))
        self.assertIn("nicht gesendete Tage", montag["grund"])

    def test_unbekannter_tagesstand_sendet_auch_beim_anderen_menue_nichts(self):
        # Review PR #17: Ist die Markierung der Standardzelle unbekannt, lässt sich eine bestehende Bestellung in der anderen Zeile nicht
        # ausschließen: Der Tag wird nicht gesendet, auch wenn die Zelle des gewählten Menüs selbst eindeutig aussieht.
        portal = self.portal_mit_menues()
        portal.fremde_klasse = {MONTAG}
        portal.zeichnen()
        self.assertIsNone(portal.woche_lesen(MONTAG)["tage"][0]["status"])
        ergebnis, _ = self.buchen(portal, {MONTAG: 420, DIENSTAG: 380}, menues={MONTAG: "Allergikeressen"})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("unklar", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")  # der Nachbartag ist davon nicht betroffen
        self.assertEqual(portal.klicks, ["td20261208_2"])
        self.assertEqual(portal.zeilen_bestellt, {})

    def test_unbekannte_markierung_in_einer_dritten_menuezeile_sendet_nichts(self):
        # Review PR #17: Standardmenü und gewähltes Menü sehen ungewählt aus, die Zelle einer dritten Zeile hat aber eine unbekannte
        # Markierung: Eine bestehende Bestellung dort lässt sich nicht ausschließen, also wird an diesem Tag nichts gesendet.
        portal = self.portal_mit_menues()
        portal.fremde_zellen = {("Allergikeressen", MONTAG)}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 360, DIENSTAG: 380}, menues={MONTAG: "Vegetarische Alternative"})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("unklar", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.klicks, ["td20261208_2"])
        self.assertEqual(portal.zeilen_bestellt, {})

    def test_menue_je_tag_nicht_angebotenes_menue_sendet_nichts(self):
        portal = self.portal_mit_menues()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 360}, menues={MONTAG: "Glutenfreies Menü"})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((gesendet, portal.klicks), ([], []))

    def test_menue_je_tag_preis_des_gewaehlten_menues_muss_stimmen(self):
        portal = self.portal_mit_menues()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, menues={MONTAG: "Vegetarische Alternative"})  # 380 ist der Preis des Standardmenüs
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((gesendet, portal.klicks), ([], []))

    def test_anderes_bestelltes_menue_zaehlt_als_bestellt_mit_dessen_gericht(self):
        portal = self.portal_mit_menues({"Vegetarische Alternative": {MONTAG}})
        woche = portal.woche_lesen(MO + timedelta(weeks=1))
        montag = woche["tage"][0]
        self.assertEqual((montag["status"], montag["bestellt_menue"], montag["gericht"]), (regeln.BESTELLT, "Vegetarische Alternative", "Gemüsebratling"))

    def test_abbestellen(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, {DIENSTAG})  # nur der gewählte Tag

    def test_meldung_nach_ablauf_der_bestellfrist_wird_mit_nein_geschlossen(self):
        # Screenshot des Nutzers vom 14.12.2026: Nach Ablauf der Bestellfrist fragt MensaMax im Fenster der Seite (kein confirm()).
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        montag = ergebnis["tage"][MONTAG]
        self.assertEqual((montag["gesendet"], montag["ergebnis"]), (True, "nicht_gebucht"))
        self.assertIn("Bestellfrist in MensaMax abgelaufen", montag["grund"])
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")  # „Nein“ schließt die Meldung, der nächste Tag geht durch
        self.assertEqual(portal.bestellt, {MONTAG})  # nie selbst „Ja“
        self.assertEqual(portal.page.locator("#meldung").count(), 0)

    def test_meldung_erst_nach_neuladen_der_seite_wird_erkannt(self):
        # Nutzer 15.12.2026 (echtes MensaMax): „Nicht abbestellt – MensaMax zeigt nach dem Senden keine Änderung“ ohne „MensaMax
        # fragte“: Der Klick lädt die Seite langsam neu, die Meldung erscheint erst nach den bisherigen 2,5 Sekunden.
        verlaengert = patch.object(mensamax, "NACH_KLICK_SEKUNDEN", 10.0)  # die Seite lädt hier absichtlich 3,5 s lang neu
        verlaengert.start()
        self.addCleanup(verlaengert.stop)
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.nach_neuladen = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["grund"], mensamax.FRIST_NEIN)
        self.assertEqual(portal.bestellt, {MONTAG})
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def wie_mensamax(self, **optionen):
        portal = self.portal(**optionen)
        portal.wie_mensamax = True
        self.addCleanup(portal.schliessen)
        return portal

    def test_wie_mensamax_vorlaeufig_rote_zelle_ist_kein_ergebnis_die_fristmeldung_kommt_nach_dem_neuladen(self):
        # Nutzer 16.12.2026 (Seitencode im echten MensaMax gelesen, zwei Screenshots): Der Klick färbt die Zelle sofort rot
        # („tdSelected3“, ohne Server) und lädt die Seite neu; erst die neue Seite zeigt die Fristmeldung, der Tag ist dort wieder
        # bestellt. LunchLoop hielt die rote Zelle für das Ergebnis, lud die Woche neu und meldete „keine Änderung“.
        portal = self.wie_mensamax(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["grund"], mensamax.FRIST_NEIN)
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")  # „Nein“ lädt neu, der nächste Tag geht durch
        self.assertEqual(portal.bestellt, {MONTAG})  # nie selbst „Ja“
        self.assertEqual(portal.frame.locator("#meldung").count(), 0)
        # „Trotzdem abbestellen“: genau diese Meldung mit „Ja“, danach lädt MensaMax erneut und zeigt den Tag als nicht bestellt.
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def test_wie_mensamax_ja_ohne_wirkung_bleibt_nicht_bestaetigt(self):
        portal = self.wie_mensamax(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.ja_ohne_wirkung = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn(f"{app.angaben().name} hat „Ja“ gewählt", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_wie_mensamax_bestellen_und_abbestellen_vor_der_frist(self):
        portal = self.wie_mensamax(bestellt={DIENSTAG})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380})
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], portal.bestellt), ("bestaetigt", {MONTAG, DIENSTAG}))
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "bestaetigt"})
        self.assertEqual((portal.bestellt, len(portal.klicks)), (set(), 3))  # je Tag genau ein Klick

    def test_trotzdem_abbestellen_bestaetigt_nur_die_fristmeldung_mit_ja(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())
        self.assertEqual(portal.page.locator("#meldung").count(), 0)

    def test_trotzdem_abbestellen_sagt_bei_unbekannter_meldung_nein(self):
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = "Wollen Sie wirklich alle Bestellungen der Woche löschen?"
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("MensaMax fragte: „Wollen Sie wirklich alle", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})  # nie „Ja“ ohne genau die Fristmeldung

    def test_unbekannter_hinweis_ohne_rueckfrage_steht_in_der_meldung_ohne_etwas_zu_klicken(self):
        # Nutzer 16.12.2026: „keine Änderung“ ohne jede erkannte Meldung. Ein sichtbarer Hinweis nach dem Klick wird nur gelesen und
        # genannt (zur Fehlersuche), nie bestätigt; der Tag bleibt „nicht gebucht“, ein Folge-Klick entsteht nicht.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.hinweis_nach_klick = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        tag = ergebnis["tage"][MONTAG]
        self.assertEqual(tag["ergebnis"], "nicht_gebucht")
        self.assertIn("MensaMax zeigte nach dem Klick: „Eine Stornierung ist an diesem Tag nicht mehr möglich.“ (nicht ausgewertet)",
                      tag["grund"])
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})
        self.assertEqual(len(portal.klicks), 0)  # der Hinweis kam vor dem Server; es wurde nichts geändert
        # Ohne Hinweis bleibt die bisherige Meldung ohne Zusatz.
        portal2 = self.portal(bestellt={MONTAG})
        portal2.ablehnen = {MONTAG}
        ergebnis2, _ = self.buchen(portal2, {MONTAG: 380}, "abbestellen")
        self.assertNotIn("zeigte nach dem Klick", ergebnis2["tage"][MONTAG]["grund"])
        # Nutzer 16.12.2026 (abends): auch ohne jeden Zusatz muss die Meldung sagen, dass der Klick ausgeführt wurde und nichts kam.
        self.assertRegex(ergebnis2["tage"][MONTAG]["grund"], r"Der Klick auf „(Bestellen|Stornieren)“ wurde ausgeführt\..* " + app.angaben().name + r" "
                                                            r"fand danach kein neues Fenster und keinen neuen Hinweis \(gelesen: [^)]*\)\. ")
        self.assertIn("Danach schickte die Seite keine Anfrage an MensaMax.", ergebnis2["tage"][MONTAG]["grund"])

    def test_dauerhafte_seitenteile_gelten_nicht_als_hinweis_des_klicks(self):
        # Review-Finding Claude: ein dauerhaft sichtbarer, absolut positionierter Seitenteil (Kopf, Rahmen) steht schon vor dem Klick da
        # und darf nicht als „MensaMax zeigte nach dem Klick“ erscheinen; ein neuer Hinweis daneben schon.
        dauerhaft = '<div style="position:absolute;top:0;left:0">Angemeldet als Erfundener Elternteil, Guthaben 40,00 €</div>'
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.vorab_html = dauerhaft
        portal.hinweis_nach_klick = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertIn("Eine Stornierung ist an diesem Tag nicht mehr möglich.", grund)
        self.assertNotIn("Angemeldet als", grund)
        portal2 = self.portal(bestellt={MONTAG})
        portal2.vorab_html = dauerhaft
        portal2.ablehnen = {MONTAG}
        portal2.zeichnen()
        ergebnis2, _ = self.buchen(portal2, {MONTAG: 380}, "abbestellen")
        self.assertNotIn("zeigte nach dem Klick", ergebnis2["tage"][MONTAG]["grund"])
        self.assertNotIn("Angemeldet als", ergebnis2["tage"][MONTAG]["grund"])

    def test_hinweis_nach_bestaetigter_rueckfrage_steht_in_der_meldung(self):
        # Review-Finding Claude (Runde 1): MensaMax fragt erst „wirklich stornieren?“, homebase bestätigt, danach zeigt die Seite nur
        # einen Hinweis. Die Meldung nennt beides; geklickt wird nichts weiter.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.hinweis_nach_rueckfrage = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn(f"{app.angaben().name} hat die Rückfrage von MensaMax bestätigt. MensaMax zeigte nach dem Klick: „Eine Stornierung ist an "
                      "diesem Tag nicht mehr möglich.“ (nicht ausgewertet)", grund)
        self.assertEqual((portal.bestellt, len(portal.klicks)), ({MONTAG, DIENSTAG}, 0))

    def test_hinweis_in_einem_vorhandenen_bereich_ohne_den_bereich(self):
        # Review-Finding Claude (Runde 1): Erscheint der Hinweis in einem schon vorhandenen, positionierten Bereich mit Namen oder
        # Guthaben, nennt die Meldung nur den Hinweis, ob er selbst schwebt oder schlichter Text ist.
        for schwebend in (True, False):
            with self.subTest(schwebend=schwebend):
                portal = self.portal(bestellt={MONTAG})
                # Bereich länger als 1000 Zeichen (Review Runde 2: vorher gekürzter Text verdeckte den eingefügten Teil)
                portal.vorab_html = ('<div id="kopf" style="position:absolute;top:0;left:-5000px;width:4000px">Angemeldet als Erfundener Elternteil '
                                     + "Speiseplan der Woche " * 80 + '<b>Guthaben 40,00 €</b></div>')
                portal.hinweis_ort = "#kopf"
                portal.hinweis_schwebend = schwebend
                portal.hinweis_nach_klick = "Stornierung ist an diesem Tag nicht mehr möglich."  # wie der folgende Text mit „S“ (Runde 3)
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
                grund = ergebnis["tage"][MONTAG]["grund"]
                self.assertIn("MensaMax zeigte nach dem Klick: „Stornierung ist an diesem Tag nicht mehr möglich.“ (nicht", grund)
                self.assertNotIn("Angemeldet", grund)
                self.assertNotIn("40,00", grund)
                self.assertEqual(grund.count("nicht mehr möglich"), 1)

    def test_neues_fenster_mit_schliessknopf_wird_ganz_genannt(self):
        # Review-Finding Claude (Runde 4): Ein neues Meldungsfenster mit eigenem positioniertem Schließknopf darf nicht auf „Close“
        # schrumpfen; sein Text muss in der Meldung stehen.
        portal = self.portal(bestellt={MONTAG})
        portal.hinweis_fenster_html = ('<div role="dialog" style="position:fixed;top:40px;left:40px">'
                                       '<span style="position:absolute;right:0;top:0">Close</span>'
                                       '<p>Eine Stornierung ist an diesem Tag nicht mehr möglich.</p></div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertIn("Eine Stornierung ist an diesem Tag nicht mehr möglich.", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_ohne_lesbaren_stand_vor_dem_klick_wird_kein_hinweis_genannt(self):
        # Hinweis aus Review Runde 4: Scheitert das Lesen vor dem Klick, fehlt der Vergleich; dann lieber nichts nennen als den
        # dauerhaften Kopf mit Namen und Guthaben.
        portal = self.portal(bestellt={MONTAG})
        portal.vorab_html = '<div style="position:absolute;left:-5000px;width:4000px">Angemeldet als Erfundener Elternteil</div>'
        portal.hinweis_nach_klick = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        original = mensamax.Portal._hinweise_roh
        aufrufe = []

        def erst_nicht_lesbar(selbst):
            aufrufe.append(1)
            return None if len(aufrufe) == 1 else original(selbst)

        with patch.object(mensamax.Portal, "_hinweise_roh", erst_nicht_lesbar):
            ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(len(aufrufe), 1)
        self.assertNotIn("zeigte nach dem Klick", ergebnis["tage"][MONTAG]["grund"])
        self.assertIn("Die Seite war vor dem Klick nicht lesbar, Hinweise danach wurden nicht verglichen.",
                      ergebnis["tage"][MONTAG]["grund"])

    def test_nach_dem_klick_nicht_lesbare_seite_heisst_nicht_kein_hinweis(self):
        # Review Claude (PR #51, Runde 2): Ist die Seite nach dem Klick nicht lesbar, darf die Meldung nicht „kein neues Fenster“ sagen.
        portal = self.portal(bestellt={MONTAG})
        portal.hinweis_nach_rueckfrage = "Eine Stornierung ist an diesem Tag nicht mehr möglich."
        portal.zeichnen()
        original = mensamax.Portal._hinweise_roh
        aufrufe = []

        def danach_nicht_lesbar(selbst):
            aufrufe.append(1)
            return original(selbst) if len(aufrufe) == 1 else None

        with patch.object(mensamax.Portal, "_hinweise_roh", danach_nicht_lesbar):
            ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertEqual(len(aufrufe), 2)
        self.assertIn("Die Seite war nach dem Klick nicht lesbar, Hinweise wurden nicht verglichen.", grund)
        self.assertNotIn("kein neues Fenster", grund)

    def test_klickskripte_nennen_alle_aufgerufenen_funktionen(self):
        # Aus homebase PR #53: Echtes MensaMax ruft onclick="showBitteWarten();addMenu(this, …)". Die Diagnose nennt beide Funktionen
        # und die Anfrage des Neuladens (nur Seitenname und Status).
        portal = self.wie_mensamax(bestellt={MONTAG})
        portal.ablehnen = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertIn("Klickskripte: der Knopf: „showBitteWarten, addMenu“; die Zelle: kein onclick.", grund)
        self.assertIn("Anfragen der Seite danach: GET PlanForm.aspx (200).", grund)

    def test_meldung_nennt_klickskripte_anfragen_und_skriptfehler_nach_dem_klick(self):
        # Aus homebase PR #53 (Nutzer 16.12.2026): Klick ausgeführt, aber weder Fenster noch Änderung erkannt. Die Meldung nennt das
        # Skript des Knopfs, die Anfragen der Seite danach (nur Seitenname und Status, keine Parameter) und Skriptfehler. Gebucht wird nichts.
        portal = self.portal(bestellt={MONTAG})
        portal.page.route("https://mensa.test/**", lambda r: r.fulfill(status=200, body="ok",
                                                                        headers={"Access-Control-Allow-Origin": "*"}))
        portal.ablehnen = {MONTAG}
        portal.anfrage_nach_klick = portal.skriptfehler_nach_klick = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Klickskripte: der Knopf: „klick“; die Zelle: kein onclick.", grund)
        self.assertIn("Anfragen der Seite danach: POST PlanForm.aspx (200).", grund)
        self.assertNotIn("kind=1", grund)
        self.assertIn("Skriptfehler der Seite: „ReferenceError“.", grund)
        self.assertNotIn("zeigeMeldung", grund.split("Skriptfehler")[1])  # auch kein Bezeichner aus dem Text der Seite
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_anfrage_ohne_antwort_steht_als_gesendet_in_der_meldung(self):
        # Review PR #37 (P2): Eine gesendete Anfrage, auf die bis zum Ende der Beobachtung keine Antwort kommt, ist nicht „keine Anfrage“.
        portal = self.portal(bestellt={MONTAG})
        portal.page.route("https://mensa.test/**", lambda r: None)  # die Antwort bleibt aus
        portal.ablehnen = {MONTAG}
        portal.anfrage_nach_klick = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertIn("Anfragen der Seite danach: POST PlanForm.aspx (ohne Antwort).", grund)
        self.assertNotIn("keine Anfrage", grund)
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_verspaetete_antwort_bleibt_beim_eigenen_klick(self):
        # Review homebase PR #60 (P2): Die Antwort auf den Montags-POST kommt erst, während der Dienstag beobachtet wird. Sie darf in der Meldung
        # des Dienstags nicht als Antwort erscheinen; der Dienstag nennt nur seine eigene, noch offene Anfrage.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        wartend = []

        def antworten(route):
            if wartend:  # zweite Anfrage (Dienstag): jetzt erst die erste beantworten, die zweite bleibt offen
                wartend.pop().fulfill(status=201, body="ok", headers={"Access-Control-Allow-Origin": "*"})
            else:
                wartend.append(route)

        portal.page.route("https://mensa.test/**", antworten)
        portal.ablehnen = {MONTAG, DIENSTAG}
        portal.anfrage_nach_klick = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        dienstag = ergebnis["tage"][DIENSTAG]["grund"]
        self.assertIn("Anfragen der Seite danach: POST PlanForm.aspx (ohne Antwort).", dienstag)
        self.assertNotIn("201", dienstag)
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_skriptfehler_stehen_nur_als_datenfreie_fehlerart_in_der_meldung(self):
        # Review PR #37 (P1): Der Grund landet in Protokoll und Auftragsergebnis. Freier Text der Portalseite (Namen, Beträge) aus Skript-
        # oder Konsolenfehlern darf dort nie stehen, nur die Fehlerart.
        portal = self.portal(bestellt={MONTAG})
        portal.ablehnen = {MONTAG}
        portal.portaltext_fehler_nach_klick = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertTrue(grund.endswith(" Skriptfehler der Seite: „Fehler ohne bekannte Art“; „ReferenceError“; „TypeError“."), grund)
        for privat in ("Erika", "Moritz", "Beispiel", "Sonnenschein", "Kontostand", "12,50", "3,20"):
            self.assertNotIn(privat, grund)

    def test_verdeckter_knopf_steht_als_nicht_ausgefuehrter_klick_in_der_meldung(self):
        # Nutzer 16.12.2026 (abends): „keine Änderung“ ohne jeden Zusatz. Scheitert der Klick selbst (hier liegt ein unsichtbares
        # Element über der Seite), sagt die Meldung das, statt den Fehler still zu verschlucken; gebucht wird nichts.
        portal = self.portal(bestellt={MONTAG})
        portal.vorab_html = '<div style="position:fixed;inset:0;z-index:9"></div>'
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        grund = ergebnis["tage"][MONTAG]["grund"]
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Der Klick wurde nicht ausgeführt (ein anderes Element der Seite lag über dem Knopf).", grund)
        self.assertNotIn("wurde ausgeführt.", grund)
        self.assertEqual((portal.bestellt, len(portal.klicks)), ({MONTAG}, 0))

    def test_klickgrund_nennt_nur_feste_texte(self):
        self.assertEqual(mensamax._klick_grund(Exception("Timeout 4000ms exceeded. <div> intercepts pointer events")),
                         "ein anderes Element der Seite lag über dem Knopf")
        self.assertEqual(mensamax._klick_grund(Exception("Timeout 4000ms exceeded. element is not visible")),
                         "der Knopf war nicht sichtbar")
        self.assertEqual(mensamax._klick_grund(Exception("Timeout 4000ms exceeded. Erfundener Name")), "Zeitüberschreitung")
        self.assertEqual(mensamax._klick_grund(ValueError("Erfundener Name")), "Fehler ValueError")

    def test_neuer_teil_schneidet_an_wortgrenzen(self):
        # Review-Finding Claude (Runde 3): gleiche Anfangsbuchstaben an der Einfügestelle verschoben den Schnitt mitten ins Wort.
        kopf = "Angemeldet als Erfundener Elternteil Speiseplan der Woche Guthaben 40,00 €"
        self.assertEqual(mensamax._neuer_teil(kopf.replace("Speiseplan", "Stornierung nicht möglich. Speiseplan"), [kopf]),
                         "Stornierung nicht möglich.")
        self.assertEqual(mensamax._neuer_teil("Ganz neuer Hinweis", [kopf]), "Ganz neuer Hinweis")
        self.assertEqual(mensamax._neuer_teil(kopf + " Ende", ["Anderer Text"]), kopf + " Ende")  # kein Bezug: ganzer Text

    def test_hinweislesen_hat_eine_kurze_frist(self):
        # Review-Finding Claude: das Lesen darf auf einer langsamen Seite nicht die üblichen 30 Sekunden je Tag warten.
        aufrufe = []

        class Koerper:
            def evaluate(self, skript, arg=None, **kwargs):
                aufrufe.append(kwargs)
                return ["Ein Hinweis"]

        class Rahmen:
            def locator(self, _auswahl):
                return Koerper()

        anbieter = mensamax.Portal.__new__(mensamax.Portal)
        anbieter.frame = Rahmen()
        self.assertEqual(anbieter.sichtbare_hinweise(), ["Ein Hinweis"])
        self.assertEqual(aufrufe, [{"timeout": 2000}])

    def test_unbekannte_rueckfrage_in_der_seite_stoppt_die_uebrigen_tage(self):
        # Review-Finding Codex: wie ein unbekannter Browserdialog stoppt sie den ganzen Lauf (docs/mensamax-buchen.md, Abschnitt 3).
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = "Wollen Sie wirklich alle Bestellungen der Woche löschen?"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        self.assertEqual([t for t, _ in gesendet], [MONTAG])
        self.assertEqual(ergebnis["tage"][DIENSTAG]["gesendet"], False)
        self.assertIn("unbekannte Bestätigungsfrage", ergebnis["tage"][DIENSTAG]["grund"])
        self.assertTrue(portal.unbekannte_frage)  # buchen() stoppt damit auch weitere Wochen und Kinder
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_trotzdem_abbestellen_sagt_bei_fristmeldung_mit_zusatz_nein(self):
        # Review-Finding Codex: dieselbe Fristangabe mit einer Sammelfrage darf nie „Ja“ bekommen.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = "Die Bestellfrist ist bereits abgelaufen. Wollen Sie alle Bestellungen dieser Woche löschen?"
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertNotEqual(ergebnis["tage"][MONTAG]["grund"], mensamax.FRIST_NEIN)  # kein „Trotzdem abbestellen“ dafür
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_fristmeldung_mit_weiterem_absatz_bekommt_nein_und_stoppt(self):
        # Review des Nutzers (Codex, P1): der erste Absatz passt genau, das Fenster enthält aber noch eine Sammelfrage.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = f"<p>{mensamax.FRIST_WORTLAUT}</p><p>Auch alle weiteren Tage?</p>"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Auch alle weiteren Tage", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual([t for t, _ in gesendet], [MONTAG])  # unbekannte Rückfrage: danach nichts mehr gesendet
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_trotzdem_klickt_nur_den_ja_knopf_der_meldung(self):
        # Review des Nutzers (Codex, P1): ein weiterer sichtbarer „Ja“-Knopf auf der Seite wird nie ausgelöst.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.fremder_ja = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())  # der Knopf in der Meldung wurde geklickt
        self.assertIsNone(portal.page.evaluate("() => window.fremdeKlicks"))

    def test_mehrdeutiges_meldungsfenster_bekommt_keinen_klick(self):
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_text = f"{mensamax.FRIST_WORTLAUT}<input type='button' value='Ja'>"  # zwei „Ja“ im selben Fenster
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("nicht eindeutig", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_zusatz_ausserhalb_des_inneren_blocks_bekommt_kein_ja(self):
        # Review des Nutzers (Codex, P1): Der Zusatz steht im äußeren Dialog, Text und Knöpfe in einem inneren Block.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_roh = ('<div role="dialog"><p>Dies gilt für alle Bestellungen der Woche.</p><div>' + mensamax.FRIST_WORTLAUT
                              + '<div><button id="ja">Ja</button> <button id="nein">Nein</button></div></div></div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("alle Bestellungen der Woche", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_positionierter_innenblock_im_dialog_mit_zusatz_bekommt_kein_ja(self):
        # Review des Nutzers (Codex, P1): Der Innenblock ist absolut positioniert, der Zusatz steht im äußeren Dialog.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_roh = ('<div role="dialog"><p>Dies gilt für alle Bestellungen der Woche.</p><div style="position:absolute">'
                              + mensamax.FRIST_WORTLAUT + '<input type="button" value="Ja" id="ja"><input type="button" value="Nein" id="nein">'
                              '</div></div>')
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("nicht eindeutig", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual([t for t, _ in gesendet], [MONTAG])  # kein weiterer Versand
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_trotzdem_gilt_nur_fuer_die_freigegebenen_tage(self):
        # Review des Nutzers (Codex, P2): Fragt MensaMax unerwartet auch für einen nicht gewarnten Tag nach, bekommt er „Nein“.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG, DIENSTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist={MONTAG})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual(ergebnis["tage"][DIENSTAG]["grund"], mensamax.FRIST_NEIN)
        self.assertEqual(portal.bestellt, {DIENSTAG})

    def test_knoepfe_eines_anderen_dialogs_werden_nie_geklickt(self):
        # Review des Nutzers (Codex, P1): Text und Knöpfe in zwei benachbarten Dialogen.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_roh = (f'<div role="dialog">{mensamax.FRIST_WORTLAUT}</div>'
                              '<div role="dialog"><input type="button" value="Ja" id="ja"><input type="button" value="Nein" id="nein"></div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("nicht eindeutig", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_offen_gebliebene_rueckfrage_stoppt_vor_dem_naechsten_klick(self):
        # Review des Nutzers (Codex, P1): Die Montagsmeldung bleibt nach „Nein“ stehen; freigegeben ist nur Dienstag. Sie darf nie
        # als Meldung des Dienstags „Ja“ bekommen.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_bleibt = True
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", trotz_frist={DIENSTAG})
        self.assertEqual([t for t, _ in gesendet], [MONTAG])
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((ergebnis["tage"][DIENSTAG]["gesendet"], ergebnis["tage"][DIENSTAG]["grund"]),
                         (False, mensamax.OFFENE_RUECKFRAGE))
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})
        # Codex-Review (P2): Der Stopp gilt für den ganzen Lauf, auch wenn die Meldung danach verschwindet (andere Woche, Kind).
        self.assertTrue(portal.unbekannte_frage)
        self.assertIn("Rückfrage offen", mensamax._stopp_text(portal))
        portal.meldung_bleibt = False
        portal.frist_vorbei = set()
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {DIENSTAG: 380}, "abbestellen")
        self.assertEqual((gesendet, ergebnis["tage"][DIENSTAG]["grund"]), ([], mensamax.OFFENE_RUECKFRAGE))
        self.assertEqual(portal.bestellt, {MONTAG, DIENSTAG})

    def test_ausgeblendete_vorlage_verdeckt_die_sichtbare_meldung_nicht(self):
        # Review des Nutzers (Codex, P2): Eine versteckte Meldungsvorlage steht vor der sichtbaren Rückfrage.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.vorab_html = (f'<div role="dialog" style="display:none">{mensamax.FRIST_WORTLAUT}'
                             '<input type="button" value="Ja"><input type="button" value="Nein"></div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def test_zweite_sichtbare_rueckfrage_in_anderem_fenster_ist_nicht_eindeutig(self):
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.meldung_roh = (f'<div role="dialog">{mensamax.FRIST_WORTLAUT}<input type="button" value="Ja" id="ja">'
                              '<input type="button" value="Nein" id="nein"></div>'
                              '<div role="dialog">Wollen Sie alle Bestellungen der Woche löschen?</div>')
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("nicht eindeutig", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, {MONTAG})

    def test_ja_ohne_wirkung_empfiehlt_nicht_noch_einmal_trotzdem(self):
        # Review des Nutzers (Codex, P2): Nach „Ja“ ohne Änderung nicht erneut „Trotzdem abbestellen“ empfehlen.
        portal = self.portal(bestellt={MONTAG})
        portal.frist_vorbei = {MONTAG}
        portal.ja_ohne_wirkung = True
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen", trotz_frist=True)
        montag = ergebnis["tage"][MONTAG]
        self.assertEqual(montag["ergebnis"], "nicht_gebucht")
        self.assertNotEqual(montag["grund"], mensamax.FRIST_NEIN)
        self.assertIn("„Ja“ gewählt", montag["grund"])

    def test_trotzdem_gilt_nie_beim_bestellen(self):
        portal = self.portal()
        portal.frist_vorbei = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "bestellen", trotz_frist=True)
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual(portal.bestellt, set())

    def test_zielzustand_schon_erreicht_sendet_nichts(self):
        portal = self.portal(bestellt={MONTAG})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380})
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][MONTAG]["gesendet"]), ("nicht_gebucht", False))
        self.assertIn("schon", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual((gesendet, portal.klicks, portal.neu_geladen), ([], [], False))

    def test_geaenderter_preis_stoppt_den_tag_vor_dem_klick(self):
        portal = self.portal(preise={MONTAG: 420})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertIn("Preis", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(self.preis_vor_klick, {})
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "bestaetigt")  # Teilfehler: der andere Tag geht durch
        self.assertEqual(portal.bestellt, {DIENSTAG})
        self.assertEqual([t for t, _ in gesendet], [DIENSTAG])

    def test_fehlender_preis_in_der_vorschau_stoppt_das_bestellen(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: None})
        self.assertEqual((ergebnis["tage"][MONTAG]["gesendet"], gesendet, portal.klicks), (False, [], []))

    def test_preis_eines_weiteren_tages_wird_vor_dessen_klick_neu_geprueft(self):
        portal = self.portal()
        portal.preise_nach_klick = {DIENSTAG: 480}  # nach dem Montagsklick steigt der Dienstagspreis
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "bestaetigt", DIENSTAG: "nicht_gebucht"})
        self.assertIn("Preis", ergebnis["tage"][DIENSTAG]["grund"])
        self.assertEqual(([t for t, _ in gesendet], portal.bestellt), ([MONTAG], {MONTAG}))

    def test_durchgang_nimmt_jeden_preis_an_und_meldet_ihn(self):
        # Ungelesene Tage in einem Durchgang (Entscheidung des Nutzers vom 21.12.2026): kein Preis in der Vorschau, ein abweichender
        # Preis und eine Änderung nach dem ersten Klick werden gesendet; der gelesene Preis steht am Tag. Ein schon bestellter Tag nicht.
        portal = self.portal(preise={MONTAG: 420}, bestellt={MITTWOCH})
        portal.preise_nach_klick = {DIENSTAG: 480}
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: None, MITTWOCH: None}, preis_offen=True)
        tage = ergebnis["tage"]
        self.assertEqual({t: e["ergebnis"] for t, e in tage.items()}, {MONTAG: "bestaetigt", DIENSTAG: "bestaetigt", MITTWOCH: "nicht_gebucht"})
        self.assertEqual((tage[MONTAG]["preis_cent"], tage[DIENSTAG]["preis_cent"]), (420, 480))
        self.assertEqual(self.preis_vor_klick, {MONTAG: 420, DIENSTAG: 480})  # schon vor dem Klick an vor_senden übergeben
        self.assertEqual(tage[MITTWOCH]["grund"], mensamax.SCHON_BESTELLT)
        self.assertEqual(([t for t, _ in gesendet], portal.bestellt), ([MONTAG, DIENSTAG], {MONTAG, DIENSTAG, MITTWOCH}))

    def test_preis_offen_gilt_nie_beim_abbestellen(self):
        portal = self.portal(preise={MONTAG: 420}, bestellt={MONTAG})
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen", preis_offen=True)
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], gesendet), ("nicht_gebucht", []))
        self.assertIn("Preis", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(self.preis_vor_klick, {})

    def test_sammeldialog_wird_nie_bestaetigt(self):
        for text in ("Möchten Sie alle Bestellungen dieser Woche stornieren?", "Wollen Sie die Bestellungen der Woche stornieren?",
                     "Möchten Sie alle bestellten Tage stornieren?"):
            with self.subTest(text=text):
                portal = self.portal(bestellt={MONTAG, DIENSTAG})
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
                self.assertEqual((portal.klicks, portal.bestellt), ([], {MONTAG, DIENSTAG}))  # nichts geändert

    def test_nach_unbekannter_frage_wird_nichts_mehr_gesendet(self):
        portal = self.portal()

        def vor(tag):
            portal.dialogtext = "Möchten Sie alle Bestellungen dieser Woche bestellen?" if tag == MONTAG else None
            portal.zeichnen()

        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, vor=vor)
        self.assertEqual([t for t, _ in gesendet], [MONTAG])  # für den Dienstag wird nicht einmal „gesendet“ gespeichert
        self.assertEqual(portal.bestellt, set())
        self.assertEqual(ergebnis["tage"][DIENSTAG]["ergebnis"], "nicht_gebucht")
        self.assertTrue(portal.unbekannte_frage)

    def test_nur_bekannte_einzelfragen_werden_bestaetigt(self):
        for text in ("Möchten Sie die Bestellung einschließlich der Folgetermine stornieren?",
                     "Möchten Sie die Bestellung dieses Tages und alle Folgetage stornieren?",
                     "Möchten Sie die Bestellung stornieren und das Guthaben auszahlen?"):
            with self.subTest(text=text):
                portal = self.portal(bestellt={MONTAG, DIENSTAG})
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
                self.assertEqual((portal.klicks, portal.bestellt), ([], {MONTAG, DIENSTAG}))
                self.assertIn("MensaMax fragte", ergebnis["tage"][MONTAG]["grund"])  # der Wortlaut wird gemeldet, damit er bekannt wird
        for text, bestellen in (("Möchten Sie die Bestellung für Montag, 07.12.2026 wirklich stornieren?", False),
                                ("Wollen Sie wirklich bestellen?", True)):
            with self.subTest(erlaubt=text):
                portal = self.portal(bestellt={MONTAG} if not bestellen else set())
                portal.dialogtext = text
                portal.zeichnen()
                ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "bestellen" if bestellen else "abbestellen")
                self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")

    def test_aenderung_nicht_gewaehlter_tage_ist_nie_bestaetigt(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.mitaendern = {DIENSTAG}  # die Seite storniert beim Klick auf Montag auch Dienstag
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "unklar")
        self.assertIn("nicht gesendete Tage", ergebnis["tage"][MONTAG]["grund"])
        self.assertIn("08.12.", ergebnis["tage"][MONTAG]["grund"])
        self.assertEqual(portal.bestellt, set())  # passiert ist es, bestätigt wird es nie

    def test_geaendert_wird_auch_ein_gewaehlter_aber_nicht_gesendeter_tag_gemeldet(self):
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.mitaendern = {DIENSTAG}  # die Seite ändert beim Klick auf Montag auch Dienstag
        spaeter = []

        def vor(tag):
            if tag == DIENSTAG:
                raise mensamax.NichtSenden("Die Abbestellfrist ist inzwischen abgelaufen – nichts gesendet.")
            spaeter.append(tag)

        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen", vor=vor)
        self.assertEqual(portal.bestellt, set())  # beide storniert, obwohl Dienstag nicht gesendet wurde
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][DIENSTAG]["ergebnis"]), ("unklar", "unklar"))
        self.assertIn("nicht gesendet, hat sich in MensaMax aber geändert", ergebnis["tage"][DIENSTAG]["grund"])
        self.assertIn("Abbestellfrist", ergebnis["tage"][DIENSTAG]["grund"])

    def test_ablehnung_durch_mensamax_ist_nicht_gebucht(self):
        portal = self.portal()
        portal.ablehnen = {MONTAG}
        ergebnis, _ = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({t: e["ergebnis"] for t, e in ergebnis["tage"].items()}, {MONTAG: "nicht_gebucht", DIENSTAG: "bestaetigt"})
        self.assertTrue(ergebnis["tage"][MONTAG]["gesendet"])
        self.assertEqual(portal.bestellt, {DIENSTAG})

    def test_tag_ohne_gerichtstext_ist_bestellbar_und_abbestellbar(self):
        portal = self.portal()
        portal.ohne_gericht = {MONTAG, DIENSTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual(portal.bestellt, set())

    def test_gesperrter_tag_und_fehlender_knopf_werden_nicht_geklickt(self):
        portal = self.portal()
        portal.gesperrt, portal.ohne_knopf = {MONTAG}, {DIENSTAG}
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380})
        self.assertEqual({e["ergebnis"] for e in ergebnis["tage"].values()}, {"nicht_gebucht"})
        self.assertEqual((gesendet, portal.klicks), ([], []))

    def test_abbestellen_wie_im_echten_mensamax_ueber_bestellen_knopf(self):
        # Echtes MensaMax (Hinweis des Nutzers 12/2026): Auch das bestellte Gericht trägt „Bestellen“, ein Klick storniert.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.titel_bestellt = "Bestellen"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "bestaetigt")
        self.assertEqual((len(gesendet), len(portal.klicks), portal.bestellt), (1, 1, {DIENSTAG}))  # nur der gewählte Tag
        # Wiederholt: Montag ist schon abbestellt, es wird nichts mehr gesendet (kein erneutes Bestellen durch den Umschalter).
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], gesendet, len(portal.klicks)), ("nicht_gebucht", [], 1))
        self.assertEqual(portal.bestellt, {DIENSTAG})

    def test_unbekannte_aufschrift_beim_abbestellen_wird_nicht_geklickt_und_genannt(self):
        # Bens Meldung 12/2026: Abbestellen scheiterte mit „bietet Stornieren nicht eindeutig an“. Die Meldung nennt jetzt die
        # Aufschrift, die MensaMax tatsächlich zeigt, damit sie geprüft und ergänzt werden kann. Geklickt wird sie nie.
        portal = self.portal(bestellt={MONTAG, DIENSTAG})
        portal.titel_bestellt = "Neu unbekannt"
        portal.zeichnen()
        ergebnis, gesendet = self.buchen(portal, {MONTAG: 380, DIENSTAG: 380}, "abbestellen")
        for tag in (MONTAG, DIENSTAG):
            self.assertEqual(ergebnis["tage"][tag]["ergebnis"], "nicht_gebucht")
            self.assertIn("(gefunden: „Neu unbekannt“)", ergebnis["tage"][tag]["grund"])
        self.assertEqual((gesendet, portal.klicks, portal.bestellt), ([], [], {MONTAG, DIENSTAG}))
        portal.ohne_knopf = {MONTAG}
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, "abbestellen")
        self.assertIn("(gefunden: keine Aufschrift)", ergebnis["tage"][MONTAG]["grund"])

    def test_tag_ohne_menue_wird_nicht_gesendet(self):
        portal = self.portal()
        ergebnis, gesendet = self.buchen(portal, {date(2026, 12, 12): 380})  # Samstag: kein Menü
        self.assertEqual((ergebnis["tage"][date(2026, 12, 12)]["gesendet"], gesendet), (False, []))

    def test_unbekannte_seite_wirft_vor_dem_senden(self):
        portal = self.portal()
        portal.markierung = "neue-klasse"
        portal.zeichnen()
        with self.assertRaisesRegex(mensamax.SeitenFehler, "Markierung „= bereits bestellt“"):
            self.buchen(portal, {MONTAG: 380})
        self.assertEqual(portal.klicks, [])

    def test_unpassender_dialog_wird_abgebrochen_und_nicht_als_bestellt_gemeldet(self):
        portal = self.portal()
        portal.dialogtext = "Möchten Sie Ihr Kind für diesen Tag abmelden?"  # falscher Dialog beim Bestellen
        portal.zeichnen()
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual(ergebnis["tage"][MONTAG]["ergebnis"], "nicht_gebucht")
        self.assertEqual((portal.klicks, portal.bestellt), ([], set()))

    def test_seite_nach_dem_senden_nicht_lesbar_ist_unklar(self):
        portal = self.portal()
        portal.nach_senden_defekt = True
        ergebnis, _ = self.buchen(portal, {MONTAG: 380})
        self.assertEqual((ergebnis["tage"][MONTAG]["ergebnis"], ergebnis["tage"][MONTAG]["gesendet"]), ("unklar", True))
        self.assertIsInstance(ergebnis["woche"], str)
        self.assertEqual(portal.bestellt, {MONTAG})  # gesendet wurde es, bestätigt ist es nicht

    def test_speichern_des_zustands_scheitert_dann_wird_nicht_gesendet(self):
        portal = self.portal()

        def kaputt(tag):
            raise RuntimeError("Datenbank gesperrt")

        ergebnis, _ = self.buchen(portal, {MONTAG: 380}, vor=kaputt)
        self.assertEqual((ergebnis["tage"][MONTAG]["gesendet"], ergebnis["tage"][MONTAG]["ergebnis"]), (False, "nicht_gebucht"))
        self.assertEqual((portal.klicks, portal.bestellt), ([], set()))


if __name__ == "__main__":
    unittest.main()
