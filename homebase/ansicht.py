"""Antworten der API für "Heute" und "Woche", getrennt nach Zugang.

Das Küchentablet (Zugang "familie") kann im Alltag alles, was Eltern können (Entscheidung vom 07.12.2026), und sieht
deshalb auch Guthaben, Preise, Notizen zu Ausnahmen der Kinder und die Folgen-Aktionen. Persönliches bleibt am eigenen
Handy: Titel vertraulicher Termine und Notizen zu Ausnahmen der Erwachsenen werden für das Tablet gar nicht erst erzeugt.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from . import regeln
from .bestellkern import regeln as _kern_regeln, vorschau as _kern
from .regeln import Einstellungen

# Paket 3: Vorschau und Ergebnis des Bestellens kommen aus dem gemeinsamen Bestellkern (homebase/bestellkern/vorschau.py); der
# Familienplan wirkt über den Plan-Haken plan_haken.
MAX_BESTELLTAGE = _kern.MAX_BESTELLTAGE
zeitraum_paare = _kern.zeitraum_paare
bestell_auswahl = _kern.bestell_auswahl
bestell_ergebnis_start = _kern.bestell_ergebnis_start
frist_regel = _kern.frist_regel
_frist_text = _kern._frist_text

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
# Bestellt, obwohl das Kind an dem Tag nicht isst: eigener Text statt „Mittagessen prüfen“, damit gleich klar ist, was zu tun ist. Der Text
# enthält „Essen“, daran erkennen essen_in_bearbeitung und die Oberfläche Essenshinweise.
NOCH_BESTELLT = "Essen noch bestellt"
FEED_TAGE = 7  # „Hinweise“ oben in „Tag“: heute und so viele Tage danach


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


def _essen_aktion(essen: regeln.EssenErgebnis, plan: regeln.TagesPlan) -> str | None:
    """Was ein Essenshinweis verlangt; None, wenn der Stand unbekannt ist oder die Eltern erst entscheiden müssen."""
    if essen.hinweis == regeln.ESSEN_FEHLT:
        return "bestellen"
    if essen.hinweis == regeln.MITTAGESSEN_PRUEFEN and essen.status == regeln.BESTELLT and not plan.essen_geplant:
        return "abbestellen"
    return None


def _essen_vielleicht_ausgegeben(tag: date, jetzt: datetime) -> bool:
    """Ab Beginn der Mittagszeit und an vergangenen Tagen: Abbestellen oder Bestellen kommt zu spät (FAMILIENALLTAG-REGELN)."""
    lokal = regeln.lokal(jetzt)
    return tag < lokal.date() or (tag == lokal.date() and lokal.time() >= regeln.MITTAG_VON)


def _noch_bestellt_text(plan: regeln.TagesPlan, ausgegeben: bool) -> str:
    # „Bleibt zuhause“ sieht auch das Küchentablet, nur die Notiz dazu nicht (FAMILIENALLTAG-REGELN).
    anlass = (plan.schliesstag or ("Bleibt zuhause" if plan.krank else "Kein Essen geplant" if plan.kita else f"Keine {BETREUUNG}"))
    if ausgegeben:
        return f"{anlass}, das Mittagessen war aber bestellt und ist vielleicht schon ausgegeben."
    return f"{anlass}, das Mittagessen ist aber noch bestellt."


def _kalender_als_quelle(hinweis: dict, daten: dict, termin: dict, rolle: str, viewer: str | None) -> None:
    """Kalender und Abrufzeit zu einem Hinweis aus einem Termin, nur wenn der Betrachter den Termin sehen darf."""
    kal = daten["kalender"].get(termin.get("kalender"))
    if kal and termin_sichtbar(daten, termin, rolle, viewer):
        hinweis["quelle"] = {"name": kal["name"], "abgerufen": zeitpunkt(kal["abgerufen"])}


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
        ausgegeben = _essen_vielleicht_ausgegeben(tag, jetzt)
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
                else _noch_bestellt_text(plan, ausgegeben) if essen.status == regeln.BESTELLT
                else "Für diesen Tag liegt kein Stand vor."
            ),
        }[essen.hinweis]
        aktion = None if ausgegeben else _essen_aktion(essen, plan)
        if aktion == "abbestellen":
            essen_info["hinweis"] = NOCH_BESTELLT  # derselbe Text am Kürzel, im Essensfenster und in den Hinweisen
        hinweis = {"art": essen.hinweis, "kind": kind["id"], "text": essen_info["hinweis"], "detail": grund}
        if aktion:
            # Was zu tun ist und ob die Frist noch läuft. Ohne hinterlegte Frist kein Text: MensaMax entscheidet beim Senden.
            hinweis["essen"] = {"aktion": aktion, "vorbei": _essen_frist_vorbei(tag, aktion, jetzt, einst),
                                "frist": _frist_text(tag, aktion, jetzt, einst) if frist_regel(aktion, einst) else None}
        if eintrag:
            hinweis["quelle"] = {"name": daten["essen"]["quelle"], "abgerufen": zeitpunkt(eintrag["abgerufen"])}
        hinweise.append(hinweis)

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
        info["abwesend"] = "Bleibt zuhause"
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
                if wegen and wegen["art"] == "termin":
                    _kalender_als_quelle(hinweis, daten, wegen, rolle, person)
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
            _kalender_als_quelle(hinweis, daten, termin, rolle, person)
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


def _kinder_am(daten, tag_, jetzt, einst, rolle, person) -> tuple[list[dict], list[dict], list[dict]]:
    kinder, hinweise, meine_aufgaben = [], [], []
    for kind in daten["kinder"]:
        info, kind_hinweise, aufgaben = _kind_tag(daten, kind, tag_, jetzt, einst, rolle, person)
        kinder.append(info)
        hinweise.extend(kind_hinweise)
        meine_aufgaben.extend(aufgaben)
    hinweise.sort(key=lambda h: HINWEIS_REIHENFOLGE.index(h["art"]))
    return kinder, hinweise, meine_aufgaben


def feed(daten: dict, jetzt: datetime, einst: Einstellungen, rolle: str, person: str | None = None, tage_voraus: int = FEED_TAGE) -> list[dict]:
    """Hinweise für heute und die nächsten Tage, je Tag dieselben wie in „Tag“ und „Woche“ (gleiche Regeln, gleiche Rechte).

    Jeder Tag enthält auch seine Kinder: So kennzeichnen essen_in_bearbeitung und die Oberfläche laufende Aufträge und einen unbelegten
    Stand hier genauso wie überall. Tage ohne Hinweis bleiben enthalten, weil ein laufender Auftrag erst danach einen ergeben kann.
    """
    if rolle not in ROLLEN:
        raise ValueError("unbekannte Rolle")
    heute = regeln.lokal(jetzt).date()
    tage = []
    for tag_ in (heute + timedelta(days=i) for i in range(tage_voraus + 1)):
        kinder, hinweise, _ = _kinder_am(daten, tag_, jetzt, einst, rolle, person)
        tage.append({"datum": tag_.isoformat(), "titel": datum_lang(tag_), "kinder": kinder, "hinweise": hinweise})
    return tage


def tag(daten: dict, tag_: date, jetzt: datetime, einst: Einstellungen, rolle: str, person: str | None = None) -> dict:
    if rolle not in ROLLEN:
        raise ValueError("unbekannte Rolle")
    kinder, hinweise, meine_aufgaben = _kinder_am(daten, tag_, jetzt, einst, rolle, person)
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
    if antwort["tag"]["ist_heute"]:
        antwort["feed"] = feed(daten, jetzt, einst, rolle, person)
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


IN_ARBEIT = {"bestellen": "bestellt", "abbestellen": "abbestellt"}
WARTET_TEXT = {"wartet": "Der Auftrag wartet, bis der vorige fertig ist, und startet dann von selbst.",
               "angehalten": "Die Reihe ist angehalten, weil beim vorigen Auftrag eine Bestätigung von MensaMax fehlt. Bitte unter „Essen“ "
                             "fortsetzen oder abbrechen."}


def essen_in_bearbeitung(antwort: dict, laufend: set[tuple[str, str]], unklar: set[tuple[str, str]] = frozenset(),
                         in_arbeit: dict[tuple[str, str], str] | None = None,
                         wartend: dict[tuple[str, str], str] | None = None) -> dict:
    """Kennzeichnet Essen, für die gerade ein Auftrag läuft, als "Stand unbekannt" (statt des alten Stands)
    und ersetzt deren Essenshinweis. Erst das gespeicherte Ergebnis zeigt wieder einen bestätigten Stand.
    in_arbeit (Bestellsteuerung.laufende_tage) nennt die Aktion: Dann heißt es „Wird bestellt“ bzw. „Wird abbestellt“
    statt einer Störung (Wunsch des Nutzers vom 25.12.2026); der Status bleibt "unbekannt".
    wartend (Zustand.wartende_tage): Dieser Auftrag ist erst eingereiht; bei angehaltener Reihe muss ihn jemand fortsetzen."""
    in_arbeit, wartend = in_arbeit or {}, wartend or {}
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
                aktion = None if offen else in_arbeit.get((kind["id"], wert["datum"]))
                wort = IN_ARBEIT.get(aktion)
                warten = wartend.get((kind["id"], wert["datum"])) if wort else None
                hinweis = f"Essen noch nicht {wort}" if warten else f"Essen wird {wort}" if wort else "Mittagessen prüfen"
                kind["essen"] = {**kind["essen"], "status": regeln.UNBEKANNT,
                                 "text": f"{'Angehalten' if warten == 'angehalten' else 'Wartet'} – noch nicht {wort}" if warten
                                 else f"Wird {wort} – noch nicht bestätigt" if wort
                                 else "Auftrag unklar – Stand unbekannt" if offen else "Auftrag läuft – Stand unbekannt",
                                 "hinweis": hinweis, "hinweis_art": regeln.MITTAGESSEN_PRUEFEN,
                                 "in_bearbeitung": True, **({"auftrag": aktion} if wort else {}), **({"wartet": warten} if warten else {})}
                if isinstance(wert.get("hinweise"), list):
                    wert["hinweise"] = [h for h in wert["hinweise"]
                                        if not (h.get("kind") == kind["id"] and "essen" in h.get("text", "").lower())]
                    wert["hinweise"].append({"art": regeln.MITTAGESSEN_PRUEFEN, "kind": kind["id"], "text": hinweis,
                                             "detail": WARTET_TEXT[warten] if warten
                                             else f"Der Auftrag läuft. „{wort.capitalize()}“ steht hier, sobald MensaMax es bestätigt." if wort
                                             else ("Eine Bestellung oder Abbestellung ist bei MensaMax nicht bestätigt – Stand unbekannt. "
                                                   "Bitte in MensaMax prüfen; homebase liest beim nächsten Abruf nach.") if offen
                                             else "Ein Essensauftrag wird gerade verarbeitet – Stand unbekannt."})
        for x in wert.values():
            besuchen(x)

    besuchen(antwort)
    return antwort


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
                    zeile = f"{name}: Mittagessen ist bestellt."
                    if frist_regel("abbestellen", einst):
                        zeile += f" {_frist_text(tag_, 'abbestellen', jetzt, einst)}"
                    zeilen.append(zeile)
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
                # „Essen noch bestellt“ erklärt sich hier von selbst: Der Anlass ist die Ausnahme darüber.
                detail = "" if h["text"] == NOCH_BESTELLT else f" ({h['detail']})"
                zeilen.append(f"Neu zu klären: {namen[h['kind']]} · {h['text']}{detail}")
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


def ausnahme_essen(daten: dict, plan_daten: dict, aktion: str, kinder: list[str], tage: list[date], jetzt: datetime, einst: Einstellungen, *,
                   offen: set[tuple[str, str]] = frozenset(), unbelegt: set[tuple[str, str]] = frozenset(), konten: set[str] = frozenset(),
                   letzter: date, frist_gemeldet: frozenset = frozenset()) -> dict:
    """Welche Essen nach einer Ausnahme zu ändern sind, je Kind und Tag. aktion „abbestellen“: Das Kind bleibt zuhause oder isst nicht mit
    (plan_daten: Stand ohne die Ausnahme). „bestellen“: Diese Ausnahme wurde gelöscht (plan_daten: Stand danach).

    paare: laut belastbarem Stand zu ändern; Preis und Einzelheiten nennt danach bestell_vorschau. lesen: An diesen Tagen ist Essen geplant, aber der Stand
    unbekannt (Auftrag des Nutzers vom 28.12.2026: nicht erst klären lassen, sondern lesen und gleich erledigen). grund: warum ein unbekannter Tag nicht
    dabei sein kann. nichts_zu_tun: Der Stand aller Tage, an denen das Kind üblicherweise isst, ist bekannt, und keiner ist zu ändern. offen: Tage in einem laufenden oder ungeklärten
    Auftrag; unbelegt: Tage, deren Stand vor dem letzten Senden gelesen wurde; letzter: letzter Tag, den MensaMax zeigt (spätere lassen sich noch nicht bestellen)."""
    namen = {k["id"]: k["name"] for k in daten["kinder"]}
    paare, lesen, geplant, ungeklaert = [], [], False, False
    for tag_ in tage:
        if regeln.tag_vergangen(tag_, jetzt) or tag_ > letzter:
            continue
        for kind in kinder:
            schluessel = (kind, tag_.isoformat())
            plan = regeln.gueltiger_plan(plan_daten, kind, tag_)
            stand = regeln.UNBEKANNT if schluessel in unbelegt else _kern_regeln.essensstatus(regeln.essen_eintrag(daten, kind, tag_), jetzt, einst)
            isst = plan.essen_geplant and not (aktion == "bestellen" and plan.essen_unklar)
            geplant = geplant or isst
            if schluessel in offen:
                ungeklaert = True
            elif stand == (regeln.BESTELLT if aktion == "abbestellen" else regeln.NICHT_BESTELLT) and (isst or aktion == "abbestellen"):
                paare.append({"kind": kind, "datum": schluessel[1]})
            elif stand == regeln.UNBEKANNT and isst:
                zeile = {"kind": kind, "name": namen[kind], "datum": schluessel[1], "titel": datum_lang(tag_), "frist": _frist_text(tag_, aktion, jetzt, einst),
                         "bestellfrist_vorbei": aktion == "abbestellen" and (_essen_frist_vorbei(tag_, "bestellen", jetzt, einst) or schluessel in frist_gemeldet)}
                if kind not in konten:
                    zeile["grund"] = "Stand unbekannt, kein MensaMax-Konto zugeordnet"
                elif _essen_frist_vorbei(tag_, aktion, jetzt, einst):
                    zeile["grund"] = f"Stand unbekannt, {'Abbestellfrist' if aktion == 'abbestellen' else 'Bestellfrist'} abgelaufen"
                lesen.append(zeile)
            elif stand == regeln.UNBEKANNT and aktion == "abbestellen" and regeln.regelplan(plan_daten, kind, tag_).essen_geplant:
                ungeklaert = True  # schon durch eine andere Ausnahme ohne Essen, bestellt sein kann es trotzdem noch
    return {"paare": paare, "lesen": lesen, "nichts_zu_tun": geplant and not (paare or lesen or ungeklaert),
            "frist_bekannt": getattr(einst, f"{aktion}_tage_vorher") is not None}


# ---------- Bestellen und Abbestellen für einen Zeitraum oder einzelne Tage (MensaMax-Simulator) ----------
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


def plan_haken(daten: dict):
    """Plan-Haken für den Bestellkern (vorschau.bestell_vorschau, einordnen): Familienplan mit Wochenrhythmus und Ausnahmen.
    Rückgabe je Kind und Tag: None (Essen geplant), ein Grund (Tag auslassen) oder ("pruefen", Text) (Plan unklar, nicht bestellen)."""
    essen = {k["id"]: k.get("essen", True) for k in daten["kinder"]}

    def einordnen(kind: str, tag_: date):
        plan = regeln.gueltiger_plan(daten, kind, tag_)
        if not plan.plan_bekannt:
            return "pruefen", "kein Wochenrhythmus hinterlegt"
        if not plan.essen_geplant:
            return plan.schliesstag or ("bleibt zuhause" if plan.krank else f"keine {BETREUUNG}" if not plan.kita
                                        else "Essen wird für dieses Kind nicht über MensaMax bestellt" if not essen.get(kind, True)
                                        else "isst nicht mit")
        if plan.essen_unklar:
            return "pruefen", "Betreuungszeit geändert: zur Mittagszeit nicht in der Betreuung – bitte entscheiden"
        return None
    return einordnen


def planhinweis(daten: dict, kind: str, tag_: date) -> str | None:
    """Kurzer Hinweis aus dem Familienplan für die Essen-Ansicht (Feld „planhinweis“): Schließtag, bleibt zuhause, isst nicht mit, Betreuung
    entfällt, Betreuungszeit prüfen, Bringen oder Abholung klären. Nur, wo der Tag vom Wochenrhythmus abweicht oder etwas zu klären ist.
    Der Text ist für jede Rolle gleich und nennt nie einen Grund: Notizen zu Krankheit, Termine und Gründe der Erwachsenen gehören nicht in
    die gemeinsame Bestellansicht (docs/gemeinsamer-bestellprozess.md), auch nicht für Eltern."""
    plan = regeln.gueltiger_plan(daten, kind, tag_)
    if not plan.plan_bekannt:
        return "Kein Wochenrhythmus hinterlegt" if tag_.weekday() < 5 else None
    ueblich = regeln.regelplan(daten, kind, tag_)
    if not plan.kita:
        if not ueblich.kita:
            return None
        return plan.schliesstag or ("Bleibt zuhause" if plan.krank else f"Keine {BETREUUNG}")
    teile = []
    if ueblich.essen_geplant and not plan.essen_geplant:
        teile.append("Isst nicht mit")
    if plan.essen_unklar:
        teile.append("Betreuungszeit prüfen")
    if plan.bringen_offen:
        teile.append("Bringen klären")
    if plan.abholung_offen:
        teile.append("Abholung klären")
    return " · ".join(teile) or None


def _essen_frist_vorbei(tag_: date, aktion: str, jetzt: datetime, einst: Einstellungen) -> bool:
    """Ohne hinterlegte Frist False: dann prüft MensaMax selbst."""
    grenze = regeln.frist(tag_, getattr(einst, f"{aktion}_tage_vorher"), getattr(einst, f"{aktion}_bis"))
    return grenze is not None and regeln.frist_abgelaufen(jetzt, grenze)


def essen_uebersicht(daten: dict, von: date, wochen: int, jetzt: datetime, einst: Einstellungen, offen: set[tuple[str, str]],
                     menues: dict[str, str], konten: dict[str, str], in_arbeit: dict[tuple[str, str], str] | None = None) -> dict:
    """Übersicht für die gemeinsame Bestelloberfläche (homebase/static/bestellung/README.md): je Kind und Tag der Stand bei MensaMax, ob der
    Familienplan Essen vorsieht („gewaehlt“, dieselbe Regel wie beim Bestellen: plan_haken) und der Planhinweis. offen: Tage mit laufendem oder
    ungeklärtem Auftrag, sie gelten als „Stand unbekannt“. in_arbeit: Aktion je Tag eines laufenden Auftrags (Feld „auftrag“).
    konten: Kennzeichen der MensaMax-Zuordnung je Kind (kein Zugangsdatum). Kinder
    ohne Essen über MensaMax fehlen wie in der bisherigen Ansicht."""
    erster = tag_montag(von)
    heute = regeln.lokal(jetzt).date()
    einordnen = plan_haken(daten)
    eintraege = {(e["kind"], e["datum"]): e for e in daten["essen"]["eintraege"]}
    guthaben_je_kind = {g["kind"]: g for g in daten["essen"]["guthaben"]}
    kinder = []
    for kind in daten["kinder"]:
        if not kind.get("essen", True):
            continue
        tage = []
        for tag_ in (erster + timedelta(days=i) for i in range(7 * wochen)):
            eintrag = eintraege.get((kind["id"], tag_)) or {}
            in_klaerung = (kind["id"], tag_.isoformat()) in offen
            auftrag = (in_arbeit or {}).get((kind["id"], tag_.isoformat())) if in_klaerung else None
            # Status nach den Regeln des Bestellkerns, ohne Familienplan: Der steht getrennt daneben (gewaehlt, planhinweis).
            status = regeln.UNBEKANNT if in_klaerung else _kern_regeln.essensstatus(eintrag or None, jetzt, einst)
            geplant = einordnen(kind["id"], tag_) is None
            zeile = {"datum": tag_.isoformat(), "status": status, "gericht": eintrag.get("gericht"), "preis_cent": eintrag.get("preis_cent"),
                     "keine_ausgabe": eintrag.get("keine_ausgabe"), "gewaehlt": geplant,
                     "frist_bestellen_vorbei": _essen_frist_vorbei(tag_, "bestellen", jetzt, einst),
                     "frist_abbestellen_vorbei": _essen_frist_vorbei(tag_, "abbestellen", jetzt, einst),
                     "abgerufen": zeitpunkt(eintrag.get("abgerufen"))}
            if auftrag:
                zeile["auftrag"] = auftrag  # die Oberfläche zeigt „Wird bestellt“ bzw. „Wird abbestellt“, auch ohne geplantes Essen
            if status in (regeln.BESTELLT, regeln.NICHT_BESTELLT) or (status == regeln.KEIN_ANGEBOT and not eintrag.get("keine_ausgabe")):
                zeile["angebote"] = eintrag.get("angebote", [])
                zeile["bestellt_menue"] = eintrag.get("bestellt_menue")
            hinweis = planhinweis(daten, kind["id"], tag_) if tag_ >= heute else None
            if tag_ >= heute and not geplant and not auftrag and status == regeln.UNBEKANNT and (in_klaerung or eintrag.get("status") == regeln.BESTELLT):
                # Ohne geplantes Essen zeigt die Tafel den Tag nur mit Hinweis. Lag zuletzt eine Bestellung vor oder ist ein Auftrag ungeklärt, darf
                # das nicht verschwinden: Der Hinweis nennt den unbekannten Stand.
                hinweis = " · ".join(t for t in (hinweis, "Essen: Stand unbekannt") if t)
            if hinweis:
                zeile["planhinweis"] = hinweis
            tage.append(zeile)
        stand = guthaben_je_kind.get(kind["id"])
        kinder.append({"id": kind["id"], "name": kind["name"], "menue": menues.get(kind["id"]), "konto": konten[kind["id"]], "tage": tage,
                       "guthaben_cent": stand["betrag_cent"] if stand else None,
                       "guthaben_abgerufen": zeitpunkt(stand["abgerufen"]) if stand else None})
    return {"von": erster.isoformat(), "wochen": wochen, "kinder": kinder}


def tag_montag(tag_: date) -> date:
    return tag_ - timedelta(days=tag_.weekday())


def bestell_vorschau(daten: dict, paare: list[tuple[str, date]], jetzt: datetime, einst: Einstellungen,
                     aktion: str = "bestellen", echt: bool = False, frist_gemeldet: frozenset = frozenset()) -> dict:
    """Vorschau des Bestellkerns mit dem Familienplan (plan_haken). echt=False (Beispielbetrieb): Ein Tag ohne Gericht oder Preis
    ist im Simulator bestellbar."""
    return _kern.bestell_vorschau(daten, paare, jetzt, einst, aktion, echt=echt, frist_gemeldet=frist_gemeldet,
                                  einordnen=plan_haken(daten))


def bestellen(speicher, simulator, daten: dict, paare: list[tuple[str, date]], anfrage_id: str,
              jetzt: datetime, einst: Einstellungen, aktion: str = "bestellen", nur: frozenset | None = None) -> dict:
    """Bestellen im Simulator (Beispielbetrieb) über den Bestellkern, mit dem Familienplan."""
    return _kern.bestellen(speicher, simulator, daten, paare, anfrage_id, jetzt, einst, aktion, nur, echt=False,
                           einordnen=plan_haken(daten))
