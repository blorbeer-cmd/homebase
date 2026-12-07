"""Geplante Abrufe auf dem Home-Lab-Server (ersetzt die geplante Aufgabe von Windows; ADR 0007, Schritt 6).

    python -m homebase.zeitplan            Dienst starten
    python -m homebase.zeitplan --gesund   Prüfung für Docker (läuft der Dienst noch?)

Läuft dauerhaft als eigener Dienst neben der Web-App (gleiches Image, gleicher Datenordner, docs/server-betrieb.md):

- Google-Kalender alle 10 Minuten,
- MensaMax um 6 und 14 Uhr (Europe/Berlin), laufende und nächste Woche.

Jeder Lauf ist genau ``python -m homebase.abruf google`` bzw. ``… mensamax`` (dieselbe Sperre ``abruf.allein``, dieselben
Regeln für „Stand unbekannt“, dasselbe Protokoll). Läuft gerade ein anderer Abruf (z. B. „MensaMax abrufen“ in der App),
wird es eine Minute später erneut versucht. War der Dienst zur MensaMax-Zeit nicht aktiv (Neustart, Update), holt er den
Lauf nach, wenn seit dieser Zeit kein vollständiger geplanter MensaMax-Lauf vermerkt ist (Datei ``zeitplan-mensamax`` im
Datenordner; ein einzelner Abruf aus der App für ein Kind oder eine Woche zählt nicht). Der Dienst bucht nie.
"""

from __future__ import annotations

import os
import sys
import threading
import time as time_
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from . import abruf, geheim as geheim_modul, regeln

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


MARKE = "zeitplan-mensamax"  # Zeitpunkt des letzten geplanten MensaMax-Laufs (im Datenordner, überlebt Neustarts)


def letzter_lauf(ordner: Path) -> datetime | None:
    try:
        zeit = datetime.fromisoformat((ordner / MARKE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return zeit if zeit.tzinfo is not None else None


def lauf_merken(ordner: Path, zeit: datetime) -> None:
    ziel = ordner / MARKE
    neu = ordner / (MARKE + ".neu")
    try:
        neu.write_text(zeit.isoformat(), encoding="utf-8")
        os.replace(neu, ziel)
    except OSError as fehler:  # dann wird nach einem Neustart einmal zu oft abgerufen, nie zu selten
        print(f"Zeitpunkt des MensaMax-Laufs nicht gespeichert: {type(fehler).__name__}", file=sys.stderr, flush=True)


def mensamax_nachholen(letzter: datetime | None, jetzt: datetime) -> bool:
    """True, wenn seit der letzten MensaMax-Zeit kein geplanter Lauf vermerkt ist (z. B. Dienst war aus).

    Bewusst nicht aus dem Abrufprotokoll abgeleitet: Dort steht je Kind und Woche ein Eintrag, auch von einzelnen Abrufen
    aus der App; ein solcher Eintrag sagt nicht, dass laufende und nächste Woche aller Kinder gelesen wurden."""
    return letzter is None or letzter < letzte_mensamax_zeit(jetzt)


def lauf(was: str) -> int:
    """Ein Abruf wie auf der Kommandozeile. Rückgabe wie abruf.main (BELEGT, wenn gerade ein anderer Abruf läuft)."""
    try:
        return abruf.main([was])
    except Exception as fehler:  # noqa: BLE001 - der Dienst läuft weiter; der Stand bleibt „unbekannt“, bis ein Lauf klappt
        print(f"Abruf {was} fehlgeschlagen: {type(fehler).__name__}", file=sys.stderr, flush=True)
        return 2


class Plan:
    """Wann ist was fällig? Reine Rechnung, ohne Uhr und ohne Abruf (testbar).

    Intern in UTC: Rechnen mit derselben ZoneInfo addiert Wandzeit, bei der Rückstellung auf Winterzeit lägen
    „10 Minuten später“ sonst 70 Minuten später (Codex-Review PR #18)."""

    def __init__(self, jetzt: datetime, mensamax_sofort: bool):
        jetzt = jetzt.astimezone(timezone.utc)
        self.google = jetzt  # sofort nach dem Start
        self.mensamax = jetzt if mensamax_sofort else naechste_mensamax_zeit(jetzt).astimezone(timezone.utc)

    def faellig(self, jetzt: datetime) -> list[str]:
        jetzt = jetzt.astimezone(timezone.utc)
        return [was for was, zeit in (("google", self.google), ("mensamax", self.mensamax)) if zeit <= jetzt]

    def erledigt(self, was: str, jetzt: datetime, belegt: bool) -> None:
        jetzt = jetzt.astimezone(timezone.utc)
        if belegt:
            nachher = jetzt + WIEDERHOLEN
        elif was == "google":
            nachher = jetzt + GOOGLE_ABSTAND
        else:
            nachher = naechste_mensamax_zeit(jetzt).astimezone(timezone.utc)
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
        _, ordner = abruf.umgebung()
        geheim_modul.standard()  # Server: Zugangsdaten-Datenträger eingehängt? Sonst nicht starten (Docker: nicht gesund)
    except (abruf.AbrufFehler, geheim_modul.GeheimFehler) as fehler:
        print(f"Zeitplan startet nicht: {fehler}", file=sys.stderr, flush=True)
        return 2
    ende = ende or threading.Event()
    jetzt = uhr()
    plan = Plan(jetzt, mensamax_nachholen(letzter_lauf(ordner), jetzt))
    print(f"Zeitplan läuft: Google alle 10 Minuten, MensaMax um 6 und 14 Uhr; nächster MensaMax-Abruf "
          f"{regeln.lokal(plan.mensamax):%d.%m. %H:%M} Uhr.", flush=True)
    while not ende.is_set():
        puls_setzen()
        jetzt = uhr()
        for was in plan.faellig(jetzt):
            start = uhr()  # je Abruf: ein vorheriger Abruf derselben Runde kann lange gedauert haben (Codex-Review PR #18)
            print(f"{regeln.lokal(start):%d.%m. %H:%M} Abruf {was} …", flush=True)
            ergebnis = ausfuehren(was)
            if ergebnis == BELEGT:
                print("Ein anderer Abruf läuft gerade; neuer Versuch in einer Minute.", flush=True)
            elif was == "mensamax" and ergebnis in (0, 1):
                # Gelesen (1: teils „Stand unbekannt“, mindestens eine Woche gelesen). Ein Lauf, der vor dem Lesen scheiterte
                # (2) oder keine Woche lesen konnte (4, z. B. Browser startet nicht), wird nicht vermerkt: Nach einem Neustart
                # holt der Dienst ihn nach.
                lauf_merken(ordner, start)
            # MensaMax: nächster Termin ab dem Start des Laufs, wie beim Neustart (Vermerk = Start). Ein Lauf von 13:57 bis
            # 14:02 lässt 14 Uhr so fällig, statt ihn bis zum nächsten Morgen zu überspringen (Codex-Review PR #18).
            plan.erledigt(was, start if was == "mensamax" and ergebnis != BELEGT else uhr(), ergebnis == BELEGT)
        warten = (plan.warten_bis() - uhr()).total_seconds()
        ende.wait(min(max(warten, 1.0), 60.0))  # höchstens eine Minute am Stück: Uhrsprünge (Sommerzeit) fängt das ab
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
