"""Erfundene Testdaten für zwei Kinder, unabhängig von der Demo-Datei."""

import copy

from homebase import daten

GRUNDDATEN = {
    "personen": [
        {"id": "mama", "name": "Mama", "art": "elternteil"},
        {"id": "papa", "name": "Papa", "art": "elternteil"},
        {"id": "omi-opa", "name": "Omi + Opa", "art": "grosseltern"},
    ],
    "kinder": [
        {"id": "anna", "name": "Anna", "kuerzel": "A"},
        {"id": "ben", "name": "Ben", "kuerzel": "B"},
    ],
    "wochenrhythmus": [
        {
            "gueltig_ab": "2026-01-01",
            "kinder": {
                kind: {
                    **{
                        tag: {"kita": True, "bringen": "08:00", "bringt": "papa", "abholen": "15:00", "holt": "mama", "essen": True}
                        for tag in ("mo", "di", "mi", "do", "fr")
                    },
                    "sa": {"kita": False},
                    "so": {"kita": False},
                }
                for kind in ("anna", "ben")
            },
        }
    ],
    "schliesstage": [],
    "ausnahmen": [],
    "essen": {"quelle": "Test", "eintraege": [], "guthaben": []},
    "kalender": [],
    "termine": [],
}


def testdaten(**aenderungen) -> dict:
    """Gibt geprüfte Testdaten zurück; Schlüssel aus aenderungen ersetzen die Grunddaten."""
    roh = copy.deepcopy(GRUNDDATEN)
    roh.update(copy.deepcopy(aenderungen))
    return daten.pruefen(roh)


def roh_mit(**aenderungen) -> dict:
    roh = copy.deepcopy(GRUNDDATEN)
    roh.update(copy.deepcopy(aenderungen))
    return roh


def ansicht_oeffnen(seite, ziel: str) -> None:
    """Wechselt im angemeldeten Browser zur Adresse `ziel` (z. B. "#/tag/2026-12-03") und wartet, bis die App diese Ansicht
    gezeichnet hat (#inhalt[data-route]). Ohne das Warten tippt ein Test nach page.goto() mitunter noch in die alte
    Ansicht; deren Dialog schließt das folgende hashchange-Ereignis dann wieder (zufällige Fehler in der CI)."""
    seite.evaluate("""ziel => {
        if (location.hash === ziel) return;
        delete document.getElementById("inhalt").dataset.route;
        location.hash = ziel;
    }""", ziel)
    seite.locator(f'#inhalt[data-route="{ziel}"]').wait_for(state="attached")
