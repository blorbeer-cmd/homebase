# Herkunft: homebase homebase/regeln.py @ c6956083eb4034806f3462d0a48732bf44a184a1: ZEITZONE, WOCHENTAGE, BESTELLT, NICHT_BESTELLT, KEIN_ANGEBOT, UNBEKANNT, lokal, wochentag_kuerzel, ortszeit_gibt_es, frist_abgelaufen, tag_vergangen, frist, ist_veraltet, essen_eintrag
# Herkunft: homebase homebase/daten.py @ c6956083eb4034806f3462d0a48732bf44a184a1: MAX_PREIS_CENT
# Angepasst für LunchLoop: ABBESTELLT zählt als nicht bestellt (an homebase zurückmelden); nur Fristen, Zeitzone und Status. Wochenrhythmus, Ausnahmen, Kalender und Abholung entfallen;
# dafür eigene, kleine Einstellungen und essensstatus ohne Kita-Plan.
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/regeln.py), unverändert.
"""Fachliche Regeln von LunchLoop als reine Funktionen: Zeitzone, Fristen und Status des Essens.

Alle Zeitangaben gelten in Europe/Berlin. Grundsatz: Ein fehlender, fehlerhafter oder zu alter Stand ergibt
"Stand unbekannt", nie "nicht bestellt".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

ZEITZONE = ZoneInfo("Europe/Berlin")
WOCHENTAGE = ("mo", "di", "mi", "do", "fr", "sa", "so")

# Status des Essens laut Anbieter
BESTELLT = "bestellt"
NICHT_BESTELLT = "nicht_bestellt"
KEIN_ANGEBOT = "kein_angebot"
UNBEKANNT = "unbekannt"
ABBESTELLT = "abbestellt"  # nur im Simulator (mensamax_sim)

MAX_PREIS_CENT = 10_000  # 100 €: höhere Preise für ein Mittagessen gelten als Lesefehler


@dataclass(frozen=True)
class Einstellungen:
    """Grenzwerte der Familie. Fristen der Kita: "x Tage vorher bis HH:MM"; None = nicht hinterlegt (dann prüft MensaMax)."""

    mensamax_max_alter_stunden: int = 30
    bestellen_tage_vorher: int | None = None
    bestellen_bis: time | None = None
    abbestellen_tage_vorher: int | None = None
    abbestellen_bis: time | None = None


def lokal(wert: datetime) -> datetime:
    """Naive Zeitangaben gelten als Europe/Berlin; andere werden umgerechnet."""
    if wert.tzinfo is None:
        return wert.replace(tzinfo=ZEITZONE)
    return wert.astimezone(ZEITZONE)


def wochentag_kuerzel(tag: date) -> str:
    return WOCHENTAGE[tag.weekday()]


def ortszeit_gibt_es(tag: date, uhrzeit: time) -> bool:
    """Ob es diese Uhrzeit an diesem Tag in Europe/Berlin gibt (bei der Umstellung auf Sommerzeit fehlt eine Stunde)."""
    ortszeit = datetime.combine(tag, uhrzeit, tzinfo=ZEITZONE)
    return ortszeit.astimezone(timezone.utc).astimezone(ZEITZONE).replace(tzinfo=None) == ortszeit.replace(tzinfo=None)


def frist_abgelaufen(jetzt: datetime, grenze: datetime) -> bool:
    """Vergleich auf der durchgehenden Zeitachse (UTC). Bei gleicher Zone vergleicht Python sonst die Wanduhrzeit,
    und eine Frist in der doppelten Herbststunde würde nach Ablauf wieder öffnen. Eine mehrdeutige Fristuhrzeit gilt
    beim ersten Vorkommen."""
    return lokal(jetzt).astimezone(timezone.utc) > grenze.astimezone(timezone.utc)


def tag_vergangen(tag: date, jetzt: datetime) -> bool:
    """Ob ein Tag (Europe/Berlin) schon vorbei ist."""
    return tag < lokal(jetzt).date()


def frist(tag: date, tage_vorher: int | None, bis: time | None) -> datetime | None:
    """Zeitpunkt, bis zu dem für einen Tag bestellt oder abbestellt werden kann (Europe/Berlin).

    Fällt die Fristuhrzeit in die Stunde, die bei der Umstellung auf Sommerzeit ausfällt (z. B. 02:30), gilt die Frist
    bis zum Umstellen: 03:00 Uhr Sommerzeit. Angezeigt und geprüft wird derselbe Zeitpunkt; nie ein späterer.
    """
    if tage_vorher is None or bis is None:
        return None
    fristtag = tag - timedelta(days=tage_vorher)
    if not ortszeit_gibt_es(fristtag, bis):
        uhrzeit = datetime.combine(fristtag, bis)
        while not ortszeit_gibt_es(fristtag, uhrzeit.time()):  # erste Ortszeit nach der Lücke (höchstens 1 Stunde)
            uhrzeit += timedelta(minutes=1)
            if uhrzeit.date() != fristtag:
                raise ValueError("Fristuhrzeit nicht bestimmbar")
        bis = uhrzeit.time().replace(second=0, microsecond=0)
    return datetime.combine(fristtag, bis, tzinfo=ZEITZONE)


def ist_veraltet(abgerufen: datetime, jetzt: datetime, max_alter: timedelta) -> bool:
    """Zu alt ist ein Stand erst, wenn er älter als der Grenzwert ist. Zukunftswerte sind ungültig."""
    # In UTC rechnen: Gleiche Zone würde Python als Wanduhrzeit subtrahieren (Fehler bei Zeitumstellung).
    alter = lokal(jetzt).astimezone(timezone.utc) - lokal(abgerufen).astimezone(timezone.utc)
    return alter > max_alter or alter < timedelta(0)


def essen_eintrag(daten: dict, kind: str, tag: date) -> dict | None:
    for eintrag in daten["essen"]["eintraege"]:
        if eintrag["kind"] == kind and eintrag["datum"] == tag:
            return eintrag
    return None


def essensstatus(eintrag: dict | None, jetzt: datetime, einstellungen: Einstellungen) -> str:
    """Status des Essens eines Kindes an einem Tag: bestellt, nicht bestellt oder kein Angebot nur mit belastbarem Stand
    (erfolgreich gelesen und nicht zu alt), sonst "Stand unbekannt". Anders als in homebase ohne Kita-Plan."""
    if eintrag is None or eintrag.get("abruf_fehler") or "status" not in eintrag:
        return UNBEKANNT
    if ist_veraltet(eintrag["abgerufen"], jetzt, timedelta(hours=einstellungen.mensamax_max_alter_stunden)):
        return UNBEKANNT
    if eintrag["status"] == ABBESTELLT:  # bestätigte Abbestellung (nur Simulator): wieder bestellbar
        return NICHT_BESTELLT
    if eintrag["status"] in (BESTELLT, NICHT_BESTELLT, KEIN_ANGEBOT):
        return eintrag["status"]
    return UNBEKANNT
