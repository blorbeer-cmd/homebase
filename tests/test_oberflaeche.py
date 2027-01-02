"""Browsertest A6: "Heute", "Woche" und "Essen" in 375 px, am Tablet und am PC, hell und dunkel, mit Tastatur.

Läuft mit Playwright und Microsoft Edge (wie der Windows-Prototyp). Fehlt beides, wird der Test
lokal übersprungen; in der CI (HOMEBASE_UI_PFLICHT=1) ist er Pflicht. Mit
HOMEBASE_SCREENSHOTS=<Ordner> werden Bildschirmfotos für den PR gespeichert.
"""

import copy
import http.client
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from homebase import daten, server, speicher, zugang
from homebase.ansicht import ELTERN, FAMILIE
from homebase.bestellkern import sim as mensamax_sim

from . import anfragen_abwarten
from .hilfen import ansicht_oeffnen, ausnahme_formular, ausnahme_kinder, ausnahme_kinder_waehlen, ausnahme_loeschen, ausnahme_schliessen, ausnahme_tage_waehlen, beruehrhoehe, HANDY_TIPP

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    sync_playwright = None

CODES = {ELTERN: "ui-test-eltern-01", FAMILIE: "ui-test-familie-01"}
GROESSEN = {"handy": (375, 812), "tablet": (1100, 900), "pc": (1366, 900)}
PFLICHT = os.environ.get("HOMEBASE_UI_PFLICHT") == "1"
FOTOS = os.environ.get("HOMEBASE_SCREENSHOTS")


def nicht_bestellt(name):
    """Essenszeile eines Kindes in „Tag bearbeiten“ ohne Bestellung; fehlt das Essen an einem Betreuungstag, heißt sie „Essen fehlt“."""
    return re.compile(f"{name}: (Nicht bestellt|Essen fehlt)")


def dialogtext(dialog):
    """Text von „Tag bearbeiten“ mit „Name: Status“ in einer Zeile (der Name steht für Vorleser davor, sichtbar darunter)."""
    return re.sub(r"(\w+):\n+", r"\1: ", dialog.inner_text()).replace(": Essen fehlt", ": Nicht bestellt (Essen fehlt)")


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class OberflaecheA6(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = daten.laden()
        cls.zustand = server.Zustand(d, dict(CODES), d["demo_jetzt"])
        cls.server = server.erzeugen(cls.zustand, "127.0.0.1", 0, protokoll=False)
        cls.basis = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        # Microsoft Edge wie in der CI; lokal ersatzweise ein mit HOMEBASE_TEST_BROWSER angegebener Chromium.
        eigener = os.environ.get("HOMEBASE_TEST_BROWSER")
        try:
            optionen = {"executable_path": eigener} if eigener and not PFLICHT else {"channel": "msedge"}
            cls.browser = cls.pw.chromium.launch(**optionen)
        except Exception as fehler:  # noqa: BLE001
            cls.pw.stop()
            cls.server.shutdown()
            cls.server.server_close()
            if PFLICHT:
                raise
            raise unittest.SkipTest(f"Microsoft Edge nicht startbar: {fehler}") from None

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def seite(self, rolle, breite, hoehe, schema):
        kontext = self.browser.new_context(viewport={"width": breite, "height": hoehe}, color_scheme=schema, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(fehler, [], "JavaScript-Fehler auf der Seite"))
        seite.goto(self.basis + "/")
        seite.get_by_label("Zugangscode").fill(CODES[rolle])
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute").wait_for()
        return seite

    def test_persoenlicher_tag_am_handy_und_dashboard_am_tablet(self):
        ordner = self.enterContext(tempfile.TemporaryDirectory())
        roh = daten.roh_laden()
        roh["ausnahmen"].append({
            "id": "vertretung-ui", "art": "zustaendigkeit", "kind": "jonas", "datum": "2026-11-30", "holt": "papa",
        })
        next(t for t in roh["termine"] if t["id"] == "termin-chorprobe")["ende_nicht_festgelegt"] = True
        roh["termine"].append({
            "id": "test-kalenderfarbe-papa", "kalender": "papa-privat", "titel": "Brettspielabend",
            "start": "2026-11-30T20:00:00", "ende": "2026-11-30T21:00:00", "vertraulich": False,
        })
        d = daten.pruefen(roh)
        codes = {"mama": "ui-persoenlich-mama", "papa": "ui-persoenlich-papa"}
        z = server.Zustand(d, {FAMILIE: CODES[FAMILIE]}, d["demo_jetzt"], ordner,
                            iterationen=1000, basis_roh=roh, personen_codes=codes)
        sv = server.erzeugen(z, "127.0.0.1", 0, protokoll=False)
        threading.Thread(target=sv.serve_forever, daemon=True).start()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        basis = f"http://127.0.0.1:{sv.server_address[1]}/"
        faelle = (
            (codes["mama"], 320, 640, "light", "Mein Tag", "Papa holt ab"),
            (codes["papa"], 320, 640, "dark", "Mein Tag", "Du holst ab"),
            (codes["papa"], 1366, 900, "light", "Mein Tag", "Du holst ab"),
            (CODES[FAMILIE], 768, 1024, "light", "Heute", "Omi + Opa holt ab"),
            (CODES[FAMILIE], 1024, 768, "light", "Heute", "Omi + Opa holt ab"),
        )
        for code, breite, hoehe, schema, titel, text in faelle:
            with self.subTest(breite=breite, hoehe=hoehe, schema=schema):
                kontext = self.browser.new_context(viewport={"width": breite, "height": hoehe},
                                                   color_scheme=schema, locale="de-DE", has_touch=True, is_mobile=True)
                self.addCleanup(kontext.close)
                seite = kontext.new_page()
                seite.goto(basis)
                seite.get_by_label("Zugangscode").fill(code)
                seite.get_by_role("button", name="Anmelden").tap()
                seite.get_by_role("heading", name=titel, level=1).wait_for()  # am Handy „Übersicht · Mein Tag“
                persoenlich = titel == "Mein Tag"
                mobil = persoenlich and breite < 760
                aufgaben = "Deine Aufgaben" if mobil else "Meine Aufgaben"
                bereich = seite.get_by_role("region", name=aufgaben) if persoenlich else seite.get_by_role(
                    "region", name="Morgen · Dienstag, 1. Dezember")
                aufgabe = bereich.get_by_text(text, exact=True)
                box = aufgabe.bounding_box()
                self.assertGreaterEqual(box["y"], 0)
                self.assertLessEqual(box["y"] + box["height"], hoehe)
                self.pruefe_ansicht(seite, f"{titel} {breite}x{hoehe}")
                self.foto(seite, f"zugaenge-{breite}-{schema}.png")
                if mobil:
                    self.pruefe_persoenliche_handyansicht(seite, ist_mama=code == codes["mama"])
                elif persoenlich:
                    self.assertFalse(seite.locator("#handy-nav").is_visible())
                    seite.get_by_role("link", name="Nächster Tag").tap()
                    seite.wait_for_function("() => document.querySelector('.datum-wahl')?.value === '2026-12-01'")  # Datumsfeld im Kopf
                    self.assertLess(seite.get_by_role("heading", name="Meine Aufgaben").bounding_box()["y"], hoehe)
                else:
                    self.assertIn("Stand unbekannt", bereich.inner_text())
                    # Das Küchentablet (Dashboard) bearbeitet den Tag wie die Eltern (Entscheidung vom 07.12.2026).
                    self.assertEqual(seite.get_by_role("button", name="Tag bearbeiten").count(), 1)
                    self.assertEqual(seite.get_by_role("button", name="Dashboard").get_attribute("aria-pressed"), "true")

    def persoenliche_handyseite(self, breite=320, hoehe=640, schema="light", uhr=False, roh_aendern=None):
        """Eigener Server mit persönlichen Zugängen (Beispieldaten, Datenordner); angemeldet als Mama am Handy."""
        ordner = self.enterContext(tempfile.TemporaryDirectory())
        roh = daten.roh_laden()
        if roh_aendern:
            roh_aendern(roh)
        d = daten.pruefen(roh)
        codes = {"mama": "ui-persoenlich-mama", "papa": "ui-persoenlich-papa"}
        z = server.Zustand(d, {FAMILIE: CODES[FAMILIE]}, d["demo_jetzt"], ordner,
                            iterationen=1000, basis_roh=roh, personen_codes=codes)
        sv = server.erzeugen(z, "127.0.0.1", 0, protokoll=False)
        threading.Thread(target=sv.serve_forever, daemon=True).start()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        kontext = self.browser.new_context(viewport={"width": breite, "height": hoehe}, color_scheme=schema,
                                           locale="de-DE", has_touch=True, is_mobile=True)
        self.addCleanup(kontext.close)
        if uhr:
            kontext.clock.install()  # gesteuerte Uhr: der Fünf-Minuten-Takt lässt sich ohne Wartezeit auslösen
        seite = kontext.new_page()
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(fehler, [], "JavaScript-Fehler auf der Seite"))
        seite.goto(f"http://127.0.0.1:{sv.server_address[1]}/")
        seite.get_by_label("Zugangscode").fill(codes["mama"])
        seite.get_by_role("button", name="Anmelden").tap()
        seite.get_by_role("heading", name="Mein Tag", level=1).wait_for()  # am Handy „Übersicht · Mein Tag“
        return seite

    def test_uebersicht_zeigt_offene_punkte_einmal_und_beide_kinder_zusammen(self):
        # Beide Kinder ohne Abholung am selben Tag: „Abholung offen“ steht einmal mit beiden Namen, nicht je Kind und nicht noch einmal
        # unter „Meine Aufgaben“; der Kopf nennt Datum und Essenssymbole nicht zusätzlich (Wunsch des Nutzers vom 08.12.2026).
        def ohne_abholung(roh):
            for kind in roh["wochenrhythmus"][-1]["kinder"].values():
                for tag in kind.values():
                    if isinstance(tag, dict) and tag.get("kita"):
                        tag["holt"] = None
        for breite in (1366, 390):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=1000, roh_aendern=ohne_abholung)
                ansicht_oeffnen(seite, "#/tag/2026-12-01")  # „Heute“ hat dieselbe Überschrift: auf die Ansicht warten, nicht auf sie
                seite.locator("#aufgaben-titel").wait_for()
                aufgaben = seite.locator(".mein-tag")
                abholung = aufgaben.locator(".hinweis", has_text="Abholung offen")
                self.assertEqual(abholung.count(), 1)  # nicht je Kind
                self.assertIn("Mila & Jonas · 15:00 · Abholung offen", abholung.inner_text())
                self.assertEqual(aufgaben.get_by_role("link", name="Wer übernimmt?").count(), 1)
                self.assertEqual(aufgaben.locator(".meine-aufgaben").count(), 0)  # nicht noch einmal als eigene Aufgabe
                if breite > 900:
                    kopf = seite.locator(".view-head")
                    self.assertEqual(kopf.locator(".sub").count(), 0)  # Datum steht im Datumsfeld
                    self.assertEqual(kopf.locator(".kuerzel-reihe").count(), 0)  # kein Essen im „Mein Tag“-Kopf
                    self.assertEqual(seite.locator(".tagesablauf-kopf .kuerzel-reihe").count(), 1)
                    # Der offene Eintrag im Tagesablauf bleibt Text ohne zweite Karte.
                    hintergrund = seite.locator(".timeline > li.offen .t-karte").first.evaluate("e => getComputedStyle(e).backgroundColor")
                    self.assertIn(hintergrund, ("rgba(0, 0, 0, 0)", "transparent"))

    def test_wer_uebernimmt_traegt_die_angemeldete_person_ein(self):
        def ohne_abholung(roh):
            for kind in roh["wochenrhythmus"][-1]["kinder"].values():
                for tag in kind.values():
                    if isinstance(tag, dict) and tag.get("kita"):
                        tag["holt"] = None
        seite = self.persoenliche_handyseite(breite=1366, hoehe=1000, roh_aendern=ohne_abholung)
        seite.evaluate("location.hash = '#/tag/2026-12-01'")
        link = seite.locator(".mein-tag").get_by_role("link", name="Wer übernimmt?")
        self.assertIn("person=mama", link.get_attribute("href"))
        link.click(modifiers=["ControlOrMeta"])  # ein neuer Tab bekommt das volle Formular unter „Ausnahmen“
        self.assertEqual(seite.locator("#wer-dialog[open]").count(), 0)
        link.click()
        dialog = seite.get_by_role("dialog", name="Wer holt Mila & Jonas ab?")
        dialog.wait_for()
        self.assertTrue(dialog.get_by_role("radio", name="Mama").is_checked())  # Mama ist eingetragen und kann es ändern
        self.assertEqual(seite.evaluate("location.hash"), "#/tag/2026-12-01")  # die Übersicht bleibt stehen

    def test_essen_mit_beispieldaten_verweist_auf_die_uebersicht(self):
        # Mehrere Tage bestellt nur die gemeinsame Bestelloberfläche, und die gibt es nur mit echten Daten.
        for breite, hoehe in ((320, 640), (1200, 900)):
            for schema in ("light", "dark"):
                with self.subTest(breite=breite, schema=schema):
                    seite = self.persoenliche_handyseite(breite=breite, hoehe=hoehe, schema=schema)
                    geladen = []
                    seite.on("request", lambda r: geladen.append(r.url))
                    ansicht_oeffnen(seite, "#/tag/2026-12-02")
                    ansicht_oeffnen(seite, "#/organisieren/essen/2026-12-02")
                    seite.get_by_role("heading", name="Mehrere Tage bestellen").wait_for()
                    self.assertEqual(seite.get_by_role("heading", name="Essen", level=1).count(), 1)
                    self.pruefe_ohne_ueberlauf(seite, f"Essen mit Beispieldaten {breite} px {schema}")
                    self.assertFalse([u for u in geladen if "essen-neu.js" in u or "/api/essen/" in u])
                    seite.get_by_role("link", name="Zur Übersicht").click()
                    seite.locator("main[data-route='#/tag/2026-12-02']").wait_for()

    def test_glocke_in_der_uebersicht_am_handy_mit_beispieldaten(self):
        # Entscheidung des Nutzers vom 28.12.2026: Die Glocke steht in jedem Bereich rechts in der Kopfzeile, auch nach dem Neuzeichnen und Drehen.
        for breite, schema in ((320, "light"), (390, "dark")):
            with self.subTest(breite=breite, schema=schema):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=700, schema=schema)
                kopf = seite.locator("#inhalt > .handy-kopf").get_by_role("button", name="Mitteilungen")
                for ziel in ("#/tag/2026-12-02", "#/woche/2026-12-02", "#/tag/2026-12-03", "#/organisieren/essen/2026-12-02", "#/organisieren/ausnahmen", "#/profil"):
                    ansicht_oeffnen(seite, ziel)
                    kopf.wait_for()
                    r = kopf.bounding_box()
                    self.assertGreaterEqual(r["x"] + r["width"], breite - 20, ziel)
                    self.pruefe_ohne_ueberlauf(seite, f"Glocke {ziel} {breite} px")
                kopf.tap()
                seite.get_by_role("dialog", name="Mitteilungen").get_by_text("Noch keine Mitteilungen.").wait_for()
                seite.keyboard.press("Escape")
                seite.set_viewport_size({"width": 1000, "height": 700})
                seite.locator(".appbar-rechts").get_by_role("button", name="Mitteilungen").wait_for()

    def test_essen_mit_beispieldaten_wechselt_mit_der_breite_die_navigation(self):
        seite = self.persoenliche_handyseite(breite=390, hoehe=800)
        ansicht_oeffnen(seite, "#/organisieren/essen/2026-12-02")
        reiter = seite.locator("#inhalt a[href^='#/organisieren/ausnahmen']")
        unten = seite.locator("#handy-nav a[data-nav=ausnahmen]")
        self.assertEqual((reiter.count(), unten.is_visible()), (0, True))
        seite.set_viewport_size({"width": 1200, "height": 900})
        reiter.first.wait_for()
        self.assertFalse(unten.is_visible())
        seite.set_viewport_size({"width": 390, "height": 800})
        self.warte_bis(seite, lambda: reiter.count() == 0, "am Handy ohne Reiter")
        self.assertTrue(unten.is_visible())

    def test_fruehere_adresse_der_zeitraumseite_oeffnet_essen(self):
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/organisieren/essen/zeitraum/2026-12-16")
        seite.get_by_role("heading", name="Mehrere Tage bestellen").wait_for()
        self.assertEqual(seite.locator("#handy-nav a[data-nav=essen]").get_attribute("href"), "#/organisieren/essen/2026-12-16")

    def test_pc_tag_kopf_wie_essen_kalenderspalte_und_etiketten(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        seite.get_by_role("heading", name="Mein Tag", exact=True, level=1).wait_for()
        # Kopf wie in Essen: oben die Reiter, darunter Titel links und Datumszeile rechts.
        titel = seite.get_by_role("heading", name="Mein Tag", exact=True, level=1).bounding_box()
        umschalter = seite.get_by_role("navigation", name="Tag oder Woche").bounding_box()
        zeile = seite.locator(".datum-nav").bounding_box()
        self.assertGreater(titel["y"], umschalter["y"] + umschalter["height"])
        self.assertAlmostEqual(titel["y"] + titel["height"] / 2, zeile["y"] + zeile["height"] / 2, delta=4)
        self.assertGreater(zeile["x"], titel["x"] + titel["width"])
        # Fester Monatskalender in einer Spalte links, immer offen; Tippen auf einen Tag wechselt den Tag.
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.wait_for()
        self.assertEqual(spalte.locator(".handy-datumwahl").count(), 0)
        self.assertEqual(seite.locator(".handy-datumskarte").count(), 0)
        tagesablauf = seite.get_by_role("region", name="Tagesablauf")
        # Kalender als Etikett und Endzeit unter der Startzeit, wie am Handy.
        termin = tagesablauf.locator("li.termin").filter(has_text="Bibliothek")
        self.assertEqual(termin.locator(".t-zeit time").all_inner_texts(), ["17:30"])
        self.assertNotIn("bis ", termin.locator(".t-zeit").inner_text())
        self.assertEqual(termin.locator(".t-quelle").inner_text(), "Familienkalender")
        for tag in ("2026-11-30", "2026-12-05"):  # Codex-Review PR #8: Tagesknöpfe mindestens 44 px breit
            self.assertGreaterEqual(spalte.locator(f"[data-datum='{tag}']").bounding_box()["width"], 43.9)
        spalte.locator("[data-datum='2026-12-02']").click()
        seite.wait_for_function("() => document.querySelector('.datum-wahl')?.value === '2026-12-02'")  # Datumsfeld im Kopf
        self.assertEqual(spalte.locator("[data-ausgewaehlt]").get_attribute("data-datum"), "2026-12-02")
        # Die Woche nutzt dieselbe Spalte.
        seite.get_by_role("navigation", name="Tag oder Woche").get_by_role("link", name="Woche").click()
        seite.get_by_role("list", name="Tage der Woche").wait_for()
        self.assertTrue(seite.get_by_role("complementary", name="Monatskalender").is_visible())
        self.pruefe_ohne_ueberlauf(seite, "PC Woche mit Kalenderspalte")
        # Codex-Review PR #8: Auch auf sehr breiten Bildschirmen bleibt jede Wochenkarte breit genug (Datum und Kürzel überlagern sich nicht).
        self.breite_setzen(seite, 1920, 1000)
        karte = seite.locator(".woche > li").first
        self.assertGreaterEqual(karte.bounding_box()["width"], 200)
        link = karte.locator(".tag-link").bounding_box()
        kuerzel = karte.locator(".kuerzel-reihe").bounding_box()
        self.assertLessEqual(link["x"] + link["width"], kuerzel["x"] + 1)

    def test_feste_kalenderspalte_blockiert_weder_nachladen_noch_escape(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.wait_for()
        # Codex-Review PR #8: Escape schließt die feste Spalte nicht.
        spalte.locator("[data-datum='2026-12-02']").focus()
        seite.keyboard.press("Escape")
        self.assertTrue(spalte.locator(".handy-monat").is_visible())
        # Rückkehr zum Fenster lädt nach, auch wenn die feste Spalte im DOM steht.
        abrufe = []
        seite.on("request", lambda r: abrufe.append(r.url) if "/api/tag" in r.url else None)
        seite.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        self.warte_bis(seite, lambda: bool(abrufe), "Nachladen trotz fester Kalenderspalte")

    def wischgeste(self, seite, flaeche, dx, schritte=8, loslassen=True, y=None):
        """Echte Touch-Geste über die DevTools (Pointer-Ereignisse mit pointerType "touch") quer über eine Fläche (Höhe y
        im Fenster, sonst nahe ihrem oberen Rand)."""
        cdp = seite.context.new_cdp_session(seite)
        box = flaeche.bounding_box()
        x, y = box["x"] + box["width"] / 2, y if y is not None else box["y"] + min(box["height"] / 2, 60)
        punkt = lambda dx_: [{"x": x + dx_, "y": y}]  # noqa: E731
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": punkt(0)})
        for i in range(1, schritte + 1):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": punkt(dx * i / schritte)})
        if loslassen:
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        return cdp

    def gezogen(self, seite, flaeche, dx, beschreibung):
        """Wartet, bis die Fläche im selben Anteil gedreht ist, wie der Finger über die Breite gezogen hat (karussell in app.js)."""
        self.warte_bis(seite, lambda: flaeche.evaluate("""(f, dx) => { const w = /rotateY\\((-?[\\d.]+)deg/.exec(f.style.transform);
            return Boolean(w) && Math.abs(w[1] / 90 * (f.offsetWidth + 12) - dx) < 0.5; }""", dx), beschreibung)

    def uebergaenge_aufzeichnen(self, seite):
        """Zeichnet ab jetzt jede Animation im Browser auf (Element, Schlüsselbilder bzw. CSS-Name): auch eine bereits beendete bleibt
        prüfbar (Codex-Review PR #26)."""
        seite.evaluate("""() => {
            window.__uebergaenge = [];
            const animate = Element.prototype.animate;
            Element.prototype.animate = function (bilder, optionen) {
                window.__uebergaenge.push({ klasse: String(this.className), bilder: JSON.stringify(bilder) });
                return animate.call(this, bilder, optionen);
            };
            document.addEventListener("animationstart", (e) =>
                window.__uebergaenge.push({ klasse: String(e.target.className), name: e.animationName }));
        }""")
        return lambda: seite.evaluate("() => window.__uebergaenge.splice(0)")

    def test_wischen_folgt_dem_finger_rastet_ein_oder_federt_zurueck(self):
        # Wunsch des Nutzers vom 07.12.2026: Beim Wischen soll spürbar sein, dass etwas passiert.
        seite = self.persoenliche_handyseite(breite=360)
        flaeche = seite.locator(".handy-wischflaeche")
        datum = seite.locator(".handy-datumwahl")
        anfang = datum.inner_text()
        # Während der Geste folgt der Inhalt dem Finger.
        cdp = self.wischgeste(seite, flaeche, -60, loslassen=False)
        self.gezogen(seite, flaeche, -60, "Inhalt folgt dem Finger")
        cdp.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
        self.warte_bis(seite, lambda: flaeche.evaluate("e => e.style.transform") == "", "Zurückfedern nach Abbruch")
        # Zu kurz: federt zurück, der Tag bleibt.
        self.wischgeste(seite, flaeche, -28)
        self.warte_bis(seite, lambda: flaeche.evaluate("e => e.style.transform") == "", "zurückgefedert")
        self.assertEqual(datum.inner_text(), anfang)
        # Weit genug: der nächste Tag gleitet herein und das Datum oben leuchtet kurz auf.
        uebergaenge = self.uebergaenge_aufzeichnen(seite)
        self.wischgeste(seite, flaeche, -150)
        self.warte_bis(seite, lambda: datum.inner_text() != anfang, "nächster Tag nach Wischen")
        self.assertIn("/tag/", seite.evaluate("location.hash"))
        self.pruefe_wischuebergang(seite, uebergaenge, verschoben=True)
        # Zurück nach rechts: wieder der Ausgangstag.
        self.wischgeste(seite, seite.locator(".handy-wischflaeche"), 150)
        self.warte_bis(seite, lambda: datum.inner_text() == anfang, "voriger Tag nach Wischen")
        # Am Ende des erlaubten Zeitraums folgt der Inhalt nur gebremst und federt immer zurück.
        seite.evaluate("location.hash = '#/tag/2035-12-31'")
        self.warte_bis(seite, lambda: "31. Dez" in datum.inner_text(), "letzter erlaubter Tag")
        flaeche = seite.locator(".handy-wischflaeche")
        cdp = self.wischgeste(seite, flaeche, -200, loslassen=False)
        self.gezogen(seite, flaeche, -40, "gebremst am Ende des Zeitraums")
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        seite.wait_for_timeout(300)
        self.assertEqual(seite.evaluate("location.hash"), "#/tag/2035-12-31")
        self.assertEqual(flaeche.evaluate("e => e.style.transform"), "")
        self.pruefe_ohne_ueberlauf(seite, "nach dem Wischen")

    def test_wischen_geht_auch_unter_wenig_inhalt_bis_zur_unteren_leiste(self):
        # Wunsch des Nutzers vom 07.12.2026: Gewischt wird überall, wo Daten stehen könnten, nicht nur auf den vorhandenen Einträgen.
        seite = self.persoenliche_handyseite(breite=360, hoehe=740)
        datum = seite.locator(".handy-datumwahl")
        for ziel, unten, hoehe in (("#/tag/2026-12-05", ".handy-datumskarte", 740), ("#/woche/2026-11-30", ".handy-datumskarte", 900)):
            with self.subTest(ziel=ziel):
                seite.set_viewport_size({"width": 360, "height": hoehe})
                ansicht_oeffnen(seite, ziel)
                flaeche = seite.locator(".handy-wischflaeche")
                leiste = seite.locator(unten).bounding_box()
                box = flaeche.bounding_box()
                self.assertGreaterEqual(box["y"] + box["height"], leiste["y"] - 24, "Wischfläche reicht bis zur unteren Leiste")
                y = leiste["y"] - 30
                inhalt_unten, teile = flaeche.evaluate("""e => {
                    const sichtbar = [...e.querySelectorAll('*')].filter(k => k.checkVisibility());
                    const unten = Math.max(...sichtbar.map(k => k.getBoundingClientRect().bottom));
                    return [unten, sichtbar.filter(k => k.getBoundingClientRect().bottom >= unten - 1).map(k => k.outerHTML.slice(0, 80))];
                }""")
                self.assertGreater(y, inhalt_unten + 40, f"unter dem Inhalt ist freie Fläche {ziel} {teile}")
                anfang = datum.inner_text()
                self.wischgeste(seite, flaeche, -150, y=y)
                self.warte_bis(seite, lambda: datum.inner_text() != anfang, "Wechsel nach Wischen auf freier Fläche")
                self.pruefe_ohne_ueberlauf(seite, f"Wischfläche {ziel}")
                self.assertLessEqual(seite.evaluate("document.documentElement.scrollHeight"), hoehe + 1, "kein zusätzliches Scrollen")

    def test_wischen_mit_bewegung_reduzieren_verschiebt_nichts(self):
        seite = self.persoenliche_handyseite(breite=360)
        seite.emulate_media(reduced_motion="reduce")
        flaeche = seite.locator(".handy-wischflaeche")
        datum = seite.locator(".handy-datumwahl")
        anfang = datum.inner_text()
        uebergaenge = self.uebergaenge_aufzeichnen(seite)
        cdp = self.wischgeste(seite, flaeche, -150, loslassen=False)
        seite.wait_for_timeout(100)
        self.assertEqual(flaeche.evaluate("e => e.style.transform"), "")
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        self.warte_bis(seite, lambda: datum.inner_text() != anfang, "nächster Tag nach Wischen")
        # Nur eine kurze Überblendung, keine Verschiebung.
        self.pruefe_wischuebergang(seite, uebergaenge, verschoben=False)

    def pruefe_wischuebergang(self, seite, uebergaenge, verschoben):
        """Nach einem Wischen: Der Nachbar glitt an seinen Platz (oder die neue Fläche blendete nur über) und das Datum oben leuchtete auf."""
        self.warte_bis(seite, lambda: seite.evaluate(
            "() => window.__uebergaenge.some(u => u.name === 'wisch-hinweis' && u.klasse.includes('handy-datumwahl'))"),
            "Datum leuchtet auf")
        alle = uebergaenge()
        bilder = lambda klasse: [u["bilder"] for u in alle if klasse in u["klasse"] and "bilder" in u]  # noqa: E731
        if verschoben:
            self.assertTrue(any("rotateY(0deg)" in b.split("},")[-1] for b in bilder("wisch-nachbar")), f"Nachbar rastet nicht ein: {alle}")
            self.assertFalse([b for b in bilder("handy-wischflaeche") if "rotateY" not in b], f"zweite Bewegung nach dem Einrasten: {alle}")
        else:
            self.assertTrue([b for b in bilder("handy-wischflaeche") if '"opacity":1' in b.replace(" ", "")], f"keine Überblendung: {alle}")
            self.assertFalse([u for u in alle if "translate" in u.get("bilder", "") or "rotate" in u.get("bilder", "")], alle)
            self.assertFalse(bilder("wisch-nachbar"))

    def test_nachbar_kommt_beim_ziehen_mit_herein(self):
        # Entscheidung des Nutzers vom 25.12.2026 („Karussell“): Der nächste Tag, die nächste Woche und der nächste Monat hängen daneben.
        seite = self.persoenliche_handyseite(breite=360)
        nachbar = seite.locator(".wisch-nachbar")
        for ziel, erwartet in (("#/tag/2026-12-03", ".mein-tag"), ("#/woche/2026-11-30", ".handy-wochenzeile")):
            with self.subTest(ziel=ziel):
                ansicht_oeffnen(seite, ziel)
                flaeche = seite.locator(".handy-wischflaeche")
                vorher = flaeche.bounding_box()
                ruhend = (round(vorher["x"]), round(vorher["width"]))
                cdp = self.wischgeste(seite, flaeche, -120, loslassen=False)
                nachbar.locator(erwartet).first.wait_for()
                self.gezogen(seite, flaeche, -120, "Finger angekommen")
                a, b = flaeche.bounding_box(), nachbar.bounding_box()
                self.assertTrue(0 <= b["x"] - a["x"] - a["width"] <= 16, (a, b))  # Kante an Kante auf dem Würfel
                self.assertEqual(nachbar.evaluate("n => n.offsetTop"), flaeche.evaluate("f => f.offsetTop"))
                self.assertGreaterEqual(min(a["y"], b["y"]), vorher["y"] - 1, "ragt beim Drehen über den Kopf")
                self.assertEqual(nachbar.evaluate("n => [n.inert, n.ariaHidden, n.querySelectorAll('[id], [data-fokus], [data-datum]').length]"),
                                 [True, "true", 0])
                self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - innerWidth"), 0, f"beim Ziehen {ziel}")
                bild = nachbar.locator(erwartet).first.inner_text()
                # Review PR #86, Runde 3: Ohne die Kennungen fehlten dem Bild Abstände, „Tag bearbeiten“ sprang nach dem Wechsel.
                masse = "f => [...f.querySelectorAll('.tagesablauf-kopf, .tagesablauf-kopf ~ *')].map((e) => [e.offsetTop, e.offsetHeight])"
                bild_masse = nachbar.evaluate(masse)
                cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                self.warte_bis(seite, lambda: seite.evaluate("location.hash") != ziel and nachbar.count() == 0, "neue Ansicht steht")
                self.assertEqual(seite.locator(f".handy-wischflaeche {erwartet}").first.inner_text(), bild)
                versatz = lambda werte: [[oben - werte[0][0], hoehe] for oben, hoehe in werte]  # noqa: E731
                self.assertEqual(versatz(seite.locator(".handy-wischflaeche").evaluate(masse)), versatz(bild_masse))
                neu = seite.locator(".handy-wischflaeche").bounding_box()
                self.assertEqual((round(neu["x"]), round(neu["width"])), ruhend)
        # Der Monatskalender: Nachbarmonat daneben, danach genau ein Raster an seinem Platz.
        seite.locator(".handy-datumwahl").click()
        raster = seite.locator("#handy-monat .handy-monatstage").first
        cdp = self.wischgeste(seite, raster, -120, loslassen=False)
        self.gezogen(seite, raster, -120, "Finger angekommen")
        self.assertGreaterEqual(nachbar.locator(".handy-datum").count(), 28)
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - innerWidth"), 0, "beim Ziehen im Monat")
        bild, titel = nachbar.inner_text(), seite.locator("#handy-monat-titel").inner_text()
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        self.warte_bis(seite, lambda: nachbar.count() == 0, "Monat eingerastet")
        self.assertNotEqual(seite.locator("#handy-monat-titel").inner_text(), titel)
        self.assertEqual(raster.inner_text(), bild)
        self.assertEqual(raster.evaluate("e => e.style.transform"), "")

    def test_nachbar_zeigt_nie_einen_ueberholten_oder_unbelegten_stand(self):
        seite = self.persoenliche_handyseite(breite=360)
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        nachbar = seite.locator(".wisch-nachbar")
        flaeche = seite.locator(".handy-wischflaeche")
        self.warte_bis(seite, lambda: seite.evaluate("nachbarDaten.size") >= 2, "Nachbarn vorgeladen")
        # Eine Änderung verwirft die vorgeladenen Tage.
        seite.evaluate("() => api('/api/gibt-es-nicht', { method: 'POST', body: '{}' }).catch(() => {})")
        self.warte_bis(seite, lambda: seite.evaluate("nachbarDaten.size") == 0, "verworfen nach einer Änderung")
        # Ohne Antwort steht dort nur, dass geladen wird.
        seite.route("**/api/tag?*", lambda route: route.abort())
        cdp = self.wischgeste(seite, flaeche, -120, loslassen=False)
        nachbar.get_by_text("wird geladen").wait_for()
        self.assertEqual(nachbar.locator(".panel").count(), 0)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
        self.warte_bis(seite, lambda: nachbar.count() == 0, "zurückgefedert")
        # Vergrößern: Ein zweiter Finger bricht das Blättern ab.
        box = flaeche.bounding_box()
        x, y = box["x"] + 200, box["y"] + 60
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y, "id": 1}]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x - 100, "y": y, "id": 1}]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x - 100, "y": y, "id": 1}, {"x": x, "y": y + 40, "id": 2}]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        self.warte_bis(seite, lambda: nachbar.count() == 0, "abgebrochen")
        self.assertEqual(seite.evaluate("location.hash"), "#/tag/2026-12-03")

    def nachbarn_vorgeladen(self, seite):
        # Nur die Nachbarn der offenen Ansicht: Die der vorigen kommen womöglich erst nach dem Wechsel an und zählten sonst mit.
        self.warte_bis(seite, lambda: seite.evaluate("""() => { const { ansicht, datum } = aktuelleRoute(), woche = ansicht === "woche";
            return [1, -1].every((r) => nachbarDaten.get(nachbarPfad(woche ? wochenZiel(datum, r) : plusTage(datum, r), woche))?.daten); }"""), "Nachbarn vorgeladen")

    def test_zwei_flaechen_kurz_nacheinander_lassen_den_tag_nicht_haengen(self):
        # Review PR #86: Wer während des Einrastens auf einer zweiten Fläche (damals die Tagesleiste, heute der Monatskalender) wischte, sah danach dauerhaft nur das Bild des Nachbartages.
        seite = self.persoenliche_handyseite(breite=360)
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.locator(".handy-datumwahl").click()
        self.nachbarn_vorgeladen(seite)
        seite.evaluate("""() => { const alt = Element.prototype.animate; Element.prototype.animate = function (s, o) {
            return alt.call(this, s, o?.duration === 320 ? { ...o, duration: 4000 } : o); }; }""")  # die zweite Geste beginnt sicher mitten im Einrasten
        self.wischgeste(seite, seite.locator(".handy-wischflaeche"), -150)
        self.wischgeste(seite, seite.locator("#handy-monat .handy-monatstage").first, -150)
        self.warte_bis(seite, lambda: seite.evaluate("location.hash") == "#/tag/2026-12-04", "der erste Schritt gilt")
        self.warte_bis(seite, lambda: "4. Dez." in seite.locator(".handy-datumwahl").inner_text(), "neuer Tag gezeichnet")
        self.warte_bis(seite, lambda: seite.locator("main > .wisch-nachbar").count() == 0, "kein Nachbar bleibt stehen")
        self.assertEqual(seite.locator(".handy-wischflaeche").evaluate("f => [f.style.transform, f.style.opacity]"), ["", ""])

    def test_langsamer_abruf_nach_dem_einrasten_sagt_dass_er_laedt(self):
        # Review PR #86: Der Nachbartag stand unter dem alten Datum, ohne Hinweis auf das Laden.
        seite = self.persoenliche_handyseite(breite=360)
        for ziel, pfad, text in (("#/tag/2026-12-03", "tag", "Fr., 4. Dez. wird aktualisiert"), ("#/woche/2026-11-30", "woche", "13.12. wird aktualisiert")):
            with self.subTest(ziel=ziel):
                seite.evaluate("nachbarDaten.clear()")
                ansicht_oeffnen(seite, ziel)
                self.nachbarn_vorgeladen(seite)
                wartend, halten = [], [True]
                seite.route(f"**/api/{pfad}?*", lambda route: wartend.append(route) if halten else route.continue_())
                self.wischgeste(seite, seite.locator(".handy-wischflaeche"), -150)
                meldung = seite.locator(".wisch-laedt")
                meldung.get_by_text(text).wait_for()
                self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
                halten.clear()
                for route in wartend:
                    route.continue_()
                self.warte_bis(seite, lambda: meldung.count() == 0 and seite.locator(".wisch-nachbar").count() == 0, "neue Ansicht steht")

    def test_hinweis_kommt_auch_wenn_das_bild_erst_nach_dem_einrasten_da_ist(self):
        # Review PR #86, Runde 3: Lud beim Einrasten noch irgendein Nachbar, fehlte der Hinweis für immer, und der neue Tag stand unter dem alten Datum.
        seite = self.persoenliche_handyseite(breite=360)
        meldung, bild = seite.locator(".wisch-laedt"), seite.locator("main > .wisch-nachbar")
        with self.subTest("Bild antwortet vor der Ansicht"):
            ansicht_oeffnen(seite, "#/tag/2026-12-03")
            self.nachbarn_vorgeladen(seite)
            seite.evaluate("nachbarDaten.clear()")
            wartend = []
            seite.route("**/api/tag?datum=2026-12-04", lambda route: wartend.append(route))
            self.wischgeste(seite, seite.locator(".handy-wischflaeche"), -150)
            meldung.wait_for(state="attached")
            self.assertTrue(bild.get_by_text("wird geladen").is_visible())
            self.assertFalse(meldung.is_visible(), "zwei Hinweise übereinander")
            self.warte_bis(seite, lambda: len(wartend) == 2, "Bild und Ansicht laden")
            wartend[0].continue_()
            bild.locator(".panel").first.wait_for()
            self.assertTrue(meldung.is_visible(), "neuer Tag unter altem Datum ohne Hinweis")
            wartend[1].continue_()
            self.warte_bis(seite, lambda: meldung.count() == 0 and bild.count() == 0, "neue Ansicht steht")
            seite.unroute("**/api/tag?datum=2026-12-04")
        with self.subTest("Richtungswechsel, der andere Nachbar lädt noch"):
            ansicht_oeffnen(seite, "#/tag/2026-12-10")
            self.warte_bis(seite, lambda: seite.evaluate("['2026-12-09', '2026-12-11'].every((d) => nachbarDaten.get(nachbarPfad(d, false))?.daten)"), "Nachbarn vorgeladen")
            seite.evaluate("nachbarDaten.delete(nachbarPfad('2026-12-09', false))")
            wartend = []
            seite.route("**/api/tag?*", lambda route: wartend.append(route))
            cdp = self.wischgeste(seite, seite.locator(".handy-wischflaeche"), 60, loslassen=False)
            bild.get_by_text("wird geladen").wait_for()
            box = seite.locator("main").bounding_box()
            y = box["y"] + 60
            for x in (180, 100, 40):
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y}]})
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            meldung.get_by_text("Fr., 11. Dez. wird aktualisiert").wait_for()
            for route in wartend:
                route.continue_()

    def test_nachbar_ist_nie_aelter_als_die_gezeigte_ansicht(self):
        # Review PR #86: Eine Änderung von einem anderen Gerät kam in der Ansicht an, der vorgeladene Nachbar blieb bis zu zwei Minuten alt.
        seite = self.persoenliche_handyseite(breite=360)
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        self.nachbarn_vorgeladen(seite)
        seite.evaluate("""async () => {
            const senden = async (pfad, inhalt) => (await fetch(pfad, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(inhalt) })).json();
            const ausnahme = { art: "krank", kind: "mila", von: "2026-12-02", bis: "2026-12-02" };
            const vorschau = await senden("/api/ausnahmen/vorschau", { ausnahme });
            await senden("/api/ausnahmen", { ausnahme, anfrage_id: "anderes-geraet-1", vorschau_stand: vorschau.vorschau_stand });
        }""")  # an api() vorbei, wie von einem anderen Gerät
        with seite.expect_response(lambda r: "datum=2026-12-02" in r.url):
            seite.evaluate("route({ hintergrund: true })")
        self.warte_bis(seite, lambda: seite.evaluate("[...nachbarDaten.values()].every((e) => e.daten)"), "Nachbarn neu gelesen")
        cdp = self.wischgeste(seite, seite.locator(".handy-wischflaeche"), 120, loslassen=False)
        bild = seite.locator("main > .wisch-nachbar")
        bild.locator(".panel").first.wait_for()
        alt = bild.inner_text()
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        self.warte_bis(seite, lambda: seite.evaluate("location.hash") == "#/tag/2026-12-02" and bild.count() == 0, "neuer Tag steht")
        self.assertIn("Bleibt zuhause", alt)
        self.assertEqual(seite.locator(".handy-wischflaeche").inner_text(), alt)

    def test_nachbar_fuellt_sich_auch_wenn_das_vorladen_den_abruf_ersetzt(self):
        # Review PR #86: Wer gleich nach dem Zeichnen zog, sah „wird geladen“, solange der Finger lag, obwohl die Antwort längst da war.
        seite = self.persoenliche_handyseite(breite=360)
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        self.nachbarn_vorgeladen(seite)
        for zweite_zuerst in (False, True):
            with self.subTest(zweite_zuerst=zweite_zuerst):
                seite.evaluate("nachbarDaten.clear()")
                wartend = []
                seite.route("**/api/tag?datum=2026-12-04", lambda route: wartend.append(route))
                cdp = self.wischgeste(seite, seite.locator(".handy-wischflaeche"), -120, loslassen=False)
                nachbar = seite.locator("main > .wisch-nachbar")
                nachbar.get_by_text("wird geladen").wait_for()
                seite.evaluate("() => { nachbarLaden('2026-12-04', false, true); }")  # das Vorladen 0,4 s nach dem Zeichnen
                self.warte_bis(seite, lambda: len(wartend) == 2, "beide Abrufe laufen")
                for route in (reversed(wartend) if zweite_zuerst else wartend):
                    route.continue_()
                nachbar.locator(".panel").first.wait_for()
                cdp.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
                self.warte_bis(seite, lambda: nachbar.count() == 0, "zurückgefedert")
                seite.unroute("**/api/tag?datum=2026-12-04")

    def test_wischen_bleibt_bei_neuerer_navigation_und_zeigt_uebergang_auch_nach_langsamem_abruf(self):
        # Codex-Review PR #26: Ein Tipp auf „Profil“ während des Hinausgleitens gewinnt; ein langsamer Abruf verliert den Übergang nicht.
        seite = self.persoenliche_handyseite(breite=360)
        datum = seite.locator(".handy-datumwahl")
        self.wischgeste(seite, seite.locator(".handy-wischflaeche"), -150)
        seite.evaluate("() => { location.hash = '#/profil'; }")
        seite.wait_for_timeout(600)
        self.assertEqual(seite.evaluate("location.hash"), "#/profil")
        seite.evaluate("() => { location.hash = '#/heute'; }")
        seite.locator(".handy-wischflaeche").wait_for()
        anfang = datum.inner_text()
        seite.route("**/api/tag?*", lambda route: (seite.wait_for_timeout(1800), route.continue_()))
        uebergaenge = self.uebergaenge_aufzeichnen(seite)
        self.wischgeste(seite, seite.locator(".handy-wischflaeche"), -150)
        self.warte_bis(seite, lambda: datum.inner_text() != anfang, "nächster Tag nach langsamem Abruf")
        self.pruefe_wischuebergang(seite, uebergaenge, verschoben=True)

    def test_wischen_uebersteht_verworfenen_abruf_und_neue_geste_loest_zurueckfedern_ab(self):
        # Codex-Review PR #26 (Runde 2): Ein überholter Abruf desselben Tages verbraucht den Übergang nicht, und eine neue Geste
        # während des Zurückfederns folgt sofort dem Finger.
        seite = self.persoenliche_handyseite(breite=360)
        datum = seite.locator(".handy-datumwahl")
        flaeche = seite.locator(".handy-wischflaeche")
        cdp = self.wischgeste(seite, flaeche, -28)
        cdp = self.wischgeste(seite, flaeche, 60, loslassen=False)
        self.gezogen(seite, flaeche, 60, "neue Geste folgt dem Finger trotz Zurückfedern")
        self.assertEqual(flaeche.evaluate("e => e.getAnimations().length"), 0)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
        self.warte_bis(seite, lambda: flaeche.evaluate("e => e.style.transform") == "", "zurück nach Abbruch")
        anfang = datum.inner_text()
        abrufe = []
        def verzoegert(route):
            abrufe.append(route.request.url)
            seite.wait_for_timeout(700)
            route.continue_()
        seite.route("**/api/tag?*", verzoegert)
        uebergaenge = self.uebergaenge_aufzeichnen(seite)
        self.wischgeste(seite, flaeche, -150)
        self.warte_bis(seite, lambda: len(abrufe) == 1, "erster Tagesabruf")
        seite.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")  # zweiter Abruf, der erste wird verworfen
        self.warte_bis(seite, lambda: datum.inner_text() != anfang, "nächster Tag")
        self.assertGreaterEqual(len(abrufe), 2, "kein zweiter Abruf ausgelöst")
        self.pruefe_wischuebergang(seite, uebergaenge, verschoben=True)

    def test_kalendertage_in_den_formularen_sind_bei_320_px_gross_genug(self):
        seite = self.persoenliche_handyseite(breite=320)
        for pfad, wurzel in (("#/organisieren/ausnahmen/neu", "form .zeitraum-monat"),):
            with self.subTest(pfad=pfad):
                ansicht_oeffnen(seite, pfad)  # erst messen, wenn die Ansicht steht: Die vorige hat auch einen Kalender
                ausnahme_formular(seite)
                tag = seite.locator(f"{wurzel} .handy-datum").first
                tag.wait_for()
                box = tag.bounding_box()
                self.assertGreaterEqual(box["width"], 40)
                self.assertGreaterEqual(box["height"], HANDY_TIPP)
                self.pruefe_ohne_ueberlauf(seite, f"Formularkalender {pfad}")

    def test_kopf_von_tag_und_woche_steht_gleich_und_bleibt_beim_wechsel_stehen(self):
        # Entscheidung des Nutzers vom 26.12.2026: Kopf wie in Essen. Reiter oben, darunter Titel links, Datenstand und Datumszeile rechts.
        for code, breiten in ((None, (800, 1000, 1366, 1440)), (FAMILIE, (1100,))):
            seite = self.seite(code, 1100, 900, "light") if code else self.persoenliche_handyseite(breite=1366, hoehe=900)
            for breite in breiten:
                self.breite_setzen(seite, breite, 900)
                lagen = []
                for pfad in ("#/heute", "#/woche"):
                    with self.subTest(breite=breite, pfad=pfad):
                        ansicht_oeffnen(seite, pfad)  # erst messen, wenn genau diese Ansicht gezeichnet ist
                        lage = seite.evaluate("""() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
                            const [reiter, titel, zeile, stand] = ['.kopfzeile .unter-reiter', '.uebersicht-kopf h1', '.kopf-rechts .datum-nav', '#stand-knopf'].map(r);
                            return { reiterUnten: reiter.bottom, titel: titel.y, mitte: titel.y + titel.height / 2, zeile: zeile.y + zeile.height / 2, rechts: zeile.right, stand: stand.right, links: zeile.x }; }""")
                        self.assertLessEqual(lage["reiterUnten"], lage["titel"])
                        self.assertAlmostEqual(lage["mitte"], lage["zeile"], delta=8)
                        self.assertLess(lage["stand"], lage["links"])
                        lagen.append((round(lage["zeile"]), round(lage["rechts"])))
                        self.assertEqual(seite.locator("[data-fokus='heute-link']").count(), 0)  # heute ist schon zu sehen
                        self.pruefe_ohne_ueberlauf(seite, f"Kopf {pfad} bei {breite} px")
                self.assertEqual(lagen[0], lagen[1], "die Datumszeile springt beim Wechsel")
            ansicht_oeffnen(seite, "#/tag/2026-12-09")
            self.assertEqual(seite.locator("[data-fokus='heute-link']").get_attribute("href"), "#/heute")

    def test_zeitraumkalender_verlaesst_den_erlaubten_bereich_weder_per_pfeil_noch_per_wischen(self):
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen/neu")
        ausnahme_formular(seite)
        seite.locator("#a-art").select_option("krank")
        zeitraum = seite.get_by_role("group", name="Wann?", exact=True)
        zeitraum.wait_for()
        weiter = zeitraum.get_by_role("button", name="Nächster Monat")
        seite.evaluate("() => { const k = () => document.querySelector('.zeitraum-monat [aria-label=\"Nächster Monat\"]');"
                       " while (!k().disabled) k().click(); }")
        self.assertTrue(weiter.is_disabled())
        letzter = zeitraum.locator("h3").inner_text()
        self.assertIn("2035", letzter)
        # Wischen nach links (nächster Monat) bleibt am Ende stehen; der Monat hat wählbare Tage.
        self.wischen(seite, zeitraum.locator(".handy-monatstage"), -84)
        seite.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")  # Bild gezeichnet
        self.assertEqual(zeitraum.locator("h3").inner_text(), letzter)
        self.assertGreater(zeitraum.locator(".handy-datum:not([disabled]):not([data-nachbarmonat])").count(), 0)

    def test_vorbelegte_ausnahme_ohne_eingabe_ueberlebt_den_breitenwechsel(self):
        seite = self.persoenliche_handyseite()
        seite.evaluate("location.hash = '#/organisieren/ausnahmen/neu?art=krank&datum=2026-12-09'")
        seite.locator("#a-art").wait_for()
        self.assertEqual((seite.locator("#a-art").input_value(), seite.locator("#a-datum").input_value()), ("krank", "2026-12-09"))
        for breite, hoehe in ((1000, 800), (320, 640)):
            self.breite_setzen(seite, breite, hoehe)
            seite.locator("#a-art").wait_for()
            self.assertEqual((seite.locator("#a-art").input_value(), seite.locator("#a-datum").input_value()), ("krank", "2026-12-09"))

    def test_datumskarte_ein_knopf_in_fester_breite_und_nichts_springt(self):
        # Entscheidung des Nutzers vom 26.12.2026: ein Knopf für Tag oder Woche, immer gleich breit; beim Umschalten und Blättern bleibt die Zeile stehen.
        messen = """() => ['.handy-ansicht', '.handy-datumwahl', '.handy-datumszeile > .handy-pfeil:first-child', '.handy-datumwahl + .handy-pfeil', '.handy-datumszeile']
            .map((s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map((w) => Math.round(w * 10) / 10); })"""
        for breite in (320, 375, 412):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=800)
                datum, knopf = seite.locator(".handy-datumwahl"), seite.locator(".handy-ansicht")
                lagen = []
                for ziel, zeilen, heute in (("#/heute", ["Heute", "Mo., 30. Nov."], None), ("#/tag/2026-12-01", ["Di., 1. Dez.", "morgen"], "links"),
                                            ("#/tag/2026-09-30", ["Mi., 30. Sept.", "vor 61 Tagen"], "rechts"), ("#/woche/2026-11-30", ["KW 49", "30.11. bis 06.12."], None),
                                            ("#/woche/2026-12-28", ["KW 53", "28.12. bis 03.01."], "links"), ("#/woche/2027-01-04", ["KW 1", "04.01. bis 10.01."], "links")):
                    ansicht_oeffnen(seite, ziel)
                    self.assertEqual(datum.locator("strong, small").all_inner_texts(), zeilen)
                    self.assertTrue(datum.evaluate("b => [b, ...b.querySelectorAll('strong, small')].every((e) => e.scrollWidth <= e.clientWidth + 1 || getComputedStyle(e).display === 'inline')"), ziel)
                    lagen.append(seite.evaluate(messen))
                    # „Heute“ schwebt darüber, nur wenn etwas anderes zu sehen ist; der Pfeil zeigt die Richtung.
                    sprung = seite.locator(".handy-heute")
                    self.assertEqual(sprung.count(), int(heute is not None), ziel)
                    if heute:
                        self.assertLessEqual(sprung.bounding_box()["y"] + sprung.bounding_box()["height"], seite.locator(".handy-karte").bounding_box()["y"])
                    self.pruefe_ohne_ueberlauf(seite, f"Datumskarte {ziel}")
                self.assertEqual([lage for lage in lagen if lage != lagen[0]], [])
                # Auch mit großer Schrift bleibt die Zeile gleich hoch, egal wie lang das Datum ist (Review PR #95, Runde 1). Schmaler bricht das Datum selbst um.
                if breite == 412:
                    seite.evaluate("document.documentElement.style.setProperty('font-size', '150%', 'important')")
                    hoehen = {}
                    for ziel in ("#/heute", "#/tag/2026-09-30", "#/woche/2026-11-30"):
                        ansicht_oeffnen(seite, ziel)
                        hoehen[ziel] = round(seite.locator(".handy-datumszeile").bounding_box()["height"])
                    self.assertEqual(len(set(hoehen.values())), 1, hoehen)
                    seite.evaluate("document.documentElement.style.removeProperty('font-size')")
                # Umschalten mit dem Knopf selbst: Er nennt die gewählte Ansicht und behält den Fokus.
                ansicht_oeffnen(seite, "#/tag/2026-12-09")
                self.assertEqual((knopf.inner_text().strip(), knopf.get_attribute("aria-label")), ("Tag", "Tag, zur Woche wechseln"))
                knopf.focus()
                seite.keyboard.press("Enter")
                seite.locator("main[data-route='#/woche/2026-12-09']").wait_for()
                self.assertEqual((knopf.inner_text().strip(), knopf.get_attribute("aria-label")), ("Woche", "Woche, zum Tag wechseln"))
                self.assertTrue(knopf.evaluate("e => e === document.activeElement"))
                self.assertEqual(seite.evaluate(messen), lagen[0])
                seite.keyboard.press("Enter")
                seite.locator("main[data-route='#/tag/2026-12-09']").wait_for()
                self.assertGreaterEqual(min(knopf.bounding_box()["width"], knopf.bounding_box()["height"]), HANDY_TIPP)

    def test_monatskalender_bleibt_offen_bis_man_ihn_zuklappt(self):
        # Wunsch des Nutzers vom 26.12.2026: auch nach der Wahl eines Tages, beim Blättern, beim Wechsel Tag/Woche und beim Neuladen.
        seite = self.persoenliche_handyseite(breite=375, hoehe=800)
        monat, datum = seite.locator("#handy-monat"), seite.locator(".handy-datumwahl")
        self.assertFalse(monat.is_visible())
        unten = datum.bounding_box()
        datum.tap()
        self.assertEqual(datum.get_attribute("aria-expanded"), "true")
        self.assertEqual(datum.bounding_box(), unten)  # klappt nach oben auf, die Zeile bleibt stehen
        monat.get_by_role("button", name="Nächster Monat").tap()
        monat.locator("[data-datum='2026-12-09']").tap()
        seite.locator("main[data-route='#/tag/2026-12-09']").wait_for()
        self.assertTrue(monat.is_visible())
        self.assertEqual(monat.locator("[data-ausgewaehlt]").get_attribute("data-datum"), "2026-12-09")
        seite.get_by_role("link", name="Nächster Tag").tap()
        seite.locator("main[data-route='#/tag/2026-12-10']").wait_for()
        self.assertTrue(monat.is_visible())
        seite.locator(".handy-ansicht").tap()
        seite.locator("main[data-route='#/woche/2026-12-10']").wait_for()
        # Die Woche steht als Band: Anfang und Ende gefüllt, dazwischen hell.
        self.assertEqual(monat.locator("[data-ausgewaehlt]").evaluate_all("l => l.map((e) => e.dataset.datum)"), ["2026-12-07", "2026-12-13"])
        self.assertEqual(monat.locator("[data-im-zeitraum]").count(), 5)
        seite.reload()
        seite.locator("main[data-route='#/woche/2026-12-10']").wait_for()
        self.assertTrue(monat.is_visible())
        self.assertEqual(seite.locator("#handy-monat-titel").inner_text(), "Dezember 2026")
        # Ein anderer Monat folgt dem Datum, auch wenn zuletzt weitergeblättert wurde.
        monat.get_by_role("button", name="Nächster Monat").tap()
        seite.locator(".handy-heute").tap()
        self.warte_bis(seite, lambda: seite.locator("#handy-monat-titel").inner_text() == "November 2026", "Monat folgt dem Datum")
        self.assertTrue(monat.is_visible())
        # Escape oder ein Tipp auf das Datum klappt zu, und das gilt dann ebenso weiter.
        monat.locator("[data-datum='2026-11-30']").focus()
        seite.keyboard.press("Escape")
        self.assertFalse(monat.is_visible())
        self.assertTrue(datum.evaluate("e => e === document.activeElement"))
        seite.reload()
        seite.locator(".handy-datumwahl").wait_for()
        self.assertFalse(monat.is_visible())
        # Auch auf einem niedrigen Bildschirm bleibt der ganze Kalender erreichbar, und unter der Karte verschwindet nichts.
        self.breite_setzen(seite, 667, 330)
        datum.tap()
        self.assertGreaterEqual(monat.bounding_box()["y"], 0)
        letzter = monat.locator("[data-datum]").last
        letzter.scroll_into_view_if_needed()
        self.assertLessEqual(letzter.bounding_box()["y"] + letzter.bounding_box()["height"], datum.bounding_box()["y"] + 1)
        seite.evaluate("scrollTo(0, 1e6)")
        ende = seite.locator(".handy-woche").bounding_box()
        self.assertLessEqual(ende["y"] + ende["height"], seite.locator(".handy-karte").bounding_box()["y"])

    def test_handy_woche_zeigt_alle_ausnahmen_und_termine_je_tag(self):
        # Wunsch des Nutzers vom 07.12.2026: mehr Angaben zu den Ausnahmen in der Wochenübersicht.
        seite = self.persoenliche_handyseite(breite=375, hoehe=812)
        seite.evaluate("location.hash = '#/woche/2026-11-30'")
        liste = seite.get_by_role("list", name="Tage der Woche")
        liste.wait_for()
        zeilen = liste.locator(":scope > li")
        zeile = lambda i: " | ".join(zeilen.nth(i).locator(".handy-wochen-ausnahmen > li").all_inner_texts()).replace("\n", " ")
        # Montag: Krankheit mit Notiz (Elternansicht) statt nur „Abholen entfällt“; Termine als leise Zeile.
        self.assertEqual(zeile(0), "Bleibt zuhause Mila · Erkältung (erfunden)")
        # Ein Termin aus veraltetem Kalender sagt das am Eintrag (Review PR #27).
        self.assertEqual(zeilen.nth(0).locator(".handy-wochen-termine").inner_text(), "16:30 Bibliothek · 19:00 Chorprobe (Stand veraltet)")
        # Dienstag: offene Punkte einzeln; gleiche Punkte beider Kinder in einer Zeile.
        self.assertIn("Mittagessen prüfen Mila & Jonas", zeile(1))
        self.assertIn("Termin während der Betreuungszeit Jonas", zeile(1))
        # Mittwoch: Abweichung mit Uhrzeit und Notiz; Donnerstag: beide offenen Punkte, auffällig gefärbt.
        self.assertEqual(zeile(2), "Papa bringt · 09:00 Jonas · Frühstück zu Hause")
        self.assertEqual(zeilen.nth(3).locator(".handy-wochen-aenderung").count(), 2)
        self.assertIn("14:30 · Abholung offen Jonas", zeile(3))
        self.assertIn("Essen fehlt Jonas", zeile(3))
        # Freitag: der Schließtag gilt für beide Kinder (vorher stand nur „Abholen entfällt · Mila“).
        self.assertEqual(zeile(4), "Kita geschlossen (Teamtag) Mila & Jonas")
        # Der Link nennt alles auch für Screenreader.
        name = zeilen.nth(4).get_by_role("link").get_attribute("aria-label")
        self.assertIn("Kita geschlossen (Teamtag) · Mila & Jonas", name)
        self.assertIn("Termine: 19:30 Elternabend Schule", name)
        self.pruefe_ohne_ueberlauf(seite, "Handy-Woche mit Ausnahmen")
        # Essen je Kind klein unter dem Datum (mit Zeichen, nicht nur Farbe) als ein Knopf in Berührungsgröße;
        # der Text der Ausnahmen nutzt die ganze restliche Breite.
        for i in range(7):
            link = zeilen.nth(i).locator(".handy-wochentag").bounding_box()
            zeile_box = zeilen.nth(i).bounding_box()
            self.assertGreaterEqual(link["x"] + link["width"], zeile_box["x"] + zeile_box["width"] - 2, i)
            essen = zeilen.nth(i).locator(".kuerzel-mini").bounding_box()
            self.assertLessEqual(essen["x"] + essen["width"], link["x"] + 1, i)
            self.assertGreaterEqual(min(essen["width"], essen["height"]), HANDY_TIPP, i)
        donnerstag = zeilen.nth(3).get_by_role("button", name="Essen am Donnerstag, 3. Dezember: Mila Bestellt, Jonas Nicht bestellt. Details öffnen")
        self.assertEqual(donnerstag.locator(".marke").all_text_contents(), ["M✓", "J!"])
        # Der Knopf zeigt den ausgeschriebenen Status je Kind (auch neutrale Zustände unterscheidbar) und führt zu den Details.
        montag = zeilen.nth(0).locator(".kuerzel-mini")
        montag.tap()
        dialog = seite.get_by_role("dialog", name="Essen · Montag, 30. November")
        dialog.wait_for()
        self.assertIn("Mila: Abbestellt", dialogtext(dialog))
        self.assertIn("Jonas: Bestellt", dialogtext(dialog))
        # Statt „Schließen“ ein kleines Kreuz in Berührungsgröße; ein Tipp neben das Fenster schließt es, einer hinein nicht.
        kreuz = dialog.get_by_role("button", name="Schließen")
        self.assertEqual(kreuz.inner_text().strip(), "")
        self.assertGreaterEqual(min(kreuz.bounding_box()["width"], kreuz.bounding_box()["height"]), HANDY_TIPP)
        seite.wait_for_function("() => document.getAnimations().length === 0")  # Fenster ist angekommen
        box = dialog.bounding_box()
        seite.mouse.click(box["x"] + 20, box["y"] + box["height"] - 6)
        self.assertTrue(dialog.is_visible())
        seite.mouse.click(box["x"] + box["width"] / 2, box["y"] - 30)  # am Handy steht das Fenster unten, daneben ist darüber
        dialog.wait_for(state="hidden")
        montag.tap()
        dialog.wait_for()
        dialog.get_by_role("button", name="Details zu Jonas").tap()
        seite.get_by_role("dialog", name="Jonas · Montag, 30. November").wait_for()
        seite.keyboard.press("Escape")
        self.warte_bis(seite, lambda: montag.evaluate("e => e === document.activeElement"), "Fokus zurück am Essen-Knopf")
        # Notizen stehen an ihrer Ausnahme; „Isst nicht mit“ erscheint mit Notiz; ein vorläufiger Punkt sagt das (Review PR #27).
        zeilen_text = seite.evaluate("""() => wochenAusnahmen({
            hinweise: [{ art: "abholung_offen", text: "14:30 · Abholung offen", kind: "mila", vorlaeufig: true }], entfaellt: [],
            kinder: [
              { id: "jonas", name: "Jonas", kita: true,
                bringen: { zeit: "09:00", person: "Papa", offen: false, abweichung: true, notiz: "Frühstück zu Hause" },
                abholen: { zeit: "13:15", person: "Papa", offen: false, abweichung: true, notiz: "Bus um 13:30" } },
              { id: "mila", name: "Mila", kita: true, essen_verzicht: { notiz: "Proviant dabei" },
                bringen: { zeit: "07:45", person: "Mama", offen: false, abweichung: false },
                abholen: { zeit: "14:30", person: null, offen: true, abweichung: true, notiz: "Kita schließt früher" } },
            ] }).map((a) => `${a.text} | ${a.meta}`)""")
        self.assertEqual(zeilen_text, ["14:30 · Abholung offen | Mila · Kita schließt früher · Vorläufig: Kalender veraltet", "Papa bringt · 09:00 | Jonas · Frühstück zu Hause",
                                       "Papa holt ab · 13:15 | Jonas · Bus um 13:30", "Isst nicht mit | Mila · Proviant dabei"])
        # Datum und Essen haben getrennte Tippflächen (Review PR #27): Die Essensfläche beginnt unter dem Datum.
        for i in range(7):
            datum_box = zeilen.nth(i).locator(".handy-wochendatum").bounding_box()
            self.assertGreaterEqual(zeilen.nth(i).locator(".kuerzel-mini").bounding_box()["y"], datum_box["y"] + datum_box["height"] - 0.5, i)
        # Per Tastatur geöffnet: Beim Neuzeichnen (Verbindung weg) bleibt der Fokus am Detailknopf, beim Schließen am Essensknopf.
        montag.focus()
        alter_knopf = montag.element_handle()
        seite.keyboard.press("Enter")
        dialog.wait_for()
        dialog.get_by_role("button", name="Details zu Jonas").focus()
        seite.context.set_offline(True)
        self.addCleanup(lambda: seite.context.set_offline(False))
        self.warte_bis(seite, lambda: "Stand unbekannt" in dialogtext(dialog), "Dialog zeigt den Offline-Stand")
        self.assertEqual(seite.evaluate("document.activeElement?.dataset.fokus"), "essen-kind-jonas")
        self.assertFalse(alter_knopf.evaluate("e => e.isConnected"), "Die Woche wurde neu gezeichnet")
        seite.keyboard.press("Escape")
        self.warte_bis(seite, lambda: seite.evaluate(
            "document.activeElement?.matches('.kuerzel-mini[data-datum=\"2026-11-30\"]') && document.activeElement.isConnected"),
            "Fokus zurück am aktuellen Essensknopf")
        # Wieder online zeichnet homebase die Woche im Hintergrund neu: erst danach weiter, sonst trifft „Enter“ den alten Knopf.
        offline_knopf = seite.locator(".kuerzel-mini[data-datum='2026-11-30']").element_handle()
        seite.context.set_offline(False)
        self.warte_bis(seite, lambda: not offline_knopf.evaluate("e => e.isConnected"), "Woche nach der Verbindung neu gezeichnet")
        # Gedreht in die breite Woche (ohne Essensknopf je Tag): Der Fokus geht beim Schließen an den Tageslink (Review PR #27).
        seite.locator(".kuerzel-mini[data-datum='2026-11-30']").focus()
        seite.keyboard.press("Enter")
        dialog.wait_for()
        seite.set_viewport_size({"width": 900, "height": 700})
        self.warte_bis(seite, lambda: seite.locator(".kuerzel-mini").count() == 0, "breite Woche")
        seite.keyboard.press("Escape")
        self.warte_bis(seite, lambda: seite.evaluate("document.activeElement?.getAttribute('href')") == "#/tag/2026-11-30",
                       "Fokus am Tageslink der breiten Woche")
        seite.set_viewport_size({"width": 375, "height": 812})
        self.warte_bis(seite, lambda: seite.locator(".kuerzel-mini").count() == 7, "wieder Handy-Woche")
        zeilen = seite.get_by_role("list", name="Tage der Woche").locator(":scope > li")
        # Tipp auf das Datum öffnet den Tag wie der Link.
        zeilen.nth(2).locator(".handy-wochendatum").tap()
        self.warte_bis(seite, lambda: seite.evaluate("location.hash") == "#/tag/2026-12-02", "Tag nach Tipp aufs Datum")

    def test_essenssymbol_der_handy_woche_bestellt_per_tastatur_und_gibt_den_fokus_zurueck(self):
        # Review PR #33: Nach der Buchung zeichnet die Woche neu; beim Schließen von „Tag bearbeiten“ geht der Fokus an das
        # aktuelle Essenssymbol desselben Tages, nicht ins Leere.
        seite = self.persoenliche_handyseite(breite=375, hoehe=812)
        seite.evaluate("location.hash = '#/woche/2026-11-30'")
        symbol = seite.locator(".kuerzel-mini[data-datum='2026-12-03']")
        symbol.wait_for()
        alter_knopf = symbol.element_handle()
        symbol.focus()
        seite.keyboard.press("Enter")
        fenster = seite.get_by_role("dialog", name="Essen · Donnerstag, 3. Dezember")
        fenster.get_by_role("button", name="Essen für Jonas bestellen").focus()
        seite.keyboard.press("Enter")
        dialog = seite.get_by_role("dialog", name="Bestellen · Donnerstag, 3. Dezember")
        dialog.get_by_role("button", name="Bestellen", exact=True).wait_for()
        self.assertEqual(seite.evaluate("document.activeElement?.textContent"), "Bestellen")
        seite.keyboard.press("Enter")
        dialog.get_by_text("✓ Jonas: Bestellt").wait_for()
        self.warte_bis(seite, lambda: not alter_knopf.evaluate("e => e.isConnected"), "Woche nach der Buchung neu gezeichnet")
        seite.keyboard.press("Escape")
        self.warte_bis(seite, lambda: seite.evaluate(
            "document.activeElement?.matches('.kuerzel-mini[data-datum=\"2026-12-03\"]') && document.activeElement.isConnected"),
            "Fokus am aktuellen Essenssymbol des Tages")
        # Zeichnet homebase die Woche danach im Hintergrund noch einmal neu, bleibt der Fokus am Essenssymbol (fiel sonst ins Leere).
        aktueller_knopf = symbol.element_handle()
        seite.context.set_offline(True)
        self.addCleanup(lambda: seite.context.set_offline(False))
        self.warte_bis(seite, lambda: not aktueller_knopf.evaluate("e => e.isConnected"), "Woche ohne Verbindung neu gezeichnet")
        self.assertEqual(seite.evaluate("document.activeElement?.dataset.datum"), "2026-12-03")

    def test_essensfenster_haelt_den_fokus_wenn_die_aktion_wegfaellt(self):
        # Review PR #33: Fällt „Bestellen …“ weg (Verbindung weg, Stand unbekannt), bleibt der Fokus im offenen Fenster.
        seite = self.persoenliche_handyseite(breite=375, hoehe=812)
        seite.evaluate("location.hash = '#/woche/2026-11-30'")
        symbol = seite.locator(".kuerzel-mini[data-datum='2026-12-03']")
        symbol.wait_for()
        symbol.focus()
        seite.keyboard.press("Enter")
        fenster = seite.get_by_role("dialog", name="Essen · Donnerstag, 3. Dezember")
        fenster.get_by_role("button", name="Essen für Jonas bestellen").focus()
        seite.context.set_offline(True)
        self.addCleanup(lambda: seite.context.set_offline(False))
        self.warte_bis(seite, lambda: "Stand unbekannt" in fenster.inner_text(), "Fenster zeigt den Offline-Stand")
        self.assertEqual(fenster.locator(".essen-aktion").count(), 0)
        self.assertEqual(seite.evaluate("document.activeElement?.dataset.fokus"), "essen-kind-jonas")

    def test_neue_version_laedt_auch_nach_tipp_auf_tag_oder_woche_neu(self):
        # Review PR #83: Der angetippte Umschalter behielt den Fokus, die neue Version wurde nicht einmal erkannt.
        seite = self.persoenliche_handyseite()
        seite.locator(".handy-ansicht").tap()
        seite.wait_for_function("() => location.hash.startsWith('#/woche') && document.activeElement.matches('.handy-ansicht')")
        seite.evaluate("() => { window.altesProgramm = true; }")
        with mock.patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_verspaetete_antwort_der_alten_version_verhindert_das_neuladen_nicht(self):
        # CI zu PR #85: Kam die Wochenantwort des alten Stands direkt nach der ersten Antwort mit der neuen Version an, fiel das Neuladen aus.
        seite = self.persoenliche_handyseite()
        seite.evaluate("""() => {
          const echt = window.fetch;
          let frei;
          const tor = new Promise((r) => { frei = r; });
          window.fetch = async (pfad, ...rest) => {
            const antwort = await echt(pfad, ...rest);
            // Nur die erste Wochenantwort (alter Stand) hängt; sie kommt direkt nach der nächsten Antwort an, die schon die neue Version nennt.
            if (pfad.startsWith("/api/woche") && !window.alteAntwort) { window.alteAntwort = true; await tor; } else if (window.altesProgramm) frei();
            return antwort;
          };
        }""")
        seite.locator(".handy-ansicht").tap()
        seite.wait_for_function("() => window.alteAntwort && document.activeElement.matches('.handy-ansicht')")
        seite.evaluate("() => { window.altesProgramm = true; }")
        with mock.patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_neue_version_laedt_auch_mit_fokus_im_datumsfeld_neu(self):
        # Am PC behält das Datumsfeld nach der Wahl den Fokus; dabei geht nichts verloren.
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        seite.locator("#inhalt input.datum-wahl").first.focus()
        seite.evaluate("() => { window.altesProgramm = true; }")
        with mock.patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_wochenpfeile_bleiben_bei_320_px_fuer_tastatur_erreichbar(self):
        seite = self.persoenliche_handyseite()
        seite.locator(".handy-ansicht").tap()
        weiter = seite.get_by_role("link", name="Nächste Woche")
        weiter.wait_for(state="attached")
        self.assertNotEqual(weiter.evaluate("e => getComputedStyle(e).display"), "none")
        vorher = seite.url
        weiter.focus()
        seite.keyboard.press("Enter")
        self.warte_bis(seite, lambda: seite.url != vorher, "Wochenwechsel per Tastatur")

    def test_feste_kalenderspalte_blaettert_auch_per_touch_wischen(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.wait_for()
        vorher = spalte.locator("#handy-monat-titel").inner_text()
        self.wischen(seite, spalte.locator(".handy-monatstage"), -84)
        self.warte_bis(seite, lambda: spalte.locator("#handy-monat-titel").inner_text() != vorher, "Monat nach Wischen")

    def test_ruecksprung_aus_dem_wochenrhythmus_ist_ueberall_hoch_genug(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        for breite in (1366, 800, 320):
            self.breite_setzen(seite, breite, 900)
            ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
            zurueck = seite.locator(".handy-zurueck").first
            zurueck.wait_for()
            self.assertGreaterEqual(zurueck.bounding_box()["height"], HANDY_TIPP if breite < 760 else 44, f"Breite {breite}")

    def test_offline_neuzeichnen_behaelt_den_fokus_im_handykalender(self):
        seite = self.persoenliche_handyseite()
        seite.locator(".handy-datumwahl").tap()
        monat = seite.locator("#handy-monat")
        monat.get_by_role("button", name="Nächster Monat").focus()
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: seite.locator("#banner").is_visible(), "Offline-Hinweis")
        self.assertEqual(seite.evaluate("() => document.activeElement?.getAttribute('aria-label')"), "Nächster Monat")
        seite.context.set_offline(False)

    def test_neue_version_laedt_auch_nach_geschlossenem_tagesfenster_neu(self):
        # Review PR #83: Die leeren Vorschau-Hüllen im geschlossenen Fenster sperrten das Neuladen bis zum Abmelden.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        dialog.wait_for()
        seite.keyboard.press("Escape")
        dialog.wait_for(state="hidden")
        self.assertTrue(seite.locator(".einzel-bestaetigung").count())  # die Hüllen bleiben
        seite.evaluate("() => { window.altesProgramm = true; }")
        with mock.patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_tagesdialog_mit_ladender_einzelvorschau_offline_stand_unbekannt(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        seite.route("**/api/essen/vorschau", lambda r: None)  # Vorschau lädt, Antwort bleibt aus
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        dialog.get_by_text("Vorschau wird geladen").wait_for()
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: "Nicht bestellt" not in dialog.inner_text(), "Dialog ohne alten Essensstand")
        self.assertNotIn("Essen fehlt", dialog.inner_text())
        seite.context.set_offline(False)

    def test_fenster_haben_kreuz_und_schliessen_beim_tipp_daneben(self):
        # Alle Fenster gleich (Wunsch des Nutzers vom 08.12.2026): Ohne Textknopf zum Schließen steht das Kreuz da, Tipp neben das Fenster schließt.
        self.planen_einrichten()
        seite = self.seite(ELTERN, 1366, 900, "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        dialog.wait_for()
        kreuz = dialog.get_by_role("button", name="Schließen")
        self.assertEqual(kreuz.inner_text().strip(), "")
        self.assertEqual(dialog.get_by_role("button", name="Schließen").count(), 1)
        box = dialog.bounding_box()
        # Ein Tipp im Fenster schließt es nicht; ein Zug, der im Fenster beginnt und daneben endet, auch nicht (Text markieren).
        seite.mouse.click(box["x"] + 20, box["y"] + box["height"] - 6)
        self.assertTrue(dialog.is_visible())
        seite.mouse.move(box["x"] + 30, box["y"] + box["height"] - 8)
        seite.mouse.down()
        seite.mouse.move(box["x"] + box["width"] + 40, box["y"] + box["height"] / 2)
        seite.mouse.up()
        self.assertTrue(dialog.is_visible())
        seite.mouse.click(box["x"] + box["width"] + 40, box["y"] + box["height"] / 2)
        dialog.wait_for(state="hidden")
        # Auch das Umplanen-Fenster: Kreuz („Abbrechen“) und Tipp daneben.
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog.wait_for()
        dialog.get_by_role("button", name="Aktionen für Zahnarzt Praxis Beispiel").click()
        dialog.get_by_role("menuitem", name="Umplanen …").click()
        umplanen = seite.get_by_role("dialog", name="Umplanen: Zahnarzt Praxis Beispiel")
        umplanen.wait_for()
        self.assertEqual(umplanen.get_by_role("button", name="Abbrechen").inner_text().strip(), "")
        box = umplanen.bounding_box()
        seite.mouse.click(box["x"] + box["width"] + 40, box["y"] + box["height"] / 2)
        umplanen.wait_for(state="hidden")

    def test_fenster_haben_gleiche_abstaende_und_nur_einen_knopf_zum_schliessen(self):
        # Rückmeldung des Nutzers vom 27.12.2026: Abstand unter dem Titel zu groß, über den Knöpfen zu klein, Kreuz neben „Abbrechen“ überflüssig.
        self.planen_einrichten()
        masse = """(f) => { const r = (e) => e.getBoundingClientRect(), k = f.querySelector('.dialog-head'), kreuz = f.querySelector('.dialog-kreuz'), fuss = f.querySelector('.fenster-fuss');
          const rand = r(f).right - f.clientLeft - parseFloat(getComputedStyle(f).paddingRight);
          return {kopf: Math.round(r(k).height - parseFloat(getComputedStyle(k).paddingTop) - r(k.querySelector('h2')).height), kreuz: !!kreuz && r(kreuz).width > 0,
            kreuzRechts: kreuz && r(kreuz).width ? Math.abs(rand - r(kreuz.querySelector('svg')).right) : 0,
            knopfRechts: Math.abs(rand - r([...fuss.querySelectorAll('button')].filter((b) => r(b).width).at(-1)).right), quer: f.scrollWidth - f.clientWidth}; }"""
        for breite in (390, 1366):
            with self.subTest(breite=breite):
                seite = self.seite(ELTERN, breite, 900, "light")
                _, _, umplanen = self.umplanen_oeffnen(seite)
                m = umplanen.evaluate(masse)  # kein Textknopf zum Schließen: das Kreuz, bündig und ohne den Kopf höher zu machen
                self.assertEqual((m["kopf"], m["kreuz"], m["quer"]), (0, True, 0))
                self.assertLessEqual(max(m["kreuzRechts"], m["knopfRechts"]), 2)
                # Steht unten ein Knopf zum Schließen, fehlt das Kreuz; ist er gesperrt, steht es wieder da.
                umplanen.evaluate("(f) => { const b = document.createElement('button'); b.id = 'zu'; b.dataset.schliesst = ''; b.textContent = 'Abbrechen'; f.querySelector('.fenster-fuss').prepend(b); }")
                self.assertFalse(umplanen.evaluate(masse)["kreuz"])
                umplanen.evaluate("(f) => { f.querySelector('#zu').disabled = true; }")
                self.assertTrue(umplanen.evaluate(masse)["kreuz"])

    def test_umplanen_verdeckt_bei_niedriger_hoehe_weder_vorschauknopf_noch_folgen(self):
        # Zweites Review von PR #105: Die feste Knopfreihe lag bei niedriger Höhe über dem fokussierten Knopf „Vorschau anzeigen“. Codex-Review: ebenso,
        # wenn eine Fehlermeldung die Reihe bei großer Schrift höher macht. Beide Lagen stammen aus einer Messung, das Fenster darf sich noch bewegen.
        frei = """() => { const k = document.activeElement, r = k.getBoundingClientRect(), f = document.querySelector('#termin-dialog'), fuss = f.querySelector('.fenster-fuss');
          return k.textContent === 'Vorschau anzeigen' && r.bottom <= fuss.getBoundingClientRect().top + 1 && r.top >= f.getBoundingClientRect().top; }"""
        self.planen_einrichten()
        for breite, hoehe, schrift, abstand in ((740, 360, "100%", "0"), (683, 325, "100%", "0"), (844, 390, "100%", "0"), (390, 430, "200%", "0"), (390, 430, "200%", "0.1em")):
            with self.subTest(breite=breite, hoehe=hoehe, abstand=abstand):  # breitere Schrift wie auf anderen Rechnern
                seite = self.seite(ELTERN, breite, hoehe, "light")
                _, _, umplanen = self.umplanen_oeffnen(seite)
                seite.evaluate("([s, a]) => { const stil = document.documentElement.style; stil.setProperty('font-size', s, 'important'); stil.letterSpacing = a; }", [schrift, abstand])
                umplanen.locator("#u-datum").focus()
                umplanen.evaluate("(f) => f.scrollTo(0, 0)")
                knopf = umplanen.get_by_role("button", name="Vorschau anzeigen")
                for _ in range(20):
                    if knopf.evaluate("(k) => k === document.activeElement"):
                        break
                    seite.keyboard.press("Tab")
                seite.wait_for_function(frei)
                umplanen.get_by_label("Beginn").fill("16:00")
                umplanen.get_by_label("Ende").fill("15:00")
                knopf.focus()
                seite.keyboard.press("Enter")
                umplanen.locator(".fenster-fuss .form-meldung", has_text="Ende muss nach dem Beginn").wait_for()
                seite.wait_for_function(frei)
                umplanen.get_by_label("Ende").fill("17:00")
                knopf.focus()
                seite.keyboard.press("Enter")
                seite.wait_for_function("""() => { const f = document.querySelector('#termin-dialog'), b = f.querySelector('.vorschau-box'), r = b.firstElementChild?.getBoundingClientRect();
                  return r && r.top < f.querySelector('.fenster-fuss').getBoundingClientRect().top - 20 && r.top >= f.getBoundingClientRect().top; }""")

    def test_knopfreihe_laeuft_in_sehr_niedrigen_fenstern_mit_und_die_meldung_kommt_ins_bild(self):
        # Codex-Review von LunchLoop PR #73: Mit wenig Höhe (starker Zoom) verdeckt eine haftende Knopfreihe den Inhalt an jeder Scrollposition.
        self.planen_einrichten()
        seite = self.seite(ELTERN, 320, 170, "light")
        _, _, umplanen = self.umplanen_oeffnen(seite)
        haftet = "(f) => getComputedStyle(f.querySelector('.fenster-fuss')).position === 'sticky'"
        self.assertTrue(umplanen.evaluate(haftet))  # ein einzelner Knopf lässt genug Platz
        umplanen.get_by_label("Beginn").fill("16:00")
        umplanen.get_by_label("Ende").fill("15:00")
        umplanen.get_by_role("button", name="Vorschau anzeigen").focus()
        seite.keyboard.press("Enter")
        seite.wait_for_function("""() => { const f = document.querySelector('#termin-dialog'), m = f.querySelector('.form-meldung:not(:empty)'); if (!m) return false;
          const r = m.getBoundingClientRect(), w = f.getBoundingClientRect(); return getComputedStyle(m.parentElement).position === 'static' && r.top >= w.top && r.bottom <= w.bottom; }""")
        seite.set_viewport_size({"width": 390, "height": 800})
        seite.wait_for_function("() => getComputedStyle(document.querySelector('#termin-dialog .fenster-fuss')).position === 'sticky'")

    def test_eigener_zeitraum_bleibt_bei_grosser_schrift_im_niedrigen_fenster_bedienbar(self):
        # Codex-Review von PR #105 zum Kalender in Essen: Kein Fuß darf die Tage an jeder Scrollposition verdecken.
        self.planen_einrichten()
        seite = self.seite(ELTERN, 390, 844, "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.get_by_role("button", name="Eigener Zeitraum …").click()
        fenster = seite.get_by_role("dialog", name="Eigener Zeitraum")
        fenster.get_by_role("button", name="Schließen", include_hidden=True).wait_for(state="hidden")
        seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
        seite.set_viewport_size({"width": 390, "height": 240})
        seite.wait_for_function("() => document.getAnimations().length === 0 && document.querySelector('#ausnahmen-zeitraum .mitlaufend')")
        fenster.get_by_role("button", name="Schließen").wait_for()  # „Abbrechen“ ist nicht zu sehen
        frei, alle = seite.evaluate("""() => { const f = document.querySelector('#ausnahmen-zeitraum'), alle = [...f.querySelectorAll('.handy-monatstage button:not(:disabled)')], frei = new Set();
          for (let y = 0; y <= f.scrollHeight; y += 20) { f.scrollTop = y;
            for (const e of alle) { const r = e.getBoundingClientRect(); if (e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))) frei.add(e); } }
          f.scrollTop = 0; return [frei.size, alle.length]; }""")
        self.assertEqual((frei, alle > 20), (alle, True))
        fenster.get_by_role("button", name="Schließen").click()
        seite.wait_for_function("() => !document.querySelector('#ausnahmen-zeitraum').open")

    def test_knoepfe_sind_40_px_hoch_mit_44_px_beruehrflaeche(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, 1366, 900, "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.locator("#a-art").select_option("krank")  # „Zurücksetzen“ gibt es erst mit einem Entwurf
        for name in ("Weiter zur Vorschau", "Zurücksetzen", "Zurück", "Speichern"):
            if name == "Zurück":
                seite.get_by_role("button", name="Weiter zur Vorschau").click()
                seite.locator("#ausnahme-vorschau-titel").wait_for()
            knopf = seite.get_by_role("button", name=name, exact=True)
            self.assertEqual(knopf.bounding_box()["height"], 40, name)
            self.assertGreaterEqual(beruehrhoehe(seite, knopf), 44, name)
            self.assertEqual(knopf.evaluate("e => getComputedStyle(e).fontWeight"), "600", name)
        ansicht_oeffnen(seite, "#/heute")
        self.assertEqual(seite.get_by_role("button", name="Tag bearbeiten").first.bounding_box()["height"], 40)
        # Review PR #37: Datumszeile und Pfeile bleiben sichtbar 44 px hoch; Auswahlschalter 40 px sichtbar mit 44 px Radiofläche.
        for knopf in seite.locator(".datum-nav > .nav-btn").all():
            self.assertEqual(knopf.bounding_box()["height"], 44)
        ansicht_oeffnen(seite, "#/profil")
        hell = seite.get_by_label("Hell", exact=True)
        self.assertGreaterEqual(hell.bounding_box()["height"], 44)
        self.assertEqual(seite.locator("label[for='schema-light']").bounding_box()["height"], 40)

    def test_abbestellen_ist_eine_flaeche_mit_abstand_zum_text(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, 1366, 900, "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.locator("button.kuerzel").filter(has_text="M").first.evaluate("e => e.click()")
        dialog = seite.get_by_role("dialog", name="Mila · Donnerstag, 3. Dezember")
        dialog.wait_for()
        knopf = dialog.get_by_role("button", name="Essen für Mila abbestellen")
        self.assertNotEqual(knopf.evaluate("e => getComputedStyle(e).backgroundColor"), "rgba(0, 0, 0, 0)")
        oben = dialog.locator("dl").bounding_box()
        self.assertGreaterEqual(knopf.bounding_box()["y"] - (oben["y"] + oben["height"]), 16)

    def test_zugang_ordnet_die_karten_ohne_luecke(self):
        seite = self.seite(ELTERN, 1366, 900, "light")
        ansicht_oeffnen(seite, "#/profil")
        seite.locator("section.panel").nth(2).wait_for()
        angemeldet = seite.locator("section[aria-labelledby='konto-titel']").bounding_box()
        code = seite.get_by_role("region", name="Persönlichen Code ändern").bounding_box() if seite.get_by_role("region", name="Persönlichen Code ändern").count() else seite.locator("section.panel").nth(2).bounding_box()
        darstellung = seite.get_by_role("region", name="Darstellung").bounding_box()
        self.assertEqual(angemeldet["x"], code["x"])
        self.assertGreater(darstellung["x"], angemeldet["x"] + angemeldet["width"])
        self.assertEqual(angemeldet["y"], darstellung["y"])
        self.assertLessEqual(code["y"] - (angemeldet["y"] + angemeldet["height"]), 16)  # nur der Abstand zwischen Karten

    def test_tagesdialog_mit_offener_einzelvorschau_offline_gesperrt(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        dialog.get_by_text("Jonas · Donnerstag, 3. Dezember · 3,80 € (Simulation)").wait_for()
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: "Nicht bestellt" not in dialog.inner_text(), "Dialog ohne alten Essensstand")
        self.assertIn("Stand unbekannt", dialog.inner_text())
        self.assertTrue(dialog.locator(".einzel-bestaetigung .actions .primary").is_disabled())
        seite.context.set_offline(False)

    def test_tagesdialog_nach_dem_wiederverbinden_zeigt_neue_vorschau_sichtbar(self):
        # Codex-Review PR #10 Runden 3 und 4: Nach jedem Offline-/Online-Wechsel ist der aktuelle Bestellknopf sichtbar und seine
        # Vorschau erscheint im Dialog; die Vorschau aus der Zeit der Störung wird verworfen.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        knopf = dialog.get_by_role("button", name="Bestellen", exact=True)
        jetzt = dialog.locator(".einzel-bestaetigung .actions .primary")
        for runde in (1, 2):
            with self.subTest(runde=runde):
                knopf.click()
                self.warte_bis(seite, lambda: jetzt.count() == 1 and jetzt.is_visible() and jetzt.is_enabled(), "Vorschau sichtbar")
                self.assertIn("Jonas · Donnerstag, 3. Dezember · 3,80", dialog.inner_text())
                seite.context.set_offline(True)
                seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
                self.warte_bis(seite, lambda: jetzt.is_disabled(), "offline gesperrt")
                seite.context.set_offline(False)
                seite.evaluate("() => window.dispatchEvent(new Event('online'))")
                self.warte_bis(seite, lambda: jetzt.count() == 0 and "Essen fehlt" in dialog.inner_text(), "frischer Stand, Vorschau verworfen")
                self.assertTrue(knopf.is_visible())

    def test_offener_handykalender_behaelt_monat_und_fokus_bei_jedem_neuzeichnen(self):
        seite = self.persoenliche_handyseite()
        seite.locator(".handy-datumwahl").tap()
        monat = seite.locator("#handy-monat")
        monat.get_by_role("button", name="Nächster Monat").tap()
        titel = monat.locator("#handy-monat-titel").inner_text()
        monat.get_by_role("button", name="Nächster Monat").focus()
        # Ein Neuzeichnen, das nicht der Takt auslöst (wie „Kalender abrufen“ beim Datenstand).
        seite.evaluate("() => route()")
        self.warte_bis(seite, lambda: seite.locator("#handy-monat:not([hidden])").count() == 1, "Kalender bleibt offen")
        self.assertEqual(seite.locator("#handy-monat-titel").inner_text(), titel)
        self.assertEqual(seite.evaluate("() => document.activeElement?.getAttribute('aria-label')"), "Nächster Monat")

    def test_offener_handykalender_haelt_die_uebersicht_nicht_an(self):
        # Review PR #92 (Runde 1): Der Kalender bleibt oft offen. Der Takt las dann nichts mehr, Essensstand und „Heute“ veralteten ohne Hinweis.
        seite = self.persoenliche_handyseite(breite=375, hoehe=800, uhr=True)
        seite.locator(".handy-datumwahl").tap()
        monat = seite.locator("#handy-monat")
        monat.get_by_role("button", name="Nächster Monat").tap()
        titel = monat.locator("#handy-monat-titel").inner_text()
        alt = seite.locator(".handy-datumskarte").element_handle()
        with seite.expect_response(re.compile(r"/api/tag")):
            seite.clock.run_for(5 * 60 * 1000 + 1000)
        self.warte_bis(seite, lambda: not alt.evaluate("e => e.isConnected"), "Übersicht im Takt neu gezeichnet")
        self.assertTrue(monat.is_visible())
        self.assertEqual(monat.locator("#handy-monat-titel").inner_text(), titel)
        # Eine neue Version wartet nur, solange gerade durchgeblättert wird, und lädt sonst auch bei offenem Kalender.
        seite.evaluate("() => { window.altesProgramm = true; }")
        with mock.patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("() => aktualisierenMitVersion()")
            self.assertTrue(seite.evaluate("() => window.altesProgramm"))
            monat.get_by_role("button", name="Voriger Monat").tap()
            monat.locator("[data-datum='2026-12-02']").tap()
            seite.locator("main[data-route='#/tag/2026-12-02']").wait_for()
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")
        monat.wait_for()

    def test_offener_handykalender_verdeckt_den_tastaturfokus_nicht(self):
        # Review PR #92 (Runde 2): Die Knöpfe der Kinder bekamen den Fokus hinter dem offenen Kalender.
        seite = self.persoenliche_handyseite(breite=375, hoehe=740)
        seite.locator(".handy-datumwahl").tap()
        # Der nachgeladene Hinweis unter dem Monat macht den Kalender eine Zeile höher (CI vom 26.12.2026): erst dann mit der Tastatur beginnen.
        seite.locator("#handy-monat").get_by_text("Änderungsstand unbekannt").wait_for()
        seite.wait_for_function("""() => getComputedStyle(document.documentElement).getPropertyValue("--handy-karte")
            === `${Math.ceil(document.querySelector(".handy-datumskarte").getBoundingClientRect().height)}px`""")
        seite.evaluate("() => { document.activeElement.blur(); scrollTo(0, 0); }")
        besucht, verdeckt = 0, []
        for _ in range(40):
            seite.keyboard.press("Tab")
            feld = seite.evaluate("""() => { const f = document.activeElement; if (!f.closest("main") || f.closest(".handy-datumskarte")) return null;
                return [f.getAttribute("aria-label") || f.textContent, f.getBoundingClientRect().bottom <= document.querySelector(".handy-karte").getBoundingClientRect().top + 1]; }""")
            if feld:
                besucht += 1
                if not feld[1]:
                    verdeckt.append(feld[0])
        self.assertGreater(besucht, 4)
        self.assertEqual(verdeckt, [])

    def test_datumskarte_passt_mit_doppelter_schrift_ins_bild(self):
        # Review PR #92 (Runde 2): Monatspfeile und „Heute“ lagen über dem Bildrand, die Fußleiste verdeckte die Datumszeile.
        for breite, hoehe in ((320, 568), (320, 640), (390, 844)):
            with self.subTest(breite=breite, hoehe=hoehe):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=hoehe)
                ansicht_oeffnen(seite, "#/tag/2026-12-09")
                seite.locator(".handy-datumwahl").tap()
                seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
                lage = """() => { const o = (w) => document.querySelector(w).getBoundingClientRect();
                    return [o('.handy-heute').top, o('.handy-monatskopf').top, o('.handy-nav').top - o('.handy-datumszeile').bottom]; }"""
                self.warte_bis(seite, lambda: min(seite.evaluate(lage)) >= 0, f"Karte ganz im Bild: {seite.evaluate(lage)}")
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                seite.reload()  # auch als erste Ansicht nach dem Start
                seite.locator("#ausnahme-neu").wait_for()
                seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
                self.warte_bis(seite, lambda: seite.evaluate("""() => document.querySelector('.ausnahmen-leiste').getBoundingClientRect().bottom
                    <= document.querySelector('.handy-nav').getBoundingClientRect().top"""), "Leiste über der Fußleiste")

    def test_offener_handykalender_behaelt_beim_aktualisieren_seine_scrollstellung(self):
        seite = self.persoenliche_handyseite(breite=667, hoehe=375)
        seite.locator(".handy-datumwahl").tap()
        monat = seite.locator("#handy-monat")
        monat.evaluate("e => { e.scrollTop = 60; }")
        stand = monat.evaluate("e => e.scrollTop")
        self.assertGreater(stand, 20)
        alt = monat.element_handle()
        seite.evaluate("() => aktualisierenMitVersion()")
        self.warte_bis(seite, lambda: not alt.evaluate("e => e.isConnected"), "neu gezeichnet")
        self.assertEqual(monat.evaluate("e => e.scrollTop"), stand)

    def test_filter_der_ausnahmen_bleibt_nach_dem_drehen_mit_entwurf_erreichbar(self):
        # Review PR #92 (Runde 1): Mit begonnenem Entwurf wird beim Drehen nicht neu gezeichnet; am Handy fehlte dann der Filter samt Zeichen.
        self.planen_einrichten()
        seite = self.persoenliche_handyseite(breite=844, hoehe=390)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.locator("#a-notiz").fill("Oma ist da")
        ausnahme_schliessen(seite)
        self.breite_setzen(seite, 390, 844)
        self.assertTrue(seite.locator("#ausnahmen-filter").is_visible())
        ausnahme_formular(seite)
        self.assertEqual(seite.locator("#a-notiz").input_value(), "Oma ist da")

    def test_filter_der_ausnahmen_text_bleibt_in_seinem_knopf(self):
        # Review PR #92 (Runde 1): „Bringen und Abholen“ ragte am Handy über Knopf und Nachbarn.
        for breite in (320, 390, 1366):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=800)
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                if breite < 760:
                    seite.locator("#ausnahmen-filterknopf").tap()
                seite.locator("#f-grund .chip").first.wait_for()
                zu_breit = seite.evaluate("""() => [...document.querySelectorAll("#ausnahmen-filter .chip")].filter((c) => {
                    const r = document.createRange(); r.selectNodeContents(c); const t = r.getBoundingClientRect(), k = c.getBoundingClientRect();
                    return t.left < k.left - 1 || t.right > k.right + 1 || t.bottom > k.bottom + 1; }).map((c) => c.textContent)""")
                self.assertEqual(zu_breit, [])

    def test_heute_marke_der_handywoche_verdeckt_den_text_daneben_nicht(self):
        seite = self.persoenliche_handyseite()
        seite.evaluate("location.hash = '#/woche/2026-11-30'")
        marke = seite.locator(".uebersicht-zeile .heute-marke")
        marke.wait_for()
        self.assertIn("30.11.", marke.inner_text())
        text = seite.locator(".uebersicht-zeile", has=seite.locator(".heute-marke")).locator(".handy-wochen-inhalt")
        for abstand, schrift in (("0", "16px"), ("0.1em", "16px"), ("0.1em", "32px")):  # auch mit größerer und breiterer Schrift als auf diesem Rechner
            seite.evaluate("([a, s]) => { document.body.style.letterSpacing = a; document.documentElement.style.setProperty('font-size', s, 'important'); }", [abstand, schrift])
            self.assertLessEqual(marke.evaluate("e => e.getBoundingClientRect().right"), text.evaluate("e => e.getBoundingClientRect().left"), (abstand, schrift))

    def test_serverfehler_beim_nachladen_wird_nicht_offline_genannt(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        seite.get_by_role("complementary", name="Monatskalender").wait_for()
        seite.route("**/api/tag*", lambda r: r.fulfill(status=503, json={"fehler": "nicht erreichbar"}))
        seite.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        banner = seite.locator("#banner")
        self.warte_bis(seite, lambda: "Abruf ist fehlgeschlagen" in banner.inner_text(), "Fehlerhinweis")
        self.assertNotIn("Offline", banner.inner_text())
        self.assertIn("Stand unbekannt", banner.inner_text())

    def test_nachladen_behaelt_monat_und_fokus_der_kalenderspalte(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.wait_for()
        titel_vorher = spalte.locator("#handy-monat-titel").inner_text()
        spalte.get_by_role("button", name="Nächster Monat").click()
        titel_neu = spalte.locator("#handy-monat-titel").inner_text()
        self.assertNotEqual(titel_vorher, titel_neu)
        ziel = spalte.locator("button[data-datum]:not([data-nachbarmonat]):not([disabled])").last
        datum = ziel.get_attribute("data-datum")
        ziel.focus()
        abrufe = []
        seite.on("response", lambda r: abrufe.append(r.url) if "/api/tag" in r.url else None)
        seite.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        self.warte_bis(seite, lambda: bool(abrufe), "Nachladen")
        self.warte_bis(seite, lambda: seite.evaluate("() => document.activeElement?.dataset?.datum") == datum, "Fokus bleibt auf dem Kalendertag")
        self.assertEqual(spalte.locator("#handy-monat-titel").inner_text(), titel_neu)

    def test_fuenf_minuten_takt_und_fehlgeschlagener_abruf_lassen_die_kalenderspalte_stehen(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900, uhr=True)
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.wait_for()
        spalte.get_by_role("button", name="Nächster Monat").click()
        titel = spalte.locator("#handy-monat-titel").inner_text()
        ziel = spalte.locator("button[data-datum]:not([data-nachbarmonat]):not([disabled])").last
        datum = ziel.get_attribute("data-datum")
        ziel.focus()
        # Der Takt löst den Abruf aus; die Spalte behält Monat und Fokus.
        antworten = []
        seite.on("response", lambda r: antworten.append(r.url) if "/api/tag" in r.url else None)
        seite.clock.run_for(5 * 60 * 1000 + 1000)
        self.warte_bis(seite, lambda: bool(antworten), "Abruf durch den Fünf-Minuten-Takt")
        self.warte_bis(seite, lambda: seite.evaluate("() => document.activeElement?.dataset?.datum") == datum, "Fokus nach dem Takt")
        self.assertEqual(spalte.locator("#handy-monat-titel").inner_text(), titel)
        # Schlägt der nächste Abruf fehl, bleibt die Spalte mit dem letzten Stand stehen (Offline-Hinweis statt Absturz).
        seite.route("**/api/tag*", lambda r: r.abort())
        seite.clock.run_for(5 * 60 * 1000 + 1000)
        self.warte_bis(seite, lambda: "Offline" in (seite.locator("#banner").inner_text() if seite.locator("#banner").count() else ""),
                       "Offline-Hinweis nach fehlgeschlagenem Abruf")
        self.assertEqual(spalte.locator("#handy-monat-titel").inner_text(), titel)

    def test_serverfehler_beim_nachladen_und_pfeilfokus_lassen_die_kalenderspalte_stehen(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.wait_for()
        weiter = spalte.get_by_role("button", name="Nächster Monat")
        weiter.click()
        titel = spalte.locator("#handy-monat-titel").inner_text()
        weiter.focus()
        antworten = []
        seite.on("response", lambda r: antworten.append(r.status) if "/api/tag" in r.url else None)
        seite.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        self.warte_bis(seite, lambda: bool(antworten), "Nachladen")
        self.warte_bis(seite, lambda: seite.evaluate("() => document.activeElement?.getAttribute('aria-label')") == "Nächster Monat",
                       "Fokus bleibt am Monatspfeil")
        # HTTP 503 beim Nachladen: die Spalte bleibt mit dem letzten Stand stehen.
        seite.route("**/api/tag*", lambda r: r.fulfill(status=503, json={"fehler": "nicht erreichbar"}))
        antworten.clear()
        seite.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        self.warte_bis(seite, lambda: 503 in antworten, "Serverfehler beim Nachladen")
        self.assertEqual(spalte.locator("#handy-monat-titel").inner_text(), titel)
        self.assertEqual(seite.get_by_role("alert").filter(has_text="Laden fehlgeschlagen").count(), 0)

    def test_durchgeblaetterter_monat_wechselt_mit_vom_handy_zum_pc(self):
        seite = self.persoenliche_handyseite()
        seite.locator(".handy-datumwahl").tap()
        monat = seite.locator("#handy-monat")
        monat.get_by_role("button", name="Nächster Monat").tap()
        titel = monat.locator("#handy-monat-titel").inner_text()
        self.breite_setzen(seite, 1366, 900)
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.wait_for()
        self.assertEqual(spalte.locator("#handy-monat-titel").inner_text(), titel)

    def test_kuechentablet_kopfzeile_ohne_kalenderspalte(self):
        seite = self.seite(FAMILIE, 1100, 900, "light")
        titel = seite.get_by_role("heading", name="Heute", exact=True, level=1).bounding_box()
        umschalter = seite.get_by_role("navigation", name="Tag oder Woche").bounding_box()
        # Reiter oben, darunter Titel und Datumszeile, in jeder Breite gleich.
        self.assertLess(umschalter["y"] + umschalter["height"] - 1, titel["y"])
        seite.set_viewport_size({"width": 1440, "height": 900})
        self.assertAlmostEqual(seite.locator(".datum-nav").bounding_box()["y"], titel["y"], delta=16)
        # Gemeinsames Gerät: kein Monatskalender mit Änderungsmarken für eine Person.
        self.assertEqual(seite.get_by_role("complementary", name="Monatskalender").count(), 0)
        self.assertEqual(seite.locator("[data-aenderung]").count(), 0)
        self.pruefe_ohne_ueberlauf(seite, "Küchentablet Tag")

    def test_vorschau_uebersteht_den_breitenwechsel(self):
        # Abschluss-Review Finding 2: eine berechnete Vorschau verschwindet nicht durch Drehen des Geräts.
        seite = self.persoenliche_handyseite()
        # Ausnahme, per Adresse vollständig vorausgefüllt: Vorschau ohne weitere Eingabe, danach Drehen.
        seite.evaluate("location.hash = '#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-08'")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not speichern.is_disabled(), "Vorschau da")
        seite.set_viewport_size({"width": 800, "height": 500})
        seite.wait_for_function("() => matchMedia('(min-width: 760px)').matches")
        self.assertFalse(speichern.is_disabled())

    def test_zuruecksetzen_bleibt_nach_dem_breitenwechsel(self):
        # Abschluss-Review Finding 4: die gelöschten Vorgaben kommen durch Drehen nicht zurück.
        seite = self.persoenliche_handyseite()
        seite.evaluate("location.hash = '#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-08'")
        seite.get_by_text("Aus dem Hinweis vorausgefüllt", exact=False).wait_for()
        seite.get_by_role("button", name="Zurücksetzen").click()
        # Zurückgesetzt heißt: keine Vorgabe mehr, das Formular beginnt am gemeinsamen Datum (hier das der Vorgabe).
        self.warte_bis(seite, lambda: seite.get_by_text("Aus dem Hinweis vorausgefüllt", exact=False).count() == 0, "zurückgesetzt")
        seite.set_viewport_size({"width": 800, "height": 500})
        seite.wait_for_function("() => matchMedia('(min-width: 760px)').matches")
        seite.locator("#a-art").wait_for()
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-12-08")
        self.assertEqual(seite.get_by_text("Aus dem Hinweis vorausgefüllt", exact=False).count(), 0)

    def test_offline_zeigt_nie_alte_essensstaende_oder_bestellaktionen(self):
        # Abschluss-Review Finding 1: Ein alter Stand ist offline nur "Stand unbekannt", ohne Aufforderung zum Bestellen.
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        haupt = seite.locator("main")
        self.warte_bis(seite, lambda: "Essen fehlt" in haupt.inner_text(), "Essen fehlt online")
        seite.context.set_offline(True)
        self.warte_bis(seite, lambda: "Essen fehlt" not in haupt.inner_text(), "Hinweis verschwindet offline")
        self.assertIn("Mittagessen prüfen", haupt.inner_text())
        seite.context.set_offline(False)

    def test_tagesdialog_zeigt_offline_stand_unbekannt_und_sperrt_bestellen(self):
        # Gesamtreview PR #9: Auch der geöffnete Tagesdialog zeigt offline nie den alten Essensstand.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        self.assertIn("Essen fehlt", dialog.inner_text())
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: "Essen fehlt" not in dialog.inner_text(), "Dialog ohne alten Essensstand")
        self.assertIn("Stand unbekannt", dialog.inner_text())
        self.assertNotIn("Nicht bestellt", dialog.inner_text())
        self.assertEqual(dialog.get_by_role("button", name="Bestellen", exact=True).count(), 0)
        seite.context.set_offline(False)

    def essen_vorschau_mit_gehaltenem_abruf(self):
        """Handy, Tag: Ein Hintergrundabruf bleibt unterwegs, während im Tagesfenster die Bestellvorschau geöffnet wird."""
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.locator("#tag-dialog")
        dialog.get_by_role("button", name="Bestellen", exact=True).wait_for()
        tage = []
        seite.route("**/api/tag*", lambda r: tage.append(r))
        seite.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        self.warte_bis(seite, lambda: bool(tage), "Hintergrundabruf unterwegs")
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        senden = dialog.locator(".einzel-bestaetigung .actions .primary")
        senden.wait_for()
        return seite, tage[0], senden

    def antwort_zustellen(self, seite, anfrage, aendern=None):
        """Liefert die gehaltene Antwort (optional mit geänderten Daten) und wartet, bis die Seite sie verarbeitet hat."""
        vorher = seite.evaluate("() => zustand.abrufeBeendet")
        antwort = anfrage.fetch()
        if aendern:
            daten = antwort.json()
            aendern(daten)
            anfrage.fulfill(status=200, json=daten)
        else:
            anfrage.fulfill(response=antwort)
        seite.wait_for_function("n => zustand.abrufeBeendet > n", arg=vorher)  # die Seite hat genau diese Antwort verarbeitet

    def test_vor_dem_abbruch_gestarteter_abruf_gibt_die_vorschau_nicht_frei(self):
        # Skill-Review PR #10 (P1): Eine Antwort, die vor dem Verbindungsabbruch begann, löst die Sperre nicht.
        seite, anfrage, senden = self.essen_vorschau_mit_gehaltenem_abruf()
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: senden.is_disabled(), "Bestätigung offline gesperrt")
        self.antwort_zustellen(seite, anfrage)
        self.assertTrue(senden.is_disabled())
        self.assertIn("Offline", seite.locator("#banner").inner_text())
        seite.unroute("**/api/tag*")
        seite.context.set_offline(False)

    def test_erfolgreicher_abruf_mit_geaendertem_essen_verwirft_die_offene_vorschau(self):
        # Skill-Review PR #10 (P1): Frische Daten und Vorschau werden gemeinsam übernommen; eine Vorschau, die nicht mehr passt, fällt weg.
        seite, anfrage, senden = self.essen_vorschau_mit_gehaltenem_abruf()

        def unbekannt(daten):
            for kind in daten["tag"]["kinder"]:
                if kind["essen"].get("hinweis_art") == "essen_fehlt":
                    kind["essen"].update(status="unbekannt", text="Stand unbekannt", hinweis_art="mittagessen_pruefen",
                                         hinweis="Mittagessen prüfen", abruf_fehler=True)
                    kind["essen"].pop("preis_cent", None)
        self.antwort_zustellen(seite, anfrage, unbekannt)
        self.warte_bis(seite, lambda: senden.count() == 0, "Vorschau verworfen")
        self.assertIn("Stand unbekannt", seite.locator("#tag-dialog").inner_text())
        seite.unroute("**/api/tag*")

    def test_verspaeteter_vorschaufehler_im_tagesdialog_erscheint_im_neuen_dialog(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        gehalten = []
        seite.route("**/api/essen/vorschau", lambda r: gehalten.append(r))
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        self.warte_bis(seite, lambda: bool(gehalten), "Vorschauanfrage unterwegs")
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: "Nicht bestellt" not in dialog.inner_text(), "Dialog offline neu gezeichnet")
        gehalten[0].fulfill(status=503, json={"fehler": "nicht erreichbar"})
        self.warte_bis(seite, lambda: "nicht erreichbar" in dialog.inner_text(), "Fehlermeldung im sichtbaren Dialog")
        seite.context.set_offline(False)

    def test_datenstand_nennt_offline_und_bei_serverfehler_jede_quelle_ungeprueft(self):
        # Skill-Review PR #10 (P2): Kalender stehen nicht als „aktuell“, MensaMax zählt keine einzelnen Abruffehler.
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        seite.locator("#stand-knopf").wait_for()
        seite.locator("#stand-knopf").click()
        self.assertIn("aktuell", seite.locator("#stand-liste").inner_text())
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: "Offline" in seite.locator("#banner").inner_text(), "offline gezeichnet")
        seite.locator("#stand-knopf").click() if not seite.locator("#stand-info").is_visible() else None
        liste = seite.locator("#stand-liste").inner_text()
        self.assertNotIn("Abruf fehlgeschlagen", liste.split("Verbindung")[-1])
        self.assertNotIn("aktuell ·", liste)
        self.assertIn("letzter Abruf", liste)
        seite.context.set_offline(False)

    def test_tagesdialog_offline_zeigt_keine_gesicherte_leere_terminliste(self):
        # Skill-Review PR #10 (P2): „Keine Termine.“ ist offline nur „Keine Termine bekannt.“ mit letztem Abruf.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")

        offline = []

        def freier_tag(route):
            if offline:  # route.fetch läuft am Offline-Kontext vorbei: den Abbruch hier nachbilden
                route.abort("internetdisconnected")
                return
            antwort = route.fetch()
            daten = antwort.json()
            tag = daten.get("tag", daten)
            tag["termine"], tag["entfaellt"] = [], []
            for kalender in tag["kalender"]:
                kalender["stand"] = "aktuell"
            route.fulfill(status=200, json=daten)
        seite.route("**/api/tag*", freier_tag)
        ansicht_oeffnen(seite, "#/tag/2026-12-06")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Sonntag, 6. Dezember")
        self.assertIn("Keine Termine.", dialog.inner_text())
        offline.append(True)
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: "Keine Termine bekannt." in dialog.inner_text(), "Terminliste offline ungesichert")
        self.assertIn("letzter Abruf", dialog.inner_text())
        self.assertNotIn("Keine Termine.", dialog.inner_text())
        seite.context.set_offline(False)

    def test_fokus_auf_heute_und_feste_spalte_ueberlebt_neuzeichnen_und_breitenwechsel(self):
        # Skill-Review PR #10 (P2): „Heute“ behält den Fokus; der Fokus der festen Spalte zieht in den Handykalender um.
        for breite in (320, 1200):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=900)
                ansicht_oeffnen(seite, "#/tag/2026-12-09")
                seite.locator("[data-fokus='heute-link']").focus()
                seite.context.set_offline(True)
                seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
                self.warte_bis(seite, lambda: seite.locator("#banner").is_visible(), "Offline-Hinweis")
                self.assertEqual(seite.evaluate("() => document.activeElement?.dataset.fokus"), "heute-link")
                seite.context.set_offline(False)
        seite = self.persoenliche_handyseite(breite=1200, hoehe=900)
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.get_by_role("button", name="Nächster Monat").click()
        monat = spalte.locator("#handy-monat-titel").inner_text()
        spalte.get_by_role("button", name="Nächster Monat").focus()
        self.breite_setzen(seite, 390, 800)
        handy = seite.locator("#handy-monat")
        self.warte_bis(seite, lambda: handy.is_visible(), "Handykalender geöffnet")
        self.assertEqual(handy.locator("#handy-monat-titel").inner_text(), monat)
        self.assertEqual(seite.evaluate("() => document.activeElement?.getAttribute('aria-label')"), "Nächster Monat")

    def test_pc_wochenkarten_mit_vielen_kindern_ueberdecken_nichts(self):
        # Skill-Review PR #10 (P2): Bei sechs Kürzeln wandert die Reihe unter das Datum, statt Datum und Nachbarkarte zu überdecken.
        for breite in (1000, 1100, 1400, 1920):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=900)
                ansicht_oeffnen(seite, "#/woche/2026-12-03")
                seite.locator(".tag .tag-kopf").first.wait_for()
                seite.evaluate("""() => { for (const reihe of document.querySelectorAll('.tag-kopf .kuerzel-reihe')) {
                    while (reihe.children.length < 6) reihe.append(reihe.children[0].cloneNode(true)); } }""")
                for i in range(seite.locator(".tag").count()):
                    karte = seite.locator(".tag").nth(i)
                    link = karte.locator(".tag-link").bounding_box()
                    reihe = karte.locator(".kuerzel-reihe").bounding_box()
                    umriss = karte.bounding_box()
                    ueberlappt = link["x"] < reihe["x"] + reihe["width"] - 1 and reihe["x"] < link["x"] + link["width"] - 1 \
                        and link["y"] < reihe["y"] + reihe["height"] - 1 and reihe["y"] < link["y"] + link["height"] - 1
                    self.assertFalse(ueberlappt, f"{breite} px, Karte {i}: Kürzel überdecken das Datum")
                    self.assertLessEqual(reihe["x"] + reihe["width"], umriss["x"] + umriss["width"] + 1, f"{breite} px, Karte {i}: ragt aus der Karte")

    def test_pc_ansichten_am_datumsrand_verlinken_keine_ungueltigen_tage(self):
        # Skill-Review PR #10 (P2): Dieselbe Datumsgrenze wie am Handy gilt für Tageslinks, Reiter und Wochenpfeile am PC.
        seite = self.persoenliche_handyseite(breite=1200, hoehe=900)
        ansicht_oeffnen(seite, "#/woche/2020-01-01")
        seite.locator(".tag .tag-link").first.wait_for()
        self.assertEqual(seite.locator("a[href='#/tag/2019-12-30'], a[href='#/tag/2019-12-31']").count(), 0)
        self.assertEqual(seite.get_by_role("navigation", name="Tag oder Woche").get_by_role("link", name="Tag").get_attribute("href"),
                         "#/tag/2020-01-01")
        self.assertEqual(seite.locator("a[aria-label='Vorwoche']").count(), 0)
        self.assertEqual(seite.locator("[aria-label='Vorwoche'][aria-disabled='true']").count(), 1)
        ansicht_oeffnen(seite, "#/tag/2020-01-01")
        seite.locator("[aria-label='Vorheriger Tag']").wait_for()
        self.assertEqual(seite.locator("a[aria-label='Vorheriger Tag']").count(), 0)

    def test_verspaeteter_erstabruf_zeigt_offline_keinen_alten_essensstand(self):
        # Skill-Review PR #10 Runde 2 (P1): Auch ohne gespeicherten Stand entwertet der Abbruch einen laufenden Erstabruf.
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/woche/2026-11-30")
        wochen = []
        seite.route("**/api/woche*", lambda r: wochen.append(r))
        seite.reload()
        self.warte_bis(seite, lambda: bool(wochen), "erster Wochenabruf unterwegs")
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.antwort_zustellen(seite, wochen[0])
        text = seite.locator("main").inner_text()
        self.assertNotIn("Essen fehlt", text)
        self.assertIn("Keine Verbindung", text)
        seite.unroute("**/api/woche*")
        seite.context.set_offline(False)

    def test_tagesdialog_wechselt_beim_abbruch_sofort_auf_stand_unbekannt(self):
        # Skill-Review PR #10 Runde 2 (P1): Der Dialog wartet nicht auf einen weiteren Abruf; eine verspätete Antwort von vorher
        # zeichnet keinen gesicherten Stand.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        jetzt = dialog.locator(".einzel-bestaetigung .actions .primary")
        jetzt.wait_for()
        tage = []
        seite.route("**/api/tag*", lambda r: tage.append(r))
        seite.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        self.warte_bis(seite, lambda: bool(tage), "Tagesabruf unterwegs")
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: "Nicht bestellt" not in dialog.inner_text(), "Dialog sofort ohne alten Essensstand")
        self.assertIn("Keine Termine bekannt", dialog.inner_text()) if "Keine Termine" in dialog.inner_text() else None
        self.antwort_zustellen(seite, tage[0])
        self.assertNotIn("Nicht bestellt", dialog.inner_text())
        self.assertTrue(jetzt.is_disabled())
        seite.unroute("**/api/tag*")
        seite.context.set_offline(False)

    def test_unlesbare_antwort_ersetzt_den_stand_nicht(self):
        # Letztes Review PR #10 (P1): Eine HTML-Seite mit 200 im Hintergrundabruf ist ein Serverfehler, kein neuer Stand.
        seite, anfrage, senden = self.essen_vorschau_mit_gehaltenem_abruf()
        vorher = seite.evaluate("() => zustand.abrufeBeendet")
        anfrage.fulfill(status=200, content_type="text/html", body="<html><body>Wartung</body></html>")
        seite.wait_for_function("n => zustand.abrufeBeendet > n", arg=vorher)
        self.warte_bis(seite, lambda: senden.is_disabled(), "Bestätigung gesperrt")
        self.assertIn("Stand unbekannt", seite.locator("#tag-dialog").inner_text())
        self.assertIn("fehlgeschlagen", seite.locator("#banner").inner_text())
        self.assertTrue(seite.evaluate("zustand.letzteDaten.daten.tag.datum === '2026-12-03'"))  # der letzte brauchbare Stand bleibt
        seite.unroute("**/api/tag*")

    def tagesdialog_mit_vorschau(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        return seite, dialog

    def test_tagesdialog_sperrt_die_vorschau_nach_einem_serverfehler_beim_neuladen(self):
        # Letztes Review PR #10 (P1): Auch ein Serverfehler ohne Rückfall auf den letzten Stand sperrt die Essensvorschau im Dialog.
        seite, dialog = self.tagesdialog_mit_vorschau()
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        jetzt = dialog.locator(".einzel-bestaetigung .actions .primary")
        jetzt.wait_for()
        tage = []
        seite.route("**/api/tag*", lambda r: tage.append(r))
        seite.evaluate("() => { route(); }")
        self.warte_bis(seite, lambda: bool(tage), "Tagesabruf unterwegs")
        vorher = seite.evaluate("() => zustand.abrufeBeendet")
        tage[0].fulfill(status=503, json={"fehler": "Wartung"})
        seite.wait_for_function("n => zustand.abrufeBeendet > n", arg=vorher)
        self.warte_bis(seite, lambda: jetzt.is_disabled(), "Bestätigung im Dialog gesperrt")
        self.assertIn("Stand unbekannt", dialog.inner_text())
        self.assertNotIn("Nicht bestellt", dialog.inner_text())
        seite.unroute("**/api/tag*")

    def test_verspaetete_einzelvorschau_ohne_aktion_nennt_keinen_alten_grund(self):
        # Letztes Review PR #10 (P1): Eine Antwort von vor der Störung behauptet nicht „schon bestellt“.
        seite, dialog = self.tagesdialog_mit_vorschau()
        gehalten = []
        seite.route("**/api/essen/vorschau", lambda r: gehalten.append(r))
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        self.warte_bis(seite, lambda: bool(gehalten), "Vorschauanfrage unterwegs")
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        antwort = gehalten[0].fetch().json()
        antwort["anzahl"] = 0
        antwort["kinder"][0]["tage"][0]["text"] = "schon bestellt"
        gehalten[0].fulfill(status=200, json=antwort)
        self.warte_bis(seite, lambda: "Stand unbekannt – die Verbindung war gestört" in dialog.inner_text(), "Rückmeldung als ungeprüft")
        self.assertNotIn("schon bestellt", dialog.inner_text())
        seite.unroute("**/api/essen/vorschau")
        seite.context.set_offline(False)

    def test_kalenderstand_wird_bei_offener_vorschau_und_gleichem_essen_uebernommen(self):
        # Skill-Review PR #10 Runde 2 (P2): Ein geänderter Kalenderstand steht im Datenstand, die Vorschau bleibt.
        seite, anfrage, senden = self.essen_vorschau_mit_gehaltenem_abruf()

        def kalender_unbekannt(daten):
            for kalender in daten["tag"]["kalender"]:
                kalender["stand"] = "unbekannt"
        self.antwort_zustellen(seite, anfrage, kalender_unbekannt)
        self.assertTrue(senden.is_enabled())
        self.assertIn("Stand unbekannt", seite.locator("#stand-liste").text_content())
        seite.unroute("**/api/tag*")

    def test_leere_pc_wochenkarte_sagt_offline_nicht_keine_termine(self):
        # Skill-Review PR #10 Runde 2 (P2): Ein Sonntag ohne Kita und ohne Termine bei aktuellem Kalender.
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        offline = []

        def leerer_sonntag(route):
            if offline:
                route.abort("internetdisconnected")
                return
            daten = route.fetch().json()
            for tag in daten["tage"]:
                for kalender in tag["kalender"]:
                    kalender["stand"] = "aktuell"
            daten["tage"][-1]["termine"], daten["tage"][-1]["entfaellt"] = [], []
            route.fulfill(status=200, json=daten)
        seite.route("**/api/woche*", leerer_sonntag)
        ansicht_oeffnen(seite, "#/woche/2026-12-03")
        seite.locator(".tag .tag-kopf").first.wait_for()
        self.warte_bis(seite, lambda: seite.get_by_text("Keine Betreuung, keine Termine").count() > 0, "leere Karte online")
        offline.append(True)
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: seite.get_by_text("Keine Betreuung, keine Termine").count() == 0, "offline keine gesicherte leere Karte")
        seite.context.set_offline(False)

    def test_offener_handykalender_haelt_das_wiederverbinden_nicht_auf(self):
        # Skill-Review PR #10 Runde 2 (P2): Nach dem Wiederverbinden wird geprüft, Kalender und Monat bleiben offen.
        seite = self.persoenliche_handyseite()
        seite.locator(".handy-ansicht").tap()
        seite.get_by_role("list", name="Tage der Woche").wait_for()
        seite.locator(".handy-datumwahl").click()
        monat = seite.locator("#handy-monat")
        monat.get_by_role("button", name="Nächster Monat").click()
        titel = monat.locator("#handy-monat-titel").inner_text()
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.warte_bis(seite, lambda: seite.locator("#banner").is_visible(), "Offline-Hinweis")
        seite.context.set_offline(False)
        seite.evaluate("() => window.dispatchEvent(new Event('online'))")
        self.warte_bis(seite, lambda: not seite.locator("#banner").is_visible(), "nach dem Wiederverbinden geprüft")
        self.assertTrue(seite.locator("#handy-monat").is_visible())
        self.assertEqual(seite.locator("#handy-monat-titel").inner_text(), titel)

    def test_fokus_der_festen_spalte_geht_bei_900_px_an_die_datumswahl(self):
        seite = self.persoenliche_handyseite(breite=1200, hoehe=900)
        spalte = seite.get_by_role("complementary", name="Monatskalender")
        spalte.get_by_role("button", name="Nächster Monat").focus()
        self.breite_setzen(seite, 900, 900)
        self.warte_bis(seite, lambda: seite.evaluate("() => document.activeElement?.classList.contains('datum-wahl')"),
                       "Fokus an der Datumswahl")

    def test_datumsgrenze_gilt_auch_fuer_bearbeiten_datumsfeld_und_ausnahmeformular(self):
        seite = self.persoenliche_handyseite(breite=1200, hoehe=900)
        ansicht_oeffnen(seite, "#/woche/2020-01-01")
        seite.locator(".tag .tag-kopf").first.wait_for()
        self.assertEqual(seite.locator(".tag-bearbeiten").count(), 5)  # 30. und 31.12.2019 ohne „Bearbeiten“
        self.assertEqual(seite.locator(".datum-wahl").input_value(), "2020-01-01")
        self.breite_setzen(seite, 320, 640)
        seite.evaluate("location.hash = '#/organisieren/ausnahmen/neu?art=krank&datum=2019-12-30'")
        seite.locator("#a-art").wait_for()
        self.assertNotEqual(seite.locator("#a-datum").input_value(), "2019-12-30")
        self.assertNotIn("2019", seite.get_by_role("group", name="Wann?", exact=True).locator("h3").inner_text())

    def test_ausnahmen_am_handy_liste_zuerst_und_eintragen_im_fenster(self):
        for schema in ("light", "dark"):
            with self.subTest(schema=schema):
                seite = self.persoenliche_handyseite(schema=schema)
                seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
                seite.get_by_role("heading", name="Ausnahmen", level=1).wait_for()
                # Zuerst die Liste, das Formular öffnet sich erst auf Wunsch (Entscheidung des Nutzers vom 26.12.2026).
                seite.locator("ul.ausnahmen > li").first.wait_for()
                self.assertFalse(seite.locator("#a-art").is_visible())
                self.assertFalse(seite.locator("#ausnahmen-filter").is_visible(), "Filter am Handy hinter dem Symbol")
                self.assertEqual(seite.get_by_role("link", name="Ausnahmen", exact=True).first.get_attribute("aria-current"), "page")
                self.pruefe_ohne_ueberlauf(seite, f"Ausnahmen am Handy {schema}")
                vorher = seite.locator("section[aria-labelledby='ausnahmen-titel'] ul.ausnahmen > li").count()
                ausnahme_formular(seite)
                # Datum nur über den Monatskalender; Einzeltag, nach Artwechsel Zeitraum.
                seite.locator("#a-art").select_option("spaeter_bringen")
                self.assertFalse(seite.locator("#a-datum").is_visible())
                ausnahme_tage_waehlen(seite, "2026-12-08")
                self.assertEqual((seite.locator("#a-datum").input_value(), seite.locator("#a-bis").input_value()),
                                 ("2026-12-08", "2026-12-08"))
                seite.locator("#a-art").select_option("krank")
                ausnahme_tage_waehlen(seite, "2026-12-09", "2026-12-11")
                self.assertEqual((seite.locator("#a-datum").input_value(), seite.locator("#a-bis").input_value()),
                                 ("2026-12-09", "2026-12-11"))
                self.pruefe_ohne_ueberlauf(seite, f"Ausnahme-Formular am Handy {schema}")
                # Vorschau vor dem Speichern, danach bleibt die Seite stehen und die Liste hat den neuen Eintrag.
                seite.get_by_role("button", name="Weiter zur Vorschau").click()
                speichern = seite.get_by_role("button", name="Speichern", exact=True)
                self.warte_bis(seite, lambda: not speichern.is_disabled(), "Vorschau da")
                self.assertIn("Mi 9.12. bis Fr 11.12.", seite.locator(".vorschau-box").inner_text())
                speichern.click()
                seite.get_by_text("Gespeichert.", exact=False).first.wait_for()
                liste = seite.locator("section[aria-labelledby='ausnahmen-titel'] ul.ausnahmen > li")
                self.assertEqual(liste.count(), vorher + 1)
                neu = liste.filter(has_text="Mi 9.12. bis Fr 11.12.")
                self.assertIn("Bleibt zuhause", neu.inner_text())
                self.assertIn("Mila", neu.get_by_role("button", name="Ausnahme löschen", exact=False).get_attribute("aria-label"))
                self.assertFalse(seite.locator("#ausnahme-dialog").evaluate("d => d.open"))

    def test_ausnahmen_liste_laesst_sich_nach_grund_person_und_zeitraum_filtern(self):
        for breite, hoehe in ((1200, 900), (320, 640)):
            with self.subTest(breite=breite):
                self._filter_pruefen(self.persoenliche_handyseite(breite=breite, hoehe=hoehe), breite)

    def _filter_pruefen(self, seite, breite):
        seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
        liste = seite.locator("section[aria-labelledby='ausnahmen-titel'] ul.ausnahmen > li")
        liste.first.wait_for()
        if breite == 320:
            seite.locator("#ausnahmen-filterknopf").click()
        wer, grund, tage = seite.locator("#f-wer"), seite.locator("#f-grund"), seite.locator("#f-zeitraum")
        zurueck = seite.get_by_role("button", name="Filter zurücksetzen")
        gesamt = liste.count()
        self.assertGreaterEqual(gesamt, 2)
        self.assertFalse(zurueck.is_visible())
        grund.get_by_label("Bleibt zuhause").check()
        self.assertLess(liste.count(), gesamt)
        self.assertEqual(seite.get_by_text(f"{liste.count()} von {gesamt} Ausnahmen").count(), 1)
        self.assertTrue(all("Bleibt zuhause" in t for t in liste.all_inner_texts()))
        zurueck.click()
        self.assertEqual(liste.count(), gesamt)
        # Personen: abgewählte Kinder fehlen in der Liste.
        wer.get_by_label("Mila").uncheck()
        namen = lambda: [k.get_attribute("aria-label") for k in liste.get_by_role("button").all()]  # noqa: E731
        self.assertTrue(namen() and all("Jonas" in n for n in namen()), namen())
        zurueck.click()
        # Zeitraum: nur was an diesen Tagen gilt.
        tage.get_by_role("button", name="Eigener Zeitraum", exact=False).click()
        fenster = seite.get_by_role("dialog", name="Eigener Zeitraum")
        tag = fenster.locator("[data-datum='2026-12-02']:not([data-nachbarmonat])")
        if not tag.count():
            fenster.get_by_role("button", name="Nächster Monat").click()
        tag.click()
        fenster.get_by_role("button", name="Übernehmen").click()
        self.assertEqual(liste.count(), 1)
        self.assertIn("Mi 2.12.", liste.first.inner_text())
        self.assertIn("Jonas", namen()[0])
        self.assertEqual(tage.get_by_role("button", name="Mi 2.12.", exact=True).get_attribute("aria-pressed"), "true")
        # Kein Treffer: Text statt leerer Fläche.
        grund.get_by_label("Bleibt zuhause").check()
        seite.get_by_text("Keine Ausnahme passt zu diesem Filter.").wait_for()
        self.pruefe_ohne_ueberlauf(seite, "Ausnahmen-Filter")
        zurueck.click()
        # Die Auswahl bleibt beim Neuzeichnen, auch wenn die letzte passende Ausnahme gelöscht wird (Codex-Review PR #44).
        wer.get_by_label("Mila").uncheck()
        vorher = liste.count()
        for _ in range(vorher):
            ausnahme_loeschen(seite, liste.first)
            seite.get_by_text("Ausnahme gelöscht.").wait_for()
        self.assertFalse(wer.get_by_label("Mila").is_checked())
        self.assertEqual(liste.count(), 0)
        zurueck.click()
        self.assertEqual(liste.count(), gesamt - vorher)

    def test_ausnahmen_fenster_behaelt_den_entwurf_und_verwirft_unveraenderte_vorgaben(self):
        for breite, hoehe in ((1200, 900), (320, 640)):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=hoehe)
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=krank&kind=jonas&datum=2026-12-08")
                seite.locator("#ausnahme-titel").wait_for()  # aus einem Hinweis öffnet sich das Fenster selbst
                ausnahme_schliessen(seite)
                # Die Vorgaben verschwinden erst mit dem close-Ereignis aus der Adresse, kurz nachdem das Fenster zu ist (CI vom 26.12.2026).
                seite.wait_for_function("() => !location.hash.includes('?')")
                ausnahme_formular(seite)
                self.assertEqual((ausnahme_kinder(seite), seite.locator("#a-notiz").input_value()), ("mila", ""))
                seite.locator("#a-art").select_option("krank")
                seite.locator("#a-notiz").fill("Notiz (erfunden)")
                seite.get_by_role("button", name="Weiter zur Vorschau").click()
                seite.locator("#ausnahme-vorschau-titel").wait_for()
                seite.get_by_role("button", name="Zurück", exact=True).click()
                self.assertEqual(seite.locator("#a-notiz").input_value(), "Notiz (erfunden)")
                seite.keyboard.press("Escape")
                seite.wait_for_function("() => !document.querySelector('#ausnahme-dialog').open")
                ausnahme_formular(seite)
                self.assertEqual(seite.locator("#a-notiz").input_value(), "Notiz (erfunden)")
                self.pruefe_ohne_ueberlauf(seite, "Ausnahme-Fenster")

    def test_ausnahmen_fenster_bleibt_beim_speichern_offen_und_nennt_fehler(self):
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-08")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        angehalten = []
        seite.route("**/api/ausnahmen", lambda route: angehalten.append(route))
        seite.get_by_role("button", name="Speichern", exact=True).click()
        self.warte_bis(seite, lambda: bool(angehalten), "Speichern unterwegs")
        seite.keyboard.press("Escape")  # die Antwort gehört noch in dieses Fenster
        self.assertTrue(seite.locator("#ausnahme-dialog").evaluate("d => d.open"))
        angehalten[0].abort()
        seite.get_by_text("Ob gespeichert wurde, ist unklar", exact=False).wait_for()
        self.assertEqual(seite.get_by_text("Gespeichert.", exact=False).count(), 0)
        self.assertTrue(seite.get_by_role("button", name="Speichern", exact=True).is_enabled())
        seite.unroute("**/api/ausnahmen")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("✓ Gespeichert.", exact=False).wait_for()

    def test_ausnahmen_liste_nach_naehe_gruppiert_mit_farbe_je_kind_und_fehler_beim_loeschen(self):
        self.planen_einrichten()
        z = self.zustand
        z.speicher.kinderzeichen_setzen("mila", {"farbe": "pink"})
        for nummer, (kind, von, bis) in enumerate((("mila", "2026-11-30", "2026-11-30"), ("jonas", "2026-12-13", "2026-12-14"),
                                                   ("mila", "2026-12-14", "2026-12-15"))):
            z.speicher.ausnahme_anlegen({"art": "essen_verzicht", "kind": kind, "von": von, "bis": bis}, f"gruppe-{nummer}-0001", z.jetzt())
        z.daten = z.speicher.daten()
        for groesse in ("handy", "pc"):
            with self.subTest(groesse=groesse):
                seite = self.seite(ELTERN, *GROESSEN[groesse], "light")
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                gruppe = lambda name: seite.get_by_role("list", name=name, exact=True)  # noqa: E731
                gruppe("Heute").locator("li", has_text="Isst nicht mit").get_by_text("Mo 30.11.", exact=True).wait_for()  # ein einzelner Tag steht nur einmal da
                # Die Grenze ist der Sonntag der nächsten Woche.
                self.assertEqual(gruppe("Diese und nächste Woche").get_by_text("So 13.12. bis Mo 14.12.").count(), 1)
                self.assertEqual(gruppe("Später").get_by_text("Mo 14.12. bis Di 15.12.").count(), 1)
                farbe = "e => getComputedStyle(e.closest('li').querySelector('.person-zeichen .kuerzel')).backgroundColor"
                mila = gruppe("Später").get_by_text("Mo 14.12. bis Di 15.12.").evaluate(farbe)
                jonas = gruppe("Diese und nächste Woche").get_by_text("So 13.12. bis Mo 14.12.").evaluate(farbe)
                self.assertNotEqual(mila, jonas)
                # Schlägt das Löschen fehl, bleibt das Fenster offen und die Ausnahme steht weiter da.
                seite.route("**/api/ausnahmen/*", lambda route: route.fulfill(status=500, content_type="application/json",
                                                                              body=json.dumps({"fehler": "Löschen ging nicht."})))
                ausnahme_loeschen(seite, gruppe("Später").locator("li").first)
                fenster = seite.get_by_role("dialog", name="Ausnahme löschen?")
                fenster.get_by_text("Löschen ging nicht.").wait_for()
                fenster.get_by_role("button", name="Behalten").click()
                self.assertEqual(gruppe("Später").locator("li").count(), 1)

    def ausnahme_zum_bearbeiten(self, groesse, **ausnahme):
        """Liste mit genau dieser zusätzlichen Ausnahme; liefert Seite und Zeile."""
        z = self.zustand
        self._nr = getattr(self, "_nr", 0) + 1
        z.speicher.ausnahme_anlegen(ausnahme, f"bearbeiten-{self._nr:04d}", z.jetzt())
        z.daten = z.speicher.daten()
        seite = self.seite(ELTERN, *GROESSEN[groesse], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        return seite, seite.get_by_role("button", name="Ausnahme bearbeiten: Mila · Später bringen", exact=False)

    def test_ausnahme_bearbeiten_mit_bisherigen_angaben_und_entwurf_bleibt(self):
        self.planen_einrichten()
        for nr, groesse in enumerate(("handy", "pc")):
            with self.subTest(groesse=groesse):
                tag = f"2026-12-{14 + nr}"
                seite, zeile = self.ausnahme_zum_bearbeiten(groesse, art="spaeter_bringen", kind="mila", datum=tag, bringen="09:00", bringt="papa", notiz="erfunden")
                # Ein begonnener Entwurf im Fenster „Ausnahme eintragen“ übersteht das Bearbeiten.
                ausnahme_formular(seite)
                seite.locator("#a-notiz").fill("Entwurf (erfunden)")
                ausnahme_schliessen(seite)
                zeile.filter(has_text=f"{14 + nr}.12.").click()
                fenster = seite.locator("#ausnahme-dialog", has_text="Ausnahme bearbeiten")
                fenster.wait_for()
                self.assertEqual([fenster.locator(f).input_value() for f in ("#a-uhrzeit", "#a-person", "#a-notiz", "#a-datum")], ["09:00", "papa", "erfunden", tag])
                self.assertFalse(fenster.locator("#a-art").is_visible())  # die Art steht fest
                self.assertTrue(fenster.get_by_label("Mila").is_checked())
                self.pruefe_ohne_ueberlauf(seite, f"Ausnahme bearbeiten {groesse}")
                fenster.get_by_role("button", name="Weiter zur Vorschau").click()
                fenster.get_by_text("Es ist noch nichts geändert.").wait_for()
                fenster.locator("#a-uhrzeit").fill("10:15")
                fenster.get_by_role("button", name="Weiter zur Vorschau").click()
                fenster.get_by_text("Bisher:", exact=False).wait_for()
                self.pruefe_ohne_ueberlauf(seite, f"Vorschau beim Bearbeiten {groesse}")
                fenster.get_by_role("button", name="Speichern", exact=True).click()
                seite.get_by_text("✓ Geändert.", exact=False).wait_for()
                self.assertIn("10:15", zeile.filter(has_text=f"{14 + nr}.12.").inner_text())
                ausnahme_formular(seite)
                self.assertEqual((seite.locator("#ausnahme-titel").inner_text(), seite.locator("#a-notiz").input_value()), ("Ausnahme eintragen", "Entwurf (erfunden)"))

    def test_ausnahme_bearbeiten_schliessen_verwirft_und_konflikt_laedt_neu(self):
        self.planen_einrichten()
        seite, zeile = self.ausnahme_zum_bearbeiten("handy", art="spaeter_bringen", kind="mila", datum="2026-12-14", bringen="09:00", bringt="papa")
        zeile.click()
        fenster = seite.locator("#ausnahme-dialog", has_text="Ausnahme bearbeiten")
        fenster.locator("#a-uhrzeit").fill("10:00")
        seite.keyboard.press("Escape")
        fenster.wait_for(state="hidden")
        seite.wait_for_function("() => document.activeElement?.classList.contains('ausnahme-zeile')")
        zeile.click()
        self.assertEqual(fenster.locator("#a-uhrzeit").input_value(), "09:00")
        # Ein anderes Gerät löscht sie inzwischen.
        z = self.zustand
        kennung = next(a["id"] for a in z.daten["ausnahmen"] if a["art"] == "spaeter_bringen" and str(a.get("datum")) == "2026-12-14")
        z.speicher.ausnahme_loeschen(kennung, z.jetzt())
        z.daten = z.speicher.daten()
        fenster.locator("#a-uhrzeit").fill("10:00")
        fenster.get_by_role("button", name="Weiter zur Vorschau").click()
        fenster.get_by_text("inzwischen geändert oder gelöscht", exact=False).wait_for()
        fenster.get_by_role("button", name="Schließen").click()
        seite.get_by_text("Liste neu geladen.").wait_for()
        self.assertEqual(zeile.count(), 0)

    def test_ausnahme_bearbeiten_nach_verlorener_antwort_nochmal_speichern(self):
        self.planen_einrichten()
        seite, zeile = self.ausnahme_zum_bearbeiten("handy", art="spaeter_bringen", kind="mila", datum="2026-12-14", bringen="09:00", bringt="papa")
        zeile.click()
        fenster = seite.locator("#ausnahme-dialog", has_text="Ausnahme bearbeiten")
        fenster.locator("#a-uhrzeit").fill("10:00")
        fenster.get_by_role("button", name="Weiter zur Vorschau").click()
        verloren = []

        def antwort_verlieren(route):
            if verloren:
                return route.continue_()
            verloren.append(route.fetch().status)
            route.abort()
        seite.route("**/api/ausnahmen", antwort_verlieren)
        fenster.get_by_role("button", name="Speichern", exact=True).click()
        fenster.get_by_text("Keine Verbindung.", exact=False).wait_for()
        fenster.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("War bereits gespeichert.").wait_for()
        self.assertEqual(verloren, [200])
        self.assertIn("10:00", zeile.inner_text())

    def test_loeschen_mit_verlorener_antwort_nennt_den_offenen_ausgang_und_laedt_die_liste_neu(self):
        # Review PR #92 (Runde 2): Der Server hatte gelöscht, die Liste zeigte die Ausnahme weiter, ein zweiter Versuch meldete nur einen Fehler.
        self.planen_einrichten()
        z = self.zustand
        for wiederholen in (True, False):
            with self.subTest(wiederholen=wiederholen):
                z.speicher.ausnahme_anlegen({"art": "krank", "kind": "mila", "von": "2026-12-14", "bis": "2026-12-14"}, f"verloren-{wiederholen}-01", z.jetzt())
                z.daten = z.speicher.daten()
                seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                eintrag = seite.locator(".ausnahmen > li", has_text="Mo 14.12.")
                verloren = []

                def antwort_verlieren(route):
                    if not verloren:
                        verloren.append(route.fetch().status)
                        route.abort()
                    else:
                        route.continue_()
                seite.route("**/api/ausnahmen/*", antwort_verlieren)
                ausnahme_loeschen(seite, eintrag)
                fenster = seite.get_by_role("dialog", name="Ausnahme löschen?")
                fenster.get_by_text("Ob gelöscht wurde, ist offen.").wait_for()
                self.assertEqual(verloren, [200])
                fenster.get_by_role("button", name="Löschen" if wiederholen else "Behalten", exact=True).click()
                seite.get_by_text("Ausnahme gelöscht." if wiederholen else "Liste neu geladen.").wait_for()
                self.assertEqual(eintrag.count(), 0)
                fenster.wait_for(state="hidden")

    def test_eigener_zeitraum_wirkt_auch_wenn_dabei_gedreht_wird(self):
        # Review PR #92 (Runde 2): Die Liste dahinter war neu gezeichnet; der Zeitraum wirkte erst beim nächsten Filter.
        seite = self.persoenliche_handyseite(breite=390, hoehe=844)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.locator("#ausnahmen-filterknopf").tap()
        seite.get_by_role("button", name="Eigener Zeitraum …").tap()
        self.breite_setzen(seite, 844, 390)
        fenster = seite.get_by_role("dialog", name="Eigener Zeitraum")
        fenster.get_by_role("button", name="Nächster Monat").click()
        fenster.locator("button[data-datum='2026-12-30']").click()
        fenster.locator("button[data-datum='2026-12-31']").click()
        fenster.get_by_role("button", name="Übernehmen").click()
        seite.locator("#f-zeitraum", has_text="30.12.").wait_for()
        seite.get_by_text("Keine Ausnahme passt zu diesem Filter.").wait_for()

    def test_ausnahmen_kalender_beginnt_mit_frueherem_tag_neu_und_behaelt_den_fokus(self):
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen/neu")
        ausnahme_formular(seite)
        seite.locator("#a-art").select_option("krank")
        kalender = seite.locator("form .zeitraum-monat")
        ausnahme_tage_waehlen(seite, "2026-12-08")
        self.assertIn("Ende antippen", kalender.get_by_role("status").inner_text())
        ausnahme_tage_waehlen(seite, "2026-12-02")  # früher als der Anfang: neuer Zeitraum, das Ende fehlt noch
        self.assertIn("Ende antippen", kalender.get_by_role("status").inner_text())
        self.assertEqual(kalender.locator("[aria-pressed=true]").evaluate_all("t => t.map((e) => e.dataset.datum)"), ["2026-12-02"])
        ausnahme_tage_waehlen(seite, "2026-12-04")
        self.assertEqual(kalender.locator("[aria-pressed=true]").evaluate_all("t => t.map((e) => e.dataset.datum)"),
                         ["2026-12-02", "2026-12-03", "2026-12-04"])
        # Tastatur: Nach der Wahl bleibt der Fokus auf dem Tag, obwohl der Kalender neu gezeichnet wird.
        kalender.locator("[data-datum='2026-12-07']").focus()
        seite.keyboard.press("Enter")
        self.assertEqual(seite.evaluate("document.activeElement.dataset.datum"), "2026-12-07")
        seite.keyboard.press("Tab")
        self.assertEqual(seite.evaluate("document.activeElement.dataset.datum"), "2026-12-08")

    def test_ausnahmen_kalender_markiert_tage_und_zeigt_die_ausnahmen_der_gewaehlten_tage(self):
        seite = self.persoenliche_handyseite(breite=1200, hoehe=900)
        seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
        ausnahme_formular(seite)
        seite.locator("#a-art").wait_for()
        kalender = seite.locator("form .zeitraum-monat")
        kalender.get_by_role("button", name="Nächster Monat").click()
        self.assertEqual(kalender.locator("[data-datum='2026-12-02'][data-aenderung]").count(), 1)
        self.assertEqual(kalender.locator("[data-datum='2026-12-04'][data-aenderung]").count(), 0)
        # Die Marke steht auch im zugänglichen Namen (Review PR #44), nicht nur als Raute.
        self.assertIn("Tag mit Ausnahme", kalender.locator("[data-datum='2026-12-02']").get_attribute("aria-label"))
        self.assertNotIn("Tag mit Ausnahme", kalender.locator("[data-datum='2026-12-04']").get_attribute("aria-label"))
        seite.locator("#a-art").select_option("spaeter_bringen")  # Einzeltag: jeder Tipp wählt genau einen Tag
        ausnahme_tage_waehlen(seite, "2026-12-02")
        im_zeitraum = seite.locator(".ausnahmen-im-zeitraum")
        im_zeitraum.get_by_role("heading", name="Schon eingetragen: Mi 2.12.").wait_for()
        self.assertIn("Jonas", im_zeitraum.inner_text())
        self.assertEqual(im_zeitraum.get_by_role("button", name="Löschen", exact=False).count(), 0)  # nur Anzeige, Löschen steht rechts
        ausnahme_tage_waehlen(seite, "2026-12-04")
        im_zeitraum.wait_for(state="hidden")  # ohne Treffer kein leerer Kasten
        # Zeitraum: die Ausnahmen aller Tage darin.
        seite.locator("#a-art").select_option("krank")
        ausnahme_tage_waehlen(seite, "2026-12-01", "2026-12-03")
        im_zeitraum.get_by_role("heading", name="Schon eingetragen: Di 1.12. bis Do 3.12.").wait_for()
        self.assertIn("Jonas", im_zeitraum.inner_text())

    def _krank_speichern(self, seite, wer="mila", von="2026-12-09", bis="2026-12-10"):
        seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
        ausnahme_formular(seite)
        seite.locator("#a-art").wait_for()
        seite.locator("#a-art").select_option("krank")
        ausnahme_kinder_waehlen(seite, wer)
        ausnahme_tage_waehlen(seite, von, bis)
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not speichern.is_disabled(), "Vorschau da")
        speichern.click()
        seite.get_by_text("Gespeichert.", exact=False).first.wait_for()

    def test_nach_krank_speichern_werden_naechste_schritte_vorgeschlagen_aber_nichts_automatisch(self):
        for breite, hoehe in ((1200, 900), (375, 812)):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=hoehe)
                abrufe = []
                seite.on("request", lambda r: abrufe.append((r.method, r.url)) if "/api/essen" in r.url else None)
                self._krank_speichern(seite)
                folgen = seite.get_by_role("group", name="Nächste Schritte")
                folgen.wait_for()
                self.assertIn("Es passiert nichts", folgen.inner_text())
                # Weder Vorschau noch Bestellen/Abbestellen wurde ausgelöst (Review PR #45).
                self.assertEqual([(m, u) for m, u in abrufe if m == "POST"], [])

    def test_ausnahme_fuer_beide_kinder_auf_einmal_eintragen(self):
        # Wunsch des Nutzers vom 15.12.2026: „Wer?“ als Kästchen je Kind, auch beide ankreuzen; die Folgen gelten für beide.
        for breite, hoehe in ((1200, 900), (320, 640)):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=hoehe)
                abrufe = []
                seite.on("request", lambda r: abrufe.append(r) if r.method == "POST" and "/api/ausnahmen" in r.url else None)
                seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
                ausnahme_formular(seite)
                seite.locator("#a-art").wait_for()
                seite.locator("#a-art").select_option("krank")
                wer = seite.get_by_role("group", name="Wer?")
                self.assertEqual(ausnahme_kinder(seite), "mila")  # vorgewählt ist das erste Kind
                self.assertEqual(seite.locator("label[for='a-notiz']").inner_text(), "Notiz zum Kind (freiwillig)")
                wer.get_by_label("Jonas").check()
                self.assertEqual(ausnahme_kinder(seite), "mila,jonas")
                self.assertEqual(seite.locator("label[for='a-notiz']").inner_text(), "Notiz zu den Kindern (freiwillig)")
                ausnahme_tage_waehlen(seite, "2026-12-09", "2026-12-10")
                seite.get_by_role("button", name="Weiter zur Vorschau").click()
                vorschau = seite.locator(".vorschau-box")
                vorschau.get_by_text("Mila & Jonas · Bleibt zuhause").wait_for()
                tag = vorschau.locator(".vorschau-tage > li").first.locator("li").all_inner_texts()
                self.assertTrue(all(any(name in z and "Bleibt zuhause" in z for z in tag) for name in ("Mila", "Jonas")), tag)
                speichern = seite.get_by_role("button", name="Speichern", exact=True)
                self.warte_bis(seite, lambda: not speichern.is_disabled(), "Vorschau da")
                speichern.click()
                seite.get_by_text("Gespeichert.", exact=False).first.wait_for()
                # Eine Anfrage mit beiden Kindern, nicht je Kind ein eigener Speichervorgang.
                gesendet = [json.loads(r.post_data)["ausnahme"] for r in abrufe if r.url.endswith("/api/ausnahmen")]
                self.assertEqual([a.get("kinder") for a in gesendet], [["mila", "jonas"]])
                liste = seite.locator("section[aria-labelledby='ausnahmen-titel']").locator("li", has_text="Mi 9.12. bis Do 10.12.")
                self.assertEqual(liste.filter(has_text="Bleibt zuhause").count(), 2)
                self.assertEqual(seite.get_by_role("link", name="Dieselbe Ausnahme für", exact=False).count(), 0)

    def test_ausnahme_ohne_angekreuztes_kind_wird_nicht_vorgeschaut(self):
        seite = self.persoenliche_handyseite(breite=320, hoehe=640)
        seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
        ausnahme_formular(seite)
        seite.locator("#a-art").wait_for()
        ausnahme_kinder_waehlen(seite)
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.get_by_text("Bitte mindestens ein Kind wählen.").wait_for()
        self.assertEqual(seite.get_by_role("button", name="Speichern", exact=True).count(), 0)
        # Zurücksetzen wählt wieder das erste Kind vor.
        seite.get_by_role("button", name="Zurücksetzen").click()
        self.warte_bis(seite, lambda: ausnahme_kinder(seite) == "mila", "erstes Kind vorgewählt")

    def test_neu_offene_abholung_bietet_wer_uebernimmt_nach_dem_speichern_an(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.locator("#a-art").select_option("frueher_abholen")
        ausnahme_kinder_waehlen(seite, "jonas")
        ausnahme_tage_waehlen(seite, "2026-12-03")
        seite.locator("#a-uhrzeit").fill("12:00")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        vorschau = seite.locator(".vorschau-box")
        vorschau.get_by_text("Neu zu klären", exact=False).first.wait_for()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not speichern.is_disabled(), "Vorschau da")
        speichern.click()
        folgen = seite.get_by_role("group", name="Nächste Schritte")
        folgen.wait_for()
        folgen.get_by_role("link", name="Wer übernimmt? Jonas", exact=False).click()
        seite.get_by_text("Du bist eingetragen", exact=False).or_(seite.get_by_text("Bitte wählen, wer abholt", exact=False)).wait_for()
        self.assertEqual((seite.locator("#a-art").input_value(), ausnahme_kinder(seite), seite.locator("#a-datum").input_value()),
                         ("zustaendigkeit", "jonas", "2026-12-03"))

    def test_dieselbe_ausnahme_fuer_das_andere_kind_wird_vorausgefuellt(self):
        for breite, hoehe in ((1200, 900), (320, 640)):
            with self.subTest(breite=breite):
                self._dieselbe_ausnahme_pruefen(breite, hoehe)

    def _dieselbe_ausnahme_pruefen(self, breite, hoehe):
        seite = self.persoenliche_handyseite(breite=breite, hoehe=hoehe)
        # Für Jonas steht am letzten Tag schon etwas: Es muss nach dem Vorausfüllen unter dem Kalender stehen (Review PR #45).
        self._krank_speichern(seite, wer="jonas", von="2026-12-10", bis="2026-12-10")
        seite.reload()
        self._krank_speichern(seite)
        seite.get_by_role("group", name="Nächste Schritte").get_by_role("link", name="Dieselbe Ausnahme für Jonas").click()
        seite.get_by_text("Wie die eben gespeicherte Ausnahme", exact=False).wait_for()
        im_zeitraum = seite.locator(".ausnahmen-im-zeitraum")
        im_zeitraum.get_by_role("heading", name="Schon eingetragen: Mi 9.12. bis Do 10.12.").wait_for()
        self.assertIn("Jonas · Bleibt zuhause · Do 10.12.", im_zeitraum.inner_text().replace("\n", " "))
        self.assertEqual((seite.locator("#a-art").input_value(), ausnahme_kinder(seite)), ("krank", "jonas"))
        self.assertEqual((seite.locator("#a-datum").input_value(), seite.locator("#a-bis").input_value()), ("2026-12-09", "2026-12-10"))
        self.assertIn("Wie die eben gespeicherte Ausnahme", seite.locator("form[aria-labelledby='ausnahme-titel'] .ok-text").inner_text())
        self.assertEqual(seite.get_by_role("button", name="Speichern", exact=True).count(), 0)  # erst die Vorschau

    def test_spaeter_bringen_schlaegt_kein_abbestellen_vor_und_uebernimmt_die_uhrzeit(self):
        seite = self.persoenliche_handyseite(breite=1200, hoehe=900)
        seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
        ausnahme_formular(seite)
        seite.locator("#a-art").select_option("spaeter_bringen")
        ausnahme_tage_waehlen(seite, "2026-12-09")
        seite.locator("#a-uhrzeit").fill("9:15")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not speichern.is_disabled(), "Vorschau da")
        speichern.click()
        folgen = seite.get_by_role("group", name="Nächste Schritte")
        folgen.wait_for()
        self.assertEqual(folgen.get_by_role("button", name="Essen abbestellen", exact=False).count(), 0)
        folgen.get_by_role("link", name="Dieselbe Ausnahme für Jonas").click()
        seite.get_by_text("Wie die eben gespeicherte Ausnahme", exact=False).wait_for()
        self.assertEqual((seite.locator("#a-art").input_value(), ausnahme_kinder(seite), seite.locator("#a-uhrzeit").input_value()),
                         ("spaeter_bringen", "jonas", "09:15"))

    def test_nach_dem_loeschen_landet_der_fokus_bei_der_rueckmeldung_und_der_vorschlag_ist_sichtbar(self):
        for breite, hoehe in ((1200, 900), (320, 640)):
            with self.subTest(breite=breite):
                seite = self.persoenliche_handyseite(breite=breite, hoehe=hoehe)
                seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
                liste = seite.locator("section[aria-labelledby='ausnahmen-titel'] ul.ausnahmen > li")
                liste.first.wait_for()
                seite.evaluate("() => { zustand.buchen = true; }")  # den Vorschlag gibt es nur, wenn homebase bestellen darf
                liste.filter(has_text="Bleibt zuhause").get_by_role("button", name="Löschen", exact=False).focus()
                seite.keyboard.press("Enter")
                fenster = seite.get_by_role("dialog", name="Ausnahme löschen?")
                fenster.wait_for()
                self.assertEqual(seite.evaluate("document.activeElement.textContent"), "Behalten")  # Enter löscht nicht aus Versehen
                fenster.get_by_role("button", name="Löschen", exact=True).focus()
                seite.keyboard.press("Enter")
                seite.get_by_text("Ausnahme gelöscht.").wait_for()
                self.assertEqual(seite.evaluate("document.activeElement.textContent"), "Ausnahme gelöscht.")
                knopf = seite.get_by_role("button", name="Essen wieder bestellen: Mila")
                kasten = knopf.bounding_box()
                self.assertTrue(0 <= kasten["y"] and kasten["y"] + kasten["height"] <= hoehe, "Vorschlag im sichtbaren Bereich")
                seite.keyboard.press("Tab")  # direkt weiter zur Folge-Aktion statt zum Seitenanfang
                self.assertEqual(seite.evaluate("document.activeElement.textContent"), "Essen wieder bestellen: Mila")

    def test_ausnahme_am_handy_vorausgefuellt_speichern_zeigt_liste(self):
        seite = self.persoenliche_handyseite()
        seite.evaluate("location.hash = '#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-08'")
        seite.locator("#a-art").wait_for()
        zeitraum = seite.get_by_role("group", name="Wann?", exact=True)
        # Auswahl und Monat folgen der Vorgabe (Codex-Review PR #7): 8.12. im Dezember, nicht „heute“ im November.
        self.assertEqual(zeitraum.locator("h3").inner_text(), "Dezember 2026")
        self.assertEqual(zeitraum.locator("[data-ausgewaehlt]").get_attribute("data-datum"), "2026-12-08")
        self.assertIn("Di 8.12.", zeitraum.get_by_role("status").inner_text())
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not speichern.is_disabled(), "Vorschau da")
        speichern.click()
        # Nach dem Speichern trägt die Adresse nur noch das gemeinsame Datum, nicht mehr die Vorgaben.
        seite.get_by_text("Gespeichert.", exact=False).first.wait_for()
        self.assertTrue(seite.url.endswith("#/organisieren/ausnahmen/2026-12-08"), seite.url)  # das Datum der Vorgabe ist das gemeinsame Datum

    def test_ausnahme_am_handy_zuruecksetzen_beginnt_neu(self):
        seite = self.persoenliche_handyseite()
        seite.evaluate("location.hash = '#/organisieren/ausnahmen/neu'")
        ausnahme_formular(seite)
        zeitraum = seite.get_by_role("group", name="Wann?", exact=True)
        zeitraum.get_by_role("button", name="Nächster Monat").click()
        zeitraum.locator("[data-datum='2026-12-08']").click()
        self.assertIn("Ende antippen", zeitraum.get_by_role("status").inner_text())
        seite.get_by_role("button", name="Zurücksetzen").click()
        # Codex-Review PR #7: Nach dem Zurücksetzen ist der nächste Tipp wieder ein Anfang, der Monat der zurückgesetzte.
        self.warte_bis(seite, lambda: zeitraum.locator("h3").inner_text() == "November 2026", "Monat zurückgesetzt")
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-11-30")
        zeitraum.get_by_role("button", name="Nächster Monat").click()
        zeitraum.locator("[data-datum='2026-12-10']").click()
        self.assertEqual((seite.locator("#a-datum").input_value(), seite.locator("#a-bis").input_value()),
                         ("2026-12-10", "2026-12-10"))

    def test_ausnahme_entwurf_ueberlebt_breitenwechsel(self):
        seite = self.persoenliche_handyseite()
        seite.evaluate("location.hash = '#/organisieren/ausnahmen/neu'")
        ausnahme_formular(seite)
        seite.locator("#a-notiz").fill("Notiz (erfunden)")
        # Codex-Review PR #7: Drehen ins Querformat verwirft keine Eingaben.
        self.breite_setzen(seite, 800, 400)
        self.assertEqual(seite.locator("#a-notiz").input_value(), "Notiz (erfunden)")
        self.breite_setzen(seite, 320, 640)
        self.assertEqual(seite.locator("#a-notiz").input_value(), "Notiz (erfunden)")

    def test_ausnahme_speichern_nach_breitenwechsel_nennt_ergebnis(self):
        # Codex-Review PR #7: Das Layout beim Speichern entscheidet, wo die Rückmeldung steht.
        for start_schmal in (True, False):
            with self.subTest(start_schmal=start_schmal):
                seite = self.persoenliche_handyseite(breite=320 if start_schmal else 1000, hoehe=640 if start_schmal else 800)
                seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
                ausnahme_formular(seite)
                seite.locator("#a-art").wait_for()
                ausnahme_tage_waehlen(seite, "2026-11-30" if start_schmal else "2026-12-08")
                seite.locator("#a-notiz").fill("Notiz (erfunden)")
                seite.get_by_role("button", name="Weiter zur Vorschau").click()
                speichern = seite.get_by_role("button", name="Speichern", exact=True)
                self.warte_bis(seite, lambda: not speichern.is_disabled(), "Vorschau da")
                self.breite_setzen(seite, *((1000, 800) if start_schmal else (320, 640)))
                speichern.click()
                seite.get_by_text("Gespeichert.", exact=False).wait_for()
                self.assertTrue(seite.locator("section[aria-labelledby='ausnahmen-titel'] ul.ausnahmen").first.is_visible())

    def pruefe_persoenliche_handyansicht(self, seite, ist_mama):
        self.assertEqual(seite.locator("#morgen-titel").count(), 0)
        self.assertFalse(seite.locator(".brand").is_visible())
        unten = seite.locator("#handy-nav")
        self.assertTrue(unten.is_visible())
        self.assertEqual(unten.get_by_role("link", name="Übersicht").get_attribute("aria-current"), "page")
        self.assertGreaterEqual(unten.get_by_role("link", name="Profil").bounding_box()["height"], HANDY_TIPP)
        ablauf = seite.get_by_role("region", name="Tagesablauf")
        self.assertEqual(ablauf.locator(".tagesablauf-kopf .kuerzel").count(), 2)
        ablauf.locator(".kuerzel").first.tap()
        dialog = seite.locator("#essen-dialog")
        dialog.wait_for()
        seite.keyboard.press("Escape")
        dialog.wait_for(state="hidden")
        termin = ablauf.locator("li.termin").filter(has_text="Bibliothek")
        self.assertEqual(termin.locator(".t-zeit time").all_inner_texts(), ["16:30", "17:30"])
        self.assertNotIn("bis ", termin.locator(".t-zeit").inner_text())
        quelle = termin.get_by_text("Familienkalender", exact=True)
        chorprobe = ablauf.locator("li.termin").filter(has_text="Chorprobe")
        self.assertEqual(chorprobe.locator(".t-zeit time").all_inner_texts(), ["19:00"])
        andere = chorprobe.locator(".t-quelle")
        hintergrund = "e => getComputedStyle(e).backgroundColor"
        self.assertNotEqual(quelle.evaluate(hintergrund), andere.evaluate(hintergrund))
        with self.subTest(anzeige="Kalenderfarben"):
            statusfarben = seite.evaluate("""() => {
                const probe = document.createElement("span");
                document.body.append(probe);
                const farben = ["k-bestellt", "k-fehlt"].map(status => {
                    probe.className = "marke " + status;
                    return getComputedStyle(probe).backgroundColor;
                });
                probe.remove();
                return farben;
            }""")
            for name in ("Kalender Papa", "Omi + Opa"):
                farbe = ablauf.get_by_text(name, exact=True).evaluate(hintergrund)
                self.assertNotIn(farbe, statusfarben, name)

        datumswahl = seite.locator(".handy-datumwahl")
        datumswahl.tap()
        monat = seite.get_by_role("region", name="November 2026")
        monat.wait_for()
        monat.locator("[data-datum='2026-11-30'][data-aenderung]").wait_for()
        self.assertGreaterEqual(monat.locator("[data-datum='2026-11-30']").bounding_box()["width"], HANDY_TIPP)
        self.pruefe_ohne_ueberlauf(seite, "Monatsraster")
        monat.get_by_role("button", name="Nächster Monat").tap()
        dezember = seite.get_by_role("region", name="Dezember 2026")
        dezember.locator("[data-datum='2026-12-02'][data-aenderung]").wait_for()
        self.assertEqual(dezember.locator("[data-datum='2026-12-03'][data-aenderung]").count(), int(ist_mama))
        unbekannt = dezember.locator("[data-datum='2026-12-14'][data-stand-unklar]")
        unbekannt.wait_for(timeout=4000)
        self.assertIn("Änderungsstand unbekannt", unbekannt.get_attribute("aria-label"))
        self.assertEqual(unbekannt.evaluate("e => getComputedStyle(e, '::before').content"), '"?"')
        dezember.get_by_text("? Änderungsstand unbekannt", exact=True).wait_for()
        dezember.locator("[data-datum='2026-12-01']").tap()
        self.warte_bis(seite, lambda: "1. Dez." in datumswahl.inner_text(), "gewählter Tag in der Zeile")
        self.assertTrue(dezember.is_visible())  # bleibt offen
        datumswahl.tap()
        ganztags = ablauf.get_by_role("list", name="Ganztägig")
        self.assertEqual(ganztags.locator(".t-ende").count(), 0)

        ansicht = seite.locator(".handy-ansicht")
        ansicht.focus()
        seite.keyboard.press("Enter")
        woche = seite.get_by_role("list", name="Tage der Woche")
        woche.wait_for()
        self.assertEqual(woche.get_by_role("link").count(), 7)
        self.assertTrue(ansicht.evaluate("e => e === document.activeElement"))
        datumswahl.tap()
        dezember.locator("[data-datum='2026-12-08']").tap()
        self.warte_bis(seite, lambda: "07.12." in datumswahl.inner_text(), "gewählte Woche in der Zeile")
        self.assertEqual(ansicht.inner_text().strip(), "Woche")
        datumswahl.tap()
        woche.get_by_role("link").nth(1).tap()
        self.warte_bis(seite, lambda: "8. Dez." in datumswahl.inner_text(), "gewählter Tag im Kopf")

        # Woche am Handy (nach den Berührungen oben mit Klick weiter).
        ansicht.click()
        seite.get_by_role("list", name="Tage der Woche").wait_for()
        # Jede Tageszeile zeigt die Essenskürzel; der unklare Stand steht einmal über der Liste, nicht in jeder Zeile.
        self.assertEqual(seite.get_by_role("list", name="Tage der Woche").locator(".kuerzel-mini .marke").count(), 14)
        self.assertEqual(seite.locator(".handy-wochenstatus").count(), 1)
        self.assertEqual(seite.get_by_text("Stand teilweise unklar").count(), 0)
        self.assertEqual(seite.get_by_role("navigation", name="Wochen wechseln").count(), 0)
        self.pruefe_ohne_ueberlauf(seite, "Handy-Woche")
        self.pruefe_wochenzeile(seite, "320 px")
        for breite in (360, 500):
            seite.set_viewport_size({"width": breite, "height": 640})
            self.pruefe_wochenzeile(seite, f"{breite} px")
        seite.set_viewport_size({"width": 320, "height": 640})
        # Wischen über die Liste wechselt die Woche.
        self.wischen(seite, seite.get_by_role("list", name="Tage der Woche").locator("li").nth(3), -84)
        self.warte_bis(seite, lambda: "14.12." in datumswahl.inner_text(), "nächste Woche nach Wischen")
        self.wischen(seite, seite.get_by_role("list", name="Tage der Woche").locator("li").nth(3), 84)
        self.warte_bis(seite, lambda: "7.12." in datumswahl.inner_text(), "vorige Woche nach Wischen")
        ansicht.click()
        self.warte_bis(seite, lambda: "8. Dez." in datumswahl.inner_text(), "zurück zum Tag, von dem aus gewechselt wurde")

        datumswahl.click()
        kalender = seite.locator("#handy-monat")
        mitteilung = kalender.get_by_role("status")
        muster = "**/api/persoenliche-aenderungen?*"
        with self.subTest(anzeige="Abruffehler im Monatskalender"):
            seite.route(muster, lambda route: route.abort())
            try:
                kalender.get_by_role("button", name="Nächster Monat").click()
                kalender.get_by_text("Änderungen konnten nicht geladen werden.", exact=True).wait_for(state="attached")
                self.assertGreaterEqual(mitteilung.bounding_box()["height"], 14)
            finally:
                seite.unroute(muster)
            kalender.get_by_role("button", name="Voriger Monat").click()
            kalender.get_by_text("? Änderungsstand unbekannt", exact=True).wait_for()
            kalender.locator("[data-datum='2026-12-14'][data-stand-unklar]").wait_for()
        with self.subTest(anzeige="Offline im Monatskalender"):
            seite.context.set_offline(True)
            kalender.get_by_text("Änderungen offline unbekannt.", exact=True).wait_for(state="attached")
            self.assertGreaterEqual(mitteilung.bounding_box()["height"], 14)

    def test_am_handy_durch_den_tagesablauf_wischen(self):
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/tag/2026-12-02")
        ablauf = seite.get_by_role("region", name="Tagesablauf")
        self.wischen(seite, ablauf, -84)
        seite.locator("main[data-route='#/tag/2026-12-03']").wait_for()
        self.wischen(seite, ablauf, 84)
        seite.locator("main[data-route='#/tag/2026-12-02']").wait_for()

    def test_am_handy_zu_heute_springen(self):
        seite = self.persoenliche_handyseite()
        for vorher, heute in (("#/tag/2026-12-02", "#/heute"),
                              ("#/woche/2026-12-09", "#/woche/2026-11-30")):
            with self.subTest(pfad=vorher):
                ansicht_oeffnen(seite, vorher)
                knopf = seite.locator(".handy-datumskarte").get_by_role("button", name="Heute", exact=True)
                self.assertGreaterEqual(beruehrhoehe(seite, knopf), HANDY_TIPP)
                knopf.tap()
                seite.locator(f"main[data-route='{heute}']").wait_for()
                self.assertEqual(knopf.count(), 0)  # am Ziel gibt es nichts mehr zu springen
                seite.wait_for_function("() => document.activeElement?.matches('.handy-datumwahl')")  # der Fokus bleibt in der Karte

    def test_kopfzeile_und_fussleiste_am_handy_sind_ueberall_gleich(self):
        # Entscheidung des Nutzers vom 24.12.2026: vier Bereiche unten, überall dieselbe flache Kopfzeile ohne Reiter darüber.
        bereiche = (("#/heute", "Übersicht", "Übersicht · Mein Tag", 0), ("#/tag/2026-12-02", "Übersicht", "Übersicht · Mein Tag", 0),
                    ("#/woche/2026-11-30", "Übersicht", "Übersicht · Woche", 0), ("#/organisieren/essen", "Essen", "Essen", 0),
                    ("#/organisieren/ausnahmen", "Ausnahmen", "Ausnahmen", 0),
                    ("#/profil", "Profil", "Profil", 1), ("#/profil/familie", "Profil", "Profil · Familie", 1),
                    ("#/profil/quellen", "Profil", "Profil · Quellen", 1), ("#/profil/einstellungen", "Profil", "Profil · Einstellungen", 1),
                    ("#/profil/einstellungen/wochenrhythmus", "Profil", "Wochenrhythmus", 0))
        for breite in (320, 375, 759):
            seite = self.persoenliche_handyseite(breite=breite, hoehe=800)
            leiste = seite.locator("#handy-nav")
            self.assertEqual(leiste.get_by_role("link").all_inner_texts(), ["Übersicht", "Essen", "Ausnahmen", "Profil"])
            for pfad, eintrag, titel, reiter in bereiche:
                with self.subTest(breite=breite, pfad=pfad):
                    ansicht_oeffnen(seite, pfad)
                    kopf = seite.locator("main > .handy-kopf")
                    kopf.wait_for()
                    seite.evaluate("scrollTo(0, 0)")
                    lage = kopf.bounding_box()
                    self.assertEqual((round(lage["y"]), round(lage["height"])), (0, 40))
                    self.assertEqual(" ".join(kopf.locator("h1:not(.visually-hidden)").first.text_content().split()), titel)
                    # Links steht das Logo, auf Unterseiten stattdessen der Pfeil zurück (Wunsch des Nutzers vom 26.12.2026).
                    logo = kopf.locator("h1:not(.visually-hidden)").first.evaluate("(h) => getComputedStyle(h, '::before').backgroundImage")
                    self.assertEqual("icon.svg" in logo, titel != "Wochenrhythmus")
                    self.assertEqual(leiste.locator("[aria-current=page]").all_inner_texts(), [eintrag])
                    self.assertEqual(seite.locator("main .unter-reiter").count(), reiter)
                    if reiter:
                        self.assertGreaterEqual(seite.locator("main .unter-reiter").bounding_box()["y"], 40)
                    self.pruefe_ohne_ueberlauf(seite, f"{pfad} bei {breite} px")
            seite.get_by_role("link", name="Zurück zu Einstellungen").click()
            seite.get_by_role("heading", name="Profil · Einstellungen", exact=True).wait_for()

    def test_fussleiste_oeffnet_essen_und_ausnahmen_beim_gewaehlten_tag(self):
        seite = self.persoenliche_handyseite(breite=375, hoehe=800)
        ansicht_oeffnen(seite, "#/tag/2026-12-09")
        leiste = seite.locator("#handy-nav")
        leiste.get_by_role("link", name="Ausnahmen").tap()
        seite.locator("#a-datum").wait_for(state="attached")
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-12-09")
        leiste.get_by_role("link", name="Essen").tap()
        seite.locator("main[data-route='#/organisieren/essen/2026-12-09']").wait_for()
        leiste.get_by_role("link", name="Übersicht").tap()
        seite.locator("main[data-route='#/tag/2026-12-09']").wait_for()

    def test_breiter_als_das_handy_bleiben_organisieren_und_seine_reiter(self):
        seite = self.persoenliche_handyseite(breite=760, hoehe=900)
        self.assertFalse(seite.locator("#handy-nav").is_visible())
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        self.assertEqual(seite.locator("header [data-nav=organisieren]").get_attribute("aria-current"), "page")
        self.assertEqual(seite.get_by_role("navigation", name="Organisieren").get_by_role("link").all_inner_texts(), ["Essen", "Ausnahmen"])
        self.assertEqual(seite.locator(".handy-kopf").count(), 0)

    def test_am_handy_ohne_persoenlichen_zugang_wischt_man_tag_und_woche(self):
        seite = self.persoenliche_handyseite()
        # Auf einem Touch-Gerät denselben alten Elternzugang nutzen wie in den übrigen Tests.
        seite.goto(self.basis)
        seite.get_by_label("Zugangscode").fill(CODES[ELTERN])
        seite.get_by_role("button", name="Anmelden").tap()
        ansicht_oeffnen(seite, "#/tag/2026-12-02")
        self.wischen(seite, seite.locator("main .handy-wischflaeche > .panel").first, -84)
        seite.locator("main[data-route='#/tag/2026-12-03']").wait_for()
        ansicht_oeffnen(seite, "#/woche/2026-12-09")
        self.wischen(seite, seite.locator(".woche > li").first, 84)
        seite.locator("main[data-route='#/woche/2026-12-02']").wait_for()

    def test_datenabrufe_zeigen_beispielmodus_am_handy(self):
        seite = self.persoenliche_handyseite()
        knopf = seite.locator("#stand-knopf")
        # Kurz sichtbar ist der Stand, dahinter stehen die Einzelheiten. Ohne echte Daten gibt es nichts abzurufen.
        self.assertRegex(knopf.inner_text().strip(), r"^(Stand|Veraltet)")
        self.assertFalse(seite.locator("#stand-neu").is_visible())
        self.assertTrue(knopf.get_attribute("aria-label").startswith("Abrufen und Datenstand: "))
        knopf.tap()
        self.assertTrue(seite.get_by_text("Abrufe sind erst mit echten Daten verfügbar.").is_visible())
        for aktion in ("Kalender abrufen", "MensaMax abrufen"):
            knopf = seite.get_by_role("button", name=aktion, exact=True)
            self.assertTrue(knopf.is_visible())
            self.assertTrue(knopf.is_disabled())
        self.pruefe_ohne_ueberlauf(seite, "Datenabrufe im Beispielmodus")

    def test_erklaerungen_stehen_hinter_dem_info_knopf(self):
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        knopf = seite.get_by_role("button", name="Hinweis anzeigen").first
        knopf.wait_for()
        self.assertEqual(knopf.get_attribute("aria-expanded"), "false")
        text = seite.locator(f"#{knopf.get_attribute('aria-controls')}")
        self.assertTrue(text.is_hidden())
        self.assertGreaterEqual(min(*[knopf.bounding_box()[k] for k in ("width", "height")]), HANDY_TIPP)
        knopf.tap()
        self.assertEqual(knopf.get_attribute("aria-expanded"), "true")
        self.assertTrue(text.is_visible())
        self.assertTrue(text.inner_text().strip())
        knopf.tap()
        self.assertTrue(text.is_hidden())
        self.pruefe_ohne_ueberlauf(seite, "Info-Knopf in den Einstellungen")

    def test_betriebsart_im_datenstand_steht_hinter_dem_info_knopf(self):
        seite = self.persoenliche_handyseite()
        seite.locator("#stand-knopf").tap()
        knopf = seite.get_by_role("button", name="Hinweis zum Datenstand anzeigen")
        self.assertEqual(knopf.get_attribute("aria-expanded"), "false")
        self.assertNotIn("Beispieldaten · Uhrzeit der Demo", seite.locator("#stand-liste").inner_text())
        knopf.tap()
        self.assertIn("Beispieldaten · Uhrzeit der Demo", seite.locator("#stand-liste").inner_text())

    def test_einstellungen_zeigen_nur_kurze_warnungen_statt_erklaertexte(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        seite.get_by_role("heading", name="Einstellungen", level=1).wait_for()
        text = seite.locator("main").inner_text()
        self.assertIn("Erinnerung am Vorabend", text)
        self.assertNotIn("Erinnerungen werden noch nicht verschickt", text)
        self.assertNotIn("Betreuung, Bringen, Abholen, Essen und Arbeitszeiten", text)
        self.assertNotIn("Kostet ein Essen mehr", text)  # Preisgrenze: Erklärung hinter dem „i“

    def test_datenabruf_trennt_kalender_und_mensamax(self):
        seite = self.persoenliche_handyseite()
        seite.locator("#stand-knopf").tap()
        kalender = seite.locator("#abruf-titel-kalender")
        mensa = seite.locator("#abruf-titel-mensa")
        self.assertTrue(kalender.is_visible())
        self.assertTrue(mensa.is_visible())
        self.assertLess(kalender.bounding_box()["y"], mensa.bounding_box()["y"])
        self.assertEqual(seite.locator(".abruf-block").count(), 2)

    def pruefe_wochenzeile(self, seite, name):
        """Der Wochentitel ist nie abgeschnitten, die Pfeile sind groß genug und der Kopf bleibt flach."""
        self.assertTrue(seite.locator(".handy-datumwahl").evaluate("b => b.scrollWidth <= b.clientWidth + 1"), name)
        for pfeil in ("Vorige Woche", "Nächste Woche"):
            box = seite.get_by_role("link", name=pfeil).bounding_box()
            self.assertGreaterEqual(min(box["width"], box["height"]), HANDY_TIPP, f"{name}: {pfeil}")
        self.pruefe_ohne_ueberlauf(seite, f"Handy-Woche {name}")
        self.assertLessEqual(seite.locator(".handy-kopf").bounding_box()["height"], 56, name)

    def wischen(self, seite, ziel, dx):
        """Waagerechtes Wischen mit dem Finger über ein Element (dx < 0: nach links)."""
        ziel.scroll_into_view_if_needed()
        box = ziel.bounding_box()
        x, y = box["x"] + box["width"] * (.75 if dx < 0 else .25), box["y"] + box["height"] * .5
        cdp = seite.context.new_cdp_session(seite)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        for i in range(1, 8):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x + i * dx / 7, "y": y}]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        cdp.detach()

    def pruefe_ansicht(self, seite, name):
        breite = seite.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")
        self.assertLessEqual(breite[0], breite[1], f"{name}: waagerechtes Scrollen")
        mindestens = HANDY_TIPP if seite.evaluate("innerWidth < 760 && document.body.matches('.persoenlicher-zugang')") else 44
        kuerzel = seite.locator("button.kuerzel")
        self.assertGreater(kuerzel.count(), 0)
        for i in range(kuerzel.count()):
            knopf = kuerzel.nth(i)
            box = knopf.bounding_box()
            self.assertGreaterEqual(box["width"], mindestens, f"{name}: Kürzel zu schmal")
            self.assertGreaterEqual(box["height"], mindestens, f"{name}: Kürzel zu niedrig")
            beschriftung = knopf.get_attribute("aria-label") or ""
            self.assertRegex(beschriftung, r"^(Mila|Jonas), .+: .+", f"{name}: Kürzel ohne Namen")
        self.pruefe_ohne_ueberlauf(seite, name)

    def breite_setzen(self, seite, breite, hoehe):
        """Ändert die Fenstergröße und wartet, bis der Browser Layout und Media-Query-Ereignisse verarbeitet und gezeichnet hat."""
        seite.set_viewport_size({"width": breite, "height": hoehe})
        seite.wait_for_function("b => window.innerWidth === b", arg=breite)
        seite.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")

    def warte_bis(self, seite, bedingung, beschreibung="Bedingung", sekunden=15):
        """Wartet begrenzt (nie endlos) auf eine Bedingung im Browser oder Test."""
        for _ in range(int(sekunden * 20)):
            if bedingung():
                return
            seite.wait_for_timeout(50)
        self.fail(f"Zeitüberschreitung: {beschreibung}")

    def pruefe_ohne_ueberlauf(self, seite, name):
        # Laufende Übergänge (z. B. nach dem Wischen gleitet der Inhalt herein) erst zu Ende laufen lassen; Endlosanimationen zählen nicht.
        seite.evaluate("() => Promise.all(document.getAnimations()"
                       ".filter(a => a.effect?.getComputedTiming().endTime !== Infinity).map(a => a.finished.catch(() => null)))")
        breite = seite.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")
        self.assertLessEqual(breite[0], breite[1], f"{name}: waagerechtes Scrollen")
        # Nichts ragt über den rechten Rand hinaus (abgeschnittene Inhalte).
        ueberstand = seite.evaluate(
            "() => [...document.querySelectorAll('main *')].filter(e => e.getBoundingClientRect().right > document.documentElement.clientWidth + 1).length"
        )
        self.assertEqual(ueberstand, 0, f"{name}: Inhalt ragt über den Rand")

    def tastatur_oeffnet_essen(self, seite, name):
        for _ in range(60):
            seite.keyboard.press("Tab")
            if seite.evaluate("() => document.activeElement.classList.contains('kuerzel')"):
                break
        else:
            self.fail(f"{name}: Kürzel per Tab nicht erreichbar")
        umriss = seite.evaluate("() => getComputedStyle(document.activeElement).outlineStyle")
        self.assertNotEqual(umriss, "none", f"{name}: Fokus nicht sichtbar")
        seite.keyboard.press("Enter")
        dialog = seite.locator("#essen-dialog")
        self.assertTrue(dialog.is_visible())
        self.assertIn("Status", dialog.inner_text())
        seite.keyboard.press("Escape")
        self.assertFalse(dialog.evaluate("(d) => d.open"))  # sofort geschlossen, am Handy gleitet das Fenster danach noch hinaus
        self.assertTrue(seite.evaluate("() => document.activeElement.classList.contains('kuerzel')"), f"{name}: Fokus nicht zurück")
        dialog.wait_for(state="hidden")

    def pruefe_kuerzel_in_datumszeile(self, seite, name):
        """Die Essenskürzel stehen in jeder Tageskarte in der Datumszeile; nur wenn sie dort nicht Platz haben (schmale Karte, viele
        Kinder), rutscht die Reihe vollständig unter das Datum (Skill-Review PR #10), nie darüber."""
        in_zeile = seite.evaluate(
            """() => [...document.querySelectorAll('.woche .tag-kopf')].map(k => {
                const d = k.querySelector('.tag-link').getBoundingClientRect();
                const r = k.querySelector('.kuerzel-reihe').getBoundingClientRect();
                const daneben = Math.abs((d.top + d.bottom) / 2 - (r.top + r.bottom) / 2) < d.height / 2 && r.height <= 46;
                return daneben || r.top >= d.bottom - 1;
            })"""
        )
        self.assertEqual(len(in_zeile), 7)
        self.assertTrue(all(in_zeile), f"{name}: Kürzel nicht in der Datumszeile")

    def foto(self, seite, datei):
        if FOTOS:
            Path(FOTOS).mkdir(parents=True, exist_ok=True)
            seite.screenshot(path=str(Path(FOTOS) / datei), full_page=True)

    def test_heute_und_woche_auf_handy_und_pc_hell_und_dunkel(self):
        for geraet, (breite, hoehe) in GROESSEN.items():
            for schema in ("light", "dark"):
                with self.subTest(geraet=geraet, schema=schema):
                    seite = self.seite(FAMILIE, breite, hoehe, schema)
                    self.pruefe_ansicht(seite, f"Heute {geraet} {schema}")
                    self.assertEqual(seite.get_by_role("link", name="Tag öffnen", exact=True).count(), 0)
                    for name, element in (("Datum", seite.get_by_label("Datum wählen")),
                                          ("Datenstand", seite.get_by_role("button", name="Datenstand", exact=False)),
                                          ("Profil", seite.get_by_role("link", name="Profil"))):
                        box = element.bounding_box()
                        self.assertGreaterEqual(box["width"], 44, f"{name} zu schmal")
                        self.assertGreaterEqual(box["height"], 44, f"{name} zu niedrig")
                    self.tastatur_oeffnet_essen(seite, f"Heute {geraet} {schema}")
                    self.foto(seite, f"heute-{geraet}-{schema}.png")
                    seite.get_by_role("link", name="Woche", exact=True).click()
                    seite.get_by_role("heading", name="Woche").wait_for()
                    self.pruefe_ansicht(seite, f"Woche {geraet} {schema}")
                    self.pruefe_kuerzel_in_datumszeile(seite, f"Woche {geraet} {schema}")
                    self.tastatur_oeffnet_essen(seite, f"Woche {geraet} {schema}")
                    self.foto(seite, f"woche-{geraet}-{schema}.png")
                    seite.get_by_role("link", name="Organisieren").click()
                    seite.get_by_role("heading", name="Mehrere Tage bestellen").wait_for()
                    self.pruefe_ohne_ueberlauf(seite, f"Essen {geraet} {schema}")

    def test_tag_mit_offener_abholung_aus_der_woche_finden(self):
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        seite.get_by_role("link", name="Woche", exact=True).click()
        seite.get_by_role("link", name="Donnerstag, 3. Dezember öffnen").click()
        seite.get_by_role("heading", name="Donnerstag").wait_for()
        text = seite.locator("main").inner_text()
        self.assertIn("Jonas · 14:30 · Abholung offen", text)
        self.assertIn("Jonas · Essen fehlt", text)
        self.pruefe_ansicht(seite, "Tag Donnerstag")
        self.foto(seite, "tag-donnerstag-eltern-handy.png")

    def test_vorlaeufige_hinweise_aus_veraltetem_kalender_in_woche_und_formular(self):
        # Um 08:00 sind die Kalender der Beispieldaten älter als der Grenzwert, also veraltet.
        self.planen_einrichten()
        bisher = self.zustand.jetzt_fest
        self.zustand.jetzt_fest = bisher.replace(hour=8, minute=0)
        self.addCleanup(setattr, self.zustand, "jetzt_fest", bisher)
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        seite.get_by_role("link", name="Woche", exact=True).click()
        karte = seite.locator(".woche li.tag").filter(has=seite.get_by_role("link", name="Donnerstag, 3. Dezember öffnen"))
        hinweis = karte.locator("li.hinweis").filter(has_text="Jonas · 14:30 · Abholung offen")
        self.assertIn("Vorläufig: Kalender veraltet", hinweis.inner_text())
        # Termine nennen auch in der kompakten Woche ihren Kalender und den veralteten Stand als Text.
        montag = seite.locator(".woche li.tag").filter(has=seite.get_by_role("link", name="Montag, 30. November öffnen"))
        termin = montag.locator(".timeline > li", has_text="Bibliothek")
        self.assertIn("Familienkalender", termin.inner_text())
        self.assertIn("Stand veraltet", termin.inner_text())
        self.pruefe_ansicht(seite, "Woche mit vorläufigem Hinweis")
        # Vorschlag aus einem Kindertermin: das vorausgefüllte Formular nennt den veralteten Stand.
        ansicht_oeffnen(seite, "#/tag/2026-12-01")
        seite.get_by_role("heading", name="Dienstag", exact=True).wait_for()
        # Nur der Hinweis der Tagesansicht (mit Aktion), nicht der kompakte aus der eben verlassenen Woche.
        kitazeit = seite.locator("li.hinweis", has_text="Termin während der Betreuungszeit").filter(
            has=seite.get_by_role("link", name="Ausnahme eintragen"))
        kitazeit.wait_for()
        self.assertIn("vorläufig: Familienkalender ist veraltet", kitazeit.inner_text())
        kitazeit.get_by_role("link", name="Ausnahme eintragen").click()
        seite.get_by_text("Aus dem Hinweis vorausgefüllt", exact=False).wait_for()
        self.assertEqual(seite.locator("#a-uhrzeit").input_value(), "10:00")
        warnung = seite.locator(".vorlaeufig-hinweis")
        self.assertTrue(warnung.is_visible())
        self.assertIn("Kalender ist veraltet", warnung.inner_text())
        self.pruefe_ohne_ueberlauf(seite, "Ausnahme aus vorläufigem Hinweis")

    def test_schema_auswahl_im_profil_ueberschreibt_system(self):
        seite = self.seite(FAMILIE, *GROESSEN["pc"], "light")
        hell = seite.evaluate("() => getComputedStyle(document.body).backgroundColor")
        seite.get_by_role("link", name="Profil").click()
        seite.get_by_role("heading", name="Darstellung").wait_for()
        seite.get_by_label("Dunkel", exact=True).check()
        dunkel = seite.evaluate("() => getComputedStyle(document.body).backgroundColor")
        self.assertNotEqual(hell, dunkel)
        seite.reload()
        seite.get_by_role("heading", name="Darstellung").wait_for()
        self.assertTrue(seite.get_by_label("Dunkel", exact=True).is_checked())
        self.pruefe_ohne_ueberlauf(seite, "Profil")

    def test_kuechentablet_bestellt_essen_aber_ohne_einstellungen(self):
        seite = self.seite(FAMILIE, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")  # Essen wie bei den Eltern (Entscheidung vom 07.12.2026)
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.locator("#tag-dialog")
        self.assertTrue(dialog.get_by_role("button", name="Bestellen", exact=True).is_enabled())
        dialog.get_by_role("button", name="Schließen").click()
        seite.get_by_role("link", name="Profil").click()
        seite.get_by_role("heading", name="Darstellung").wait_for()
        self.assertEqual(seite.get_by_role("heading", name="Einstellungen").count(), 0)
        self.assertEqual(seite.get_by_role("navigation", name="Profil").count(), 0)  # keine Reiter fürs Küchentablet
        for pfad in ("familie", "quellen", "einstellungen"):  # direkte Adressen zeigen nur den Zugang
            seite.goto(f"{self.basis}/#/profil/{pfad}")
            seite.get_by_role("heading", name="Darstellung").wait_for()
            self.assertEqual(seite.get_by_role("heading", name="Einstellungen").count(), 0)

    def test_unsicherer_stand_kurz_im_kopf_ohne_entwarnung(self):
        seite = self.seite(FAMILIE, *GROESSEN["pc"], "light")
        tagesablauf = seite.locator("section[aria-labelledby=ablauf-titel]")
        knopf = seite.get_by_role("button", name="Datenstand", exact=False)
        self.assertNotIn("veraltet", tagesablauf.inner_text())
        self.assertNotIn("Alles geregelt", tagesablauf.inner_text())
        self.assertIn("Stand unklar", knopf.get_attribute("aria-label"))
        self.assertEqual(knopf.inner_text().strip(), "Stand unklar")  # Warnsymbol und kurzer Text; Einzelheiten im Fenster
        knopf.hover()
        info = seite.locator("#stand-info")
        self.assertTrue(info.is_visible())
        self.assertIn("Omi + Opa: veraltet", info.inner_text())
        self.assertIn("1× Abruf fehlgeschlagen", info.inner_text())
        seite.mouse.move(5, 600)
        info.wait_for(state="hidden")
        seite.get_by_role("link", name="Vorheriger Tag").click()
        seite.get_by_role("heading", name="Sonntag", exact=True).wait_for()
        self.assertNotIn("Keine Betreuung und keine Termine", tagesablauf.inner_text())
        self.assertNotIn("Alles geregelt", tagesablauf.inner_text())
        self.assertIn("Datenstand ist unklar", tagesablauf.inner_text())
        morgen = seite.locator("section[aria-labelledby=morgen-titel]").inner_text()
        self.assertNotIn("Alles geregelt", morgen)
        seite.get_by_role("link", name="Woche", exact=True).click()
        seite.get_by_text("Datenstand teilweise unklar", exact=False).wait_for()
        self.assertNotIn("alles geregelt", seite.locator(".sub").inner_text())

    def test_datumsauswahl_fuer_tag_und_woche(self):
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        seite.get_by_label("Datum wählen").fill("2026-12-03")
        seite.get_by_role("heading", name="Donnerstag").wait_for()
        self.assertEqual(seite.evaluate("location.hash"), "#/tag/2026-12-03")
        seite.get_by_role("link", name="Woche", exact=True).click()
        seite.get_by_label("Woche wählen", exact=False).fill("2026-12-10")
        seite.locator(".datum-anzeige", has_text="07.12. bis 13.12.").wait_for()
        self.assertEqual(seite.evaluate("location.hash"), "#/woche/2026-12-10")

    def test_gemeinsames_datum_bleibt_zwischen_uebersicht_essen_und_ausnahmen(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.locator("header a[data-nav=organisieren]").click()
        seite.locator('#inhalt[data-route="#/organisieren/essen/2026-12-03"]').wait_for(state="attached")
        seite.get_by_role("link", name="Ausnahmen", exact=True).click()
        seite.locator('#inhalt[data-route="#/organisieren/ausnahmen/2026-12-03"]').wait_for(state="attached")
        # Neue Ausnahme beginnt am gewählten Tag, nicht an heute.
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-12-03")
        seite.get_by_role("link", name="Essen", exact=True).click()
        seite.locator('#inhalt[data-route="#/organisieren/essen/2026-12-03"]').wait_for(state="attached")
        seite.locator("header a[data-nav=uebersicht]").click()
        seite.locator('#inhalt[data-route="#/tag/2026-12-03"]').wait_for(state="attached")
        # Die Woche bleibt Woche, und die Übersicht von heute setzt das gemeinsame Datum zurück.
        seite.get_by_role("link", name="Woche", exact=True).click()
        seite.locator('#inhalt[data-route^="#/woche"]').wait_for(state="attached")
        # Zurück zu „Tag“ führt zum gewählten Tag, nicht zum Wochenmontag (Codex-Review PR #39).
        self.assertEqual(seite.get_by_role("link", name="Tag", exact=True).get_attribute("href"), "#/tag/2026-12-03")
        seite.locator("header a[data-nav=organisieren]").click()
        seite.locator('#inhalt[data-route^="#/organisieren/essen"]').wait_for(state="attached")
        seite.locator("header a[data-nav=uebersicht]").click()
        seite.locator('#inhalt[data-route^="#/woche"]').wait_for(state="attached")
        ansicht_oeffnen(seite, "#/heute")
        self.assertEqual(seite.locator("header a[data-nav=organisieren]").get_attribute("href"), "#/organisieren")
        self.assertEqual(seite.locator("header a[data-nav=uebersicht]").get_attribute("href"), "#/heute")

    def test_ausnahmen_adresse_mit_datum_und_neu(self):
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen/2026-12-03/neu")
        ausnahme_formular(seite)
        seite.locator("#a-datum").wait_for(state="attached")
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-12-03")

    def test_ausnahmen_am_handy_behalten_das_datum_in_der_adresse_auch_nach_neuladen(self):
        seite = self.persoenliche_handyseite()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen/2026-12-03")
        ausnahme_formular(seite)
        seite.locator("#a-art").wait_for()
        self.assertEqual(seite.get_by_role("link", name="Ausnahmen", exact=True).first.get_attribute("href"),
                         "#/organisieren/ausnahmen/2026-12-03")
        seite.reload()  # das gemeinsame Datum kommt dann nur noch aus der Adresse
        ausnahme_formular(seite)
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-12-03")
        self.assertEqual(seite.locator("header a[data-nav=organisieren], #handy-nav a[data-nav=essen]").first.get_attribute("href"),
                         "#/organisieren/essen/2026-12-03")

    def test_vorausgefuellte_ausnahme_setzt_das_gemeinsame_datum(self):
        seite = self.persoenliche_handyseite(breite=1366, hoehe=900)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=krank&kind=jonas&datum=2026-12-03")
        seite.get_by_role("heading", name="Ausnahme eintragen").wait_for()
        self.assertEqual(seite.locator("header a[data-nav=organisieren]").get_attribute("href"), "#/organisieren/essen/2026-12-03")
        self.assertEqual(seite.locator("header a[data-nav=uebersicht]").get_attribute("href"), "#/tag/2026-12-03")

    def test_woche_zeigt_den_zeitraum_im_datumsfeld_und_rechts_nur_offene_punkte(self):
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/woche/2026-12-03")
        anzeige = seite.locator(".datum-anzeige")
        anzeige.wait_for()
        self.assertEqual(anzeige.inner_text().split("\n"), ["KW 49", "30.11. bis 06.12."])
        self.assertEqual(seite.locator(".uebersicht-kopf h1").inner_text(), "Woche")
        # Das Feld bleibt bedienbar: Auswahl eines anderen Tages wechselt die Woche.
        seite.get_by_label("Woche wählen", exact=False).fill("2026-12-10")
        seite.locator(".datum-anzeige", has_text="07.12. bis 13.12.").wait_for()

    def test_wochenzeitraum_im_datumsfeld_ist_vollstaendig_lesbar_beschrieben_und_tippbar(self):
        # Codex-Review PR #39: nichts abgeschnitten (375 und 320 px), Zeitraum als Beschreibung des Felds, Tippen sichtbar.
        for breite in (375, 320):
            with self.subTest(breite=breite):
                seite = self.seite(ELTERN, breite, 800, "light")
                ansicht_oeffnen(seite, "#/woche/2026-11-25")
                anzeige = seite.locator(".datum-anzeige")
                anzeige.wait_for()
                self.assertEqual(anzeige.inner_text(), "KW 48\n23.11. bis 29.11.")
                masse = anzeige.evaluate("e => [e.scrollWidth, e.clientWidth, e.parentElement.getBoundingClientRect().width, e.getBoundingClientRect().width]")
                self.assertLessEqual(masse[0], masse[1], "Zeitraum abgeschnitten")
                self.assertLessEqual(masse[3], masse[2] + 0.5, "Zeitraum breiter als das Feld")
                self.pruefe_ohne_ueberlauf(seite, f"Woche {breite} px")
        feld = seite.get_by_label("Woche wählen", exact=False)
        beschreibung = feld.evaluate("e => document.getElementById(e.getAttribute('aria-describedby'))?.textContent")
        self.assertEqual(beschreibung, "KW 48 23.11. bis 29.11.")
        # Tippen zeigt das echte Feld statt des Zeitraums, ohne Kalenderfenster.
        feld.evaluate("e => { e.showPicker = undefined; }")
        feld.focus()
        seite.keyboard.press("Backspace")
        self.assertTrue(seite.locator(".datum-huelle.tippt").count() == 1)
        self.assertEqual(seite.locator(".datum-anzeige").evaluate("e => getComputedStyle(e).visibility"), "hidden")
        seite.evaluate("() => document.activeElement.blur()")
        self.assertEqual(seite.locator(".datum-huelle.tippt").count(), 0)

    def test_ganze_wochenkarte_oeffnet_den_tag_aber_essenssymbole_behalten_ihre_aktion(self):
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/woche/2026-12-03")
        karte = seite.locator("li.tag").nth(3)  # Donnerstag, 3. Dezember
        karte.wait_for()
        box = karte.bounding_box()
        # Klick auf eine freie Stelle unten rechts in der Karte öffnet den Tag.
        seite.mouse.click(box["x"] + box["width"] - 6, box["y"] + box["height"] - 6)
        seite.locator('#inhalt[data-route="#/tag/2026-12-03"]').wait_for(state="attached")
        # Ein Essenssymbol öffnet seinen eigenen Dialog, ohne den Tag zu öffnen.
        ansicht_oeffnen(seite, "#/woche/2026-12-03")
        seite.locator("li.tag").nth(3).locator("button.kuerzel").first.evaluate("e => e.click()")
        seite.locator("dialog[open]").wait_for()
        self.assertEqual(seite.evaluate("location.hash"), "#/woche/2026-12-03")

    def test_morgen_ohne_tag_oeffnen_und_kinder_zusammengefasst(self):
        seite = self.seite(FAMILIE, *GROESSEN["handy"], "light")
        morgen = seite.locator("section[aria-labelledby=morgen-titel]")
        # Kein Link zum Tag; vorausgefüllte Ausnahmen (Küchentablet plant wie Eltern) sind erlaubt.
        self.assertEqual(morgen.locator("a[href^='#/tag']").count(), 0)
        self.assertIn("Omi + Opa holt ab", morgen.inner_text())
        self.assertIn("Mila & Jonas", morgen.inner_text())

    def test_inhaltssprung_behaelt_woche_und_zeigt_neutralen_termin_mit_person(self):
        seite = self.seite(FAMILIE, *GROESSEN["handy"], "dark")
        seite.get_by_role("link", name="Woche", exact=True).click()
        donnerstag = seite.locator(".woche > li").nth(3)
        donnerstag.get_by_text("Privater Termin", exact=True).wait_for()
        self.assertIn("Mama", donnerstag.locator("li.termin").inner_text())
        sprunglink = seite.get_by_role("link", name="Zum Inhalt springen")
        sprunglink.focus()
        seite.keyboard.press("Enter")
        self.assertTrue(seite.evaluate("location.hash").startswith("#/woche"))
        self.assertEqual(seite.evaluate("document.activeElement.id"), "inhalt")
        self.assertTrue(seite.get_by_role("heading", name="Woche").is_visible())

    def test_einstellungen_im_profil_speichern(self):
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        self.addCleanup(lambda: setattr(self.zustand, "einstellungen", type(self.zustand.einstellungen)()))
        seite.get_by_role("link", name="Profil").click()
        seite.get_by_role("navigation", name="Profil").get_by_role("link", name="Einstellungen").click()
        seite.get_by_role("group", name="Fristen fürs Mittagessen").wait_for()  # Einstellungen in Gruppen
        # Beispielbetrieb: keine Automatik-Karte und kein Rest wie der Text „null“ (Review PR #29)
        self.assertEqual(seite.locator("#automatik").count(), 0)
        self.assertNotIn("null", seite.locator("main").inner_text())
        feld = seite.get_by_label("Kalender zu alt nach (Minuten)")
        seite.wait_for_function("() => document.getElementById('e-kalender').value === '15'")
        feld.fill("60")
        seite.get_by_role("button", name="Speichern").click()
        seite.get_by_text("Gespeichert.", exact=True).wait_for()
        self.assertEqual(self.zustand.einstellungen.kalender_max_alter_minuten, 60)
        feld.fill("0")
        seite.get_by_role("button", name="Speichern").click()
        seite.get_by_text("zwischen 1 und 1440", exact=False).wait_for()
        self.assertEqual(self.zustand.einstellungen.kalender_max_alter_minuten, 60)

    def test_eltern_code_im_profil_aendern(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        z = self.zustand
        vorher = (z.datenordner, z.iterationen, dict(z.pruefer), dict(z.gespeichert))

        def zuruecksetzen():
            z.datenordner, z.iterationen = vorher[0], vorher[1]
            z.pruefer, z.gespeichert = vorher[2], vorher[3]
        self.addCleanup(zuruecksetzen)

        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        seite.get_by_role("link", name="Profil").click()
        seite.get_by_text("kein Speicherort", exact=False).wait_for()
        self.assertFalse(seite.get_by_label("Bisheriger Code").is_visible())

        z.datenordner, z.iterationen = Path(ordner.name), 1000
        seite.reload()
        # Folgen des Änderns stehen sichtbar beim Formular, nicht hinter einem „i“.
        seite.get_by_text("Nach dem Ändern werden andere Geräte", exact=False).wait_for()
        seite.get_by_label("Bisheriger Code").fill(CODES[ELTERN])
        seite.get_by_label("Neuer Code (mindestens 8 Zeichen)").fill("ui-neuer-code-01")
        seite.get_by_label("Neuen Code wiederholen").fill("ui-anderer-code")
        seite.get_by_role("button", name="Code ändern").click()
        seite.get_by_text("stimmen nicht überein", exact=False).wait_for()
        seite.get_by_label("Neuen Code wiederholen").fill("ui-neuer-code-01")
        seite.get_by_role("button", name="Code ändern").click()
        seite.get_by_text("Andere Geräte mit Eltern-Zugang sind abgemeldet", exact=False).wait_for()
        self.assertEqual(seite.get_by_label("Bisheriger Code").input_value(), "")
        self.assertTrue((Path(ordner.name) / zugang.DATEI).exists())
        self.pruefe_ohne_ueberlauf(seite, "Profil Code")

    def planen_einrichten(self):
        """Gibt dem Testserver einen eigenen Datenordner mit SQLite-Speicher (nach dem Test zurückgesetzt)."""
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        z = self.zustand
        vorher = (z.speicher, z.daten)

        def zuruecksetzen():
            z.speicher, z.daten = vorher
        self.addCleanup(zuruecksetzen)
        self.addCleanup(anfragen_abwarten, self.server)  # zuerst: Der Server gehört der ganzen Klasse und liest sonst noch im gelöschten Ordner
        z.speicher = speicher.Speicher(ordner.name, daten.roh_laden())
        z.daten = z.speicher.daten()

    def test_ausnahme_mit_vorschau_eintragen_und_in_der_woche_sehen(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        seite.get_by_role("link", name="Organisieren").click()
        seite.get_by_role("link", name="Ausnahmen", exact=True).click()
        ausnahme_formular(seite)
        self.pruefe_ohne_ueberlauf(seite, "Planen Handy")
        seite.get_by_label("Was ist los?").select_option("krank")
        ausnahme_kinder_waehlen(seite, "jonas")
        ausnahme_tage_waehlen(seite, "2026-12-03")
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.assertEqual(speichern.count(), 0, "Speichern erst nach der Vorschau")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        vorschau = seite.locator(".vorschau-box")
        vorschau.get_by_text("Jonas: Bleibt zuhause").wait_for()
        self.assertIn("Erledigt: Jonas · 14:30 · Abholung offen", vorschau.inner_text())
        self.foto(seite, "planen-vorschau-handy.png")
        speichern.click()
        seite.get_by_text("Gespeichert.", exact=False).first.wait_for()
        self.assertEqual(seite.locator("ul.ausnahmen > li", has_text="Do 3.12.").filter(has_text="Bleibt zuhause").count(), 1)
        ansicht_oeffnen(seite, "#/woche/2026-11-30")
        donnerstag = seite.locator(".woche > li").nth(3)
        donnerstag.get_by_text("Bleibt zuhause").wait_for()
        self.assertNotIn("Abholung offen", donnerstag.inner_text())

    def test_wochenrhythmus_mit_arbeitszeit_im_browser_speichern(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "dark")
        seite.get_by_role("link", name="Organisieren").click()
        # Der Wochenrhythmus ist kein Reiter von Organisieren mehr, sondern eine Seite unter Profil → Einstellungen.
        self.assertEqual(seite.get_by_role("link", name="Wochenrhythmus", exact=True).count(), 0)
        seite.get_by_role("link", name="Profil").first.click()
        seite.get_by_role("link", name="Einstellungen", exact=True).click()
        seite.get_by_role("link", name="Wochenrhythmus", exact=False).click()
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        self.assertIn("#/profil/einstellungen/wochenrhythmus", seite.url)
        seite.get_by_label("Gilt ab").fill("2026-12-07")
        seite.get_by_role("button", name="Donnerstag bearbeiten").click()
        seite.locator("#r-mama-bis").fill("16:00")
        seite.get_by_role("button", name="Woche speichern").click()
        seite.get_by_text("Gespeichert. Gilt ab 7.12.", exact=False).wait_for()
        self.pruefe_ohne_ueberlauf(seite, "Planen PC")
        self.foto(seite, "planen-pc-dark.png")
        ansicht_oeffnen(seite, "#/tag/2026-12-10")
        seite.get_by_role("heading", name="Donnerstag").wait_for()
        self.assertIn("Mama arbeitet 08:00–16:00 (Wochenrhythmus)", seite.locator("main").inner_text())

    def test_wochenrhythmus_und_profil_am_handy(self):
        seite = self.persoenliche_handyseite(breite=360, hoehe=740)
        # Profil: kompakter Kopf (nur Titel, keine Unterzeile), Reiter wie bei Organisieren.
        seite.locator("#handy-nav").get_by_role("link", name="Profil").tap()
        seite.get_by_role("heading", name="Profil", exact=True, level=1).wait_for()
        self.assertEqual(seite.locator(".view-head").count(), 0)
        self.assertEqual(seite.get_by_text("Dein Zugang und die Darstellung auf diesem Gerät").count(), 0)
        seite.get_by_role("link", name="Einstellungen", exact=True).tap()
        seite.get_by_role("link", name="Wochenrhythmus", exact=False).tap()
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True, level=1).wait_for()
        self.assertEqual(seite.locator("#handy-nav").get_by_role("link", name="Profil").get_attribute("aria-current"), "page")
        # Wunsch des Nutzers vom 07.12.2026: zuerst die ganze Woche, ein Tipp öffnet den Tag (statt einer Mo–So-Leiste).
        woche = seite.get_by_role("list", name="Tage der Woche")
        self.assertEqual(woche.get_by_role("listitem").count(), 7)
        self.assertIn("Mila + Jonas 7:45–14:30", woche.get_by_role("listitem").first.inner_text())
        montag = woche.get_by_role("listitem").first.inner_text()
        self.assertIn("Mama 8:00–14:00\narbeitet", montag)  # Arbeitszeiten in derselben Form wie die Kita-Zeiten
        self.assertIn("Papa 8:00–15:00\narbeitet", montag)
        self.assertEqual(seite.locator("main input.zeitfeld").count(), 0)
        speichern = seite.get_by_role("button", name="Woche speichern")
        nav = seite.locator("#handy-nav").bounding_box()
        self.assertLessEqual(speichern.bounding_box()["y"] + speichern.bounding_box()["height"], nav["y"] + 1)
        seite.get_by_role("button", name="Dienstag bearbeiten").tap()
        titel = seite.get_by_role("heading", name="Dienstag", exact=True)
        titel.wait_for()
        self.assertEqual(seite.evaluate("document.activeElement.id"), "rhythmus-tagtitel")
        seite.locator("#r-mila-abholen").fill("16:15")
        seite.locator("#r-mila-abholen").dispatch_event("change")
        # Pfeile wechseln den Tag, am Rand der Woche ist Schluss; Eingaben anderer Tage bleiben im Entwurf.
        seite.get_by_role("button", name="Nächster Wochentag").tap()
        seite.get_by_role("heading", name="Mittwoch", exact=True).wait_for()
        seite.get_by_role("button", name="Vorheriger Wochentag").tap()
        titel.wait_for()
        self.assertEqual(seite.locator("#r-mila-abholen").input_value(), "16:15")
        seite.get_by_role("button", name="Vorheriger Wochentag").click()
        seite.get_by_role("heading", name="Montag", exact=True).wait_for()
        self.assertTrue(seite.get_by_role("button", name="Vorheriger Wochentag").is_disabled())
        # Wischen wechselt ebenfalls den Tag (wie in der Übersicht); der Titel leuchtet auf.
        flaeche = seite.locator(".rhythmus-tag")
        self.wischgeste(seite, flaeche, -150)
        seite.get_by_role("heading", name="Dienstag", exact=True).wait_for()
        self.wischgeste(seite, flaeche, 150)
        seite.get_by_role("heading", name="Montag", exact=True).wait_for()
        cdp = self.wischgeste(seite, flaeche, 200, loslassen=False)  # vor Montag gibt es nichts: gebremst, federt zurück
        self.warte_bis(seite, lambda: flaeche.evaluate("e => parseFloat(e.style.translate) || 0") == 40, "gebremst am Wochenanfang")
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        seite.wait_for_timeout(300)
        self.assertEqual(seite.locator(".rhythmus-tagtitel").inner_text(), "Montag")
        self.assertIn("#/profil/einstellungen/wochenrhythmus", seite.url)  # die Adresse bleibt, der Entwurf auch
        # Zurück zur Woche: Der geänderte Tag ist markiert und zeigt die neue Zeit; der Fokus steht auf seiner Zeile.
        # Nach den Touch-Gesten über die DevTools erzeugt ein weiteres Tippen dort keinen Klick mehr: Maus statt Tippen.
        seite.get_by_role("button", name="Woche", exact=True).click()
        dienstag = seite.get_by_role("button", name="Dienstag bearbeiten (geändert, nicht gespeichert)")
        dienstag.wait_for()
        self.assertIn("Mila 7:45–16:15", dienstag.inner_text())
        self.assertIn("Geändert", dienstag.inner_text())
        self.assertEqual(seite.get_by_text("Geändert", exact=True).count(), 1)
        self.assertEqual(seite.evaluate("document.activeElement.dataset.tag"), "mo")  # zuletzt geöffneter Tag
        seite.set_viewport_size({"width": 320, "height": 640})
        for zeile in seite.locator(".rhythmus-wochentag").all():
            self.assertGreaterEqual(zeile.bounding_box()["height"], 36)  # `touch` am Handy (DESIGN.md); die Schrift unter Windows ist niedriger
        self.pruefe_ohne_ueberlauf(seite, "Wochenrhythmus am Handy")
        speichern.click()
        seite.get_by_text("Gespeichert. Gilt ab", exact=False).wait_for()
        self.assertEqual(seite.get_by_text("Geändert", exact=True).count(), 0)
        self.assertIn("Mila 7:45–16:15", seite.get_by_role("button", name="Dienstag bearbeiten").inner_text())

    def test_handy_essensfenster_listet_nur_kinder_mit_essen(self):
        # Codex-Review PR #42: Auch das Essensfenster des Tages blendet ein Kind ohne Essen über MensaMax aus.
        def ohne_essen(roh):
            next(k for k in roh["kinder"] if k["id"] == "jonas")["essen"] = False
        seite = self.persoenliche_handyseite(breite=360, hoehe=740, roh_aendern=ohne_essen)
        ansicht_oeffnen(seite, "#/woche/2026-11-30")
        donnerstag = seite.locator(".kuerzel-mini[data-datum='2026-12-03']")
        donnerstag.wait_for()
        self.assertEqual(donnerstag.locator(".marke").count(), 1)
        donnerstag.tap()
        fenster = seite.get_by_role("dialog", name="Essen · Donnerstag, 3. Dezember")
        fenster.wait_for()
        self.assertEqual(fenster.locator(".essen-tag-liste > li").count(), 1)
        self.assertIn("Mila", fenster.inner_text())
        self.assertNotIn("Jonas", fenster.inner_text())

    def test_wochenrhythmus_wischen_uebernimmt_die_offene_zeiteingabe(self):
        # Codex-Review PR #41: Wer eine Uhrzeit tippt und direkt auf dem fokussierten Feld wischt, verliert die Eingabe nicht.
        seite = self.persoenliche_handyseite(breite=360, hoehe=740)
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("button", name="Montag bearbeiten").tap()
        seite.get_by_role("heading", name="Montag", exact=True).wait_for()
        feld = seite.locator("#r-mila-abholen")
        feld.focus()
        feld.fill("1730")  # ohne Fokusverlust: kein „change“
        flaeche = seite.locator(".rhythmus-tag")
        self.wischgeste(seite, flaeche, -150)
        seite.get_by_role("heading", name="Dienstag", exact=True).wait_for()
        self.wischgeste(seite, flaeche, 150)
        seite.get_by_role("heading", name="Montag", exact=True).wait_for()
        self.assertEqual(seite.locator("#r-mila-abholen").input_value(), "17:30")

    def test_wochenrhythmus_wischen_mit_offener_arbeitszeit_aendert_nur_den_eigenen_tag(self):
        # Codex-Review PR #41 (Runde 2): Die offene Eingabe gehört zum Tag, auf dem sie getippt wurde, nicht zum Zieltag des Wischens.
        seite = self.persoenliche_handyseite(breite=360, hoehe=740)
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("button", name="Montag bearbeiten").tap()
        seite.get_by_role("heading", name="Montag", exact=True).wait_for()
        feld = seite.locator("#r-mama-bis")
        self.assertNotEqual(feld.input_value(), "15:30")
        feld.focus()
        feld.fill("1530")  # ohne Fokusverlust: kein „change“
        seite.evaluate("window.scrollTo(0, 0)")  # das Feld bleibt fokussiert; die Wischfläche liegt wieder im Bild
        flaeche = seite.locator(".rhythmus-tag")
        self.wischgeste(seite, flaeche, -150)
        seite.get_by_role("heading", name="Dienstag", exact=True).wait_for()
        self.assertNotEqual(seite.locator("#r-mama-bis").input_value(), "15:30")  # Dienstag bleibt, wie er war
        self.wischgeste(seite, flaeche, 150)
        seite.get_by_role("heading", name="Montag", exact=True).wait_for()
        self.assertEqual(seite.locator("#r-mama-bis").input_value(), "15:30")

    def test_wochenrhythmus_tageswechsel_per_tastatur_behaelt_den_fokus(self):
        # Codex-Review PR #30: Enter auf dem Pfeil blättert weiter; am Wochenrand landet der Fokus auf dem Titel.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("button", name="Freitag bearbeiten").click()
        seite.get_by_role("button", name="Nächster Wochentag").focus()
        seite.keyboard.press("Enter")
        seite.get_by_role("heading", name="Samstag", exact=True).wait_for()
        self.assertEqual(seite.evaluate("document.activeElement.getAttribute('aria-label')"), "Nächster Wochentag")
        seite.keyboard.press("Enter")
        seite.get_by_role("heading", name="Sonntag", exact=True).wait_for()
        self.assertEqual(seite.evaluate("document.activeElement.id"), "rhythmus-tagtitel")

    def test_wochenrhythmus_waehrend_des_speicherns_kein_tageswechsel(self):
        # Codex-Review PR #30: Während des Speicherns zeichnet weder Wischen noch ein Pfeil neue, freie Felder.
        seite = self.persoenliche_handyseite(breite=360, hoehe=740)
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("button", name="Dienstag bearbeiten").click()
        seite.locator("#r-mila-abholen").fill("16:15")
        seite.locator("#r-mila-abholen").dispatch_event("change")
        angehalten = []
        seite.route("**/api/wochenrhythmus", lambda route: angehalten.append(route))
        seite.get_by_role("button", name="Woche speichern").click()
        self.warte_bis(seite, lambda: bool(angehalten), "Speicheranfrage unterwegs")
        self.wischgeste(seite, seite.locator(".rhythmus-tag"), -150)
        seite.wait_for_timeout(300)
        self.assertEqual(seite.locator(".rhythmus-tagtitel").inner_text(), "Dienstag")
        self.assertTrue(seite.locator("#r-mila-abholen").is_disabled())
        self.assertTrue(seite.get_by_role("button", name="Nächster Wochentag").is_disabled())
        angehalten[0].continue_()
        seite.get_by_text("Gespeichert. Gilt ab", exact=False).wait_for()

    def im_fenster(self, seite, locator):
        box = locator.bounding_box()
        hoehe = seite.viewport_size["height"]
        nav = seite.locator("#handy-nav").bounding_box()
        unten = min(hoehe, seite.locator(".rhythmus-speichern").bounding_box()["y"], nav["y"] if nav else hoehe)
        # Bruchteile eines Pixels zählen nicht: Edge unter Windows setzt einen oben ausgerichteten Kopf auf y = -0,5
        # (Windows-Lauf vom 07.12.2026); sichtbar ist er trotzdem.
        return box["y"] >= -1 and box["y"] + box["height"] <= unten + 1

    def sichtbar_pruefen(self, seite, locator, name):
        """Prüft, dass das Element im sichtbaren Bereich steht; sonst nennt die Meldung die Lage für die Fehlersuche."""
        if self.im_fenster(seite, locator):
            return
        lage = seite.evaluate("""() => ({scrollY: window.scrollY, innerHeight: window.innerHeight,
            vv: window.visualViewport && [visualViewport.offsetTop, visualViewport.height],
            hoehe: document.documentElement.scrollHeight})""")
        self.fail(f"{name} nicht sichtbar: Element {locator.bounding_box()}, Speichern "
                  f"{seite.locator('.rhythmus-speichern').bounding_box()}, Navigation {seite.locator('#handy-nav').bounding_box()}, {lage}")

    def test_wochenrhythmus_fehler_oeffnet_den_betroffenen_tag(self):
        # Review PR #30: Ein weit unten geöffneter Tag beginnt oben; bei einem Fehler steht das Feld sichtbar und hat den Fokus.
        seite = self.persoenliche_handyseite(breite=360, hoehe=640)
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        freitag = seite.get_by_role("button", name="Freitag bearbeiten")
        freitag.scroll_into_view_if_needed()
        freitag.click()
        seite.get_by_role("heading", name="Freitag", exact=True).wait_for()
        self.sichtbar_pruefen(seite, seite.locator(".rhythmus-tagkopf"), "Tageskopf")
        seite.get_by_role("button", name="Woche", exact=True).click()
        seite.get_by_role("button", name="Montag bearbeiten").click()
        seite.locator("#r-mila-bringen").fill("")
        seite.locator("#r-mila-bringen").dispatch_event("change")
        seite.locator("#r-papa-bis").fill("")
        seite.locator("#r-papa-bis").dispatch_event("change")
        seite.get_by_role("button", name="Woche", exact=True).click()
        seite.get_by_role("button", name="Sonntag bearbeiten").scroll_into_view_if_needed()
        seite.get_by_role("button", name="Woche speichern").click()
        seite.get_by_role("heading", name="Montag", exact=True).wait_for()
        self.assertIn("Mila, Mo: Bitte Bring- und Abholzeit angeben.", seite.locator(".rhythmus .form-meldung").inner_text())
        self.assertEqual(seite.evaluate("document.activeElement.id"), "r-mila-bringen")
        self.sichtbar_pruefen(seite, seite.locator("#r-mila-bringen"), "Bringzeit")
        # Zweiter Fehler am selben Tag (Tag schon offen): auch dieses Feld kommt in den sichtbaren Bereich.
        seite.locator("#r-mila-bringen").fill("07:45")
        seite.locator("#r-mila-bringen").dispatch_event("change")
        seite.evaluate("window.scrollTo(0, 0)")
        seite.get_by_role("button", name="Woche speichern").click()
        self.warte_bis(seite, lambda: "Arbeitszeit Papa, Mo" in seite.locator(".rhythmus .form-meldung").inner_text(), "Fehler Arbeitszeit")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "r-papa-bis")
        self.sichtbar_pruefen(seite, seite.locator("#r-papa-bis"), "Arbeitsende")

    def test_wochenrhythmus_uhrzeitfeld_versteht_direkteingabe_und_kopieren(self):
        # Paket 7: Direkteingabe statt Browser-Zeitfeld, Werte übernehmen, Werktage übertragen, sinnvolle Werte für neue Kita-Tage.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        seite.get_by_role("button", name="Montag bearbeiten").click()
        feld = seite.locator("#r-mila-abholen")
        self.assertEqual(feld.get_attribute("type"), "text")
        self.assertGreater(seite.locator("datalist#zeit-raster option").count(), 40)
        # Eingaben werden zur Uhrzeit; Unsinn springt zurück und sagt warum.
        for eingabe, erwartet in (("1615", "16:15"), ("8", "08:00"), ("7.45", "07:45")):
            feld.fill(eingabe)
            feld.dispatch_event("change")
            self.assertEqual(feld.input_value(), erwartet)
        feld.fill("25:99")
        feld.dispatch_event("change")
        self.assertEqual(feld.input_value(), "07:45")
        self.assertIn("Uhrzeit", seite.locator(".rhythmus .zeit-fehler").inner_text())
        self.assertEqual(feld.get_attribute("aria-invalid"), "true")
        feld.fill("16:15")
        feld.dispatch_event("change")
        self.assertEqual(seite.locator(".rhythmus .zeit-fehler").count(), 0)
        self.assertIsNone(feld.get_attribute("aria-invalid"))
        # Montag auf gewählte Tage übertragen; gespeichert ist noch nichts.
        seite.get_by_role("button", name="Übertragen …").click()
        self.assertTrue(seite.get_by_role("button", name="Übertragen", exact=True).is_disabled())  # erst Tage wählen
        seite.get_by_role("group", name="Montag übertragen auf").get_by_label("Dienstag").check()
        seite.get_by_role("group", name="Montag übertragen auf").get_by_label("Freitag").check()
        seite.get_by_role("button", name="Übertragen", exact=True).click()
        seite.get_by_text("gilt jetzt auch für Dienstag, Freitag", exact=False).wait_for()
        seite.get_by_role("button", name="Woche", exact=True).click()
        seite.get_by_role("button", name="Freitag bearbeiten").click()
        self.assertEqual(seite.locator("#r-mila-abholen").input_value(), "16:15")
        # Ein neuer Kita-Tag übernimmt die Werte des Tages davor statt fester Zeiten.
        seite.get_by_role("button", name="Woche", exact=True).click()
        seite.get_by_role("button", name="Samstag bearbeiten").click()
        seite.get_by_label("Betreuung", exact=True).first.check()
        self.assertEqual(seite.locator("#r-mila-abholen").input_value(), "16:15")
        # „Dieser Tag wie …“: Sonntag wie Montag (Kinder und Arbeitszeiten in einem Schritt).
        seite.get_by_role("button", name="Woche", exact=True).click()
        seite.get_by_role("button", name="Sonntag bearbeiten").click()
        self.foto(seite, "wochenrhythmus-tag.png")
        seite.locator("#r-tag-wie").select_option("mo")
        self.assertEqual(seite.locator("#r-mila-abholen").input_value(), "16:15")
        self.assertEqual(seite.locator("#r-mama-bis").input_value(), "14:00")
        seite.get_by_text("Sonntag gilt jetzt wie Montag", exact=False).wait_for()
        # „Wie Mila“ beim anderen Kind übernimmt den ganzen Tag dieses Kindes.
        seite.locator("#r-jonas-abholen").fill("14:00")
        seite.locator("#r-jonas-abholen").dispatch_event("change")
        seite.get_by_role("button", name="Wie Mila", exact=True).click()
        self.assertEqual(seite.locator("#r-jonas-abholen").input_value(), "16:15")
        seite.get_by_role("button", name="Woche speichern").click()
        seite.get_by_text("Gespeichert. Gilt ab", exact=False).wait_for()

    def test_alle_uhrzeitfelder_sind_dasselbe_textfeld(self):
        # Wunsch des Nutzers vom 09.12.2026: Einstellungen, Umplanen und Ausnahmen nutzen dasselbe Feld wie der Wochenrhythmus.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        # Erst wenn die gespeicherten Werte da sind: Sonst überschreibt die Antwort des Servers die Eingabe (zufälliger Fehler in der CI).
        seite.locator("form.einstellungen-gruppen:not([aria-busy])").wait_for()
        for name in ("erinnerung_vortag", "bestellen_bis", "abbestellen_bis"):
            feld = seite.locator(f"[name={name}]")
            self.assertEqual((feld.get_attribute("type"), feld.get_attribute("inputmode"), feld.get_attribute("list")),
                             ("text", "numeric", "zeit-raster"))
        seite.get_by_label("Bestellen: bis Uhrzeit", exact=True).fill("730")
        seite.get_by_label("Bestellen: bis Uhrzeit", exact=True).dispatch_event("change")
        self.assertEqual(seite.get_by_label("Bestellen: bis Uhrzeit", exact=True).input_value(), "07:30")
        seite.get_by_label("Abbestellen: bis Uhrzeit", exact=True).fill("abc")
        seite.get_by_label("Abbestellen: bis Uhrzeit", exact=True).dispatch_event("change")
        self.assertEqual(seite.get_by_label("Abbestellen: bis Uhrzeit", exact=True).input_value(), "")
        self.assertIn("Uhrzeit", seite.locator(".zeit-fehler").inner_text())
        self.assertEqual(seite.locator("input[type=time]").count(), 0)
        # Ausnahmen: später bringen mit Uhrzeit, ohne Browser-Zeitfeld; „815“ wird beim Vorschauen als 08:15 gesendet.
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.get_by_label("Was ist los?").select_option("spaeter_bringen")
        feld = seite.get_by_label("Betreuung ab")
        self.assertEqual(feld.get_attribute("class"), "zeitfeld")
        feld.fill("815")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.locator("#ausnahme-vorschau-titel").wait_for()
        self.assertEqual(feld.input_value(), "08:15")
        self.assertEqual(seite.locator(".zeit-fehler").count(), 0)
        self.assertEqual(seite.locator("input[type=time]").count(), 0)

    def test_alte_rhythmus_adresse_leitet_um(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        seite.evaluate("location.hash = '#/organisieren/rhythmus'")
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        self.assertTrue(seite.url.endswith("#/profil/einstellungen/wochenrhythmus"))
        self.assertEqual(seite.get_by_role("link", name="Profil").first.get_attribute("aria-current"), "page")

    def test_kindertermin_oeffnet_vorausgefuellte_ausnahme(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-01")
        hinweis = seite.locator(".hinweis", has_text="Termin während der Betreuungszeit")
        hinweis.wait_for()
        self.assertIn("Kinderarzt (Vorsorge, erfunden)", hinweis.inner_text())
        hinweis.get_by_role("link", name="Ausnahme eintragen").click()
        seite.get_by_text("Aus dem Hinweis vorausgefüllt", exact=False).wait_for()
        self.assertEqual(seite.get_by_label("Was ist los?").input_value(), "frueher_abholen")
        self.assertEqual(ausnahme_kinder(seite), "jonas")
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-12-01")
        self.assertEqual(seite.locator("#a-uhrzeit").input_value(), "10:00")
        optionen = seite.get_by_label("Was ist los?").locator("option").all_inner_texts()
        self.assertNotIn("Länger arbeiten", optionen)
        self.pruefe_ohne_ueberlauf(seite, "Planen vorausgefüllt")

    def test_wer_uebernimmt_aus_offener_abholung(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        hinweis = seite.locator(".hinweis", has_text="Abholung offen")
        hinweis.get_by_role("link", name="Wer übernimmt?").click()
        dialog = seite.locator("#wer-dialog")
        dialog.get_by_role("heading", name="Wer holt Jonas ab?").wait_for()
        dialog.get_by_text("Papa", exact=True).click()
        dialog.get_by_role("button", name="Weiter zur Vorschau").click()
        dialog.get_by_text("Erledigt: Jonas · 14:30 · Abholung offen").wait_for()
        self.assertIn("Kalender Papa: „Jonas abholen 14:30“", dialog.inner_text())
        dialog.get_by_role("button", name="Speichern", exact=True).click()
        dialog.wait_for(state="hidden")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("heading", name="Donnerstag").wait_for()
        self.assertNotIn("Abholung offen", seite.locator("main").inner_text())
        self.assertIn("Papa holt ab", seite.locator("main").inner_text())

    def test_navigation_springt_nicht_wenn_datenstand_wechselt(self):
        for breite, hoehe in (GROESSEN["pc"], GROESSEN["handy"]):
            with self.subTest(breite=breite):
                seite = self.seite(ELTERN, breite, hoehe, "light")
                knopf = seite.get_by_role("button", name="Datenstand", exact=False)
                self.assertIn("Stand unklar", knopf.get_attribute("aria-label"))
                heute = seite.get_by_role("link", name="Organisieren").bounding_box()
                profil = seite.get_by_role("link", name="Profil").bounding_box()
                seite.get_by_role("link", name="Profil").click()
                seite.get_by_role("heading", name="Darstellung").wait_for()
                self.assertFalse(knopf.is_visible())
                self.assertEqual(seite.get_by_role("link", name="Organisieren").bounding_box(), heute)
                self.assertEqual(seite.get_by_role("link", name="Profil").bounding_box(), profil)

    def test_tag_bearbeiten_und_termin_umplanen(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/woche/2026-11-30")
        seite.get_by_role("button", name="Donnerstag, 3. Dezember bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        dialog.wait_for()
        self.assertIn("Wer übernimmt?", dialog.inner_text())
        self.assertEqual(dialog.get_by_role("link", name="Bleibt zuhause").count(), 1)  # das Kind wählt man im Formular
        self.pruefe_ohne_ueberlauf(seite, "Tag bearbeiten Handy")
        self.foto(seite, "tag-bearbeiten-handy.png")
        dialog.get_by_role("button", name="Aktionen für Zahnarzt Praxis Beispiel").click()
        self.assertIn("In Google anzeigen", dialog.get_by_role("menu").inner_text())
        dialog.get_by_role("menuitem", name="Umplanen …").click()
        umplanen = seite.get_by_role("dialog", name="Umplanen: Zahnarzt Praxis Beispiel")
        umplanen.get_by_label("Beginn").fill("15:00")
        umplanen.get_by_label("Ende").fill("16:00")
        self.assertIn("Dauer: 1 h 00 min", umplanen.inner_text())
        umplanen.get_by_role("button", name="Vorschau anzeigen").click()
        umplanen.get_by_text("Erledigt: Jonas · 14:30 · Abholung offen").wait_for()
        umplanen.get_by_role("button", name="Speichern").click()
        fertig = seite.locator("#termin-dialog")
        fertig.get_by_text("✓ Gespeichert. Neuer Zeitpunkt: Donnerstag, 3. Dezember, 15:00–16:00").wait_for()
        dialog.wait_for(state="hidden")
        fertig.get_by_role("button", name="Fertig").click()
        fertig.wait_for(state="hidden")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("heading", name="Donnerstag").wait_for()
        self.assertNotIn("Abholung offen", seite.locator("main").inner_text())

    def test_umschalter_tag_und_woche(self):
        seite = self.seite(FAMILIE, *GROESSEN["pc"], "light")
        seite.get_by_role("link", name="Woche", exact=True).click()
        seite.get_by_role("heading", name="Woche").wait_for()
        self.assertEqual(seite.get_by_role("link", name="Woche", exact=True).get_attribute("aria-current"), "page")
        seite.get_by_role("link", name="Tag", exact=True).click()
        seite.get_by_role("heading", name="Heute").wait_for()
        self.assertEqual(seite.get_by_role("link", name="Übersicht").get_attribute("aria-current"), "page")

    def test_datumszeile_springt_nicht_und_heute_erscheint_nur_bei_bedarf(self):
        seite = self.seite(FAMILIE, *GROESSEN["pc"], "light")
        heute = seite.get_by_role("link", name="Heute", exact=True)
        self.assertEqual(heute.count(), 0)  # nur zu sehen, wenn ein anderer Tag gezeigt wird
        vorher = seite.get_by_role("link", name="Vorheriger Tag").bounding_box()
        seite.get_by_role("link", name="Nächster Tag").click()
        seite.get_by_role("heading", name="Dienstag", exact=True).wait_for()
        heute.wait_for()
        self.assertEqual(seite.get_by_role("link", name="Vorheriger Tag").bounding_box(), vorher)
        self.assertEqual(seite.get_by_role("link", name="Tag", exact=True).get_attribute("aria-current"), "page")
        self.assertEqual(seite.get_by_role("link", name="Übersicht").get_attribute("aria-current"), "page")
        self.assertEqual(seite.get_by_role("link", name="Zur Woche").count(), 0)
        heute.click()
        seite.get_by_role("heading", name="Heute").wait_for()
        seite.get_by_role("link", name="Woche", exact=True).click()
        seite.get_by_role("heading", name="Woche").wait_for()
        diese = seite.locator("[data-fokus='heute-link']")
        self.assertEqual(diese.count(), 0)
        seite.get_by_role("link", name="Nächste Woche").click()
        seite.locator(".datum-anzeige", has_text="07.12. bis 13.12.").wait_for()
        diese.click()
        seite.locator(".datum-anzeige", has_text="30.11. bis 06.12.").wait_for()
        self.assertEqual(diese.count(), 0)

    def test_hinweis_bei_neuer_version(self):
        seite = self.seite(FAMILIE, *GROESSEN["handy"], "light")
        self.assertEqual(seite.locator("#neue-version").count(), 0)
        seite.evaluate("versionPruefen('andere-version')")
        hinweis = seite.locator("#neue-version")
        self.assertIn("Neue Version von homebase verfügbar.", hinweis.inner_text())
        hinweis.get_by_role("button", name="Neu laden").click()
        seite.get_by_role("heading", name="Heute").wait_for()
        self.assertEqual(seite.locator("#neue-version").count(), 0)

    def test_unter_reiter_einheitlich_und_ohne_springen(self):
        for breite, hoehe in (GROESSEN["pc"], GROESSEN["handy"]):
            with self.subTest(breite=breite):
                seite = self.seite(ELTERN, breite, hoehe, "light")
                lage = lambda: seite.locator(".unter-reiter").bounding_box()  # noqa: E731
                tag = lage()
                seite.get_by_role("link", name="Woche", exact=True).click()
                seite.get_by_role("heading", name="Woche").wait_for()
                woche = lage()
                seite.get_by_role("link", name="Organisieren").click()
                seite.get_by_role("heading", name="Mehrere Tage bestellen").wait_for()
                organisieren = lage()
                self.assertEqual((tag["x"], tag["y"]), (woche["x"], woche["y"]))
                self.assertEqual((tag["x"], tag["y"]), (organisieren["x"], organisieren["y"]))
                self.assertEqual(tag["height"], organisieren["height"])
                self.assertEqual(seite.locator(".unter-reiter").count(), 1)

    def test_pfeile_der_datumsleiste_bleiben_an_ihrer_stelle(self):
        for breite, hoehe in (GROESSEN["pc"], GROESSEN["handy"]):
            with self.subTest(breite=breite):
                seite = self.seite(ELTERN, breite, hoehe, "light")
                lage = lambda name: seite.get_by_role("link", name=name, exact=True).bounding_box()  # noqa: E731
                heute = (lage("Vorheriger Tag"), lage("Nächster Tag"))
                seite.get_by_role("link", name="Nächster Tag", exact=True).click()
                seite.get_by_role("heading", name="Dienstag", exact=True).wait_for()
                self.assertEqual((lage("Vorheriger Tag"), lage("Nächster Tag")), heute)
                seite.get_by_role("link", name="Nächster Tag", exact=True).click()
                seite.get_by_role("heading", name="Mittwoch", exact=True).wait_for()
                self.assertEqual((lage("Vorheriger Tag"), lage("Nächster Tag")), heute)
                seite.get_by_role("link", name="Woche", exact=True).click()
                seite.get_by_role("heading", name="Woche").wait_for()
                woche = (lage("Vorwoche"), lage("Nächste Woche"))
                self.assertEqual(woche, heute)
                seite.get_by_role("link", name="Nächste Woche", exact=True).click()
                seite.locator(".datum-anzeige", has_text="07.12. bis 13.12.").wait_for()
                self.assertEqual((lage("Vorwoche"), lage("Nächste Woche")), woche)

    def test_tag_bearbeiten_bestellen_mit_vorschau(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        dialog.get_by_text("Jonas · Donnerstag, 3. Dezember · 3,80 € (Simulation)").wait_for()
        self.pruefe_ohne_ueberlauf(seite, "Tag bearbeiten Bestätigung Handy")
        dialog.get_by_role("button", name="Abbrechen").click()
        self.assertTrue(dialog.get_by_role("button", name="Bestellen", exact=True).is_visible())
        dialog.get_by_role("button", name="Bestellen", exact=True).click()
        dialog.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("✓ Gebucht (Simulation)").wait_for()

    def test_schmales_handy_und_beruehrungsflaechen(self):
        seite = self.seite(ELTERN, 320, 700, "light")
        for ziel, ueberschrift in (("#/tag/2026-12-01", "Dienstag"), ("#/woche/2026-11-30", "Woche"), ("#/essen/2026-11-30", "Essen")):
            with self.subTest(ziel=ziel):
                ansicht_oeffnen(seite, ziel)
                seite.get_by_role("heading", name=ueberschrift, exact=True).wait_for()
                self.pruefe_ohne_ueberlauf(seite, f"320 px {ziel}")
                for knopf in seite.locator(".datum-nav > *, .umschalter-option").all():
                    self.assertGreaterEqual(knopf.bounding_box()["height"], 44)

    def test_veraltete_ausnahmevorschau_gibt_speichern_nicht_frei(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.get_by_role("heading", name="Ausnahme eintragen").wait_for()
        ausnahme_kinder_waehlen(seite, "jonas")
        angehalten = []
        seite.route("**/api/ausnahmen/vorschau", lambda route: angehalten.append(route))
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        ausnahme_kinder_waehlen(seite, "mila")  # Auswahl ändert sich, während die Antwort unterwegs ist
        angehalten[0].continue_()
        seite.wait_for_load_state("networkidle")
        seite.wait_for_timeout(200)
        self.assertEqual(seite.get_by_role("button", name="Speichern", exact=True).count(), 0)
        self.assertTrue(seite.get_by_role("button", name="Weiter zur Vorschau").is_enabled())  # die neue Auswahl braucht ihre eigene Vorschau

    def test_kita_umschalten_behaelt_tastaturfokus(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        seite.get_by_role("button", name="Montag bearbeiten").click()
        seite.locator("#r-mila-kita").focus()
        seite.keyboard.press("Space")
        self.assertEqual(seite.evaluate("document.activeElement.id"), "r-mila-kita")
        self.assertFalse(seite.locator("#r-mila-kita").is_checked())

    def test_tagesdialog_ohne_offene_punkte(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-06")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Sonntag, 6. Dezember")
        dialog.wait_for()
        self.assertNotIn("null", dialog.inner_text())

    def test_tagesdialog_meldet_unbekannten_kalenderstand(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        # Am 20. Dezember liegen alle Kalender außerhalb des abgerufenen Zeitraums: kein "Keine Termine." wie bei einem freien Tag.
        ansicht_oeffnen(seite, "#/tag/2026-12-20")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Sonntag, 20. Dezember")
        dialog.wait_for()
        text = dialog.inner_text()
        self.assertNotIn("Keine Termine.", text)
        self.assertIn("Keine Termine bekannt.", text)
        self.assertIn("Familienkalender Stand unbekannt", text)
        self.assertIn("Die Liste kann unvollständig sein.", text)
        dialog.get_by_role("button", name="Schließen").click()
        # Ein veralteter Kalender wird ebenfalls genannt, auch wenn andere Termine bekannt sind.
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        dialog.wait_for()
        text = dialog.inner_text()
        self.assertIn("Omi + Opa veraltet", text)
        self.assertNotIn("Familienkalender Stand unbekannt", text)
        self.assertIn("Zahnarzt", text)

    def test_ansicht_gilt_erst_als_gezeichnet_wenn_ihre_antwort_gezeichnet_ist(self):
        # Review PR #20: Eine verworfene, ältere Antwort für dieselbe Adresse markiert die Ansicht nicht als fertig.
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        gehalten = []
        seite.route(re.compile(r"/api/tag\?datum=2026-12-03$"), lambda route: gehalten.append(route))
        seite.evaluate("location.hash = '#/tag/2026-12-03'")
        self.warte_bis(seite, lambda: len(gehalten) == 1, "erste Anfrage")
        seite.evaluate("() => { route({ hintergrund: true }); }")  # neuerer Abruf derselben Adresse (nicht auf ihn warten)
        self.warte_bis(seite, lambda: len(gehalten) == 2, "zweite Anfrage")
        gehalten[0].continue_()  # die ältere Antwort kommt an und wird verworfen
        seite.wait_for_timeout(500)
        self.assertNotEqual(seite.locator("#inhalt").get_attribute("data-route"), "#/tag/2026-12-03")
        self.assertIn("Heute", seite.locator("#inhalt h1").inner_text())
        gehalten[1].continue_()
        seite.locator('#inhalt[data-route="#/tag/2026-12-03"]').wait_for(state="attached")
        self.assertIn("Donnerstag", seite.locator("#inhalt h1").inner_text())

    def test_abmelden_entfernt_eltern_dialoge(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember").wait_for()
        self.assertIn("Zahnarzt", seite.locator("#tag-dialog").inner_text())
        seite.evaluate("zeigeAnmeldung()")  # wie beim Abmelden
        self.assertEqual(seite.locator("#tag-dialog, #termin-dialog").count(), 0)
        self.assertNotIn("Zahnarzt", seite.content())

    def test_abmelden_entfernt_auch_wer_uebernimmt(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("link", name="Wer übernimmt?").first.click()
        seite.locator("#wer-dialog[open]").wait_for()
        seite.evaluate("zeigeAnmeldung()")
        self.assertEqual(seite.locator("#wer-dialog").count(), 0)

    def test_terminmenue_im_tagesdialog_auf_320_px(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, 320, 700, "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        dialog.get_by_role("button", name="Aktionen für Zahnarzt Praxis Beispiel").click()
        for eintrag in ("In Google anzeigen", "Umplanen …"):
            box = dialog.get_by_role("menuitem", name=eintrag).bounding_box()
            self.assertGreaterEqual(box["x"], 0, eintrag)
            self.assertLessEqual(box["x"] + box["width"], 320, eintrag)
        dialog.get_by_role("menuitem", name="Umplanen …").click()
        umplanen = seite.get_by_role("dialog", name="Umplanen: Zahnarzt Praxis Beispiel")
        umplanen.get_by_label("Datum").fill("2026-12-02")
        umplanen.get_by_role("button", name="Vorschau anzeigen").click()
        umplanen.get_by_text("→ Mittwoch, 2. Dezember").wait_for()

    def test_verspaetete_planung_nach_reiterwechsel_wird_verworfen(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/heute")
        seite.get_by_role("link", name="Organisieren").wait_for()
        angehalten = []
        seite.route("**/api/planung", lambda route: angehalten.append(route) if not angehalten else route.continue_())
        seite.goto(self.basis + "/#/organisieren/ausnahmen")  # Antwort wird absichtlich angehalten: nicht auf das Zeichnen warten
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        angehalten[0].continue_()
        seite.wait_for_load_state("networkidle")
        seite.wait_for_timeout(200)
        self.assertEqual(seite.get_by_role("heading", name="Ausnahmen", exact=True).count(), 0)
        self.assertEqual(seite.get_by_role("heading", name="Wochenrhythmus", exact=True).count(), 1)

    def test_auswahlfelder_ganze_zeile_anklickbar(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen/neu")
        ausnahme_formular(seite)
        feld = seite.get_by_role("group", name="Wer?").get_by_label("Jonas")
        zeile = feld.locator("xpath=..")
        zeile.scroll_into_view_if_needed()
        box = zeile.bounding_box()
        self.assertGreaterEqual(box["height"], 44)
        vorher = feld.is_checked()
        x, y = box["x"] + box["width"] - 2, box["y"] + 2  # Ecke der Zeile, außerhalb von Kästchen und Text
        seite.mouse.click(x, y)
        self.assertNotEqual(feld.is_checked(), vorher)

    def test_tagesdialog_zeigt_neuen_stand_nach_unklarer_bestellung(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-11")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 11. Dezember")
        self.assertIn("Jonas: Nicht bestellt", dialogtext(dialog))
        zeile = dialog.locator(".schnell > li", has_text=nicht_bestellt("Jonas"))
        zeile.get_by_role("button", name="Bestellen").click()
        zeile.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("Unklar:").wait_for()
        text = dialogtext(dialog)  # schon mit der Rückmeldung, nicht erst nach dem Nachladen
        self.assertNotIn("Jonas · Essen fehlt", text)
        self.assertNotIn("Jonas: Nicht bestellt", text)
        self.assertIn("Jonas: Stand unbekannt", text)
        self.assertIn("Unklar:", seite.evaluate("document.activeElement.textContent"))

    def test_tagesdialog_unklar_auch_ohne_nachladen(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-11")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 11. Dezember")
        seite.route("**/api/tag?datum=2026-12-11", lambda route: route.abort())
        zeile = dialog.locator(".schnell > li", has_text=nicht_bestellt("Jonas"))
        zeile.get_by_role("button", name="Bestellen").click()
        zeile.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("Der aktuelle Stand konnte nicht geladen werden").wait_for()
        text = dialogtext(dialog)
        self.assertIn("Jonas: Stand unbekannt", text)
        self.assertNotIn("Jonas: Nicht bestellt", text)
        self.assertNotIn("Jonas · Essen fehlt", text)

    def test_spaete_antwort_ueberschreibt_neu_geoeffneten_tagesdialog_nicht(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-11")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 11. Dezember")
        angehalten = []
        seite.route("**/api/tag?datum=2026-12-11", lambda route: angehalten.append(route))
        zeile = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        zeile.get_by_role("button", name="Bestellen").click()
        zeile.get_by_role("button", name="Jetzt bestellen").click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        dialog.get_by_role("button", name="Schließen").click()
        ansicht_oeffnen(seite, "#/tag/2026-12-10")
        seite.get_by_role("heading", name="Donnerstag", exact=True).wait_for()
        seite.get_by_role("button", name="Tag bearbeiten").click()
        neu = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 10. Dezember")
        neu.wait_for()
        for route in angehalten:  # Antworten für den Freitag (Ansicht und Dialog) kommen jetzt erst an
            route.continue_()
        seite.wait_for_timeout(300)
        self.assertTrue(neu.is_visible())
        self.assertIn("Donnerstag, 10. Dezember", seite.locator("#tag-dialog-titel").inner_text())

    def tagesdialog_11(self, groesse="handy"):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN[groesse], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-11")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        return seite, seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 11. Dezember")

    def jonas_bestellen(self, dialog):
        zeile = dialog.locator(".schnell > li", has_text=nicht_bestellt("Jonas"))
        zeile.get_by_role("button", name="Bestellen").click()
        zeile.get_by_role("button", name="Jetzt bestellen").click()

    def pruefe_jonas_unbekannt(self, dialog):
        text = dialogtext(dialog)
        zeile = next(z for z in text.splitlines() if z.startswith("Jonas: "))
        self.assertIn("Stand unbekannt", zeile)
        self.assertNotIn("Jonas: Nicht bestellt", text)
        self.assertNotIn("Jonas · Essen fehlt", text)

    def test_verlorene_bestellantwort_zeigt_stand_unbekannt(self):
        seite, dialog = self.tagesdialog_11()
        seite.route("**/api/essen/auftrag*", lambda route: route.abort())  # Klärung beim Server noch nicht möglich

        def antwort_verlieren(route):
            route.fetch()  # der Server verarbeitet die Bestellung ...
            route.abort()  # ... aber die Antwort erreicht den Browser nicht

        seite.route("**/api/essen/bestellen", antwort_verlieren)
        self.jonas_bestellen(dialog)
        dialog.get_by_text("Keine lesbare Rückmeldung").wait_for()
        self.pruefe_jonas_unbekannt(dialog)

    def test_unlesbare_bestellantwort_zeigt_stand_unbekannt(self):
        seite, dialog = self.tagesdialog_11()
        seite.route("**/api/essen/auftrag*", lambda route: route.abort())  # Klärung beim Server noch nicht möglich

        def kuerzen(route):
            antwort = route.fetch()  # verarbeitet; die Antwort kommt nur unvollständig an
            route.fulfill(response=antwort, body='{"gebucht": [')

        seite.route("**/api/essen/bestellen", kuerzen)
        self.jonas_bestellen(dialog)
        dialog.get_by_text("Keine lesbare Rückmeldung").wait_for()
        self.pruefe_jonas_unbekannt(dialog)

    def test_nicht_angekommene_bestellung_kann_neu_gesendet_werden(self):
        seite, dialog = self.tagesdialog_11()
        versuche = []

        def erster_kommt_nicht_an(route):
            versuche.append(1)
            if len(versuche) == 1:
                route.abort()  # erreicht den Server nicht
            else:
                route.continue_()

        seite.route("**/api/essen/bestellen", erster_kommt_nicht_an)
        self.jonas_bestellen(dialog)
        dialog.get_by_text("Keine lesbare Rückmeldung").wait_for()
        # Der neu gelesene Tag zeigt wieder "Nicht bestellt": ein neuer Auftrag auf Grundlage dieses Stands.
        dialog.locator(".schnell > li", has_text=nicht_bestellt("Jonas")).wait_for()
        # Review PR #5: Die Klärung ist abgeschlossen; der Dialog sagt das und nennt den nächsten Schritt.
        dialog.get_by_text("Nicht angekommen – es wurde nichts gesendet", exact=False).wait_for()
        self.assertIn("erneut „Bestellen“ tippen", dialog.inner_text())
        self.assertNotIn("homebase klärt das beim Server", dialog.inner_text())
        self.jonas_bestellen(dialog)
        dialog.get_by_text("Unklar:").wait_for()
        self.assertEqual(len(versuche), 2)

    def test_wiedergeoeffneter_dialog_zeigt_rueckmeldung(self):
        seite, dialog = self.tagesdialog_11()
        angehalten = []
        seite.route("**/api/essen/bestellen", lambda route: angehalten.append(route))
        self.jonas_bestellen(dialog)
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        self.assertIn("Jonas: Wird gesendet", dialogtext(dialog))
        self.assertIn("Weitere Essensaktionen sind so lange gesperrt", dialogtext(dialog))
        dialog.get_by_role("button", name="Schließen").click()
        seite.get_by_role("button", name="Tag bearbeiten").click()
        self.assertIn("Jonas: Wird gesendet", dialogtext(dialog))
        angehalten[0].continue_()
        dialog.get_by_text("Unklar:").wait_for()
        self.pruefe_jonas_unbekannt(dialog)

    def test_tipp_neben_den_tagesdialog_waehrend_des_auftrags_verliert_nichts(self):
        # Review PR #37: Der Auftrag läuft weiter; wie beim Kreuz zeigt der wieder geöffnete Dialog „Wird gesendet …“ und dann die Rückmeldung.
        seite, dialog = self.tagesdialog_11()
        angehalten = []
        seite.route("**/api/essen/bestellen", lambda route: angehalten.append(route))
        self.jonas_bestellen(dialog)
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        seite.mouse.click(2, 2)  # Abdunklung neben dem Fenster (am Handy ist es fast so breit wie die Seite)
        dialog.wait_for(state="hidden")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        self.assertIn("Jonas: Wird gesendet", dialogtext(dialog))
        angehalten[0].continue_()
        dialog.get_by_text("Unklar:").wait_for()
        self.pruefe_jonas_unbekannt(dialog)

    def test_verlorene_antwort_im_tagesdialog_zeigt_nachgelesenes_ergebnis(self):
        """Review PR #5: Auch "Tag bearbeiten" ersetzt "unklar" durch das beim Server nachgelesene Ergebnis."""
        seite, dialog = self.tagesdialog_11()

        def verlieren(route):
            antwort = route.fetch()  # der Server bucht …
            route.fulfill(response=antwort, body='{"gebucht": [')  # … die Antwort kommt unlesbar an

        seite.route("**/api/essen/bestellen", verlieren)
        mila = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        mila.get_by_role("button", name="Bestellen").click()
        mila.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("beim Server nachgelesen", exact=False).wait_for()
        text = dialogtext(dialog)
        self.assertIn("✓ Gebucht (Simulation) · beim Server nachgelesen", text)
        self.assertIn("Mila: Bestellt", text)
        self.assertNotIn("ob gesendet wurde, ist unklar", text)

    def test_nachladen_waehrend_der_vorschau_behaelt_die_vorschau(self):
        """Review PR #5: Das regelmäßige Nachladen zeichnet den Dialog nicht neu, solange eine Vorschau lädt."""
        seite, dialog = self.tagesdialog_11()
        angehalten = []
        seite.route("**/api/essen/vorschau", lambda route: angehalten.append(route))
        mila = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        mila.get_by_role("button", name="Bestellen").click()
        self.warte_bis(seite, lambda: bool(angehalten), "Vorschau angehalten")
        self.assertIn("Vorschau wird geladen", dialog.inner_text())
        seite.evaluate("route()")  # wie beim Sichtbarwerden; wartet, bis Ansicht und Dialog nachgeladen sind
        angehalten[0].continue_()
        zeile = dialog.locator(".schnell > li", has_text="Mila:")
        zeile.get_by_role("button", name="Jetzt bestellen").wait_for()
        self.assertNotIn("Vorschau wird geladen", dialog.inner_text())

    def test_verspaetet_eintreffender_auftrag_bucht_nach_nicht_angekommen_nichts(self):
        """Review PR #5: Nach "Nicht angekommen" wird derselbe Auftrag auch bei späterer Ankunft nicht ausgeführt."""
        seite, dialog = self.tagesdialog_11()
        keks = "; ".join(f"{k['name']}={k['value']}" for k in seite.context.cookies())
        unterwegs = []

        def festhalten(route):
            unterwegs.append(route.request.post_data)  # der Auftrag hängt noch im Netz …
            route.abort()  # … der Browser sieht einen Verbindungsabbruch

        seite.route("**/api/essen/bestellen", festhalten)
        mila = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        mila.get_by_role("button", name="Bestellen").click()
        mila.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("Nicht angekommen – es wurde nichts gesendet", exact=False).wait_for()
        # Jetzt trifft der festgehaltene Auftrag doch noch beim Server ein: abgelehnt, nichts gebucht.
        verbindung = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        verbindung.request("POST", "/api/essen/bestellen", unterwegs[0],
                           {"Content-Type": "application/json", "Cookie": keks, "Origin": self.basis})
        self.assertEqual(verbindung.getresponse().status, 409)
        verbindung.close()
        seite.evaluate("route()")
        self.assertIn("Mila: Nicht bestellt", dialogtext(dialog))
        self.assertNotIn("Mila: Bestellt", dialogtext(dialog))

    def test_ladefehler_der_vorschau_sagt_dass_nichts_gesendet_wurde(self):
        """Review PR #5: Scheitert nur die Vorschau, ist der Versand nicht unklar."""
        seite, dialog = self.tagesdialog_11()
        seite.route("**/api/essen/vorschau", lambda route: route.abort())
        mila = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        mila.get_by_role("button", name="Bestellen").click()
        mila.get_by_text("die Vorschau konnte nicht geladen werden", exact=False).wait_for()
        text = mila.inner_text()
        self.assertIn("Es wurde nichts gesendet", text)
        self.assertNotIn("ob gesendet wurde", text)
        seite.unroute("**/api/essen/vorschau")
        mila.get_by_role("button", name="Bestellen").click()  # erneut: Vorschau kommt jetzt
        mila.get_by_role("button", name="Jetzt bestellen").wait_for()

    def test_andere_essensaktionen_waehrend_des_sendens_gesperrt(self):
        seite, dialog = self.tagesdialog_11()
        angehalten = []
        seite.route("**/api/essen/bestellen", lambda route: angehalten.append(route))
        mila = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        mila.get_by_role("button", name="Bestellen").click()
        mila.get_by_role("button", name="Jetzt bestellen").click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        self.assertTrue(dialog.locator(".essen-zeilen > li", has_text=nicht_bestellt("Jonas")).get_by_role("button", name="Bestellen", exact=True).is_disabled())
        angehalten[0].continue_()
        dialog.get_by_text("✓ Gebucht (Simulation)").wait_for()
        self.assertTrue(dialog.locator(".essen-zeilen > li", has_text=nicht_bestellt("Jonas")).get_by_role("button", name="Bestellen", exact=True).is_enabled())

    def test_umplanen_aus_dem_tagesablauf_gibt_fokus_zurueck(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        menue = seite.locator("main").get_by_role("button", name="Aktionen für Zahnarzt Praxis Beispiel")
        menue.focus()
        seite.keyboard.press("Enter")
        seite.locator("main").get_by_role("menuitem", name="Umplanen …").click()
        umplanen = seite.locator("#termin-dialog")
        umplanen.get_by_role("button", name="Vorschau anzeigen").wait_for()
        seite.keyboard.press("Escape")
        umplanen.wait_for(state="hidden")
        for _ in range(40):  # Fokus wird nach dem Schließen zurückgegeben
            if seite.evaluate("document.activeElement?.classList.contains('menue-knopf')"):
                break
            seite.wait_for_timeout(50)
        self.assertEqual(seite.evaluate("document.activeElement.getAttribute('aria-label')"), "Aktionen für Zahnarzt Praxis Beispiel")

    def test_nur_ein_terminmenue_als_geoeffnet_gemeldet(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        erster = dialog.get_by_role("button", name="Aktionen für Zahnarzt Praxis Beispiel")
        erster.focus()
        seite.keyboard.press("Enter")
        # Ein zweites Terminmenü öffnen (der Knopf im Tagesablauf hinter dem Dialog)
        seite.evaluate("document.querySelector('main .menue-knopf').click()")
        offen = seite.evaluate("[...document.querySelectorAll('.menue-knopf')].filter(b => b.getAttribute('aria-expanded') === 'true').length")
        self.assertEqual(offen, 1)

    def test_wochenrhythmus_fragt_vor_dem_verwerfen(self):
        self.planen_einrichten()
        z = self.zustand
        version = copy.deepcopy(next(v for v in z.speicher.roh()["wochenrhythmus"]))
        version["gueltig_ab"] = "2026-12-14"
        version["eltern"]["mama"]["fr"] = [{"von": "08:00", "bis": "16:00"}]
        z.daten = z.speicher.rhythmus_speichern(version, z.jetzt())
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        seite.get_by_role("button", name="Freitag bearbeiten").click()
        seite.locator("#r-mama-von").fill("09:10")
        seite.locator("#r-mama-von").dispatch_event("change")
        fragen = []
        seite.once("dialog", lambda d: (fragen.append(d.message), d.dismiss()))
        seite.locator("#r-ab").fill("2026-12-07")
        seite.locator("#r-ab").dispatch_event("change")
        self.assertEqual(len(fragen), 1)
        self.assertEqual(seite.locator("#r-mama-von").input_value(), "09:10")  # Eingabe bleibt
        self.assertIn("Deine Eingaben bleiben erhalten", seite.locator(".rhythmus").inner_text())

    def test_datumsleiste_bei_doppelter_schrift(self):
        self.planen_einrichten()
        for breite in (320, 375, 640):
            seite = self.seite(ELTERN, breite, 800, "light")
            for ziel in ("#/tag/2026-12-01", "#/woche/2026-11-30", "#/organisieren/essen", "#/organisieren/ausnahmen"):
                with self.subTest(breite=breite, ziel=ziel):
                    ansicht_oeffnen(seite, ziel)
                    if "ausnahmen" in ziel:
                        ausnahme_formular(seite)
                    elif "essen" in ziel:
                        seite.get_by_role("heading", name="Mehrere Tage bestellen").wait_for()
                    else:
                        seite.locator(".datum-nav").wait_for()
                    # Doppelte Standardschrift wie in der Browsereinstellung (CSSOM, mit der Sicherheitsrichtlinie vereinbar)
                    seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
                    self.assertEqual(seite.evaluate("getComputedStyle(document.documentElement).fontSize"), "32px")
                    seite.wait_for_timeout(100)
                    self.pruefe_ohne_ueberlauf(seite, f"200 % Schrift {breite} px {ziel}")
                    if "ausnahmen" in ziel:  # auch mit breiterer Schrift als auf diesem Rechner
                        seite.evaluate("document.body.style.letterSpacing = '0.1em'")
                        self.pruefe_ohne_ueberlauf(seite, f"200 % breite Schrift {breite} px {ziel}")

    def test_neue_bestellung_nach_gegenaktion_bekommt_neue_kennung(self):
        seite, dialog = self.tagesdialog_11()
        kennungen = []

        def mitschreiben(route):
            kennungen.append(json.loads(route.request.post_data)["anfrage_id"])
            if len(kennungen) == 1:
                route.fetch()  # verarbeitet, Antwort geht verloren
                route.abort()
            else:
                route.continue_()

        seite.route("**/api/essen/bestellen", mitschreiben)

        def aktion(zeilentext, knopf, ja):
            zeile = dialog.locator(".schnell > li", has_text=zeilentext)
            zeile.get_by_role("button", name=knopf, exact=True).click()
            zeile.get_by_role("button", name=ja).click()

        aktion(nicht_bestellt("Mila"), "Bestellen", "Jetzt bestellen")
        dialog.locator(".schnell > li", has_text="Mila: Bestellt").wait_for()  # neu gelesen: war verarbeitet
        aktion("Mila: Bestellt", "Abbestellen", "Jetzt abbestellen")
        dialog.get_by_text("✓ Abbestellt (Simulation)").wait_for()
        aktion("Mila:", "Bestellen", "Jetzt bestellen")
        dialog.get_by_text("✓ Gebucht (Simulation)").wait_for()
        self.assertEqual(len(kennungen), 3)
        self.assertNotEqual(kennungen[0], kennungen[2])
        dialog.locator(".schnell > li", has_text="Mila: Bestellt").wait_for()

    def test_fehlerseite_502_gilt_als_unklar(self):
        seite, dialog = self.tagesdialog_11()
        seite.route("**/api/essen/auftrag*", lambda route: route.abort())  # Klärung beim Server noch nicht möglich

        def fehlerseite(route):
            route.fetch()  # verarbeitet; ein vorgeschalteter Server liefert eine HTML-Fehlerseite
            route.fulfill(status=502, content_type="text/html", body="<html><body>Bad Gateway</body></html>")

        seite.route("**/api/essen/bestellen", fehlerseite)
        self.jonas_bestellen(dialog)
        dialog.get_by_text("Keine lesbare Rückmeldung").wait_for()
        self.pruefe_jonas_unbekannt(dialog)

    def test_ablehnung_im_wiedergeoeffneten_dialog(self):
        seite, dialog = self.tagesdialog_11()
        angehalten = []
        seite.route("**/api/essen/bestellen", lambda route: angehalten.append(route))
        self.jonas_bestellen(dialog)
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        dialog.get_by_role("button", name="Schließen").click()
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog.locator(".schnell > li", has_text="Jonas:").first.wait_for()
        # Den Tagesabruf nach der Ablehnung kontrolliert anhalten: erst die Ablehnung, dann der neue Stand.
        tagesabrufe = []
        seite.route("**/api/tag?*", lambda route: tagesabrufe.append(route))
        angehalten[0].fulfill(status=409, content_type="application/json",
                              body=json.dumps({"fehler": "Der Stand hat sich seit der Vorschau geändert. Es wurde nichts gesendet."}))
        dialog.get_by_text("✕ Der Stand hat sich seit der Vorschau geändert").wait_for()
        self.warte_bis(seite, lambda: bool(tagesabrufe), "Tagesabruf nach der Ablehnung")
        text = dialogtext(dialog)
        self.assertNotIn("Wird gesendet", text)
        self.assertNotIn("Jonas: Nicht bestellt", text)  # noch nicht neu gelesen: kein voreiliges "Nicht bestellt"
        seite.unroute("**/api/tag?*")
        for route in tagesabrufe:
            route.continue_()
        dialog.locator(".schnell > li", has_text=nicht_bestellt("Jonas")).wait_for()
        self.assertIn("✕ Der Stand hat sich seit der Vorschau geändert", dialogtext(dialog))

    def test_neue_bestellung_nach_abbestellung_auf_zweitem_geraet(self):
        seite, dialog = self.tagesdialog_11()
        z = self.zustand
        versuche = []

        def verloren_und_anderswo_abbestellt(route):
            versuche.append(1)
            if len(versuche) == 1:
                route.fetch()  # gebucht, Antwort geht verloren ...
                z.speicher.sim_abbestellen("mila", "2026-12-11", z.jetzt())  # ... ein zweites Gerät bestellt ab
                z.daten = z.speicher.daten()
                route.abort()
            else:
                route.continue_()

        seite.route("**/api/essen/bestellen", verloren_und_anderswo_abbestellt)
        zeile = lambda text: dialog.locator(".schnell > li", has_text=text)
        zeile(nicht_bestellt("Mila")).get_by_role("button", name="Bestellen", exact=True).click()
        zeile("Mila:").get_by_role("button", name="Jetzt bestellen").click()
        # Je nach Tempo steht noch "unklar" oder schon das beim Server nachgelesene Ergebnis des ersten Auftrags da.
        dialog.get_by_text(re.compile("Keine lesbare Rückmeldung|beim Server nachgelesen")).wait_for()
        neu = zeile("Mila:").get_by_role("button", name="Bestellen", exact=True)
        neu.wait_for()  # erst nach der Klärung beim Server: neuer Auftrag auf Grundlage des neu gelesenen Stands
        neu.click()
        zeile("Mila:").get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("✓ Gebucht (Simulation)", exact=True).wait_for()
        zeile("Mila: Bestellt").wait_for()  # Rückmeldung und neu gelesener Stand passen zusammen
        with closing(sqlite3.connect(z.speicher.pfad)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sim_bestellungen WHERE kind = 'mila' AND datum = '2026-12-11'").fetchone()[0], 1)

    def essen_angehalten_bestellen(self, seite, datum, kind):
        """Bestellt im Tagesfenster, hält die Anfrage an und schließt das Fenster. Gibt die angehaltene Anfrage zurück."""
        ansicht_oeffnen(seite, f"#/tag/{datum}")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.locator("#tag-dialog")
        angehalten = []
        seite.route("**/api/essen/bestellen", lambda route: angehalten.append(route))
        zeile = dialog.locator(".schnell > li", has_text=nicht_bestellt(kind))
        zeile.get_by_role("button", name="Bestellen", exact=True).click()
        zeile.get_by_role("button", name="Jetzt bestellen").click()
        self.warte_bis(seite, lambda: bool(angehalten), "Auftrag angehalten")
        dialog.get_by_role("button", name="Schließen").click()
        dialog.wait_for(state="hidden")
        return angehalten[0]

    def test_unklare_bestellung_bleibt_in_allen_ansichten_unbekannt(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        auftrag = self.essen_angehalten_bestellen(seite, "2026-12-11", "Jonas")
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        jonas = lambda: seite.get_by_role("button", name="Jonas, Freitag, 11. Dezember", exact=False)  # noqa: E731
        seite.route("**/api/woche*", lambda route: route.abort())  # auch das Nachladen schlägt fehl
        seite.route("**/api/essen/auftrag*", lambda route: route.abort())  # Klärung beim Server noch nicht möglich
        auftrag.fetch()  # verarbeitet (Simulator: unklar), Antwort geht verloren
        auftrag.abort()
        self.warte_bis(seite, lambda: not seite.evaluate("zustand.essenAuftragLaeuft"), "Auftrag beendet")
        self.assertIn("Stand unbekannt", jonas().get_attribute("aria-label"))
        # Erst ein erfolgreicher Abruf ersetzt die Markierung durch den Stand des Servers.
        seite.unroute("**/api/essen/auftrag*")
        seite.unroute("**/api/woche*")
        ansicht_oeffnen(seite, "#/tag/2026-12-11")
        self.assertIn("Stand unbekannt", jonas().first.get_attribute("aria-label"))
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        self.assertIn("Stand unbekannt", jonas().get_attribute("aria-label"))  # Server: unklar

    def test_auftragssperre_bleibt_nach_ansichtswechsel(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        auftrag = self.essen_angehalten_bestellen(seite, "2026-12-07", "Mila")
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        ansicht_oeffnen(seite, "#/tag/2026-12-08")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.locator("#tag-dialog")
        dialog.get_by_text("Ein Essensauftrag wird gesendet").wait_for()
        knoepfe = dialog.locator(".essen-aktion")
        self.assertGreater(knoepfe.count(), 0)
        for knopf in knoepfe.all():
            self.assertTrue(knopf.is_disabled())
        # Auch ein programmatischer Versuch sendet nichts, solange der erste Auftrag läuft.
        self.assertFalse(seite.evaluate("essenAuftragBeginnen()"))
        auftrag.continue_()
        self.warte_bis(seite, lambda: not seite.evaluate("zustand.essenAuftragLaeuft"), "Auftrag beendet")
        self.warte_bis(seite, lambda: dialog.get_by_text("Ein Essensauftrag wird gesendet").count() == 0, "Hinweis verschwindet")
        self.assertTrue(dialog.locator(".essen-aktion").first.is_enabled())

    def test_ausnahme_mit_geaenderten_folgen_verlangt_neue_bestaetigung(self):
        self.planen_einrichten()
        z = self.zustand
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-07")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not (speichern.is_disabled()), 'speichern.is_disabled()')
        # Ein zweites Gerät bestellt inzwischen Milas Essen.
        z.speicher.sim_buchen("mila", "2026-12-07", "zweites-geraet-01", z.jetzt())
        z.daten = z.speicher.daten()
        anzahl = len(z.daten["ausnahmen"])
        speichern.click()
        seite.get_by_text("Die Folgen haben sich seit der Vorschau geändert").wait_for()
        self.assertIn("Mittagessen ist bestellt.", seite.locator("#ausnahme-dialog .vorschau-box").inner_text())
        self.assertEqual(len(z.speicher.daten()["ausnahmen"]), anzahl)  # noch nicht gespeichert
        speichern.click()
        seite.get_by_text("✓ Gespeichert.").wait_for()
        self.assertEqual(len(z.speicher.daten()["ausnahmen"]), anzahl + 1)

    def test_offene_woche_zeigt_unklare_bestellung_sofort(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        auftrag = self.essen_angehalten_bestellen(seite, "2026-12-11", "Jonas")
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        freitag = seite.locator(".woche > li").filter(has=seite.get_by_role("link", name="Freitag, 11. Dezember öffnen"))
        freitag.get_by_text("Jonas · Mittagessen prüfen").wait_for()  # Auftrag läuft: schon jetzt kein "Essen fehlt"
        self.assertEqual(freitag.get_by_text("Jonas · Essen fehlt").count(), 0)
        seite.route("**/api/woche*", lambda route: route.abort())  # Nachladen schlägt fehl
        auftrag.fetch()  # verarbeitet (Simulator: unklar), Antwort geht verloren
        auftrag.abort()
        self.warte_bis(seite, lambda: not seite.evaluate("zustand.essenAuftragLaeuft"), "Auftrag beendet")
        freitag.get_by_text("Jonas · Mittagessen prüfen").wait_for()
        self.assertEqual(freitag.get_by_text("Jonas · Essen fehlt").count(), 0)
        kuerzel = freitag.get_by_role("button", name="Jonas, Freitag, 11. Dezember", exact=False)
        self.assertIn("Stand unbekannt", kuerzel.get_attribute("aria-label"))

    def test_spaete_konfliktantwort_ersetzt_neuen_ausnahme_entwurf_nicht(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-07")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not (speichern.is_disabled()), 'speichern.is_disabled()')
        angehalten = []
        seite.route("**/api/ausnahmen", lambda route: angehalten.append(route))
        speichern.click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        seite.get_by_role("button", name="Zurück", exact=True).click()  # während die Antwort noch unterwegs ist
        ausnahme_kinder_waehlen(seite, "jonas")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.locator("#ausnahme-dialog .vorschau-box").get_by_text("Jonas").first.wait_for()
        angehalten[0].fulfill(status=409, content_type="application/json", body=json.dumps({
            "fehler": "Die Folgen haben sich seit der Vorschau geändert.", "vorschau_stand": "alt",
            "vorschau": {"anzahl": 1, "tage": [{"datum": "2026-12-07", "titel": "Montag, 7. Dezember",
                                                "aenderungen": ["Mila: Mittagessen ist bestellt."]}]}}))
        seite.wait_for_timeout(300)
        self.assertNotIn("Mila: Mittagessen ist bestellt", seite.locator("#ausnahme-dialog .vorschau-box").inner_text())
        self.assertEqual(ausnahme_kinder(seite), "jonas")

    def test_sperre_gehoert_zum_auftrag_und_zur_sitzung(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/heute")
        seite.get_by_role("link", name="Organisieren").wait_for()
        ergebnis = seite.evaluate("""() => {
          const alt = essenAuftragBeginnen();      // Auftrag aus der alten Anmeldung
          sitzungAusblenden();                     // Abmelden ...
          const neu = essenAuftragBeginnen();      // ... neuer Auftrag nach erneuter Anmeldung
          essenAuftragBeenden(alt);                // verspätete Antwort des alten Auftrags
          const nochGesperrt = zustand.essenAuftragLaeuft === neu;
          const zweiter = essenAuftragBeginnen();  // ein weiterer Auftrag darf nicht starten
          essenAuftragBeenden(neu);
          return { nochGesperrt, zweiter, frei: zustand.essenAuftragLaeuft };
        }""")
        self.assertEqual(ergebnis, {"nochGesperrt": True, "zweiter": 0, "frei": False})

    def test_gespeicherte_ausnahme_behaelt_den_naechsten_entwurf(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-07")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not (speichern.is_disabled()), 'speichern.is_disabled()')
        angehalten = []
        seite.route("**/api/ausnahmen", lambda route: angehalten.append(route))
        speichern.click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        seite.get_by_role("button", name="Zurück", exact=True).click()  # während die Antwort noch unterwegs ist
        ausnahme_kinder_waehlen(seite, "jonas")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.locator("#ausnahme-dialog .vorschau-box").get_by_text("Jonas").first.wait_for()
        angehalten[0].continue_()
        seite.get_by_text("Die vorherige Ausnahme ist gespeichert").wait_for()
        self.assertEqual(ausnahme_kinder(seite), "jonas")
        self.assertIn("Jonas", seite.locator("#ausnahme-dialog .vorschau-box").inner_text())
        liste = seite.locator("section[aria-labelledby='ausnahmen-titel']")
        self.assertIn("Mila", liste.inner_text())

    def test_dialog_uebernimmt_stand_der_hauptansicht_wenn_eigener_abruf_scheitert(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        auftrag = self.essen_angehalten_bestellen(seite, "2026-12-07", "Mila")
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        seite.get_by_role("button", name="Montag, 7. Dezember bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Montag, 7. Dezember")
        dialog.wait_for()
        seite.route("**/api/tag*", lambda route: route.abort())  # Einzelabrufe des Dialogs scheitern
        auftrag.continue_()  # Simulator bestätigt (201); die Woche lädt erfolgreich neu
        dialog.locator(".schnell > li", has_text="Mila: Bestellt").wait_for()
        self.assertTrue(dialog.locator(".schnell > li", has_text="Mila: Bestellt").get_by_role("button", name="Abbestellen").is_enabled())

    def test_datenstand_klappt_nur_bei_bewegter_maus_auf(self):
        # Windows-Lauf vom 26.12.2026: Nach einem Klick zeichnete sich die Woche unter der ruhenden Maus neu. „Stand“ lag dann genau darunter, klappte auf
        # und verdeckte die Essenszeichen.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        kasten = seite.locator("#stand-knopf").bounding_box()
        x, y = kasten["x"] + kasten["width"] / 2, kasten["y"] + kasten["height"] / 2
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate("""() => { window.betreten = 0; document.getElementById("stand-knopf").addEventListener("pointerenter", () => { window.betreten += 1; }); }""")
        seite.mouse.move(x, y)
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        seite.wait_for_function("() => window.betreten > 0")  # der Browser meldet die ruhende Maus auf dem neuen Knopf
        self.assertFalse(seite.locator("#stand-info").is_visible())
        seite.mouse.move(5, 5)
        seite.mouse.move(x, y)
        seite.locator("#stand-info").wait_for()

    def test_offene_essensdetails_zeigen_unklaren_stand(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        auftrag = self.essen_angehalten_bestellen(seite, "2026-12-11", "Jonas")
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        seite.get_by_role("button", name="Jonas, Freitag, 11. Dezember", exact=False).click()
        details = seite.locator("#essen-dialog")
        details.wait_for()
        self.assertIn("Stand unbekannt", details.inner_text())  # Auftrag läuft
        auftrag.fetch()  # verarbeitet (Simulator: unklar), Antwort geht verloren
        auftrag.abort()
        seite.wait_for_timeout(500)
        text = details.inner_text()
        self.assertIn("Stand unbekannt", text)
        self.assertNotIn("Nicht bestellt", text)
        self.assertNotIn("Essen fehlt", text)

    def test_stand_bleibt_unbekannt_bis_der_server_den_auftrag_gespeichert_hat(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        seite.get_by_role("button", name="Montag, 7. Dezember bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Montag, 7. Dezember")
        weiter = threading.Event()
        angekommen = threading.Event()
        original = mensamax_sim.Simulator.bestellen

        def langsam(simulator, *argumente):
            angekommen.set()
            weiter.wait(10)  # der Simulator speichert erst, wenn der Test ihn freigibt
            return original(simulator, *argumente)

        faeden = []
        keks = "; ".join(f"{k['name']}={k['value']}" for k in seite.context.cookies())

        def weiterleiten_und_antwort_verlieren(route):
            # Die Anfrage erreicht den Server (eigener Faden), die Antwort an den Browser geht verloren.
            koerper = route.request.post_data
            def senden():
                verbindung = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
                verbindung.request("POST", "/api/essen/bestellen", koerper,
                                   {"Content-Type": "application/json", "Cookie": keks, "Origin": self.basis})
                verbindung.getresponse().read()
            faden = threading.Thread(target=senden)
            faden.start()
            faeden.append(faden)
            # Die Statusabfrage darf den Auftrag nicht vor seiner Ankunft als unbekannt verwerfen.
            self.assertTrue(angekommen.wait(10))
            route.abort()

        with mock.patch.object(mensamax_sim.Simulator, "bestellen", langsam):
            seite.route("**/api/essen/bestellen", weiterleiten_und_antwort_verlieren)
            zeile = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
            zeile.get_by_role("button", name="Bestellen").click()
            zeile.get_by_role("button", name="Jetzt bestellen").click()
            dialog.get_by_text("Keine lesbare Rückmeldung").wait_for()
            self.assertTrue(angekommen.is_set())
            for _ in range(3):  # erfolgreiche Abrufe, bevor der Server gespeichert hat
                seite.evaluate("route()")
                seite.wait_for_timeout(300)
                self.assertNotIn("Mila: Nicht bestellt", dialogtext(dialog))
                montag = seite.locator(".woche > li").filter(has=seite.get_by_role("link", name="Montag, 7. Dezember öffnen"))
                self.assertIn("Stand unbekannt", montag.get_by_role("button", name="Mila, Montag, 7. Dezember", exact=False).get_attribute("aria-label"))
            weiter.set()
            for faden in faeden:
                faden.join(15)
        for _ in range(3):  # Klärung per Kennung, danach frischer Stand
            seite.evaluate("route()")
            seite.wait_for_timeout(300)
        dialog.locator(".schnell > li", has_text="Mila: Bestellt").wait_for()

    def test_aelterer_abruf_ueberschreibt_neueren_stand_nicht(self):
        self.planen_einrichten()
        z = self.zustand
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-07")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Montag, 7. Dezember")
        angehalten = []
        seite.route("**/api/tag?datum=2026-12-07", lambda route: angehalten.append(route) if not angehalten else route.continue_())
        zeile = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        zeile.get_by_role("button", name="Bestellen").click()
        zeile.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("✓ Gebucht (Simulation)").wait_for()
        while not angehalten:  # erster Abruf nach der Bestellung (Inhalt "Bestellt") wird zurückgehalten
            seite.wait_for_timeout(50)
        z.speicher.sim_abbestellen("mila", "2026-12-07", z.jetzt())  # ein zweites Gerät bestellt ab
        z.daten = z.speicher.daten()
        seite.evaluate("route()")  # neuerer Abruf: "Abbestellt"
        dialog.locator(".schnell > li", has_text="Mila: Abbestellt").wait_for()
        angehalten[0].continue_()  # die ältere Antwort kommt jetzt an
        seite.wait_for_timeout(500)
        self.assertIn("Mila: Abbestellt", dialogtext(dialog))
        self.assertNotIn("Mila: Bestellt", dialogtext(dialog))

    # ---------- Review: Oberfläche (P2) ----------
    def test_fokus_bleibt_beim_nachladen_von_tag_bearbeiten(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        # Erst die Tagesansicht des 3. Dezember abwarten: Bis dahin steht noch "Heute" (30. November) mit einem
        # eigenen Knopf "Tag bearbeiten" da, und der Fokus landete auf dem falschen Tag.
        seite.wait_for_function("() => zustand.letzteDaten && zustand.letzteDaten.route.ansicht === 'tag'"
                                " && zustand.letzteDaten.daten.tag.datum === '2026-12-03'")
        seite.get_by_role("button", name="Tag bearbeiten").focus()
        seite.keyboard.press("Enter")
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        frueher = dialog.locator("[data-fokus='ausnahme-frueher_abholen']")
        frueher.focus()
        seite.evaluate("route()")  # dieselbe Aktualisierung wie der Zeitgeber
        seite.wait_for_timeout(400)
        self.assertEqual(seite.evaluate("document.activeElement.dataset.fokus"), "ausnahme-frueher_abholen")
        self.assertTrue(seite.evaluate("document.getElementById('tag-dialog').contains(document.activeElement)"))

    def test_loeschen_erhaelt_den_ausnahme_entwurf(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.get_by_role("heading", name="Ausnahme eintragen").wait_for()
        ausnahme_kinder_waehlen(seite, "jonas")
        ausnahme_tage_waehlen(seite, "2026-12-07")
        seite.locator("#a-notiz").fill("Notiz (erfunden)")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        speichern = seite.get_by_role("button", name="Speichern", exact=True)
        self.warte_bis(seite, lambda: not (speichern.is_disabled()), 'speichern.is_disabled()')
        ausnahme_schliessen(seite)
        ausnahme_loeschen(seite, seite.locator("section[aria-labelledby='ausnahmen-titel'] li").first)
        seite.get_by_text("Ausnahme gelöscht.").wait_for()
        ausnahme_formular(seite)
        self.assertEqual(ausnahme_kinder(seite), "jonas")
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-12-07")
        self.assertEqual(seite.locator("#a-notiz").input_value(), "Notiz (erfunden)")
        self.assertEqual(speichern.count(), 0)  # Vorschau überholt: neue Vorschau aus dem Entwurf
        self.assertIn("Bitte die Vorschau neu anzeigen", seite.locator("#ausnahme-dialog form").inner_text())
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        self.warte_bis(seite, lambda: not (speichern.is_disabled()), 'speichern.is_disabled()')

    def test_loeschbestaetigung_nennt_weiter_wirksame_ausnahme(self):
        self.planen_einrichten()
        z = self.zustand
        for nummer, zeit in enumerate(("08:30", "09:00")):
            z.speicher.ausnahme_anlegen({"art": "spaeter_bringen", "kind": "mila", "datum": "2026-12-07", "bringen": zeit},
                                        f"bringen-{nummer}-0001", z.jetzt())
        z.daten = z.speicher.daten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        liste = seite.locator("section[aria-labelledby='ausnahmen-titel']")
        eintrag = liste.locator("li", has_text="ab 09:00").filter(has_text="Mila")
        vorher = liste.locator("li").count()
        eintrag.get_by_role("button", name="Ausnahme löschen", exact=False).click()
        fenster = seite.get_by_role("dialog", name="Ausnahme löschen?")
        text = fenster.inner_text()
        self.assertIn("gelten weiter", text)
        self.assertIn("Mila", fenster.locator("li").inner_text())
        self.assertNotIn("Danach gilt", text)
        fenster.get_by_role("button", name="Behalten").click()
        fenster.wait_for(state="hidden")
        self.assertEqual(liste.locator("li").count(), vorher)  # „Behalten“ löscht nichts
        self.assertEqual(len(z.speicher.daten()["ausnahmen"]), len(z.daten["ausnahmen"]))

    def test_alte_antwort_401_beendet_neue_anmeldung_nicht(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        angehalten = []
        seite.route("**/api/essen/vorschau", lambda route: angehalten.append(route))
        seite.locator("#tag-dialog").get_by_role("button", name="Bestellen", exact=True).click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        seite.evaluate("sitzungAusblenden(); angemeldet('familie')")  # andere Anmeldung (Familienbildschirm)
        seite.get_by_role("link", name="Übersicht").wait_for()
        angehalten[0].fulfill(status=401, content_type="application/json", body=json.dumps({"fehler": "Bitte anmelden."}))
        seite.wait_for_timeout(400)
        self.assertEqual(seite.get_by_label("Zugangscode").count(), 0)  # keine Anmeldemaske

    def test_spaete_planungsantwort_ersetzt_andere_auswahl_nicht(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/heute")
        seite.get_by_role("link", name="Organisieren").wait_for()
        angehalten = []
        seite.route("**/api/planung", lambda route: angehalten.append(route) if not angehalten else route.continue_())
        seite.goto(self.basis + "/#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-07")  # Antwort wird absichtlich angehalten: nicht auf das Zeichnen warten
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=krank&kind=jonas&datum=2026-12-11")
        seite.locator("#a-wer").wait_for()
        angehalten[0].continue_()
        seite.wait_for_timeout(400)
        self.assertEqual(ausnahme_kinder(seite), "jonas")
        self.assertEqual(seite.locator("#a-datum").input_value(), "2026-12-11")
        # Zweite Variante: Planen wird nach einem Wechsel zur Woche nie mehr durch "Lädt …" ersetzt.
        ansicht_oeffnen(seite, "#/woche/2026-12-07")
        seite.get_by_role("heading", name="Woche", exact=True).wait_for()
        seite.evaluate("zeichnePlanen()")
        seite.wait_for_timeout(200)
        self.assertEqual(seite.get_by_text("Lädt …").count(), 0)
        self.assertTrue(seite.get_by_role("heading", name="Woche", exact=True).is_visible())

    def test_wochenrhythmus_speichern_sperrt_felder_und_pruefung_veraendert_nichts(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        seite.get_by_role("button", name="Montag bearbeiten").click()
        # Prüfung ohne Veränderung: Kita aus, Arbeitsende gelöscht, Speichern meldet den Fehler, Kita wieder an.
        kita = seite.locator("#r-mila-kita")
        bringen_vorher = seite.locator("#r-mila-bringen").input_value()
        kita.uncheck()
        seite.locator("#r-mama-bis").fill("")
        seite.locator("#r-mama-bis").dispatch_event("change")
        seite.get_by_role("button", name="Woche speichern").click()
        seite.get_by_text("Bitte Beginn und Ende angeben").wait_for()
        kita.check()
        self.assertTrue(kita.is_checked())  # springt nicht zurück
        self.assertEqual(seite.locator("#r-mila-bringen").input_value(), bringen_vorher)
        # Während des Speicherns sind die Felder gesperrt.
        seite.locator("#r-mama-bis").fill("16:00")
        seite.locator("#r-mama-bis").dispatch_event("change")
        angehalten = []
        seite.route("**/api/wochenrhythmus", lambda route: angehalten.append(route))
        seite.get_by_role("button", name="Woche speichern").click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        self.assertTrue(seite.locator("#r-mama-bis").is_disabled())
        self.assertIn("Wird gespeichert", seite.locator(".rhythmus").inner_text())
        angehalten[0].continue_()
        seite.get_by_text("Gespeichert. Gilt ab").wait_for()

    def test_wochenrhythmus_entwurf_bleibt_im_heimnetz_beim_wiederverbinden(self):
        # Codex-Review PR #15: Die Sperre der Planung bei Störungen gilt nur am Fernzugang. Im Heimnetz lädt das Wiederverbinden die
        # Ansicht nicht neu und sperrt nichts: Ungespeicherte Eingaben bleiben erhalten.
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        seite.get_by_role("button", name="Montag bearbeiten").click()
        seite.locator("#r-mama-bis").fill("15:45")
        seite.context.set_offline(True)
        seite.evaluate("() => window.dispatchEvent(new Event('offline'))")
        self.assertFalse(seite.evaluate("document.querySelector('main').inert"))
        seite.context.set_offline(False)
        with seite.expect_response(lambda r: "/api/sitzung" in r.url):
            seite.evaluate("() => window.dispatchEvent(new Event('online'))")
        self.assertEqual(seite.locator("#r-mama-bis").input_value(), "15:45")
        self.assertTrue(seite.get_by_role("button", name="Woche speichern").is_enabled())

    def test_umplanen_keine_vorschau_waehrend_des_speicherns(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        _, _, umplanen = self.umplanen_oeffnen(seite)
        umplanen.get_by_label("Beginn").fill("15:00")
        umplanen.get_by_label("Ende").fill("16:00")
        umplanen.get_by_role("button", name="Vorschau anzeigen").click()
        speichern = umplanen.get_by_role("button", name="Speichern")
        self.warte_bis(seite, lambda: not (speichern.is_disabled()), 'speichern.is_disabled()')
        angehalten = []
        seite.route("**/api/termine/*", lambda route: angehalten.append(route) if route.request.method == "PUT" else route.continue_())
        speichern.click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        self.assertTrue(umplanen.get_by_role("button", name="Vorschau anzeigen").is_disabled())
        angehalten[0].continue_()
        umplanen.get_by_text("✓ Gespeichert").wait_for()

    def test_umplanen_dialog_bei_doppelter_schrift(self):
        self.planen_einrichten()
        for breite in (320, 375):
            seite = self.seite(ELTERN, breite, 800, "light")
            _, _, umplanen = self.umplanen_oeffnen(seite)
            umplanen.get_by_role("button", name="Vorschau anzeigen").wait_for()
            seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
            seite.wait_for_timeout(100)
            breiten = seite.evaluate("(() => { const d = document.getElementById('termin-dialog'); return [d.scrollWidth, d.clientWidth]; })()")
            self.assertLessEqual(breiten[0], breiten[1], f"Umplanen bei 200 % und {breite} px")

    def test_einstellungen_eines_aelteren_formulars_loeschen_keine_frist(self):
        self.planen_einrichten()
        self.addCleanup(lambda: setattr(self.zustand, "einstellungen", type(self.zustand.einstellungen)()))
        seite_a = self.seite(ELTERN, *GROESSEN["pc"], "light")
        seite_b = self.seite(ELTERN, *GROESSEN["pc"], "light")
        for seite in (seite_a, seite_b):
            ansicht_oeffnen(seite, "#/profil/einstellungen")
            seite.locator("#bestellen_tage_vorher, [name=bestellen_tage_vorher]").first.wait_for()
            seite.wait_for_timeout(300)  # Einstellungen geladen
        seite_a.locator("[name=bestellen_tage_vorher]").fill("8")
        seite_a.locator("[name=bestellen_bis]").fill("07:30")
        seite_a.locator("[name=bestellen_tage_vorher]").locator("xpath=ancestor::form").get_by_role("button", name="Speichern").click()
        seite_a.get_by_text("Gespeichert.").wait_for()
        seite_b.locator("[name=kalender_max_alter_minuten]").fill("90")
        seite_b.locator("[name=kalender_max_alter_minuten]").locator("xpath=ancestor::form").get_by_role("button", name="Speichern").click()
        seite_b.get_by_text("Gespeichert.").wait_for()
        einst = self.zustand.einstellungen
        self.assertEqual((einst.bestellen_tage_vorher, einst.bestellen_bis.strftime("%H:%M"), einst.kalender_max_alter_minuten), (8, "07:30", 90))

    def test_aeltere_nachladung_ueberschreibt_neuere_rueckmeldung_nicht(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-11")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 11. Dezember")
        angehalten = []
        # Der Abruf nach Milas Bestellung (Ansicht und Dialog nutzen ihn gemeinsam) wird zurückgehalten.
        seite.route("**/api/tag?datum=2026-12-11", lambda route: angehalten.append(route) if not angehalten else route.continue_())
        mila = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        mila.get_by_role("button", name="Bestellen").click()
        mila.get_by_role("button", name="Jetzt bestellen").click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        jonas = dialog.locator(".schnell > li", has_text=nicht_bestellt("Jonas"))
        jonas.get_by_role("button", name="Bestellen").click()
        jonas.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("Unklar:").wait_for()
        seite.wait_for_timeout(300)  # Jonas' eigener Abruf ist durch
        for route in angehalten:  # Milas ältere Abrufe kommen erst jetzt an
            route.continue_()
        seite.wait_for_timeout(300)
        text = dialogtext(dialog)
        self.assertIn("Jonas: Stand unbekannt", text)
        self.assertIn("Unklar:", text)

    def umplanen_oeffnen(self, seite, groesse="pc"):
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        menue = dialog.get_by_role("button", name="Aktionen für Zahnarzt Praxis Beispiel")
        menue.focus()
        seite.keyboard.press("Enter")
        dialog.get_by_role("menuitem", name="Umplanen …").click()
        return dialog, menue, seite.locator("#termin-dialog")

    def test_umplanen_zeigt_laufendes_speichern_und_sperrt_abbrechen(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        _, _, umplanen = self.umplanen_oeffnen(seite)
        umplanen.get_by_label("Beginn").fill("15:00")
        umplanen.get_by_label("Ende").fill("16:00")
        umplanen.get_by_role("button", name="Vorschau anzeigen").click()
        speichern = umplanen.get_by_role("button", name="Speichern")
        self.warte_bis(seite, lambda: not (speichern.is_disabled()), 'speichern.is_disabled()')
        angehalten = []
        seite.route("**/api/termine/*", lambda route: angehalten.append(route) if route.request.method == "PUT" else route.continue_())
        speichern.click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        laufend = umplanen.get_by_role("button", name="Wird gespeichert …")
        self.assertTrue(laufend.is_disabled())
        self.assertTrue(umplanen.get_by_role("button", name="Abbrechen").is_disabled())
        seite.keyboard.press("Escape")
        self.assertTrue(umplanen.is_visible())  # Escape bricht das laufende Speichern nicht ab
        angehalten[0].continue_()
        umplanen.get_by_text("✓ Gespeichert. Neuer Zeitpunkt").wait_for()
        self.assertEqual(len(angehalten), 1)  # nur einmal gesendet

    def test_umplanen_abbrechen_gibt_fokus_an_den_termin_zurueck(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        dialog, menue, umplanen = self.umplanen_oeffnen(seite)
        umplanen.get_by_role("button", name="Vorschau anzeigen").wait_for()
        seite.keyboard.press("Escape")
        umplanen.wait_for(state="hidden")
        self.assertTrue(dialog.is_visible())
        for _ in range(40):  # Fokus wird nach dem Schließen zurückgegeben
            if seite.evaluate("document.activeElement?.classList.contains('menue-knopf')"):
                break
            seite.wait_for_timeout(50)
        self.assertEqual(seite.evaluate("document.activeElement.getAttribute('aria-label')"), "Aktionen für Zahnarzt Praxis Beispiel")

    def test_essensaktionen_gesperrt_solange_gesendet_wird(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-11")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 11. Dezember")
        angehalten = []
        seite.route("**/api/essen/bestellen", lambda route: angehalten.append(route))
        mila = dialog.locator(".schnell > li", has_text=nicht_bestellt("Mila"))
        mila.get_by_role("button", name="Bestellen").click()
        mila.get_by_role("button", name="Jetzt bestellen").click()
        self.warte_bis(seite, lambda: not (not angehalten), 'not angehalten')
        jonas = dialog.locator(".schnell > li", has_text=nicht_bestellt("Jonas"))
        self.assertTrue(jonas.get_by_role("button", name="Bestellen").is_disabled())
        angehalten[0].continue_()
        dialog.get_by_text("✓ Gebucht (Simulation)").wait_for()
        dialog.locator(".schnell > li", has_text="Mila: Bestellt").wait_for()  # nach dem Neuladen: Stand des Servers
        self.assertTrue(dialog.locator(".schnell > li", has_text=nicht_bestellt("Jonas")).get_by_role("button", name="Bestellen").is_enabled())

    def test_essen_fehlt_direkt_am_hinweis_klaeren(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, 320, 850, "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-03")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Donnerstag, 3. Dezember")
        # „Essen fehlt“ steht einmal beim Mittagessen, die Bestellung direkt daneben.
        self.assertEqual(dialog.get_by_text("Essen fehlt").count(), 1)
        dialog.locator(".essen-zeilen > li", has_text="Essen fehlt").get_by_role("button", name="Bestellen", exact=True).click()
        ja = dialog.get_by_role("button", name="Jetzt bestellen")
        ja.wait_for()
        self.assertEqual(seite.evaluate("document.activeElement.textContent"), "Jetzt bestellen")
        box = ja.bounding_box()
        self.assertTrue(0 <= box["y"] <= 850 - box["height"])

    def test_tagesdialog_bietet_bestellen_ohne_angezeigtes_gericht(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/tag/2026-12-02")
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Mittwoch, 2. Dezember")
        zeile = dialog.locator(".schnell > li", has_text="Mila: Noch kein Gericht angezeigt")
        zeile.get_by_role("button", name="Bestellen").click()
        zeile.get_by_role("button", name="Jetzt bestellen").wait_for()

    def test_erneut_versuchen_behaelt_vorausgefuellte_ausnahme(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/heute")
        seite.get_by_role("link", name="Organisieren").wait_for()
        versuche = []
        seite.route("**/api/planung", lambda route: (versuche.append(1), route.abort() if len(versuche) == 1 else route.continue_()))
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=frueher_abholen&kind=jonas&datum=2026-12-01&abholen=10:00")
        seite.get_by_role("button", name="Erneut versuchen").click()
        seite.get_by_role("heading", name="Ausnahme eintragen").wait_for()
        self.assertEqual(seite.locator("#a-art").input_value(), "frueher_abholen")
        self.assertEqual(ausnahme_kinder(seite), "jonas")

    def test_wochenrhythmus_vorlage_passt_zum_gueltigkeitsdatum(self):
        self.planen_einrichten()
        z = self.zustand
        version = copy.deepcopy(next(v for v in z.speicher.roh()["wochenrhythmus"]))
        version["gueltig_ab"] = "2026-12-14"
        version["eltern"]["mama"]["fr"] = [{"von": "08:00", "bis": "16:00"}]
        z.daten = z.speicher.rhythmus_speichern(version, z.jetzt())
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_role("heading", name="Wochenrhythmus", exact=True).wait_for()
        seite.get_by_role("button", name="Freitag bearbeiten").click()
        self.assertEqual(seite.locator("#r-mama-bis").input_value(), "16:00")
        seite.locator("#r-ab").fill("2026-12-07")
        seite.locator("#r-ab").dispatch_event("change")
        self.assertEqual(seite.locator("#r-mama-bis").input_value(), "14:00")
        self.assertIn("Vorlage: die Woche, die ab", seite.locator(".rhythmus").inner_text())

    def test_gespeicherte_ausnahme_wird_sichtbar_bestaetigt(self):
        self.planen_einrichten()
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen?art=krank&kind=mila&datum=2026-12-09")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        status = seite.get_by_text("✓ Gespeichert.")
        status.wait_for()
        self.assertIn("Gespeichert", seite.evaluate("document.activeElement.textContent"))
        self.assertTrue(status.is_visible())
        box = status.bounding_box()
        self.assertTrue(0 <= box["y"] <= GROESSEN["handy"][1])

    def test_kuechentablet_traegt_ausnahme_ein_aber_keinen_wochenrhythmus(self):
        # Entscheidung vom 07.12.2026: Am Küchentablet geht im Alltag alles, was Eltern können; nur die Ansicht ist anders.
        self.planen_einrichten()
        seite = self.seite(FAMILIE, 1024, 768, "light")
        self.assertEqual(seite.get_by_role("button", name="Dashboard").get_attribute("aria-pressed"), "true")
        self.assertEqual(seite.get_by_role("button", name="Tag bearbeiten").count(), 1)
        seite.get_by_role("link", name="Organisieren").click()
        seite.get_by_role("link", name="Ausnahmen", exact=True).click()
        ausnahme_formular(seite)
        seite.get_by_label("Was ist los?").select_option("krank")
        ausnahme_kinder_waehlen(seite, "jonas")
        ausnahme_tage_waehlen(seite, "2026-12-03")
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.locator(".vorschau-box").get_by_text("Jonas: Bleibt zuhause").wait_for()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("Gespeichert.", exact=False).first.wait_for()
        self.assertEqual(seite.locator("ul.ausnahmen > li", has_text="Do 3.12.").filter(has_text="Bleibt zuhause").count(), 1)
        ansicht_oeffnen(seite, "#/profil/einstellungen/wochenrhythmus")
        seite.get_by_text("Den Wochenrhythmus ändern die Eltern", exact=False).wait_for()
        self.assertEqual(seite.get_by_role("button", name="Woche speichern").count(), 0)

    def test_dashboard_knopf_wirkt_auch_ohne_browserspeicher(self):
        # Codex-Review PR #22: Ist der Browserspeicher gesperrt oder voll, gilt die Wahl trotzdem für die laufende Sitzung.
        kontext = self.browser.new_context(viewport={"width": 1024, "height": 768}, locale="de-DE")
        self.addCleanup(kontext.close)
        kontext.add_init_script("Storage.prototype.setItem = function () { throw new DOMException('voll', 'QuotaExceededError'); };")
        seite = kontext.new_page()
        seite.goto(self.basis + "/")
        seite.get_by_label("Zugangscode").fill(CODES[FAMILIE])
        seite.get_by_role("button", name="Anmelden").click()
        seite.locator(".abhol-uebersicht").wait_for()
        knopf = seite.get_by_role("button", name="Dashboard")
        knopf.click()
        self.assertEqual(knopf.get_attribute("aria-pressed"), "false")
        seite.locator(".layout").first.wait_for()
        self.assertEqual(seite.locator(".abhol-uebersicht").count(), 0)
        knopf.click()
        seite.locator(".abhol-uebersicht").wait_for()

    def test_dashboard_knopf_schaltet_die_ansicht_je_geraet(self):
        seite = self.seite(FAMILIE, 1024, 768, "light")
        knopf = seite.get_by_role("button", name="Dashboard")
        seite.locator(".abhol-uebersicht").wait_for()
        knopf.click()
        self.assertEqual(knopf.get_attribute("aria-pressed"), "false")
        seite.locator(".layout").first.wait_for()
        self.assertEqual(seite.locator(".abhol-uebersicht").count(), 0)
        seite.reload()  # gilt für dieses Gerät, auch nach dem Neuladen
        seite.locator(".layout").first.wait_for()
        self.assertEqual(seite.get_by_role("button", name="Dashboard").get_attribute("aria-pressed"), "false")
        seite.get_by_role("link", name="Profil").click()
        seite.get_by_label("Dashboard", exact=True).check()
        ansicht_oeffnen(seite, "#/heute")
        seite.locator(".abhol-uebersicht").wait_for()

    def test_dashboard_knopf_behaelt_den_entwurf_einer_ausnahme(self):
        # Review PR #22: Der Wechsel darf eine begonnene Eingabe nicht verwerfen. Der Hinweis unter der Notiz sagt, wer sie liest.
        self.planen_einrichten()
        for breite, hoehe in ((375, 812), (1024, 768)):
            with self.subTest(breite=breite):
                seite = self.seite(FAMILIE, breite, hoehe, "light")
                seite.get_by_role("heading", name="Heute").wait_for()
                seite.evaluate("location.hash = '#/organisieren/ausnahmen'")
                ausnahme_formular(seite)
                seite.locator("#a-art").wait_for()
                seite.locator("#a-art").select_option("krank")
                feld = seite.locator("#a-notiz").locator("xpath=..")
                self.assertIn("Nur für Eltern sichtbar", feld.inner_text())
                seite.locator("#a-art").select_option("frueher_abholen")
                self.assertIn("auf dem Küchentablet", feld.inner_text())
                seite.locator("#a-notiz").fill("Notiz (erfunden)")
                ausnahme_schliessen(seite)
                knopf = seite.get_by_role("button", name="Dashboard")
                vorher = knopf.get_attribute("aria-pressed")
                knopf.click()
                self.assertNotEqual(knopf.get_attribute("aria-pressed"), vorher)
                ausnahme_formular(seite)
                self.assertEqual(seite.locator("#a-notiz").input_value(), "Notiz (erfunden)")
                self.assertEqual(seite.locator("#a-art").input_value(), "frueher_abholen")

    def test_unterbrochene_abmeldung_sperrt_ansicht_bis_zur_bestaetigung(self):
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        seite.route("**/api/abmelden", lambda route: route.abort("internetdisconnected"))
        seite.get_by_role("link", name="Profil").click()
        seite.get_by_role("button", name="Abmelden").click()
        seite.get_by_text("Die Abmeldung ist noch offen.", exact=False).wait_for()
        self.assertFalse(seite.get_by_label("Zugangscode").is_visible())
        self.assertNotIn("Guthaben", seite.locator("main").inner_text())
        seite.reload()
        seite.get_by_text("Die Abmeldung ist noch offen.", exact=False).wait_for()
        seite.unroute("**/api/abmelden")
        seite.get_by_role("button", name="Erneut versuchen").click()
        seite.get_by_label("Zugangscode").wait_for()
        seite.get_by_label("Zugangscode").fill(CODES[FAMILIE])
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute").wait_for()
        self.assertNotIn("Guthaben", seite.locator("main").inner_text())

    def test_offene_abmeldung_wird_beim_start_und_zurueckkehren_fortgesetzt(self):
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        seite.route("**/api/abmelden", lambda route: route.abort("internetdisconnected"))
        seite.get_by_role("link", name="Profil").click()
        seite.get_by_role("button", name="Abmelden").click()
        seite.get_by_text("Die Abmeldung ist noch offen.", exact=False).wait_for()
        # Server wieder erreichbar: Der Start schließt die offene Abmeldung ohne Knopfdruck ab.
        seite.unroute("**/api/abmelden")
        seite.reload()
        seite.get_by_label("Zugangscode").wait_for()
        self.assertEqual(seite.evaluate("localStorage.getItem('homebase-abmeldung-ausstehend')"), None)
        # Zurückkehren in die App (z. B. nach der Anmeldung beim Fernzugang im Browser) setzt sie ebenfalls fort.
        seite.get_by_label("Zugangscode").fill(CODES[ELTERN])
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute").wait_for()
        seite.route("**/api/abmelden", lambda route: route.abort("internetdisconnected"))
        seite.get_by_role("link", name="Profil").click()
        seite.get_by_role("button", name="Abmelden").click()
        seite.get_by_text("Die Abmeldung ist noch offen.", exact=False).wait_for()
        seite.unroute("**/api/abmelden")
        seite.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        seite.get_by_label("Zugangscode").wait_for()

    def test_abmeldung_vom_fernzugang_abgelehnt_nennt_den_ausweg(self):
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        # Cloudflare Access mit abgelaufener Anmeldung: Umleitung zur Anmeldeseite bzw. 401 ohne Meldung von homebase.
        ablehnungen = [
            {"status": 302, "headers": {"Location": "https://anmeldung.example.org/login"}},
            {"status": 401, "content_type": "text/html", "body": "<html>Forbidden</html>"},
        ]
        for nummer, antwort in enumerate(ablehnungen):
            with self.subTest(status=antwort["status"]):
                seite.route("**/api/abmelden", lambda route, _anfrage=None, a=antwort: route.fulfill(**a))
                if nummer == 0:
                    seite.get_by_role("link", name="Profil").click()
                    seite.get_by_role("button", name="Abmelden").click()
                else:
                    seite.reload()  # der Start versucht die offene Abmeldung erneut
                seite.get_by_text("Der Fernzugang verlangt zuerst eine neue Anmeldung.", exact=False).wait_for()
                self.assertIn("bei Cloudflare an", seite.locator("main").inner_text())
                self.assertFalse(seite.get_by_label("Zugangscode").is_visible())
                self.assertNotIn("Guthaben", seite.locator("main").inner_text())
                seite.unroute("**/api/abmelden")
        seite.get_by_role("button", name="Erneut versuchen").click()
        seite.get_by_label("Zugangscode").wait_for()

    def test_anstoss_waehrend_laufender_abmeldung_wird_nachgeholt(self):
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        gehalten = []

        def erste_halten(route):  # nur der erste Versuch hängt, alle weiteren erreichen den Server
            if gehalten:
                route.continue_()
            else:
                gehalten.append(route)

        seite.route("**/api/abmelden", erste_halten)
        seite.get_by_role("link", name="Profil").click()
        with seite.expect_request("**/api/abmelden"):
            seite.get_by_role("button", name="Abmelden").click()
        for _ in range(200):  # der Route-Handler läuft erst bei der nächsten Rückfrage an den Browser
            if gehalten:
                break
            seite.evaluate("1")
        # Verbindung zurück, während der erste Versuch noch hängt; danach scheitert dieser.
        seite.evaluate("window.dispatchEvent(new Event('online'))")
        gehalten[0].abort("internetdisconnected")
        seite.get_by_label("Zugangscode").wait_for()
        self.assertEqual(seite.evaluate("localStorage.getItem('homebase-abmeldung-ausstehend')"), None)

    def test_offene_abmeldung_laeuft_browserweit_nur_einmal(self):
        erster = self.seite(ELTERN, *GROESSEN["handy"], "light")
        erster.route("**/api/abmelden", lambda route: route.abort("internetdisconnected"))
        erster.get_by_role("link", name="Profil").click()
        erster.get_by_role("button", name="Abmelden").click()
        erster.get_by_text("Die Abmeldung ist noch offen.", exact=False).wait_for()
        erster.unroute("**/api/abmelden")
        # Ein zweiter Tab startet mit der offenen Abmeldung; seine Anfrage hängt.
        zweiter = erster.context.new_page()
        gehalten = []
        zweiter.route("**/api/abmelden", lambda route: gehalten.append(route))
        with zweiter.expect_request("**/api/abmelden"):
            zweiter.goto(self.basis + "/")
        for _ in range(200):
            if gehalten:
                break
            zweiter.evaluate("1")
        # Der erste Tab versucht es erneut: Er wartet, bis der zweite fertig ist, statt parallel abzumelden.
        erster.get_by_role("button", name="Erneut versuchen").click()
        erster.get_by_text("Abmeldung läuft", exact=False).wait_for()
        wartet = "async () => (await navigator.locks.query()).pending.some((l) => l.name === 'homebase-abmeldung')"
        self.assertTrue(any(erster.evaluate(wartet) for _ in range(200)), "erster Tab wartet nicht auf den laufenden Versuch")
        self.assertEqual(erster.get_by_label("Zugangscode").count(), 0)
        gehalten[0].continue_()
        erster.get_by_label("Zugangscode").wait_for()
        zweiter.get_by_label("Zugangscode").wait_for()
        # Neue Sitzung im ersten Tab bleibt bestehen: Keine verspätete Abmeldeantwort löscht ihr Cookie.
        erster.get_by_label("Zugangscode").fill(CODES[ELTERN])
        erster.get_by_role("button", name="Anmelden").click()
        erster.get_by_role("heading", name="Heute").wait_for()
        erster.reload()
        erster.get_by_role("heading", name="Heute").wait_for()

    def test_abmeldung_ohne_schreibbaren_speicher_meldet_trotzdem_ab(self):
        seite = self.seite(ELTERN, *GROESSEN["handy"], "light")
        # Volle Speicherquote: Die Marke der offenen Abmeldung lässt sich nicht schreiben, Lesen geht weiter.
        seite.evaluate("""() => {
          const original = Storage.prototype.setItem;
          Storage.prototype.setItem = function (schluessel, wert) {
            if (schluessel === "homebase-abmeldung-ausstehend") throw new DOMException("voll", "QuotaExceededError");
            return original.call(this, schluessel, wert);
          };
        }""")
        seite.get_by_role("link", name="Profil").click()
        with seite.expect_response("**/api/abmelden"):
            seite.get_by_role("button", name="Abmelden").click()
        seite.get_by_label("Zugangscode").wait_for()
        seite.reload()
        seite.get_by_label("Zugangscode").wait_for()

    def test_wer_uebernimmt_traegt_im_fenster_ein_und_bleibt_in_der_uebersicht(self):
        # Entscheidung des Nutzers vom 26.12.2026: Eintragen, ohne die Übersicht zu verlassen; mit Folgen vor dem Speichern.
        self.planen_einrichten()
        z = self.zustand
        for breite, schema in ((375, "light"), (1366, "dark")):
            with self.subTest(breite=breite):
                seite = self.seite(ELTERN, breite, 812, schema)
                ansicht_oeffnen(seite, "#/tag/2026-12-03")
                vorher = len(z.speicher.daten()["ausnahmen"])
                dialog = seite.locator("#wer-dialog")
                seite.get_by_role("link", name="Wer übernimmt?").first.click()
                dialog.get_by_role("heading", name="Wer holt Jonas ab?").wait_for()
                self.pruefe_ohne_ueberlauf(seite, f"Wer übernimmt {breite}")
                # Ohne Wahl geht es nicht weiter.
                dialog.get_by_role("button", name="Weiter zur Vorschau").click()
                dialog.get_by_text("Bitte eine Person wählen.").wait_for()
                dialog.get_by_text("Papa", exact=True).click()
                dialog.get_by_label("Notiz (freiwillig)").fill("Notiz (erfunden)")
                # Verbindung weg: nichts gespeichert, Eingaben bleiben.
                seite.route("**/api/ausnahmen/vorschau", lambda route: route.abort())
                dialog.get_by_role("button", name="Weiter zur Vorschau").click()
                dialog.get_by_text("Es wurde nichts gespeichert").wait_for()
                seite.unroute("**/api/ausnahmen/vorschau")
                dialog.get_by_role("button", name="Weiter zur Vorschau").click()
                dialog.get_by_role("heading", name="Das ändert sich").wait_for()
                self.assertIn("Jonas · Andere Person holt ab", dialog.locator(".ausnahme-worum").inner_text())
                self.assertEqual(len(z.speicher.daten()["ausnahmen"]), vorher)  # die Vorschau speichert nichts
                # „Zurück“ behält die Eingaben.
                dialog.get_by_role("button", name="Zurück").click()
                self.assertTrue(dialog.get_by_role("radio", name="Papa").is_checked())
                self.assertEqual(dialog.locator("#wer-notiz").input_value(), "Notiz (erfunden)")
                dialog.get_by_role("button", name="Weiter zur Vorschau").click()
                speichern = dialog.get_by_role("button", name="Speichern")
                speichern.wait_for()
                if breite == 375:
                    # Der Plan ändert sich zwischen Vorschau und Speichern: neue Vorschau statt stiller Übernahme.
                    z.speicher.ausnahme_anlegen({"art": "krank", "kind": "jonas", "datum": "2026-12-03"}, "erfunden-1", z.jetzt())
                    z.daten = z.speicher.daten()
                    self.assertEqual(len(z.speicher.daten()["ausnahmen"]), vorher + 1)
                    speichern.click()
                    self.warte_bis(seite, lambda: dialog.locator("[role=alert]").inner_text().strip() != "", "Hinweis auf den geänderten Plan")
                    self.assertEqual(len(z.speicher.daten()["ausnahmen"]), vorher + 1)  # noch nicht gespeichert
                    seite.keyboard.press("Escape")
                    dialog.wait_for(state="hidden")
                    self.planen_einrichten()  # frischer Stand für die nächste Größe
                    continue
                speichern.dblclick()
                dialog.wait_for(state="hidden")
                self.warte_bis(seite, lambda: "Papa holt ab" in seite.locator("main").inner_text(), "neuer Plan in der Übersicht")
                self.assertEqual(seite.evaluate("location.hash"), "#/tag/2026-12-03")
                self.assertEqual(len(z.speicher.daten()["ausnahmen"]), vorher + 1)

    def test_ein_zeichen_je_kind_nennt_farbe_und_essensstand(self):
        # Entscheidung des Nutzers vom 26.12.2026: ein Zeichen je Kind mit Farbe oder Foto und einer Plakette für das Essen.
        self.planen_einrichten()
        self.zustand.speicher.kinderzeichen_setzen("mila", {"farbe": "pink"})
        seite = self.seite(ELTERN, *GROESSEN["pc"], "light")
        for pfad in ("/api/tag?datum=2026-12-01", "/api/woche?datum=2026-12-01"):
            antwort = seite.evaluate("async (p) => (await fetch(p)).json()", pfad)
            tage = [antwort["tag"], antwort["morgen"]] if antwort.get("tag") else antwort["tage"]
            for tag in filter(None, tage):
                self.assertEqual({k["id"]: (k["farbe"], k["foto"]) for k in tag["kinder"]}, {"mila": ("pink", None), "jonas": (None, None)})
        faelle = (({"status": "bestellt"}, "k-bestellt", "✓"), ({"status": "nicht_bestellt", "hinweis_art": "essen_fehlt"}, "k-fehlt", "!"),
                  ({"status": "bestellt", "hinweis_art": "mittagessen_pruefen"}, "k-klaeren", "!"), ({"status": "unbekannt"}, "k-unbekannt", "?"),
                  ({"status": "nicht_bestellt", "auftrag": {"aktion": "bestellen"}}, "k-laeuft", "…"), ({"status": "kein_essen_geplant"}, "k-neutral", None))
        for essen, klasse, plakette in faelle:
            with self.subTest(essen=essen):
                bild = seite.evaluate("""(essen) => {
                    const kinder = ['mila', 'jonas'].map((id, i) => ({ id, name: ['Mila', 'Jonas'][i], farbe: i ? null : 'pink', foto: null, essen }));
                    return kinder.map((k) => { const z = kindZeichen({ kinder }, k); return [z.className, z.querySelector('.kreis').className, z.querySelector('.kreis').textContent,
                      z.querySelector('.plakette')?.textContent ?? null, z.getAttribute('aria-hidden')]; }); }""", essen)
                self.assertEqual([z[0].split()[-1] for z in bild], [klasse] * 2)
                self.assertEqual([z[2:] for z in bild], [["M", plakette, "true"], ["J", plakette, "true"]])
                self.assertIn("farbe-pink", bild[0][1])
                self.assertNotIn("farbe-pink", bild[1][1])  # zwei Kinder teilen sich nie eine Farbe


if __name__ == "__main__":
    unittest.main()
