"""Laden und Prüfen der Beispieldaten.

Die Datei wird beim Start vollständig geprüft. Unbekannte Werte führen zu einer verständlichen
Fehlermeldung statt zu falschen Anzeigen. Zeitangaben ohne Zone gelten als Europe/Berlin.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timezone
from pathlib import Path

from .regeln import ANBIETER_STATUS, WOCHENTAGE, lokal

STANDARD_DATEI = Path(__file__).parent / "beispieldaten" / "demo-woche.json"

AUSNAHME_ARTEN_KIND = ("krank", "spaeter_bringen", "frueher_abholen", "zustaendigkeit", "essen_verzicht")
AUSNAHME_ARTEN_PERSON = ("nicht_verfuegbar", "laenger_arbeiten", "dienstreise")
# Ausnahmen über mehrere Tage (Datum von/bis); alle anderen gelten für ein Datum.
AUSNAHME_ARTEN_ZEITRAUM = ("krank", "essen_verzicht", "dienstreise")
MAX_TAGE_ZEITRAUM = 62
MAX_ARBEITSBLOECKE = 3
KALENDER_ARTEN = ("familie", "persoenlich", "grosseltern")
MAX_TEXT = 200
MAX_UNKLARE_WOCHEN = 60  # höchstens 12 Monate Abrufzeitraum, mit Reserve
MAX_PREIS_CENT = 10_000  # 100 €: höhere Preise für ein Mittagessen gelten als Lesefehler


class DatenFehler(ValueError):
    """Die Datendatei passt nicht zum erwarteten Aufbau."""


def _datum(wert, ort: str) -> date:
    try:
        return date.fromisoformat(wert)
    except (TypeError, ValueError):
        raise DatenFehler(f"{ort}: '{wert}' ist kein Datum (JJJJ-MM-TT)") from None


def _uhrzeit(wert, ort: str) -> time:
    try:
        if not isinstance(wert, str) or len(wert) != 5:
            raise ValueError
        return time.fromisoformat(wert)
    except ValueError:
        raise DatenFehler(f"{ort}: '{wert}' ist keine Uhrzeit (HH:MM)") from None


def _zeitpunkt(wert, ort: str) -> datetime:
    try:
        return lokal(datetime.fromisoformat(wert))
    except (TypeError, ValueError):
        raise DatenFehler(f"{ort}: '{wert}' ist kein Zeitpunkt (JJJJ-MM-TTTHH:MM:SS)") from None


def _essen_flag(wert, kind: str) -> bool:
    """Ob das Essen dieses Kindes über MensaMax läuft; fehlt die Angabe, gilt ja."""
    if wert is None:
        return True
    if not isinstance(wert, bool):
        raise DatenFehler(f"Kind {kind}: 'essen' muss true oder false sein")
    return wert


def _text(wert, ort: str, pflicht: bool = True) -> str | None:
    if wert is None and not pflicht:
        return None
    if not isinstance(wert, str) or not wert.strip() or len(wert) > MAX_TEXT:
        raise DatenFehler(f"{ort}: Text fehlt oder ist länger als {MAX_TEXT} Zeichen")
    return wert


def _person(wert, personen: set[str], ort: str, leer_erlaubt: bool = False) -> str | None:
    if wert is None and leer_erlaubt:
        return None
    if wert not in personen:
        raise DatenFehler(f"{ort}: unbekannte Person '{wert}'")
    return wert


def _unklare_wochen(wert, ort: str) -> frozenset[date]:
    """Montage der Wochen, in denen ein Termin des letzten Abrufs nicht lesbar war (Stand dieser Woche unbekannt)."""
    if not isinstance(wert, list) or len(wert) > MAX_UNKLARE_WOCHEN:
        raise DatenFehler(f"{ort}: Liste der unklaren Wochen ungültig")
    wochen = frozenset(_datum(w, ort) for w in wert)
    if any(w.weekday() != 0 for w in wochen):
        raise DatenFehler(f"{ort}: unklare Wochen müssen mit dem Montag angegeben werden")
    return wochen


def pruefen(roh: dict) -> dict:
    """Prüft die Rohdaten und wandelt Datum und Uhrzeit in Python-Typen um."""
    if not isinstance(roh, dict):
        raise DatenFehler("Datendatei: Objekt erwartet")
    try:
        personen = {p["id"]: {"id": p["id"], "name": _text(p["name"], "Person"), "art": p["art"]} for p in roh["personen"]}
        kinder = [{"id": k["id"], "name": _text(k["name"], "Kind"), "kuerzel": _text(k["kuerzel"], "Kürzel"),
                   "essen": _essen_flag(k.get("essen"), k["id"])}
                  for k in roh["kinder"]]
    except (KeyError, TypeError) as fehler:
        raise DatenFehler(f"Personen oder Kinder unvollständig: {fehler}") from None
    kind_ids = {k["id"] for k in kinder}
    if len(kind_ids) != len(kinder) or kind_ids & personen.keys():
        raise DatenFehler("Kinder und Personen brauchen eindeutige Kennungen")
    for kind in kinder:
        if len(kind["kuerzel"]) > 3:
            raise DatenFehler(f"Kürzel von {kind['id']} ist länger als 3 Zeichen")

    rhythmus = []
    for version in roh.get("wochenrhythmus", []):
        ab = _datum(version.get("gueltig_ab"), "Wochenrhythmus")
        regeln_je_kind = {}
        for kind_id, tage in version.get("kinder", {}).items():
            if kind_id not in kind_ids:
                raise DatenFehler(f"Wochenrhythmus: unbekanntes Kind '{kind_id}'")
            if set(tage) != set(WOCHENTAGE):
                raise DatenFehler(f"Wochenrhythmus {kind_id}: Montag bis Sonntag müssen vollständig sein")
            regeln_je_kind[kind_id] = {}
            for tag, regel in tage.items():
                ort = f"Wochenrhythmus {kind_id}/{tag}"
                if not isinstance(regel.get("kita"), bool):
                    raise DatenFehler(f"{ort}: 'kita' muss true oder false sein")
                eintrag = {"kita": regel["kita"], "essen": bool(regel.get("essen", False))}
                if regel["kita"]:
                    eintrag["bringen"] = _uhrzeit(regel.get("bringen"), ort)
                    eintrag["abholen"] = _uhrzeit(regel.get("abholen"), ort)
                    eintrag["bringt"] = _person(regel.get("bringt"), personen.keys(), ort, leer_erlaubt=True)
                    eintrag["holt"] = _person(regel.get("holt"), personen.keys(), ort, leer_erlaubt=True)
                    if eintrag["abholen"] <= eintrag["bringen"]:
                        raise DatenFehler(f"{ort}: Abholung muss nach dem Bringen liegen")
                regeln_je_kind[kind_id][tag] = eintrag
        eltern = {}
        for person_id, tage in (version.get("eltern") or {}).items():
            ort = f"Arbeitszeiten {person_id}"
            if person_id not in personen or personen[person_id]["art"] != "elternteil":
                raise DatenFehler(f"{ort}: '{person_id}' ist kein Elternteil")
            if not isinstance(tage, dict) or not set(tage) <= set(WOCHENTAGE):
                raise DatenFehler(f"{ort}: Wochentage mo bis so erwartet")
            eltern[person_id] = {}
            for tag in WOCHENTAGE:
                bloecke = tage.get(tag, [])
                if not isinstance(bloecke, list) or len(bloecke) > MAX_ARBEITSBLOECKE:
                    raise DatenFehler(f"{ort}/{tag}: höchstens {MAX_ARBEITSBLOECKE} Arbeitsblöcke")
                geprueft = []
                for block in bloecke:
                    if not isinstance(block, dict):
                        raise DatenFehler(f"{ort}/{tag}: Arbeitsblock ungültig")
                    von, bis = _uhrzeit(block.get("von"), f"{ort}/{tag}"), _uhrzeit(block.get("bis"), f"{ort}/{tag}")
                    if bis <= von:
                        raise DatenFehler(f"{ort}/{tag}: Ende liegt vor dem Beginn")
                    geprueft.append((von, bis))
                geprueft.sort()
                if any(a[1] > b[0] for a, b in zip(geprueft, geprueft[1:])):
                    raise DatenFehler(f"{ort}/{tag}: Arbeitsblöcke überschneiden sich")
                eltern[person_id][tag] = geprueft
        rhythmus.append({"gueltig_ab": ab, "kinder": regeln_je_kind, "eltern": eltern})
    if len({v["gueltig_ab"] for v in rhythmus}) != len(rhythmus):
        raise DatenFehler("Wochenrhythmus: zwei Versionen mit demselben Gültigkeitsbeginn")

    schliesstage = [
        {"datum": _datum(s.get("datum"), "Schließtag"), "bezeichnung": _text(s.get("bezeichnung"), "Schließtag")}
        for s in roh.get("schliesstage", [])
    ]

    ausnahmen = []
    for a in roh.get("ausnahmen", []):
        ort = f"Ausnahme {a.get('id')}"
        art = a.get("art")
        eintrag = {"id": _text(a.get("id"), ort), "art": art, "notiz": _text(a.get("notiz"), ort, pflicht=False)}
        if art in AUSNAHME_ARTEN_KIND:
            if a.get("kind") not in kind_ids:
                raise DatenFehler(f"{ort}: unbekanntes Kind '{a.get('kind')}'")
            eintrag["kind"] = a["kind"]
        elif art in AUSNAHME_ARTEN_PERSON:
            eintrag["person"] = _person(a.get("person"), personen.keys(), ort)
        else:
            raise DatenFehler(f"{ort}: unbekannte Art '{art}'")
        if "datum" in a:
            eintrag["datum"] = _datum(a["datum"], ort)
        elif art in AUSNAHME_ARTEN_KIND or art in AUSNAHME_ARTEN_ZEITRAUM:
            eintrag["von"], eintrag["bis"] = _datum(a.get("von"), ort), _datum(a.get("bis"), ort)
            if eintrag["bis"] < eintrag["von"]:
                raise DatenFehler(f"{ort}: Ende liegt vor dem Beginn")
            if (eintrag["bis"] - eintrag["von"]).days >= MAX_TAGE_ZEITRAUM:
                raise DatenFehler(f"{ort}: Zeitraum ist länger als {MAX_TAGE_ZEITRAUM} Tage")
        else:
            raise DatenFehler(f"{ort}: Datum fehlt")
        for feld in ("bringen", "abholen"):
            if feld in a and art in ("spaeter_bringen", "frueher_abholen", "zustaendigkeit", "nicht_verfuegbar"):
                eintrag[feld] = _uhrzeit(a[feld], ort)
        if art == "laenger_arbeiten" and ("von" not in a or "bis" not in a):
            raise DatenFehler(f"{ort}: Beginn und Ende der zusätzlichen Arbeitszeit angeben")
        if art in ("nicht_verfuegbar", "laenger_arbeiten"):
            if ("von" in a) != ("bis" in a):
                raise DatenFehler(f"{ort}: Beginn und Ende der Uhrzeitspanne gemeinsam angeben")
            if "von" in a:
                eintrag["von"], eintrag["bis"] = _uhrzeit(a["von"], ort), _uhrzeit(a["bis"], ort)
                if eintrag["bis"] <= eintrag["von"]:
                    raise DatenFehler(f"{ort}: Ende liegt vor dem Beginn")
        for feld in ("bringt", "holt"):
            if feld in a:
                eintrag[feld] = _person(a[feld], personen.keys(), ort, leer_erlaubt=True)
        pflicht = {"spaeter_bringen": ("bringen",), "frueher_abholen": ("abholen",)}.get(art, ())
        if any(feld not in eintrag for feld in pflicht):
            raise DatenFehler(f"{ort}: Uhrzeit fehlt")
        if art == "zustaendigkeit" and "bringt" not in eintrag and "holt" not in eintrag:
            raise DatenFehler(f"{ort}: Wer bringt oder holt, fehlt")
        ausnahmen.append(eintrag)

    essen_roh = roh.get("essen", {})
    eintraege, gesehen = [], set()
    for e in essen_roh.get("eintraege", []):
        ort = "Essen"
        if e.get("kind") not in kind_ids:
            raise DatenFehler(f"{ort}: unbekanntes Kind '{e.get('kind')}'")
        eintrag = {
            "kind": e["kind"],
            "datum": _datum(e.get("datum"), ort),
            "abgerufen": _zeitpunkt(e.get("abgerufen"), ort),
            "abruf_fehler": bool(e.get("abruf_fehler", False)),
            "gericht": _text(e.get("gericht"), ort, pflicht=False),
        }
        schluessel = (eintrag["kind"], eintrag["datum"])
        if schluessel in gesehen:
            raise DatenFehler(f"{ort}: doppelter Eintrag für {schluessel[0]} am {schluessel[1]}")
        gesehen.add(schluessel)
        if not eintrag["abruf_fehler"]:
            if e.get("status") not in ANBIETER_STATUS:
                raise DatenFehler(f"{ort}: unbekannter Status '{e.get('status')}'")
            eintrag["status"] = e["status"]
            schliessung = e.get("keine_ausgabe")
            if (e["status"] == "kein_angebot" and isinstance(schliessung, str) and schliessung.startswith("Keine Ausgabe")
                    and len(schliessung) <= 200):
                eintrag["keine_ausgabe"] = schliessung
        if "preis_cent" in e:
            if not isinstance(e["preis_cent"], int) or not 0 <= e["preis_cent"] <= MAX_PREIS_CENT:
                raise DatenFehler(f"{ort}: Preis ungültig")
            eintrag["preis_cent"] = e["preis_cent"]
        # Menüs des Tages aus dem gemeinsamen Bestellkern (Paket 3): angebote und bestelltes Menü. homebase bestellt nur das
        # Standardmenü, erkennt aber ein anderes bestelltes Mittagsmenü als „bestellt“ (Leseregel des Kerns).
        if "angebote" in e:
            angebote = e["angebote"]
            if not isinstance(angebote, list) or len(angebote) > 20 or not all(
                    isinstance(x, dict) and isinstance(x.get("menue"), str) and len(x["menue"]) <= 60
                    and (x.get("preis_cent") is None or (isinstance(x["preis_cent"], int) and 0 <= x["preis_cent"] <= MAX_PREIS_CENT))
                    and (x.get("gericht") is None or (isinstance(x["gericht"], str) and len(x["gericht"]) <= 300))
                    and x.get("stand") in (None, "bestellt", "nicht_bestellt") for x in angebote):
                raise DatenFehler(f"{ort}: Menüs ungültig")
            eintrag["angebote"] = [{"menue": x["menue"], "gericht": x.get("gericht"), "preis_cent": x.get("preis_cent"),
                                    "stand": x.get("stand")} for x in angebote]
            bestellt = e.get("bestellt_menue")
            eintrag["bestellt_menue"] = bestellt if isinstance(bestellt, str) and len(bestellt) <= 60 else None
        if "sim" in e:  # nur Beispieldaten: Verhalten des MensaMax-Simulators
            if e["sim"] not in ("abgelehnt", "keine_antwort"):
                raise DatenFehler(f"{ort}: unbekanntes Simulator-Verhalten '{e['sim']}'")
            eintrag["sim"] = e["sim"]
        eintraege.append(eintrag)
    guthaben = []
    for g in essen_roh.get("guthaben", []):
        if g.get("kind") not in kind_ids or not isinstance(g.get("betrag_cent"), int):
            raise DatenFehler("Guthaben: Kind oder Betrag ungültig")
        guthaben.append({"kind": g["kind"], "betrag_cent": g["betrag_cent"], "abgerufen": _zeitpunkt(g.get("abgerufen"), "Guthaben")})

    kalender = {}
    for k in roh.get("kalender", []):
        ort = f"Kalender {k.get('id')}"
        if k.get("art") not in KALENDER_ARTEN:
            raise DatenFehler(f"{ort}: unbekannte Art '{k.get('art')}'")
        kalender[k["id"]] = {
            "id": k["id"],
            "name": _text(k.get("name"), ort),
            "art": k["art"],
            "person": _person(k.get("person"), personen.keys(), ort, leer_erlaubt=True),
            "abgerufen": _zeitpunkt(k["abgerufen"], ort) if k.get("abgerufen") else None,
            "abruf_fehler": bool(k.get("abruf_fehler", False)),
            "abgedeckt_von": _datum(k.get("abgedeckt_von"), ort),
            "abgedeckt_bis": _datum(k.get("abgedeckt_bis"), ort),
            "unklare_wochen": _unklare_wochen(k.get("unklare_wochen", []), ort),
        }

    termine, termin_ids = [], set()
    for nummer, t in enumerate(roh.get("termine", []), start=1):
        ort = "Termin"
        # Kennung aus dem Kalender; in den Beispieldaten fortlaufend vergeben.
        termin_id = t.get("id", f"t{nummer}")
        if not isinstance(termin_id, str) or not termin_id.replace("-", "").replace("_", "").isalnum() or len(termin_id) > 40:
            raise DatenFehler(f"{ort}: Kennung ungültig")
        if termin_id in termin_ids:
            raise DatenFehler(f"{ort}: doppelte Kennung '{termin_id}'")
        termin_ids.add(termin_id)
        link = t.get("link")
        if link is not None and (not isinstance(link, str) or not link.startswith("https://") or len(link) > 500):
            raise DatenFehler(f"{ort}: Link muss mit https:// beginnen")
        if t.get("kalender") not in kalender:
            raise DatenFehler(f"{ort}: unbekannter Kalender '{t.get('kalender')}'")
        # Jeder Termin braucht die ausdrückliche Angabe, damit ein fehlendes Feld nie unbemerkt
        # einen Titel auf den Familienbildschirm bringt.
        vertraulich = t.get("vertraulich")
        if not isinstance(vertraulich, bool):
            raise DatenFehler(f"{ort}: 'vertraulich' muss true oder false sein")
        beschaeftigt = t.get("beschaeftigt", not t.get("ganztaegig", False))
        if not isinstance(beschaeftigt, bool):
            raise DatenFehler(f"{ort}: 'beschaeftigt' muss true oder false sein")
        eintrag = {"id": termin_id, "dauerhaft": "id" in t, "kalender": t["kalender"], "titel": _text(t.get("titel"), ort), "teilnehmer": [],
                   "vertraulich": vertraulich, "beschaeftigt": beschaeftigt, "link": link}
        for teilnehmer in t.get("teilnehmer", []):
            if teilnehmer not in kind_ids and teilnehmer not in personen:
                raise DatenFehler(f"{ort}: unbekannter Teilnehmer '{teilnehmer}'")
            eintrag["teilnehmer"].append(teilnehmer)
        # Ausdrücklich abgesagte Einladungen (Kalender): Diese Person bindet der Termin nicht.
        eintrag["abgesagt"] = [a for a in t.get("abgesagt", []) if a in kind_ids or a in personen]
        if t.get("ganztaegig"):
            eintrag["ganztaegig"] = True
            eintrag["datum"] = _datum(t.get("datum"), ort)
        else:
            eintrag["start"] = _zeitpunkt(t.get("start"), ort)
            eintrag["ende"] = _zeitpunkt(t.get("ende"), ort)
            ende_nicht_festgelegt = t.get("ende_nicht_festgelegt", False)
            if not isinstance(ende_nicht_festgelegt, bool):
                raise DatenFehler(f"{ort}: 'ende_nicht_festgelegt' muss true oder false sein")
            if ende_nicht_festgelegt:
                eintrag["ende_nicht_festgelegt"] = True
            # In UTC vergleichen, damit ein Termin in der doppelten Stunde der Zeitumstellung gültig bleibt.
            if eintrag["ende"].astimezone(timezone.utc) <= eintrag["start"].astimezone(timezone.utc):
                raise DatenFehler(f"{ort}: Ende liegt vor dem Beginn")
        termine.append(eintrag)

    # Abgesagte Vorkommen von Serien: eigene Liste, nie Termine (kein Konflikt, keine Anwesenheit).
    entfaellt, entfaellt_ids = [], set()
    for a in roh.get("entfaellt", []):
        ort = "Entfällt"
        if not isinstance(a, dict) or a.get("kalender") not in kalender:
            raise DatenFehler(f"{ort}: unbekannter Kalender")
        if not isinstance(a.get("vertraulich"), bool) or not isinstance(a.get("ganztaegig"), bool):
            raise DatenFehler(f"{ort}: 'vertraulich' und 'ganztaegig' müssen true oder false sein")
        a_id = a.get("id")
        if not isinstance(a_id, str) or not a_id.replace("-", "").replace("_", "").isalnum() or len(a_id) > 40 or a_id in entfaellt_ids:
            raise DatenFehler(f"{ort}: Kennung ungültig oder doppelt")
        entfaellt_ids.add(a_id)
        if a["ganztaegig"] != (a.get("start") is None):
            raise DatenFehler(f"{ort}: Uhrzeit nur bei Terminen mit Uhrzeit")
        entfaellt.append({"id": a_id, "kalender": a["kalender"], "titel": _text(a.get("titel"), ort),
                          "vertraulich": a["vertraulich"], "datum": _datum(a.get("datum"), ort), "ganztaegig": a["ganztaegig"],
                          "start": None if a["ganztaegig"] else _uhrzeit(a["start"], ort)})

    return {
        "personen": personen,
        "kinder": kinder,
        "wochenrhythmus": rhythmus,
        "schliesstage": schliesstage,
        "ausnahmen": ausnahmen,
        "essen": {"quelle": _text(essen_roh.get("quelle", "MensaMax"), "Essen"), "eintraege": eintraege, "guthaben": guthaben},
        "kalender": kalender,
        "termine": termine,
        "entfaellt": entfaellt,
        "demo_jetzt": _zeitpunkt(roh["demo_jetzt"], "demo_jetzt") if roh.get("demo_jetzt") else None,
    }


def laden(pfad: Path | str = STANDARD_DATEI) -> dict:
    return pruefen(roh_laden(pfad))


def roh_laden(pfad: Path | str = STANDARD_DATEI) -> dict:
    """Liest die Datei ohne Umwandlung (Grundlage für den Speicher)."""
    try:
        with open(pfad, encoding="utf-8") as datei:
            roh = json.load(datei)
    except OSError as fehler:
        raise DatenFehler(f"Datendatei nicht lesbar: {fehler.strerror}") from None
    except json.JSONDecodeError as fehler:
        raise DatenFehler(f"Datendatei ist kein gültiges JSON (Zeile {fehler.lineno})") from None
    if not isinstance(roh, dict):
        raise DatenFehler("Datendatei: Objekt erwartet")
    return roh
