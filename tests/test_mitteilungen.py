"""Mitteilungen hinter der Glocke (homebase/mitteilungen.py, static/mitteilungen.js): Entscheidung des Nutzers vom 28.12.2026.

Geprüft werden Liste und Lesestand je Zugang auf dem Server und Glocke und Liste im Browser. Nur Simulator und erfundene Daten für zwei Kinder.
"""

from __future__ import annotations

import json
import re
import threading
import time
import unittest
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import quote

from homebase import mitteilungen

from . import test_api, test_automatik, test_essen_neu
from .hilfen import ansicht_oeffnen
from .test_buchen import FREITAG, HANDY, MONTAG, PC, PFLICHT, sync_playwright
from .test_quellen import MO

TABLET = (1280, 800)


class Abfragen:
    def liste(self, keks="eltern"):
        status, antwort = self.api("GET", "/api/mitteilungen", keks=keks)
        self.assertEqual(status, 200, antwort)
        return antwort["mitteilungen"]

    def lesen(self, *eintraege, keks="eltern"):
        return self.api("POST", "/api/mitteilungen/gelesen", {"gelesen": list(eintraege)}, keks=keks)

    def ergebnis(self, kennung, keks="eltern"):
        return self.api("GET", f"/api/mitteilungen/ergebnis?id={quote(kennung)}", keks=keks)

    def nicht_gesendet(self, kind, kennung, tag=FREITAG):
        """Die Vorschau gilt nicht mehr: Der Server lehnt ab und sendet nichts."""
        status, antwort = self.senden((kind, tag), anfrage_id=kennung, vorschau={**self.vorschau((kind, tag)), "konto_stand": "x" * 64})
        self.assertEqual(status, 409, antwort)
        return antwort["fehler"]


class Auftraege(Abfragen, test_essen_neu.EssenNeu):
    def test_bestellung_fuer_zwei_kinder_steht_einmal_in_der_liste(self):
        self.assertEqual(self.liste(), [])
        for _ in range(2):  # die Wiederholung sendet nichts und meldet nichts zweites
            self.senden(("anna", FREITAG), ("ben", MONTAG))
        eintrag, = self.liste()
        self.assertEqual((eintrag["id"], eintrag["art"], eintrag["neu"], eintrag["von"], eintrag["bis"], len(eintrag["kinder"])),
                         ("auftrag-0001", "auftrag", True, FREITAG.isoformat(), MONTAG.isoformat(), 2))
        self.assertEqual((eintrag["teile"][0]["aktion"], eintrag["teile"][0]["gebucht"], eintrag["teile"][0]["unklar"]), ("bestellen", 2, 0))
        status, e = self.ergebnis("auftrag-0001")
        self.assertEqual((status, [g["kind"] for g in e["teile"][0]["gebucht"]], e["text"]), (200, ["anna", "ben"], None))

    def test_unklarer_tag_wird_nach_der_klaerung_wieder_neu(self):
        self.anbieter.nach_senden_defekt = {("ben", FREITAG)}
        self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.assertEqual([e["id"] for e in self.liste() if e["art"] == "stoerung" and e["neu"]], ["stoerung-mensamax-" + self.zustand.jetzt().isoformat(timespec="seconds")])
        vorher, = [e for e in self.liste() if e["art"] == "auftrag"]
        self.assertEqual((vorher["teile"][0]["gebucht"], vorher["teile"][0]["unklar"]), (1, 1))
        self.assertEqual(self.lesen({"id": vorher["id"], "stand": vorher["stand"]})[1]["mitteilungen"][0]["neu"], False)
        self.anbieter.nach_senden_defekt = set()
        self.spaeter()
        self.abrufen(self.zustand.jetzt())
        self.zustand.auffrischen()
        self.assertFalse(any(e["neu"] for e in self.liste() if e["art"] == "stoerung"))
        nachher, = [e for e in self.liste() if e["art"] == "auftrag"]
        self.assertEqual((nachher["teile"][0]["gebucht"], nachher["teile"][0]["unklar"], nachher["neu"]), (2, 0, True))
        self.assertTrue(self.lesen({"id": vorher["id"], "stand": vorher["stand"]})[1]["mitteilungen"][0]["neu"])  # gelesen war nur der alte Stand

    def test_gesendet_ohne_beleg_heisst_nie_nicht_bestellt(self):
        """Fund aus dem Review von PR #106: Die Liste sagte „nicht bestellt“, das Ergebnisfenster „Stand unbekannt“."""
        self.senden(("anna", FREITAG), ("ben", FREITAG))
        speicher = self.zustand.speicher
        zeile = {**speicher.bestellanfrage_laden("auftrag-0001")["gebucht"][1], "grund": "Woche nicht mehr lesbar"}
        def setzen(manuell, gesendet=True):
            with speicher._verbindung() as db:
                roh = json.loads(db.execute("SELECT ergebnis FROM bestellanfragen WHERE anfrage_id = 'auftrag-0001'").fetchone()[0])
                roh["gebucht"], roh["nicht_gebucht"] = [z for z in roh["gebucht"] if z["kind"] == "anna"], [zeile]
                db.execute("UPDATE bestellanfragen SET ergebnis = ? WHERE anfrage_id = 'auftrag-0001'", (json.dumps(roh),))
                db.execute("UPDATE buchungen SET zustand = 'nicht_gebucht', manuell = ?, gesendet = CASE WHEN ? THEN gesendet END WHERE kind = 'ben'", (manuell, gesendet))
        def zahlen():
            eintrag, = [e for e in self.liste() if e["art"] == "auftrag"]
            teil, = self.ergebnis("auftrag-0001")[1]["teile"]
            self.assertEqual((eintrag["teile"][0]["unklar"], eintrag["teile"][0]["nicht_gebucht"]), (len(teil["unklar"]), len(teil["nicht_gebucht"])))
            return eintrag["teile"][0]["gebucht"], eintrag["teile"][0]["unklar"], eintrag["teile"][0]["nicht_gebucht"], eintrag["stand"]
        setzen(1)
        self.assertEqual(zahlen()[:3], (1, 1, 0))
        setzen(0)
        self.assertEqual(zahlen()[:3], (1, 0, 1))
        # Belegter Ausgang: Er bleibt, auch wenn der Tagesstand später veraltet.
        self.spaeter(60 * 24 * 3)
        self.assertEqual(zahlen()[:3], (1, 0, 1))
        # Nie gesendet und der Tag ist gerade nicht lesbar: unklar, aber nicht wieder neu.
        setzen(0, gesendet=False)
        *_, vorher = zahlen()
        speicher.essen_speichern("ben", [{"datum": FREITAG, "status": None, "hinweis": "nicht lesbar"}], None, self.zustand.jetzt(), speicher.mensamax_kennzeichen()["ben"])
        self.zustand.auffrischen()
        self.assertEqual(zahlen(), (1, 1, 0, vorher))

    def test_nicht_gesendet_bleibt_auch_nach_neustart_und_quittieren_stehen(self):
        text = self.nicht_gesendet("anna", "ausgang-0001")
        eintrag, = self.liste()
        self.assertEqual((eintrag["art"], eintrag["abgebrochen"], eintrag["neu"]), ("nichts_gesendet", False, True))
        self.assertNotIn(text, str(eintrag))
        self.assertEqual(self.api("POST", "/api/essen/abschluesse/quittieren", {"anfrage_id": "ausgang-0001"})[0], 200)
        self.zustand._abschluesse.clear()  # wie nach einem Neustart
        self.assertEqual([(e["id"], e["neu"]) for e in self.liste()], [("ausgang-0001", False)])
        self.assertEqual((self.ergebnis("ausgang-0001")[1]["text"], self.ergebnis("ausgang-0001")[1]["teile"]), (text, []))
        self.assertEqual(self.anbieter.gesendet, [])

    def test_abgebrochen_vor_und_waehrend_des_sendens(self):
        self.zustand._stopp.add("abbruch-0001")  # „Abbrechen“ kam noch vor dem ersten Klick an
        self.assertEqual(self.senden(("anna", FREITAG), anfrage_id="abbruch-0001")[0], 409)

        def beim_klick(kind, tag):  # erst der zweite Tag bemerkt den Wunsch
            abbrechen = threading.Thread(target=self.zustand.bestellung_abbrechen, args=("abbruch-0002",), daemon=True)
            abbrechen.start()
            ende = time.monotonic() + 5
            while not self.zustand._gestoppt("abbruch-0002") and time.monotonic() < ende:
                time.sleep(0.01)
        self.anbieter.beim_klick = beim_klick
        self.spaeter()
        self.senden(("anna", FREITAG), ("ben", MONTAG), anfrage_id="abbruch-0002")
        self.assertEqual([(e["id"], e["art"], e["abgebrochen"]) for e in self.liste()],
                         [("abbruch-0002", "auftrag", True), ("abbruch-0001", "nichts_gesendet", True)])
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def test_beides_in_einem_zug_ist_eine_mitteilung(self):
        self.anbieter.bestellt = {("anna", FREITAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        teile = {aktion: {**self.tage((kind, FREITAG), aktion=aktion), "bestaetigt": self.bestaetigung(self.vorschau((kind, FREITAG), aktion=aktion))}
                 for aktion, kind in (("abbestellen", "anna"), ("bestellen", "ben"))}
        self.assertEqual(self.api("POST", "/api/essen/beides", {"anfrage_id": "beides-0001", **teile})[0], 201)
        eintrag, = [e for e in self.liste() if e["art"] == "auftrag"]
        self.assertEqual((eintrag["id"], [(t["aktion"], t["gebucht"]) for t in eintrag["teile"]]), ("beides-0001", [("abbestellen", 1), ("bestellen", 1)]))
        self.assertEqual([t["gebucht"][0]["kind"] for t in self.ergebnis("beides-0001")[1]["teile"]], ["anna", "ben"])


class Gelesen(Abfragen, test_essen_neu.EssenNeu):
    def test_jeder_zugang_hat_seinen_eigenen_stand(self):
        self.senden(("anna", FREITAG), ("ben", FREITAG))
        tablet = self.anmelden(test_api.FAMILIE)
        self.assertEqual(self.lesen({"id": "auftrag-0001"})[0], 200)
        self.assertEqual([[e["neu"] for e in self.liste(keks)] for keks in ("eltern", tablet)], [[False], [True]])
        self.assertEqual(self.lesen({"id": "auftrag-0001"}, keks=tablet)[1]["mitteilungen"][0]["neu"], False)

    def test_ohne_anmeldung_und_ungueltige_angaben(self):
        self.senden(("anna", FREITAG))
        for methode, pfad, koerper in (("GET", "/api/mitteilungen", None), ("GET", "/api/mitteilungen/ergebnis?id=auftrag-0001", None),
                                       ("POST", "/api/mitteilungen/gelesen", {"gelesen": [{"id": "auftrag-0001"}]})):
            self.assertEqual(self.api(methode, pfad, koerper, keks=None)[0], 401, pfad)
        for koerper in ({}, [], {"gelesen": []}, {"gelesen": "x"}, {"gelesen": [{}]}, {"gelesen": [{"id": 1}]}, {"gelesen": [{"id": "a", "x": "b"}]},
                        {"gelesen": [{"id": "a" * 101}]}, {"gelesen": [{"id": "a"}] * 201}, {"gelesen": [{"id": "a"}], "konto": "papa"}):
            self.assertEqual(self.api("POST", "/api/mitteilungen/gelesen", koerper)[0], 400, koerper)
        self.assertEqual(self.lesen({"id": "unbekannt-1"})[0], 200)  # merkt sich nichts Unbekanntes
        self.assertEqual(self.zustand.speicher.mitteilungen_grundlage("eltern", self.zustand.jetzt())["gelesen"], {})
        for kennung in ("", "unbekannt-1"):
            self.assertEqual(self.ergebnis(kennung)[0], 404)
        self.assertTrue(self.liste()[0]["neu"])

    def test_verspaetete_anfrage_setzt_neueren_lesestand_nicht_zurueck(self):
        """Fund aus dem Review von PR #106: Ein zweiter Tab hatte den geklärten Ausgang schon gelesen, die ältere Anfrage machte ihn wieder neu."""
        self.anbieter.nach_senden_defekt = {("ben", FREITAG)}
        self.senden(("anna", FREITAG), ("ben", FREITAG))
        def auftrag():
            return next(e for e in self.liste() if e["art"] == "auftrag")
        alt = auftrag()["stand"]
        speicher, angekommen, weiter = self.zustand.speicher, threading.Event(), threading.Event()
        speichern = speicher.mitteilungen_gelesen
        def anhalten(konto, staende, *rest):
            if staende.get("auftrag-0001") == alt:
                angekommen.set()
                weiter.wait(20)
            speichern(konto, staende, *rest)
        with patch.object(speicher, "mitteilungen_gelesen", side_effect=anhalten):
            aelter = threading.Thread(target=self.lesen, args=({"id": "auftrag-0001", "stand": alt},), daemon=True)
            aelter.start()
            try:
                self.assertTrue(angekommen.wait(20))
                self.anbieter.nach_senden_defekt = set()
                self.spaeter()
                self.abrufen(self.zustand.jetzt())
                self.zustand.auffrischen()
                neu = auftrag()["stand"]
                self.assertNotEqual(neu, alt)
                self.assertEqual(self.lesen({"id": "auftrag-0001", "stand": neu})[0], 200)
                self.assertFalse(auftrag()["neu"])
            finally:
                weiter.set()
                aelter.join(20)
        self.assertFalse(aelter.is_alive())
        self.assertFalse(auftrag()["neu"])

    def test_nach_dreissig_tagen_verschwinden_mitteilung_und_lesestand(self):
        self.nicht_gesendet("ben", "ausgang-0001", MONTAG)
        self.senden(("anna", FREITAG))
        self.lesen({"id": "ausgang-0001"})
        speicher, jetzt = self.zustand.speicher, self.zustand.jetzt()
        self.zustand.jetzt_fest = jetzt + timedelta(days=29)
        speicher.aufraeumen(self.zustand.jetzt())
        self.assertEqual(len(self.liste()), 2)
        self.zustand.jetzt_fest = jetzt + timedelta(days=32)
        self.eltern = self.anmelden(test_api.ELTERN)
        self.assertEqual(self.liste(), [])
        speicher.aufraeumen(self.zustand.jetzt())
        with speicher._verbindung() as db:
            self.assertEqual([db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("mitteilungen", "mitteilungen_gelesen")], [0, 0])

    def test_was_vor_der_ersten_glocke_geschah_gilt_als_gelesen(self):
        self.senden(("anna", FREITAG))
        speicher = self.zustand.speicher
        spaeter = self.zustand.jetzt() + timedelta(hours=1)
        with speicher._verbindung() as db:  # wie bei einer vorhandenen Datenbank: Der Server startet erst danach mit der Glocke
            db.execute("DELETE FROM meta WHERE schluessel = 'mitteilungen_beginn'")
        speicher.mitteilungen_beginn(spaeter)
        speicher.mitteilungen_beginn(spaeter - timedelta(days=5))  # ein weiterer Start ändert nichts
        self.assertEqual([e["neu"] for e in self.liste()], [False])


class Quellen(Abfragen, test_automatik.AutomatikBasis):
    def test_stoerung_beginnt_und_endet_einmal(self):
        speicher, jetzt = self.zustand.speicher, self.zustand.jetzt()
        abrufe = [(60, True, True), (50, False, True), (40, False, False), (30, True, False), (20, True, True), (10, True, True)]
        for minuten, anna, ben in abrufe[:3]:
            for kind, ok in (("anna", anna), ("ben", ben)):
                speicher.protokollieren("mensamax", f"{kind} {MO.isoformat()}", ok, None if ok else "nicht erreichbar", jetzt - timedelta(minutes=minuten))
        # Der Server startete im Test erst „jetzt“: Beginn zurücksetzen, sonst gälte alles als alt.
        with speicher._verbindung() as db:
            db.execute("UPDATE meta SET wert = ? WHERE schluessel = 'mitteilungen_beginn'", ((jetzt - timedelta(days=1)).isoformat(),))
        eintrag, = [e for e in self.liste() if e["art"] == "stoerung"]
        self.assertEqual((eintrag["quelle"], eintrag["ende"], eintrag["neu"]), ("mensamax", None, True))
        self.assertNotIn("nicht erreichbar", str(eintrag))
        for minuten, anna, ben in abrufe[3:]:
            for kind, ok in (("anna", anna), ("ben", ben)):
                speicher.protokollieren("mensamax", f"{kind} {MO.isoformat()}", ok, None, jetzt - timedelta(minutes=minuten))
        geklaert, = [e for e in self.liste() if e["art"] == "stoerung"]
        self.assertEqual((geklaert["id"], geklaert["neu"]), (eintrag["id"], False))
        self.assertEqual(geklaert["ende"], (jetzt - timedelta(minutes=20)).isoformat(timespec="seconds"))
        self.assertEqual(self.ergebnis(eintrag["id"])[0], 404)  # hat kein Ergebnisfenster

    def test_lange_stoerung_wird_nach_dreissig_tagen_nicht_wieder_neu(self):
        """Fund aus dem Review von PR #106: Fiel der erste Fehlabruf aus dem Zeitraum, begann dieselbe Störung mit dem nächsten von vorn."""
        speicher, beginn = self.zustand.speicher, self.zustand.jetzt()
        familie = {**speicher.familie(), "kalender": [{"id": k, "name": k, "art": "familie", "google_id": f"{k}@example.org"} for k in ("kita", "sport")]}
        # Erst fällt „kita“ aus, dann zusätzlich „sport“; „kita“ geht wieder: durchgehend dieselbe Störung. „weg“ gibt es nicht mehr.
        laeufe = {0: (True, True), 1: (False, True), 3: (False, False), 10: (True, False), 33: (True, False), 40: (True, True), 41: (True, False)}
        def stand(tag):
            self.zustand.jetzt_fest = beginn + timedelta(days=tag, hours=1)
            self.eltern = self.anmelden(test_api.ELTERN)
            return [(e["id"], e["neu"], e["ende"] is None) for e in self.liste() if e["art"] == "stoerung"]
        def kennung(tag):
            return f"stoerung-google-{(beginn + timedelta(days=tag)).isoformat(timespec='seconds')}"
        with patch.object(speicher, "familie", return_value=familie):
            for tag, (kita, sport) in laeufe.items():
                for ziel, ok in (("kita", kita), ("sport", sport), ("weg", False)):
                    speicher.protokollieren("google", ziel, ok, None, beginn + timedelta(days=tag))
                if tag == 3:
                    self.assertEqual(stand(3), [(kennung(1), True, True)])
                    self.lesen({"id": kennung(1)})
                if tag in (10, 33):
                    self.assertEqual(stand(tag), [(kennung(1), False, True)] if tag == 10 else [])
                    speicher.aufraeumen(self.zustand.jetzt())
            self.assertEqual(stand(41), [(kennung(41), True, True)])  # erst nach einem fehlerfreien Abruf eine neue

    def test_stoerung_endet_erst_wenn_jede_betroffene_woche_gelesen_ist(self):
        """Fund aus dem Review von PR #106: Eine andere Woche desselben Kindes erklärte die Störung für behoben."""
        naechste, uebernaechste = MO + timedelta(days=7), MO + timedelta(days=14)
        beginn = self.zustand.jetzt() - timedelta(hours=9)
        def stand(*laeufe):
            protokoll = [((beginn + timedelta(hours=i)).isoformat(timespec="seconds"), "mensamax", f"{kind} {woche.isoformat()}", ok, None)
                         for i, lauf in enumerate(laeufe) for kind, woche, ok in lauf]
            return [(e["zeit"][11:13], e["ende"] and e["ende"][11:13]) for e in mitteilungen.stoerungen(protokoll, {"mensamax": {"anna", "ben"}})]
        h = [(beginn + timedelta(hours=i)).isoformat()[11:13] for i in range(6)]
        fehler = [("anna", naechste, False), ("ben", naechste, True)]
        self.assertEqual(stand(fehler, [("anna", uebernaechste, True)]), [(h[0], None)])
        self.assertEqual(stand(fehler, [("ben", naechste, True)], [("anna", naechste, True)]), [(h[0], h[2])])
        # Alles fällt aus, während eine einzelne Woche noch offen ist: neue Störung, die für sich endet.
        self.assertEqual(stand(fehler, [("anna", uebernaechste, True)], [("anna", uebernaechste, False), ("ben", uebernaechste, False)],
                               [("anna", uebernaechste, True), ("ben", uebernaechste, True)]), [(h[0], None), (h[2], h[3])])
        # Eine vergangene Woche liest niemand mehr: Sie hält die Störung nicht offen, sobald das Kind wieder lesbar ist.
        alt = beginn.date() - timedelta(days=beginn.weekday() + 7)
        self.assertEqual(stand([("anna", alt, False)], [("ben", naechste, True)]), [(h[0], None)])
        self.assertEqual(stand([("anna", alt, False)], [("anna", naechste, True)]), [(h[0], h[1])])

    def test_verschwundene_bestellung_ist_zu_pruefen_bis_sie_im_profil_gesehen_wurde(self):
        self.anbieter.bestellt = {("anna", MO), ("ben", MO)}
        self.stand_lesen(self.zustand.jetzt() + timedelta(minutes=1))
        self.anbieter.bestellt = {("ben", MO)}
        self.spaeter(5)
        self.stand_lesen(self.zustand.jetzt())
        eintrag, = [e for e in self.liste() if e["art"] == "hinweis"]
        self.assertEqual((eintrag["pruefen"], eintrag["neu"], eintrag["von"], len(eintrag["kinder"])), (True, True, MO.isoformat(), 1))
        self.api("PUT", "/api/essen/hinweis", {"id": int(eintrag["id"].removeprefix("hinweis-"))})
        self.assertEqual([e["neu"] for e in self.liste() if e["art"] == "hinweis"], [False])

    def test_automatische_bestellung(self):
        self.einschalten()
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        eintrag, = [e for e in self.liste() if e["art"] == "automatik"]
        self.assertEqual((eintrag["teile"][0]["gebucht"], eintrag["fehler"], eintrag["neu"], len(eintrag["kinder"])), (10, False, True, 2))
        e = self.ergebnis(eintrag["id"])[1]
        self.assertEqual((len(e["teile"][0]["gebucht"]), e["text"]), (10, None))


@unittest.skipUnless(sync_playwright or PFLICHT, "Playwright fehlt")
class Glocke(Abfragen, test_essen_neu.EssenNeu):
    setUpClass = classmethod(lambda cls: test_essen_neu.OberflaecheEssenNeu.setUpClass.__func__(cls))
    tearDownClass = classmethod(lambda cls: test_essen_neu.OberflaecheEssenNeu.tearDownClass.__func__(cls))
    seite = test_essen_neu.OberflaecheEssenNeu.seite
    browser_anmelden = test_essen_neu.OberflaecheEssenNeu.browser_anmelden
    zelle = test_essen_neu.OberflaecheEssenNeu.zelle

    def glocke(self, seite, name):
        return seite.get_by_role("button", name=re.compile(f"^{name}$"))

    def test_glocke_steht_ueberall_rechts_im_kopf_und_die_liste_passt_ins_bild(self):
        self.senden(("anna", FREITAG), ("ben", FREITAG))
        self.nicht_gesendet("ben", "ausgang-0001", MONTAG)
        for groesse, rolle, person in ((HANDY, test_api.ELTERN, "mama"), ((320, 640), test_api.ELTERN, "mama"), (TABLET, test_api.FAMILIE, None), (PC, test_api.ELTERN, "papa")):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, rolle, person)
                # Die Übersicht am Handy braucht einen echten persönlichen Zugang (test_uebersicht_am_handy).
                for ziel in (*(["#/tag/2026-12-03"] if groesse[0] > 760 else []), f"#/organisieren/essen/{MONTAG}", "#/organisieren/ausnahmen", *(["#/profil"] if rolle == test_api.ELTERN else [])):
                    ansicht_oeffnen(seite, ziel)
                    if "essen" in ziel:
                        self.zelle(seite, "anna", MONTAG).wait_for()
                    knopf = self.glocke(seite, "Mitteilungen, 2 neu, bitte prüfen")
                    knopf.wait_for()
                    r = knopf.bounding_box()
                    self.assertGreater(r["x"] + r["width"], groesse[0] * (0.85 if groesse[0] < 760 else 0.6), ziel)
                    self.assertLess(r["y"], 60, ziel)
                    self.assertTrue(knopf.evaluate("(e) => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }"), ziel)
                    self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - innerWidth"), 0, ziel)
                knopf.click()
                fenster = seite.get_by_role("dialog", name="Mitteilungen")
                fenster.get_by_role("heading", name="Bitte prüfen").wait_for()
                r = fenster.bounding_box()
                self.assertTrue(r["x"] >= 0 and r["x"] + r["width"] <= groesse[0] and r["y"] >= 0 and r["y"] + r["height"] <= groesse[1] + 1, r)
                self.assertEqual(fenster.get_by_role("button", name="Schließen").count(), 1)
                seite.keyboard.press("Escape")
                fenster.wait_for(state="hidden")
                self.assertEqual(seite.evaluate("document.activeElement.id"), "glocke")

    def test_ergebnis_ansehen_macht_gelesen_und_gilt_nur_fuer_diesen_zugang(self):
        self.senden(("anna", FREITAG), ("ben", FREITAG))
        text = self.nicht_gesendet("ben", "ausgang-0001", MONTAG)
        self.zustand._abschluesse.clear()
        self.zustand._fertige.clear()  # wie nach einem Neustart: Nur der Speicher kennt die Ergebnisse noch
        seite = self.seite(HANDY, person="mama")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        self.glocke(seite, "Mitteilungen, 2 neu, bitte prüfen").click()
        seite.get_by_role("button", name="Eine Bestellung wurde nicht gesendet").click()
        seite.locator("#fenster").get_by_text(text).wait_for()
        seite.keyboard.press("Escape")
        self.glocke(seite, "Mitteilungen, 1 neu").click()
        seite.locator("[data-mitteilung=auftrag-0001]").click()
        seite.locator("#fenster").get_by_text("Von MensaMax bestätigt").wait_for()
        seite.keyboard.press("Escape")
        self.glocke(seite, "Mitteilungen").click()
        fenster = seite.get_by_role("dialog", name="Mitteilungen")
        self.assertEqual((fenster.get_by_role("heading", level=3).all_text_contents(), fenster.locator(".mitteilung").count()), (["Heute"], 2))
        self.assertTrue(fenster.get_by_role("button", name="Alle gelesen").is_hidden())
        tablet = self.seite(TABLET, test_api.FAMILIE)
        self.glocke(tablet, "Mitteilungen, 2 neu, bitte prüfen").click()
        tablet.get_by_role("button", name="Alle gelesen").click()
        self.glocke(tablet, "Mitteilungen").wait_for(state="attached")
        self.assertEqual(tablet.evaluate("document.activeElement.id"), "mitteilungen-titel")

    def test_von_zwei_angetippten_ergebnissen_erscheint_das_zuletzt_gewaehlte(self):
        # Wie im sechsten Review von LunchLoop PR #75: Die frühere Antwort öffnete ihr Ergebnis und verdrängte das zuletzt gewählte.
        self.senden(("anna", FREITAG))
        text = self.nicht_gesendet("ben", "ausgang-0001", MONTAG)
        self.zustand._abschluesse.clear()
        self.zustand._fertige.clear()  # wie nach einem Neustart: Nur der Speicher kennt die Ergebnisse noch
        seite = self.seite(PC)
        wartend = {}
        seite.route("**/api/mitteilungen/ergebnis?*", lambda route: wartend.update({route.request.url.rsplit("=", 1)[1]: route}))
        self.glocke(seite, "Mitteilungen, 2 neu, bitte prüfen").click()
        for kennung in ("auftrag-0001", "ausgang-0001"):
            with seite.expect_request(lambda a, k=kennung: a.url.endswith(f"ergebnis?id={k}")):
                seite.locator(f"[data-mitteilung={kennung}]").click()
        for kennung in ("auftrag-0001", "ausgang-0001"):
            with seite.expect_response(lambda r, k=kennung: r.url.endswith(f"ergebnis?id={k}")):
                wartend[kennung].continue_()
        seite.locator("#fenster").get_by_text(text).wait_for()
        seite.keyboard.press("Escape")
        self.glocke(seite, "Mitteilungen, 1 neu").wait_for()
        self.assertEqual({e["id"]: e["neu"] for e in self.liste(keks="eltern")}["auftrag-0001"], True)

    def test_leer_ohne_verbindung_und_nach_dem_abmelden(self):
        seite = self.seite(PC)
        self.glocke(seite, "Mitteilungen").click()
        fenster = seite.get_by_role("dialog", name="Mitteilungen")
        fenster.get_by_text("Noch keine Mitteilungen.").wait_for()
        self.senden(("anna", FREITAG))
        with self.zustand._laufend_sperre:
            self.zustand._fertige.clear()  # wie nach einem Neustart des Servers: Sonst zeigt je nach Takt die Bestelloberfläche das Ergebnis selbst
        seite = self.seite(PC)
        fenster = seite.get_by_role("dialog", name="Mitteilungen")
        self.glocke(seite, "Mitteilungen, 1 neu").click()
        fenster.locator("[data-mitteilung=auftrag-0001]").wait_for()
        seite.keyboard.press("Escape")
        seite.route("**/api/mitteilungen**", lambda r: r.abort())
        self.glocke(seite, "Mitteilungen, 1 neu").click()
        fenster.get_by_text("Keine Verbindung zu homebase.", exact=False).wait_for()
        self.assertEqual(fenster.locator("[data-mitteilung]").count(), 1)  # der letzte Stand bleibt lesbar
        fenster.locator("[data-mitteilung]").click()
        fenster.get_by_text("Das Ergebnis ließ sich nicht laden.", exact=False).wait_for()
        seite.evaluate("async () => (await import('/mitteilungen.js')).laden()")  # ein Abgleich im Hintergrund nimmt die Meldung nicht weg
        self.assertIn("Das Ergebnis ließ sich nicht laden.", fenster.inner_text())
        seite.evaluate("() => zeigeAnmeldung()")
        fenster.wait_for(state="hidden")
        self.assertEqual(seite.locator("#mitteilungen-liste [data-mitteilung]").count(), 0)


if __name__ == "__main__":
    unittest.main()
