"""Wechsel zwischen Übersicht, Essen und Ausnahmen ohne Ladepause (Wunsch des Nutzers vom 26.12.2026).

Die Ansicht steht sofort aus dem Vorrat da (homebase/static/app.js) und folgt danach dem Server. Geprüft wird auch, dass der Vorrat nie einen
überholten Stand als gültig zeigt. Nur Simulator und erfundene Daten für zwei Kinder.
"""

from __future__ import annotations

import re
import threading
import unittest
from datetime import timedelta
from unittest.mock import patch

from . import test_essen_neu
from .hilfen import ansicht_oeffnen
from .test_buchen import FREITAG, HANDY, MONTAG, PC, PFLICHT, sync_playwright

ESSEN, AUSNAHMEN, HEUTE = "#/organisieren/essen", "#/organisieren/ausnahmen", "#/heute"
FERTIG = {ESSEN: "#essen-neu .wochenbloecke", AUSNAHMEN: ".ausnahmen-seite", HEUTE: ".uebersicht-kopf, .handy-kopf"}


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class Bereichswechsel(test_essen_neu.EssenNeu):
    setUpClass = classmethod(test_essen_neu.OberflaecheEssenNeu.setUpClass.__func__)
    tearDownClass = classmethod(test_essen_neu.OberflaecheEssenNeu.tearDownClass.__func__)
    seite = test_essen_neu.OberflaecheEssenNeu.seite
    browser_anmelden = test_essen_neu.OberflaecheEssenNeu.browser_anmelden
    zelle = test_essen_neu.OberflaecheEssenNeu.zelle

    def vorgeladen(self, seite):
        """Wartet, bis alle drei Bereiche im Vorrat liegen."""
        seite.wait_for_function("""() => ['/api/tag', '/api/planung', '/api/essen/status', '/api/essen/uebersicht']
            .every((p) => [...vorrat.keys()].some((k) => k.startsWith(p)))""")

    def essen_bereit(self, seite):
        """Lädt vor und liefert, ob Essen für das gewählte Datum im Vorrat liegt."""
        return seite.evaluate("async () => { await vorratLaden(); return [...vorrat.keys()].some((k) => k.startsWith('/api/essen/uebersicht')); }")

    def anhalten(self, seite, muster=r"/api/"):
        """Hält alle Antworten zurück; ``weiter()`` gibt sie frei."""
        gehalten, offen = [], []
        seite.route(re.compile(muster), lambda anfrage: anfrage.fallback() if offen else gehalten.append(anfrage))

        def weiter():
            offen.append(True)
            for anfrage in gehalten:
                anfrage.fallback()
        return weiter

    def wechseln(self, seite, ziel):
        """Wechselt den Bereich und liefert, ob die Ansicht im selben Schritt dasteht, ohne „Lädt …“."""
        return seite.evaluate("""async ([ziel, fertig]) => {
            location.hash = ziel;
            await new Promise((f) => addEventListener('hashchange', () => setTimeout(f, 50), { once: true }));
            return Boolean(document.querySelector(`#inhalt :is(${fertig})`)) && !document.querySelector('#inhalt .laedt');
        }""", [ziel, FERTIG[ziel]])

    def test_jeder_bereich_steht_da_bevor_der_server_antwortet(self):
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, person="mama")
                self.vorgeladen(seite)
                weiter = self.anhalten(seite)
                for ziel in (ESSEN, AUSNAHMEN, HEUTE, ESSEN):
                    self.assertTrue(self.wechseln(seite, ziel), ziel)
                    self.assertEqual(seite.evaluate("window.scrollY"), 0)
                self.assertIn("Nicht bestellt", self.zelle(seite, "anna", FREITAG).get_attribute("title"))
                weiter()
                seite.locator(f"#inhalt[data-route='{ESSEN}']").wait_for()

    def test_die_ansicht_folgt_danach_dem_server(self):
        seite = self.seite(HANDY)
        self.vorgeladen(seite)
        # Inzwischen auf einem anderen Gerät: Ben hat am Freitag Essen, Anna ist am Montag krank.
        self.anbieter.bestellt = {("ben", FREITAG)}
        self.stand_lesen(self.zustand.jetzt())
        self.ausnahme(art="krank", kind="anna", datum=MONTAG.isoformat())
        weiter = self.anhalten(seite)
        self.assertTrue(self.wechseln(seite, ESSEN))
        weiter()
        seite.locator(f'#essen-neu [data-quadrat="ben|{FREITAG}"][title*="Bestellt"]').wait_for()
        self.assertIn("Nicht bestellt", self.zelle(seite, "anna", FREITAG).get_attribute("title"))
        weiter = self.anhalten(seite)
        self.assertTrue(self.wechseln(seite, AUSNAHMEN))
        self.assertEqual(seite.locator("#inhalt .ausnahmen li").count(), 0)
        weiter()
        seite.locator("#inhalt .ausnahmen li", has_text="Anna").wait_for()

    def test_nach_einer_aenderung_nie_der_stand_davor(self):
        seite = self.seite(HANDY)
        self.vorgeladen(seite)
        seite.evaluate("""(datum) => api('/api/ausnahmen/vorschau', { method: 'POST',
            body: JSON.stringify({ ausnahme: { art: 'essen_verzicht', kind: 'anna', datum } }) }).catch(() => {})""", MONTAG.isoformat())
        self.assertEqual(seite.evaluate("vorrat.size"), 0)
        weiter = self.anhalten(seite)
        self.assertFalse(self.wechseln(seite, AUSNAHMEN))
        weiter()
        seite.locator(".ausnahmen-seite").wait_for()

    def test_antwort_von_vor_einer_aenderung_kommt_nicht_in_den_vorrat(self):
        seite = self.seite(HANDY)
        self.vorgeladen(seite)
        weiter = self.anhalten(seite, r"/api/planung")
        seite.evaluate("() => { window.alt = api('/api/planung'); vorratLeeren(); }")
        weiter()
        seite.evaluate("() => window.alt")
        self.assertFalse(seite.evaluate("vorrat.has('/api/planung')"))

    def test_ohne_verbindung_gilt_der_vorrat_nicht(self):
        seite = self.seite(HANDY)
        self.vorgeladen(seite)
        seite.route(re.compile("/api/"), lambda r: r.abort())
        self.wechseln(seite, ESSEN)
        seite.locator("#banner", has_text="Stand unbekannt").wait_for()
        self.assertEqual(self.zelle(seite, "anna", FREITAG).get_attribute("title"), "Stand unbekannt")
        self.assertEqual(seite.evaluate("vorrat.size"), 0)
        self.wechseln(seite, AUSNAHMEN)
        seite.get_by_text("Keine Verbindung. Planen ist gerade nicht möglich.").wait_for()

    def test_laufende_bestellung_kommt_nie_aus_dem_vorrat(self):
        seite = self.seite(HANDY)
        with self.zustand.auftrag_laufend("anzeige-0001", [("anna", FREITAG)]):
            seite.evaluate("() => { vorratLeeren(); return vorratLaden(); }")
            self.vorgeladen(seite)
        weiter = self.anhalten(seite)
        self.assertFalse(self.wechseln(seite, ESSEN))
        weiter()
        self.zelle(seite, "anna", FREITAG).wait_for()
        self.assertEqual(seite.locator("#bestellung-laeuft .lauf").count(), 0)

    def test_laufender_abruf_kommt_nie_aus_dem_vorrat(self):
        seite = self.seite(HANDY)
        begonnen, frei = threading.Event(), threading.Event()
        self.addCleanup(frei.set)
        lesen = self.anbieter.lesen

        def langsam(*angaben, **weitere):
            begonnen.set()
            frei.wait(20)
            return lesen(*angaben, **weitere)
        with patch("homebase.bestellkern.mensamax.lesen", langsam):
            seite.evaluate("(woche) => api('/api/quellen/mensamax/abrufen', { method: 'POST', body: JSON.stringify({ woche, anzahl: 1 }) })", MONTAG.isoformat())
            self.assertTrue(begonnen.wait(15))
            seite.evaluate("() => { vorratLeeren(); return vorratLaden(); }")
            self.vorgeladen(seite)
            self.assertEqual(seite.evaluate("JSON.parse(vorrat.get('/api/essen/status').roh).abruf.zustand"), "laeuft")
            frei.set()
            while self.zustand.mensamax_abruf_status()[1]["zustand"] == "laeuft":
                seite.wait_for_timeout(20)
        weiter = self.anhalten(seite)
        self.assertFalse(self.wechseln(seite, ESSEN))  # sonst stünde „Abruf läuft“ noch einen Moment da
        weiter()
        self.zelle(seite, "anna", FREITAG).wait_for()
        self.assertTrue(seite.locator("#abruf-laeuft").is_hidden())

    def test_gescheitertes_vorladen_sperrt_die_offene_ansicht_nicht(self):
        # Review PR #97, Runde 1: Am Fernzugang („Das ist mein Gerät“) sperrte ein Fehler beim Vorladen die Eingaben im Profil.
        seite = self.seite(HANDY, fernzugang=True)
        seite.evaluate("offlineErlauben(true)")
        ansicht_oeffnen(seite, "#/profil/fristen")
        feld = seite.locator("#inhalt :is(input, select, textarea)").first
        feld.wait_for(state="attached")
        faelle = {"500": lambda r: r.fulfill(status=500, body="kaputt"), "abgebrochen": lambda r: r.abort()}
        for name, antwort in faelle.items():
            with self.subTest(name):
                seite.route(re.compile("/api/planung"), antwort)
                seite.evaluate("() => { vorratLeeren(); return vorratLaden(); }")
                self.assertFalse(seite.evaluate("vorrat.has('/api/planung')"))
                self.assertFalse(seite.evaluate("inhalt.inert"))
                self.assertTrue(seite.locator("#banner").is_hidden())
                # Dieselbe Störung bei einer Anfrage der Ansicht selbst sperrt weiterhin.
                seite.evaluate("() => api('/api/planung').catch(() => {})")
                self.assertTrue(seite.evaluate("inhalt.inert"))
                seite.unroute(re.compile("/api/planung"))
                seite.evaluate("() => api('/api/planung')")
                self.assertFalse(seite.evaluate("inhalt.inert"))

    def test_nach_einem_abruf_in_essen_nie_der_stand_davor(self):
        # Review PR #97, Runde 1: Der Vorrat wurde während des Abrufs neu geladen und galt nach dessen Ende weiter.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"{ESSEN}/{FREITAG}")
        begonnen, weiter = threading.Event(), threading.Event()
        self.addCleanup(weiter.set)
        lesen = self.anbieter.lesen

        def langsam(*angaben, **weitere):
            begonnen.set()
            weiter.wait(20)
            return lesen(*angaben, **weitere)
        self.anbieter.bestellt = {("anna", FREITAG), ("ben", FREITAG)}
        with patch("homebase.bestellkern.mensamax.lesen", langsam):
            seite.locator("#abrufen").click()
            self.assertTrue(begonnen.wait(15))
            seite.wait_for_function("(p) => vorrat.has(p)", arg=f"/api/tag?datum={FREITAG}")
            weiter.set()
            seite.locator(f'#essen-neu [data-quadrat="anna|{FREITAG}"][title*="Bestellt"]').wait_for()
        weiter_lesen = self.anhalten(seite)
        seite.evaluate("(ziel) => { location.hash = ziel; }", f"#/tag/{FREITAG}")
        seite.wait_for_function("() => aktuelleRoute().ansicht === 'tag'")
        seite.wait_for_timeout(100)  # ein überholtes Bild stünde jetzt da; auf „nichts“ lässt sich nicht warten
        self.assertEqual(seite.locator("#inhalt").get_by_text("Essen fehlt").count(), 0)
        weiter_lesen()
        seite.locator("#inhalt").get_by_text("Tagesablauf").wait_for()
        self.assertEqual(seite.locator("#inhalt").get_by_text("Essen fehlt").count(), 0)

    def test_ende_eines_laufenden_auftrags_leert_den_vorrat(self):
        # Eine Bestellung kann ohne offene Anfrage weiterlaufen (App neu geöffnet, anderes Gerät). Ihr Ende zeigt erst der Status.
        seite = self.seite(HANDY)
        with self.zustand.auftrag_laufend("anzeige-0001", [("anna", FREITAG)]):
            seite.evaluate("() => { vorratLeeren(); return vorratLaden(); }")
            self.vorgeladen(seite)
            seite.evaluate("() => api('/api/essen/status')")
            self.assertTrue(seite.evaluate("vorrat.has('/api/planung')"))  # nichts Neues: Der Vorrat bleibt
            stand = self.zustand.bestellungen()
            stand["laufend"][0]["abgeschlossen"] = 1  # Kern 1.20.0: ein Tag ist bestätigt, der Auftrag läuft weiter
            with patch.object(self.zustand, "bestellungen", lambda: stand):
                seite.evaluate("() => api('/api/essen/status')")
                self.assertFalse(seite.evaluate("vorrat.has('/api/planung')"))
        seite.evaluate("() => api('/api/essen/status')")
        self.assertEqual(seite.evaluate("[...vorrat.keys()]"), ["/api/essen/status"])

    def test_jeder_bereich_beginnt_oben(self):
        # Review PR #97, Runde 3: Ausnahmen übernahm den Scrollstand der vorigen Ansicht.
        for i in range(24):
            self.ausnahme(art="krank", kind=("anna", "ben")[i % 2], datum=(MONTAG + timedelta(days=i)).isoformat())
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, person="mama")
                self.vorgeladen(seite)
                gescrollt = None  # Essen vor dem ersten Wechsel zu Ausnahmen
                for ziel in (ESSEN, AUSNAHMEN, HEUTE, AUSNAHMEN, ESSEN):
                    seite.evaluate("() => window.scrollTo(0, 400)")
                    if ziel == AUSNAHMEN and gescrollt is None:
                        gescrollt = seite.evaluate("window.scrollY")
                    self.assertTrue(self.wechseln(seite, ziel), ziel)
                    self.assertEqual(seite.evaluate("window.scrollY"), 0, ziel)
                self.assertGreater(gescrollt, 0)

    def test_woche_am_pc_beginnt_nach_essen_oben(self):
        # Review PR #97, Runde 7: Die Woche aus dem Vorrat übernahm den Scrollstand von Essen.
        seite = self.seite((1100, 500), person="mama")
        ansicht_oeffnen(seite, f"#/woche/{MONTAG}")
        self.assertTrue(self.essen_bereit(seite))
        self.wechseln(seite, ESSEN)
        seite.locator(f"#inhalt[data-route='{ESSEN}']").wait_for()
        seite.evaluate("() => window.scrollTo(0, 300)")
        self.assertGreater(seite.evaluate("window.scrollY"), 0)
        with seite.expect_response(re.compile("/api/woche")):
            seite.evaluate("(ziel) => { location.hash = ziel; }", f"#/woche/{MONTAG}")
        seite.locator(f"#inhalt[data-route='#/woche/{MONTAG}']").wait_for()
        self.assertEqual(seite.evaluate("window.scrollY"), 0)

    def test_angesprungener_tag_bleibt_nach_der_antwort_hervorgehoben(self):
        # Review PR #97, Runde 7: Der Abgleich mit dem Server nahm die Markierung sofort wieder weg.
        ziel = f"{ESSEN}/{FREITAG}?zurueck=tag&kind=anna"
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, person="mama")
                ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                self.assertTrue(self.essen_bereit(seite))
                weiter = self.anhalten(seite, r"/api/essen/")
                seite.evaluate("(ziel) => { location.hash = ziel; }", ziel)
                markiert = seite.locator("#essen-neu .ziel-tag")
                markiert.first.wait_for()  # aus dem Vorrat, bevor der Server geantwortet hat
                weiter()
                seite.wait_for_function("() => document.querySelector('#inhalt').dataset.route")  # Abgleich mit dem Server ist fertig
                self.assertGreater(markiert.count(), 0)
                markiert.first.wait_for(state="detached", timeout=4000)

    def test_ausnahmen_sind_bis_zur_antwort_nur_ein_bild(self):
        # Review PR #97, Runden 2 bis 4: Wer die Liste vor der Antwort bediente, konnte einen überholten Stand behalten.
        self.ausnahme(art="krank", kind="anna", datum=MONTAG.isoformat())
        for groesse, neues in ((HANDY, False), (PC, False), (HANDY, True)):
            with self.subTest(groesse=groesse, neues=neues):
                seite = self.seite(groesse, person="mama")
                self.vorgeladen(seite)
                if neues:  # von einem anderen Gerät: Die Antwort weicht vom Vorrat ab
                    self.ausnahme(art="krank", kind="ben", datum=MONTAG.isoformat())
                weiter = self.anhalten(seite)
                self.assertTrue(self.wechseln(seite, AUSNAHMEN))
                eintraege = seite.locator("#inhalt .ausnahmen li")
                self.assertEqual(eintraege.count(), 1)
                self.assertTrue(seite.evaluate("() => document.querySelector('.ausnahmen-seite').closest('[inert]') !== null"))
                self.assertEqual(seite.locator("#ausnahme-dialog").count(), 0)
                seite.get_by_text("Wird aktualisiert …").wait_for()
                self.assertLessEqual(seite.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
                weiter()
                seite.locator("#ausnahme-dialog").wait_for(state="attached")
                self.assertEqual(eintraege.count(), 2 if neues else 1)
                self.assertEqual(seite.locator("#inhalt [inert], #inhalt .bild-hinweis").count(), 0)
                seite.locator("#ausnahme-neu").click()
                seite.locator("#a-notiz").wait_for()

    def test_vorausgefuelltes_fenster_oeffnet_nach_der_antwort(self):
        seite = self.seite(HANDY, person="mama")
        self.vorgeladen(seite)
        weiter = self.anhalten(seite)
        seite.evaluate("(ziel) => { location.hash = ziel; }", f"{AUSNAHMEN}?art=krank&kind=ben&datum={FREITAG}")
        seite.locator("#inhalt .ausnahmen-seite").wait_for()
        self.assertEqual(seite.locator("dialog[open]").count(), 0)
        weiter()
        seite.locator("#ausnahme-dialog").wait_for()
        self.assertTrue(seite.locator("#a-kind-ben").is_checked())

    def test_nach_einer_stoerung_geht_erneut_versuchen_auch_am_fernzugang(self):
        # Review PR #97, Runde 4: Das Formular aus dem Vorrat ließ die Störung die ganze Seite sperren, der Knopf reagierte nicht.
        for fernzugang in (True, False):
            with self.subTest(fernzugang=fernzugang):
                seite = self.seite(HANDY, fernzugang=fernzugang)
                seite.evaluate("offlineErlauben(true)")
                self.vorgeladen(seite)
                seite.route(re.compile("/api/planung"), lambda r: r.abort())
                seite.evaluate("(ziel) => { location.hash = ziel; }", f"{AUSNAHMEN}?art=krank&kind=ben&datum={FREITAG}")
                seite.get_by_text("Keine Verbindung. Planen ist gerade nicht möglich.").wait_for()
                self.assertEqual(seite.locator("#inhalt .ausnahmen-seite").count(), 0)  # kein alter Stand ohne Hinweis
                seite.unroute(re.compile("/api/planung"))
                seite.get_by_role("button", name="Erneut versuchen").click()
                seite.locator("#ausnahme-dialog").wait_for()

    def test_geklaerter_auftrag_bleibt_nicht_als_unbekannt_stehen(self):
        # Review PR #97, Runde 5: Die Antwort auf eine Bestellung kommt erst an, wenn die Übersicht schon verlassen ist.
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                self.anbieter.bestellt = set()
                self.stand_lesen(self.zustand.jetzt())
                seite = self.seite(groesse)
                ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                gehalten = []
                seite.route(re.compile("/api/essen/bestellen"), lambda anfrage: gehalten.append(anfrage))
                seite.get_by_role("button", name="Für beide bestellen am Freitag, 4. Dezember").click()
                seite.get_by_role("dialog").get_by_role("button", name="Bestellen", exact=True).click()
                seite.get_by_text("Wird gesendet").first.wait_for()
                seite.keyboard.press("Escape")
                self.wechseln(seite, AUSNAHMEN)
                seite.locator("#ausnahme-dialog").wait_for(state="attached")
                gehalten[0].fallback()
                seite.wait_for_function("() => [...zustand.offeneAuftraege.values()].every((a) => a.geklaertUm !== null)")
                seite.wait_for_function("(p) => vorrat.has(p)", arg=f"/api/tag?datum={FREITAG}")
                with seite.expect_response(re.compile("/api/tag")):
                    seite.evaluate("(ziel) => { location.hash = ziel; }", f"#/tag/{FREITAG}")
                seite.wait_for_function("() => !zustand.offeneAuftraege.size")
                seite.locator("#inhalt").get_by_text("Tagesablauf").wait_for()
                seite.get_by_text("noch nicht bestätigt").wait_for(state="detached", timeout=3000)
                self.assertEqual(seite.locator("#inhalt").get_by_text("wird geklärt").count(), 0)

    def test_bestellknoepfe_folgen_dem_schalter_fuer_das_buchen(self):
        # Review PR #97, Runde 6: homebase wird mit geändertem HOMEBASE_BUCHEN neu gestartet, während die Seite in Ausnahmen steht.
        for groesse in (HANDY, PC):
            for buchen in (True, False):
                with self.subTest(groesse=groesse, buchen=buchen):
                    self.anbieter.bestellt = set()
                    self.stand_lesen(self.zustand.jetzt())
                    self.zustand.buchen = not buchen
                    seite = self.seite(groesse)
                    ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                    knopf = seite.get_by_role("button", name="Für beide bestellen am Freitag, 4. Dezember")
                    knopf.wait_for(state="detached" if buchen else "visible")
                    self.wechseln(seite, AUSNAHMEN)
                    self.zustand.buchen = buchen
                    pfad = f"/api/tag?datum={FREITAG}"
                    seite.evaluate("async () => { vorratLeeren(); await vorratLaden(); }")
                    self.assertTrue(seite.evaluate("(p) => vorrat.has(p)", pfad))
                    with seite.expect_response(re.compile("/api/tag")):
                        seite.evaluate("(ziel) => { location.hash = ziel; }", f"#/tag/{FREITAG}")
                    knopf.wait_for(state="visible" if buchen else "detached", timeout=3000)

    def test_abmelden_leert_den_vorrat(self):
        seite = self.seite(HANDY)
        self.vorgeladen(seite)
        ansicht_oeffnen(seite, "#/profil/konto")
        seite.get_by_role("button", name="Abmelden").click()
        seite.get_by_label("Zugangscode").wait_for()
        self.assertEqual(seite.evaluate("vorrat.size"), 0)


if __name__ == "__main__":
    unittest.main()
