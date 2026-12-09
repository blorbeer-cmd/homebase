"""Tests der fachlichen Regeln (Abnahmekriterien A1–A3) mit erfundenen Daten für zwei Kinder."""

import copy
import unittest
from datetime import date, datetime, time, timedelta

from homebase import ansicht, daten, regeln
from homebase.regeln import Einstellungen

from .hilfen import roh_mit, testdaten

MO = date(2026, 12, 7)  # Montag der Testwoche
JETZT = datetime(2026, 12, 7, 7, 0, tzinfo=regeln.ZEITZONE)
EINST = Einstellungen()


def essen(kind, tag, status=None, abgerufen="2026-12-07T06:00:00", **weiteres):
    eintrag = {"kind": kind, "datum": tag.isoformat(), "abgerufen": abgerufen, **weiteres}
    if status:
        eintrag["status"] = status
    return eintrag


def ergebnis(d, kind, tag, jetzt=JETZT, einst=EINST):
    plan = regeln.gueltiger_plan(d, kind, tag)
    return regeln.essensstatus(plan, regeln.essen_eintrag(d, kind, tag), jetzt, einst)


class DemoWocheA1(unittest.TestCase):
    """A1: Abholperson je Kind an allen 7 Tagen der Demo-Woche."""

    ERWARTET = {
        # Datum: (Mila, Jonas); None = keine Kita, "offen" = Abholung offen
        date(2026, 11, 30): (None, "Mama"),  # Mila krank
        date(2026, 12, 1): ("Omi + Opa", "Omi + Opa"),
        date(2026, 12, 2): ("Papa", "Papa"),
        date(2026, 12, 3): ("Papa", "offen"),  # Mama nicht verfügbar 13:30–15:30
        date(2026, 12, 4): (None, None),  # Schließtag
        date(2026, 12, 5): (None, None),
        date(2026, 12, 6): (None, None),
    }

    def setUp(self):
        self.d = daten.laden()

    def test_abholperson_aller_tage(self):
        woche = ansicht.wochenansicht(self.d, date(2026, 11, 30), self.d["demo_jetzt"], EINST, ansicht.FAMILIE)
        self.assertEqual(len(woche["tage"]), 7)
        for tag in woche["tage"]:
            angezeigt = []
            for kind in tag["kinder"]:
                if not kind["kita"]:
                    angezeigt.append(None)
                elif kind["abholen"]["offen"]:
                    angezeigt.append("offen")
                else:
                    angezeigt.append(kind["abholen"]["person"])
            with self.subTest(tag=tag["datum"]):
                self.assertEqual(tuple(angezeigt), self.ERWARTET[date.fromisoformat(tag["datum"])])

    def test_offene_abholung_hat_hinweis_mit_kind_und_grund(self):
        tag = ansicht.tag(self.d, date(2026, 12, 3), self.d["demo_jetzt"], EINST, ansicht.FAMILIE)
        offen = [h for h in tag["hinweise"] if h["art"] == regeln.ABHOLUNG_OFFEN]
        self.assertEqual([h["kind"] for h in offen], ["jonas"])
        self.assertEqual(offen[0]["text"], "14:30 · Abholung offen")
        self.assertEqual(offen[0]["detail"], "Mama nicht verfügbar 13:30–15:30")

    def test_spaeteres_bringen_wird_als_abweichung_gezeigt(self):
        tag = ansicht.tag(self.d, date(2026, 12, 2), self.d["demo_jetzt"], EINST, ansicht.FAMILIE)
        jonas = next(k for k in tag["kinder"] if k["id"] == "jonas")
        mila = next(k for k in tag["kinder"] if k["id"] == "mila")
        self.assertEqual(jonas["bringen"], {"zeit": "09:00", "person": "Papa", "offen": False, "abweichung": True,
                                           "notiz": "Frühstück zu Hause"})
        self.assertFalse(mila["bringen"]["abweichung"])

    def test_vertretung_beim_abholen_wird_als_abweichung_gezeigt(self):
        roh = daten.roh_laden()
        roh["ausnahmen"].append({"id": "vertretung-test", "art": "zustaendigkeit", "kind": "jonas", "datum": "2026-11-30", "holt": "papa"})
        d = daten.pruefen(roh)
        for _ in range(2):  # wiederholte Berechnung bleibt gleich
            tag = ansicht.tag(d, date(2026, 11, 30), d["demo_jetzt"], EINST, ansicht.FAMILIE)
            jonas = next(k for k in tag["kinder"] if k["id"] == "jonas")
            self.assertEqual(jonas["abholen"], {"zeit": "14:30", "person": "Papa", "offen": False, "abweichung": True, "notiz": None})
            self.assertIsNone(next(k for k in tag["kinder"] if k["id"] == "mila").get("abholen"))  # krank
        regulaer = ansicht.tag(d, date(2026, 12, 2), d["demo_jetzt"], EINST, ansicht.FAMILIE)
        self.assertEqual([k["abholen"]["abweichung"] for k in regulaer["kinder"]], [False, False])

    def test_notizen_gehoeren_zur_jeweiligen_ausnahme_und_verzicht_ist_sichtbar(self):
        # Review PR #27: Bei späterem Bringen und früherem Abholen steht jede Notiz an ihrer Zeile; „Isst nicht mit“ mit Notiz.
        roh = daten.roh_laden()
        roh["ausnahmen"] += [
            {"id": "frueh-test", "art": "frueher_abholen", "kind": "jonas", "datum": "2026-12-02", "abholen": "13:15",
             "notiz": "Bus um 13:30"},
            {"id": "verzicht-test", "art": "essen_verzicht", "kind": "mila", "datum": "2026-12-02", "notiz": "Proviant dabei"},
        ]
        d = daten.pruefen(roh)
        for _ in range(2):
            tag = ansicht.tag(d, date(2026, 12, 2), d["demo_jetzt"], EINST, ansicht.FAMILIE)
            jonas = next(k for k in tag["kinder"] if k["id"] == "jonas")
            mila = next(k for k in tag["kinder"] if k["id"] == "mila")
            self.assertEqual((jonas["bringen"]["notiz"], jonas["abholen"]["notiz"]), ("Frühstück zu Hause", "Bus um 13:30"))
            self.assertEqual(mila["essen_verzicht"], {"notiz": "Proviant dabei"})
            self.assertNotIn("essen_verzicht", jonas)
            self.assertFalse(mila["bringen"]["abweichung"] or mila["abholen"]["abweichung"])

    def test_notiz_einer_ueberschriebenen_abholzeit_erscheint_nicht(self):
        # Review PR #27 (Runde 3): Zwei Ausnahmen für dieselbe Abholung; es gilt die zuletzt gespeicherte samt ihrer Notiz.
        roh = daten.roh_laden()
        roh["ausnahmen"] += [
            {"id": "frueh-1", "art": "frueher_abholen", "kind": "jonas", "datum": "2026-12-02", "abholen": "13:45", "notiz": "Fahrt um 14:00"},
            {"id": "frueh-2", "art": "frueher_abholen", "kind": "jonas", "datum": "2026-12-02", "abholen": "12:45", "notiz": "Fahrt um 13:00"},
        ]
        d = daten.pruefen(roh)
        for _ in range(2):
            tag = ansicht.tag(d, date(2026, 12, 2), d["demo_jetzt"], EINST, ansicht.FAMILIE)
            jonas = next(k for k in tag["kinder"] if k["id"] == "jonas")
            mila = next(k for k in tag["kinder"] if k["id"] == "mila")
            self.assertEqual((jonas["abholen"]["zeit"], jonas["abholen"]["notiz"]), ("12:45", "Fahrt um 13:00"))
            self.assertEqual(jonas["bringen"]["notiz"], "Frühstück zu Hause")  # eigene Ausnahme fürs Bringen bleibt
            self.assertIsNone(mila["abholen"]["notiz"])


class Plan(unittest.TestCase):
    def test_regulaerer_tag(self):
        plan = regeln.gueltiger_plan(testdaten(), "anna", MO)
        self.assertTrue(plan.kita and plan.essen_geplant)
        self.assertEqual((plan.bringen, plan.bringt, plan.abholen, plan.holt), (time(8), "papa", time(15), "mama"))

    def test_krank_ueber_mehrere_tage_betrifft_nur_zeitraum_und_kind(self):
        d = testdaten(ausnahmen=[{"id": "k", "art": "krank", "kind": "anna", "von": "2026-12-08", "bis": "2026-12-10"}])
        for tag, erwartet in ((MO, True), (MO + timedelta(1), False), (MO + timedelta(3), False), (MO + timedelta(4), True)):
            with self.subTest(tag=tag):
                self.assertEqual(regeln.gueltiger_plan(d, "anna", tag).kita, erwartet)
                self.assertTrue(regeln.gueltiger_plan(d, "ben", tag).kita)

    def test_zustaendigkeit_ohne_person_ist_offen(self):
        d = testdaten(ausnahmen=[{"id": "z", "art": "zustaendigkeit", "kind": "ben", "datum": "2026-12-07", "holt": None}])
        self.assertTrue(regeln.gueltiger_plan(d, "ben", MO).abholung_offen)
        self.assertFalse(regeln.gueltiger_plan(d, "anna", MO).abholung_offen)

    def test_zustaendigkeit_wechselt_person(self):
        d = testdaten(ausnahmen=[{"id": "z", "art": "zustaendigkeit", "kind": "ben", "datum": "2026-12-07", "holt": "omi-opa"}])
        self.assertEqual(regeln.gueltiger_plan(d, "ben", MO).holt, "omi-opa")

    def test_mehrtaegige_ausnahmen_gelten_nur_im_zeitraum_und_fuer_das_kind(self):
        faelle = (
            ("spaeter_bringen", {"bringen": "09:00"}, "bringen", time(8), time(9)),
            ("frueher_abholen", {"abholen": "14:00"}, "abholen", time(15), time(14)),
            ("zustaendigkeit", {"holt": "omi-opa"}, "holt", "mama", "omi-opa"),
        )
        for art, extra, feld, normal, geaendert in faelle:
            with self.subTest(art=art):
                d = testdaten(ausnahmen=[
                    {"id": "a", "art": art, "kind": "anna", "von": "2026-12-08", "bis": "2026-12-10", **extra},
                ])
                for i in range(5):
                    tag = MO + timedelta(days=i)
                    plan = regeln.gueltiger_plan(d, "anna", tag)
                    self.assertEqual(getattr(plan, feld), geaendert if 1 <= i <= 3 else normal)
                    self.assertEqual(regeln.gueltiger_plan(d, "anna", tag), plan)
                    self.assertEqual(getattr(regeln.gueltiger_plan(d, "ben", tag), feld), normal)

    def test_nicht_verfuegbar_nur_wenn_abholzeit_im_zeitraum(self):
        for von, bis, offen in (("14:00", "16:00", True), ("15:00", "16:00", True), ("12:00", "15:00", False), ("15:01", "18:00", False)):
            d = testdaten(ausnahmen=[{"id": "n", "art": "nicht_verfuegbar", "person": "mama", "datum": "2026-12-07", "von": von, "bis": bis}])
            with self.subTest(von=von, bis=bis):
                self.assertEqual(regeln.gueltiger_plan(d, "anna", MO).abholung_offen, offen)
                self.assertEqual(regeln.gueltiger_plan(d, "ben", MO).abholung_offen, offen)

    def test_vertretung_hebt_nichtverfuegbarkeit_auf(self):
        d = testdaten(ausnahmen=[
            {"id": "z", "art": "zustaendigkeit", "kind": "anna", "datum": "2026-12-07", "holt": "papa"},
            {"id": "n", "art": "nicht_verfuegbar", "person": "mama", "datum": "2026-12-07", "von": "14:00", "bis": "16:00"},
        ])
        self.assertEqual(regeln.gueltiger_plan(d, "anna", MO).holt, "papa")
        self.assertTrue(regeln.gueltiger_plan(d, "ben", MO).abholung_offen)

    def test_bringen_offen(self):
        d = testdaten(ausnahmen=[{"id": "n", "art": "nicht_verfuegbar", "person": "papa", "datum": "2026-12-07", "von": "07:00", "bis": "09:00"}])
        plan = regeln.gueltiger_plan(d, "anna", MO)
        self.assertTrue(plan.bringen_offen)
        self.assertFalse(plan.abholung_offen)

    def test_neue_rhythmusversion_gilt_ab_datum(self):
        roh = roh_mit()
        neu = copy.deepcopy(roh["wochenrhythmus"][0])
        neu["gueltig_ab"] = "2026-12-08"
        neu["kinder"]["anna"]["di"]["holt"] = "omi-opa"
        neu["kinder"]["anna"]["mo"]["holt"] = "omi-opa"
        roh["wochenrhythmus"].append(neu)
        d = daten.pruefen(roh)
        self.assertEqual(regeln.gueltiger_plan(d, "anna", MO).holt, "mama")
        self.assertEqual(regeln.gueltiger_plan(d, "anna", MO + timedelta(1)).holt, "omi-opa")
        self.assertEqual(regeln.gueltiger_plan(d, "anna", MO + timedelta(7)).holt, "omi-opa")

    def test_ohne_rhythmus_ist_plan_unbekannt(self):
        plan = regeln.gueltiger_plan(testdaten(), "anna", date(2025, 12, 1))
        self.assertFalse(plan.plan_bekannt)
        self.assertEqual(ergebnis(testdaten(), "anna", date(2025, 12, 1)).hinweis, None)


class EssenA2(unittest.TestCase):
    """A2: "Essen fehlt" nur bei aktuellem "nicht bestellt"; Fehler und alte Stände ergeben "Mittagessen prüfen"."""

    def test_nicht_bestellt_aktuell_ergibt_essen_fehlt_nur_fuer_betroffenes_kind(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "nicht_bestellt"), essen("ben", MO, "bestellt")]})
        self.assertEqual(ergebnis(d, "anna", MO), regeln.EssenErgebnis(regeln.NICHT_BESTELLT, regeln.ESSEN_FEHLT))
        self.assertEqual(ergebnis(d, "ben", MO), regeln.EssenErgebnis(regeln.BESTELLT, None))

    def test_abbestellt_an_geplantem_tag_ergibt_essen_fehlt(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "abbestellt"), essen("ben", MO, "bestellt")]})
        self.assertEqual(ergebnis(d, "anna", MO), regeln.EssenErgebnis(regeln.ABBESTELLT, regeln.ESSEN_FEHLT))
        self.assertIsNone(ergebnis(d, "ben", MO).hinweis)

    def test_abruffehler_ergibt_mittagessen_pruefen(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, abruf_fehler=True)]})
        e = ergebnis(d, "anna", MO)
        self.assertEqual((e.status, e.hinweis, e.abruf_fehler), (regeln.UNBEKANNT, regeln.MITTAGESSEN_PRUEFEN, True))

    def test_zu_alter_stand_ergibt_mittagessen_pruefen_nie_essen_fehlt(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-06T00:59:00")]})
        e = ergebnis(d, "anna", MO)  # 30 h 1 min alt
        self.assertEqual((e.status, e.hinweis, e.veraltet), (regeln.UNBEKANNT, regeln.MITTAGESSEN_PRUEFEN, True))

    def test_genau_grenzwert_alt_gilt_noch_als_aktuell(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-06T01:00:00")]})
        self.assertEqual(ergebnis(d, "anna", MO).hinweis, regeln.ESSEN_FEHLT)

    def test_grenzwert_ist_einstellung(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-05T12:00:00")]})
        self.assertEqual(ergebnis(d, "anna", MO).hinweis, regeln.MITTAGESSEN_PRUEFEN)
        self.assertEqual(ergebnis(d, "anna", MO, einst=Einstellungen(mensamax_max_alter_stunden=48)).hinweis, regeln.ESSEN_FEHLT)

    def test_fehlender_stand_ergibt_mittagessen_pruefen(self):
        e = ergebnis(testdaten(), "anna", MO)
        self.assertEqual((e.status, e.hinweis), (regeln.UNBEKANNT, regeln.MITTAGESSEN_PRUEFEN))

    def test_zeitstempel_in_der_zukunft_gilt_nicht(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-07T09:00:00")]})
        self.assertEqual(ergebnis(d, "anna", MO).hinweis, regeln.MITTAGESSEN_PRUEFEN)

    def test_kein_hinweis_bei_krank_schliesstag_oder_verzicht(self):
        faelle = {
            "krank": {"ausnahmen": [{"id": "k", "art": "krank", "kind": "anna", "datum": "2026-12-07"}]},
            "schliesstag": {"schliesstage": [{"datum": "2026-12-07", "bezeichnung": "Kita zu"}]},
            "verzicht": {"ausnahmen": [{"id": "v", "art": "essen_verzicht", "kind": "anna", "datum": "2026-12-07"}]},
        }
        for name, aenderung in faelle.items():
            d = testdaten(essen={"eintraege": [essen("anna", MO, "nicht_bestellt")]}, **aenderung)
            with self.subTest(fall=name):
                self.assertIsNone(ergebnis(d, "anna", MO).hinweis)
                self.assertEqual(ergebnis(d, "anna", MO).status, regeln.KEIN_ESSEN_GEPLANT)

    def test_bestellt_obwohl_kind_krank_ergibt_mittagessen_pruefen(self):
        d = testdaten(
            ausnahmen=[{"id": "k", "art": "krank", "kind": "anna", "datum": "2026-12-07"}],
            essen={"eintraege": [essen("anna", MO, "bestellt")]},
        )
        self.assertEqual(ergebnis(d, "anna", MO).hinweis, regeln.MITTAGESSEN_PRUEFEN)

    def test_unsicherer_eintrag_ohne_geplantes_essen_muss_geprueft_werden(self):
        faelle = {
            "krank": {"ausnahmen": [{"id": "k", "art": "krank", "kind": "anna", "datum": "2026-12-07"}]},
            "schliesstag": {"schliesstage": [{"datum": "2026-12-07", "bezeichnung": "Zu"}]},
            "verzicht": {"ausnahmen": [{"id": "v", "art": "essen_verzicht", "kind": "anna", "datum": "2026-12-07"}]},
        }
        staende = (
            (essen("anna", MO, abruf_fehler=True), False, True),
            (essen("anna", MO, "bestellt", abgerufen="2026-12-05T06:00:00"), True, False),
        )
        for fall, plan in faelle.items():
            for eintrag, veraltet, abruf_fehler in staende:
                with self.subTest(fall=fall, veraltet=veraltet):
                    d = testdaten(essen={"eintraege": [eintrag, essen("ben", MO, "kein_angebot")]}, **plan)
                    erwartet = regeln.EssenErgebnis(regeln.UNBEKANNT, regeln.MITTAGESSEN_PRUEFEN, veraltet, abruf_fehler)
                    self.assertEqual(ergebnis(d, "anna", MO), erwartet)
                    self.assertEqual(ergebnis(d, "anna", MO), erwartet)
                    self.assertNotEqual(ergebnis(d, "ben", MO).hinweis, regeln.MITTAGESSEN_PRUEFEN)

    def test_wochenende_ohne_eintrag_bleibt_ohne_geplantes_essen(self):
        d = testdaten()
        for kind in ("anna", "ben"):
            self.assertEqual(ergebnis(d, kind, MO + timedelta(days=5)), regeln.EssenErgebnis(regeln.KEIN_ESSEN_GEPLANT, None))

    def test_zeitumstellung_wird_in_echter_dauer_gerechnet(self):
        # 28.03.2026 13:00 MEZ bis 29.03.2026 18:00 MESZ sind 28 echte Stunden (Wanduhr: 29).
        tag = date(2026, 3, 30)
        d = testdaten(essen={"eintraege": [essen("anna", tag, "nicht_bestellt", abgerufen="2026-03-28T13:00:00")]})
        jetzt = datetime(2026, 3, 29, 18, 0, tzinfo=regeln.ZEITZONE)
        self.assertEqual(ergebnis(d, "anna", tag, jetzt, Einstellungen(mensamax_max_alter_stunden=28)).hinweis, regeln.ESSEN_FEHLT)

    def test_utc_zeitstempel_werden_nach_berlin_umgerechnet(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-06T00:00:00+00:00")]})
        # 00:00 UTC = 01:00 Berlin, also genau 30 h vor JETZT.
        self.assertEqual(ergebnis(d, "anna", MO).hinweis, regeln.ESSEN_FEHLT)


class KeinAngebotA3(unittest.TestCase):
    """A3 (geändert 30.11.2026): Zeigt MensaMax noch kein Gericht, ist das kein Grund für eine Warnung."""

    def test_kein_angebot_am_kitatag_ohne_warnung(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "kein_angebot"), essen("ben", MO, "nicht_bestellt")]})
        self.assertEqual(ergebnis(d, "anna", MO), regeln.EssenErgebnis(regeln.KEIN_ANGEBOT, None))
        self.assertEqual(ergebnis(d, "anna", MO), regeln.EssenErgebnis(regeln.KEIN_ANGEBOT, None))
        self.assertEqual(ergebnis(d, "ben", MO).hinweis, regeln.ESSEN_FEHLT)

    def test_kein_angebot_aber_veraltet_oder_fehler_muss_geprueft_werden(self):
        for eintrag in (essen("anna", MO, "kein_angebot", abgerufen="2026-12-05T06:00:00"), essen("anna", MO, abruf_fehler=True)):
            with self.subTest(eintrag=eintrag):
                d = testdaten(essen={"eintraege": [eintrag]})
                self.assertEqual(ergebnis(d, "anna", MO).hinweis, regeln.MITTAGESSEN_PRUEFEN)

    def test_kein_hinweis_an_schliesstag(self):
        d = testdaten(
            schliesstage=[{"datum": "2026-12-07", "bezeichnung": "Teamtag"}],
            essen={"eintraege": [essen("anna", MO, "kein_angebot"), essen("ben", MO, "kein_angebot")]},
        )
        self.assertIsNone(ergebnis(d, "anna", MO).hinweis)
        self.assertIsNone(ergebnis(d, "ben", MO).hinweis)

    def test_kein_hinweis_bei_bewusstem_verzicht(self):
        d = testdaten(
            ausnahmen=[{"id": "v", "art": "essen_verzicht", "kind": "anna", "datum": "2026-12-07"}],
            essen={"eintraege": [essen("anna", MO, "kein_angebot")]},
        )
        self.assertIsNone(ergebnis(d, "anna", MO).hinweis)

    def test_text_in_ansicht(self):
        d = testdaten(essen={"eintraege": [essen("anna", MO, "kein_angebot"), essen("ben", MO, "bestellt")]})
        tag = ansicht.tag(d, MO, JETZT, EINST, ansicht.FAMILIE)
        self.assertEqual(tag["hinweise"], [])
        anna = next(k for k in tag["kinder"] if k["id"] == "anna")
        self.assertEqual((anna["essen"]["text"], anna["essen"]["hinweis"]), ("Noch kein Gericht angezeigt", None))

    def test_hinweistext_mittagessen_pruefen(self):
        tag = ansicht.tag(testdaten(), MO, JETZT, EINST, ansicht.FAMILIE)
        self.assertEqual({h["text"] for h in tag["hinweise"]}, {"Mittagessen prüfen"})
        self.assertEqual(len(tag["hinweise"]), 2)


class Kalender(unittest.TestCase):
    KALENDER = [{"id": "f", "name": "Familienkalender", "art": "familie", "abgerufen": "2026-12-07T06:50:00",
                 "abgedeckt_von": "2026-12-07", "abgedeckt_bis": "2026-12-13"}]

    def test_stand_aktuell_veraltet_unbekannt(self):
        d = testdaten(kalender=self.KALENDER)
        kal = d["kalender"]["f"]
        self.assertEqual(regeln.kalenderstand(kal, MO, JETZT, EINST), regeln.AKTUELL)
        self.assertEqual(regeln.kalenderstand(kal, MO, JETZT + timedelta(minutes=6), EINST), regeln.VERALTET)
        self.assertEqual(regeln.kalenderstand(kal, MO + timedelta(7), JETZT, EINST), regeln.STAND_UNBEKANNT)
        kal_fehler = dict(kal, abruf_fehler=True)
        self.assertEqual(regeln.kalenderstand(kal_fehler, MO, JETZT, EINST), regeln.STAND_UNBEKANNT)

    def test_unbekannter_kalender_zeigt_keine_leere_liste_als_wahrheit(self):
        d = testdaten(kalender=self.KALENDER, termine=[
            {"kalender": "f", "titel": "Schwimmen", "start": "2026-12-14T10:00:00", "ende": "2026-12-14T11:00:00", "vertraulich": False}])
        tag = ansicht.tag(d, MO + timedelta(7), JETZT, EINST, ansicht.ELTERN)
        self.assertEqual(tag["termine"], [])
        self.assertEqual(tag["kalender"][0]["stand"], regeln.STAND_UNBEKANNT)


class Vertraulich(unittest.TestCase):
    """E2: Nur im Kalender als vertraulich markierte Termine erscheinen auf dem Familienbildschirm neutral."""

    def test_vertraulich_neutral_alle_anderen_mit_titel(self):
        kalender = [
            {"id": kal, "name": name, "art": art, "person": person, "abgerufen": "2026-12-07T06:59:00",
             "abgedeckt_von": "2026-12-07", "abgedeckt_bis": "2026-12-13"}
            for kal, name, art, person in (("f", "Familienkalender", "familie", None), ("m", "Kalender Mama", "persoenlich", "mama"))
        ]
        termine = [
            {"kalender": "m", "titel": "Arzttermin", "start": "2026-12-07T09:00:00", "ende": "2026-12-07T10:00:00", "vertraulich": True},
            {"kalender": "m", "titel": "Yoga", "start": "2026-12-07T18:00:00", "ende": "2026-12-07T19:00:00", "vertraulich": False},
            {"kalender": "f", "titel": "Geburtstag", "start": "2026-12-07T15:00:00", "ende": "2026-12-07T17:00:00", "vertraulich": True},
        ]
        d = testdaten(kalender=kalender, termine=termine)
        familie = [t["titel"] for t in ansicht.tag(d, MO, JETZT, EINST, ansicht.FAMILIE)["termine"]]
        eltern = [t["titel"] for t in ansicht.tag(d, MO, JETZT, EINST, ansicht.ELTERN)["termine"]]
        self.assertEqual(familie, ["Privater Termin", "Privater Termin", "Yoga"])
        self.assertEqual(eltern, ["Arzttermin", "Geburtstag", "Yoga"])


class ZeitzoneUndWiederholung(unittest.TestCase):
    def test_heute_richtet_sich_nach_berlin(self):
        d = testdaten()
        jetzt_utc = datetime.fromisoformat("2026-12-06T23:30:00+00:00")  # Berlin: 07.12. 00:30
        antwort = ansicht.tagesansicht(d, regeln.lokal(jetzt_utc).date(), jetzt_utc, EINST, ansicht.FAMILIE)
        self.assertEqual(antwort["heute"], "2026-12-07")
        self.assertTrue(antwort["tag"]["ist_heute"])

    def test_wiederholte_berechnung_ist_gleich_und_veraendert_nichts(self):
        d = daten.laden()
        vorher = copy.deepcopy(d)
        erste = ansicht.wochenansicht(d, date(2026, 11, 30), d["demo_jetzt"], EINST, ansicht.ELTERN)
        zweite = ansicht.wochenansicht(d, date(2026, 11, 30), d["demo_jetzt"], EINST, ansicht.ELTERN)
        self.assertEqual(erste, zweite)
        self.assertEqual(d, vorher)


class Datenpruefung(unittest.TestCase):
    def test_nichtverfuegbarkeit_erfordert_beide_uhrzeiten_oder_gilt_ganztaegig(self):
        ausnahme = {"id": "n", "art": "nicht_verfuegbar", "person": "mama", "datum": "2026-12-07"}
        for grenze in ({"von": "14:00"}, {"bis": "16:00"}):
            with self.subTest(grenze=grenze), self.assertRaisesRegex(daten.DatenFehler, "gemeinsam angeben"):
                testdaten(ausnahmen=[{**ausnahme, **grenze}])
        d = testdaten(ausnahmen=[ausnahme])
        tag = ansicht.tag(d, MO, JETZT, EINST, ansicht.FAMILIE)
        abholhinweise = [h for h in tag["hinweise"] if h["art"] == regeln.ABHOLUNG_OFFEN]
        self.assertEqual([h["detail"] for h in abholhinweise], ["Mama nicht verfügbar", "Mama nicht verfügbar"])

    def test_fehlerhafte_daten_werden_abgelehnt(self):
        tag = "2026-12-07"
        faelle = {
            "unbekannter Status": {"essen": {"eintraege": [{"kind": "anna", "datum": tag, "status": "vielleicht", "abgerufen": "2026-12-07T06:00:00"}]}},
            "doppelter Eintrag": {"essen": {"eintraege": [essen("anna", MO, "bestellt"), essen("anna", MO, "bestellt")]}},
            "unbekannte Person": {"ausnahmen": [{"id": "x", "art": "nicht_verfuegbar", "person": "tante", "datum": tag}]},
            "unbekannte Art": {"ausnahmen": [{"id": "x", "art": "urlaub", "kind": "anna", "datum": tag}]},
            "falsches Datum": {"schliesstage": [{"datum": "07.12.2026", "bezeichnung": "zu"}]},
            "vertraulich kein Wahrheitswert": {
                "kalender": [{"id": "f", "name": "F", "art": "familie", "abgedeckt_von": tag, "abgedeckt_bis": tag}],
                "termine": [{"kalender": "f", "titel": "X", "datum": tag, "ganztaegig": True, "vertraulich": "ja"}],
            },
            "Termin ohne Angabe vertraulich": {
                "kalender": [{"id": "m", "name": "M", "art": "persoenlich", "person": "mama", "abgedeckt_von": tag, "abgedeckt_bis": tag}],
                "termine": [{"kalender": "m", "titel": "X", "datum": tag, "ganztaegig": True}],
            },
            "Ende vor Beginn": {"ausnahmen": [{"id": "x", "art": "krank", "kind": "anna", "von": "2026-12-09", "bis": "2026-12-08"}]},
        }
        for name, aenderung in faelle.items():
            with self.subTest(fall=name), self.assertRaises(daten.DatenFehler):
                testdaten(**aenderung)

    def test_unvollstaendige_woche_wird_abgelehnt(self):
        roh = roh_mit()
        del roh["wochenrhythmus"][0]["kinder"]["anna"]["so"]
        with self.assertRaises(daten.DatenFehler):
            daten.pruefen(roh)


if __name__ == "__main__":
    unittest.main()


class FristBeiZeitumstellung(unittest.TestCase):
    def test_abgelaufene_frist_oeffnet_in_der_doppelten_herbststunde_nicht_wieder(self):
        from datetime import datetime as dt, time as zt
        grenze = regeln.frist(date(2026, 10, 26), 1, zt(2, 30))  # Sonntag 25.10., 02:30 (erstes Vorkommen)
        zone = regeln.ZEITZONE
        self.assertFalse(regeln.frist_abgelaufen(dt(2026, 10, 25, 2, 29, tzinfo=zone), grenze))
        self.assertTrue(regeln.frist_abgelaufen(dt(2026, 10, 25, 2, 31, tzinfo=zone), grenze))
        self.assertTrue(regeln.frist_abgelaufen(dt(2026, 10, 25, 2, 10, fold=1, tzinfo=zone), grenze))  # zweite Stunde
        self.assertTrue(regeln.ortszeit_mehrdeutig(date(2026, 10, 25), zt(2, 10)))
        self.assertFalse(regeln.ortszeit_mehrdeutig(date(2027, 3, 28), zt(2, 30)))  # Lücke, nicht doppelt


class ReviewPr5(unittest.TestCase):
    """Befunde aus dem Review von PR #5 (erfundene Daten für zwei Kinder)."""

    def test_frist_in_der_ausgefallenen_sommerzeitstunde(self):
        from datetime import timezone
        # Montag, 29. März 2027; Frist "1 Tag vorher bis 02:30" fällt auf den Umstellungssonntag.
        grenze = regeln.frist(date(2027, 3, 29), 1, time(2, 30))
        self.assertEqual(grenze.strftime("%d.%m. %H:%M"), "28.03. 03:00")  # angezeigt wird das Umstellen
        self.assertEqual(grenze.astimezone(timezone.utc), datetime(2027, 3, 28, 1, 0, tzinfo=timezone.utc))
        self.assertTrue(regeln.frist_abgelaufen(datetime(2027, 3, 28, 3, 15, tzinfo=regeln.ZEITZONE), grenze))
        self.assertFalse(regeln.frist_abgelaufen(datetime(2027, 3, 28, 1, 59, tzinfo=regeln.ZEITZONE), grenze))
        einst = Einstellungen(bestellen_tage_vorher=1, bestellen_bis=time(2, 30), abbestellen_tage_vorher=1, abbestellen_bis=time(2, 30))
        for aktion in ("bestellen", "abbestellen"):
            text = ansicht._frist_text(date(2027, 3, 29), aktion, datetime(2027, 3, 28, 3, 15, tzinfo=regeln.ZEITZONE), einst)
            self.assertIn("03:00", text)
            self.assertNotIn("02:30", text)

    def test_konflikt_aus_veraltetem_kalender_ist_vorlaeufig(self):
        kalender = [{"id": "mama-privat", "name": "Kalender Mama", "art": "persoenlich", "person": "mama",
                     "abgerufen": "2026-12-03T07:00:00", "abgedeckt_von": "2026-11-30", "abgedeckt_bis": "2026-12-13"}]
        termine = [{"id": "t-zahnarzt", "kalender": "mama-privat", "titel": "Zahnarzt", "start": "2026-12-03T14:30:00",
                    "ende": "2026-12-03T16:00:00", "teilnehmer": [], "vertraulich": False}]
        d = testdaten(kalender=kalender, termine=termine)
        einst = Einstellungen()
        for jetzt, vorlaeufig in ((datetime(2026, 12, 3, 7, 10, tzinfo=regeln.ZEITZONE), False),
                                  (datetime(2026, 12, 3, 8, 0, tzinfo=regeln.ZEITZONE), True)):
            tag = ansicht.tag(d, date(2026, 12, 3), jetzt, einst, ansicht.ELTERN)
            offen = [h for h in tag["hinweise"] if h["art"] == regeln.ABHOLUNG_OFFEN]
            self.assertEqual({h["kind"] for h in offen}, {"anna", "ben"})
            for h in offen:
                with self.subTest(jetzt=jetzt, kind=h["kind"]):
                    self.assertEqual(h.get("vorlaeufig", False), vorlaeufig)
                    self.assertEqual("vorläufig" in h["detail"], vorlaeufig)


class BetreuungUndEssenJeKind(unittest.TestCase):
    """Paket 8: Betreuungsart ist nur Beschriftung; ohne „Essen über MensaMax“ ist für das Kind nie Essen geplant."""

    def kinder(self, **ben):
        roh = roh_mit()
        roh["kinder"] = [dict(k, **(ben if k["id"] == "ben" else {})) for k in roh["kinder"]]
        return roh

    def test_fehlende_angaben_gelten_als_kita_mit_essen(self):
        d = daten.pruefen(roh_mit())
        self.assertTrue(all(k["betreuung"] == "kita" and k["essen"] is True for k in d["kinder"]))

    def test_ungueltige_angaben_werden_abgelehnt(self):
        for aenderung, text in (({"betreuung": "uni"}, "betreuung"), ({"essen": "ja"}, "essen")):
            with self.subTest(aenderung=aenderung), self.assertRaisesRegex(daten.DatenFehler, text):
                daten.pruefen(self.kinder(**aenderung))

    def test_kind_ohne_essen_hat_nie_essen_geplant_auch_nicht_laut_rhythmus(self):
        d = daten.pruefen(self.kinder(essen=False))
        self.assertTrue(regeln.gueltiger_plan(d, "anna", MO).essen_geplant)
        plan = regeln.gueltiger_plan(d, "ben", MO)
        self.assertTrue(plan.kita)  # der Rhythmus sagt weiter „Essen“, die Angabe am Kind gewinnt
        self.assertFalse(plan.essen_geplant)

    def test_kind_ohne_essen_bekommt_keinen_hinweis_essen_fehlt_und_wird_nicht_bestellt(self):
        roh = self.kinder(essen=False)
        roh["essen"]["eintraege"] = [essen("anna", MO, "nicht_bestellt"), essen("ben", MO, "nicht_bestellt")]
        d = daten.pruefen(roh)
        self.assertEqual(ergebnis(d, "anna", MO).hinweis, regeln.ESSEN_FEHLT)
        self.assertIsNone(ergebnis(d, "ben", MO).hinweis)
        vorschau = ansicht.bestell_vorschau(d, [("anna", MO), ("ben", MO)], JETZT, EINST)
        je_kind = {k["kind"]: k for k in vorschau["kinder"]}
        self.assertEqual(je_kind["anna"]["tage"][0]["art"], "bestellen")
        self.assertEqual(je_kind["ben"]["tage"][0]["art"], "ausgelassen")
        self.assertIn("nicht über MensaMax", je_kind["ben"]["tage"][0]["text"])

    def test_tagesansicht_nennt_betreuungsart_und_ob_essen_aktiv_ist(self):
        d = daten.pruefen(self.kinder(betreuung="schule", essen=False))
        tag = ansicht.tag(d, MO, JETZT, EINST, ansicht.FAMILIE)
        ben = next(k for k in tag["kinder"] if k["id"] == "ben")
        self.assertEqual((ben["betreuung"], ben["essen_aktiv"]), ("schule", False))
        anna = next(k for k in tag["kinder"] if k["id"] == "anna")
        self.assertEqual((anna["betreuung"], anna["essen_aktiv"]), ("kita", True))
