# Neu in Paket 2: Plan-Haken der Vorschau (homebase bestimmt bestellbare Tage über den Familienplan).
"""vorschau.bestell_vorschau(einordnen=…): Grund statt Wochentag, nur beim Bestellen, zwei erfundene Kinder."""

import unittest
from datetime import date

from .app import regeln, vorschau
from .hilfen import JETZT

MONTAG, DIENSTAG = date(2026, 12, 7), date(2026, 12, 8)


class PlanHaken(unittest.TestCase):
    def setUp(self):
        kinder = [{"id": k, "name": k.title(), "wochentage": ["mo", "di", "mi", "do", "fr"]} for k in ("anna", "ben")]
        eintraege = [{"kind": k, "datum": t, "status": regeln.NICHT_BESTELLT, "gericht": "Nudeln", "preis_cent": 380,
                      "abgerufen": JETZT, "abruf_fehler": None, "hinweis": None} for k in ("anna", "ben") for t in (MONTAG, DIENSTAG)]
        self.daten = {"kinder": kinder, "essen": {"eintraege": eintraege}}
        self.paare = [(k, t) for k in ("anna", "ben") for t in (MONTAG, DIENSTAG)]

    def eintrag(self, kind, tag):
        return regeln.essen_eintrag(self.daten, kind, tag)

    def arten(self, v):
        return {(k["kind"], t["datum"]): (t["art"], t["text"]) for k in v["kinder"] for t in k["tage"]}

    def test_ohne_haken_gelten_die_wochentage_des_kindes(self):
        v = vorschau.bestell_vorschau(self.daten, self.paare, JETZT, regeln.Einstellungen())
        self.assertEqual(v["anzahl"], 4)

    def test_haken_laesst_tage_mit_grund_aus_und_gilt_je_kind(self):
        def einordnen(kind, tag):
            return "Schließtag laut Plan" if (kind, tag) == ("ben", DIENSTAG) else None
        v = vorschau.bestell_vorschau(self.daten, self.paare, JETZT, regeln.Einstellungen(), einordnen=einordnen)
        arten = self.arten(v)
        self.assertEqual(arten[("ben", "2026-12-08")], ("ausgelassen", "Schließtag laut Plan"))
        self.assertEqual(arten[("anna", "2026-12-08")][0], "bestellen")
        self.assertEqual(v["anzahl"], 3)
        # wiederholt: dieselbe Vorschau, nichts verschiebt sich
        self.assertEqual(vorschau.bestell_vorschau(self.daten, self.paare, JETZT, regeln.Einstellungen(), einordnen=einordnen), v)

    def test_unklarer_plan_heisst_pruefen_aber_der_gelesene_stand_geht_vor(self):
        # Kern 1.2.0 (homebase: kein Wochenrhythmus, Betreuung zur Mittagszeit geändert): nie bestellen, aber „schon bestellt“,
        # „Stand unbekannt“ und „Keine Ausgabe“ zeigen zuerst den gelesenen Stand.
        self.eintrag("anna", MONTAG)["status"] = regeln.BESTELLT
        self.eintrag("ben", MONTAG)["abruf_fehler"] = "Netz"

        def einordnen(kind, tag):
            return ("pruefen", "Plan unklar – bitte entscheiden") if tag == MONTAG or kind == "anna" else None
        v = vorschau.bestell_vorschau(self.daten, self.paare, JETZT, regeln.Einstellungen(), einordnen=einordnen)
        arten = self.arten(v)
        self.assertEqual(arten[("anna", "2026-12-07")], ("bestellt", "schon bestellt"))
        self.assertEqual(arten[("ben", "2026-12-07")][0], "pruefen")
        self.assertTrue(arten[("ben", "2026-12-07")][1].startswith("Stand unbekannt"))
        self.assertEqual(arten[("anna", "2026-12-08")], ("pruefen", "Plan unklar – bitte entscheiden"))
        self.assertEqual(arten[("ben", "2026-12-08")][0], "bestellen")
        self.assertEqual((v["anzahl"], v["summe_cent"]), (1, 380))
        # Im Durchgang mit ungelesenen Tagen wird ein unklarer Tag ebenfalls nie geplant.
        d = vorschau.durchgang_vorschau(self.daten, self.paare, JETZT, regeln.Einstellungen(), einordnen=einordnen)
        self.assertEqual({(k["kind"], t["datum"]) for k in d["kinder"] for t in k["tage"] if t["art"] == "bestellen"},
                         {("ben", "2026-12-08")})

    def test_gelesener_schliesstag_geht_einem_unklaren_plan_vor(self):
        # „Keine Ausgabe“ laut MensaMax ist belastbar: ausgelassen mit dem Grund von MensaMax, nicht „Plan unklar“.
        for kind in ("anna", "ben"):
            self.eintrag(kind, DIENSTAG).update(status=regeln.KEIN_ANGEBOT, gericht=None, preis_cent=None,
                                                keine_ausgabe="Keine Ausgabe (Schließtag)")
        v = vorschau.bestell_vorschau(self.daten, self.paare, JETZT, regeln.Einstellungen(),
                                      einordnen=lambda k, t: ("pruefen", "Plan unklar – bitte entscheiden"))
        arten = self.arten(v)
        for kind in ("anna", "ben"):
            self.assertEqual(arten[(kind, "2026-12-08")], ("ausgelassen", "Keine Ausgabe (Schließtag)"))
            self.assertEqual(arten[(kind, "2026-12-07")], ("pruefen", "Plan unklar – bitte entscheiden"))
        self.assertEqual((v["anzahl"], v["summe_cent"]), (0, 0))
        # Ohne unklaren Plan bleibt der Schließtag genauso ausgelassen, die übrigen Tage werden bestellt.
        v = vorschau.bestell_vorschau(self.daten, self.paare, JETZT, regeln.Einstellungen(), einordnen=lambda k, t: None)
        self.assertEqual(self.arten(v)[("ben", "2026-12-08")], ("ausgelassen", "Keine Ausgabe (Schließtag)"))
        self.assertEqual(v["anzahl"], 2)

    def test_ungueltige_antwort_des_hakens_bestellt_nie(self):
        for antwort in ("", ("bestellen", "x"), ("pruefen", ""), 1):
            with self.subTest(antwort=antwort), self.assertRaises(ValueError):
                vorschau.bestell_vorschau(self.daten, self.paare, JETZT, regeln.Einstellungen(), einordnen=lambda k, t: antwort)

    def test_haken_wirkt_nicht_beim_abbestellen_und_nicht_auf_unbekannten_stand(self):
        self.eintrag("anna", MONTAG)["abruf_fehler"] = "Netz"
        v = vorschau.bestell_vorschau(self.daten, [("anna", MONTAG)], JETZT, regeln.Einstellungen(), einordnen=lambda k, t: None)
        self.assertEqual(self.arten(v)[("anna", "2026-12-07")][0], "pruefen")  # Abruffehler bleibt „Stand unbekannt“
        self.eintrag("ben", MONTAG)["status"] = regeln.BESTELLT
        v = vorschau.bestell_vorschau(self.daten, [("ben", MONTAG)], JETZT, regeln.Einstellungen(), "abbestellen",
                                      einordnen=lambda k, t: "nie")
        self.assertEqual(v["anzahl"], 1)


if __name__ == "__main__":
    unittest.main()
