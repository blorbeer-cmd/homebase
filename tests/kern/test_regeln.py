# Herkunft: homebase tests/test_regeln.py @ c6956083eb4034806f3462d0a48732bf44a184a1: Klassen FristBeiZeitumstellung, ReviewPr5 (Fristen) und Fälle aus EssenA2 (Stand), sinngemäß
# Angepasst für LunchLoop: ohne Kita-Plan; essensstatus liefert nur den Status.
"""Fristen (Europe/Berlin, Zeitumstellung) und Status des Essens: nur belastbare Stände zählen, sonst „Stand unbekannt“."""

import unittest
from datetime import date, datetime, time, timedelta, timezone

from .app import regeln
from .app import vorschau as ansicht

Einstellungen = regeln.Einstellungen

MO = date(2026, 12, 7)
JETZT = datetime(2026, 12, 7, 7, 0, tzinfo=regeln.ZEITZONE)
EINST = Einstellungen()


def daten(*eintraege):
    return {"essen": {"eintraege": list(eintraege)}}


def essen(kind, tag, status=None, abgerufen="2026-12-07T06:00:00", **weiteres):
    eintrag = {"kind": kind, "datum": tag, "abgerufen": regeln.lokal(datetime.fromisoformat(abgerufen)), "abruf_fehler": False, **weiteres}
    if status:
        eintrag["status"] = status
    return eintrag


def stand(eintraege, kind="anna", tag=MO, jetzt=JETZT, einst=EINST):
    return regeln.essensstatus(regeln.essen_eintrag(daten(*eintraege), kind, tag), jetzt, einst)


class Status(unittest.TestCase):
    def test_nicht_bestellt_nur_fuer_das_betroffene_kind(self):
        e = [essen("anna", MO, "nicht_bestellt"), essen("ben", MO, "bestellt")]
        self.assertEqual((stand(e, "anna"), stand(e, "ben")), (regeln.NICHT_BESTELLT, regeln.BESTELLT))

    def test_abruffehler_ist_stand_unbekannt_nie_nicht_bestellt(self):
        self.assertEqual(stand([essen("anna", MO, abruf_fehler=True)]), regeln.UNBEKANNT)
        self.assertEqual(stand([essen("anna", MO, "nicht_bestellt", abruf_fehler=True)]), regeln.UNBEKANNT)

    def test_fehlender_stand_ist_unbekannt(self):
        self.assertEqual(stand([]), regeln.UNBEKANNT)
        self.assertEqual(stand([essen("anna", MO)]), regeln.UNBEKANNT)  # ohne Status

    def test_unbekannter_status_ist_unbekannt(self):
        self.assertEqual(stand([essen("anna", MO, "neu-unbekannt")]), regeln.UNBEKANNT)

    def test_zu_alter_stand_ist_unbekannt_die_grenze_gilt_noch(self):
        self.assertEqual(stand([essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-06T01:00:00")]), regeln.NICHT_BESTELLT)  # genau 30 h
        self.assertEqual(stand([essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-06T00:59:00")]), regeln.UNBEKANNT)
        alt = [essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-05T12:00:00")]
        self.assertEqual(stand(alt, einst=Einstellungen(mensamax_max_alter_stunden=48)), regeln.NICHT_BESTELLT)

    def test_zeitstempel_in_der_zukunft_gilt_nicht(self):
        self.assertEqual(stand([essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-07T09:00:00")]), regeln.UNBEKANNT)

    def test_zeitumstellung_wird_in_echter_dauer_gerechnet(self):
        # 28.03.2026 13:00 MEZ bis 29.03.2026 18:00 MESZ sind 28 echte Stunden (Wanduhr: 29).
        tag = date(2026, 3, 30)
        e = [essen("anna", tag, "nicht_bestellt", abgerufen="2026-03-28T13:00:00")]
        jetzt = datetime(2026, 3, 29, 18, 0, tzinfo=regeln.ZEITZONE)
        self.assertEqual(stand(e, tag=tag, jetzt=jetzt, einst=Einstellungen(mensamax_max_alter_stunden=28)), regeln.NICHT_BESTELLT)
        self.assertEqual(stand(e, tag=tag, jetzt=jetzt, einst=Einstellungen(mensamax_max_alter_stunden=27)), regeln.UNBEKANNT)

    def test_utc_zeitstempel_werden_nach_berlin_umgerechnet(self):
        e = [essen("anna", MO, "nicht_bestellt", abgerufen="2026-12-06T00:00:00+00:00")]  # 01:00 Berlin, genau 30 h vor JETZT
        self.assertEqual(stand(e), regeln.NICHT_BESTELLT)

    def test_kein_angebot_bleibt_nur_mit_belastbarem_stand(self):
        self.assertEqual(stand([essen("anna", MO, "kein_angebot")]), regeln.KEIN_ANGEBOT)
        self.assertEqual(stand([essen("anna", MO, "kein_angebot", abruf_fehler=True)]), regeln.UNBEKANNT)


class FristBeiZeitumstellung(unittest.TestCase):
    def test_abgelaufene_frist_oeffnet_in_der_doppelten_herbststunde_nicht_wieder(self):
        grenze = regeln.frist(date(2026, 10, 26), 1, time(2, 30))  # Sonntag 25.10., 02:30 (erstes Vorkommen)
        zone = regeln.ZEITZONE
        self.assertFalse(regeln.frist_abgelaufen(datetime(2026, 10, 25, 2, 29, tzinfo=zone), grenze))
        self.assertTrue(regeln.frist_abgelaufen(datetime(2026, 10, 25, 2, 31, tzinfo=zone), grenze))
        self.assertTrue(regeln.frist_abgelaufen(datetime(2026, 10, 25, 2, 10, fold=1, tzinfo=zone), grenze))  # zweite Stunde

    def test_frist_in_der_ausgefallenen_sommerzeitstunde(self):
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

    def test_ohne_hinterlegte_frist_gibt_es_keine_grenze(self):
        self.assertIsNone(regeln.frist(MO, None, None))
        self.assertIn("nicht hinterlegt", ansicht._frist_text(MO, "bestellen", JETZT, EINST))

    def test_tag_vergangen_in_berliner_zeit(self):
        self.assertTrue(regeln.tag_vergangen(date(2026, 12, 6), JETZT))
        self.assertFalse(regeln.tag_vergangen(date(2026, 12, 7), JETZT))
        mitternacht_utc = datetime(2026, 12, 6, 23, 30, tzinfo=timezone.utc)  # 00:30 Berlin am 7.12.
        self.assertTrue(regeln.tag_vergangen(date(2026, 12, 6), mitternacht_utc))


if __name__ == "__main__":
    unittest.main()
