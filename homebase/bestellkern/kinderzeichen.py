"""Farbe und Foto eines Kindes (Entscheidung des Nutzers vom 23.12.2026): prüft, was die Oberfläche speichern will. Beides ist freiwillig.

Die Farbe ist ein Name aus FARBEN (die Werte stehen in static/bestellung/bestellung.css). Das Foto schneidet die Oberfläche im Browser auf ein
kleines Quadrat zu und sendet es als JPEG in einer data:-Adresse; das Original und seine Zusatzdaten (Ort, Gerät) verlassen das Gerät nie.
"""

from __future__ import annotations

import base64
import binascii

FARBEN = ("blau", "orange", "gruen", "pink", "tuerkis", "rot", "grau", "violett")  # Reihenfolge der Vorgabe ohne eigene Wahl
MAX_FOTO = 32 * 1024  # Bytes des JPEG; die Oberfläche bleibt mit 192 × 192 Punkten deutlich darunter
_ANFANG = "data:image/jpeg;base64,"


def farbe_pruefen(wert) -> str | None:
    """None oder leer: die Farbe nach der Reihenfolge der Kinder."""
    if wert is None or wert == "":
        return None
    if not isinstance(wert, str) or wert not in FARBEN:
        raise ValueError("Bitte eine der angebotenen Farben wählen.")
    return wert


def foto_pruefen(wert) -> str | None:
    """None oder leer: kein Foto. Sonst genau ein kleines JPEG; alles andere wird abgelehnt, nie umgewandelt."""
    if wert is None or wert == "":
        return None
    if not isinstance(wert, str) or not wert.startswith(_ANFANG):
        raise ValueError("Das Foto konnte nicht gelesen werden. Bitte ein anderes Bild wählen.")
    if len(wert) > len(_ANFANG) + 4 * ((MAX_FOTO + 2) // 3):
        raise ValueError("Das Foto ist zu groß. Bitte ein anderes Bild wählen.")
    try:
        inhalt = base64.b64decode(wert[len(_ANFANG):], validate=True)
    except (binascii.Error, ValueError):
        inhalt = b""
    if not (inhalt.startswith(b"\xff\xd8\xff") and inhalt.endswith(b"\xff\xd9")) or len(inhalt) > MAX_FOTO:
        raise ValueError("Das Foto konnte nicht gelesen werden. Bitte ein anderes Bild wählen.")
    return wert
