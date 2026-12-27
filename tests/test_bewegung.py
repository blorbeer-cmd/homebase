"""Bewegungen der Oberfläche (DESIGN.md, „Bewegungen“) in Handy- und PC-Breite. Nur Beispieldaten.

Bewegungen beginnen nur nach einer Bedienung, der neue Stand steht sofort da, und bei „Bewegung reduzieren“ wird höchstens überblendet.
"""

import tempfile
import threading
import unittest

from homebase import daten, server
from homebase.ansicht import ELTERN, FAMILIE

from . import test_oberflaeche

# Merkt sich, welche Elemente sich über Element.animate bewegt haben und womit.
ZAEHLER = """() => { window.bewegungen = []; const alt = Element.prototype.animate;
  Element.prototype.animate = function (schritte, ...rest) {
    window.bewegungen.push({ was: this.className || this.localName, eigenschaften: [...new Set(schritte.flatMap(Object.keys))] });
    return alt.call(this, schritte, ...rest); }; }"""


@unittest.skipIf(test_oberflaeche.sync_playwright is None and not test_oberflaeche.PFLICHT, "Playwright nicht installiert")
class Bewegung(unittest.TestCase):
    setUpClass = classmethod(test_oberflaeche.OberflaecheA6.setUpClass.__func__)
    tearDownClass = classmethod(test_oberflaeche.OberflaecheA6.tearDownClass.__func__)
    seite = test_oberflaeche.OberflaecheA6.seite

    def oeffnen(self, breite, hoehe, ruhig=False):
        seite = self.seite(ELTERN, breite, hoehe, "light")
        if ruhig:
            seite.emulate_media(reduced_motion="reduce")
        self.fertig(seite)
        seite.evaluate(ZAEHLER)
        return seite

    def fertig(self, seite):
        seite.wait_for_function("() => document.getAnimations().length === 0")

    def bewegt(self, seite):
        return [b["was"] for b in seite.evaluate("window.bewegungen")]

    def test_reiter_gleiten_nur_nach_einem_klick(self):
        for breite in (375, 1366):
            with self.subTest(breite=breite):
                seite = self.oeffnen(breite, 850)
                seite.evaluate("location.hash = '#/organisieren'")
                reiter = seite.get_by_role("navigation", name="Organisieren").get_by_role("link")
                reiter.first.wait_for()
                self.assertNotIn("gleiter", self.bewegt(seite))  # ohne Klick keine Bewegung
                anderer = seite.locator(".unter-reiter a:not([aria-current])").first
                ziel = anderer.inner_text()
                anderer.click()
                seite.wait_for_function("() => window.bewegungen.some((b) => b.was === 'gleiter')")
                self.assertEqual(seite.locator('.unter-reiter a[aria-current="page"]').inner_text(), ziel)
                self.fertig(seite)
                self.assertEqual(seite.locator(".gleiter, .ankommend").count(), 0)
                seite.evaluate("window.bewegungen.length = 0")
                seite.evaluate("async () => { await route(); }")  # Aktualisieren zeichnet neu, bewegt aber nichts
                self.assertEqual(self.bewegt(seite), [])

    def test_tag_klappt_aus_der_woche_auf_und_zurueck(self):
        for breite in (375, 1366):
            with self.subTest(breite=breite):
                seite = self.oeffnen(breite, 850)
                seite.evaluate("location.hash = '#/woche/2026-11-30'")
                tag = seite.locator('main a[href="#/tag/2026-11-30"]').first
                tag.wait_for()
                self.assertEqual(self.bewegt(seite), [])
                tag.click()
                seite.wait_for_function("() => window.bewegungen.some((b) => b.was === 'tag-rahmen')")
                self.assertTrue(seite.url.endswith("#/tag/2026-11-30"))
                self.fertig(seite)
                seite.evaluate("window.bewegungen.length = 0")
                self.zur_woche(seite)
                seite.wait_for_function("() => window.bewegungen.some((b) => b.was === 'tag-rahmen')")
                self.fertig(seite)
                self.assertEqual(seite.locator(".tag-rahmen").count(), 0)

    def test_tag_ist_waehrend_des_aufklappens_an_seinem_platz_bedienbar(self):
        # Hält jede Bewegung an und prüft, ob „Tag bearbeiten“ dort getroffen wird, wo es am Ende steht (Review PR #68).
        seite = self.persoenlich(375, 812)
        self.zur_woche(seite)
        seite.locator(".handy-wochenzeile").first.wait_for()
        self.fertig(seite)
        seite.evaluate("""() => { const alt = Element.prototype.animate; window.laeufe = [];
          Element.prototype.animate = function (...a) { const l = alt.apply(this, a); l.pause(); window.laeufe.push(l); return l; }; }""")
        seite.locator('.handy-wochenzeile a[href="#/tag/2026-12-02"]').first.click()
        seite.locator(".tag-rahmen").wait_for(state="attached")
        treffer = """(zeit) => { for (const l of window.laeufe) l.currentTime = zeit;
          const k = [...document.querySelectorAll("main button")].find((b) => b.textContent.includes("Tag bearbeiten")), r = k.getBoundingClientRect();
          return [k.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)), Math.round(r.x), Math.round(r.y)]; }"""
        staende = [seite.evaluate(treffer, zeit) for zeit in (0, 50, 200, 319)]
        self.assertEqual(staende, [staende[0]] * 4)
        self.assertTrue(staende[0][0])

    def test_rahmen_endet_nach_dem_scrollen_am_sichtbaren_ziel(self):
        seite = self.persoenlich(375, 480)
        seite.evaluate("""() => { window.ziele = []; const alt = Element.prototype.animate;
          Element.prototype.animate = function (s, ...a) { if (this.className === "tag-rahmen") window.ziele.push(parseFloat(s.at(-1).top), parseFloat(s.at(-1).height));
            return alt.call(this, s, ...a); }; }""")
        self.zur_woche(seite)
        zeile = seite.locator('.handy-wochenzeile a[href="#/tag/2026-12-04"]').first
        zeile.scroll_into_view_if_needed()
        self.assertGreater(seite.evaluate("window.scrollY"), 0)
        self.fertig(seite)
        seite.evaluate("window.ziele.length = 0")
        zeile.click()
        seite.wait_for_function("() => window.ziele.length === 2")
        self.assertAlmostEqual(seite.evaluate("window.ziele[0]"), seite.locator(".handy-wischflaeche").bounding_box()["y"], delta=1)
        self.fertig(seite)
        # Zurück: Die Woche beginnt oben, die Zeile von Freitag liegt unter dem Bildrand. Dann bewegt sich nichts.
        seite.evaluate("window.ziele.length = 0")
        self.zur_woche(seite)
        zeile.wait_for()
        self.fertig(seite)
        self.assertGreater(zeile.bounding_box()["y"], seite.locator("#handy-nav").bounding_box()["y"] - 24)
        self.assertEqual(seite.evaluate("window.ziele"), [])
        # Montag ist im Bild: Der Rahmen endet genau auf der Zeile.
        seite.locator('.handy-wochenzeile a').first.click()
        seite.wait_for_function("() => window.ziele.length === 2")
        self.fertig(seite)
        seite.evaluate("window.ziele.length = 0")
        self.zur_woche(seite)
        seite.wait_for_function("() => window.ziele.length === 2")
        self.assertAlmostEqual(seite.evaluate("window.ziele[0]"), seite.locator(".handy-wochenzeile").first.bounding_box()["y"], delta=1)

    def test_fenster_am_schmalen_kuechentablet_bleibt_in_der_mitte(self):
        seite = self.seite(FAMILIE, 600, 800, "light")
        seite.get_by_role("button", name="Tag bearbeiten").first.click()
        fenster = seite.locator("#tag-dialog")
        fenster.wait_for()
        self.fertig(seite)
        lage = fenster.bounding_box()
        self.assertLess(lage["width"], 580)  # Rand links und rechts, kein Blatt über die ganze Breite
        self.assertAlmostEqual(lage["x"] + lage["width"] / 2, 300, delta=10)  # Bildlaufleiste
        self.assertAlmostEqual(lage["y"] + lage["height"] / 2, 400, delta=1)
        self.dialog(seite)
        self.ziehen(seite, 200)
        self.assertTrue(seite.locator("#probe-dialog").evaluate("(d) => d.open"))

    def test_ohne_browserfunktionen_fuer_bewegungen_laeuft_alles_ohne_bewegung(self):
        # Ältere Browser, z. B. Safari vor 17.4, kennen checkVisibility nicht (Review PR #68).
        ohne = "delete Element.prototype.checkVisibility; delete Element.prototype.animate;"
        for breite in (375, 1366):
            with self.subTest(breite=breite):
                seite = self.persoenlich(breite, 812, vorab=ohne)
                self.zur_woche(seite)
                seite.locator(':is(.handy-wochenzeile, .woche > .tag) a[href="#/tag/2026-12-02"]').first.click()
                seite.get_by_role("button", name="Tag bearbeiten").first.click()
                seite.locator("#tag-dialog").wait_for()

    def zur_woche(self, seite):
        seite.locator('.handy-ansicht:has([data-gewaehlt]:text-is("Tag")), .unter-reiter a[href^="#/woche/"]').click()

    def test_bewegung_reduzieren_blendet_nur_ueber(self):
        seite = self.oeffnen(375, 812, ruhig=True)
        seite.evaluate("location.hash = '#/woche/2026-11-30'")
        seite.locator('main a[href="#/tag/2026-12-02"]').first.click()
        seite.wait_for_function("() => window.bewegungen.length > 0")
        self.zur_woche(seite)
        seite.locator(".handy-wochenzeile, .woche > .tag").first.wait_for()
        self.assertEqual({e for b in seite.evaluate("window.bewegungen") for e in b["eigenschaften"]}, {"opacity"})

    def test_menue_am_termin_waechst_aus_dem_knopf_und_bleibt_im_bild(self):
        for breite in (320, 1366):
            with self.subTest(breite=breite):
                seite = self.oeffnen(breite, 850)
                knopf = seite.locator(".menue-knopf").first
                knopf.click()
                menue = seite.get_by_role("menu").first
                menue.wait_for()
                self.fertig(seite)
                lage, k = menue.bounding_box(), knopf.bounding_box()
                self.assertGreaterEqual(lage["x"], 7.5)
                self.assertLessEqual(lage["x"] + lage["width"], breite - 7.5)
                ursprung = float(menue.evaluate("(m) => getComputedStyle(m).transformOrigin").split("px")[0])
                self.assertAlmostEqual(lage["x"] + ursprung, k["x"] + k["width"] / 2, delta=1.5)
                seite.keyboard.press("Escape")
                self.assertTrue(menue.evaluate("(m) => m.hidden") if menue.count() else True)

    def dialog(self, seite):
        seite.evaluate("""() => { const d = dialogHolen("probe-dialog");
          d.replaceChildren(el("div", { class: "dialog-head" }, el("h2", {}, "Probe"), kreuzKnopf()), el("p", {}, "Beispieltext"), el("p", {}, Array.from({ length: 12 }, () => [el("br"), "Beispieltext"]))); d.showModal(); }""")
        self.fertig(seite)
        return seite.locator("#probe-dialog")

    def ziehen(self, seite, weg):
        kopf = seite.locator("#probe-dialog h2").bounding_box()
        x, y = kopf["x"] + 5, kopf["y"] + 5
        seite.mouse.move(x, y)
        seite.mouse.down()
        for i in range(1, 9):
            seite.mouse.move(x, y + weg * i / 8)
            seite.wait_for_timeout(16)  # sonst zählt auch ein kurzer Zug als schneller Wisch
        seite.wait_for_timeout(120)
        seite.mouse.up()

    def test_fenster_kommt_am_handy_von_unten_und_laesst_sich_wegziehen(self):
        seite = self.oeffnen(375, 812)
        dialog = self.dialog(seite)
        lage = dialog.bounding_box()
        self.assertAlmostEqual(lage["y"] + lage["height"], 812, delta=1)
        self.assertAlmostEqual(lage["width"], 375, delta=1)
        self.ziehen(seite, 40)  # zu kurz: springt zurück
        self.fertig(seite)
        self.assertTrue(dialog.evaluate("(d) => d.open"))
        self.assertAlmostEqual(dialog.bounding_box()["y"], lage["y"], delta=1)
        # Ein Fenster, das gerade speichert, verhindert das Schließen.
        dialog.evaluate("(d) => d.addEventListener('cancel', (e) => e.preventDefault(), { once: true })")
        self.ziehen(seite, 150)
        self.assertTrue(dialog.evaluate("(d) => d.open"))
        self.fertig(seite)
        self.ziehen(seite, 150)
        self.assertFalse(dialog.evaluate("(d) => d.open"))
        self.fertig(seite)
        self.assertFalse(dialog.is_visible())

    def test_fenster_steht_am_pc_in_der_mitte_und_laesst_sich_nicht_ziehen(self):
        seite = self.oeffnen(1366, 850)
        dialog = self.dialog(seite)
        lage = dialog.bounding_box()
        self.assertAlmostEqual(lage["x"] + lage["width"] / 2, 683, delta=10)
        self.assertAlmostEqual(lage["y"] + lage["height"] / 2, 425, delta=10)
        self.ziehen(seite, 200)
        self.assertTrue(dialog.evaluate("(d) => d.open"))
        self.assertAlmostEqual(dialog.bounding_box()["y"], lage["y"], delta=1)

    def persoenlich(self, breite, hoehe, vorab=None):
        ordner = self.enterContext(tempfile.TemporaryDirectory())
        roh = daten.roh_laden()
        d = daten.pruefen(roh)
        z = server.Zustand(d, {FAMILIE: test_oberflaeche.CODES[FAMILIE]}, d["demo_jetzt"], ordner, iterationen=1000, basis_roh=roh,
                           personen_codes={"mama": "ui-persoenlich-mama", "papa": "ui-persoenlich-papa"})
        sv = server.erzeugen(z, "127.0.0.1", 0, protokoll=False)
        threading.Thread(target=sv.serve_forever, daemon=True).start()
        self.addCleanup(sv.server_close)
        self.addCleanup(sv.shutdown)
        kontext = self.browser.new_context(viewport={"width": breite, "height": hoehe}, locale="de-DE")
        self.addCleanup(kontext.close)
        if vorab:
            kontext.add_init_script(vorab)
        seite = kontext.new_page()
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(fehler, [], "JavaScript-Fehler auf der Seite"))
        seite.goto(f"http://127.0.0.1:{sv.server_address[1]}/")
        seite.get_by_label("Zugangscode").fill("ui-persoenlich-mama")
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Mein Tag", level=1).wait_for()
        self.fertig(seite)
        if not vorab:
            seite.evaluate(ZAEHLER)
        return seite

    def test_persoenlicher_zugang_umschalter_navigation_und_tageszeile(self):
        for breite in (375, 1366):
            with self.subTest(breite=breite):
                seite = self.persoenlich(breite, 812)
                self.zur_woche(seite)
                # Am Handy ist es ein Knopf ohne gleitende Markierung (Entscheidung des Nutzers vom 26.12.2026).
                seite.wait_for_function("(was) => was.every((k) => window.bewegungen.some((b) => b.was === k))", arg=["tag-rahmen"] if breite == 375 else ["gleiter", "tag-rahmen"])
                self.fertig(seite)
                seite.evaluate("window.bewegungen.length = 0")
                seite.locator(':is(.handy-wochenzeile, .woche > .tag) a[href="#/tag/2026-12-02"]').first.click()
                seite.wait_for_function("() => window.bewegungen.some((b) => b.was === 'tag-rahmen')")
                self.fertig(seite)
                seite.get_by_role("button", name="Tag bearbeiten").first.click()
                self.fertig(seite)
                self.assertAlmostEqual(seite.locator("#tag-dialog").bounding_box()["width"], 375 if breite == 375 else 640, delta=1)
                seite.keyboard.press("Escape")
                self.fertig(seite)
                if breite == 375:
                    seite.evaluate("window.bewegungen.length = 0")
                    seite.locator("#handy-nav").get_by_role("link", name="Essen").click()
                    seite.wait_for_function("() => window.bewegungen.some((b) => b.was === 'gleiter')")
                    self.fertig(seite)
                self.assertEqual(seite.locator(".gleiter, .ankommend, .tag-rahmen").count(), 0)

    def test_rahmen_des_tages_endet_beim_naechsten_ansichtswechsel(self):
        # Der Rahmen hängt am Dokument und darf nicht über der nächsten Ansicht weiterlaufen (Review PR #68).
        seite = self.persoenlich(375, 812)
        self.zur_woche(seite)
        seite.locator(".handy-wochenzeile").first.wait_for()
        self.fertig(seite)
        seite.evaluate("""() => { const alt = Element.prototype.animate;
          Element.prototype.animate = function (...a) { const l = alt.apply(this, a); if (this.className === "tag-rahmen") l.pause(); return l; }; }""")
        rahmen = seite.locator(".tag-rahmen")
        seite.locator('.handy-wochenzeile a[href="#/tag/2026-12-02"]').first.click()
        rahmen.wait_for(state="attached")
        seite.evaluate("async () => { await aktualisieren(); }")
        self.assertEqual(rahmen.count(), 1)  # Nachladen derselben Ansicht stört die Bewegung nicht
        seite.locator("#handy-nav").get_by_role("link", name="Essen").click()
        seite.locator("main[data-route^='#/organisieren/essen']").wait_for()
        self.assertEqual(rahmen.count(), 0)

    def test_markierung_der_handy_navigation_bleibt_beim_nachladen_und_zurueckwechseln_sichtbar(self):
        # Das Ziel ist während der Bewegung durchsichtig. Daraus darf nie die Farbe der Markierung werden (Review PR #68).
        seite = self.persoenlich(375, 812)
        seite.evaluate("""() => { const jetzt = performance.now(); performance.now = () => jetzt; const alt = Element.prototype.animate;
          Element.prototype.animate = function (...a) { const l = alt.apply(this, a); if (this.classList.contains("gleiter")) l.pause(); return l; }; }""")
        stand = """() => [...document.querySelectorAll('#handy-nav > .gleiter')].map((g) => getComputedStyle(g).backgroundColor)"""
        nav = seite.locator("#handy-nav")
        nav.get_by_role("link", name="Essen").click()
        nav.locator(".gleiter").wait_for(state="attached")
        farbe = seite.evaluate(stand)
        self.assertNotEqual(farbe, ["rgba(0, 0, 0, 0)"])
        seite.evaluate("async () => { document.querySelector('#handy-nav > .gleiter').id = 'erster'; await aktualisieren(); }")
        self.assertEqual(seite.evaluate(stand), farbe)
        self.assertEqual(nav.locator("#erster").count(), 1)  # dieselbe Markierung läuft weiter
        nav.get_by_role("link", name="Übersicht").click()
        seite.wait_for_function("() => document.querySelector('#handy-nav > .gleiter:not(#erster)')")
        self.assertEqual(seite.evaluate(stand), farbe)
        self.assertEqual(nav.locator(".ankommend").count(), 1)
        seite.evaluate("() => document.getAnimations().forEach((a) => a.finish())")
        self.fertig(seite)
        self.assertEqual(nav.locator(".gleiter, .ankommend").count(), 0)


if __name__ == "__main__":
    unittest.main()
