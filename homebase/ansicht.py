"""Antworten der API für "Heute" und "Woche", getrennt nach Zugang.

Das Küchentablet (Zugang "familie") kann im Alltag alles, was Eltern können (Entscheidung vom 07.12.2026), und sieht
deshalb auch Guthaben, Preise, Notizen zu Ausnahmen der Kinder und die Folgen-Aktionen. Persönliches bleibt am eigenen
Handy: Titel vertraulicher Termine und Notizen zu Ausnahmen der Erwachsenen werden für das Tablet gar nicht erst erzeugt.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from . import regeln
from .regeln import Einstellungen

ELTERN = "eltern"
FAMILIE = "familie"
ROLLEN = (ELTERN, FAMILIE)

WOCHENTAG_NAMEN = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")

ESSEN_TEXT = {
    regeln.BESTELLT: "Bestellt",
    regeln.NICHT_BESTELLT: "Nicht bestellt",
    regeln.KEIN_ANGEBOT: "Noch kein Gericht angezeigt",
    regeln.ABBESTELLT: "Abbestellt",
    regeln.KEIN_ESSEN_GEPLANT: "Kein Essen geplant",
    regeln.UNBEKANNT: "Stand unbekannt",
}
HINWEIS_TEXT = {
    regeln.ABHOLUNG_OFFEN: "Abholung offen",
    regeln.BRINGEN_OFFEN: "Bringen offen",
    regeln.TERMIN_KITAZEIT: "Termin während der Betreuungszeit",
    regeln.ESSEN_FEHLT: "Essen fehlt",
    regeln.MITTAGESSEN_PRUEFEN: "Mittagessen prüfen",
}
HINWEIS_REIHENFOLGE = list(HINWEIS_TEXT)


def uhr(wert) -> str | None:
    return wert.strftime("%H:%M") if wert else None


def zeitpunkt(wert: datetime | None) -> str | None:
    return regeln.lokal(wert).isoformat(timespec="minutes") if wert else None


def datum_lang(tag: date) -> str:
    return f"{WOCHENTAG_NAMEN[tag.weekday()]}, {tag.day}. {MONATE[tag.month - 1]}"


def _name(daten: dict, person_id: str | None) -> str | None:
    if person_id is None:
        return None
    return daten["personen"][person_id]["name"]


def _ausnahme(daten: dict, ausnahme_id: str) -> dict:
    return next(a for a in daten["ausnahmen"] if a["id"] == ausnahme_id)


def termin_sichtbar(daten: dict, termin: dict, rolle: str, person: str | None = None) -> bool:
    if not termin["vertraulich"]:
        return True
    if rolle == FAMILIE:
        return False
    if person is None:  # Kompatibilität vor der Umstellung auf persönliche Konten
        return True
    kal = daten["kalender"][termin["kalender"]]
    if kal["art"] == "persoenlich" and kal.get("person"):
        return kal["person"] == person
    teilnehmer = termin.get("teilnehmer", [])
    return person in teilnehmer or any(k["id"] in teilnehmer for k in daten["kinder"])


def _grund_text(daten: dict, grund: dict, rolle: str, viewer: str | None) -> str:
    """Warum eine Bring- oder Abholaufgabe offen ist. Das Küchentablet erhält nie den persönlichen Anlass."""
    person = _name(daten, grund["person"])
    ganztags = grund["von"] == time.min and grund["bis"] == time.max
    zeit = "" if ganztags else f" {uhr(grund['von'])}–{uhr(grund['bis'])}"
    if grund["art"] == "arbeitszeit":
        return f"{person} arbeitet{zeit} (Wochenrhythmus)"
    if grund["art"] == "termin" and termin_sichtbar(daten, grund, rolle, viewer):
        return f"{person}: {grund['titel']}{zeit}"
    if rolle == ELTERN and viewer in (None, grund["person"]):
        if grund.get("notiz"):
            return f"{person}: {grund['notiz']}{zeit}"
        if grund["art"] == "laenger_arbeiten":
            return f"{person} arbeitet länger{zeit}"
        if grund["art"] == "dienstreise":
            return f"{person} auf Dienstreise"
    return f"{person} nicht verfügbar{zeit}"


# Wort für die Kinderbetreuung in allen Texten (Kita, Schule, Hort heißen für die Oberfläche gleich; Wunsch des Nutzers vom 09.12.2026).
BETREUUNG = "Betreuung"


def _kind_tag(daten, kind, tag, jetzt, einst, rolle, person) -> tuple[dict, list[dict], list[dict]]:
    plan = regeln.gueltiger_plan(daten, kind["id"], tag)
    eintrag = regeln.essen_eintrag(daten, kind["id"], tag)
    essen = regeln.essensstatus(plan, eintrag, jetzt, einst)
    hinweise = []

    essen_info = {
        "status": essen.status,
        "text": ESSEN_TEXT[essen.status],
        "quelle": daten["essen"]["quelle"],
        "abgerufen": zeitpunkt(eintrag["abgerufen"]) if eintrag else None,
        "veraltet": essen.veraltet,
        "abruf_fehler": essen.abruf_fehler,
        "gericht": eintrag.get("gericht") if eintrag and not essen.abruf_fehler else None,
        "hinweis": HINWEIS_TEXT.get(essen.hinweis),
        "hinweis_art": essen.hinweis,
    }
    if eintrag and eintrag.get("keine_ausgabe") and essen.status == regeln.KEIN_ANGEBOT:
        # Schließtag laut MensaMax, nur mit belastbarem Stand (KEIN_ANGEBOT gibt es nur dann): der Grund ist der Status, auch in
        # zugänglichen Namen; die Oberfläche bietet kein Bestellen an. Veraltet bleibt es "Stand unbekannt" ohne Grund.
        essen_info.update(text=eintrag["keine_ausgabe"], keine_ausgabe=True, gericht=None)
    if eintrag and "preis_cent" in eintrag and not essen.abruf_fehler:
        essen_info["preis_cent"] = eintrag["preis_cent"]
    if essen.hinweis:
        grund = {
            regeln.ESSEN_FEHLT: (
                f"{BETREUUNG} und Essen sind geplant, die Bestellung wurde laut Anbieter abbestellt."
                if essen.status == regeln.ABBESTELLT
                else f"{BETREUUNG} und Essen sind geplant, laut Anbieter ist nichts bestellt."
            ),
            regeln.MITTAGESSEN_PRUEFEN: (
                essen.grund if essen.grund
                else "Der letzte Abruf ist fehlgeschlagen." if essen.abruf_fehler
                else "Der Stand ist zu alt." if essen.veraltet
                else "Kein Essen geplant, aber eine Bestellung liegt vor." if essen.status == regeln.BESTELLT
                else "Für diesen Tag liegt kein Stand vor."
            ),
        }[essen.hinweis]
        hinweise.append({"art": essen.hinweis, "kind": kind["id"], "text": HINWEIS_TEXT[essen.hinweis], "detail": grund})

    info = {
        "id": kind["id"],
        "name": kind["name"],
        "kuerzel": kind["kuerzel"],
        "essen_aktiv": kind.get("essen", True),
        "plan_bekannt": plan.plan_bekannt,
        "kita": plan.kita,
        "abwesend": None,
        "bringen": None,
        "abholen": None,
        "essen": essen_info,
    }
    if plan.schliesstag:
        info["abwesend"] = plan.schliesstag
    elif plan.krank:
        info["abwesend"] = "Krank · bleibt zu Hause"
        # Ein Krankheitsgrund ist privat und bleibt in der Elternansicht, nie auf dem Küchentablet (FAMILIENALLTAG-REGELN).
        notiz = _ausnahme(daten, plan.krank_ausnahme).get("notiz") if rolle == ELTERN else None
        if notiz:
            info["abwesend_notiz"] = notiz
    elif not plan.plan_bekannt:
        info["abwesend"] = "Kein Wochenrhythmus hinterlegt"

    if plan.kita:
        ausnahmen = [_ausnahme(daten, a) for a in plan.abweichungen]

        def betrifft(zeit_feld: str, person_feld: str) -> list[dict]:
            # Nur die wirksamen Ausnahmen: je Feld (Uhrzeit, Person) gilt die zuletzt angewandte, wie in regeln.gueltiger_plan.
            # Notizen überschriebener Uhrzeiten oder Personen erscheinen so nicht an der aktuellen Angabe.
            wirksam = []
            for feld in (zeit_feld, person_feld):
                letzte = next((a for a in reversed(ausnahmen) if feld in a), None)
                if letzte is not None and letzte not in wirksam:
                    wirksam.append(letzte)
            return [a for a in ausnahmen if any(a is w for w in wirksam)]

        def notiz(liste: list[dict]) -> str | None:
            return " · ".join(a["notiz"] for a in liste if a.get("notiz")) or None

        # Je Bringen und Abholen nur die Notizen der Ausnahmen, die genau das ändern (Wochenzeile am Handy).
        bringen_aus, abholen_aus = betrifft("bringen", "bringt"), betrifft("abholen", "holt")
        info["bringen"] = {"zeit": uhr(plan.bringen), "person": _name(daten, plan.bringt), "offen": plan.bringen_offen,
                           "abweichung": bool(bringen_aus), "notiz": notiz(bringen_aus)}
        info["abholen"] = {"zeit": uhr(plan.abholen), "person": _name(daten, plan.holt), "offen": plan.abholung_offen,
                           "abweichung": bool(abholen_aus), "notiz": notiz(abholen_aus)}
        verzicht = [a for a in ausnahmen if a.get("art") == "essen_verzicht"]
        if verzicht:
            info["essen_verzicht"] = {"notiz": notiz(verzicht)}
        info["abweichung_notiz"] = notiz(ausnahmen)
        for art, offen, zeit, wegen in (
            (regeln.BRINGEN_OFFEN, plan.bringen_offen, plan.bringen, plan.bringen_offen_wegen),
            (regeln.ABHOLUNG_OFFEN, plan.abholung_offen, plan.abholen, plan.abholung_offen_wegen),
        ):
            if offen:
                detail = _grund_text(daten, wegen, rolle, person) if wegen else "Niemand ist eingetragen."
                vorlaeufig = _vorlaeufig_text(daten, wegen.get("kalender") if wegen else None, tag, jetzt, einst)
                if vorlaeufig:
                    detail += f" – {vorlaeufig}"
                hinweis = {"art": art, "kind": kind["id"], "text": f"{uhr(zeit)} · {HINWEIS_TEXT[art]}", "detail": detail}
                # Übernahme festlegen: vorausgefüllte Ausnahme "Wer bringt oder holt, ändert sich".
                hinweis["aktion"] = {"art": "zustaendigkeit", "kind": kind["id"], "datum": tag.isoformat(),
                                     "feld": "holt" if art == regeln.ABHOLUNG_OFFEN else "bringt"}
                _als_vorlaeufig_markieren(hinweis, vorlaeufig)
                hinweise.append(hinweis)
        # Kindertermine in der Kita-Zeit: nur ein Hinweis, der Plan ändert sich erst durch eine Ausnahme.
        for von, bis, termin in regeln.termine_in_kitazeit(daten, plan):
            titel = termin["titel"] if termin_sichtbar(daten, termin, rolle, person) else "Privater Termin"
            hinweis = {"art": regeln.TERMIN_KITAZEIT, "kind": kind["id"],
                       "text": f"{uhr(von)}–{uhr(bis)} · {HINWEIS_TEXT[regeln.TERMIN_KITAZEIT]}",
                       "detail": f"{titel}: Bringen oder Abholen anpassen?"}
            vorlaeufig = _vorlaeufig_text(daten, termin.get("kalender"), tag, jetzt, einst)
            if vorlaeufig:
                hinweis["detail"] = f"{titel}: Bringen oder Abholen anpassen? – {vorlaeufig}"
            spaeter = von <= plan.bringen
            hinweis["aktion"] = {"art": "spaeter_bringen" if spaeter else "frueher_abholen", "kind": kind["id"],
                                 "datum": tag.isoformat(), "uhrzeit": uhr(bis if spaeter else von)}
            _als_vorlaeufig_markieren(hinweis, vorlaeufig)
            hinweise.append(hinweis)
    aufgaben = _meine_aufgaben(daten, kind, plan, person) if person else []
    return info, hinweise, aufgaben


def _meine_aufgaben(daten, kind, plan, person) -> list[dict]:
    standard = regeln.regelplan(daten, kind["id"], plan.datum)
    ergebnis = []
    for feld, zeit_feld, wegen_feld, aktion in (
        ("bringt", "bringen", "bringen_offen_wegen", "Bringen"),
        ("holt", "abholen", "abholung_offen_wegen", "Abholen"),
    ):
        vorher, jetzt = getattr(standard, feld), getattr(plan, feld)
        alte_zeit = getattr(standard, zeit_feld)
        zeit = getattr(plan, zeit_feld)
        konflikt = getattr(plan, wegen_feld)
        if person not in (vorher, jetzt, (konflikt or {}).get("person")):
            continue
        if jetzt == person:
            text = "Du bringst" if aktion == "Bringen" else "Du holst ab"
            if vorher != person:
                zusatz = "Du übernimmst heute."
            elif alte_zeit != zeit:
                zusatz = f"Geänderte Uhrzeit (sonst {uhr(alte_zeit)})."
            else:
                zusatz = None
        elif not plan.kita:
            text, zusatz = f"{aktion} entfällt", f"Das Kind geht an diesem Tag nicht in die {BETREUUNG}."
        elif jetzt is None:
            text = "Bringen offen" if aktion == "Bringen" else "Abholung offen"
            zusatz = "Bitte die Zuständigkeit klären."
        else:
            name = _name(daten, jetzt)
            text = f"{name} bringt" if aktion == "Bringen" else f"{name} holt ab"
            zusatz = "Übernimmt deine Aufgabe."
        ergebnis.append({"kind": kind["name"], "zeit": uhr(zeit), "text": text, "aenderung": zusatz,
                         "offen": plan.kita and jetzt is None})
    return ergebnis


def persoenliche_aenderungen(
    daten: dict, start: date, anzahl: int, jetzt: datetime, einst: Einstellungen, person: str,
) -> dict[str, list[str]]:
    """Eigene Änderungen und unklare Tage getrennt melden, ohne Aufgaben- oder Termindetails."""
    tage, unklar = [], []
    for offset in range(anzahl):
        datum = start + timedelta(days=offset)
        plaene = [(kind, regeln.gueltiger_plan(daten, kind["id"], datum)) for kind in daten["kinder"]]
        if any(aufgabe["aenderung"] for kind, plan in plaene for aufgabe in _meine_aufgaben(daten, kind, plan, person)):
            tage.append(datum.isoformat())
        kalender_unvollstaendig = any(plan.kita for _, plan in plaene) and any(
            regeln.kalenderstand(kal, datum, jetzt, einst) != regeln.AKTUELL for kal in daten["kalender"].values()
        )
        if kalender_unvollstaendig or any(not plan.plan_bekannt for _, plan in plaene):
            unklar.append(datum.isoformat())
    return {"tage": tage, "unklar": unklar}


def _vorlaeufig_text(daten, kalender_id, tag, jetzt, einst) -> str | None:
    """Stammt ein Grund aus einem veralteten Kalenderstand, ist er nur vorläufig: der Termin kann sich geändert haben."""
    if not kalender_id or kalender_id not in daten["kalender"]:
        return None
    kal = daten["kalender"][kalender_id]
    if regeln.kalenderstand(kal, tag, jetzt, einst) != regeln.VERALTET:
        return None
    stand = regeln.lokal(kal["abgerufen"]).strftime("%d.%m. %H:%M")
    return f"vorläufig: {kal['name']} ist veraltet (Stand {stand})"


def _als_vorlaeufig_markieren(hinweis: dict, vorlaeufig: str | None) -> None:
    """Markiert Hinweis und vorausgefüllte Aktion, damit Woche und Formular den veralteten Stand nennen."""
    if not vorlaeufig:
        return
    hinweis["vorlaeufig"] = True
    if "aktion" in hinweis:
        hinweis["aktion"]["vorlaeufig"] = "1"


def _termine(daten, tag, jetzt, einst, rolle, person) -> tuple[list[dict], list[dict]]:
    staende = []
    for kal in daten["kalender"].values():
        stand = regeln.kalenderstand(kal, tag, jetzt, einst)
        staende.append({"id": kal["id"], "name": kal["name"], "stand": stand, "abgerufen": zeitpunkt(kal["abgerufen"])})
    stand_je_kalender = {s["id"]: s["stand"] for s in staende}

    termine = []
    for termin in regeln.termine_am(daten, tag):
        kal = daten["kalender"][termin["kalender"]]
        if stand_je_kalender[kal["id"]] == regeln.STAND_UNBEKANNT:
            continue
        # Im Kalender als vertraulich markierte Termine sieht der Familienbildschirm nur neutral (E2).
        vertraulich = termin["vertraulich"]
        personen = [
            _name(daten, t) if t in daten["personen"] else next(k["name"] for k in daten["kinder"] if k["id"] == t)
            for t in termin["teilnehmer"]
        ]
        if kal["art"] == "grosseltern" and not personen:
            personen = [_name(daten, kal["person"])]
        sichtbar = termin_sichtbar(daten, termin, rolle, person)
        eintrag = {
            "titel": termin["titel"] if sichtbar else "Privater Termin",
            "ganztaegig": termin.get("ganztaegig", False),
            "start": uhr(regeln.lokal(termin["start"]).timetz()) if "start" in termin else None,
            "ende": uhr(regeln.lokal(termin["ende"]).timetz()) if "ende" in termin else None,
            "kalender": kal["name"],
            "kalender_art": kal["art"],
            "personen": personen,
            "vertraulich": vertraulich,
            "stand": stand_je_kalender[kal["id"]],
        }
        if person:
            eintrag["kalender_id"] = kal["id"]
            if termin.get("ende_nicht_festgelegt"):
                eintrag["ende_nicht_festgelegt"] = True
        if sichtbar:
            # Die Kennung braucht nur das Umplanen (Umplanen); sie kann den Anlass verraten (z. B. "termin-kinderarzt").
            eintrag["id"] = termin["id"]
            einzeltag = "start" in termin and regeln.lokal(termin["start"]).date() == regeln.lokal(termin["ende"]).date()
            eintrag["link"] = termin.get("link")
            # Umplanen nur mit dauerhafter Kennung aus dem Kalender (sonst ginge die Verschiebung verloren).
            eintrag["umplanbar"] = einzeltag and termin.get("dauerhaft", False)
            if einzeltag:
                eintrag["datum"] = regeln.lokal(termin["start"]).date().isoformat()
        termine.append(eintrag)
    return termine, staende


def _entfaellt(daten, tag, stand_je_kalender, rolle, person) -> list[dict]:
    """Abgesagte Serienvorkommen des Tages als fertiger Text. Nur mit aktuellem Stand des Kalenders für diesen Tag (kein
    Abruffehler, im abgerufenen Zeitraum, Woche lesbar, nicht veraltet): sonst keine Aussage, auch nicht als "entfällt",
    denn nach dem Abruf kann die Absage aufgehoben sein (AGENTS.md: veralteter Stand ist "Stand unbekannt"). Der Familienbildschirm
    erhält vertrauliche Serien nur als "Privater Termin entfällt", nie mit Titel."""
    liste = []
    for a in daten.get("entfaellt", []):
        stand = stand_je_kalender.get(a["kalender"], regeln.STAND_UNBEKANNT)
        if a["datum"] != tag or stand != regeln.AKTUELL:
            continue
        uhrzeit = uhr(a["start"]) if a["start"] else None
        if not termin_sichtbar(daten, a, rolle, person):
            text = "Privater Termin entfällt"
        else:
            text = f"Entfällt: {a['titel']}"
        liste.append({"text": text + (f" ({uhrzeit})" if uhrzeit else ""), "start": uhrzeit, "ganztaegig": a["ganztaegig"],
                      "kalender": daten["kalender"][a["kalender"]]["name"]})
    return sorted(liste, key=lambda x: (not x["ganztaegig"], x["start"] or "", x["text"]))


def tag(daten: dict, tag_: date, jetzt: datetime, einst: Einstellungen, rolle: str, person: str | None = None) -> dict:
    if rolle not in ROLLEN:
        raise ValueError("unbekannte Rolle")
    kinder, hinweise, meine_aufgaben = [], [], []
    for kind in daten["kinder"]:
        info, kind_hinweise, aufgaben = _kind_tag(daten, kind, tag_, jetzt, einst, rolle, person)
        kinder.append(info)
        hinweise.extend(kind_hinweise)
        meine_aufgaben.extend(aufgaben)
    hinweise.sort(key=lambda h: HINWEIS_REIHENFOLGE.index(h["art"]))
    termine, kalender = _termine(daten, tag_, jetzt, einst, rolle, person)
    heute = regeln.lokal(jetzt).date()
    return {
        "datum": tag_.isoformat(),
        "titel": datum_lang(tag_),
        "wochentag": WOCHENTAG_NAMEN[tag_.weekday()],
        "ist_heute": tag_ == heute,
        "ist_morgen": tag_ == heute + timedelta(days=1),
        "kinder": kinder,
        "hinweise": hinweise,
        "termine": termine,
        "entfaellt": _entfaellt(daten, tag_, {k["id"]: k["stand"] for k in kalender}, rolle, person),
        "kalender": kalender,
        **({"meine_aufgaben": sorted(meine_aufgaben, key=lambda a: a["zeit"] or "00:00")} if person else {}),
    }


def guthaben(daten: dict) -> list[dict]:
    namen = {k["id"]: k["name"] for k in daten["kinder"]}
    return [
        {"kind": g["kind"], "name": namen[g["kind"]], "betrag_cent": g["betrag_cent"], "abgerufen": zeitpunkt(g["abgerufen"])}
        for g in daten["essen"]["guthaben"]
    ]


def rahmen(daten: dict, jetzt: datetime, rolle: str) -> dict:
    antwort = {
        "rolle": rolle,
        "jetzt": zeitpunkt(jetzt),
        "heute": regeln.lokal(jetzt).date().isoformat(),
        "beispieldaten": True,
    }
    antwort["guthaben"] = guthaben(daten)
    return antwort


def tagesansicht(daten, tag_, jetzt, einst, rolle, person=None) -> dict:
    antwort = rahmen(daten, jetzt, rolle)
    antwort["person"] = person  # für welchen Zugang die Antwort gilt (die Oberfläche gleicht sie vor dem Speichern ab)
    antwort["tag"] = tag(daten, tag_, jetzt, einst, rolle, person)
    antwort["morgen"] = tag(daten, tag_ + timedelta(days=1), jetzt, einst, rolle, person)
    return antwort


def wochenansicht(daten, tag_, jetzt, einst, rolle, person=None) -> dict:
    start = regeln.wochenanfang(tag_)
    antwort = rahmen(daten, jetzt, rolle)
    antwort["person"] = person
    antwort["start"] = start.isoformat()
    antwort["ende"] = (start + timedelta(days=6)).isoformat()
    antwort["tage"] = [tag(daten, start + timedelta(days=i), jetzt, einst, rolle, person) for i in range(7)]
    return antwort


# ---------- Vorschau einer Ausnahme (Etappe B, nur Anzeige) ----------
def _aufgabe(info: dict | None) -> tuple | None:
    if not info:
        return None
    return (info["zeit"], info["person"], info["offen"])


def _aufgabe_text(info: dict | None) -> str:
    if not info:
        return "keine"
    return f"{info['zeit']} · {'offen' if info['offen'] else info['person']}"


def ausnahme_tage(ausnahme: dict) -> list[date]:
    if "datum" in ausnahme:
        return [ausnahme["datum"]]
    return [ausnahme["von"] + timedelta(days=i) for i in range((ausnahme["bis"] - ausnahme["von"]).days + 1)]


def _frist_text(tag_: date, aktion: str, jetzt: datetime, einst: Einstellungen) -> str:
    """Bis wann bestellt bzw. abbestellt werden kann – oder dass die Frist fehlt oder abgelaufen ist."""
    grenze = regeln.frist(tag_, getattr(einst, f"{aktion}_tage_vorher"), getattr(einst, f"{aktion}_bis"))
    wort = "Abbestellen" if aktion == "abbestellen" else "Bestellen"
    if grenze is None:
        return f"{wort[:-2]}frist ist nicht hinterlegt (Profil → Einstellungen)."
    zeitpunkt = f"{WOCHENTAG_NAMEN[grenze.weekday()]}, {grenze.day}.{grenze.month}. {uhr(grenze.timetz())}"
    if regeln.frist_abgelaufen(jetzt, grenze):
        return f"{wort[:-2]}frist abgelaufen ({zeitpunkt}); bitte mit der Betreuung klären."
    return f"{wort} möglich bis {zeitpunkt}."


def essen_in_bearbeitung(antwort: dict, laufend: set[tuple[str, str]], unklar: set[tuple[str, str]] = frozenset()) -> dict:
    """Kennzeichnet Essen, für die gerade ein Auftrag läuft, als "Stand unbekannt" (statt des alten Stands)
    und ersetzt deren Essenshinweis. Erst das gespeicherte Ergebnis zeigt wieder einen bestätigten Stand."""
    if not laufend and not unklar:
        return antwort

    def besuchen(wert):
        if isinstance(wert, list):
            for x in wert:
                besuchen(x)
            return
        if not isinstance(wert, dict):
            return
        if isinstance(wert.get("datum"), str) and isinstance(wert.get("kinder"), list):
            for kind in wert["kinder"]:
                if "essen" not in kind or (kind["id"], wert["datum"]) not in laufend | unklar:
                    continue
                offen = (kind["id"], wert["datum"]) in unklar  # nach dem Senden nicht bestätigt (Neustart, Verbindung)
                kind["essen"] = {**kind["essen"], "status": regeln.UNBEKANNT,
                                 "text": "Auftrag unklar – Stand unbekannt" if offen else "Auftrag läuft – Stand unbekannt",
                                 "hinweis": "Mittagessen prüfen", "hinweis_art": regeln.MITTAGESSEN_PRUEFEN,
                                 "in_bearbeitung": True}
                if isinstance(wert.get("hinweise"), list):
                    wert["hinweise"] = [h for h in wert["hinweise"]
                                        if not (h.get("kind") == kind["id"] and "essen" in h.get("text", "").lower())]
                    wert["hinweise"].append({"art": regeln.MITTAGESSEN_PRUEFEN, "kind": kind["id"], "text": "Mittagessen prüfen",
                                             "detail": ("Eine Bestellung oder Abbestellung ist bei MensaMax nicht bestätigt – Stand unbekannt. "
                                                        "Bitte in MensaMax prüfen; homebase liest beim nächsten Abruf nach.") if offen
                                             else "Ein Essensauftrag wird gerade verarbeitet – Stand unbekannt."})
        for x in wert.values():
            besuchen(x)

    besuchen(antwort)
    return antwort


def frist_regel(aktion: str, einst: Einstellungen) -> str | None:
    """Die hinterlegte Kita-Frist als Satz, z. B. "Bestellfrist: 1 Tag vorher bis 08:14 Uhr." """
    tage, bis = getattr(einst, f"{aktion}_tage_vorher"), getattr(einst, f"{aktion}_bis")
    if tage is None or bis is None:
        return None
    vorlauf = "am selben Tag" if tage == 0 else "1 Tag vorher" if tage == 1 else f"{tage} Tage vorher"
    return f"{'Abbestellfrist' if aktion == 'abbestellen' else 'Bestellfrist'}: {vorlauf} bis {uhr(bis)} Uhr."


def vorschau(vorher: dict, nachher: dict, tage: list[date], jetzt: datetime, einst: Einstellungen, betrachter: str | None = None,
             rolle: str = ELTERN) -> dict:
    """Was sich je Tag durch eine Ausnahme ändert. Es wird nichts gebucht, abgesagt oder versendet."""
    ergebnis = []
    for tag_ in tage:
        a = tag(vorher, tag_, jetzt, einst, rolle, betrachter)
        b = tag(nachher, tag_, jetzt, einst, rolle, betrachter)
        zeilen = []
        for ka, kb in zip(a["kinder"], b["kinder"]):
            name = kb["name"]
            if (ka["kita"], ka["abwesend"]) != (kb["kita"], kb["abwesend"]):
                wort_betreuung = BETREUUNG
                zeilen.append(f"{name}: {kb['abwesend'] or (f'{wort_betreuung} wie geplant' if kb['kita'] else f'keine {wort_betreuung}')}")
            for feld, wort in (("bringen", "Bringen"), ("abholen", "Abholen")):
                if kb["kita"] and _aufgabe(ka[feld]) != _aufgabe(kb[feld]):
                    zeilen.append(f"{name}: {wort} {_aufgabe_text(kb[feld])} (bisher {_aufgabe_text(ka[feld])})")
            ea, eb = ka["essen"], kb["essen"]
            kita_entfaellt = ka["kita"] and not kb["kita"]
            if (ea["status"], ea["hinweis_art"]) != (eb["status"], eb["hinweis_art"]) or (kita_entfaellt and eb["status"] == regeln.BESTELLT):
                if eb["status"] == regeln.BESTELLT and not kb["kita"]:
                    zeilen.append(f"{name}: Mittagessen ist bestellt. Bitte abbestellen (Organisieren → Essen; "
                                  f"in Etappe B nur als Simulation, sonst direkt in MensaMax). "
                                  f"{_frist_text(tag_, 'abbestellen', jetzt, einst)}")
                else:
                    zeile = f"{name}: Mittagessen – {eb['text']}{(' · ' + eb['hinweis']) if eb['hinweis'] else ''}"
                    if eb["hinweis_art"] == regeln.ESSEN_FEHLT:
                        zeile += f". {_frist_text(tag_, 'bestellen', jetzt, einst)}"
                    zeilen.append(zeile)
        vorher_hinweise = {(h["kind"], h["text"]): h for h in a["hinweise"]}
        namen = {k["id"]: k["name"] for k in b["kinder"]}
        offen = []  # neu zu klärende Punkte mit ihrer Aktion: Die Oberfläche bietet danach „Wer übernimmt?“ an
        for h in b["hinweise"]:
            frueher = vorher_hinweise.get((h["kind"], h["text"]))
            if frueher is None:
                zeilen.append(f"Neu zu klären: {namen[h['kind']]} · {h['text']} ({h['detail']})")
            elif frueher.get("detail") != h.get("detail"):
                # Bleibt offen, aber aus neuem Grund (z. B. die gewählte Vertretung ist ebenfalls verhindert).
                zeilen.append(f"Neu zu klären: {namen[h['kind']]} · {h['text']} – weiterhin offen, jetzt wegen: {h['detail']}")
            else:
                continue
            if h.get("aktion"):
                offen.append({"kind": h["kind"], "name": namen[h["kind"]], "text": h["text"], "aktion": dict(h["aktion"])})
        nachher_hinweise = {(h["kind"], h["text"]) for h in b["hinweise"]}
        for h in a["hinweise"]:
            if (h["kind"], h["text"]) not in nachher_hinweise:
                zeilen.append(f"Erledigt: {namen[h['kind']]} · {h['text']}")
        # Ausdrücklich eingetragene Bring- oder Abholdienste während der eigenen Arbeitszeit.
        for kind in nachher["kinder"]:
            pa = regeln.gueltiger_plan(vorher, kind["id"], tag_)
            pb = regeln.gueltiger_plan(nachher, kind["id"], tag_)
            # Richtung homebase -> Kalender (ab Etappe E): Eintrag für die übernehmende Person.
            for person, zeit, ausdruecklich, wort, vorher_gleich in (
                (pb.bringt, pb.bringen, pb.bringt_ausdruecklich, "bringen", (pa.bringt, pa.bringen) == (pb.bringt, pb.bringen)),
                (pb.holt, pb.abholen, pb.holt_ausdruecklich, "abholen", (pa.holt, pa.abholen) == (pb.holt, pb.abholen)),
            ):
                if pb.kita and person and zeit and ausdruecklich and not vorher_gleich:
                    zeilen.append(f"Kalender {_name(nachher, person)}: „{kind['name']} {wort} {uhr(zeit)}“ wird eingetragen, "
                                  "sobald die Kalenderanbindung freigegeben ist (noch nicht aktiv).")
            for person, zeit, wort, vorher_gleich in (
                (pb.bringt, pb.bringen, "bringt", (pa.bringt, pa.bringen) == (pb.bringt, pb.bringen)),
                (pb.holt, pb.abholen, "holt", (pa.holt, pa.abholen) == (pb.holt, pb.abholen)),
            ):
                if not pb.kita or person is None or zeit is None or vorher_gleich:
                    continue
                for von, bis in regeln.arbeitsbloecke(nachher, person, tag_):
                    if von <= zeit < bis:
                        zeilen.append(f"{_name(nachher, person)} {wort} {kind['name']} um {uhr(zeit)} "
                                      f"während der Arbeitszeit {uhr(von)}–{uhr(bis)}: Abwesenheit mit der Arbeit klären.")
        if zeilen:
            ergebnis.append({"datum": tag_.isoformat(), "titel": datum_lang(tag_), "aenderungen": zeilen, **({"offen": offen} if offen else {})})
    return {"tage": ergebnis, "anzahl": sum(len(t["aenderungen"]) for t in ergebnis)}


# ---------- Bestellen und Abbestellen für einen Zeitraum oder einzelne Tage (MensaMax-Simulator) ----------
MAX_BESTELLTAGE = 92


def zeitraum_paare(kinder: list[str], von: date, bis: date, wochentage: list[str]) -> list[tuple[str, date]]:
    return [(k, von + timedelta(days=i)) for k in kinder for i in range((bis - von).days + 1)
            if regeln.wochentag_kuerzel(von + timedelta(days=i)) in wochentage]


def bestell_vorschau(daten: dict, paare: list[tuple[str, date]], jetzt: datetime, einst: Einstellungen,
                     aktion: str = "bestellen", echt: bool = False, frist_gemeldet: frozenset = frozenset()) -> dict:
    """Welche Essen zu bestellen bzw. abzubestellen wären, je Kind, mit Preis und Grund für Auslassungen.

    echt=True (Buchen bei echtem MensaMax): Bestellt wird nur, was MensaMax als Gericht mit bekanntem Preis anzeigt; ohne Gericht
    oder Preis ist ein Klick nicht möglich bzw. nicht prüfbar."""
    if aktion == "abbestellen":
        return _abbestell_vorschau(daten, paare, jetzt, einst, frist_gemeldet)
    namen = {k["id"]: k["name"] for k in daten["kinder"]}
    reihenfolge = [k["id"] for k in daten["kinder"]]
    ergebnis = []
    for kind_id in [k for k in reihenfolge if any(p[0] == k for p in paare)]:
        tage, summe, ohne_preis = [], 0, 0
        zaehler = {"bestellen": 0, "bestellt": 0, "pruefen": 0, "ausgelassen": 0}
        kind_daten = next((k for k in daten["kinder"] if k["id"] == kind_id), {})
        kind_essen = kind_daten.get("essen", True)
        for tag_ in sorted({t for k, t in paare if k == kind_id}):
            plan = regeln.gueltiger_plan(daten, kind_id, tag_)
            eintrag = regeln.essen_eintrag(daten, kind_id, tag_)
            essen = regeln.essensstatus(plan, eintrag, jetzt, einst)
            grenze = regeln.frist(tag_, einst.bestellen_tage_vorher, einst.bestellen_bis)
            if regeln.tag_vergangen(tag_, jetzt):
                art, text = "pruefen", "Tag liegt in der Vergangenheit – keine Änderung mehr möglich"
            elif not plan.plan_bekannt:
                art, text = "pruefen", "kein Wochenrhythmus hinterlegt"
            elif not plan.essen_geplant:
                grund = plan.schliesstag or ("krank" if plan.krank else f"keine {BETREUUNG}" if not plan.kita
                                         else "Essen wird für dieses Kind nicht über MensaMax bestellt" if not kind_essen else "isst nicht mit")
                art, text = "ausgelassen", grund
            elif essen.status == regeln.BESTELLT:
                art, text = "bestellt", "schon bestellt"
            elif essen.status == regeln.UNBEKANNT:
                art, text = "pruefen", "Stand unbekannt – vorher in MensaMax prüfen"
            elif essen.status == regeln.KEIN_ANGEBOT and eintrag and eintrag.get("keine_ausgabe"):
                # Schließtag laut MensaMax mit belastbarem Stand (veraltet wäre er oben "Stand unbekannt"): ausgelassen, mit Grund.
                art, text = "ausgelassen", eintrag["keine_ausgabe"]
            elif plan.essen_unklar:
                art, text = "pruefen", "Betreuungszeit geändert: zur Mittagszeit nicht in der Betreuung – bitte entscheiden"
            elif grenze is not None and regeln.frist_abgelaufen(jetzt, grenze):
                art, text = "pruefen", "Bestellfrist abgelaufen"
            elif echt and essen.status == regeln.KEIN_ANGEBOT:
                art, text = "pruefen", "MensaMax bietet für diesen Tag noch kein Menü an – Bestellen nicht möglich"
            elif echt and (eintrag is None or eintrag.get("preis_cent") is None):
                art, text = "pruefen", "Preis in MensaMax nicht erkennbar – bitte dort prüfen"
            else:
                art = "bestellen"
                text = "noch kein Gericht angezeigt, Bestellen möglich" if essen.status == regeln.KEIN_ANGEBOT else "wird bestellt"
                preis = eintrag.get("preis_cent") if eintrag else None
                if preis is None:
                    ohne_preis += 1
                else:
                    summe += preis
            zaehler[art] += 1
            preis_tag = eintrag.get("preis_cent") if eintrag else None
            tage.append({"datum": tag_.isoformat(), "titel": datum_lang(tag_), "art": art, "text": text, "preis_cent": preis_tag,
                         "frist": _frist_text(tag_, "bestellen", jetzt, einst) if grenze is not None else None})
        ergebnis.append({"kind": kind_id, "name": namen[kind_id], "summe_cent": summe, "ohne_preis": ohne_preis,
                         **zaehler, "tage": tage})
    return {
        "kinder": ergebnis,
        "anzahl": sum(k["bestellen"] for k in ergebnis),
        "summe_cent": sum(k["summe_cent"] for k in ergebnis),
        "ohne_preis": sum(k["ohne_preis"] for k in ergebnis),
        "frist_bekannt": einst.bestellen_tage_vorher is not None,
        "frist_regel": frist_regel("bestellen", einst),
        "aktion": "bestellen",
    }


def _abbestell_vorschau(daten: dict, paare: list[tuple[str, date]], jetzt: datetime, einst: Einstellungen,
                        frist_gemeldet: frozenset = frozenset()) -> dict:
    """Abbestellen ist unabhängig vom Kita-Plan möglich (z. B. Urlaub); nur bestellte Essen zählen.

    frist_gemeldet: (Kind, ISO-Datum), für die MensaMax beim letzten Abbestellen „Bestellfrist ist bereits abgelaufen“ gemeldet hat
    (speicher.frist_gemeldet). Sie gelten auch ohne hinterlegte Bestellfrist als „Bestellfrist vorbei“."""
    namen = {k["id"]: k["name"] for k in daten["kinder"]}
    reihenfolge = [k["id"] for k in daten["kinder"]]
    ergebnis = []
    for kind_id in [k for k in reihenfolge if any(p[0] == k for p in paare)]:
        tage, summe, ohne_preis = [], 0, 0
        zaehler = {"abbestellen": 0, "pruefen": 0, "ausgelassen": 0}
        for tag_ in sorted({t for k, t in paare if k == kind_id}):
            eintrag = regeln.essen_eintrag(daten, kind_id, tag_)
            grenze = regeln.frist(tag_, einst.abbestellen_tage_vorher, einst.abbestellen_bis)
            preis = eintrag.get("preis_cent") if eintrag else None
            # Maßgeblich ist allein der Stand des Anbieters, nicht der Kita-Plan: ohne belastbaren
            # Stand (fehlt, Abruffehler, zu alt) bleibt der Tag "zu prüfen".
            max_alter = timedelta(hours=einst.mensamax_max_alter_stunden)
            if regeln.tag_vergangen(tag_, jetzt):
                art, text = "pruefen", "Tag liegt in der Vergangenheit – keine Änderung mehr möglich"
            elif eintrag is None or eintrag["abruf_fehler"] or regeln.ist_veraltet(eintrag["abgerufen"], jetzt, max_alter):
                art, text = "pruefen", "Stand unbekannt – vorher in MensaMax prüfen"
            elif eintrag.get("status") != regeln.BESTELLT:
                art, text = "ausgelassen", "nichts bestellt"
            elif grenze is not None and regeln.frist_abgelaufen(jetzt, grenze):
                art, text = "pruefen", "Abbestellfrist abgelaufen"
            else:
                art, text = "abbestellen", "wird abbestellt"
                if preis is None:
                    ohne_preis += 1
                else:
                    summe += preis
            zaehler[art] += 1
            # Ist die Bestellfrist schon vorbei, fragt MensaMax beim Stornieren nach (danach kein erneutes Bestellen): Die
            # Bestätigung in homebase nennt das vorher (docs/mensamax-buchen.md).
            best_grenze = regeln.frist(tag_, einst.bestellen_tage_vorher, einst.bestellen_bis)
            tage.append({"datum": tag_.isoformat(), "titel": datum_lang(tag_), "art": art, "text": text, "preis_cent": preis,
                         "frist": _frist_text(tag_, "abbestellen", jetzt, einst) if grenze is not None else None,
                         "bestellfrist_vorbei": art == "abbestellen" and (
                             (best_grenze is not None and regeln.frist_abgelaufen(jetzt, best_grenze))
                             or (kind_id, tag_.isoformat()) in frist_gemeldet)})
        ergebnis.append({"kind": kind_id, "name": namen[kind_id], "summe_cent": summe, "ohne_preis": ohne_preis,
                         **zaehler, "tage": tage})
    return {
        "kinder": ergebnis,
        "anzahl": sum(k["abbestellen"] for k in ergebnis),
        "summe_cent": sum(k["summe_cent"] for k in ergebnis),
        "ohne_preis": sum(k["ohne_preis"] for k in ergebnis),
        "frist_bekannt": einst.abbestellen_tage_vorher is not None,
        "frist_regel": frist_regel("abbestellen", einst),
        "aktion": "abbestellen",
    }


def bestell_auswahl(vorschau_: dict) -> tuple[frozenset, int]:
    """Kind-Tag-Paare, die eine Vorschau ausführen würde, und ihre Summe (zum Abgleich beim Senden)."""
    paare = frozenset((k["kind"], t["datum"]) for k in vorschau_["kinder"] for t in k["tage"] if t["art"] == vorschau_["aktion"])
    return paare, vorschau_["summe_cent"]


def ausnahme_tage_ab(daten: dict, ab: date) -> list[date]:
    """Alle Tage ab einem Datum, an denen Ausnahmen der Kinder gelten (für die Prüfung neuer Rhythmen)."""
    tage = {t for a in daten["ausnahmen"] if "kind" in a for t in ausnahme_tage(a) if t >= ab}
    return sorted(tage)


def zeiten_widerspruch(daten: dict, tage: list[date]) -> str | None:
    """Meldung, wenn an einem Tag ein Kind nicht vor dem Abholen gebracht würde (auch aus mehreren Ausnahmen)."""
    for tag_ in tage:
        for kind in daten["kinder"]:
            plan = regeln.gueltiger_plan(daten, kind["id"], tag_)
            if plan.kita and plan.bringen is not None and plan.abholen is not None and plan.bringen >= plan.abholen:
                return (f"Das passt nicht zusammen: {kind['name']} würde am {datum_lang(tag_)} um {uhr(plan.bringen)} gebracht, "
                        f"aber schon um {uhr(plan.abholen)} abgeholt. Bitte die Uhrzeiten anpassen.")
    return None


def termin_zeitpunkt(start: datetime, ende: datetime) -> str:
    return f"{datum_lang(start.date())}, {uhr(start.timetz())}–{uhr(ende.timetz())}"


def bestell_ergebnis_start(vorschau: dict, aktion: str, nur: frozenset | None) -> tuple[dict, list[dict]]:
    """Ergebnisgrundlage einer Vorschau: schon Erledigtes und nicht Sendbares stehen fest (Zähler, "nicht gebucht" mit Grund).
    Zurück: (Ergebnis ohne gebuchte und unklare Tage, die zu sendenden Zeilen mit kind, name, datum, titel, preis_cent).
    nur: Kind-Tag-Paare der bestätigten Vorschau; andere Tage werden nie gesendet."""
    erlaubt = lambda kind, t: nur is None or (kind, t["datum"]) in nur  # noqa: E731
    ergebnis = {"simulation": True, "aktion": aktion, "gebucht": [], "nicht_gebucht": [], "unklar": [], "summe_cent": 0,
                "schon_bestellt": 0, "ohne_essen": 0}
    senden = []
    for kind in vorschau["kinder"]:
        for t in kind["tage"]:
            zeile = {"kind": kind["kind"], "name": kind["name"], "datum": t["datum"], "titel": t["titel"]}
            if t["art"] == "bestellt" or (aktion == "abbestellen" and t["art"] == "ausgelassen"):
                ergebnis["schon_bestellt"] += 1  # bzw. beim Abbestellen: war nicht bestellt
            elif t["art"] == "ausgelassen":
                ergebnis["ohne_essen"] += 1
            elif t["art"] == "pruefen":
                ergebnis["nicht_gebucht"].append({**zeile, "grund": t["text"]})
            elif not erlaubt(kind["kind"], t):
                ergebnis["nicht_gebucht"].append({**zeile, "grund": "Nicht in der bestätigten Vorschau – nicht gesendet."})
            else:
                senden.append({**zeile, "preis_cent": t["preis_cent"]})
    return ergebnis, senden


def bestellen(speicher, simulator, daten: dict, paare: list[tuple[str, date]], anfrage_id: str,
              jetzt: datetime, einst: Einstellungen, aktion: str = "bestellen", nur: frozenset | None = None) -> dict:
    """Bestellt alle bestellbaren Tage, liest danach jeden Tag erneut und meldet je Tag das Ergebnis.

    Nur bestätigte Tage gelten als gebucht. Ohne Bestätigung heißt es "unklar", nie "gebucht".
    nur: Kind-Tag-Paare der bestätigten Vorschau; andere Tage werden nie gesendet.
    """
    vorschau = bestell_vorschau(daten, paare, jetzt, einst, aktion)
    ergebnis, senden = bestell_ergebnis_start(vorschau, aktion, nur)
    senden_fn = simulator.bestellen if aktion == "bestellen" else simulator.abbestellen
    for z in senden:
        senden_fn(daten, z["kind"], date.fromisoformat(z["datum"]), anfrage_id, jetzt)
    neu = speicher.daten()
    for z in senden:
        zeile = {k: z[k] for k in ("kind", "name", "datum", "titel")}
        antwort = simulator.lesen(neu, z["kind"], date.fromisoformat(z["datum"]), aktion)
        if antwort["bestaetigt"] is True:
            ergebnis["gebucht"].append({**zeile, "preis_cent": z["preis_cent"]})
            ergebnis["summe_cent"] += z["preis_cent"] or 0
        elif antwort["bestaetigt"] is None:
            ergebnis["unklar"].append({**zeile, "grund": antwort["grund"]})
        else:
            ergebnis["nicht_gebucht"].append({**zeile, "grund": antwort["grund"]})
    ergebnis["ohne_preis"] = sum(1 for g in ergebnis["gebucht"] if g["preis_cent"] is None)
    return ergebnis
