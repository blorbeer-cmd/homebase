"""Verträge zwischen dem Bestellkern und der App, die ihn nutzt (docs/bestellkern-abgleich.md, Abschnitt 5.2).

Der Kern importiert nichts aus der App. Was er braucht, gibt die App als Objekt herein:

- `Speicher`: die Datenbank der App (jede App behält ihre eigene). Die Vertragstests (tests/kern/test_vertrag.py) prüfen, dass die
  Speicherklasse der App jede Methode mit denselben Parametern anbietet.
- `Anmeldespeicher`: liest ein MensaMax-Kennwort; Fehler der Ablage meldet er als `GeheimFehler` (oder einer Unterklasse).
- Angaben der App (Texte): `app.py`. Standardanbieter: `anbieter.py`.
"""

from __future__ import annotations

from datetime import datetime
from typing import ContextManager, Protocol


class GeheimFehler(RuntimeError):
    """Die Ablage für Zugangsdaten ist nicht nutzbar. Die Meldung enthält nie ein Kennwort."""


class Anmeldespeicher(Protocol):
    def lesen(self, name: str) -> str | None:
        """Kennwort zum Namen (MensaMaxKonto.geheimnis) oder None, wenn es fehlt."""


class Speicher(Protocol):
    """Was Lesen, Buchungsprotokoll, Seitencheck und Automatik vom Speicher der App brauchen."""

    def eine_transaktion(self) -> ContextManager:
        """Alles darin gemeinsam oder gar nicht; verschachtelt nutzbar."""

    def daten(self) -> dict:
        """Kinder (id, name, wochentage, menue …) und der zuletzt gelesene Bestellstand je Kind und Tag."""

    def anbieter_parameter(self) -> dict:
        """start_url und menue (Name oder Name je Kind) aus demselben Datenbankstand."""

    def mensamax_kennzeichen(self) -> dict[str, str]:
        """Kennzeichen der gelesenen Quelle je Kind (Konto und Zuordnung)."""

    def mensamax_stand(self) -> tuple[tuple, dict[str, str]]:
        """(Konten, Kennzeichen je Kind) aus demselben Datenbankstand."""

    def essen_speichern(self, kind: str, tage: list[dict], guthaben_cent: int | None, jetzt: datetime, konto: str) -> bool:
        """Gelesenen Stand eines Kindes speichern; False, wenn das Konto inzwischen anders zugeordnet ist."""

    def protokollieren(self, quelle: str, ziel: str, ok: bool, meldung: str | None, jetzt: datetime) -> None: ...

    def seitencheck_laden(self) -> dict | None: ...

    def seitencheck_setzen(self, text: str | None, jetzt: datetime) -> None: ...

    def frist_gemeldet(self, grund_anfang: str) -> frozenset[tuple[str, str]]: ...

    def buchung_planen(self, anfrage_id: str, aktion: str, zeilen: list[tuple], jetzt: datetime,
                       konten: dict[str, str] | None = None) -> str | None: ...

    def buchung_senden(self, anfrage_id: str, kind: str, datum: str, jetzt: datetime, preis_cent: int | None = ...,
                       preis_hinweis: str | None = None) -> None: ...  # preis_cent und preis_hinweis ab Kern 1.1.0 (Durchgang)

    def buchung_setzen(self, anfrage_id: str, kind: str, datum: str, zustand: str, grund: str | None, jetzt: datetime,
                       nur_aus: tuple[str, ...] = ..., manuell: bool = False) -> bool: ...

    def buchungen(self, anfrage_id: str | None = None, nur_offen: bool = False) -> list[dict]: ...

    def bestellanfrage_laden(self, anfrage_id: str) -> dict | None: ...

    def bestellanfrage_speichern(self, anfrage_id: str, ergebnis: dict, jetzt: datetime) -> None: ...

    def bestellanfrage_ersetzen(self, anfrage_id: str, ergebnis: dict, jetzt: datetime) -> None: ...

    def warteschlange_laden(self) -> list[list[str]]:
        """Zuletzt gesetzter Wert (ab Kern 1.16.0): Kennungen je Bestellung, die noch in der Warteschlange stand oder deren Meldung
        nach einem Neustart noch niemand gesehen hat; ohne Eintrag leer."""

    def warteschlange_setzen(self, kennungen: list[list[str]]) -> None: ...

    def aufraeumen(self, jetzt: datetime) -> int:
        """Löschfrist von einem Jahr; offene Aufträge bleiben immer."""


class SimSpeicher(Speicher, Protocol):
    """Zusätzlich für den Simulator (sim.py, nur Tests und Beispielbetrieb)."""

    def sim_buchen(self, kind: str, datum: str, anfrage_id: str, jetzt: datetime) -> None: ...

    def sim_abbestellen(self, kind: str, datum: str, jetzt: datetime) -> None: ...

    def sim_unklar(self, kind: str, datum: str, jetzt: datetime) -> None: ...
