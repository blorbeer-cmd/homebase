"""Familie und Quellen bearbeiten: Kinder, Personen, Kalender und MensaMax-Konten (Einstellungsseite).

Die Familiendatei (bzw. die Beispieldaten) liefert die Startwerte. Was die Eltern in homebase ändern,
liegt im Datenordner (speicher.py, Schlüssel "familie") und ersetzt Personen, Kinder und Kalender der
Datei. Wochenrhythmus, Ausnahmen und abgerufene Stände bleiben unverändert gespeichert; beim Lesen
werden sie an die aktuelle Familie angepasst:

- Ein neues Kind hat an allen Tagen "keine Betreuung", bis der Wochenrhythmus gepflegt ist.
- Ein entferntes Kind verschwindet mit seinem Wochenrhythmus, seinen Ausnahmen und seinem Essensstand
  aus allen Ansichten (die Einträge bleiben gespeichert, kommen aber nicht zurück, weil ein neu
  angelegtes Kind eine neue Kennung bekommt).
- Bei einer entfernten Person werden ihre Bring- und Abholdienste leer (Aufgabe offen), ihre
  Arbeitszeiten und die Ausnahmen, die sie nennen, entfallen.
Entfernen braucht deshalb eine Bestätigung mit dieser Wirkung.
"""

from __future__ import annotations

import copy
import re
import secrets

from .daten import KALENDER_ARTEN, DatenFehler
from .regeln import WOCHENTAGE

PERSONEN_ARTEN = ("elternteil", "grosseltern")
MAX_KINDER, MAX_PERSONEN, MAX_KALENDER = 6, 10, 12
MAX_NAME = 60
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_NEU = re.compile(r"^neu-\d{1,6}$")  # vorläufige Kennung der Oberfläche für noch nicht gespeicherte Einträge
NIE_ABGERUFEN = "2020-01-01"


def _text(wert, ort: str, laenge: int = MAX_NAME, pflicht: bool = True) -> str | None:
    if wert is None or (isinstance(wert, str) and not wert.strip() and not pflicht):
        if pflicht:
            raise DatenFehler(f"{ort}: Angabe fehlt")
        return None
    if not isinstance(wert, str) or not wert.strip() or len(wert.strip()) > laenge:
        raise DatenFehler(f"{ort}: Text fehlt oder ist länger als {laenge} Zeichen")
    return wert.strip()


def _neue_id(praefix: str, vergeben: set[str]) -> str:
    while True:
        kennung = f"{praefix}-{secrets.token_hex(3)}"
        if kennung not in vergeben:
            vergeben.add(kennung)
            return kennung


def _kennung(wert, praefix: str, bekannt: set[str], vergeben: set[str], ort: str, neu: dict | None = None) -> str:
    """Bekannte Kennung behalten, sonst eine neue vergeben (endgültige Kennungen vergibt nur der Server).
    Vorläufige Kennungen der Oberfläche ("neu-1") werden in neu vermerkt, damit Verweise darauf passen."""
    if wert in (None, ""):
        return _neue_id(praefix, vergeben)
    if isinstance(wert, str) and _NEU.match(wert):
        if neu is None or wert in neu:
            raise DatenFehler(f"{ort}: doppelte Kennung")
        neu[wert] = _neue_id(praefix, vergeben)
        return neu[wert]
    if not isinstance(wert, str) or not _ID.match(wert) or wert not in bekannt:
        raise DatenFehler(f"{ort}: unbekannte Kennung")
    if wert in vergeben:
        raise DatenFehler(f"{ort}: doppelte Kennung")
    vergeben.add(wert)
    return wert


def _emails(wert, ort: str) -> list[str]:
    if wert in (None, ""):
        return []
    if isinstance(wert, str):
        wert = [t for t in re.split(r"[,;\s]+", wert) if t]
    if not isinstance(wert, list):
        raise DatenFehler(f"{ort}: E-Mail-Adressen als Liste angeben")
    return [str(t).strip() for t in wert]


def familie_aus(roh: dict) -> dict:
    """Personen, Kinder und Kalender (nur Zuordnung, ohne Abrufstand) aus Rohdaten."""
    kalender = [{k: v for k, v in kal.items() if k in ("id", "name", "art", "person", "google_id", "google_konto")}
                for kal in roh.get("kalender", [])]
    # Betreuung und Essen haben immer einen Wert (ältere Dateien kennen sie nicht): So ändert sich ein Kind beim ersten
    # Speichern nicht „von allein“, und die Oberfläche zeigt nie ein leeres Feld.
    # Die Reihenfolge der Felder entspricht der Prüfung (eingabe_pruefen), damit gespeicherte und geladene Kinder gleich aussehen.
    kinder = []
    for k in copy.deepcopy(roh.get("kinder", [])):
        k.setdefault("essen", True)
        reihenfolge = ("id", "name", "kuerzel", "emails", "essen", "mensamax")
        kinder.append({**{f: k[f] for f in reihenfolge if f in k}, **{f: v for f, v in k.items() if f not in reihenfolge}})
    return {"personen": copy.deepcopy(roh.get("personen", [])), "kinder": kinder, "kalender": kalender}


def eingabe_pruefen(eingabe, alt: dict) -> dict:
    """Prüft die Eingabe der Einstellungsseite. alt: bisherige Familie (familie_aus). Ergebnis im Format der Datei."""
    if not isinstance(eingabe, dict):
        raise DatenFehler("Eingabe: Objekt erwartet")
    vergeben: set[str] = set()  # Personen und Kinder teilen sich die Kennungen (Teilnehmer eines Termins)
    teile = {}
    for schluessel, maximum in (("personen", MAX_PERSONEN), ("kinder", MAX_KINDER), ("kalender", MAX_KALENDER)):
        liste = eingabe.get(schluessel)
        if not isinstance(liste, list) or len(liste) > maximum or not all(isinstance(e, dict) for e in liste):
            raise DatenFehler(f"{schluessel}: höchstens {maximum} Einträge")
        teile[schluessel] = liste

    personen, neue_personen = [], {}
    bekannt = {p["id"] for p in alt["personen"]}
    for nummer, p in enumerate(teile["personen"], start=1):
        ort = f"Person {nummer}"
        art = p.get("art")
        if art not in PERSONEN_ARTEN:
            raise DatenFehler(f"{ort}: Art muss Elternteil oder Großeltern sein")
        personen.append({"id": _kennung(p.get("id"), "p", bekannt, vergeben, ort, neue_personen), "name": _text(p.get("name"), ort),
                         "art": art, "emails": _emails(p.get("emails"), ort)})
    if not any(p["art"] == "elternteil" for p in personen):
        raise DatenFehler("Mindestens ein Elternteil angeben")

    kinder = []
    bekannt = {k["id"] for k in alt["kinder"]}
    for nummer, k in enumerate(teile["kinder"], start=1):
        ort = f"Kind {nummer}"
        kind = {"id": _kennung(k.get("id"), "k", bekannt, vergeben, ort, {}), "name": _text(k.get("name"), ort),
                "kuerzel": _text(k.get("kuerzel"), f"{ort}: Kürzel", 3), "emails": _emails(k.get("emails"), ort)}
        essen = k.get("essen", True)
        if not isinstance(essen, bool):
            raise DatenFehler(f"{ort}: Essen über MensaMax muss ja oder nein sein")
        kind["essen"] = essen
        mm = k.get("mensamax")
        if mm:
            if not isinstance(mm, dict):
                raise DatenFehler(f"{ort}: MensaMax-Angaben ungültig")
            felder = {f: (mm.get(f) or "").strip() if isinstance(mm.get(f) or "", str) else None
                      for f in ("projekt", "einrichtung", "benutzer")}
            if any(v is None for v in felder.values()):
                raise DatenFehler(f"{ort}: MensaMax-Angaben ungültig")
            if any(felder.values()):
                if not all(felder.values()):
                    raise DatenFehler(f"{ort}: MensaMax braucht Projekt, Einrichtung und Benutzer")
                kind["mensamax"] = felder
        kinder.append(kind)
    if not kinder:
        raise DatenFehler("Mindestens ein Kind angeben")
    if len({k["kuerzel"].casefold() for k in kinder}) != len(kinder):
        raise DatenFehler("Jedes Kind braucht ein eigenes Kürzel")

    kalender = []
    vergeben_kalender: set[str] = set()  # Kalender haben eigene Kennungen (dürfen wie eine Person heißen)
    bekannt = {k["id"] for k in alt["kalender"]}
    person_ids = {p["id"] for p in personen}
    for nummer, k in enumerate(teile["kalender"], start=1):
        ort = f"Kalender {nummer}"
        art = k.get("art")
        if art not in KALENDER_ARTEN:
            raise DatenFehler(f"{ort}: unbekannte Art")
        eintrag = {"id": _kennung(k.get("id"), "c", bekannt, vergeben_kalender, ort, {}), "name": _text(k.get("name"), ort), "art": art}
        person = k.get("person") or None
        person = neue_personen.get(person, person)
        if art != "familie":
            if person not in person_ids:
                raise DatenFehler(f"{ort} ({eintrag['name']}): Person wählen")
            eintrag["person"] = person
        elif person is not None:
            raise DatenFehler(f"{ort}: Der Familienkalender gehört keiner einzelnen Person")
        google_id = _text(k.get("google_id"), f"{ort}: Google-Kalender", 200, pflicht=False)
        if google_id:
            eintrag["google_id"] = google_id
            konto = _text(k.get("google_konto"), f"{ort}: Google-Zugang", 30, pflicht=False) or "standard"
            if konto != "standard":
                eintrag["google_konto"] = konto
        kalender.append(eintrag)
    if len({k["google_id"] for k in kalender if "google_id" in k}) != sum("google_id" in k for k in kalender):
        raise DatenFehler("Ein Google-Kalender ist zweimal zugeordnet")
    return {"personen": personen, "kinder": kinder, "kalender": kalender}


def wirkung(alt: dict, neu: dict, roh: dict) -> list[str]:
    """Was das Entfernen von Kindern oder Personen bewirkt (leer: nichts wird entfernt)."""
    texte = []
    neu_kinder = {k["id"] for k in neu["kinder"]}
    for kind in alt["kinder"]:
        if kind["id"] not in neu_kinder:
            ausnahmen = sum(1 for a in roh.get("ausnahmen", []) if a.get("kind") == kind["id"])
            dabei = f", {ausnahmen} Ausnahme{'n' if ausnahmen > 1 else ''}" if ausnahmen else ""
            texte.append(f"{kind['name']} wird entfernt: Wochenrhythmus{dabei} und Essensstand werden "
                         "nicht mehr angezeigt. Ein neu angelegtes Kind beginnt ohne diese Angaben.")
    neu_personen = {p["id"] for p in neu["personen"]}
    for person in alt["personen"]:
        if person["id"] in neu_personen:
            continue
        dienste = sum(1 for v in roh.get("wochenrhythmus", []) for tage in v.get("kinder", {}).values()
                      for regel in tage.values() if person["id"] in (regel.get("bringt"), regel.get("holt")))
        ausnahmen = sum(1 for a in roh.get("ausnahmen", []) if person["id"] in (a.get("person"), a.get("bringt"), a.get("holt")))
        folgen = [text for text in (
            dienste and (f"{dienste} Bring- oder Abholdienste im Wochenrhythmus werden offen" if dienste > 1 else "1 Bring- oder Abholdienst im Wochenrhythmus wird offen"),
            ausnahmen and (f"{ausnahmen} Ausnahmen entfallen" if ausnahmen > 1 else "1 Ausnahme entfällt")) if text]
        texte.append(f"{person['name']} wird entfernt: {', '.join(folgen) or 'keine Dienste und keine Ausnahmen betroffen'}.")
    return texte


def anwenden(roh: dict, familie: dict) -> dict:
    """Setzt die gespeicherte Familie in die Rohdaten ein und passt abhängige Angaben an (siehe Modultext)."""
    roh = copy.deepcopy(roh)
    alte_kalender = {k["id"]: k for k in roh.get("kalender", [])}
    roh["personen"] = copy.deepcopy(familie["personen"])
    roh["kinder"] = copy.deepcopy(familie["kinder"])
    kalender = []
    for k in familie["kalender"]:
        eintrag = copy.deepcopy(k)
        vorher = alte_kalender.get(k["id"], {})
        # Abrufstand (Beispieldaten) übernehmen; ein neuer Kalender gilt bis zum ersten Abruf als "Stand unbekannt".
        for feld in ("abgerufen", "abruf_fehler", "abgedeckt_von", "abgedeckt_bis", "unklare_wochen"):
            if feld in vorher:
                eintrag[feld] = vorher[feld]
        eintrag.setdefault("abgedeckt_von", NIE_ABGERUFEN)
        eintrag.setdefault("abgedeckt_bis", NIE_ABGERUFEN)
        kalender.append(eintrag)
    roh["kalender"] = kalender

    kinder = {k["id"] for k in roh["kinder"]}
    personen = {p["id"] for p in roh["personen"]}
    eltern = {p["id"] for p in roh["personen"] if p["art"] == "elternteil"}
    leer = {tag: {"kita": False} for tag in WOCHENTAGE}
    for version in roh.get("wochenrhythmus", []):
        je_kind = {kid: tage for kid, tage in version.get("kinder", {}).items() if kid in kinder}
        for kid in kinder - je_kind.keys():
            je_kind[kid] = copy.deepcopy(leer)
        for tage in je_kind.values():
            for regel in tage.values():
                for feld in ("bringt", "holt"):
                    if regel.get(feld) is not None and regel[feld] not in personen:
                        regel[feld] = None
        version["kinder"] = je_kind
        version["eltern"] = {pid: tage for pid, tage in (version.get("eltern") or {}).items() if pid in eltern}
    roh["ausnahmen"] = [a for a in roh.get("ausnahmen", [])
                        if (a.get("kind") is None or a["kind"] in kinder)
                        and all(a.get(f) is None or a[f] in personen for f in ("person", "bringt", "holt"))]
    essen = roh.setdefault("essen", {})
    essen["eintraege"] = [e for e in essen.get("eintraege", []) if e.get("kind") in kinder]
    essen["guthaben"] = [g for g in essen.get("guthaben", []) if g.get("kind") in kinder]
    gueltig = {k["id"] for k in kalender}
    termine = []
    for t in roh.get("termine", []):
        if t.get("kalender") in gueltig:
            t["teilnehmer"] = [x for x in t.get("teilnehmer", []) if x in kinder or x in personen]
            t["abgesagt"] = [x for x in t.get("abgesagt", []) if x in kinder or x in personen]
            termine.append(t)
    roh["termine"] = termine
    return roh
