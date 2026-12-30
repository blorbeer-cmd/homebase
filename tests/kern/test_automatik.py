# Herkunft: homebase tests/test_automatik.py @ 52c165bbb55ac9fb501442d5a042c523e7c950ce: Klasse Rechnung und Einstellungstests (sinngemäß, ohne Server)
# Neu für LunchLoop: Tests der Regeln von automatik.py ohne Server; der Lauf selbst folgt mit der Oberfläche.
"""Automatisch bestellen: Einstellung, Zielwoche, Fälligkeit und Begrenzung der Vorschau (erfundene Daten für zwei Kinder)."""

import unittest
from datetime import date, datetime, timedelta

from .app import automatik, mensamax, regeln
from .app import vorschau as ansicht

from .hilfen import JETZT, speicher_mit_zwei_kindern

ZIEL = date(2026, 12, 28)  # Montag in vier Wochen ab der Woche von JETZT (Do 03.12.2026)


class Einstellung(unittest.TestCase):
    def test_standardmaessig_aus(self):
        e = automatik.Einstellung()
        self.assertEqual((e.ein, e.wochen_voraus, e.preis_max_cent), (False, 4, None))
        self.assertEqual(automatik.laden(None), e)

    def test_einschalten_braucht_preisgrenze_und_gueltige_werte(self):
        aus = automatik.Einstellung()
        with self.assertRaisesRegex(ValueError, "Preisgrenze"):
            automatik.pruefen(aus, {"ein": True})
        for eingabe in ({"wochen_voraus": 0}, {"wochen_voraus": 13}, {"wochen_voraus": True}, {"wochen_voraus": "4"},
                        {"preis_max_cent": 0}, {"preis_max_cent": 2001}, {"ein": "ja"}, {"unbekannt": 1}, {}, None, []):
            with self.subTest(eingabe=eingabe), self.assertRaises(ValueError):
                automatik.pruefen(aus, eingabe)
        an = automatik.pruefen(aus, {"ein": True, "preis_max_cent": 450, "wochen_voraus": 6})
        self.assertEqual((an.ein, an.preis_max_cent, an.wochen_voraus), (True, 450, 6))

    def test_kaputte_gespeicherte_einstellung_schaltet_aus_statt_den_start_zu_verhindern(self):
        for kaputt in ({"ein": True}, {"ein": True, "preis_max_cent": "viel"}, "text", 5, []):
            with self.subTest(kaputt=kaputt):
                self.assertFalse(automatik.laden(kaputt).ein)
        self.assertEqual(automatik.laden({"ein": True, "preis_max_cent": 450, "fremd": 1}).preis_max_cent, 450)


class Rechnung(unittest.TestCase):
    def test_zielwoche_und_faelligkeit(self):
        montag = datetime(2026, 12, 7, 6, 30, tzinfo=regeln.ZEITZONE)
        self.assertEqual(automatik.zielwoche(montag, 4), date(2027, 1, 4))
        sonntag = datetime(2026, 12, 6, 23, 59, tzinfo=regeln.ZEITZONE)
        self.assertTrue(automatik.faellig(sonntag))  # am Montag verpasst: bis Sonntag nachgeholt
        self.assertEqual(automatik.zielwoche(sonntag, 4), ZIEL)
        self.assertFalse(automatik.faellig(datetime(2026, 12, 7, 6, 0, tzinfo=regeln.ZEITZONE)))
        self.assertTrue(automatik.faellig(montag))

    def test_kennungen_je_zielwoche_und_versuch(self):
        self.assertEqual(automatik.anfrage_id(ZIEL), "auto-2026-12-28")
        self.assertEqual(automatik.anfrage_id(ZIEL, 3), "auto-2026-12-28-v3")
        self.assertEqual(automatik.woche_aus("auto-2026-12-28-v3"), "2026-12-28")

    def test_paare_nur_kinder_mit_konto_in_der_reihenfolge_der_familie(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        paare = automatik.paare(speicher.daten(), ["ben", "anna"], ZIEL)
        self.assertEqual([k for k, _ in paare[:7]], ["anna"] * 7)
        self.assertEqual(len(paare), 14)
        self.assertEqual(paare[0][1], ZIEL)


class Begrenzung(unittest.TestCase):
    def vorschau(self, speicher, preise: dict, bestellt=()):
        for kind in ("anna", "ben"):
            tage = [{"datum": ZIEL + timedelta(days=i), "status": regeln.NICHT_BESTELLT, "gericht": "Nudeln",
                      "preis_cent": preise.get((kind, i), 380), "hinweis": None} for i in range(5)]
            speicher.essen_speichern(kind, tage, None, JETZT, speicher.mensamax_kennzeichen()[kind])
        daten = speicher.daten()
        paare = automatik.paare(daten, ["anna", "ben"], ZIEL)
        return daten, ansicht.bestell_vorschau(daten, paare, JETZT, regeln.Einstellungen())

    def test_preis_ueber_der_grenze_wird_nicht_bestellt(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        daten, vorschau = self.vorschau(speicher, {("anna", 1): 520, ("ben", 2): 400})
        self.assertEqual(vorschau["anzahl"], 10)
        automatik.vorschau_begrenzen(vorschau, 450, set(), daten)
        self.assertEqual((vorschau["anzahl"], vorschau["summe_cent"]), (9, 8 * 380 + 400))  # nur Annas 520-€-Essen fehlt
        anna = {t["datum"]: t for t in vorschau["kinder"][0]["tage"]}
        self.assertEqual(anna["2026-12-29"]["art"], "pruefen")
        self.assertIn("über der Grenze", anna["2026-12-29"]["text"])

    def test_offener_anderer_auftrag_heisst_stand_unbekannt_und_wird_nicht_bestellt(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        daten, vorschau = self.vorschau(speicher, {})
        automatik.vorschau_begrenzen(vorschau, 450, {("ben", "2026-12-28")}, daten)
        ben = {t["datum"]: t for t in vorschau["kinder"][1]["tage"]}
        self.assertEqual(ben["2026-12-28"]["art"], "pruefen")
        self.assertTrue(ben["2026-12-28"]["text"].startswith(automatik.UNLESBAR))
        self.assertEqual(vorschau["anzahl"], 9)

    def aktion(self, speicher, nr, kind, datum, aktion, zustand="bestaetigt", manuell=False, gesendet=True):
        zeit = JETZT + timedelta(minutes=nr)
        self.assertIsNone(speicher.buchung_planen(f"hand-{nr:04d}", aktion, [(kind, datum, 380)], zeit))
        if gesendet:
            speicher.buchung_senden(f"hand-{nr:04d}", kind, datum, zeit)
        self.assertTrue(speicher.buchung_setzen(f"hand-{nr:04d}", kind, datum, zustand, None, zeit, manuell=manuell))

    def test_ueber_die_app_abbestellte_tage_bleiben_aus_bis_sie_wieder_bestellt_sind(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        daten, vorschau = self.vorschau(speicher, {})
        self.aktion(speicher, 1, "anna", "2026-12-28", "abbestellen")
        self.aktion(speicher, 2, "ben", "2026-12-29", "abbestellen")
        self.aktion(speicher, 3, "ben", "2026-12-29", "bestellen")  # wieder bestellt: gilt nicht mehr als abbestellt
        self.aktion(speicher, 4, "anna", "2026-12-30", "abbestellen")
        self.aktion(speicher, 5, "anna", "2026-12-30", "bestellen", "nicht_gebucht")  # Wiederbestellen hat nicht geklappt
        self.aktion(speicher, 6, "ben", "2026-12-30", "abbestellen", "nicht_gebucht", gesendet=False)  # nie gesendet
        self.aktion(speicher, 7, "ben", "2026-12-31", "abbestellen", "nicht_gebucht", manuell=True)  # Ausgang nur in MensaMax klärbar
        abbestellt = automatik.abbestellte(speicher.buchungen())
        self.assertEqual(abbestellt, {("anna", "2026-12-28"), ("anna", "2026-12-30"), ("ben", "2026-12-31")})
        automatik.vorschau_begrenzen(vorschau, 450, set(), daten, abbestellt=abbestellt)
        self.assertEqual((vorschau["anzahl"], vorschau["summe_cent"]), (7, 7 * 380))
        self.assertEqual([(k["bestellen"], k["pruefen"]) for k in vorschau["kinder"]], [(3, 0), (4, 0)])
        zusatz = automatik.ergebnis_zusatz(vorschau, {"nicht_gebucht": [], "unklar": []})
        self.assertEqual({(u["kind"], u["datum"]) for u in zusatz["uebersprungen"] if u["grund"] == automatik.ABBESTELLT}, abbestellt)

    def test_letzte_aktion_gilt_auch_in_der_doppelten_stunde_der_zeitumstellung(self):
        zeile = {"zustand": "bestaetigt", "gesendet": "x", "manuell": False, "datum": "2026-11-23"}
        frueher, spaeter = ({"geplant": z, "beendet": z} for z in ("2026-10-25T02:50:00+02:00", "2026-10-25T02:10:00+01:00"))
        buchungen = [{**zeile, "kind": kind, "aktion": aktion, **zeit} for kind, erste, zweite in
                     (("anna", "bestellen", "abbestellen"), ("ben", "abbestellen", "bestellen")) for aktion, zeit in ((zweite, spaeter), (erste, frueher))]
        self.assertEqual(automatik.abbestellte(buchungen), {("anna", "2026-11-23")})

    def test_ohne_lesbaren_stand_heisst_stand_unbekannt_nie_nicht_bestellt(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        for kind in ("anna", "ben"):
            speicher.essen_speichern(kind, [{"datum": ZIEL + timedelta(days=i), "status": None, "hinweis": "nicht erreichbar"} for i in range(7)],
                                     None, JETZT, speicher.mensamax_kennzeichen()[kind])
        daten = speicher.daten()
        vorschau = ansicht.bestell_vorschau(daten, automatik.paare(daten, ["anna", "ben"], ZIEL), JETZT, regeln.Einstellungen())
        automatik.vorschau_begrenzen(vorschau, 450, set(), daten)
        self.assertEqual(vorschau["anzahl"], 0)
        ergebnis = ansicht.bestell_ergebnis_start(vorschau, "bestellen", frozenset())[0]
        zusatz = automatik.ergebnis_zusatz(vorschau, ergebnis)
        self.assertEqual(len(zusatz["stand_unbekannt"]), 10)  # alle Werktage beider Kinder, nie „nicht bestellt“
        self.assertEqual(zusatz["nicht_gebucht"], [])

    def test_bereits_bestellte_tage_stehen_als_uebersprungen_da(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        daten, vorschau = self.vorschau(speicher, {})
        vorschau["kinder"][0]["tage"][0]["art"] = "bestellt"
        zusatz = automatik.ergebnis_zusatz(vorschau, {"nicht_gebucht": [], "unklar": []})
        self.assertEqual([(u["kind"], u["grund"]) for u in zusatz["uebersprungen"]][0], ("anna", "schon bestellt"))
        self.assertTrue(any(u["grund"] == "kein gewählter Wochentag" for u in zusatz["uebersprungen"]))


if __name__ == "__main__":
    unittest.main()
