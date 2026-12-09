"""Zuordnung der echten Quellen aus der lokalen Familiendatei (HOMEBASE_DATEN, nie im Repo).

Zusätzliche, optionale Felder der Familiendatei:

- personen[].emails, kinder[].emails: E-Mail-Adressen, über die Gast-Einladungen einer Person oder
  einem Kind zugeordnet werden (Entscheidung E2).
- kalender[].google_id: Kennung des Google-Kalenders; kalender[].google_konto: Name des Google-Zugangs,
  über den gelesen wird (Standard "standard").
- kinder[].mensamax: {"projekt", "einrichtung", "benutzer"} des MensaMax-Kontos des Kindes. Das Kennwort
  liegt im Anmeldespeicher, nie in der Datei.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from ..daten import DatenFehler

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}$")
_KONTO = re.compile(r"^[a-z0-9-]{1,30}$")
_GOOGLE_ID = re.compile(r"^[A-Za-z0-9._@#-]{1,200}$")
_MENSAMAX_FELD = re.compile(r"^[^\s/\\]{1,80}$")
MAX_EMAILS = 5


@dataclass(frozen=True)
class GoogleKalender:
    id: str
    google_id: str
    konto: str
    person: str | None = None  # Person des Kalenders ("Gehört zu"), z. B. beim persönlichen Kalender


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


@dataclass(frozen=True)
class Quellen:
    kalender: tuple[GoogleKalender, ...]
    emails: dict  # E-Mail (klein) -> Person oder Kind
    mensamax: tuple[MensaMaxKonto, ...]

    @property
    def google_konten(self) -> list[str]:
        return sorted({k.konto for k in self.kalender})


def google_geheimnis(konto: str) -> str:
    return f"google/{konto}"


def lesen(roh: dict) -> Quellen:
    """Prüft die Zuordnung. Fehler nennen die Stelle, nie einen Wert aus der Datei."""
    emails: dict[str, str] = {}
    for liste, art in ((roh.get("personen", []), "Person"), (roh.get("kinder", []), "Kind")):
        for eintrag in liste:
            adressen = eintrag.get("emails", [])
            if not isinstance(adressen, list) or len(adressen) > MAX_EMAILS:
                raise DatenFehler(f"{art} {eintrag.get('id')}: 'emails' muss eine Liste mit höchstens {MAX_EMAILS} Adressen sein")
            for adresse in adressen:
                if not isinstance(adresse, str) or not _EMAIL.match(adresse.strip()):
                    raise DatenFehler(f"{art} {eintrag.get('id')}: ungültige E-Mail-Adresse")
                schluessel = adresse.strip().casefold()
                if schluessel in emails:
                    raise DatenFehler(f"{art} {eintrag.get('id')}: E-Mail-Adresse ist schon einer anderen Person zugeordnet")
                emails[schluessel] = eintrag["id"]

    kalender = []
    for k in roh.get("kalender", []):
        if "google_id" not in k:
            continue
        ort = f"Kalender {k.get('id')}"
        konto = k.get("google_konto", "standard")
        if not isinstance(k["google_id"], str) or not _GOOGLE_ID.match(k["google_id"]):
            raise DatenFehler(f"{ort}: 'google_id' ungültig")
        if not isinstance(konto, str) or not _KONTO.match(konto):
            raise DatenFehler(f"{ort}: 'google_konto' nur aus a-z, 0-9 und Bindestrich")
        person = k.get("person") if isinstance(k.get("person"), str) else None
        kalender.append(GoogleKalender(k["id"], k["google_id"], konto, person))

    konten = []
    for kind in roh.get("kinder", []):
        mm = kind.get("mensamax")
        if mm is None or kind.get("essen") is False:
            continue  # Kinder ohne Essen über MensaMax werden nie abgerufen oder gebucht
        ort = f"Kind {kind.get('id')}: MensaMax"
        if not isinstance(mm, dict) or set(mm) != {"projekt", "einrichtung", "benutzer"}:
            raise DatenFehler(f"{ort}: genau 'projekt', 'einrichtung' und 'benutzer' angeben")
        if not all(isinstance(v, str) and _MENSAMAX_FELD.match(v.strip()) for v in mm.values()):
            raise DatenFehler(f"{ort}: Angaben ungültig")
        konto = MensaMaxKonto(kind["id"], mm["projekt"].strip(), mm["einrichtung"].strip(), mm["benutzer"].strip())
        # Ein Konto gehört genau einem Kind: sonst erschiene sein Bestellstand bei beiden Kindern.
        if any(k.geheimnis == konto.geheimnis for k in konten):
            raise DatenFehler(f"{ort}: Dieses MensaMax-Konto ist schon einem anderen Kind zugeordnet")
        konten.append(konto)
    return Quellen(tuple(kalender), emails, tuple(konten))
