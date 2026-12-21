# Herkunft: homebase tests/test_quellen.py @ 2ca6e3ee793137429952205a2c327dfe13b606ef: Klassen MensaMaxAuswertung, LokalesPortal, LesebetriebImBrowser (ohne Test der Oberfläche)
# Angepasst für LunchLoop: Importe, gemeinsame Hilfen in tests/hilfen.py, Menüzeile über Portal.menue; Woche ohne Ausgabe mit mehreren Menüzeilen.
"""Auswertung der Mensahaus-Wochenseite (erfundene Seitenauszüge und erfundene lokale Seiten im Browser, nie das echte Portal)."""

import unittest
from datetime import date, timedelta

from .app import mensamax, regeln, seitencheck

from .hilfen import MO, PFLICHT, browser_starten, sync_playwright, woche, woche_geschlossen, zelle


class MensaMaxAuswertung(unittest.TestCase):
    def test_status_je_tag(self):
        snap = woche(
            zelle(MO, 1, klassen=("speiseplan-menue", "tdselected")),
            zelle(MO + timedelta(1), 2),
            zelle(MO + timedelta(2), 3, klassen=("speiseplan-menue", "tddisabled")),
            zelle(MO + timedelta(3), 4), zelle(MO + timedelta(3), 5, kategorie="Frühstück", klassen=("speiseplan-menue", "tdselected")),
            zelle(MO + timedelta(4), 6, klassen=("speiseplan-menue", "neu-unbekannt")))
        ergebnis = mensamax.woche_auswerten(snap, MO)
        status = [t["status"] for t in ergebnis["tage"]]
        self.assertEqual(status, [regeln.BESTELLT, regeln.NICHT_BESTELLT, regeln.NICHT_BESTELLT, None, None,
                                  regeln.KEIN_ANGEBOT, regeln.KEIN_ANGEBOT])
        self.assertEqual(ergebnis["guthaben_cent"], 2350)
        self.assertEqual(ergebnis["tage"][0]["gericht"], "Nudeln")
        self.assertEqual(ergebnis["tage"][0]["preis_cent"], 380)
        self.assertIn("Anderes Menü", ergebnis["tage"][3]["hinweis"])

    def test_menues_je_tag_angebote_und_bestelltes_menue(self):
        vegi, allergie = "Vegetarische Alternative", "Allergikeressen"
        snap = woche(
            zelle(MO, 1), zelle(MO, 2, kategorie=vegi, text=("Gemüsebratling",), preis="3,60 €"),
            zelle(MO + timedelta(1), 3, kategorie=allergie, text=("Seelachs",), preis="4,20 €", klassen=("speiseplan-menue", "tdselected")),
            zelle(MO + timedelta(1), 4))
        tage = mensamax.woche_auswerten(snap, MO)["tage"]
        montag, dienstag = tage[0], tage[1]
        self.assertEqual((montag["status"], montag["bestellt_menue"]), (regeln.NICHT_BESTELLT, None))
        self.assertEqual(montag["angebote"], [{"menue": "Tagesessen Kita", "gericht": "Nudeln", "preis_cent": 380, "stand": regeln.NICHT_BESTELLT},
                                              {"menue": vegi, "gericht": "Gemüsebratling", "preis_cent": 360, "stand": regeln.NICHT_BESTELLT}])
        # Ein anderes Mittagsmenü ist bestellt: der Tag gilt als bestellt, Gericht und Preis sind die des bestellten Menüs.
        self.assertEqual((dienstag["status"], dienstag["bestellt_menue"], dienstag["gericht"], dienstag["preis_cent"]),
                         (regeln.BESTELLT, allergie, "Seelachs", 420))
        # Auch mit einem anderen Standardmenü des Kindes zeigt sich derselbe Stand.
        vegi_sicht = mensamax.woche_auswerten(snap, MO, vegi)["tage"]
        self.assertEqual((vegi_sicht[0]["status"], vegi_sicht[0]["gericht"], vegi_sicht[1]["status"]), (regeln.NICHT_BESTELLT, "Gemüsebratling", regeln.BESTELLT))

    def test_mehrere_oder_unklare_ausgewaehlte_menues_bleiben_unbekannt(self):
        ausgewaehlt = ("speiseplan-menue", "tdselected")
        zwei = woche(zelle(MO, 1, klassen=ausgewaehlt), zelle(MO, 2, kategorie="Allergikeressen", klassen=ausgewaehlt))
        ohne_name = woche(zelle(MO, 1), zelle(MO, 2, kategorie="", klassen=ausgewaehlt))
        fremd = woche(zelle(MO, 1), zelle(MO, 2, kategorie="Frühstück", klassen=ausgewaehlt))
        for snap in (zwei, ohne_name, fremd):
            tag = mensamax.woche_auswerten(snap, MO)["tage"][0]
            self.assertIsNone(tag["status"])
            self.assertIsNone(tag["bestellt_menue"])
        # Das Frühstück ist kein Mittagsmenü und fehlt in den Angeboten.
        self.assertEqual([a["menue"] for a in mensamax.woche_auswerten(fremd, MO)["tage"][0]["angebote"]], ["Tagesessen Kita"])

    def test_geaenderte_seite_ist_unbekannt_nie_kein_angebot(self):
        for snap, text in [
            (woche(), "Keine Menüzellen"),  # L15: umbenannte oder leere Speiseplan-Tabelle
            (woche(zelle(MO, 1, kategorie="Mittag neu")), "Menüzeile"),
            (woche(zelle(MO, 1), marker="anders"), "Bestellmarkierung"),
            ({"items": "kaputt"}, "nicht lesbar"),
        ]:
            with self.subTest(text=text), self.assertRaisesRegex(mensamax.MensaMaxFehler, text):
                mensamax.woche_auswerten(snap, MO)

    def test_woche_ohne_ausgabe_ist_kein_angebot(self):
        # Bens Meldung 12/2026: Betriebsferien zeigt MensaMax mit "Keine Ausgabe" statt Menüzellen.
        ergebnis = mensamax.woche_auswerten(woche_geschlossen(MO), MO)
        self.assertEqual([t["status"] for t in ergebnis["tage"]], [regeln.KEIN_ANGEBOT] * 7)
        self.assertEqual([t["datum"] for t in ergebnis["tage"]], [MO + timedelta(i) for i in range(7)])
        self.assertEqual(ergebnis["tage"][0]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        self.assertEqual(ergebnis["guthaben_cent"], 2350)
        self.assertEqual({t["status"] for t in mensamax.woche_auswerten(woche_geschlossen(MO, tage=7), MO)["tage"]},
                         {regeln.KEIN_ANGEBOT})  # mit Wochenende
        # Review PR #32: Gründe je Tag; ohne Grund nur der Kurztext; das Wochenende nur bei gleichem Grund mit Grund.
        gemischt = woche_geschlossen(MO)
        gemischt["koepfe"][1]["geschlossen"] = [{"text": "Keine Ausgabe Inventur", "zeile": 0}]
        gemischt["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 0}]
        tage = mensamax.woche_auswerten(gemischt, MO)["tage"]
        self.assertEqual({t["status"] for t in tage}, {regeln.KEIN_ANGEBOT})
        self.assertEqual([t["hinweis"] for t in tage], ["Keine Ausgabe (Weihnachts-Betriebsferien)", "Keine Ausgabe (Inventur)",
                                                        "Keine Ausgabe", "Keine Ausgabe (Weihnachts-Betriebsferien)",
                                                        "Keine Ausgabe (Weihnachts-Betriebsferien)", "Keine Ausgabe", "Keine Ausgabe"])
        self.assertEqual([t["hinweis"] for t in mensamax.woche_auswerten(woche_geschlossen(MO, grund=""), MO)["tage"]],
                         ["Keine Ausgabe"] * 7)
        self.assertEqual(mensamax.woche_auswerten(woche_geschlossen(MO), MO)["tage"][6]["hinweis"],
                         "Keine Ausgabe (Weihnachts-Betriebsferien)")

    def test_woche_ohne_ausgabe_mit_mehreren_menuezeilen(self):
        # Bens Meldung 16.12.2026: In den Weihnachtsferien steht "Keine Ausgabe" je Tag in jeder Menüzeile (Kita und Tagesessen).
        # Das ist kein Seitenwechsel: die Meldung der Kita-Zeile zählt, die der anderen Zeile wird nicht gewertet.
        snap = woche_geschlossen(MO)
        for kopf in snap["koepfe"]:
            kopf["geschlossen"] = [{"text": "Keine Ausgabe Weihnachts-Betriebsferien", "zeile": 0},
                                   {"text": "Keine Ausgabe Weihnachts-Betriebsferien", "zeile": 1}]
        tage = mensamax.woche_auswerten(snap, MO)["tage"]
        self.assertEqual({t["status"] for t in tage}, {regeln.KEIN_ANGEBOT})
        self.assertEqual(tage[0]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        # Reihenfolge egal; der Grund kommt aus der Kita-Zeile.
        snap["koepfe"][1]["geschlossen"] = [{"text": "Keine Ausgabe Inventur Frühstück", "zeile": 1},
                                            {"text": "Keine Ausgabe Inventur", "zeile": 0}]
        self.assertEqual(mensamax.woche_auswerten(snap, MO)["tage"][1]["hinweis"], "Keine Ausgabe (Inventur)")

    def test_woche_ohne_ausgabe_nur_bei_eindeutiger_seite(self):
        # Fehlt einem Tag seine Meldung, steht eine Meldung ohne Tag, liegt ein Kopf außerhalb der Woche oder fehlt ein Werktag,
        # bleibt die Woche "Seitenaufbau unbekannt" (L15) – nie "kein Angebot". Review PR #32: Zuordnung je Tag, nicht nur Anzahl.
        ein_tag_ohne = woche_geschlossen(MO)
        ein_tag_ohne["koepfe"][4]["geschlossen"] = []
        fremder_kopf = woche_geschlossen(MO)
        fremder_kopf["koepfe"][4]["text"] = "Fr, 11.12.2026"
        doppelter_kopf = woche_geschlossen(MO)
        doppelter_kopf["koepfe"][4]["text"] = doppelter_kopf["koepfe"][3]["text"]
        unlesbar = woche_geschlossen(MO)
        unlesbar["koepfe"][0]["text"] = "Montag"
        andere_zeile = woche_geschlossen(MO)
        andere_zeile["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 1}]
        ohne_zeile = woche_geschlossen(MO)
        ohne_zeile["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": None}]
        nur_andere_zeile_mit_fremder = woche_geschlossen(MO)
        nur_andere_zeile_mit_fremder["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 1}, {"text": "Keine Ausgabe", "zeile": 1}]
        zweite_ohne_zeile = woche_geschlossen(MO)
        zweite_ohne_zeile["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 0}, {"text": "Keine Ausgabe", "zeile": None}]
        zeile_ausserhalb = woche_geschlossen(MO)
        zeile_ausserhalb["koepfe"][2]["geschlossen"] = [{"text": "Keine Ausgabe", "zeile": 0}, {"text": "Keine Ausgabe", "zeile": 5}]
        alte_form = woche_geschlossen(MO)
        alte_form["koepfe"][2]["geschlossen"] = ["Keine Ausgabe"]
        for name, snap in [("ein Tag ohne Meldung", ein_tag_ohne),
                           ("vier Meldungen und eine fremde", {**ein_tag_ohne, "fremd": 1}),
                           ("zwei Meldungen unter einem Kopf", woche_geschlossen(MO, je_kopf=2)),
                           ("Meldung ohne Tag", woche_geschlossen(MO, fremd=1)),
                           ("nur Montag", woche_geschlossen(MO, tage=1)),
                           ("andere Menüzeile", andere_zeile), ("ohne Menüzeile", ohne_zeile), ("Text statt Meldung", alte_form),
                           ("zwei Meldungen nur in anderer Zeile", nur_andere_zeile_mit_fremder),
                           ("zweite Meldung ohne Zeile", zweite_ohne_zeile), ("zweite Meldung in unbekannter Zeile", zeile_ausserhalb),
                           # Review PR #32: Die Kita-Zeile muss sichtbar beschriftet (None = unsichtbar) und eindeutig sein.
                           ("Kita-Zeile unsichtbar", {**woche_geschlossen(MO), "zeilen": [None, "Frühstück"]}),
                           ("Kita-Zeile doppelt", {**woche_geschlossen(MO), "zeilen": [mensamax.MENUE, mensamax.MENUE]}),
                           ("Zeilen fehlen", {k: v for k, v in woche_geschlossen(MO).items() if k != "zeilen"}),
                           ("Zeile als Wahrheitswert", {**woche_geschlossen(MO), "zeilen": ["Frühstück", mensamax.MENUE],
                                                        "koepfe": [{**k, "geschlossen": [{"text": "Keine Ausgabe", "zeile": True}]}
                                                                   for k in woche_geschlossen(MO)["koepfe"]]}),
                           ("Kopf außerhalb", fremder_kopf), ("Kopf doppelt", doppelter_kopf), ("Kopf unlesbar", unlesbar),
                           ("keine Köpfe", {**woche_geschlossen(MO), "koepfe": []}),
                           ("kaputte Werte", {**woche_geschlossen(MO), "koepfe": ["Mo, 30.11.2026"]}),
                           ("fremd fehlt", {k: v for k, v in woche_geschlossen(MO).items() if k != "fremd"}),
                           ("ohne Felder", woche())]:
            with self.subTest(name), self.assertRaisesRegex(mensamax.MensaMaxFehler, "Keine Menüzellen"):
                mensamax.woche_auswerten(snap, MO)
        # Mit Menüzellen gilt die bisherige Auswertung je Tag; "Keine Ausgabe" an einzelnen Tagen ändert daran nichts.
        teilweise = {**woche(zelle(MO, 1, klassen=("speiseplan-menue", "tdselected"))), "koepfe": [], "fremd": 3}
        self.assertEqual(mensamax.woche_auswerten(teilweise, MO)["tage"][0]["status"], regeln.BESTELLT)

    def test_doppelte_menues_sind_unbekannt(self):
        ergebnis = mensamax.woche_auswerten(woche(zelle(MO, 1), zelle(MO, 2)), MO)
        self.assertIsNone(ergebnis["tage"][0]["status"])

    def test_menuezelle_ohne_zeile_ist_unbekannt(self):
        # Codex-Review PR #7: Fehlt die Zeilenbeschriftung einer Zelle, darf der Tag nie "Kein Angebot" zeigen.
        for kategorie in (None, ""):
            with self.subTest(kategorie=kategorie):
                snap = woche(zelle(MO, 1), zelle(MO + timedelta(1), 2, kategorie=kategorie),
                             zelle(MO + timedelta(2), 3, kategorie=kategorie, klassen=("speiseplan-menue", "tdselected")),
                             zelle(MO + timedelta(3), 4), zelle(MO + timedelta(3), 5, kategorie=kategorie))
                tage = mensamax.woche_auswerten(snap, MO)["tage"]
                self.assertEqual(tage[0]["status"], regeln.NICHT_BESTELLT)
                for i in (1, 2, 3):
                    self.assertIsNone(tage[i]["status"], i)
                    self.assertIn("Menüzeile", tage[i]["hinweis"])
                self.assertEqual(tage[4]["status"], regeln.KEIN_ANGEBOT)
        # Ein erkanntes, bestelltes Kita-Menü bleibt bestellt, auch neben einer Zelle ohne Zeile.
        bestellt = woche(zelle(MO, 1, klassen=("speiseplan-menue", "tdselected")), zelle(MO, 2, kategorie=None))
        self.assertEqual(mensamax.woche_auswerten(bestellt, MO)["tage"][0]["status"], regeln.BESTELLT)
        # Wiederholte Auswertung liefert dasselbe.
        self.assertEqual(mensamax.woche_auswerten(bestellt, MO), mensamax.woche_auswerten(bestellt, MO))

    def test_unplausibler_preis_macht_nur_den_tag_unbekannt(self):
        # Codex-Review PR #7: 120,00 € wurde gespeichert und blockierte danach alle Datenansichten.
        snap = woche(zelle(MO, 1, klassen=("speiseplan-menue", "tdselected"), preis="120,00 €"),
                     zelle(MO + timedelta(1), 2, preis="-3,80 €"), zelle(MO + timedelta(2), 3))
        for _ in range(2):
            tage = mensamax.woche_auswerten(snap, MO)["tage"]
            for i in (0, 1):
                self.assertIsNone(tage[i]["status"])
                self.assertIsNone(tage[i]["preis_cent"])
                self.assertIn("Preis", tage[i]["hinweis"])
            self.assertEqual((tage[2]["status"], tage[2]["preis_cent"]), (regeln.NICHT_BESTELLT, 380))

    def test_nicht_lesbarer_preis_betrifft_nur_diesen_tag(self):
        # Codex-Review PR #7 (8451a43): kein ValueError für die ganze Woche, kein "Browser nicht startbar".
        for preis in ("1..2,00 €", ".,50 €", "1.2.3,00 €"):
            with self.subTest(preis=preis):
                with self.assertRaises(ValueError):
                    mensamax.cents(preis)
                w = mensamax.woche_auswerten(woche(zelle(MO, 1, preis=preis, klassen=("speiseplan-menue", "tdselected")),
                                                   zelle(MO + timedelta(1), 2, klassen=("speiseplan-menue", "tdselected")),
                                                   konto=f"Kontostand: {preis}"), MO)
                self.assertIsNone(w["tage"][0]["status"])
                self.assertIn("nicht plausibel", w["tage"][0]["hinweis"])
                self.assertEqual(w["tage"][1]["status"], regeln.BESTELLT)  # anderer Tag bleibt gelesen
                self.assertIsNone(w["guthaben_cent"])  # Guthaben unbekannt statt Fehler

    def test_cents(self):
        self.assertEqual(mensamax.cents("Guthaben 1.234,50 €"), 123450)
        self.assertEqual(mensamax.cents("-3,80 €"), -380)
        self.assertIsNone(mensamax.cents("kein Betrag"))


class LokalesPortal(mensamax.Portal):
    """Überspringt die Anmeldung; die Wochenseite ist eine erfundene lokale Seite."""

    def __init__(self, page, menue: str = mensamax.MENUE):
        self.page = self.frame = page
        self.menue = menue


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class LesebetriebImBrowser(unittest.TestCase):
    SEITE = """
        <span id="lblWoche">30.11.2026 - 06.12.2026</span>
        <span class="tdselected"></span><span>= bereits bestellt</span>
        <span id="lblKontostand">Guthaben 40,00 €</span>
        <table>
          <tr><td class="menueCell">Tagesessen Kita</td>
            <td id="td20261130_1" class="{klasse} tdSelected"><ul><li>Reis<sup class="zusatzstoffe">1</sup></li></ul>
              <span class="menue-preis">4,00 €</span><table><tr><td title="Stornieren">●</td></tr></table></td>
            <td id="td20261201_2" class="{klasse}"><ul><li>Suppe</li></ul><span class="menue-preis">3,50 €</span>
              <table><tr><td title="Bestellen">●</td></tr></table></td>
          </tr>
        </table>"""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cls.browser = browser_starten(cls.pw)
        except BaseException:
            cls.pw.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def lesen(self, klasse):
        seite = self.browser.new_page()
        self.addCleanup(seite.close)
        seite.set_content(self.SEITE.format(klasse=klasse))
        return LokalesPortal(seite).woche_lesen(MO)

    def test_liest_bestellt_und_nicht_bestellt(self):
        ergebnis = self.lesen("speiseplan-menue")
        self.assertEqual([t["status"] for t in ergebnis["tage"][:3]], [regeln.BESTELLT, regeln.NICHT_BESTELLT, regeln.KEIN_ANGEBOT])
        self.assertEqual(ergebnis["tage"][0]["gericht"], "Reis")  # Zusatzstoffe entfernt
        self.assertEqual((ergebnis["tage"][0]["preis_cent"], ergebnis["guthaben_cent"]), (400, 4000))

    def geschlossene_seite(self, tage=5, zusatz="", feld='Keine Ausgabe<br><br>Weihnachts-Betriebsferien<br><img alt="">',
                           zeile="Tagesessen Kita", weitere_zeilen="", kopf="<th>{}</th>"):
        """Aufbau wie bei MensaMax (Bens Screenshot 12/2026): Tagesköpfe, je Tag "Keine Ausgabe", Grund und Bild, keine Menüzelle."""
        felder = "".join(f"<td>{feld}</td>" for _ in range(tage))
        koepfe = "".join(kopf.format(f"{t}, {MO + timedelta(i):%d.%m.%Y}") for i, t in enumerate("Mo Di Mi Do Fr".split()[:tage]))
        seite = self.browser.new_page()
        self.addCleanup(seite.close)
        seite.set_content(f"""
            <span id="lblWoche">30.11.2026 - 06.12.2026</span>
            <span class="tdselected"></span><span>= bereits bestellt</span>
            <span id="lblKontostand">Guthaben 40,00 €</span>
            <table><tr><th></th>{koepfe}</tr><tr><td class="menueCell">{zeile}</td>{felder}</tr>{weitere_zeilen}</table>{zusatz}""")
        return seite

    def test_liest_woche_ohne_ausgabe(self):
        seite = self.geschlossene_seite()
        ergebnis = LokalesPortal(seite).woche_lesen(MO)
        self.assertEqual({t["status"] for t in ergebnis["tage"]}, {regeln.KEIN_ANGEBOT})
        self.assertEqual(ergebnis["tage"][2]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        self.assertEqual(ergebnis["guthaben_cent"], 4000)
        # Review PR #32: Grund unter einer formatierten Überschrift gehört dazu.
        seite = self.geschlossene_seite(feld="<strong>Keine Ausgabe</strong><br>Weihnachts-Betriebsferien")
        self.assertEqual(LokalesPortal(seite).woche_lesen(MO)["tage"][0]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        # Bens Speiseplan 16.12.2026: zweite Menüzeile mit eigener "Keine Ausgabe"-Meldung je Tag.
        zweite = "<tr><td class=\"menueCell\">Tagesessen</td>" + "<td>Keine Ausgabe<br><br>Weihnachts-Betriebsferien</td>" * 5 + "</tr>"
        ergebnis = LokalesPortal(self.geschlossene_seite(weitere_zeilen=zweite)).woche_lesen(MO)
        self.assertEqual({t["status"] for t in ergebnis["tage"]}, {regeln.KEIN_ANGEBOT})
        self.assertEqual(ergebnis["tage"][4]["hinweis"], "Keine Ausgabe (Weihnachts-Betriebsferien)")
        # Ausgeblendete Meldungen zählen nicht (weder als Tag noch als fremd).
        seite = self.geschlossene_seite(zusatz='<div style="display:none">Keine Ausgabe</div>')
        self.assertEqual({t["status"] for t in LokalesPortal(seite).woche_lesen(MO)["tage"]}, {regeln.KEIN_ANGEBOT})
        # Review PR #32: Ein formatiertes Datum in einer breiten Kopfzelle zählt mit der ganzen Zelle.
        # Review PR #32: Grund direkt hinter einer Überschrift als Block
        seite = self.geschlossene_seite(feld="<div>Keine Ausgabe</div>Inventur")
        self.assertEqual(LokalesPortal(seite).woche_lesen(MO)["tage"][0]["hinweis"], "Keine Ausgabe (Inventur)")
        # Datum mit Inline-Formatierung im Kopf
        seite = self.geschlossene_seite(kopf='<th>{}</th>'.replace("{}", "<b>{}</b>"))
        self.assertEqual({t["status"] for t in LokalesPortal(seite).woche_lesen(MO)["tage"]}, {regeln.KEIN_ANGEBOT})
        seite = self.geschlossene_seite(kopf='<th style="width:220px;text-align:left"><span>{}</span></th>',
                                        feld='<div style="text-align:center">Keine Ausgabe<br>Weihnachts-Betriebsferien</div>')
        self.assertEqual({t["status"] for t in LokalesPortal(seite).woche_lesen(MO)["tage"]}, {regeln.KEIN_ANGEBOT})

    def test_woche_ohne_standardmenue_zeigt_die_tagesalternativen(self):
        # Review PR #17: Die Standardzeile ist sichtbar beschriftet und zeigt an allen fünf Tagen „Keine Ausgabe“, eine andere Zeile
        # („Allergikeressen“) wird regulär angeboten: Das ist kein geänderter Seitenaufbau, die Alternativen bleiben sichtbar.
        def zelle_html(nr, tag, klasse="speiseplan-menue"):
            return (f'<td id="td{MO + timedelta(tag):%Y%m%d}_{nr + tag}" class="{klasse}"><table><tr><td title="Bestellen">Auswählen</td></tr>'
                    f'<tr><td><ul><li>Seelachs</li></ul></td></tr></table><span class="menue-preis">4,20 €</span></td>')

        allergie = "<tr><td class=\"menueCell\">Allergikeressen</td>" + "".join(zelle_html(11, i) for i in range(5)) + "</tr>"
        ergebnis = LokalesPortal(self.geschlossene_seite(weitere_zeilen=allergie)).woche_lesen(MO)
        montag = ergebnis["tage"][0]
        self.assertEqual((montag["status"], montag["hinweis"]), (regeln.KEIN_ANGEBOT, None))  # kein Tageshinweis: die Alternativen bleiben sichtbar
        self.assertEqual(montag["angebote"], [{"menue": "Allergikeressen", "gericht": "Seelachs", "preis_cent": 420, "stand": regeln.NICHT_BESTELLT}])
        self.assertEqual(seitencheck.wochenseite(LokalesPortal(self.geschlossene_seite(weitere_zeilen=allergie)).frame.locator("#lblWoche")
                                                 .evaluate(mensamax.SNAPSHOT_JS), mensamax.MENUE, True), [])
        # Eine tatsächlich fehlende Standardzeile oder ein Tag ohne ausdrückliche Meldung bleibt „Seitenaufbau unbekannt“.
        ohne_zeile = self.geschlossene_seite(zeile="Mittag neu", weitere_zeilen=allergie)
        ohne_freitag = self.geschlossene_seite(weitere_zeilen=allergie)
        ohne_freitag.locator("td", has_text="Keine Ausgabe").nth(4).evaluate("n => n.textContent = ''")
        for name, seite in [("Standardzeile fehlt", ohne_zeile), ("Freitag ohne Meldung", ohne_freitag)]:
            with self.subTest(name), self.assertRaises(mensamax.SeitenFehler):
                LokalesPortal(seite).woche_lesen(MO)
        # Auch mit Alternativen ersetzt eine unbekannte Markierung der Alternative den Stand nicht durch „nicht bestellt“.
        warnung = "<tr><td class=\"menueCell\">Allergikeressen</td>" + "".join(zelle_html(11, i, "speiseplan-menue tdWarnung") for i in range(5)) + "</tr>"
        angebot = LokalesPortal(self.geschlossene_seite(weitere_zeilen=warnung)).woche_lesen(MO)["tage"][0]["angebote"][0]
        self.assertIsNone(angebot["stand"])

    def test_woche_ohne_ausgabe_unklar_bleibt_unbekannt(self):
        # Review PR #32: Ein Tag ohne Meldung darf nicht durch einen Text außerhalb des Speiseplans "aufgefüllt" werden, ein
        # ausgeblendeter Text nicht als Meldung zählen und eine verkürzte Tabelle (nur Montag) nicht die ganze Woche schließen.
        def ohne_freitag(seite):
            seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate("n => n.textContent = ''")
            return seite

        def freitag_mit_gericht(seite):
            seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate(
                """n => n.innerHTML = '<span style="opacity:0">Keine Ausgabe</span><br>Reis'""")
            return seite

        def freitag_html(html):
            def anwenden(seite):
                seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate("(n, html) => n.innerHTML = html", html)
                return seite
            return anwenden

        def versteckt_am_freitag(stil):
            def anwenden(seite):
                seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate(
                    f"""n => n.innerHTML = '<span style="{stil}">Keine Ausgabe</span><br>Reis'""")
                return seite
            return anwenden

        def durchsichtiger_freitag(seite):
            seite.locator("td", has_text="Keine Ausgabe").nth(4).evaluate("n => n.style.opacity = '0'")
            return seite
        faelle = {
            "Text außerhalb": ohne_freitag(self.geschlossene_seite(zusatz="<p>Keine Ausgabe</p>")),
            "ausgeblendet": ohne_freitag(self.geschlossene_seite(zusatz='<p style="visibility:hidden">Keine Ausgabe</p>')),
            # Review PR #32: Eine durchsichtige Meldung (opacity:0) am Freitag zählt nicht.
            "durchsichtig": durchsichtiger_freitag(self.geschlossene_seite()),
            # Review PR #32: durchsichtige Überschrift in einer sichtbaren Freitagszelle mit Gericht.
            "durchsichtige Überschrift": freitag_mit_gericht(self.geschlossene_seite()),
            # Review PR #32: abgeschnitten, winzig oder in durchsichtiger Farbe am Freitag, daneben sichtbar ein Gericht.
            "abgeschnitten": versteckt_am_freitag("display:inline-block;clip-path:inset(50%)")(self.geschlossene_seite()),
            "alte Abschneidung": versteckt_am_freitag("position:absolute;clip:rect(0 0 0 0)")(self.geschlossene_seite()),
            "winzige Schrift": versteckt_am_freitag("font-size:1px")(self.geschlossene_seite()),
            "durchsichtige Farbe": versteckt_am_freitag("color:transparent")(self.geschlossene_seite()),
            "vom Container abgeschnitten": freitag_html(
                '<div style="height:0;overflow:hidden"><span style="display:block;height:18px">Keine Ausgabe</span></div>Reis')(
                self.geschlossene_seite()),
            # Review PR #32: Box sichtbar, ihr Text liegt aber unterhalb der eigenen abgeschnittenen Fläche.
            "Text unter der eigenen Box": freitag_html(
                '<div style="height:8px;line-height:50px;overflow:hidden">Keine Ausgabe</div>Reis')(self.geschlossene_seite()),
            "Rollbereich ohne Fläche": freitag_html(
                '<div style="height:0;overflow:auto"><span style="display:block;height:18px">Keine Ausgabe</span></div>Reis')(
                self.geschlossene_seite()),
            "Nullbreite": versteckt_am_freitag("display:inline-block;width:0;overflow:hidden")(self.geschlossene_seite()),
            "nur Montag": self.geschlossene_seite(tage=1),
            "Meldung ohne Tag": self.geschlossene_seite(zusatz="<p>Keine Ausgabe – Hinweis der Küche</p>"),
            # Review PR #32: unsichtbare Beschriftung der Kita-Zeile; zweite Kita-Zeile mit Gerichten in unbekannten Zellen.
            "Beschriftung durchsichtig": self.geschlossene_seite(zeile='<span style="opacity:0">Tagesessen Kita</span>'),
            "zweite Kita-Zeile": self.geschlossene_seite(weitere_zeilen=(
                '<tr><td class="menueCell">Tagesessen Kita</td>'
                + "".join(f'<td class="speiseplan-neu">Nudeln</td>' for i in range(5)) + "</tr>")),
            # Review PR #32: Meldungen einer anderen Menüzeile, die Kita-Zeile mit umbenannten Menüzellen.
            "andere Menüzeile": self.geschlossene_seite(zeile="Frühstück", weitere_zeilen=(
                '<tr><td class="menueCell">Tagesessen Kita</td>'
                + "".join(f'<td id="td{MO + timedelta(i):%Y%m%d}_{i + 1}" class="speiseplan-neu">Nudeln</td>' for i in range(5)) + "</tr>")),
        }
        for name, seite in faelle.items():
            with self.subTest(name), self.assertRaisesRegex(mensamax.MensaMaxFehler, "Keine Menüzellen"):
                LokalesPortal(seite).woche_lesen(MO)

    def test_umbenannte_menuezellen_ergeben_stand_unbekannt(self):
        with self.assertRaisesRegex(mensamax.MensaMaxFehler, "Keine Menüzellen"):
            self.lesen("speiseplan-menue-neu")


if __name__ == "__main__":
    unittest.main()
