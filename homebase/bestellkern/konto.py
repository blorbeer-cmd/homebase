# Herkunft: homebase homebase/quellen/konfiguration.py @ c6956083eb4034806f3462d0a48732bf44a184a1: _MENSAMAX_FELD, MensaMaxKonto
# Angepasst für LunchLoop: nur das MensaMax-Konto; Prüfung der Angaben als eigene Funktion statt aus der Familiendatei;
# Meldung nennt das Kürzel wie die Oberfläche.
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/konto.py), unverändert.
"""MensaMax-Konto eines Kindes: Projekt, Einrichtung und Benutzer. Das Kennwort liegt nur im Windows-Anmeldespeicher."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_MENSAMAX_FELD = re.compile(r"^[^\s/\\]{1,80}$")
_KIND = re.compile(r"^[a-z0-9-]{1,30}$")


class KontoFehler(ValueError):
    """Angaben eines Kontos sind ungültig. Die Meldung nennt die Stelle, nie einen Wert."""


@dataclass(frozen=True)
class MensaMaxKonto:
    kind: str
    projekt: str
    einrichtung: str
    benutzer: str

    @property
    def geheimnis(self) -> str:
        """Name im Anmeldespeicher. Als Prüfsumme der Angaben immer ein gültiger Name, auch mit Umlauten, "+" oder ":"
        in den Angaben; Groß- und Kleinschreibung zählen nicht. Die Angaben selbst stehen so nicht im Namen."""
        angaben = "\n".join(t.strip().casefold() for t in (self.projekt, self.einrichtung, self.benutzer))
        return "mensamax/" + hashlib.sha256(angaben.encode("utf-8")).hexdigest()


def pruefen(kind: str, projekt, einrichtung, benutzer, andere: tuple[MensaMaxKonto, ...] = ()) -> MensaMaxKonto:
    """Prüft die Angaben nach Typ, Länge und erlaubten Zeichen (wie homebase). Ein Konto gehört genau einem Kind:
    sonst erschiene sein Bestellstand bei beiden Kindern."""
    if not isinstance(kind, str) or not _KIND.match(kind):
        raise KontoFehler("Kürzel des Kindes: nur Kleinbuchstaben a-z, Ziffern und Bindestrich, höchstens 30 Zeichen.")
    werte = (projekt, einrichtung, benutzer)
    for name, wert in zip(("Projekt", "Einrichtung", "Benutzer"), werte):
        if not isinstance(wert, str) or not _MENSAMAX_FELD.match(wert.strip()):
            raise KontoFehler(f"{name}: 1 bis 80 Zeichen ohne Leerzeichen und Schrägstrich.")
    konto = MensaMaxKonto(kind, *(w.strip() for w in werte))
    if any(k.geheimnis == konto.geheimnis and k.kind != kind for k in andere):
        raise KontoFehler("Dieses MensaMax-Konto ist schon einem anderen Kind zugeordnet.")
    return konto
