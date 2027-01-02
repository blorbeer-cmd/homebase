"""Pushnachrichten an die Handys und PCs der Eltern (Web Push, docs/push.md).

homebase schickt eine Nachricht verschlüsselt an den Push-Dienst des Browsers (Google, Apple, Mozilla oder Microsoft), der sie dem Gerät
zustellt, auch bei geschlossener App. Es gibt keinen zusätzlichen Dienst und kein Konto: homebase weist sich mit einem eigenen Schlüsselpaar
aus (VAPID, RFC 8292), das es beim ersten Einschalten erzeugt und bei den Zugangsdaten ablegt. Den Inhalt kann nur das Gerät lesen
(RFC 8291); der Push-Dienst sieht Zeitpunkt, Größe und Gerät.

Auf dem Sperrbildschirm stehen nie Namen, Gerichte, Beträge oder Gründe, nur Anzahl und Datum der Tage (`ergebnis_nachricht`).

Verschickt wird im Hintergrund: Eine Störung beim Push-Dienst hält nie eine Bestellung auf und ändert nie ihr Ergebnis. „Angenommen“ heißt
nur, dass der Push-Dienst die Nachricht hat, nicht, dass sie jemand gesehen hat.

`cryptography` und PyJWT werden erst geladen, wenn jemand Nachrichten einschaltet (DEVELOPMENT_GUIDELINES, Abschnitt 2).
Quellen (Stand 12/2026): RFC 8030, 8188, 8291, 8292;
https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from urllib.parse import urlsplit

from . import geheim as geheim_modul
from .bestellkern import ablauf

GEHEIMNIS = "push/schluessel"  # privater Schlüssel (32 Byte, base64url) in der Ablage für Zugangsdaten
ABSENDER = "mailto:homebase@example.org"  # Pflichtangabe der Push-Dienste; bewusst ohne echte Adresse
GUELTIG = 24 * 3600  # so lange hebt der Push-Dienst die Nachricht auf, wenn das Gerät aus ist
AUSWEIS_DAUER = 12 * 3600  # höchstens 24 Stunden erlaubt
AUSWEIS_ERNEUERN = 6 * 3600  # Apple: nicht öfter als einmal je Stunde erneuern
PAUSEN = (5, 60)  # Sekunden vor den Wiederholungen bei einer Störung
ABLEHNUNG_AB = 20  # Sekunden: Eine schneller abgelehnte Bestellung sieht, wer sie gerade abgeschickt hat
MAX_GERAETE = 10  # je Konto; das am längsten nicht gesehene weicht
MAX_ENDPUNKT = 1000
SATZ = 4096
MAX_TEXT = 3000
# Nur die Push-Dienste der Browser: Die Adresse kommt vom Gerät, homebase darf damit nie andere Server aufrufen.
DIENSTE = re.compile(r"^(fcm\.googleapis\.com|jmt17\.google\.com|web\.push\.apple\.com|(?:[a-z0-9-]+\.)+push\.apple\.com"
                     r"|(?:[a-z0-9-]+\.)*push\.services\.mozilla\.com|(?:[a-z0-9-]+\.)+notify\.windows\.com)$")
WOCHENTAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
MAX_TAGE_IM_TEXT = 6
WEG = "Dieses Gerät ist beim Push-Dienst nicht mehr angemeldet. homebase meldet es neu an, sobald du die App dort öffnest."


class PushFehler(Exception):
    """Verständliche Meldung, warum Nachrichten gerade nicht gehen."""


class GeraetWeg(Exception):
    """Der Push-Dienst kennt das Gerät nicht mehr (App gelöscht, Erlaubnis entzogen)."""


class Stoerung(Exception):
    """Push-Dienst nicht erreichbar oder überlastet: später noch einmal versuchen."""


def _b64(roh: bytes) -> str:
    return base64.urlsafe_b64encode(roh).rstrip(b"=").decode("ascii")


def _roh(text, laenge: int) -> bytes:
    if not isinstance(text, str) or len(text) > 200:
        raise ValueError("Ungültiger Schlüssel des Geräts.")
    try:
        wert = base64.b64decode(text.rstrip("=") + "=" * (-len(text.rstrip("=")) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Ungültiger Schlüssel des Geräts.") from None
    if len(wert) != laenge:
        raise ValueError("Ungültiger Schlüssel des Geräts.")
    return wert


# --- Verschlüsselung (RFC 8291, eine Portion nach RFC 8188) ------------------------------------------------------------------
def verschluesseln(klartext: bytes, p256dh: str, auth: str, *, _privat=None, _salz: bytes | None = None) -> bytes:
    """Verschlüsselt für genau ein Gerät. `_privat` und `_salz` nur für den Prüfvektor des RFC."""
    import os
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def ableiten(salz: bytes, geheimnis: bytes, info: bytes, laenge: int) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=laenge, salt=salz, info=info).derive(geheimnis)

    if len(klartext) > MAX_TEXT:
        raise ValueError("Nachricht zu lang.")
    geraet_roh = _roh(p256dh, 65)
    geraet = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), geraet_roh)
    privat = _privat or ec.generate_private_key(ec.SECP256R1())
    eigener = privat.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    salz = _salz or os.urandom(16)
    ikm = ableiten(_roh(auth, 16), privat.exchange(ec.ECDH(), geraet), b"WebPush: info\0" + geraet_roh + eigener, 32)
    schluessel = ableiten(salz, ikm, b"Content-Encoding: aes128gcm\0", 16)
    nonce = ableiten(salz, ikm, b"Content-Encoding: nonce\0", 12)
    return salz + SATZ.to_bytes(4, "big") + bytes([len(eigener)]) + eigener + AESGCM(schluessel).encrypt(nonce, klartext + b"\x02", None)


def _privater_schluessel(text: str):
    from cryptography.hazmat.primitives.asymmetric import ec
    return ec.derive_private_key(int.from_bytes(_roh(text, 32), "big"), ec.SECP256R1())


def _oeffentlich(privat) -> str:
    from cryptography.hazmat.primitives import serialization
    return _b64(privat.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def geraet_pruefen(eingabe) -> dict:
    """Angaben des Browsers (PushSubscription) nach Form, Länge und erlaubtem Push-Dienst prüfen."""
    if not isinstance(eingabe, dict) or set(eingabe) != {"endpunkt", "p256dh", "auth", "auch_fertig"} or not isinstance(eingabe["auch_fertig"], bool):
        raise ValueError("Ungültige Angaben zum Gerät.")
    endpunkt_pruefen(eingabe["endpunkt"])
    punkt = _roh(eingabe["p256dh"], 65)
    _roh(eingabe["auth"], 16)
    from cryptography.hazmat.primitives.asymmetric import ec
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), punkt)
    except ValueError:
        raise ValueError("Ungültiger Schlüssel des Geräts.") from None
    return dict(eingabe)


def endpunkt_pruefen(endpunkt) -> str:
    if not isinstance(endpunkt, str) or not 20 <= len(endpunkt) <= MAX_ENDPUNKT or not endpunkt.isascii() or re.search(r"[\s\\\x00-\x1f\x7f]", endpunkt):
        raise ValueError("Ungültige Adresse des Push-Dienstes.")
    try:
        teile = urlsplit(endpunkt)
        fremd = teile.port is not None or "@" in teile.netloc or teile.fragment
    except ValueError:
        raise ValueError("Ungültige Adresse des Push-Dienstes.") from None
    if teile.scheme != "https" or fremd or not DIENSTE.match(teile.netloc):
        raise ValueError("Den Push-Dienst dieses Browsers unterstützt homebase nicht. Bitte Chrome, Edge, Firefox oder Safari verwenden.")
    return endpunkt


# --- Senden -----------------------------------------------------------------------------------------------------------------
class _KeineUmleitung(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ARG002 - nie an eine andere Adresse weiterschicken
        return None


def post(endpunkt: str, koerper: bytes, kopf: dict[str, str]) -> int:
    """Schickt die verschlüsselte Nachricht an den Push-Dienst und gibt den HTTP-Status zurück."""
    anfrage = urllib.request.Request(endpunkt, data=koerper, headers=kopf, method="POST")
    try:
        with urllib.request.build_opener(_KeineUmleitung).open(anfrage, timeout=10) as antwort:  # noqa: S310 - Adresse geprüft (DIENSTE)
            return antwort.status
    except urllib.error.HTTPError as fehler:
        fehler.close()
        return fehler.code


class Push:
    """Geräte, Schlüssel und Versand. `konto_gilt` sagt, ob ein Konto noch zu einem Elternteil gehört."""

    def __init__(self, speicher, geheim, jetzt, konto_gilt, post_fn=post, pausen=PAUSEN):
        self.speicher, self._geheim, self._jetzt, self._konto_gilt = speicher, geheim, jetzt, konto_gilt
        self.post_fn, self.pausen = post_fn, pausen
        self._sperre = threading.Lock()
        self._ausweise: dict[tuple[str, str], tuple[float, str]] = {}  # (Dienst, Schlüssel) -> (erstellt, Ausweis)

    # --- Schlüssel und Geräte ---
    def _schluessel(self, erzeugen: bool = False):
        """Immer frisch aus der Ablage: Nach einem Widerruf (einrichten loeschen) gilt der alte Schlüssel sofort nicht mehr."""
        with self._sperre:
            ablage = self._geheim()
            text = ablage.lesen(GEHEIMNIS)
            if text is None and erzeugen:
                from cryptography.hazmat.primitives.asymmetric import ec
                text = _b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))
                ablage.schreiben(GEHEIMNIS, text)
            return None if text is None else _privater_schluessel(text)

    def oeffentlicher_schluessel(self) -> str:
        try:
            return _oeffentlich(self._schluessel(erzeugen=True))
        except ImportError:
            raise PushFehler("Auf diesem Rechner fehlen Programmteile für Nachrichten (requirements.txt installieren).") from None
        except (geheim_modul.GeheimFehler, ValueError) as fehler:
            raise PushFehler(f"Nachrichten sind gerade nicht möglich. {fehler}") from None

    def anmelden(self, konto: str, eingabe) -> dict:
        """Gerät eintragen oder auffrischen. Dieselbe Adresse gibt es nur einmal; sie gehört danach diesem Konto."""
        schluessel = self.oeffentlicher_schluessel()
        geraet = geraet_pruefen(eingabe)
        self.speicher.push_geraet_setzen(konto, geraet, schluessel, self._jetzt(), MAX_GERAETE)
        return self.stand(konto, geraet["endpunkt"])

    def stand(self, konto: str, endpunkt: str) -> dict:
        g = next((g for g in self.speicher.push_geraete() if g["endpunkt"] == endpunkt and g["konto"] == konto), None)
        return {"ein": g is not None, "auch_fertig": bool(g and g["auch_fertig"]), "zuletzt": g and g["zuletzt"], "fehler": g and g["fehler"],
                "erneuern": bool(g and g["fehler"] == WEG)}  # die App holt sich dann eine neue Adresse beim Push-Dienst

    # --- Versand ---
    def _ausweis(self, privat, oeffentlich: str, dienst: str) -> str:
        with self._sperre:
            erstellt, ausweis = self._ausweise.get((dienst, oeffentlich), (0.0, ""))
            if not ausweis or not 0 <= time.time() - erstellt < AUSWEIS_ERNEUERN:
                import jwt
                erstellt = time.time()
                ausweis = jwt.encode({"aud": dienst, "exp": int(erstellt) + AUSWEIS_DAUER, "sub": ABSENDER}, privat, algorithm="ES256")
                self._ausweise = {k: v for k, v in self._ausweise.items() if k[1] == oeffentlich}  # nur zum gültigen Schlüssel
                self._ausweise[(dienst, oeffentlich)] = (erstellt, ausweis)
            return ausweis

    def _einmal(self, geraet: dict, nachricht: dict, kennung: str) -> None:
        """Ein Versuch. Löst GeraetWeg, Stoerung (wiederholen) oder PushFehler (endgültig) aus."""
        try:
            privat = self._schluessel()
        except geheim_modul.GeheimFehler as fehler:
            raise PushFehler(str(fehler)) from None
        if privat is None or (oeffentlich := _oeffentlich(privat)) != geraet["schluessel"]:
            raise GeraetWeg  # zu einem früheren Schlüssel angemeldet: Der Push-Dienst nähme nichts mehr an
        teile = urlsplit(endpunkt_pruefen(geraet["endpunkt"]))
        koerper = verschluesseln(json.dumps(nachricht, ensure_ascii=False).encode("utf-8"), geraet["p256dh"], geraet["auth"])
        kopf = {"Content-Type": "application/octet-stream", "Content-Encoding": "aes128gcm", "TTL": str(GUELTIG), "Urgency": "high",
                "Topic": _b64(hashlib.sha256(kennung.encode("utf-8")).digest())[:32],
                "Authorization": f"vapid t={self._ausweis(privat, oeffentlich, f'https://{teile.netloc}')}, k={oeffentlich}"}
        try:
            status = self.post_fn(geraet["endpunkt"], koerper, kopf)
        except (OSError, http.client.HTTPException) as fehler:  # Netz, TLS, Zeitüberschreitung, unlesbare Antwort
            raise Stoerung(f"Push-Dienst nicht erreichbar ({type(fehler).__name__}).") from None
        if status in (404, 410):
            raise GeraetWeg
        if status == 429 or status >= 500:
            raise Stoerung(f"Push-Dienst gerade gestört (Antwort {status}).")
        if not 200 <= status < 300:
            raise PushFehler(f"Der Push-Dienst hat die Nachricht abgelehnt (Antwort {status}).")

    def _zustellen(self, geraet: dict, nachricht: dict, kennung: str, pausen) -> str | None:
        """Schickt an ein Gerät und hält den Ausgang fest. Rückgabe: Fehlertext oder None (vom Push-Dienst angenommen)."""
        for pause in (*pausen, None):
            try:
                self._einmal(geraet, nachricht, kennung)
                fehler = None
            except GeraetWeg:  # bleibt eingetragen, damit die App beim nächsten Öffnen davon erfährt; geschickt wird nichts mehr
                fehler = WEG
            except Stoerung as stoerung:
                fehler = str(stoerung)
                if pause is not None:
                    time.sleep(pause)
                    if not any(g["endpunkt"] == geraet["endpunkt"] for g in self.speicher.push_geraete()):
                        return fehler  # inzwischen ausgeschaltet oder abgemeldet: nichts mehr schicken
                    continue
            except (PushFehler, ValueError) as problem:
                fehler = str(problem)
            self.speicher.push_ergebnis(geraet["endpunkt"], fehler, self._jetzt())
            return fehler

    def test(self, konto: str, endpunkt) -> str | None:
        """Testnachricht an ein Gerät dieses Kontos, sofort und ohne Wiederholung. Rückgabe wie _zustellen."""
        endpunkt_pruefen(endpunkt)
        geraet = next((g for g in self.speicher.push_geraete() if g["endpunkt"] == endpunkt and g["konto"] == konto), None)
        if geraet is None:
            return "Für dieses Gerät sind Nachrichten nicht eingeschaltet."
        return self._zustellen(geraet, nachricht("Testnachricht von homebase", "Nachrichten kommen auf diesem Gerät an.", "#/profil", "test",
                                                 self._jetzt()), "test", ())

    def senden(self, meldung: dict | None, kennung: str) -> threading.Thread | None:
        """Schickt im Hintergrund an alle Geräte der Eltern. Fehler hier erreichen den Aufrufer nie: Die Bestellung ist schon fertig."""
        if meldung is None:
            return None
        try:
            geraete = [g for g in self.speicher.push_geraete() if g["fehler"] != WEG and self._konto_gilt(g["konto"])
                       and (meldung["problem"] or g["auch_fertig"])]
            if not geraete:
                return None
            inhalt = nachricht(meldung["titel"], meldung["text"], meldung["ziel"], kennung, self._jetzt())
            faden = threading.Thread(target=self._verteilen, args=(geraete, inhalt, kennung), daemon=True, name="homebase-push")
            faden.start()
            return faden
        except Exception as fehler:  # noqa: BLE001
            print(f"Pushnachricht nicht verschickt: {type(fehler).__name__}", file=sys.stderr, flush=True)
            return None

    def _verteilen(self, geraete: list[dict], inhalt: dict, kennung: str) -> None:
        """Je Gerät ein eigener Faden: Eine Störung bei einem Push-Dienst verzögert die anderen Geräte nicht."""
        def eines(geraet: dict) -> None:
            try:
                self._zustellen(geraet, inhalt, kennung, self.pausen)
            except Exception as fehler:  # noqa: BLE001 - nur die Art, nie Adresse oder Inhalt
                print(f"Pushnachricht nicht verschickt: {type(fehler).__name__}", file=sys.stderr, flush=True)
        faeden = [threading.Thread(target=eines, args=(g,), daemon=True, name="homebase-push-geraet") for g in geraete]
        for f in faeden:
            f.start()
        for f in faeden:
            f.join()


# --- Inhalte ------------------------------------------------------------------------------------------------------------------
def nachricht(titel: str, text: str, ziel: str, kennung: str, jetzt: datetime) -> dict:
    """Inhalt für den Service Worker (sw.js). kennung: Eine spätere Nachricht zum selben Auftrag ersetzt die frühere."""
    return {"titel": titel, "text": text, "ziel": ziel, "kennung": f"homebase-{kennung}", "zeit": int(jetzt.timestamp() * 1000)}


def _tage_satz(anfang: str, zeilen: list[dict]) -> str:
    tage: dict[str, set] = {}
    for z in zeilen:
        tage.setdefault(z["datum"], set()).add(z["kind"])
    texte = []
    for datum, kinder in sorted(tage.items())[:MAX_TAGE_IM_TEXT]:
        tag = date.fromisoformat(datum)
        texte.append(f"{WOCHENTAGE[tag.weekday()]} {tag:%d.%m.}" + (f" ({len(kinder)} Kinder)" if len(kinder) > 1 else ""))
    rest = len(tage) - MAX_TAGE_IM_TEXT
    satz = f"{anfang}: {', '.join(texte)}" + (f" und {rest} weitere{'r Tag' if rest == 1 else ' Tage'}" if rest > 0 else "")
    return satz if satz.endswith(".") else satz + "."


def _bestaetigte(eingabe) -> set[tuple[str, str]]:
    """Kind-Tag-Paare, die der Nutzer bestellen oder abbestellen wollte. Tage, die schon die Vorschau ausschloss, zählen nicht."""
    if not isinstance(eingabe, dict):
        return set()
    bestaetigt = eingabe.get("bestaetigt")
    zeilen = [*((bestaetigt.get("tage") if isinstance(bestaetigt, dict) else None) or []), *(eingabe.get("lesen") or [])]
    return {(z["kind"], z["datum"]) for z in zeilen}


SCHON_BESTELLT = "schon bestellt"  # so nennt der Bestellkern übersprungene Tage, die MensaMax schon bestellt zeigt


def _auswerten(ergebnis: dict, gewollt: set | None) -> tuple[list, list, list]:
    """(geklappt, nicht geklappt, nicht bestätigt) mit Kind und Datum. gewollt=None: alle Tage zählen (Automatik)."""
    def zeilen(*namen):
        return [z for name in namen for z in ergebnis.get(name) or [] if gewollt is None or (z["kind"], z["datum"]) in gewollt]
    nicht = [z for z in zeilen("nicht_gebucht") if z.get("grund") != ablauf.ABGEBROCHEN_GRUND]  # selbst abgebrochen: keine Störung
    if gewollt is not None:
        # Von Hand gewählt, aber beim Start vom Familienplan oder von MensaMax ausgeschlossen (z. B. neue Ausnahme, während die Bestellung
        # wartete): Der Tag fehlt, wie in der App. Die Automatik lässt solche Tage dagegen absichtlich aus.
        nicht += [z for z in zeilen("uebersprungen") if z.get("grund") != SCHON_BESTELLT]
    return zeilen("gebucht"), nicht, zeilen("unklar", "stand_unbekannt")


def ergebnis_nachricht(teile: list[tuple[str, dict | None, set | None]], ziel: str | None = None, automatisch: bool = False) -> dict | None:
    """Meldung zu einem fertigen Auftrag oder None, wenn es nichts zu sagen gibt. teile: je Aktion („bestellen“, „abbestellen“) das Ergebnis
    (None: gar nicht gesendet) und die gewollten Kind-Tag-Paare."""
    saetze, erledigt, tage = [], [], []
    geklappt_gesamt = nicht_gesamt = offen_gesamt = 0
    for aktion, ergebnis, gewollt in teile:
        wort = "bestellt" if aktion == "bestellen" else "abbestellt"
        if ergebnis is None:
            geklappt, offen = [], []
            nicht = [{"kind": k, "datum": d} for k, d in gewollt or ()]
        else:
            geklappt, nicht, offen = _auswerten(ergebnis, gewollt)
        geklappt_gesamt, nicht_gesamt, offen_gesamt = geklappt_gesamt + len(geklappt), nicht_gesamt + len(nicht), offen_gesamt + len(offen)
        if nicht:
            saetze.append(_tage_satz(f"Nicht {wort}", nicht))
        if offen:
            saetze.append(_tage_satz(f"Stand unbekannt ({'Bestellung' if aktion == 'bestellen' else 'Abbestellung'})", offen))
        if geklappt:
            erledigt.append(f"{len(geklappt)} Essen {wort}")
        tage += [z["datum"] for z in nicht + offen or geklappt]
    name = "Automatische Bestellung" if automatisch else "Bestellung" if any(a == "bestellen" for a, _, _ in teile) else "Abbestellung"
    if saetze:
        titel = f"{name}: nicht alles hat geklappt" if geklappt_gesamt else f"{name} hat nicht geklappt" if nicht_gesamt else f"{name} nicht bestätigt"
        text = " ".join(saetze) + " Bitte in homebase nachsehen."
    elif erledigt:
        titel, text = f"{name} fertig", f"{' und '.join(erledigt)}, von MensaMax bestätigt."
    else:
        return None
    return {"problem": bool(saetze), "titel": titel, "text": text, "ziel": ziel or f"#/organisieren/essen/{min(tage)}"}


def bestell_nachricht(eingabe, status: int, daten, dauer: float) -> dict | None:
    """Meldung zu einem Auftrag von Hand (`bestellen` oder `beides` der Steuerung)."""
    if not isinstance(eingabe, dict) or not isinstance(daten, dict) or daten.get("wiederholt"):
        return None  # eine Wiederholung liest nur ein früheres Ergebnis
    if status == 409:
        if daten.get("abgebrochen") or dauer < ABLEHNUNG_AB:
            return None
        return {"problem": True, "titel": "Bestellung nicht gesendet", "ziel": "#/organisieren/essen",
                "text": "Es wurde nichts bestellt oder abbestellt. Den Grund zeigt homebase unter „Essen“."}
    if status not in (200, 201):
        return None
    if "abbestellen" not in daten:
        return ergebnis_nachricht([(daten.get("aktion") or eingabe.get("aktion") or "bestellen", daten, _bestaetigte(eingabe))])
    gewollt = {aktion: _bestaetigte(eingabe.get(aktion)) for aktion in ("abbestellen", "bestellen")}
    teile = [("abbestellen", daten["abbestellen"], gewollt["abbestellen"])]
    if daten.get("bestellen") is not None or not daten.get("abgebrochen"):
        teile.append(("bestellen", daten.get("bestellen"), gewollt["bestellen"]))
    return ergebnis_nachricht(teile)


def automatik_nachricht(ergebnis: dict | None, ziel: date) -> dict | None:
    """Meldung zu einem abgeschlossenen Lauf der automatischen Wochenbestellung, eingeordnet wie im Profil. Einzelheiten stehen unter Profil → Automatisch bestellen."""
    if not ergebnis:
        return None
    if ergebnis.get("fehler"):
        return {"problem": True, "titel": "Automatische Bestellung hat nicht geklappt", "ziel": "#/profil/automatik",
                "text": f"Für die Woche ab {ziel:%d.%m.} wurde nichts bestellt. Den Grund zeigt homebase unter Profil → Automatisch bestellen."}
    return ergebnis_nachricht([("bestellen", ergebnis, None)], "#/profil/automatik", automatisch=True)


def reihe_angehalten(meldung: dict | None) -> dict | None:
    """Ergänzt eine Störung: Weitere Bestellungen starten erst, wenn jemand die Reihe fortsetzt (Kern 1.16.0)."""
    if meldung is None or not meldung["problem"]:
        return meldung
    return {**meldung, "text": f"{meldung['text']} Weitere Bestellungen warten, bis du sie dort fortsetzt."}


def neustart_nachricht(anzahl: int) -> dict:
    """Bestellungen, die beim Ende von homebase noch warteten. Sie werden nie nachgeholt."""
    wer = "eine wartende Bestellung an der Reihe war" if anzahl == 1 else f"{anzahl} wartende Bestellungen an der Reihe waren"
    return {"problem": True, "titel": "Bestellung nicht gesendet", "ziel": "#/organisieren/essen",
            "text": f"homebase wurde neu gestartet, bevor {wer}. Dafür wurde nichts gesendet. Bitte bei Bedarf neu bestellen."}
