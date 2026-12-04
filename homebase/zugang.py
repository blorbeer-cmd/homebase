"""Zugangscodes prüfen und Eltern-Codes dauerhaft als Hash speichern.

Der eigene Eltern-Code lässt sich in der App ändern. Gespeichert wird nur ein Hash (PBKDF2-HMAC-SHA256,
zufälliges Salz, 600 000 Durchläufe nach OWASP Password Storage Cheat Sheet, Stand 11/2026) in
`<HOMEBASE_DATENORDNER>/zugang.json`, nie der Code selbst. Ohne Datenordner ist das Ändern
abgeschaltet. Eine beschädigte Datei verhindert den Start, statt still auf alte Codes
zurückzufallen.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import tempfile
from datetime import datetime
from pathlib import Path

VERFAHREN = "pbkdf2_sha256"
ITERATIONEN = 600_000
DATEI = "zugang.json"


class ZugangFehler(ValueError):
    """Die gespeicherte Zugangsdatei ist nicht lesbar oder hat einen unerwarteten Aufbau."""


def hash_erzeugen(code: str, iterationen: int = ITERATIONEN) -> dict:
    salz = secrets.token_bytes(16)
    wert = hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), salz, iterationen)
    return {"verfahren": VERFAHREN, "iterationen": iterationen, "salz": salz.hex(), "hash": wert.hex()}


class Pruefer:
    """Prüft einen eingegebenen Code gegen einen Klartext aus der Umgebung oder einen gespeicherten Hash."""

    def __init__(self, code: str | None = None, eintrag: dict | None = None):
        if (code is None) == (eintrag is None):
            raise ValueError("Pruefer braucht entweder einen Code oder einen Hash")
        self._code = code
        self._eintrag = eintrag

    @property
    def gespeichert(self) -> bool:
        return self._eintrag is not None

    def passt(self, code: str) -> bool:
        if self._code is not None:
            return hmac.compare_digest(code.encode("utf-8"), self._code.encode("utf-8"))
        e = self._eintrag
        wert = hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), bytes.fromhex(e["salz"]), e["iterationen"])
        return hmac.compare_digest(wert, bytes.fromhex(e["hash"]))


def _eintrag_pruefen(eintrag, ort: str) -> dict:
    try:
        if eintrag["verfahren"] != VERFAHREN:
            raise ValueError
        iterationen = eintrag["iterationen"]
        if not isinstance(iterationen, int) or isinstance(iterationen, bool) or not 1 <= iterationen <= 10_000_000:
            raise ValueError
        if len(bytes.fromhex(eintrag["salz"])) < 16 or len(bytes.fromhex(eintrag["hash"])) != 32:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ZugangFehler(f"{ort}: Eintrag unvollständig oder unbekanntes Verfahren") from None
    return {k: eintrag[k] for k in ("verfahren", "iterationen", "salz", "hash", "geaendert") if k in eintrag}


def laden(ordner: Path | str | None) -> dict:
    """Gespeicherte Hashes je Rolle; leer, wenn kein Ordner oder noch keine Datei existiert."""
    if not ordner:
        return {}
    pfad = Path(ordner) / DATEI
    try:
        roh = json.loads(pfad.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ZugangFehler(f"{pfad} ist nicht lesbar") from None
    if not isinstance(roh, dict):
        raise ZugangFehler(f"{pfad}: Objekt erwartet")
    return {rolle: _eintrag_pruefen(eintrag, f"{pfad} ({rolle})") for rolle, eintrag in roh.items()}


def speichern(ordner: Path | str, eintraege: dict, jetzt: datetime) -> None:
    """Schreibt die Hashes vollständig oder gar nicht (temporäre Datei, dann Umbenennen)."""
    ziel = Path(ordner)
    inhalt = {rolle: {**e, "geaendert": e.get("geaendert") or jetzt.isoformat(timespec="seconds")} for rolle, e in eintraege.items()}
    fd, tmp = tempfile.mkstemp(prefix=".zugang-", suffix=".tmp", dir=ziel)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as datei:
            json.dump(inhalt, datei, indent=2)
            datei.flush()
            os.fsync(datei.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass  # Unter Windows nicht überall möglich; der Ordner selbst ist geschützt.
        os.replace(tmp, ziel / DATEI)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
