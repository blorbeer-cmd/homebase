"""Erinnerung am Vorabend (docs/push.md): was für morgen noch offen ist und welche Essensfrist vor der nächsten Erinnerung abläuft.

Entscheidung des Nutzers vom 27.12.2026. Es gelten dieselben Hinweise wie in „Tag“ und „Woche“ (ansicht.feed), hier wird nichts neu bewertet:
Ein fehlender oder alter Stand heißt „Stand unbekannt“, nie „nicht bestellt“. homebase erinnert nur und bestellt, bestellt ab oder ändert nichts.
Auf dem Sperrbildschirm stehen nur Tag, Aufgabe und Anzahl der Kinder, nie Namen, Gerichte, Beträge oder Gründe.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from . import ansicht, push, regeln
from .regeln import Einstellungen

VORLAUF = timedelta(hours=1)  # so viel Zeit bleibt nach einer pünktlichen Erinnerung mindestens bis zu einer Frist
SPIELRAUM = timedelta(minutes=5)  # homebase prüft jede Minute, dazu der Versand: Die Erinnerung geht kurz nach der eingestellten Uhrzeit hinaus
VORAUS_TAGE = 16  # Fristen dürfen höchstens 14 Tage vor dem Essen liegen (Einstellungen), dazu der Vorabend und der Vorlauf


def zeit_erreicht(jetzt: datetime, einst: Einstellungen) -> bool:
    return regeln.lokal(jetzt).time() >= einst.erinnerung_vortag


def _frist(tag: date, aktion: str, einst: Einstellungen) -> datetime | None:
    if aktion == "abbestellen":
        return regeln.frist(tag, einst.abbestellen_tage_vorher, einst.abbestellen_bis)
    return regeln.frist(tag, einst.bestellen_tage_vorher, einst.bestellen_bis)


def _moegliche_aktionen(plan: regeln.TagesPlan) -> tuple[str, ...]:
    """Was bei unbekanntem Stand noch zu tun sein kann: Isst das Kind nicht mit, nur abbestellen; ist Essen geplant, nur bestellen; ist es nach
    einer geänderten Betreuungszeit offen, beides. Jede dieser Fristen zählt für sich, auch wenn die andere schon vorbei ist."""
    if not plan.essen_geplant:
        return ("abbestellen",)
    return ("bestellen", "abbestellen") if plan.essen_unklar else ("bestellen",)


def _erinnern_am(tag: date, grenze: datetime | None, einst: Einstellungen) -> date:
    """Der Abend der Erinnerung: der Vortag, bei einer früheren Frist der letzte Abend, an dem dafür noch Zeit bleibt. Gerechnet auf der
    durchgehenden Zeitachse (UTC): In der Nacht der Zeitumstellung ist der Abstand der Ortszeiten eine Stunde falsch.
    Eine Uhrzeit, die dabei ausfällt (02:45), zählt wie bei zeit_erreicht und bei Fristen ab 03:00 (regeln.frist).

    Lief homebase zur eingestellten Uhrzeit nicht, gilt derselbe Abend: Die nachgeholte Erinnerung geht hinaus, solange die Frist noch läuft, auch
    wenn weniger als VORLAUF bleibt (offene_punkte). Eine knappe Erinnerung hilft mehr als keine."""
    abend = tag - timedelta(days=1)
    while grenze is not None and (regeln.frist(abend, 0, einst.erinnerung_vortag).astimezone(timezone.utc) + VORLAUF + SPIELRAUM
                                      > grenze.astimezone(timezone.utc)):
        abend -= timedelta(days=1)
    return abend


def offene_punkte(tage: list[dict], jetzt: datetime, einst: Einstellungen) -> tuple[dict, dict]:
    """(für morgen, spätere Tage mit ablaufender Frist), je {Tag: {Aufgabe: Kinder}}. tage: aus tage(), laufende Aufträge schon
    gekennzeichnet (ansicht.essen_in_bearbeitung)."""
    heute = regeln.lokal(jetzt).date()
    morgen, spaeter = {}, {}
    for t in tage:
        tag = date.fromisoformat(t["datum"])
        if tag <= heute:
            continue
        ist_morgen = tag == heute + timedelta(days=1)
        kinder = {k["id"]: k for k in t["kinder"]}
        for h in t["hinweise"]:
            if h["art"] in (regeln.BRINGEN_OFFEN, regeln.ABHOLUNG_OFFEN):
                if not ist_morgen:
                    continue
                punkt = "Bringen" if h["art"] == regeln.BRINGEN_OFFEN else "Abholung"
            elif h["art"] in (regeln.ESSEN_FEHLT, regeln.MITTAGESSEN_PRUEFEN):
                stand = kinder[h["kind"]]["essen"]
                if stand.get("auftrag") and stand.get("wartet") != "angehalten":
                    continue  # wird gerade bestellt oder abbestellt; klappt es nicht, meldet sich der Auftrag selbst
                info = h.get("essen") or {}
                # Ohne eindeutige Aktion (geänderte Betreuungszeit, die Eltern entscheiden) sagt der Status, was noch zu ändern wäre.
                bekannt = stand["status"] != regeln.UNBEKANNT
                aktionen = ((info["aktion"],) if info else kinder[h["kind"]]["essen_aktionen"] if not bekannt
                            else ("abbestellen",) if stand["status"] == regeln.BESTELLT else ("bestellen",))
                if info.get("vorbei") and (info["aktion"] == "abbestellen" or not ist_morgen):
                    continue  # nicht mehr zu ändern; ein fehlendes Essen für morgen bleibt trotzdem zu klären
                if not ist_morgen:
                    grenzen = [g for g in (_frist(tag, a, einst) for a in aktionen) if g is not None and not regeln.frist_abgelaufen(jetzt, g)]
                    if heute not in [_erinnern_am(tag, g, einst) for g in grenzen]:
                        continue
                punkt = "Essen" if bekannt else "Essen (Stand unbekannt)"
            else:
                continue
            (morgen if ist_morgen else spaeter).setdefault(tag, {}).setdefault(punkt, set()).add(h["kind"])
    return morgen, spaeter


def _punkte_text(tag: date, punkte: dict[str, set]) -> str:
    teile = [punkt + (f" ({len(kinder)} Kinder)" if len(kinder) > 1 else "") for punkt, kinder in punkte.items()]
    return f"{push.WOCHENTAGE[tag.weekday()]} {tag:%d.%m.}: {', '.join(teile)}"


def nachricht(morgen: dict, spaeter: dict) -> dict | None:
    """Eine Nachricht für beides oder None, wenn nichts offen ist."""
    if not morgen and not spaeter:
        return None
    saetze = [_punkte_text(tag, punkte) for tag, punkte in morgen.items()]
    if spaeter:
        zeilen = [_punkte_text(tag, punkte) for tag, punkte in sorted(spaeter.items())]
        rest = len(zeilen) - push.MAX_TAGE_IM_TEXT
        saetze.append("Frist läuft bald ab: " + "; ".join(zeilen[:push.MAX_TAGE_IM_TEXT])
                      + (f" und {rest} weitere{'r Tag' if rest == 1 else ' Tage'}" if rest > 0 else ""))
    return {"problem": True, "titel": "Für morgen ist noch etwas offen" if morgen else "Essen: Die Frist läuft bald ab",
            "text": ". ".join(saetze) + ". Bitte in homebase nachsehen.", "ziel": f"#/tag/{min({*morgen, *spaeter})}"}


def tage(daten: dict, jetzt: datetime, einst: Einstellungen) -> list[dict]:
    """Wie ansicht.feed, je Kind dazu die Aktionen, die bei unbekanntem Stand noch in Frage kommen."""
    ergebnis = ansicht.feed(daten, jetzt, einst, ansicht.ELTERN, tage_voraus=VORAUS_TAGE)
    for t in ergebnis:
        for kind in t["kinder"]:
            kind["essen_aktionen"] = _moegliche_aktionen(regeln.gueltiger_plan(daten, kind["id"], date.fromisoformat(t["datum"])))
    return ergebnis
