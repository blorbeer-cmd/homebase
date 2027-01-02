"""Erinnerung am Vorabend (homebase/erinnerung.py) und „Essen gleich abbestellen“ beim Eintragen einer Ausnahme.

Nur Simulator und erfundene Daten für zwei Kinder; kein Test spricht einen Push-Dienst an.
"""

import json
import sqlite3
import threading
import time as uhr
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from homebase import abruf, erinnerung, regeln, server
from homebase.bestellkern import mensamax
from homebase.regeln import Einstellungen

from . import test_api, test_buchen, test_push
from .hilfen import ansicht_oeffnen, ausnahme_formular, ausnahme_kinder_waehlen, ausnahme_loeschen, ausnahme_tage_waehlen
from .test_buchen import DIENSTAG, HANDY, MO, MONTAG, PC, PFLICHT, sync_playwright

SONNTAG = MONTAG - timedelta(days=1)
MITTWOCH = MONTAG + timedelta(days=2)


def warten(bedingung, sekunden=10):
    ende = uhr.monotonic() + sekunden
    while not bedingung():
        if uhr.monotonic() > ende:
            raise AssertionError("Bedingung nicht eingetreten")
        uhr.sleep(0.01)


ALLE = {(kind, MO + timedelta(days=i)) for kind in ("anna", "ben") for i in range(19)}


class ErinnerungBasis(test_push.PushBasis):
    def setUp(self):
        super().setUp()
        self.einschalten_push(self.mama)
        self.einschalten_push(self.papa)
        self.anbieter.bestellt = set(ALLE)

    def ausnahme(self, **angaben):
        self.zustand.speicher.ausnahme_anlegen(angaben, f"ausnahme-{len(self.zustand.speicher.daten()['ausnahmen'])}", self.zustand.jetzt())
        self.zustand.daten_neu_laden()

    def abends(self, tag, uhrzeit=time(18, 0), lesen=True):
        self.zustand.jetzt_fest = datetime.combine(tag, uhrzeit, regeln.ZEITZONE)
        if lesen:
            self.stand_lesen(self.zustand.jetzt() - timedelta(hours=1))

    def pruefen(self):
        """Eine Runde des Hintergrunds. Rückgabe: alle Texte bisher auf dem Handy von Mama."""
        self.zustand.erinnerung_pruefen()
        return [n["text"] for n in self.nachrichten(self.mama)]


class Erinnerung(ErinnerungBasis):
    def test_offenes_fuer_morgen_geht_einmal_an_beide_eltern_ohne_namen(self):
        self.anbieter.bestellt -= {("anna", MONTAG), ("ben", MONTAG)}
        self.ausnahme(art="zustaendigkeit", kind="ben", datum=MONTAG.isoformat(), holt=None, notiz="Zahnarzt geheim")
        self.abends(SONNTAG, time(17, 59))
        self.assertEqual(self.pruefen(), [])  # erst ab der eingestellten Uhrzeit
        self.abends(SONNTAG)
        text = "Mo 07.12.: Abholung, Essen (2 Kinder). Bitte in homebase nachsehen."
        self.assertEqual(self.pruefen(), [text])
        self.assertEqual(self.nachrichten(self.papa), self.nachrichten(self.mama))
        nachricht = self.nachrichten(self.mama)[0]
        self.assertEqual((nachricht["titel"], nachricht["ziel"]), ("Für morgen ist noch etwas offen", f"#/tag/{MONTAG}"))
        for geheim in ("Anna", "Ben", "Zahnarzt", "€"):
            self.assertNotIn(geheim, json.dumps(nachricht, ensure_ascii=False))
        self.spaeter(5)
        self.assertEqual(self.pruefen(), [text])  # nächste Runde: keine zweite
        neu = server.Zustand(None, dict(test_api.CODES), self.zustand.jetzt(), self.ordner.name, basis_roh=self.roh, echt=True,
                             geheim_fabrik=lambda: self.ablage, buchen=True, buchen_fn=self.anbieter)
        with patch.object(neu.push, "senden") as senden:
            neu.erinnerung_pruefen()
        senden.assert_not_called()  # auch nach einem Neustart am selben Abend

    def test_nichts_offen_keine_nachricht_und_am_naechsten_abend_wieder(self):
        self.abends(SONNTAG)
        self.assertEqual(self.pruefen(), [])
        self.anbieter.bestellt -= {("ben", DIENSTAG)}
        self.abends(MONTAG)
        self.assertEqual(self.pruefen(), ["Di 08.12.: Essen. Bitte in homebase nachsehen."])

    def test_verpasste_uhrzeit_wird_am_selben_abend_nachgeholt(self):
        self.anbieter.bestellt -= {("anna", MONTAG)}
        self.abends(SONNTAG, time(21, 30))
        self.assertEqual(self.pruefen(), ["Mo 07.12.: Essen. Bitte in homebase nachsehen."])

    def test_fruehere_frist_erinnert_am_letzten_abend_davor(self):
        # Bestellen bis zum Vortag 08:00: Für Mittwoch reicht der Dienstagabend nicht mehr, deshalb kommt die Erinnerung am Montag.
        self.zustand.einstellungen = replace(self.zustand.einstellungen, bestellen_tage_vorher=1, bestellen_bis=time(8, 0),
                                             abbestellen_tage_vorher=1, abbestellen_bis=time(8, 0))
        self.anbieter.bestellt -= {("anna", MITTWOCH), ("ben", MITTWOCH)}
        self.abends(SONNTAG)
        self.assertEqual(self.pruefen(), [])
        self.abends(MONTAG)
        self.assertEqual(self.pruefen(), ["Frist läuft bald ab: Mi 09.12.: Essen (2 Kinder). Bitte in homebase nachsehen."])
        self.assertEqual((self.nachrichten(self.mama)[0]["titel"], self.nachrichten(self.mama)[0]["ziel"]),
                         ("Essen: Die Frist läuft bald ab", f"#/tag/{MITTWOCH}"))

    def test_frist_kurz_nach_der_erinnerung_zaehlt_als_vorher(self):
        self.zustand.einstellungen = replace(self.zustand.einstellungen, bestellen_tage_vorher=1, bestellen_bis=time(18, 30))
        self.anbieter.bestellt -= {("anna", DIENSTAG)}
        self.abends(SONNTAG)
        self.assertEqual(self.pruefen(), ["Frist läuft bald ab: Di 08.12.: Essen. Bitte in homebase nachsehen."])

    def test_ausfallende_uhrzeit_erinnert_in_der_nacht_der_sommerzeit_ab_drei_uhr(self):
        # 02:45 gibt es am 28.03.2027 nicht: Die Prüfung läuft ab 03:00, bis zur Frist um 04:15 bleiben 75 Minuten.
        einst = Einstellungen(erinnerung_vortag=time(2, 45), bestellen_tage_vorher=2, bestellen_bis=time(4, 15))
        essen = date(2027, 3, 30)
        self.assertEqual(erinnerung._erinnern_am(essen, erinnerung._frist(essen, "bestellen", einst), einst), date(2027, 3, 28))
        tage = [{"datum": str(essen), "kinder": [{"id": k, "essen": {"status": regeln.NICHT_BESTELLT}} for k in ("anna", "ben")],
                 "hinweise": [{"art": regeln.ESSEN_FEHLT, "kind": "ben", "essen": {"aktion": "bestellen", "vorbei": False}}]}]
        jetzt = datetime(2027, 3, 28, 3, 0, tzinfo=regeln.ZEITZONE)
        self.assertTrue(erinnerung.zeit_erreicht(jetzt, einst))
        self.assertEqual(erinnerung.offene_punkte(tage, jetzt, einst), ({}, {essen: {"Essen": {"ben"}}}))

    def test_vorlauf_von_einer_stunde_gilt_auch_wenn_die_pruefung_kurz_nach_der_uhrzeit_laeuft(self):
        # Frist 19:00: Am Montag um 18:01 bliebe keine Stunde mehr, deshalb kommt die Erinnerung schon am Sonntag.
        self.zustand.einstellungen = replace(self.zustand.einstellungen, bestellen_tage_vorher=1, bestellen_bis=time(19, 0))
        self.anbieter.bestellt -= {("anna", DIENSTAG)}
        self.abends(SONNTAG, time(18, 1))
        self.assertEqual(self.pruefen(), ["Frist läuft bald ab: Di 08.12.: Essen. Bitte in homebase nachsehen."])

    def test_nachgeholte_erinnerung_kommt_bis_zum_ablauf_der_frist(self):
        self.zustand.einstellungen = replace(self.zustand.einstellungen, bestellen_tage_vorher=2, bestellen_bis=time(19, 30))
        self.anbieter.bestellt -= {("anna", MITTWOCH)}
        self.abends(MONTAG, time(19, 31))
        with self.subTest("Frist vorbei"):
            self.assertEqual(erinnerung.offene_punkte(erinnerung.tage(self.zustand.daten, self.zustand.jetzt(), self.zustand.einstellungen),
                                                      self.zustand.jetzt(), self.zustand.einstellungen), ({}, {}))
        self.abends(MONTAG, time(19, 20))  # homebase lief um 18:00 nicht: knapp ist besser als gar nicht
        self.assertEqual(self.pruefen(), ["Frist läuft bald ab: Mi 09.12.: Essen. Bitte in homebase nachsehen."])

    def test_noch_bestelltes_essen_nur_solange_die_abbestellfrist_laeuft(self):
        self.ausnahme(art="krank", kind="anna", datum=DIENSTAG.isoformat())
        for tage_vorher, erwartet in ((0, ["Di 08.12.: Essen. Bitte in homebase nachsehen."]), (1, [])):
            with self.subTest(tage_vorher=tage_vorher):
                self.post.clear()
                self.zustand.einstellungen = replace(self.zustand.einstellungen, abbestellen_tage_vorher=tage_vorher, abbestellen_bis=time(8, 0))
                self.abends(MONTAG)
                with self.zustand.speicher._verbindung() as db:
                    db.execute("DELETE FROM meta WHERE schluessel = 'erinnerung_tag'")
                self.assertEqual(self.pruefen(), erwartet)

    def test_alter_oder_fehlender_stand_heisst_unbekannt(self):
        self.stand_lesen(self.zustand.jetzt())  # Donnerstag; am Sonntagabend zu alt
        self.abends(SONNTAG, lesen=False)
        self.assertEqual(self.pruefen(), ["Mo 07.12.: Essen (Stand unbekannt) (2 Kinder). Bitte in homebase nachsehen."])

    def test_geaenderte_betreuungszeit_mit_bekanntem_stand_heisst_nicht_unbekannt(self):
        # Anna wird vor dem Mittagessen abgeholt: Die Eltern entscheiden, der Stand („bestellt“ bzw. „nicht bestellt“) ist aber bekannt.
        self.ausnahme(art="frueher_abholen", kind="anna", datum=DIENSTAG.isoformat(), abholen="11:00")
        self.zustand.einstellungen = replace(self.zustand.einstellungen, bestellen_tage_vorher=7, bestellen_bis=time(8, 0),
                                             abbestellen_tage_vorher=1, abbestellen_bis=time(8, 0))
        self.abends(SONNTAG)  # bestellt: Es zählt die Abbestellfrist am Montagmorgen, die Bestellfrist ist längst vorbei
        self.assertEqual(self.pruefen(), ["Frist läuft bald ab: Di 08.12.: Essen. Bitte in homebase nachsehen."])
        self.post.clear()
        self.anbieter.bestellt -= {("anna", DIENSTAG)}
        self.abends(MONTAG)
        self.assertEqual(self.pruefen(), ["Di 08.12.: Essen. Bitte in homebase nachsehen."])

    def test_vorlauf_gilt_auch_in_der_nacht_der_zeitumstellung(self):
        # Am 28.03.2027 springt die Uhr von 02:00 auf 03:00, am 31.10.2027 von 03:00 auf 02:00.
        for essen, bis, am in ((date(2027, 3, 30), time(3, 0), date(2027, 3, 27)), (date(2027, 3, 30), time(3, 40), date(2027, 3, 28)),
                               (date(2027, 11, 2), time(3, 0), date(2027, 10, 31))):
            with self.subTest(essen=essen, bis=bis):
                einst = Einstellungen(erinnerung_vortag=time(1, 30), bestellen_tage_vorher=2, bestellen_bis=bis)
                self.assertEqual(erinnerung._erinnern_am(essen, erinnerung._frist(essen, "bestellen", einst), einst), am)

    def test_alter_stand_nutzt_die_frist_die_zum_plan_passt(self):
        # Bestellfrist längst vorbei, Abbestellfrist Montag 08:00: Für die kranke Anna zählt am Sonntag das Abbestellen, bei Ben ist nach der
        # früheren Abholung offen, ob er mitisst. Am Mittwoch ist für beide Essen geplant und nichts mehr zu ändern.
        self.zustand.einstellungen = replace(self.zustand.einstellungen, bestellen_tage_vorher=5, bestellen_bis=time(8, 0),
                                             abbestellen_tage_vorher=1, abbestellen_bis=time(8, 0))
        self.stand_lesen(self.zustand.jetzt())  # Donnerstag; am Sonntagabend zu alt
        self.ausnahme(art="krank", kind="anna", datum=DIENSTAG.isoformat())
        self.ausnahme(art="frueher_abholen", kind="ben", datum=DIENSTAG.isoformat(), abholen="11:00")
        self.abends(SONNTAG, lesen=False)
        self.assertEqual(self.pruefen(), ["Mo 07.12.: Essen (Stand unbekannt) (2 Kinder). Frist läuft bald ab: Di 08.12.: Essen (Stand unbekannt) (2 Kinder). "
                                          "Bitte in homebase nachsehen."])
        self.abends(MONTAG, lesen=False)
        self.assertEqual(len(self.nachrichten(self.mama)), 1)
        self.assertNotIn("Mi 09.12.", self.pruefen()[-1])

    def test_laufende_abbestellung_zaehlt_nicht_als_offen(self):
        self.ausnahme(art="krank", kind="anna", datum=MONTAG.isoformat())
        self.abends(SONNTAG)
        with self.zustand.auftrag_laufend("auftrag-laeuft", [("anna", MONTAG)], "abbestellen"):
            self.assertEqual(self.pruefen(), [])

    def test_ohne_geraet_und_bei_stoerung_kein_fehler_und_keine_wiederholung(self):
        self.anbieter.bestellt -= {("anna", MONTAG)}
        self.antworten[self.mama.endpunkt] = [500, 500, 500]
        self.abends(SONNTAG)
        self.pruefen()
        self.assertEqual(len(self.nachrichten(self.papa)), 1)
        for g in (self.mama, self.papa):
            self.api("POST", "/api/push/aus", {"endpunkt": g.endpunkt})
        self.post.clear()
        self.anbieter.bestellt -= {("anna", DIENSTAG)}
        self.abends(MONTAG)
        self.assertEqual(self.pruefen(), [])


class AbbestellVorschlag(test_buchen.BuchenBasis):
    def vorschlag(self, keks="eltern", **ausnahme):
        status, antwort = self.api("POST", "/api/ausnahmen/vorschau", {"ausnahme": ausnahme}, keks=keks)
        self.assertEqual(status, 200, antwort)
        return antwort.get("essen", {}).get("paare")

    def test_nennt_bestellte_tage_der_gewaehlten_kinder(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG), ("ben", DIENSTAG)}
        self.stand_lesen(self.zustand.jetzt())
        tage = {"von": MONTAG.isoformat(), "bis": MITTWOCH.isoformat()}
        self.assertEqual(self.vorschlag(art="krank", kind="anna", **tage), [{"kind": "anna", "datum": str(MONTAG)}])
        self.assertEqual(self.vorschlag(art="essen_verzicht", kinder=["anna", "ben"], **tage),
                         [{"kind": "anna", "datum": str(MONTAG)}, {"kind": "ben", "datum": str(MONTAG)}, {"kind": "ben", "datum": str(DIENSTAG)}])
        self.assertEqual(self.vorschlag(keks=self.anmelden(test_api.FAMILIE), art="krank", kind="anna", **tage),
                         [{"kind": "anna", "datum": str(MONTAG)}])  # das Küchentablet darf auch bestellen
        self.assertIsNone(self.vorschlag(art="spaeter_bringen", kind="anna", datum=str(MONTAG), bringen="09:30"))
        self.assertEqual(self.vorschlag(art="krank", kind="anna", von=str(DIENSTAG), bis=str(MITTWOCH)), [])
        self.assertEqual(self.anbieter.gesendet, [])

    def essen(self, **ausnahme):
        return self.api("POST", "/api/ausnahmen/vorschau", {"ausnahme": ausnahme})[1]["essen"]

    def test_unbekannte_tage_werden_zum_lesen_angeboten(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", DIENSTAG)}
        self.stand_lesen(self.zustand.jetzt())
        self.spaeter(4 * 24 * 60)  # Montagmorgen: der Abruf ist zu alt
        tage = {"von": str(MONTAG), "bis": str(DIENSTAG)}
        e = self.essen(art="krank", kinder=["anna", "ben"], **tage)
        self.assertEqual((e["paare"], e["nichts_zu_tun"]), ([], False))
        self.assertEqual([(t["kind"], t["datum"], "grund" in t) for t in e["lesen"]],
                         [(k, str(d), False) for d in (MONTAG, DIENSTAG) for k in ("anna", "ben")])
        with self.zustand.auftrag_laufend("auftrag-laeuft", [("anna", MONTAG)], "abbestellen"):
            self.assertEqual([t["datum"] for t in self.essen(art="krank", kind="anna", **tage)["lesen"]], [str(DIENSTAG)])
        # Nach der Abbestellfrist kann homebase nichts mehr tun und sagt warum.
        self.zustand.einstellungen = replace(self.zustand.einstellungen, abbestellen_tage_vorher=1, abbestellen_bis=time(8, 0))
        self.assertEqual([t.get("grund") for t in self.essen(art="krank", kind="anna", **tage)["lesen"]],
                         ["Stand unbekannt, Abbestellfrist abgelaufen", None])

    def test_aktueller_stand_ohne_bestellung_meldet_nichts_zu_tun(self):
        self.stand_lesen(self.zustand.jetzt())
        e = self.essen(art="krank", kind="anna", von=str(MONTAG), bis=str(DIENSTAG))
        self.assertEqual((e["paare"], e["lesen"], e["nichts_zu_tun"]), ([], [], True))
        samstag = MONTAG + timedelta(days=5)  # ohne Betreuung: Der fehlende Stand verhindert die Aussage nicht
        self.assertTrue(self.essen(art="krank", kind="anna", von=str(MONTAG), bis=str(samstag))["nichts_zu_tun"])
        weit = MONTAG + timedelta(weeks=20)  # so weit zeigt MensaMax nichts: dazu gibt es nichts zu sagen
        e = self.essen(art="krank", kind="anna", datum=str(weit))
        self.assertEqual((e["paare"], e["lesen"], e["nichts_zu_tun"]), ([], [], False))

    def test_unbekannter_tag_mit_anderer_ausnahme_ist_keine_entwarnung(self):
        self.stand_lesen(self.zustand.jetzt())
        self.zustand.speicher.ausnahme_anlegen({"art": "essen_verzicht", "kind": "anna", "datum": str(MONTAG)}, "ausnahme-anna", self.zustand.jetzt())
        self.zustand.daten_neu_laden()
        with patch.object(self.zustand, "_ohne_nachweis", lambda daten: {("anna", str(MONTAG))}):
            e = self.essen(art="krank", kind="anna", von=str(MONTAG), bis=str(DIENSTAG))
        self.assertEqual((e["paare"], e["lesen"], e["nichts_zu_tun"]), ([], [], False))


class LesenUndAbbestellen(test_push.PushBasis):
    """POST /api/essen/abbestellen: Der Stand ist unbekannt, homebase liest zuerst und bestellt nur Bestelltes ab."""

    def setUp(self):
        super().setUp()
        self.einschalten_push(self.mama)
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", DIENSTAG)}
        self.zustand.speicher.ausnahme_anlegen({"art": "krank", "kind": "anna", "von": str(MONTAG), "bis": str(DIENSTAG)}, "ausnahme-anna", self.zustand.jetzt())
        self.zustand.speicher.ausnahme_anlegen({"art": "krank", "kind": "ben", "von": str(MONTAG), "bis": str(DIENSTAG)}, "ausnahme-ben", self.zustand.jetzt())
        self.zustand.daten_neu_laden()
        self.spaeter(3 * 24 * 60)  # Sonntag: alle Stände sind zu alt
        self.anbieter.lesen_aufrufe.clear()

    def ab(self, *paare, kennung="ausnahme-0001", **zusatz):
        paare = paare or [(k, t) for k in ("anna", "ben") for t in (MONTAG, DIENSTAG)]
        return self.api("POST", "/api/essen/abbestellen", {"anfrage_id": kennung, "tage": [{"kind": k, "datum": str(t)} for k, t in paare], **zusatz})

    def test_liest_und_bestellt_nur_bestelltes_ab(self):
        status, e = self.ab()
        self.assertEqual(status, 201, e)
        self.assertEqual({(z["kind"], z["datum"]) for z in e["gebucht"]}, {("anna", str(MONTAG)), ("ben", str(DIENSTAG))})
        self.assertEqual({(z["kind"], z["datum"], z["grund"]) for z in e["uebersprungen"]},
                         {("anna", str(DIENSTAG), "nichts bestellt"), ("ben", str(MONTAG), "nichts bestellt")})
        self.assertEqual((e["nicht_gebucht"], e["unklar"], self.anbieter.bestellt), ([], [], set()))
        self.assertEqual(self.anbieter.lesen_aufrufe, [[MONTAG], [MONTAG]])  # je Kind nur die betroffene Woche
        self.assertEqual(self.ab()[1]["wiederholt"], True)
        nachrichten = len(self.nachrichten(self.mama))
        for koerper in ({"anfrage_id": "ausnahme-0001"}, {"anfrage_id": "ausnahme-0001", "tage": "x"}):  # unvollständige Wiederholung (Review PR #107)
            status, wieder = self.api("POST", "/api/essen/abbestellen", koerper)
            self.assertEqual((status, wieder["wiederholt"], len(wieder["gebucht"])), (200, True, 2))
        self.assertEqual(len(self.nachrichten(self.mama)), nachrichten)
        self.assertEqual(len(self.anbieter.gesendet), 2)  # dieselbe Kennung sendet nie zweimal
        # Was gar nicht bestellt war, ist keine Störung.
        self.assertFalse([n for n in self.nachrichten(self.mama) if n["titel"] != "Abbestellung erledigt"])

    def test_stand_von_vor_dem_letzten_senden_wird_neu_gelesen(self):
        self.anbieter.bestellt.clear()
        self.stand_lesen(self.zustand.jetzt())  # „nicht bestellt“, aber älter als die letzte gesendete Bestellung
        self.anbieter.bestellt = {("anna", MONTAG)}
        with patch.object(self.zustand, "_ohne_nachweis", lambda daten: set() if self.anbieter.lesen_aufrufe else {("anna", str(MONTAG))}):
            e = self.ab(("anna", MONTAG))[1]
        self.assertEqual((len(self.anbieter.lesen_aufrufe), [z["kind"] for z in e["gebucht"]]), (1, ["anna"]))

    def test_geaendertes_konto_oder_menue_seit_der_vorschau_sendet_den_tag_nicht(self):
        def gezeigt(stand, **tag):
            return {"konto_kinder": ["anna"], "bestaetigt": {"summe_cent": 380, "konto_stand": stand,
                                                             "tage": [{"kind": "anna", "datum": str(MONTAG), "preis_cent": 380, **tag}]}}
        status, e = self.ab(kennung="ausnahme-konto", **gezeigt("altes-konto"))
        self.assertEqual((status, self.anbieter.gesendet), (409, []), e)
        stand = server.buchen_modul.konto_stand(self.zustand.speicher.mensamax_kennzeichen(), ["anna"])
        status, e = self.ab(kennung="ausnahme-menue", **gezeigt(stand, menue="Anderes Menü"))
        self.assertEqual((status, [z["kind"] for z in e["gebucht"]]), (201, ["ben"]), e)
        self.assertIn("Das Menü hat sich seit der Vorschau geändert", e["nicht_gebucht"][0]["grund"])

    def test_nichts_bestellt_ist_ein_ergebnis_ohne_klick(self):
        self.anbieter.bestellt.clear()
        status, e = self.ab()
        self.assertEqual((status, e["gebucht"], e["nicht_gebucht"], len(e["uebersprungen"])), (201, [], [], 4))
        self.assertEqual((self.anbieter.gesendet, self.nachrichten(self.mama)), ([], []))

    def test_nicht_lesbar_bleibt_unbekannt_und_sendet_nichts(self):
        self.anbieter.lesen_fehler = "MensaMax nicht erreichbar."
        status, e = self.ab()
        self.assertEqual((status, e["gebucht"], e["uebersprungen"], self.anbieter.gesendet), (201, [], [], []))
        self.assertEqual({z["grund"].split(" – ")[0] for z in [*e["unklar"], *e.get("stand_unbekannt", [])]}, {"Stand unbekannt"})
        self.assertEqual(len(self.nachrichten(self.mama)), 1)

    def test_geloeschte_ausnahme_sendet_nichts(self):
        a = next(a for a in self.zustand.speicher.daten()["ausnahmen"] if a["kind"] == "ben")
        self.assertEqual(self.api("DELETE", f"/api/ausnahmen/{a['id']}")[0], 200)
        status, e = self.ab()
        self.assertEqual((status, self.anbieter.gesendet), (409, []), e)
        self.assertIn("Es wurde nichts abbestellt", e["fehler"])
        self.zustand.speicher.ausnahme_anlegen({"art": "krank", "kind": "ben", "von": str(MONTAG), "bis": str(DIENSTAG)}, "ausnahme-neu1", self.zustand.jetzt())
        self.zustand.daten_neu_laden()
        self.assertEqual((self.ab()[0], self.anbieter.gesendet), (409, []))  # die abgelehnte Kennung bleibt ungültig

    def test_waehrend_des_sendens_geloeschte_ausnahme_bestellt_den_tag_nicht_ab(self):
        a = next(a for a in self.zustand.speicher.daten()["ausnahmen"] if a["kind"] == "ben")

        def loeschen(kind, tag):  # zweites Gerät, kurz vor dem Klick
            if kind == "ben":
                self.assertEqual(self.api("DELETE", f"/api/ausnahmen/{a['id']}")[0], 200)
        self.anbieter.vor_hook = loeschen
        status, e = self.ab()
        self.assertEqual((status, [z["kind"] for z in e["gebucht"]], self.anbieter.bestellt), (201, ["anna"], {("ben", DIENSTAG)}), e)
        self.assertEqual([(z["kind"], z["grund"]) for z in e["nicht_gebucht"]],
                         [("ben", "Die Ausnahme wurde inzwischen geändert oder gelöscht – nichts gesendet.")])

    def test_wartet_auf_einen_laufenden_abruf_und_laesst_sich_abbrechen(self):
        antworten = []
        with abruf.allein(self.zustand.datenordner):
            faden = threading.Thread(target=lambda: antworten.append(self.ab()))
            faden.start()
            warten(lambda: "ausnahme-0001" in self.zustand._laufend)
            self.assertEqual(self.api("POST", "/api/essen/abbrechen", {"anfrage_id": "ausnahme-0001"})[0], 200)
            faden.join(10)
        self.assertEqual((antworten[0][0], antworten[0][1].get("abgebrochen"), self.anbieter.gesendet), (409, True, []))
        antworten.clear()
        with abruf.allein(self.zustand.datenordner):
            faden = threading.Thread(target=lambda: antworten.append(self.ab(kennung="ausnahme-0002")))
            faden.start()
            warten(lambda: "ausnahme-0002" in self.zustand._laufend)
        faden.join(15)
        self.assertEqual((antworten[0][0], len(self.anbieter.gesendet)), (201, 2))

    def test_bestellfrist_vorbei_nur_mit_bestaetigung(self):
        self.anbieter.frist_meldung = {("anna", MONTAG), ("ben", DIENSTAG)}
        e = self.ab(trotz_frist=[str(MONTAG)])[1]
        self.assertEqual([z["kind"] for z in e["gebucht"]], ["anna"])
        self.assertEqual([(z["kind"], z["grund"]) for z in e["nicht_gebucht"]], [("ben", mensamax.FRIST_NEIN)])

    def test_ungueltige_angaben_und_rechte(self):
        for falsch in ({"trotz_frist": [str(MONTAG + timedelta(days=9))]}, {"aktion": "bestellen"}, {"tage": []},
                       {"tage": [{"kind": "anna", "datum": str(MONTAG + timedelta(weeks=30))}]}, {"tage": [{"kind": "fremd", "datum": str(MONTAG)}]}):
            with self.subTest(falsch=falsch):
                self.assertEqual(self.ab(**falsch)[0], 400)
        gezeigt = {"tage": [{"kind": "anna", "datum": str(MITTWOCH), "preis_cent": 380}], "summe_cent": 380, "konto_stand": "x"}
        for falsch in ({"bestaetigt": gezeigt, "konto_kinder": ["anna"]}, {"bestaetigt": {**gezeigt, "tage": []}}, {"konto_kinder": ["anna"]}):
            with self.subTest(falsch=falsch):
                self.assertEqual(self.ab(**falsch)[0], 400)
        koerper = {"anfrage_id": "ausnahme-0009", "tage": [{"kind": "anna", "datum": str(MONTAG)}]}
        self.assertEqual(self.api("POST", "/api/essen/abbestellen", koerper, keks=None)[0], 401)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_loeschen_nennt_offene_und_unbekannte_tage_zum_bestellen(self):
        ids = {a["kind"]: a["id"] for a in self.zustand.speicher.daten()["ausnahmen"]}
        e = self.api("DELETE", f"/api/ausnahmen/{ids['anna']}")[1]["essen"]
        self.assertEqual((e["paare"], [(t["kind"], t["datum"]) for t in e["lesen"]]), ([], [("anna", str(MONTAG)), ("anna", str(DIENSTAG))]))
        self.stand_lesen(self.zustand.jetzt())
        e = self.api("DELETE", f"/api/ausnahmen/{ids['ben']}")[1]["essen"]
        self.assertEqual((e["paare"], e["lesen"]), ([{"kind": "ben", "datum": str(MONTAG)}], []))  # Dienstag ist noch bestellt


class EssenBeimBearbeiten(test_buchen.BuchenBasis):
    def test_nur_dazugekommene_und_weggefallene_tage(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", MITTWOCH), ("ben", MITTWOCH)}
        self.stand_lesen(self.zustand.jetzt())
        alt = {"art": "krank", "kind": "anna", "von": str(MONTAG), "bis": str(DIENSTAG)}
        self.zustand.speicher.ausnahme_anlegen(alt, "ausnahme-anna", self.zustand.jetzt())
        self.zustand.daten_neu_laden()

        def aendern(kennung, **neu):
            koerper = {"ausnahme": neu, "ersetzt": self.api("GET", "/api/planung")[1]["ausnahmen"]}
            v = self.api("POST", "/api/ausnahmen/vorschau", koerper)[1]
            status, antwort = self.api("POST", "/api/ausnahmen", {**koerper, "anfrage_id": kennung, "vorschau_stand": v["vorschau_stand"]})
            self.assertEqual(status, 200, antwort)
            return v, antwort
        v, antwort = aendern("aendern-0001", **{**alt, "von": str(DIENSTAG), "bis": str(MITTWOCH)})
        self.assertEqual(v["essen"]["paare"], [{"kind": "anna", "datum": str(MITTWOCH)}])  # Montag ist frei, Dienstag war schon dabei
        self.assertEqual((antwort["essen"]["paare"], antwort["essen"]["lesen"]), ([], []))  # am Montag ist das Essen noch bestellt
        v, antwort = aendern("aendern-0002", **{**alt, "von": str(MITTWOCH), "bis": str(MITTWOCH)})
        self.assertNotIn("essen", v)  # nur gekürzt: nichts abzubestellen
        self.assertEqual(antwort["essen"]["paare"], [{"kind": "anna", "datum": str(DIENSTAG)}])
        v, antwort = aendern("aendern-0003", **{**alt, "von": str(MITTWOCH), "bis": str(MITTWOCH), "notiz": "erfunden"})
        self.assertFalse("essen" in v or "essen" in antwort)
        v, antwort = aendern("aendern-0004", art="krank", kind="ben", von=str(MITTWOCH), bis=str(MITTWOCH))  # falsches Kind berichtigt
        self.assertEqual((v["essen"]["paare"], antwort["essen"]["paare"]), ([{"kind": "ben", "datum": str(MITTWOCH)}], []))
        self.assertEqual(self.anbieter.gesendet, [])


class AbbestellVorschlagOhneBuchen(test_buchen.BuchenBasis):
    BUCHEN = False

    def test_ohne_buchen_kein_vorschlag(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt())
        antwort = self.api("POST", "/api/ausnahmen/vorschau", {"ausnahme": {"art": "krank", "kind": "anna", "datum": str(MONTAG)}})[1]
        self.assertNotIn("essen", antwort)


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class KrankUndAbbestellen(test_buchen.BuchenBasis):
    setUpClass = classmethod(test_buchen.OberflaecheBuchen.setUpClass.__func__)
    tearDownClass = classmethod(test_buchen.OberflaecheBuchen.tearDownClass.__func__)
    seite = test_buchen.OberflaecheBuchen.seite
    ohne_ueberlauf = test_buchen.OberflaecheBuchen.ohne_ueberlauf

    def setUp(self):
        super().setUp()
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", DIENSTAG), ("ben", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))

    def stand_veralten(self):
        """Als wäre der letzte Abruf zu lange her: Alle Tage gelten als „Stand unbekannt“."""
        with closing(sqlite3.connect(self.zustand.speicher.pfad)) as db, db:
            db.execute("DELETE FROM abruf_essen")
        self.stand_lesen(self.zustand.jetzt() - timedelta(days=5))

    def vorschau_oeffnen(self, groesse=HANDY, kinder=("anna",), art="krank", bis=DIENSTAG):
        seite = self.seite(groesse)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.locator("#a-art").select_option(art)
        ausnahme_kinder_waehlen(seite, *kinder)
        ausnahme_tage_waehlen(seite, MONTAG.isoformat(), bis.isoformat())
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.get_by_role("heading", name="Das ändert sich").wait_for()
        return seite

    def ausnahmen(self):
        return [(a["art"], a["kind"]) for a in self.zustand.speicher.daten()["ausnahmen"]]

    def test_eine_bestaetigung_speichert_und_bestellt_ab(self):
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                self.anbieter.bestellt = {("anna", MONTAG), ("anna", DIENSTAG), ("ben", MONTAG)}
                self.anbieter.gesendet.clear()
                for a in self.zustand.speicher.daten()["ausnahmen"]:
                    self.assertEqual(self.api("DELETE", f"/api/ausnahmen/{a['id']}")[0], 200)
                self.spaeter(5)
                self.stand_lesen(self.zustand.jetzt())
                seite = self.vorschau_oeffnen(groesse)
                box = seite.locator(".essen-gleich")
                self.assertTrue(box.get_by_label("Essen gleich abbestellen").is_checked())
                self.assertIn("Montag, 7. Dezember · Anna", box.inner_text())
                self.assertIn("Erstattung 7,60\xa0€", box.inner_text())
                self.assertNotIn("Ben", box.inner_text())
                # Mit Haken nennt nur der Kasten das Essen; Erklärungen stehen hinter „i“.
                tage = seite.locator("#ausnahme-dialog .vorschau-tage")
                self.assertNotIn("Mittagessen", tage.inner_text())
                self.assertNotIn("noch bestellt", tage.inner_text())
                self.assertNotIn("Ohne Haken", box.inner_text())
                box.get_by_role("button", name="Hinweis anzeigen").click()
                box.get_by_text("Ohne Haken bleibt das Essen bestellt", exact=False).wait_for()
                self.ohne_ueberlauf(seite, "Vorschau")
                box.get_by_role("button", name="Hinweis anzeigen").click()
                box.get_by_label("Essen gleich abbestellen").uncheck()
                self.assertEqual(tage.get_by_text("Neu zu klären: Anna · Essen noch bestellt").count(), 2)
                box.get_by_label("Essen gleich abbestellen").check()
                self.assertEqual(self.anbieter.gesendet, [])
                seite.get_by_role("button", name="Speichern und abbestellen").click()
                ergebnis = seite.locator("#essen-dialog")
                ergebnis.get_by_text("✓ Anna · ", exact=False).nth(1).wait_for()
                self.assertIn("Ausnahme gespeichert.", ergebnis.inner_text())
                self.assertEqual({(k, t) for k, t, _ in self.anbieter.gesendet}, {("anna", MONTAG), ("anna", DIENSTAG)})
                self.assertEqual(self.anbieter.bestellt, {("ben", MONTAG)})
                self.assertIn(("krank", "anna"), self.ausnahmen())
                ergebnis.get_by_role("button", name="Fertig").click()
                self.assertEqual(seite.get_by_role("button", name="Abbestellung prüfen: Anna").count(), 0)

    def test_abbestellung_wartet_nicht_auf_das_neuladen_der_anzeige(self):
        seite = self.vorschau_oeffnen()
        angehalten = []
        seite.route("**/api/planung", lambda route: angehalten.append(route))
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        ergebnis = seite.locator("#essen-dialog")
        ergebnis.get_by_text("✓ Anna · ", exact=False).nth(1).wait_for()  # die Anzeige lädt noch
        self.assertEqual({(k, t) for k, t, _ in self.anbieter.gesendet}, {("anna", MONTAG), ("anna", DIENSTAG)})
        self.assertTrue(angehalten)
        for route in angehalten:
            route.continue_()
        seite.unroute("**/api/planung")
        seite.locator("section[aria-labelledby='ausnahmen-titel']").get_by_text("✓ Gespeichert.", exact=False).wait_for()
        self.assertTrue(ergebnis.is_visible())  # das Ergebnis bleibt stehen, bis es geschlossen wird
        ergebnis.get_by_role("button", name="Fertig").click()
        self.assertEqual(seite.locator("dialog[open]").count(), 0)

    def test_ohne_haken_wird_nur_gespeichert(self):
        seite = self.vorschau_oeffnen(kinder=("anna", "ben"), art="essen_verzicht")
        seite.get_by_label("Essen gleich abbestellen").uncheck()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_role("button", name="Abbestellung prüfen: Anna & Ben").wait_for()
        self.assertEqual((sorted(self.ausnahmen()), self.anbieter.gesendet), ([("essen_verzicht", "anna"), ("essen_verzicht", "ben")], []))

    def test_abgelehnte_abbestellung_behaelt_die_ausnahme_und_nennt_den_tag(self):
        self.anbieter.ablehnen = {("anna", DIENSTAG)}
        seite = self.vorschau_oeffnen()
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        ergebnis = seite.locator("#essen-dialog")
        ergebnis.get_by_text("✕ Anna · ", exact=False).wait_for()
        self.assertEqual(ergebnis.get_by_text("✓ Anna · ", exact=False).count(), 1)
        self.assertEqual(self.ausnahmen(), [("krank", "anna")])
        ergebnis.get_by_role("button", name="Abbestellung prüfen").click()
        seite.locator("#essen-neu-hinweis").get_by_text("angehakt", exact=False).wait_for()

    def test_geaenderter_stand_sendet_nichts(self):
        seite = self.vorschau_oeffnen()
        self.anbieter.bestellt -= {("anna", DIENSTAG)}  # inzwischen woanders abbestellt und neu gelesen
        self.stand_lesen(self.zustand.jetzt())
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        # Die Ausnahme hat dadurch andere Folgen: Es gilt erst die neue Vorschau.
        seite.get_by_text("Die Folgen haben sich seit der Vorschau geändert", exact=False).wait_for()
        self.assertEqual((self.ausnahmen(), self.anbieter.gesendet), ([], []))
        self.assertNotIn("Dienstag", seite.locator(".essen-gleich").inner_text())
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        seite.locator("#essen-dialog").get_by_text("✓ Anna · ", exact=False).wait_for()
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG)])

    def test_abgelaufene_anmeldung_nach_geaenderten_folgen_fuehrt_zur_anmeldung(self):
        seite = self.vorschau_oeffnen()
        self.anbieter.bestellt -= {("anna", DIENSTAG)}
        self.stand_lesen(self.zustand.jetzt())
        seite.route("**/api/essen/vorschau", lambda route: route.fulfill(
            status=401, content_type="application/json", body=json.dumps({"fehler": "Bitte anmelden."})))
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        seite.get_by_text("Bitte erneut anmelden.", exact=False).wait_for()
        self.assertEqual((seite.locator("dialog[open]").count(), self.ausnahmen(), self.anbieter.gesendet), (0, [], []))

    def test_verlorene_antwort_beim_speichern_bestellt_erst_nach_der_wiederholung_und_nur_einmal_ab(self):
        seite = self.vorschau_oeffnen()
        verloren = []

        def antwort_verlieren(route):
            if verloren:
                return route.continue_()
            verloren.append(route.fetch().status)
            return route.abort()
        seite.route("**/api/ausnahmen", antwort_verlieren)
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        seite.get_by_text("Ob gespeichert wurde, ist unklar", exact=False).wait_for()
        self.assertEqual((verloren, self.anbieter.gesendet), ([201], []))
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        seite.locator("#essen-dialog").get_by_text("✓ Anna · ", exact=False).nth(1).wait_for()
        self.assertEqual((len(self.ausnahmen()), len(self.anbieter.gesendet)), (1, 2))

    def test_nach_der_bestellfrist_setzt_der_nutzer_den_haken_selbst(self):
        self.zustand.einstellungen = replace(self.zustand.einstellungen, bestellen_tage_vorher=7, bestellen_bis=time(8, 0),
                                             abbestellen_tage_vorher=0, abbestellen_bis=time(8, 0))
        seite = self.vorschau_oeffnen()
        haken = seite.get_by_label("Essen trotzdem gleich abbestellen")
        self.assertFalse(haken.is_checked())
        box = seite.locator(".essen-gleich").inner_text()
        self.assertIn("Bestellfrist vorbei für Montag, 7. Dezember", box)
        self.assertIn("Montag, 7. Dezember · Anna · bis Montag, 7.12. 08:00", box)
        haken.check()
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        seite.locator("#essen-dialog").get_by_text("✓ Anna · ", exact=False).nth(1).wait_for()
        self.assertEqual({t for tage in self.anbieter.trotz for t in tage}, {MONTAG, DIENSTAG})

    def test_unbekannter_stand_wird_gelesen_und_gleich_abbestellt(self):
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                self.anbieter.bestellt = {("anna", MONTAG)}
                self.anbieter.gesendet.clear()
                for a in self.zustand.speicher.daten()["ausnahmen"]:
                    self.api("DELETE", f"/api/ausnahmen/{a['id']}")
                self.stand_veralten()
                seite = self.vorschau_oeffnen(groesse, bis=MONTAG if groesse == PC else DIENSTAG)
                box = seite.locator(".essen-gleich")
                self.assertTrue(box.get_by_label("Essen gleich abbestellen").is_checked())
                self.assertIn("Stand unbekannt: homebase liest zuerst und bestellt nur ab, was bestellt ist.", box.inner_text())
                self.assertNotIn("Erstattung", box.inner_text())
                self.assertNotIn("Neu zu klären", seite.locator("#ausnahme-dialog").inner_text())
                self.ohne_ueberlauf(seite, "Vorschau")
                seite.get_by_role("button", name="Speichern und abbestellen").click()
                ergebnis = seite.locator("#essen-dialog")
                ergebnis.get_by_text("✓ Anna · ", exact=False).wait_for()
                if groesse == HANDY:
                    self.assertIn("War nicht bestellt", ergebnis.inner_text())
                self.assertEqual(ergebnis.get_by_role("button", name="Abbestellung prüfen").count(), 0)
                self.ohne_ueberlauf(seite, "Ergebnis")
                self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG)])

    def test_gemischte_tage_halten_die_gezeigte_erstattung_ein(self):
        """Montag bekannt mit 3,80 €, Dienstag unbekannt (Review PR #107): Ändert sich der Montagspreis, bleibt Montag bestellt."""
        for geaendert in (True, False):
            with self.subTest(geaendert=geaendert):
                self.anbieter.preise = {}
                self.anbieter.bestellt = {("anna", MONTAG), ("anna", DIENSTAG)}
                self.anbieter.gesendet.clear()
                for a in self.zustand.speicher.daten()["ausnahmen"]:
                    self.api("DELETE", f"/api/ausnahmen/{a['id']}")
                self.stand_lesen(self.zustand.jetzt())
                with closing(sqlite3.connect(self.zustand.speicher.pfad)) as db, db:
                    db.execute("DELETE FROM abruf_essen WHERE datum = ?", (str(DIENSTAG),))
                self.zustand.daten_neu_laden()
                seite = self.vorschau_oeffnen()
                box = seite.locator(".essen-gleich")
                self.assertIn("Erstattung 3,80\xa0€", box.inner_text())
                self.assertIn("Unbekannte Tage liest homebase", box.inner_text())
                if geaendert:
                    self.anbieter.preise = {MONTAG: 100}
                seite.get_by_role("button", name="Speichern und abbestellen").click()
                ergebnis = seite.get_by_role("dialog", name="Essen abbestellen")
                ergebnis.get_by_text("✓ Anna · 8.12.: Abbestellt").wait_for()
                self.assertEqual(self.anbieter.bestellt, {("anna", MONTAG)} if geaendert else set())
                self.assertEqual("Der Preis hat sich seit der Vorschau geändert" in ergebnis.inner_text(), geaendert)

    def test_nicht_lesbar_fuehrt_zum_erneuten_pruefen(self):
        self.stand_veralten()
        self.anbieter.lesen_fehler = "MensaMax nicht erreichbar."
        seite = self.vorschau_oeffnen()
        seite.get_by_role("button", name="Speichern und abbestellen").click()
        ergebnis = seite.get_by_role("dialog", name="Essen abbestellen")
        ergebnis.get_by_text("Stand unbekannt").first.wait_for()
        ergebnis.get_by_role("button", name="Abbestellung prüfen").click()
        seite.wait_for_url("**/#/organisieren/essen/**")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_nichts_bestellt_steht_kurz_da(self):
        self.anbieter.bestellt.clear()
        self.stand_lesen(self.zustand.jetzt())
        seite = self.vorschau_oeffnen()
        self.assertEqual(seite.locator(".essen-gleich").inner_text().strip(), "Kein Essen bestellt, nichts abzubestellen.")
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_text("✓ Gespeichert.", exact=False).wait_for()
        self.assertEqual(seite.get_by_role("button", name="Abbestellung prüfen").count(), 0)

    def loeschen(self, groesse=HANDY):
        seite = self.seite(groesse)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_loeschen(seite, seite.locator("ul.ausnahmen > li", has_text="Bleibt zuhause").first)
        return seite

    def test_nach_dem_loeschen_gleich_wieder_bestellen(self):
        for bekannt in (True, False):
            with self.subTest(bekannt=bekannt):
                self.anbieter.bestellt = {("anna", DIENSTAG)}
                self.anbieter.gesendet.clear()
                self.zustand.speicher.ausnahme_anlegen({"art": "krank", "kind": "anna", "von": str(MONTAG), "bis": str(DIENSTAG)}, f"ausnahme-{bekannt}", self.zustand.jetzt())
                self.stand_lesen(self.zustand.jetzt())
                if not bekannt:
                    self.stand_veralten()
                seite = self.loeschen()
                fenster = seite.locator("#essen-dialog")
                fenster.get_by_role("heading", name="Essen wieder bestellen?").wait_for()
                self.assertIn("Montag, 7. Dezember · Anna", fenster.inner_text())
                self.assertIn("3,80\xa0€" if bekannt else "Stand unbekannt: Preis laut MensaMax.", fenster.inner_text())
                self.assertEqual("Dienstag" in fenster.inner_text(), not bekannt)
                self.assertEqual(self.anbieter.gesendet, [])
                self.ohne_ueberlauf(seite, "Bestellen")
                fenster.get_by_role("button", name="Bestellen", exact=True).click()
                fenster.get_by_text("✓ Anna · ", exact=False).wait_for()
                if not bekannt:
                    self.assertIn("3,80\xa0€", fenster.inner_text())
                    self.assertIn("Ist schon bestellt", fenster.inner_text())
                self.assertEqual([(k, t, a) for k, t, a in self.anbieter.gesendet], [("anna", MONTAG, "bestellen")])

    def test_nach_dem_loeschen_nicht_jetzt_bestellt_nichts(self):
        self.zustand.speicher.ausnahme_anlegen({"art": "krank", "kind": "anna", "datum": str(MITTWOCH)}, "ausnahme-mi", self.zustand.jetzt())
        self.zustand.daten_neu_laden()
        seite = self.loeschen(PC)
        seite.locator("#essen-dialog").get_by_role("button", name="Nicht jetzt").click()
        seite.get_by_role("button", name="Essen wieder bestellen: Anna").wait_for()
        self.assertEqual(self.anbieter.gesendet, [])


if __name__ == "__main__":
    unittest.main()
