"""Schlanker Webserver für homebase (nur Python-Standardbibliothek).

Rechte prüft ausschließlich dieser Server: Ohne gültige Sitzung liefert die API nichts, der
Familienbildschirm erhält eingeschränkte Antworten und darf keine Einstellungen lesen oder ändern.
"""

from __future__ import annotations

import base64
import errno
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time as zeit
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import aenderungen, ansicht, daten as daten_modul, regeln, speicher as speicher_modul, zugang
from . import abruf as abruf_modul, arbeitskalender as arbeitskalender_modul, einrichten, erinnerung as erinnerung_modul, familie as familie_modul, geheim as geheim_modul
from . import mitteilungen as mitteilungen_modul, push as push_modul
from .bestellkern import ablauf as kern_ablauf, automatik as automatik_modul, buchungen as buchen_modul, kinderzeichen, mensamax, regeln as kern_regeln, sim as mensamax_sim, steuerung
from .quellen import google_kalender, konfiguration
from .ansicht import ELTERN, FAMILIE
from .regeln import Einstellungen

STATIC = Path(__file__).parent / "static"
STATIC_TYPEN = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
                ".png": "image/png", ".webmanifest": "application/manifest+json"}
COOKIE = "homebase_sitzung"
SITZUNGSDAUER = {ELTERN: 12 * 3600, FAMILIE: 90 * 24 * 3600}
MAX_KOERPER = 16384
MAX_ESSEN = 200  # Tage je Bestellung (Bestellkern)
MAX_ESSEN_WOCHEN = 12  # Zeitraum der Essen-Ansicht
# Bis zu 200 Tage mit Kind, Datum, Preis und Kontozuordnung; beim kombinierten Auftrag zusätzlich je Teil. Grenze wie in LunchLoop.
MAX_KOERPER_ESSEN = 384 * 1024
MAX_KOERPER_ZEICHEN = 48 * 1024  # ein kleines Foto (kinderzeichen.MAX_FOTO) als Text
_ZEICHEN_PFAD = re.compile(r"^/api/familie/kind/([a-z0-9][a-z0-9-]{0,39})/zeichen$")
MAX_VERWERFEN = 1_048_576  # so viel eines abgelehnten Anfrage-Körpers wird vor dem Schließen noch gelesen (siehe _rest_verwerfen)
FEHLVERSUCHE_LIMIT = 10
FEHLVERSUCHE_FENSTER = 600
MIN_CODE_LAENGE = 8
MAX_CODE_LAENGE = 200
ERSTES_DATUM, LETZTES_DATUM = date(2020, 1, 1), date(2035, 12, 31)
PERSONEN_ZUGANG = "person:"
CODE_NUR_INTERN = "Zugangscodes gibt es nur im Heimnetz. Am Fernzugang meldest du dich über Cloudflare an."
APP_PFAD = "/api/app"  # Bereich der Android-App am externen Eingang (ADR 0009), eigene Access-Anwendung
ACCESS_ABMELDEN = "/cdn-cgi/access/logout"  # beendet die Cloudflare-Sitzung (Adresse der Anwendung, siehe access.ABMELDEN)


# Paket 3: Laufende Aufträge, Vorschau und Bestellen bei echtem MensaMax steuert der gemeinsame Bestellkern (steuerung.Bestellsteuerung).
AuftragVerworfen = steuerung.AuftragVerworfen


verbindungs_kennung = speicher_modul.verbindungs_kennung


# Anfang des Grundes, wenn homebase die Rückfrage von MensaMax zur abgelaufenen Bestellfrist mit „Nein“ beantwortet hat
# (bestellkern.mensamax.FRIST_NEIN; dort nicht importiert, weil der Lesedienst Playwright nur bei Bedarf lädt).
FRIST_NEIN_ANFANG = "Bestellfrist in MensaMax abgelaufen"


def _foto_kennung(foto: str) -> str:
    """Kurzer Fingerabdruck eines Kinderfotos: Mit dem Foto ändern sich Adresse und ETag."""
    return hashlib.sha256(foto.encode("ascii")).hexdigest()[:16]


def mitteilungen_antwort(zustand, liste: list[dict]) -> dict:
    """heute: danach ordnet die Oberfläche „Heute“ und „Früher“, auch wenn die Uhr des Geräts falsch geht."""
    return {"mitteilungen": liste, "heute": regeln.lokal(zustand.jetzt()).date().isoformat()}


class Zustand(steuerung.Bestellsteuerung):
    """Laufzeitdaten des Servers: Daten, Einstellungen, Zugangscodes und Sitzungen. Das Bestellen bei echtem MensaMax steuert der
    gemeinsame Bestellkern (steuerung.Bestellsteuerung); homebase bestellt immer das Standardmenü (Entscheidung des Nutzers vom
    20.12.2026)."""

    MENUEWAHL = False
    BELEGT = (steuerung.Belegt, abruf_modul.AbrufBelegt)  # browser_belegen: auch der Zeitplan-Dienst kann den Browser halten

    def __init__(self, daten: dict, codes: dict[str, str], jetzt_fest: datetime | None = None,
                 datenordner: Path | str | None = None, iterationen: int = zugang.ITERATIONEN,
                 basis_roh: dict | None = None, echt: bool = False, geheim_fabrik=geheim_modul.standard,
                 google_urls: dict | None = None, personen_codes: dict[str, str] | None = None,
                 buchen: bool = False, buchen_fn=None, access=None, access_app=None, proxys=(),
                 server_betrieb: bool = False):
        for rolle, code in codes.items():
            if rolle not in ansicht.ROLLEN or not isinstance(code, str) or not MIN_CODE_LAENGE <= len(code) <= MAX_CODE_LAENGE:
                raise ValueError(f"Zugangscode für '{rolle}' muss {MIN_CODE_LAENGE} bis {MAX_CODE_LAENGE} Zeichen haben")
        if FAMILIE not in codes or codes.get(ELTERN) == codes[FAMILIE]:
            raise ValueError("Eltern und Familienbildschirm brauchen verschiedene Zugangscodes")
        if datenordner is not None and not Path(datenordner).is_dir():
            raise zugang.ZugangFehler(f"Datenordner '{datenordner}' existiert nicht")
        if echt and (datenordner is None or basis_roh is None):
            raise zugang.ZugangFehler("Lesebetrieb mit echten Quellen braucht einen Datenordner (HOMEBASE_DATENORDNER)")
        # Lesebetrieb (lesender Pilot): echte Daten nur lesen; Bestellen, Abbestellen und Umplanen sind gesperrt.
        self.echt = echt
        # Buchen bei echtem MensaMax (HOMEBASE_BUCHEN=ein): eigener Schalter, nur im Lesebetrieb, standardmäßig aus.
        if buchen and not echt:
            raise ValueError("Buchen (HOMEBASE_BUCHEN=ein) gibt es nur im Lesebetrieb mit echten Daten (HOMEBASE_QUELLEN=echt)")
        self.buchen = buchen
        # Fernzugang über Cloudflare Access (ADR 0007): Prüfer für den externen Eingang, sonst None. Echte Daten über den
        # Fernzugang kommen erst mit dem Serverbetrieb (Schritt 6); bis dahin nur Beispieldaten.
        if access is not None and echt and not server_betrieb:
            raise ValueError("Der Fernzugang (HOMEBASE_ACCESS=ein) mit echten Daten gibt es nur auf dem Home-Lab-Server (HOMEBASE_SERVER=ein)")
        self.access = access
        # Zweiter Prüfer für die Access-Anwendung der Android-App (ADR 0009), vorerst nur für den Versuch mit Beispieldaten.
        if access_app is not None and (access is None or echt):
            raise ValueError("Der Versuch der App-Anmeldung (HOMEBASE_ACCESS_APP_AUD) braucht den Fernzugang und Beispieldaten")
        self.access_app = access_app
        # Home-Lab-Server (HOMEBASE_SERVER=ein): Familie und Zugänge lassen sich dort mit persönlichem Elternzugang über HTTPS
        # in der App einrichten, auch über den Fernzugang (Entscheidung des Nutzers vom 07.12.2026, siehe _einrichten_sperre).
        self.server_betrieb = server_betrieb
        # Vertrauenswürdige Proxys (Traefik) am internen Eingang: nur deren X-Forwarded-For/-Proto zählen.
        self.proxys = tuple(proxys)
        self.buchen_fn = buchen_fn  # Ersatz für mensamax.buchen (Tests)
        # Aufträge aus abbestellen_lesend: Die Ausnahme muss vor jedem Klick noch gelten. Je Auftrag Tage, die von der Vorschau abweichen, mit Grund.
        self._wegen_ausnahme: dict[str, dict[tuple[str, str], str]] = {}
        # Zugänge (Kennwörter, Google) richtet die Einstellungsseite am PC selbst ein, auf dem Home-Lab-Server auch mit
        # persönlichem Elternzugang über HTTPS (siehe _einrichten_sperre).
        self.geheim_fabrik = geheim_fabrik
        self.google_urls = {"auth": google_kalender.AUTH_URL, "token": google_kalender.TOKEN_URL,
                            "api": google_kalender.API_URL, **(google_urls or {})}
        self.google_status: dict[str, dict] = {}  # Google-Konto -> laufende oder letzte Verbindung (mit Kennung)
        self.google_sperre = threading.Lock()  # Trennen und Abschluss einer Anmeldung schließen sich aus
        self.daten = daten
        self.jetzt_fest = jetzt_fest
        self.datenordner = Path(datenordner) if datenordner is not None else None
        self.iterationen = iterationen
        # Wochenrhythmus und Ausnahmen sind nur mit Datenordner änderbar (SQLite, Etappe B).
        self.speicher = None
        if self.datenordner is not None and basis_roh is not None:
            self.speicher = speicher_modul.Speicher(self.datenordner, basis_roh, echt=echt)
            self.speicher.mitteilungen_beginn(self.jetzt())
            self._abruf_version = self.speicher.abruf_version()
            self.daten = self.speicher.daten()
        self._aufgeraeumt: datetime | None = None  # letzte Löschung nach der Jahresfrist (E7) im Lesebetrieb
        self.einstellungen = Einstellungen()
        if self.speicher is not None:
            gespeichert = self.speicher.einstellungen_laden()
            if gespeichert:
                try:
                    self.einstellungen = einstellungen_pruefen(self.einstellungen, gespeichert)
                except ValueError as fehler:
                    raise daten_modul.DatenFehler(f"Gespeicherte Einstellungen ungültig: {fehler}") from None
        # Automatisch bestellen (eigene Einstellung, standardmäßig aus; wirkt nur mit HOMEBASE_BUCHEN=ein, automatik.py)
        self.automatik = automatik_modul.laden(self.speicher.automatik_laden()) if self.speicher is not None else automatik_modul.Einstellung()
        self._auto_sperre = threading.Lock()
        self._auto: dict = {"laeuft": False, "versuche": {}, "naechster_versuch": None, "meldung": None, "ziel": None}
        self._aus_wartet = 0  # Anfragen zum Ausschalten, die auf die Schreibsperre warten: Sie gehen jedem weiteren Klick vor
        self._automatik_wartet_laden()
        self.gespeichert, self.pruefer = self._zugaenge_laden(codes, personen_codes)
        if access is not None:
            eltern = {p["id"] for p in self.daten["personen"].values() if p["art"] == "elternteil"}
            if not set(access.zuordnung.values()) <= eltern:
                raise zugang.ZugangFehler("HOMEBASE_ACCESS_PERSONEN ordnet eine E-Mail-Adresse keinem Elternteil der Familiendaten zu")
        self.sitzungen: dict[str, tuple[str, float]] = {}
        self.fehlversuche: dict[str, list[float]] = {}
        self.sperre = threading.Lock()
        self.aendern_sperre = threading.Lock()
        # Schreibsperre, laufende Aufträge (je Kennung die Versuche mit ihren Kind-Tag-Paaren), Abbruchwünsche: gemeinsamer Kern
        self._steuerung_starten()
        # "Jetzt abrufen" (Google): ein Abruf zur Zeit in diesem Prozess, höchstens einer je Minute.
        self.abruf_sperre = threading.Lock()
        self._letzter_handabruf: float | None = None  # zeit.monotonic() des letzten Starts
        # "MensaMax abrufen": läuft im Hintergrund (Browser, Sekunden bis Minuten); die Oberfläche fragt den Status ab.
        self.mensamax_sperre = threading.Lock()
        self._mensamax_abruf: dict = {"zustand": "leer"}  # laufender oder letzter Abruf
        self._abruf_vor_nachlesen: dict = {"zustand": "leer"}  # der letzte Abruf, der kein Nachlesen offener Buchungen war
        self._abruf_konten: dict[int, dict] = {}  # Kontozuordnung beim Start dieser Abrufe (Nummer -> Kennzeichen je Kind), nie in Antworten
        self._mensamax_nr = 0
        self._mensamax_abbruch = threading.Event()
        self._letzter_mensamax: float | None = None  # zeit.monotonic() des letzten Starts
        self._nachlesen_zeit: float | None = None  # zeit.monotonic() des letzten Nachlesens offener Buchungen
        # Pushnachrichten an die Geräte der Eltern (push.py): nur mit echten Daten; ohne eingeschaltetes Gerät geschieht nichts
        self.push = push_modul.Push(self.speicher, self.geheim, self.jetzt, self._push_konto_gilt) if echt else None
        # Blocker im Arbeitskalender (arbeitskalender.py): nur mit echten Daten, je Elternteil einzuschalten
        self.arbeitskalender = arbeitskalender_modul.Arbeitskalender(self.speicher, self.geheim, self.jetzt, self.google_urls, self.push) if echt else None
        self._hintergrund: threading.Thread | None = None  # regelmäßige Klärung offener Buchungen (hintergrund_starten)
        self._ende = threading.Event()

    def _zugaenge_laden(self, codes, personen_codes):
        gespeichert = zugang.laden(self.datenordner)
        persoenlich = {k: v for k, v in gespeichert.items() if k.startswith(PERSONEN_ZUGANG)}
        pruefer = {FAMILIE: zugang.Pruefer(code=codes[FAMILIE])}
        if personen_codes is None and not persoenlich:
            if ELTERN not in codes:
                raise ValueError("Es fehlt der Zugang für Eltern")
            alt = gespeichert.get(ELTERN)
            if alt:
                pruefer[ELTERN] = zugang.Pruefer(eintrag=alt)
                if pruefer[ELTERN].passt(codes[FAMILIE]):
                    raise zugang.ZugangFehler("Gerätecode und gespeicherter Eltern-Code müssen verschieden sein")
                return {ELTERN: alt}, pruefer
            pruefer[ELTERN] = zugang.Pruefer(code=codes[ELTERN])
            return {}, pruefer

        eltern = {p["id"] for p in self.daten["personen"].values() if p["art"] == "elternteil"}
        if persoenlich and set(persoenlich) != {PERSONEN_ZUGANG + p for p in eltern}:
            raise zugang.ZugangFehler("Persönliche Zugänge passen nicht zu den Eltern in den Familiendaten")
        if not persoenlich:
            if not isinstance(personen_codes, dict) or set(personen_codes) != eltern or len(eltern) != 2:
                raise zugang.ZugangFehler("Für genau beide Elternteile einen persönlichen Code hinterlegen")
            werte = list(personen_codes.values())
            if any(not isinstance(code, str) or not MIN_CODE_LAENGE <= len(code) <= MAX_CODE_LAENGE for code in werte):
                raise zugang.ZugangFehler("Persönliche Codes müssen 8 bis 200 Zeichen haben")
            alt = zugang.Pruefer(eintrag=gespeichert[ELTERN]) if ELTERN in gespeichert else None
            if len(set(werte + list(codes.values()))) != len(werte) + len(codes) or (alt and any(alt.passt(c) for c in werte)):
                raise zugang.ZugangFehler("Persönliche Codes, alter Eltern-Code und Gerätecode müssen verschieden sein")
            if self.datenordner is None:
                raise zugang.ZugangFehler("Persönliche Zugänge brauchen einen Datenordner (HOMEBASE_DATENORDNER)")
            persoenlich = {PERSONEN_ZUGANG + p: zugang.hash_erzeugen(c, self.iterationen) for p, c in personen_codes.items()}
            try:
                zugang.speichern(self.datenordner, persoenlich, self.jetzt())
            except OSError:
                raise zugang.ZugangFehler("Persönliche Zugänge konnten nicht gespeichert werden") from None
        for konto, eintrag in persoenlich.items():
            pruefer[konto] = zugang.Pruefer(eintrag=eintrag)
            if pruefer[konto].passt(codes[FAMILIE]):
                raise zugang.ZugangFehler("Gerätecode und persönliche Codes müssen verschieden sein")
        return persoenlich, pruefer

    def google_jetzt_abrufen(self) -> tuple[HTTPStatus, dict]:
        """Liest die Google-Kalender sofort (wie 'python -m homebase.abruf google') und gibt (Status, Antwort) zurück.
        Nur im Lesebetrieb. Dieselbe Sperre wie der Kommandozeilen-Abruf; läuft schon einer, gibt es sofort eine Meldung."""
        if not self.echt or self.speicher is None:
            return HTTPStatus.CONFLICT, {"fehler": "Abrufen ist nur im Lesebetrieb mit echten Daten möglich (HOMEBASE_QUELLEN=echt)."}
        if not self.abruf_sperre.acquire(blocking=False):
            return HTTPStatus.CONFLICT, {"fehler": "Ein Abruf läuft gerade. Bitte kurz warten und den Stand danach ansehen."}
        try:
            jetzt_zeit = zeit.monotonic()
            if self._letzter_handabruf is not None and jetzt_zeit - self._letzter_handabruf < ABRUF_PAUSE:
                rest = int(ABRUF_PAUSE - (jetzt_zeit - self._letzter_handabruf)) + 1
                return HTTPStatus.TOO_MANY_REQUESTS, {
                    "fehler": f"Der Kalender wurde gerade erst abgerufen. Bitte in {rest} Sekunden erneut versuchen."}
            try:
                geheim = self.geheim()
                quellen = konfiguration.lesen(self.speicher.familie())
                if not quellen.kalender:
                    return HTTPStatus.CONFLICT, {"fehler": "Es ist noch kein Google-Kalender zugeordnet (Profil → Familie)."}
                with abruf_modul.allein(self.datenordner):
                    self._letzter_handabruf = jetzt_zeit
                    jetzt = self.jetzt()
                    meldungen = abruf_modul.google_abrufen(
                        self.speicher, quellen, geheim, jetzt, zeitraum=self.einstellungen.kalender_zeitraum,
                        token_url=self.google_urls["token"], api_url=self.google_urls["api"])
            except (abruf_modul.AbrufFehler, geheim_modul.GeheimFehler) as fehler:
                return HTTPStatus.CONFLICT, {"fehler": str(fehler)}
        finally:
            self.abruf_sperre.release()
        self.auffrischen()
        probleme = [m for m in meldungen if "Stand unbekannt" in m]
        return HTTPStatus.OK, {"ok": not probleme, "abgerufen": jetzt.isoformat(timespec="seconds"),
                               "kalender": len(meldungen), "probleme": len(probleme), "meldungen": meldungen}

    def mensamax_abruf_starten(self, datum, anzahl=1, kind=None, nachlesen=False) -> tuple[HTTPStatus, dict]:
        """Startet das Lesen von `anzahl` Wochen ab der Woche von `datum` (alle Kinder mit MensaMax-Konto, oder nur `kind`)
        im Hintergrund und gibt sofort den Status zurück. Nur im Lesebetrieb. Gleiche Sperre wie der Kommandozeilen-Abruf (abruf.allein), sie wird schon hier
        belegt: Läuft ein anderer Abruf, gibt es sofort eine Meldung statt einer Wartezeit. Höchstens ein Abruf je Minute.
        nachlesen: Lesen offener Buchungen; es zählt nicht als Abrufstand der Essen-Ansicht (essen_abrufstand)."""
        if not self.echt or self.speicher is None:
            return HTTPStatus.CONFLICT, {"fehler": "Abrufen ist nur im Lesebetrieb mit echten Daten möglich (HOMEBASE_QUELLEN=echt)."}
        try:
            wochen = abruf_modul.mensamax_wochen(datum, regeln.lokal(self.jetzt()).date(), anzahl)
        except ValueError as fehler:
            return HTTPStatus.BAD_REQUEST, {"fehler": str(fehler)}
        if kind is not None and (not isinstance(kind, str) or not kind):
            return HTTPStatus.BAD_REQUEST, {"fehler": "Bitte ein Kind angeben."}
        with self.mensamax_sperre:
            if self._mensamax_abruf.get("zustand") == "laeuft":
                return HTTPStatus.CONFLICT, {"fehler": "Ein MensaMax-Abruf läuft gerade. Bitte kurz warten und das Ergebnis abwarten.",
                                             "abruf": self._mensamax_abruf}
            jetzt_zeit = zeit.monotonic()
            if self._letzter_mensamax is not None and jetzt_zeit - self._letzter_mensamax < ABRUF_PAUSE:
                rest = int(ABRUF_PAUSE - (jetzt_zeit - self._letzter_mensamax)) + 1
                return HTTPStatus.TOO_MANY_REQUESTS, {
                    "fehler": f"MensaMax wurde gerade erst abgerufen. Bitte in {rest} Sekunden erneut versuchen."}
            stapel = ExitStack()
            try:
                abruf_modul.playwright_pruefen()  # fehlende Abhängigkeiten sofort melden, nicht erst im Hintergrund
                geheim = self.geheim()
                quellen = konfiguration.lesen(self.speicher.familie())
                if not quellen.mensamax:
                    return HTTPStatus.CONFLICT, {"fehler": "Es ist noch kein MensaMax-Konto zugeordnet (Profil → Familie)."}
                if kind is not None and kind not in {k.kind for k in quellen.mensamax}:
                    return HTTPStatus.BAD_REQUEST, {"fehler": "Für dieses Kind ist kein MensaMax-Konto zugeordnet."}
                stapel.enter_context(abruf_modul.allein(self.datenordner))
            except (abruf_modul.AbrufFehler, geheim_modul.GeheimFehler) as fehler:
                stapel.close()
                return HTTPStatus.CONFLICT, {"fehler": str(fehler)}
            jetzt = self.jetzt()
            self._letzter_mensamax = jetzt_zeit
            self._mensamax_nr += 1
            status = {"nr": self._mensamax_nr, "zustand": "laeuft", "woche": wochen[0].isoformat(),
                      "wochen": [w.isoformat() for w in wochen], "kind": kind, "nachlesen": nachlesen, "fortschritt": None, "abbruch": False,
                      "gestartet": jetzt.isoformat(timespec="seconds"), "beendet": None, "ok": None, "text": None, "meldungen": []}
            if not self._mensamax_abruf.get("nachlesen"):
                self._abruf_vor_nachlesen = self._mensamax_abruf
            self._mensamax_abruf = status
            self._abruf_konten = {nr: k for nr, k in self._abruf_konten.items() if nr == self._abruf_vor_nachlesen.get("nr")}
            self._abruf_konten[self._mensamax_nr] = self.speicher.mensamax_kennzeichen()
            self._mensamax_abbruch = threading.Event()
            try:
                threading.Thread(target=self._mensamax_lauf, args=(status, stapel, quellen, geheim, jetzt, wochen, kind, self._mensamax_abbruch),
                                 daemon=True).start()
            except BaseException:
                stapel.close()
                self._mensamax_abruf = {"zustand": "leer"}
                raise
            return HTTPStatus.ACCEPTED, dict(status)

    def _mensamax_lauf(self, status: dict, stapel: ExitStack, quellen, geheim, jetzt: datetime, wochen: list,
                       kind: str | None = None, abbruch: threading.Event | None = None) -> None:
        meldungen: list[str] = []

        def fortschritt(kind_nr: int, kinder: int, woche_nr: int, anzahl: int) -> None:
            with self.mensamax_sperre:
                status["fortschritt"] = {"kind_nr": kind_nr, "kinder": kinder, "woche_nr": woche_nr, "wochen": anzahl}

        try:
            with stapel:  # gibt die Sperre am Ende frei
                kanal = os.environ.get("HOMEBASE_BROWSER_KANAL", "msedge") or None
                try:
                    meldungen = abruf_modul.mensamax_abrufen(self.speicher, quellen, geheim, jetzt, kanal, wochen, kind=kind,
                                                             fortschritt=fortschritt, abbruch=abbruch.is_set if abbruch else None)
                finally:
                    if status["nachlesen"]:  # Vermerk für Speicher.letzter_mensamax_abruf
                        self.speicher.protokollieren("mensamax-nachlesen", "offene Buchungen", True, None, jetzt)
            self.auffrischen()
            probleme = [m for m in meldungen if "Stand unbekannt" in m]
            kinder = 1 if kind else len(quellen.mensamax)
            wann = f"{regeln.lokal(self.jetzt()):%H:%M}"
            raum = f"die Woche ab {wochen[0]:%d.%m.%Y}" if len(wochen) == 1 else f"{len(wochen)} Wochen ab {wochen[0]:%d.%m.%Y}"
            gesamt = kinder * len(wochen)
            if abbruch is not None and abbruch.is_set():
                ergebnis = ("abgebrochen", False, f"Abruf um {wann} Uhr abgebrochen: {len(meldungen)} von {gesamt} Kind-Wochen gelesen"
                            f"{f', davon {len(probleme)} mit Stand unbekannt' if probleme else ''}. "
                            "Nicht gelesene Wochen bleiben auf ihrem bisherigen Stand.")
            elif probleme:
                teil = (f"bei {len(probleme)} von {kinder} Kindern" if len(wochen) == 1
                        else f"{len(probleme)} von {gesamt} Kind-Wochen")
                ergebnis = ("fehler", False, f"Abruf um {wann} Uhr für {raum} mit Problemen: {teil} unvollständig (Stand unbekannt).")
            else:
                ergebnis = ("fertig", True, f"MensaMax um {wann} Uhr abgerufen für {raum} (Kinder: {kinder}).")
        except Exception as fehler:  # noqa: BLE001 - nie als Erfolg melden; Details nur als Art des Fehlers
            ergebnis = ("fehler", False, f"Der Abruf ist unerwartet fehlgeschlagen ({type(fehler).__name__}). Stand unbekannt.")
        with self.mensamax_sperre:
            status.update(zustand=ergebnis[0], ok=ergebnis[1], text=ergebnis[2], meldungen=meldungen,
                          beendet=self.jetzt().isoformat(timespec="seconds"))

    def mensamax_abruf_abbrechen(self, nr) -> tuple[HTTPStatus, dict]:
        """Bittet den laufenden MensaMax-Abruf mit der Nummer `nr`, nach dem aktuellen Schritt zu enden (der Browser liest eine
        Woche zu Ende). Die Nummer ist die des angezeigten Laufs: Ein Tab mit veralteter Anzeige beendet nie einen neueren Lauf."""
        if not self.echt or self.speicher is None:
            return HTTPStatus.CONFLICT, {"fehler": "Abrufen ist nur im Lesebetrieb mit echten Daten möglich (HOMEBASE_QUELLEN=echt)."}
        if isinstance(nr, bool) or not isinstance(nr, int) or nr < 1:
            return HTTPStatus.BAD_REQUEST, {"fehler": "Bitte die Nummer des angezeigten Abrufs angeben."}
        with self.mensamax_sperre:
            if self._mensamax_abruf.get("zustand") != "laeuft":
                return HTTPStatus.CONFLICT, {"fehler": "Es läuft gerade kein MensaMax-Abruf."}
            if self._mensamax_abruf.get("nr") != nr:
                return HTTPStatus.CONFLICT, {"fehler": "Dieser Abruf ist schon beendet; es läuft ein anderer. Bitte die Anzeige aktualisieren.",
                                             "abruf": dict(self._mensamax_abruf)}
            self._mensamax_abbruch.set()
            self._mensamax_abruf["abbruch"] = True
            return HTTPStatus.OK, dict(self._mensamax_abruf)

    def mensamax_abruf_status(self) -> tuple[HTTPStatus, dict]:
        if not self.echt or self.speicher is None:
            return HTTPStatus.CONFLICT, {"fehler": "Abrufen ist nur im Lesebetrieb mit echten Daten möglich (HOMEBASE_QUELLEN=echt)."}
        with self.mensamax_sperre:
            return HTTPStatus.OK, dict(self._mensamax_abruf)

    def geheim(self):
        """Ablage für die Zugänge dieses Datenordners (geheim.Bereich); GeheimFehler, wenn keine eingerichtet ist."""
        if self.speicher is None:
            raise geheim_modul.GeheimFehler("Ohne Datenordner lassen sich keine Zugänge speichern.")
        return geheim_modul.fuer_datenordner(self.speicher, self.geheim_fabrik())

    def _push_konto_gilt(self, konto: str) -> bool:
        """Ein Gerät bekommt nur Nachrichten, solange sein Konto zu einem Elternteil gehört."""
        person = self.person(konto)
        if person is None:
            return konto == ELTERN and ELTERN in self.pruefer
        return (self.daten["personen"].get(person) or {}).get("art") == "elternteil"

    def _push_stoerung(self, meldung: dict | None, kennung: str) -> None:
        """Steht wegen dieses Auftrags die Reihe, sagt die Nachricht das mit: Die übrigen Bestellungen starten nicht von selbst."""
        self.push.senden(push_modul.reihe_angehalten(meldung) if self.reihe_steht() else meldung, kennung)

    def push_neustart(self) -> None:
        """Nach dem Start: wartende Bestellungen, die nicht gesendet wurden und die noch niemand in homebase gesehen hat."""
        if offen := self._reihe.nachzumelden:
            self.push.senden(push_modul.neustart_nachricht(len(offen)), offen[0][0])

    def push_automatik(self, kennung: str, ziel: date) -> None:
        """Nach einem abgeschlossenen Lauf der Automatik. Scheitert die Nachricht, bleibt der Lauf trotzdem abgeschlossen."""
        try:
            ergebnis = self._automatik_einordnen(kennung, self.speicher.bestellanfrage_laden(kennung) or {})
            self._push_stoerung(push_modul.automatik_nachricht(ergebnis, ziel), kennung)
        except Exception as fehler:  # noqa: BLE001
            print(f"Pushnachricht nicht verschickt: {type(fehler).__name__}", file=sys.stderr, flush=True)

    def push_bestellung(self, eingabe, status: HTTPStatus, ergebnis: dict, dauer: float) -> None:
        """Nach einem Auftrag von Hand. Scheitert die Nachricht, geht das Ergebnis trotzdem unverändert an die Oberfläche."""
        if not isinstance(eingabe, dict):
            return
        try:
            self._push_stoerung(push_modul.bestell_nachricht(eingabe, status, ergebnis, dauer), str(eingabe.get("anfrage_id")))
        except Exception as fehler:  # noqa: BLE001
            print(f"Pushnachricht nicht verschickt: {type(fehler).__name__}", file=sys.stderr, flush=True)

    # ---- Mitteilungen hinter der Glocke (mitteilungen.py) ----
    def abschluss_merken(self, anfrage_id, status: HTTPStatus, daten: dict) -> None:
        """Der Bestellkern hält den Ausgang nur bis zum Neustart vor und nur, bis ihn jemand gesehen hat. Was davon in keinem Ergebnis steht, merkt sich
        homebase für die Glocke: Es wurde nichts gesendet, jemand hat abgebrochen oder das Bestellen blieb nach dem Abbestellen aus."""
        super().abschluss_merken(anfrage_id, status, daten)
        if not isinstance(anfrage_id, str) or not isinstance(daten, dict) or daten.get("wiederholt"):
            return
        with self._laufend_sperre:
            ungesendet, fertig = self._abschluesse.get(anfrage_id), self._fertige.get(anfrage_id)
        inhalt = {"text": ungesendet["text"]} if ungesendet else {"stopp": fertig["stopp"]} if fertig else None
        if inhalt is None or (fertig and not (daten.get("abgebrochen") or fertig["stopp"])):
            return
        try:
            self.speicher.mitteilung_merken(anfrage_id, {**inhalt, "abgebrochen": bool(daten.get("abgebrochen"))}, self.jetzt())
        except sqlite3.Error as fehler:  # das Ergebnis geht trotzdem an die Oberfläche
            print(f"Mitteilung nicht gespeichert: {type(fehler).__name__}", file=sys.stderr, flush=True)

    def mitteilungen(self, konto: str) -> list[dict]:
        """Die Mitteilungen der letzten 30 Tage für diesen Zugang, neueste zuerst. Laufende Aufträge stehen erst nach ihrem Ende darin."""
        return self._mitteilungen_mit_lesestand(konto)[0]

    def _mitteilungen_mit_lesestand(self, konto: str) -> tuple[list[dict], dict[str, str]]:
        if self.speicher is None:
            return [], {}
        jetzt = self.jetzt()
        laufend = self.laufende_auftraege()  # vor dem Lesen: Was hier noch läuft, erscheint mit der nächsten Abfrage
        kalender = {k.id for k in konfiguration.lesen(self.speicher.familie()).kalender} if self.echt else set()
        roh = self.speicher.mitteilungen_grundlage(konto, jetzt - timedelta(days=mitteilungen_modul.TAGE), kalender)
        namen = {k["id"]: k.get("name", k["id"]) for k in self.daten.get("kinder", [])}
        gesamt_laufend = {mitteilungen_modul.gesamt_kennung(k)[0] for k in laufend}
        anfragen = []
        for kennung, ergebnis, erstellt in roh["anfragen"]:
            if mitteilungen_modul.gesamt_kennung(kennung)[0] in gesamt_laufend or bool(ergebnis.get("simulation")) == self.echt:
                continue
            if kennung.startswith(automatik_modul.PRAEFIX):
                if ergebnis.get("wiederholen") or not (ergebnis.get("lauf_fertig") or ergebnis.get("fehler")):
                    continue  # ein neuer Versuch folgt
                ergebnis = {"aktion": "bestellen", **self._automatik_einordnen(kennung, ergebnis)}
            elif self.echt:
                ergebnis = self._auftrag_einordnen(kennung, ergebnis)
            anfragen.append((kennung, ergebnis, erstellt))
        liste = mitteilungen_modul.auftraege(anfragen, roh["eigene"], namen)
        liste += mitteilungen_modul.nichts_gesendet(roh["eigene"], {e["id"] for e in liste} | gesamt_laufend)
        if self.echt:
            ziele = {"mensamax": set(self.speicher.mensamax_kennzeichen()), "google": kalender}
            liste += mitteilungen_modul.hinweise(roh["hinweise"], namen) + mitteilungen_modul.stoerungen(roh["protokoll"], ziele)
        return mitteilungen_modul.zusammenstellen(liste, roh["gelesen"], roh["beginn"], jetzt), roh["gelesen"]

    def mitteilungen_lesen(self, konto: str, staende: dict[str, str | None]) -> list[dict]:
        """Markiert Mitteilungen für diesen Zugang als gelesen, jede nur in dem Stand, den die Seite gezeigt hat (None: im jetzigen). Hat sie sich
        inzwischen geändert, bleibt sie neu. Unbekannte Kennungen speichert homebase nicht."""
        if self.speicher is None:
            return []
        liste, vorher = self._mitteilungen_mit_lesestand(konto)
        gelesen = {e["id"]: e["stand"] for e in liste if e["neu"] and e["id"] in staende and staende[e["id"]] in (None, e["stand"])}
        if gelesen:
            self.speicher.mitteilungen_gelesen(konto, gelesen, vorher, self.jetzt())
        return self.mitteilungen(konto)

    def mitteilung_ergebnis(self, konto: str, kennung: str) -> dict | None:
        """Das Ergebnis eines Auftrags aus der Liste, je Teil mit Kindern, Tagen und Gründen, oder der Text, warum nichts gesendet wurde."""
        eintrag = next((e for e in self.mitteilungen(konto) if e["id"] == kennung and e["art"] in ("auftrag", "automatik", "nichts_gesendet")), None)
        if eintrag is None:
            return None
        eigenes = self.speicher.mitteilungen_grundlage(konto, self.jetzt() - timedelta(days=mitteilungen_modul.TAGE))["eigene"].get(kennung, {})
        antwort = {"art": eintrag["art"], "stand": eintrag["stand"], "abgebrochen": eintrag["abgebrochen"], "stopp": eigenes.get("stopp"),
                   "text": eigenes.get("text"), "teile": []}
        if eintrag["art"] == "automatik":
            ergebnis = self._automatik_einordnen(kennung, self.speicher.bestellanfrage_laden(kennung) or {})
            return {**antwort, "text": ergebnis["fehler"], "teile": [{"aktion": "bestellen", **ergebnis}]}
        if eintrag["art"] == "auftrag":
            for teil in (kennung, kennung + kern_ablauf.BEIDES_ENDUNG_AB, kennung + kern_ablauf.BEIDES_ENDUNG_BE):
                if ergebnis := self.speicher.bestellanfrage_laden(teil):
                    antwort["teile"].append(self._auftrag_einordnen(teil, ergebnis) if self.echt else ergebnis)
        return antwort

    def _auftrag_einordnen(self, kennung: str, ergebnis: dict) -> dict:
        """Ergebnis eines Auftrags von Hand für Liste und Ergebnisfenster der Glocke. Wie `_einordnen` des Kerns: Gesendet ohne Beleg oder kein lesbarer
        Tagesstand heißt nie „nicht bestellt“. Anders als dort zählt das Alter des Standes nicht: Sonst würde jeder belegte Ausgang nach Stunden unklar."""
        if not ergebnis.get("nicht_gebucht"):
            return self._eindeutig(ergebnis)
        gesendet = {(b["kind"], b["datum"]): b["manuell"] for b in self.speicher.buchungen(kennung) if b["gesendet"]}
        offen, schon, unbelegt = [], [], []
        for z in ergebnis["nicht_gebucht"]:
            eintrag = regeln.essen_eintrag(self.daten, z["kind"], date.fromisoformat(z["datum"]))
            nie_gesendet = (z["kind"], z["datum"]) not in gesendet
            if gesendet.get((z["kind"], z["datum"])) or (nie_gesendet and (eintrag is None or eintrag.get("abruf_fehler") or "status" not in eintrag)):
                unbelegt.append({**z, "grund": f"{automatik_modul.UNLESBAR} – {z['grund']}", "nie_gesendet": nie_gesendet})
            elif z.get("grund") == mensamax.SCHON_BESTELLT:
                schon.append({**z, "grund": "schon bestellt"})
            else:
                offen.append(z)
        return self._eindeutig({**ergebnis, "nicht_gebucht": offen, "uebersprungen": ergebnis.get("uebersprungen", []) + schon,
                                "unklar": ergebnis.get("unklar", []) + unbelegt})

    def erinnerung_pruefen(self) -> None:
        """Einmal je Abend ab der eingestellten Uhrzeit: Was für morgen offen ist oder wessen Essensfrist bald abläuft, geht als eine Nachricht an
        die Geräte der Eltern (erinnerung.py). Der Abend gilt vor dem Versand als erledigt: lieber keine als eine doppelte Nachricht."""
        if not self.echt or self.speicher is None:
            return
        jetzt, einst = self.jetzt(), self.einstellungen
        heute = regeln.lokal(jetzt).date()
        if not erinnerung_modul.zeit_erreicht(jetzt, einst) or self.speicher.erinnerung_erledigt(heute):
            return
        # Reihenfolge wie bei /api/tag: erst die laufenden Aufträge, dann der Datenstand
        in_arbeit, wartend, laufend, unklar = self.laufende_tage(), self.wartende_tage(), self.laufende_paare(), self.unklare_paare()
        self.stand_nachladen()
        tage = erinnerung_modul.tage(self.daten, jetzt, einst)
        ansicht.essen_in_bearbeitung({"feed": tage}, laufend, unklar, in_arbeit, wartend)
        meldung = erinnerung_modul.nachricht(*erinnerung_modul.offene_punkte(tage, jetzt, einst))
        if self.speicher.erinnerung_beanspruchen(heute):
            self.push.senden(meldung, f"erinnerung-{heute}")

    def arbeitskalender_abgleichen(self) -> None:
        """Nach jeder Änderung am Plan (unter schreib_sperre): bestätigte Blocker verschieben oder absagen, nie neue anlegen. Dann verschickt der
        Hintergrund sie gleich; ohne ihn (Tests) geht nichts von selbst hinaus. Ein Fehler hier hält das Speichern des Plans nicht auf."""
        if self.arbeitskalender is None:
            return
        try:
            self.arbeitskalender.abgleichen(self.daten)
        except Exception as fehler:  # noqa: BLE001 - die nächste Runde des Hintergrunds versucht es erneut
            print(f"Arbeitskalender nicht abgeglichen: {type(fehler).__name__}", file=sys.stderr, flush=True)
        if self._hintergrund is not None:
            threading.Thread(target=self._arbeitskalender_versenden, daemon=True, name="homebase-arbeitskalender").start()

    def _arbeitskalender_versenden(self) -> None:
        try:
            self.arbeitskalender.versenden()
        except Exception as fehler:  # noqa: BLE001 - was offen ist, bleibt gespeichert
            print(f"Arbeitskalender nicht gesendet: {type(fehler).__name__}", file=sys.stderr, flush=True)

    def arbeitskalender_pruefen(self) -> None:
        """Eine Runde des Hintergrunds: abgleichen und senden, was offen oder nach einem Fehler wieder fällig ist."""
        if self.arbeitskalender is None:
            return
        with self.schreib_sperre:
            self.arbeitskalender.abgleichen(self.daten)
        self._arbeitskalender_versenden()

    def auffrischen(self) -> None:
        """Lesebetrieb: Hat ein Abruf (python -m homebase.abruf) neue Stände gespeichert, Daten neu laden."""
        if not self.echt:
            return
        # Löschfrist (E7) auch, wenn keine Abrufe mehr laufen: höchstens einmal je Stunde, vor dem Laden.
        jetzt = self.jetzt()
        if self._aufgeraeumt is None or not timedelta(0) <= jetzt - self._aufgeraeumt < timedelta(hours=1):
            self.speicher.aufraeumen(jetzt)
            self._aufgeraeumt = jetzt
        self.stand_nachladen()
        self.buchungen_klaeren()

    def stand_nachladen(self) -> None:
        """Lesebetrieb: Datenstand neu laden, wenn inzwischen ein Abruf oder eine bestätigte Woche gespeichert ist. Wer laufende Aufträge und
        Datenstand zusammen zeigt, ruft das nach den Aufträgen auf: Seit Kern 1.20.0 endet ein Tag, während sein Auftrag weiterläuft."""
        if not self.echt or self.speicher is None:
            return
        version = self.speicher.abruf_version()
        if version != self._abruf_version:
            with self.schreib_sperre:
                self.daten = self.speicher.daten()
                self._abruf_version = version

    def _stand_laden(self) -> None:
        """Gespeicherte Stände neu laden (unter schreib_sperre). Die Abrufversion wird vor den Daten gelesen: Speichert ein Abruf
        dazwischen, gehören die Daten vielleicht schon zum neuen Stand, die Version aber zum alten, und auffrischen() lädt beim
        nächsten Mal erneut. Umgekehrt bliebe ein neuer Abruf mit alten Daten unbemerkt."""
        version = self.speicher.abruf_version()
        self.daten = self.speicher.daten()
        self._abruf_version = version

    def daten_neu_laden(self) -> None:
        """Nach einem Auftrag: gespeicherte Stände neu laden. Offene Aufträge klärt der Hintergrund wie bisher (buchungen_klaeren);
        ein eben unklar gebliebener Tag wird nicht sofort ein zweites Mal gelesen."""
        if self.echt and self.speicher is not None:
            with self.schreib_sperre:
                self._stand_laden()

    def hintergrund_starten(self, intervall: float = 60.0) -> None:
        """Lesebetrieb: Prüft offene Buchungen ab sofort und danach in Abständen, auch ohne dass jemand die App öffnet (E5:
        Nach einem Neustart liest homebase offene Aktionen selbst nach). Fehler hier stoppen die Prüfung nie. Bestellungen, die beim
        Ende noch warteten, werden vorher als „nicht gesendet“ gemeldet; nur hier, nie im Zeitplan-Dienst."""
        if not self.echt or self.speicher is None or self._hintergrund is not None:
            return
        self.wartende_abschliessen()  # vor der ersten Anfrage: nie nachholen, was beim Ende noch in der Reihe wartete
        self.push_neustart()
        self._ende = threading.Event()

        def lauf() -> None:
            while True:
                try:
                    self.auffrischen()
                except Exception:  # noqa: BLE001 - die nächste Runde versucht es erneut
                    pass
                try:
                    self.automatik_pruefen()
                except Exception:  # noqa: BLE001 - die nächste Runde versucht es erneut (nie doppelt: feste Kennung je Woche)
                    pass
                try:
                    self.erinnerung_pruefen()
                except Exception as fehler:  # noqa: BLE001 - die nächste Runde versucht es erneut (nie doppelt: ein Vermerk je Abend)
                    print(f"Erinnerung nicht geprüft: {type(fehler).__name__}", file=sys.stderr, flush=True)
                try:
                    self.arbeitskalender_pruefen()
                except Exception as fehler:  # noqa: BLE001 - die nächste Runde versucht es erneut (feste Kennung je Blocker)
                    print(f"Arbeitskalender nicht geprüft: {type(fehler).__name__}", file=sys.stderr, flush=True)
                if self._ende.wait(intervall):
                    return

        self._hintergrund = threading.Thread(target=lauf, daemon=True, name="homebase-nachlesen")
        self._hintergrund.start()

    def hintergrund_beenden(self) -> None:
        if self._hintergrund is not None:
            self._ende.set()
            self._hintergrund.join(10)
            self._hintergrund = None

    def buchungen_klaeren(self) -> None:
        """Offene Buchungen (gesendet, unklar, geplant) aus den neuesten Abrufen klären und, solange welche offen sind, in
        Abständen von fünf Minuten selbst nachlesen lassen (E5). Eine Buchung wird dabei nie erneut gesendet."""
        if self.speicher.buchungen(nur_offen=True):
            if buchen_modul.klaeren(self.speicher, self.daten, self.laufende_auftraege, self.jetzt()):
                with self.schreib_sperre:
                    self._stand_laden()
        laufend = self.laufende_auftraege()
        offen = [b for b in self.speicher.buchungen(nur_offen=True) if b["anfrage_id"] not in laufend]
        # Nachlesen ist nur lesend und läuft deshalb auch bei ausgeschaltetem Buchen (Rückweg zu Windows: offene Aufträge klären).
        if offen and (self._nachlesen_zeit is None or zeit.monotonic() - self._nachlesen_zeit > 300):
            self.buchungen_nachlesen()

    def buchungen_nachlesen(self) -> tuple[HTTPStatus, dict]:
        """Liest die Wochen offener Buchungen bei MensaMax nur lesend neu (Hintergrundabruf wie "MensaMax abrufen"). Sendet nie;
        deshalb auch bei ausgeschaltetem Buchen erlaubt, aber nur im Lesebetrieb mit Datenordner (Codex-Review PR #15: der
        Beispielbetrieb ohne Datenordner hat keinen Speicher und keine Buchungen)."""
        if not self.echt or self.speicher is None:
            return HTTPStatus.CONFLICT, {"fehler": "Nachlesen gibt es nur im Lesebetrieb mit echten Daten."}
        wochen = buchen_modul.offene_wochen(self.speicher, regeln.lokal(self.jetzt()).date())
        if not wochen:
            return HTTPStatus.OK, {"offen": False, "text": "Es gibt nichts nachzulesen."}
        self._nachlesen_zeit = zeit.monotonic()
        return self.mensamax_abruf_starten(wochen[0].isoformat(), (wochen[-1] - wochen[0]).days // 7 + 1, nachlesen=True)

    # --- Automatisch bestellen (automatik.py, docs/mensamax-buchen.md Abschnitt 7) -------------------------------
    def automatik_ziel(self, ziel: date) -> str | None:
        """Kennung für den nächsten Versuch der Zielwoche, oder None, wenn sie erledigt ist. Jeder Versuch mit Buchungsauftrag hat
        eine eigene Kennung; ein Versuch, bei dem MensaMax nichts annehmen konnte (nichts gesendet, Stand unbekannt), ist mit
        „wiederholen“ markiert und gibt die Woche für den nächsten frei. Alles andere schließt die Woche ab."""
        for versuch in range(1, automatik_modul.KENNUNGEN + 1):
            kennung = automatik_modul.anfrage_id(ziel, versuch)
            ergebnis = self.speicher.bestellanfrage_laden(kennung)
            zeilen = self.speicher.buchungen(kennung)
            if ergebnis is None and not zeilen:
                return kennung
            if ergebnis is not None and ergebnis.get("wiederholen"):
                continue
            # Abgebrochener Lauf (z. B. Neustart vor dem ersten Klick): nichts gesendet, nichts offen und nie zu Ende gelaufen. Ein
            # neuer Versuch ist sicher, er liest und prüft alles neu; gesendete oder offene Aufträge sperren weiter. Das steht am
            # Versuch selbst, damit ein späterer Lauf für eine andere Woche es nicht überschreibt.
            if (zeilen and not any(b["gesendet"] for b in zeilen) and not any(b["zustand"] in speicher_modul.BUCHUNG_OFFEN for b in zeilen)
                    and not (ergebnis or {}).get("lauf_fertig")):
                continue
            return None
        return None

    def _automatik_wartet_laden(self) -> None:
        """Fehlversuche je noch offener Zielwoche, Wartefrist und Meldung aus dem Datenordner: Ein Neustart beginnt nicht wieder
        beim ersten Versuch. Unlesbare Angaben werden ignoriert (dann zählt es neu, höchstens VERSUCHE weitere Male)."""
        wert = self.speicher.automatik_wartet() if self.speicher is not None else None
        if not wert:
            return
        versuche = {}
        for ziel, anzahl in (wert.get("versuche") or {}).items() if isinstance(wert.get("versuche"), dict) else ():
            try:
                versuche[date.fromisoformat(ziel)] = max(0, int(anzahl))
            except (TypeError, ValueError):
                continue
        try:
            naechster = datetime.fromisoformat(wert["naechster"]) if wert.get("naechster") else None
            if naechster is not None and naechster.tzinfo is None:
                naechster = None
        except (TypeError, ValueError):
            naechster = None
        meldung = wert.get("meldung")
        self._auto.update(versuche=versuche, naechster_versuch=naechster, meldung=meldung if isinstance(meldung, str) else None)

    def _automatik_wartet_speichern(self) -> None:
        """Speichert Fehlversuche je Zielwoche, Wartefrist und Meldung (Aufruf unter _auto_sperre)."""
        naechster = self._auto["naechster_versuch"]
        stand = {"versuche": {z.isoformat(): n for z, n in self._auto["versuche"].items()},
                 "naechster": naechster.isoformat() if naechster else None, "meldung": self._auto["meldung"]}
        self.speicher.automatik_wartet_setzen(stand if stand["versuche"] or naechster else None)

    def automatik_woche_gelaufen(self, jetzt: datetime) -> bool:
        """Höchstens ein Lauf je Kalenderwoche, auch wenn „Wie weit im Voraus“ danach geändert wird. Die Woche gilt als gelaufen,
        sobald ihr Lauf abgeschlossen ist oder etwas gesendet hat (auch nach einem Abbruch und Neustart mitten im Lauf). Ein Lauf,
        der nichts gesendet hat (z. B. Vorlauf vor dem ersten Klick geändert), lässt die Woche für die neue Zielwoche offen."""
        marke = self.speicher.automatik_woche()
        if marke is None or marke["woche"] != mensamax.montag(regeln.lokal(jetzt).date()).isoformat():
            return False
        return bool(marke.get("abgeschlossen")) or any(b["gesendet"] for b in self.speicher.buchungen(marke.get("kennung")))

    def automatik_pruefen(self) -> str | None:
        """Hintergrund: Bestellt die Zielwoche, wenn die Automatik eingeschaltet und fällig ist. Gibt zurück, was geschah
        ("fertig", "spaeter", "aus") oder None, wenn nichts zu tun war."""
        if not (self.echt and self.speicher is not None):
            return None
        self.automatik_nachholen()
        if not self.buchen:
            return None
        einst = self.automatik
        jetzt = self.jetzt()
        if not einst.ein or einst.preis_max_cent is None or not automatik_modul.faellig(jetzt) or self.automatik_woche_gelaufen(jetzt):
            return None
        ziel = automatik_modul.zielwoche(jetzt, einst.wochen_voraus)
        kennung = self.automatik_ziel(ziel)
        if kennung is None:
            return None
        with self._auto_sperre:
            naechster = self._auto["naechster_versuch"]
            if self._auto["laeuft"] or (naechster is not None and jetzt < naechster):
                return None
            self._auto.update(laeuft=True, ziel=ziel)
        try:
            return self._automatik_lauf(ziel, kennung, jetzt)
        finally:
            with self._auto_sperre:
                self._auto.update(laeuft=False, ziel=None)

    def automatik_nachholen(self) -> None:
        """Holt die Nachbereitung eines Laufs nach, der nach dem Senden abbrach (z. B. Neustart im Browserlauf oder zwischen Klick
        und Nachbereitung): Mindestens ein Auftrag wurde gesendet, keiner ist mehr nur geplant und der Lauf ist nie zu Ende
        gelaufen. Nicht gesendete Tage werden dann wie sonst nach dem gespeicherten MensaMax-Stand eingeordnet (nicht lesbar heißt
        „Stand unbekannt“). Gesendete, noch offene Aufträge bleiben offen und werden wie bisher nachgelesen; es wird nichts
        erneut gesendet."""
        with self._auto_sperre:
            if self._auto["laeuft"]:
                return
            self._auto["laeuft"] = True
        try:
            for kennung, ergebnis, _erstellt in self.speicher.bestellanfragen(automatik_modul.PRAEFIX, 4 * automatik_modul.KENNUNGEN):
                if ergebnis.get("lauf_fertig"):
                    continue
                zeilen = self.speicher.buchungen(kennung)
                if (not any(b["gesendet"] for b in zeilen) or any(b["zustand"] == "geplant" for b in zeilen)
                        or self.auftrag_laeuft(kennung)):
                    continue
                self._automatik_nachbereiten(kennung, letzter=True)
                self.push_automatik(kennung, date.fromisoformat(min(b["datum"] for b in zeilen)))
        finally:
            with self._auto_sperre:
                self._auto["laeuft"] = False

    def _automatik_lauf(self, ziel: date, kennung: str, jetzt: datetime) -> str:
        versuch = self._auto["versuche"].get(ziel, 0) + 1
        # Letzter Versuch: nach VERSUCHE - 1 Fehlversuchen (auch über Neustarts gezählt) oder mit der letzten freien Kennung.
        # Wiederholungen nach geänderter Vorlaufzeit oder Abbruch zählen nicht als Fehlversuch.
        letzter = versuch >= automatik_modul.VERSUCHE or kennung == automatik_modul.anfrage_id(ziel, automatik_modul.KENNUNGEN)

        def spaeter(text: str, pause: timedelta = automatik_modul.PAUSE, zaehlt: bool = True) -> str:
            with self._auto_sperre:
                if zaehlt:
                    self._auto["versuche"][ziel] = versuch
                self._auto["naechster_versuch"] = self.jetzt() + pause
                self._auto["meldung"] = text
                self._automatik_wartet_speichern()  # überdauert einen Neustart
            return "spaeter"

        woche = mensamax.montag(regeln.lokal(jetzt).date()).isoformat()

        def abschliessen(abgeschlossen: bool = True) -> str:
            if abgeschlossen:
                self.speicher.automatik_woche_setzen({"woche": woche, "kennung": kennung, "abgeschlossen": True})
            with self._auto_sperre:
                self._auto["meldung"] = None
                self._auto["naechster_versuch"] = None
                self._auto["versuche"].pop(ziel, None)
                self._automatik_wartet_speichern()
            if abgeschlossen:
                self.push_automatik(kennung, ziel)
            return "fertig"

        def aufgeben(text: str) -> str:
            # Nach dem letzten Versuch: Ergebnis mit Grund speichern (sichtbar im Profil), damit die Woche nicht endlos versucht wird.
            leer = {"simulation": False, "aktion": "bestellen", "gebucht": [], "nicht_gebucht": [], "unklar": [], "summe_cent": 0,
                    "schon_bestellt": 0, "ohne_essen": 0, "ohne_preis": 0, "fehler": f"{text} Es wurde nichts bestellt."}
            self.speicher.bestellanfrage_speichern(kennung, leer, self.jetzt())
            self.speicher.protokollieren("mensamax-automatik", kennung, False, text, self.jetzt())
            return abschliessen()

        try:
            abruf_modul.playwright_pruefen()
            geheim = self.geheim()
            quellen = konfiguration.lesen(self.speicher.familie())
            if not quellen.mensamax:
                raise abruf_modul.AbrufFehler("Es ist kein MensaMax-Konto zugeordnet (Profil → Familie).")
        except (abruf_modul.AbrufFehler, geheim_modul.GeheimFehler) as fehler:
            return aufgeben(str(fehler)) if letzter else spaeter(str(fehler))
        kanal = os.environ.get("HOMEBASE_BROWSER_KANAL", "msedge") or None

        def eingereihte_abwarten() -> str:
            return spaeter("Eine eingereihte Bestellung enthält Tage dieser Woche. Die Automatik startet, sobald sie fertig oder abgebrochen ist "
                           "(siehe „Essen“).", automatik_modul.PAUSE_BELEGT, zaehlt=False)
        if self._automatik_wartet_auf(ziel, jetzt):  # vor dem Lesen: MensaMax nicht alle zwei Minuten umsonst abfragen
            return eingereihte_abwarten()
        try:
            with abruf_modul.allein(self.datenordner):  # dieselbe Sperre wie jeder Abruf und jede Buchung
                # Zuerst die Zielwoche lesen: Der geplante Abruf liest nur laufende und nächste Woche.
                meldungen = abruf_modul.mensamax_abrufen(self.speicher, quellen, geheim, self.jetzt(), kanal, [ziel])
                with self.schreib_sperre:
                    self._stand_laden()
                # Geänderte MensaMax-Seite (Seitencheck, auch aus einem früheren Abruf): nichts automatisch bestellen. Ein späterer Versuch
                # liest erneut; ist die Seite dann wieder in Ordnung, endet die Pause von selbst (abruf.seite_pruefen).
                pause = automatik_modul.pause_grund(self.speicher)
                if pause and not letzter:
                    return spaeter(pause)
                if any("Stand unbekannt" in m for m in meldungen) and not letzter:
                    return spaeter("MensaMax war beim Lesen der Zielwoche nicht vollständig lesbar.")
                # Beim letzten Versuch weiter: Tage ohne lesbaren Stand stehen dann mit Grund unter „Stand unbekannt“.
                with self.schreib_sperre:
                    if self.automatik_ziel(ziel) != kennung or self.automatik_woche_gelaufen(self.jetzt()):
                        return "fertig"
                    # Die Einstellung kann sich während des Lesens geändert haben (Profil): Es gilt die jetzt gespeicherte.
                    einst = self.automatik
                    if not einst.ein or einst.preis_max_cent is None:
                        with self._auto_sperre:
                            self._auto["meldung"] = None
                        return "aus"
                    if automatik_modul.zielwoche(self.jetzt(), einst.wochen_voraus) != ziel:
                        return "spaeter"  # „Wie weit im Voraus“ geändert: die nächste Runde nimmt die neue Zielwoche
                    jetzt = self.jetzt()
                    if self._automatik_wartet_auf(ziel, jetzt):  # während des Lesens eingereiht
                        return eingereihte_abwarten()
                    konten = self.speicher.mensamax_kennzeichen()
                    kinder = [k.kind for k in quellen.mensamax]
                    vorschau = ansicht.bestell_vorschau(self.daten, automatik_modul.paare(self.daten, kinder, ziel), jetzt,
                                                        self.einstellungen, "bestellen", echt=True)
                    offen = {(b["kind"], b["datum"]) for b in self.speicher.buchungen(nur_offen=True)} | self.laufende_paare()
                    automatik_modul.vorschau_begrenzen(vorschau, einst.preis_max_cent, offen, self.daten,
                                                       automatik_modul.pause_grund(self.speicher),
                                                       automatik_modul.abbestellte(self.speicher.buchungen()))
                    auswahl = ansicht.bestell_auswahl(vorschau)[0]
                betroffen = sorted((kind, date.fromisoformat(tag)) for kind, tag in auswahl)
                preise = {(z["kind"], z["datum"]): z["preis_cent"] for z in ansicht.bestell_ergebnis_start(vorschau, "bestellen", auswahl)[1]}

                def vor_klick(kind: str, tag: date) -> str | None:
                    """Unmittelbar vor jedem Klick: Frist, Einstellung und Plan gelten im Augenblick des Sendens."""
                    grund = buchen_modul.frist_grund(self.einstellungen, "bestellen", tag, self.jetzt())
                    if grund:
                        return grund
                    pause_jetzt = automatik_modul.pause_grund(self.speicher)
                    if pause_jetzt:
                        return pause_jetzt
                    jetzt_einst = self.automatik
                    with self._auto_sperre:
                        aus_wartet = self._aus_wartet > 0
                    if not jetzt_einst.ein or aus_wartet:
                        return "Automatisch bestellen wurde inzwischen ausgeschaltet – nichts gesendet."
                    if automatik_modul.zielwoche(self.jetzt(), jetzt_einst.wochen_voraus) != ziel:
                        return automatik_modul.VORLAUF_GEAENDERT
                    preis = preise.get((kind, tag.isoformat()))
                    if preis is None or jetzt_einst.preis_max_cent is None or preis > jetzt_einst.preis_max_cent:
                        return "Die Preisgrenze wurde inzwischen gesenkt – nichts gesendet."
                    plan = regeln.gueltiger_plan(self.speicher.daten(), kind, tag)
                    if not plan.plan_bekannt or not plan.essen_geplant or plan.essen_unklar:
                        return "Wochenrhythmus oder Ausnahme wurde inzwischen geändert – nichts gesendet."
                    return None

                with self.auftrag_laufend(kennung, betroffen):
                    with self.schreib_sperre, self.speicher.eine_transaktion():
                        ergebnis, senden = buchen_modul.planen(self.speicher, kennung, "bestellen", vorschau, auswahl, jetzt, konten)
                        # Ergänzungen der Automatik: Tage ohne lesbaren Stand nie als „nicht bestellt“, übersprungene Tage mit Grund
                        ergebnis.update(automatik_modul.ergebnis_zusatz(vorschau, ergebnis))
                        if senden:  # vor dem ersten möglichen Senden: die Kalenderwoche gehört ab jetzt zu diesem Lauf
                            self.speicher.automatik_woche_setzen({"woche": woche, "kennung": kennung, "abgeschlossen": False})
                        # Die Ergebnisgrundlage (Stand unbekannt, übersprungene und nicht gesendete Tage mit Grund) sofort mit den
                        # geplanten Aufträgen speichern: Bricht der Prozess im Browserlauf ab, baut die Klärung das Ergebnis aus ihr
                        # und dem Aktionsprotokoll wieder auf, statt diese Tage zu verlieren.
                        self.speicher.bestellanfrage_ersetzen(kennung, ergebnis, jetzt)
                    if senden:  # ohne Schreibsperre: der Browserlauf dauert
                        buchen_modul.ausfuehren(self.speicher, geheim, kennung, "bestellen", ergebnis, senden, self.jetzt, kanal,
                                                self.buchen_fn or buchen_modul.mensamax.buchen, vor_klick,
                                                sperre=self.schreib_sperre)  # wie das Speichern der Einstellung
                    folge = self._automatik_nachbereiten(kennung, letzter)
        except abruf_modul.AbrufBelegt:
            return spaeter("Ein anderer MensaMax-Abruf lief gerade.", automatik_modul.PAUSE_BELEGT, zaehlt=False)
        except buchen_modul.BuchungAbgelehnt as fehler:
            return aufgeben(str(fehler)) if letzter else spaeter(str(fehler))
        self.auffrischen()
        if folge == "vorlauf":  # nichts gesendet, weil der Vorlauf geändert wurde: die neue Zielwoche darf diese Woche noch laufen
            return abschliessen(abgeschlossen=False)
        if folge == "wiederholen":
            return spaeter("MensaMax hat die Bestellung nicht angenommen (Seite nicht erreichbar oder nicht lesbar), es wurde nichts "
                           "gesendet.")
        return abschliessen()

    def _automatik_nachbereiten(self, kennung: str, letzter: bool) -> str:
        """Trennt im Ergebnis, was MensaMax zuletzt belastbar zeigte, davon, ob die Automatik gesendet hat: Ein nicht gesendeter
        Tag ohne lesbaren Stand heißt „Stand unbekannt“, ein inzwischen schon bestellter „schon bestellt“. Protokolliert, was
        tatsächlich gesendet und bestätigt wurde. Rückgabe: "wiederholen" (nichts gesendet, weil MensaMax nicht lesbar war, und
        noch ein Versuch bleibt), "vorlauf" (nichts gesendet, weil „Wie weit im Voraus“ geändert wurde) oder "fertig"."""
        # Lesen und Schreiben des Ergebnisses in einer Schreibtransaktion, wie bei buchen.klaeren: Eine gleichzeitige Klärung
        # (z. B. Bestätigung nach einem Abruf) wartet und baut danach auf diesem Ergebnis auf, statt überschrieben zu werden.
        with self.speicher.eine_transaktion():
            zeilen = self.speicher.buchungen(kennung)
            daten = self.speicher.daten()
            ergebnis = self.speicher.bestellanfrage_laden(kennung) or {}
            unbekannt, ueber = list(ergebnis.get("stand_unbekannt", [])), list(ergebnis.get("uebersprungen", []))
            neu_unbekannt = False
            for b in zeilen:
                if b["zustand"] != "nicht_gebucht" or b["gesendet"]:
                    continue
                eintrag = regeln.essen_eintrag(daten, b["kind"], date.fromisoformat(b["datum"]))
                zeile = buchen_modul._zeile(daten, b)
                if eintrag is None or eintrag.get("abruf_fehler") or "status" not in eintrag:
                    unbekannt.append({**zeile, "grund": f"{automatik_modul.UNLESBAR} – {b['grund'] or 'nicht gesendet'}"})
                    neu_unbekannt = True
                elif eintrag["status"] == regeln.BESTELLT:
                    ueber.append({**zeile, "grund": "schon bestellt"})
            gesendet = sum(1 for b in zeilen if b["gesendet"])
            bestaetigt = sum(1 for b in zeilen if b["zustand"] == "bestaetigt")
            wiederholen = bool(zeilen) and gesendet == 0 and neu_unbekannt and not letzter
            vorlauf = bool(zeilen) and gesendet == 0 and any(b["grund"] == automatik_modul.VORLAUF_GEAENDERT for b in zeilen)
            # lauf_fertig: Der Versuch ist zu Ende gelaufen (ohne diese Angabe gilt er als abgebrochen). Nichts gesendet, weil der
            # Vorlauf geändert wurde: Die Zielwoche bleibt für einen späteren Versuch offen (wiederholen), auch wenn danach eine andere
            # Woche läuft.
            ergebnis.update(stand_unbekannt=unbekannt, uebersprungen=ueber, wiederholen=wiederholen or vorlauf, lauf_fertig=True)
            self.speicher.bestellanfrage_ersetzen(kennung, ergebnis, self.jetzt())
            self.speicher.protokollieren("mensamax-automatik", kennung, bool(zeilen) and bestaetigt == len(zeilen),
                                         f"{len(zeilen)} geplant, {gesendet} gesendet, {bestaetigt} bestätigt"
                                         + (" – neuer Versuch folgt" if wiederholen else ""), self.jetzt())
        if wiederholen:
            return "wiederholen"
        if vorlauf:
            return "vorlauf"
        return "fertig"

    def automatik_termin(self, jetzt: datetime, einst) -> tuple[datetime, date] | None:
        """Nächster Lauf nach derselben Regel wie automatik_pruefen: Montag 6:30 der ersten Woche, die noch nicht gelaufen ist und
        deren Zielwoche offen ist (liegt der Start zurück, ist der Lauf fällig)."""
        montag = mensamax.montag(regeln.lokal(jetzt).date())
        for woche in range(0, automatik_modul.WOCHEN_MAX + 2):
            start = automatik_modul.startzeit(jetzt) + timedelta(weeks=woche)
            if woche == 0 and self.automatik_woche_gelaufen(jetzt):
                continue
            ziel = montag + timedelta(weeks=woche + einst.wochen_voraus)
            if self.automatik_ziel(ziel) is not None:
                return start, ziel
        return None

    def automatik_als_json(self) -> dict:
        """Einstellung, nächster Lauf und die letzten Ergebnisse der Automatik (Profil → Einstellungen, nur Eltern)."""
        einst = self.automatik
        antwort = {**automatik_modul.als_json(einst), "verfuegbar": bool(self.echt and self.buchen and self.speicher is not None),
                   "lesebetrieb": self.echt, "laeuft": False, "laufende_zielwoche": None, "meldung": None, "naechster_lauf": None, "zielwoche": None,
                   "ergebnisse": [], "seitencheck": None, "hinweise": []}
        if self.speicher is None:
            return antwort
        # Seitencheck und Bestandsvergleich (aus LunchLoop): geänderte MensaMax-Seite pausiert die Automatik; Hinweise, wenn sich bei
        # MensaMax etwas ohne Zutun von homebase geändert hat. Nur Kinder der Familie, mit Namen.
        antwort["seitencheck"] = self.speicher.seitencheck_laden() if self.echt else None
        namen = {k["id"]: k.get("name", k["id"]) for k in self.daten.get("kinder", [])}
        antwort["hinweise"] = [{"id": h["id"], "name": namen[h["kind"]], "datum": h["datum"], "text": h["text"]}
                               for h in self.speicher.hinweise() if h["kind"] in namen][:20] if self.echt else []
        jetzt = self.jetzt()
        with self._auto_sperre:
            # Laufende Zielwoche getrennt vom nächsten Termin: Während des Laufs kann der Termin schon die Woche danach nennen.
            laufend = self._auto.get("ziel") if self._auto["laeuft"] else None
            antwort.update(laeuft=laufend is not None, laufende_zielwoche=laufend.isoformat() if laufend else None,
                           meldung=self._auto["meldung"])
            naechster = self._auto["naechster_versuch"]
        # Ohne eingeschaltetes Buchen (HOMEBASE_BUCHEN) bestellt die Automatik nicht: dann auch keinen Termin ankündigen.
        termin = self.automatik_termin(jetzt, einst) if einst.ein and self.buchen else None
        if termin is not None:
            lauf, ziel = termin
            if lauf <= jetzt:  # fällig: sofort bzw. nach der Pause zwischen zwei Versuchen
                lauf = max(jetzt, naechster) if naechster is not None else jetzt
            antwort.update(naechster_lauf=lauf.isoformat(timespec="minutes"), zielwoche=ziel.isoformat())
        gesehen = set()
        for kennung, ergebnis, erstellt in self.speicher.bestellanfragen(automatik_modul.PRAEFIX, 4 * automatik_modul.KENNUNGEN):
            woche = automatik_modul.woche_aus(kennung)
            if ergebnis.get("wiederholen") or woche in gesehen or len(gesehen) == 4:
                continue
            gesehen.add(woche)
            antwort["ergebnisse"].append({"woche": woche, "stand": erstellt, **self._automatik_einordnen(kennung, ergebnis)})
        return antwort

    def _automatik_einordnen(self, kennung: str, ergebnis: dict) -> dict:
        """Ergebnis eines Laufs, wie Profil und Pushnachricht es zeigen: Jeder Tag steht in genau einer Liste, und ein nicht belegter Stand
        heißt nie „nicht bestellt“. Im gespeicherten Ergebnis stehen solche Tage zusätzlich unter „nicht_gebucht“."""
        unbekannt = ergebnis.get("unklar", []) + ergebnis.get("stand_unbekannt", [])
        ueber = ergebnis.get("uebersprungen", [])
        # Gesendet und als nicht bestellt geschlossen, ohne dass MensaMax das Ergebnis dieser Bestellung belegt: nie als „nicht
        # bestellt“ anzeigen, sondern als Stand unbekannt mit Grund. Das gilt, wenn der Ausgang nur in MensaMax zu klären ist
        # (weitere Tage geändert, MensaMax-Konto nach dem Senden gewechselt – der Stand des neuen Kontos sagt nichts darüber)
        # oder MensaMax das Essen inzwischen als bestellt zeigt.
        zeilen = self.speicher.buchungen(kennung)
        gesendet = {(b["kind"], b["datum"]): b for b in zeilen if b["gesendet"]}
        # Läuft der Versuch noch (oder brach er ab und ist noch nicht geklärt), steht die gespeicherte Grundlage schon da; offene
        # Aufträge, die sie noch nicht nennt, erscheinen als „Stand unbekannt“, nie als fehlend oder „nicht bestellt“.
        genannt = {(z["kind"], z["datum"]) for liste in ("gebucht", "nicht_gebucht", "unklar", "stand_unbekannt", "uebersprungen")
                   for z in ergebnis.get(liste, [])}
        unbekannt = unbekannt + [{**buchen_modul._zeile(self.daten, b), "grund": "Bestellung läuft oder ist noch nicht von "
                                  "MensaMax bestätigt – homebase liest nach."}
                                 for b in zeilen if b["zustand"] in speicher_modul.BUCHUNG_OFFEN
                                 and (b["kind"], b["datum"]) not in genannt]
        for z in ergebnis.get("nicht_gebucht", []):
            zeile = gesendet.get((z["kind"], z["datum"]))
            if zeile is None:  # nie gesendet: sicher nicht von der Automatik bestellt
                # Versuch nie zu Ende gelaufen (Abbruch vor der Nachbereitung): Ohne lesbaren Stand heißt der Tag „Stand
                # unbekannt“, wie es die Nachbereitung eingeordnet hätte. Nur in der Anzeige: Der Versuch bleibt wiederholbar.
                if not ergebnis.get("lauf_fertig"):
                    eintrag = regeln.essen_eintrag(self.daten, z["kind"], date.fromisoformat(z["datum"]))
                    if eintrag is None or eintrag.get("abruf_fehler") or "status" not in eintrag:
                        unbekannt = unbekannt + [{**z, "grund": f"{automatik_modul.UNLESBAR} – {z['grund']}"}]
                continue
            if zeile["manuell"]:
                unbekannt = unbekannt + [{**z, "grund": f"{automatik_modul.UNLESBAR} – {z['grund']}"}]
                continue
            eintrag = regeln.essen_eintrag(self.daten, z["kind"], date.fromisoformat(z["datum"]))
            if eintrag is not None and not eintrag.get("abruf_fehler") and eintrag.get("status") == regeln.BESTELLT:
                unbekannt = unbekannt + [{**z, "grund": "MensaMax zeigt das Essen als bestellt; ob die Automatik es bestellt hat, ist "
                                                        f"unklar ({z['grund']}) – bitte in MensaMax prüfen."}]
        anders = {(z["kind"], z["datum"]) for z in unbekannt + ueber}
        return {
            "fehler": ergebnis.get("fehler"), "gebucht": ergebnis.get("gebucht", []),
            "nicht_gebucht": [z for z in ergebnis.get("nicht_gebucht", []) if (z["kind"], z["datum"]) not in anders],
            "unklar": unbekannt, "summe_cent": ergebnis.get("summe_cent", 0), "uebersprungen": ueber}

    def frist_gemeldet(self) -> frozenset[tuple[str, str]]:
        """(Kind, ISO-Datum), für die MensaMax beim Abbestellen nach der abgelaufenen Bestellfrist gefragt hat: Die Vorschau warnt
        dann auch ohne hinterlegte Bestellfrist und bietet „Trotzdem abbestellen“ an (docs/mensamax-buchen.md)."""
        if self.speicher is None:  # ohne Datenordner (Beispielbetrieb) gibt es kein Protokoll
            return frozenset()
        try:
            return self.speicher.frist_gemeldet(FRIST_NEIN_ANFANG)
        except sqlite3.Error:  # ohne lesbares Protokoll nur keine zusätzliche Warnung; die Prüfung beim Senden bleibt
            return frozenset()

    def jetzt(self) -> datetime:
        if self.jetzt_fest is not None:
            return self.jetzt_fest
        return datetime.now(regeln.ZEITZONE)

    def _versuche(self, adresse: str, jetzt: float) -> list[float]:
        versuche = [t for t in self.fehlversuche.get(adresse, []) if jetzt - t < FEHLVERSUCHE_FENSTER]
        self.fehlversuche[adresse] = versuche
        return versuche

    def _fehlversuch(self, adresse: str) -> None:
        with self.sperre:
            self._versuche(adresse, zeit.monotonic()).append(zeit.monotonic())

    def gesperrt(self, adresse: str) -> bool:
        with self.sperre:
            return len(self._versuche(adresse, zeit.monotonic())) >= FEHLVERSUCHE_LIMIT

    def _konto_zu_code(self, code: str) -> tuple[str | None, object]:
        """Konto zum Code und der dafür verwendete Prüfer. Die Hash-Prüfung dauert bewusst etwas; sie läuft
        außerhalb der Sperre."""
        konto, verwendet = None, None
        for kandidat, pruefer in list(self.pruefer.items()):
            if pruefer.passt(code):
                konto, verwendet = kandidat, pruefer
        return konto, verwendet

    def anmelden(self, code: str, adresse: str) -> str | None:
        if self.gesperrt(adresse):
            return None
        konto, verwendet = self._konto_zu_code(code)
        if konto is None:
            self._fehlversuch(adresse)
            return None
        with self.sperre:
            # Wurde der Code während der Prüfung geändert, gilt der alte nicht mehr: keine Sitzung anlegen.
            if self.pruefer.get(konto) is not verwendet:
                return None
            jetzt = zeit.monotonic()
            # Abgelaufene Sitzungen bei jeder Anmeldung aufräumen.
            self.sitzungen = {t: s for t, s in self.sitzungen.items() if s[1] > jetzt}
            token = secrets.token_urlsafe(32)
            self.sitzungen[token] = (konto, jetzt + SITZUNGSDAUER[self._rolle(konto)])
            return token

    def zugang_info(self, token: str) -> dict:
        eintrag = self.gespeichert.get(self.konto(token))
        return {"aenderbar": self.datenordner is not None, "geaendert": eintrag.get("geaendert") if eintrag else None}

    def eltern_code_aendern(self, token: str, aktuell, neu, adresse: str) -> tuple[int, str]:
        """Ändert den Code der angemeldeten Person und beendet ihre anderen Sitzungen."""
        if self.datenordner is None:
            return HTTPStatus.CONFLICT, "Ändern ist erst möglich, wenn ein Datenordner eingerichtet ist (HOMEBASE_DATENORDNER)."
        if not isinstance(aktuell, str) or not isinstance(neu, str) or not aktuell or len(aktuell) > MAX_CODE_LAENGE:
            return HTTPStatus.BAD_REQUEST, "Bitte bisherigen und neuen Code angeben."
        if self.gesperrt(adresse):
            return HTTPStatus.TOO_MANY_REQUESTS, "Zu viele Fehlversuche. Bitte in 10 Minuten erneut versuchen."
        if not MIN_CODE_LAENGE <= len(neu) <= MAX_CODE_LAENGE:
            return HTTPStatus.BAD_REQUEST, f"Der neue Code braucht {MIN_CODE_LAENGE} bis {MAX_CODE_LAENGE} Zeichen."
        with self.aendern_sperre:
            konto = self.konto(token)
            if self._rolle(konto) != ELTERN:
                return HTTPStatus.FORBIDDEN, "Bitte mit einem Elternzugang anmelden."
            if not self.pruefer[konto].passt(aktuell):
                self._fehlversuch(adresse)
                return HTTPStatus.FORBIDDEN, "Der bisherige Code stimmt nicht."
            if neu == aktuell:
                return HTTPStatus.BAD_REQUEST, "Der neue Code ist derselbe wie der bisherige."
            if any(p.passt(neu) for k, p in self.pruefer.items() if k != konto):
                self._fehlversuch(adresse)
                return HTTPStatus.BAD_REQUEST, "Bitte einen Code wählen, der für keinen anderen Zugang verwendet wird."
            eintrag = {**zugang.hash_erzeugen(neu, self.iterationen), "geaendert": self.jetzt().isoformat(timespec="seconds")}
            try:
                zugang.speichern(self.datenordner, {**self.gespeichert, konto: eintrag}, self.jetzt())
            except OSError:
                return HTTPStatus.INTERNAL_SERVER_ERROR, "Der neue Code konnte nicht gespeichert werden. Der bisherige gilt weiter."
            with self.sperre:
                self.gespeichert[konto] = eintrag
                self.pruefer[konto] = zugang.Pruefer(eintrag=eintrag)
                self.sitzungen = {t: s for t, s in self.sitzungen.items() if s[0] != konto or t == token}
            if self.push is not None:  # auch keine Nachrichten mehr an abgemeldete Geräte; dieses hier meldet sich selbst wieder an
                self.speicher.push_konto_loeschen(konto)
        betroffene = "mit Eltern-Zugang" if konto == ELTERN else "mit diesem Zugang"
        return HTTPStatus.OK, f"Gespeichert. Andere Geräte {betroffene} sind abgemeldet."

    def konto(self, token: str | None) -> str | None:
        if not token:
            return None
        with self.sperre:
            eintrag = self.sitzungen.get(token)
            if eintrag is None:
                return None
            konto, ablauf = eintrag
            if zeit.monotonic() > ablauf:
                del self.sitzungen[token]
                return None
            return konto

    def google_ablauf_pruefen(self, konto: str) -> None:
        """Eine Anmeldung, die auf die eingefügte Rückleitung wartet, verfällt nach GOOGLE_EINFUEGEN_FRIST: sonst sperrte sie
        das erneute Verbinden, bis jemand „Trennen“ drückt. Die Frist gilt nur bis zum Einfügen: Ein Abschluss, der schon bei
        Google eingelöst wird (kein "abschluss" mehr), verfällt nicht (Review PR #31). Nur unter google_sperre aufrufen."""
        eintrag = self.google_status.get(konto, {})
        if (eintrag.get("status") == "wartet" and eintrag.get("einfuegen") and "abschluss" in eintrag
                and zeit.monotonic() > eintrag.get("bis", 0)):
            self.google_status[konto] = {"status": "fehler", "meldung": "Anmeldung abgelaufen. Bitte erneut verbinden."}

    @staticmethod
    def _rolle(konto: str | None) -> str | None:
        if konto is None:
            return None
        return FAMILIE if konto == FAMILIE else ELTERN

    @staticmethod
    def person(konto: str | None) -> str | None:
        return konto.removeprefix(PERSONEN_ZUGANG) if konto and konto.startswith(PERSONEN_ZUGANG) else None

    def rolle(self, token: str | None) -> str | None:
        return self._rolle(self.konto(token))

    def sitzungsinfo(self, konto: str) -> dict:
        info = {"rolle": self._rolle(konto), "lesebetrieb": self.echt, "buchen": self.buchen}
        person = self.person(konto)
        if person is not None:
            info["person"] = {"id": person, "name": self.daten["personen"][person]["name"]}
        return info

    def abmelden(self, token: str | None) -> None:
        with self.sperre:
            self.sitzungen.pop(token or "", None)

    # --- Laufende Essensaufträge ------------------------------------------------
    # --- Angaben für den gemeinsamen Bestellkern (steuerung.Bestellsteuerung) -------------------------------------------------
    @property
    def kanal(self) -> str | None:
        return os.environ.get("HOMEBASE_BROWSER_KANAL", "msedge") or None

    def bestell_kinder(self) -> list[str]:
        """Alle Kinder der Familie, in ihrer Reihenfolge (ohne MensaMax-Konto zeigt die Vorschau „Stand unbekannt“)."""
        return [k["id"] for k in self.daten["kinder"]]

    def bestell_einordnen(self):
        """Familienplan als Plan-Haken (ansicht.plan_haken): Wochenrhythmus, Ausnahmen und Schließtage."""
        return ansicht.plan_haken(self.speicher.daten())

    def vor_klick_plan(self, kind: str, tag: date) -> str | None:
        """Unmittelbar vor dem Klick: Der Familienplan muss das Essen an diesem Tag noch vorsehen."""
        plan = regeln.gueltiger_plan(self.speicher.daten(), kind, tag)
        if not plan.plan_bekannt or not plan.essen_geplant or plan.essen_unklar:
            return "Wochenrhythmus oder Ausnahme wurde inzwischen geändert – nichts gesendet."
        return None

    def _vor_klick_manuell(self, aktion, kind, tag, anbieter=None, anfrage_id=None) -> str | None:
        """Wie im Kern. Beim Abbestellen wegen einer Ausnahme (abbestellen_lesend) muss sie außerdem vor jedem Klick noch gelten."""
        grund = super()._vor_klick_manuell(aktion, kind, tag, anbieter, anfrage_id)
        if grund is None and anfrage_id in self._wegen_ausnahme:
            if regeln.gueltiger_plan(self.speicher.daten(), kind, tag).essen_geplant:
                return "Die Ausnahme wurde inzwischen geändert oder gelöscht – nichts gesendet."
            return self._wegen_ausnahme[anfrage_id].get((kind, tag.isoformat()))
        return grund

    @contextmanager
    def browser_belegen(self):
        """Dieselbe Sperre wie jeder Abruf (abruf.allein): nie zwei Browserläufe gleichzeitig, auch nicht mit dem Zeitplan-Dienst.
        Ist sie belegt, meldet abruf.AbrufBelegt das sofort (nichts gesendet)."""
        with abruf_modul.allein(self.datenordner):
            yield

    def auftrag_klaeren(self, anfrage_id: str) -> tuple[str, dict | None]:
        """Stand eines Auftrags: ("laeuft", None), ("fertig", Ergebnis) oder ("unbekannt", None); "unbekannt" ist endgültig (die Kennung
        wird verworfen). Bei echtem MensaMax entscheidet der Kern; ohne Datenordner gibt es keine Aufträge, im Beispielbetrieb gilt das
        gespeicherte Ergebnis des Simulators."""
        if self.speicher is not None and self.echt:
            return super().auftrag_klaeren(anfrage_id)
        with self._laufend_sperre:
            if anfrage_id in self._laufend or anfrage_id in self._vorgemerkt:
                return "laeuft", None
        if self.speicher is None:
            return "unbekannt", None
        ergebnis = self.speicher.anfrage_klaeren(anfrage_id, self.jetzt())
        return ("fertig", ergebnis) if ergebnis is not None else ("unbekannt", None)

    def laufende_paare(self) -> set[tuple[str, str]]:
        """Kind-Tag-Paare, deren Stand unbekannt ist: laufende Aufträge und (bei echten Daten) offene Einträge des Aktionsprotokolls,
        auch bei ausgeschaltetem Buchen (offene Aktionen verbergen wir nie)."""
        if self.echt and self.speicher is not None:
            return super().laufende_paare()
        with self._laufend_sperre:
            return {paar for versuche in self._laufend.values() for versuch in versuche for paar in versuch}

    def _offene_teile(self) -> list[tuple[str, str, list[tuple[str, str]]]]:
        """Der Beispielbetrieb bucht einen Auftrag am Stück in einer Transaktion: Bis dahin ist jeder Tag offen, und die Frage nach fertigen
        Tagen würde auf das Ende dieser Transaktion warten."""
        return super()._offene_teile() if self.echt and self.speicher is not None else self._laufende_teile()

    def wartende_tage(self) -> dict[tuple[str, str], str]:
        """(Kind, ISO-Datum) -> „wartet“ oder „angehalten“ (die Reihe startet erst nach „Fortsetzen“) für Tage eingereihter Bestellungen,
        von denen noch nichts gesendet ist."""
        eintraege, angehalten = self._reihe.stand()
        wartend = {k for e in eintraege if e.wartet for k in e.kennungen}
        if not wartend:
            return {}
        with self._laufend_sperre:
            je_kennung = [(k, paare) for teile in self._beides.values() for k, _, paare in teile]
            je_kennung += [(k, versuch) for k, versuche in self._laufend.items() for versuch in versuche]
        wartend -= {k for k in wartend if self.speicher.buchungen(k)}  # erster Teil einer kombinierten Aktion: schon gesendet
        laufend = {paar for k, paare in je_kennung if k not in wartend for paar in paare}
        return {paar: "angehalten" if angehalten else "wartet"
                for k, paare in je_kennung if k in wartend for paar in paare if paar not in laufend}

    def _automatik_wartet_auf(self, ziel: date, jetzt: datetime) -> bool:
        """Ob die Automatik eine eingereihte Bestellung mit Tagen der Zielwoche abwartet. Sie ließe sie sonst aus und schlösse die Woche ab,
        auch wenn die Bestellung danach abgebrochen wird. Eine vergessene Bestellung darf die übrigen Tage aber nie die Frist kosten:
        Gewartet wird nur bis AUTOMATIK_VOR_FRIST vor der nächsten Bestellfrist der Woche und nie am Sonntag, dem letzten fälligen Tag."""
        heute = regeln.lokal(jetzt).date()
        tage = [ziel + timedelta(days=i) for i in range(7)]
        if heute.weekday() == 6 or not any(date.fromisoformat(tag) in tage for _, tag in self.wartende_tage()):
            return False
        fristen = [regeln.frist(tag, self.einstellungen.bestellen_tage_vorher, self.einstellungen.bestellen_bis) for tag in tage]
        if None in fristen:  # keine Frist hinterlegt: vorsichtshalber nur warten, wenn die Woche noch mehr als sieben Tage entfernt ist
            return ziel - heute > timedelta(days=7)
        return not any(regeln.frist_abgelaufen(jetzt + AUTOMATIK_VOR_FRIST, f) and not regeln.frist_abgelaufen(jetzt, f) for f in fristen)

    def unklare_paare(self) -> set[tuple[str, str]]:
        """Tage, deren Auftrag nicht mehr läuft, aber nicht geklärt ist (gesendet oder unklar im Aktionsprotokoll)."""
        if not self.echt or self.speicher is None:
            return set()
        laufend = self.laufende_auftraege()
        return {(b["kind"], b["datum"]) for b in self.speicher.buchungen(nur_offen=True) if b["anfrage_id"] not in laufend}

    def essen_uebersicht(self, von: date, wochen: int) -> dict:
        """Stand aller Kinder für die Essen-Ansicht (ansicht.essen_uebersicht). Liest nur gespeicherte Abrufe, nie bei MensaMax."""
        eingereiht = self.eingereihte()
        with self.speicher.eine_transaktion():  # ein Stand: erst die offenen Aufträge, dann Essensdaten, Plan und Konten
            vorgemerkt = self.vorgemerkte_kosten(eingereiht)
            in_arbeit = self.laufende_tage()
            offen = self.laufende_paare()  # ein Auftrag, der danach endet, hat seine Daten schon gespeichert und wird mitgelesen
            daten = self.speicher.daten()
            kennzeichen = self.speicher.mensamax_kennzeichen()
            menues = self.speicher.anbieter_parameter()["menue"]
            offen |= self._ohne_nachweis(daten)
            zeichen = self.kinderzeichen()
        konten = {k["id"]: buchen_modul.konto_stand(kennzeichen, [k["id"]]) for k in daten["kinder"]}
        uebersicht = ansicht.essen_uebersicht(daten, von, wochen, self.jetzt(), self.einstellungen, offen, menues, konten, in_arbeit)
        for kind in uebersicht["kinder"]:
            kind.update(zeichen.get(kind["id"], {"farbe": None, "foto": None}))
            kind["vorgemerkt_cent"] = vorgemerkt.get(kind["id"], 0)  # verbrauchen laufende und wartende Bestellungen vom Guthaben noch
        return uebersicht

    def kinderzeichen(self) -> dict[str, dict]:
        """Farbe und Adresse des Fotos je Kind. Das Bild selbst liefert /api/kinderfoto/<Kind>; die Adresse ändert sich mit dem Foto."""
        return {kind: {"farbe": z["farbe"], "foto": f"/api/kinderfoto/{kind}?v={_foto_kennung(z['foto'])}" if z["foto"] else None}
                for kind, z in self.speicher.kinderzeichen().items()}

    def essen_status(self) -> dict:
        """Kopfdaten der Essen-Ansicht: Uhrzeit des Servers, Grenzen, laufender Abruf, laufende Aufträge, noch nicht gezeigte Ausgänge und Störungen.
        datenstand: ändert sich mit jeder gespeicherten Woche, auch wenn deren Abruf oder Bestellung ganz zwischen zwei Nachfragen lag. Er wird zuerst
        gelesen: Speichert jemand dazwischen, meldet ihn die nächste Nachfrage."""
        jetzt, datenstand = self.jetzt(), self.speicher.abruf_version()
        letzter = ansicht.tag_montag(regeln.lokal(jetzt).date()) + timedelta(weeks=abruf_modul.MENSAMAX_MAX_WOCHEN_VORAUS)
        return {"jetzt": regeln.lokal(jetzt).isoformat(timespec="seconds"), "max_essen": MAX_ESSEN, "abrufbar_bis": letzter.isoformat(), "datenstand": datenstand,
                "abruf": self.essen_abrufstand(jetzt), "abschluesse": self.abschluesse(), "bestellungen": self.bestellungen(), "buchen": self.buchen,
                "seitencheck": self.speicher.seitencheck_laden(), "offene_buchungen": len(self.unklare_paare())}  # ohne laufende Aufträge

    def essen_abrufstand(self, jetzt: datetime) -> dict:
        """Abrufstand für die Essen-Ansicht: der letzte Abruf aus der App oder, wenn er jünger ist, der letzte gespeicherte.
        Den schreibt auch der Zeitplan-Dienst, und er bleibt nach einem Neustart (Entscheidung des Nutzers vom 24.12.2026).
        Das Nachlesen offener Buchungen ist nur zu sehen, solange es läuft; danach gilt wieder der Stand davor.
        Ein Abruf vor einem Kontowechsel zählt nicht: Die Tage des Kindes stehen danach auf "Stand unbekannt".
        kurz: Kurzform mit den gelesenen Wochen, falls die Ansicht mehr Wochen zeigt."""
        with self.mensamax_sperre:
            stand = self._mensamax_abruf
            if stand.get("nachlesen") and stand["zustand"] != "laeuft":
                stand = self._abruf_vor_nachlesen
            stand, konten = dict(stand), self._abruf_konten.get(stand.get("nr"), {})
        if stand["zustand"] not in ("leer", "laeuft"):
            aktuell = self.speicher.mensamax_kennzeichen()
            if any(konten.get(kind) != aktuell.get(kind) for kind in ([stand["kind"]] if stand["kind"] else aktuell)):
                stand = {"zustand": "leer"}
        gespeichert = None if stand.get("zustand") == "laeuft" else self.speicher.letzter_mensamax_abruf()
        if gespeichert and ("gestartet" not in stand or datetime.fromisoformat(gespeichert["zeit"]) > datetime.fromisoformat(stand["gestartet"])):
            stand = _gespeicherter_abrufstand(gespeichert, jetzt)
        if stand.get("zustand") == "fertig" and not stand.get("kind"):
            stand["kurz"] = f"Stand {_uhrzeit(stand['beendet'], jetzt)} ({_kalenderwochen(stand['wochen'])})"
        return stand

    def ausnahme_essen(self, daten: dict, plan_daten: dict, aktion: str, kinder: list[str], tage: list[date]) -> dict:
        """Vorschlag zum Essen nach dem Eintragen oder Löschen einer Ausnahme (ansicht.ausnahme_essen)."""
        jetzt = self.jetzt()
        letzter = ansicht.tag_montag(regeln.lokal(jetzt).date()) + timedelta(weeks=abruf_modul.MENSAMAX_MAX_WOCHEN_VORAUS, days=6)
        return ansicht.ausnahme_essen(daten, plan_daten, aktion, kinder, tage, jetzt, self.einstellungen, offen=self.laufende_paare(),
                                      unbelegt=self._ohne_nachweis(daten), konten=set(self.speicher.mensamax_kennzeichen()), letzter=letzter,
                                      frist_gemeldet=self.frist_gemeldet())

    def abbestellen_lesend(self, eingabe) -> tuple[HTTPStatus, dict]:
        """Bestellt an den bestätigten Tagen ab, was MensaMax als bestellt zeigt. Wochen mit unbekanntem Stand liest homebase vorher (Auftrag des Nutzers
        vom 28.12.2026). Läuft ganz auf dem Server: Wer die Seite schließt, bekommt das Ergebnis über die Glocke. Bestätigt sind Kinder und Tage,
        bei unbekanntem Stand ohne Preis und Menü, denn die kennt vorher niemand. bestaetigt: Tage, deren Preis, Menü und Konto die Vorschau schon gezeigt
        hat (konto_kinder: Kinder, für die ihr Kontokennzeichen gilt); weicht dort etwas ab, wird der Tag nicht abbestellt. Gesendet wird über den Bestellkern mit denselben Prüfungen wie jede Abbestellung."""
        anfrage_id = eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None
        try:
            if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
                raise ValueError("Anfrage-Kennung fehlt.")
            if anfrage_id.startswith(automatik_modul.PRAEFIX):
                raise ValueError(AUTO_KENNUNG)
            if not {"anfrage_id", "tage"} <= set(eingabe) <= {"anfrage_id", "tage", "trotz_frist", "bestaetigt", "konto_kinder"}:
                raise ValueError("Ungültige Angaben.")
            if isinstance(eingabe["tage"], list) and any(not isinstance(t, dict) or set(t) != {"kind", "datum"} for t in eingabe["tage"]):
                raise ValueError("Ungültige Auswahl.")
            paare = kern_ablauf.bestell_paare({"tage": eingabe["tage"]}, self.bestell_kinder())
            schluessel = frozenset((k, t.isoformat()) for k, t in paare)
            trotz = trotz_frist_eingabe(eingabe, "abbestellen", schluessel)
            gezeigt = gezeigte_tage(eingabe, schluessel, self.bestell_kinder())
            kern_ablauf.lesen_wochen(paare, regeln.lokal(self.jetzt()).date(), abruf_modul.MENSAMAX_MAX_WOCHEN_VORAUS)
        except ValueError as fehler:
            return self._bekannte_kennung(anfrage_id) or (HTTPStatus.BAD_REQUEST, {"fehler": str(fehler)})
        abgebrochen = HTTPStatus.CONFLICT, {"fehler": kern_ablauf.ABGEBROCHEN_NICHTS, "abgebrochen": True}
        try:
            with self.auftrag_laufend(anfrage_id, paare, "abbestellen") as versuch:
                with self.schreib_sperre:
                    beantwortet = self._frueherer_auftrag(anfrage_id, versuch)
                if beantwortet:
                    return beantwortet
                self._wegen_ausnahme[anfrage_id] = {}
                try:
                    status, antwort = self._lesen_und_abbestellen(anfrage_id, versuch, paare, trotz, gezeigt)
                except AuftragVerworfen:
                    if self._gestoppt(anfrage_id):
                        return abgebrochen
                    raise
                if 400 <= status < 500:  # endgültig: Eine verspätete Kopie derselben Anfrage sendet nie
                    self._ungesendet_endgueltig(anfrage_id)
                return status, antwort
        except AuftragVerworfen:
            return abgebrochen if self._gestoppt(anfrage_id) else (HTTPStatus.CONFLICT, {"fehler": self.VERWORFEN_TEXT})
        except steuerung.WirdBeendet:
            return HTTPStatus.CONFLICT, {"fehler": steuerung.beendet_text()}

    def _lesen_und_abbestellen(self, anfrage_id: str, versuch, paare: list[tuple[str, date]], trotz: frozenset[date],
                               gezeigt: dict) -> tuple[HTTPStatus, dict]:
        """Wartet, bis der Browser frei ist: Die Ausnahme ist schon gespeichert, und oft läuft gerade ein Abruf, der den Stand klären sollte."""
        ende = zeit.monotonic() + LESEN_WARTEN
        while True:
            if self._gestoppt(anfrage_id):
                raise AuftragVerworfen(anfrage_id)
            try:
                abruf_modul.playwright_pruefen()
                geheim = self.geheim()
                with self._browser_an_der_reihe(anfrage_id):
                    self._unbekannte_wochen_lesen(anfrage_id, paare, geheim)
                    if self._gestoppt(anfrage_id):
                        raise AuftragVerworfen(anfrage_id)
                    daten = self._daten_belegt()
                    if any(regeln.gueltiger_plan(daten, kind, tag).essen_geplant for kind, tag in paare):
                        return HTTPStatus.CONFLICT, {"fehler": "Die Ausnahme wurde inzwischen geändert oder gelöscht. Es wurde nichts abbestellt."}
                    vorschau = ansicht.bestell_vorschau(daten, paare, self.jetzt(), self.einstellungen, "abbestellen", echt=True,
                                                        frist_gemeldet=self.frist_gemeldet())
                    dabei = [(k["kind"], t) for k in vorschau["kinder"] for t in k["tage"] if t["art"] == "abbestellen"]
                    kennzeichen = self.speicher.mensamax_kennzeichen()
                    if gezeigt["konto_stand"] and buchen_modul.konto_stand(kennzeichen, gezeigt["konto_kinder"]) != gezeigt["konto_stand"]:
                        return HTTPStatus.CONFLICT, {"fehler": steuerung.STAND_GEAENDERT}
                    self._wegen_ausnahme[anfrage_id] = abweichungen(gezeigt["tage"], dabei)
                    konto = buchen_modul.konto_stand(kennzeichen, [k["kind"] for k in vorschau["kinder"]])
                    return self._bestellen_echt(
                        anfrage_id, "abbestellen", ansicht.bestell_auswahl(vorschau), paare, {(k, t["datum"]): t["preis_cent"] for k, t in dabei}, konto, versuch,
                        frozenset(d for d in trotz if any(t["datum"] == d.isoformat() for _, t in dabei)), {},
                        {(k, t["datum"]): t["menue"] for k, t in dabei if t.get("menue")}, belegt=True)
            except self.BELEGT:
                if zeit.monotonic() > ende:
                    return HTTPStatus.CONFLICT, {"fehler": "MensaMax wurde zu lange von einem anderen Abruf belegt. Es wurde nichts abbestellt."}
                zeit.sleep(0.5)
            except (abruf_modul.AbrufFehler, geheim_modul.GeheimFehler, steuerung.WarteschlangeVoll) as fehler:
                if self._gestoppt(anfrage_id):
                    raise AuftragVerworfen(anfrage_id) from None
                return HTTPStatus.CONFLICT, {"fehler": f"{fehler} Es wurde nichts abbestellt."}

    def _unbekannte_wochen_lesen(self, anfrage_id: str, paare: list[tuple[str, date]], geheim) -> None:
        """Liest je Kind die Wochen, in denen ein bestätigter Tag keinen belastbaren Stand hat. Was dabei nicht lesbar ist, bleibt „Stand unbekannt“."""
        daten, jetzt = self._daten_belegt(), self.jetzt()
        je_kind: dict[str, set[date]] = {}
        for kind, tag in paare:
            eintrag = regeln.essen_eintrag(daten, kind, tag)
            if kern_regeln.essensstatus(eintrag, jetzt, self.einstellungen) == regeln.UNBEKANNT:
                je_kind.setdefault(kind, set()).add(ansicht.tag_montag(tag))
        quellen = konfiguration.lesen(self.speicher.familie())
        for kind in sorted(je_kind):
            if self._gestoppt(anfrage_id):
                return
            abruf_modul.mensamax_abrufen(self.speicher, quellen, geheim, jetzt, self.kanal, sorted(je_kind[kind]), kind=kind,
                                         abbruch=lambda: self._gestoppt(anfrage_id))
        if je_kind:  # wie beim Nachlesen: zählt nicht als Abrufstand der Essen-Ansicht
            self.speicher.protokollieren("mensamax-nachlesen", "Ausnahme", True, None, jetzt)

    def bestell_konten(self, eingabe):
        """Die Oberfläche von homebase sendet die Kontozuordnung nicht mit: Dann gilt die jetzige Zuordnung aller Kinder (wie bisher
        prüft die Bestätigung der Vorschau das Konto beim Senden)."""
        if not isinstance(eingabe, dict) or "konten" in eingabe:
            return eingabe
        kennzeichen = self.speicher.mensamax_kennzeichen()
        return {**eingabe, "konten": {k: buchen_modul.konto_stand(kennzeichen, [k]) for k in self.bestell_kinder()}}


def _uhrzeit(iso: str, jetzt: datetime) -> str:
    """„14:02“, an einem anderen Tag „23.12., 14:02“."""
    zeitpunkt = regeln.lokal(datetime.fromisoformat(iso))
    return f"{zeitpunkt:%H:%M}" if zeitpunkt.date() == regeln.lokal(jetzt).date() else f"{zeitpunkt:%d.%m., %H:%M}"


def _kalenderwochen(wochen: list[str]) -> str:
    """„KW 52“, „KW 52–53“; mit Lücken nur die Anzahl."""
    montage = sorted(date.fromisoformat(w) for w in wochen)
    if montage[-1] - montage[0] != timedelta(weeks=len(montage) - 1):
        return f"{len(montage)} Wochen"
    erste, letzte = (m.isocalendar().week for m in (montage[0], montage[-1]))
    return f"KW {erste}" if len(montage) == 1 else f"KW {erste}–{letzte}"


def _gespeicherter_abrufstand(abruf: dict, jetzt: datetime) -> dict:
    """Ein gespeicherter Abruf (Speicher.letzter_mensamax_abruf) in der Form von mensamax_abruf_status."""
    uhr = _uhrzeit(abruf["zeit"], jetzt)
    wann = f"am {uhr}" if "," in uhr else f"um {uhr}"
    raum = f"{len(abruf['wochen'])} Wochen ab {date.fromisoformat(abruf['wochen'][0]):%d.%m.%Y}"
    if abruf["probleme"]:
        text = (f"Abruf {wann} Uhr für {raum} mit Problemen: {abruf['probleme']} von {abruf['kinder'] * len(abruf['wochen'])} "
                "Kind-Wochen unvollständig (Stand unbekannt).")
    else:
        text = f"MensaMax {wann} Uhr abgerufen für {raum} (Kinder: {abruf['kinder']})."
    return {"zustand": "fehler" if abruf["probleme"] else "fertig", "ok": not abruf["probleme"], "text": text, "kind": None,
            "wochen": abruf["wochen"], "gestartet": abruf["zeit"], "beendet": abruf["zeit"]}


def einstellungen_als_json(einst: Einstellungen) -> dict:
    return {
        "mensamax_max_alter_stunden": einst.mensamax_max_alter_stunden,
        "kalender_max_alter_minuten": einst.kalender_max_alter_minuten,
        "kalender_zeitraum": einst.kalender_zeitraum,
        "erinnerung_vortag": einst.erinnerung_vortag.strftime("%H:%M"),
        **{feld: getattr(einst, feld) for feld in FRIST_TAGE},
        **{feld: getattr(einst, feld).strftime("%H:%M") if getattr(einst, feld) else None for feld in FRIST_ZEIT},
    }


AUTOMATIK_VOR_FRIST = timedelta(hours=3)  # Luft für das Lesen und bis zu vier Versuche im Abstand von 30 Minuten
FRIST_TAGE = ("bestellen_tage_vorher", "abbestellen_tage_vorher")
FRIST_ZEIT = ("bestellen_bis", "abbestellen_bis")


def einstellungen_pruefen(alt: Einstellungen, eingabe) -> Einstellungen:
    """Prüft geänderte Einstellungen nach Typ und erlaubtem Bereich."""
    if not isinstance(eingabe, dict) or not eingabe:
        raise ValueError("Bitte mindestens eine Einstellung angeben.")
    erlaubt = {"mensamax_max_alter_stunden": (1, 168), "kalender_max_alter_minuten": (1, 1440)}
    neu = {}
    for feld, wert in eingabe.items():
        if feld in erlaubt:
            unten, oben = erlaubt[feld]
            if not isinstance(wert, int) or isinstance(wert, bool) or not unten <= wert <= oben:
                raise ValueError(f"'{feld}' muss eine ganze Zahl zwischen {unten} und {oben} sein.")
            neu[feld] = wert
        elif feld == "kalender_zeitraum":
            if not isinstance(wert, str) or wert not in regeln.KALENDER_ZEITRAEUME:
                raise ValueError("Abrufzeitraum der Kalender: bitte 2 Wochen, 1, 3, 6 oder 12 Monate wählen "
                                 f"({', '.join(regeln.KALENDER_ZEITRAEUME)}).")
            neu[feld] = wert
        elif feld in FRIST_TAGE:
            if wert is not None and (not isinstance(wert, int) or isinstance(wert, bool) or not 0 <= wert <= 14):
                raise ValueError("Frist: Tage vorher müssen eine ganze Zahl zwischen 0 und 14 sein.")
            neu[feld] = wert
        elif feld in FRIST_ZEIT:
            if wert in (None, ""):
                neu[feld] = None
                continue
            try:
                if not isinstance(wert, str) or len(wert) != 5:
                    raise ValueError
                neu[feld] = time.fromisoformat(wert)
            except ValueError:
                raise ValueError("Frist: Uhrzeit bitte als HH:MM angeben.") from None
        elif feld == "erinnerung_vortag":
            try:
                if not isinstance(wert, str) or len(wert) != 5:
                    raise ValueError
                neu[feld] = time.fromisoformat(wert)
            except ValueError:
                raise ValueError("'erinnerung_vortag' muss eine Uhrzeit HH:MM sein.") from None
        else:
            raise ValueError(f"Unbekannte Einstellung '{feld}'.")
    ergebnis = replace(alt, **neu)
    for tage, zeit in zip(FRIST_TAGE, FRIST_ZEIT):
        if (getattr(ergebnis, tage) is None) != (getattr(ergebnis, zeit) is None):
            raise ValueError("Frist: Tage vorher und Uhrzeit gemeinsam angeben oder beides leer lassen.")
    return ergebnis


LESEN_WARTEN = 600  # Sekunden, die „Essen gleich abbestellen“ auf einen laufenden Abruf wartet
ABRUF_PAUSE = 60  # Sekunden zwischen zwei Abrufen per Knopf
GOOGLE_EINFUEGEN_FRIST = 900  # Sekunden für Zustimmung und Einfügen der Rückleitung in der App (Server ohne Browser)
LOKALE_ADRESSEN = ("127.0.0.1", "localhost")  # der Webserver bindet nur IPv4; "::1" ginge nicht
NUR_ECHT = "Die Essen-Ansicht gibt es nur im Lesebetrieb mit echten Daten (HOMEBASE_QUELLEN=echt)."
NUR_LESEN = ("Lesebetrieb mit echten Daten: Bestellen, Abbestellen und Umplanen sind hier gesperrt. "
             "Bitte direkt in MensaMax bzw. im Kalender ändern.")
AUTO_KENNUNG = "Kennungen, die mit „auto-“ beginnen, sind dem automatischen Bestellen vorbehalten."
PLANEN_AUS = "Planen ist erst möglich, wenn ein Datenordner eingerichtet ist (HOMEBASE_DATENORDNER)."
AUSNAHME_FELDER = {"art", "kind", "person", "datum", "von", "bis", "bringen", "abholen", "bringt", "holt", "notiz"}


def meldung_ohne_ort(fehler: Exception) -> str:
    """Prüfmeldungen ohne interne Kennungen, verständlich für die Familie."""
    text = str(fehler)
    teil = text.split(": ", 1)
    return f"Angaben unvollständig oder widersprüchlich: {teil[1] if len(teil) == 2 else text}."


def ausnahme_eingabe(eingabe: dict) -> dict:
    """Erlaubte Felder einer neuen Ausnahme; alles Weitere prüft daten.pruefen."""
    if not set(eingabe) <= AUSNAHME_FELDER:
        raise ValueError("Unbekannte Angaben in der Ausnahme.")
    ausnahme = {}
    for feld, wert in eingabe.items():
        if wert is None and feld in ("bringt", "holt"):
            ausnahme[feld] = None  # ausdrücklich niemand: Aufgabe ist offen
            continue
        if not isinstance(wert, str) or len(wert) > 200:
            raise ValueError(f"'{feld}' ist ungültig.")
        wert = wert.strip()
        if wert:
            ausnahme[feld] = wert
    if "art" not in ausnahme:
        raise ValueError("Bitte die Art der Ausnahme wählen.")
    return ausnahme


def sichtbare_ausnahme(a: dict, rolle: str) -> dict:
    """Eine Ausnahme eines Kindes, wie dieser Zugang sie sieht: den Grund einer Krankheit nur die Eltern."""
    return {k: v for k, v in a.items() if k != "notiz"} if a["art"] == "krank" and rolle != ELTERN else a


def bearbeitete_ausnahmen(ersetzt: list[dict], ausnahmen: list[dict], roh: dict, rolle: str) -> list[dict] | None:
    """Die neuen Inhalte vorhandener Ausnahmen mit deren Kennungen. ersetzt: die Ausnahmen so, wie das Formular sie geladen hat. None: Mindestens eine
    davon wurde inzwischen geändert oder gelöscht. Eine einzelne darf das Kind wechseln, mehrere behalten je ihr Kind; die Art bleibt immer."""
    vorhanden = {a["id"]: a for a in roh["ausnahmen"]}
    alte = [vorhanden.get(a["id"]) for a in ersetzt]
    if any(alt is None or sichtbare_ausnahme(alt, rolle) != gesehen for alt, gesehen in zip(alte, ersetzt)):
        return None
    art = ausnahmen[0]["art"]
    if any(alt["art"] != art for alt in alte):
        raise ValueError("Die Art einer Ausnahme lässt sich nicht ändern. Bitte löschen und neu eintragen.")
    if len(alte) == 1 and len(ausnahmen) == 1:
        paare = [(alte[0], ausnahmen[0])]
    else:
        je_kind = {a["kind"]: a for a in ausnahmen}
        if sorted(alt["kind"] for alt in alte) != sorted(je_kind) or len({(a.get("datum"), a.get("von"), a.get("bis")) for a in alte}) != 1:
            raise ValueError("Die gewählten Kinder passen nicht zu den bearbeiteten Ausnahmen.")
        paare = [(alt, je_kind[alt["kind"]]) for alt in alte]
    if art == "krank" and rolle != ELTERN:  # dieser Zugang sieht die Notiz nicht: Sie bleibt, wie sie ist
        if any("notiz" in neu for _, neu in paare):
            raise ValueError("Die Notiz zu „Bleibt zuhause“ ändern nur die Eltern.")
        return [{**neu, "id": alt["id"], **({"notiz": alt["notiz"]} if "notiz" in alt else {})} for alt, neu in paare]
    return [{**neu, "id": alt["id"]} for alt, neu in paare]


def rhythmus_eingabe(eingabe, daten: dict) -> dict:
    """Ganze Woche aus der Oberfläche: alle Kinder, Montag bis Sonntag, optional Arbeitszeiten."""
    if not isinstance(eingabe, dict) or set(eingabe) - {"gueltig_ab", "kinder", "eltern"}:
        raise ValueError("Bitte Gültigkeitsbeginn, Kinder und Arbeitszeiten angeben.")
    ab = eingabe.get("gueltig_ab")
    try:
        if not isinstance(ab, str) or len(ab) != 10 or not ERSTES_DATUM <= date.fromisoformat(ab) <= LETZTES_DATUM:
            raise ValueError
    except ValueError:
        raise ValueError("Gültig ab: bitte ein Datum angeben.") from None
    kinder = eingabe.get("kinder")
    if not isinstance(kinder, dict) or set(kinder) != {k["id"] for k in daten["kinder"]}:
        raise ValueError("Der Wochenrhythmus braucht Angaben für jedes Kind.")
    eltern = eingabe.get("eltern") or {}
    if not isinstance(eltern, dict):
        raise ValueError("Arbeitszeiten ungültig.")
    return {"gueltig_ab": ab, "kinder": kinder, "eltern": eltern}


# Arten, die neu angelegt werden dürfen (nur Kinder). Ältere Erwachsenen-Arten wirken weiter und lassen sich löschen.
KINDER_ARTEN = frozenset({"krank", "spaeter_bringen", "frueher_abholen", "zustaendigkeit", "essen_verzicht"})
ESSEN_ENTFAELLT = frozenset({"krank", "essen_verzicht"})  # danach braucht das Kind kein Mittagessen: „Essen gleich abbestellen“


def vorschau_stand(vorschau: dict) -> str:
    """Kennzeichen der Folgen einer Vorschau; ändern sie sich bis zum Speichern, ist eine neue Bestätigung nötig."""
    inhalt = json.dumps(vorschau, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(inhalt.encode("utf-8")).hexdigest()[:32]


def termin_stand(termin: dict) -> str:
    """Kennzeichen des Terminstands, den eine Vorschau gezeigt hat (Beginn und Ende)."""
    return f"{termin['start'].isoformat()}/{termin['ende'].isoformat()}"


def planung_als_json(z: "Zustand", person: str | None, rolle: str = ELTERN) -> dict:
    """Alles, was die Planungsansicht braucht (Rohwerte zum Bearbeiten). Das Küchentablet sieht Ausnahmen der Erwachsenen
    nur neutral, wie ein anderer Elternteil, und keine Notiz zu „Krank“."""
    if z.speicher is None:
        return {"aenderbar": False}
    roh = z.speicher.roh()
    heute = regeln.lokal(z.jetzt()).date().isoformat()
    versionen = sorted(roh["wochenrhythmus"], key=lambda v: v["gueltig_ab"])
    aktuell = [v for v in versionen if v["gueltig_ab"] <= heute]
    zukunft = [v for v in versionen if v["gueltig_ab"] > heute]
    bearbeiten = zukunft[-1] if zukunft else (aktuell[-1] if aktuell else None)

    def ende(a):
        return a.get("datum") or a.get("bis") or ""

    anstehend = (a for a in roh["ausnahmen"] if ende(a) >= heute)
    ausnahmen = []
    for a in sorted(anstehend, key=lambda a: (a.get("datum") or a.get("von") or "", a["id"])):
        if a["art"] in daten_modul.AUSNAHME_ARTEN_PERSON and (rolle != ELTERN or person not in (None, a["person"])):
            # Nur die für die gemeinsame Planung nötige Abwesenheit ausgeben.
            a = {**{k: a[k] for k in ("id", "person", "datum", "von", "bis") if k in a}, "art": "nicht_verfuegbar"}
        else:
            a = sichtbare_ausnahme(a, rolle)
        ausnahmen.append(a)
    return {
        "aenderbar": True,
        "heute": heute,
        "kinder": [{"id": k["id"], "name": k["name"], "essen_aktiv": k.get("essen", True)} for k in roh["kinder"]],
        "personen": [{"id": p["id"], "name": p["name"], "art": p["art"]} for p in roh["personen"]],
        "zeichen": z.kinderzeichen(),  # Farbe und Foto je Kind, wie in der Essen-Ansicht
        "rhythmus": bearbeiten,
        "rhythmen": versionen,  # alle Versionen: Vorlage passend zum gewählten Gültigkeitsdatum
        "rhythmus_stand": speicher_modul.rhythmus_stand(roh["wochenrhythmus"]),
        "versionen": [v["gueltig_ab"] for v in versionen],
        "ausnahmen": ausnahmen,
        "arbeitskalender": z.arbeitskalender.anzeige(z.daten) if z.arbeitskalender is not None else [],
    }


def _kinderzeichen_ergaenzen(antwort: dict, zeichen: dict[str, dict]) -> None:
    """Farbe und Foto je Kind an jedem Tag einer Tages- oder Wochenantwort, wie in der Essen-Ansicht."""
    for tag in [antwort.get("tag"), antwort.get("morgen"), *(antwort.get("tage") or []), *(antwort.get("feed") or [])]:
        for kind in (tag or {}).get("kinder", []):
            kind.update(zeichen.get(kind["id"], {"farbe": None, "foto": None}))


def bestell_aktion(eingabe) -> str:
    aktion = eingabe.get("aktion", "bestellen") if isinstance(eingabe, dict) else "bestellen"
    if aktion not in ("bestellen", "abbestellen"):
        raise ValueError("Aktion muss 'bestellen' oder 'abbestellen' sein.")
    return aktion


def trotz_frist_eingabe(eingabe, aktion: str, bestaetigt: frozenset) -> frozenset[date]:
    """Tage, für die die Person „Trotzdem abbestellen“ nach Ablauf der Bestellfrist bestätigt hat (Liste von Daten, nur beim
    Abbestellen, nur bestätigte Tage). Nur für diese Tage darf das Portal die Fristmeldung mit „Ja“ beantworten."""
    roh = eingabe.get("trotz_frist", [])
    if not isinstance(roh, list) or len(roh) > 62 or not all(isinstance(d, str) and len(d) == 10 for d in roh):
        raise ValueError("Ungültige Angabe zu „Trotzdem abbestellen“.")
    if roh and aktion != "abbestellen":
        raise ValueError("„Trotzdem abbestellen“ gilt nur beim Abbestellen.")
    try:
        tage = frozenset(date.fromisoformat(d) for d in roh)
    except ValueError:
        raise ValueError("Ungültige Angabe zu „Trotzdem abbestellen“.") from None
    if not {d.isoformat() for d in tage} <= {datum for _, datum in bestaetigt}:
        raise ValueError("„Trotzdem abbestellen“ nennt einen Tag, der nicht bestätigt ist.")
    return tage


def bestaetigung_eingabe(eingabe) -> tuple[frozenset, int]:
    """Die in der Vorschau bestätigten Kind-Tag-Paare und die angezeigte Summe."""
    b = eingabe.get("bestaetigt") if isinstance(eingabe, dict) else None
    if not isinstance(b, dict) or not {"tage", "summe_cent"} <= set(b) <= {"tage", "summe_cent", "konto_stand"} \
            or not isinstance(b["tage"], list) or len(b["tage"]) > 200:
        raise ValueError("Bitte zuerst die Vorschau anzeigen und bestätigen.")
    if not isinstance(b["summe_cent"], int) or isinstance(b["summe_cent"], bool) or not 0 <= b["summe_cent"] <= 10_000_000:
        raise ValueError("Ungültige Summe.")
    if "konto_stand" in b and (not isinstance(b["konto_stand"], str) or len(b["konto_stand"]) > 64):
        raise ValueError("Ungültige Bestätigung.")
    paare = set()
    abbestellen = eingabe.get("aktion") == "abbestellen"
    for t in b["tage"]:
        # "preis_cent" (Einzelpreis der Vorschau, auch null) ist optional; im Lesebetrieb verlangt der Server ihn (bestaetigte_preise).
        # "menue" nur beim Abbestellen: das bestellte Menü, das die Vorschau gezeigt hat (homebase bestellt selbst nie ein Menü).
        if not isinstance(t, dict) or not {"kind", "datum"} <= set(t) <= {"kind", "datum", "preis_cent", "menue"} \
                or not all(isinstance(t[w], str) for w in ("kind", "datum")) or ("menue" in t and not abbestellen):
            raise ValueError("Ungültige Bestätigung.")
        if "menue" in t:
            try:
                kern_ablauf.menue_name(t["menue"])
            except ValueError:
                raise ValueError("Ungültige Bestätigung.") from None
        preis = t.get("preis_cent")
        if "preis_cent" in t and preis is not None and (not isinstance(preis, int) or isinstance(preis, bool) or not 0 <= preis <= 10_000_000):
            raise ValueError("Ungültige Bestätigung.")
        if len(t["kind"]) > 40 or len(t["datum"]) != 10:
            raise ValueError("Ungültige Bestätigung.")
        paare.add((t["kind"], t["datum"]))
    return frozenset(paare), b["summe_cent"]


def gezeigte_tage(eingabe: dict, paare: frozenset, kinder) -> dict:
    """Für abbestellen_lesend: was die Vorschau für schon bekannte Tage gezeigt hat (Preis, Menü, Kontokennzeichen). Ohne bestaetigt leer."""
    if "bestaetigt" not in eingabe:
        if "konto_kinder" in eingabe:
            raise ValueError("Ungültige Angaben.")
        return {"tage": {}, "konto_stand": None, "konto_kinder": []}
    b, konto_kinder = eingabe["bestaetigt"], eingabe.get("konto_kinder")
    if not bestaetigung_eingabe({**eingabe, "aktion": "abbestellen"})[0] <= paare or not all("preis_cent" in t for t in b["tage"]) or "konto_stand" not in b \
            or not isinstance(konto_kinder, list) or not all(isinstance(k, str) and k in kinder for k in konto_kinder):
        raise ValueError("Ungültige Bestätigung.")
    return {"tage": {(t["kind"], t["datum"]): t for t in b["tage"]}, "konto_stand": b["konto_stand"], "konto_kinder": konto_kinder}


def abweichungen(gezeigt: dict, dabei: list[tuple[str, dict]]) -> dict[tuple[str, str], str]:
    """Tage, deren gelesener Preis oder deren Menü nicht mehr zur bestätigten Vorschau passt, mit Grund. Ein dort unbekannter Preis passt immer."""
    ergebnis = {}
    for kind, t in dabei:
        alt = gezeigt.get((kind, t["datum"]))
        if alt is None:
            continue
        was = "Der Preis" if alt["preis_cent"] is not None and alt["preis_cent"] != t["preis_cent"] else "Das Menü" if alt.get("menue") != t.get("menue") else None
        if was:
            ergebnis[(kind, t["datum"])] = f"{was} hat sich seit der Vorschau geändert – nichts gesendet. Bitte die Vorschau neu anzeigen."
    return ergebnis


def bestaetigte_preise(eingabe) -> dict | None:
    """Einzelpreise je Kind und Tag, wie die Vorschau sie gezeigt hat (None, wenn die Bestätigung sie nicht enthält).
    Setzt eine bereits geprüfte Bestätigung voraus (bestaetigung_eingabe)."""
    tage = eingabe["bestaetigt"]["tage"]
    if not all("preis_cent" in t for t in tage):
        return None
    return {(t["kind"], t["datum"]): t["preis_cent"] for t in tage}


def kern_eingabe(eingabe):
    """Bestätigung in der Form der Oberfläche von homebase (Einzelpreise in den Tagen) in die Form des Bestellkerns übersetzen
    (Aktion und Einzelpreise eigens). Die Form wird zuerst wie bisher geprüft. Eine Bestätigung schon in der Form des Kerns bleibt
    unverändert. Sie prüft der Kern selbst.

    Abbestellen: Der Kern bindet das bestellte Menü an die Bestätigung. Maßgeblich ist das Menü, das die Vorschau gezeigt hat und
    die Oberfläche mit der Bestätigung zurückschickt, nie das inzwischen gelesene: Wurde das Menü seitdem in MensaMax gewechselt,
    passt die Vorschau nicht mehr, und es wird nichts gesendet (neue Bestätigung nötig)."""
    if not isinstance(eingabe, dict) or not isinstance(eingabe.get("bestaetigt"), dict):
        return eingabe
    b = eingabe["bestaetigt"]
    if "preise" in b or "aktion" in b:
        return eingabe
    bestaetigung_eingabe(eingabe)
    aktion = eingabe.get("aktion", "bestellen")

    def tag(t):
        return {"kind": t["kind"], "datum": t["datum"], **({"menue": t["menue"]} if "menue" in t else {})}
    neu = {"tage": [tag(t) for t in b["tage"]], "summe_cent": b["summe_cent"], "aktion": aktion}
    if "konto_stand" in b:
        neu["konto_stand"] = b["konto_stand"]
    if all("preis_cent" in t for t in b["tage"]):
        neu["preise"] = [{"kind": t["kind"], "datum": t["datum"], "preis_cent": t["preis_cent"]} for t in b["tage"]]
    return {**eingabe, "bestaetigt": neu}


def oberflaeche_version() -> str:
    """Undurchsichtige Kennung der ausgelieferten Oberfläche; ändert sie sich, bietet die Seite Neuladen an."""
    merkmale = sorted((f.relative_to(STATIC).as_posix(), f.stat().st_mtime_ns, f.stat().st_size) for f in STATIC.rglob("*")
                      if f.suffix in STATIC_TYPEN)  # mit Unterordner bestellung/
    return hashlib.sha256(repr(merkmale).encode()).hexdigest()[:16]


class Anfrage(BaseHTTPRequestHandler):
    server_version = "homebase"
    sys_version = ""
    zustand: Zustand  # wird in erzeugen() gesetzt
    protokoll = True
    extern = False  # externer Eingang (Cloudflare Access), siehe ExterneAnfrage

    def handle_one_request(self):
        self._koerper_gelesen = False
        self.command = None
        try:
            super().handle_one_request()
        finally:
            self._rest_verwerfen()

    def _rest_verwerfen(self):
        """Liest einen nicht gelesenen Anfrage-Körper, bevor die Verbindung schließt. Antwortet der Server früh (etwa 401
        oder 403 vor dem Lesen) und schließt die Verbindung mit ungelesenen Daten, setzt das Betriebssystem sie zurück
        (RST); unter Windows verliert der Browser dann auch die schon gesendete Antwort (WinError 10053, "Keine Verbindung")."""
        if self._koerper_gelesen or getattr(self, "headers", None) is None or getattr(self, "command", None) in (None, "GET", "HEAD"):
            return
        try:
            laenge = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return
        if not 0 < laenge <= MAX_VERWERFEN:
            return  # sehr große Körper werden nicht gelesen; die Anfrage ist ohnehin abgelehnt
        self._koerper_gelesen = True
        ende = zeit.monotonic() + 2  # gemeinsames Zeitbudget für das ganze Nachlesen, nicht je Lesevorgang
        try:
            while laenge > 0:
                rest = ende - zeit.monotonic()
                if rest <= 0:
                    break
                self.connection.settimeout(rest)
                stueck = self.rfile.read1(min(laenge, 65536))  # höchstens ein Lesevorgang je Durchlauf
                if not stueck:
                    break
                laenge -= len(stueck)
        except OSError:
            pass  # Gegenstelle hat schon geschlossen

    def log_message(self, format, *args):  # noqa: A002 - Signatur der Basisklasse
        if not self.protokoll:
            return
        # Nur Methode, Pfad ohne Parameter und Status; keine Cookies oder Inhalte.
        sys.stderr.write(f"{self.log_date_time_string()} {self.command} {urlsplit(self.path).path} {args[1] if len(args) > 1 else ''}\n")

    # --- Antworten ---------------------------------------------------------
    def _kopfzeilen(self, status: int, typ: str, laenge: int, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(laenge))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        for name, wert in (extra or {}).items():
            self.send_header(name, wert)
        self.end_headers()

    def _json(self, status: int, inhalt: dict, extra: dict | None = None):
        roh = json.dumps(inhalt, ensure_ascii=False).encode("utf-8")
        kopf = {"Cache-Control": "no-store"}
        if self.zustand._rolle(self._konto()) is not None:  # nur für angemeldete Geräte
            kopf["X-Homebase-Version"] = oberflaeche_version()
        kopf.update(extra or {})
        self._kopfzeilen(status, "application/json; charset=utf-8", len(roh), kopf)
        if self.command != "HEAD":
            self.wfile.write(roh)

    def _fehler(self, status: int, meldung: str, extra: dict | None = None):
        self._json(status, {"fehler": meldung}, extra)

    # --- Hilfen --------------------------------------------------------------
    def _konto(self) -> str | None:
        """Konto dieser Anfrage: am internen Eingang aus dem Sitzungs-Cookie, am externen nur aus dem geprüften Access-Nachweis."""
        if self.extern:
            return getattr(self, "_access_konto", None)
        return self.zustand.konto(self._token())

    def _geraet(self) -> str:
        """Adresse des Geräts für die Sperre nach Fehlversuchen. Hinter Traefik hat jede Anfrage dieselbe Absenderadresse; dann
        zählt der letzte Eintrag von X-Forwarded-For, den nur ein eingetragener Proxy (HOMEBASE_PROXY) setzen darf."""
        absender = self.client_address[0]
        if not self._vom_proxy():
            return absender
        eintraege = [e.strip() for zeile in self.headers.get_all("X-Forwarded-For") or [] for e in zeile.split(",")]
        try:
            return str(ipaddress.ip_address(eintraege[-1])) if eintraege else absender
        except ValueError:
            return absender

    def _vom_proxy(self) -> bool:
        if self.extern or not self.zustand.proxys:
            return False
        try:
            absender = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        if isinstance(absender, ipaddress.IPv6Address) and absender.ipv4_mapped:
            absender = absender.ipv4_mapped
        return any(absender in netz for netz in self.zustand.proxys)

    def _keks_zusatz(self) -> str:
        """Sitzungs-Cookie nur über HTTPS senden, wenn der Proxy die Anfrage über HTTPS erhalten hat."""
        if not self._vom_proxy():
            return ""
        protokolle = [e.strip().lower() for zeile in self.headers.get_all("X-Forwarded-Proto") or [] for e in zeile.split(",")]
        return "; Secure" if protokolle and protokolle[-1] == "https" else ""

    def _token(self) -> str | None:
        if self.extern:  # am Fernzugang zählt nie ein Cookie von homebase, nur der Access-Nachweis
            return None
        roh = self.headers.get("Cookie")
        if not roh:
            return None
        try:
            keks = SimpleCookie(roh)
        except Exception:  # noqa: BLE001 - kaputte Cookies gelten als nicht angemeldet
            return None
        return keks[COOKIE].value if COOKIE in keks else None

    def _koerper(self):
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            raise ValueError("Bitte JSON senden.")
        try:
            laenge = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Ungültige Länge.") from None
        grenze = MAX_KOERPER_ESSEN if self.path in ("/api/essen/vorschau", "/api/essen/bestellen", "/api/essen/abbestellen", "/api/essen/beides") \
            else MAX_KOERPER_ZEICHEN if _ZEICHEN_PFAD.match(self.path) else MAX_KOERPER
        if laenge <= 0 or laenge > grenze:
            raise ValueError("Anfrage ist leer oder zu groß.")
        self._koerper_gelesen = True
        try:
            return json.loads(self.rfile.read(laenge).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Ungültiges JSON.") from None

    def _gleiche_herkunft(self) -> bool:
        """Schreibende Anfragen nur von derselben Adresse (Schutz vor fremden Webseiten)."""
        herkunft = self.headers.get("Origin")
        if herkunft is None:
            return True
        return urlsplit(herkunft).netloc == self.headers.get("Host")

    def _datum_param(self, abfrage: dict) -> date:
        werte = abfrage.get("datum")
        if not werte:
            return regeln.lokal(self.zustand.jetzt()).date()
        wert = werte[0]
        if len(wert) != 10:
            raise ValueError("Datum bitte als JJJJ-MM-TT angeben.")
        tag = date.fromisoformat(wert)
        if not ERSTES_DATUM <= tag <= LETZTES_DATUM:
            raise ValueError("Datum liegt außerhalb des erlaubten Bereichs.")
        return tag

    # --- Routen --------------------------------------------------------------
    def do_HEAD(self):  # noqa: N802
        self.do_GET()

    def do_GET(self):  # noqa: N802
        teile = urlsplit(self.path)
        if teile.path.startswith("/api/"):
            abfrage = parse_qs(teile.query)
            # Der Fortschritt laufender Aufträge liest nur das Aktionsprotokoll. Ohne Auffrischen wartet er nicht auf die
            # Schreibsperre, die der Kern während eines einzelnen Klicks hält (klick_sperre).
            if not (teile.path == "/api/essen/bestellungen" or (teile.path == "/api/essen/auftrag" and abfrage.get("fortschritt") == ["1"])):
                self.zustand.auffrischen()
            return self._api_get(teile.path, abfrage)
        return self._statisch(teile.path)

    def do_POST(self):  # noqa: N802
        pfad = urlsplit(self.path).path
        if not self._gleiche_herkunft():
            return self._fehler(HTTPStatus.FORBIDDEN, "Anfrage von fremder Seite abgelehnt.")
        if pfad == "/api/anmelden":
            if self.extern:
                return self._fehler(HTTPStatus.FORBIDDEN, "Am Fernzugang gibt es keine Anmeldung mit Code. Die Anmeldung läuft über Cloudflare.")
            return self._anmelden()
        if pfad == "/api/abmelden":
            if self.extern:  # die Oberfläche beendet danach die Cloudflare-Sitzung über diese Adresse
                return self._json(HTTPStatus.OK, {"ok": True, "weiter": ACCESS_ABMELDEN})
            self.zustand.abmelden(self._token())
            return self._json(HTTPStatus.OK, {"ok": True},
                              {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict{self._keks_zusatz()}"})
        self.zustand.auffrischen()
        # Klärt offene Aufträge bzw. merkt sich, dass ein Ausgang gezeigt wurde; sendet nichts: auch bei ausgeschaltetem Buchen
        nur_lesend = pfad in ("/api/essen/nachlesen", "/api/essen/abschluesse/quittieren")
        if self.zustand.echt and (pfad.startswith("/api/termine/")
                                  or (pfad.startswith("/api/essen/") and not self.zustand.buchen and not nur_lesend)):
            if self._alltag_pruefen() is None:
                return None
            return self._fehler(HTTPStatus.CONFLICT, NUR_LESEN)
        if pfad == "/api/essen/nachlesen":
            if self._alltag_pruefen() is None:
                return None
            return self._json(*self.zustand.buchungen_nachlesen())
        if pfad == "/api/essen/abschluesse/quittieren":
            konto = self._alltag_pruefen()
            return None if konto is None else self._abschluss_quittieren(konto)
        if pfad == "/api/mitteilungen/gelesen":
            konto = self._alltag_pruefen()
            return None if konto is None else self._mitteilungen_gelesen(konto)
        if pfad == "/api/essen/vorschau":
            if self._alltag_pruefen() is None:
                return None
            return self._bestell_vorschau()
        if pfad.startswith("/api/termine/") and pfad.endswith("/vorschau"):
            if self._alltag_pruefen() is None:
                return None
            return self._termin_umplanen(pfad.removeprefix("/api/termine/").removesuffix("/vorschau"), speichern=False)
        if pfad == "/api/essen/bestellen":
            if self._alltag_pruefen() is None:
                return None
            return self._bestellen()
        if pfad == "/api/essen/abbestellen":
            if self._alltag_pruefen() is None:
                return None
            return self._abbestellen_lesend()
        if pfad == "/api/essen/beides":
            if self._alltag_pruefen() is None:
                return None
            return self._beides()
        if pfad == "/api/essen/abbrechen":
            if self._alltag_pruefen() is None:
                return None
            return self._bestellung_abbrechen()
        if pfad == "/api/essen/fortsetzen":
            if self._alltag_pruefen() is None:
                return None
            return self._bestellung_fortsetzen()
        if pfad in ("/api/ausnahmen", "/api/ausnahmen/vorschau"):
            konto = self._alltag_pruefen()
            if konto is None:
                return None
            return self._ausnahme(speichern=pfad == "/api/ausnahmen", person=self.zustand.person(konto),
                                  rolle=self.zustand._rolle(konto))
        if pfad.startswith("/api/push/"):
            konto = self._eltern_pruefen()
            return None if konto is None else self._push(pfad.removeprefix("/api/push/"), konto)
        if pfad == "/api/quellen/google/verbinden":
            if self._eltern_pruefen() is None:
                return None
            return self._google_verbinden()
        if pfad == "/api/quellen/google/rueckleitung":
            if self._eltern_pruefen() is None:
                return None
            return self._google_rueckleitung()
        if pfad == "/api/quellen/google/abrufen":
            if self._alltag_pruefen() is None:
                return None
            status, antwort = self.zustand.google_jetzt_abrufen()
            return self._json(status, antwort)
        if pfad == "/api/quellen/mensamax/abrufen":
            if self._alltag_pruefen() is None:
                return None
            try:
                eingabe = self._koerper()
                if not isinstance(eingabe, dict) or "woche" not in eingabe or not set(eingabe) <= {"woche", "anzahl", "kind"}:
                    raise ValueError("Bitte genau eine Woche angeben (optional: Anzahl der Wochen und ein Kind).")
                if "kind" in eingabe and (not isinstance(eingabe["kind"], str) or not eingabe["kind"]):
                    raise ValueError("Bitte ein Kind angeben oder das Feld weglassen.")  # null ist kein Sammelabruf
            except ValueError as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
            status, antwort = self.zustand.mensamax_abruf_starten(eingabe["woche"], eingabe.get("anzahl", 1), eingabe.get("kind"))
            return self._json(status, antwort)
        if pfad == "/api/quellen/mensamax/abbrechen":
            if self._alltag_pruefen() is None:
                return None
            try:
                eingabe = self._koerper()
                if not isinstance(eingabe, dict) or set(eingabe) != {"nr"}:
                    raise ValueError("Bitte die Nummer des angezeigten Abrufs angeben.")
            except ValueError as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
            status, antwort = self.zustand.mensamax_abruf_abbrechen(eingabe["nr"])
            return self._json(status, antwort)
        return self._fehler(HTTPStatus.NOT_FOUND, "Nicht gefunden.")

    def do_DELETE(self):  # noqa: N802
        pfad = urlsplit(self.path).path
        if pfad.startswith("/api/quellen/"):
            if self._eltern_pruefen() is None:
                return None
            if not self._gleiche_herkunft():
                return self._fehler(HTTPStatus.FORBIDDEN, "Anfrage von fremder Seite abgelehnt.")
            return self._zugang_entfernen(pfad.removeprefix("/api/quellen/"))
        if not pfad.startswith("/api/ausnahmen/"):
            return self._fehler(HTTPStatus.NOT_FOUND, "Nicht gefunden.")
        if self._alltag_pruefen() is None:
            return None
        if not self._gleiche_herkunft():
            return self._fehler(HTTPStatus.FORBIDDEN, "Anfrage von fremder Seite abgelehnt.")
        z = self.zustand
        if z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, PLANEN_AUS)
        z.auffrischen()
        ausnahme_id = pfad.removeprefix("/api/ausnahmen/")
        if not ausnahme_id or len(ausnahme_id) > 40 or not ausnahme_id.replace("-", "").isalnum():
            return self._fehler(HTTPStatus.BAD_REQUEST, "Ungültige Kennung.")
        with z.schreib_sperre:
            weg = next((a for a in z.daten["ausnahmen"] if a.get("id") == ausnahme_id), None)
            if weg is not None and "kind" in weg:
                roh = z.speicher.roh()
                roh["ausnahmen"] = [a for a in roh["ausnahmen"] if a.get("id") != ausnahme_id]
                widerspruch = ansicht.zeiten_widerspruch(daten_modul.pruefen(roh), ansicht.ausnahme_tage(weg))
                if widerspruch:
                    return self._fehler(HTTPStatus.BAD_REQUEST, f"Löschen nicht möglich. {widerspruch} "
                                        "(Grund: eine andere Ausnahme für diesen Tag; bitte zuerst diese löschen oder anpassen.)")
            if not z.speicher.ausnahme_loeschen(ausnahme_id, z.jetzt()):
                return self._fehler(HTTPStatus.NOT_FOUND, "Diese Ausnahme gibt es nicht (mehr).")
            z.daten = z.speicher.daten()
            z.arbeitskalender_abgleichen()
            essen = {}
            if weg is not None and weg["art"] in ESSEN_ENTFAELLT and z.echt and z.buchen:  # nur ein Vorschlag, wie beim Eintragen
                essen = {"essen": z.ausnahme_essen(z.daten, z.daten, "bestellen", [weg["kind"]], ansicht.ausnahme_tage(weg))}
        return self._json(HTTPStatus.OK, {"ok": True, **essen})

    # --- Planen (Etappe B) --------------------------------------------------------
    def _eltern_pruefen(self) -> str | None:
        """Liefert das berechtigte Konto oder sendet eine Fehlerantwort (Zugänge, Quellen, Einstellungen: nur Eltern)."""
        konto = self._konto()
        if konto is None:
            self._fehler(HTTPStatus.UNAUTHORIZED, "Bitte anmelden.")
            return None
        if self.zustand._rolle(konto) != ELTERN:
            self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen das ändern.")
            return None
        return konto

    def _push(self, aktion: str, konto: str):
        """Pushnachrichten für das anfragende Gerät (nur Eltern): Schlüssel holen, einschalten, ausschalten, Testnachricht. Die Adresse des
        Geräts steht nur im Körper der Anfrage, nie in der URL und nie in einer Antwort."""
        z = self.zustand
        if z.push is None:
            return self._fehler(HTTPStatus.CONFLICT, "Nachrichten gibt es nur mit echten Daten.")
        try:
            eingabe = self._koerper()
            if aktion == "schluessel":
                return self._json(HTTPStatus.OK, {"schluessel": z.push.oeffentlicher_schluessel()})
            if aktion == "ein":
                return self._json(HTTPStatus.OK, z.push.anmelden(konto, eingabe))
            if aktion not in ("aus", "test"):
                return self._fehler(HTTPStatus.NOT_FOUND, "Nicht gefunden.")
            if not isinstance(eingabe, dict) or set(eingabe) != {"endpunkt"} or not isinstance(eingabe["endpunkt"], str):
                raise ValueError("Ungültige Angaben zum Gerät.")
            if aktion == "aus":
                z.speicher.push_geraet_loeschen(eingabe["endpunkt"], konto)
                return self._json(HTTPStatus.OK, {"ein": False})
            problem = z.push.test(konto, eingabe["endpunkt"])
            if problem is not None:
                return self._fehler(HTTPStatus.CONFLICT, problem)
            return self._json(HTTPStatus.OK, z.push.stand(konto, eingabe["endpunkt"]))
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        except push_modul.PushFehler as fehler:
            return self._fehler(HTTPStatus.CONFLICT, str(fehler))

    def _alltag_pruefen(self) -> str | None:
        """Liefert das angemeldete Konto oder sendet eine Fehlerantwort. Im Alltag (Ausnahmen, Planen, Essen, Termine,
        Abrufen) darf das Küchentablet alles, was Eltern dürfen (Entscheidung vom 07.12.2026)."""
        konto = self._konto()
        if konto is None:
            self._fehler(HTTPStatus.UNAUTHORIZED, "Bitte anmelden.")
            return None
        return konto

    def _ausnahme(self, speichern: bool, person: str | None, rolle: str = ELTERN):
        z = self.zustand
        if z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, PLANEN_AUS)
        try:
            eingabe = self._koerper()
            if not isinstance(eingabe, dict) or not isinstance(eingabe.get("ausnahme"), dict):
                raise ValueError("Bitte eine Ausnahme angeben.")
            felder = dict(eingabe["ausnahme"])
            # Dieselbe Ausnahme für mehrere Kinder („Beide“): je Kind ein Eintrag, gemeinsam geprüft und gespeichert.
            kinder = felder.pop("kinder", None)
            ausnahme = ausnahme_eingabe(felder)
            if kinder is not None:
                if ("kind" in ausnahme or not isinstance(kinder, list) or len(kinder) < 2 or len(kinder) > 20
                        or any(not isinstance(k, str) for k in kinder) or len(set(kinder)) != len(kinder)):
                    raise ValueError("Bitte die Kinder der Ausnahme wählen.")
                ausnahmen = [{**ausnahme, "kind": k} for k in kinder]
            else:
                ausnahmen = [ausnahme]
            # Neue Ausnahmen nur für Kinder; Termine der Erwachsenen kommen aus dem Kalender (alte Einträge wirken weiter).
            if ausnahme.get("art") not in KINDER_ARTEN or any("kind" not in a for a in ausnahmen) or "person" in ausnahme:
                raise ValueError("Termine und Abwesenheiten der Erwachsenen kommen aus dem Kalender. "
                                 "Neue Ausnahmen gibt es nur für Kinder.")
            # Bearbeiten: die bisherigen Ausnahmen, wie das Formular sie geladen hat. Fehlt das Feld, entsteht eine neue.
            ersetzt = eingabe.get("ersetzt")
            if ersetzt is not None and (not isinstance(ersetzt, list) or not 1 <= len(ersetzt) <= 20
                                        or any(not isinstance(a, dict) or not isinstance(a.get("id"), str) for a in ersetzt)
                                        or len({a["id"] for a in ersetzt}) != len(ersetzt)):
                raise ValueError("Ungültige Angaben zur bearbeiteten Ausnahme.")
            anfrage_id = eingabe.get("anfrage_id")
            if speichern and (not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64):
                raise ValueError("Anfrage-Kennung fehlt.")
            # Gespeichert wird nur, was die bestätigte Vorschau gezeigt hat (Kennzeichen ihrer Folgen).
            bestaetigt = eingabe.get("vorschau_stand")
            if speichern and not isinstance(bestaetigt, str):
                raise ValueError("Bitte zuerst die Vorschau anzeigen.")
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        with z.schreib_sperre:
            if speichern and ersetzt is not None:
                kennungen = [a["id"] for a in ersetzt]
                if z.speicher.ausnahmen_geaendert(kennungen, anfrage_id):  # Wiederholung derselben Anfrage
                    return self._json(HTTPStatus.OK, {"id": kennungen[0], "ids": kennungen, "geaendert": False, "vorschau": None})
            elif speichern:
                vorhanden = z.speicher.ausnahme_zu_anfrage(anfrage_id)
                if vorhanden is not None:  # Wiederholung derselben Anfrage: nichts doppelt anlegen
                    return self._json(HTTPStatus.OK, {"id": vorhanden, "angelegt": False, "vorschau": None})
            vorher = z.daten
            roh = z.speicher.roh()
            if ersetzt is None:
                ausnahmen = [{**a, "id": f"vorschau-{i}"} for i, a in enumerate(ausnahmen)]
                roh["ausnahmen"].extend(ausnahmen)
            else:
                try:
                    ausnahmen = bearbeitete_ausnahmen(ersetzt, ausnahmen, roh, rolle)
                except ValueError as fehler:
                    return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
                if ausnahmen is None:
                    return self._fehler(HTTPStatus.CONFLICT, "Diese Ausnahme wurde inzwischen geändert oder gelöscht. Es wurde nichts gespeichert. "
                                                             "Bitte das Fenster schließen und neu öffnen.")
                je_id = {a["id"]: a for a in ausnahmen}
                roh["ausnahmen"] = [je_id.get(a["id"], a) for a in roh["ausnahmen"]]
            try:
                nachher = daten_modul.pruefen(roh)
            except daten_modul.DatenFehler as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, meldung_ohne_ort(fehler))
            neu = next(a for a in nachher["ausnahmen"] if a["id"] == ausnahmen[0]["id"])  # alle Kinder haben dieselben Tage
            neue_tage = tage = ansicht.ausnahme_tage(neu)
            if not all(ERSTES_DATUM <= t <= LETZTES_DATUM for t in tage):
                return self._fehler(HTTPStatus.BAD_REQUEST, "Datum liegt außerhalb des erlaubten Bereichs.")
            # Essen ändert sich beim Bearbeiten nur an Tagen, die neu dazukommen (abbestellen) oder wegfallen (wieder bestellen).
            freie_tage, freie_kinder = [], []
            if ersetzt is not None:
                alte = [a for a in vorher["ausnahmen"] if a["id"] in je_id]
                alte_tage = ansicht.ausnahme_tage(alte[0])
                tage = sorted({*alte_tage, *neue_tage})
                gleiche_kinder = {a["kind"] for a in alte} == {a["kind"] for a in ausnahmen}
                freie_kinder = [a["kind"] for a in alte]
                freie_tage = [t for t in alte_tage if not gleiche_kinder or t not in neue_tage]
                neue_tage = [t for t in neue_tage if not gleiche_kinder or t not in alte_tage]
            widerspruch = ansicht.zeiten_widerspruch(nachher, tage)
            if widerspruch:
                return self._fehler(HTTPStatus.BAD_REQUEST, widerspruch)
            vorschau = ansicht.vorschau(vorher, nachher, tage, z.jetzt(), z.einstellungen, person, rolle)
            # Blocker im Arbeitskalender gehören zu den bestätigten Folgen
            arbeit = z.arbeitskalender.vorschau(vorher, nachher, tage, umziehen=ersetzt is not None) if z.arbeitskalender is not None else None
            if arbeit is not None:
                vorschau["arbeitskalender"] = arbeit
            stand = vorschau_stand(vorschau)
            # Nur ein Vorschlag für „Essen gleich abbestellen“; gesendet wird über /api/essen/bestellen oder /api/essen/abbestellen mit eigener Prüfung.
            essen = {}
            mit_essen = ausnahme["art"] in ESSEN_ENTFAELLT and z.echt and z.buchen
            if mit_essen and neue_tage:
                essen = {"essen": z.ausnahme_essen(vorher, vorher, "abbestellen", [a["kind"] for a in ausnahmen], neue_tage)}
            if not speichern:
                return self._json(HTTPStatus.OK, {"vorschau": vorschau, "vorschau_stand": stand, **essen})
            if stand != bestaetigt:
                return self._json(HTTPStatus.CONFLICT, {
                    "fehler": "Die Folgen haben sich seit der Vorschau geändert (z. B. auf einem anderen Gerät). "
                              "Es wurde nichts gespeichert. Bitte die neue Vorschau prüfen und erneut speichern.",
                    "vorschau": vorschau, "vorschau_stand": stand, **essen})
            try:
                blocker = z.arbeitskalender.auswahl_pruefen(eingabe.get("arbeitskalender"), arbeit, nachher) if z.arbeitskalender is not None else None
            except ValueError as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
            with z.speicher.eine_transaktion():  # Ausnahme und bestätigte Blocker gemeinsam oder gar nicht
                if ersetzt is None:
                    ids, angelegt, daten = z.speicher.ausnahmen_anlegen(ausnahmen, anfrage_id, z.jetzt())
                else:
                    ids, angelegt, daten = list(je_id), True, z.speicher.ausnahmen_aendern(ausnahmen, anfrage_id)
                if angelegt and z.arbeitskalender is not None:
                    z.arbeitskalender.uebernehmen(blocker, arbeit)
            z.daten = daten
            z.arbeitskalender_abgleichen()
            if ersetzt is not None:
                # Wie nach dem Löschen: An weggefallenen Tagen kann das Essen wieder bestellt werden, nur ein Vorschlag.
                wieder = {"essen": z.ausnahme_essen(z.daten, z.daten, "bestellen", freie_kinder, freie_tage)} if mit_essen and freie_tage else {}
                return self._json(HTTPStatus.OK, {"id": ids[0], "ids": ids, "geaendert": True, "vorschau": vorschau, **wieder})
        return self._json(HTTPStatus.CREATED if angelegt else HTTPStatus.OK,
                          {"id": ids[0], "ids": ids, "angelegt": angelegt, "vorschau": vorschau if angelegt else None})

    def _bestell_paare(self, eingabe, extra: set[str] = frozenset()) -> list[tuple[str, date]]:
        """Kind-Tag-Paare aus einem Zeitraum (kinder, von, bis, wochentage) oder einer Auswahl (tage)."""
        z = self.zustand
        bekannt = [k["id"] for k in z.daten["kinder"]]
        if not isinstance(eingabe, dict):
            raise ValueError("Bitte Kinder und Tage angeben.")
        felder = set(eingabe) - extra
        if felder == {"tage"}:
            tage = eingabe["tage"]
            if not isinstance(tage, list) or not 1 <= len(tage) <= 200:
                raise ValueError("Bitte mindestens einen Tag wählen.")
            paare = []
            for t in tage:
                try:
                    if not isinstance(t, dict) or set(t) != {"kind", "datum"} or t["kind"] not in bekannt or len(t["datum"]) != 10:
                        raise ValueError
                    tag = date.fromisoformat(t["datum"])
                except (ValueError, TypeError):
                    raise ValueError("Ungültige Auswahl.") from None
                if not ERSTES_DATUM <= tag <= LETZTES_DATUM:
                    raise ValueError("Datum liegt außerhalb des erlaubten Bereichs.")
                paare.append((t["kind"], tag))
            return list(dict.fromkeys(paare))
        if felder != {"kinder", "von", "bis", "wochentage"}:
            raise ValueError("Bitte Kinder, Zeitraum und Wochentage angeben.")
        kinder, wochentage = eingabe["kinder"], eingabe["wochentage"]
        if not isinstance(kinder, list) or not kinder or any(k not in bekannt for k in kinder) or len(set(kinder)) != len(kinder):
            raise ValueError("Bitte mindestens ein Kind wählen.")
        if not isinstance(wochentage, list) or not wochentage or any(t not in regeln.WOCHENTAGE for t in wochentage):
            raise ValueError("Bitte mindestens einen Wochentag wählen.")
        try:
            von, bis = (date.fromisoformat(w) if isinstance(w, str) and len(w) == 10 else None for w in (eingabe["von"], eingabe["bis"]))
        except ValueError:
            von = bis = None
        if von is None or bis is None or not ERSTES_DATUM <= von <= bis <= LETZTES_DATUM:
            raise ValueError("Bitte einen gültigen Zeitraum angeben (Ende nicht vor Beginn).")
        if (bis - von).days >= ansicht.MAX_BESTELLTAGE:
            raise ValueError(f"Der Zeitraum darf höchstens {ansicht.MAX_BESTELLTAGE} Tage lang sein.")
        return ansicht.zeitraum_paare([k for k in bekannt if k in kinder], von, bis, wochentage)

    def _bestell_vorschau(self):
        """Essen für einen Zeitraum oder eine Auswahl: nur Vorschau mit Anzahl und Preis. Mit echten Daten über den Bestellkern."""
        z = self.zustand
        try:
            eingabe = self._koerper()
            if z.echt:  # ein Menü je Tag lehnt der Kern ab (Zustand.MENUEWAHL)
                status, vorschau = z.vorschau(z.bestell_konten(eingabe))
                if status == HTTPStatus.OK:
                    vorschau["echt_buchen"] = bool(z.buchen)  # der Hinweis der Vorschau folgt dem Server, nicht dem Stand der Seite
                return self._json(status, vorschau)
            aktion = bestell_aktion(eingabe)
            paare = self._bestell_paare(eingabe, extra={"aktion"})
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        vorschau = ansicht.bestell_vorschau(z.daten, paare, z.jetzt(), z.einstellungen, aktion, echt=False,
                                            frist_gemeldet=z.frist_gemeldet())
        if vorschau["anzahl"] > 200:
            return self._fehler(HTTPStatus.BAD_REQUEST, "Bitte die Auswahl auf höchstens 200 Essen verkleinern.")
        vorschau["echt_buchen"] = False
        return self._json(HTTPStatus.OK, vorschau)

    def _auftrag_status(self, abfrage: dict):
        """Stand eines Essensauftrags anhand seiner Kennung: läuft, fertig (mit Ergebnis) oder unbekannt
        (nie angekommen oder ohne Ausführung abgelehnt; endgültig, siehe Zustand.auftrag_klaeren). So klärt die
        Oberfläche eine verlorene Antwort."""
        z = self.zustand
        anfrage_id = (abfrage.get("id") or [""])[0]
        if not 8 <= len(anfrage_id) <= 64:
            return self._fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        if anfrage_id.startswith(automatik_modul.PRAEFIX):  # nie verwerfen: die Kennung gehört der Automatik (Profil zeigt das Ergebnis)
            return self._fehler(HTTPStatus.BAD_REQUEST, AUTO_KENNUNG)
        if abfrage.get("fortschritt") == ["1"]:
            return self._json(HTTPStatus.OK, buchen_modul.fortschritt(z.speicher, anfrage_id))
        status, ergebnis = z.auftrag_klaeren(anfrage_id)
        if status == "fertig":
            return self._json(HTTPStatus.OK, {"status": "fertig", "ergebnis": ergebnis})
        return self._json(HTTPStatus.OK, {"status": status})

    def _bestellen(self):
        """Bestellt oder bestellt ab und meldet je Tag gebucht, nicht gebucht oder unklar. Dieselbe Anfrage-Kennung liefert das
        gespeicherte Ergebnis und bucht nichts erneut. Mit echten Daten über den Bestellkern (auch ungelesene Tage mit „lesen“, siehe
        steuerung.Bestellsteuerung), sonst im MensaMax-Simulator des Beispielbetriebs."""
        z = self.zustand
        if z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, "Bestellen (Simulation) ist erst möglich, wenn ein Datenordner eingerichtet ist (HOMEBASE_DATENORDNER).")
        try:
            eingabe = self._koerper()
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        if z.echt:
            try:
                eingabe = kern_eingabe(eingabe)
            except ValueError as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
            # Die Kontozuordnung braucht nur der Durchgang mit ungelesenen Tagen („lesen“), wie die Vorschau
            beginn = zeit.monotonic()
            status, ergebnis = z.bestellen(z.bestell_konten(eingabe) if isinstance(eingabe, dict) and eingabe.get("lesen") else eingabe)
            z.daten_neu_laden()
            z.abschluss_merken(eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None, status, ergebnis)
            z.push_bestellung(eingabe, status, ergebnis, zeit.monotonic() - beginn)
            return self._json(status, ergebnis)
        try:
            anfrage_id = eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None
            if not isinstance(anfrage_id, str) or not 8 <= len(anfrage_id) <= 64:
                raise ValueError("Anfrage-Kennung fehlt.")
            if anfrage_id.startswith(automatik_modul.PRAEFIX):
                raise ValueError(AUTO_KENNUNG)
            if eingabe.get("lesen"):
                raise ValueError("Ungelesene Tage gibt es nur mit echtem MensaMax.")
            aktion = bestell_aktion(eingabe)
            bestaetigt = bestaetigung_eingabe(eingabe)
            trotz_frist_eingabe(eingabe, aktion, bestaetigt[0])
            paare = self._bestell_paare(eingabe, extra={"anfrage_id", "aktion", "bestaetigt", "trotz_frist"})
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        # Ab hier gilt der Auftrag als laufend: Jeder Abruf zeigt die betroffenen Tage als "Stand unbekannt", bis das Ergebnis
        # gespeichert und der Datenstand aktualisiert ist. Die Antwort geht erst hinaus, wenn der Auftrag nicht mehr als laufend gilt.
        betroffen = [(kind, tag) for kind, tag in paare if (kind, tag.isoformat()) in bestaetigt[0]]
        try:
            with z.auftrag_laufend(anfrage_id, betroffen, aktion):
                status, inhalt = self._bestellen_ausfuehren(anfrage_id, aktion, bestaetigt, paare)
        except AuftragVerworfen:
            return self._fehler(HTTPStatus.CONFLICT, "Dieser Auftrag kam zu spät an und wurde bereits als nicht angekommen "
                                "gemeldet. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen.")
        return self._json(status, inhalt)

    def _abbestellen_lesend(self):
        """„Bleibt zuhause“ und „Isst nicht mit“ bei unbekanntem Stand: erst lesen, dann abbestellen, was bestellt ist (Zustand.abbestellen_lesend)."""
        z = self.zustand
        if not z.echt or z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, NUR_ECHT)
        try:
            eingabe = self._koerper()
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        beginn = zeit.monotonic()
        status, ergebnis = z.abbestellen_lesend(eingabe)
        z.daten_neu_laden()
        z.abschluss_merken(eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None, status, ergebnis)
        if status == HTTPStatus.CREATED:  # nicht bei OK: Das ist ein gespeichertes Ergebnis, die Wiederholung selbst kann unvollständig sein
            # Was MensaMax gar nicht als bestellt zeigt, war nicht abzubestellen: keine Störung und keine Nachricht.
            ohne = {(u["kind"], u["datum"]) for u in ergebnis.get("uebersprungen") or []}
            eingabe = {**eingabe, "bestaetigt": {"tage": [t for t in eingabe["tage"] if (t["kind"], t["datum"]) not in ohne]}}
        z.push_bestellung(eingabe, status, ergebnis, zeit.monotonic() - beginn)
        return self._json(status, ergebnis)

    def _beides(self):
        """Abbestellen und bestellen in einem Zug (nur echtes MensaMax, Bestellkern): erst abbestellen, und nur wenn MensaMax jede
        Abbestellung bestätigt hat, bestellen."""
        z = self.zustand
        if not z.echt or z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, "Bestellen und Abbestellen in einem Zug gibt es nur mit echtem MensaMax.")
        try:
            eingabe = self._koerper()
            if isinstance(eingabe, dict):
                eingabe = {**eingabe, **{aktion: kern_eingabe({**teil, "aktion": aktion})
                                         for aktion in ("abbestellen", "bestellen") if isinstance(teil := eingabe.get(aktion), dict)}}
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        beginn = zeit.monotonic()
        status, ergebnis = z.beides(eingabe)
        z.daten_neu_laden()
        z.abschluss_merken(eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None, status, ergebnis)
        z.push_bestellung(eingabe, status, ergebnis, zeit.monotonic() - beginn)
        return self._json(status, ergebnis)

    def _mitteilungen_gelesen(self, konto: str):
        """Gelesen gilt nur für den eigenen Zugang; andere Zugänge sehen dieselben Mitteilungen weiter als neu."""
        try:
            eingabe = self._koerper()
            liste = eingabe.get("gelesen") if isinstance(eingabe, dict) and set(eingabe) == {"gelesen"} else None
            if not isinstance(liste, list) or not 1 <= len(liste) <= mitteilungen_modul.MAX_EINTRAEGE:
                raise ValueError("Bitte die gelesenen Mitteilungen angeben.")
            for e in liste:
                if not (isinstance(e, dict) and {"id"} <= set(e) <= {"id", "stand"} and all(isinstance(w, str) and len(w) <= 100 for w in e.values())):
                    raise ValueError("Ungültige Mitteilung.")
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        liste = self.zustand.mitteilungen_lesen(konto, {e["id"]: e.get("stand") for e in liste})
        return self._json(HTTPStatus.OK, mitteilungen_antwort(self.zustand, liste))

    def _abschluss_quittieren(self, konto: str):
        """Die Essen-Ansicht hat einen Ausgang gezeigt, der nichts gesendet hat; er erscheint danach nicht noch einmal."""
        z = self.zustand
        if not z.echt or z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, NUR_ECHT)
        try:
            eingabe = self._koerper()
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        status, antwort = z.abschluss_quittieren(eingabe.get("anfrage_id") if isinstance(eingabe, dict) else None)
        if status == HTTPStatus.OK:  # gezeigt heißt hinter der Glocke: gelesen
            z.mitteilungen_lesen(konto, {eingabe["anfrage_id"]: None})
        return self._json(status, antwort)

    def _essen_uebersicht(self, abfrage: dict):
        z = self.zustand
        if not z.echt or z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, NUR_ECHT)
        wochen = (abfrage.get("wochen") or ["1"])[0]
        if wochen not in {str(n) for n in range(1, MAX_ESSEN_WOCHEN + 1)}:
            raise ValueError(f"Bitte 1 bis {MAX_ESSEN_WOCHEN} Wochen angeben.")
        von = self._datum_param({"datum": abfrage["von"]} if abfrage.get("von") else {})
        if (LETZTES_DATUM - von).days < 7 * int(wochen):
            raise ValueError("Datum liegt außerhalb des erlaubten Bereichs.")
        return self._json(HTTPStatus.OK, z.essen_uebersicht(von, int(wochen)))

    def _bestellung_abbrechen(self):
        """„Bestellung abbrechen“ (Entscheidung des Nutzers vom 20.12.2026): vor dem ersten Klick wird nichts gesendet, danach bleiben
        gesendete Tage, jeder weitere wird übersprungen. Schließen der Seite bricht nichts ab."""
        return self._auftrag_steuern(self.zustand.bestellung_abbrechen, "Abbrechen")

    def _bestellung_fortsetzen(self):
        """Nach einer fehlenden Bestätigung von MensaMax hält die Reihe der wartenden Bestellungen an, bis jemand sie fortsetzt."""
        return self._auftrag_steuern(self.zustand.bestellung_fortsetzen, "Fortsetzen")

    def _auftrag_steuern(self, steuern, wort: str):
        z = self.zustand
        if not z.echt or z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, f"{wort} gibt es nur bei Bestellungen mit echtem MensaMax.")
        try:
            eingabe = self._koerper()
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        if not isinstance(eingabe, dict) or set(eingabe) != {"anfrage_id"}:
            return self._fehler(HTTPStatus.BAD_REQUEST, "Anfrage-Kennung fehlt.")
        return self._json(*steuern(eingabe["anfrage_id"]))

    def _bestellen_ausfuehren(self, anfrage_id, aktion, bestaetigt, paare) -> tuple[HTTPStatus, dict]:
        """Beispielbetrieb: bucht im Simulator, liest nach und speichert das Ergebnis mit der Kennung (Rückgabe: Status, Inhalt)."""
        z = self.zustand
        with z.schreib_sperre:
            if z.speicher.anfrage_verworfen(anfrage_id):  # frühe, klare Meldung; verbindlich ist die Prüfung unten
                raise AuftragVerworfen(anfrage_id)
            frueher = z.speicher.bestellanfrage_laden(anfrage_id)
            if frueher is not None:
                return HTTPStatus.OK, {**frueher, "wiederholt": True}
            # Nur ausführen, was die Vorschau gezeigt hat: gleiche Kind-Tag-Paare, gleiche Summe. Prüfung und
            # Ausführung nutzen denselben Zeitpunkt und dieselben Einstellungen (Fristen).
            jetzt, einst = z.jetzt(), z.einstellungen
            aktuell = ansicht.bestell_auswahl(ansicht.bestell_vorschau(z.daten, paare, jetzt, einst, aktion,
                                                                       frist_gemeldet=z.frist_gemeldet()))
            if aktuell != bestaetigt:
                return HTTPStatus.CONFLICT, {"fehler": steuerung.STAND_GEAENDERT}
            # Simulatorbuchungen und Ergebnis werden gemeinsam gespeichert oder gemeinsam verworfen.
            try:
                with z.speicher.eine_transaktion():
                    # In derselben Transaktion wie das Speichern des Ergebnisses (siehe Zustand.auftrag_klaeren).
                    if z.speicher.anfrage_verworfen(anfrage_id):
                        raise AuftragVerworfen(anfrage_id)
                    ergebnis = ansicht.bestellen(z.speicher, mensamax_sim.Simulator(z.speicher), z.daten, paare, anfrage_id,
                                                 jetzt, einst, aktion, nur=bestaetigt[0])
                    z.speicher.bestellanfrage_speichern(anfrage_id, ergebnis, jetzt)
            except sqlite3.Error:
                return HTTPStatus.INTERNAL_SERVER_ERROR, {"fehler": "Speichern fehlgeschlagen. Es wurde nichts gebucht (Simulation). "
                                                                       "Bitte erneut versuchen."}
            z.daten = z.speicher.daten()
        return HTTPStatus.CREATED, {**ergebnis, "wiederholt": False}

    def _termin_umplanen(self, termin_id: str, speichern: bool):
        """Termin auf neues Datum und neue Uhrzeit legen (Kalender-Simulator). Vorschau zeigt die Folgen."""
        z = self.zustand
        konto = self._konto()
        if konto is None:
            return self._fehler(HTTPStatus.UNAUTHORIZED, "Bitte anmelden.")
        person = z.person(konto)
        rolle = z._rolle(konto)
        if z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, "Umplanen (Simulation) ist erst möglich, wenn ein Datenordner eingerichtet ist (HOMEBASE_DATENORDNER).")
        daten = z.daten
        termin = next((t for t in daten["termine"] if t["id"] == termin_id), None)
        if termin is None or not ansicht.termin_sichtbar(daten, termin, rolle, person):
            return self._fehler(HTTPStatus.NOT_FOUND, "Diesen Termin gibt es nicht (mehr).")
        if not termin.get("dauerhaft"):
            return self._fehler(HTTPStatus.BAD_REQUEST, "Dieser Termin hat keine dauerhafte Kennung aus dem Kalender. "
                                "Bitte direkt im Kalender ändern.")
        if "start" not in termin or regeln.lokal(termin["start"]).date() != regeln.lokal(termin["ende"]).date():
            return self._fehler(HTTPStatus.BAD_REQUEST, "Ganztägige und mehrtägige Termine bitte direkt im Kalender ändern.")
        try:
            eingabe = self._koerper()
            # Speichern braucht zusätzlich den Terminstand, den die Vorschau gezeigt hat.
            felder = {"datum", "von", "bis"} | ({"stand", "vorschau_stand"} if speichern else set())
            if not isinstance(eingabe, dict) or set(eingabe) != felder or not all(isinstance(w, str) for w in eingabe.values()):
                raise ValueError
            tag = date.fromisoformat(eingabe["datum"]) if len(eingabe["datum"]) == 10 else None
            von, bis = (time.fromisoformat(w) if len(w) == 5 else None for w in (eingabe["von"], eingabe["bis"]))
            if tag is None or von is None or bis is None:
                raise ValueError
        except ValueError:
            return self._fehler(HTTPStatus.BAD_REQUEST, "Bitte Datum und Uhrzeiten angeben"
                                + (" und vorher die Vorschau anzeigen." if speichern else "."))
        if not ERSTES_DATUM <= tag <= LETZTES_DATUM:
            return self._fehler(HTTPStatus.BAD_REQUEST, "Datum liegt außerhalb des erlaubten Bereichs.")
        if bis <= von:
            return self._fehler(HTTPStatus.BAD_REQUEST, "Das Ende muss nach dem Beginn liegen.")
        alt_start, alt_ende = regeln.lokal(termin["start"]), regeln.lokal(termin["ende"])
        unveraendert = {"von": tag == alt_start.date() and von == alt_start.time().replace(tzinfo=None),
                        "bis": tag == alt_ende.date() and bis == alt_ende.time().replace(tzinfo=None)}
        for feld, uhrzeit in (("von", von), ("bis", bis)):
            if not unveraendert[feld] and regeln.ortszeit_mehrdeutig(tag, uhrzeit):
                return self._fehler(HTTPStatus.BAD_REQUEST, f"Die Uhrzeit {uhrzeit:%H:%M} gibt es am {tag:%d.%m.%Y} wegen der "
                                    "Umstellung auf Winterzeit zweimal. Bitte eine eindeutige Uhrzeit wählen.")
        for uhrzeit in (von, bis):
            if not regeln.ortszeit_gibt_es(tag, uhrzeit):
                return self._fehler(HTTPStatus.BAD_REQUEST, f"Die Uhrzeit {uhrzeit:%H:%M} gibt es am {tag:%d.%m.%Y} wegen der "
                                    "Umstellung auf Sommerzeit nicht. Bitte eine andere Uhrzeit wählen.")
        kal = daten["kalender"][termin["kalender"]]
        if not kal["abgedeckt_von"] <= tag <= kal["abgedeckt_bis"]:
            return self._fehler(HTTPStatus.BAD_REQUEST, (
                f"homebase kennt den Kalender „{kal['name']}“ nur vom {kal['abgedeckt_von']:%d.%m.} bis {kal['abgedeckt_bis']:%d.%m.%Y}. "
                "Auf einen späteren Tag bitte direkt im Kalender verschieben."))
        if regeln.woche_unklar(kal, tag):
            return self._fehler(HTTPStatus.BAD_REQUEST, (
                f"Der Stand des Kalenders „{kal['name']}“ ist in der Woche ab {regeln.wochenanfang(tag):%d.%m.%Y} unklar "
                "(ein Termin war nicht lesbar). Bitte direkt im Kalender verschieben."))
        # Unveränderte Zeitpunkte behalten ihren genauen Zeitpunkt (samt Versatz, z. B. zweite Herbststunde).
        start = alt_start.isoformat() if unveraendert["von"] else f"{tag.isoformat()}T{von.strftime('%H:%M')}:00"
        ende = alt_ende.isoformat() if unveraendert["bis"] else f"{tag.isoformat()}T{bis.strftime('%H:%M')}:00"
        with z.schreib_sperre:
            vorher = z.daten
            termin = next((t for t in vorher["termine"] if t["id"] == termin_id), None)
            if termin is None or not ansicht.termin_sichtbar(vorher, termin, rolle, person):
                return self._fehler(HTTPStatus.NOT_FOUND, "Diesen Termin gibt es nicht (mehr).")
            if not termin.get("dauerhaft"):  # erneut unter der Sperre prüfen (Daten können sich geändert haben)
                return self._fehler(HTTPStatus.BAD_REQUEST, "Dieser Termin hat keine dauerhafte Kennung aus dem Kalender. "
                                    "Bitte direkt im Kalender ändern.")
            stand = termin_stand(termin)
            if speichern and eingabe["stand"] != stand:
                return self._fehler(HTTPStatus.CONFLICT, "Der Termin wurde inzwischen geändert (z. B. auf einem anderen Gerät). "
                                    "Es wurde nichts gespeichert. Bitte die Vorschau neu anzeigen.")
            roh = z.speicher.roh()
            eintrag = next((t for t in roh["termine"] if t.get("id") == termin_id), None)
            if eintrag is None:
                return self._fehler(HTTPStatus.CONFLICT, "Den Termin gibt es im Kalender nicht mehr. Es wurde nichts gespeichert.")
            eintrag["start"], eintrag["ende"] = start, ende
            nachher = daten_modul.pruefen(roh)
            tage = sorted({regeln.lokal(termin["start"]).date(), tag})
            vorschau = ansicht.vorschau(vorher, nachher, tage, z.jetzt(), z.einstellungen, person, rolle)
            neu_t = next(t for t in nachher["termine"] if t["id"] == termin_id)
            vorschau["termin"] = {"titel": termin["titel"], "stand": stand,
                                  "bisher": ansicht.termin_zeitpunkt(regeln.lokal(termin["start"]), regeln.lokal(termin["ende"])),
                                  "neu": ansicht.termin_zeitpunkt(regeln.lokal(neu_t["start"]), regeln.lokal(neu_t["ende"]))}
            folgen_stand = vorschau_stand(vorschau)
            if speichern and eingabe["vorschau_stand"] != folgen_stand:
                return self._json(HTTPStatus.CONFLICT, {
                    "fehler": "Die Folgen haben sich seit der Vorschau geändert (z. B. auf einem anderen Gerät). "
                              "Es wurde nichts gespeichert. Bitte die neue Vorschau prüfen und erneut speichern.",
                    "vorschau": vorschau, "vorschau_stand": folgen_stand})
            if speichern:
                try:
                    z.daten = z.speicher.termin_umplanen(termin_id, start, ende, z.jetzt())
                except daten_modul.DatenFehler:
                    return self._fehler(HTTPStatus.CONFLICT, "Den Termin gibt es im Kalender nicht mehr. Es wurde nichts gespeichert.")
        return self._json(HTTPStatus.OK, {"simulation": True, "gespeichert": speichern, "vorschau": vorschau,
                                          "vorschau_stand": folgen_stand})

    def _rhythmus_speichern(self, person: str | None):
        z = self.zustand
        if z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, PLANEN_AUS)
        try:
            eingabe = self._koerper()
            # Stand der geladenen Vorlage: schützt vor dem Überschreiben einer Änderung von einem anderen Gerät.
            stand = eingabe.pop("stand", None) if isinstance(eingabe, dict) else None
            if not isinstance(stand, str):
                raise ValueError("Bitte den Wochenrhythmus neu laden und erneut speichern.")
            version = rhythmus_eingabe(eingabe, z.daten)
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        def ausnahmen_pruefen(geprueft):
            widerspruch = ansicht.zeiten_widerspruch(geprueft, ansicht.ausnahme_tage_ab(geprueft, date.fromisoformat(str(version["gueltig_ab"]))))
            if widerspruch:
                raise ValueError(f"{widerspruch} (Grund: eine gespeicherte Ausnahme für diesen Tag.)")

        with z.schreib_sperre:
            if speicher_modul.rhythmus_stand(z.speicher.roh()["wochenrhythmus"]) != stand:
                return self._fehler(HTTPStatus.CONFLICT, "Der Wochenrhythmus wurde inzwischen geändert (z. B. auf einem anderen "
                                    "Gerät). Es wurde nichts gespeichert. Deine Eingaben stehen noch im Formular; bitte neu laden "
                                    "und die Änderung dort erneut eintragen.")
            try:
                z.daten = z.speicher.rhythmus_speichern(version, z.jetzt(), ausnahmen_pruefen)
            except daten_modul.DatenFehler as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, meldung_ohne_ort(fehler))
            except ValueError as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
            z.arbeitskalender_abgleichen()
        return self._json(HTTPStatus.OK, planung_als_json(z, person))

    def do_PUT(self):  # noqa: N802
        pfad = urlsplit(self.path).path
        token = self._token()
        konto = self._konto()
        if konto is None:
            return self._fehler(HTTPStatus.UNAUTHORIZED, "Bitte anmelden.")
        rolle = self.zustand._rolle(konto)
        if not self._gleiche_herkunft():
            return self._fehler(HTTPStatus.FORBIDDEN, "Anfrage von fremder Seite abgelehnt.")
        if pfad == "/api/zugangscode":
            if self.extern:
                return self._fehler(HTTPStatus.FORBIDDEN, CODE_NUR_INTERN)
            return self._code_aendern(rolle, token)
        self.zustand.auffrischen()
        # Termine umplanen gehört zum Alltag (auch Küchentablet); der Wochenrhythmus ist eine Einstellung (nur Eltern).
        if pfad.startswith("/api/termine/") and self.zustand.echt:
            return self._fehler(HTTPStatus.CONFLICT, NUR_LESEN)
        if pfad.startswith("/api/termine/"):
            return self._termin_umplanen(pfad.removeprefix("/api/termine/"), speichern=True)
        if pfad == "/api/wochenrhythmus":
            if rolle != ELTERN:
                return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen den Wochenrhythmus ändern.")
            return self._rhythmus_speichern(self.zustand.person(konto))
        if pfad == "/api/familie" or _ZEICHEN_PFAD.match(pfad) or pfad.startswith("/api/quellen/mensamax/"):
            if rolle != ELTERN:
                return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen Familie und Quellen ändern.")
            if pfad == "/api/familie":
                return self._familie_speichern()
            if treffer := _ZEICHEN_PFAD.match(pfad):
                return self._kinderzeichen_speichern(treffer[1])
            return self._mensamax_kennwort(pfad.removeprefix("/api/quellen/mensamax/"))
        if pfad == "/api/essen/automatik":
            if rolle != ELTERN:
                return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen Einstellungen ändern.")
            return self._automatik_speichern()
        if pfad == "/api/arbeitskalender":
            return self._arbeitskalender(konto, speichern=True)
        if pfad == "/api/essen/hinweis":
            if rolle != ELTERN:
                return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen Hinweise als gesehen markieren.")
            return self._hinweis_quittieren()
        if pfad != "/api/einstellungen":
            return self._fehler(HTTPStatus.NOT_FOUND, "Nicht gefunden.")
        if rolle != ELTERN:
            return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen Einstellungen ändern.")
        try:
            eingabe = self._koerper()
            basis = eingabe.pop("basis", None) if isinstance(eingabe, dict) else None
            if basis is not None and not isinstance(basis, dict):
                raise ValueError("Ungültiger Ausgangsstand der Einstellungen.")
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        with self.zustand.schreib_sperre:
            if basis is not None:
                # Nur Felder, die im Formular gegenüber dem geladenen Stand geändert wurden, auf den aktuellen Stand
                # anwenden: Ein älteres Formular überschreibt keine inzwischen gespeicherte Einstellung.
                eingabe = {feld: wert for feld, wert in eingabe.items() if basis.get(feld) != wert}
                if not eingabe:
                    return self._json(HTTPStatus.OK, einstellungen_als_json(self.zustand.einstellungen))
            try:
                neu = einstellungen_pruefen(self.zustand.einstellungen, eingabe)
            except ValueError as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
            if self.zustand.speicher is not None:
                self.zustand.speicher.einstellungen_speichern(einstellungen_als_json(neu))
            self.zustand.einstellungen = neu
        return self._json(HTTPStatus.OK, einstellungen_als_json(neu))

    def _arbeitskalender(self, konto: str, speichern: bool):
        """Blocker im Arbeitskalender: Jeder Elternteil sieht und ändert nur die eigene Einstellung mit der eigenen Arbeitsadresse."""
        z = self.zustand
        person = z.person(konto)
        if z._rolle(konto) != ELTERN or not person:
            return self._fehler(HTTPStatus.FORBIDDEN, "Den Arbeitskalender stellt jeder Elternteil mit dem persönlichen Zugang selbst ein.")
        if z.arbeitskalender is None:
            return self._fehler(HTTPStatus.CONFLICT, "Blocker im Arbeitskalender gibt es nur mit echten Daten.")
        if speichern:
            try:
                neu = arbeitskalender_modul.einstellung_pruefen(self._koerper())
            except ValueError as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
            with z.schreib_sperre:  # nicht zwischen Prüfung und Speichern einer Ausnahme
                z.speicher.arbeitskalender_speichern(person, neu)
        return self._json(HTTPStatus.OK, z.arbeitskalender.einstellung_antwort(person))

    def _hinweis_quittieren(self):
        """Hinweis des Bestandsvergleichs als gesehen markieren (nur Eltern). Tritt dasselbe Ereignis später erneut auf, erscheint
        der Hinweis wieder."""
        z = self.zustand
        if not z.echt or z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, "Hinweise gibt es nur im Lesebetrieb mit echtem MensaMax.")
        try:
            eingabe = self._koerper()
            kennung = eingabe.get("id") if isinstance(eingabe, dict) else None
            if not isinstance(kennung, int) or isinstance(kennung, bool) or not 0 < kennung < 2**63:
                raise ValueError("Ungültiger Hinweis.")
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        if not z.speicher.hinweis_quittieren(kennung):
            return self._fehler(HTTPStatus.NOT_FOUND, "Diesen Hinweis gibt es nicht (mehr).")
        return self._json(HTTPStatus.OK, z.automatik_als_json())

    def _automatik_speichern(self):
        """Automatisch bestellen ein- oder ausschalten, Wochen im Voraus und Preisgrenze (nur Eltern, nur im Lesebetrieb)."""
        z = self.zustand
        if not z.echt or z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, "Automatisch bestellen gibt es nur im Lesebetrieb mit echtem MensaMax.")
        try:
            eingabe = self._koerper()
            basis = eingabe.pop("basis", None) if isinstance(eingabe, dict) else None
            if basis is not None and not isinstance(basis, dict):
                raise ValueError("Ungültiger Ausgangsstand der Einstellung.")
            # Ausschalten geht vor: Wartet es auf die Sperre, während die Automatik bucht, wird kein weiterer Tag mehr gesendet
            # (die Sperre ist nicht fair, ein laufender Auftrag könnte sie sonst Klick für Klick wieder zuerst bekommen).
            # Nur eine tatsächliche Abschaltung: Ein älteres Formular schickt „aus“ auch unverändert mit (z. B. bei einer reinen
            # Preisänderung); das darf einen laufenden Auftrag nicht stoppen.
            ausschalten = (isinstance(eingabe, dict) and eingabe.get("ein") is False and z.automatik.ein
                           and (basis is None or basis.get("ein") is not False))
            if ausschalten:
                # Erst prüfen, dann anmelden: Eine Änderung, die gleich abgelehnt wird (z. B. Preisgrenze 0), darf keinen Tag des
                # laufenden Auftrags auslassen. Unter der Sperre wird danach noch einmal vollständig geprüft.
                automatik_modul.pruefen(z.automatik, {f: w for f, w in eingabe.items() if basis is None or basis.get(f) != w})
                with z._auto_sperre:
                    z._aus_wartet += 1
            try:
                return self._automatik_uebernehmen(eingabe, basis)
            finally:
                if ausschalten:
                    with z._auto_sperre:
                        z._aus_wartet -= 1
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))

    def _automatik_uebernehmen(self, eingabe, basis):
        z = self.zustand
        try:
            with z.schreib_sperre:
                if basis is not None:
                    # Nur im Formular geänderte Felder übernehmen: Ein älteres Formular schaltet nie wieder ein, was inzwischen
                    # jemand anderes ausgeschaltet hat (wie bei den übrigen Einstellungen).
                    eingabe = {feld: wert for feld, wert in eingabe.items() if basis.get(feld) != wert}
                    if not eingabe:
                        return self._json(HTTPStatus.OK, z.automatik_als_json())
                neu = automatik_modul.pruefen(z.automatik, eingabe)
                z.speicher.automatik_speichern(automatik_modul.als_json(neu))
                z.automatik = neu
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        return self._json(HTTPStatus.OK, z.automatik_als_json())

    # --- Familie und Quellen (Einstellungsseite): nur Eltern ---------------------
    def _lokal(self) -> bool:
        """Anfrage kommt vom PC selbst: Absender 127.0.0.1/::1 und Adresse localhost (gegen umgeleitete Namen)."""
        if self.extern:  # der Fernzugang ist nie „am PC selbst“, auch wenn cloudflared auf demselben Rechner läuft
            return False
        absender = self.client_address[0]
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").casefold()
        return absender in ("127.0.0.1", "::1", "::ffff:127.0.0.1") and host in ("127.0.0.1", "localhost", "::1")

    def _sicher_uebertragen(self) -> bool:
        """Anfrage kam verschlüsselt an: über den Fernzugang (Cloudflare) oder von Traefik über HTTPS."""
        return self.extern or self._keks_zusatz() == "; Secure"

    def _einrichten_sperre(self) -> str | None:
        """Warum Familie und Zugänge (Kennwörter, Google) hier nicht eingerichtet werden dürfen, oder None, wenn doch.

        Am PC selbst (http://localhost) wie bisher. Auf dem Home-Lab-Server zusätzlich im Heimnetz und über den Fernzugang
        (Entscheidung des Nutzers vom 07.12.2026), aber nur mit persönlichem Elternzugang (nie gemeinsamer Eltern-Code,
        nie Küchentablet: das prüft schon die Rolle) und nur verschlüsselt, damit Kennwörter nie im Klartext durchs Netz
        gehen. Kennwörter werden nur geschrieben, nie zurückgegeben."""
        if self._lokal():
            return None
        if not self.zustand.server_betrieb:
            return "Zugänge lassen sich nur direkt am PC einrichten, auf dem homebase läuft (Adresse http://localhost)."
        if self.zustand.person(self._konto()) is None:
            return "Zugänge lassen sich nur mit einem persönlichen Elternzugang einrichten, nicht mit dem gemeinsamen Eltern-Code."
        if not self._sicher_uebertragen():
            return "Zugänge lassen sich nur über eine verschlüsselte Verbindung (https://) einrichten."
        return None

    def _ablage(self):
        """Ablage für Zugänge – nur im Lesebetrieb, wo Einrichten erlaubt ist und wenn eingerichtet. Sonst Fehlerantwort
        und None."""
        if not self.zustand.echt:
            # Der Beispielbetrieb darf ins Heimnetz und hat einen eigenen Datenordner: echte Zugänge gehören nicht dorthin.
            self._fehler(HTTPStatus.CONFLICT, "Zugänge lassen sich nur im Lesebetrieb mit echten Daten einrichten "
                         "(HOMEBASE_QUELLEN=echt), nicht im Beispielbetrieb.")
            return None
        sperre = self._einrichten_sperre()
        if sperre is not None:
            self._fehler(HTTPStatus.FORBIDDEN, sperre)
            return None
        try:
            return self.zustand.geheim()
        except geheim_modul.GeheimFehler as fehler:
            self._fehler(HTTPStatus.CONFLICT, str(fehler))
            return None

    def _familie_lesen(self):
        z = self.zustand
        if z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, PLANEN_AUS)
        familie = z.speicher.familie()
        ablage, ablage_fehler = None, None
        if z.echt:  # Beispielbetrieb liest den echten Anmeldespeicher gar nicht erst
            try:
                ablage = z.geheim()
            except geheim_modul.GeheimFehler as fehler:
                ablage_fehler = str(fehler)

        def vorhanden(name):
            if not z.echt:
                return None  # Beispielbetrieb: kein Kennwortstand, der Anmeldespeicher wird nicht gelesen
            if ablage is None:
                return "unbekannt"
            try:
                return "gespeichert" if ablage.lesen(name) else "fehlt"
            except geheim_modul.GeheimFehler:
                return "unbekannt"

        quellen = konfiguration.lesen(familie)
        konten = {k.kind: k for k in quellen.mensamax}
        kinder = [{**k, "kennwort": vorhanden(konten[k["id"]].geheimnis) if k["id"] in konten else None} for k in familie["kinder"]]
        def google_zustand(konto) -> tuple[str, bool]:
            """(Stand, Schreibrecht für Blocker) aus einem Lesezugriff. verbunden nur, wenn der gespeicherte Zugang zur Verbindung in dieser
            Datenbank gehört."""
            if ablage is None:
                return "unbekannt", False
            try:
                text = ablage.lesen(konfiguration.google_geheimnis(konto))
            except geheim_modul.GeheimFehler:
                return "unbekannt", False
            if not text:
                return "fehlt", False
            try:
                zugang = google_kalender.Zugang.aus_text(text)
            except google_kalender.KalenderFehler:
                return "neu_verbinden", False
            if zugang.verbindung and zugang.verbindung == verbindungen.get(konto):
                return "gespeichert", zugang.schreiben
            return "neu_verbinden", False

        verbindungen = z.speicher.google_verbindungen()
        sperre = self._einrichten_sperre()
        google = []
        for konto in sorted(set(quellen.google_konten) | set(z.google_status) | {"standard"}):
            with z.google_sperre:
                z.google_ablauf_pruefen(konto)
                laufend = dict(z.google_status.get(konto, {}))
            status, blocker = google_zustand(konto)
            eintrag = {"konto": konto, "status": "verbunden" if status == "gespeichert" else status,
                       "verbindung": laufend.get("status"), "meldung": laufend.get("meldung"),
                       # Kennung der aktuellen Verbindung: Eine Kalenderliste gilt nur für sie (Codex-Review PR #1).
                       "kennung": verbindungs_kennung(verbindungen.get(konto)) if status == "gespeichert" else None,
                       "blocker": blocker}
            # Mit Einfügen nur, solange der Server noch auf die Adresse wartet: Während ein Abschluss eingelöst wird, gibt es
            # keinen Link und kein zweites Formular (Review PR #31).
            noch_offen = not laufend.get("einfuegen") or "abschluss" in laufend
            if laufend.get("status") == "wartet" and laufend.get("adresse") and noch_offen and sperre is None:
                eintrag["adresse"] = laufend["adresse"]  # Anmeldelink nur, wo auch verbunden werden darf
                # Server ohne Browser: Google leitet auf 127.0.0.1 um; die Adresse der Fehlerseite wird in der App eingefügt.
                eintrag["einfuegen"] = bool(laufend.get("einfuegen"))
            google.append(eintrag)
        return self._json(HTTPStatus.OK, {
            "personen": familie["personen"], "kinder": kinder, "kalender": familie["kalender"], "stand": familie["stand"],
            "zeichen": z.kinderzeichen(),  # getrennt von den Kindern: wird einzeln gespeichert und ändert den Stand nicht
            "google": google, "lokal": self._lokal(), "einrichten": sperre is None, "einrichten_hinweis": sperre,
            "familie_aendern": self._familie_sperre() is None, "ablage_fehler": ablage_fehler, "lesebetrieb": z.echt})

    def _familie_sperre(self) -> str | None:
        """Familie ändern: wo Zugänge eingerichtet werden dürfen und, solange es ihn gibt, mit dem gemeinsamen Eltern-Code
        im Heimnetz. Am Fernzugang nur auf dem Home-Lab-Server mit persönlichem Zugang (Codex-Review PR #15, Entscheidung
        des Nutzers vom 07.12.2026)."""
        if ELTERN in self.zustand.pruefer and not self.extern:
            return None
        sperre = self._einrichten_sperre()
        if sperre is None:
            return None
        return "Familie und Quellen bitte direkt am homebase-PC ändern." if not self.zustand.server_betrieb else sperre

    def _familie_speichern(self):
        z = self.zustand
        if z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, PLANEN_AUS)
        sperre = self._familie_sperre()
        if sperre is not None:
            return self._fehler(HTTPStatus.FORBIDDEN, sperre)
        try:
            eingabe = self._koerper()
            if not isinstance(eingabe, dict):
                raise ValueError("Ungültige Anfrage.")
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        with z.schreib_sperre:
            alt = z.speicher.familie()
            if eingabe.get("stand") != alt["stand"]:
                # stand_veraltet: Die Oberfläche lädt dann neu und behält ungespeicherte Eingaben (Entwürfe je Eintrag).
                return self._json(HTTPStatus.CONFLICT, {"fehler": "Die Angaben wurden inzwischen geändert (anderes Gerät?). Bitte neu laden.",
                                                        "stand_veraltet": True})
            # Codex-Review PR #1: Ein neu gewählter Google-Kalender stammt aus der Liste einer bestimmten Verbindung. Wurde der
            # Zugang inzwischen neu verbunden (anderes Konto möglich), wird nichts gespeichert; die Oberfläche lädt neu. Geprüft
            # wird beim Schreiben in derselben Datenbanktransaktion (Speicher.familie_speichern), nicht vorher.
            google = eingabe.get("google_verbindungen")
            if google is not None and (not isinstance(google, dict) or len(google) > 10 or not all(
                    isinstance(k, str) and konfiguration._KONTO.match(k) and (v is None or isinstance(v, str)) for k, v in google.items())):
                return self._fehler(HTTPStatus.BAD_REQUEST, "Ungültige Angabe zur Google-Verbindung.")
            try:
                neu = familie_modul.eingabe_pruefen(eingabe, alt)
                eltern = {PERSONEN_ZUGANG + p["id"] for p in neu["personen"] if p["art"] == "elternteil"}
                if ELTERN not in z.pruefer and eltern != set(z.gespeichert):
                    raise daten_modul.DatenFehler("Die Personen mit persönlichen Zugängen müssen Elternteile bleiben.")
                if z.access is not None and not {PERSONEN_ZUGANG + p for p in z.access.zuordnung.values()} <= eltern:
                    # Codex-Review PR #15: Die Zuordnung E-Mail → Elternteil (HOMEBASE_ACCESS_PERSONEN) gilt nicht nur beim Start.
                    raise daten_modul.DatenFehler("Personen mit Fernzugang (Cloudflare) müssen Elternteile bleiben.")
                wirkung = familie_modul.wirkung(alt, neu, z.speicher.roh())
                # Die Bestätigung gilt nur für genau die angezeigten Folgen: Kam inzwischen eine weitere Entfernung
                # hinzu, wird nichts gespeichert und die neue Vorschau gezeigt.
                if wirkung and eingabe.get("bestaetigt") != wirkung:
                    return self._json(HTTPStatus.CONFLICT, {"fehler": "Bitte die Folgen bestätigen.", "wirkung": wirkung})
                if z.echt and z.bestellung_laeuft() and z.speicher._quellen_aus(alt)[0] != z.speicher._quellen_aus(neu)[0]:
                    # Ein laufender oder wartender Bestellauftrag hält sein MensaMax-Konto bis zum Klick fest: Die Zuordnung ändert sich erst danach.
                    return self._fehler(HTTPStatus.CONFLICT, "Gerade läuft oder wartet eine Bestellung bei MensaMax. Die MensaMax-Zuordnung kann "
                                        "erst danach geändert werden. " + (
                                            "Die Reihe ist angehalten. Bitte unter „Essen“ fortsetzen oder abbrechen und danach erneut speichern."
                                            if z.reihe_steht() else "Bitte in einer Minute erneut speichern."))
                z.daten = z.speicher.familie_speichern(neu, alt["stand"], google)
            except speicher_modul.GoogleVerbindungGeaendert:
                return self._json(HTTPStatus.CONFLICT, {"fehler": "Der Google-Zugang wurde inzwischen neu verbunden. Bitte den "
                                                        "Google-Kalender prüfen und erneut speichern.", "stand_veraltet": True,
                                                        "google_neu": True})
            except daten_modul.DatenFehler as fehler:
                return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        return self._familie_lesen()

    def _kinderzeichen_speichern(self, kind: str):
        """Farbe und Foto eines Kindes (Profil → Familie). Fehlt eine der beiden Angaben, bleibt sie unverändert."""
        z = self.zustand
        if z.speicher is None:
            return self._fehler(HTTPStatus.CONFLICT, PLANEN_AUS)
        sperre = self._familie_sperre()
        if sperre is not None:
            return self._fehler(HTTPStatus.FORBIDDEN, sperre)
        try:
            eingabe = self._koerper()
            if not isinstance(eingabe, dict) or not eingabe or set(eingabe) - {"farbe", "foto"}:
                raise ValueError("Bitte Farbe oder Foto angeben.")
            pruefen = {"farbe": kinderzeichen.farbe_pruefen, "foto": kinderzeichen.foto_pruefen}
            werte = {feld: pruefen[feld](wert) for feld, wert in eingabe.items()}
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        if not z.speicher.kinderzeichen_setzen(kind, werte):
            return self._fehler(HTTPStatus.NOT_FOUND, "Dieses Kind gibt es nicht mehr.")
        return self._json(HTTPStatus.OK, z.kinderzeichen()[kind])

    def _kinderfoto(self, kind: str):
        """Foto eines Kindes für alle angemeldeten Geräte, auch das Küchentablet (Entscheidung des Nutzers vom 23.12.2026). Der Browser fragt
        jedes Mal nach (no-cache), damit nach dem Abmelden oder Ändern nichts aus seinem Speicher gilt."""
        speicher = self.zustand.speicher
        foto = speicher.kinderzeichen().get(kind, {}).get("foto") if speicher is not None else None
        if not foto:
            return self._fehler(HTTPStatus.NOT_FOUND, "Kein Foto gespeichert.")
        kopf = {"Cache-Control": "private, no-cache", "ETag": f'"{_foto_kennung(foto)}"'}
        if self.headers.get("If-None-Match") == kopf["ETag"]:
            return self._kopfzeilen(HTTPStatus.NOT_MODIFIED, "image/jpeg", 0, kopf)
        bild = base64.b64decode(foto.partition(",")[2])
        self._kopfzeilen(HTTPStatus.OK, "image/jpeg", len(bild), kopf)
        if self.command != "HEAD":
            self.wfile.write(bild)

    def _mensamax_kennwort(self, kind: str):
        ablage = self._ablage()
        if ablage is None:
            return None
        if not self._gleiche_herkunft():
            return self._fehler(HTTPStatus.FORBIDDEN, "Anfrage von fremder Seite abgelehnt.")
        # Stand des Widerrufs zu Beginn der Anfrage: Lief währenddessen "einrichten loeschen", wird nichts gespeichert.
        widerruf = self.zustand.speicher.widerruf_stand() if self.zustand.speicher is not None else None
        konto = next((k for k in konfiguration.lesen(self.zustand.speicher.familie()).mensamax if k.kind == kind), None) \
            if self.zustand.speicher is not None else None
        if konto is None:
            return self._fehler(HTTPStatus.NOT_FOUND, "Für dieses Kind ist kein MensaMax-Konto gespeichert.")
        try:
            eingabe = self._koerper()
            kennwort = eingabe.get("kennwort") if isinstance(eingabe, dict) else None
            if not isinstance(kennwort, str) or not 0 < len(kennwort) <= 200:
                raise ValueError("Kennwort fehlt oder ist zu lang.")
        except ValueError as f:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(f))
        # Nur für das Konto, das im Formular angezeigt wurde: inzwischen geändert (anderer Tab) -> nichts speichern.
        angezeigt = eingabe.get("konto")
        aktuell = {"projekt": konto.projekt, "einrichtung": konto.einrichtung, "benutzer": konto.benutzer}
        if not isinstance(angezeigt, dict) or {k: str(v).strip() for k, v in angezeigt.items()} != aktuell:
            return self._fehler(HTTPStatus.CONFLICT, "Das MensaMax-Konto wurde inzwischen geändert. Bitte die Seite neu laden; "
                                "das Kennwort wurde nicht gespeichert.")
        try:
            # Gemeinsame Regel aller Einrichtungswege (einrichten.schreiben_ohne_widerruf).
            gespeichert = einrichten.schreiben_ohne_widerruf(ablage, self.zustand.speicher, konto.geheimnis, kennwort, widerruf)
        except geheim_modul.GeheimFehler as f:
            return self._fehler(HTTPStatus.CONFLICT, str(f))
        if not gespeichert:
            return self._fehler(HTTPStatus.CONFLICT, "Inzwischen wurden alle Zugänge widerrufen; das Kennwort wurde nicht "
                                "gespeichert. Bitte die Seite neu laden.")
        return self._json(HTTPStatus.OK, {"kennwort": "gespeichert"})

    def _zugang_entfernen(self, rest: str):
        ablage = self._ablage()
        if ablage is None:
            return None
        z = self.zustand
        quellen = konfiguration.lesen(z.speicher.familie()) if z.speicher is not None else None
        if rest.startswith("mensamax/") and quellen is not None:
            konto = next((k for k in quellen.mensamax if k.kind == rest.removeprefix("mensamax/")), None)
            if konto is not None:
                try:
                    ablage.loeschen(konto.geheimnis)
                except geheim_modul.GeheimFehler as f:
                    return self._fehler(HTTPStatus.CONFLICT, str(f))
                return self._json(HTTPStatus.OK, {"ok": True})
        if rest.startswith("google/"):
            name = rest.removeprefix("google/")
            if konfiguration._KONTO.match(name):
                # Eine noch wartende Anmeldung verliert ihre Gültigkeit und speichert danach nichts mehr.
                with z.google_sperre:
                    z.google_status.pop(name, None)
                    try:
                        ablage.loeschen(konfiguration.google_geheimnis(name))
                    except geheim_modul.GeheimFehler as f:  # Zugang und Verbindung bleiben, wie sie sind
                        return self._fehler(HTTPStatus.CONFLICT, str(f))
                    if z.speicher is not None:  # Abrufstände dieser Verbindung gelten sofort nicht mehr
                        z.speicher.google_verbindung_setzen(name, None)
                return self._json(HTTPStatus.OK, {"ok": True})
        return self._fehler(HTTPStatus.NOT_FOUND, "Nicht gefunden.")

    def _google_verbinden(self):
        ablage = self._ablage()
        if ablage is None:
            return None
        z = self.zustand
        try:
            eingabe = self._koerper()
            konto = eingabe.get("konto", "standard") if isinstance(eingabe, dict) else None
            client = eingabe.get("client") if isinstance(eingabe, dict) else None
            if not isinstance(konto, str) or not konfiguration._KONTO.match(konto):
                raise ValueError("Name des Google-Zugangs: nur a-z, 0-9 und Bindestrich.")
            if not isinstance(client, str) or len(client) > 20_000:
                raise ValueError("Bitte den Inhalt der Client-Datei von Google einfügen.")
            client_id, client_secret = einrichten.client_aus_text(client)
        except ValueError as f:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(f))
        except google_kalender.KalenderFehler as f:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(f))
        urls = z.google_urls
        state = secrets.token_urlsafe(24)
        kennung = secrets.token_hex(8)
        # Am PC selbst empfängt homebase die Rückleitung von Google auf 127.0.0.1. Sonst (Server, Handy, Fernzugang) endet sie
        # im Browser auf einer Fehlerseite, deren Adresse in der App eingefügt wird (wie "einrichten google --einfuegen").
        einfuegen = not self._lokal()
        # Alles, was scheitern kann (Datenbank), vor dem Wartestatus: Ein abgebrochener Start hinterlässt sonst eine Anmeldung,
        # die ohne "abschluss" nie verfällt und neues Verbinden sperrt (Review PR #31). melden/fertigstellen lesen ihre Werte
        # erst beim Aufruf.
        try:
            widerruf = z.speicher.widerruf_stand() if z.speicher is not None else None
        except sqlite3.Error:
            # 409 statt 5xx: Die App zeigt die Meldung am Formular, nicht „keine Verbindung zum Server“ (Review PR #31).
            return self._fehler(HTTPStatus.CONFLICT, "Die Anmeldung bei Google wurde nicht gestartet: Die Datenbank ist gerade "
                                "nicht erreichbar. Bitte gleich noch einmal versuchen.")

        def melden(status, meldung, zugang=None):
            """Nur die noch gültige Anmeldung darf melden und speichern: nicht nach "Trennen" (dieser Server) und nicht
            nach einem vollständigen Widerruf (Befehl "einrichten loeschen", anderer Prozess)."""
            with z.google_sperre:
                if z.google_status.get(konto, {}).get("kennung") != kennung:
                    return
                widerrufen = z.speicher is not None and z.speicher.widerruf_stand() != widerruf
                if zugang is not None and not widerrufen:
                    # Gemeinsame Regel aller Einrichtungswege (einrichten.schreiben_ohne_widerruf).
                    if not einrichten.schreiben_ohne_widerruf(ablage, z.speicher, konfiguration.google_geheimnis(konto),
                                                              zugang.als_text(), widerruf):
                        widerrufen = True
                    elif z.speicher is not None:
                        z.speicher.google_verbindung_setzen(konto, zugang.verbindung)
                if widerrufen:
                    status, meldung = "fehler", "Inzwischen wurden alle Zugänge gelöscht. Anmeldung verworfen."
                # Kennung bleibt am Ergebnis: So erkennt ein Abschluss, ob das Ergebnis sein eigenes ist (Review PR #31).
                z.google_status[konto] = {"status": status, "meldung": meldung, "kennung": kennung}

        def fertigstellen(holen):
            ersatz = "Zugang konnte nicht gespeichert werden. Bitte erneut verbinden."
            try:
                try:
                    code = holen()
                    zugang = google_kalender.code_einloesen(client_id, client_secret, code, rueckleitung, pruefwert,
                                                            urls["token"])
                    google_kalender.zugriffstoken(zugang, urls["token"])
                    melden("verbunden", "Verbunden." if zugang.schreiben else "Verbunden (nur Leserechte).", zugang)
                except (google_kalender.KalenderFehler, geheim_modul.GeheimFehler) as f:
                    ersatz = f"{f} (Bitte erneut verbinden.)"
                    melden("fehler", str(f))  # kann selbst scheitern (Datenbank), dann greift der Ersatz unten
            except Exception:  # z. B. Datenbank nicht erreichbar: nie dauerhaft „Anmeldung läuft“ (Review PR #31)
                with z.google_sperre:  # ohne Datenbank melden, die könnte gerade die Ursache sein
                    if z.google_status.get(konto, {}).get("kennung") == kennung:
                        z.google_status[konto] = {"status": "fehler", "kennung": kennung, "meldung": ersatz}

        with z.google_sperre:
            z.google_ablauf_pruefen(konto)
            if z.google_status.get(konto, {}).get("status") == "wartet":
                return self._fehler(HTTPStatus.CONFLICT, "Für diesen Zugang wartet bereits eine Anmeldung bei Google.")
            pruefwert, herausforderung = google_kalender.pkce()
            if einfuegen:
                rueckleitung, abwarten = f"http://127.0.0.1:{einrichten.EINFUEGEN_PORT}/", None
            else:
                rueckleitung, abwarten = einrichten.rueckleitung_abwarten(state)
            adresse = google_kalender.anmeldeadresse(client_id, rueckleitung, state, herausforderung, urls["auth"])
            # Vollständig vorbereitet in einem Schritt: Link (bleibt abrufbar, solange die Anmeldung wartet) und, ohne Browser
            # am Server, der Abschluss, der auf die eingefügte Adresse wartet (_google_rueckleitung).
            z.google_status[konto] = {"status": "wartet", "meldung": (
                "Bei Google anmelden, dann die Adresse der Fehlerseite hier einfügen." if einfuegen
                else "Warte auf die Anmeldung bei Google …"), "kennung": kennung, "einfuegen": einfuegen,
                "bis": zeit.monotonic() + GOOGLE_EINFUEGEN_FRIST, "adresse": adresse}
            if einfuegen:
                z.google_status[konto]["abschluss"] = (state, fertigstellen)
        if not einfuegen:
            threading.Thread(target=fertigstellen, args=(abwarten,), daemon=True).start()
        return self._json(HTTPStatus.OK, {"adresse": adresse, "einfuegen": einfuegen})

    def _google_rueckleitung(self):
        """Abschluss der Google-Anmeldung ohne Browser am Server: Adresse der Fehlerseite (http://127.0.0.1:8799/?code=…)
        prüfen und den Code einlösen. Eine falsche Adresse lässt die Anmeldung weiter warten; jeder Code wird höchstens
        einmal eingelöst."""
        ablage = self._ablage()
        if ablage is None:
            return None
        z = self.zustand
        try:
            eingabe = self._koerper()
            konto = eingabe.get("konto", "standard") if isinstance(eingabe, dict) else None
            text = eingabe.get("adresse") if isinstance(eingabe, dict) else None
            if not isinstance(konto, str) or not konfiguration._KONTO.match(konto):
                raise ValueError("Ungültiger Google-Zugang.")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Bitte die ganze Adresse aus der Adresszeile einfügen.")
        except ValueError as f:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(f))
        with z.google_sperre:
            z.google_ablauf_pruefen(konto)
            eintrag = z.google_status.get(konto, {})
            if eintrag.get("status") != "wartet" or "abschluss" not in eintrag:
                return self._fehler(HTTPStatus.CONFLICT, eintrag.get("meldung") if eintrag.get("status") == "fehler"
                                    else "Für diesen Zugang wartet keine Anmeldung. Bitte erneut verbinden.")
            state, fertigstellen = eintrag["abschluss"]
            kennung = eintrag.get("kennung")
            try:
                code = einrichten.code_aus_adresse(text, state)
            except einrichten.AdresseFalsch as f:
                # weiter warten: die richtige Adresse einfügen
                return self._json(HTTPStatus.BAD_REQUEST, {"fehler": str(f), "weiter_warten": True})
            except google_kalender.KalenderFehler as f:  # bei Google abgelehnt: diese Anmeldung ist beendet
                z.google_status[konto] = {"status": "fehler", "meldung": str(f)}
                return self._fehler(HTTPStatus.BAD_REQUEST, str(f))
            del eintrag["abschluss"]  # gleichzeitiges zweites Einfügen löst nichts mehr ein
            eintrag["meldung"] = "Anmeldung wird abgeschlossen …"
        fertigstellen(lambda: code)
        with z.google_sperre:
            ergebnis = z.google_status.get(konto, {})
            if ergebnis.get("kennung") != kennung:  # inzwischen getrennt oder neu verbunden: nicht das eigene Ergebnis
                ergebnis = {}
            antwort = {"status": ergebnis.get("status") or "fehler",
                       "meldung": ergebnis.get("meldung") or "Diese Anmeldung wurde inzwischen abgebrochen (getrennt oder neu "
                                  "verbunden, z. B. auf einem anderen Gerät). Der angezeigte Stand gehört zur aktuellen Verbindung."}
        if antwort["status"] != "verbunden":  # 409 statt 5xx: die Oberfläche hielte homebase sonst für gestört
            return self._fehler(HTTPStatus.CONFLICT, antwort["meldung"])
        return self._json(HTTPStatus.OK, antwort)

    def _google_kalenderliste(self, abfrage: dict):
        ablage = self._ablage()
        if ablage is None:
            return None
        konto = (abfrage.get("konto") or ["standard"])[0]
        if not konfiguration._KONTO.match(konto):
            return self._fehler(HTTPStatus.BAD_REQUEST, "Ungültiger Google-Zugang.")
        urls = self.zustand.google_urls
        try:
            zugang = google_kalender.Zugang.aus_text(ablage.lesen(konfiguration.google_geheimnis(konto)))
            # Wie beim Terminabruf: nur ein Zugang, der zur Verbindung in dieser Datenbank gehört. Der Anmeldespeicher
            # ist für alle Datenordner gemeinsam; sonst erschienen Kalender einer anderen Verbindung.
            verbindungen = self.zustand.speicher.google_verbindungen() if self.zustand.speicher is not None else {}
            if not zugang.verbindung or zugang.verbindung != verbindungen.get(konto):
                return self._fehler(HTTPStatus.CONFLICT, "Google-Zugang passt nicht zu dieser Datenbank. "
                                    "Bitte unter Profil → Quellen neu verbinden.")
            liste = google_kalender.kalenderliste(google_kalender.zugriffstoken(zugang, urls["token"]), urls["api"])
        except (google_kalender.KalenderFehler, geheim_modul.GeheimFehler) as f:
            return self._fehler(HTTPStatus.BAD_GATEWAY, str(f))
        return self._json(HTTPStatus.OK, {"konto": konto, "kalender": liste, "kennung": verbindungs_kennung(zugang.verbindung)})

    def _code_aendern(self, rolle: str, token: str):
        if rolle != ELTERN:
            return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen den Eltern-Code ändern.")
        try:
            eingabe = self._koerper()
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        if not isinstance(eingabe, dict) or set(eingabe) != {"aktuell", "neu"}:
            return self._fehler(HTTPStatus.BAD_REQUEST, "Bitte bisherigen und neuen Code angeben.")
        status, meldung = self.zustand.eltern_code_aendern(token, eingabe["aktuell"], eingabe["neu"], self._geraet())
        if status != HTTPStatus.OK:
            return self._fehler(status, meldung)
        return self._json(HTTPStatus.OK, {"ok": True, "meldung": meldung, **self.zustand.zugang_info(token)})

    def _anmelden(self):
        adresse = self._geraet()
        if self.zustand.gesperrt(adresse):
            return self._fehler(HTTPStatus.TOO_MANY_REQUESTS, "Zu viele Fehlversuche. Bitte in 10 Minuten erneut versuchen.")
        try:
            eingabe = self._koerper()
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler))
        code = eingabe.get("code") if isinstance(eingabe, dict) else None
        if not isinstance(code, str) or not 1 <= len(code) <= MAX_CODE_LAENGE:
            return self._fehler(HTTPStatus.BAD_REQUEST, "Bitte einen Zugangscode eingeben.")
        token = self.zustand.anmelden(code, adresse)
        if token is None:
            zeit.sleep(0.5)
            return self._fehler(HTTPStatus.UNAUTHORIZED, "Zugangscode stimmt nicht.")
        konto = self.zustand.konto(token)
        if konto is None:
            return self._fehler(HTTPStatus.UNAUTHORIZED, "Bitte erneut anmelden.")
        self.zustand.abmelden(self._token())
        rolle = self.zustand._rolle(konto)
        keks = f"{COOKIE}={token}; Path=/; Max-Age={SITZUNGSDAUER[rolle]}; HttpOnly; SameSite=Strict{self._keks_zusatz()}"
        return self._json(HTTPStatus.OK, self.zustand.sitzungsinfo(konto), {"Set-Cookie": keks})

    def _api_get(self, pfad: str, abfrage: dict):
        token = self._token()
        z = self.zustand
        konto = self._konto()
        if konto is None:
            return self._fehler(HTTPStatus.UNAUTHORIZED, "Bitte anmelden.")
        rolle = z._rolle(konto)
        try:
            if pfad == "/api/sitzung":
                return self._json(HTTPStatus.OK, {**z.sitzungsinfo(konto), "zugang": "access" if self.extern else "code"})
            if pfad == "/api/mitteilungen":
                return self._json(HTTPStatus.OK, mitteilungen_antwort(z, z.mitteilungen(konto)))
            if pfad == "/api/mitteilungen/ergebnis":
                ergebnis = z.mitteilung_ergebnis(konto, (abfrage.get("id") or [""])[0])
                return self._json(HTTPStatus.OK, ergebnis) if ergebnis else self._fehler(HTTPStatus.NOT_FOUND, "Diese Mitteilung gibt es nicht mehr.")
            if pfad == "/api/aenderungen":  # für jeden Zugang: allgemeine Texte ohne Familiendaten
                try:
                    return self._json(HTTPStatus.OK, {"tage": aenderungen.laden()})
                except OSError:
                    return self._fehler(HTTPStatus.SERVICE_UNAVAILABLE, "Die Änderungen sind gerade nicht lesbar.")
            if pfad == "/api/einstellungen":
                if rolle != ELTERN:
                    return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen Einstellungen sehen.")
                return self._json(HTTPStatus.OK, einstellungen_als_json(z.einstellungen))
            if pfad == "/api/essen/automatik":
                if rolle != ELTERN:
                    return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen Einstellungen sehen.")
                return self._json(HTTPStatus.OK, z.automatik_als_json())
            if pfad == "/api/arbeitskalender":
                return self._arbeitskalender(konto, speichern=False)
            if pfad == "/api/planung":
                return self._json(HTTPStatus.OK, planung_als_json(z, z.person(konto), rolle))
            if pfad == "/api/zugangscode":
                if self.extern:
                    return self._fehler(HTTPStatus.FORBIDDEN, CODE_NUR_INTERN)
                if rolle != ELTERN:
                    return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen den Eltern-Code ändern.")
                return self._json(HTTPStatus.OK, z.zugang_info(token))
            if pfad == "/api/familie":
                if rolle != ELTERN:
                    return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen Familie und Quellen sehen.")
                return self._familie_lesen()
            if pfad.startswith("/api/kinderfoto/"):
                return self._kinderfoto(pfad.removeprefix("/api/kinderfoto/"))
            if pfad == "/api/quellen/mensamax/abruf":
                return self._json(*self.zustand.mensamax_abruf_status())
            if pfad == "/api/quellen/google/kalender":
                if rolle != ELTERN:
                    return self._fehler(HTTPStatus.FORBIDDEN, "Nur Eltern dürfen Quellen einrichten.")
                return self._google_kalenderliste(abfrage)
            if pfad == "/api/essen/uebersicht":
                return self._essen_uebersicht(abfrage)
            if pfad == "/api/essen/status":
                if not z.echt or z.speicher is None:
                    return self._fehler(HTTPStatus.CONFLICT, NUR_ECHT)
                # Der Zugang geht mit: Die Seite merkt so einen Wechsel der Anmeldung in einem anderen Tab.
                return self._json(HTTPStatus.OK, {**z.essen_status(), "rolle": rolle, "person": z.person(konto)})
            if pfad == "/api/essen/bestellungen":  # laufende Aufträge mit Fortschritt, fertige ohne gezeigtes Ergebnis
                if not z.echt or z.speicher is None:
                    return self._fehler(HTTPStatus.CONFLICT, NUR_ECHT)
                return self._json(HTTPStatus.OK, z.bestellungen())
            if pfad == "/api/essen/auftrag":
                return self._auftrag_status(abfrage)
            if pfad == "/api/persoenliche-aenderungen":
                person = z.person(konto)
                if rolle != ELTERN or not person:
                    return self._fehler(HTTPStatus.FORBIDDEN, "Nur persönliche Zugänge dürfen eigene Änderungen sehen.")
                start = self._datum_param(abfrage)
                anzahl = int(abfrage.get("tage", ["5"])[0])
                if not 1 <= anzahl <= 42 or (LETZTES_DATUM - start).days < anzahl - 1:
                    raise ValueError("Für die Datumswahl sind 1 bis 42 Tage im erlaubten Zeitraum möglich.")
                return self._json(HTTPStatus.OK, ansicht.persoenliche_aenderungen(z.daten, start, anzahl, z.jetzt(), z.einstellungen, person))
            if pfad in ("/api/tag", "/api/woche"):
                tag = self._datum_param(abfrage)
                # Erst die laufenden Aufträge, dann den Datenstand lesen: Ist ein Auftrag schon fertig, ist auch der
                # Datenstand schon der neue. Ein Tag kann auch enden, während sein Auftrag weiterläuft: deshalb nachladen.
                in_arbeit = z.laufende_tage()
                wartend = z.wartende_tage()
                laufend = z.laufende_paare()
                unklar = z.unklare_paare()
                z.stand_nachladen()
                daten = z.daten
                erzeugen = ansicht.tagesansicht if pfad == "/api/tag" else ansicht.wochenansicht
                antwort = erzeugen(daten, tag, z.jetzt(), z.einstellungen, rolle, z.person(konto))
                if z.speicher is not None:
                    _kinderzeichen_ergaenzen(antwort, z.kinderzeichen())
                antwort["beispieldaten"] = not z.echt
                antwort["lesebetrieb"] = z.echt
                antwort["buchen"] = z.buchen
                # Automatisch bestellen wirkt (Datenstand-Menü nennt es neben den Buchungen von Hand)
                antwort["automatik"] = bool(z.echt and z.buchen and z.speicher is not None and z.automatik.ein)
                return self._json(HTTPStatus.OK, ansicht.essen_in_bearbeitung(antwort, laufend, unklar, in_arbeit, wartend))
        except ValueError as fehler:
            return self._fehler(HTTPStatus.BAD_REQUEST, str(fehler) or "Ungültige Anfrage.")
        return self._fehler(HTTPStatus.NOT_FOUND, "Nicht gefunden.")

    def _statisch(self, pfad: str):
        if pfad in ("/", ""):
            pfad = "/index.html"
        name = pfad.lstrip("/")
        datei = (STATIC / name).resolve()
        if STATIC.resolve() not in datei.parents or not datei.is_file() or datei.suffix not in STATIC_TYPEN:
            return self._fehler(HTTPStatus.NOT_FOUND, "Nicht gefunden.")
        inhalt = datei.read_bytes()
        version = oberflaeche_version()
        if datei.name == "index.html":  # die Startseite trägt ihre Version selbst: bleibt auch aus dem Zwischenspeicher richtig
            inhalt = inhalt.replace(b'name="homebase-version" content=""', f'name="homebase-version" content="{version}"'.encode(), 1)
        if self.extern and datei.name in ("index.html", "sw.js"):  # Oberfläche und Service Worker wissen: Fernzugang über Cloudflare
            inhalt = inhalt.replace(b'name="homebase-zugang" content="code"', b'name="homebase-zugang" content="access"', 1)
            inhalt = inhalt.replace(b'const ZUGANG = "code";', b'const ZUGANG = "access";', 1)
        self._kopfzeilen(HTTPStatus.OK, STATIC_TYPEN[datei.suffix], len(inhalt),
                        {"Cache-Control": "no-cache", "X-Homebase-Version": version})
        if self.command != "HEAD":
            self.wfile.write(inhalt)


class ExterneAnfrage(Anfrage):
    """Externer Eingang für den Fernzugang (ADR 0007). Hängt nur im Docker-Netz mit cloudflared. Jede Anfrage braucht einen gültigen
    Access-Nachweis; es gibt weder Code-Anmeldung noch Familienbildschirm, und kein Cookie von homebase zählt. Welcher Login gilt,
    entscheidet allein der Eingang, nie die angefragte Adresse (Host)."""

    extern = True

    def _zugelassen(self) -> bool:
        self._access_konto = None
        pruefer = self.zustand.access
        if pruefer is None:  # nie ohne Prüfer offen
            self._abgelehnt(HTTPStatus.SERVICE_UNAVAILABLE, "Der Fernzugang ist nicht eingerichtet.")
            return False
        app = self.zustand.access_app
        pfad = urlsplit(self.path).path
        if app is not None and (pfad == APP_PFAD or pfad.startswith(APP_PFAD + "/")):
            # Bereich der Android-App: eigene Access-Anwendung mit eigener Kennung. Hier zählt nur deren Nachweis, und er öffnet
            # umgekehrt nichts außerhalb dieses Bereichs (dort prüft der Prüfer der Web-App dessen Kennung).
            self._app_anfrage(app, pfad)
            return False
        person = self._nachweis_pruefen(pruefer)
        if person is None:
            return False
        self._access_konto = PERSONEN_ZUGANG + person[0]
        return True

    def _nachweis_pruefen(self, pruefer) -> tuple[str, int, int] | None:
        """Person, Ausstellung und Ablauf aus dem Nachweis. Ohne gültigen Nachweis eines Elternteils: Antwort senden und None."""
        from . import access as access_modul  # nur geladen, wenn der Fernzugang eingeschaltet ist
        try:
            ergebnis = pruefer.pruefen_mit_zeiten(self.headers.get(access_modul.KOPF))
        except access_modul.NichtPruefbar:
            self._abgelehnt(HTTPStatus.SERVICE_UNAVAILABLE, "Die Anmeldung kann gerade nicht geprüft werden. Bitte später erneut versuchen.")
            return None
        except access_modul.Abgelehnt:
            self._abgelehnt(HTTPStatus.UNAUTHORIZED, "Anmeldung abgelaufen oder nicht freigegeben. Bitte neu anmelden.", access=True)
            return None
        eintrag = self.zustand.daten["personen"].get(ergebnis[0])
        if eintrag is None or eintrag.get("art") != "elternteil":  # zusätzlich zur Prüfung beim Start und beim Speichern
            self._abgelehnt(HTTPStatus.UNAUTHORIZED, "Diese Anmeldung gehört zu keinem Elternteil. Bitte neu anmelden.", access=True)
            return None
        return ergebnis

    def _app_anfrage(self, pruefer, pfad: str) -> None:
        """Versuch der App-Anmeldung (ADR 0009, Schritt 1): meldet nur, wer angemeldet ist und wie lange der Nachweis gilt."""
        ergebnis = self._nachweis_pruefen(pruefer)
        if ergebnis is None:
            return None
        if self.command not in ("GET", "HEAD"):
            return self._fehler(HTTPStatus.METHOD_NOT_ALLOWED, "Hier wird nur gelesen.", {"Allow": "GET, HEAD"})
        if pfad != APP_PFAD + "/versuch":
            return self._fehler(HTTPStatus.NOT_FOUND, "Unbekannte Adresse.")
        person, ausgestellt, ablauf = ergebnis
        return self._json(HTTPStatus.OK, {"person": person, "ausgestellt": ausgestellt, "gueltig_bis": ablauf,
                                          "server_zeit": int(zeit.time()), "daten": "erfunden"})

    def _abgelehnt(self, status: int, meldung: str, access: bool = False):
        if urlsplit(self.path).path.startswith("/api/"):
            inhalt = {"fehler": meldung, **({"access": "abgelehnt"} if access else {})}
            return self._json(status, inhalt)
        # Seiten (Startseite, Dateien): kurzer Text statt der App, ohne Daten
        roh = (f'<!doctype html><html lang="de"><meta charset="utf-8"><title>homebase</title>'
               f'<p>{meldung}</p><p><a href="/">Neu anmelden</a></p></html>').encode("utf-8")
        self._kopfzeilen(status, "text/html; charset=utf-8", len(roh), {"Cache-Control": "no-store"})
        if self.command != "HEAD":
            self.wfile.write(roh)
        return None

    def do_GET(self):  # noqa: N802 - HEAD läuft über do_GET
        if self._zugelassen():
            super().do_GET()

    def do_POST(self):  # noqa: N802
        if self._zugelassen():
            super().do_POST()

    def do_PUT(self):  # noqa: N802
        if self._zugelassen():
            super().do_PUT()

    def do_DELETE(self):  # noqa: N802
        if self._zugelassen():
            super().do_DELETE()


class Webserver(ThreadingHTTPServer):
    """Belegt den Port allein. Unter Windows würde SO_REUSEADDR einen zweiten homebase-Server
    (etwa einen alten Stand) still auf demselben Port zulassen; Anfragen landen dann zufällig dort."""

    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def erzeugen(zustand: Zustand, host: str = "127.0.0.1", port: int = 8080, protokoll: bool = True,
             extern: bool = False) -> ThreadingHTTPServer:
    """Webserver für einen Eingang. extern=True: Fernzugang, nur mit Access-Nachweis (ExterneAnfrage)."""
    if extern and zustand.access is None:
        raise ValueError("Der externe Eingang braucht den Access-Prüfer (HOMEBASE_ACCESS=ein)")
    basis = ExterneAnfrage if extern else Anfrage
    handler = type("HomebaseAnfrage", (basis,), {"zustand": zustand, "protokoll": protokoll})
    server = Webserver((host, port), handler)
    server.daemon_threads = True
    return server


def main() -> int:
    echt = os.environ.get("HOMEBASE_QUELLEN", "beispiel") == "echt"
    try:
        basis_roh = daten_modul.roh_laden(os.environ.get("HOMEBASE_DATEN", daten_modul.STANDARD_DATEI))
        if echt:  # geprüft wird mit den gespeicherten Abrufen (Speicher im Lesebetrieb)
            konfiguration.lesen(basis_roh)
            daten = None
        else:
            daten = daten_modul.pruefen(basis_roh)
    except daten_modul.DatenFehler as fehler:
        print(f"homebase startet nicht: {fehler}", file=sys.stderr)
        return 2

    if os.environ.get("HOMEBASE_QUELLEN", "beispiel") not in ("beispiel", "echt"):
        print("homebase startet nicht: HOMEBASE_QUELLEN muss 'beispiel' oder 'echt' sein.", file=sys.stderr)
        return 2
    if echt and Path(os.environ.get("HOMEBASE_DATEN", daten_modul.STANDARD_DATEI)).resolve() == daten_modul.STANDARD_DATEI.resolve():
        print("homebase startet nicht: Für echte Quellen HOMEBASE_DATEN auf die eigene Familiendatei setzen "
              "(außerhalb des Repos).", file=sys.stderr)
        return 2

    jetzt_fest = None
    if echt:
        pass  # echte Uhrzeit, keine Demo-Zeit
    elif os.environ.get("HOMEBASE_JETZT"):
        jetzt_fest = regeln.lokal(datetime.fromisoformat(os.environ["HOMEBASE_JETZT"]))
    elif daten["demo_jetzt"] and os.environ.get("HOMEBASE_ECHTZEIT") != "1":
        jetzt_fest = daten["demo_jetzt"]

    host = os.environ.get("HOMEBASE_HOST", "127.0.0.1")
    try:
        server_betrieb = geheim_modul.server_betrieb()
    except geheim_modul.GeheimFehler as fehler:
        print(f"homebase startet nicht: {fehler}", file=sys.stderr)
        return 2
    buchen_wert = os.environ.get("HOMEBASE_BUCHEN", "").strip().lower()
    if buchen_wert not in ("", "aus", "ein"):
        print("homebase startet nicht: HOMEBASE_BUCHEN muss 'ein' oder 'aus' sein (ohne Angabe: aus).", file=sys.stderr)
        return 2
    if buchen_wert == "ein" and not echt:
        print("homebase startet nicht: HOMEBASE_BUCHEN=ein gilt nur zusammen mit HOMEBASE_QUELLEN=echt. In den Beispieldaten "
              "bestellt homebase im Simulator.", file=sys.stderr)
        return 2
    port = int(os.environ.get("HOMEBASE_PORT", "8080"))
    try:
        proxys = proxys_lesen(os.environ.get("HOMEBASE_PROXY", ""))
        pruefer, access_host, access_port = access_einrichten(echt, host, port, server_betrieb)
        pruefer_app = access_app_einrichten(echt, pruefer)
        im_netz = lesebetrieb_im_netz_pruefen(echt, [host] + ([access_host] if pruefer is not None else []), proxys,
                                              server_betrieb)
    except ValueError as fehler:
        print(f"homebase startet nicht: {fehler}", file=sys.stderr)
        return 2
    codes = {FAMILIE: os.environ.get("HOMEBASE_CODE_FAMILIE", "").strip()}
    if alter_code := os.environ.get("HOMEBASE_CODE_ELTERN", "").strip():
        codes[ELTERN] = alter_code
    try:
        personen_roh = os.environ.get("HOMEBASE_CODE_PERSONEN")
        personen_codes = None
        if personen_roh:
            try:
                personen_codes = json.loads(personen_roh)
                if not isinstance(personen_codes, dict):
                    raise ValueError
            except ValueError:
                raise zugang.ZugangFehler("HOMEBASE_CODE_PERSONEN muss ein JSON-Objekt mit persönlichen Codes sein") from None
        zustand = Zustand(daten, codes, jetzt_fest, os.environ.get("HOMEBASE_DATENORDNER") or None,
                         basis_roh=basis_roh, echt=echt, personen_codes=personen_codes,
                         buchen=buchen_wert == "ein", access=pruefer, access_app=pruefer_app, proxys=proxys,
                         server_betrieb=server_betrieb)
    except (zugang.ZugangFehler, daten_modul.DatenFehler, sqlite3.Error) as fehler:
        print(f"homebase startet nicht: {fehler}", file=sys.stderr)
        return 2
    except ValueError as fehler:
        print(f"homebase startet nicht: {fehler}. Bitte HOMEBASE_CODE_ELTERN und HOMEBASE_CODE_FAMILIE setzen.", file=sys.stderr)
        return 2
    if im_netz and ELTERN in zustand.pruefer:
        # Echte Daten im Heimnetz nur mit persönlichen Zugängen: Der gemeinsame Eltern-Code ließe sich keiner Person zuordnen.
        print("homebase startet nicht: Echte Daten im Netz gibt es nur mit persönlichen Elternzugängen, nicht mit dem "
              "gemeinsamen Eltern-Code. Für den ersten Start HOMEBASE_CODE_PERSONEN setzen (docs/server-betrieb.md).", file=sys.stderr)
        return 2

    server = extern = None
    try:
        server = erzeugen(zustand, host, port)
        if pruefer is not None:
            extern = erzeugen(zustand, access_host, access_port, extern=True)
    except OSError as fehler:
        if server is not None:  # der interne Eingang steht, der externe nicht: Port und Adresse des externen melden
            server.server_close()
            port, host = access_port, access_host
        # 10048/10013: Windows meldet einen belegten (bzw. exklusiv belegten) Port so.
        if fehler.errno == errno.EADDRINUSE or getattr(fehler, "winerror", None) in (10048, 10013):
            print(f"homebase startet nicht: Port {port} ist schon belegt, vermutlich läuft homebase bereits. "
                  "Das andere Fenster mit Strg+C beenden oder HOMEBASE_PORT ändern.", file=sys.stderr)
        else:
            print(f"homebase startet nicht: Adresse {host}:{port} ist nicht nutzbar ({fehler.strerror or fehler}). "
                  "HOMEBASE_HOST prüfen.", file=sys.stderr)
        return 2
    # Erst wenn der Server steht: Startet homebase nicht (z. B. Port belegt, weil schon eine Instanz läuft), klärt diese
    # Instanz auch keine Buchungen im selben Datenordner.
    zustand.hintergrund_starten()  # offene Buchungen nach einem Neustart sofort und danach regelmäßig klären (nur Lesebetrieb)
    print(f"homebase läuft auf http://{'localhost' if host in ('0.0.0.0', '127.0.0.1') else host}:{port}", flush=True)
    if echt:
        print("Lesebetrieb mit echten Quellen: Stände kommen aus 'python -m homebase.abruf' "
              f"({'Dienst homebase.zeitplan' if server_betrieb else 'geplante Aufgabe'}).", flush=True)
        if buchen_wert == "ein":
            print("ACHTUNG: Buchen ist eingeschaltet. homebase bestellt und bestellt ab bei echtem MensaMax und bucht echtes Geld. "
                  "Der Prototyp Familienmensa soll nicht für dieselben Tage buchen.", flush=True)
    if extern is not None:
        threading.Thread(target=extern.serve_forever, daemon=True, name="homebase-fernzugang").start()
        print(f"Fernzugang (nur mit Cloudflare-Access-Nachweis) auf Port {access_port}.", flush=True)
        if pruefer_app is not None:
            print(f"Versuch der App-Anmeldung unter {APP_PFAD}/versuch, nur mit erfundenen Daten.", flush=True)
    if jetzt_fest:
        print(f"Beispieldaten mit fester Uhrzeit: {jetzt_fest.isoformat(timespec='minutes')}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if extern is not None:
            extern.shutdown()
            extern.server_close()
    return 0


def proxys_lesen(wert: str) -> tuple:
    """HOMEBASE_PROXY: durch Komma getrennte Adressen oder Netze der vertrauenswürdigen Proxys (Traefik) am internen Eingang."""
    netze = []
    for teil in (t.strip() for t in wert.split(",")):
        if not teil:
            continue
        try:
            netz = ipaddress.ip_network(teil, strict=False)
        except ValueError:
            raise ValueError(f"HOMEBASE_PROXY: '{teil}' ist keine Adresse und kein Netz") from None
        if netz.num_addresses > 65536:
            raise ValueError(f"HOMEBASE_PROXY: '{teil}' ist zu groß; bitte nur das Netz des Proxys eintragen")
        netze.append(netz)
    return tuple(netze)


def lesebetrieb_im_netz_pruefen(echt: bool, hosts: list[str], proxys, server_betrieb: bool) -> bool:
    """Startregel für echte Daten (ADR 0007, Schritt 6). Auf dem Windows-PC nur lokal. Auf einer anderen Adresse nur auf dem
    Home-Lab-Server (HOMEBASE_SERVER=ein) hinter Traefik (HOMEBASE_PROXY) und mit Zugangsdaten auf eigenem Datenträger.
    Persönliche Codes prüft main() nach dem Laden der Zugänge. Gibt True zurück, wenn echte Daten im Netz erreichbar sind;
    ValueError mit verständlicher Meldung, wenn etwas fehlt."""
    fremd = [h for h in hosts if h not in LOKALE_ADRESSEN]
    if not echt:
        return False
    if not fremd:
        if server_betrieb:  # Serverbetrieb prüft den Datenträger unabhängig von der Adresse (ADR 0007, Codex-Review PR #18)
            geheimablage_pruefen()
        return False
    if not server_betrieb:
        raise ValueError(f"Im Lesebetrieb mit echten Daten ist auf diesem Rechner nur eine lokale Adresse erlaubt "
                         f"({', '.join(LOKALE_ADRESSEN)}), nicht {fremd[0]}. Auf dem Home-Lab-Server HOMEBASE_SERVER=ein "
                         "setzen (docs/server-betrieb.md).")
    if not proxys:
        raise ValueError("Echte Daten im Netz nur hinter dem Reverse Proxy: HOMEBASE_PROXY auf das Netz von Traefik setzen.")
    geheimablage_pruefen()
    return True


def geheimablage_pruefen() -> None:
    try:
        geheim_modul.standard()  # eigener Datenträger für Zugangsdaten (prüft Einhängepunkt, Gerät und Zugriff)
    except geheim_modul.GeheimFehler as fehler:
        raise ValueError(str(fehler)) from None


def access_einrichten(echt: bool, host: str, port: int, server_betrieb: bool = False):
    """Liest den Schalter für den Fernzugang (HOMEBASE_ACCESS, standardmäßig aus). Gibt (Prüfer, Adresse, Port) des externen
    Eingangs zurück oder (None, None, None)."""
    wert = os.environ.get("HOMEBASE_ACCESS", "").strip().lower()
    if wert not in ("", "aus", "ein"):
        raise ValueError("HOMEBASE_ACCESS muss 'ein' oder 'aus' sein (ohne Angabe: aus).")
    if wert != "ein":
        return None, None, None
    if echt and not server_betrieb:
        # Echte Daten am Fernzugang nur auf dem Home-Lab-Server (dort gelten zusätzlich die Bedingungen der Startregel).
        raise ValueError("Der Fernzugang (HOMEBASE_ACCESS=ein) mit HOMEBASE_QUELLEN=echt gibt es nur auf dem Home-Lab-Server "
                         "(HOMEBASE_SERVER=ein).")
    try:
        from . import access as access_modul
    except ImportError:
        raise ValueError("Für den Fernzugang fehlen PyJWT und cryptography: python -m pip install -r requirements.txt") from None
    try:
        personen = json.loads(os.environ.get("HOMEBASE_ACCESS_PERSONEN", "") or "null")
    except ValueError:
        raise ValueError("HOMEBASE_ACCESS_PERSONEN muss ein JSON-Objekt sein, z. B. {\"mama@example.org\": \"mama\"}") from None
    pruefer = access_modul.Pruefer(os.environ.get("HOMEBASE_ACCESS_TEAM", "").strip(), os.environ.get("HOMEBASE_ACCESS_AUD", "").strip(),
                                   personen)
    try:
        access_port = int(os.environ.get("HOMEBASE_ACCESS_PORT", "8081"))
    except ValueError:
        raise ValueError("HOMEBASE_ACCESS_PORT muss eine Zahl sein.") from None
    if not 1 <= access_port <= 65535 or access_port == port:
        raise ValueError("HOMEBASE_ACCESS_PORT muss ein eigener Port sein (nicht HOMEBASE_PORT).")
    return pruefer, os.environ.get("HOMEBASE_ACCESS_HOST", "").strip() or host, access_port


def access_app_einrichten(echt: bool, pruefer):
    """Prüfer für die Access-Anwendung der Android-App (HOMEBASE_ACCESS_APP_AUD, ohne Angabe: aus). Gleiche Teamadresse und
    gleiche Personen wie beim Fernzugang, aber eigene Kennung. Vorerst nur für den Versuch mit erfundenen Daten (ADR 0009)."""
    aud = os.environ.get("HOMEBASE_ACCESS_APP_AUD", "").strip()
    if not aud:
        return None
    if pruefer is None:
        raise ValueError("HOMEBASE_ACCESS_APP_AUD gilt nur zusammen mit HOMEBASE_ACCESS=ein.")
    if echt:
        raise ValueError("HOMEBASE_ACCESS_APP_AUD gibt es vorerst nur mit Beispieldaten, nicht mit HOMEBASE_QUELLEN=echt.")
    from . import access as access_modul
    try:
        app = access_modul.Pruefer(pruefer.aussteller.removeprefix("https://"), aud, pruefer.zuordnung)
    except ValueError:
        raise ValueError("HOMEBASE_ACCESS_APP_AUD muss die Anwendungskennung (AUD-Tag) der Access-Anwendung für die App sein") from None
    if app.aud == pruefer.aud:
        raise ValueError("HOMEBASE_ACCESS_APP_AUD muss eine andere Kennung sein als HOMEBASE_ACCESS_AUD.")
    return app
