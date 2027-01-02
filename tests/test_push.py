"""Pushnachrichten (homebase/push.py, docs/push.md): Verschlüsselung, Rechte, Inhalte und Karte unter Profil → Zugang.

Kein Test spricht einen Push-Dienst an: Der Versand (`post_fn`) ist ersetzt, im Browser auch die Anmeldung beim Push-Dienst.
"""

import base64
import http.client
import json
import struct
import threading
import time
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from homebase import einrichten, push, server, zugang
from homebase.bestellkern import ablauf, automatik, mensamax

from . import test_api, test_bestellkern_server, test_buchen
from .hilfen import ansicht_oeffnen
from .test_automatik import AutomatikBasis
from .test_buchen import DIENSTAG, FREITAG, HANDY, MONTAG, PC, PFLICHT, BuchenBasis, sync_playwright

DIENST = "https://fcm.googleapis.com/fcm/send/"


def b64(roh):
    return base64.urlsafe_b64encode(roh).rstrip(b"=").decode()


def roh(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def punkt(schluessel):
    return schluessel.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


class Geraet:
    """Simuliertes Handy: eigenes Schlüsselpaar, entschlüsselt wie ein Browser (RFC 8291)."""

    def __init__(self, name):
        self.privat = ec.generate_private_key(ec.SECP256R1())
        self.auth = name.encode().ljust(16, b"x")
        self.endpunkt = DIENST + name.ljust(20, "-")

    def angaben(self, auch_fertig=False):
        return {"endpunkt": self.endpunkt, "p256dh": b64(punkt(self.privat.public_key())), "auth": b64(self.auth), "auch_fertig": auch_fertig}

    def lesen(self, koerper):
        salz, laenge = koerper[:16], koerper[20]
        self.satz = struct.unpack(">I", koerper[16:20])[0]
        sender = koerper[21:21 + laenge]

        def ableiten(salz_, geheimnis, info, n):
            return HKDF(algorithm=hashes.SHA256(), length=n, salt=salz_, info=info).derive(geheimnis)
        gemeinsam = self.privat.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
        ikm = ableiten(self.auth, gemeinsam, b"WebPush: info\0" + punkt(self.privat.public_key()) + sender, 32)
        klar = AESGCM(ableiten(salz, ikm, b"Content-Encoding: aes128gcm\0", 16)).decrypt(
            ableiten(salz, ikm, b"Content-Encoding: nonce\0", 12), koerper[21 + laenge:], None)
        assert klar[-1:] == b"\x02"
        return json.loads(klar[:-1])


class Verschluesselung(unittest.TestCase):
    def test_pruefvektor_aus_rfc_8291(self):
        privat = ec.derive_private_key(int.from_bytes(roh("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        ergebnis = push.verschluesseln(
            b"When I grow up, I want to be a watermelon",
            "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "BTBZMqHH6r4Tts7J_aSIgg",
            _privat=privat, _salz=roh("DGv6ra1nlYgDCS1FRnbzlw"))
        self.assertEqual(b64(ergebnis), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
                                        "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")

    def test_nur_push_dienste_der_browser(self):
        for gut in (DIENST + "a:b_c-1", "https://web.push.apple.com/QGuQ-abc123", "https://updates.push.services.mozilla.com/wpush/v2/abc",
                    "https://wns2-am3p.notify.windows.com/w/?token=abc%3d"):
            self.assertEqual(push.endpunkt_pruefen(gut), gut)
        for schlecht in ("http://fcm.googleapis.com/fcm/send/abc", "https://192.168.1.1/fcm/send/abc", "https://localhost/fcm/send/abc",
                         "https://fcm.googleapis.com.example.org/abc", "https://fcm.googleapis.com@example.org/abc", "https://example.org/fcm.googleapis.com",
                         "https://fcm.googleapis.com:8443/fcm/send/abc", "https://evilpush.apple.com/abcdef", "https://fcm.googleapis.com/a b c d e f",
                         "https://fcm.googleapis.com/abc\r\nX: y", DIENST + "a" * 1000, "", None, 5):
            with self.subTest(schlecht=schlecht), self.assertRaises(ValueError):
                push.endpunkt_pruefen(schlecht)


class PushBasis(BuchenBasis):
    def setUp(self):
        super().setUp()
        self.post, self.antworten = [], {}  # Antwort je Adresse: Status, Ausnahme oder Liste davon
        self.zustand.push.post_fn = self.schicken
        self.zustand.push.pausen = (0, 0)
        self.faeden = []
        original = self.zustand.push.senden

        def senden(*args):
            faden = original(*args)
            self.faeden.append(faden)
            return faden
        self.zustand.push.senden = senden
        self.mama, self.papa = Geraet("mama-handy"), Geraet("papa-handy")

    def schicken(self, endpunkt, koerper, kopf):
        self.post.append((endpunkt, koerper, kopf))
        antwort = self.antworten.get(endpunkt, 201)
        if isinstance(antwort, list):
            antwort = antwort.pop(0) if antwort else 201
        if isinstance(antwort, Exception):
            raise antwort
        return antwort

    def einschalten_push(self, geraet, auch_fertig=False):
        status, antwort = self.api("POST", "/api/push/ein", geraet.angaben(auch_fertig))
        self.assertEqual((status, antwort.get("ein")), (200, True), antwort)
        return antwort

    def nachrichten(self, geraet):
        for faden in self.faeden:
            if faden is not None:
                faden.join(10)
        return [geraet.lesen(koerper) for endpunkt, koerper, _ in self.post if endpunkt == geraet.endpunkt]


class Geraete(PushBasis):
    def test_nur_eltern(self):
        tablet = self.anmelden(test_api.FAMILIE)
        for weg in ("schluessel", "ein", "aus", "test"):
            self.assertEqual(self.api("POST", f"/api/push/{weg}", self.mama.angaben(), keks=None)[0], 401)
            self.assertEqual(self.api("POST", f"/api/push/{weg}", self.mama.angaben(), keks=tablet)[0], 403)
        self.assertEqual(self.zustand.speicher.push_geraete(), [])

    def test_ungueltige_angaben_werden_abgelehnt(self):
        gut = self.mama.angaben()
        for falsch in ({**gut, "endpunkt": "https://example.org/fcm/send/abcdef"}, {**gut, "p256dh": b64(b"\x04" + b"1" * 64)}, {**gut, "p256dh": "kurz"},
                       {**gut, "auth": b64(b"x" * 15)}, {**gut, "auth": None}, {**gut, "auch_fertig": 1}, {**gut, "zusatz": 1}, {"endpunkt": gut["endpunkt"]}, []):
            with self.subTest(falsch=falsch):
                self.assertEqual(self.api("POST", "/api/push/ein", falsch)[0], 400)
        self.assertEqual(self.zustand.speicher.push_geraete(), [])

    def test_schluessel_bleibt_gleich_und_der_private_nur_in_der_ablage(self):
        erster = self.api("POST", "/api/push/schluessel", {"x": 1})[1]
        self.assertEqual(erster, self.api("POST", "/api/push/schluessel", {"x": 1})[1])
        self.assertEqual(len(roh(erster["schluessel"])), 65)
        self.einschalten_push(self.mama)
        privat = self.zustand.geheim().lesen(push.GEHEIMNIS)
        self.assertNotIn(privat.encode(), self.zustand.speicher.pfad.read_bytes())

    def test_wiederholtes_einschalten_ergibt_ein_geraet_und_ausschalten_entfernt_es(self):
        self.einschalten_push(self.mama)
        self.assertTrue(self.einschalten_push(self.mama, auch_fertig=True)["auch_fertig"])
        self.einschalten_push(self.papa)
        self.assertEqual(len(self.zustand.speicher.push_geraete()), 2)
        self.assertEqual(self.api("POST", "/api/push/aus", {"endpunkt": self.mama.endpunkt}), (200, {"ein": False}))
        self.assertEqual([g["endpunkt"] for g in self.zustand.speicher.push_geraete()], [self.papa.endpunkt])

    def test_hoechstens_zehn_geraete_je_konto_die_zuletzt_gesehenen_bleiben(self):
        geraete = [Geraet(f"geraet-{i}") for i in range(12)]
        for g in geraete:
            self.einschalten_push(g)
            self.spaeter()
        self.assertEqual({g["endpunkt"] for g in self.zustand.speicher.push_geraete()}, {g.endpunkt for g in geraete[2:]})

    def test_testnachricht_ist_verschluesselt_und_ausgewiesen(self):
        self.einschalten_push(self.mama)
        status, stand = self.api("POST", "/api/push/test", {"endpunkt": self.mama.endpunkt})
        self.assertEqual((status, stand["fehler"], bool(stand["zuletzt"])), (200, None, True))
        (endpunkt, koerper, kopf), = self.post
        self.assertEqual(self.mama.lesen(koerper)["titel"], "Testnachricht von homebase")
        self.assertNotIn(b"homebase", koerper)
        self.assertEqual((kopf["Content-Encoding"], kopf["Urgency"], int(kopf["TTL"]) > 0, len(kopf["Topic"]) <= 32), ("aes128gcm", "high", True, True))
        ausweis, schluessel = kopf["Authorization"].removeprefix("vapid t=").split(", k=")
        self.assertEqual(schluessel, self.api("POST", "/api/push/schluessel", {"x": 1})[1]["schluessel"])
        inhalt = jwt.decode(ausweis, ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), roh(schluessel)), algorithms=["ES256"],
                            audience="https://fcm.googleapis.com")
        self.assertTrue(inhalt["sub"].startswith("mailto:"))
        self.assertNotIn("blorbeer", json.dumps(inhalt))

    def test_testnachricht_meldet_eine_stoerung_statt_erfolg(self):
        self.einschalten_push(self.mama)
        for antwort, text in ((503, "gestört"), (OSError("weg"), "nicht erreichbar"), (403, "abgelehnt"), (302, "abgelehnt")):
            with self.subTest(antwort=antwort):
                self.antworten[self.mama.endpunkt] = antwort
                status, stand = self.api("POST", "/api/push/test", {"endpunkt": self.mama.endpunkt})
                self.assertEqual(status, 409)
                self.assertIn(text, stand["fehler"])
        self.assertEqual(len(self.post), 4)  # ohne Wiederholung
        self.assertIn("abgelehnt", self.einschalten_push(self.mama)["fehler"])

    def test_unbekanntes_geraet_bekommt_keine_testnachricht(self):
        self.assertEqual(self.api("POST", "/api/push/test", {"endpunkt": self.mama.endpunkt})[0], 409)
        self.assertEqual(self.post, [])

    def test_vom_push_dienst_vergessenes_geraet_wird_erneuert_und_nicht_mehr_angeschrieben(self):
        self.einschalten_push(self.mama)
        self.antworten[self.mama.endpunkt] = 410
        self.zustand.push.senden({"problem": True, "titel": "a", "text": "b", "ziel": "#/heute"}, "k1").join(10)
        self.assertTrue(self.einschalten_push(self.mama)["erneuern"])
        self.assertIsNone(self.zustand.push.senden({"problem": True, "titel": "a", "text": "b", "ziel": "#/heute"}, "k2"))
        self.assertEqual(len(self.post), 1)

    def test_widerruf_loescht_geraete_und_schluessel(self):
        self.einschalten_push(self.mama)
        alt = self.zustand.push.oeffentlicher_schluessel()
        with patch("builtins.print"):
            einrichten.widerrufen(self.zustand.geheim(), self.zustand.speicher, self.zustand.datenordner)
        self.assertEqual(self.zustand.speicher.push_geraete(), [])
        self.assertNotEqual(self.zustand.push.oeffentlicher_schluessel(), alt)

    def test_code_aendern_meldet_die_geraete_dieses_zugangs_ab(self):
        self.einschalten_push(self.mama)
        with patch.object(zugang, "ITERATIONEN", 1000):
            status, antwort = self.api("PUT", "/api/zugangscode", {"aktuell": test_api.CODES[test_api.ELTERN], "neu": "ganz-neuer-code-01"})
        self.assertEqual(status, 200, antwort)
        self.assertEqual(self.zustand.speicher.push_geraete(), [])

    def test_geraet_einer_entfernten_person_bekommt_nichts(self):
        self.zustand.push.anmelden("person:fremd", self.papa.angaben())
        self.assertIsNone(self.zustand.push.senden({"problem": True, "titel": "a", "text": "b", "ziel": "#/heute"}, "k1"))


class Bestellungen(PushBasis):
    def test_nennt_die_tage_die_nicht_geklappt_haben_ohne_namen_und_betraege(self):
        self.einschalten_push(self.mama)
        self.anbieter.ablehnen = {("anna", MONTAG), ("ben", MONTAG)}
        self.anbieter.nach_senden_defekt = {("ben", FREITAG)}
        status, e = self.senden(("anna", FREITAG), ("ben", FREITAG), ("anna", MONTAG), ("ben", MONTAG))
        self.assertEqual(status, 201, e)
        n, = self.nachrichten(self.mama)
        self.assertEqual(n["titel"], "Bestellung: nicht alles hat geklappt")
        self.assertIn("Nicht bestellt: Mo 07.12. (2 Kinder).", n["text"])
        self.assertIn("Stand unbekannt (Bestellung): Fr 04.12.", n["text"])
        self.assertEqual(n["ziel"], "#/organisieren/essen/2026-12-04")
        self.assertNotIn("Weitere Bestellungen", n["text"])  # es wartet keine
        for geheim in ("Anna", "Ben", "€", "3,80", "MensaMax zeigt"):
            self.assertNotIn(geheim, json.dumps(n, ensure_ascii=False))

    def test_alles_geklappt_nur_an_geraete_die_das_wollen(self):
        self.einschalten_push(self.mama)
        self.einschalten_push(self.papa, auch_fertig=True)
        self.senden(("anna", FREITAG), ("ben", MONTAG))
        n, = self.nachrichten(self.papa)
        self.assertEqual((n["titel"], n["text"]), ("Bestellung fertig", "2 Essen bestellt, von MensaMax bestätigt."))
        self.assertEqual(self.nachrichten(self.mama), [])

    def test_wiederholte_anfrage_schickt_keine_zweite_nachricht(self):
        self.einschalten_push(self.mama)
        self.anbieter.ablehnen = {("anna", MONTAG)}
        v = self.vorschau(("anna", MONTAG))
        self.senden(("anna", MONTAG), vorschau=v)
        self.assertTrue(self.senden(("anna", MONTAG), vorschau=v)[1]["wiederholt"])
        self.assertEqual(len(self.nachrichten(self.mama)), 1)

    def test_stoerung_beim_push_dienst_aendert_das_ergebnis_nicht_und_wird_wiederholt(self):
        self.einschalten_push(self.mama, auch_fertig=True)
        self.einschalten_push(self.papa, auch_fertig=True)
        self.antworten = {self.mama.endpunkt: [503, http.client.BadStatusLine("kaputt"), 201], self.papa.endpunkt: OSError("weg")}
        status, e = self.senden(("anna", FREITAG))
        self.assertEqual((status, len(e["gebucht"])), (201, 1))
        self.assertEqual((len(self.nachrichten(self.mama)), len(self.nachrichten(self.papa))), (3, 3))
        fehler = {g["endpunkt"]: g["fehler"] for g in self.zustand.speicher.push_geraete()}
        self.assertIsNone(fehler[self.mama.endpunkt])
        self.assertIn("nicht erreichbar", fehler[self.papa.endpunkt])

    def test_ausgeschaltet_waehrend_der_wiederholung_kommt_nichts_mehr(self):
        self.einschalten_push(self.mama)

        def ausschalten(*_):
            self.post.append((self.mama.endpunkt, b"", {}))
            self.zustand.speicher.push_geraet_loeschen(self.mama.endpunkt)
            return 503
        self.zustand.push.post_fn = ausschalten
        self.zustand.push.senden({"problem": True, "titel": "a", "text": "b", "ziel": "#/heute"}, "k1").join(10)
        self.assertEqual(len(self.post), 1)

    def test_fehler_im_versand_erreicht_die_bestellung_nie(self):
        with patch.object(push, "bestell_nachricht", side_effect=RuntimeError("kaputt")), patch("builtins.print"):
            status, e = self.senden(("anna", FREITAG))
        self.assertEqual((status, len(e["gebucht"])), (201, 1))

    def test_abbestellen_heisst_abbestellt(self):
        self.anbieter.bestellt = {("anna", MONTAG), ("ben", DIENSTAG)}
        self.stand_lesen(self.zustand.jetzt() - timedelta(minutes=5))
        self.einschalten_push(self.mama)
        self.anbieter.ablehnen = {("ben", DIENSTAG)}
        self.senden(("anna", MONTAG), ("ben", DIENSTAG), aktion="abbestellen")
        n, = self.nachrichten(self.mama)
        self.assertEqual(n["titel"], "Abbestellung: nicht alles hat geklappt")
        self.assertIn("Nicht abbestellt: Di 08.12.", n["text"])


class Reihe(PushBasis):
    """Eingereihte Bestellungen (Kern 1.16.0): Steht die Reihe, sagt die Nachricht das dazu."""

    def setUp(self):
        super().setUp()
        self.begonnen, self.weiter, self.antwort, self.faeden_auftrag = threading.Event(), threading.Event(), {}, []
        self.addCleanup(self.fertig)

        def buchen(*angaben, **weitere):  # der erste Browserlauf hängt, bis die zweite Bestellung wartet
            if not self.begonnen.is_set():
                self.begonnen.set()
                self.weiter.wait(20)
            return self.anbieter(*angaben, **weitere)
        self.zustand.buchen_fn = buchen
        self.einschalten_push(self.mama)

    def fertig(self):
        self.weiter.set()
        for faden in self.faeden_auftrag:
            faden.join(20)
            self.assertFalse(faden.is_alive())

    def bis(self, bedingung):
        ende = time.monotonic() + 15
        while not bedingung():
            self.assertLess(time.monotonic(), ende)
            time.sleep(0.01)

    def eins_und_zwei(self):
        for kennung, paar in (("reihe-0001", ("anna", FREITAG)), ("reihe-0002", ("ben", MONTAG))):
            faden = threading.Thread(target=lambda k=kennung, p=paar: self.antwort.update({k: self.senden(p, anfrage_id=k)}), daemon=True)
            self.faeden_auftrag.append(faden)
            faden.start()
            self.assertTrue(self.begonnen.wait(15))
        self.bis(lambda: any(e.wartet for e in self.zustand.eingereihte()))
        self.weiter.set()
        self.bis(lambda: "reihe-0001" in self.antwort)

    def test_stoerung_nennt_die_angehaltene_reihe_und_selbst_abgebrochene_melden_nichts(self):
        self.anbieter.nach_senden_defekt = {("anna", FREITAG)}
        with patch.object(push, "ABLEHNUNG_AB", 0):
            self.eins_und_zwei()
            self.assertEqual(self.api("POST", "/api/essen/abbrechen", {"anfrage_id": "reihe-0002"})[0], 200)
            self.fertig()
        self.assertEqual(self.antwort["reihe-0002"][0], 409)
        n, = self.nachrichten(self.mama)
        self.assertIn("Stand unbekannt", n["text"])
        self.assertTrue(n["text"].endswith("Weitere Bestellungen warten, bis du sie dort fortsetzt."), n["text"])

    def test_neustart_meldet_wartende_bestellungen(self):
        self.zustand.speicher.warteschlange_setzen([["reihe-0001"], ["reihe-0002"]])  # so endete der Prozess
        self.zustand.hintergrund_starten()
        self.addCleanup(self.zustand.hintergrund_beenden)
        n, = self.nachrichten(self.mama)
        self.assertEqual(n["titel"], "Bestellung nicht gesendet")
        self.assertIn("bevor 2 wartende Bestellungen an der Reihe waren", n["text"])
        self.assertEqual(self.anbieter.gesendet, [])


class PlanGeaendert(PushBasis, test_bestellkern_server.KernServer):
    """Review PR #91, Runde 2: Ein gewählter, noch ungelesener Tag fällt beim Start der Bestellung weg. Er fehlte in der Nachricht."""

    def bestellen(self, *tage):
        self.einschalten_push(self.mama)
        self.einschalten_push(self.papa, auch_fertig=True)
        status, e = self.api("POST", "/api/essen/bestellen", {"anfrage_id": "lesen-0001", "aktion": "bestellen",
                                                              "lesen": [{"kind": "ben", "datum": t.isoformat()} for t in tage]})
        self.assertLess(status, 300, e)
        return [self.nachrichten(g) for g in (self.mama, self.papa)]

    def test_weggefallener_tag_steht_in_der_nachricht(self):
        montag = test_bestellkern_server.UNGELESEN
        for (n,) in self.bestellen(montag, montag + timedelta(days=5)):  # samstags sieht der Familienplan kein Essen vor
            self.assertEqual(n["titel"], "Bestellung: nicht alles hat geklappt")
            self.assertIn("Nicht bestellt: Sa 26.12.", n["text"])

    def test_faellt_der_einzige_tag_weg_kommt_trotzdem_eine_nachricht(self):
        for (n,) in self.bestellen(test_bestellkern_server.UNGELESEN + timedelta(days=5)):
            self.assertEqual(n["titel"], "Bestellung hat nicht geklappt")

    def test_beim_klick_schon_bestellt_ist_keine_stoerung(self):
        montag = test_bestellkern_server.UNGELESEN
        self.anbieter.bestellt = {("ben", montag)}
        mama, (papa,) = self.bestellen(montag, montag + timedelta(days=1))
        self.assertEqual((mama, papa["titel"]), ([], "Bestellung fertig"))


class Inhalte(unittest.TestCase):
    ZEILE = {"kind": "anna", "datum": "2026-12-07", "grund": "x"}

    def eingabe(self, *tage):
        return {"aktion": "bestellen", "bestaetigt": {"tage": [{"kind": "anna", "datum": t, "preis_cent": 380} for t in tage]}}

    def test_abgelehnt_nur_wenn_die_bestellung_laenger_gedauert_hat(self):
        fehler = {"fehler": "Der Stand hat sich geändert."}
        self.assertIsNone(push.bestell_nachricht(self.eingabe("2026-12-07"), 409, fehler, 1))
        self.assertEqual(push.bestell_nachricht(self.eingabe("2026-12-07"), 409, fehler, 60)["titel"], "Bestellung nicht gesendet")
        self.assertIsNone(push.bestell_nachricht(self.eingabe("2026-12-07"), 409, {**fehler, "abgebrochen": True}, 60))
        self.assertIsNone(push.bestell_nachricht(self.eingabe("2026-12-07"), 202, {"status": "laeuft"}, 60))

    def test_selbst_abgebrochene_und_nicht_gewaehlte_tage_sind_keine_stoerung(self):
        e = {"aktion": "bestellen", "gebucht": [], "unklar": [], "nicht_gebucht": [
            {**self.ZEILE, "grund": ablauf.ABGEBROCHEN_GRUND}, {**self.ZEILE, "datum": "2026-12-08", "grund": "Frist abgelaufen"}]}
        self.assertIsNone(push.bestell_nachricht(self.eingabe("2026-12-07"), 201, {**e, "abgebrochen": True}, 60))

    def test_ungelesene_tage_zaehlen_mit(self):
        n = push.bestell_nachricht({"aktion": "bestellen", "lesen": [{"kind": "anna", "datum": "2026-12-07"}]}, 201, {"nicht_gebucht": [self.ZEILE]}, 1)
        self.assertEqual((n["titel"], n["text"]), ("Bestellung hat nicht geklappt", "Nicht bestellt: Mo 07.12. Bitte in homebase nachsehen."))

    def test_beides_nennt_den_nicht_gesendeten_bestellteil(self):
        eingabe = {"abbestellen": self.eingabe("2026-12-07"), "bestellen": self.eingabe("2026-12-08")}
        ab = {"unklar": [self.ZEILE]}
        n = push.bestell_nachricht(eingabe, 201, {"abbestellen": ab, "bestellen": None, "stopp": "…"}, 1)
        self.assertIn("Stand unbekannt (Abbestellung): Mo 07.12.", n["text"])
        self.assertIn("Nicht bestellt: Di 08.12.", n["text"])
        n = push.bestell_nachricht(eingabe, 201, {"abbestellen": ab, "bestellen": None, "abgebrochen": True}, 1)
        self.assertNotIn("Nicht bestellt", n["text"])
        self.assertEqual(n["titel"], "Abbestellung nicht bestätigt")

    def test_viele_tage_werden_gekuerzt(self):
        tage = [(date(2026, 12, 7) + timedelta(days=i)).isoformat() for i in range(9)]
        n = push.bestell_nachricht(self.eingabe(*tage), 201, {"nicht_gebucht": [{**self.ZEILE, "datum": t} for t in tage]}, 1)
        self.assertIn("Sa 12.12. und 3 weitere Tage.", n["text"])


class Automatik(PushBasis, AutomatikBasis):
    def test_meldet_nicht_bestellte_tage_einmal(self):
        self.einschalten_push(self.mama)
        self.einschalten()
        self.anbieter.ablehnen = {("anna", date(2026, 12, 29))}
        self.assertEqual(self.zustand.automatik_pruefen(), "fertig")
        self.zustand.automatik_pruefen()
        n, = self.nachrichten(self.mama)
        self.assertEqual((n["titel"], n["ziel"]), ("Automatische Bestellung: nicht alles hat geklappt", "#/profil/automatik"))
        self.assertIn("Nicht bestellt: Di 29.12.", n["text"])

    # Review PR #91, Runde 1: Die Nachricht nannte diese Tage „Nicht bestellt“, das Profil dagegen richtig.
    def test_nicht_lesbarer_stand_heisst_nie_nicht_bestellt(self):
        self.einschalten_push(self.mama)
        self.einschalten()
        self.anbieter.seitenfehler = "Unbekannter Seitenaufbau."
        for _ in range(automatik.VERSUCHE):
            self.zustand.automatik_pruefen()
            self.spaeter(31)
        n, = self.nachrichten(self.mama)
        self.assertEqual(n["titel"], "Automatische Bestellung nicht bestätigt")
        self.assertIn("Stand unbekannt (Bestellung): Mo 28.12. (2 Kinder)", n["text"])
        self.assertNotIn("Nicht bestellt", n["text"])

    def test_zwischen_lesen_und_klick_schon_bestellt_ist_keine_stoerung(self):
        self.einschalten_push(self.mama)
        self.einschalten_push(self.papa, auch_fertig=True)
        self.einschalten()
        lesen = self.anbieter.lesen

        def danach_anderswo_bestellt(*args, **kwargs):
            ergebnis = lesen(*args, **kwargs)
            self.anbieter.bestellt.add(("anna", date(2026, 12, 28)))
            return ergebnis
        with patch.object(mensamax, "lesen", danach_anderswo_bestellt):
            self.zustand.automatik_pruefen()
        self.assertEqual(self.nachrichten(self.mama), [])
        n, = self.nachrichten(self.papa)
        self.assertEqual((n["titel"], n["text"]), ("Automatische Bestellung fertig", "9 Essen bestellt, von MensaMax bestätigt."))

    def test_tag_ueber_der_preisgrenze_wird_gemeldet(self):
        self.einschalten_push(self.mama)
        self.einschalten()
        self.anbieter.preise[date(2026, 12, 28)] = 9900
        self.zustand.automatik_pruefen()
        n, = self.nachrichten(self.mama)
        self.assertIn("Nicht bestellt: Mo 28.12. (2 Kinder).", n["text"])

    def test_erst_der_letzte_vergebliche_versuch_meldet_sich(self):
        self.einschalten_push(self.mama)
        self.einschalten()
        self.zustand.speicher.seitencheck_setzen("Seite geändert.", self.zustand.jetzt())
        self.anbieter.lesen_fehler = "MensaMax nicht lesbar."
        for versuch in range(automatik.VERSUCHE):
            self.assertEqual(len(self.nachrichten(self.mama)), 0, versuch)
            self.zustand.automatik_pruefen()
            self.spaeter(120)
        self.assertEqual(len(self.nachrichten(self.mama)), 1)


# Statt des echten Push-Dienstes: eine Anmeldung im Browser, die sich wie PushManager verhält.
PUSH_ERSATZ = """(erlaubnis) => {
  let abo = null, nr = 0;
  const puffer = (b) => Uint8Array.from(b).buffer;
  const b64 = (p) => btoa(String.fromCharCode(...new Uint8Array(p))).replace(/\\+/g, "-").replace(/\\//g, "_").replace(/=+$/, "");
  const P = PushManager.prototype;
  P.getSubscription = async () => abo;
  P.subscribe = async (o) => {
    const paar = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
    const p256dh = b64(await crypto.subtle.exportKey("raw", paar.publicKey));
    const eigenes = { endpoint: `https://fcm.googleapis.com/fcm/send/browser-geraet-${++nr}`, options: { applicationServerKey: puffer(o.applicationServerKey) },
      toJSON: () => ({ keys: { p256dh, auth: "AAAAAAAAAAAAAAAAAAAAAA" } }), unsubscribe: async () => { if (abo === eigenes) abo = null; return true; } };
    return abo = eigenes;
  };
  window.pushAbo = () => abo?.endpoint ?? null;
  Object.defineProperty(Notification, "permission", { get: () => window.erlaubnis ?? erlaubnis });
  Notification.requestPermission = async () => (window.erlaubnis = erlaubnis === "default" ? "granted" : erlaubnis);
}"""


@unittest.skipIf(sync_playwright is None and not PFLICHT, "Playwright nicht installiert")
class PushOberflaeche(PushBasis):
    setUpClass = classmethod(test_buchen.OberflaecheBuchen.setUpClass.__func__)
    tearDownClass = classmethod(test_buchen.OberflaecheBuchen.tearDownClass.__func__)
    ohne_ueberlauf = test_buchen.OberflaecheBuchen.ohne_ueberlauf

    def seite(self, groesse, erlaubnis="default"):
        original = self.browser.new_context

        def mit_ersatz(**optionen):
            kontext = original(**optionen)
            kontext.add_init_script(f"({PUSH_ERSATZ})({json.dumps(erlaubnis)})")
            return kontext
        with patch.object(self.browser, "new_context", mit_ersatz):
            seite = test_buchen.OberflaecheBuchen.seite(self, groesse)
        ansicht_oeffnen(seite, "#/profil/nachrichten")
        return seite, seite.locator("#push-karte")

    def test_einschalten_testen_und_ausschalten(self):
        for groesse in (HANDY, PC):
            with self.subTest(groesse=groesse):
                seite, karte = self.seite(groesse)
                karte.get_by_text("Ausgeschaltet.", exact=True).wait_for()
                haken = karte.get_by_label("Melden, wenn etwas offen ist oder nicht klappt")
                haken.check()
                karte.get_by_text("Eingeschaltet. Noch keine Nachricht verschickt.").wait_for()
                karte.get_by_label("Auch melden, wenn eine Bestellung geklappt hat").check()
                karte.get_by_role("button", name="Testnachricht schicken").click()
                karte.get_by_text("vom Push-Dienst angenommen", exact=False).wait_for()
                self.assertEqual([g["auch_fertig"] for g in self.zustand.speicher.push_geraete()], [1])
                self.ohne_ueberlauf(seite, "Profil")
                haken.uncheck()
                karte.get_by_text("Ausgeschaltet.", exact=True).wait_for()
                self.assertEqual((self.zustand.speicher.push_geraete(), seite.evaluate("pushAbo()")), ([], None))

    def test_meldet_sich_von_selbst_wieder_an_und_abmelden_schaltet_aus(self):
        seite, karte = self.seite(HANDY)
        karte.get_by_label("Melden, wenn etwas offen ist oder nicht klappt").check()
        karte.get_by_text("Eingeschaltet.", exact=False).wait_for()
        alt = seite.evaluate("pushAbo()")
        self.zustand.speicher.push_ergebnis(alt, push.WEG, self.zustand.jetzt())  # der Push-Dienst kennt die Adresse nicht mehr
        ansicht_oeffnen(seite, "#/heute")
        ansicht_oeffnen(seite, "#/profil/nachrichten")
        karte.get_by_text("Eingeschaltet. Noch keine Nachricht verschickt.").wait_for()
        self.assertEqual([g["endpunkt"] for g in self.zustand.speicher.push_geraete()], [seite.evaluate("pushAbo()")])
        self.assertNotEqual(seite.evaluate("pushAbo()"), alt)
        ansicht_oeffnen(seite, "#/profil/konto")
        seite.get_by_role("button", name="Abmelden").click()
        seite.get_by_label("Zugangscode").wait_for()
        self.assertEqual(seite.evaluate("[pushAbo(), localStorage.getItem('homebase-push')]"), [None, None])

    def test_blockiert_nennt_den_grund(self):
        _, karte = self.seite(HANDY, "denied")
        karte.get_by_text("Nachrichten sind für homebase blockiert.", exact=False).wait_for()
        self.assertTrue(karte.get_by_label("Melden, wenn etwas offen ist oder nicht klappt").is_disabled())

    def test_service_worker_zeigt_die_nachricht_und_oeffnet_den_tag(self):
        seite, karte = self.seite(PC)
        seite.context.grant_permissions(["notifications"], origin=f"http://127.0.0.1:{self.port}")
        worker = seite.context.service_workers[0] if seite.context.service_workers else seite.context.wait_for_event("serviceworker")
        seite.evaluate("navigator.serviceWorker.ready.then(() => true)")
        gezeigt = worker.evaluate("""async () => {
          const gezeigt = [];
          self.registration.showNotification = async (titel, o) => { gezeigt.push([titel, o.body, o.data.ziel]); };
          const push = async (data) => { const e = new PushEvent("push", data === undefined ? {} : { data }); self.dispatchEvent(e); };
          await push(JSON.stringify({ titel: "T", text: "X", ziel: "#/organisieren/essen/2026-12-07", kennung: "k", zeit: 1 }));
          await push("kein json");
          await push(JSON.stringify({ titel: "T", text: "X", ziel: "https://example.org/" }));
          return gezeigt;
        }""")
        self.assertEqual(gezeigt, [["T", "X", "#/organisieren/essen/2026-12-07"], ["homebase", "Ein Familienpunkt braucht deine Aufmerksamkeit.", "#/heute"],
                                   ["T", "X", "#/heute"]])
        # Antippen bei offener App: Wechsel zum Tag, aber nie über ein offenes Fenster hinweg
        worker.evaluate("""async () => { for (const f of await self.clients.matchAll({ includeUncontrolled: true }))
          f.postMessage({ art: "homebase-oeffnen", ziel: "#/organisieren/essen/2026-12-07" }); }""")
        seite.wait_for_function("() => location.hash === '#/organisieren/essen/2026-12-07'")


if __name__ == "__main__":
    unittest.main()
