"""Paket 3: Der Server von homebase bestellt über die Steuerung des gemeinsamen Bestellkerns (steuerung.Bestellsteuerung).

Geprüft wird, was homebase neu übernimmt: keine Menüwahl, ungelesene Tage in einem Durchgang, Bestellen und Abbestellen in einem Zug
und „Bestellung abbrechen“. Nur Simulator und erfundene Daten für zwei Kinder.
"""

from __future__ import annotations

import copy
import threading
import time
from datetime import timedelta
from unittest.mock import patch

from homebase import abruf
from homebase.bestellkern import ablauf, mensamax, steuerung, warteschlange

from . import test_api, test_buchen
from .kern.test_buchen import Anbieter as KernAnbieter
from .test_buchen import FREITAG, MONTAG, BuchenBasis
from .test_quellen import MO

UNGELESEN = MO + timedelta(weeks=3)  # Woche ab 21.12.2026: stand_lesen liest nur drei Wochen


class KernServer(BuchenBasis):
    """Wie BuchenBasis, aber mit dem Anbieter-Simulator der gemeinsamen Kerntests (kennt den Durchgang mit offenem Preis)."""

    def setUp(self):
        super().setUp()
        self.anbieter = KernAnbieter()
        self.zustand.buchen_fn = self.anbieter
        muster = patch.object(mensamax, "lesen", self.anbieter.lesen)
        muster.start()
        self.addCleanup(muster.stop)
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=30))

    def bestaetigung(self, v):
        tage = [{"kind": k["kind"], "datum": t["datum"], "preis_cent": t["preis_cent"], **({"menue": t["menue"]} if "menue" in t else {})}
                for k in v["kinder"] for t in k["tage"] if t["art"] == v["aktion"]]
        return {"tage": tage, "konto_stand": v.get("konto_stand"), "summe_cent": v["summe_cent"]}


class OhneMenuewahl(KernServer):
    def test_menue_je_tag_wird_in_vorschau_und_bestellung_abgelehnt(self):
        # Entscheidung des Nutzers vom 20.12.2026: homebase bestellt nur das Standardmenü „Tagesessen Kita“.
        auswahl = {"aktion": "bestellen", "tage": [{"kind": "anna", "datum": FREITAG.isoformat(), "menue": "Vegetarisch"}]}
        status, antwort = self.api("POST", "/api/essen/vorschau", auswahl)
        self.assertEqual((status, antwort["fehler"]), (400, steuerung.OHNE_MENUEWAHL))
        v = self.vorschau(("anna", FREITAG))
        status, antwort = self.api("POST", "/api/essen/bestellen", {**auswahl, "anfrage_id": "menue-0001", "bestaetigt": self.bestaetigung(v)})
        self.assertEqual((status, antwort["fehler"]), (400, steuerung.OHNE_MENUEWAHL))
        status, antwort = self.api("POST", "/api/essen/bestellen", {
            "anfrage_id": "menue-0002", "aktion": "bestellen",
            "lesen": [{"kind": "ben", "datum": UNGELESEN.isoformat(), "menue": "Vegetarisch"}]})
        self.assertEqual((status, antwort["fehler"]), (400, steuerung.OHNE_MENUEWAHL))
        self.assertEqual(self.anbieter.gesendet, [])

    def test_bestellt_immer_das_standardmenue(self):
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual(status, 201, e)
        self.assertEqual(self.anbieter.aufrufe[0]["menue"], {"anna": "Tagesessen Kita", "ben": "Tagesessen Kita"})
        self.assertIsNone(self.anbieter.aufrufe[0]["menue_je_tag"])

    def test_anderes_menue_zaehlt_als_bestellt(self):
        # Leseregel des Konzepts (Paket 3): Ein anderswo bestelltes Menü ist „bestellt“, nicht mehr „Stand unbekannt“.
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 420)}
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.anbieter.bestellt_menue = {("anna", FREITAG): "Allergikeressen"}
        status, _ = self.api("POST", "/api/quellen/mensamax/abrufen", {"woche": MO.isoformat()})
        self.assertEqual(status, 202)
        self.abwarten()
        self.zustand.auffrischen()
        self.assertEqual(self.essen("anna", FREITAG)["status"], "bestellt")
        tag = self.vorschau(("anna", FREITAG))["kinder"][0]["tage"][0]
        self.assertEqual((tag["art"], tag["text"]), ("bestellt", "schon bestellt"))


class UngeleseneTage(KernServer):
    def test_ungelesene_tage_zwei_kinder_in_einem_durchgang(self):
        # Entscheidung des Nutzers vom 21.12.2026: „Bestelle alles, was geht“, Preisabweichungen nur danach melden.
        self.anbieter.preise[UNGELESEN + timedelta(days=1)] = 420
        v = self.vorschau(("anna", FREITAG))
        eingabe = {"anfrage_id": "lesen-0001", "aktion": "bestellen", "tage": [{"kind": "anna", "datum": FREITAG.isoformat()}],
                   "bestaetigt": self.bestaetigung(v),
                   "lesen": [{"kind": "anna", "datum": UNGELESEN.isoformat()},
                             {"kind": "ben", "datum": (UNGELESEN + timedelta(days=1)).isoformat()}]}
        status, e = self.api("POST", "/api/essen/bestellen", eingabe)
        self.assertEqual(status, 201, e)
        self.assertTrue(e["durchgang"])
        self.assertEqual(self.anbieter.bestellt, {("anna", FREITAG), ("anna", UNGELESEN), ("ben", UNGELESEN + timedelta(days=1))})
        self.assertEqual({(g["kind"], g["datum"], g["preis_cent"]) for g in e["gebucht"]},
                         {("anna", "2026-12-04", 380), ("anna", "2026-12-21", 380), ("ben", "2026-12-22", 420)})
        status, wieder = self.api("POST", "/api/essen/bestellen", eingabe)
        self.assertEqual((status, wieder["wiederholt"]), (200, True))
        self.assertEqual(len(self.anbieter.gesendet), 3)  # nie ein zweites Mal gesendet

    def test_tag_ohne_essen_im_familienplan_wird_nicht_gelesen_bestellt(self):
        # Der Familienplan wirkt als Plan-Haken auch im Durchgang: Samstag ist kein Kita-Tag.
        samstag = UNGELESEN + timedelta(days=5)
        status, e = self.api("POST", "/api/essen/bestellen", {"anfrage_id": "lesen-0002", "aktion": "bestellen",
                                                              "lesen": [{"kind": "ben", "datum": samstag.isoformat()},
                                                                        {"kind": "ben", "datum": UNGELESEN.isoformat()}]})
        self.assertEqual(status, 201, e)
        self.assertEqual(self.anbieter.bestellt, {("ben", UNGELESEN)})
        self.assertIn(("ben", samstag.isoformat()), {(u["kind"], u["datum"]) for u in e["uebersprungen"]})


class BeidesUndAbbrechen(KernServer):
    def test_abbestellen_und_bestellen_in_einem_zug(self):
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        ab, be = self.vorschau(("anna", FREITAG), aktion="abbestellen"), self.vorschau(("ben", FREITAG))
        status, e = self.api("POST", "/api/essen/beides", {
            "anfrage_id": "beides-0001",
            "abbestellen": {**self.tage(("anna", FREITAG), aktion="abbestellen"), "bestaetigt": self.bestaetigung(ab)},
            "bestellen": {**self.tage(("ben", FREITAG)), "bestaetigt": self.bestaetigung(be)}})
        self.assertEqual(status, 201, e)
        self.assertEqual(([g["kind"] for g in e["abbestellen"]["gebucht"]], [g["kind"] for g in e["bestellen"]["gebucht"]]),
                         (["anna"], ["ben"]))
        self.assertEqual(self.anbieter.bestellt, {("ben", FREITAG)})

    def test_abbruch_vor_dem_eintreffen_sendet_nie(self):
        status, antwort = self.api("POST", "/api/essen/abbrechen", {"anfrage_id": "abbruch-0001"})
        self.assertEqual((status, antwort), (200, {"abgebrochen": True}))
        status, e = self.senden(("anna", FREITAG), anfrage_id="abbruch-0001")
        self.assertEqual(status, 409, e)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abbruch_waehrend_des_sendens_behaelt_gesendete_tage(self):
        # Entscheidung des Nutzers vom 20.12.2026: gesendete Tage bleiben, jeder weitere wird nicht mehr gesendet.
        gestoppt = threading.Event()

        def beim_klick(kind, tag):
            if len(self.anbieter.gesendet) == 0:
                threading.Thread(target=lambda: self.zustand.bestellung_abbrechen("abbruch-0002"), daemon=True).start()
                ende = time.monotonic() + 5
                while not self.zustand._gestoppt("abbruch-0002") and time.monotonic() < ende:
                    time.sleep(0.01)
                gestoppt.set()

        self.anbieter.beim_klick = beim_klick
        status, e = self.senden(("anna", FREITAG), ("anna", MONTAG), ("ben", FREITAG), anfrage_id="abbruch-0002")
        self.assertTrue(gestoppt.is_set())
        self.assertEqual(status, 201, e)
        self.assertTrue(e["abgebrochen"])
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertEqual(len(e["gebucht"]), 1)
        gruende = {n["grund"] for n in e["nicht_gebucht"]}
        self.assertEqual(gruende, {ablauf.ABGEBROCHEN_GRUND})

    def test_kuechentablet_darf_abbrechen_ohne_anmeldung_nicht(self):
        tablet = self.anmelden(test_api.FAMILIE)
        status, _ = self.api("POST", "/api/essen/abbrechen", {"anfrage_id": "abbruch-0003"}, keks=tablet)
        self.assertEqual(status, 200)
        status, _ = self.api("POST", "/api/essen/abbrechen", {"anfrage_id": "abbruch-0004"}, keks=None)
        self.assertEqual(status, 401)
        status, _ = self.api("POST", "/api/essen/beides", {"anfrage_id": "beides-0002"}, keks=None)
        self.assertEqual(status, 401)


class Zwischenstand(KernServer):
    """Kern 1.20.0 (Auftrag des Nutzers vom 27.12.2026): Bestätigte Wochen gelten, während der Auftrag weiterläuft. Hier die Anbindung an Tag und Woche."""

    def test_tag_zeigt_bestaetigte_woche_waehrend_der_rest_noch_bestellt_wird(self):
        fertig, weiter, halt = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(halt.set)
        self.addCleanup(weiter.set)

        def klick(kind, tag):  # vor dem ersten Klick bis zur Anfrage unten warten
            weiter.wait(20)

        def nach_woche(kind, montag):
            if (kind, montag) == ("ben", MO):
                fertig.set()
                halt.wait(20)
        self.anbieter.beim_klick, self.anbieter.nach_woche = klick, nach_woche
        antwort = []
        faden = threading.Thread(target=lambda: antwort.append(self.senden(("ben", FREITAG), ("ben", MONTAG))), daemon=True)
        faden.start()
        ende = time.monotonic() + 15
        while not self.zustand.laufende_tage():
            self.assertLess(time.monotonic(), ende)
            time.sleep(0.01)
        echt = self.zustand.laufende_tage

        def woche_endet_mitten_in_der_anfrage():  # nach dem Auffrischen am Anfang der Anfrage, vor dem Lesen der laufenden Tage
            weiter.set()
            self.assertTrue(fertig.wait(15))
            return echt()
        with patch.object(self.zustand, "laufende_tage", woche_endet_mitten_in_der_anfrage):
            self.assertEqual(self.essen("ben", FREITAG)["status"], "bestellt")  # nie kurz „nicht bestellt“
        offen = self.essen("ben", MONTAG)
        self.assertEqual((offen["status"], offen["auftrag"]), ("unbekannt", "bestellen"))
        halt.set()
        faden.join(20)
        self.assertEqual((antwort[0][0], len(antwort[0][1]["gebucht"])), (201, 2))
        self.assertEqual(self.essen("ben", MONTAG)["status"], "bestellt")
        self.assertEqual(len(self.anbieter.gesendet), 2)


class Einreihen(KernServer):
    """Kern 1.16.0 (Auftrag des Nutzers vom 25.12.2026): Weitere Bestellungen warten auf dem Server. Die Reihe selbst prüft LunchLoop, hier die Anbindung."""

    def setUp(self):
        super().setUp()
        self.begonnen, self.weiter = threading.Event(), threading.Event()
        self.antworten, self.faeden = {}, []
        self.addCleanup(self.fertig)

        def buchen(*angaben, **weitere):  # der erste Browserlauf hängt vor dem ersten Klick (ohne Schreibsperre)
            if not self.begonnen.is_set():
                self.begonnen.set()
                self.weiter.wait(20)
            return self.anbieter(*angaben, **weitere)
        self.zustand.buchen_fn = buchen

    def fertig(self):
        self.weiter.set()
        for faden in self.faeden:
            faden.join(20)
            self.assertFalse(faden.is_alive())

    def bis(self, bedingung):
        ende = time.monotonic() + 15
        while not bedingung():
            self.assertLess(time.monotonic(), ende, self.zustand.bestellungen())
            time.sleep(0.01)

    def starten(self, kennung, *paare):
        faden = threading.Thread(target=lambda: self.antworten.update({kennung: self.senden(*paare, anfrage_id=kennung)}), daemon=True)
        self.faeden.append(faden)
        faden.start()

    def laufend(self, keks="eltern"):
        return self.api("GET", "/api/essen/bestellungen", keks=keks)[1]["laufend"]

    def eins_und_zwei(self):
        self.starten("reihe-0001", ("anna", FREITAG))
        self.assertTrue(self.begonnen.wait(15))
        self.starten("reihe-0002", ("ben", FREITAG))
        self.bis(lambda: [b["id"] for b in self.laufend() if b["wartet"]] == ["reihe-0002"])

    def vorgemerkt(self):
        return {k["id"]: k["vorgemerkt_cent"] for k in self.api("GET", f"/api/essen/uebersicht?von={MO}&wochen=1")[1]["kinder"]}

    def test_zweite_bestellung_wartet_und_startet_von_selbst(self):
        self.eins_und_zwei()
        self.assertEqual(self.vorgemerkt(), {"anna": 380, "ben": 380})
        self.assertEqual(self.essen("anna", FREITAG)["text"], "Wird bestellt – noch nicht bestätigt")
        self.assertEqual((self.essen("ben", FREITAG)["text"], self.essen("ben", FREITAG)["wartet"]), ("Wartet – noch nicht bestellt", "wartet"))
        self.fertig()
        self.assertEqual([a[0] for a in self.antworten.values()], [201, 201], self.antworten)
        self.assertEqual([k for k, _, _ in self.anbieter.gesendet], ["anna", "ben"])
        self.assertEqual(self.vorgemerkt(), {"anna": 0, "ben": 0})
        self.assertEqual(self.zustand.speicher.warteschlange_laden(), [])

    def test_abruf_des_zeitplans_dazwischen_wird_abgewartet(self):
        # Ohne eigenes BELEGT meldete homebase einer wartenden Bestellung „Ein anderer Abruf läuft gerade“ und verwarf sie.
        self.eins_und_zwei()
        echt, versuche = self.zustand.browser_belegen, []

        def belegen():
            versuche.append(1)
            if len(versuche) == 1:
                raise abruf.AbrufBelegt("Ein anderer Abruf läuft gerade.")
            return echt()
        with patch.object(self.zustand, "browser_belegen", belegen):
            self.fertig()
        self.assertEqual((len(versuche), self.antworten["reihe-0002"][0]), (2, 201), self.antworten)

    def test_angehaltene_reihe_setzen_eltern_und_kuechentablet_fort(self):
        tablet = self.anmelden(test_api.FAMILIE)
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.eins_und_zwei()
        self.weiter.set()
        self.bis(lambda: "reihe-0001" in self.antworten)
        self.assertEqual([b.get("angehalten") for b in self.laufend(tablet)], [warteschlange.ANGEHALTEN])
        # Review PR #90, Runde 1: In Heute, Tag und Woche stand weiter „Wird bestellt“, und niemand erfuhr, dass etwas zu tun ist.
        tag = self.api("GET", f"/api/tag?datum={FREITAG}", keks=tablet)[1]["tag"]
        self.assertEqual({k["id"]: k["essen"]["text"] for k in tag["kinder"]}["ben"], "Angehalten – noch nicht bestellt")
        self.assertIn("unter „Essen“ fortsetzen oder abbrechen", next(h["detail"] for h in tag["hinweise"] if h["kind"] == "ben" and "Essen" in h["text"]))
        self.assertEqual(self.api("POST", "/api/essen/fortsetzen", {"anfrage_id": "reihe-0002"}, keks=None)[0], 401)
        self.assertEqual(self.api("POST", "/api/essen/fortsetzen", {})[0], 400)
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertEqual(self.api("POST", "/api/essen/fortsetzen", {"anfrage_id": "reihe-0002"}, keks=tablet), (200, {"fortgesetzt": True}))
        self.fertig()
        self.assertEqual(self.antworten["reihe-0002"][0], 201)
        self.assertEqual([k for k, _, _ in self.anbieter.gesendet], ["anna", "ben"])

    def test_mensamax_zuordnung_bleibt_auch_fuer_wartende_bestellungen_fest(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.eins_und_zwei()

        def umbenennen():
            familie = self.api("GET", "/api/familie")[1]
            neu = {k: copy.deepcopy(familie[k]) for k in ("kinder", "personen", "kalender", "stand")}
            next(k for k in neu["kinder"] if k["id"] == "ben")["mensamax"]["benutzer"] = "ben-neu"
            return self.api("PUT", "/api/familie", neu)
        status, antwort = umbenennen()
        self.assertEqual(status, 409, antwort)
        self.assertIn("in einer Minute", antwort["fehler"])
        self.weiter.set()
        self.bis(lambda: "reihe-0001" in self.antworten)
        status, antwort = umbenennen()
        self.assertEqual(status, 409, antwort)
        self.assertIn("fortsetzen oder abbrechen", antwort["fehler"])
        self.assertEqual(self.api("POST", "/api/essen/abbrechen", {"anfrage_id": "reihe-0002"})[0], 200)
        self.fertig()
        self.assertEqual(self.antworten["reihe-0002"][0], 409)
        self.assertEqual(umbenennen()[0], 200)

    def test_nach_einem_neustart_nichts_nachgeholt_und_gemeldet(self):
        self.weiter.set()
        self.zustand.speicher.warteschlange_setzen([["reihe-0001"]])  # so endete der Prozess
        self.zustand.hintergrund_starten()
        self.addCleanup(self.zustand.hintergrund_beenden)
        offen = self.api("GET", "/api/essen/status")[1]["abschluesse"]
        self.assertEqual([a["id"] for a in offen], ["reihe-0001"])
        self.assertIn("homebase wurde neu gestartet", offen[0]["text"])
        self.assertEqual(self.senden(("anna", FREITAG), anfrage_id="reihe-0001")[0], 409)  # verspätete Kopie der alten Anfrage
        self.assertEqual(self.anbieter.gesendet, [])
        self.assertEqual(self.api("POST", "/api/essen/abschluesse/quittieren", {"anfrage_id": "reihe-0001"})[0], 200)
        self.assertEqual(self.zustand.speicher.warteschlange_laden(), [])


class Beispielbetrieb(test_api.ServerTest):
    """Ohne echte Daten gibt es weder den kombinierten Zug noch das Abbrechen (Simulator, nichts zu senden)."""

    def test_beides_und_abbrechen_nur_mit_echtem_mensamax(self):
        keks = self.anmelden(test_api.ELTERN)
        for pfad in ("/api/essen/beides", "/api/essen/abbrechen", "/api/essen/fortsetzen"):
            antwort, _ = self.anfrage("POST", pfad, {"anfrage_id": "beispiel-0001"}, keks=keks)
            self.assertEqual(antwort.status, 409, pfad)



class StandLaden(KernServer):
    def test_abruf_waehrend_des_neuladens_geht_nicht_verloren(self):
        # Review des Nutzers (Codex, P1): Speichert ein Abruf zwischen dem Laden der Daten und der Abrufversion, darf der Server
        # nicht bei den alten Daten mit der neuen Version stehen bleiben. auffrischen() muss den neuen Abruf noch laden.
        self.assertEqual(self.essen("anna", FREITAG)["status"], "nicht_bestellt")
        speicher = self.zustand.speicher
        echte_daten = speicher.daten

        def daten_dann_abruf():
            daten = echte_daten()
            self.anbieter.bestellt = {("anna", FREITAG)}  # in MensaMax bestellt, der Zeitplandienst speichert genau jetzt
            for kind in ("anna", "ben"):
                a = test_buchen.auswertung(MO, self.anbieter.bestellt, self.anbieter.preise, kind)
                speicher.essen_speichern(kind, a["tage"], a["guthaben_cent"], self.zustand.jetzt(), self.konten[kind])
            return daten

        with patch.object(speicher, "daten", daten_dann_abruf):
            self.zustand.daten_neu_laden()
        self.assertEqual(self.essen("anna", FREITAG)["status"], "bestellt")


class AbbestellenMitMenue(KernServer):
    def menue_lesen(self, menue):
        self.anbieter.bestellt_menue = {("anna", FREITAG): menue}
        self.zustand._letzter_mensamax = None  # Mindestabstand zwischen zwei Abrufen von Hand gilt im Test nicht
        status, _ = self.api("POST", "/api/quellen/mensamax/abrufen", {"woche": MO.isoformat()})
        self.assertEqual(status, 202)
        self.abwarten()
        self.zustand.auffrischen()

    def test_inzwischen_gewechseltes_menue_wird_nicht_abbestellt(self):
        # Review des Nutzers (Codex, P1): Die alte Vorschau zeigte „Tagesessen Kita“. Nach einem Menüwechsel in MensaMax zum selben
        # Preis darf die alte Bestätigung das neu bestellte Essen nicht abbestellen.
        self.anbieter.zeilen = {"Allergikeressen": ("Seelachs", 380)}
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.menue_lesen("Tagesessen Kita")
        alt = self.vorschau(("anna", FREITAG), aktion="abbestellen")
        self.assertEqual(alt["kinder"][0]["tage"][0].get("menue"), "Tagesessen Kita")
        self.menue_lesen("Allergikeressen")
        koerper = {**self.tage(("anna", FREITAG), aktion="abbestellen"), "anfrage_id": "menue-ab-0001", "bestaetigt": self.bestaetigung(alt)}
        status, antwort = self.api("POST", "/api/essen/bestellen", koerper)
        self.assertNotEqual(status, 201, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        # Wiederholt mit derselben Kennung: weiterhin nichts gesendet.
        self.api("POST", "/api/essen/bestellen", koerper)
        self.assertEqual(self.anbieter.gesendet, [])
        # Eine Bestätigung ohne Menü (ältere Oberfläche) bindet nicht an das inzwischen gelesene Menü: ebenfalls nichts gesendet.
        ohne = {**self.bestaetigung(alt), "tage": [{k: w for k, w in t.items() if k != "menue"} for t in self.bestaetigung(alt)["tage"]]}
        status, antwort = self.api("POST", "/api/essen/bestellen", {**koerper, "anfrage_id": "menue-ab-0002", "bestaetigt": ohne})
        self.assertNotEqual(status, 201, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
        # Mit neuer Vorschau wird das gewechselte Menü abbestellt.
        neu = self.vorschau(("anna", FREITAG), aktion="abbestellen")
        self.assertEqual(neu["kinder"][0]["tage"][0].get("menue"), "Allergikeressen")
        status, antwort = self.api("POST", "/api/essen/bestellen", {**koerper, "anfrage_id": "menue-ab-0003", "bestaetigt": self.bestaetigung(neu)})
        self.assertEqual(status, 201, antwort)
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_menue_in_der_bestaetigung_nur_beim_abbestellen(self):
        v = self.vorschau(("anna", FREITAG))
        b = self.bestaetigung(v)
        b["tage"][0]["menue"] = "Tagesessen Kita"
        status, antwort = self.api("POST", "/api/essen/bestellen", {**self.tage(("anna", FREITAG)), "anfrage_id": "menue-be-0001", "bestaetigt": b})
        self.assertEqual(status, 400, antwort)
        self.assertEqual(self.anbieter.gesendet, [])
