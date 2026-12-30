"""Hinweise oben in „Tag“: Regeln, Fristen, Rechte und Oberfläche. Nur erfundene Daten für zwei Kinder, kein echter Dienst."""

import json
import unittest
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from homebase import ansicht, regeln
from homebase.ansicht import ELTERN, FAMILIE
from homebase.regeln import Einstellungen

from . import test_api, test_essen_neu
from .hilfen import ansicht_oeffnen, testdaten
from .test_buchen import DIENSTAG, FREITAG, HANDY, MONTAG, PC, PFLICHT, sync_playwright
from .test_essen_neu import TABLET, EssenNeu

MO = date(2026, 12, 7)
DI = MO + timedelta(days=1)
JETZT = datetime(2026, 12, 7, 7, 0, tzinfo=regeln.ZEITZONE)
GEHEIM = "Magen-Darm streng geheim"  # erfunden, darf nie auf das Küchentablet
FRIST = Einstellungen(abbestellen_tage_vorher=1, abbestellen_bis=time(8, 0), bestellen_tage_vorher=1, bestellen_bis=time(8, 0))


def essen(status="bestellt", tage=8, **ersatz):
    """Stand beider Kinder ab Montag; ersatz: {"anna": {DI: "nicht_bestellt"}}."""
    return {"quelle": "MensaMax", "guthaben": [], "eintraege": [
        {"kind": kind, "datum": (MO + timedelta(days=i)).isoformat(), "status": ersatz.get(kind, {}).get(MO + timedelta(days=i), status),
         "abgerufen": "2026-12-07T06:12:00"} for kind in ("anna", "ben") for i in range(tage) if (MO + timedelta(days=i)).weekday() < 5]}


def krank(kind="anna", tag=DI):
    return {"id": f"krank-{kind}", "art": "krank", "kind": kind, "datum": tag.isoformat(), "notiz": GEHEIM}


def hinweise(daten, jetzt=JETZT, einst=FRIST, rolle=ELTERN, person=None):
    return {(t["datum"], h["kind"]): h for t in ansicht.feed(daten, jetzt, einst, rolle, person) for h in t["hinweise"]}


class Regeln(unittest.TestCase):
    def test_ohne_offene_punkte_kein_hinweis(self):
        self.assertEqual(hinweise(testdaten(essen=essen())), {})

    def test_heute_bis_sieben_tage_voraus(self):
        tage = ansicht.feed(testdaten(essen=essen()), JETZT, FRIST, ELTERN)
        self.assertEqual((tage[0]["datum"], tage[-1]["datum"], len(tage)), ("2026-12-07", "2026-12-14", 8))

    def test_krank_und_bestellt_eine_minute_vor_und_nach_fristende(self):
        d = testdaten(essen=essen(), ausnahmen=[krank()])
        vor = hinweise(d, JETZT.replace(hour=7, minute=59))
        nach = hinweise(d, JETZT.replace(hour=8, minute=1))
        self.assertEqual(set(vor), {(DI.isoformat(), "anna")})  # Ben ist nicht betroffen
        self.assertEqual(set(nach), set(vor))  # weiter bestellt, der Hinweis bleibt
        vor, nach = vor[DI.isoformat(), "anna"], nach[DI.isoformat(), "anna"]
        self.assertEqual((vor["text"], vor["detail"]), ("Essen noch bestellt", "Bleibt zuhause, das Mittagessen ist aber noch bestellt."))
        self.assertEqual((vor["essen"]["aktion"], vor["essen"]["vorbei"]), ("abbestellen", False))
        self.assertIn("Abbestellen möglich bis Montag, 7.12. 08:00", vor["essen"]["frist"])
        self.assertTrue(nach["essen"]["vorbei"])
        self.assertIn("frist abgelaufen", nach["essen"]["frist"])
        self.assertEqual(vor["quelle"], {"name": "MensaMax", "abgerufen": "2026-12-07T06:12+01:00"})

    def test_essensfenster_und_hinweis_nennen_denselben_text(self):
        d = testdaten(essen=essen(ben={MO: "nicht_bestellt"}), ausnahmen=[krank(tag=MO)])
        for uhr, anna in ((7, "Essen noch bestellt"), (13, "Mittagessen prüfen")):
            t = ansicht.tag(d, MO, JETZT.replace(hour=uhr), FRIST, ELTERN)
            texte = {k["id"]: k["essen"]["hinweis"] for k in t["kinder"]}
            self.assertEqual(texte, {"anna": anna, "ben": "Essen fehlt"})
            self.assertEqual({h["kind"]: h["text"] for h in t["hinweise"]}, texte)

    def test_abbestellt_laesst_den_hinweis_verschwinden(self):
        self.assertEqual(hinweise(testdaten(essen=essen(anna={DI: "abbestellt"}), ausnahmen=[krank()])), {})

    def test_ohne_hinterlegte_frist_entscheidet_mensamax(self):
        d = testdaten(essen=essen(ben={DI: "nicht_bestellt"}), ausnahmen=[krank()])
        for kind, aktion in (("anna", "abbestellen"), ("ben", "bestellen")):
            self.assertEqual(hinweise(d, einst=Einstellungen())[DI.isoformat(), kind]["essen"], {"aktion": aktion, "vorbei": False, "frist": None})

    def test_essen_fehlt_mit_bestellfrist(self):
        d = testdaten(essen=essen(ben={DI: "nicht_bestellt"}))
        for minute, vorbei in ((59, False), (61, True)):
            h = hinweise(d, JETZT + timedelta(minutes=minute))[DI.isoformat(), "ben"]
            self.assertEqual((h["text"], h["essen"]["aktion"], h["essen"]["vorbei"]), ("Essen fehlt", "bestellen", vorbei))

    def test_veralteter_stand_ist_nie_noch_bestellt(self):
        d = testdaten(essen=essen(), ausnahmen=[krank()])
        spaeter = JETZT + timedelta(hours=FRIST.mensamax_max_alter_stunden, minutes=1)
        for h in hinweise(d, spaeter).values():
            self.assertNotEqual(h["text"], "Essen noch bestellt")
            self.assertNotIn("essen", h)

    def test_vergangene_tage_bieten_keine_aktion(self):
        d = testdaten(essen=essen(), ausnahmen=[krank(tag=MO)])
        h = ansicht.tag(d, MO, JETZT + timedelta(hours=18), Einstellungen(mensamax_max_alter_stunden=48), ELTERN)["hinweise"][0]
        self.assertEqual(h["text"], "Mittagessen prüfen")
        self.assertNotIn("essen", h)

    def test_ab_der_mittagszeit_ist_das_heutige_essen_vielleicht_schon_ausgegeben(self):
        d = testdaten(essen=essen(ben={MO: "nicht_bestellt"}), ausnahmen=[krank(tag=MO)])
        ohne_frist = replace(FRIST, abbestellen_bis=None, bestellen_bis=None)
        vorher = hinweise(d, JETZT.replace(hour=11, minute=29), ohne_frist)
        self.assertEqual((vorher[MO.isoformat(), "anna"]["text"], vorher[MO.isoformat(), "anna"]["essen"]["aktion"]),
                         ("Essen noch bestellt", "abbestellen"))
        self.assertEqual(vorher[MO.isoformat(), "ben"]["essen"]["aktion"], "bestellen")
        danach = hinweise(d, JETZT.replace(hour=11, minute=30), ohne_frist)
        self.assertEqual(danach[MO.isoformat(), "anna"]["text"], "Mittagessen prüfen")
        self.assertIn("vielleicht schon ausgegeben", danach[MO.isoformat(), "anna"]["detail"])
        self.assertEqual(danach[MO.isoformat(), "ben"]["text"], "Essen fehlt")
        for kind in ("anna", "ben"):
            self.assertNotIn("essen", danach[MO.isoformat(), kind])

    def test_kuechentablet_ohne_krankheitsgrund_und_private_termine(self):
        kalender = [{"id": "privat", "name": "Mama privat", "art": "persoenlich", "person": "mama", "abgerufen": "2026-12-07T06:55:00",
                     "abgedeckt_von": "2026-12-01", "abgedeckt_bis": "2027-01-31"}]
        termine = [{"id": "t1", "kalender": "privat", "titel": GEHEIM, "start": "2026-12-08T14:30:00", "ende": "2026-12-08T15:30:00", "vertraulich": True}]
        d = testdaten(essen=essen(), ausnahmen=[krank("ben")], kalender=kalender, termine=termine)
        tablet = ansicht.feed(d, JETZT, FRIST, FAMILIE)
        self.assertNotIn(GEHEIM, json.dumps(tablet, ensure_ascii=False))
        offen = {rolle: next(h for t in ansicht.feed(d, JETZT, FRIST, rolle, person) for h in t["hinweise"] if h["art"] == regeln.ABHOLUNG_OFFEN)
                 for rolle, person in ((ELTERN, "mama"), (FAMILIE, None))}
        self.assertEqual(offen[ELTERN]["quelle"]["name"], "Mama privat")
        self.assertNotIn("quelle", offen[FAMILIE])


class Api(EssenNeu):
    def feed(self, datum=None, keks="eltern"):
        datum = datum or self.zustand.jetzt().date()
        status, antwort = self.api("GET", f"/api/tag?datum={datum.isoformat()}", keks=keks)
        self.assertEqual(status, 200)
        return antwort.get("feed")

    def test_nur_beim_heutigen_tag(self):
        self.assertEqual(len(self.feed()), 8)
        self.assertIsNone(self.feed(self.zustand.jetzt().date() + timedelta(days=1)))

    def test_ungeklaerter_auftrag_ist_stand_unbekannt_ohne_aktion(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))
        tag = next(t for t in self.feed() if t["datum"] == FREITAG.isoformat())
        je_kind = {h["kind"]: h for h in tag["hinweise"]}
        self.assertEqual(je_kind["anna"]["text"], "Mittagessen prüfen")
        self.assertNotIn("essen", je_kind["anna"])
        self.assertEqual(je_kind["ben"]["essen"]["aktion"], "bestellen")


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class Oberflaeche(EssenNeu):
    # Browser und Anmeldung wie bei der Essen-Ansicht (über das Modul, sonst liefen deren Tests hier ein zweites Mal).
    setUpClass = test_essen_neu.OberflaecheEssenNeu.__dict__["setUpClass"]
    tearDownClass = test_essen_neu.OberflaecheEssenNeu.__dict__["tearDownClass"]
    seite = test_essen_neu.OberflaecheEssenNeu.seite
    browser_anmelden = test_essen_neu.OberflaecheEssenNeu.browser_anmelden

    def setUp(self):
        super().setUp()
        # Alles bestellt; Anna ist am Freitag krank.
        self.anbieter.bestellt = {(kind, MONTAG + timedelta(days=i)) for kind in ("anna", "ben") for i in range(-7, 12)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        self.ausnahme(art="krank", kind="anna", datum=FREITAG.isoformat())

    def zeile(self, seite, text):
        return seite.locator(".hinweis-feed .hinweis", has_text=text)

    def test_abbestellen_am_hinweis_und_danach_ist_er_weg(self):
        for groesse, rolle in ((HANDY, test_api.ELTERN), (TABLET, test_api.FAMILIE), (PC, test_api.ELTERN)):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, rolle)
                zeile = self.zeile(seite, "Anna · Essen noch bestellt")
                zeile.wait_for()
                self.assertEqual(zeile.count(), 1)
                self.assertEqual(seite.locator("#inhalt .hinweis", has_text="Essen noch bestellt").count(), 1)  # nirgends doppelt
                self.assertLessEqual(seite.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
                self.assertGreaterEqual(zeile.locator("summary").bounding_box()["height"], 44)
                if not zeile.locator("details").evaluate("d => d.open"):
                    zeile.locator("summary").press("Enter")
                zeile.get_by_text("MensaMax", exact=False).last.wait_for()
                zeile.get_by_role("button", name="Essen für Anna abbestellen", exact=False).wait_for()
        self.assertEqual(self.anbieter.gesendet, [])  # Ansehen und Aufklappen bestellt nichts ab
        zeile.get_by_role("button", name="Essen für Anna abbestellen", exact=False).click()
        dialog = seite.locator("#essen-dialog")
        dialog.get_by_role("button", name="Abbestellen", exact=True).click()
        zeile.wait_for(state="detached")
        self.assertEqual(len(self.anbieter.gesendet), 1)
        self.assertNotIn(("anna", FREITAG), self.anbieter.bestellt)

    def test_nach_fristende_kein_knopf(self):
        self.zustand.einstellungen = replace(self.zustand.einstellungen, abbestellen_tage_vorher=7, abbestellen_bis=time(8, 0))
        seite = self.seite(HANDY)
        zeile = self.zeile(seite, "Anna · Essen noch bestellt")
        if not zeile.locator("details").evaluate("d => d.open"):
            zeile.locator("summary").click()
        zeile.get_by_text("frist abgelaufen", exact=False).wait_for()
        self.assertEqual(zeile.get_by_role("button", name="abbestellen", exact=False).count(), 0)

    def test_laufender_auftrag_heisst_nicht_bestellstand_unbekannt(self):
        # Review PR #89, Runde 1: Heute zeigte „Bestellstand unbekannt“, Tag und Woche dagegen „Essen wird abbestellt“.
        with self.zustand.auftrag_laufend("anzeige-0001", [("anna", FREITAG)], "abbestellen"), \
                self.zustand.auftrag_laufend("anzeige-0002", [("ben", FREITAG)]):
            seite = self.seite(HANDY)
            self.zeile(seite, "Anna · Essen wird abbestellt").wait_for()
            self.zeile(seite, "Ben · Essen wird bestellt").wait_for()
            self.assertEqual(self.zeile(seite, "Bestellstand unbekannt").count(), 0)
            # Review PR #89, Runde 2: Auch der Datenstand meldet dafür keine Störung.
            ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
            mensamax = seite.locator("#stand-liste").get_by_text("2× in Arbeit", exact=False)
            mensamax.wait_for(state="attached")
            self.assertIn("aktuell, 2× in Arbeit", mensamax.text_content())
            self.assertNotIn("ohne Stand", seite.locator("#stand-liste").text_content())
            # Review PR #89, Runde 3: Auch Liste, Essensfenster und „Tag bearbeiten“ nennen den laufenden Auftrag nicht „zu klären“
            # (am Freitag ist außerdem nichts offen).
            ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
            seite.locator("#inhalt").get_by_role("button", name="Anna, ", exact=False).first.click()
            fenster = seite.locator("#essen-dialog")
            fenster.get_by_text("Wird abbestellt", exact=False).first.wait_for()
            self.assertNotIn("klären", fenster.inner_text())
            seite.keyboard.press("Escape")
            seite.get_by_role("button", name="Tag bearbeiten").first.click()
            fenster = seite.locator("#tag-dialog")
            fenster.locator(".essen-zeilen > li", has_text="Wird abbestellt").wait_for()  # nur noch einmal, unter „Mittagessen“
            self.assertNotIn("zu klären", fenster.inner_text().lower())
            seite.keyboard.press("Escape")
            self.assertEqual(seite.locator('#inhalt [aria-label="Zu klären"]').count(), 0)

            def kalender_aktuell(route):  # der Kalender der Testdaten ist veraltet und wäre selbst „unklar“
                antwort = route.fetch()
                daten = antwort.json()
                for tag in daten["tage"]:
                    for k in tag["kalender"]:
                        k["stand"] = "aktuell"
                route.fulfill(response=antwort, json=daten)
            seite.route("**/api/woche*", kalender_aktuell)
            for groesse in (PC, HANDY):
                seite.set_viewport_size({"width": groesse[0], "height": groesse[1]})
                ansicht_oeffnen(seite, "#/")
                ansicht_oeffnen(seite, f"#/woche/{FREITAG}")
                seite.locator("#inhalt").get_by_role("list", name="Tage der Woche").wait_for()
                text = seite.locator("#inhalt").inner_text()
                for falsch in ("unklar", "geregelt", "zu klären"):
                    self.assertNotIn(falsch, text.lower())
            seite.unroute("**/api/woche*")
            ansicht_oeffnen(seite, "#/")
            self.zeile(seite, "Anna · Essen wird abbestellt").wait_for()
            seite.clock.set_fixed_time(self.zustand.jetzt())
            seite.context.set_offline(True)  # ohne Verbindung ist auch das nicht mehr bekannt
            seite.evaluate("window.dispatchEvent(new Event('offline'))")
            self.zeile(seite, "Bestellstand unbekannt").first.wait_for()
            self.assertEqual(self.zeile(seite, "Essen wird").count(), 0)

    def test_offline_wird_daraus_bestellstand_unbekannt(self):
        seite = self.seite(HANDY)
        self.zeile(seite, "Essen noch bestellt").wait_for()
        seite.clock.set_fixed_time(self.zustand.jetzt())  # der gespeicherte Stand gilt nur am selben Tag als „Heute“
        seite.context.set_offline(True)
        seite.evaluate("window.dispatchEvent(new Event('offline'))")
        zeile = self.zeile(seite, "Anna · Bestellstand unbekannt")
        zeile.wait_for()
        self.assertEqual(self.zeile(seite, "Essen noch bestellt").count(), 0)
        self.assertEqual(zeile.get_by_role("button", name="abbestellen", exact=False).count(), 0)

    def test_offline_gilt_auch_fuer_vergangene_tage(self):
        gestern = self.zustand.jetzt().date() - timedelta(days=1)
        self.ausnahme(art="krank", kind="anna", datum=gestern.isoformat())
        seite = self.seite(PC)
        ansicht_oeffnen(seite, f"#/tag/{gestern}")
        hinweise = seite.locator("#inhalt .hinweis")
        hinweise.filter(has_text="das Mittagessen war aber bestellt").wait_for()
        seite.clock.set_fixed_time(self.zustand.jetzt())
        seite.context.set_offline(True)
        seite.evaluate("window.dispatchEvent(new Event('offline'))")
        hinweise.filter(has_text="Anna · Mittagessen prüfen").filter(has_text="Stand unbekannt").wait_for()
        self.assertEqual(seite.locator("#inhalt").get_by_text("war aber bestellt", exact=False).count(), 0)

    def test_punkte_von_morgen_stehen_auch_bei_zwei_hinweisen_von_heute_da(self):
        heute = self.zustand.jetzt().date()
        self.anbieter.bestellt -= {("ben", heute), ("ben", heute + timedelta(days=1))}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=10))
        self.ausnahme(art="krank", kind="anna", datum=heute.isoformat())
        seite = self.seite(PC)
        self.zeile(seite, "Heute · Ben · Essen fehlt").wait_for()
        self.assertEqual(seite.locator(".hinweis-feed .hinweis", has_text="Heute · ").count(), 2)
        self.assertTrue(self.zeile(seite, "Morgen · Ben · Essen fehlt").is_visible())

    def test_weitere_und_aufgeklappte_zeilen_bleiben_nach_dem_auffrischen(self):
        for tag in (MONTAG, DIENSTAG, MONTAG + timedelta(days=2)):
            self.ausnahme(art="krank", kind="ben", datum=tag.isoformat())
        seite = self.seite(HANDY)
        zeilen = seite.locator(".hinweis-feed .hinweis")
        zeilen.first.wait_for()
        gesamt, sichtbar = zeilen.count(), seite.locator(".hinweis-feed .hinweis:visible").count()
        self.assertGreater(gesamt, sichtbar)
        seite.get_by_role("button", name=f"{gesamt - sichtbar} weitere Hinweise anzeigen").click()
        self.assertEqual(seite.locator(".hinweis-feed .hinweis:visible").count(), gesamt)
        letzte = zeilen.last
        letzte.locator("summary").click()
        seite.evaluate("document.querySelector('.hinweis-feed').dataset.alt = '1'")
        seite.evaluate("window.dispatchEvent(new Event('online'))")
        seite.wait_for_function("() => { const f = document.querySelector('.hinweis-feed'); return f && !f.dataset.alt; }")
        self.assertEqual(seite.locator(".hinweis-feed .hinweis:visible").count(), gesamt)
        # In einem Schritt lesen: Zeichnet die Seite gerade noch einmal, hielte ein vorher gesuchtes Element die ersetzte Zeile fest.
        self.assertEqual(seite.evaluate("""() => { const d = [...document.querySelectorAll('.hinweis-feed .hinweis')].at(-1).querySelector('details');
            return [d.open, d.querySelector('summary') === document.activeElement]; }"""), [True, True])

    def test_anderer_tag_zeigt_seine_punkte_wie_bisher(self):
        seite = self.seite(PC)
        ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
        self.assertEqual(seite.locator(".hinweis-feed").count(), 0)
        seite.locator("#inhalt .hinweis", has_text="Anna · Essen noch bestellt").get_by_role("button", name="Essen für Anna abbestellen", exact=False).wait_for()

    def test_tag_bearbeiten_nennt_essen_und_aktion_je_kind_nur_einmal(self):
        self.anbieter.bestellt.discard(("ben", FREITAG))
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=10))  # Anna krank und bestellt, Bens Essen fehlt
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
        seite.get_by_role("button", name="Tag bearbeiten").first.click()
        dialog = seite.locator("#tag-dialog")
        for name, text, aktion in (("Anna", "Essen noch bestellt", "abbestellen"), ("Ben", "Essen fehlt", "bestellen")):
            with self.subTest(name=name):
                zeile = dialog.locator(".essen-zeilen > li", has_text=f"{name}: ")
                self.assertIn(text, zeile.inner_text())
                self.assertEqual(zeile.get_by_role("button", name=aktion.capitalize(), exact=True).count(), 1)
                self.assertEqual(dialog.locator(".hinweis", has_text=text).count(), 0)  # nicht noch einmal unter „Hinweise“
        dialog.locator(".essen-zeilen > li", has_text="Anna: ").get_by_role("button", name="Abbestellen", exact=True).click()
        dialog.locator('.einzel-bestaetigung[data-kind="anna"]').get_by_role("button").first.wait_for()
        self.assertEqual(seite.locator("dialog[open]").count(), 1)  # Vorschau im selben Fenster, kein zweites darüber
        self.assertEqual(self.anbieter.gesendet, [])

    def test_tag_bearbeiten_nennt_fristende_und_ausgabe_beim_essen(self):
        heute = self.zustand.jetzt().date()
        self.ausnahme(art="krank", kind="anna", datum=heute.isoformat())
        ohne_frist = self.zustand.einstellungen
        for datum, einst, uhr, text in (
                (FREITAG, replace(ohne_frist, abbestellen_tage_vorher=7, abbestellen_bis=time(8, 0)), None, "frist abgelaufen"),
                (heute, ohne_frist, time(13, 0), "vielleicht schon ausgegeben")):
            with self.subTest(text=text):
                self.zustand.einstellungen = einst
                if uhr:
                    self.zustand.jetzt_fest = self.zustand.jetzt().replace(hour=uhr.hour, minute=uhr.minute)
                    self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=10))
                seite = self.seite(HANDY)
                ansicht_oeffnen(seite, f"#/tag/{datum}")
                seite.get_by_role("button", name="Tag bearbeiten").first.click()
                dialog = seite.locator("#tag-dialog")
                # Der Grund steht einmal beim Mittagessen; Abbestellen bleibt dort möglich, mit Warnung in der Vorschau.
                zeile = dialog.locator(".essen-zeilen > li", has_text="Anna: Bestellt")
                zeile.get_by_text(text).wait_for()
                self.assertEqual(dialog.locator(".hinweis", has_text=text).count(), 0)
                self.assertTrue(zeile.get_by_role("button", name="Abbestellen").is_visible())


if __name__ == "__main__":
    unittest.main()
