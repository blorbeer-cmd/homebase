"""Essen-Ansicht für mehrere Tage und Wochen (homebase/static/essen-neu.js mit der gemeinsamen Bestelloberfläche).

Geprüft wird die Anbindung: Übersicht und Status je Rolle, Planhinweise ohne Gründe und die Bedienung im Browser. Die Bestelloberfläche
selbst prüft LunchLoop. Nur Simulator und erfundene Daten für zwei Kinder.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import struct
import threading
import unittest
import urllib.request
import zlib
from datetime import date, timedelta
from unittest.mock import patch

from homebase import abruf, server
from homebase.bestellkern import mensamax

from . import test_api
from .hilfen import ansicht_oeffnen, ausnahme_formular, ausnahme_kinder_waehlen, ausnahme_loeschen, ausnahme_tage_waehlen, HANDY_TIPP
from .test_bestellkern_server import UNGELESEN, KernServer
from .test_buchen import DIENSTAG, FREITAG, HANDY, MONTAG, PC, PFLICHT, browser_starten, sync_playwright
from .test_quellen import MO

TABLET = (820, 1180)
DONNERSTAG = date(2026, 12, 10)
GEHEIM = "Magen-Darm streng geheim"  # erfundener Krankheitsgrund: darf nie in der Bestellansicht stehen


class EssenNeu(KernServer):
    def uebersicht(self, wochen=4, von=MO, keks="eltern"):
        status, antwort = self.api("GET", f"/api/essen/uebersicht?von={von.isoformat()}&wochen={wochen}", keks=keks)
        self.assertEqual(status, 200, antwort)
        return antwort

    def tag(self, kind, datum, **angaben):
        kinder = {k["id"]: k for k in self.uebersicht(**angaben)["kinder"]}
        return next(t for t in kinder[kind]["tage"] if t["datum"] == datum.isoformat())

    def ausnahme(self, **ausnahme):
        self.zustand.speicher.ausnahme_anlegen(ausnahme, f"ausnahme-{len(self.zustand.speicher.daten()['ausnahmen'])}", self.zustand.jetzt())
        self.zustand.auffrischen()
        self.zustand.daten_neu_laden()


    def abrufen(self, zeit, wochen=None):
        """Wie der Zeitplan-Dienst (ohne wochen: laufende und nächste Woche) oder, mit Wochen, wie ein Abruf vor einem Neustart."""
        return abruf.mensamax_abrufen(self.zustand.speicher, None, self.ablage, zeit, None, wochen)

    def abrufstand(self):
        return self.api("GET", "/api/essen/status")[1]["abruf"]


class Abrufstand(EssenNeu):
    """Entscheidung des Nutzers vom 24.12.2026: Der Stand in Essen zählt auch die automatischen Abrufe."""

    def test_geplanter_abruf_zaehlt_und_bleibt_nach_neustart(self):
        self.assertEqual(self.abrufstand(), {"zustand": "leer"})
        self.abrufen(self.zustand.jetzt() - timedelta(hours=1))
        stand = self.abrufstand()
        self.assertEqual((stand["zustand"], stand["wochen"], stand["kurz"]), ("fertig", ["2026-11-30", "2026-12-07"], "Stand 06:00 (KW 49–50)"))
        self.assertEqual(stand["text"], "MensaMax um 06:00 Uhr abgerufen für 2 Wochen ab 30.11.2026 (Kinder: 2).")
        self.zustand.jetzt_fest = self.zustand.jetzt() + timedelta(days=1)  # am nächsten Tag steht das Datum dabei
        stand = self.abrufstand()
        self.assertEqual(stand["kurz"], "Stand 03.12., 06:00 (KW 49–50)")
        self.assertIn("am 03.12., 06:00 Uhr", stand["text"])

    def test_fehler_eines_kindes_ist_kein_stand(self):
        lesen = self.anbieter.lesen

        def ben_fehlt(*args, **kwargs):
            ergebnis = lesen(*args, **kwargs)
            ergebnis["ben"]["wochen"][MO] = "MensaMax nicht erreichbar."
            return ergebnis
        with patch("homebase.bestellkern.mensamax.lesen", ben_fehlt):
            self.abrufen(self.zustand.jetzt() - timedelta(hours=1))
        stand = self.abrufstand()
        self.assertEqual((stand["zustand"], stand["text"]), ("fehler", "Abruf um 06:00 Uhr für 2 Wochen ab 30.11.2026 mit Problemen: 1 von 4 Kind-Wochen unvollständig (Stand unbekannt)."))
        self.assertNotIn("kurz", stand)
        self.abrufen(self.zustand.jetzt() - timedelta(minutes=30))  # der nächste Abruf gelingt wieder
        self.assertEqual(self.abrufstand()["kurz"], "Stand 06:30 (KW 49–50)")

    def test_einzelne_wochen_und_kinder_ersetzen_den_stand_nicht(self):
        # Nachlesen nach einer Bestellung und die Automatik lesen nur einzelne Wochen; der Stand gälte sonst für zu wenig.
        jetzt = self.zustand.jetzt()
        self.abrufen(jetzt - timedelta(hours=1), [MO + timedelta(weeks=w) for w in range(4)])
        self.abrufen(jetzt - timedelta(minutes=20), [MO + timedelta(weeks=1)])
        abruf.mensamax_abrufen(self.zustand.speicher, None, self.ablage, jetzt - timedelta(minutes=10), None, kind="anna")
        self.assertEqual(self.abrufstand()["kurz"], "Stand 06:00 (KW 49–52)")

    def test_bestellung_fuer_alle_kinder_in_beiden_wochen_aendert_den_stand_nicht(self):
        # Die Bestellung speichert die gelesenen Wochen wie ein Abruf: hier beide Kinder in laufender und nächster Woche (Review PR #80).
        self.abrufen(self.zustand.jetzt() - timedelta(hours=1), [MO + timedelta(weeks=w) for w in range(4)])
        self.zustand.auffrischen()
        status, antwort = self.senden(*[(kind, tag) for kind in ("anna", "ben") for tag in (FREITAG, MONTAG)])
        self.assertEqual((status, len(self.anbieter.gesendet)), (201, 4), antwort)
        self.assertEqual(self.abrufstand()["kurz"], "Stand 06:00 (KW 49–52)")
        self.zustand.jetzt_fest = self.zustand.jetzt() + timedelta(hours=7)  # der nächste geplante Abruf zählt wieder
        self.abrufen(self.zustand.jetzt())
        self.assertEqual(self.abrufstand()["kurz"], "Stand 14:00 (KW 49–50)")

    def nachlesen(self):
        """Offene Buchungen beider Kinder in laufender und nächster Woche nachlesen: umfasst so viel wie ein geplanter Abruf."""
        speicher, jetzt = self.zustand.speicher, self.zustand.jetzt()
        if not speicher.buchungen(nur_offen=True):
            paare = [(kind, tag.isoformat(), 380) for kind in ("anna", "ben") for tag in (FREITAG, MONTAG)]
            speicher.buchung_planen("offen-0001", "bestellen", paare, jetzt, speicher.mensamax_kennzeichen())
            for kind, tag, _ in paare:
                speicher.buchung_senden("offen-0001", kind, tag, jetzt)
        self.zustand._letzter_mensamax = None  # die Pause zwischen zwei Abrufen ist hier nicht das Thema
        status, antwort = self.zustand.buchungen_nachlesen()
        self.assertEqual((status, antwort["wochen"]), (202, ["2026-11-30", "2026-12-07"]), antwort)
        return self.abwarten()

    def test_nachlesen_offener_buchungen_aendert_den_stand_nicht(self):
        self.zustand._nachlesen_zeit = float("inf")  # kein Nachlesen von selbst: hier stößt es der Test an
        self.abrufen(self.zustand.jetzt() - timedelta(hours=1), [MO + timedelta(weeks=w) for w in range(4)])
        self.anbieter.lesen_fehler = "MensaMax nicht erreichbar."
        self.assertEqual(self.nachlesen()["zustand"], "fehler")
        self.assertEqual(self.abrufstand()["kurz"], "Stand 06:00 (KW 49–52)")
        self.anbieter.lesen_fehler = None
        self.assertEqual(self.nachlesen()["zustand"], "fertig")
        self.assertEqual(self.abrufstand()["kurz"], "Stand 06:00 (KW 49–52)")
        self.assertEqual(self.zustand.speicher.letzter_mensamax_abruf()["wochen"][-1], "2026-12-21")  # auch nach einem Neustart

    def test_nachlesen_verdraengt_den_abruf_aus_der_app_nicht(self):
        self.zustand._nachlesen_zeit = float("inf")
        self.assertEqual(self.api("POST", "/api/quellen/mensamax/abrufen", {"woche": MO.isoformat(), "anzahl": 3})[0], 202)
        self.abwarten()
        for _ in range(2):  # auch wiederholtes Nachlesen
            self.zustand.jetzt_fest = self.zustand.jetzt() + timedelta(minutes=5)
            self.anbieter.lesen_fehler = "MensaMax nicht erreichbar."
            self.nachlesen()
            self.assertEqual(self.abrufstand()["kurz"], "Stand 07:00 (KW 49–51)")

    def test_neuerer_abruf_aus_der_app_gewinnt_und_umgekehrt(self):
        self.abrufen(self.zustand.jetzt() - timedelta(hours=1))
        self.assertEqual(self.api("POST", "/api/quellen/mensamax/abrufen", {"woche": MO.isoformat()})[0], 202)
        self.abwarten()
        self.assertEqual(self.abrufstand()["kurz"], "Stand 07:00 (KW 49)")
        self.zustand.jetzt_fest = self.zustand.jetzt() + timedelta(hours=7)
        self.abrufen(self.zustand.jetzt())
        self.assertEqual(self.abrufstand()["kurz"], "Stand 14:00 (KW 49–50)")

    def test_abruf_eines_frueheren_kontos_zaehlt_nicht(self):
        self.abrufen(self.zustand.jetzt() - timedelta(hours=1))
        with patch.object(self.zustand.speicher, "mensamax_kennzeichen", lambda: {**self.konten, "ben": "anderes-konto"}):
            self.assertIsNone(self.zustand.speicher.letzter_mensamax_abruf())
        self.assertIsNotNone(self.zustand.speicher.letzter_mensamax_abruf())

    def test_abruf_aus_der_app_vor_einem_kontowechsel_zaehlt_nicht(self):
        speicher = self.zustand.speicher
        for kind, wechsel, stand in ((None, "ben", "leer"), ("anna", "ben", "fertig"), ("anna", "anna", "leer")):
            with self.subTest(kind=kind, wechsel=wechsel):
                self.zustand._letzter_mensamax = None  # ohne die Pause zwischen zwei Abrufen
                angaben = {"woche": MO.isoformat(), "anzahl": 2, **({"kind": kind} if kind else {})}
                self.assertEqual(self.api("POST", "/api/quellen/mensamax/abrufen", angaben)[0], 202)
                self.abwarten()
                self.assertEqual(self.abrufstand()["zustand"], "fertig")
                with patch.object(speicher, "mensamax_kennzeichen", lambda: {**self.konten, wechsel: "anderes-konto"}):
                    self.assertEqual(self.abrufstand()["zustand"], stand)


class Grenzen(EssenNeu):
    def test_ansicht_schaltet_das_buchen_nicht_ein(self):
        self.zustand.buchen = False
        self.assertFalse(self.api("GET", "/api/essen/status")[1]["buchen"])
        for pfad in ("vorschau", "bestellen", "beides"):
            self.assertEqual(self.api("POST", f"/api/essen/{pfad}", self.tage(("anna", FREITAG)))[0], 409)
        self.assertEqual(self.anbieter.gesendet, [])


class Uebersicht(EssenNeu):
    def test_vier_wochen_zwei_kinder_wie_die_bisherige_ansicht(self):
        self.anbieter.bestellt = {("anna", FREITAG), ("ben", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        antwort = self.uebersicht()
        self.assertEqual(([k["id"] for k in antwort["kinder"]], [len(k["tage"]) for k in antwort["kinder"]]), (["anna", "ben"], [28, 28]))
        neu = {(k["id"], t["datum"]): t for k in antwort["kinder"] for t in k["tage"]}
        verglichen = 0
        for woche in range(4):
            for alt_tag in self.api("GET", f"/api/woche?datum={MO + timedelta(weeks=woche)}")[1]["tage"]:
                for kind in alt_tag["kinder"]:
                    zelle = neu[(kind["id"], alt_tag["datum"])]
                    if not zelle["gewaehlt"]:
                        continue
                    self.assertEqual(zelle["status"], kind["essen"]["status"], (kind["id"], alt_tag["datum"]))
                    verglichen += 1
        self.assertEqual(verglichen, 40)  # zwei Kinder, vier Wochen, Montag bis Freitag
        self.assertEqual(neu[("anna", UNGELESEN.isoformat())]["status"], "unbekannt")  # nie gelesen ist nie „nicht bestellt“

    def test_lesen_startet_keinen_abruf_bei_mensamax(self):
        self.uebersicht(12)
        self.api("GET", "/api/essen/status")
        self.assertEqual(self.anbieter.lesen_aufrufe, [])

    def test_offener_auftrag_ist_stand_unbekannt(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        self.senden(("anna", FREITAG))
        self.assertEqual((self.tag("anna", FREITAG)["status"], self.tag("ben", FREITAG)["status"]), ("unbekannt", "nicht_bestellt"))
        self.assertEqual(self.api("GET", "/api/essen/status")[1]["offene_buchungen"], 1)

    def test_laufender_auftrag_mit_fortschritt_und_aktion_je_tag(self):
        self.anbieter.bestellt = {("ben", FREITAG)}
        self.stand_lesen(self.zustand.jetzt())
        self.zustand.speicher.ausnahme_anlegen({"art": "essen_verzicht", "kind": "ben", "datum": FREITAG.isoformat()}, "verzicht-ben", self.zustand.jetzt())
        self.zustand.daten_neu_laden()
        with self.zustand.auftrag_laufend("anzeige-0001", [("anna", FREITAG)]), \
                self.zustand.auftrag_laufend("anzeige-0002", [("ben", FREITAG)], "abbestellen"):
            for keks in ("eltern", self.anmelden(test_api.FAMILIE)):
                with self.subTest(keks=keks):
                    status, stand = self.api("GET", "/api/essen/bestellungen", keks=keks)
                    self.assertEqual((status, [(b["id"], b["aktion"], b["bearbeitet"], b["gesamt"]) for b in stand["laufend"]]),
                                     (200, [("anzeige-0001", "bestellen", 0, 1), ("anzeige-0002", "abbestellen", 0, 1)]))
                    self.assertEqual(self.api("GET", "/api/essen/status", keks=keks)[1]["bestellungen"], stand)
            anna, ben = self.tag("anna", FREITAG), self.tag("ben", FREITAG)
            self.assertEqual((anna["status"], anna["auftrag"]), ("unbekannt", "bestellen"))
            self.assertEqual((ben["status"], ben["auftrag"], ben["gewaehlt"]), ("unbekannt", "abbestellen", False))
            self.assertNotIn("Stand unbekannt", ben.get("planhinweis", ""))  # „Wird abbestellt“ steht schon da
            tag = self.api("GET", f"/api/tag?datum={FREITAG}")[1]["tag"]
            texte = {k["id"]: k["essen"]["text"] for k in tag["kinder"]}
            self.assertEqual(texte, {"anna": "Wird bestellt – noch nicht bestätigt", "ben": "Wird abbestellt – noch nicht bestätigt"})
            self.assertEqual({(h["kind"], h["text"]) for h in tag["hinweise"] if "essen" in h["text"].lower()},
                             {("anna", "Essen wird bestellt"), ("ben", "Essen wird abbestellt")})
        self.assertNotIn("auftrag", self.tag("anna", FREITAG))
        self.assertEqual(self.api("GET", "/api/essen/bestellungen")[1], {"laufend": [], "fertig": []})

    def test_ungueltige_angaben(self):
        for abfrage in ("wochen=0", "wochen=13", "wochen=viele", "von=2026-13-01&wochen=1", "von=2099-12-31&wochen=12"):
            with self.subTest(abfrage=abfrage):
                self.assertEqual(self.api("GET", f"/api/essen/uebersicht?{abfrage}")[0], 400)

    def test_ohne_anmeldung_nichts(self):
        for pfad in ("/api/essen/uebersicht?wochen=1", "/api/essen/status", "/api/essen/bestellungen"):
            self.assertEqual(self.api("GET", pfad, keks=None)[0], 401)
        self.assertEqual(self.api("POST", "/api/essen/abschluesse/quittieren", {"anfrage_id": "x-0001"}, keks=None)[0], 401)


class Planhinweise(EssenNeu):
    def test_krank_und_verzicht_ohne_grund_fuer_jede_rolle(self):
        self.ausnahme(art="krank", kind="anna", datum=MONTAG.isoformat(), notiz=GEHEIM)
        self.ausnahme(art="essen_verzicht", kind="ben", datum=MONTAG.isoformat())
        tablet = self.anmelden(test_api.FAMILIE)
        for keks in (self.eltern, tablet):
            antwort = self.uebersicht(keks=keks)
            self.assertNotIn(GEHEIM, json.dumps(antwort, ensure_ascii=False))
            tage = {k["id"]: {t["datum"]: t for t in k["tage"]}[MONTAG.isoformat()] for k in antwort["kinder"]}
            self.assertEqual((tage["anna"]["planhinweis"], tage["anna"]["gewaehlt"]), ("Krank", False))
            self.assertEqual((tage["ben"]["planhinweis"], tage["ben"]["gewaehlt"]), ("Isst nicht mit", False))
        self.assertEqual(self.uebersicht(), self.uebersicht(keks=tablet))

    def test_offene_abholung_ohne_termin_und_person(self):
        self.ausnahme(art="dienstreise", person="mama", von=MONTAG.isoformat(), bis=DIENSTAG.isoformat(), notiz=GEHEIM)
        antwort = json.dumps(self.uebersicht(), ensure_ascii=False)
        self.assertNotIn(GEHEIM, antwort)
        self.assertNotIn("Mama", antwort)
        self.assertIn("klären", " ".join(t.get("planhinweis", "") for k in json.loads(antwort)["kinder"] for t in k["tage"]))

    def test_normaler_tag_und_wochenende_ohne_hinweis(self):
        self.assertNotIn("planhinweis", self.tag("anna", DIENSTAG))
        self.assertNotIn("planhinweis", self.tag("anna", MONTAG + timedelta(days=5)))


class Ausgaenge(EssenNeu):
    def test_abgelehnter_auftrag_bleibt_bis_zum_quittieren(self):
        def ablehnen(kennung, kind):  # die Vorschau gilt nicht mehr: 409, nichts gesendet
            vorschau = {**self.vorschau((kind, FREITAG)), "konto_stand": "x" * 64}
            status, inhalt = self.senden((kind, FREITAG), anfrage_id=kennung, vorschau=vorschau)
            self.assertEqual(status, 409, inhalt)
            return inhalt["fehler"]

        hinweise = lambda: [(a["id"], a["text"]) for a in self.api("GET", "/api/essen/status")[1]["abschluesse"]]  # noqa: E731
        erster, zweiter = ("ausgang-0001", ablehnen("ausgang-0001", "anna")), ("ausgang-0002", ablehnen("ausgang-0002", "ben"))
        self.assertEqual(hinweise(), [erster, zweiter])
        self.assertEqual(self.api("POST", "/api/essen/abschluesse/quittieren", {"anfrage_id": "ausgang-0001"})[0], 200)
        self.assertEqual(hinweise(), [zweiter])  # nur der gezeigte Hinweis verschwindet
        self.assertEqual(self.anbieter.gesendet, [])

    def test_200_tage_passen_in_eine_anfrage(self):
        tage = [{"kind": kind, "datum": (MO + timedelta(days=i)).isoformat(), "preis_cent": 380} for kind in ("anna", "ben") for i in range(100)]
        koerper = {"anfrage_id": "gross-0001", "aktion": "bestellen", "tage": tage, "bestaetigt": {"tage": tage, "konto_stand": "x" * 64, "summe_cent": 1}}
        self.assertGreater(len(json.dumps(koerper)), server.MAX_KOERPER)
        self.assertNotIn("zu groß", self.api("POST", "/api/essen/bestellen", koerper)[1].get("fehler", ""))


class Version(unittest.TestCase):
    def test_aenderung_im_unterordner_aendert_die_version(self):
        datei = server.STATIC / "bestellung" / "index.js"
        stand, vorher = datei.stat(), server.oberflaeche_version()
        try:
            os.utime(datei, ns=(stand.st_atime_ns, stand.st_mtime_ns + 1_000_000_000))
            self.assertNotEqual(server.oberflaeche_version(), vorher)
        finally:
            os.utime(datei, ns=(stand.st_atime_ns, stand.st_mtime_ns))


JPEG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"erfunden" * 20 + b"\xff\xd9").decode()


class Kinderzeichen(EssenNeu):
    """Farbe und Foto je Kind (Entscheidung des Nutzers vom 23.12.2026): einstellen dürfen nur Eltern, sehen alle angemeldeten Geräte."""

    def setzen(self, kind, werte, keks="eltern"):
        return self.api("PUT", f"/api/familie/kind/{kind}/zeichen", werte, keks=keks)

    def test_farbe_und_foto_je_kind(self):
        ohne = {k["id"]: (k["farbe"], k["foto"]) for k in self.uebersicht()["kinder"]}
        self.assertEqual(ohne, {"anna": (None, None), "ben": (None, None)})
        status, antwort = self.setzen("ben", {"farbe": "gruen", "foto": JPEG})
        self.assertEqual(status, 200, antwort)
        self.assertEqual(self.setzen("ben", {"farbe": "rot"})[0], 200)  # nur die Farbe: das Foto bleibt
        tablet = self.anmelden(test_api.FAMILIE)
        for keks in (self.eltern, tablet):
            anna, ben = self.uebersicht(keks=keks)["kinder"]
            self.assertEqual((anna["farbe"], anna["foto"], ben["farbe"]), (None, None, "rot"))
            self.assertNotIn("base64", ben["foto"])  # nur die Adresse, nicht das Bild in jeder Antwort
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.port}{ben['foto']}", headers={"Cookie": f"{server.COOKIE}={keks}"})) as antwort:
                bild = antwort.read()
            self.assertEqual((antwort.status, antwort.getheader("Content-Type")), (200, "image/jpeg"))
            self.assertEqual(bild, base64.b64decode(JPEG.partition(",")[2]))
            self.assertIn("no-cache", antwort.getheader("Cache-Control"))
            self.assertEqual(self.anfrage("GET", ben["foto"], keks=keks, kopf={"If-None-Match": antwort.getheader("ETag")})[0].status, 304)
        self.assertEqual(self.anfrage("GET", ben["foto"])[0].status, 401)
        self.assertEqual(self.anfrage("GET", "/api/kinderfoto/anna", keks=self.eltern)[0].status, 404)
        neu = JPEG.replace("ZXJm", "RXJm", 1)
        self.assertEqual(self.setzen("ben", {"foto": neu})[0], 200)
        self.assertNotEqual(self.uebersicht()["kinder"][1]["foto"], ben["foto"])  # neue Adresse, der Browser zeigt nie das alte
        self.assertEqual(self.setzen("ben", {"farbe": None, "foto": None})[0], 200)
        self.assertEqual(self.anfrage("GET", ben["foto"], keks=self.eltern)[0].status, 404)

    def test_rechte_und_ungueltige_angaben(self):
        tablet = self.anmelden(test_api.FAMILIE)
        self.assertEqual(self.setzen("anna", {"farbe": "rot"}, keks=tablet)[0], 403)
        self.assertEqual(self.setzen("anna", {"farbe": "rot"}, keks=None)[0], 401)
        for werte in ({}, {"farbe": "gold"}, {"farbe": 3}, {"name": "x"}, {"farbe": "rot", "foto": "https://example.org/x.jpg"}, {"foto": "data:image/svg+xml;base64,PHN2Zz4="},
                      {"foto": JPEG[:-8]}, {"foto": "data:image/jpeg;base64," + "A" * 50_000}, {"foto": "data:image/jpeg;base64," + "A" * 44_000}):
            with self.subTest(werte=str(werte)[:60]):
                self.assertEqual(self.setzen("anna", werte)[0], 400)
        self.assertEqual(self.setzen("carla", {"farbe": "rot"})[0], 404)
        self.assertEqual(self.zustand.speicher.kinderzeichen(), {})

    def test_bleibt_beim_speichern_und_verschwindet_mit_dem_kind(self):
        for kind in ("anna", "ben"):
            self.setzen(kind, {"farbe": "pink", "foto": JPEG})
        _, f = self.api("GET", "/api/familie")
        self.assertEqual(set(f["zeichen"]), {"anna", "ben"})
        koerper = {k: f[k] for k in ("stand", "personen", "kinder", "kalender")}
        koerper["kinder"] = [{**koerper["kinder"][0], "name": "Anna Neu"}]
        status, antwort = self.api("PUT", "/api/familie", koerper)
        self.assertEqual(status, 409, antwort)
        self.assertEqual(set(self.zustand.speicher.kinderzeichen()), {"anna", "ben"})  # die Vorschau ändert nichts
        status, antwort = self.api("PUT", "/api/familie", {**koerper, "bestaetigt": antwort["wirkung"]})
        self.assertEqual(status, 200, antwort)
        self.assertEqual(self.zustand.speicher.kinderzeichen(), {"anna": {"farbe": "pink", "foto": JPEG}})
        self.assertTrue(JPEG.encode() in self.zustand.speicher.pfad.read_bytes())
        self.setzen("anna", {"foto": None})
        self.assertFalse(JPEG.encode() in self.zustand.speicher.pfad.read_bytes())  # auch aus der Datei, nicht nur aus der Tabelle


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class OberflaecheEssenNeu(EssenNeu):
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

    def seite(self, groesse=PC, rolle=test_api.ELTERN, person=None, fernzugang=False):
        kontext = self.browser.new_context(viewport={"width": groesse[0], "height": groesse[1]}, locale="de-DE", reduced_motion="reduce")
        self.addCleanup(kontext.close)
        seite = kontext.new_page()
        fehler = []
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(fehler, [], "JavaScript-Fehler auf der Seite"))
        if person:  # Ansicht mit persönlichem Zugang; dieser Testserver kennt nur die gemeinsamen Codes
            def antworten(route):
                antwort = route.fetch()
                route.fulfill(response=antwort, body=json.dumps({**antwort.json(), "person": person}) if antwort.ok else antwort.body())
            kontext.route("**/api/anmelden", antworten)
            kontext.route("**/api/sitzung", antworten)
        seite.goto(f"http://127.0.0.1:{self.port}/")
        self.browser_anmelden(seite, rolle)
        if fernzugang:  # nur das Kennzeichen der Seite; die Voreinstellung dort ist „nicht mein Gerät“
            def kennzeichnen(route):
                antwort = route.fetch()
                route.fulfill(response=antwort, body=antwort.text().replace('name="homebase-zugang" content="code"', 'name="homebase-zugang" content="access"'))
            kontext.route(f"http://127.0.0.1:{self.port}/", kennzeichnen)
            seite.reload()
            seite.get_by_role("heading", name="Heute").wait_for()
            self.assertTrue(seite.evaluate("() => FERNZUGANG && !offlineErlaubt()"))
        return seite

    def browser_anmelden(self, seite, rolle=test_api.ELTERN):
        seite.get_by_label("Zugangscode").fill(test_api.CODES[rolle])
        seite.get_by_role("button", name="Anmelden").click()
        seite.get_by_role("heading", name="Heute").wait_for()

    def zelle(self, seite, kind, tag):
        """Das Quadrat eines Kindes und Tages in der Wochenliste."""
        return seite.locator(f'#essen-neu [data-quadrat="{kind}|{tag.isoformat()}"]')

    def aufklappen(self, seite, montag):
        seite.locator(f'#essen-neu [data-montag="{montag.isoformat()}"][aria-expanded=false]').click()
        return seite.locator(f'#einzelheiten-{montag.isoformat()}')

    def auf_stand_warten(self, seite, kind, tag, text):
        seite.locator(f'#essen-neu [data-quadrat="{kind}|{tag.isoformat()}"][title*="{text}"]').wait_for()

    def gewaehlt(self, seite):
        return set(seite.evaluate("""() => [...document.querySelectorAll('#essen-neu .sq.gewaehlt[aria-pressed=true]')].map((x) => x.dataset.quadrat)"""))

    def test_bestellen_fuer_zwei_kinder_auf_handy_tablet_und_pc(self):
        for nr, (groesse, rolle) in enumerate(((HANDY, test_api.ELTERN), (TABLET, test_api.FAMILIE), (PC, test_api.ELTERN))):
            with self.subTest(groesse=groesse):
                tag = MONTAG + timedelta(days=nr)
                seite = self.seite(groesse, rolle)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{tag}")
                for kind in ("anna", "ben"):
                    self.zelle(seite, kind, tag).click()
                breite = seite.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                self.assertLessEqual(breite, 0)  # kein waagerechtes Scrollen
                self.assertEqual(seite.locator("#essen-neu [data-menue-wahl], #essen-neu [data-zeile]").count(), 0)  # keine Menüwahl, keine Detailtafel
                seite.locator("#aktion").click()
                seite.locator("#fenster").get_by_role("button", name="2 Essen bestellen").click()
                seite.locator("#fenster").get_by_role("heading", name="Ergebnis").wait_for()
                self.assertLessEqual({("anna", tag), ("ben", tag)}, self.anbieter.bestellt)
                seite.keyboard.press("Escape")
                self.auf_stand_warten(seite, "anna", tag, "Bestellt")
        self.assertEqual(len(self.anbieter.gesendet), 6)  # je Kind und Tag genau einmal

    def test_abruf_zeigt_kind_und_woche_nach_dem_erneuten_oeffnen_und_auf_dem_tablet_und_laesst_sich_abbrechen(self):
        weiter, erreicht, echt = threading.Event(), threading.Event(), self.anbieter.lesen
        self.addCleanup(weiter.set)

        def lesen(konten, geheim_, wochen, *angaben, fortschritt=None, abbruch=None, nach_woche=None, **zusatz):
            ergebnis = {k.kind: {"wochen": {}} for k in konten}
            for kind_nr, konto in enumerate(konten, 1):
                for woche_nr, w in enumerate(wochen, 1):
                    if abbruch():
                        return ergebnis
                    fortschritt(kind_nr, len(konten), woche_nr, len(wochen))
                    if (kind_nr, woche_nr) == (2, 3):
                        erreicht.set()
                        weiter.wait(25)
                    ergebnis[konto.kind]["wochen"].update(echt([konto], geheim_, [w])[konto.kind]["wochen"])
                    nach_woche(konto.kind, w, ergebnis[konto.kind]["wochen"][w])
            return ergebnis
        muster = patch.object(mensamax, "lesen", lesen)
        muster.start()
        self.addCleanup(muster.stop)
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/essen")
        self.assertTrue(seite.locator("#abruf-laeuft").is_hidden())
        self.anbieter.bestellt |= {("anna", DONNERSTAG), ("ben", DONNERSTAG)}  # inzwischen anderswo bestellt
        seite.locator("#abrufen").click()
        self.assertTrue(erreicht.wait(15))
        seite.locator("#abruf-laeuft").get_by_text("Kind 2 von 2, Woche 3 von 12").wait_for()
        for kind in ("anna", "ben"):  # Kern 1.20.0: gelesene Wochen erscheinen, während der Abruf noch läuft
            self.auf_stand_warten(seite, kind, DONNERSTAG, "Bestellt")
        seite.close()
        fenster = [self.seite(HANDY), self.seite(TABLET, test_api.FAMILIE)]
        for neu in fenster:
            ansicht_oeffnen(neu, "#/organisieren/essen")
            leiste = neu.locator("#abruf-laeuft")
            leiste.get_by_text("Kind 2 von 2, Woche 3 von 12").wait_for()
            self.assertEqual(leiste.locator("progress").evaluate("(b) => [b.value, b.max]"), [14, 24])
            self.assertLessEqual(neu.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
        fenster[0].context.set_offline(True)
        fenster[0].locator("#abruf-abbrechen").click()
        fenster[0].locator("#abruf-laeuft").get_by_text("Das Abbrechen ist nicht angekommen, der Abruf kann weiterlaufen.").wait_for()
        fenster[0].context.set_offline(False)
        leiste.get_by_role("button", name="Abruf abbrechen").click()  # das Küchentablet darf im Alltag alles, was Eltern dürfen
        leiste.get_by_text("Endet nach der aktuellen Woche").wait_for()
        weiter.set()
        for neu in fenster:
            neu.locator("#abruf-laeuft").wait_for(state="hidden")
            neu.locator("#abrufstand").get_by_text("abgebrochen: 15 von 24 Kind-Wochen gelesen").wait_for()

    def test_bestellung_laeuft_nach_dem_schliessen_der_app_sichtbar_weiter(self):
        # Rückmeldung des Nutzers vom 25.12.2026: Nach dem Schließen stand dort nur „Stand unbekannt“.
        begonnen, weiter = threading.Event(), threading.Event()
        self.addCleanup(weiter.set)

        def klick(kind, tag):
            begonnen.set()
            weiter.wait(20)
        self.anbieter.beim_klick = klick
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DONNERSTAG}")
        for kind in ("anna", "ben"):
            self.zelle(seite, kind, DONNERSTAG).click()
        seite.locator("#aktion").click()
        seite.locator("#fenster").get_by_role("button", name="2 Essen bestellen").click()
        self.assertTrue(begonnen.wait(15))
        seite.close()
        neu = self.seite(HANDY)
        ansicht_oeffnen(neu, f"#/organisieren/essen/{DONNERSTAG}")
        leiste = neu.locator("#bestellung-laeuft")
        leiste.get_by_text("von 2 bearbeitet").wait_for()
        for kind in ("anna", "ben"):
            self.auf_stand_warten(neu, kind, DONNERSTAG, "Wird bestellt")
        self.assertEqual(neu.locator("#ergebnis-hinweis").count(), 0)
        self.assertTrue(neu.locator("#banner").is_hidden())  # Review PR #89, Runde 4: kein „noch nicht von MensaMax bestätigt“ daneben
        self.assertLessEqual(neu.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
        leiste.get_by_role("button", name="Abbrechen").click()
        leiste.get_by_role("button", name="Wird abgebrochen …").wait_for()
        neu.wait_for_function("async () => (await (await fetch('/api/essen/bestellungen')).json()).laufend[0]?.abbruch")
        weiter.set()
        neu.locator("#ergebnis-hinweis").get_by_text("Eine Bestellung wurde abgebrochen.").wait_for()
        leiste.wait_for(state="hidden")
        self.auf_stand_warten(neu, "anna", DONNERSTAG, "Bestellt")
        self.auf_stand_warten(neu, "ben", DONNERSTAG, "Nicht bestellt")
        neu.locator("#ergebnis-hinweis").get_by_role("button", name="Ansehen").click()
        neu.locator("#fenster").get_by_text("Danach wurde nichts mehr gesendet.").first.wait_for()
        self.assertEqual(len(self.anbieter.gesendet), 1)

    def kreis_frei(self, seite, wahl="#laufkreis"):
        """Der Kreis ist ganz im Bild, nichts verdeckt ihn, es gibt nur einen, und die Seite scrollt nicht seitwärts. Beim Scrollen wechselt er erst mit dem nächsten Bild."""
        seite.wait_for_function("""(wahl) => { const k = document.querySelector(wahl); if (!k || !k.getClientRects().length) return false;
            const r = k.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
            return r.top >= 0 && r.bottom <= innerHeight && [[x, r.top + 3], [x, r.bottom - 3], [r.left + 3, y], [r.right - 3, y]].every((p) => k.contains(document.elementFromPoint(...p)))
              && document.documentElement.scrollWidth <= document.documentElement.clientWidth
              && [...document.querySelectorAll(".laufkreis")].filter((x) => { const q = x.getBoundingClientRect(); return q.height && q.bottom > 8 && q.top < innerHeight - 8; }).length === 1; }""", arg=wahl)

    def test_kreis_zeigt_eine_bestellung_in_jedem_bereich_und_beim_scrollen(self):
        # Wünsche des Nutzers vom 27.12.2026: Stand überall sichtbar, als Kreis unten rechts; Antippen klappt die große Leiste auf. Bestellt hat ein anderes Gerät.
        for groesse, rolle, person in ((HANDY, test_api.ELTERN, "mama"), (HANDY, test_api.ELTERN, None), (PC, test_api.ELTERN, "mama"), (TABLET, test_api.FAMILIE, None)):
            with self.subTest(groesse=groesse, person=person):
                self.anbieter.bestellt = set()
                self.stand_lesen(self.zustand.jetzt())
                with self.zustand.auftrag_laufend(f"kreis-{groesse[0]}-{person}", [("anna", FREITAG), ("ben", FREITAG)]):
                    seite = self.seite(groesse, rolle, person=person)
                    kreis, karte = seite.locator("#laufkreis"), seite.locator("#laufkarte")
                    kreis.get_by_text("0/2").wait_for()  # gleich nach dem Öffnen, ohne „Essen“ zu besuchen
                    self.assertEqual(kreis.get_attribute("aria-label"), "Bestellung läuft, 0 von 2")
                    for ziel in ("#/heute", f"#/woche/{FREITAG}", f"#/tag/{FREITAG}", f"#/organisieren/essen/{FREITAG}", "#/organisieren/ausnahmen", "#/profil"):
                        with self.subTest(ziel=ziel):
                            ansicht_oeffnen(seite, ziel)
                            seite.evaluate("() => scrollTo(0, 0)")
                            if "essen" not in ziel:
                                self.kreis_frei(seite)
                                kreis.click()
                                karte.get_by_role("button", name="Abbrechen").wait_for()
                                self.assertTrue(karte.evaluate("(k) => { const r = k.getBoundingClientRect(); return r.top >= 0 && r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; }"))
                                seite.keyboard.press("Escape")
                                karte.wait_for(state="detached")
                            else:
                                kreis.wait_for(state="hidden")  # die große Leiste zeigt dasselbe
                                # Auf keiner Stelle fehlt beides: „Abbrechen“ der Leiste und der Kreis (Review PR #104).
                                self.assertEqual(seite.evaluate("""async () => {
                                    const zuSehen = (k) => { if (!k?.getClientRects().length) return false; const r = k.getBoundingClientRect(), y = (r.top + r.bottom) / 2;
                                      return y > 0 && y < innerHeight && k.contains(document.elementFromPoint(r.left + r.width / 2, y)); };
                                    const bild = () => new Promise(requestAnimationFrame), fehlt = [], ende = document.querySelector("#bestellung-laeuft").getBoundingClientRect().bottom + 20;
                                    for (let y = 0; y <= ende; y += 5) {
                                      scrollTo(0, y); await bild(); await bild(); await bild();
                                      if (!["#bestellung-laeuft .lauf > button", "#laufkreis"].some((w) => zuSehen(document.querySelector(w)))) fehlt.push(y);
                                    }
                                    return fehlt; }"""), [])
                            seite.evaluate("() => scrollTo(0, document.documentElement.scrollHeight)")
                            if seite.evaluate("() => scrollY > 300"):
                                self.kreis_frei(seite)
                    ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                    self.anbieter.bestellt = {("anna", FREITAG), ("ben", FREITAG)}
                    self.stand_lesen(self.zustand.jetzt())
                seite.locator(".laufkreis:visible").first.wait_for(state="hidden")
                seite.locator("#stand-neu").wait_for()
                seite.wait_for_function("() => zustand.gezeichneteDaten.tag.kinder.every((k) => k.essen.status === 'bestellt')")  # der offene Tag folgt von selbst

    def test_uebersicht_tag_und_woche_folgen_jeder_gelesenen_woche(self):
        # Review PR #104: Der Kreis meldete schon die nächste Woche, der offene Tag stand bis zum Ende des Abrufs auf „Nicht bestellt“.
        heute, echt = date(2026, 12, 3), self.anbieter.lesen
        halt = {(1, 1): threading.Event(), (2, 1): threading.Event(), (2, 2): threading.Event()}  # vor Anna, vor Ben und danach
        for ereignis in halt.values():
            self.addCleanup(ereignis.set)

        def lesen(konten, geheim_, wochen, *angaben, fortschritt=None, abbruch=None, nach_woche=None, **zusatz):
            ergebnis = {k.kind: {"wochen": {}} for k in konten}
            for kind_nr, konto in enumerate(konten, 1):
                for woche_nr, w in enumerate(wochen, 1):
                    fortschritt(kind_nr, len(konten), woche_nr, len(wochen))
                    if (kind_nr, woche_nr) in halt:
                        halt[kind_nr, woche_nr].wait(25)
                    ergebnis[konto.kind]["wochen"].update(echt([konto], geheim_, [w])[konto.kind]["wochen"])
                    nach_woche(konto.kind, w, ergebnis[konto.kind]["wochen"][w])
            return ergebnis
        self.stand_lesen(self.zustand.jetzt())
        self.anbieter.bestellt |= {("anna", heute), ("ben", heute)}  # inzwischen anderswo bestellt
        with patch.object(mensamax, "lesen", lesen):
            self.assertEqual(self.zustand.mensamax_abruf_starten(heute.isoformat(), 2)[0], 202)  # ein anderes Gerät
            seiten = [self.seite(HANDY), self.seite(PC), self.seite(TABLET, test_api.FAMILIE)]
            folgt = """(soll) => { const d = zustand.gezeichneteDaten, tag = d?.tag ?? d?.tage?.find((t) => t.datum === "2026-12-03");
                return !!tag && JSON.stringify(tag.kinder.map((k) => k.essen.status === "bestellt")) === JSON.stringify(soll); }"""
            for seite, ziel in zip(seiten, ("#/heute", f"#/woche/{heute}", f"#/tag/{heute}")):
                ansicht_oeffnen(seite, ziel)
                seite.locator("#laufkreis").get_by_text("0/4").wait_for()
                seite.wait_for_function(folgt, arg=[False, False])
            for ereignis, zahl, soll in ((halt[1, 1], "2/4", [True, False]), (halt[2, 1], "3/4", [True, True])):
                ereignis.set()
                for seite in seiten:
                    seite.locator("#laufkreis").get_by_text(zahl).wait_for()
                    seite.wait_for_function(folgt, arg=soll)  # der Abruf läuft noch
            halt[2, 2].set()
            for seite in seiten:
                seite.locator("#laufkreis").wait_for(state="hidden")

    def test_offener_tag_folgt_einer_bestellung_zwischen_zwei_nachfragen(self):
        # Review PR #104: Lag eine Bestellung ganz zwischen zwei Nachfragen, blieb der offene Tag bei „Nicht bestellt“, auch wenn ihr Ergebnis schon gezeigt war.
        self.stand_lesen(self.zustand.jetzt())
        for kind, aktion, gezeigt, soll in (("anna", "bestellen", False, [True, False]), ("ben", "bestellen", True, [True, True]), ("ben", "abbestellen", True, [True, False])):
            with self.subTest(kind=kind, aktion=aktion, gezeigt=gezeigt):
                seite = self.seite(PC)
                ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                seite.evaluate("async () => { await (await essenNeuLaden()).mitlesen(); }")
                anfrage = f"kurz-{kind}-{aktion}"
                status, antwort = self.senden((kind, FREITAG), aktion=aktion, anfrage_id=anfrage)
                self.assertEqual(status, 201, antwort)
                if gezeigt:  # das bestellende Gerät hat das Ergebnis schon angezeigt, andere erfahren von keinem Auftrag
                    self.api("POST", "/api/essen/abschluesse/quittieren", {"anfrage_id": anfrage})
                    self.assertNotIn(anfrage, json.dumps(self.api("GET", "/api/essen/status")[1]["bestellungen"]))
                seite.evaluate("async () => { await (await essenNeuLaden()).mitlesen(); }")
                seite.wait_for_function("""(soll) => JSON.stringify(zustand.gezeichneteDaten.tag.kinder.map((k) => k.essen.status === "bestellt")) === JSON.stringify(soll)""", arg=soll)

    def test_offener_tag_folgt_einer_bestellung_vor_dem_ersten_stand(self):
        # Review PR #104: Der erste Stand kam erst nach der Bestellung des anderen Geräts an, der Tag war aber schon vorher geladen.
        self.stand_lesen(self.zustand.jetzt())
        seite = self.seite(PC)
        gehalten = []
        seite.route("**/api/essen/status", lambda route: gehalten.append(route))
        ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
        bestellt = "() => zustand.gezeichneteDaten.tag.kinder.map((k) => k.essen.status === 'bestellt')"
        with seite.expect_request("**/api/essen/status"):
            seite.evaluate("() => { essenNeuLaden().then((modul) => modul.mitlesen()); }")
        self.assertEqual(seite.evaluate(bestellt), [False, False])
        for kind in ("anna", "ben"):
            self.assertEqual(self.senden((kind, FREITAG), anfrage_id=f"vorher-{kind}")[0], 201)
            self.api("POST", "/api/essen/abschluesse/quittieren", {"anfrage_id": f"vorher-{kind}"})
        for route in gehalten:
            route.continue_()
        seite.unroute("**/api/essen/status")
        seite.wait_for_function(f"() => JSON.stringify(({bestellt})()) === '[true,true]'")

    def test_offener_tag_laedt_nach_einem_fehler_beim_naechsten_stand_erneut(self):
        # Review PR #104: Scheiterte genau das ausgelöste Nachladen, blieb der Tag bis zum Fünf-Minuten-Takt bei „Stand unbekannt“.
        self.stand_lesen(self.zustand.jetzt())
        mitlesen = "async () => { await (await essenNeuLaden()).mitlesen(); }"
        for ansicht, api in (("tag", "**/api/tag*"), ("woche", "**/api/woche*")):
            with self.subTest(ansicht=ansicht):
                kind = "anna" if ansicht == "tag" else "ben"
                seite = self.seite(PC)
                ansicht_oeffnen(seite, f"#/{ansicht}/{FREITAG}")
                with seite.expect_response(api):  # der erste Stand lädt einmal nach
                    seite.evaluate(mitlesen)
                seite.wait_for_function("() => !zustand.offlineAnzeige && zustand.abrufeBeendet > 1")
                self.assertEqual(self.senden((kind, FREITAG), anfrage_id=f"fehler-{kind}")[0], 201)
                gescheitert = []
                seite.route(api, lambda route: (gescheitert.append(1), route.fulfill(status=503, body="")) if not gescheitert else route.continue_())
                seite.evaluate(mitlesen)
                seite.wait_for_function("() => zustand.offlineAnzeige")
                seite.evaluate(mitlesen)
                seite.wait_for_function("""([kind, datum]) => !zustand.offlineAnzeige && (zustand.gezeichneteDaten.tag ? [zustand.gezeichneteDaten.tag] : zustand.gezeichneteDaten.tage)
                    .find((t) => t.datum === datum).kinder.find((k) => k.id === kind).essen.status === "bestellt\"""", arg=[kind, FREITAG.isoformat()])
                self.assertEqual(gescheitert, [1])

    def test_offener_tag_behaelt_den_tastaturfokus_beim_nachladen(self):
        # Review PR #104: Bestellte ein anderes Gerät, fiel der Fokus vom Essensknopf auf die Seite zurück.
        self.stand_lesen(self.zustand.jetzt())
        seite = self.seite(PC)
        ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
        mitlesen = "async () => { await (await essenNeuLaden()).mitlesen(); }"
        name = "() => document.activeElement.getAttribute('aria-label') || document.activeElement.textContent"
        seite.evaluate(mitlesen)
        for kind, aktion, knopf, danach in (("anna", "bestellen", seite.get_by_role("button", name="Anna, Freitag, 4. Dezember"), "Anna, Freitag, 4. Dezember: Bestellt"),
                                            ("ben", "bestellen", seite.get_by_role("button", name="Tag bearbeiten"), "Tag bearbeiten"),
                                            ("ben", "abbestellen", seite.get_by_role("link", name="Nächster Tag"), "Nächster Tag")):
            with self.subTest(kind=kind, aktion=aktion):
                knopf.focus()
                self.assertEqual(self.senden((kind, FREITAG), aktion=aktion, anfrage_id=f"fokus-{kind}-{aktion}")[0], 201)
                seite.evaluate(mitlesen)
                seite.wait_for_function("([kind, soll]) => (zustand.gezeichneteDaten.tag.kinder.find((k) => k.id === kind).essen.status === 'bestellt') === soll", arg=[kind, aktion == "bestellen"])
                self.assertIn(danach, seite.evaluate(name))

    def test_tastaturfokus_bleibt_wenn_der_vorgang_hinter_der_karte_endet(self):
        # Review PR #104: Der Fokus auf „Abbrechen“ fiel mit der Karte auf die Seite zurück.
        for groesse, ziel, danach in ((HANDY, "#/profil", 'nav [aria-current="page"]'), (PC, "#/profil", 'nav [aria-current="page"]'), (PC, f"#/tag/{FREITAG}", "#stand-neu")):
            with self.subTest(groesse=groesse, ziel=ziel):
                with self.zustand.auftrag_laufend(f"fokus-{groesse[0]}-{len(ziel)}", [("anna", FREITAG)]):
                    seite = self.seite(groesse, person="mama")
                    ansicht_oeffnen(seite, ziel)
                    kreis = seite.locator(".laufkreis:visible")
                    kreis.get_by_text("0/1").wait_for()
                    kreis.focus()
                    seite.keyboard.press("Enter")
                    seite.keyboard.press("Tab")
                    seite.wait_for_function("() => document.activeElement.matches('#laufkarte .lauf > button')")
                seite.locator("#laufkarte").wait_for(state="detached")
                seite.wait_for_function("(wahl) => document.activeElement.matches(wahl) && document.activeElement.getClientRects().length > 0", arg=danach)

    def test_kreis_bei_einem_tag_aus_der_uebersicht_ohne_doppelte_meldung(self):
        begonnen, weiter = threading.Event(), threading.Event()
        self.addCleanup(weiter.set)

        def klick(kind, tag):
            begonnen.set()
            weiter.wait(20)
        self.anbieter.beim_klick = klick
        for offen in (True, False):
            with self.subTest(fenster_offen=offen):
                begonnen.clear()
                weiter.clear()
                unterwegs = []
                seite = self.seite(HANDY)
                if offen:  # der Server ist fertig, seine Antwort aber noch unterwegs
                    seite.route("**/api/essen/bestellen", lambda r: unterwegs.append((r, r.fetch())))
                ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                seite.evaluate("""([kind]) => { essenSchnell(essenTagSuchen("2026-12-04"), [kind], "bestellen", document.body); }""", ["anna" if offen else "ben"])
                fenster = seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember")
                fenster.get_by_role("button", name="Bestellen", exact=True).click()
                self.assertTrue(begonnen.wait(15))
                if not offen:
                    seite.keyboard.press("Escape")
                seite.locator(".laufkreis", has_text=re.compile("^[01]/1$")).first.wait_for(state="attached")
                weiter.set()
                seite.wait_for_function("() => !document.documentElement.classList.contains('mit-laufkreis')")
                if offen:  # das Fenster zeigt den Ausgang, ein Hinweis daneben wäre doppelt
                    seite.wait_for_function("async () => (await api('/api/essen/status')).bestellungen.fertig.length === 1")
                    seite.evaluate("async () => { await (await essenNeuLaden()).mitlesen(); }")
                    self.assertEqual(seite.locator("#ergebnis-hinweis").count(), 0)
                    route, antwort = unterwegs.pop()
                    route.fulfill(response=antwort)
                    fenster.get_by_text("✓ Anna: Bestellt").wait_for()
                    seite.evaluate("async () => { await (await essenNeuLaden()).mitlesen(); }")
                    self.assertEqual(seite.locator("#ergebnis-hinweis").count(), 0)
                else:
                    seite.evaluate("async () => { while (zustand.essenAuftragLaeuft) await new Promise((f) => setTimeout(f, 20)); await (await essenNeuLaden()).mitlesen(); }")
                    seite.locator("#ergebnis-hinweis").get_by_text("Eine Bestellung ist fertig.").wait_for()
        self.assertEqual(len(self.anbieter.gesendet), 2)

    def test_kreis_bei_abruf_stoerung_und_abmelden(self):
        self.stand_lesen(self.zustand.jetzt())
        seite = self.seite(HANDY)
        lauf = {"zustand": "laeuft", "nr": 7, "fortschritt": {"kind_nr": 2, "kinder": 2, "woche_nr": 1, "wochen": 2}, "abbruch": False}
        with patch.object(self.zustand, "essen_abrufstand", return_value=lauf), patch.object(self.zustand, "mensamax_abruf_status", return_value=(200, lauf)):
            seite.evaluate("async () => { await (await essenNeuLaden()).mitlesen(); }")
            kreis = seite.locator("#laufkreis")
            kreis.get_by_text("2/4").wait_for()
            kreis.click()
            seite.locator("#laufkarte").get_by_text("Kind 2 von 2, Woche 1 von 2").wait_for()
            seite.route("**/api/quellen/mensamax/abruf", lambda r: r.abort())
            kreis.get_by_text("?").wait_for()  # nie ein alter Fortschritt als aktueller
            seite.locator("#stand-neu").wait_for()  # der Kalender lässt sich weiter abrufen
            self.assertTrue(seite.locator("#banner").is_hidden())  # über den Stand der Übersicht sagt das nichts
            seite.unroute("**/api/quellen/mensamax/abruf")
            kreis.get_by_text("2/4").wait_for()
            seite.evaluate("() => zeigeAnmeldung()")
            kreis.wait_for(state="hidden")
            self.assertEqual((seite.locator(".laufkreis:visible").count(), seite.locator("#laufkarte").count()), (0, 0))

    def test_offene_app_laedt_sich_nach_einem_update_selbst_neu(self):
        # Rückmeldung des Nutzers vom 24.12.2026: Das alte Programm lief am Handy nach dem Update weiter.
        zurueckkehren = "() => document.dispatchEvent(new Event('visibilitychange'))"
        for ziel, fertig in ((f"#/tag/{DONNERSTAG}", "#inhalt .kuerzel"), (f"#/organisieren/essen/{DONNERSTAG}", "#essen-neu .sq")):
            with self.subTest(ziel=ziel):
                seite = self.seite(HANDY)
                ansicht_oeffnen(seite, ziel)
                seite.locator(fertig).first.wait_for()
                seite.evaluate("() => { window.altesProgramm = true; }")
                with patch.object(server, "oberflaeche_version", return_value=f"neu-{ziel}"):
                    seite.evaluate(zurueckkehren)
                    seite.wait_for_function("() => !window.altesProgramm")
                    seite.locator(fertig).first.wait_for()  # dieselbe Ansicht, weiter angemeldet
                    self.assertEqual(seite.evaluate("() => location.hash"), ziel)
                    self.assertEqual(seite.locator("#neue-version").count(), 0)

    def test_neue_version_laedt_nicht_neu_solange_etwas_verloren_ginge(self):
        pruefen = "async () => { await aktualisierenMitVersion(); }"
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DONNERSTAG}")
        for kind in ("anna", "ben"):
            self.zelle(seite, kind, DONNERSTAG + timedelta(days=4)).click()
        seite.evaluate("() => { window.altesProgramm = true; }")
        with patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate(pruefen)
            seite.locator("#neue-version").wait_for()  # Hinweis statt Neuladen
            self.assertEqual(len(self.gewaehlt(seite)), 2)
            ansicht_oeffnen(seite, f"#/tag/{DONNERSTAG}")  # die Auswahl bleibt auch in einer anderen Ansicht gemerkt
            seite.evaluate(pruefen)
            ansicht_oeffnen(seite, f"#/organisieren/essen/{DONNERSTAG}")
            self.zelle(seite, "anna", DONNERSTAG).wait_for()
            self.assertEqual(len(self.gewaehlt(seite)), 2)
            seite.locator("#aktion").click()  # offene Vorschau
            seite.locator("#fenster[open]").wait_for()
            seite.evaluate(pruefen)
            self.assertTrue(seite.evaluate("() => window.altesProgramm"))
            self.assertTrue(seite.locator("#fenster[open]").is_visible())

    def test_neue_version_laedt_auch_nach_einer_pruefung_nach_ausnahme(self):
        # Review PR #83: Die laufende Prüfung sperrte das Neuladen weiter, obwohl längst die Übersicht offen war.
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
        seite.locator("#essen-neu-hinweis").get_by_text("nichts abzubestellen", exact=False).wait_for()
        seite.evaluate("() => { window.altesProgramm = true; }")
        with patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("async () => { await aktualisierenMitVersion(); }")  # in der Essen-Ansicht bleibt die Prüfung stehen
            seite.locator("#neue-version").wait_for()
            self.assertTrue(seite.evaluate("() => window.altesProgramm"))
            ansicht_oeffnen(seite, f"#/tag/{DONNERSTAG}")
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_neue_version_laedt_nicht_neu_solange_die_antwort_auf_eine_bestellung_fehlt(self):
        # Review PR #83: Nach Bestätigen, Schließen und Abwählen war das Neuladen erlaubt; Ausgang und Nachlesen wären verloren.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DONNERSTAG}")
        self.zelle(seite, "anna", DONNERSTAG).click()
        gehalten = []
        seite.route("**/api/essen/bestellen", lambda r: gehalten.append(r))
        seite.locator("#aktion").click()
        seite.locator("#fenster").get_by_role("button", name="1 Essen bestellen").click()
        seite.keyboard.press("Escape")
        seite.locator("#fenster[open]").wait_for(state="detached")
        seite.evaluate("async () => { (await import('/bestellung/zustand.js')).zustand.auswahl.clear(); }")
        seite.evaluate("() => { window.altesProgramm = true; }")
        with patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("async () => { await aktualisierenMitVersion(); }")
            seite.locator("#neue-version").wait_for()
            self.assertTrue(seite.evaluate("() => window.altesProgramm"))
        self.assertEqual(len(gehalten), 1)

    def test_neue_version_laedt_nicht_ohne_verbindung_neu(self):
        # Review PR #83: In der Essen-Ansicht lud die App ohne Verbindung neu und zeigte die Fehlerseite des Browsers.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DONNERSTAG}")
        kasten = self.zelle(seite, "anna", DONNERSTAG)
        kasten.click()
        seite.evaluate("() => { window.altesProgramm = true; }")
        with patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("async () => { await aktualisierenMitVersion(); }")
            seite.locator("#neue-version").wait_for()
            kasten.click()
            seite.context.set_offline(True)
            seite.evaluate("async () => { await aktualisierenMitVersion(); }")
            self.assertTrue(seite.evaluate("() => window.altesProgramm"))
            seite.context.set_offline(False)
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_neue_version_laedt_in_essen_auch_nach_einer_frueheren_stoerung_neu(self):
        # Review PR #83: Nach einer kurzen Störung in der Übersicht blieb ihr Merker stehen und sperrte das Neuladen in Essen.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/tag/{DONNERSTAG}")
        seite.context.set_offline(True)
        seite.evaluate("async () => { await aktualisieren(); }")
        seite.wait_for_function("() => zustand.standUngeprueft")
        seite.route("**/api/tag*", lambda r: r.abort())  # sonst holt die Übersicht ihren Stand manchmal noch vor dem Wechsel nach und der Merker ist weg
        seite.context.set_offline(False)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DONNERSTAG}")
        self.zelle(seite, "anna", DONNERSTAG).wait_for()
        self.assertTrue(seite.evaluate("() => zustand.standUngeprueft"))
        seite.unroute("**/api/tag*")
        seite.evaluate("() => { window.altesProgramm = true; }")
        with patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_neue_version_laedt_nicht_neu_solange_eine_aenderung_unterwegs_ist(self):
        # Auch aus einer schon verlassenen Ansicht: Das Neuladen bräche sie ab oder verlöre ihre Antwort und Folgeschritte.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/tag/{DONNERSTAG}")
        gehalten = []
        seite.route("**/api/essen/abschluesse/quittieren", lambda r: gehalten.append(r))
        seite.evaluate("""() => { window.altesProgramm = true;
            api('/api/essen/abschluesse/quittieren', { method: 'POST', body: '{}' }).catch(() => {}); }""")
        with patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("async () => { await aktualisierenMitVersion(); }")
            seite.locator("#neue-version").wait_for()
            self.assertTrue(seite.evaluate("() => window.altesProgramm"))
            gehalten.pop().continue_()
            seite.wait_for_function("() => !schreibend.size")
            seite.evaluate("() => { aktualisierenMitVersion(); }")
            seite.wait_for_function("() => !window.altesProgramm")

    def test_neue_version_laedt_je_version_nur_einmal_neu(self):
        # Kommt die Startseite weiter aus einem alten Stand, bleibt es beim Hinweis statt einer Schleife.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/tag/{DONNERSTAG}")
        seite.evaluate("() => { window.altesProgramm = true; }")
        with patch.object(server, "oberflaeche_version", return_value="neu-1"):
            seite.evaluate("() => sessionStorage.setItem('homebase-neu-geladen', 'neu-1')")
            seite.evaluate("async () => { await aktualisierenMitVersion(); }")
            seite.locator("#neue-version").wait_for()
            self.assertTrue(seite.evaluate("() => window.altesProgramm"))

    def test_ruecksprung_an_die_urspruengliche_stelle(self):
        # Das Essensfenster der Tagesansicht kann auch den Folgetag zeigen: Zurück geht es trotzdem zum angezeigten Tag.
        freitag = DONNERSTAG + timedelta(days=1)
        for ziel, knopf, tag, zurueck in ((f"#/tag/{DONNERSTAG}", '.kuerzel[aria-label^="Ben, Freitag"]', freitag, "‹ Zurück zum Tag"),
                                          (f"#/woche/{MONTAG}", '.kuerzel[aria-label^="Ben, Donnerstag"]', DONNERSTAG, "‹ Zurück zur Woche")):
            with self.subTest(ziel=ziel):
                seite = self.seite(HANDY)
                ansicht_oeffnen(seite, ziel)
                seite.locator(f"#inhalt {knopf}").first.scroll_into_view_if_needed()
                oben = seite.evaluate("() => window.scrollY")
                seite.locator(f"#inhalt {knopf}").first.click()
                seite.get_by_role("link", name="Mehrere Tage bestellen oder abbestellen").click()
                self.zelle(seite, "ben", tag).wait_for()
                seite.get_by_role("link", name=zurueck).click()
                seite.wait_for_function("(ziel) => document.getElementById('inhalt').dataset.route === ziel", arg=ziel)
                seite.wait_for_function("(oben) => Math.abs(window.scrollY - oben) <= 2", arg=oben)

    def test_noch_nicht_abgerufen_steht_am_handy_in_der_kopfzeile(self):
        # Rückmeldung des Nutzers vom 24.12.2026: Der kurze Text stand als eigene Zeile unter „Essen“. Lange Texte (Fehler) bleiben darunter.
        lage = """() => { const r = (e) => document.querySelector(e).getBoundingClientRect(), [k, h, s, a] = [".seitenkopf", ".seitenkopf h1", "#abrufstand", "#abrufen"].map((e) => r(`#essen-neu ${e}`));
          const titel = document.createRange(); titel.selectNodeContents(document.querySelector("#essen-neu .seitenkopf h1"));
          return { einzeilig: k.height <= h.height + 1.5 && titel.getClientRects().length === 1, daneben: s.left >= h.left && s.right <= a.left && s.top >= h.top && s.bottom <= h.bottom, darunter: s.top >= h.bottom,
            passt: document.documentElement.scrollWidth <= innerWidth }; }"""
        melden = """async (abruf) => { const { abrufstandZeigen } = await import("/bestellung/abruf.js"); abrufstandZeigen(abruf); }"""
        for breite in (320, 390):
            for ziel in ("#/organisieren/essen", f"#/organisieren/essen/{DONNERSTAG}?zurueck=tag&kind=anna"):
                with self.subTest(breite=breite, ziel=ziel):
                    seite = self.seite((breite, 800), person="mama")
                    ansicht_oeffnen(seite, ziel)
                    seite.locator("#abrufstand").get_by_text("Noch nicht abgerufen.").wait_for()
                    in_der_zeile = {"einzeilig": True, "daneben": True, "darunter": False, "passt": True}
                    self.assertEqual(seite.evaluate(lage), in_der_zeile)
                    seite.evaluate(melden, {"zustand": "fehler", "text": "MensaMax ist gerade nicht erreichbar. Bitte später noch einmal versuchen."})
                    self.assertEqual(seite.evaluate(lage), {"einzeilig": False, "daneben": False, "darunter": True, "passt": True})
                    seite.evaluate(melden, None)
                    self.assertEqual(seite.evaluate(lage), in_der_zeile)

    def test_automatischer_abruf_steht_am_handy_kurz_in_der_kopfzeile(self):
        # Entscheidung des Nutzers vom 24.12.2026. Der automatische Abruf liest zwei Wochen, die Liste zeigt vier: Die Kurzform nennt die gelesenen.
        jetzt = self.zustand.jetzt()
        self.abrufen(jetzt - timedelta(hours=1))
        for breite in (320, 390):
            for ziel in ("#/organisieren/essen", f"#/organisieren/essen/{DONNERSTAG}?zurueck=tag&kind=anna"):
                with self.subTest(breite=breite, ziel=ziel):
                    self.zustand.jetzt_fest = jetzt
                    seite = self.seite((breite, 800), person="mama")
                    ansicht_oeffnen(seite, ziel)
                    kurz, kopf, titel = seite.locator("#stand-kurz"), seite.locator("#essen-neu .seitenkopf"), seite.locator("#essen-neu .seitenkopf h1")
                    kurz.get_by_text("Stand 06:00 (KW 49–50)").wait_for()
                    einzeilig = lambda: kopf.bounding_box()["height"] <= titel.bounding_box()["height"] + 1.5  # noqa: E731
                    self.assertTrue(einzeilig())
                    kurz.click()
                    self.assertEqual(kurz.get_attribute("aria-expanded"), "true")
                    self.assertFalse(einzeilig())  # der ganze Text steht darunter
                    kurz.click()
                    # Nach dem nächsten Abgleich und an einem anderen Tag gilt dasselbe, mit Datum.
                    self.zustand.jetzt_fest = jetzt + timedelta(days=1)
                    seite.evaluate("async () => { await (await import('/essen-neu.js')).abgleichen(); }")
                    kurz.get_by_text("Stand 03.12., 06:00 (KW 49–50)").wait_for()
                    self.assertTrue(einzeilig())
                    self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_nach_krank_wird_die_abbestellung_nur_vorbereitet(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("anna", DIENSTAG), ("ben", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_formular(seite)
        seite.locator("#a-art").select_option("krank")
        ausnahme_kinder_waehlen(seite, "anna")
        ausnahme_tage_waehlen(seite, MONTAG.isoformat(), DIENSTAG.isoformat())
        seite.get_by_role("button", name="Weiter zur Vorschau").click()
        seite.get_by_label("Essen gleich abbestellen").uncheck()
        seite.get_by_role("button", name="Speichern", exact=True).click()
        seite.get_by_role("button", name="Abbestellung prüfen: Anna").click()
        seite.locator("#essen-neu-hinweis").get_by_text("2 Tage sind zum Abbestellen angehakt", exact=False).wait_for()
        self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}", f"anna|{DIENSTAG}"})
        self.assertEqual(self.aufklappen(seite, MONTAG).get_by_text("Krank", exact=False).all_inner_texts(), ["Anna: Krank"] * 2)
        self.assertNotIn(GEHEIM, seite.locator("#essen-neu").inner_text())
        self.assertEqual(self.anbieter.gesendet, [])

    def test_nach_dem_loeschen_von_krank_wird_das_bestellen_nur_vorbereitet(self):
        self.ausnahme(art="krank", kind="anna", von=MONTAG.isoformat(), bis=DIENSTAG.isoformat())
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ausnahme_loeschen(seite, seite.locator("ul.ausnahmen > li", has_text="Krank").first)
        seite.get_by_role("button", name="Essen wieder bestellen: Anna").click()
        self.zelle(seite, "anna", MONTAG).wait_for()
        seite.locator("#essen-neu-hinweis").get_by_text("2 Tage sind zum Bestellen angehakt", exact=False).wait_for()  # nicht schon „werden geladen …“
        self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}", f"anna|{DIENSTAG}"})  # nur Anna, nur diese Tage
        self.assertEqual(self.anbieter.gesendet, [])

    def test_bestellung_nach_fristende_gilt_nie_als_erledigt(self):
        # Review PR #67: Ohne wählbares Kästchen darf nicht „nichts abzubestellen“ stehen, solange die Bestellung besteht.
        self.anbieter.bestellt = {("anna", FREITAG), ("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        self.api("PUT", "/api/einstellungen", {"abbestellen_tage_vorher": 1, "abbestellen_bis": "00:01"})
        self.assertTrue(self.tag("anna", FREITAG)["frist_abbestellen_vorbei"])
        seite = self.seite(HANDY)
        hinweis = seite.locator("#essen-neu-hinweis")
        for bis, angehakt in ((FREITAG, "Kein Tag angehakt."), (MONTAG, "1 Tag ist zum Abbestellen angehakt.")):
            with self.subTest(bis=bis):
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{FREITAG}', '{bis}')")
                hinweis.get_by_text(angehakt, exact=False).wait_for()
                self.assertIn("Weiterhin bestellt: Anna Fr., 04.12. Die Abbestellfrist ist vorbei.", hinweis.inner_text())
                self.assertNotIn("nichts abzubestellen", hinweis.inner_text())
        # Ohne Bestellung bleibt es bei der Entwarnung.
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate("() => { document.querySelector('#fenster').close?.(); }")
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['ben'], '{DIENSTAG}', '{DIENSTAG}')")
        seite.get_by_role("button", name="Abbestellung prüfen, alte Auswahl aufheben").click()
        hinweis.get_by_text("nichts abzubestellen", exact=False).wait_for()

    def test_pruefung_nennt_tage_mit_laufendem_auftrag(self):
        # Review PR #89, Runde 1: Hier stand „Stand unbekannt. Bitte MensaMax abrufen“, obwohl gerade abbestellt wird.
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        with self.zustand.auftrag_laufend("anzeige-0001", [("anna", MONTAG), ("ben", MONTAG)], "abbestellen"):
            ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
            seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna', 'ben'], '{MONTAG}', '{MONTAG}')")
            hinweis = seite.locator("#essen-neu-hinweis")
            hinweis.get_by_text("Für 2 Tage läuft noch ein Auftrag.", exact=False).wait_for()
            self.assertNotIn("unbekannt", hinweis.inner_text())
            self.assertNotIn("nichts abzubestellen", hinweis.inner_text())

    def test_zweite_bestellung_einreihen_und_angehaltene_reihe_fortsetzen(self):
        # Kern 1.16.0: In Essen und über „Tag bearbeiten“ steht da, dass gewartet wird, und nach einer fehlenden Bestätigung geht es nur mit „Fortsetzen“ weiter.
        begonnen, weiter = threading.Event(), threading.Event()
        self.addCleanup(weiter.set)

        def buchen(*angaben, **weitere):
            if not begonnen.is_set():
                begonnen.set()
                weiter.wait(20)
            return self.anbieter(*angaben, **weitere)
        self.zustand.buchen_fn = buchen
        self.zustand._nachlesen_zeit = float("inf")  # der unklare Tag bleibt hier unklar
        self.anbieter.nach_senden_defekt = {("anna", MONTAG)}
        erste = threading.Thread(target=lambda: self.senden(("anna", MONTAG), anfrage_id="reihe-0001"), daemon=True)
        erste.start()
        self.assertTrue(begonnen.wait(15))
        tag = self.seite(HANDY)
        ansicht_oeffnen(tag, f"#/tag/{FREITAG}")
        tag.get_by_role("button", name="Tag bearbeiten").click()
        dialog = tag.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
        dialog.locator(".schnell > li", has_text=re.compile("Anna: (Nicht bestellt|Essen fehlt)")).get_by_role("button", name="Bestellen", exact=True).click()
        dialog.get_by_role("button", name="Jetzt bestellen").click()
        dialog.get_by_text("Anna: Wartet, bis die vorige Bestellung fertig ist").wait_for()
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DONNERSTAG}")
        self.zelle(seite, "ben", DONNERSTAG).click()
        seite.locator("#aktion").click()
        fenster = seite.locator("#fenster")
        fenster.get_by_text("Diese wird eingereiht und startet danach von selbst.", exact=False).wait_for()
        fenster.get_by_role("button", name="1 Essen bestellen").click()
        fenster.get_by_role("button", name="Eingereiht").wait_for()
        seite.keyboard.press("Escape")
        leiste = seite.locator("#bestellung-laeuft")
        self.assertEqual(leiste.get_by_text("Bestellung wartet").count(), 2)
        self.assertLessEqual(seite.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
        weiter.set()
        erste.join(15)
        dialog.get_by_text("Wartet. Die Reihe ist angehalten", exact=False).wait_for()  # die Punkte des Tages nennen es danach auch
        fortsetzen = leiste.get_by_role("button", name=re.compile("^Fortsetzen"))
        fortsetzen.wait_for()
        self.assertEqual(len(self.anbieter.gesendet), 1)
        heute = self.seite(HANDY)  # auch wer „Essen“ nicht öffnet, sieht, dass etwas zu tun ist
        ansicht_oeffnen(heute, f"#/tag/{FREITAG}")
        heute.get_by_text("Bitte unter „Essen“ fortsetzen oder abbrechen.", exact=False).first.wait_for()
        self.assertEqual(heute.evaluate("() => zuKlaeren(zustand.gezeichneteDaten.tag).filter((h) => h.text === 'Essen noch nicht bestellt').length"), 1)
        seite.context.set_offline(True)
        fortsetzen.evaluate("(k) => k.click()")
        leiste.get_by_text("Das Fortsetzen ist nicht angekommen", exact=False).wait_for()
        self.assertNotIn("nichts gesendet", leiste.inner_text())
        seite.context.set_offline(False)
        fortsetzen.click()
        leiste.wait_for(state="hidden")
        dialog.get_by_text("✓ Gebucht (von MensaMax bestätigt)").wait_for()
        self.assertEqual([(k, t) for k, t, _ in self.anbieter.gesendet], [("anna", MONTAG), ("anna", FREITAG), ("ben", DONNERSTAG)])

    def test_verlorene_antwort_nennt_weiter_dass_die_bestellung_wartet(self):
        # Review PR #90, Runde 1: Nach einer verlorenen Antwort (Handy gesperrt, Netzwechsel) hieß es nur noch „unklar“, auch bei angehaltener Reihe.
        def verlieren(route):
            wartend = threading.Thread(target=lambda: self.api("POST", "/api/essen/bestellen", json.loads(route.request.post_data)), daemon=True)
            wartend.start()
            self.addCleanup(wartend.join, 20)
            route.fulfill(status=524, content_type="text/html", body="Zeitlimit")
        with self.zustand.auftrag_laufend("auto-2026-12-07", [("ben", MONTAG)]):
            for ort in ("tag", "schnell"):
                with self.subTest(ort=ort):
                    seite = self.seite(HANDY)
                    seite.route("**/api/essen/bestellen", verlieren)
                    ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                    seite.get_by_role("button", name="Tag bearbeiten").wait_for()
                    if ort == "tag":
                        seite.get_by_role("button", name="Tag bearbeiten").click()
                        fenster = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
                        fenster.locator(".schnell > li", has_text=re.compile("Anna: (Nicht bestellt|Essen fehlt)")).get_by_role("button", name="Bestellen", exact=True).click()
                        fenster.get_by_role("button", name="Jetzt bestellen").click()
                    else:
                        seite.evaluate("""() => essenSchnell(essenTagSuchen("2026-12-04"), ["ben"], "bestellen", document.body)""")
                        fenster = seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember")
                        fenster.get_by_role("button", name="Bestellen", exact=True).click()
                    fenster.get_by_text("Keine lesbare Rückmeldung", exact=False).or_(fenster.get_by_text("Angekommen. Wartet", exact=False)).first.wait_for()
                    # Sonst fragt die Seite alle 20 Sekunden nach: hier so lange, bis der Auftrag in der Reihe steht.
                    seite.evaluate("""async () => {
                      for (let n = 0; n < 50 && !document.querySelector("dialog[open]")?.innerText.includes("Angekommen. Wartet"); n++) {
                        await offeneAuftraegeKlaeren();
                        await new Promise((f) => setTimeout(f, 100));
                      }}""")
                    fenster.get_by_text("Angekommen. Wartet, bis die vorige Bestellung fertig ist", exact=False).wait_for()
                    for b in self.zustand.bestellungen()["laufend"]:
                        if not b["automatik"]:
                            self.zustand.bestellung_abbrechen(b["id"])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_geschlossenes_fenster_ergebnis_steht_da_auch_wenn_die_antwort_haengt(self):
        # Review PR #104: Der Kreis verschwand, aber der fertige Auftrag galt weiter als Sache des geschlossenen Fensters.
        for ort, kind in (("tag", "anna"), ("schnell", "ben")):
            with self.subTest(ort=ort):
                self.stand_lesen(self.zustand.jetzt())
                gehalten = []
                seite = self.seite(HANDY)
                seite.route("**/api/essen/bestellen", lambda route: gehalten.append((route, route.fetch())))  # angekommen und fertig, nur die Antwort fehlt
                ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                if ort == "tag":
                    seite.get_by_role("button", name="Tag bearbeiten").click()
                    fenster = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
                    fenster.locator(".schnell > li", has_text=re.compile("Anna: (Nicht bestellt|Essen fehlt)")).get_by_role("button", name="Bestellen", exact=True).click()
                    fenster.get_by_role("button", name="Jetzt bestellen").click()
                else:
                    seite.evaluate("""() => essenSchnell(essenTagSuchen("2026-12-04"), ["ben"], "bestellen", document.body)""")
                    fenster = seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember")
                    fenster.get_by_role("button", name="Bestellen", exact=True).click()
                seite.wait_for_function("() => zustand.offeneAuftraege.size === 1")
                while not gehalten:
                    seite.wait_for_timeout(20)
                mitlesen = "async () => { await (await essenNeuLaden()).mitlesen(); }"
                hinweis = seite.locator("#ergebnis-hinweis [data-fertig]")
                seite.evaluate(mitlesen)
                self.assertEqual(hinweis.count(), 0)  # das offene Fenster zeigt den Ausgang selbst
                seite.evaluate("() => document.querySelector('dialog[open]').close()")
                seite.evaluate(mitlesen)
                hinweis.wait_for()
                seite.wait_for_function("(kind) => zustand.gezeichneteDaten.tag.kinder.find((k) => k.id === kind).essen.status === 'bestellt'", arg=kind)
                route, antwort = gehalten[0]
                with seite.expect_response("**/api/essen/bestellen"):
                    route.fulfill(response=antwort)
                seite.evaluate(mitlesen)
                self.assertEqual(hinweis.count(), 1)  # die späte Antwort meldet nichts doppelt und nimmt nichts weg
                self.api("POST", "/api/essen/abschluesse/quittieren", {"anfrage_id": hinweis.get_attribute("data-auftrag")})
        self.assertEqual(len(self.anbieter.gesendet), 2)

    def test_spaeter_abgelehnte_bestellung_nennt_den_grund_und_bleibt_sonst_in_essen_stehen(self):
        # Review PR #90, Runde 2: Lehnt homebase eine wartende Bestellung erst ab, wenn sie an der Reihe ist, stand da „Nicht angekommen“. Bei
        # geschlossenem Fenster galt der Hinweis als gezeigt, obwohl ihn niemand gesehen hatte.
        grund = "Die Reihe wurde für den Test beendet."

        def bestellen(route):
            anfrage = json.loads(route.request.post_data)["anfrage_id"]
            if antwort == "verloren":
                self.zustand.abschluss_merken(anfrage, server.HTTPStatus.CONFLICT, {"fehler": grund})
                route.fulfill(status=524, content_type="text/html", body="Zeitlimit")
            else:  # die Ablehnung kommt an, aber das Fenster ist schon zu
                gehalten.append((route, anfrage))
        for ort in ("tag", "schnell"):
            for antwort, offen in (("verloren", True), ("verloren", False), ("spaet", False)):
                with self.subTest(ort=ort, antwort=antwort, offen=offen):
                    self.zustand._abschluesse.clear()
                    gehalten = []
                    seite = self.seite(HANDY)
                    seite.route("**/api/essen/bestellen", bestellen)
                    fragen = []  # ohne offenes Fenster: das Nachfragen erst nach dem Schließen durchlassen
                    seite.route("**/api/essen/auftrag?*", lambda r: r.continue_() if offen or fragen else r.abort())
                    ansicht_oeffnen(seite, f"#/tag/{FREITAG}")
                    seite.get_by_role("button", name="Tag bearbeiten").wait_for()
                    if ort == "tag":
                        seite.get_by_role("button", name="Tag bearbeiten").click()
                        fenster = seite.get_by_role("dialog", name="Tag bearbeiten · Freitag, 4. Dezember")
                        fenster.locator(".schnell > li", has_text=re.compile("Anna: (Nicht bestellt|Essen fehlt)")).get_by_role("button", name="Bestellen", exact=True).click()
                        fenster.get_by_role("button", name="Jetzt bestellen").click()
                    else:
                        seite.evaluate("""() => essenSchnell(essenTagSuchen("2026-12-04"), ["ben"], "bestellen", document.body)""")
                        fenster = seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember")
                        fenster.get_by_role("button", name="Bestellen", exact=True).click()
                    if offen:
                        fenster.get_by_text(grund, exact=False).wait_for()
                        self.assertEqual(fenster.get_by_text("Nicht angekommen", exact=False).count(), 0)
                        seite.wait_for_function("async () => !(await api('/api/essen/status')).abschluesse.length")  # gezeigt, also erledigt
                        continue
                    if antwort == "verloren":
                        fenster.get_by_text("Keine lesbare Rückmeldung", exact=False).wait_for()
                    else:
                        seite.wait_for_function("() => zustand.offeneAuftraege.size === 1")
                    seite.evaluate("() => document.querySelector('dialog[open]').close()")
                    fragen.append(1)
                    if gehalten:
                        route, anfrage = gehalten[0]
                        self.zustand.abschluss_merken(anfrage, server.HTTPStatus.CONFLICT, {"fehler": grund})
                        route.fulfill(status=409, content_type="application/json", body=json.dumps({"fehler": grund}))
                    seite.wait_for_function("""async () => { await offeneAuftraegeKlaeren();
                      return [...zustand.offeneAuftraege.values()].every((a) => a.geklaertUm !== null); }""")
                    self.assertEqual([a["text"] for a in self.zustand.abschluesse()], [grund])
                    ansicht_oeffnen(seite, f"#/organisieren/essen/{FREITAG}")
                    seite.get_by_text("Eine Bestellung wurde nicht gesendet.", exact=False).or_(seite.locator("#abschluss-text")).first.wait_for()
        self.assertEqual(self.anbieter.gesendet, [])

    def test_schnellbestellung_am_essenssymbol_nennt_das_warten(self):
        with self.zustand.auftrag_laufend("auto-2026-12-07", [("ben", MONTAG)]):
            seite = self.seite(HANDY)
            ansicht_oeffnen(seite, f"#/woche/{MO}")
            seite.get_by_role("button", name=re.compile(r"^Anna, .*4\. Dezember: Nicht bestellt")).wait_for()
            seite.evaluate("""() => { const tag = zustand.gezeichneteDaten.tage.find((t) => t.datum === "2026-12-04"); essenSchnell(tag, ["anna"], "bestellen", document.body); }""")
            fenster = seite.get_by_role("dialog", name="Bestellen · Freitag, 4. Dezember")
            fenster.get_by_role("button", name="Bestellen", exact=True).click()
            fenster.get_by_text("Wartet, bis die vorige Bestellung fertig ist", exact=False).wait_for()
            fenster.get_by_role("button", name="Eingereiht").wait_for()
            self.assertEqual(self.anbieter.gesendet, [])
        fenster.get_by_text("✓ Anna: Bestellt").wait_for()
        self.assertEqual(fenster.locator("[data-wartet]").count(), 0)

    def test_abbrechen_ohne_verbindung_behauptet_nicht_es_sei_nichts_gesendet(self):
        # Review PR #89, Runde 1
        seite = self.seite(HANDY)
        with self.zustand.auftrag_laufend("anzeige-0001", [("anna", MONTAG), ("ben", MONTAG)]):
            ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
            leiste = seite.locator("#bestellung-laeuft")
            leiste.get_by_role("button", name="Abbrechen").wait_for()
            seite.context.set_offline(True)
            leiste.get_by_role("button", name="Abbrechen").evaluate("(k) => k.click()")  # auch wenn die Ansicht gerade gesperrt wird
            leiste.get_by_text("Das Abbrechen ist nicht angekommen", exact=False).wait_for()
            self.assertNotIn("nichts gesendet", leiste.inner_text())
            self.assertFalse(self.zustand.bestellungen()["laufend"][0]["abbruch"])

    def test_ohne_geladenen_stand_nie_entwarnung(self):
        # Review PR #67: Scheitert Status oder Übersicht, ist offen, ob etwas bestellt ist, auch wenn vorher schon ein Stand geladen war.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        stoerung = {"status": 503, "content_type": "application/json", "body": '{"fehler": "Testfehler"}'}
        for pfad, vorher in (("uebersicht", False), ("uebersicht", True), ("status", False), ("status", True)):
            with self.subTest(pfad=pfad, vorher=vorher):
                seite = self.seite(HANDY)
                hinweis = seite.locator("#essen-neu-hinweis")
                if vorher:
                    ansicht_oeffnen(seite, f"#/organisieren/essen/{DIENSTAG + timedelta(weeks=1)}")
                    ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                muster = f"**/api/essen/{pfad}*"
                seite.route(muster, lambda route: route.fulfill(**stoerung))
                seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
                hinweis.get_by_text("Stand unbekannt", exact=False).wait_for()
                self.assertNotIn("Laut letztem Stand", hinweis.inner_text())
                self.assertEqual(self.gewaehlt(seite), set())
                seite.unroute(muster)
                hinweis.get_by_role("button", name="Erneut prüfen").click()
                hinweis.get_by_text("1 Tag ist zum Abbestellen angehakt", exact=False).wait_for()
                self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}"})

    def test_vorhandene_auswahl_wird_nie_vermischt(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite()
        oeffnen = f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')"
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DIENSTAG}")
        self.zelle(seite, "ben", DIENSTAG).click()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(oeffnen)
        seite.locator("#vorhaben-behalten").wait_for()
        self.assertEqual(seite.locator("#fenster button:visible").all_inner_texts(), ["Auswahl behalten", "Abbestellung prüfen, alte Auswahl aufheben"])  # kein Kreuz daneben, Hauptaktion rechts
        seite.get_by_role("button", name="Auswahl behalten").click()
        self.assertEqual(self.gewaehlt(seite), {f"ben|{DIENSTAG}"})
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(oeffnen)
        seite.get_by_role("button", name="Abbestellung prüfen, alte Auswahl aufheben").click()
        seite.locator("#essen-neu-hinweis").get_by_text("1 Tag ist zum Abbestellen angehakt", exact=False).wait_for()
        self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}"})
        self.assertEqual(self.anbieter.gesendet, [])

    def test_ruhende_haekchen_mischen_sich_nie_unter_die_pruefung_nach_einer_ausnahme(self):
        # Kern 1.15.0: Häkchen auf Tagen in Arbeit ruhen. Erreicht der Auftrag dort nichts, dürfen sie nicht neben den Tagen der Ausnahme zurückkehren.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        mittwoch = DIENSTAG + timedelta(days=1)
        abgleichen = "async () => { const {ansichtAbgleichen} = await import('/bestellung/index.js'); await ansichtAbgleichen(true); }"
        for weitere in (False, True):  # ohne weitere Auswahl gibt es keine Rückfrage
            with self.subTest(weitere=weitere):
                seite = self.seite()
                ansicht_oeffnen(seite, f"#/organisieren/essen/{DIENSTAG}")
                self.zelle(seite, "anna", DIENSTAG).click()
                if weitere:
                    self.zelle(seite, "ben", DIENSTAG).click()
                with self.zustand.auftrag_laufend(f"anzeige-000{int(weitere)}", [("anna", DIENSTAG)]):
                    seite.evaluate(abgleichen)
                    self.auf_stand_warten(seite, "anna", DIENSTAG, "Wird bestellt")
                    ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                    seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{mittwoch}')")
                    if weitere:
                        seite.get_by_role("button", name="Abbestellung prüfen, alte Auswahl aufheben").click()
                    seite.locator("#essen-neu-hinweis").get_by_text("1 Tag ist zum Abbestellen angehakt", exact=False).wait_for()
                seite.evaluate(abgleichen)
                self.auf_stand_warten(seite, "anna", DIENSTAG, "Nicht bestellt")
                self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}"})

    def test_offline_ist_alles_unbekannt_und_gesperrt(self):
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite()
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.auf_stand_warten(seite, "anna", MONTAG, "Bestellt")
        seite.context.set_offline(True)
        seite.evaluate("() => route({ hintergrund: true })")
        self.auf_stand_warten(seite, "anna", MONTAG, "Stand unbekannt")
        seite.locator("#banner").get_by_text("Bestellen ist gesperrt", exact=False).wait_for()
        gesperrt = "() => Boolean(document.querySelector('#aktion').closest('[inert]'))"
        self.assertTrue(seite.evaluate(gesperrt))
        seite.context.set_offline(False)
        seite.evaluate("() => route({ hintergrund: true })")
        self.auf_stand_warten(seite, "anna", MONTAG, "Bestellt")
        self.assertTrue(seite.locator("#banner").is_hidden())
        self.assertFalse(seite.evaluate(gesperrt))
        # Review PR #77: Wer ohne Verbindung blättert, sieht nur die Meldung. Mit der Verbindung kommt die Liste von selbst zurück, im gewählten Zeitraum.
        seite.context.set_offline(True)
        seite.get_by_role("button", name="12 Wochen weiter").click()
        seite.locator("#essen-neu").get_by_role("button", name="Erneut laden").wait_for()
        seite.context.set_offline(False)
        seite.evaluate("() => route({ hintergrund: true })")
        self.zelle(seite, "anna", MONTAG + timedelta(weeks=12)).wait_for()

    def test_ohne_buchen_nur_ansehen(self):
        self.zustand.buchen = False
        seite = self.seite(HANDY, person="mama")
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.assertTrue(seite.locator("#essen-neu-lesen").is_visible())
        self.assertGreater(self.aufklappen(seite, MONTAG).locator("li").count(), 4)  # Gerichte lassen sich weiter ansehen
        self.assertFalse(seite.locator("#aktion").is_visible())
        # Ohne Aktionsleiste schwebt die Zeile mit dem Zeitraum allein über der Navigation, rundum abgerundet, und lässt sich bedienen.
        zeile = seite.locator("#wochenkarte")
        abstand = zeile.evaluate("(z) => document.querySelector('.handy-nav').getBoundingClientRect().top - z.getBoundingClientRect().bottom")
        self.assertTrue(4 <= abstand <= 16, abstand)
        ecken = zeile.evaluate("(z) => { const s = getComputedStyle(z); return [s.borderTopLeftRadius, s.borderBottomLeftRadius, s.borderBottomWidth]; }")
        self.assertEqual(ecken[0], ecken[1])
        self.assertEqual(ecken[2], "1px")
        seite.locator("#essen-neu .filterknopf").click()
        seite.locator("#essen-neu .filterfeld").wait_for()

    def test_ohne_buchen_ist_die_uebersicht_nur_anzeige(self):
        # Review PR #67: Tagesquadrate und Wochenwahl ließen sich im Lesemodus anwählen.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        self.zustand.buchen = False
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        quadrat = seite.locator(f'#essen-neu [data-quadrat="anna|{MONTAG}"]')
        knoepfe = seite.locator(".wochenbloecke button:not(.block-kopf)")
        quadrat.wait_for()

        def nur_anzeige():
            self.assertEqual(knoepfe.count(), 0)
            self.assertEqual(seite.locator(".wochenbloecke [aria-pressed]").count(), 0)
            self.assertIn("Bestellt", quadrat.get_attribute("title"))

        nur_anzeige()
        quadrat.click()
        self.assertEqual(seite.locator(".sq.gewaehlt[data-quadrat]").count(), 0)
        seite.evaluate("async () => { const {app} = await import('/bestellung/zustand.js'); await app.neuLaden(); }")
        nur_anzeige()  # auch nach dem Neuaufbau
        # Wird Buchen ein- und wieder ausgeschaltet, folgt die Übersicht; eine Auswahl von dazwischen bleibt nicht zurück.
        self.zustand.buchen = True
        seite.evaluate("() => { route({ hintergrund: true }); }")
        seite.locator(f'button[data-quadrat="anna|{MONTAG}"]').click()
        seite.locator(f'button[data-quadrat="anna|{MONTAG}"][aria-pressed=true]').wait_for()
        self.zustand.buchen = False
        seite.evaluate("() => { route({ hintergrund: true }); }")
        seite.locator(f'span[data-quadrat="anna|{MONTAG}"]').wait_for()
        nur_anzeige()
        self.assertEqual(seite.locator(".sq.gewaehlt[data-quadrat]").count(), 0)

    def test_noch_nicht_abrufbare_tage_nie_entwarnung(self):
        # Review PR #67: Hinter der Grenze von MensaMax (laufende Woche plus zwölf Wochen) ist der Stand offen. Der 15.03.2027 ist ein Montag.
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        hinweis = seite.locator("#essen-neu-hinweis")
        for von, bis, erwartet in (("2027-03-15", "2027-03-15", "Für 1 Tag ist der Stand unbekannt, weil MensaMax ihn noch nicht zeigt. Prüfen geht ab Mo., 21.12."),
                                   ("2027-03-15", "2027-03-22", "Prüfen geht ab Mo., 21.12. für die erste Woche, danach Woche für Woche."),
                                   (UNGELESEN.isoformat(), UNGELESEN.isoformat(), "Für 1 Tag ist der Stand unbekannt. Bitte MensaMax abrufen")):
            with self.subTest(von=von, bis=bis):
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{von}', '{bis}')")
                hinweis.get_by_text(erwartet, exact=False).wait_for()
                self.assertIn("Kein Tag angehakt.", hinweis.inner_text())
                self.assertNotIn("nichts abzubestellen", hinweis.inner_text())

    def test_betreuung_am_samstag_zaehlt_wie_ein_werktag(self):
        # Review PR #67: Ein geplanter, noch nicht gelesener Samstag fehlte in den offenen Tagen.
        version = copy.deepcopy(self.zustand.speicher.roh()["wochenrhythmus"][-1])
        version["kinder"]["anna"]["sa"] = copy.deepcopy(version["kinder"]["anna"]["fr"])
        self.zustand.speicher.rhythmus_speichern(version, self.zustand.jetzt())
        samstag, gelesen = date(2026, 12, 26), date(2026, 12, 12)
        self.ausnahme(art="krank", kind="anna", datum=samstag.isoformat())
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        self.assertEqual((self.tag("anna", samstag)["status"], self.tag("anna", samstag)["planhinweis"]), ("unbekannt", "Krank"))
        self.assertEqual(self.tag("anna", gelesen)["status"], "kein_angebot")
        seite = self.seite(HANDY)
        hinweis = seite.locator("#essen-neu-hinweis")
        # Ben hat samstags keine Betreuung, und Annas Samstag am 12.12. ist gelesen: Dort bleibt es bei der Entwarnung.
        for kind, tag, erwartet in (("anna", samstag, "Für 1 Tag ist der Stand unbekannt."), ("ben", samstag, "nichts abzubestellen"),
                                    ("anna", gelesen, "nichts abzubestellen")):
            with self.subTest(kind=kind, tag=tag):
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['{kind}'], '{tag}', '{tag}')")
                hinweis.get_by_text(erwartet, exact=False).wait_for()
                self.assertEqual("nichts abzubestellen" in hinweis.inner_text(), kind == "ben" or tag == gelesen)

    def test_zwoelf_wochen_uebersicht_zeigt_den_betreuten_samstag(self):
        # Review PR #67: Die Übersicht zeigte und wählte nur Montag bis Freitag (Bestellkern 1.4.1).
        version = copy.deepcopy(self.zustand.speicher.roh()["wochenrhythmus"][-1])
        version["kinder"]["anna"]["sa"] = copy.deepcopy(version["kinder"]["anna"]["fr"])
        self.zustand.speicher.rhythmus_speichern(version, self.zustand.jetzt())
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        samstag = date(2026, 12, 26)
        for groesse in ((320, 844), HANDY, PC):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                quadrat = seite.locator(f'[data-quadrat="anna|{samstag}"]')
                quadrat.click()
                self.assertIn("gewaehlt", quadrat.get_attribute("class"))
                self.assertLessEqual(seite.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)

    def test_kleinere_groessen_nur_am_handy_mit_persoenlichem_zugang(self):
        # Entscheidung des Nutzers vom 24.12.2026 („Stufe 2“): am PC und am Küchentablet, auch schmal, bleibt alles wie bisher.
        for groesse, rolle, person, soll in ((HANDY, test_api.ELTERN, "mama", (36, 32)), (PC, test_api.ELTERN, "mama", (44, 40)), ((700, 844), test_api.FAMILIE, None, (44, 40))):
            with self.subTest(groesse=groesse, rolle=rolle):
                seite = self.seite(groesse, rolle, person)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                knopf = seite.locator("#filter-umschalten" if groesse == HANDY else ".wochenwahl button").first
                self.assertEqual((round(knopf.bounding_box()["width"]), round(seite.locator("#aktion").bounding_box()["height"])), soll)
                self.assertLessEqual(seite.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)

    def test_text_der_leiste_sitzt_am_pc_und_kuechentablet_ohne_und_mit_auswahl_gleich(self):
        # Review PR #79: Die Regel .zeitraum aus app.css schob den Text ohne Auswahl nach unten, beim ersten Haken sprang die Leiste.
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        for groesse, rolle, person in ((PC, test_api.ELTERN, "mama"), ((1024, 768), test_api.FAMILIE, None)):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, rolle, person)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                text = seite.locator("#auswahlzahl.zeitraum")
                text.wait_for()
                masse = "() => { const r = (e) => document.querySelector(e).getBoundingClientRect(); return [r('.auswahlleiste').height, r('#auswahlzahl').top - r('.auswahlleiste').top]; }"
                ohne = seite.evaluate(masse)
                self.zelle(seite, "anna", MONTAG).click()
                seite.locator("#auswahlzahl:not(.zeitraum)").wait_for()
                for vorher, nachher in zip(ohne, seite.evaluate(masse)):
                    self.assertAlmostEqual(vorher, nachher, delta=1)

    def test_ergebnis_der_pruefung_folgt_dem_familienplan(self):
        # Review PR #67: Wird der ungelesene Samstag erst danach zum Betreuungstag, ändert sich sein Bestellstand nicht („unbekannt“), wohl aber die Aussage.
        samstag = date(2026, 12, 26)
        self.ausnahme(art="krank", kind="anna", datum=samstag.isoformat())
        seite = self.seite(HANDY)
        hinweis = seite.locator("#essen-neu-hinweis")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{samstag}', '{samstag}')")
        hinweis.get_by_text("nichts abzubestellen", exact=False).wait_for()
        version = copy.deepcopy(self.zustand.speicher.roh()["wochenrhythmus"][-1])
        version["kinder"]["anna"]["sa"] = copy.deepcopy(version["kinder"]["anna"]["fr"])
        self.zustand.speicher.rhythmus_speichern(version, self.zustand.jetzt())
        self.zustand.auffrischen()
        self.zustand.daten_neu_laden()
        seite.evaluate("() => { route({ hintergrund: true }); }")
        hinweis.get_by_text("Für 1 Tag ist der Stand unbekannt.", exact=False).wait_for()
        self.assertNotIn("nichts abzubestellen", hinweis.inner_text())

    def test_ergebnis_der_pruefung_folgt_dem_stand(self):
        # Review PR #67: „nichts abzubestellen“ blieb nach einem Verbindungsabbruch und nach einem neuen Stand mit Bestellung stehen.
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        hinweis = seite.locator("#essen-neu-hinweis")
        abgleich = "() => { route({ hintergrund: true }); }"
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
        hinweis.get_by_text("nichts abzubestellen", exact=False).wait_for()
        seite.context.set_offline(True)
        seite.evaluate(abgleich)
        hinweis.get_by_text("Stand unbekannt", exact=False).wait_for()
        self.assertNotIn("nichts abzubestellen", hinweis.inner_text())
        seite.context.set_offline(False)  # derselbe Stand wie vorher: Das Ergebnis gilt wieder
        seite.evaluate(abgleich)
        hinweis.get_by_text("nichts abzubestellen", exact=False).wait_for()
        self.anbieter.bestellt = {("ben", MONTAG)}  # betrifft die Prüfung nicht
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=15))
        seite.evaluate(abgleich)
        self.zelle(seite, "anna", MONTAG).wait_for()
        seite.locator(f'[data-quadrat="ben|{MONTAG}"].bestellt').wait_for()
        self.assertIn("nichts abzubestellen", hinweis.inner_text())
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=10))
        seite.evaluate(abgleich)
        hinweis.get_by_text("Kein Tag angehakt. Noch bestellt und nicht angehakt: Anna Mo., 07.12.", exact=False).wait_for()
        self.assertNotIn("nichts abzubestellen", hinweis.inner_text())
        hinweis.get_by_role("button", name="Erneut prüfen").click()
        hinweis.get_by_text("1 Tag ist zum Abbestellen angehakt", exact=False).wait_for()
        self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}"})
        # Die Zahl folgt der Auswahl: abgewählt, wieder angehakt (auch über die Übersicht).
        self.zelle(seite, "anna", MONTAG).click()
        hinweis.get_by_text("Kein Tag angehakt. Noch bestellt und nicht angehakt: Anna Mo., 07.12.", exact=False).wait_for()
        seite.locator(f'[data-quadrat="anna|{MONTAG}"]').click()
        hinweis.get_by_text("1 Tag ist zum Abbestellen angehakt", exact=False).wait_for()
        self.assertNotIn("nicht angehakt", hinweis.inner_text())

    def test_fenster_am_handy_ueber_die_ganze_breite_am_kuechentablet_in_der_mitte(self):
        # Am Handy stehen alle Fenster als Blatt am unteren Rand (app.css); die eigene Breite der Bestelloberfläche ließ rechts eine Lücke.
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        for rolle, breite in ((test_api.ELTERN, 320), (test_api.ELTERN, 390), (test_api.ELTERN, 700), (test_api.FAMILIE, 700)):
            with self.subTest(rolle=rolle, breite=breite):
                seite = self.seite((breite, 844), rolle)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "anna", MONTAG).click()
                for oeffnen, name in (("#aktion", "#fenster"),):
                    seite.locator(oeffnen).click()
                    fenster = seite.locator(f"{name}[open]")
                    fenster.wait_for()
                    seite.wait_for_function("() => document.getAnimations().length === 0")
                    box = fenster.bounding_box()
                    if rolle == test_api.ELTERN:
                        self.assertEqual((box["x"], box["width"], box["y"] + box["height"]), (0, breite, 844))
                    else:
                        self.assertAlmostEqual(box["x"], breite - box["x"] - box["width"], delta=1)
                        self.assertGreater(box["x"], 0)
                        self.assertLess(box["y"] + box["height"], 844)
                    self.assertTrue(fenster.evaluate("d => d.scrollWidth <= d.clientWidth"))
                    seite.keyboard.press("Escape")
                    fenster.wait_for(state="hidden")

    def ziehen(self, seite, fenster, weg):
        kopf = seite.locator(f"{fenster} h2").first.bounding_box()
        x, y = kopf["x"] + 5, kopf["y"] + 5
        seite.mouse.move(x, y)
        seite.mouse.down()
        for i in range(1, 9):
            seite.mouse.move(x, y + weg * i / 8)
        seite.mouse.up()
        seite.evaluate("() => new Promise((fertig) => setTimeout(fertig, 50))")  # geschlossen wird erst nach dem Loslassen

    def test_vorschau_laesst_sich_am_handy_wegziehen(self):
        # Review PR #67: Die neuen Fenster standen als Blatt unten, reagierten aber nicht auf das Ziehen am Kopf (DESIGN.md, „Bewegungen“).
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        # Bis 640 px zieht der Bestellkern, darüber bis 759 px homebase (Handy quer); am Küchentablet bleiben Fenster in der Mitte stehen.
        for rolle, groesse, zu in ((test_api.ELTERN, HANDY, True), (test_api.ELTERN, (700, 844), True), (test_api.FAMILIE, HANDY, False),
                                   (test_api.FAMILIE, (700, 844), False)):
            with self.subTest(rolle=rolle, groesse=groesse):
                seite = self.seite(groesse, rolle)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "anna", MONTAG).click()
                for oeffnen, name in (("#aktion", "#fenster"),):
                    seite.locator(oeffnen).click()
                    seite.locator(f"{name}[open]").wait_for()
                    seite.wait_for_function("() => document.getAnimations().length === 0")
                    self.ziehen(seite, name, 200)
                    self.assertEqual(seite.locator(name).evaluate("d => d.open"), not zu)
                    if not zu:
                        seite.keyboard.press("Escape")
                    seite.locator(name).wait_for(state="hidden")
        # Abgewählte Tage: Wie bei Escape kommt erst die Rückfrage, und die Vorschau bleibt offen.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.zelle(seite, "anna", MONTAG).click()
        seite.locator("#aktion").click()
        seite.locator("#fenster[open]").wait_for()
        seite.wait_for_function("() => document.getAnimations().length === 0")
        seite.locator("#fenster .v-abwahl").first.uncheck()
        self.ziehen(seite, "#fenster", 200)
        frage = seite.locator("#abwahl-frage[open]")
        frage.wait_for()
        self.assertTrue(seite.locator("#fenster").evaluate("d => d.open"))
        # Auch die Rückfrage lässt sich wegziehen und führt wie Escape zur Vorschau zurück (Review PR #67); ein kurzer Zug schließt sie nicht.
        seite.wait_for_function("() => document.getAnimations().length === 0")
        self.ziehen(seite, "#abwahl-frage", 20)
        self.assertEqual(frage.count(), 1)
        self.ziehen(seite, "#abwahl-frage", 200)
        self.assertEqual(seite.locator("#abwahl-frage").count(), 0)
        self.assertTrue(seite.locator("#fenster").evaluate("d => d.open"))
        self.assertFalse(seite.locator("#fenster .v-abwahl").first.is_checked())
        self.ziehen(seite, "#fenster", 200)  # eine neue Rückfrage: auch sie ist angebunden
        frage.wait_for()
        seite.wait_for_function("() => document.getAnimations().length === 0")
        self.ziehen(seite, "#abwahl-frage", 200)
        self.assertEqual(seite.locator("#abwahl-frage").count(), 0)
        self.ziehen(seite, "#fenster", 200)
        frage.get_by_role("button", name="Bisherige Auswahl behalten").click()
        seite.locator("#fenster").wait_for(state="hidden")
        self.assertIn(f"anna|{MONTAG}", self.gewaehlt(seite))
        self.assertEqual(self.anbieter.gesendet, [])

    def test_vorschau_ist_dieselbe_wochenliste_mit_kosten_und_abweichungen(self):
        from playwright.sync_api import expect
        # Wunsch des Nutzers vom 24.12.2026 (Bestellkern 1.11.0): Am Handy passen drei Wochen für zwei Kinder in ein Fenster.
        self.anbieter.preise = {MONTAG + timedelta(days=2): 450}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        for groesse in (HANDY, (1200, 800)):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                for kind in ("anna", "ben"):
                    for tag in range(3):
                        self.zelle(seite, kind, MONTAG + timedelta(days=tag)).click()
                seite.locator("#aktion").click()
                fenster = seite.locator("#fenster[open]")
                fenster.wait_for()
                expect(fenster.locator("[data-tag]")).to_have_count(6)
                expect(fenster.locator(".v-grund")).to_have_text("Tagesessen Kita · je 3,80 €")
                expect(fenster.locator(".v-hinweise li")).to_contain_text(["4,50 € statt sonst 3,80 €"])
                expect(fenster.locator(".v-summe")).to_have_text("6 Essen · 24,20 €")
                self.assertLess(fenster.locator(".wochenblock").bounding_box()["height"], 200)
                self.assertTrue(fenster.locator(".v-liste").evaluate("l => l.scrollWidth <= l.clientWidth"))
                fenster.locator("[data-tag]").first.click()
                expect(seite.locator("#bestaetigen")).to_have_text("5 Essen bestellen (20,40 €)")
        self.assertEqual(self.anbieter.gesendet, [])

    def test_wischen_blaettert_den_zeitraum(self):
        from playwright.sync_api import expect
        # Wunsch des Nutzers vom 24.12.2026 (Bestellkern 1.12.0): links weiter, rechts zurück, am Handy und am Küchentablet.
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        for groesse in (HANDY, TABLET):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, rolle=test_api.FAMILIE if groesse == TABLET else test_api.ELTERN)
                seite.emulate_media(reduced_motion="no-preference")
                ansicht_oeffnen(seite, "#/organisieren/essen")
                cdp = seite.context.new_cdp_session(seite)
                cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
                erste = seite.locator("#essen-neu [data-montag]").first
                expect(erste).to_have_attribute("data-montag", MO.isoformat())
                for dx, montag in ((-200, MO + timedelta(weeks=12)), (200, MO)):
                    kasten = seite.locator(".wochenliste").bounding_box()
                    x, y = kasten["x"] + kasten["width"] / 2, kasten["y"] + 120
                    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
                    for n in range(1, 9):
                        seite.wait_for_timeout(16)  # Abstand zweier Bilder, wie bei einem Finger
                        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x + dx * n / 8, "y": y}]})
                    self.assertLessEqual(seite.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
                    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                    expect(erste).to_have_attribute("data-montag", montag.isoformat())
                    seite.wait_for_function("() => !document.querySelector('.wochenliste').getAnimations().length")
                self.assertEqual(self.gewaehlt(seite), set())
        self.assertEqual(self.anbieter.gesendet, [])

    def test_wegziehen_ohne_requestclose_im_browser(self):
        # Review PR #71: Ohne requestClose() blieben Fenster am Handy nach dem Wegziehen offen und verschoben (Bestellkern 1.4.3).
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        for groesse in (HANDY, (700, 844)):  # Bestellkern und homebase
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse)
                seite.evaluate("() => { delete HTMLDialogElement.prototype.requestClose; }")
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "anna", MONTAG).click()
                for oeffnen, name in (("#aktion", "#fenster"),):
                    seite.locator(oeffnen).click()
                    seite.locator(f"{name}[open]").wait_for()
                    seite.locator("#fenster .v-abwahl").first.uncheck()
                    seite.wait_for_function("() => document.getAnimations().length === 0")
                    self.ziehen(seite, name, 200)
                    self.assertEqual(seite.locator(name).evaluate("d => [d.open, d.style.translate]"), [True, ""])
                seite.locator("#abwahl-frage[open]").wait_for()  # die Rückfrage nach abgewählten Tagen bleibt erhalten

    def test_alte_tafel_nimmt_beim_laden_der_vorauswahl_keine_haken_an(self):
        # Review PR #67: Ein Tipp auf Bens Tag, während die Vorauswahl für Anna noch lädt, kam unbemerkt zur Abbestellung hinzu.
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        anfragen, gehalten, frei = [], [], []

        def halten(route):
            anfragen.append(route)
            if len(anfragen) == 1 or frei:
                route.continue_()
            else:
                gehalten.append(route)

        seite.route("**/api/essen/uebersicht?*", halten)
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
        hinweis = seite.locator("#essen-neu-hinweis")
        hinweis.get_by_text("Die Tage der Ausnahme werden geladen", exact=False).wait_for()
        ben = self.zelle(seite, "ben", MONTAG)
        ben.scroll_into_view_if_needed()
        kasten = ben.bounding_box()
        seite.mouse.click(kasten["x"] + kasten["width"] / 2, kasten["y"] + kasten["height"] / 2)
        self.assertEqual(self.gewaehlt(seite), set())
        self.assertTrue(gehalten)
        frei.append(True)
        while gehalten:
            gehalten.pop().continue_()
        hinweis.get_by_text("1 Tag ist zum Abbestellen angehakt", exact=False).wait_for()
        seite.locator("#aktion").click()
        vorschau = seite.locator("#fenster")
        vorschau.get_by_text("Anna", exact=False).first.wait_for()
        self.assertNotIn("Ben", vorschau.inner_text())
        # Danach ist die Liste wieder bedienbar.
        seite.keyboard.press("Escape")
        self.zelle(seite, "anna", MONTAG).click()
        hinweis.get_by_text("Kein Tag angehakt.", exact=False).wait_for()

    def test_pruefung_nach_ausnahme_betrifft_nur_deren_kinder(self):
        # Review PR #67: Ohne Bestellung für Anna bot die Leiste Bens Essen zum Abbestellen an. Ohne Auswahl bietet sie jetzt gar nichts an.
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        self.ausnahme(art="krank", kind="anna", datum=MONTAG.isoformat())
        for vorher in (False, True):
            with self.subTest(schon_geladen=vorher):
                seite = self.seite(HANDY)
                if vorher:
                    ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                    self.zelle(seite, "ben", MONTAG).wait_for()
                    ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
                seite.locator("#essen-neu-hinweis").get_by_text("nichts abzubestellen", exact=False).wait_for()
                self.assertTrue(seite.locator("#aktion").is_disabled())
                self.assertNotIn("Ben", seite.locator("#auswahlsumme").inner_text())
                self.assertTrue(seite.evaluate("() => document.querySelector('#modus-abbestellen').disabled"))
                # Beim nächsten gewöhnlichen Öffnen ist Ben wieder da, und nichts wird von selbst zum Abbestellen angeboten.
                ansicht_oeffnen(seite, f"#/woche/{MONTAG}")
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "ben", MONTAG).wait_for()
                self.assertNotIn("abbestellen", seite.locator("#aktion").inner_text())
                self.assertEqual(seite.locator("#essen-neu [data-montag]").count(), 12)  # Zeitraum wie vor der Prüfung

    def test_offene_tage_des_zeitraums_ohne_einzelne_haken(self):
        # Rückmeldung des Nutzers vom 23.12.2026: Mehrere Wochen waren nur Tag für Tag wählbar. Ohne Haken gelten alle offenen Tage der gezeigten Wochen.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/essen")
        self.zelle(seite, "anna", MONTAG).wait_for()
        def bestellbar():
            return int(re.search(r"\d+", seite.locator("#aktion").inner_text()).group())
        alle = bestellbar()
        seite.locator("#filter-umschalten").click()
        # Das Feld liegt über der Liste und bleibt über Navigation und Leiste bedienbar.
        self.assertTrue(seite.evaluate("""() => { const r = document.querySelector('#zeitraum-wahl').getBoundingClientRect();
            return document.elementFromPoint(r.left + 20, r.top + r.height / 2).closest('#filterfeld') !== null; }"""))
        seite.locator('#zeitraum-wahl .chip:has(input[value="2"])').click()
        seite.wait_for_function("() => document.querySelectorAll('#essen-neu [data-montag]').length === 2")
        self.assertGreater(bestellbar(), 0)
        self.assertLess(bestellbar(), alle)
        # Der gewählte Zeitraum bleibt beim nächsten Öffnen.
        ansicht_oeffnen(seite, f"#/woche/{MONTAG}")
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.assertEqual(seite.locator("#essen-neu [data-montag]").count(), 2)
        self.assertEqual(self.anbieter.gesendet, [])

    def test_eigener_zeitraum_bleibt_beim_wechsel_des_bereichs(self):
        # Review PR #77: Begann er nicht an einem Montag, verwarf ihn das gemeinsame Datum. Die Leiste meinte danach andere Tage.
        seite = self.seite(PC)
        seite.clock.set_fixed_time(self.zustand.jetzt())  # das gemeinsame Datum richtet sich nach der Uhr des Browsers
        ansicht_oeffnen(seite, "#/organisieren/essen")
        self.zelle(seite, "anna", MONTAG).wait_for()
        von, bis = MONTAG + timedelta(days=2), MONTAG + timedelta(days=10)
        seite.locator("#eigener-zeitraum").click()
        seite.locator(f'[data-kal="{von}"]').click()
        seite.locator(f'[data-kal="{bis}"]').click()
        seite.locator("#kal-uebernehmen").click()
        wahl = "() => document.querySelector('#eigener-zeitraum').innerText"
        seite.wait_for_function(f"() => ({wahl})().startsWith('Eigener Zeitraum:')")
        gewaehlt = seite.evaluate(wahl)
        for bereich in ("Ausnahmen", "[data-nav=uebersicht]:visible"):
            with self.subTest(bereich=bereich):
                if bereich == "Ausnahmen":
                    seite.locator(".unter-reiter").get_by_text(bereich).click()
                    seite.locator("#ausnahme-neu").wait_for()
                    seite.locator(".unter-reiter").get_by_text("Essen").click()
                else:
                    seite.locator(bereich).first.click()
                    seite.locator("#essen-neu").wait_for(state="detached")
                    seite.locator("[data-nav=organisieren]:visible").first.click()
                self.zelle(seite, "anna", von).wait_for()
                self.assertEqual(seite.evaluate(wahl), gewaehlt)

    def filter_stellen(self, seite):
        """Zwei Wochen, ohne Ben und ohne Freitag."""
        seite.locator('#zeitraum-wahl .chip:has(input[value="2"])').click()
        seite.wait_for_function("() => document.querySelectorAll('#essen-neu [data-montag]').length === 2")
        seite.locator("#filterfeld").get_by_text("Ben", exact=True).click()
        seite.locator('.chip:has([data-wochentag="fr"])').click()

    def filterstand(self, seite):
        return seite.evaluate("""async () => { const { zustand: z } = await import('/bestellung/index.js');
            return [z.von, z.spanne, z.eigen, [...z.kinderAus], [...z.wochentageAus]]; }""")

    def test_zeitraum_und_filter_bleiben_beim_neuladen(self):
        # Rückmeldung des Nutzers vom 25.12.2026: Nach dem Aktualisieren der Seite waren die Filter weg.
        seite = self.seite(PC)
        seite.clock.set_fixed_time(self.zustand.jetzt())
        ansicht_oeffnen(seite, "#/organisieren/essen")
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.filter_stellen(seite)
        self.zelle(seite, "anna", MONTAG).click()
        gestellt = [MO.isoformat(), 2, None, ["ben"], ["fr"]]
        self.assertEqual(self.filterstand(seite), gestellt)
        for _ in range(2):
            seite.reload()
            self.zelle(seite, "anna", MONTAG).wait_for()
            self.assertEqual(self.filterstand(seite), gestellt)
            self.assertEqual(seite.locator("#essen-neu [data-montag]").count(), 2)
            self.assertFalse(seite.locator('[data-wochentag="fr"]').is_checked())
            self.assertEqual(self.gewaehlt(seite), set())
        # Weitergeblättert und mit eigenem Zeitraum
        seite.get_by_role("button", name="2 Wochen weiter").click()
        self.zelle(seite, "anna", MO + timedelta(weeks=2)).wait_for()
        seite.reload()
        self.zelle(seite, "anna", MO + timedelta(weeks=2)).wait_for()
        self.assertEqual(self.filterstand(seite), [(MO + timedelta(weeks=2)).isoformat(), 2, None, ["ben"], ["fr"]])
        von, bis = MONTAG + timedelta(days=2), MONTAG + timedelta(days=10)
        seite.locator("#eigener-zeitraum").click()
        seite.locator(f'[data-kal="{von}"]').click()
        seite.locator(f'[data-kal="{bis}"]').click()
        seite.locator("#kal-uebernehmen").click()
        self.zelle(seite, "anna", von).wait_for()
        seite.reload()
        self.zelle(seite, "anna", von).wait_for()
        self.assertEqual(self.filterstand(seite), [MONTAG.isoformat(), 2, {"von": von.isoformat(), "bis": bis.isoformat()}, ["ben"], ["fr"]])
        self.assertEqual(self.anbieter.gesendet, [])

    def test_kalender_bleibt_bei_grosser_schrift_im_niedrigen_fenster_bedienbar(self):
        # Codex-Review von PR #105: Der Fuß verdeckte an jeder Scrollposition alle Tage. Den Ablauf prüft LunchLoop, hier zählt die Gestaltung von homebase.
        seite = self.seite(PC)
        seite.clock.set_fixed_time(self.zustand.jetzt())
        ansicht_oeffnen(seite, "#/organisieren/essen")
        self.zelle(seite, "anna", MONTAG).wait_for()
        seite.locator("#eigener-zeitraum").click()
        seite.evaluate("document.documentElement.style.setProperty('font-size', '200%', 'important')")
        seite.set_viewport_size({"width": 390, "height": 300})
        seite.wait_for_function("() => document.getAnimations().length === 0 && document.querySelector('#kalender .mitlaufend')")
        frei, alle = seite.evaluate("""() => { const f = document.querySelector('#kalender'), alle = [...f.querySelectorAll('[data-kal]:not(:disabled)')], frei = new Set();
          for (let y = 0; y <= f.scrollHeight; y += 20) { f.scrollTop = y;
            for (const e of alle) { const r = e.getBoundingClientRect(); if (e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))) frei.add(e); } }
          f.scrollTop = 0; return [frei.size, alle.length]; }""")
        self.assertEqual((frei, alle > 20), (alle, True))
        seite.locator("#kalender").get_by_role("button", name="Fenster schließen").click()
        seite.wait_for_function("() => !document.querySelector('#kalender').open")

    def test_neuladen_nach_dem_ruecksprunglink_behaelt_die_filter(self):
        # Review PR #88: Die Adresse nennt Kind und Tag; beim Neuladen schaltete sie beide wieder ein.
        seite = self.seite(PC)
        adresse = f"#/organisieren/essen/{MONTAG}?zurueck=heute&kind=ben"
        ansicht_oeffnen(seite, adresse)
        self.zelle(seite, "ben", MONTAG).wait_for()
        seite.locator("#filterfeld").get_by_text("Ben", exact=True).click()
        seite.locator('.chip:has([data-wochentag="mo"])').click()
        for _ in range(2):
            seite.reload()
            self.zelle(seite, "anna", DIENSTAG).wait_for()
            self.assertEqual(self.filterstand(seite)[3:], [["ben"], ["mo"]])
        ansicht_oeffnen(seite, "#/heute")
        ansicht_oeffnen(seite, adresse)  # der Link selbst zeigt Kind und Tag weiterhin immer
        self.zelle(seite, "ben", MONTAG).wait_for()
        self.assertEqual(self.filterstand(seite)[3:], [[], []])
        # Auch, wenn homebase dazwischen neu geöffnet wurde und die Ansicht erst mit dem Link lädt.
        seite.locator("#filterfeld").get_by_text("Ben", exact=True).click()
        seite.locator('.chip:has([data-wochentag="mo"])').click()
        seite.goto("about:blank")
        seite.goto(f"http://127.0.0.1:{self.port}/")
        seite.get_by_role("heading", name="Heute").wait_for()
        self.assertIn(adresse, seite.evaluate("sessionStorage.getItem('homebase-essen-wahl')"))
        ansicht_oeffnen(seite, adresse)
        self.zelle(seite, "ben", MONTAG).wait_for()
        self.assertEqual(self.filterstand(seite)[3:], [[], []])

    def test_neuladen_waehrend_einer_pruefung_behaelt_die_filter_davor(self):
        seite = self.seite(PC)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.filter_stellen(seite)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(f"() => essenZeitraumOeffnen('bestellen', ['ben'], '{MONTAG}', '{MONTAG}')")
        seite.locator("#essen-neu-hinweis").get_by_text("zum Bestellen angehakt", exact=False).wait_for()
        seite.reload()
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.assertEqual(self.filterstand(seite), [MONTAG.isoformat(), 2, None, ["ben"], ["fr"]])

    def test_gemerkte_filter_gelten_nur_fuer_dieselbe_anmeldung(self):
        seite = self.seite(PC)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.filter_stellen(seite)
        seite.reload()
        self.zelle(seite, "anna", MONTAG).wait_for()
        gemerkt = seite.evaluate("() => sessionStorage.getItem('homebase-essen-wahl')")
        self.assertIn("ben", gemerkt)
        seite.evaluate("() => abmelden()")
        seite.get_by_label("Zugangscode").wait_for()
        self.assertIsNone(seite.evaluate("() => sessionStorage.getItem('homebase-essen-wahl')"))
        vorgabe = [MONTAG.isoformat(), 12, None, [], []]
        # Fremde oder unbrauchbare Angaben im Speicher ändern nichts und stören nicht.
        for nr, wert in enumerate((gemerkt, "kaputt", json.dumps({"wer": "familie|", "von": "morgen", "spanne": 99}))):
            with self.subTest(wert=wert):
                seite.evaluate("(w) => sessionStorage.setItem('homebase-essen-wahl', w)", wert)
                if not nr:
                    seite.evaluate("() => { location.hash = '#/heute'; }")
                    self.browser_anmelden(seite, test_api.FAMILIE)
                else:
                    ansicht_oeffnen(seite, "#/heute")
                    # Danach schreibt die Seite beim Verlassen nichts mehr: Der Wert steht genau so da.
                    seite.evaluate("(w) => { sessionStorage.setItem('homebase-essen-wahl', w); Storage.prototype.setItem = Storage.prototype.removeItem = () => {}; }", wert)
                    seite.reload()
                    seite.locator("#inhalt[data-route]").wait_for(state="attached")
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "anna", MONTAG).wait_for()
                self.assertEqual(self.filterstand(seite), vorgabe)

    def test_nach_einer_pruefung_gelten_zeitraum_und_filter_wie_davor(self):
        # Review PR #77: Eine vergangene Ausnahme direkt nach einer anderen Prüfung behielt deren Tage und Kinder.
        self.anbieter.bestellt = {("ben", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
        seite.locator("#essen-neu-hinweis").get_by_text("nichts abzubestellen", exact=False).wait_for()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate("() => essenZeitraumOeffnen('abbestellen', ['ben'], '2026-11-02', '2026-11-02')")
        seite.locator("#essen-neu-hinweis").get_by_text("liegt in der Vergangenheit", exact=False).wait_for()
        self.assertEqual(seite.locator("#essen-neu [data-montag]").count(), 12)
        self.assertIn("Anna, Ben", seite.locator("#filter-umschalten").get_attribute("aria-label"))
        # Beginnt während einer Prüfung eine neue Woche, beginnt die Liste danach mit ihr.
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DONNERSTAG}")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
        seite.locator("#essen-neu-hinweis").get_by_text("nichts abzubestellen", exact=False).wait_for()
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        dienstag = self.zustand.jetzt() + timedelta(days=5)
        self.zustand.jetzt = lambda: dienstag
        self.zustand.auffrischen()
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{DONNERSTAG}', '{DONNERSTAG}')")
        self.zelle(seite, "anna", DONNERSTAG).wait_for()
        seite.wait_for_function("() => !document.querySelector('#essen-neu').inert && !document.querySelector('#essen-neu-hinweis').innerText.includes('geladen')")
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        ansicht_oeffnen(seite, f"#/organisieren/essen/{DIENSTAG}")
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.assertEqual(seite.locator("#essen-neu [data-montag]").first.get_attribute("data-montag"), MONTAG.isoformat())

    def test_gemeinsames_datum_folgt_dem_blaettern_aus_der_vergangenheit(self):
        # Review PR #77: Einmal zurückgeblättert, zeigten „Übersicht“ und „Ausnahmen“ auch nach „Heute“ weiter auf die vergangene Woche.
        seite = self.seite(HANDY)
        seite.clock.set_fixed_time(self.zustand.jetzt())
        ansicht_oeffnen(seite, "#/organisieren/essen")
        self.zelle(seite, "anna", MONTAG).wait_for()
        ziel = "() => document.querySelector('.unter-reiter a[href^=\"#/organisieren/ausnahmen\"]').getAttribute('href')"
        seite.get_by_role("button", name="12 Wochen zurück").click()
        seite.wait_for_function(f"() => ({ziel})().endsWith('2026-09-07')")
        seite.locator("#heute-sprung").click()
        seite.wait_for_function(f"() => ({ziel})() === '#/organisieren/ausnahmen'")
        # Review PR #77: Als Datum gilt heute, nicht der Montag der Liste; eine neue Ausnahme begänne sonst in der Vergangenheit.
        seite.locator(".unter-reiter").get_by_role("link", name="Ausnahmen").click()
        seite.wait_for_function(f"() => [...document.querySelectorAll('input[type=date]')].some((f) => f.value === '{self.zustand.jetzt().date()}')")
        # Steht die laufende Woche schon in der Liste, scrollt „Heute“ nur. Das Datum gilt trotzdem als zurückgesetzt.
        ansicht_oeffnen(seite, "#/organisieren/essen/2026-12-23")
        seite.locator("#heute-sprung").click()
        seite.wait_for_function(f"() => ({ziel})() === '#/organisieren/ausnahmen'")
        self.assertEqual(seite.evaluate("location.hash"), "#/organisieren/essen")

    def test_gescheiterte_pruefung_laeuft_mit_der_verbindung_noch_einmal(self):
        # Review PR #77: Scheiterte schon das erste Laden, kam die Liste ohne den Kinderfilter zurück und bot auch Bens Essen an.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        for abgleich in ("route", "knopf"):
            with self.subTest(abgleich=abgleich):
                seite.route("**/api/essen/uebersicht*", lambda r: r.fulfill(status=503, content_type="application/json", body='{"fehler": "Gestört"}'))
                seite.evaluate(f"() => essenZeitraumOeffnen('bestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
                seite.locator("#essen-neu-hinweis").get_by_text("Stand unbekannt", exact=False).wait_for()
                erneut = seite.locator("#essen-neu").get_by_role("button", name="Erneut laden")
                erneut.focus()
                seite.evaluate("() => route({ hintergrund: true })")  # scheitert wieder: Der Fokus bleibt auf dem Knopf
                seite.wait_for_function("() => document.activeElement.closest('#essen-neu') && !document.querySelector('#essen-neu').inert")
                self.assertEqual(seite.evaluate("document.activeElement.innerText"), "Erneut laden")
                seite.unroute("**/api/essen/uebersicht*")
                if abgleich == "route":
                    seite.evaluate("() => route({ hintergrund: true })")
                else:
                    erneut.click()
                seite.locator("#essen-neu-hinweis").get_by_text("1 Tag ist zum Bestellen angehakt", exact=False).wait_for()
                self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}"})
                self.assertNotIn("Ben", seite.locator("#filter-umschalten").inner_text())
                seite.reload()
                seite.locator("#inhalt[data-route]").wait_for(state="attached")
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")

    def test_unterbrochenes_oeffnen_kommt_beim_gewuenschten_tag_an(self):
        # Review PR #77: Scheiterte das Laden beim Öffnen mit einem späteren Tag, zeigte die Liste danach die laufenden Wochen und verschob das gemeinsame Datum.
        fern = MONTAG + timedelta(weeks=6)
        for stelle in ("status", "uebersicht"):
            for weg in ("abgleich", "knopf"):
                with self.subTest(stelle=stelle, weg=weg):
                    seite = self.seite(HANDY)
                    seite.clock.set_fixed_time(self.zustand.jetzt())
                    ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                    seite.route(f"**/api/essen/{stelle}*", lambda r: r.fulfill(status=503, content_type="application/json", body='{"fehler": "Gestört"}'))
                    seite.evaluate(f"() => {{ location.hash = '#/organisieren/essen/{fern}?zurueck=tag&kind=anna'; }}")
                    erneut = seite.locator("#essen-neu").get_by_role("button", name="Erneut laden")
                    erneut.wait_for()
                    seite.unroute(f"**/api/essen/{stelle}*")
                    if weg == "abgleich":
                        seite.evaluate("() => route({ hintergrund: true })")
                    else:
                        erneut.click()
                    self.zelle(seite, "anna", fern).wait_for()
                    seite.locator("#essen-neu .ziel-tag").first.wait_for()
                    self.assertTrue(seite.locator('.unter-reiter a[href^="#/organisieren/ausnahmen"]').get_attribute("href").endswith(str(fern)))
                    seite.context.close()

    def test_erneut_pruefen_ohne_verbindung_behaelt_die_laufende_pruefung(self):
        # Review PR #77: Der Hinweis blieb nach der Rückkehr der Verbindung auf „Stand unbekannt“, und später öffnete sich ungefragt ein Fenster.
        self.anbieter.bestellt = {("anna", MONTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
        hinweis = seite.locator("#essen-neu-hinweis")
        hinweis.get_by_text("1 Tag ist zum Abbestellen angehakt", exact=False).wait_for()
        seite.context.set_offline(True)
        hinweis.get_by_text("Stand unbekannt", exact=False).wait_for()
        hinweis.get_by_role("button", name="Erneut prüfen").click()
        hinweis.get_by_text("Stand unbekannt", exact=False).wait_for()
        seite.context.set_offline(False)
        hinweis.get_by_text("1 Tag ist zum Abbestellen angehakt", exact=False).wait_for()
        seite.route("**/api/essen/uebersicht*", lambda r: r.abort())
        seite.get_by_role("button", name="Eine Woche weiter").click()
        seite.locator("#essen-neu").get_by_role("button", name="Erneut laden").wait_for()
        seite.unroute("**/api/essen/uebersicht*")
        seite.evaluate("() => route({ hintergrund: true })")
        self.zelle(seite, "anna", MONTAG + timedelta(weeks=1)).wait_for()
        self.assertEqual(seite.locator("#fenster[open]").count(), 0)

    def test_gewaehlter_zeitraum_bleibt_nach_abgleich_und_browser_zurueck(self):
        # Review PR #77: Nach jedem Abgleich (etwa beim Entsperren des Handys) galt wieder das Datum der Adresse, und der Bereichswechsel verwarf den Zeitraum.
        seite = self.seite(HANDY)
        seite.clock.set_fixed_time(self.zustand.jetzt())
        spaeter = MONTAG + timedelta(weeks=11)
        reiter = lambda name: seite.locator(".unter-reiter").get_by_role("link", name=name)
        for weg in ("übersicht", "browser", "reiter"):
            with self.subTest(weg=weg):
                ansicht_oeffnen(seite, "#/heute")
                ansicht_oeffnen(seite, "#/organisieren")
                self.zelle(seite, "anna", MONTAG).wait_for()
                verlauf = seite.evaluate("history.length")
                seite.get_by_role("button", name="12 Wochen weiter").click()
                self.zelle(seite, "anna", spaeter).wait_for()
                seite.wait_for_function(f"() => location.hash.endsWith('{spaeter}')")
                self.assertEqual(seite.evaluate("history.length"), verlauf)  # Blättern füllt den Verlauf nicht
                seite.evaluate("() => route({ hintergrund: true })")
                if weg == "übersicht":
                    seite.locator("[data-nav=uebersicht]:visible").first.click()
                    seite.locator("#essen-neu").wait_for(state="detached")
                    seite.locator("[data-nav=organisieren]:visible").first.click()
                elif weg == "browser":
                    reiter("Ausnahmen").click()
                    seite.locator("#essen-neu").wait_for(state="detached")
                    seite.go_back()
                else:
                    reiter("Essen").click()
                    seite.locator("[data-nav=organisieren]:visible").first.click()
                    seite.evaluate("() => route({ hintergrund: true })")
                self.zelle(seite, "anna", spaeter).wait_for()
                self.assertEqual(self.zelle(seite, "anna", MONTAG).count(), 0)

    def einmal_gestoert(self, seite, pfad="status"):
        """Genau die nächste Antwort ist ein Serverfehler."""
        seite.route(f"**/api/essen/{pfad}*", lambda r: r.fulfill(status=503, content_type="application/json", body='{"fehler": "Gestört"}'), times=1)

    def test_ein_einzelner_fehler_beim_oeffnen_zeigt_keine_falsche_liste(self):
        # Review PR #77: Gelang das Nachladen sofort, stand die Liste ohne das Ziel da, mit allen Kindern und den laufenden Wochen.
        fern = MONTAG + timedelta(weeks=6)
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        self.einmal_gestoert(seite)
        seite.evaluate(f"() => essenZeitraumOeffnen('bestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
        seite.locator("#essen-neu-hinweis").get_by_text("1 Tag ist zum Bestellen angehakt", exact=False).wait_for()
        self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}"})
        self.assertNotIn("Ben", seite.locator("#filter-umschalten").inner_text())
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        self.einmal_gestoert(seite)
        seite.evaluate(f"() => {{ location.hash = '#/organisieren/essen/{fern}?zurueck=tag&kind=anna'; }}")
        self.zelle(seite, "anna", fern).wait_for()
        seite.locator("#essen-neu .ziel-tag").first.wait_for()

    def test_stoerung_am_fernzugang_behaelt_zeitraum_und_pruefung(self):
        # Review PR #77: Dort blendet jede Störung die Ansicht ganz aus. Danach standen wieder die laufenden Wochen mit allen Kindern da.
        for art in ("server", "offline"):
            with self.subTest(art=art):
                seite = self.seite(HANDY, fernzugang=True)
                seite.clock.set_fixed_time(self.zustand.jetzt())

                def stoeren():
                    if art == "offline":
                        seite.context.set_offline(True)
                    else:
                        self.einmal_gestoert(seite)
                        seite.evaluate("() => route({ hintergrund: true })")
                    seite.locator("#essen-neu").wait_for(state="detached")

                def zurueck():
                    if art == "offline":
                        seite.context.set_offline(False)
                    else:
                        seite.evaluate("() => route({ hintergrund: true })")

                ansicht_oeffnen(seite, "#/organisieren/essen")
                self.zelle(seite, "anna", MONTAG).wait_for()
                seite.get_by_role("button", name="12 Wochen weiter").click()
                spaeter = MONTAG + timedelta(weeks=11)
                self.zelle(seite, "anna", spaeter).wait_for()
                stoeren()
                zurueck()
                self.zelle(seite, "anna", spaeter).wait_for()
                self.assertEqual(self.zelle(seite, "anna", MONTAG).count(), 0)
                self.assertTrue(seite.locator('.unter-reiter a[href^="#/organisieren/ausnahmen"]').get_attribute("href").endswith(str(spaeter)))
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                seite.evaluate(f"() => essenZeitraumOeffnen('bestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
                angehakt = seite.locator("#essen-neu-hinweis").get_by_text("1 Tag ist zum Bestellen angehakt", exact=False)
                angehakt.wait_for()
                stoeren()
                zurueck()
                angehakt.wait_for()
                self.assertNotIn("Ben", seite.locator("#filter-umschalten").inner_text())
                self.assertEqual(seite.locator("#fenster[open]").count(), 0)
                # Eine andere Adresse beginnt von vorn: Zeitraum und Filter wie vor der Prüfung
                stoeren()
                seite.evaluate("() => { location.hash = '#/organisieren/ausnahmen'; }")
                zurueck()
                seite.locator("#essen-neu").wait_for(state="detached")
                ansicht_oeffnen(seite, "#/organisieren/essen")
                self.zelle(seite, "ben", MONTAG).wait_for()
                seite.context.close()

    def test_scheitert_eine_pruefung_am_fernzugang_schon_beim_oeffnen_laeuft_sie_danach(self):
        seite = self.seite(HANDY, fernzugang=True)
        for stelle in ("status", "fenster"):
            with self.subTest(stelle=stelle):
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                if stelle == "status":
                    self.einmal_gestoert(seite)
                seite.evaluate(f"() => essenZeitraumOeffnen('bestellen', ['anna'], '{MONTAG}', '{MONTAG}')")
                if stelle == "fenster":  # die Tage aus dem ersten Durchgang sind noch angehakt: Die Rückfrage steht offen, als die Störung kommt
                    seite.locator("#vorhaben-neu").wait_for()
                    self.einmal_gestoert(seite)
                    seite.evaluate("() => route({ hintergrund: true })")
                seite.locator("#inhalt").get_by_text("Laden fehlgeschlagen", exact=False).wait_for()
                seite.evaluate("() => route({ hintergrund: true })")
                if stelle == "fenster":
                    seite.locator("#vorhaben-neu").click()
                seite.locator("#essen-neu-hinweis").get_by_text("1 Tag ist zum Bestellen angehakt", exact=False).wait_for()
                self.assertEqual(self.gewaehlt(seite), {f"anna|{MONTAG}"})

    def test_ohne_buchen_bleibt_heute_erreichbar(self):
        self.zustand.buchen = False
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG + timedelta(weeks=6)}")
        seite.locator("#heute-sprung").click()
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.assertFalse(seite.locator("#aktion").is_visible())

    def test_andere_anmeldung_sieht_keine_auswahl_der_vorigen(self):
        seite = self.seite()
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.zelle(seite, "anna", MONTAG).click()
        seite.evaluate("() => abmelden()")
        seite.get_by_label("Zugangscode").wait_for()
        self.assertEqual(seite.locator("#essen-neu").count(), 0)
        seite.evaluate("() => { location.hash = '#/heute'; }")
        self.browser_anmelden(seite, test_api.FAMILIE)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.zelle(seite, "anna", MONTAG).wait_for()
        self.assertEqual(self.gewaehlt(seite), set())

    def test_aktionsleiste_schwebt_am_handy_ueber_der_navigation(self):
        # Mit persönlichem Zugang liegt unten die Navigation von homebase, am Küchentablet und beim gemeinsamen Zugang nichts.
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        for rolle, person, breite in ((test_api.ELTERN, "mama", 320), (test_api.ELTERN, "mama", 390), (test_api.ELTERN, None, 390), (test_api.FAMILIE, None, 390)):
            with self.subTest(rolle=rolle, person=person, breite=breite):
                seite = self.seite((breite, 700), rolle, person)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "anna", MONTAG).click()
                leiste = seite.locator(".auswahlleiste").bounding_box()
                self.assertLessEqual(leiste["height"], 76)
                navigation = seite.locator(".handy-nav")
                self.assertEqual(navigation.is_visible(), person is not None)
                unten = navigation.bounding_box()["y"] if person else 700
                # Ganz unten der Zeitraum, knapp darüber als eigener Kasten die Auswahl (Entscheidung des Nutzers vom 26.12.2026).
                zeile = seite.locator("#wochenkarte").bounding_box()
                self.assertAlmostEqual(zeile["y"] + zeile["height"], unten - 8, delta=1)
                self.assertAlmostEqual(zeile["y"] - leiste["y"] - leiste["height"], 4, delta=1)
                seite.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
                ende = seite.locator(".ueberblick .karte").bounding_box()
                self.assertLessEqual(ende["y"] + ende["height"], leiste["y"])  # die Leiste verdeckt das Ende der Ansicht nicht
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_datumszeile_der_uebersicht_liegt_und_sieht_aus_wie_der_zeitraum_in_essen(self):
        # Entscheidung des Nutzers vom 26.12.2026: Beim Wechsel zwischen Übersicht und Essen bleibt die Zeile an derselben Stelle.
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        messen = """([zeile, pfeil, datum]) => { const [z, p, d] = [zeile, pfeil, datum].map((w) => document.querySelector(w)), k = z.getBoundingClientRect(), b = p.getBoundingClientRect(), s = getComputedStyle(d);
            return [...[k.x, k.y, k.width, k.height, b.x, b.y, b.width, b.height].map((w) => Math.round(w)), getComputedStyle(z).borderRadius, s.fontSize, s.fontWeight, s.color]; }"""
        self.zustand.pruefer[f"{server.PERSONEN_ZUGANG}mama"] = server.zugang.Pruefer(code="ui-persoenlich-mama")  # die Datumskarte gibt es nur mit persönlichem Zugang
        for breite in (320, 390):
            with self.subTest(breite=breite):
                seite = self.browser.new_page(viewport={"width": breite, "height": 700}, reduced_motion="reduce")
                self.addCleanup(seite.close)
                seite.goto(f"http://127.0.0.1:{self.port}/")
                seite.get_by_label("Zugangscode").fill("ui-persoenlich-mama")
                seite.get_by_role("button", name="Anmelden").click()
                seite.locator(".handy-karte").wait_for()
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "anna", MONTAG).wait_for()
                essen = seite.evaluate(messen, ["#wochenkarte", "#wochenkarte .wochenwahl button", ".wochenwahl-mitte strong"])
                zeichen = seite.locator("#abrufen svg path").evaluate_all("l => l.map((p) => p.getAttribute('d')).join('')")
                for ziel in ("#/heute", f"#/tag/{DIENSTAG}", f"#/woche/{MONTAG + timedelta(weeks=1)}"):
                    ansicht_oeffnen(seite, ziel)
                    self.assertEqual(seite.evaluate(messen, [".handy-karte", ".handy-datumszeile > .handy-pfeil", ".handy-datumwahl strong"]), essen, ziel)
                self.assertEqual(seite.locator("#stand-neu svg path").evaluate_all("l => l.map((p) => p.getAttribute('d')).join('')"), zeichen)

    def test_link_zeigt_tag_und_gericht_und_behaelt_die_auswahl(self):
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
        self.zelle(seite, "anna", DIENSTAG).click()
        ansicht_oeffnen(seite, f"#/woche/{MONTAG}")
        seite.locator('#inhalt .kuerzel[aria-label^="Ben, Montag"]').first.click()
        seite.get_by_role("link", name="Mehrere Tage bestellen oder abbestellen").click()
        seite.locator(f'#einzelheiten-{MONTAG} [data-einzelheit="{MONTAG}"]').wait_for()  # die Woche ist schon aufgeklappt
        seite.wait_for_function("(tag) => document.activeElement.dataset.quadrat === tag", arg=f"ben|{MONTAG}")
        oben = self.zelle(seite, "ben", MONTAG).bounding_box()["y"]
        self.assertTrue(0 <= oben <= HANDY[1], oben)
        self.assertEqual(self.gewaehlt(seite), {f"anna|{DIENSTAG}"})

    @staticmethod
    def png():
        """Kleines erfundenes Bild, rot."""
        teil = lambda art, inhalt: struct.pack(">I", len(inhalt)) + art + inhalt + struct.pack(">I", zlib.crc32(art + inhalt))  # noqa: E731
        return {"name": "x.png", "mimeType": "image/png", "buffer": b"\x89PNG\r\n\x1a\n" + teil(b"IHDR", struct.pack(">IIBBBBB", 40, 60, 8, 2, 0, 0, 0))
                + teil(b"IDAT", zlib.compress((b"\0" + b"\xdc\x1e\x1e" * 40) * 60)) + teil(b"IEND", b"")}

    def test_farbe_und_foto_im_profil_einstellen(self):
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                self.zustand.speicher.kinderzeichen_setzen("ben", {"farbe": None, "foto": None})
                seite = self.seite(groesse)
                ansicht_oeffnen(seite, "#/profil/familie/kind/ben")
                probe = seite.locator(".foto-probe .kuerzel")
                self.assertIn("farbe-orange", probe.get_attribute("class"))  # Vorgabe nach der Reihenfolge, wie in der Essen-Ansicht
                seite.get_by_role("radio", name="Grün").check()
                seite.locator("[data-foto-datei]").set_input_files(self.png())
                probe.locator("img").wait_for()
                seite.get_by_label("Vergrößern").fill("2")
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                self.assertTrue(seite.evaluate("(() => { const d = document.querySelector('.familie-detail'); return d.scrollWidth <= d.clientWidth; })()"))
                # Der Entwurf übersteht den Wechsel zu einem anderen Eintrag und andere Felder, die die Seite neu zeichnen.
                ansicht_oeffnen(seite, "#/profil/familie/kind/anna")
                seite.locator("#detail-titel", has_text="Anna").wait_for()
                self.assertEqual(seite.locator(".foto-probe img").count(), 0)
                ansicht_oeffnen(seite, "#/profil/familie/kind/ben")
                seite.locator(".foto-probe .farbe-gruen img").wait_for()
                seite.locator("#fd-essen").uncheck()
                self.assertEqual(seite.locator(".kinderzeichen").count(), 0)
                seite.locator("#fd-essen").check()
                seite.locator(".foto-probe .farbe-gruen img").wait_for()
                self.assertEqual(self.zustand.speicher.kinderzeichen()["ben"], {"farbe": None, "foto": None})
                seite.locator("#familie-speichern").click()
                seite.locator("#familie-status", has_text="Gespeichert.").wait_for()
                gespeichert = self.zustand.speicher.kinderzeichen()["ben"]
                self.assertEqual(gespeichert["farbe"], "gruen")
                self.assertTrue(gespeichert["foto"].startswith("data:image/jpeg;base64,"))
                self.assertEqual(seite.locator(".familie-liste .farbe-gruen.mit-foto").count(), 1)
                ansicht_oeffnen(seite, "#/organisieren/essen")
                seite.wait_for_function("() => { const b = document.querySelector('#essen-neu .farbe-gruen.mit-foto img'); return b?.complete && b.naturalWidth === 192; }")

    def test_neues_kind_mit_farbe_und_fehler_beim_speichern(self):
        # Ein neues Kind hat erst nach dem Speichern eine Kennung. Scheitert danach das Foto, geht nichts verloren und niemand liest „Gespeichert.“.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/profil/familie/kind/_neu")
        seite.locator("#fd-name").fill("Carla")
        seite.locator("#fd-kuerzel").fill("C")
        seite.get_by_role("radio", name="Pink").check()
        seite.locator("[data-foto-datei]").set_input_files(self.png())
        seite.locator(".foto-probe img").wait_for()
        muster = "**/api/familie/kind/*/zeichen"
        seite.route(muster, lambda route: route.fulfill(status=503, content_type="application/json", body='{"fehler": "Testfehler."}'))
        seite.locator("#familie-speichern").click()
        seite.locator("#familie-status", has_text="Farbe und Foto noch nicht: Testfehler.").wait_for()
        self.assertIn("Carla", [k["name"] for k in self.zustand.speicher.familie()["kinder"]])
        seite.locator(".foto-probe .farbe-pink img").wait_for()
        seite.unroute(muster)
        seite.locator("#familie-speichern").click()
        seite.locator("#familie-status", has_text="Gespeichert.").wait_for()
        kinder = [k for k in self.zustand.speicher.familie()["kinder"] if k["name"] == "Carla"]
        self.assertEqual(len(kinder), 1)
        zeichen = self.zustand.speicher.kinderzeichen()
        self.assertEqual(set(zeichen), {kinder[0]["id"]})
        self.assertEqual(zeichen[kinder[0]["id"]]["farbe"], "pink")
        self.assertTrue(zeichen[kinder[0]["id"]]["foto"])

    def test_foto_oeffnet_sich_erst_nach_dem_verlassen_oder_verwerfen(self):
        # Review PR #75: Der Entwurf entstand erst mit dem geöffneten Bild und landete dann in der Zeile eines anderen Kindes oder kam nach „Verwerfen“ zurück.
        seite = self.seite(PC)
        ansicht_oeffnen(seite, "#/profil/familie/kind/ben")
        seite.evaluate("""() => { const echt = createImageBitmap; window.createImageBitmap = (...a) =>
            new Promise((weiter) => { window.oeffnen = () => { weiter(echt(...a)); }; }); }""")
        anna = seite.locator(".familie-liste .familie-zeile", has_text="Anna")
        ben = seite.locator(".familie-liste .familie-zeile", has_text="Ben")
        vorher = anna.inner_text()
        seite.locator("[data-foto-datei]").set_input_files(self.png())
        ben.get_by_text("Nicht gespeichert").wait_for()
        ansicht_oeffnen(seite, "#/profil/familie/kind/anna")
        seite.locator("#detail-titel", has_text="Anna").wait_for()
        seite.evaluate("() => oeffnen()")
        ansicht_oeffnen(seite, "#/profil/familie/kind/ben")
        seite.locator(".foto-probe img").wait_for()  # das Foto ist bei Ben angekommen
        self.assertEqual(anna.inner_text(), vorher)
        seite.locator("[data-foto-datei]").set_input_files(self.png())
        seite.get_by_role("button", name="Verwerfen").click()
        ben.get_by_text("Nicht gespeichert").wait_for(state="detached")
        seite.evaluate("async () => { oeffnen(); await new Promise((f) => setTimeout(f, 300)); }")  # es darf nichts geschehen, kein Ereignis zum Warten
        self.assertNotIn("Nicht gespeichert", ben.inner_text())
        ansicht_oeffnen(seite, "#/profil/familie/kind/anna")
        seite.locator("#detail-titel", has_text="Anna").wait_for()
        ansicht_oeffnen(seite, "#/profil/familie/kind/ben")
        seite.locator("#detail-titel", has_text="Ben").wait_for()
        self.assertEqual(seite.locator(".foto-probe img").count(), 0)

    def test_ausschnitt_ist_waehrend_des_speicherns_gesperrt(self):
        # Review PR #75: Der Ausschnitt ließ sich weiter verschieben, gespeichert war aber der alte.
        seite = self.seite(HANDY)
        ansicht_oeffnen(seite, "#/profil/familie/kind/ben")
        seite.locator("[data-foto-datei]").set_input_files(self.png())
        seite.locator(".foto-probe img").wait_for()
        seite.get_by_label("Vergrößern").fill("2")
        rahmen = "document.querySelector('.kinderzeichen-rahmen')"
        angehalten = []
        seite.route("**/api/familie", lambda route: angehalten.append(route) if route.request.method == "PUT" else route.continue_())
        with seite.expect_request(lambda r: r.method == "PUT" and r.url.endswith("/api/familie")):
            seite.locator("#familie-speichern").click()
        self.assertTrue(seite.evaluate(f"{rahmen}.inert"))
        self.assertFalse(seite.evaluate("() => { const f = document.querySelector('.foto-flaeche'); f.focus(); return document.activeElement === f; }"))
        angehalten[0].fulfill(status=503, content_type="application/json", body='{"fehler": "Testfehler."}')
        seite.get_by_text("Testfehler.").wait_for()
        seite.wait_for_function(f"() => !{rahmen}.inert")  # nach einem Fehler geht es weiter

    def test_hinweis_zur_pruefung_und_erste_gewaehlte_woche_sind_zusammen_zu_sehen(self):
        # Review PR #74: Das Scrollen zur gewählten Woche schob „Stand unbekannt“ und „Abbestellfrist ist vorbei“ am Handy aus dem Bild.
        ziel = MONTAG + timedelta(weeks=1)
        self.anbieter.bestellt = {("anna", ziel + timedelta(days=i)) for i in range(5)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        lage = """(wahl) => { const e = document.querySelector(wahl).getBoundingClientRect(); return [e.top, e.bottom]; }"""
        for groesse in (HANDY, (HANDY[0], 480)):  # im niedrigen Fenster passt nicht beides hinein: Dann geht der Hinweis vor
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, person="mama")
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{ziel}', '2027-01-22')")
                seite.locator("#essen-neu-hinweis").get_by_text("zum Abbestellen angehakt", exact=False).wait_for()
                seite.wait_for_function("() => document.activeElement.id === 'aktion'")
                self.assertIn("ist der Stand unbekannt", seite.locator("#essen-neu-hinweis").inner_text())
                oben, unten = seite.evaluate(lage, "#essen-neu-hinweis")
                leiste = seite.evaluate(lage, "#essen-neu .auswahlleiste")[0]
                self.assertGreaterEqual(oben, 0)
                self.assertLessEqual(unten, leiste)
                if groesse == HANDY:
                    woche = seite.evaluate(lage, f'#essen-neu .wochenblock:has([data-quadrat="anna|{ziel}"])')
                    self.assertGreaterEqual(woche[0], unten)
                    self.assertLessEqual(woche[1], leiste)
                    # Ohne angehakten Tag der Ausnahme verdeckt der Hinweis nichts mehr.
                    seite.locator("#essen-neu").get_by_role("button", name="Auswahl aufheben").click()
                    seite.locator("#aufheben-bestaetigen").click()
                    seite.wait_for_function("() => getComputedStyle(document.querySelector('.essen-neu-kopf')).position === 'static'")

    def test_hinweise_zur_pruefung_und_auf_fertigen_auftrag_verdecken_sich_nicht(self):
        # Review PR #74 (Runde 2): Beide hafteten an derselben Stelle, der fertige Auftrag verdeckte Zeitraum und „Stand unbekannt“.
        ziel = MONTAG + timedelta(weeks=1)
        self.anbieter.bestellt = {("anna", ziel + timedelta(days=i)) for i in range(5)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        lage = """(wahl) => { const e = document.querySelector(wahl).getBoundingClientRect(); return [Math.round(e.top), Math.round(e.bottom)]; }"""
        for groesse, vorher in ((HANDY, True), (HANDY, False), ((HANDY[0], 480), True), ((1366, 600), True)):
            with self.subTest(groesse=groesse, vorher=vorher):
                seite = self.seite(groesse, person="mama")
                fertig = "async () => { const m = await import('/bestellung/ergebnis.js'); m.ergebnisAnzeigen({ marke: -1, id: 'x' }, () => {}); }"
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "anna", MONTAG).wait_for()
                if vorher:
                    seite.evaluate(fertig)
                ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
                seite.evaluate(f"() => essenZeitraumOeffnen('abbestellen', ['anna'], '{ziel}', '2027-01-22')")
                seite.wait_for_function("() => document.activeElement.id === 'aktion'")
                if not vorher:
                    seite.evaluate(fertig)
                seite.wait_for_function("""() => { const [a, b] = ['#ergebnis-hinweis', '#essen-neu-hinweis'].map((w) => document.querySelector(w).getBoundingClientRect());
                    return a.top >= 0 && b.top >= a.bottom - 1; }""")
                if groesse[1] >= 600:
                    seite.evaluate("() => window.scrollBy(0, 400)")
                    seite.wait_for_function("""() => { const [a, b] = ['#ergebnis-hinweis', '#essen-neu-hinweis'].map((w) => document.querySelector(w).getBoundingClientRect());
                        return Math.round(a.top) === 0 && Math.abs(b.top - a.bottom) <= 1; }""")
                    if groesse == HANDY:  # die Zeile mit dem Zeitraum liegt ganz unten, die Aktionsleiste knapp darüber
                        seite.wait_for_function("""() => { const [b, c, d] = ['#essen-neu-hinweis', '#wochenkarte', '#essen-neu .auswahlleiste'].map((w) => document.querySelector(w).getBoundingClientRect());
                            return d.top > b.bottom && Math.abs(c.top - d.bottom - 4) <= 1; }""")
                    seite.locator("#ergebnis-hinweis").get_by_role("button", name="Ansehen").click()
                    seite.wait_for_function("() => Math.round(document.querySelector('#essen-neu-hinweis').getBoundingClientRect().top) === 0")
                elif vorher:
                    self.assertLessEqual(seite.evaluate(lage, "#essen-neu-hinweis")[1], groesse[1])

    def test_kopfzeile_am_handy_ist_flach_und_nennt_den_abrufstand_kurz(self):
        # Entscheidung des Nutzers vom 24.12.2026: am Handy überall dieselbe Kopfzeile; Essen und Ausnahmen stehen in der Fußleiste.
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=20))
        for breite in (320, 390):
            with self.subTest(breite=breite):
                seite = self.seite((breite, 800), person="mama")
                ansicht_oeffnen(seite, "#/organisieren/essen")
                kopf = seite.locator("#essen-neu .seitenkopf")
                kopf.wait_for()
                seite.evaluate("""async () => { const { abrufstandZeigen } = await import("/bestellung/abruf.js"), { heuteIso } = await import("/bestellung/zustand.js"), heute = heuteIso();
                  abrufstandZeigen({ zustand: "fertig", beendet: `${heute}T06:56:00+01:00`, text: "Alles gelesen.",
                    wochen: [...document.querySelectorAll("[data-montag]")].map((b) => b.dataset.montag) }); }""")
                stand = seite.locator("#stand-kurz")
                self.assertRegex(stand.inner_text(), r"^Stand 06:56$")
                lage = kopf.bounding_box()
                self.assertEqual((round(lage["y"]), round(lage["height"])), (0, 40))
                self.assertFalse(seite.get_by_role("navigation", name="Organisieren").is_visible())
                self.assertEqual(seite.locator("#handy-nav [aria-current=page]").all_inner_texts(), ["Essen"])
                stand.click()
                self.assertIn("Alles gelesen.", kopf.inner_text())
                self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                # Breiter als das Handy sind die Reiter ohne Neuladen wieder da.
                seite.set_viewport_size({"width": 900, "height": 800})
                seite.get_by_role("navigation", name="Organisieren").wait_for()

    def test_kopfzeile_am_handy_steht_ohne_abruf_und_mit_ruecksprung_gleich(self):
        # Review PR #78: Ohne Abruf in der App war die Zeile höher und der Titel sprang, der Rücksprung und Hinweise schoben sie nach unten.
        titel = """() => { const mitte = (e) => { const r = document.querySelector(e).getBoundingClientRect(); return Math.round(r.top + r.height / 2); };
          return [Math.round(document.querySelector("#essen-neu .seitenkopf").getBoundingClientRect().top), mitte("#essen-neu .seitenkopf h1"), mitte("#abrufen")]; }"""
        for breite in (320, 390):
            for ziel in ("#/organisieren/essen", f"#/organisieren/essen/{DONNERSTAG}?zurueck=tag&kind=anna"):
                with self.subTest(breite=breite, ziel=ziel):
                    seite = self.seite((breite, 800), person="mama")
                    ansicht_oeffnen(seite, ziel)
                    seite.locator("#abrufstand").get_by_text("Noch nicht abgerufen.").wait_for()
                    seite.evaluate("window.scrollTo(0, 0)")
                    self.assertEqual(seite.evaluate(titel), [0, 20, 20])
                    logo = seite.locator("#essen-neu h1").evaluate("(h) => getComputedStyle(h, '::before').backgroundImage")
                    self.assertEqual("icon.svg" in logo, "zurueck" not in ziel)  # mit Rücksprung steht dort der Pfeil
                    seite.evaluate("""() => { const h = document.querySelector("#essen-neu-hinweis"); h.textContent = "Hinweis"; h.hidden = false; }""")
                    self.assertEqual(seite.evaluate(titel), [0, 20, 20])
                    self.assertGreaterEqual(seite.locator("#essen-neu-hinweis").bounding_box()["y"], 40)
                    self.assertTrue(seite.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    if "zurueck" in ziel:
                        pfeil = seite.get_by_role("link", name="‹ Zurück zum Tag")
                        lage, h1 = pfeil.bounding_box(), seite.locator("#essen-neu h1").bounding_box()
                        self.assertGreaterEqual(min(lage["width"], lage["height"]), HANDY_TIPP)
                        self.assertLessEqual(lage["x"] + lage["width"], h1["x"])
                        pfeil.click()
                        seite.wait_for_function("(ziel) => document.getElementById('inhalt').dataset.route === ziel", arg=f"#/tag/{DONNERSTAG}")

    def test_gemeinsames_datum_fuehrt_zur_gewaehlten_woche(self):
        # Review PR #74: Tag öffnen, dann „Essen“ in der Fußleiste: Die Liste begann oben, die Woche des Datums lag weit darunter.
        # Beim ersten Öffnen und außerhalb des Zeitraums beginnt die Liste mit der Woche des Datums, sonst kommt diese in Sicht.
        seite, zwei = self.seite(HANDY, person="mama"), MONTAG + timedelta(weeks=2)
        for datum, oben in ((zwei, True), (zwei + timedelta(weeks=6), False), (DONNERSTAG - timedelta(weeks=1), True)):
            with self.subTest(datum=datum):
                ansicht_oeffnen(seite, f"#/tag/{datum}")
                seite.locator("#handy-nav [data-nav=essen]").click()
                self.zelle(seite, "anna", datum).wait_for()
                if oben:
                    self.assertEqual(seite.evaluate("scrollY"), 0)
                else:
                    seite.wait_for_function("() => scrollY > 0")
                y = self.zelle(seite, "anna", datum).bounding_box()["y"]
                self.assertTrue(0 <= y <= HANDY[1], y)
        # Runde 3: Ein vergangenes Datum zeigt die Liste nicht, es bleibt aber gewählt.
        frueher = date(2026, 11, 20)
        ansicht_oeffnen(seite, f"#/tag/{frueher}")
        seite.locator("#handy-nav [data-nav=essen]").click()
        self.zelle(seite, "anna", MONTAG).wait_for()
        seite.locator("[data-nav=uebersicht]:visible").first.click()
        seite.wait_for_function("(ziel) => location.hash === ziel && document.getElementById('inhalt').dataset.route === ziel", arg=f"#/tag/{frueher}", timeout=5000)

    def test_essen_beginnt_mit_zwoelf_wochen_ab_der_woche_der_uebersicht(self):
        # Wunsch des Nutzers vom 26.12.2026: beim ersten Öffnen dieselbe Woche wie in der Übersicht, ohne Wahl die laufende, und zwölf Wochen.
        spaeter = MONTAG + timedelta(weeks=2)
        for groesse in (HANDY, PC):
            for adresse, montag in (("#/heute", MO), ("#/woche", MO), (f"#/woche/{spaeter}", spaeter), (f"#/tag/{spaeter + timedelta(days=2)}", spaeter),
                                    ("#/tag/2026-11-20", MO)):
                with self.subTest(groesse=groesse, adresse=adresse):
                    seite = self.seite(groesse, person="mama")
                    seite.clock.set_fixed_time(self.zustand.jetzt())
                    ansicht_oeffnen(seite, adresse)
                    seite.locator("[data-nav=essen]:visible, [data-nav=organisieren]:visible").first.click()
                    self.zelle(seite, "anna", montag + timedelta(days=3)).wait_for()
                    self.assertEqual(self.filterstand(seite), [montag.isoformat(), 12, None, [], []])
                    self.assertEqual(seite.locator("#essen-neu [data-montag]").count(), 12)
                    seite.context.close()

    def test_ruecksprung_vom_wochenende_zeigt_dessen_woche(self):
        # Review PR #74 (Runde 4): Ein Samstag ohne Betreuung hat kein Quadrat, seine aufgeklappte Woche lag außerhalb des Bildes.
        seite, samstag = self.seite(HANDY, person="mama"), MONTAG + timedelta(weeks=5, days=5)
        ansicht_oeffnen(seite, f"#/tag/{samstag}")
        seite.locator('#inhalt .kuerzel[aria-label^="Anna"]').first.click()
        seite.get_by_role("link", name="Mehrere Tage bestellen oder abbestellen").click()
        woche = seite.locator(f"#einzelheiten-{samstag - timedelta(days=5)}")
        woche.wait_for()
        seite.wait_for_function("(id) => { const r = document.getElementById(id).getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight; }",
                                arg=woche.get_attribute("id"), timeout=5000)

    def test_ausnahme_hinter_den_naechsten_zwoelf_wochen(self):
        # Die Liste beginnt dann mit der Woche der Ausnahme; „Heute“ führt zurück.
        seite = self.seite(HANDY)
        erste = seite.locator("#essen-neu [data-montag]").first
        ansicht_oeffnen(seite, "#/organisieren/ausnahmen")
        seite.evaluate("() => essenZeitraumOeffnen('abbestellen', ['anna'], '2027-03-16', '2027-03-16')")
        seite.locator("#essen-neu-hinweis").get_by_text("Kein Tag angehakt.", exact=False).wait_for()
        self.assertEqual(erste.get_attribute("data-montag"), "2027-03-15")
        seite.locator("#heute-sprung").click()
        seite.locator(f'#essen-neu [data-montag="{MO}"]').wait_for()
        self.assertEqual(erste.get_attribute("data-montag"), MO.isoformat())

    def test_hinweis_auf_fertigen_auftrag_bleibt_beim_scrollen_sichtbar(self):
        # Review PR #73: Die Leiste bestellt von jeder Stelle der Liste, der Hinweis stand aber nur ganz oben.
        for groesse, person in ((HANDY, "mama"), ((1366, 500), None)):
            with self.subTest(groesse=groesse):
                seite = self.seite(groesse, test_api.ELTERN, person)
                ansicht_oeffnen(seite, f"#/organisieren/essen/{MONTAG}")
                self.zelle(seite, "anna", MONTAG).wait_for()
                seite.evaluate("async () => { const m = await import('/bestellung/ergebnis.js'); window.scrollTo(0, 500); m.ergebnisAnzeigen({ marke: -1, id: 'x' }, () => {}); }")
                knopf = seite.locator("#ergebnis-hinweis").get_by_role("button", name="Ansehen")
                knopf.wait_for()
                self.assertGreater(seite.evaluate("scrollY"), 100)
                self.assertTrue(knopf.evaluate("(e) => { const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }"))


if __name__ == "__main__":
    unittest.main()
