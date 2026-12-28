"""Mitteilungen hinter der Glocke: was in den letzten 30 Tagen geschehen ist (Entscheidung des Nutzers vom 28.12.2026). Was noch zu tun ist, steht weiter
unter „Hinweise“ (ansicht.py).

Die Liste entsteht bei jeder Abfrage aus dem, was ohnehin gespeichert ist: Ergebnisse der Bestellungen, Abrufprotokoll und Bestandsvergleich. So stimmt eine
Mitteilung auch dann noch, wenn sich ein unklarer Tag später klärt. Eigene Einträge gibt es nur für das, was sonst nirgends steht (Tabelle `mitteilungen`):
Aufträge, die nichts gesendet haben, und ob ein Auftrag abgebrochen wurde. Gelesen gilt je Zugang; das Küchentablet hat seinen eigenen Stand.

Alle Zugänge sehen dieselbe Liste: Sie enthält nur Essen und Abrufe, nie Termine, Gründe von Ausnahmen oder technische Meldungen."""

import hashlib
import json
from datetime import datetime, timedelta

from .bestellkern import automatik, bestandsvergleich
from .bestellkern.abruf import GELESEN
from .bestellkern.ablauf import BEIDES_ENDUNG_AB, BEIDES_ENDUNG_BE
from .bestellkern.steuerung import ERGEBNIS_LISTEN

TAGE = 30
MAX_EINTRAEGE = 200
ANBIETER = ("mensamax", "google")


def gesamt_kennung(kennung: str) -> tuple[str, int]:
    """Kennung des Auftrags, wie ihn die Oberfläche nennt, und die Stelle des Teils: Abbestellen und Bestellen in einem Zug sind zwei Aufträge."""
    for stelle, endung in enumerate((BEIDES_ENDUNG_AB, BEIDES_ENDUNG_BE)):
        if kennung.endswith(endung) and len(kennung) > 8 + len(endung):
            return kennung.removesuffix(endung), stelle
    return kennung, 0


def _stand(*werte) -> str:
    """Ändert sich der Inhalt einer Mitteilung (ein unklarer Tag ist geklärt), ist sie wieder neu."""
    return hashlib.sha256(json.dumps(werte, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def auftraege(anfragen: list[tuple[str, dict, str]], eigene: dict[str, dict], namen: dict[str, str]) -> list[dict]:
    """anfragen: (Kennung, Ergebnis, Zeit) fertiger Aufträge; eigene: gespeicherte Angaben je Kennung (abgebrochen, stopp, text)."""
    gruppen: dict[str, dict[int, tuple[dict, str]]] = {}
    for kennung, ergebnis, zeit in anfragen:
        haupt, stelle = gesamt_kennung(kennung)
        gruppen.setdefault(haupt, {})[stelle] = (ergebnis, zeit)
    liste = []
    for kennung, teile in gruppen.items():
        ergebnisse = [teile[i][0] for i in sorted(teile)]
        zahlen = [{"aktion": e.get("aktion") or "bestellen", **{feld: len(e.get(feld) or []) for feld in ERGEBNIS_LISTEN}} for e in ergebnisse]
        von_selbst = kennung.startswith(automatik.PRAEFIX)
        fehler = von_selbst and bool(ergebnisse[0].get("fehler"))
        if not fehler and not any(z[feld] for z in zahlen for feld in ERGEBNIS_LISTEN if not (von_selbst and feld == "uebersprungen")):
            continue  # nichts geschehen
        tage = [(z["kind"], z["datum"]) for e in ergebnisse for feld in ERGEBNIS_LISTEN for z in e.get(feld) or [] if z.get("kind") and z.get("datum")]
        zusatz = eigene.get(kennung, {})
        eintrag = {"id": kennung, "art": "automatik" if von_selbst else "auftrag", "zeit": max(z for _, z in teile.values()), "teile": zahlen,
                   "fehler": fehler, "abgebrochen": bool(zusatz.get("abgebrochen")), "stopp": bool(zusatz.get("stopp")),
                   "kinder": sorted({namen[k] for k, _ in tage if k in namen}),
                   "von": min((d for _, d in tage), default=None), "bis": max((d for _, d in tage), default=None)}
        eintrag["stand"] = _stand(zahlen, fehler)
        liste.append(eintrag)
    return liste


def nichts_gesendet(eigene: dict[str, dict], bekannt: set[str]) -> list[dict]:
    return [{"id": kennung, "art": "nichts_gesendet", "zeit": e["zeit"], "abgebrochen": bool(e.get("abgebrochen")), "stand": _stand(e["text"])}
            for kennung, e in eigene.items() if e.get("text") and kennung not in bekannt]


def hinweise(zeilen: list[dict], namen: dict[str, str]) -> list[dict]:
    """Was sich bei MensaMax ohne Zutun von homebase geändert hat. Im Profil als gesehen markiert heißt gelesen."""
    return [{"id": f"hinweis-{h['id']}", "art": "hinweis", "zeit": h["zeit"], "text": h["text"], "kinder": [namen[h["kind"]]], "von": h["datum"], "bis": h["datum"],
             "pruefen": h["art"] == bestandsvergleich.NICHT_MEHR_BESTELLT, "erledigt": bool(h["quittiert"]), "stand": _stand(h["zeit"])}
            for h in zeilen if h["kind"] in namen]


def stoerungen(protokoll: list[tuple[str, str, str, bool, str | None]], ziele: dict[str, set[str]]) -> list[dict]:
    """Zeiträume, in denen eine Quelle nicht lesbar war, je Quelle höchstens einer zugleich. protokoll: (Zeit, Quelle, Ziel, ok, Meldung), älteste zuerst;
    ziele: Kinder und Kalender, die es noch gibt. Einzelne Tage ohne Stand in einer gelesenen Woche sind keine Störung."""
    liste = []
    for quelle in ANBIETER:
        laeufe: dict[str, dict[str, bool]] = {}
        for zeit, q, ziel, ok, meldung in protokoll:
            if q != quelle:
                continue
            if quelle == "mensamax":
                ziel, ok = ziel.rpartition(" ")[0], ok or (meldung or "").startswith(GELESEN)
            if ziel in ziele.get(quelle, ()):
                lauf = laeufe.setdefault(zeit, {})
                lauf[ziel] = lauf.get(ziel, True) and ok  # eine nicht lesbare Woche genügt
        gestoert, offen = set(), None
        for zeit, ausgang in laeufe.items():
            gestoert = (gestoert | {z for z, ok in ausgang.items() if not ok}) - {z for z, ok in ausgang.items() if ok}
            if gestoert and offen is None:
                offen = {"id": f"stoerung-{quelle}-{zeit}", "art": "stoerung", "quelle": quelle, "zeit": zeit, "ende": None}
                liste.append(offen)
            elif not gestoert and offen is not None:
                offen["ende"], offen = zeit, None
    return [{**s, "erledigt": s["ende"] is not None, "stand": _stand(s["id"])} for s in liste]


def zusammenstellen(eintraege: list[dict], gelesen: dict[str, str], beginn: str | None, jetzt: datetime) -> list[dict]:
    """Neueste zuerst, höchstens 30 Tage alt. Was vor dem Einschalten der Glocke geschah, gilt als gelesen."""
    def zeit(text: str) -> datetime:
        return datetime.fromisoformat(text)
    grenze = jetzt - timedelta(days=TAGE)
    liste = sorted((e for e in eintraege if zeit(e["zeit"]) >= grenze), key=lambda e: zeit(e["zeit"]), reverse=True)[:MAX_EINTRAEGE]
    for e in liste:
        alt = beginn is not None and zeit(e["zeit"]) < zeit(beginn)
        e["neu"] = not (alt or e.pop("erledigt", False) or gelesen.get(e["id"]) == e["stand"])
    return liste
