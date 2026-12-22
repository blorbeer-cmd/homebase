#!/usr/bin/env python3
"""Abgleich des gemeinsamen Bestellkerns mit LunchLoop (Arbeitspaket 3, docs/bestellkern-abgleich.md Abschnitt 5.3).

homebase führt eine byte-gleiche Kopie des Kernordners `lunchloop/bestellkern/` aus LunchLoop unter `homebase/bestellkern/`,
der gemeinsamen Tests `tests/kern/` (ohne die App-Anbindung `tests/kern/app.py`) und seit Arbeitspaket 5 der gemeinsamen
Bestelloberfläche `lunchloop/static/bestellung/` unter `homebase/static/bestellung/`. Der übernommene Stand steht mit Prüfsummen in
`scripts/kern_stand.json`.

    python3 scripts/kern_abgleich.py
        prüft (in jeder QA), dass die Kopie genau dem eingetragenen Stand entspricht: keine Datei fehlt, keine ist dazu-
        gekommen oder geändert. Ohne Netz.

    python3 scripts/kern_abgleich.py --uebernehmen <Tag oder Commit> --quelle <LunchLoop-Checkout>
        übernimmt den Kern aus einem lokalen LunchLoop-Checkout (git) und schreibt den neuen Stand. Danach eigene QA, PR und
        Review wie bei jeder Änderung.

    python3 scripts/kern_abgleich.py --neuere --quelle <LunchLoop-Checkout>
        meldet freigegebene Tags `kern-vX.Y.Z`, die neuer sind als der eingetragene Stand, ohne etwas zu ändern. Exitcode 0: kein
        neuerer Tag; 3: neuerer Tag gefunden (Meldung „Neuere Kern-Stände in LunchLoop“); 1: Prüfung ausgefallen (Meldung „FEHLER: …“).

Nur Standardbibliothek; keine Downloads zur Laufzeit der App.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
STAND = WURZEL / "scripts" / "kern_stand.json"
# Ziel in homebase -> Quelle in LunchLoop
ORDNER = {"homebase/bestellkern": "lunchloop/bestellkern", "tests/kern": "tests/kern",
          "homebase/static/bestellung": "lunchloop/static/bestellung"}
# App-eigene Dateien in den gemeinsamen Ordnern
EIGENE = {"tests/kern/app.py"}
TAG = re.compile(r"^kern-v(\d+)\.(\d+)\.(\d+)$")
NEUERE_GEFUNDEN = 3  # eigener Exitcode, damit ein Fund nicht wie ein Fehler (1) aussieht


def _relevant(pfad: str) -> bool:
    teile = pfad.split("/")
    return "__pycache__" not in teile and not pfad.endswith(".pyc") and pfad not in EIGENE


def _pruefsumme(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def vorhandene_dateien() -> dict[str, str]:
    dateien = {}
    for ziel in ORDNER:
        basis = WURZEL / ziel
        if not basis.is_dir():
            continue
        for datei in sorted(basis.rglob("*")):
            if datei.is_file():
                pfad = datei.relative_to(WURZEL).as_posix()
                if _relevant(pfad):
                    dateien[pfad] = _pruefsumme(datei.read_bytes())
    return dateien


def stand_lesen() -> dict:
    try:
        stand = json.loads(STAND.read_text(encoding="utf-8"))
    except (OSError, ValueError) as fehler:
        raise SystemExit(f"FEHLER: {STAND.relative_to(WURZEL)} nicht lesbar ({fehler})")
    if not isinstance(stand, dict) or not isinstance(stand.get("dateien"), dict) or not stand.get("stand"):
        raise SystemExit(f"FEHLER: {STAND.relative_to(WURZEL)} hat kein gültiges Format")
    return stand


def pruefen() -> int:
    stand = stand_lesen()
    erwartet: dict = stand["dateien"]
    ist = vorhandene_dateien()
    fehler = []
    for pfad in sorted(set(erwartet) - set(ist)):
        fehler.append(f"fehlt: {pfad}")
    for pfad in sorted(set(ist) - set(erwartet)):
        fehler.append(f"nicht im übernommenen Stand: {pfad}")
    for pfad in sorted(set(ist) & set(erwartet)):
        if ist[pfad] != erwartet[pfad]:
            fehler.append(f"geändert: {pfad}")
    version = (WURZEL / "homebase" / "bestellkern" / "VERSION")
    if version.is_file() and version.read_text(encoding="utf-8").strip() != stand.get("version"):
        fehler.append("VERSION passt nicht zum eingetragenen Stand")
    if fehler:
        print(f"FEHLER: Bestellkern weicht vom übernommenen Stand {stand['stand']} ab:")
        for zeile in fehler:
            print(f"  - {zeile}")
        print("Änderungen am Kern gehören nach LunchLoop (lunchloop/bestellkern/, lunchloop/static/bestellung/) und kommen mit "
              "`python3 scripts/kern_abgleich.py --uebernehmen <Tag> --quelle <LunchLoop>` zurück.")
        return 1
    print(f"OK: Bestellkern {stand.get('version')} byte-gleich mit LunchLoop {stand['stand']} ({len(ist)} Dateien)")
    return 0


def _git(quelle: Path, *argumente: str, roh: bool = False):
    ergebnis = subprocess.run(["git", "-C", str(quelle), *argumente], capture_output=True, check=False)
    if ergebnis.returncode != 0:
        raise SystemExit(f"FEHLER: git {' '.join(argumente)}: {ergebnis.stderr.decode(errors='replace').strip()}")
    return ergebnis.stdout if roh else ergebnis.stdout.decode()


def uebernehmen(ref: str, quelle: Path) -> int:
    commit = _git(quelle, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    neu: dict[str, bytes] = {}
    for ziel, herkunft in ORDNER.items():
        liste = _git(quelle, "ls-tree", "-r", "--name-only", commit, "--", herkunft).splitlines()
        if not liste:
            raise SystemExit(f"FEHLER: {herkunft} fehlt in {ref}")
        for pfad in liste:
            zielpfad = ziel + pfad[len(herkunft):]
            if _relevant(zielpfad):
                neu[zielpfad] = _git(quelle, "show", f"{commit}:{pfad}", roh=True)
    if "homebase/bestellkern/VERSION" not in neu:
        raise SystemExit(f"FEHLER: {ref} enthält keine Kern-VERSION")
    for pfad in vorhandene_dateien():
        if pfad not in neu:
            (WURZEL / pfad).unlink()
    for pfad, inhalt in neu.items():
        datei = WURZEL / pfad
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_bytes(inhalt)
    stand = {
        "quelle": "blorbeer-cmd/lunchloop",
        "stand": ref,
        "commit": commit,
        "version": neu["homebase/bestellkern/VERSION"].decode().strip(),
        "dateien": {pfad: _pruefsumme(inhalt) for pfad, inhalt in sorted(neu.items())},
    }
    STAND.write_text(json.dumps(stand, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Übernommen: Bestellkern {stand['version']} aus {ref} ({commit[:7]}), {len(neu)} Dateien")
    return 0


def neuere(quelle: Path) -> int:
    stand = stand_lesen()
    eigene = tuple(int(teil) for teil in stand["version"].split("."))
    tags = []
    for tag in _git(quelle, "tag", "--list", "kern-v*").split():
        treffer = TAG.match(tag)
        if treffer and tuple(map(int, treffer.groups())) > eigene:
            tags.append((tuple(map(int, treffer.groups())), tag))
    if not tags:
        print(f"Kein neuerer Kern als {stand['version']} freigegeben.")
        return 0
    print(f"Neuere Kern-Stände in LunchLoop (homebase hat {stand['version']}): "
          + ", ".join(tag for _, tag in sorted(tags)))
    return NEUERE_GEFUNDEN


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    gruppe = parser.add_mutually_exclusive_group()
    gruppe.add_argument("--uebernehmen", metavar="REF", help="Tag oder Commit aus LunchLoop übernehmen")
    gruppe.add_argument("--neuere", action="store_true", help="neuere freigegebene Tags melden")
    parser.add_argument("--quelle", type=Path, help="lokaler LunchLoop-Checkout")
    argumente = parser.parse_args(argv)
    if argumente.uebernehmen or argumente.neuere:
        if not argumente.quelle:
            parser.error("--quelle fehlt")
        if argumente.uebernehmen:
            return uebernehmen(argumente.uebernehmen, argumente.quelle)
        return neuere(argumente.quelle)
    return pruefen()


if __name__ == "__main__":
    sys.exit(main())
