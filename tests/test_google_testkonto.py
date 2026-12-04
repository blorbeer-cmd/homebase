"""Schutzregeln für das Google-Testkonto, offline mit einer aufgezeichneten Gegenseite (keine Netzwerkzugriffe)."""

import io
import unittest
import urllib.parse
from contextlib import redirect_stderr
from unittest.mock import patch

from tests.live import google_test as gt

KONTO = "homebase-test@example.org"
KALENDER = "abc123@group.calendar.google.com"


class Gegenseite:
    """Zeichnet Anfragen auf und antwortet wie die Calendar API (nur das Nötige)."""

    def __init__(self, liste=None, termine=None):
        self.anfragen = []
        self.liste = liste if liste is not None else [
            {"id": KONTO, "primary": True, "summary": KONTO, "accessRole": "owner"},
            {"id": KALENDER, "summary": gt.TESTKALENDER, "accessRole": "owner"},
            {"id": "familie@group.calendar.google.com", "summary": "Familie", "accessRole": "writer"}]
        self.termine = termine or {}

    def __call__(self, methode, url, token, koerper=None):
        teile = urllib.parse.urlsplit(url)
        self.anfragen.append((methode, teile.path, urllib.parse.parse_qs(teile.query), koerper))
        if teile.path.endswith("/calendarList"):
            return {"items": self.liste}
        termin_id = urllib.parse.unquote(teile.path.rsplit("/", 1)[-1])
        if methode == "POST":
            neu = {**koerper, "id": f"t{len(self.termine)}"}
            self.termine[neu["id"]] = neu
            return neu
        if methode == "GET" and teile.path.endswith("/events"):
            # Absichtlich ungefiltert: Auch wenn Google den Filter ignorierte, löscht der Test nur Markiertes.
            return {"items": list(self.termine.values())}
        if methode == "GET":
            return self.termine.get(termin_id)
        if methode == "DELETE":
            self.termine.pop(termin_id, None)
            return None
        if methode == "PATCH":
            self.termine[termin_id].update(koerper)
            return self.termine[termin_id]
        raise AssertionError(methode)

    def schreibend(self):
        return [a for a in self.anfragen if a[0] in ("POST", "PATCH", "DELETE")]


def kalender(gegenseite, kalender_id=KALENDER, konto=KONTO):
    k = gt.Testkalender("token", kalender_id, konto, senden=gegenseite)
    return k


class Schutzregeln(unittest.TestCase):
    def test_falsches_konto_oder_falscher_kalender_bricht_ohne_schreiben_ab(self):
        faelle = [
            ("Hauptkalender", "primary", KONTO, None),
            ("Familienkalender", "familie@group.calendar.google.com", KONTO, None),
            ("anderes Konto", KALENDER, "familie@example.org", None),
            ("falscher Name", KALENDER, KONTO, [{"id": KONTO, "primary": True, "accessRole": "owner"},
                                                {"id": KALENDER, "summary": "Familie", "accessRole": "owner"}]),
            ("nur Leserecht", KALENDER, KONTO, [{"id": KONTO, "primary": True, "accessRole": "owner"},
                                                {"id": KALENDER, "summary": gt.TESTKALENDER, "accessRole": "reader"}]),
            ("kein Konto angegeben", KALENDER, "", None),
        ]
        for name, kal_id, konto, liste in faelle:
            with self.subTest(name):
                g = Gegenseite(liste)
                k = kalender(g, kal_id, konto)
                with self.assertRaises(gt.TestkontoFehler):
                    k.pruefen()
                with self.assertRaisesRegex(gt.TestkontoFehler, "pruefen"):
                    k.anlegen({"summary": "x"})
                self.assertEqual(g.schreibend(), [])

    def test_schreiben_benachrichtigt_niemanden_und_markiert(self):
        g = Gegenseite()
        k = kalender(g)
        k.pruefen()
        t = k.anlegen({"summary": "Probe", "attendees": [{"email": "anna@example.org"}]})
        k.aendern(t["id"], {"summary": "Probe verschoben"})
        k.absagen(t["id"])
        schreibend = g.schreibend()
        self.assertEqual([a[0] for a in schreibend], ["POST", "PATCH", "DELETE"])
        for methode, pfad, parameter, _ in schreibend:
            self.assertEqual(parameter.get("sendUpdates"), ["none"], methode)
            self.assertIn(urllib.parse.quote(KALENDER, safe=""), pfad)
        self.assertEqual(schreibend[0][3]["extendedProperties"]["private"][gt.MARKIERUNG], "1")

    def test_gaeste_nur_unter_example_org(self):
        g = Gegenseite()
        k = kalender(g)
        k.pruefen()
        for adresse in ("mama@gmail.com", "anna@example.org.evil.de", "x@sub.example.com"):
            with self.subTest(adresse), self.assertRaisesRegex(gt.TestkontoFehler, "example.org"):
                k.anlegen({"summary": "x", "attendees": [{"email": adresse}]})
        self.assertEqual(g.schreibend(), [])

    def test_unmarkierte_termine_werden_nie_geaendert_oder_geloescht(self):
        fremd = {"id": "fremd", "summary": "Von Hand angelegt"}
        g = Gegenseite(termine={"fremd": fremd})
        k = kalender(g)
        k.pruefen()
        with self.assertRaisesRegex(gt.TestkontoFehler, "markierte"):
            k.aendern("fremd", {"summary": "x"})
        with self.assertRaisesRegex(gt.TestkontoFehler, "markierte"):
            k.absagen("fremd")
        # Einzeltermin einer markierten Serie darf abgesagt werden, einer fremden Serie nicht.
        serie = k.anlegen({"summary": "Serie"})
        g.termine["inst1"] = {"id": "inst1", "recurringEventId": serie["id"]}
        g.termine["inst2"] = {"id": "inst2", "recurringEventId": "fremd"}
        k.absagen("inst1")
        with self.assertRaisesRegex(gt.TestkontoFehler, "markierte"):
            k.absagen("inst2")
        g.termine.pop("inst2")
        k.anlegen({"summary": "Probe"})
        for _ in range(2):  # wiederholtes Aufräumen löscht nur Markiertes, beim zweiten Mal nichts mehr
            k.aufraeumen()
        self.assertEqual(list(g.termine), ["fremd"])
        suche = [a for a in g.anfragen if a[0] == "GET" and a[1].endswith("/events")]
        self.assertTrue(all(a[2]["privateExtendedProperty"] == [f"{gt.MARKIERUNG}=1"] for a in suche))

    def test_bereits_abgesagtes_vorkommen_bleibt_an_die_markierte_serie_gebunden(self):
        # Google liefert abgesagte Vorkommen nur mit id, recurringEventId und originalStartTime (ohne Markierung).
        g = Gegenseite(termine={"fremd": {"id": "fremd", "summary": "Von Hand angelegt"}})
        k = kalender(g)
        k.pruefen()
        serie = k.anlegen({"summary": "Serie"})
        g.termine["ab1"] = {"id": "ab1", "status": "cancelled", "recurringEventId": serie["id"]}
        g.termine["ab2"] = {"id": "ab2", "status": "cancelled", "recurringEventId": "fremd"}
        for _ in range(2):  # wiederholtes Absagen ist folgenlos
            k.absagen("ab1")
        with self.assertRaisesRegex(gt.TestkontoFehler, "markierte"):
            k.absagen("ab2")
        self.assertIn("ab2", g.termine)
        loeschen = [a[1] for a in g.schreibend() if a[0] == "DELETE"]
        self.assertTrue(loeschen and all(p.endswith("/ab1") for p in loeschen))

    def test_abschlusshinweis_verlangt_aufbewahren_statt_loeschen(self):
        # Die Erneuerung des Zugangs braucht dieselbe Client-Datei (docs/google-testkonto.md).
        self.assertIn("aufbewahren", gt.ABSCHLUSSHINWEIS)
        self.assertNotRegex(gt.ABSCHLUSSHINWEIS.replace("nicht löschen", ""), "löschen")

    def test_zugang_wird_nie_auf_dem_bildschirm_ausgegeben(self):
        with patch("sys.stdout.isatty", return_value=True), redirect_stderr(io.StringIO()) as fehler:
            self.assertEqual(gt.main(["zugang", "--client", "egal.json"]), 2)
        self.assertIn("gh secret set", fehler.getvalue())


if __name__ == "__main__":
    unittest.main()
