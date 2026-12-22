# Herkunft: homebase homebase/ansicht.py @ c6956083eb4034806f3462d0a48732bf44a184a1: datum_lang, zeitraum_paare, bestell_vorschau, _abbestell_vorschau, bestell_auswahl,
# bestell_ergebnis_start, bestellen, frist_regel, _frist_text, uhr
# Angepasst für LunchLoop: ohne Wochenrhythmus, Ausnahmen und Kalender. Welche Tage bestellt werden, bestimmen die festen
# Wochentage je Kind (daten["kinder"][..]["wochentage"]); Bestellen gibt es nur bei echtem MensaMax.
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/ansicht.py); Wort für die Einrichtung aus app.angaben(); Plan-Haken einordnen in bestell_vorschau.
# Kern 1.1.0: durchgang_vorschau (ungelesene Tage in einem Durchgang bestellen, Entscheidung des Nutzers vom 21.12.2026).
"""Vorschau und Ergebnis von Bestellen und Abbestellen für einen Zeitraum oder einzelne Tage (Kind, Tage, Preis, Frist)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from . import regeln
from .app import angaben
from .regeln import Einstellungen

WOCHENTAG_NAMEN = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
MAX_BESTELLTAGE = 92


def uhr(wert) -> str | None:
    return wert.strftime("%H:%M") if wert else None


def datum_lang(tag: date) -> str:
    return f"{WOCHENTAG_NAMEN[tag.weekday()]}, {tag.day}. {MONATE[tag.month - 1]}"


def zeitraum_paare(kinder: list[str], von: date, bis: date, wochentage: list[str]) -> list[tuple[str, date]]:
    return [(k, von + timedelta(days=i)) for k in kinder for i in range((bis - von).days + 1)
            if regeln.wochentag_kuerzel(von + timedelta(days=i)) in wochentage]


def bestell_vorschau(daten: dict, paare: list[tuple[str, date]], jetzt: datetime, einst: Einstellungen,
                     aktion: str = "bestellen", echt: bool = True, frist_gemeldet: frozenset = frozenset(),
                     menues: dict[tuple[str, date], str] | None = None, einordnen=None) -> dict:
    """Welche Essen zu bestellen bzw. abzubestellen wären, je Kind, mit Preis und Grund für Auslassungen.

    menues (nur Bestellen): gewähltes Menü je (Kind, Tag). Es muss in den zuletzt gelesenen Angeboten des Tages stehen; Gericht und
    Preis der Vorschau sind dann die dieses Menüs. Ohne Wahl gilt das Standardmenü des Kindes. Beim Abbestellen nennt die Vorschau
    das gelesene bestellte Menü.

    echt=True (immer in LunchLoop): Bestellt wird nur, was MensaMax als Gericht mit bekanntem Preis anzeigt; ohne Gericht
    oder Preis ist ein Klick nicht möglich bzw. nicht prüfbar.

    einordnen (Plan-Haken der App, nur Bestellen): einordnen(kind, tag) -> Grund, ("pruefen", Text) oder None. Mit Grund wird der
    Tag ausgelassen (homebase: Familienplan und Ausnahmen). ("pruefen", Text) heißt: Der Plan ist für diesen Tag unklar (homebase:
    kein Wochenrhythmus, Betreuung zur Mittagszeit geändert). Der Tag wird nicht bestellt; ein schon bestellter, unbekannter oder
    geschlossener Tag zeigt aber zuerst diesen Stand (seit Kern 1.2.0). Ohne Haken gelten die Wochentage des Kindes
    (daten["kinder"][..]["wochentage"]). Abbestellen hängt nie vom Plan ab."""
    if aktion == "abbestellen":
        return _abbestell_vorschau(daten, paare, jetzt, einst, frist_gemeldet)
    namen = {k["id"]: k["name"] for k in daten["kinder"]}
    if einordnen is None:
        wochentage = {k["id"]: k["wochentage"] for k in daten["kinder"]}

        def einordnen(kind: str, tag: date) -> str | None:
            return None if regeln.wochentag_kuerzel(tag) in wochentage[kind] else "kein gewählter Wochentag"
    reihenfolge = [k["id"] for k in daten["kinder"]]
    ergebnis = []
    for kind_id in [k for k in reihenfolge if any(p[0] == k for p in paare)]:
        tage, summe, ohne_preis = [], 0, 0
        zaehler = {"bestellen": 0, "bestellt": 0, "pruefen": 0, "ausgelassen": 0}
        for tag_ in sorted({t for k, t in paare if k == kind_id}):
            eintrag = regeln.essen_eintrag(daten, kind_id, tag_)
            status = regeln.essensstatus(eintrag, jetzt, einst)
            grenze = regeln.frist(tag_, einst.bestellen_tage_vorher, einst.bestellen_bis)
            wahl = (menues or {}).get((kind_id, tag_))
            angebot = next((a for a in (eintrag or {}).get("angebote", []) if a["menue"] == wahl), None) if wahl is not None else None
            if angebot is not None:  # das gewählte Menü bestimmt Gericht und Preis
                eintrag = {**eintrag, "gericht": angebot["gericht"], "preis_cent": angebot["preis_cent"]}
                if status == regeln.KEIN_ANGEBOT and not eintrag.get("keine_ausgabe"):
                    status = regeln.NICHT_BESTELLT  # das Standardmenü gibt es an diesem Tag nicht, das gewählte schon
            if regeln.tag_vergangen(tag_, jetzt):
                art, text = "pruefen", "Tag liegt in der Vergangenheit – keine Änderung mehr möglich"
            elif (plan := _plan(einordnen, kind_id, tag_))[0] == "ausgelassen":
                art, text = plan
            elif status == regeln.BESTELLT:
                art, text = "bestellt", "schon bestellt"
            elif status == regeln.UNBEKANNT:
                art, text = "pruefen", "Stand unbekannt – vorher in MensaMax prüfen"
            elif wahl is not None and angebot is None:
                art, text = "pruefen", f"„{wahl}“ wird an diesem Tag nicht angeboten – bitte ein anderes Menü wählen"
            elif status == regeln.KEIN_ANGEBOT and eintrag and eintrag.get("keine_ausgabe"):
                # Schließtag laut MensaMax mit belastbarem Stand (veraltet wäre er oben "Stand unbekannt"): ausgelassen, mit Grund.
                art, text = "ausgelassen", eintrag["keine_ausgabe"]
            elif plan[0] == "pruefen":
                art, text = plan
            elif grenze is not None and regeln.frist_abgelaufen(jetzt, grenze):
                art, text = "pruefen", "Bestellfrist abgelaufen"
            elif echt and status == regeln.KEIN_ANGEBOT:
                art, text = "pruefen", "MensaMax bietet für diesen Tag noch kein Menü an – Bestellen nicht möglich"
            elif echt and (eintrag is None or eintrag.get("preis_cent") is None):
                art, text = "pruefen", "Preis in MensaMax nicht erkennbar – bitte dort prüfen"
            else:
                art = "bestellen"
                text = "noch kein Gericht angezeigt, Bestellen möglich" if status == regeln.KEIN_ANGEBOT else "wird bestellt"
                preis = eintrag.get("preis_cent") if eintrag else None
                if preis is None:
                    ohne_preis += 1
                else:
                    summe += preis
            zaehler[art] += 1
            preis_tag = eintrag.get("preis_cent") if eintrag else None
            tage.append({"datum": tag_.isoformat(), "titel": datum_lang(tag_), "art": art, "text": text, "preis_cent": preis_tag,
                         "frist": _frist_text(tag_, "bestellen", jetzt, einst),
                         **({"menue": wahl} if wahl is not None else {}),
                         **({"gericht": eintrag.get("gericht")} if wahl is not None and eintrag else {})})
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


def _plan(einordnen, kind: str, tag: date) -> tuple[str | None, str | None]:
    """Antwort des Plan-Hakens als (Art, Text): ("ausgelassen", Grund), ("pruefen", Text) oder (None, None). Eine andere Antwort ist
    ein Fehler der App (ValueError) und bestellt nie."""
    antwort = einordnen(kind, tag)
    if antwort is None:
        return None, None
    if isinstance(antwort, str) and antwort:
        return "ausgelassen", antwort
    if isinstance(antwort, tuple) and len(antwort) == 2 and antwort[0] == "pruefen" and isinstance(antwort[1], str) and antwort[1]:
        return antwort
    raise ValueError("Plan-Haken: Grund, (\"pruefen\", Text) oder None erwartet.")


def durchgang_vorschau(daten: dict, paare: list[tuple[str, date]], jetzt: datetime, einst: Einstellungen,
                       preise: dict[tuple[str, str], int | None] | None = None, menues: dict[tuple[str, date], str] | None = None,
                       einordnen=None, offen: set[tuple[str, str]] = frozenset()) -> dict:
    """Plan eines Durchgangs mit ungelesenen Tagen (Entscheidung des Nutzers vom 21.12.2026: „Bestelle alles, was geht“), in der Form
    von bestell_vorschau. Hier gelten nur die Regeln, die nicht vom Stand in MensaMax abhängen: Tag vorbei, kein gewählter Wochentag
    (bzw. Plan-Haken einordnen), Bestellfrist aus den Einstellungen abgelaufen. Jeder andere Tag wird zum Bestellen geplant; ob er
    offen ist, welches Menü angeboten wird und zu welchem Preis, liest das Portal unmittelbar vor dem Klick (Portal.buchen_woche mit
    preis_offen). preise: bestätigter Preis je (Kind, ISO-Datum) der schon gelesenen Tage, nur für den Hinweis bei einer Abweichung;
    ungelesene Tage haben keinen. menues: gewähltes Menü je (Kind, Tag). offen: (Kind, ISO-Datum) mit noch offener Aktion; sie
    werden nicht gesendet, statt den ganzen Auftrag abzulehnen."""
    namen = {k["id"]: k["name"] for k in daten["kinder"]}
    if einordnen is None:
        wochentage = {k["id"]: k["wochentage"] for k in daten["kinder"]}

        def einordnen(kind: str, tag: date) -> str | None:
            return None if regeln.wochentag_kuerzel(tag) in wochentage[kind] else "kein gewählter Wochentag"
    ergebnis = []
    for kind_id in [k["id"] for k in daten["kinder"] if any(p[0] == k["id"] for p in paare)]:
        tage = []
        zaehler = {"bestellen": 0, "bestellt": 0, "pruefen": 0, "ausgelassen": 0}
        for tag_ in sorted({t for k, t in paare if k == kind_id}):
            grenze = regeln.frist(tag_, einst.bestellen_tage_vorher, einst.bestellen_bis)
            wahl = (menues or {}).get((kind_id, tag_))
            if regeln.tag_vergangen(tag_, jetzt):
                art, text = "pruefen", "Tag liegt in der Vergangenheit – keine Änderung mehr möglich"
            elif (plan := _plan(einordnen, kind_id, tag_))[0] is not None:
                art, text = plan
            elif grenze is not None and regeln.frist_abgelaufen(jetzt, grenze):
                art, text = "pruefen", "Bestellfrist abgelaufen"
            elif (kind_id, tag_.isoformat()) in offen:
                art, text = "pruefen", "Für diesen Tag ist noch eine Bestellung oder Abbestellung offen – nichts gesendet. Bitte in MensaMax prüfen."
            else:
                art, text = "bestellen", "wird gelesen und gleich bestellt, wenn MensaMax den Tag anbietet"
            zaehler[art] += 1
            tage.append({"datum": tag_.isoformat(), "titel": datum_lang(tag_), "art": art, "text": text,
                         "preis_cent": (preise or {}).get((kind_id, tag_.isoformat())), "frist": _frist_text(tag_, "bestellen", jetzt, einst),
                         **({"menue": wahl} if wahl is not None else {})})
        ergebnis.append({"kind": kind_id, "name": namen[kind_id], "summe_cent": 0, "ohne_preis": zaehler["bestellen"], **zaehler,
                         "tage": tage})
    return {"kinder": ergebnis, "anzahl": sum(k["bestellen"] for k in ergebnis), "summe_cent": 0,
            "ohne_preis": sum(k["ohne_preis"] for k in ergebnis), "frist_bekannt": einst.bestellen_tage_vorher is not None,
            "frist_regel": frist_regel("bestellen", einst), "aktion": "bestellen", "durchgang": True}


def _abbestell_vorschau(daten: dict, paare: list[tuple[str, date]], jetzt: datetime, einst: Einstellungen,
                        frist_gemeldet: frozenset = frozenset()) -> dict:
    """Abbestellen ist unabhängig von den gewählten Wochentagen möglich (z. B. Urlaub); nur bestellte Essen zählen.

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
            # Maßgeblich ist allein der Stand des Anbieters, nicht die Wochentage: ohne belastbaren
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
            # Bestätigung in LunchLoop nennt das vorher.
            best_grenze = regeln.frist(tag_, einst.bestellen_tage_vorher, einst.bestellen_bis)
            tage.append({"datum": tag_.isoformat(), "titel": datum_lang(tag_), "art": art, "text": text, "preis_cent": preis,
                         "frist": _frist_text(tag_, "abbestellen", jetzt, einst),
                         **({"menue": eintrag["bestellt_menue"]} if art == "abbestellen" and eintrag.get("bestellt_menue") else {}),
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
                senden.append({**zeile, "preis_cent": t["preis_cent"], **({"menue": t["menue"]} if t.get("menue") else {})})
    return ergebnis, senden


def bestellen(speicher, simulator, daten: dict, paare: list[tuple[str, date]], anfrage_id: str,
              jetzt: datetime, einst: Einstellungen, aktion: str = "bestellen", nur: frozenset | None = None,
              echt: bool = True, einordnen=None) -> dict:
    """Bestellt alle bestellbaren Tage im Simulator, liest danach jeden Tag erneut und meldet je Tag das Ergebnis.

    Nur bestätigte Tage gelten als gebucht. Ohne Bestätigung heißt es "unklar", nie "gebucht".
    nur: Kind-Tag-Paare der bestätigten Vorschau; andere Tage werden nie gesendet. echt und einordnen wie bei bestell_vorschau
    (homebase mit Beispieldaten: echt=False und der Plan-Haken des Familienplans).
    """
    vorschau = bestell_vorschau(daten, paare, jetzt, einst, aktion, echt=echt, einordnen=einordnen)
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


def _frist_text(tag_: date, aktion: str, jetzt: datetime, einst: Einstellungen) -> str:
    """Bis wann bestellt bzw. abbestellt werden kann – oder dass die Frist fehlt oder abgelaufen ist."""
    grenze = regeln.frist(tag_, getattr(einst, f"{aktion}_tage_vorher"), getattr(einst, f"{aktion}_bis"))
    wort = "Abbestellen" if aktion == "abbestellen" else "Bestellen"
    if grenze is None:
        return f"{wort[:-2]}frist der {angaben().einrichtung} ist nicht hinterlegt (Profil → Einstellungen)."
    zeitpunkt = f"{WOCHENTAG_NAMEN[grenze.weekday()]}, {grenze.day}.{grenze.month}. {uhr(grenze.timetz())}"
    if regeln.frist_abgelaufen(jetzt, grenze):
        return f"{wort[:-2]}frist abgelaufen ({zeitpunkt}); bitte mit der {angaben().einrichtung} klären."
    return f"{wort} möglich bis {zeitpunkt}."


def frist_regel(aktion: str, einst: Einstellungen) -> str | None:
    """Die hinterlegte Kita-Frist als Satz, z. B. "Bestellfrist der Kita: 1 Tag vorher bis 08:14 Uhr." """
    tage, bis = getattr(einst, f"{aktion}_tage_vorher"), getattr(einst, f"{aktion}_bis")
    if tage is None or bis is None:
        return None
    vorlauf = "am selben Tag" if tage == 0 else "1 Tag vorher" if tage == 1 else f"{tage} Tage vorher"
    return f"{'Abbestellfrist' if aktion == 'abbestellen' else 'Bestellfrist'} der {angaben().einrichtung}: {vorlauf} bis {uhr(bis)} Uhr."
