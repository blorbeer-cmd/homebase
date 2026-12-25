# Neu in Kern 1.16.0 (Wunsch des Nutzers vom 25.12.2026): weitere Bestellungen einreihen.
"""Warteschlange: Bestellungen von Hand laufen nacheinander, in der Reihenfolge der Bestätigung.

Eine bestätigte Bestellung, die auf eine andere warten muss, ist ab der Bestätigung ein laufender Auftrag (Kennung gesperrt, abbrechbar,
Tage in Arbeit). Gesendet wird erst, wenn sie an der Reihe ist, und erst nach denselben Prüfungen wie ohne Warten (Vorschau, Konto, Pause,
Frist). Fehlt der vorigen Bestellung (auch der Automatik) eine Bestätigung von MensaMax, hält die Reihe an, bis jemand sie fortsetzt. Die Reihe überdauert
keinen Neustart: Was dann noch wartete, wird nie nachgeholt, sondern als „nicht gesendet“ gemeldet (Bestellsteuerung.wartende_abschliessen).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

MAX_WARTEND = 3  # jede wartende Bestellung hält eine Anfrage offen; ein Browser hat ohne HTTPS nur sechs je Seite
VOLL = "Es warten schon drei Bestellungen. Es wurde nichts gesendet. Bitte warten, bis die nächste davon startet, oder eine abbrechen."
VOLL_ANGEHALTEN = "Es warten schon drei Bestellungen, und die Reihe ist angehalten. Es wurde nichts gesendet. Bitte unter „Essen“ fortsetzen oder eine abbrechen."
ANGEHALTEN = "Bei der vorigen Bestellung fehlt eine Bestätigung von MensaMax. Bitte dort prüfen, dann hier fortsetzen oder abbrechen."
NEUSTART = "{name} wurde neu gestartet, bevor diese Bestellung an der Reihe war. Es wurde nichts gesendet."


class WarteschlangeVoll(Exception):
    """str(…) ist die Meldung für den Nutzer (VOLL oder VOLL_ANGEHALTEN)."""


@dataclass(eq=False)
class Eintrag:
    id: str                       # Kennung, die die Oberfläche kennt (kombinierte Aktion: Gesamtkennung)
    kennungen: tuple[str, ...]    # Kennungen, unter denen gesendet wird
    kosten: dict[str, int] = field(default_factory=dict)  # bestätigte Kosten je Kind, soweit bekannt
    dran: bool = False            # an der Reihe: Prüfungen und Senden gehören diesem Auftrag
    gewartet: bool = False
    laeuft: bool = False          # der Browser ist belegt

    @property
    def wartet(self) -> bool:
        return self.gewartet and not self.laeuft


class Warteschlange:
    def __init__(self) -> None:
        self.bedingung = threading.Condition()  # schützt alles hier; darin darf _laufend_sperre genommen werden, nie umgekehrt
        self.eintraege: list[Eintrag] = []
        self.angehalten = False
        self.nachzumelden: list[list[str]] = []  # nach einem Neustart nicht gesendet und noch von niemandem gesehen: [Kennung, Teile …]

    def stand(self) -> tuple[list[Eintrag], bool]:
        with self.bedingung:
            return list(self.eintraege), self.angehalten

    def dran(self, kennung: str) -> Eintrag | None:
        """Der Eintrag an der Reihe, wenn die Kennung zu ihm gehört (Teil einer kombinierten Aktion)."""
        with self.bedingung:
            vorn = self.eintraege[0] if self.eintraege else None
            return vorn if vorn and vorn.dran and kennung in vorn.kennungen else None

    def fortsetzen(self, kennung: str) -> bool:
        with self.bedingung:
            if not self.angehalten or not any(e.id == kennung for e in self.eintraege):
                return False
            self.angehalten = False
            self.bedingung.notify_all()
        return True
