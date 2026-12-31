"""„Changelog“ im Profil: liest die Einträge aus CHANGELOG.md, die mit der App ausgeliefert wird (Regel dafür: DEVELOPMENT_GUIDELINES.md, Abschnitt 6)."""

import re
from datetime import datetime
from pathlib import Path

DATEI = Path(__file__).parent.parent / "CHANGELOG.md"
MAX_TAGE = 30  # Tage mit Einträgen für alle; Tage nur mit Technischem zählen nicht, sonst verdrängten sie das Sichtbare
_PR = re.compile(r"\s*\(\[(#\d+)\]\([^)]*\)\)")
TECHNISCH = "### Technisch"


def lesen(text: str) -> list[dict]:
    """Je Überschrift „## TT.MM.JJJJ“ die Einträge für alle und die unter „### Technisch“ (diese mit PR-Nummer), in der Reihenfolge der Datei.
    Andere Abschnitte zählen nicht."""
    tage: list[dict] = []
    ziel: list[str] | None = None  # Liste, in die Einträge gerade gehören
    for zeile in text.splitlines():
        if zeile.strip() == TECHNISCH and ziel is not None:
            ziel = tage[-1]["technisch"]
        elif zeile.startswith("#"):
            try:
                datum = datetime.strptime(zeile.removeprefix("## ").strip(), "%d.%m.%Y").date()
            except ValueError:
                ziel = None
                continue
            tage.append({"datum": datum.isoformat(), "eintraege": [], "technisch": []})
            ziel = tage[-1]["eintraege"]
        elif ziel is not None and zeile.startswith("- "):
            ziel.append(zeile[2:].strip())
        elif ziel and zeile.strip():
            ziel[-1] += " " + zeile.strip()
    for tag in tage:
        tag["eintraege"] = [_PR.sub("", e).strip() for e in tag["eintraege"]]
        tag["technisch"] = [_PR.sub(r" (\1)", e).strip() for e in tag["technisch"]]
    tage = [t for t in tage if t["eintraege"] or t["technisch"]]
    sichtbar = [i for i, t in enumerate(tage) if t["eintraege"]]
    return tage[:sichtbar[MAX_TAGE - 1] + 1] if len(sichtbar) > MAX_TAGE else tage


def laden() -> list[dict]:
    """Wirft OSError, wenn die Datei fehlt."""
    return lesen(DATEI.read_text(encoding="utf-8"))
