"""Automatisch bestellen (automatik.py): nur Anbieter-Simulator und erfundene Daten für zwei Kinder."""

import time
import unittest
from unittest.mock import patch
from datetime import date, datetime, timedelta

from homebase import automatik, regeln
from homebase.quellen import mensamax

from . import test_api
from .hilfen import ansicht_oeffnen
from .test_buchen import HANDY, PC, PFLICHT, BuchenBasis, browser_starten, sync_playwright
from .test_quellen import JETZT

ZIEL = date(2026, 12, 28)  # JETZT ist Donnerstag, 03.12.2026: Woche ab 30.11. plus 4 Wochen
WOCHE = [ZIEL + timedelta(days=i) for i in range(5)]  # Montag bis Freitag


class AutomatikBasis(BuchenBasis):
    def einschalten(self, **werte):
        status, antwort = self.api("PUT", "/api/essen/automatik", {"ein": True, "preis_max_cent": 400, **werte})
        self.assertEqual(status, 200, antwort)
        return antwort

    def krank(self, kind, datum, kennung):
        self.zustand.speicher.ausnahme_anlegen({"art": "krank", "kind": kind, "datum": datum}, kennung, JETZT)
        self.zustand.daten = self.zustand.speicher.daten()

    def gesendet(self):
        return sorted((k, t) for k, t, _ in self.anbieter.gesendet)


class Einstellung(AutomatikBasis):
    def test_standardmaessig_aus_und_nichts_wird_bestellt(self):
        status, antwort = self.api("GET", "/api/essen/automatik")
        self.assertEqual(status, 200)
        self.assertEqual((antwort["ein"], antwort["wochen_voraus"], antwort["preis_max_cent"], antwort["verfuegbar"]), (False, 4, None, True))
        self.assertIsNone(self.zustand.automatik_pruefen())
        self.assertEqual((self.anbieter.aufrufe, self.anbieter.lesen_aufrufe), ([], []))

    def test_einschalten_braucht_preisgrenze_und_gueltige_werte(self):
        for koerper in ({"ein": True}, {"ein": "ja", "preis_max_cent": 400}, {"wochen_voraus": 9}, {"wochen_voraus": 0},
                        {"preis_max_cent": 0}, {"preis_max_cent": 3.5}, {"unbekannt": 1}, {}):
            with self.subTest(koerper=koerper):
                status, _ = self.api("PUT", "/api/essen/automatik", koerper)
                self.assertEqual(status, 400)
        self.assertFalse(self.zustand.automatik.ein)

    def test_einstellung_bleibt_nach_neustart_erhalten(self):
        self.einschalten(wochen_voraus=6, preis_max_cent=450)
        gespeichert = automatik.laden(self.zustand.speicher.automatik_laden())
        self.assertEqual(gespeichert, automatik.Einstellung(ein=True, wochen_voraus=6, preis_max_cent=450))

    def test_kaputte_gespeicherte_einstellung_schaltet_aus_statt_den_start_zu_verhindern(self):
        self.assertEqual(automatik.laden({"ein": True, "wochen_voraus": 99}), automatik.Einstellung())
        self.assertEqual(automatik.laden({"ein": False, "neu_in_spaeterer_version": 1}), automatik.Einstellung())

    def test_nur_eltern(self):
        tablet = self.anmelden(test_api.FAMILIE)
        self.assertEqual(self.api("GET", "/api/essen/automatik", keks=tablet)[0], 403)
        self.assertEqual(self.api("PUT", "/api/essen/automatik", {"ein": False}, keks=tablet)[0], 403)
        self.assertEqual(self.api("GET", "/api/essen/automatik", keks=None)[0], 401)

    def test_kennung_der_automatik_ist_fuer_auftraege_von_hand_gesperrt(self):
        status, antwort = self.senden(("anna", date(2026, 12, 4)), anfrage_id=automatik.anfrage_id(ZIEL))
        self.assertEqual(status, 400, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        # Eine Statusabfrage verwirft die Kennung nicht (sonst liefe die Woche nie)
        self.assertEqual(self.api("GET", f"/api/essen/auftrag?id={automatik.anfrage_id(ZIEL)}")[0], 400)
        self.assertFalse(self.zustand.speicher.anfrage_verworfen(automatik.anfrage_id(ZIEL)))


class Lauf(AutomatikBasis):
    def test_bestellt_die_woche_in_vier_wochen_genau_einmal(self):
        self.einschalten()
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertIn([ZIEL], self.anbieter.lesen_aufrufe)  # Zielwoche zuerst gelesen
        self.assertEqual(self.gesendet(), sorted((k, t) for k in ("anna", "ben") for t in WOCHE))
        self.assertEqual({a["aktion"] for a in self.anbieter.aufrufe}, {"bestellen"})
        self.assertEqual(self.essen("anna", ZIEL)["status"], regeln.BESTELLT)
        # Wiederholung (nächste Minute, Neustart des Hintergrundlaufs): nichts doppelt
        self.spaeter(60)
        self.assertIsNone(self.zustand.automatik_pruefen())
        self.assertEqual(len(self.anbieter.gesendet), 10)
        _, antwort = self.api("GET", "/api/essen/automatik")
        ergebnis = antwort["ergebnisse"][0]
        self.assertEqual((ergebnis["woche"], len(ergebnis["gebucht"]), ergebnis["summe_cent"], ergebnis["fehler"]),
                         ("2026-12-28", 10, 3800, None))
        self.assertEqual(antwort["zielwoche"], "2027-01-04")  # nächster Lauf: Montag 07.12., Woche ab 04.01.
        self.assertTrue(antwort["naechster_lauf"].startswith("2026-12-07T06:30"))

    def test_wochen_im_voraus_einstellbar(self):
        self.einschalten(wochen_voraus=2)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual({t for _, t in self.gesendet()}, {date(2026, 12, 14) + timedelta(days=i) for i in range(5)})

    def test_ausnahmen_und_bereits_bestellte_tage_werden_nicht_bestellt(self):
        self.krank("anna", "2026-12-29", "ausnahme-0001")
        self.anbieter.bestellt = {("ben", ZIEL)}
        self.einschalten()
        self.zustand.automatik_pruefen()
        erwartet = {(k, t) for k in ("anna", "ben") for t in WOCHE} - {("anna", date(2026, 12, 29)), ("ben", ZIEL)}
        self.assertEqual(set(self.gesendet()), erwartet)

    def test_nie_abbestellen(self):
        # Kita-frei laut Ausnahme, aber in MensaMax bestellt: bleibt bestellt (Abbestellen bleibt bei den Eltern)
        self.krank("ben", "2026-12-30", "ausnahme-0002")
        self.anbieter.bestellt = {("ben", date(2026, 12, 30))}
        self.einschalten()
        self.zustand.automatik_pruefen()
        self.assertIn(("ben", date(2026, 12, 30)), self.anbieter.bestellt)
        self.assertNotIn("abbestellen", {a["aktion"] for a in self.anbieter.aufrufe})

    def test_preis_ueber_der_grenze_wird_nicht_bestellt(self):
        self.anbieter.preise = {ZIEL: 420}
        self.einschalten(preis_max_cent=400)
        self.zustand.automatik_pruefen()
        self.assertNotIn(ZIEL, {t for _, t in self.gesendet()})
        self.assertEqual(len(self.gesendet()), 8)
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        gruende = [n["grund"] for n in ergebnis["nicht_gebucht"] if n["datum"] == "2026-12-28"]
        self.assertEqual(len(gruende), 2)
        self.assertIn("über der Grenze", gruende[0])

    def test_preisaenderung_zwischen_lesen_und_klick_bestellt_nichts(self):
        lesen = self.anbieter.lesen

        def lesen_dann_teurer(*args, **kwargs):
            ergebnis = lesen(*args, **kwargs)
            self.anbieter.preise = {t: 390 for t in WOCHE}  # MensaMax ändert den Preis vor dem Klick
            return ergebnis

        self.anbieter.lesen = lesen_dann_teurer
        with patch.object(mensamax, "lesen", lesen_dann_teurer):
            self.einschalten()
            self.zustand.automatik_pruefen()
        self.assertEqual(self.anbieter.gesendet, [])
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertEqual(len(ergebnis["gebucht"]), 0)
        self.assertTrue(all("Preis" in n["grund"] for n in ergebnis["nicht_gebucht"]))

    def test_nicht_vor_montag_halb_sieben(self):
        self.einschalten()
        self.zustand.jetzt_fest = datetime(2026, 12, 7, 6, 29, tzinfo=regeln.ZEITZONE)
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=5))

        self.assertIsNone(self.zustand.automatik_pruefen())
        self.zustand.jetzt_fest = datetime(2026, 12, 7, 6, 30, tzinfo=regeln.ZEITZONE)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual({t for _, t in self.gesendet()}, {date(2027, 1, 4) + timedelta(days=i) for i in range(5)})

    def test_lesefehler_versucht_spaeter_erneut_und_gibt_dann_mit_grund_auf(self):
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."
        self.einschalten()
        self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
        self.assertIsNone(self.zustand.automatik_pruefen())  # Pause zwischen den Versuchen
        meldung = self.api("GET", "/api/essen/automatik")[1]["meldung"]
        self.assertIn("nicht vollständig lesbar", meldung)
        for _ in range(automatik.VERSUCHE - 2):
            self.spaeter(31)
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
        self.spaeter(31)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")  # letzter Versuch: Ergebnis mit Gründen
        self.assertEqual(self.anbieter.gesendet, [])
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertEqual(len(ergebnis["gebucht"]), 0)
        self.assertTrue(ergebnis["nicht_gebucht"])
        self.assertTrue(all("unbekannt" in n["grund"] for n in ergebnis["nicht_gebucht"]))
        self.spaeter(31)
        self.assertIsNone(self.zustand.automatik_pruefen())  # die Woche ist abgeschlossen

    def test_belegte_sperre_wartet_kurz_und_zaehlt_nicht_als_versuch(self):
        from homebase import abruf
        self.einschalten()
        with abruf.allein(self.zustand.datenordner):
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
        self.assertEqual(self.zustand._auto["versuche"], {})
        self.spaeter(3)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual(len(self.anbieter.gesendet), 10)


class Hintergrund(AutomatikBasis):
    def test_laeuft_im_hintergrund_ohne_dass_jemand_die_app_oeffnet(self):
        self.einschalten()
        self.zustand.hintergrund_starten(intervall=0.05)
        self.addCleanup(self.zustand.hintergrund_beenden)
        ende = time.monotonic() + 15
        while len(self.anbieter.gesendet) < 10 and time.monotonic() < ende:
            time.sleep(0.05)
        self.assertEqual(len(self.anbieter.gesendet), 10)
        time.sleep(0.2)  # weitere Runden des Hintergrundlaufs senden nichts mehr
        self.assertEqual(len(self.anbieter.gesendet), 10)


class OhneBuchen(AutomatikBasis):
    BUCHEN = False

    def test_ohne_schalter_buchen_bestellt_die_automatik_nie(self):
        self.einschalten()
        self.assertFalse(self.api("GET", "/api/essen/automatik")[1]["verfuegbar"])
        self.assertIsNone(self.zustand.automatik_pruefen())
        self.assertEqual((self.anbieter.aufrufe, self.anbieter.lesen_aufrufe), ([], []))


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class OberflaecheAutomatik(AutomatikBasis):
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

    def seite(self, groesse):
        kontext = self.browser.new_context(viewport={"width": groesse[0], "height": groesse[1]}, locale="de-DE")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(fehler, [], "JavaScript-Fehler auf der Seite"))
        seite.goto(f"http://127.0.0.1:{self.port}/")
        seite.get_by_label("Zugangscode").fill(test_api.CODES[test_api.ELTERN])
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute").wait_for()
        return seite

    def test_einschalten_im_profil_und_ergebnis_sehen(self):
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse)
                ansicht_oeffnen(seite, "#/profil/einstellungen")
                karte = seite.locator("#automatik")
                karte.get_by_text("Ausgeschaltet", exact=False).wait_for()
                seite.get_by_role("checkbox", name="Automatisch bestellen").check()
                seite.get_by_label("Wie weit im Voraus").select_option("3")
                seite.get_by_label("Preisgrenze je Essen (€)").fill("abc")
                karte.get_by_role("button", name="Automatik speichern").click()
                karte.get_by_text("Preisgrenze bitte als Betrag", exact=False).wait_for()
                seite.get_by_label("Preisgrenze je Essen (€)").fill("4,00")
                karte.get_by_role("button", name="Automatik speichern").click()
                karte.get_by_text("Gespeichert.").wait_for()
                self.assertEqual(self.zustand.automatik, automatik.Einstellung(ein=True, wochen_voraus=3, preis_max_cent=400))
                self.assertIn("Nächste Bestellung", karte.inner_text())
                breite = seite.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]")
                self.assertLessEqual(breite[0], breite[1], "waagerechtes Scrollen")
                self.api("PUT", "/api/essen/automatik", {"ein": False})
        self.einschalten(wochen_voraus=4)
        self.anbieter.preise = {ZIEL: 450}
        self.zustand.automatik_pruefen()
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        karte = seite.locator("#automatik")
        karte.get_by_text("Woche ab 28.12.2026", exact=False).wait_for()
        self.assertIn("8 bestellt", karte.inner_text())
        karte.locator("summary").first.click()
        self.assertIn("über der Grenze", karte.inner_text())


class Rechnung(unittest.TestCase):
    def test_zielwoche_und_faelligkeit(self):
        self.assertEqual(automatik.zielwoche(JETZT, 4), ZIEL)
        sonntag = datetime(2026, 12, 6, 23, 59, tzinfo=regeln.ZEITZONE)
        self.assertTrue(automatik.faellig(sonntag))  # am Montag verpasst: bis Sonntag nachgeholt
        self.assertEqual(automatik.zielwoche(sonntag, 4), ZIEL)
        self.assertFalse(automatik.faellig(datetime(2026, 12, 7, 6, 0, tzinfo=regeln.ZEITZONE)))
        self.assertEqual(automatik.naechster_lauf(JETZT, erledigt=True), datetime(2026, 12, 7, 6, 30, tzinfo=regeln.ZEITZONE))


if __name__ == "__main__":
    unittest.main()
