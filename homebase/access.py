"""Anmeldung am Fernzugang über Cloudflare Access (ADR 0007 im Home-Lab-Repo).

Vor homebase steht Cloudflare Access: Nur freigegebene E-Mail-Adressen kommen durch, und Cloudflare hängt jeder Anfrage einen
signierten Nachweis an (Kopfzeile `Cf-Access-Jwt-Assertion`, ein JWT mit RS256). homebase prüft diesen Nachweis am externen
Eingang selbst nach (Signatur, Aussteller, Anwendungskennung, Gültigkeitszeitraum) und ordnet die E-Mail-Adresse einem
Elternprofil zu. Ohne gültigen Nachweis gibt es keinen Zugriff, auch wenn Access versehentlich abgeschaltet ist (fail-closed).

Die Prüfung nutzt PyJWT mit `cryptography`, wie Cloudflare es dokumentiert. Das ist die ausdrücklich benannte Ausnahme von
„nur Standardbibliothek“ (DEVELOPMENT_GUIDELINES, Abschnitt 2); dieses Modul wird nur geladen, wenn der Fernzugang
eingeschaltet ist (HOMEBASE_ACCESS=ein).

Schlüssel: Cloudflare veröffentlicht sie unter `https://<team>/cdn-cgi/access/certs` und wechselt sie alle sechs Wochen; der
alte Schlüssel gilt danach noch sieben Tage. homebase hält die Schlüssel vor, lädt bei einem unbekannten Schlüssel höchstens
einmal pro Minute nach und frischt sie stündlich auf. Schlägt das Auffrischen fehl, gelten die vorhandenen Schlüssel weiter;
gibt es gar keine, wird jede Anfrage abgelehnt (503).

Quelle (Stand 12/2026): https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

import jwt

KOPF = "Cf-Access-Jwt-Assertion"
ALGORITHMUS = "RS256"
ABMELDEN = "/cdn-cgi/access/logout"  # beendet die Cloudflare-Sitzung (auf der Adresse der Anwendung)
SPIELRAUM = 30  # Sekunden Uhrabweichung zwischen Cloudflare und dem Server
NACHLADEN_PAUSE = 60  # höchstens so oft bei unbekanntem Schlüssel nachladen
FEHLER_PAUSE = 10  # nach einem fehlgeschlagenen Laden
AUFFRISCHEN = 3600  # vorhandene Schlüssel stündlich auffrischen (entfernte Schlüssel gelten dann nicht mehr)
MAX_NACHWEIS = 8192
MAX_SCHLUESSELDATEI = 65536
MAX_SCHLUESSEL = 20
TEAM = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.cloudflareaccess\.com$")
AUD = re.compile(r"^[0-9a-f]{32,128}$")
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")


class Abgelehnt(Exception):
    """Der Nachweis fehlt, ist ungültig oder gehört zu keiner freigegebenen Person (Antwort 401)."""


class NichtPruefbar(Exception):
    """Die Schlüssel von Cloudflare sind nicht verfügbar; geprüft werden kann gerade nicht (Antwort 503)."""


def schluessel_holen(url: str) -> bytes:
    """Lädt die Schlüsseldatei von Cloudflare (nur HTTPS, kurze Zeitüberschreitung, begrenzte Größe)."""
    if not url.startswith("https://"):
        raise NichtPruefbar("Schlüssel nur über HTTPS")
    anfrage = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "homebase"})
    with urllib.request.urlopen(anfrage, timeout=5) as antwort:  # noqa: S310 - Adresse fest auf https://<team>
        roh = antwort.read(MAX_SCHLUESSELDATEI + 1)
    if len(roh) > MAX_SCHLUESSELDATEI:
        raise NichtPruefbar("Schlüsseldatei zu groß")
    return roh


def konfiguration_pruefen(team: str, aud: str, personen) -> dict[str, str]:
    """Prüft Teamadresse, Anwendungskennung und die Zuordnung E-Mail → Person; gibt die Zuordnung in Kleinschreibung zurück."""
    if not isinstance(team, str) or not TEAM.match(team):
        raise ValueError("HOMEBASE_ACCESS_TEAM muss die Teamadresse sein, z. B. familie.cloudflareaccess.com")
    if not isinstance(aud, str) or not AUD.match(aud):
        raise ValueError("HOMEBASE_ACCESS_AUD muss die Anwendungskennung (AUD-Tag) der Access-Anwendung sein")
    if not isinstance(personen, dict) or not personen:
        raise ValueError("HOMEBASE_ACCESS_PERSONEN muss mindestens eine E-Mail-Adresse einem Elternteil zuordnen")
    zuordnung: dict[str, str] = {}
    for email, person in personen.items():
        if not isinstance(email, str) or not EMAIL.match(email) or not isinstance(person, str) or not person:
            raise ValueError("HOMEBASE_ACCESS_PERSONEN: je Eintrag eine E-Mail-Adresse und die Kennung eines Elternteils")
        schluessel = email.strip().casefold()
        if schluessel in zuordnung:
            raise ValueError("HOMEBASE_ACCESS_PERSONEN: eine E-Mail-Adresse ist doppelt angegeben")
        zuordnung[schluessel] = person
    return zuordnung


class Pruefer:
    """Prüft den Access-Nachweis einer Anfrage und liefert die zugeordnete Person."""

    def __init__(self, team: str, aud: str, personen: dict[str, str], holen=schluessel_holen, uhr=time.monotonic):
        self.zuordnung = konfiguration_pruefen(team, aud, personen)
        self.aussteller = f"https://{team}"
        self.adresse = f"https://{team}/cdn-cgi/access/certs"
        self.aud = aud
        self._holen = holen
        self._uhr = uhr
        self._schluessel: dict[str, object] = {}
        self._zurueckgezogen: set[str] = set()  # Schlüssel, die Cloudflare nicht mehr veröffentlicht
        self._geladen: float | None = None  # Zeitpunkt des letzten erfolgreichen Ladens
        self._versucht: float | None = None  # Zeitpunkt des letzten Versuchs (auch fehlgeschlagen)
        self._ok = True  # letzter Versuch erfolgreich
        self._sperre = threading.Lock()

    def _laden(self) -> None:
        """Lädt alle RS256-Schlüssel. Bei einem Fehler bleiben die bisherigen Schlüssel unverändert."""
        self._versucht = self._uhr()
        try:
            roh = json.loads(self._holen(self.adresse))
            eintraege = roh["keys"] if isinstance(roh, dict) else None
            if not isinstance(eintraege, list) or not eintraege:
                raise ValueError("keine Schlüssel")
            neu = {}
            for eintrag in eintraege[:MAX_SCHLUESSEL]:
                if not isinstance(eintrag, dict) or eintrag.get("kty") != "RSA" or eintrag.get("alg", ALGORITHMUS) != ALGORITHMUS \
                        or eintrag.get("use", "sig") != "sig" or not isinstance(eintrag.get("kid"), str) or not eintrag["kid"]:
                    continue
                neu[eintrag["kid"]] = jwt.PyJWK(eintrag, algorithm=ALGORITHMUS)
            if not neu:
                raise ValueError("keine RS256-Schlüssel")
        except Exception:  # noqa: BLE001 - Netz, JSON, Schlüsselformat: alles heißt „nicht geladen“
            self._ok = False
            return
        self._zurueckgezogen = (self._zurueckgezogen | set(self._schluessel)) - set(neu)
        self._schluessel = neu
        self._geladen = self._versucht
        self._ok = True

    def _darf_laden(self, jetzt: float, pause: float) -> bool:
        if self._versucht is None:
            return True
        return jetzt - self._versucht >= (pause if self._ok else min(pause, FEHLER_PAUSE))

    def _schluessel_fuer(self, kid: str):
        with self._sperre:
            jetzt = self._uhr()
            if self._geladen is not None and jetzt - self._geladen >= AUFFRISCHEN and self._darf_laden(jetzt, FEHLER_PAUSE):
                self._laden()
            schluessel = self._schluessel.get(kid)
            if schluessel is not None:
                return schluessel
            if kid in self._zurueckgezogen:
                raise Abgelehnt("zurückgezogener Schlüssel")
            if not self._darf_laden(jetzt, NACHLADEN_PAUSE):
                # Gerade erst geladen: Der Schlüssel kann neu sein (Wechsel bei Cloudflare). Kurz nicht prüfbar statt „abgelehnt“,
                # damit die App ihren Stand nicht löscht; nach der Pause wird nachgeladen.
                raise NichtPruefbar("Schlüssel unbekannt, Nachladen erst nach der Pause")
            self._laden()
            schluessel = self._schluessel.get(kid)
            if schluessel is not None:
                return schluessel
            if not self._schluessel or not self._ok:
                raise NichtPruefbar("Keine Schlüssel von Cloudflare verfügbar")
            raise Abgelehnt("unbekannter Schlüssel")

    def pruefen(self, nachweis: str | None) -> str:
        """Gibt die Kennung der Person zurück oder löst Abgelehnt bzw. NichtPruefbar aus."""
        return self.pruefen_mit_zeiten(nachweis)[0]

    def pruefen_mit_zeiten(self, nachweis: str | None) -> tuple[str, int, int]:
        """Wie pruefen, dazu Ausstellung und Ablauf des Nachweises (Unixzeit)."""
        if not isinstance(nachweis, str) or not nachweis or len(nachweis) > MAX_NACHWEIS:
            raise Abgelehnt("kein Nachweis")
        try:
            kopf = jwt.get_unverified_header(nachweis)
        except jwt.PyJWTError:
            raise Abgelehnt("Nachweis nicht lesbar") from None
        if kopf.get("alg") != ALGORITHMUS:
            raise Abgelehnt("falscher Algorithmus")
        kid = kopf.get("kid")
        if not isinstance(kid, str) or not kid:
            raise Abgelehnt("Schlüsselkennung fehlt")
        schluessel = self._schluessel_fuer(kid)
        try:
            inhalt = jwt.decode(nachweis, schluessel, algorithms=[ALGORITHMUS], audience=self.aud, issuer=self.aussteller,
                                leeway=SPIELRAUM, options={"require": ["exp", "iat", "nbf", "iss", "aud"]})
        except jwt.PyJWTError:
            raise Abgelehnt("Nachweis ungültig") from None
        email = inhalt.get("email")
        if not isinstance(email, str):
            raise Abgelehnt("keine E-Mail-Adresse im Nachweis")
        person = self.zuordnung.get(email.strip().casefold())
        if person is None:
            raise Abgelehnt("E-Mail-Adresse nicht freigegeben")
        return person, int(inhalt["iat"]), int(inhalt["exp"])
