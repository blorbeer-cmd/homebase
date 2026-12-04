"""Zugang und Schutzregeln für das Google-Testkonto (docs/google-testkonto.md).

Nur für Tests: homebase selbst liest im Familienbetrieb weiter ausschließlich (homebase/quellen/google_kalender.py).
Dieses Modul darf im Testkalender schreiben, aber nur unter diesen Regeln:

1. Vor jedem Zugriff wird geprüft, dass der Kalender genau der erwartete Testkalender „homebase-test“ des
   Testkontos ist (eigener Kalender, nicht der Hauptkalender). Sonst Abbruch ohne Schreiben.
2. Jede Änderung geht mit sendUpdates=none an Google: niemand wird benachrichtigt.
3. Gäste nur mit Adressen unter example.org (reserviert, empfängt keine Mails).
4. Jeder angelegte Termin trägt eine unsichtbare Markierung. Aufgeräumt wird nur, was sie trägt.

Zugang einrichten (einmalig, am PC des Nutzers, Ausgabe direkt an GitHub, nie auf den Bildschirm):

    python -m tests.live.google_test zugang --client client_secret.json | gh secret set HOMEBASE_GOOGLE_TEST_ZUGANG
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, datetime, time, timedelta

from homebase import einrichten, regeln
from homebase.quellen import google_kalender

SCOPE_SCHREIBEN = "https://www.googleapis.com/auth/calendar.events"
SCOPES_TEST = (SCOPE_SCHREIBEN, google_kalender.SCOPE_LISTE)
TESTKALENDER = "homebase-test"
MARKIERUNG = "homebase_test"  # extendedProperties.private homebase_test=1: nur so markierte Termine werden je gelöscht
GAESTE_DOMAIN = "@example.org"
ZEITLIMIT = 20
# Die Client-Datei wird für die Erneuerung des Zugangs gebraucht (Status „Test“: Ablauf nach etwa 7 Tagen) und ist nur beim
# Anlegen des Clients vollständig herunterladbar: aufbewahren, nicht löschen (docs/google-testkonto.md).
ABSCHLUSSHINWEIS = ("Zugang weitergeleitet. Die Client-Datei sicher außerhalb des Repos aufbewahren (nicht löschen): "
                    "Sie wird gebraucht, um den Zugang zu erneuern.")


class TestkontoFehler(RuntimeError):
    """Schutzregel verletzt oder Google nicht wie erwartet. Die Meldung enthält keine Zugangsdaten."""


def _senden(methode: str, url: str, token: str, koerper: dict | None = None) -> dict | None:
    """Eine Anfrage an die Calendar API. 204/410 (gelöscht) ergeben None."""
    daten = json.dumps(koerper).encode("utf-8") if koerper is not None else None
    anfrage = urllib.request.Request(url, data=daten, method=methode, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "homebase-test"})
    try:
        with urllib.request.urlopen(anfrage, timeout=ZEITLIMIT) as antwort:
            inhalt = antwort.read(5_000_000)
            return json.loads(inhalt) if inhalt else None
    except urllib.error.HTTPError as fehler:
        if fehler.code in (404, 410) and methode in ("GET", "DELETE"):
            return None
        raise TestkontoFehler(f"Google antwortet mit HTTP {fehler.code} auf {methode}.") from None


class Testkalender:
    """Zugriff auf genau den Testkalender. `senden` ist für Offline-Tests austauschbar."""

    def __init__(self, token: str, kalender_id: str, konto: str, senden=_senden,
                 api_url: str = google_kalender.API_URL):
        self.token, self.kalender_id, self.konto = token, kalender_id, konto.strip().casefold()
        self.senden, self.api_url = senden, api_url
        self.lauf = secrets.token_hex(6)  # Kennung dieses Testlaufs in der Markierung
        self.geprueft = False

    # --- Schutzregel 1 ---------------------------------------------------------------
    def pruefen(self) -> None:
        """Bricht ab, wenn Kalender oder Konto nicht genau die erwarteten sind. Schreibt nichts."""
        if not self.kalender_id or self.kalender_id == "primary" or not self.konto:
            raise TestkontoFehler("Testkalender oder Testkonto nicht angegeben (nie der Hauptkalender).")
        liste = self.senden("GET", f"{self.api_url}/users/me/calendarList?maxResults=250", self.token) or {}
        eintraege = {k.get("id"): k for k in liste.get("items", []) if isinstance(k, dict)}
        haupt = next((k for k in eintraege.values() if k.get("primary") is True), None)
        if haupt is None or str(haupt.get("id", "")).casefold() != self.konto:
            raise TestkontoFehler("Verbunden ist nicht das erwartete Testkonto. Abbruch ohne Schreiben.")
        kal = eintraege.get(self.kalender_id)
        if kal is None or kal.get("summary") != TESTKALENDER or kal.get("accessRole") != "owner" or kal.get("primary"):
            raise TestkontoFehler(f"Kalender ist nicht der eigene Testkalender „{TESTKALENDER}“. Abbruch ohne Schreiben.")
        self.geprueft = True

    def _adresse(self, *teile: str, **parameter) -> str:
        if not self.geprueft:
            raise TestkontoFehler("Erst pruefen() aufrufen.")
        pfad = "/".join(urllib.parse.quote(t, safe="") for t in teile)
        url = f"{self.api_url}/calendars/{urllib.parse.quote(self.kalender_id, safe='')}/events"
        url += f"/{pfad}" if pfad else ""
        return url + ("?" + urllib.parse.urlencode(parameter) if parameter else "")

    # --- Schutzregeln 2 bis 4 ----------------------------------------------------------
    @staticmethod
    def _gaeste_pruefen(termin: dict) -> None:
        for gast in termin.get("attendees") or []:
            if not str(gast.get("email", "")).casefold().endswith(GAESTE_DOMAIN):
                raise TestkontoFehler(f"Gäste nur mit Adressen unter {GAESTE_DOMAIN}.")

    def anlegen(self, termin: dict) -> dict:
        self._gaeste_pruefen(termin)
        termin = {**termin, "extendedProperties": {"private": {MARKIERUNG: "1", "homebase_test_lauf": self.lauf}}}
        return self.senden("POST", self._adresse(sendUpdates="none"), self.token, termin)

    def aendern(self, termin_id: str, felder: dict) -> dict:
        self._gaeste_pruefen(felder)
        vorher = self.lesen(termin_id)
        if vorher is None or not markiert(vorher):
            raise TestkontoFehler("Nur markierte Testtermine werden geändert.")
        return self.senden("PATCH", self._adresse(termin_id, sendUpdates="none"), self.token, felder)

    def lesen(self, termin_id: str) -> dict | None:
        return self.senden("GET", self._adresse(termin_id), self.token)

    def instanzen(self, termin_id: str) -> list[dict]:
        return (self.senden("GET", self._adresse(termin_id, "instances", maxResults="50"), self.token) or {}).get("items", [])

    def absagen(self, termin_id: str) -> None:
        """Löscht einen markierten Termin oder eine Instanz einer markierten Serie."""
        vorher = self.lesen(termin_id)
        if vorher is None:
            return
        serie = vorher.get("recurringEventId")
        if not markiert(vorher) and not (isinstance(serie, str) and markiert(self.lesen(serie) or {})):
            raise TestkontoFehler("Nur markierte Testtermine werden gelöscht.")
        self.senden("DELETE", self._adresse(termin_id, sendUpdates="none"), self.token)

    def aufraeumen(self) -> int:
        """Löscht alle markierten Testtermine (auch von abgebrochenen Läufen), nie andere."""
        geloescht = 0
        seite = None
        for _ in range(20):
            parameter = {"privateExtendedProperty": f"{MARKIERUNG}=1", "maxResults": "250", "showDeleted": "false"}
            if seite:
                parameter["pageToken"] = seite
            antwort = self.senden("GET", self._adresse(**parameter), self.token) or {}
            for termin in antwort.get("items", []):
                if markiert(termin):
                    self.senden("DELETE", self._adresse(termin["id"], sendUpdates="none"), self.token)
                    geloescht += 1
            seite = antwort.get("nextPageToken")
            if not seite:
                return geloescht
        raise TestkontoFehler("Zu viele Seiten beim Aufräumen.")


def markiert(termin: dict) -> bool:
    return ((termin.get("extendedProperties") or {}).get("private") or {}).get(MARKIERUNG) == "1"


def zeitpunkt(tag: date, stunde: int, minute: int = 0) -> dict:
    return {"dateTime": datetime.combine(tag, time(stunde, minute), regeln.ZEITZONE).isoformat(), "timeZone": "Europe/Berlin"}


# --- Einrichtung des Testzugangs -----------------------------------------------------------
def zugang_einrichten(client_id: str, client_secret: str, oeffnen=webbrowser.open,
                      auth_url: str = google_kalender.AUTH_URL, token_url: str = google_kalender.TOKEN_URL) -> str:
    """OAuth mit Schreibrecht nur für das Testkonto. Gibt den Zugang als JSON-Text zurück."""
    zustand = secrets.token_urlsafe(24)
    pruefwert, herausforderung = google_kalender.pkce()
    rueckleitung, abwarten = einrichten.rueckleitung_abwarten(zustand)
    adresse = auth_url + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": rueckleitung, "response_type": "code", "scope": " ".join(SCOPES_TEST),
        "access_type": "offline", "prompt": "consent", "state": zustand,
        "code_challenge": herausforderung, "code_challenge_method": "S256"})
    print("Im Browser NUR mit dem Google-Testkonto anmelden (nie mit einem Familienkonto).", file=sys.stderr)
    print("Falls sich kein Browser öffnet, diese Adresse öffnen:\n" + adresse, file=sys.stderr)
    oeffnen(adresse)
    code = abwarten()
    anfrage = urllib.parse.urlencode({"client_id": client_id, "client_secret": client_secret, "code": code,
                                      "redirect_uri": rueckleitung, "grant_type": "authorization_code",
                                      "code_verifier": pruefwert}).encode("ascii")
    try:
        with urllib.request.urlopen(urllib.request.Request(token_url, data=anfrage), timeout=ZEITLIMIT) as antwort:
            werte = json.loads(antwort.read(100_000))
    except (urllib.error.URLError, ValueError):
        raise TestkontoFehler("Code konnte nicht eingelöst werden.") from None
    if set(str(werte.get("scope", "")).split()) != set(SCOPES_TEST) or not werte.get("refresh_token"):
        raise TestkontoFehler("Google hat nicht genau die beiden Rechte (Termine bearbeiten, Kalenderliste lesen) erteilt.")
    return json.dumps({"client_id": client_id, "client_secret": client_secret, "refresh_token": werte["refresh_token"]})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.live.google_test")
    unter = parser.add_subparsers(dest="befehl", required=True)
    zugang = unter.add_parser("zugang", help="Testzugang einrichten; Ausgabe direkt an 'gh secret set' weiterleiten")
    zugang.add_argument("--client", required=True, help="heruntergeladene Client-Datei (Desktop-App) des Testprojekts")
    args = parser.parse_args(argv)
    if sys.stdout.isatty():
        print("Der Zugang wird nie auf dem Bildschirm ausgegeben. Bitte an GitHub weiterleiten:\n"
              "  python -m tests.live.google_test zugang --client DATEI | gh secret set HOMEBASE_GOOGLE_TEST_ZUGANG",
              file=sys.stderr)
        return 2
    client_id, client_secret = einrichten.client_lesen(args.client)
    sys.stdout.write(zugang_einrichten(client_id, client_secret))
    print(ABSCHLUSSHINWEIS, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
