# Gegenstück: homebase homebase/bestandsvergleich.py @ 1a04807a7652f0ef2d266e8027fb470547269560
# Neu für LunchLoop (Etappe 3); homebase hat die Datei übernommen (Stand 409585d). Unterschied: nur Wortwahl.
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/bestandsvergleich.py), unverändert.
"""Bestandsvergleich: Jeder Abruf wird mit dem letzten verglichen.

Gemeldet wird, wenn ein bestelltes Essen nicht mehr bestellt ist (ohne eigene Abbestellung dazwischen), eine ganze Woche
„Keine Ausgabe“ zeigt oder sich ein Preis ändert. Wo ein Stand unbekannt ist, gibt es keinen Vergleich (kein falscher Alarm
und kein falsches „alles gut“)."""

from __future__ import annotations

from datetime import date

from . import regeln

NICHT_MEHR_BESTELLT = "nicht_mehr_bestellt"
KEINE_AUSGABE_WOCHE = "keine_ausgabe_woche"
PREIS = "preis"


def _euro(cent: int) -> str:
    return f"{cent // 100},{cent % 100:02d} €"


def _keine_ausgabe(tag: dict | None) -> bool:
    return bool(tag) and tag.get("status") == regeln.KEIN_ANGEBOT and str(tag.get("hinweis") or "").startswith("Keine Ausgabe")


def vergleichen(alt: dict[str, dict], neu: list[dict], eigene: set[str]) -> list[dict]:
    """alt: letzter gespeicherter Stand je Datum (Text JJJJ-MM-TT) mit status, preis_cent, hinweis; neu: Tage der gelesenen
    Woche (datum als date); eigene: Daten, an denen LunchLoop seit dem letzten Abruf selbst gesendet hat (kein Alarm).
    Rückgabe: Hinweise {"datum", "art", "text"}."""
    hinweise = []
    werktage_neu = [t for t in neu if t["datum"].weekday() < 5]
    for t in neu:
        tag = t["datum"].isoformat()
        a = alt.get(tag)
        if a is None or a.get("status") is None or t.get("status") is None:
            continue
        if a["status"] == regeln.BESTELLT and t["status"] != regeln.BESTELLT and tag not in eigene:
            hinweise.append({"datum": tag, "art": NICHT_MEHR_BESTELLT,
                             "text": f"Am {t['datum']:%d.%m.} war das Essen bestellt, MensaMax zeigt es jetzt nicht mehr als bestellt."})
        alt_preis, neu_preis = a.get("preis_cent"), t.get("preis_cent")
        if alt_preis is not None and neu_preis is not None and alt_preis != neu_preis and t["status"] != regeln.KEIN_ANGEBOT:
            hinweise.append({"datum": tag, "art": PREIS,
                             "text": f"Am {t['datum']:%d.%m.} hat sich der Preis geändert: {_euro(alt_preis)} → {_euro(neu_preis)}."})
    if len(werktage_neu) == 5 and all(_keine_ausgabe(t) for t in werktage_neu):
        vorher = [alt.get(t["datum"].isoformat()) for t in werktage_neu]
        bekannt = all(a is not None and a.get("status") is not None for a in vorher)  # unbekannter Vorbestand wird nicht verglichen
        if bekannt and not all(_keine_ausgabe(a) for a in vorher):
            erster: date = werktage_neu[0]["datum"]
            hinweise.append({"datum": erster.isoformat(), "art": KEINE_AUSGABE_WOCHE,
                             "text": f"MensaMax zeigt für die Woche ab {erster:%d.%m.} „Keine Ausgabe“."})
    return hinweise
