"""Seitencheck, Pause der Automatik und Bestandsvergleich (übernommen aus LunchLoop, Stand 409585d, Etappe 3).

Erfundene Daten für zwei Kinder; MensaMax wird nicht angesprochen."""

import tempfile
import unittest
from datetime import date, datetime, timedelta

from homebase import abruf, regeln, speicher as speicher_modul
from homebase.bestellkern import bestandsvergleich, seitencheck

from .test_quellen import familie_roh

M = "Tagesessen Kita"
SONNTAG = date(2026, 12, 6)  # vor der Beispielwoche: alle ihre Tage liegen noch vor uns
JETZT = datetime(2026, 12, 7, 7, 0, tzinfo=regeln.ZEITZONE)
SPAETER = JETZT + timedelta(hours=6)


def speicher_mit_zwei_kindern(test):
    ordner = tempfile.TemporaryDirectory()
    test.addCleanup(ordner.cleanup)
    return speicher_modul.Speicher(ordner.name, familie_roh(), echt=True), ordner.name


def konto_wechseln(speicher, kind):
    """Ordnet dem Kind ein anderes (erfundenes) MensaMax-Konto zu, wie über Profil → Familie."""
    f = speicher.familie()
    for k in f["kinder"]:
        if k["id"] == kind:
            k["mensamax"] = {**k["mensamax"], "benutzer": f"{kind}-neu"}
    speicher.familie_speichern(f, f["stand"])


def zelle(tag="20261207", kategorie=M, aktionen=("Bestellen",), klassen=()):
    return {"id": f"td{tag}_1", "category": kategorie, "classes": list(klassen), "aktionen": list(aktionen)}


class WochenseiteTests(unittest.TestCase):
    def test_intakte_seite_ist_in_ordnung(self):
        self.assertEqual(seitencheck.wochenseite({"marker": "tdselected", "items": [zelle()]}, M), [])

    def test_alles_was_fehlt_wird_auf_einmal_genannt(self):
        fehlt = seitencheck.wochenseite({"marker": None, "items": [zelle(kategorie="Anderes"), {**zelle(kategorie="Anderes"), "id": "x"}]}, M)
        self.assertEqual(len(fehlt), 3)
        self.assertIn(seitencheck.MARKIERUNG, fehlt)
        self.assertIn(f"Menüzeile „{M}“", fehlt)

    def test_woche_ohne_menuezellen_entscheidet_die_auswertung_nicht_der_check(self):
        self.assertEqual(seitencheck.wochenseite({"marker": "tdselected", "items": []}, M), [])

    def test_unlesbarer_speiseplan(self):
        self.assertEqual(seitencheck.wochenseite(None, M), ["Speiseplan"])
        self.assertEqual(seitencheck.wochenseite({"marker": "tdselected", "items": "x"}, M), ["Speiseplan"])

    def test_aktionen_muessen_irgendwo_in_der_woche_angeboten_werden(self):
        self.assertEqual(seitencheck.aktionen({"items": [zelle(aktionen=()), zelle("20261208", aktionen=())]}, M, SONNTAG), [seitencheck.AKTIONEN])
        self.assertEqual(seitencheck.aktionen({"items": [zelle(aktionen=()), zelle("20261208")]}, M, SONNTAG), [])  # ein einzelner Tag ohne Knopf ist normal
        self.assertEqual(seitencheck.aktionen({"items": [zelle(aktionen=(), klassen=("tddisabled",))]}, M, SONNTAG), [])  # ganze Woche gesperrt
        self.assertEqual(seitencheck.aktionen({"items": []}, M, SONNTAG), [])

    def test_meldung_beginnt_mit_dem_erkennungswort(self):
        text = seitencheck.meldung(["a", "b"])
        self.assertTrue(seitencheck.ist_seitenfehler(text))
        self.assertIn("a, b", text)
        self.assertFalse(seitencheck.ist_seitenfehler("Anmeldung fehlgeschlagen."))
        self.assertFalse(seitencheck.ist_seitenfehler({"tage": []}))

    def test_aktionen_sichtbar_unterscheidet_gesperrt_von_fehlend(self):
        self.assertIs(seitencheck.aktionen_sichtbar({"items": [zelle()]}, M, SONNTAG), True)
        self.assertIs(seitencheck.aktionen_sichtbar({"items": [zelle(aktionen=())]}, M, SONNTAG), False)
        self.assertIsNone(seitencheck.aktionen_sichtbar({"items": [zelle(klassen=("tddisabled",))]}, M, SONNTAG))


class PauseTests(unittest.TestCase):
    JETZT = datetime(2026, 12, 7, 7, 0, tzinfo=regeln.ZEITZONE)

    def test_pause_wegen_fehlender_aktionen_endet_nur_mit_sichtbaren_aktionen(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": seitencheck.meldung([seitencheck.AKTIONEN])}}}, self.JETZT)
        self.assertIsNotNone(speicher.seitencheck_laden())
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": {"tage": [], "aktionen_sichtbar": None}}}}, self.JETZT)  # gesperrte Woche
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": {"tage": [], "aktionen_sichtbar": False}}}}, self.JETZT)
        self.assertIsNotNone(speicher.seitencheck_laden())
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": {"tage": [], "aktionen_sichtbar": True}}}}, self.JETZT)
        self.assertIsNone(speicher.seitencheck_laden())

    def test_aktionspause_bleibt_bei_weiterem_seitenfehler_erhalten(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": seitencheck.meldung([seitencheck.AKTIONEN])}}}, self.JETZT)
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": seitencheck.meldung([seitencheck.MARKIERUNG])}}}, self.JETZT)
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": {"tage": [], "aktionen_sichtbar": False}}}}, self.JETZT)  # Markierung repariert
        self.assertIsNotNone(speicher.seitencheck_laden())
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": {"tage": [], "aktionen_sichtbar": True}}}}, self.JETZT)
        self.assertIsNone(speicher.seitencheck_laden())

    def test_aktionsfehler_aus_spaeterem_ergebnis_desselben_laufs_bleibt_erhalten(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        ergebnis = {"anna": {"wochen": {"w1": seitencheck.meldung([seitencheck.MARKIERUNG]),
                                        "w2": seitencheck.meldung([seitencheck.AKTIONEN])}}}
        abruf.seite_pruefen(speicher, ergebnis, self.JETZT)
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": {"tage": [], "aktionen_sichtbar": False}}}}, self.JETZT)
        self.assertIsNotNone(speicher.seitencheck_laden())

    def test_veraltetes_kontoergebnis_aendert_die_pause_nicht(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": seitencheck.meldung([seitencheck.MARKIERUNG])}}}, self.JETZT)
        vorher = speicher.mensamax_kennzeichen()
        konto_wechseln(speicher, "anna")  # Zuordnung wechselt
        lesbar = {"anna": {"wochen": {"w": {"tage": []}}}}
        abruf.seite_pruefen(speicher, lesbar, self.JETZT, vorher)  # verspätetes Ergebnis des alten Kontos
        self.assertIsNotNone(speicher.seitencheck_laden())
        abruf.seite_pruefen(speicher, lesbar, self.JETZT, speicher.mensamax_kennzeichen())  # aktuelles Konto
        self.assertIsNone(speicher.seitencheck_laden())

    def test_andere_pause_endet_mit_jeder_lesbaren_woche(self):
        speicher, _ = speicher_mit_zwei_kindern(self)
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": seitencheck.meldung([seitencheck.MARKIERUNG])}}}, self.JETZT)
        abruf.seite_pruefen(speicher, {"anna": {"wochen": {"w": {"tage": []}}}}, self.JETZT)
        self.assertIsNone(speicher.seitencheck_laden())



MO = date(2026, 12, 7)


def woche(status=regeln.NICHT_BESTELLT, preis=380, bestellt=(), hinweis=None):
    tage = []
    for i in range(7):
        tag = MO + timedelta(days=i)
        if i >= 5:
            tage.append({"datum": tag, "status": regeln.KEIN_ANGEBOT, "gericht": None, "preis_cent": None, "hinweis": None})
        else:
            s = regeln.BESTELLT if i in bestellt else status
            tage.append({"datum": tag, "status": s, "gericht": "Nudeln", "preis_cent": preis, "hinweis": hinweis})
    return tage


def keine_ausgabe():
    return [{**t, "status": regeln.KEIN_ANGEBOT, "gericht": None, "preis_cent": None,
             "hinweis": "Keine Ausgabe (Betriebsferien)" if t["datum"].weekday() < 5 else None} for t in woche()]


class BestandsvergleichTests(unittest.TestCase):
    def setUp(self):
        self.speicher, _ = speicher_mit_zwei_kindern(self)
        self.konto = self.speicher.mensamax_kennzeichen()

    def lesen(self, kind, tage, jetzt):
        self.speicher.essen_speichern(kind, tage, None, jetzt, self.konto[kind])

    def arten(self, **filter):
        return sorted((h["kind"], h["art"]) for h in self.speicher.hinweise())

    def test_erster_abruf_und_unveraenderter_stand_melden_nichts(self):
        self.lesen("anna", woche(bestellt=(0, 1)), JETZT)
        self.lesen("anna", woche(bestellt=(0, 1)), SPAETER)
        self.assertEqual(self.speicher.hinweise(), [])

    def test_bestelltes_essen_nicht_mehr_bestellt_wird_gemeldet_nur_fuer_dieses_kind(self):
        self.lesen("anna", woche(bestellt=(0, 1)), JETZT)
        self.lesen("ben", woche(bestellt=(0, 1)), JETZT)
        self.lesen("anna", woche(bestellt=(1,)), SPAETER)
        self.lesen("ben", woche(bestellt=(0, 1)), SPAETER)
        hinweise = self.speicher.hinweise()
        self.assertEqual([(h["kind"], h["art"], h["datum"]) for h in hinweise], [("anna", bestandsvergleich.NICHT_MEHR_BESTELLT, "2026-12-07")])
        self.lesen("anna", woche(bestellt=(1,)), SPAETER + timedelta(hours=1))  # derselbe Stand: nicht noch einmal
        self.assertEqual(len(self.speicher.hinweise()), 1)
        self.assertTrue(self.speicher.hinweis_quittieren(hinweise[0]["id"]))
        self.assertEqual(self.speicher.hinweise(), [])

    def test_gleiches_ereignis_nach_quittierung_wird_erneut_gemeldet(self):
        self.lesen("anna", woche(bestellt=(0,)), JETZT)
        self.lesen("anna", woche(), SPAETER)
        self.speicher.hinweis_quittieren(self.speicher.hinweise()[0]["id"])
        self.lesen("anna", woche(bestellt=(0,)), SPAETER + timedelta(hours=1))  # wieder bestellt
        self.assertEqual(self.speicher.hinweise(), [])
        self.lesen("anna", woche(), SPAETER + timedelta(hours=2))  # erneut verschwunden: neues Ereignis
        self.assertEqual(len(self.speicher.hinweise()), 1)
        self.assertEqual(len(self.speicher.hinweise(offen=False)), 1)

    def test_eigene_bestellung_erklaert_spaeter_verschwundenes_essen_nicht(self):
        self.lesen("anna", woche(), JETZT)
        self.assertIsNone(self.speicher.buchung_planen("be-1", "bestellen", [("anna", "2026-12-07", 380)], JETZT, self.konto))
        self.speicher.buchung_senden("be-1", "anna", "2026-12-07", JETZT)
        self.lesen("anna", woche(bestellt=(0,)), JETZT)  # Nachlesen in derselben Sekunde
        self.lesen("anna", woche(), SPAETER)  # später ohne eigenes Zutun verschwunden
        self.assertEqual([h["art"] for h in self.speicher.hinweise()], [bestandsvergleich.NICHT_MEHR_BESTELLT])

    def test_eigene_abbestellung_ist_kein_alarm(self):
        self.lesen("anna", woche(bestellt=(0, 1)), JETZT)
        self.assertIsNone(self.speicher.buchung_planen("ab-1", "abbestellen", [("anna", "2026-12-07", 380)], JETZT, self.konto))
        self.speicher.buchung_senden("ab-1", "anna", "2026-12-07", JETZT + timedelta(hours=1))
        self.lesen("anna", woche(bestellt=(1,)), SPAETER)
        self.assertEqual(self.speicher.hinweise(), [])

    def test_unbekannter_stand_wird_nicht_verglichen(self):
        self.lesen("anna", woche(bestellt=(0,)), JETZT)
        self.lesen("anna", [{"datum": MO + timedelta(days=i), "status": None, "hinweis": "nicht erreichbar"} for i in range(7)], SPAETER)
        self.lesen("anna", woche(bestellt=(0,)), SPAETER + timedelta(hours=1))
        self.assertEqual(self.speicher.hinweise(), [])

    def test_ganze_woche_keine_ausgabe_wird_gemeldet_einzelner_tag_nicht(self):
        self.lesen("anna", woche(), JETZT)
        einzeln = woche()
        einzeln[2] = {**einzeln[2], "status": regeln.KEIN_ANGEBOT, "gericht": None, "preis_cent": None, "hinweis": "Keine Ausgabe (Feiertag)"}
        self.lesen("anna", einzeln, SPAETER)
        self.assertEqual(self.speicher.hinweise(), [])
        self.lesen("anna", keine_ausgabe(), SPAETER + timedelta(hours=1))
        self.assertEqual(self.arten(), [("anna", bestandsvergleich.KEINE_AUSGABE_WOCHE)])

    def test_unbekannter_vorbestand_loest_keine_wochenwarnung_aus(self):
        self.lesen("anna", keine_ausgabe(), JETZT)
        self.lesen("anna", woche(status=None), SPAETER)  # fehlgeschlagener Abruf: Stand unbekannt
        self.lesen("anna", keine_ausgabe(), SPAETER + timedelta(hours=1))  # unverändert wieder gelesen
        self.assertEqual(self.speicher.hinweise(), [])

    def test_preisaenderung_wird_gemeldet(self):
        self.lesen("ben", woche(preis=380), JETZT)
        self.lesen("ben", woche(preis=420), SPAETER)
        hinweise = self.speicher.hinweise()
        self.assertEqual({h["art"] for h in hinweise}, {bestandsvergleich.PREIS})
        self.assertEqual(len(hinweise), 5)
        self.assertIn("3,80 € → 4,20 €", hinweise[0]["text"])

    def test_hinweise_und_pause_werden_nach_einem_jahr_und_beim_widerruf_geloescht(self):
        self.lesen("anna", woche(bestellt=(0,)), JETZT)
        self.lesen("anna", woche(), SPAETER)
        self.speicher.hinweis_quittieren(self.speicher.hinweise()[0]["id"])  # auch gesehene Hinweise
        self.lesen("ben", woche(preis=380), JETZT)
        self.lesen("ben", woche(preis=420), SPAETER + timedelta(days=200))
        self.speicher.aufraeumen(SPAETER + timedelta(days=366))
        self.assertEqual([h["kind"] for h in self.speicher.hinweise(offen=False)], ["ben"] * 5)  # jünger als ein Jahr
        self.speicher.seitencheck_setzen(seitencheck.meldung([seitencheck.MARKIERUNG]), JETZT)
        self.speicher.abrufe_loeschen()
        self.assertEqual((self.speicher.hinweise(offen=False), self.speicher.seitencheck_laden()), ([], None))

    def test_anderes_konto_wird_nicht_mit_dem_alten_verglichen(self):
        self.lesen("anna", woche(bestellt=(0,)), JETZT)
        konto_wechseln(self.speicher, "anna")
        self.konto = self.speicher.mensamax_kennzeichen()
        self.lesen("anna", woche(), SPAETER)
        self.assertEqual(self.speicher.hinweise(), [])



if __name__ == "__main__":
    unittest.main()
