"""Abgesagte Vorkommen von Google-Serien ("Entfällt: …"): Lesen, Speichern, Rechte und Anzeige. Nur Simulator, erfundene Daten."""

import json
import re
import tempfile
import threading
import unittest
from datetime import date, timedelta

from homebase import abruf, regeln, server
from homebase import speicher as speicher_modul
from homebase.quellen import google_kalender, konfiguration

from . import test_abrufzeitraum, test_api
from .hilfen import ansicht_oeffnen
from .test_abrufzeitraum import (EINSTELLUNG, FAMILIE_KAL, GROESSEN, PFLICHT, AbrufenBasis, roh_zwei_kinder,
                                 serie, sync_playwright)
from .test_quellen import JETZT, GoogleSimulator, LesebetriebMitSpeicher, ereignis

VON, BIS = date(2026, 11, 30), date(2027, 11, 29)


def vorkommen(i: int, **felder) -> dict:
    """Abgesagtes Vorkommen der Serie "serie" am Donnerstag der i-ten Woche ab 03.12.2026, 15:00 Uhr (wie bei showDeleted)."""
    tag = (date(2026, 12, 3) + timedelta(weeks=i)).isoformat()
    basis = {"id": f"serie_{i}", "status": "cancelled", "recurringEventId": "serie",
             "originalStartTime": {"dateTime": f"{tag}T15:00:00+01:00"}}
    basis.update(felder)
    return basis


def mit_serienkennung(eintraege: list[dict]) -> list[dict]:
    return [{**e, "recurringEventId": "serie"} for e in eintraege]


class Lesen(unittest.TestCase):
    def lesen(self, *eintraege, **optionen):
        return google_kalender.abgesagte_vorkommen(list(eintraege), "familie", VON, BIS, **optionen)

    def test_vorkommen_mit_eigenem_titel_und_ohne_titel_aus_der_serie(self):
        normal = mit_serienkennung(serie(2))
        v, offen = self.lesen(*normal, vorkommen(2), vorkommen(3, summary="Schwimmen (Sonderfall)"))
        self.assertEqual(offen, [])
        self.assertEqual([(x["titel"], x["datum"], x["start"], x["ganztaegig"], x["vertraulich"]) for x in v],
                         [("Schwimmkurs", "2026-12-17", "15:00", False, False),
                          ("Schwimmen (Sonderfall)", "2026-12-24", "15:00", False, False)])

    def test_ohne_titel_in_abruf_wird_die_serie_nachgefragt_sonst_termin_und_vertraulich(self):
        v, offen = self.lesen(vorkommen(1))
        self.assertEqual(offen, ["serie"])
        self.assertEqual((v[0]["titel"], v[0]["vertraulich"]), ("Termin", True))  # Titel unbekannt: nie auf dem Familienbildschirm
        v, offen = self.lesen(vorkommen(1), serientitel={"serie": {"titel": "Turnen", "vertraulich": False}})
        self.assertEqual((v[0]["titel"], v[0]["vertraulich"], offen), ("Turnen", False, []))
        v, _ = self.lesen(vorkommen(1), serientitel={"serie": None})
        self.assertEqual(v[0]["titel"], "Termin")

    def test_private_serie_ist_vertraulich_auch_wenn_nur_ein_anderes_vorkommen_es_sagt(self):
        privat = mit_serienkennung([ereignis(id="serie_0", summary="Arzt", visibility="private")])
        v, _ = self.lesen(*privat, vorkommen(1))
        self.assertEqual((v[0]["titel"], v[0]["vertraulich"]), ("Arzt", True))
        v, _ = self.lesen(vorkommen(1, summary="Arzt", visibility="confidential"))
        self.assertTrue(v[0]["vertraulich"])

    def test_eigener_titel_ohne_klaerung_der_sichtbarkeit_ist_vertraulich(self):
        # Review PR #11 (Codex, P1): Google garantiert bei Absagen keine Sichtbarkeit; ein Titel allein klärt sie nicht.
        v, offen = self.lesen(vorkommen(1, summary="Möglicherweise privat"))
        self.assertEqual((v[0]["titel"], v[0]["vertraulich"], offen), ("Möglicherweise privat", True, ["serie"]))
        v, offen = self.lesen(vorkommen(1, summary="Turnen"), serientitel={"serie": {"titel": "Turnen", "vertraulich": False}})
        self.assertEqual((v[0]["vertraulich"], offen), (False, []))
        v, offen = self.lesen(vorkommen(1, summary="Turnen"), serientitel={"serie": None})  # events.get gescheitert
        self.assertEqual((v[0]["vertraulich"], offen), (True, []))
        v, _ = self.lesen(*mit_serienkennung(serie(1)), vorkommen(1, summary="Turnen"))  # bestätigtes Vorkommen klärt es
        self.assertFalse(v[0]["vertraulich"])

    def test_originalzeitpunkt_mit_zeitzone_ohne_offset(self):
        # Review PR #11 (Codex, P2): 21:00 in New York ist in Berlin schon der nächste Tag, 03:00 Uhr.
        ohne_offset = vorkommen(1, summary="Turnen", originalStartTime={"dateTime": "2026-12-10T21:00:00", "timeZone": "America/New_York"})
        v, _ = self.lesen(ohne_offset)
        self.assertEqual((v[0]["datum"], v[0]["start"]), ("2026-12-11", "03:00"))
        berlin = vorkommen(1, summary="Turnen", originalStartTime={"dateTime": "2026-12-10T15:00:00", "timeZone": "Europe/Berlin"})
        self.assertEqual(self.lesen(berlin)[0][0]["datum"], "2026-12-10")
        mit_offset = vorkommen(1, summary="Turnen", originalStartTime={"dateTime": "2026-12-10T21:00:00-05:00", "timeZone": "America/New_York"})
        self.assertEqual((self.lesen(mit_offset)[0][0]["datum"], self.lesen(mit_offset)[0][0]["start"]), ("2026-12-11", "03:00"))
        for kaputt in ({"dateTime": "2026-12-10T21:00:00"}, {"dateTime": "2026-12-10T21:00:00", "timeZone": "Nirgendwo/Stadt"},
                       {"dateTime": "2026-12-10T21:00:00", "timeZone": 5}):
            self.assertEqual(self.lesen(vorkommen(1, summary="Turnen", originalStartTime=kaputt))[0], [])  # Tag unbekannt: nichts anzeigen

    def test_fehlt_der_titel_auch_bei_anderen_vorkommen_wird_die_serie_nachgefragt(self):
        # Review PR #11 (Codex, P2): Sichtbarkeit geklärt (bestätigtes Vorkommen), Titel fehlt trotzdem.
        ohne_titel = mit_serienkennung([ereignis(id="serie_0", summary=None)])
        v, offen = self.lesen(*ohne_titel, vorkommen(1))
        self.assertEqual((offen, v[0]["titel"]), (["serie"], "Termin"))
        v, offen = self.lesen(*ohne_titel, vorkommen(1), serientitel={"serie": {"titel": "Probetermin", "vertraulich": False}})
        self.assertEqual((offen, v[0]["titel"], v[0]["vertraulich"]), ([], "Probetermin", False))
        v, offen = self.lesen(*ohne_titel, vorkommen(1), serientitel={"serie": None})  # gefragt, nicht lesbar: nicht erneut
        self.assertEqual((offen, v[0]["titel"]), ([], "Termin"))

    def test_kopien_derselben_kennung_beide_reihenfolgen_strengste_sichtbarkeit(self):
        # Review PR #11 (Codex, Runde 3, P1): Eine private Markierung geht nie verloren, egal welche Kopie zuerst kommt.
        siblings = mit_serienkennung(serie(1))  # klärt die Serie (öffentlich), damit nur die Kopien entscheiden
        unvollstaendig = vorkommen(1, summary="Geheimer Titel")  # Titel ohne Sichtbarkeitsfeld
        privat = vorkommen(1, summary="Geheimer Titel", visibility="private")
        for reihenfolge in ((unvollstaendig, privat), (privat, unvollstaendig)):
            v, _ = self.lesen(*siblings, *reihenfolge)
            self.assertEqual(len(v), 1)
            self.assertTrue(v[0]["vertraulich"], reihenfolge)
        v, _ = self.lesen(*siblings, unvollstaendig, dict(unvollstaendig))  # gleiche Kopien: weiter öffentlich
        self.assertEqual((len(v), v[0]["vertraulich"]), (1, False))

    def test_ganztaegig_und_nur_serienvorkommen(self):
        ganztag = vorkommen(1, summary="Ausflug", originalStartTime={"date": "2026-12-10"})
        geloescht_einzeln = {"id": "weg", "status": "cancelled"}  # gelöschter Einzeltermin: kein recurringEventId
        ohne_zeit = vorkommen(2, summary="X", originalStartTime=None)
        kaputt = vorkommen(3, summary="Y", originalStartTime={"dateTime": "kein-datum"})
        ausserhalb = vorkommen(80, summary="Z")
        bestaetigt = ereignis(id="normal", recurringEventId="serie")
        v, _ = self.lesen(ganztag, geloescht_einzeln, ohne_zeit, kaputt, ausserhalb, bestaetigt, 42, "text")
        self.assertEqual([(x["titel"], x["datum"], x["start"], x["ganztaegig"]) for x in v],
                         [("Ausflug", "2026-12-10", None, True)])

    def test_normale_umwandlung_ignoriert_abgesagte_unveraendert(self):
        eintraege = [*serie(2), vorkommen(1, id="x1"), {"id": "weg", "status": "cancelled"}]
        termine, uebersprungen, unklar, ohne_datum = google_kalender.umwandeln_mit_wochen(eintraege, "familie", {}, VON, BIS)
        self.assertEqual((len(termine), uebersprungen, unklar, ohne_datum), (2, 0, set(), 0))

    def test_abfrage_nutzt_showdeleted_und_keine_schreibende_anfrage(self):
        gesehen = []
        original = google_kalender._anfrage
        google_kalender._anfrage = lambda url, daten=None, kopf=None: gesehen.append((url, daten)) or {"kind": "calendar#events"}
        try:
            kal = konfiguration.GoogleKalender("familie", "familie@group.calendar.google.com", None, "familie", "standard") \
                if False else type("K", (), {"google_id": "familie@group.calendar.google.com"})()
            google_kalender.termine_lesen(kal, "t", VON, BIS, "http://x")
        finally:
            google_kalender._anfrage = original
        self.assertIn("showDeleted=true", gesehen[0][0])
        self.assertIn("singleEvents=true", gesehen[0][0])
        self.assertIsNone(gesehen[0][1])  # GET


class Abruf(LesebetriebMitSpeicher):
    """Abruf, Speicherung und Anzeige mit zwei Kindern; der Simulator liefert abgesagte Vorkommen wie bei showDeleted=true."""

    def setUp(self):
        super().setUp()
        self.roh = roh_zwei_kinder()
        self.speicher = speicher_modul.Speicher(tempfile.mkdtemp(), self.roh, echt=True)
        self.addCleanup(lambda: __import__("shutil").rmtree(self.speicher.pfad.parent, ignore_errors=True))
        self.speicher.google_verbindung_setzen("standard", "v1")
        self.quellen = konfiguration.lesen(self.roh)
        self.sim = GoogleSimulator()
        self.addCleanup(self.sim.schliessen)
        eintraege = mit_serienkennung(serie(4))  # 03.12., 10.12., 17.12., 24.12. je 15:00
        for e in eintraege:  # Mama ist eingeladen: jedes echte Vorkommen bindet sie, die Absage nicht
            e["attendees"].append({"email": "mama@example.org"})
        eintraege[1] = vorkommen(1)  # 10.12. abgesagt, ohne Titel
        self.sim.kalender[FAMILIE_KAL] = eintraege + [{"id": "einzeln-weg", "status": "cancelled"}]
        self.sim.kalender["mama@example.org"] = []

    def abrufen(self, jetzt=JETZT):
        return abruf.google_abrufen(self.speicher, self.quellen, self.geheim, jetzt,
                                    token_url=self.sim.basis + "/token", api_url=self.sim.basis + "/calendar/v3")

    def entfaellt(self, tag, rolle=None, jetzt=JETZT):
        from homebase import ansicht
        d = self.speicher.daten()
        return ansicht.tag(d, tag, jetzt, EINSTELLUNG, rolle or ansicht.ELTERN)["entfaellt"]

    def test_absage_wird_gespeichert_getrennt_von_terminen_und_ohne_konflikt(self):
        meldungen = self.abrufen()
        self.assertIn("Kalender familie: 3 Termine", meldungen)  # die Absage zählt nicht als Termin
        d = self.speicher.daten()
        self.assertEqual([t["start"].date() for t in d["termine"]], [date(2026, 12, 3), date(2026, 12, 17), date(2026, 12, 24)])
        self.assertEqual([(a["datum"], a["titel"], a["start"].strftime("%H:%M")) for a in d["entfaellt"]],
                         [(date(2026, 12, 10), "Schwimmkurs", "15:00")])  # Titel aus anderen Vorkommen der Serie
        self.assertEqual(regeln.nicht_verfuegbar(d, date(2026, 12, 10)), [])  # kein Konflikt am Tag der Absage
        self.assertEqual(regeln.termine_am(d, date(2026, 12, 10)), [])
        self.assertTrue(any(g["person"] == "mama" for g in regeln.nicht_verfuegbar(d, date(2026, 12, 17))))  # Gegenprobe
        self.assertEqual(self.entfaellt(date(2026, 12, 10))[0]["text"], "Entfällt: Schwimmkurs (15:00)")
        self.assertEqual(self.entfaellt(date(2026, 12, 3)), [])  # andere Tage zeigen nichts

    def test_wiederholter_abruf_erzeugt_keine_dubletten(self):
        for minuten in (0, 30, 60):
            self.abrufen(JETZT + timedelta(minutes=minuten))
        self.assertEqual(len(self.speicher.daten()["entfaellt"]), 1)
        self.assertEqual(len(self.entfaellt(date(2026, 12, 10), jetzt=JETZT + timedelta(minutes=60))), 1)

    def test_titel_der_serie_wird_nur_lesend_per_events_get_gelesen(self):
        self.sim.kalender[FAMILIE_KAL] = [vorkommen(1), vorkommen(2)]
        self.sim.serien["serie"] = {"id": "serie", "summary": "Turnen", "visibility": "default"}
        self.abrufen()
        self.assertEqual([a["titel"] for a in self.speicher.daten()["entfaellt"]], ["Turnen", "Turnen"])
        nachfragen = [a for a in self.sim.anfragen if a[0] == "GET" and "/events/serie" in a[1]]
        self.assertEqual(len(nachfragen), 1)  # einmal je Serie
        self.assertEqual({a[0] for a in self.sim.anfragen}, {"GET", "POST"})
        self.assertTrue(all(a[1] == "/token" for a in self.sim.anfragen if a[0] == "POST"))
        self.assertEqual(self.sim.anfragen[1][2]["showDeleted"], ["true"])

    def test_ohne_ermittelbaren_titel_entfaellt_termin_und_die_familie_sieht_ihn_neutral(self):
        from homebase import ansicht
        self.sim.kalender[FAMILIE_KAL] = [vorkommen(1)]  # Serie nicht lesbar (events.get liefert 404)
        self.abrufen()
        d = self.speicher.daten()
        self.assertEqual(d["entfaellt"][0]["titel"], "Termin")
        self.assertEqual(self.entfaellt(date(2026, 12, 10))[0]["text"], "Entfällt: Termin (15:00)")
        familie = self.entfaellt(date(2026, 12, 10), ansicht.FAMILIE)
        self.assertEqual(familie[0]["text"], "Privater Termin entfällt (15:00)")

    def test_privater_titel_nie_auf_dem_familienbildschirm(self):
        from homebase import ansicht
        privat = mit_serienkennung([ereignis(id="serie_0", summary="Geheimer Arzttermin", visibility="private"),
                                    ereignis(id="serie_2", summary="Geheimer Arzttermin", visibility="private",
                                             start={"dateTime": "2026-12-17T15:00:00+01:00"},
                                             end={"dateTime": "2026-12-17T16:00:00+01:00"})])
        self.sim.kalender[FAMILIE_KAL] = privat + [vorkommen(1)]
        self.abrufen()
        d = self.speicher.daten()
        familie = ansicht.tag(d, date(2026, 12, 10), JETZT, EINSTELLUNG, ansicht.FAMILIE)
        self.assertEqual(familie["entfaellt"][0]["text"], "Privater Termin entfällt (15:00)")
        self.assertNotIn("Geheimer", json.dumps(ansicht.wochenansicht(d, date(2026, 12, 10), JETZT, EINSTELLUNG, ansicht.FAMILIE)))
        self.assertIn("Geheimer", json.dumps(self.entfaellt(date(2026, 12, 10))))  # Eltern sehen den Titel

    def test_titel_ohne_sichtbarkeit_wird_nachgefragt_und_bleibt_sonst_den_eltern_vorbehalten(self):
        from homebase import ansicht
        self.sim.kalender[FAMILIE_KAL] = [vorkommen(1, summary="Geheime Therapie")]  # kein anderes Vorkommen im Abruf
        self.sim.serien["serie"] = {"id": "serie", "summary": "Geheime Therapie", "visibility": "private"}
        self.abrufen()
        d = self.speicher.daten()
        self.assertTrue(d["entfaellt"][0]["vertraulich"])
        text = json.dumps(ansicht.tag(d, date(2026, 12, 10), JETZT, EINSTELLUNG, ansicht.FAMILIE))
        self.assertNotIn("Geheime", text)
        # events.get nicht möglich (404): Sichtbarkeit bleibt ungeklärt, der Familienbildschirm sieht den Titel trotzdem nie.
        self.sim.serien.clear()
        self.abrufen(JETZT + timedelta(minutes=30))
        d = self.speicher.daten()
        self.assertTrue(d["entfaellt"][0]["vertraulich"])
        jetzt = JETZT + timedelta(minutes=30)
        self.assertNotIn("Geheime", json.dumps(ansicht.tag(d, date(2026, 12, 10), jetzt, EINSTELLUNG, ansicht.FAMILIE)))
        self.assertIn("Geheime", json.dumps(ansicht.tag(d, date(2026, 12, 10), jetzt, EINSTELLUNG, ansicht.ELTERN)))

    def test_serienabfragen_sind_fuer_den_ganzen_abruf_begrenzt(self):
        # Review PR #11 (Codex, P2): zwei Kalender mit je 15 Serien ohne Klärung: höchstens 20 events.get insgesamt.
        for kal in (FAMILIE_KAL, "mama@example.org"):
            self.sim.kalender[kal] = [vorkommen(1, id=f"{kal[:2]}{n}_1", recurringEventId=f"{kal[:2]}{n}") for n in range(15)]
        self.abrufen()
        nachfragen = [a for a in self.sim.anfragen if a[0] == "GET" and "/events/" in a[1]]
        self.assertEqual(len(nachfragen), google_kalender.MAX_SERIENABFRAGEN)
        self.assertEqual(len(self.speicher.daten()["entfaellt"]), 30)  # alle gespeichert, ungeklärte vertraulich
        self.assertTrue(all(a["vertraulich"] for a in self.speicher.daten()["entfaellt"]))

    def test_dieselbe_kennung_bestaetigt_und_abgesagt_macht_den_kalender_unklar(self):
        # Review PR #11 (Codex, P2): kein Termin, der zugleich ansteht und abgesagt ist.
        self.abrufen()
        vorher = self.speicher.daten()
        self.assertEqual(len(vorher["entfaellt"]), 1)
        widerspruch = vorkommen(1)
        bestaetigt = {**mit_serienkennung(serie(4))[1], "id": widerspruch["id"]}
        self.sim.kalender[FAMILIE_KAL] = [*self.sim.kalender[FAMILIE_KAL][:1], bestaetigt, widerspruch]
        jetzt = JETZT + timedelta(minutes=30)
        meldungen = self.abrufen(jetzt)
        self.assertIn("Stand unbekannt", meldungen[0])
        self.assertIn("Widersprüchliche", meldungen[0])
        d = self.speicher.daten()
        self.assertEqual(d["termine"], vorher["termine"])  # letzter Stand bleibt …
        self.assertEqual(self.entfaellt(date(2026, 12, 10), jetzt=jetzt), [])  # … gilt aber als unbekannt
        from homebase import ansicht
        tag = ansicht.tag(d, date(2026, 12, 10), jetzt, EINSTELLUNG, ansicht.ELTERN)
        self.assertEqual((tag["termine"], tag["entfaellt"]), ([], []))

    def test_veralteter_stand_zeigt_keine_absage(self):
        # Review PR #11 (Codex, P1): Nach der Altersgrenze kann die Absage aufgehoben sein: "Stand unbekannt" statt "Entfällt".
        from homebase import ansicht
        self.abrufen()
        d = self.speicher.daten()
        grenze = timedelta(minutes=EINSTELLUNG.kalender_max_alter_minuten)
        tag = date(2026, 12, 10)
        for rolle in (ansicht.ELTERN, ansicht.FAMILIE):
            self.assertEqual(len(ansicht.tag(d, tag, JETZT + grenze, EINSTELLUNG, rolle)["entfaellt"]), 1)  # genau an der Grenze
            self.assertEqual(ansicht.tag(d, tag, JETZT + grenze + timedelta(minutes=1), EINSTELLUNG, rolle)["entfaellt"], [])
        woche = ansicht.wochenansicht(d, tag, JETZT + grenze + timedelta(minutes=1), EINSTELLUNG, ansicht.ELTERN)
        self.assertEqual([len(t["entfaellt"]) for t in woche["tage"]], [0] * 7)
        self.abrufen(JETZT + grenze + timedelta(minutes=2))  # neuer Abruf: wieder aktuell
        self.assertEqual(len(ansicht.tag(self.speicher.daten(), tag, JETZT + grenze + timedelta(minutes=2), EINSTELLUNG,
                                         ansicht.ELTERN)["entfaellt"]), 1)

    def test_abruffehler_zeigt_keine_absage_als_gesichert(self):
        self.abrufen()
        self.assertEqual(len(self.entfaellt(date(2026, 12, 10))), 1)
        del self.sim.kalender[FAMILIE_KAL]  # Google antwortet mit 404: letzter Stand bleibt gespeichert, gilt aber als unbekannt
        meldungen = self.abrufen(JETZT + timedelta(minutes=30))
        self.assertIn("Stand unbekannt", meldungen[0])
        self.assertEqual(self.entfaellt(date(2026, 12, 10)), [])

    def test_unklare_woche_und_ausserhalb_des_zeitraums_ohne_aussage(self):
        kaputt = ereignis(id="kaputt", start={"dateTime": "2026-12-10T15:00:00+01:00"}, end={"dateTime": "2026-12-10T14:00:00+01:00"})
        self.sim.kalender[FAMILIE_KAL].append(kaputt)  # unlesbarer Termin in derselben Woche wie die Absage
        self.sim.kalender[FAMILIE_KAL][3] = vorkommen(3)  # 24.12.: andere Woche, lesbar
        self.abrufen()
        self.assertEqual(self.entfaellt(date(2026, 12, 10)), [])  # Woche unklar: keine gesicherte Absage
        self.assertEqual(len(self.entfaellt(date(2026, 12, 24))), 1)
        self.assertEqual(self.entfaellt(date(2028, 1, 6)), [])  # außerhalb des abgerufenen Zeitraums
        d = self.speicher.daten()
        d["entfaellt"][0]["datum"]  # gespeichert, aber nicht angezeigt
        self.assertEqual(len(d["entfaellt"]), 2)

    def test_kurzer_zeitraum_speichert_nur_vorkommen_im_zeitraum(self):
        spaet = vorkommen(30, summary="Schwimmkurs")
        self.sim.kalender[FAMILIE_KAL].append(spaet)
        abruf.google_abrufen(self.speicher, self.quellen, self.geheim, JETZT, zeitraum="2w",
                             token_url=self.sim.basis + "/token", api_url=self.sim.basis + "/calendar/v3")
        self.assertEqual([a["datum"] for a in self.speicher.daten()["entfaellt"]], [date(2026, 12, 10)])

    def test_alte_datenbank_ohne_spalte_wird_ergaenzt(self):
        import sqlite3
        pfad = self.speicher.pfad
        with sqlite3.connect(pfad) as db:
            db.execute("ALTER TABLE abruf_kalender DROP COLUMN entfaellt")
        neu = speicher_modul.Speicher(pfad.parent, self.roh, echt=True)
        self.assertEqual(neu.daten()["entfaellt"], [])
        neu.google_verbindung_setzen("standard", "v1")
        self.speicher = neu
        self.abrufen()
        self.assertEqual(len(neu.daten()["entfaellt"]), 1)


class Rechte(AbrufenBasis):
    """"Kalender abrufen" zeigt die Absage; der Server liefert dem Familienbildschirm nie den privaten Titel."""

    def setUp(self):
        super().setUp()
        eintraege = mit_serienkennung(serie(6))
        eintraege[1] = vorkommen(1)
        self.sim.kalender[FAMILIE_KAL] = eintraege

    def test_jetzt_abrufen_zeigt_die_absage_nur_mit_text_fuer_eltern_und_neutral_fuer_die_familie(self):
        self.assertEqual(self.tag("2026-12-10")["tag"]["entfaellt"], [])  # vor dem Abruf: Stand unbekannt, keine Aussage
        status, _ = self.abrufen()
        self.assertEqual(status, 200)
        eltern = self.tag("2026-12-10")["tag"]
        self.assertEqual(eltern["entfaellt"][0]["text"], "Entfällt: Schwimmkurs (15:00)")
        self.assertEqual(eltern["termine"], [])
        woche = json.loads(self.anfrage("GET", "/api/woche?datum=2026-12-10", keks=self.eltern)[1])
        self.assertEqual([len(t["entfaellt"]) for t in woche["tage"]], [0, 0, 0, 1, 0, 0, 0])
        # Familienbildschirm: Serie als vertraulich markieren (Google: visibility private), Titel nie in der Antwort.
        self.sim.kalender[FAMILIE_KAL] = [{**e, "visibility": "private", "summary": "Geheime Therapie"} if "summary" in e else e
                                          for e in self.sim.kalender[FAMILIE_KAL]]
        self.freigeben()
        self.assertEqual(self.abrufen()[0], 200)
        familie_keks = self.anmelden(test_api.FAMILIE)
        roh = self.anfrage("GET", "/api/tag?datum=2026-12-10", keks=familie_keks)[1]
        self.assertNotIn("Geheime", roh)
        self.assertIn("Privater Termin entfällt (15:00)", roh)
        wochen_roh = self.anfrage("GET", "/api/woche?datum=2026-12-10", keks=familie_keks)[1]
        self.assertNotIn("Geheime", wochen_roh)
        self.assertIn("Geheime", self.anfrage("GET", "/api/tag?datum=2026-12-10", keks=self.eltern)[1])


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class AbsageImBrowser(AbrufenBasis):
    """Tages- und Wochenansicht bei 375 px und am PC: Text "Entfällt: …", kein seitliches Scrollen."""

    # Browserstart und Anmeldung wie beim Knopf "Kalender abrufen" (ohne dessen Testfälle zu erben).
    setUpClass = classmethod(test_abrufzeitraum.AbrufenImBrowser.setUpClass.__func__)
    tearDownClass = classmethod(test_abrufzeitraum.AbrufenImBrowser.tearDownClass.__func__)
    seite = test_abrufzeitraum.AbrufenImBrowser.seite

    def setUp(self):
        super().setUp()
        eintraege = mit_serienkennung(serie(6))
        eintraege[1] = vorkommen(1)
        self.sim.kalender[FAMILIE_KAL] = eintraege
        self.abrufen()
        self.assertTrue(self.zustand.speicher.daten()["entfaellt"])

    def test_tag_und_woche(self):
        for groesse in ("handy", "pc"):
            for rolle, erwartet in ((test_api.ELTERN, "Entfällt: Schwimmkurs (15:00)"),):
                with self.subTest(groesse=groesse, rolle=rolle):
                    seite = self.seite(rolle, groesse)
                    ansicht_oeffnen(seite, "#/tag/2026-12-10")
                    seite.get_by_text(erwartet).first.wait_for()
                    self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN[groesse][0])
                    ansicht_oeffnen(seite, "#/woche/2026-12-10")
                    seite.get_by_text("Entfällt: Schwimmkurs").first.wait_for()
                    self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN[groesse][0])
        self.assertEqual(self.fehler, [])

    def test_offline_zeigt_keine_absage(self):
        # Review PR #11 (Codex, P1): Im Offline-Zustand ("Stand unbekannt") steht keine Absage in Tag, Woche und Tag bearbeiten.
        seite = self.seite(test_api.ELTERN, "handy")
        ansicht_oeffnen(seite, "#/tag/2026-12-10")
        seite.get_by_text("Entfällt: Schwimmkurs (15:00)").first.wait_for()
        seite.get_by_role("button", name="Tag bearbeiten").click()
        seite.locator("#tag-dialog").get_by_text("Entfällt: Schwimmkurs (15:00)").wait_for()
        seite.context.set_offline(True)
        seite.locator("#banner").get_by_text("Offline –").wait_for()
        seite.locator("#tag-dialog").get_by_text("Der aktuelle Stand konnte nicht geladen werden").wait_for()
        self.assertNotIn("Entfällt", seite.locator("body").inner_text())
        seite.keyboard.press("Escape")
        seite.context.set_offline(False)
        ansicht_oeffnen(seite, "#/woche/2026-12-10")
        seite.get_by_text("Entfällt: Schwimmkurs").first.wait_for()
        seite.context.set_offline(True)
        seite.locator("#banner").get_by_text("Offline –").wait_for()
        self.assertNotIn("Entfällt", seite.locator("body").inner_text())
        self.assertEqual(self.fehler, [])

    def test_familienbildschirm_neutral(self):
        self.sim.kalender[FAMILIE_KAL] = [{**e, "visibility": "private", "summary": "Geheime Therapie"} if "summary" in e else e
                                          for e in self.sim.kalender[FAMILIE_KAL]]
        self.freigeben()
        self.abrufen()
        seite = self.seite(test_api.FAMILIE, "handy")
        ansicht_oeffnen(seite, "#/tag/2026-12-10")
        seite.get_by_text("Privater Termin entfällt (15:00)").first.wait_for()
        self.assertNotIn("Geheime", seite.locator("body").inner_text())
        self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth"), GROESSEN["handy"][0])


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class AbsageMitOffenerVorschau(unittest.TestCase):
    """Review PR #11 (Codex, Runde 3, P1): „Entfällt“ in „Tag bearbeiten“ bleibt auch bei offener oder ladender
    Essensvorschau nie aus einem überholten oder nicht ladbaren Stand stehen (Beispielbetrieb mit Beispieldaten)."""

    setUpClass = classmethod(lambda cls: (test_abrufzeitraum.AbrufenImBrowser.setUpClass.__func__(cls)))
    tearDownClass = classmethod(test_abrufzeitraum.AbrufenImBrowser.tearDownClass.__func__)
    seite = test_abrufzeitraum.AbrufenImBrowser.seite

    def setUp(self):
        from homebase import daten as daten_modul
        roh = daten_modul.roh_laden()
        roh["entfaellt"] = [{"id": "gabsage1", "kalender": "familie", "titel": "Probetraining", "vertraulich": False,
                             "datum": "2026-12-11", "ganztaegig": False, "start": "15:00"}]
        self.ordner = tempfile.TemporaryDirectory()
        self.addCleanup(self.ordner.cleanup)
        self.zustand = server.Zustand(daten_modul.pruefen(roh), dict(test_api.CODES), daten_modul.pruefen(roh)["demo_jetzt"])
        self.zustand.speicher = speicher_modul.Speicher(self.ordner.name, roh)
        self.zustand.daten = self.zustand.speicher.daten()
        self.server = server.erzeugen(self.zustand, "127.0.0.1", 0, protokoll=False)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close()))

    def dialog_mit_ladender_vorschau(self):
        seite = self.seite(test_api.ELTERN, "handy")
        ansicht_oeffnen(seite, "#/tag/2026-12-11")
        seite.get_by_text("Entfällt: Probetraining (15:00)").first.wait_for()
        seite.get_by_role("button", name="Tag bearbeiten").click()
        dialog = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 11. Dezember")
        dialog.get_by_text("Entfällt: Probetraining (15:00)").wait_for()
        angehalten = []
        seite.route("**/api/essen/vorschau", lambda route: angehalten.append(route))
        dialog.locator(".schnell > li", has_text=re.compile("Mila: (Nicht bestellt|Essen fehlt)")).get_by_role("button", name="Bestellen").click()
        for _ in range(300):
            if angehalten:
                break
            seite.wait_for_timeout(50)
        self.assertTrue(angehalten, "Vorschau angehalten")
        self.assertIn("Vorschau wird geladen", dialog.inner_text())
        return seite, dialog

    def test_offline_bei_offener_vorschau_blendet_die_absage_aus(self):
        seite, dialog = self.dialog_mit_ladender_vorschau()
        seite.context.set_offline(True)
        seite.locator("#banner").get_by_text("Offline –").wait_for()
        seite.wait_for_function("!document.getElementById('tag-dialog').innerText.includes('Entfällt')")
        self.assertIn("Vorschau wird geladen", dialog.inner_text())  # die Vorschau bleibt offen
        self.assertNotIn("Entfällt", seite.locator("body").inner_text())
        self.assertEqual(self.fehler, [])

    def test_neue_antwort_ohne_absage_erneuert_die_termine_bei_offener_vorschau(self):
        seite, dialog = self.dialog_mit_ladender_vorschau()
        self.zustand.daten["entfaellt"] = []  # die Absage wurde inzwischen aufgehoben
        seite.evaluate("route()")
        seite.wait_for_function("!document.getElementById('tag-dialog').innerText.includes('Entfällt')")
        self.assertIn("Vorschau wird geladen", dialog.inner_text())
        self.assertEqual(self.fehler, [])
