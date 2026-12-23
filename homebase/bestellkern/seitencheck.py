# Gegenstück: homebase homebase/quellen/seitencheck.py @ 1a04807a7652f0ef2d266e8027fb470547269560
# Neu für LunchLoop (Etappe 3); homebase hat die Datei übernommen (Stand 409585d). Unterschied: wochenseite(standardzeile_ohne_ausgabe) gibt es nur hier (Menü je Tag, LunchLoop PR #17); homebase übernimmt es mit dem gemeinsamen Kern (Arbeitspaket 3).
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/seitencheck.py). Seit 1.7.1: Tage bis einschließlich heute belegen keine fehlenden Aktionen, die Meldung nennt die Woche.
"""Seitencheck: Was fehlt, wenn Mensahaus seine Seiten geändert hat? Reine Prüfungen ohne Klicks.

Die Prüfungen liefern nur Listen fehlender Teile; mensamax.py macht daraus einen SeitenFehler, der Klicks stoppt, und abruf.py
merkt sich die Pause der Automatik (Speicher.seitencheck_*)."""

from __future__ import annotations

import re
from datetime import date

SEITE_GEAENDERT = "Seite geändert"  # Anfang jeder Meldung, die eine geänderte Mensahaus-Seite meldet
ANMELDEFELDER = {"tbxProjekt": "Anmeldefeld Projekt", "tbxEinrichtung": "Anmeldefeld Einrichtung",
                 "tbxBenutzername": "Anmeldefeld Benutzername", "tbxKennwort": "Anmeldefeld Kennwort", "btnLogin": "Anmeldeknopf"}
MENUEPUNKT = "Menüpunkt „Essen bestellen / stornieren“"
WOCHENANZEIGE = "Wochenanzeige"
MARKIERUNG = "Markierung „= bereits bestellt“"
AKTIONEN = "Aktionen „Bestellen“ und „Stornieren“"


def meldung(fehlt: list[str], detail: str | None = None, woche: date | None = None) -> str:
    """Verständliche Meldung. detail: Beschreibung eines Strukturfehlers, den die Auswertung gefunden hat (statt einer Liste).
    woche: Montag der betroffenen Woche, wenn der Fehler auf einer Wochenseite auffiel."""
    grund = detail.strip() if detail else f"Bei Mensahaus fehlt: {', '.join(fehlt)}."
    ort = f" (Woche ab {woche:%d.%m.%Y})" if woche else ""
    return f"{SEITE_GEAENDERT}{ort}: {grund} Es wird nichts gesendet, die Automatik pausiert."


def ist_seitenfehler(text) -> bool:
    return isinstance(text, str) and text.startswith(SEITE_GEAENDERT)


def anmeldefelder(page) -> list[str]:
    """Fehlende Teile der Anmeldeseite (jedes Feld muss genau einmal vorkommen)."""
    return [name for kennung, name in ANMELDEFELDER.items() if page.locator("#" + kennung).count() != 1]


def wochenseite(snapshot: dict, menue: str, standardzeile_ohne_ausgabe: bool = False) -> list[str]:
    """Fehlende Teile einer gelesenen Wochenseite. Eine Woche ganz ohne Menüzellen ist kein Fehler dieser Prüfung (sie kann
    „Keine Ausgabe“ heißen; das entscheidet woche_auswerten). standardzeile_ohne_ausgabe: Die Menüzeile ist sichtbar und zeigt an jedem
    Werktag ausdrücklich „Keine Ausgabe“ (belegt von mensamax._ganze_woche_ohne_ausgabe): ihre fehlenden Zellen sind dann kein Fehler."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("items"), list):
        return ["Speiseplan"]
    fehlt = []
    if snapshot.get("marker") != "tdselected":
        fehlt.append(MARKIERUNG)
    items = snapshot["items"]
    if items:
        if not standardzeile_ohne_ausgabe and not any(i.get("category") == menue for i in items):
            fehlt.append(f"Menüzeile „{menue}“")
        if any(not re.fullmatch(r"td\d{8}_\w+", str(i.get("id", ""))) for i in items):
            fehlt.append("Kennungen der Menüzellen")
    return fehlt


def aktionen_sichtbar(snapshot: dict, menue: str, heute: date, ohne: frozenset[date] = frozenset()) -> bool | None:
    """Bietet die Woche „Bestellen“ oder „Stornieren“ an? True: mindestens eine nicht gesperrte Menüzelle tut es. False: keine, obwohl
    es nicht gesperrte Zellen nach heute gibt. None: Die Woche sagt nichts über die Aktionen, z. B. weil sie ganz gesperrt ist oder nur
    noch heute und vergangene Tage Zellen haben (dort fehlen die Knöpfe nach Fristende zu Recht; Weihnachtswoche 2026).
    heute: Berliner Datum. ohne: weitere Tage, deren fehlender Knopf nichts belegt."""
    zellen = [i for i in snapshot.get("items", []) if i.get("category") == menue and "tddisabled" not in i.get("classes", [])]
    if any(i.get("aktionen") for i in zellen):
        return True
    nichtssagend = {f"{t:%Y%m%d}" for t in ohne}
    tage = [t[1] for i in zellen if (t := re.match(r"td(\d{8})_", str(i.get("id", ""))))]
    return False if any(t > f"{heute:%Y%m%d}" and t not in nichtssagend for t in tage) else None


def tage_ohne_aktion(snapshot: dict, menue: str) -> frozenset[date]:
    """Tage, an denen keine Zelle des Menüs „Bestellen“ oder „Stornieren“ zeigt. Vor dem ersten Klick gelesen, belegt ihr fehlender
    Knopf danach keine Seitenänderung (z. B. ein Tag, der früher nach Fristende abbestellt wurde)."""
    je_tag: dict[date, bool] = {}
    for i in snapshot.get("items", []):
        if i.get("category") == menue and (t := re.match(r"td(\d{4})(\d{2})(\d{2})_", str(i.get("id", "")))):
            tag = date(*map(int, t.groups()))
            je_tag[tag] = je_tag.get(tag, False) or bool(i.get("aktionen"))
    return frozenset(tag for tag, sichtbar in je_tag.items() if not sichtbar)


def aktionen(snapshot: dict, menue: str, heute: date, ohne: frozenset[date] = frozenset()) -> list[str]:
    """Fehlende Aktionen einer Woche (siehe aktionen_sichtbar). Ob das eine Seitenänderung ist, entscheidet mensamax.py: Bietet eine
    andere Woche desselben Kontos die Aktionen an, ist nur diese Woche nicht änderbar. (Einzelne Tage ohne Knopf, z. B. nach
    Fristende, prüft buchen_woche je Tag und nennt dort die gefundene Aufschrift.)"""
    return [AKTIONEN] if aktionen_sichtbar(snapshot, menue, heute, ohne) is False else []
