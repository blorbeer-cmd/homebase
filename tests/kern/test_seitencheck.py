# Neu für LunchLoop (Etappe 3): reine Prüfungen des Seitenchecks.
"""Seitencheck: Was fehlt auf einer geänderten Wochenseite?"""

import unittest

from datetime import date, datetime

from .app import abruf, kind_speichern, regeln, seitencheck
from .hilfen import MensaMaxKonto

from .hilfen import speicher_mit_zwei_kindern

M = "Tagesessen Kita"
SONNTAG = date(2026, 12, 6)  # vor der Beispielwoche: alle ihre Tage liegen noch vor uns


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

    def test_vergangene_tage_und_heute_belegen_keine_fehlenden_aktionen(self):
        # Weihnachtswoche 2026: Montag bis heute (Mittwoch) ohne Knopf, danach keine Ausgabe
        woche = {"items": [zelle(t, aktionen=()) for t in ("20261221", "20261222", "20261223")]}
        mittwoch, dienstag = date(2026, 12, 23), date(2026, 12, 22)
        self.assertIsNone(seitencheck.aktionen_sichtbar(woche, M, mittwoch))
        self.assertEqual(seitencheck.aktionen(woche, M, mittwoch), [])
        self.assertEqual(seitencheck.aktionen(woche, M, dienstag), [seitencheck.AKTIONEN])  # ein Tag liegt noch vor uns
        self.assertEqual(seitencheck.aktionen(woche, M, dienstag, frozenset({mittwoch})), [])  # nach Fristende abbestellt

    def test_meldung_nennt_die_woche(self):
        text = seitencheck.meldung([seitencheck.AKTIONEN], woche=date(2026, 12, 21))
        self.assertTrue(seitencheck.ist_seitenfehler(text))
        self.assertIn("Woche ab 21.12.2026", text)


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
        kind_speichern(speicher, "anna", "Anna", MensaMaxKonto("anna", "Anderes", "Einrichtung", "neu"))  # Zuordnung wechselt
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


if __name__ == "__main__":
    unittest.main()
