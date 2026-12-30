"""Automatisch bestellen (automatik.py): nur Anbieter-Simulator und erfundene Daten für zwei Kinder."""

import threading
import time
import unittest
from unittest.mock import patch
from datetime import date, datetime, timedelta

from homebase import abruf, regeln, server
from homebase.bestellkern import automatik, buchungen as buchen, mensamax

from . import test_api
from .hilfen import ansicht_oeffnen
from .test_buchen import HANDY, PC, PFLICHT, BuchenBasis, browser_starten, sync_playwright
from .test_quellen import JETZT, MO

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
        for koerper in ({"ein": True}, {"ein": "ja", "preis_max_cent": 400}, {"wochen_voraus": 13}, {"wochen_voraus": 0},
                        {"preis_max_cent": 0}, {"preis_max_cent": 3.5}, {"unbekannt": 1}, {}):
            with self.subTest(koerper=koerper):
                status, _ = self.api("PUT", "/api/essen/automatik", koerper)
                self.assertEqual(status, 400)
        self.assertFalse(self.zustand.automatik.ein)

    def test_wochen_im_voraus_bis_zwoelf_erlaubt(self):
        self.einschalten(wochen_voraus=12, preis_max_cent=450)
        self.assertEqual(self.zustand.automatik.wochen_voraus, 12)

    def test_einstellung_bleibt_nach_neustart_erhalten(self):
        self.einschalten(wochen_voraus=6, preis_max_cent=450)
        gespeichert = automatik.laden(self.zustand.speicher.automatik_laden())
        self.assertEqual(gespeichert, automatik.Einstellung(ein=True, wochen_voraus=6, preis_max_cent=450))

    def test_kaputte_gespeicherte_einstellung_schaltet_aus_statt_den_start_zu_verhindern(self):
        self.assertEqual(automatik.laden({"ein": True, "wochen_voraus": 99}), automatik.Einstellung())
        self.assertEqual(automatik.laden({"ein": False, "neu_in_spaeterer_version": 1}), automatik.Einstellung())

    def test_altes_formular_schaltet_nicht_wieder_ein(self):
        alt = self.einschalten()
        basis = {k: alt[k] for k in ("ein", "wochen_voraus", "preis_max_cent")}
        self.api("PUT", "/api/essen/automatik", {"ein": False})  # anderes Gerät schaltet aus
        status, antwort = self.api("PUT", "/api/essen/automatik", {**basis, "preis_max_cent": 450, "basis": basis})
        self.assertEqual(status, 200, antwort)
        self.assertEqual(self.zustand.automatik, automatik.Einstellung(ein=False, wochen_voraus=4, preis_max_cent=450))

    def test_beschaedigte_gespeicherte_einstellung_verhindert_den_start_nicht(self):
        self.assertEqual(automatik.laden(["ein"]), automatik.Einstellung())
        for wert in ('["ein"]', "kein json"):
            with self.subTest(wert=wert):
                with self.zustand.speicher._verbindung() as db:
                    db.execute("INSERT OR REPLACE INTO meta VALUES ('automatik', ?)", (wert,))
                zustand = server.Zustand(None, dict(test_api.CODES), JETZT, self.ordner.name, basis_roh=self.roh, echt=True,
                                         buchen=True)
                self.assertEqual(zustand.automatik, automatik.Einstellung())

    def test_verlauf_zeigt_die_zuletzt_gelaufenen_wochen(self):
        sp = self.zustand.speicher
        for i in range(4):  # ältere Läufe mit acht Wochen Vorlauf (spätere Zielwochen)
            sp.bestellanfrage_speichern(automatik.anfrage_id(date(2027, 2, 1) + timedelta(weeks=i)), {"gebucht": [], "nicht_gebucht": [],
                                        "unklar": [], "summe_cent": 0}, JETZT - timedelta(days=30 - i))
        self.einschalten(wochen_voraus=1)
        self.zustand.automatik_pruefen()
        ergebnisse = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"]
        self.assertEqual(ergebnisse[0]["woche"], "2026-12-07")
        self.assertEqual(len(ergebnisse), 4)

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
        # Übersprungene Tage stehen je Kind und Tag mit Grund im Ergebnis
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        uebersprungen = {(u["kind"], u["datum"]): u["grund"] for u in ergebnis["uebersprungen"]}
        self.assertEqual(uebersprungen[("ben", "2026-12-28")], "schon bestellt")
        self.assertEqual(uebersprungen[("anna", "2026-12-29")], "bleibt zuhause")
        self.assertIn(("anna", "2027-01-02"), uebersprungen)  # Samstag ohne Kita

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

    def lesen_mit(self, nebenwirkung):
        """Ersetzt das Lesen bei MensaMax: nach dem Lesen passiert `nebenwirkung` (z. B. Profil ändert die Einstellung)."""
        lesen = self.anbieter.lesen

        def ersatz(*args, **kwargs):
            ergebnis = lesen(*args, **kwargs)
            nebenwirkung()
            return ergebnis

        muster = patch.object(mensamax, "lesen", ersatz)
        muster.start()
        self.addCleanup(muster.stop)

    def test_ausschalten_waehrend_des_lesens_bestellt_nichts(self):
        self.einschalten()
        self.lesen_mit(lambda: self.api("PUT", "/api/essen/automatik", {"ein": False}))
        self.assertEqual(self.zustand.automatik_pruefen(), "aus")
        self.assertEqual((self.anbieter.gesendet, self.zeilen()), ([], []))

    def test_gesenkte_preisgrenze_waehrend_des_lesens_gilt(self):
        self.einschalten()
        self.lesen_mit(lambda: self.api("PUT", "/api/essen/automatik", {"preis_max_cent": 300}))
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual(self.anbieter.gesendet, [])
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertTrue(all("über der Grenze" in n["grund"] for n in ergebnis["nicht_gebucht"]))

    def test_vor_jedem_klick_gelten_einstellung_und_neue_ausnahme(self):
        self.einschalten()
        geklickt = []

        def vor_klick(kind, tag):
            if not geklickt:  # unmittelbar vor dem ersten Klick: Krankmeldung für genau diesen Tag
                self.krank(kind, tag.isoformat(), "ausnahme-klick")
            elif len(geklickt) == 3:  # später: jemand senkt die Preisgrenze
                self.api("PUT", "/api/essen/automatik", {"preis_max_cent": 300})
            geklickt.append((kind, tag))

        self.anbieter.vor_hook = vor_klick
        self.zustand.automatik_pruefen()
        erster = geklickt[0]
        self.assertNotIn(erster, self.gesendet())
        self.assertEqual(len(self.gesendet()), 2)  # zweiter und dritter Klick, danach Preisgrenze zu niedrig
        gruende = {(b["kind"], b["datum"]): b["grund"] for b in self.zeilen() if b["zustand"] == "nicht_gebucht"}
        self.assertIn("Ausnahme", gruende[(erster[0], erster[1].isoformat())])
        self.assertTrue(any("Preisgrenze" in g for g in gruende.values()))

    def test_geaenderter_vorlauf_vor_dem_klick_sendet_nichts_fuer_die_alte_zielwoche(self):
        self.einschalten()
        geaendert = []

        def vor_klick(kind, tag):
            if not geaendert:
                geaendert.append(self.api("PUT", "/api/essen/automatik", {"wochen_voraus": 5})[0])

        self.anbieter.vor_hook = vor_klick
        self.zustand.automatik_pruefen()
        self.assertEqual(geaendert, [200])
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertTrue(all("Wie weit im Voraus" in b["grund"] for b in self.zeilen()))
        # Der alte Lauf hat nichts gesendet: Die neue Zielwoche (04.01.) läuft noch in derselben Kalenderwoche
        self.anbieter.vor_hook = None
        antwort = self.api("GET", "/api/essen/automatik")[1]
        self.assertEqual(antwort["zielwoche"], "2027-01-04")
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual({t for _, t in self.gesendet()}, {date(2027, 1, 4) + timedelta(days=i) for i in range(5)})

    def test_mensamax_beim_bestellen_nicht_erreichbar_versucht_es_erneut(self):
        self.einschalten()
        self.anbieter.seitenfehler = "Unbekannter Seitenaufbau."
        self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
        self.assertEqual(self.anbieter.gesendet, [])
        antwort = self.api("GET", "/api/essen/automatik")[1]
        self.assertEqual(antwort["ergebnisse"], [])  # noch kein Ergebnis: die Woche ist offen
        self.assertIn("nichts gesendet", antwort["meldung"])
        eintrag = next(p for p in self.zustand.speicher.protokoll() if p["quelle"] == "mensamax-automatik")
        self.assertFalse(eintrag["ok"])
        self.assertIn("0 gesendet", eintrag["meldung"])
        self.anbieter.seitenfehler = None
        self.spaeter(31)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual(len(self.anbieter.gesendet), 10)
        ergebnisse = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"]
        self.assertEqual([(e["woche"], len(e["gebucht"])) for e in ergebnisse], [("2026-12-28", 10)])

    def test_beim_letzten_versuch_nicht_erreichbar_heisst_stand_unbekannt(self):
        self.einschalten()
        self.anbieter.seitenfehler = "Unbekannter Seitenaufbau."
        for _ in range(automatik.VERSUCHE - 1):
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
            self.spaeter(31)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertEqual((len(ergebnis["unklar"]), ergebnis["nicht_gebucht"]), (10, []))

    def test_zwischen_lesen_und_klick_schon_bestellt_heisst_nicht_nicht_bestellt(self):
        self.einschalten()
        self.lesen_mit(lambda: self.anbieter.bestellt.add(("anna", ZIEL)))
        self.zustand.automatik_pruefen()
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertNotIn(("anna", "2026-12-28"), {(n["kind"], n["datum"]) for n in ergebnis["nicht_gebucht"]})
        self.assertIn(("anna", "2026-12-28", "schon bestellt"), {(u["kind"], u["datum"], u["grund"]) for u in ergebnis["uebersprungen"]})
        eintrag = next(p for p in self.zustand.speicher.protokoll() if p["quelle"] == "mensamax-automatik")
        self.assertIn("9 gesendet, 9 bestätigt", eintrag["meldung"])

    def test_hoechstens_ein_lauf_je_kalenderwoche(self):
        self.einschalten()
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.api("PUT", "/api/essen/automatik", {"wochen_voraus": 5})
        self.spaeter(5)
        self.assertIsNone(self.zustand.automatik_pruefen())
        self.assertEqual(len(self.anbieter.gesendet), 10)
        antwort = self.api("GET", "/api/essen/automatik")[1]
        self.assertTrue(antwort["naechster_lauf"].startswith("2026-12-07T06:30"))
        self.assertEqual(antwort["zielwoche"], "2027-01-11")
        self.zustand.jetzt_fest = datetime(2026, 12, 7, 6, 30, tzinfo=regeln.ZEITZONE)  # nächste Woche wieder
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual({t for _, t in self.gesendet()} - set(WOCHE), {date(2027, 1, 11) + timedelta(days=i) for i in range(5)})

    def test_abbruch_nach_dem_senden_zaehlt_als_lauf_der_woche(self):
        self.einschalten()
        setzen = self.zustand.speicher.automatik_woche_setzen

        def abbruch_beim_abschluss(wert):
            if wert.get("abgeschlossen"):
                raise RuntimeError("Prozess beendet")  # Abbruch nach den bestätigten Buchungen, vor der Wochenmarke
            setzen(wert)

        with patch.object(self.zustand.speicher, "automatik_woche_setzen", abbruch_beim_abschluss):
            with self.assertRaises(RuntimeError):
                self.zustand.automatik_pruefen()
        self.assertEqual(len(self.anbieter.gesendet), 10)
        self.zustand._auto["laeuft"] = False
        self.api("PUT", "/api/essen/automatik", {"wochen_voraus": 5})
        self.spaeter(5)
        self.assertIsNone(self.zustand.automatik_pruefen())  # dieselbe Kalenderwoche: kein zweiter kostenpflichtiger Lauf
        self.assertEqual(len(self.anbieter.gesendet), 10)

    def test_neustart_nach_der_planung_vor_dem_ersten_senden_versucht_die_zielwoche_erneut(self):
        self.einschalten()

        def abbruch_vor_dem_klick(kind, tag):
            raise SystemExit("Prozess beendet")  # Neustart: geplant, nichts gesendet, Lauf nicht abgeschlossen

        self.anbieter.vor_hook = abbruch_vor_dem_klick
        with self.assertRaises(SystemExit):
            self.zustand.automatik_pruefen()
        self.assertEqual(self.anbieter.gesendet, [])
        self.anbieter.vor_hook = None
        # Neuer Prozess: die Klärung schließt die ungesendeten Zeilen als nicht gebucht
        sp = self.zustand.speicher
        for b in self.zeilen(automatik.anfrage_id(ZIEL)):
            sp.buchung_setzen(b["anfrage_id"], b["kind"], b["datum"], "nicht_gebucht", "Nicht gesendet (Neustart).", JETZT)
        self.zustand._auto["laeuft"] = False
        self.assertFalse(self.zustand.automatik_woche_gelaufen(self.zustand.jetzt()))
        self.assertEqual(self.zustand.automatik_ziel(ZIEL), automatik.anfrage_id(ZIEL, 2))
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual(len(self.anbieter.gesendet), 10)
        # Gesendete Aufträge sperren die Zielwoche weiter
        self.assertIsNone(self.zustand.automatik_ziel(ZIEL))

    def test_vorlauf_geaendert_und_ein_tag_schon_bestellt_laesst_die_neue_woche_zu(self):
        self.einschalten()
        geaendert = []

        def vor_klick(kind, tag):
            if not geaendert:
                geaendert.append(self.api("PUT", "/api/essen/automatik", {"wochen_voraus": 5})[0])

        self.lesen_mit(lambda: self.anbieter.bestellt.add(("anna", ZIEL)))  # MensaMax lehnt diesen Tag schon vorher ab
        self.anbieter.vor_hook = vor_klick
        self.zustand.automatik_pruefen()
        self.assertEqual(self.anbieter.gesendet, [])
        self.anbieter.vor_hook = None
        self.assertEqual(self.api("GET", "/api/essen/automatik")[1]["zielwoche"], "2027-01-04")
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual({t for _, t in self.gesendet()}, {date(2027, 1, 4) + timedelta(days=i) for i in range(5)})

    def test_gesendet_und_ohne_zuordnung_geschlossen_aber_bestellt_heisst_stand_unbekannt(self):
        self.einschalten()
        self.anbieter.nebenwirkung = {("anna", ZIEL)}  # weitere Tage geändert: manuell zu prüfen
        self.zustand.automatik_pruefen()
        kennung = automatik.anfrage_id(ZIEL)
        # Gemeinsame Klärung: Erfolg lässt sich dem Auftrag nicht sicher zuordnen, Zeile wird als nicht gebucht geschlossen
        sp = self.zustand.speicher
        sp.buchung_setzen(kennung, "anna", ZIEL.isoformat(), "nicht_gebucht", "Nicht sicher zuzuordnen.", JETZT, nur_aus=("unklar",))
        buchen.ergebnis_erneuern(sp, self.zustand.daten, kennung, sp.bestellanfrage_laden(kennung), JETZT)
        self.assertIn(("anna", ZIEL), self.anbieter.bestellt)
        self.zustand.daten = sp.daten()
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertNotIn(("anna", "2026-12-28"), {(n["kind"], n["datum"]) for n in ergebnis["nicht_gebucht"]})
        grund = next(u["grund"] for u in ergebnis["unklar"] if (u["kind"], u["datum"]) == ("anna", "2026-12-28"))
        self.assertIn("MensaMax zeigt das Essen als bestellt", grund)

    def test_ausschalten_waehrend_der_pruefung_vor_dem_klick_stoppt_jede_spaetere_sendung(self):
        self.ausschalten_dazwischen("pruefung")

    def test_ausschalten_zwischen_gesendet_und_klick_wird_erst_nach_dem_klick_bestaetigt(self):
        self.ausschalten_dazwischen("klick")

    def ausschalten_dazwischen(self, stelle):
        self.einschalten()
        ablauf, faeden = [], []

        def ausschalten():
            self.assertEqual(self.api("PUT", "/api/essen/automatik", {"ein": False})[0], 200)
            ablauf.append("aus bestätigt")

        def dazwischen():
            if not faeden:  # Profil schaltet aus, während Prüfung bzw. Klick laufen
                faeden.append(threading.Thread(target=ausschalten))
                faeden[0].start()
                # Gezielt warten, bis die Anfrage auf die Sperre wartet (oder schon fertig ist): Ab dann gilt sie als gestellt.
                ende = time.monotonic() + 10
                while self.zustand._aus_wartet == 0 and faeden[0].is_alive() and time.monotonic() < ende:
                    time.sleep(0.005)
                self.assertTrue(self.zustand._aus_wartet > 0 or ablauf[-1:] == ["aus bestätigt"])

        scharf = []
        self.anbieter.vor_hook = lambda kind, tag: scharf.append(1)  # ab hier: Prüfung unmittelbar vor dem Klick
        gueltiger_plan = regeln.gueltiger_plan

        def plan(*args, **kwargs):
            if scharf and stelle == "pruefung":
                dazwischen()
            return gueltiger_plan(*args, **kwargs)

        def klick(kind, tag):
            if stelle == "klick":
                dazwischen()  # „gesendet“ ist gespeichert, der Klick steht noch aus
            ablauf.append("geklickt")

        self.anbieter.beim_klick = klick
        with patch.object(regeln, "gueltiger_plan", plan):
            self.zustand.automatik_pruefen()
            faeden[0].join(timeout=10)
        # Nach dem gestellten Ausschalten folgt kein weiterer Klick (das Ausschalten geht vor), und kein Klick kommt nach dessen
        # Bestätigung. Der laufende Klick zählt: Prüfung und Klick waren bei der Anfrage schon unter der Sperre.
        self.assertEqual(ablauf, ["geklickt", "aus bestätigt"])
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_preisaenderung_aus_altem_profil_stoppt_den_lauf_nicht(self):
        alt = {"ein": False, "wochen_voraus": 4, "preis_max_cent": None}  # Profil, geöffnet als die Automatik noch aus war
        self.einschalten()  # inzwischen vom anderen Elternteil eingeschaltet
        geaendert = []

        def klick(kind, tag):
            if not geaendert:  # während des Laufs: reine Preisänderung aus dem alten Profil (Schalter unverändert „aus“)
                faden = threading.Thread(target=lambda: geaendert.append(self.api(
                    "PUT", "/api/essen/automatik", {"ein": False, "wochen_voraus": 4, "preis_max_cent": 450, "basis": alt})[0]))
                faden.start()
                geaendert.append(faden)

        self.anbieter.beim_klick = klick
        self.zustand.automatik_pruefen()
        geaendert[0].join(timeout=10)
        self.assertEqual(geaendert[1:], [200])
        self.assertEqual(self.zustand.automatik, automatik.Einstellung(ein=True, wochen_voraus=4, preis_max_cent=450))
        self.assertEqual(len(self.anbieter.gesendet), 10)

    def test_abgelehntes_ausschalten_stoppt_den_lauf_nicht(self):
        self.einschalten()
        antworten = []

        faeden = []

        def klick(kind, tag):
            if not faeden:  # während des ersten Klicks: Ausschalten mit ungültiger Preisgrenze (wird abgelehnt)
                faeden.append(threading.Thread(target=lambda: antworten.append(
                    self.api("PUT", "/api/essen/automatik", {"ein": False, "preis_max_cent": 0})[0])))
                faeden[0].start()
                faeden[0].join(timeout=5)  # abgelehnt, bevor es auf die Sperre wartet (der Klick hält sie gerade)
                faeden.append(faeden[0].is_alive())

        self.anbieter.beim_klick = klick
        self.zustand.automatik_pruefen()
        faeden[0].join(timeout=10)
        self.assertFalse(faeden[1], "Die abgelehnte Änderung hat auf die Sperre gewartet (und Klicks blockieren können)")
        self.assertEqual(antworten, [400])
        self.assertEqual(self.zustand._aus_wartet, 0)
        self.assertTrue(self.zustand.automatik.ein)
        self.assertEqual(len(self.anbieter.gesendet), 10)

    def test_abbruch_vor_der_nachbereitung_zeigt_nach_dem_neustart_stand_unbekannt(self):
        self.einschalten()
        self.anbieter.seitenfehler_kinder = {"ben"}  # Bestellseite für Ben nicht lesbar, für Anna wird bestellt
        with patch.object(server.Zustand, "_automatik_nachbereiten", side_effect=RuntimeError("Prozess beendet")):
            with self.assertRaises(RuntimeError):
                self.zustand.automatik_pruefen()
        self.assertEqual({k for k, _ in self.gesendet()}, {"anna"})
        neu = server.Zustand(None, dict(test_api.CODES), self.zustand.jetzt(), self.ordner.name, basis_roh=self.roh, echt=True,
                             geheim_fabrik=lambda: self.ablage, buchen=True, buchen_fn=self.anbieter)
        self.assertIsNone(neu.automatik_pruefen())  # Woche schon gelaufen (Anna gesendet): kein neuer Lauf, aber nachbereitet
        ergebnis = neu.automatik_als_json()["ergebnisse"][0]
        self.assertEqual(len(ergebnis["gebucht"]), 5)
        self.assertNotIn("ben", {n["kind"] for n in ergebnis["nicht_gebucht"]})
        self.assertEqual({(u["kind"], u["datum"]) for u in ergebnis["unklar"]}, {("ben", t.isoformat()) for t in WOCHE})
        self.assertEqual(len(self.anbieter.gesendet), 5)  # nichts wiederholt

    def neustart(self, buchen_ein=True):
        return server.Zustand(None, dict(test_api.CODES), self.zustand.jetzt(), self.ordner.name, basis_roh=self.roh, echt=True,
                              geheim_fabrik=lambda: self.ablage, buchen=buchen_ein, buchen_fn=self.anbieter)

    def test_abbruch_ohne_sendung_zeigt_unlesbare_tage_als_stand_unbekannt_und_bleibt_wiederholbar(self):
        self.einschalten()
        self.anbieter.seitenfehler = "Unbekannter Seitenaufbau."  # Bestellseite nicht lesbar: nichts gesendet
        with patch.object(server.Zustand, "_automatik_nachbereiten", side_effect=RuntimeError("Prozess beendet")):
            with self.assertRaises(RuntimeError):
                self.zustand.automatik_pruefen()
        self.assertEqual(self.anbieter.gesendet, [])
        neu = self.neustart(buchen_ein=False)  # Buchen nach dem Neustart aus
        neu._nachlesen_zeit = time.monotonic()
        neu.buchungen_klaeren()
        self.assertIsNone(neu.automatik_pruefen())
        antwort = neu.automatik_als_json()
        ergebnis = antwort["ergebnisse"][0]
        werktage = {(k, t.isoformat()) for k in ("anna", "ben") for t in WOCHE}
        self.assertFalse(werktage & {(n["kind"], n["datum"]) for n in ergebnis["nicht_gebucht"]}, ergebnis["nicht_gebucht"])
        unklar = {(u["kind"], u["datum"]): u["grund"] for u in ergebnis["unklar"]}
        self.assertTrue(werktage <= set(unklar))
        self.assertTrue(all(unklar[p].startswith("Stand unbekannt") for p in werktage))
        self.assertIsNone(antwort["naechster_lauf"])  # Buchen aus: kein Termin angekündigt
        self.assertEqual(neu.automatik_ziel(ZIEL), automatik.anfrage_id(ZIEL, 2))  # nichts gesendet: neuer Versuch möglich

    def test_gleichzeitige_bestaetigung_wird_von_der_nachbereitung_nicht_ueberschrieben(self):
        self.einschalten()
        self.anbieter.nach_senden_defekt = {("anna", ZIEL)}  # Annas Montag gesendet, Ausgang offen
        with patch.object(server.Zustand, "_automatik_nachbereiten", side_effect=RuntimeError("Prozess beendet")):
            with self.assertRaises(RuntimeError):
                self.zustand.automatik_pruefen()
        neu = self.neustart()
        neu._nachlesen_zeit = time.monotonic()
        sp, kennung = neu.speicher, automatik.anfrage_id(ZIEL)
        laden = sp.bestellanfrage_laden
        klaerung = []

        def bestaetigen():  # wie buchen.klaeren nach einem lesbaren Abruf, in einem anderen Thread
            with sp.eine_transaktion():
                sp.buchung_setzen(kennung, "anna", ZIEL.isoformat(), "bestaetigt", None, JETZT, nur_aus=("gesendet", "unklar"))
                frueher = laden(kennung)
                buchen.ergebnis_erneuern(sp, neu.daten, kennung, {**frueher, "gebucht": [], "unklar": []}, JETZT)

        def laden_und_klaeren(anfrage_id):
            ergebnis = laden(anfrage_id)
            if not klaerung:  # die Klärung kommt, nachdem die Nachbereitung das Ergebnis gelesen hat
                klaerung.append(threading.Thread(target=bestaetigen))
                klaerung[0].start()
                klaerung[0].join(0.5)  # ohne gemeinsame Transaktion schreibt sie jetzt dazwischen
            return ergebnis

        with patch.object(sp, "bestellanfrage_laden", laden_und_klaeren):
            self.assertIsNone(neu.automatik_pruefen())
        klaerung[0].join(10)
        self.assertFalse(klaerung[0].is_alive())
        ergebnis = neu.automatik_als_json()["ergebnisse"][0]
        self.assertEqual(len(ergebnis["gebucht"]), 10)
        self.assertEqual(ergebnis["unklar"], [])

    def test_datenstand_nennt_die_automatik_nur_wenn_sie_bestellt(self):
        self.assertFalse(self.api("GET", "/api/tag")[1]["automatik"])
        self.einschalten()
        self.assertTrue(self.api("GET", "/api/tag")[1]["automatik"])
        self.assertTrue(self.api("GET", "/api/woche")[1]["automatik"])

    def test_ohne_buchen_wird_kein_termin_angekuendigt(self):
        self.einschalten()
        antwort = self.neustart(buchen_ein=False).automatik_als_json()
        self.assertTrue(antwort["ein"])
        self.assertIsNone(antwort["naechster_lauf"])
        self.assertIsNone(antwort["zielwoche"])

    def test_offener_auftrag_haelt_die_korrektur_unlesbarer_tage_nach_dem_neustart_nicht_auf(self):
        self.einschalten()
        self.anbieter.seitenfehler_kinder = {"ben"}  # Bestellseite für Ben nicht lesbar
        self.anbieter.nach_senden_defekt = {("anna", ZIEL)}  # Annas Montag gesendet, Ausgang offen
        with patch.object(server.Zustand, "_automatik_nachbereiten", side_effect=RuntimeError("Prozess beendet")):
            with self.assertRaises(RuntimeError):
                self.zustand.automatik_pruefen()
        neu = self.neustart()
        # Kein Nachlesen im Hintergrund während der Prüfung: Ein neuer, lesbarer Abruf würde die Tage zu Recht neu einordnen.
        neu._nachlesen_zeit = time.monotonic()
        neu.buchungen_klaeren()
        self.assertIsNone(neu.automatik_pruefen())
        kennung = automatik.anfrage_id(ZIEL)
        self.assertIn("unklar", {b["zustand"] for b in neu.speicher.buchungen(kennung)})  # Annas Montag bleibt offen
        ergebnis = neu.automatik_als_json()["ergebnisse"][0]
        self.assertNotIn("ben", {n["kind"] for n in ergebnis["nicht_gebucht"]})
        unklar = {(u["kind"], u["datum"]) for u in ergebnis["unklar"]}
        self.assertTrue({("ben", t.isoformat()) for t in WOCHE} <= unklar)
        self.assertIn(("anna", ZIEL.isoformat()), unklar)
        self.assertEqual(len(self.anbieter.gesendet), 5)  # nichts wiederholt

    def test_abbruch_im_browserlauf_behaelt_uebersprungene_tage_mit_grund(self):
        self.einschalten()
        self.krank("ben", "2026-12-30", "ausnahme-0002")

        class ProzessEnde(BaseException):
            pass

        def abbrechen(kind, tag):
            raise ProzessEnde()  # Prozess endet nach dem Vormerken als „gesendet“, vor dem Klick

        self.anbieter.beim_klick = abbrechen
        with self.assertRaises(ProzessEnde):
            self.zustand.automatik_pruefen()
        self.anbieter.beim_klick = None
        neu = self.neustart()
        # Kein Nachlesen im Hintergrund während der Prüfung: Ein neuer, lesbarer Abruf würde die Tage zu Recht neu einordnen.
        neu._nachlesen_zeit = time.monotonic()
        neu.buchungen_klaeren()
        self.assertIsNone(neu.automatik_pruefen())
        kennung = automatik.anfrage_id(ZIEL)
        sp = neu.speicher
        gesendet = [b for b in sp.buchungen(kennung) if b["gesendet"]]
        self.assertEqual(len(gesendet), 1)
        ergebnis = neu.automatik_als_json()["ergebnisse"][0]
        uebersprungen = {(u["kind"], u["datum"]): u["grund"] for u in ergebnis["uebersprungen"]}
        self.assertEqual(uebersprungen[("ben", "2026-12-30")], "bleibt zuhause")
        self.assertIn((gesendet[0]["kind"], gesendet[0]["datum"]), {(u["kind"], u["datum"]) for u in ergebnis["unklar"]})
        # Die gesendete Bestellung wird geklärt (wie buchen.klaeren nach einem Abruf): übersprungene Tage bleiben mit Grund stehen.
        self.assertTrue(sp.buchung_setzen(kennung, gesendet[0]["kind"], gesendet[0]["datum"], "bestaetigt", None, JETZT,
                                          nur_aus=("gesendet", "unklar")))
        frueher = sp.bestellanfrage_laden(kennung)
        buchen.ergebnis_erneuern(sp, neu.daten, kennung, {**frueher, "gebucht": [], "unklar": []}, JETZT)
        ergebnis = neu.automatik_als_json()["ergebnisse"][0]
        self.assertEqual({(u["kind"], u["datum"]): u["grund"] for u in ergebnis["uebersprungen"]}, uebersprungen)
        self.assertEqual(len(ergebnis["gebucht"]), 1)
        self.assertEqual(self.anbieter.gesendet, [])  # nie geklickt, nichts wiederholt

    def test_waehrend_des_laufs_stehen_geplante_tage_als_stand_unbekannt(self):
        self.einschalten()
        self.krank("ben", "2026-12-30", "ausnahme-0002")
        gesehen = []

        def ansehen(kind, tag):
            if not gesehen:
                gesehen.append(self.zustand.automatik_als_json()["ergebnisse"][0])

        self.anbieter.vor_hook = ansehen
        self.zustand.automatik_pruefen()
        laufend = gesehen[0]
        self.assertEqual(laufend["nicht_gebucht"], [])
        self.assertEqual(len(laufend["unklar"]), 9)
        self.assertIn(("ben", "2026-12-30", "bleibt zuhause"), {(u["kind"], u["datum"], u["grund"]) for u in laufend["uebersprungen"]})
        fertig = self.zustand.automatik_als_json()["ergebnisse"][0]
        self.assertEqual((len(fertig["gebucht"]), fertig["unklar"]), (9, []))

    def test_kontowechsel_nach_dem_senden_heisst_stand_unbekannt(self):
        self.einschalten()
        self.anbieter.nach_senden_defekt = {("anna", ZIEL)}  # Folgeabruf nach dem Senden scheitert
        # Kein Nachlesen im Hintergrund während der Prüfung: Es würde den Tag manchmal vor dem Kontowechsel bestätigen.
        self.zustand._nachlesen_zeit = time.monotonic()
        self.zustand.automatik_pruefen()
        kennung = automatik.anfrage_id(ZIEL)
        sp = self.zustand.speicher
        # Wie buchen.klaeren nach einem Kontowechsel im Familienprofil: Abschluss zur Klärung im alten Konto
        self.assertTrue(sp.buchung_setzen(kennung, "anna", ZIEL.isoformat(), "nicht_gebucht",
                                          "Das MensaMax-Konto des Kindes wurde nach dem Senden geändert – der Ausgang ist nur in "
                                          "MensaMax (altes Konto) zu klären.", JETZT, nur_aus=("gesendet", "unklar"), manuell=True))
        buchen.ergebnis_erneuern(sp, self.zustand.daten, kennung, sp.bestellanfrage_laden(kennung), JETZT)
        self.zustand.daten = sp.daten()
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertNotIn(("anna", "2026-12-28"), {(n["kind"], n["datum"]) for n in ergebnis["nicht_gebucht"]})
        grund = next(u["grund"] for u in ergebnis["unklar"] if (u["kind"], u["datum"]) == ("anna", "2026-12-28"))
        self.assertTrue(grund.startswith("Stand unbekannt"), grund)
        self.assertIn("Konto", grund)

    def test_verkuerzter_vorlauf_laesst_die_ungesendete_zielwoche_fuer_spaeter_offen(self):
        self.einschalten()
        geaendert = []

        def vor_klick(kind, tag):
            if not geaendert:
                geaendert.append(self.api("PUT", "/api/essen/automatik", {"wochen_voraus": 3})[0])

        self.anbieter.vor_hook = vor_klick
        self.zustand.automatik_pruefen()  # Ziel 28.12.: vor dem ersten Klick auf 3 Wochen verkürzt, nichts gesendet
        self.anbieter.vor_hook = None
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")  # Ersatzlauf derselben Woche für den 21.12.
        self.assertEqual({t for _, t in self.gesendet()}, {date(2026, 12, 21) + timedelta(days=i) for i in range(5)})
        self.zustand.jetzt_fest = datetime(2026, 12, 7, 6, 30, tzinfo=regeln.ZEITZONE)  # nächster Montag: wieder der 28.12.
        self.assertEqual(self.api("GET", "/api/essen/automatik")[1]["zielwoche"], "2026-12-28")
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual({t for _, t in self.gesendet()} - {date(2026, 12, 21) + timedelta(days=i) for i in range(5)}, set(WOCHE))

    def test_waehrend_des_laufs_steht_die_laufende_zielwoche_da(self):
        self.einschalten()
        gesehen = []

        def vor_klick(kind, tag):
            if self.anbieter.gesendet and not gesehen:  # zwischen zwei Klicks
                gesehen.append(self.api("GET", "/api/essen/automatik")[1])

        self.anbieter.vor_hook = vor_klick
        self.zustand.automatik_pruefen()
        self.assertTrue(gesehen[0]["laeuft"])
        self.assertEqual(gesehen[0]["laufende_zielwoche"], "2026-12-28")
        antwort = self.api("GET", "/api/essen/automatik")[1]
        self.assertEqual((antwort["laeuft"], antwort["laufende_zielwoche"]), (False, None))

    def test_offener_anderer_auftrag_heisst_stand_unbekannt(self):
        sp = self.zustand.speicher
        sp.buchung_planen("hand-00001", "bestellen", [("anna", ZIEL.isoformat(), 380)], JETZT, sp.mensamax_kennzeichen())
        sp.buchung_senden("hand-00001", "anna", ZIEL.isoformat(), JETZT)
        sp.buchung_setzen("hand-00001", "anna", ZIEL.isoformat(), "unklar", "nicht lesbar", JETZT, nur_aus=("gesendet",))
        self.zustand._nachlesen_zeit = time.monotonic()
        self.einschalten()
        self.zustand.automatik_pruefen()
        self.assertNotIn(("anna", ZIEL), self.gesendet())
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertNotIn(("anna", "2026-12-28"), {(n["kind"], n["datum"]) for n in ergebnis["nicht_gebucht"]})
        grund = next(u["grund"] for u in ergebnis["unklar"] if (u["kind"], u["datum"]) == ("anna", "2026-12-28"))
        # Gemeinsamer Kern (Paket 3): Ein Abruf, der nicht nach dem offenen Senden liegt, zeigt den Tag schon als „Stand unbekannt“.
        self.assertIn("Stand unbekannt", grund)

    def test_in_homebase_abbestellte_tage_bleiben_aus_bis_sie_wieder_bestellt_sind(self):
        self.stand_lesen(JETZT - timedelta(minutes=30), wochen=[ZIEL])
        beide = (("anna", ZIEL), ("ben", ZIEL))
        for nr, (paare, aktion) in enumerate(((beide, "bestellen"), (beide, "abbestellen"), (beide[1:], "bestellen"))):
            status, antwort = self.senden(*paare, aktion=aktion, anfrage_id=f"hand-{nr:05d}")
            self.assertEqual(status, 201, antwort)
            self.spaeter()
        von_hand = len(self.anbieter.gesendet)
        self.einschalten()
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual({(k, t) for k, t, _ in self.anbieter.gesendet[von_hand:]}, {(k, t) for k in ("anna", "ben") for t in WOCHE[1:]})
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        gruende = {(u["kind"], u["datum"]): u["grund"] for u in ergebnis["uebersprungen"]}
        self.assertEqual((gruende[("anna", "2026-12-28")], gruende[("ben", "2026-12-28")]), ("in homebase abbestellt", "schon bestellt"))
        self.assertEqual(self.senden(("anna", ZIEL), anfrage_id="hand-00009")[0], 201)  # von Hand jederzeit wieder bestellbar
        self.assertIn(("anna", ZIEL), self.anbieter.bestellt)

    def test_terminanzeige_ueberspringt_erledigte_zielwochen(self):
        self.einschalten()
        self.zustand.automatik_pruefen()  # diese Woche: 28.12.
        self.zustand.speicher.bestellanfrage_speichern(automatik.anfrage_id(date(2027, 1, 4)), {"gebucht": [], "nicht_gebucht": [],
                                                       "unklar": [], "summe_cent": 0}, JETZT)
        antwort = self.api("GET", "/api/essen/automatik")[1]
        self.assertTrue(antwort["naechster_lauf"].startswith("2026-12-14T06:30"))
        self.assertEqual(antwort["zielwoche"], "2027-01-11")

    def test_nicht_vor_montag_halb_sieben(self):
        self.einschalten()
        self.zustand.jetzt_fest = datetime(2026, 12, 7, 6, 29, tzinfo=regeln.ZEITZONE)
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=5))
        antwort = self.api("GET", "/api/essen/automatik")[1]
        self.assertTrue(antwort["naechster_lauf"].startswith("2026-12-07T06:30"))  # derselbe Montag, nicht eine Woche später
        self.assertEqual(antwort["zielwoche"], "2027-01-04")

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
        # Ohne lesbaren Anbieterstand nie „nicht bestellt“, sondern „Stand unbekannt“ (je Kind und Tag)
        self.assertEqual(ergebnis["nicht_gebucht"], [])
        self.assertEqual(len(ergebnis["unklar"]), 10)
        self.assertTrue(all("unbekannt" in n["grund"] for n in ergebnis["unklar"]))
        self.spaeter(31)
        self.assertIsNone(self.zustand.automatik_pruefen())  # die Woche ist abgeschlossen

    def test_ohne_wochenrhythmus_und_unlesbar_heisst_stand_unbekannt(self):
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."
        self.anbieter.bestellt = {("anna", ZIEL)}  # tatsächlich bestellt, aber nicht lesbar
        self.einschalten()
        ohne_rhythmus = lambda daten, kind, tag: regeln.TagesPlan(kind=kind, datum=tag, plan_bekannt=False)  # noqa: E731
        with patch.object(regeln, "gueltiger_plan", ohne_rhythmus):
            for _ in range(automatik.VERSUCHE - 1):
                self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
                self.spaeter(31)
            self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
            ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertEqual(self.anbieter.gesendet, [])
        werktage = {(k, t.isoformat()) for k in ("anna", "ben") for t in WOCHE}
        self.assertFalse(werktage & {(n["kind"], n["datum"]) for n in ergebnis["nicht_gebucht"]}, ergebnis["nicht_gebucht"])
        unklar = {(u["kind"], u["datum"]): u["grund"] for u in ergebnis["unklar"]}
        self.assertTrue(werktage <= set(unklar))
        self.assertTrue(unklar[("anna", ZIEL.isoformat())].startswith("Stand unbekannt"))
        # Gemeinsamer Kern 1.2.0: Der gelesene Stand („Stand unbekannt“) geht dem unklaren Plan („kein Wochenrhythmus“) vor.
        self.assertIn("vorher in MensaMax prüfen", unklar[("anna", ZIEL.isoformat())])

    def test_ausgelassener_werktag_ohne_lesbaren_stand_heisst_stand_unbekannt_mit_grund(self):
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."
        self.einschalten()
        self.krank("ben", "2026-12-30", "ausnahme-0002")
        for _ in range(automatik.VERSUCHE - 1):
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
            self.spaeter(31)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        unklar = {(u["kind"], u["datum"]): u["grund"] for u in ergebnis["unklar"]}
        grund = unklar[("ben", "2026-12-30")]
        self.assertTrue(grund.startswith("Stand unbekannt"), grund)
        self.assertIn("bleibt zuhause", grund)
        uebersprungen = {(u["kind"], u["datum"]) for u in ergebnis["uebersprungen"]}
        self.assertNotIn(("ben", "2026-12-30"), uebersprungen)
        self.assertIn(("ben", "2027-01-02"), uebersprungen)  # Wochenende bleibt „keine Kita“
        self.assertEqual(self.anbieter.gesendet, [])

    def test_fehlversuche_und_wartefrist_ueberdauern_einen_neustart(self):
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."
        self.einschalten()
        for _ in range(automatik.VERSUCHE - 1):
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
            self.spaeter(31)
        self.spaeter(-20)  # noch in der Wartefrist
        neu = server.Zustand(None, dict(test_api.CODES), self.zustand.jetzt(), self.ordner.name, basis_roh=self.roh, echt=True,
                             geheim_fabrik=lambda: self.ablage, buchen=True, buchen_fn=self.anbieter)
        self.assertIsNone(neu.automatik_pruefen())  # die Wartefrist gilt auch nach dem Neustart
        self.assertIn("nicht vollständig lesbar", neu.automatik_als_json()["meldung"])
        neu.jetzt_fest = neu.jetzt() + timedelta(minutes=20)
        self.assertEqual(neu.automatik_pruefen(), "fertig")  # vierter Versuch: Ergebnis mit Gründen statt eines neuen ersten
        ergebnis = neu.automatik_als_json()["ergebnisse"][0]
        self.assertEqual((len(ergebnis["unklar"]), ergebnis["gebucht"]), (10, []))
        self.assertEqual(self.anbieter.gesendet, [])

    def test_fehlversuche_je_zielwoche_ueberdauern_neustart_und_vorlaufwechsel(self):
        self.anbieter.lesen_fehler = "MensaMax nicht eindeutig erreichbar."
        self.einschalten()
        for _ in range(automatik.VERSUCHE - 1):  # drei Fehlversuche für den 28.12.
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
            self.spaeter(31)
        self.api("PUT", "/api/essen/automatik", {"wochen_voraus": 5})
        self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")  # ein Fehlversuch für den 04.01.
        self.api("PUT", "/api/essen/automatik", {"wochen_voraus": 4})
        self.spaeter(31)
        neu = server.Zustand(None, dict(test_api.CODES), self.zustand.jetzt(), self.ordner.name, basis_roh=self.roh, echt=True,
                             geheim_fabrik=lambda: self.ablage, buchen=True, buchen_fn=self.anbieter)
        self.assertEqual(neu.automatik_pruefen(), "fertig")  # vierter Fehlversuch für den 28.12.: Ergebnis statt Neubeginn
        self.assertEqual(neu.automatik_als_json()["ergebnisse"][0]["woche"], "2026-12-28")

    def test_vorlauf_beim_letzten_versuch_geaendert_laesst_die_zielwoche_offen(self):
        self.einschalten()
        self.anbieter.seitenfehler = "Unbekannter Seitenaufbau."  # drei Fehlversuche beim Öffnen der Bestellseite
        for _ in range(automatik.VERSUCHE - 1):
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
            self.spaeter(31)
        self.anbieter.seitenfehler = None
        geaendert = []

        def vor_klick(kind, tag):
            if not geaendert:
                geaendert.append(self.api("PUT", "/api/essen/automatik", {"wochen_voraus": 3})[0])

        self.anbieter.vor_hook = vor_klick
        self.zustand.automatik_pruefen()  # vierter Versuch: vor dem ersten Klick auf 3 Wochen verkürzt, nichts gesendet
        self.anbieter.vor_hook = None
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")  # Ersatzlauf derselben Woche für den 21.12.
        self.zustand.jetzt_fest = datetime(2026, 12, 7, 6, 30, tzinfo=regeln.ZEITZONE)  # nächster Montag: wieder der 28.12.
        self.assertEqual(self.api("GET", "/api/essen/automatik")[1]["zielwoche"], "2026-12-28")
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertTrue(set(WOCHE) <= {t for _, t in self.gesendet()})
        woche = next(e for e in self.api("GET", "/api/essen/automatik")[1]["ergebnisse"] if e["woche"] == "2026-12-28")
        self.assertEqual(len(woche["gebucht"]), 10)

    def test_belegte_sperre_wartet_kurz_und_zaehlt_nicht_als_versuch(self):
        from homebase import abruf
        self.einschalten()
        with abruf.allein(self.zustand.datenordner):
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
        self.assertEqual(self.zustand._auto["versuche"], {})
        self.spaeter(3)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual(len(self.anbieter.gesendet), 10)


class SeitencheckUndHinweise(AutomatikBasis):
    """Geänderte MensaMax-Seite pausiert die Automatik; Bestandsvergleich meldet Änderungen ohne homebase (aus LunchLoop)."""

    SEITE = "Seite geändert: Bei MensaMax fehlt Markierung „= bereits bestellt“. Es wird nichts gesendet, die Automatik pausiert."

    def test_geaenderte_seite_pausiert_und_eine_lesbare_seite_hebt_die_pause_auf(self):
        self.anbieter.lesen_fehler = self.SEITE
        self.einschalten()
        self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
        self.assertEqual(self.anbieter.gesendet, [])
        antwort = self.api("GET", "/api/essen/automatik")[1]
        self.assertIn("Markierung", antwort["seitencheck"]["text"])
        self.assertIn("Automatik pausiert", antwort["meldung"])
        self.anbieter.lesen_fehler = None  # Seite wieder in Ordnung
        self.spaeter(31)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual(len(self.anbieter.gesendet), 10)
        self.assertIsNone(self.api("GET", "/api/essen/automatik")[1]["seitencheck"])

    def test_pause_aus_frueherem_abruf_bestellt_auch_im_letzten_versuch_nichts(self):
        self.zustand.speicher.seitencheck_setzen(self.SEITE, JETZT)
        self.einschalten()
        with patch.object(abruf._kern, "seite_pruefen", lambda *a, **k: None):  # die Pause bleibt, auch wenn MensaMax lesbar ist
            for _ in range(automatik.VERSUCHE - 1):
                self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
                self.spaeter(31)
            self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual(self.anbieter.gesendet, [])
        ergebnis = self.api("GET", "/api/essen/automatik")[1]["ergebnisse"][0]
        self.assertEqual((len(ergebnis["gebucht"]), ergebnis["nicht_gebucht"]), (0, []))
        self.assertTrue(ergebnis["unklar"] and all("Automatik pausiert" in z["grund"] for z in ergebnis["unklar"]), ergebnis)

    def test_hinweis_erscheint_mit_namen_und_nur_eltern_markieren_ihn_als_gesehen(self):
        self.anbieter.bestellt = {("anna", MO), ("ben", MO)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        self.anbieter.bestellt = {("ben", MO)}  # bei MensaMax verschwunden, ohne Abbestellung durch homebase
        self.stand_lesen(JETZT - timedelta(minutes=10))
        hinweise = self.api("GET", "/api/essen/automatik")[1]["hinweise"]
        name = next(k["name"] for k in self.zustand.daten["kinder"] if k["id"] == "anna")
        self.assertEqual([(h["name"], h["datum"]) for h in hinweise], [(name, MO.isoformat())])
        self.assertIn("nicht mehr als bestellt", hinweise[0]["text"])
        self.assertEqual(self.api("PUT", "/api/essen/hinweis", {"id": hinweise[0]["id"]}, keks=self.anmelden(test_api.FAMILIE))[0], 403)
        for falsch in ({"id": "1"}, {"id": True}, {"id": 0}, {}):
            self.assertEqual(self.api("PUT", "/api/essen/hinweis", falsch)[0], 400, falsch)
        self.assertEqual(self.api("PUT", "/api/essen/hinweis", {"id": 999})[0], 404)
        status, antwort = self.api("PUT", "/api/essen/hinweis", {"id": hinweise[0]["id"]})
        self.assertEqual((status, antwort["hinweise"]), (200, []))
        self.stand_lesen(JETZT)  # derselbe Stand: kein neuer Hinweis
        self.assertEqual(self.api("GET", "/api/essen/automatik")[1]["hinweise"], [])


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


class NebenDerReihe(AutomatikBasis):
    def test_wartet_auf_eingereihte_tage_der_zielwoche_und_laesst_keinen_aus(self):
        # Review PR #90, Runde 1: Die Automatik ließ Bens wartenden Tag aus und schloss die Woche ab; nach dem Abbruch bestellte ihn niemand mehr.
        self.einschalten()
        with patch.object(self.zustand, "wartende_tage", lambda: {("ben", ZIEL.isoformat()): "angehalten"}):
            self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
            self.assertEqual((self.anbieter.gesendet, self.anbieter.lesen_aufrufe), ([], []))
            self.assertIn("eingereihte Bestellung", self.zustand._auto["meldung"])
            self.assertEqual(self.zustand._auto["versuche"], {})  # zählt nicht als Fehlversuch
        self.spaeter(5)
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertEqual(self.gesendet(), sorted((k, t) for k in ("anna", "ben") for t in WOCHE))

    def test_andere_wochen_halten_sie_nicht_auf(self):
        self.einschalten()
        with patch.object(self.zustand, "wartende_tage", lambda: {("ben", (ZIEL - timedelta(days=3)).isoformat()): "wartet"}):
            self.assertEqual(self.zustand.automatik_pruefen(), "fertig")

    def test_vergessene_bestellung_kostet_keinen_anderen_tag_die_frist(self):
        # Review PR #90, Runde 2: Bei einer Woche Vorlauf wartete die Automatik bis Sonntag, und für Montag und Dienstag war die Bestellfrist vorbei.
        self.assertEqual(self.api("PUT", "/api/einstellungen", {"bestellen_tage_vorher": 3, "bestellen_bis": "12:00"})[0], 200)
        self.einschalten(wochen_voraus=1)
        ziel = date(2026, 12, 14)
        montag = JETZT.replace(day=7, hour=6, minute=31)
        with patch.object(self.zustand, "wartende_tage", lambda: {("ben", (ziel + timedelta(days=4)).isoformat()): "angehalten"}):
            for tag, stunde in ((7, 7), (10, 20), (11, 8)):  # die erste Frist (für Montag) endet am Freitag, 11.12., um 12 Uhr
                self.zustand.jetzt_fest = montag.replace(day=tag, hour=stunde)
                self.assertEqual(self.zustand.automatik_pruefen(), "spaeter")
            self.assertEqual(self.anbieter.gesendet, [])
            self.zustand.jetzt_fest = montag.replace(day=11, hour=9)
            self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.assertIn(("ben", ziel), self.gesendet())
        self.assertEqual(len([1 for kind, _ in self.gesendet() if kind == "anna"]), 5)

    def test_ohne_hinterlegte_frist_wartet_sie_nur_bei_genug_abstand(self):
        # ein Vorlauf von einer Woche lässt keine Luft; bei vier Wochen wartet sie (Test oben)
        with patch.object(self.zustand, "wartende_tage", lambda: {("ben", "2026-12-14"): "wartet", ("ben", "2026-12-21"): "wartet"}):
            montag = JETZT.replace(day=7)
            self.assertFalse(self.zustand._automatik_wartet_auf(date(2026, 12, 14), montag))
            self.assertTrue(self.zustand._automatik_wartet_auf(date(2026, 12, 21), montag))
            self.assertFalse(self.zustand._automatik_wartet_auf(date(2026, 12, 21), JETZT.replace(day=13)))  # Sonntag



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

    def test_pause_und_hinweis_stehen_in_der_karte_und_gesehen_entfernt_den_hinweis(self):
        self.zustand.speicher.seitencheck_setzen(SeitencheckUndHinweise.SEITE, JETZT)
        self.anbieter.bestellt = {("anna", MO)}
        self.stand_lesen(JETZT - timedelta(minutes=30))
        self.anbieter.bestellt = set()
        self.stand_lesen(JETZT - timedelta(minutes=10))
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse)
                ansicht_oeffnen(seite, "#/profil/einstellungen")
                karte = seite.locator("#automatik")
                karte.get_by_text("Automatik pausiert (seit", exact=False).wait_for()
                karte.get_by_text("Markierung", exact=False).first.wait_for()
                karte.get_by_role("heading", name="Bei MensaMax geändert").wait_for()
                breite = seite.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                self.assertLessEqual(breite, 0)  # kein waagerechtes Scrollen
                if groesse == PC:
                    karte.get_by_role("button", name="Hinweis zu", exact=False).click()
                    karte.get_by_role("heading", name="Bei MensaMax geändert").wait_for(state="detached")
                    self.assertEqual(self.zustand.speicher.hinweise(), [])

    def test_speichern_erst_nach_dem_laden(self):
        seite = self.seite(HANDY)
        fehler = []

        def einmal_500(route):
            if not fehler:
                fehler.append(1)
                return route.fulfill(status=500, content_type="application/json", body='{"fehler": "Testfehler"}')
            return route.continue_()

        seite.route("**/api/essen/automatik", einmal_500)
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        karte = seite.locator("#automatik")
        karte.get_by_text("Automatik nicht geladen", exact=False).wait_for()
        self.assertTrue(karte.get_by_role("button", name="Automatik speichern").is_disabled())
        self.assertTrue(seite.get_by_label("Preisgrenze je Essen (€)").is_disabled())

    def test_felder_bis_zum_laden_gesperrt(self):
        self.einschalten()  # gespeichert: 4,00 €
        seite = self.seite(HANDY)
        gehalten = []
        seite.route("**/api/essen/automatik", lambda route: gehalten.append(route))
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        karte = seite.locator("#automatik")
        karte.get_by_text("Lädt", exact=False).wait_for()
        preis = seite.get_by_label("Preisgrenze je Essen (€)")
        for feld in (seite.get_by_role("checkbox", name="Automatisch bestellen"), seite.get_by_label("Wie weit im Voraus"), preis):
            self.assertTrue(feld.is_disabled())
        ende = time.monotonic() + 10
        while not gehalten and time.monotonic() < ende:  # Leseaufruf angekommen und zurückgehalten
            seite.wait_for_timeout(20)
        gehalten[0].continue_()
        seite.wait_for_function("() => !document.getElementById('a-preis').disabled")
        self.assertEqual(preis.input_value(), "4,00")

    def test_waehrend_des_speicherns_ist_das_formular_gesperrt(self):
        seite = self.seite(HANDY)
        gehalten = []
        seite.route("**/api/essen/automatik", lambda route: gehalten.append(route) if route.request.method == "PUT" else route.continue_())
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        karte = seite.locator("#automatik")
        karte.get_by_text("Ausgeschaltet", exact=False).wait_for()
        seite.get_by_role("checkbox", name="Automatisch bestellen").check()
        seite.get_by_label("Preisgrenze je Essen (€)").fill("4,00")
        karte.get_by_role("button", name="Automatik speichern").click()
        seite.wait_for_function("() => document.querySelector('#a-ein').disabled")
        for feld in (seite.get_by_role("checkbox", name="Automatisch bestellen"), seite.get_by_label("Wie weit im Voraus"),
                     seite.get_by_label("Preisgrenze je Essen (€)"), karte.get_by_role("button", name="Automatik speichern")):
            self.assertTrue(feld.is_disabled())
        self.assertEqual(len(gehalten), 1)
        gehalten[0].continue_()
        karte.get_by_text("Gespeichert.").wait_for()
        self.assertTrue(seite.get_by_role("checkbox", name="Automatisch bestellen").is_enabled())
        seite.get_by_role("checkbox", name="Automatisch bestellen").uncheck()  # zweiter Wunsch mit dem neuen Ausgangsstand
        with seite.expect_request(lambda r: r.method == "PUT" and r.url.endswith("/api/essen/automatik")):
            karte.get_by_role("button", name="Automatik speichern").click()
        ende = time.monotonic() + 5
        while len(gehalten) < 2 and time.monotonic() < ende:  # der Route-Handler läuft erst nach dem Absenden der Anfrage
            seite.wait_for_timeout(20)
        self.assertEqual(len(gehalten), 2)
        gehalten[1].continue_()
        karte.get_by_text("Ausgeschaltet", exact=False).wait_for()
        self.assertFalse(self.zustand.automatik.ein)

    def test_verlorene_speicherantwort_laedt_den_stand_neu_und_ausschalten_wirkt(self):
        seite = self.seite(HANDY)
        verloren = []

        def antwort_verlieren(route):
            if route.request.method == "PUT" and not verloren:
                verloren.append(route.fetch())  # der Server speichert, die Antwort erreicht den Browser nie
                return route.abort()
            return route.continue_()

        seite.route("**/api/essen/automatik", antwort_verlieren)
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        karte = seite.locator("#automatik")
        karte.get_by_text("Ausgeschaltet", exact=False).wait_for()
        seite.get_by_role("checkbox", name="Automatisch bestellen").check()
        seite.get_by_label("Preisgrenze je Essen (€)").fill("4,00")
        karte.get_by_role("button", name="Automatik speichern").click()
        karte.get_by_text("Ob gespeichert wurde, war unklar", exact=False).wait_for()
        self.assertTrue(self.zustand.automatik.ein)
        self.assertTrue(seite.get_by_role("checkbox", name="Automatisch bestellen").is_checked())  # gespeicherter Stand
        seite.get_by_role("checkbox", name="Automatisch bestellen").uncheck()
        karte.get_by_role("button", name="Automatik speichern").click()
        karte.get_by_text("Gespeichert.").wait_for()
        self.assertFalse(self.zustand.automatik.ein)

    def test_offene_karte_frischt_termin_und_ergebnis_auf_ohne_eingaben_zu_ueberschreiben(self):
        self.einschalten()
        seite = self.seite(HANDY)
        seite.add_init_script("window.HOMEBASE_AUTOMATIK_TAKT_MS = 200")
        seite.reload()
        seite.get_by_role("heading", name="Heute").wait_for()
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        karte = seite.locator("#automatik")
        karte.get_by_text("für die Woche ab 28.12.2026", exact=False).wait_for()
        seite.get_by_label("Preisgrenze je Essen (€)").fill("5,00")  # ungespeicherte Eingabe
        self.zustand.automatik_pruefen()  # Lauf im Hintergrund fertig
        karte.get_by_text("Woche ab 28.12.2026:", exact=False).wait_for()  # Ergebnis erscheint ohne Neuladen
        karte.get_by_text("für die Woche ab 04.01.2027", exact=False).wait_for()  # neuer Termin
        self.assertEqual(seite.get_by_label("Preisgrenze je Essen (€)").input_value(), "5,00")
        seite.route("**/api/essen/automatik", lambda route: route.fulfill(status=503, body="{}"))
        karte.get_by_text("nicht aktualisiert", exact=False).wait_for()  # veralteter Stand gekennzeichnet

    def schnelle_seite(self):
        seite = self.seite(HANDY)
        seite.add_init_script("window.HOMEBASE_AUTOMATIK_TAKT_MS = 200")
        seite.reload()
        seite.get_by_role("heading", name="Heute").wait_for()
        ansicht_oeffnen(seite, "#/profil/einstellungen")
        return seite, seite.locator("#automatik")

    def test_nach_dem_ausschalten_wird_kein_neuer_versuch_angekuendigt(self):
        self.einschalten()
        self.zustand._auto["meldung"] = "MensaMax war beim Lesen der Zielwoche nicht vollständig lesbar."
        seite, karte = self.schnelle_seite()
        karte.get_by_text("homebase versucht es erneut", exact=False).wait_for()  # eingeschaltet: der Versuch steht an
        seite.get_by_role("checkbox", name="Automatisch bestellen").uncheck()
        karte.get_by_role("button", name="Automatik speichern").click()
        karte.get_by_text("Gespeichert.").wait_for()
        text = karte.inner_text()
        self.assertIn("Ausgeschaltet", text)
        self.assertIn("nicht vollständig lesbar", text)  # der zurückliegende Fehler bleibt sichtbar
        self.assertNotIn("versucht es erneut", text)

    def test_datenstand_nennt_die_automatische_bestellung(self):
        for ein in (False, True):
            with self.subTest(ein=ein):
                if ein:
                    self.einschalten()
                seite = self.seite(PC)
                seite.get_by_role("button", name="Datenstand", exact=False).click()
                info = seite.locator("#stand-info")
                info.wait_for()
                info.get_by_role("button", name="Hinweis zum Datenstand anzeigen").click()  # Betriebsart steht hinter dem „i“
                if ein:
                    self.assertIn("bestellt homebase einmal je Woche automatisch", info.inner_text())
                else:
                    self.assertIn("Bestellen und Abbestellen nur nach Ihrer Bestätigung", info.inner_text())
                    self.assertNotIn("automatisch", info.inner_text())

    def test_anderswo_eingeschaltet_folgt_das_offene_profil_und_ausschalten_wirkt(self):
        seite, karte = self.schnelle_seite()
        karte.get_by_text("Ausgeschaltet", exact=False).wait_for()
        schalter = seite.get_by_role("checkbox", name="Automatisch bestellen")
        self.einschalten()  # anderes Gerät
        seite.wait_for_function("() => document.getElementById('a-ein').checked")  # unveränderter Schalter folgt
        self.assertEqual(seite.get_by_label("Preisgrenze je Essen (€)").input_value(), "4,00")
        schalter.uncheck()
        karte.get_by_role("button", name="Automatik speichern").click()
        karte.get_by_text("Gespeichert.").wait_for()
        self.assertFalse(self.zustand.automatik.ein)

    def test_eigene_eingabe_bleibt_und_der_unterschied_steht_da(self):
        seite, karte = self.schnelle_seite()
        karte.get_by_text("Ausgeschaltet", exact=False).wait_for()
        seite.get_by_label("Preisgrenze je Essen (€)").fill("3,50")  # eigene, ungespeicherte Eingabe
        self.einschalten(preis_max_cent=420)  # anderes Gerät speichert eine andere Grenze
        karte.get_by_text("Anderswo geändert", exact=False).wait_for()
        self.assertIn("4,20 €", karte.inner_text())
        self.assertEqual(seite.get_by_label("Preisgrenze je Essen (€)").input_value(), "3,50")

    def test_verspaetete_statusantwort_von_vor_dem_speichern_wird_verworfen(self):
        seite, karte = self.schnelle_seite()
        karte.get_by_text("Ausgeschaltet", exact=False).wait_for()
        gehalten = []  # (Route, Antwort von damals) – Abfragen beginnen, solange die Automatik noch aus ist

        def halten(route):
            if route.request.method == "GET" and gehalten is not None:
                return gehalten.append((route, route.fetch()))
            return route.continue_()

        seite.route("**/api/essen/automatik", halten)
        with seite.expect_request(lambda r: r.method == "GET" and r.url.endswith("/api/essen/automatik")):
            pass  # eine Statusabfrage läuft und hängt
        seite.get_by_role("checkbox", name="Automatisch bestellen").check()
        seite.get_by_label("Preisgrenze je Essen (€)").fill("4,00")
        karte.get_by_role("button", name="Automatik speichern").click()
        karte.get_by_text("Gespeichert.").wait_for()
        self.assertTrue(self.zustand.automatik.ein)
        alt_route, alt_antwort = gehalten[0]
        self.assertFalse(alt_antwort.json()["ein"])
        with seite.expect_request(lambda r: r.method == "GET" and r.url.endswith("/api/essen/automatik")):
            alt_route.fulfill(response=alt_antwort)  # die alte Antwort kommt nach „Gespeichert.“ an; danach folgt die nächste Abfrage
        self.assertTrue(seite.get_by_role("checkbox", name="Automatisch bestellen").is_checked())
        self.assertNotIn("Ausgeschaltet", karte.inner_text())
        self.assertNotIn("Anderswo geändert", karte.inner_text())

    def test_auffrischen_laesst_geoeffnete_details_und_fokus_stehen(self):
        self.einschalten()
        self.zustand.automatik_pruefen()
        seite, karte = self.schnelle_seite()
        kopf = karte.locator("summary").first
        kopf.wait_for()
        kopf.focus()
        seite.keyboard.press("Space")
        details = karte.locator("details").first
        seite.wait_for_function("() => document.querySelector('#automatik details').open")
        with seite.expect_response("**/api/essen/automatik"):
            pass  # mindestens ein weiteres Auffrischen abwarten
        with seite.expect_response("**/api/essen/automatik"):
            pass
        self.assertTrue(details.evaluate("d => d.open && d.isConnected"))
        self.assertTrue(seite.evaluate("document.activeElement?.tagName === 'SUMMARY'"))
        # Ändert sich ein Ergebnis, bleiben die Woche geöffnet und der Fokus an ihrem Kopf.
        self.zustand.speicher.bestellanfrage_ersetzen(automatik.anfrage_id(ZIEL), {
            **self.zustand.speicher.bestellanfrage_laden(automatik.anfrage_id(ZIEL)), "summe_cent": 1}, JETZT)
        seite.wait_for_function("() => document.querySelector('#automatik summary').textContent.includes('0,01')")
        self.assertTrue(seite.evaluate("document.querySelector('#automatik details').open"))
        self.assertTrue(seite.evaluate("document.activeElement?.closest('details')?.dataset.woche === '2026-12-28'"))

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


if __name__ == "__main__":
    unittest.main()
