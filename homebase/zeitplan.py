"""Geplante Abrufe auf dem Home-Lab-Server (ersetzt die geplante Aufgabe von Windows; ADR 0007, Schritt 6).

    python -m homebase.zeitplan            Dienst starten
    python -m homebase.zeitplan --gesund   Prüfung für Docker (läuft der Dienst noch?)

Läuft dauerhaft als eigener Dienst neben der Web-App (gleiches Image, gleicher Datenordner, docs/server-betrieb.md):

- Google-Kalender alle 10 Minuten,
- MensaMax um 6 und 14 Uhr (Europe/Berlin), laufende und nächste Woche.

Jeder Lauf ist genau ``python -m homebase.abruf google`` bzw. ``… mensamax`` (dieselbe Sperre ``abruf.allein``, dieselben
Regeln für „Stand unbekannt“, dasselbe Protokoll). Läuft gerade ein anderer Abruf (z. B. „MensaMax abrufen“ in der App),
wird es eine Minute später erneut versucht. War der Dienst zur MensaMax-Zeit nicht aktiv (Neustart, Update), holt er den
Lauf nach, wenn seit dieser Zeit noch kein MensaMax-Abruf im Protokoll steht. Der Dienst bucht nie.
"""

from __future__ import annotations

import os
import sys
import threading
import time as time_
from datetime import datetime, time, timedelta
from pathlib import Path

from . import abruf, regeln

GOOGLE_ABSTAND = timedelta(minutes=10)
MENSAMAX_ZEITEN = (time(6, 0), time(14, 0))
WIEDERHOLEN = timedelta(minutes=1)  # wenn gerade ein anderer Abruf läuft
PULS = Path(os.environ.get("TMPDIR") or "/tmp") / "homebase-zeitplan-puls"  # Lebenszeichen für die Docker-Prüfung
PULS_GRENZE = 15 * 60  # Sekunden; ein MensaMax-Lauf kann einige Minuten dauern


def gesund(puls: Path = PULS, jetzt: float | None = None) -> bool:
    try:
        alter = (time_.time() if jetzt is None else jetzt) - puls.stat().st_mtime
    except OSError:
        return False
    return alter < PULS_GRENZE


def puls_setzen(puls: Path = PULS) -> None:
    try:
        puls.touch()
    except OSError:  # ohne beschreibbares /tmp meldet Docker den Dienst als ungesund; der Dienst selbst läuft weiter
        pass
BELEGT = abruf.BELEGT


def letzte_mensamax_zeit(jetzt: datetime) -> datetime:
    """Die zuletzt erreichte MensaMax-Zeit (Berliner Zeit) vor oder gleich jetzt."""
    lokal = regeln.lokal(jetzt)
    for tage in (0, 1):
        tag = lokal.date() - timedelta(days=tage)
        for uhrzeit in sorted(MENSAMAX_ZEITEN, reverse=True):
            zeitpunkt = datetime.combine(tag, uhrzeit, regeln.ZEITZONE)
            if zeitpunkt <= lokal:
                return zeitpunkt
    raise AssertionError("unerreichbar")


def naechste_mensamax_zeit(jetzt: datetime) -> datetime:
    lokal = regeln.lokal(jetzt)
    for tage in (0, 1):
        tag = lokal.date() + timedelta(days=tage)
        for uhrzeit in sorted(MENSAMAX_ZEITEN):
            zeitpunkt = datetime.combine(tag, uhrzeit, regeln.ZEITZONE)
            if zeitpunkt > lokal:
                return zeitpunkt
    raise AssertionError("unerreichbar")


def mensamax_nachholen(protokoll: list[dict], jetzt: datetime) -> bool:
    """True, wenn seit der letzten MensaMax-Zeit kein MensaMax-Abruf im Protokoll steht (z. B. Dienst war aus)."""
    grenze = letzte_mensamax_zeit(jetzt)
    for eintrag in protokoll:
        if eintrag.get("quelle") != "mensamax":
            continue
        try:
            zeit = datetime.fromisoformat(eintrag["zeit"])
        except (KeyError, TypeError, ValueError):
            continue
        if zeit.tzinfo is not None and zeit >= grenze:
            return False
    return True


def lauf(was: str) -> int:
    """Ein Abruf wie auf der Kommandozeile. Rückgabe wie abruf.main (BELEGT, wenn gerade ein anderer Abruf läuft)."""
    try:
        return abruf.main([was])
    except Exception as fehler:  # noqa: BLE001 - der Dienst läuft weiter; der Stand bleibt „unbekannt“, bis ein Lauf klappt
        print(f"Abruf {was} fehlgeschlagen: {type(fehler).__name__}", file=sys.stderr, flush=True)
        return 2


def protokoll_lesen() -> list[dict]:
    from . import speicher as speicher_modul
    try:
        roh, ordner = abruf.umgebung()
        return speicher_modul.Speicher(ordner, roh, echt=True).protokoll(200)
    except Exception:  # noqa: BLE001 - ohne lesbares Protokoll lieber einmal zu oft abrufen
        return []


class Plan:
    """Wann ist was fällig? Reine Rechnung, ohne Uhr und ohne Abruf (testbar)."""

    def __init__(self, jetzt: datetime, mensamax_sofort: bool):
        self.google = jetzt  # sofort nach dem Start
        self.mensamax = jetzt if mensamax_sofort else naechste_mensamax_zeit(jetzt)

    def faellig(self, jetzt: datetime) -> list[str]:
        return [was for was, zeit in (("google", self.google), ("mensamax", self.mensamax)) if zeit <= jetzt]

    def erledigt(self, was: str, jetzt: datetime, belegt: bool) -> None:
        if belegt:
            nachher = jetzt + WIEDERHOLEN
        elif was == "google":
            nachher = jetzt + GOOGLE_ABSTAND
        else:
            nachher = naechste_mensamax_zeit(jetzt)
        setattr(self, was, nachher)

    def warten_bis(self) -> datetime:
        return min(self.google, self.mensamax)


def main(argv: list[str] | None = None, uhr=lambda: datetime.now(regeln.ZEITZONE), ende: threading.Event | None = None,
         ausfuehren=lauf) -> int:
    if argv == ["--gesund"]:
        return 0 if gesund() else 1
    if argv:
        print(__doc__)
        return 2
    if os.environ.get("HOMEBASE_QUELLEN", "beispiel") != "echt":
        print("Zeitplan startet nicht: nur im Lesebetrieb mit echten Quellen (HOMEBASE_QUELLEN=echt).", file=sys.stderr, flush=True)
        return 2
    try:
        abruf.umgebung()
    except abruf.AbrufFehler as fehler:
        print(f"Zeitplan startet nicht: {fehler}", file=sys.stderr, flush=True)
        return 2
    ende = ende or threading.Event()
    jetzt = uhr()
    plan = Plan(jetzt, mensamax_nachholen(protokoll_lesen(), jetzt))
    print(f"Zeitplan läuft: Google alle 10 Minuten, MensaMax um 6 und 14 Uhr; nächster MensaMax-Abruf "
          f"{regeln.lokal(plan.mensamax):%d.%m. %H:%M} Uhr.", flush=True)
    while not ende.is_set():
        puls_setzen()
        jetzt = uhr()
        for was in plan.faellig(jetzt):
            print(f"{regeln.lokal(jetzt):%d.%m. %H:%M} Abruf {was} …", flush=True)
            ergebnis = ausfuehren(was)
            if ergebnis == BELEGT:
                print("Ein anderer Abruf läuft gerade; neuer Versuch in einer Minute.", flush=True)
            plan.erledigt(was, uhr(), ergebnis == BELEGT)
        warten = (plan.warten_bis() - uhr()).total_seconds()
        ende.wait(min(max(warten, 1.0), 60.0))  # höchstens eine Minute am Stück: Uhrsprünge (Sommerzeit) fängt das ab
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
