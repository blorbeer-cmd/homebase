"""Fachliche Regeln von homebase als reine Funktionen.

Alle Zeitangaben gelten in Europe/Berlin. Die Funktionen lesen nur die geladenen Daten
(siehe daten.py) und verändern nichts. Grundsatz: Ein fehlender, fehlerhafter oder zu alter
Stand ergibt "Stand unbekannt" bzw. "Mittagessen prüfen", nie "nicht bestellt" oder "abgesagt".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

ZEITZONE = ZoneInfo("Europe/Berlin")
WOCHENTAGE = ("mo", "di", "mi", "do", "fr", "sa", "so")

# Essensstatus, wie sie die Familie sieht (Entscheidung E6).
BESTELLT = "bestellt"
NICHT_BESTELLT = "nicht_bestellt"
KEIN_ANGEBOT = "kein_angebot"
ABBESTELLT = "abbestellt"
KEIN_ESSEN_GEPLANT = "kein_essen_geplant"
UNBEKANNT = "unbekannt"
ANBIETER_STATUS = (BESTELLT, NICHT_BESTELLT, KEIN_ANGEBOT, ABBESTELLT)

# Hinweise mit Handlungsbedarf.
ESSEN_FEHLT = "essen_fehlt"
MITTAGESSEN_PRUEFEN = "mittagessen_pruefen"
# Mittagszeit in der Kita (feste Regel; siehe FAMILIENALLTAG-REGELN.md): Wer erst nach Beginn gebracht oder vor dem
# Ende abgeholt wird, nimmt nicht sicher am Mittagessen teil.
MITTAG_VON = time(11, 30)
MITTAG_BIS = time(12, 30)
ABHOLUNG_OFFEN = "abholung_offen"
BRINGEN_OFFEN = "bringen_offen"
TERMIN_KITAZEIT = "termin_kitazeit"

# Stand einer Datenquelle.
AKTUELL = "aktuell"
VERALTET = "veraltet"
STAND_UNBEKANNT = "unbekannt"


# Abrufzeitraum der Kalender ab dem Montag der laufenden Woche: 2 Wochen oder 1, 3, 6, 12 Kalendermonate.
KALENDER_ZEITRAEUME = ("2w", "1m", "3m", "6m", "12m")


def zeitraum_ende(von: date, zeitraum: str) -> date:
    """Letzter abgerufener Tag: "2w" = 14 Tage ab von, "Nm" = bis zum Tag vor dem gleichen Datum N Monate später."""
    if zeitraum not in KALENDER_ZEITRAEUME:
        raise ValueError(f"Unbekannter Abrufzeitraum '{zeitraum}'")
    if zeitraum == "2w":
        return von + timedelta(days=13)
    jahre, monat = divmod(von.month - 1 + int(zeitraum[:-1]), 12)
    jahr, monat = von.year + jahre, monat + 1
    letzter_tag = (date(jahr + monat // 12, monat % 12 + 1, 1) - timedelta(days=1)).day
    return date(jahr, monat, min(von.day, letzter_tag)) - timedelta(days=1)


@dataclass(frozen=True)
class Einstellungen:
    """Grenzwerte der Admins (Entscheidung E4)."""

    mensamax_max_alter_stunden: int = 30
    kalender_max_alter_minuten: int = 15
    kalender_zeitraum: str = "12m"
    erinnerung_vortag: time = time(18, 0)
    # Kita-Fristen (E4): "x Tage vorher bis HH:MM". None = noch nicht hinterlegt.
    bestellen_tage_vorher: int | None = None
    bestellen_bis: time | None = None
    abbestellen_tage_vorher: int | None = None
    abbestellen_bis: time | None = None


@dataclass
class TagesPlan:
    """Gültiger Plan eines Kindes an einem Tag nach Wochenrhythmus und Ausnahmen."""

    kind: str
    datum: date
    plan_bekannt: bool
    kita: bool = False
    bringen: time | None = None
    bringt: str | None = None
    abholen: time | None = None
    holt: str | None = None
    essen_geplant: bool = False
    schliesstag: str | None = None
    krank: bool = False
    krank_ausnahme: str | None = None
    abweichungen: list[str] = field(default_factory=list)
    essen_unklar: bool = False  # Essen geplant, aber das Kind ist zur Mittagszeit nicht in der Kita
    # Grund einer offenen Aufgabe: {"art", "person", "von", "bis", "id"?, "notiz"?}
    abholung_offen_wegen: dict | None = None
    bringen_offen_wegen: dict | None = None
    # Die Person wurde per Ausnahme ausdrücklich eingetragen (bewusst auch während der Arbeitszeit).
    bringt_ausdruecklich: bool = False
    holt_ausdruecklich: bool = False

    @property
    def abholung_offen(self) -> bool:
        return self.kita and self.holt is None

    @property
    def bringen_offen(self) -> bool:
        return self.kita and self.bringt is None


@dataclass(frozen=True)
class EssenErgebnis:
    status: str
    hinweis: str | None
    veraltet: bool = False
    abruf_fehler: bool = False
    grund: str | None = None  # Erklärung für den Hinweis, falls nicht aus Status und Abruf ableitbar


def lokal(wert: datetime) -> datetime:
    """Naive Zeitangaben gelten als Europe/Berlin; andere werden umgerechnet."""
    if wert.tzinfo is None:
        return wert.replace(tzinfo=ZEITZONE)
    return wert.astimezone(ZEITZONE)


def wochenanfang(tag: date) -> date:
    return tag - timedelta(days=tag.weekday())


def wochentag_kuerzel(tag: date) -> str:
    return WOCHENTAGE[tag.weekday()]


def _rhythmus_fuer(daten: dict, tag: date) -> dict | None:
    passende = [v for v in daten["wochenrhythmus"] if v["gueltig_ab"] <= tag]
    if not passende:
        return None
    return max(passende, key=lambda v: v["gueltig_ab"])


def _betrifft_tag(ausnahme: dict, tag: date) -> bool:
    if "datum" in ausnahme:
        return ausnahme["datum"] == tag
    return ausnahme["von"] <= tag <= ausnahme["bis"]


def regelplan(daten: dict, kind: str, tag: date) -> TagesPlan:
    """Der Wochenrhythmus für den Tag vor Schließtagen, Ausnahmen und Konflikten."""
    version = _rhythmus_fuer(daten, tag)
    if version is None or kind not in version["kinder"]:
        return TagesPlan(kind=kind, datum=tag, plan_bekannt=False)

    regel = version["kinder"][kind][wochentag_kuerzel(tag)]
    # Ohne Essen über MensaMax (Angabe am Kind) ist nie Essen geplant, egal was im Wochenrhythmus steht.
    mit_essen = next((k.get("essen", True) for k in daten.get("kinder", []) if k["id"] == kind), True)
    return TagesPlan(
        kind=kind,
        datum=tag,
        plan_bekannt=True,
        kita=regel["kita"],
        bringen=regel.get("bringen"),
        bringt=regel.get("bringt"),
        abholen=regel.get("abholen"),
        holt=regel.get("holt"),
        essen_geplant=regel["kita"] and regel.get("essen", False) and mit_essen,
    )


def gueltiger_plan(daten: dict, kind: str, tag: date) -> TagesPlan:
    """Plan eines Kindes für einen Tag: Wochenrhythmus, dann Schließtag und Ausnahmen."""
    plan = regelplan(daten, kind, tag)
    if not plan.plan_bekannt:
        return plan

    for schliesstag in daten["schliesstage"]:
        if schliesstag["datum"] == tag and plan.kita:
            plan.kita = False
            plan.essen_geplant = False
            plan.schliesstag = schliesstag["bezeichnung"]

    kind_ausnahmen = [a for a in daten["ausnahmen"] if a.get("kind") == kind and _betrifft_tag(a, tag)]
    for ausnahme in kind_ausnahmen:
        art = ausnahme["art"]
        if not plan.kita:
            break
        if art == "krank":
            plan.kita = False
            plan.essen_geplant = False
            plan.krank = True
            plan.krank_ausnahme = ausnahme["id"]
        elif art == "essen_verzicht":
            plan.essen_geplant = False
            plan.abweichungen.append(ausnahme["id"])
        elif art in ("spaeter_bringen", "frueher_abholen", "zustaendigkeit"):
            if "bringen" in ausnahme:
                plan.bringen = ausnahme["bringen"]
            if "bringt" in ausnahme:
                plan.bringt = ausnahme["bringt"]
                plan.bringt_ausdruecklich = True
            if "abholen" in ausnahme:
                plan.abholen = ausnahme["abholen"]
            if "holt" in ausnahme:
                plan.holt = ausnahme["holt"]
                plan.holt_ausdruecklich = True
            plan.abweichungen.append(ausnahme["id"])

    if not plan.kita:
        plan.bringen = plan.bringt = plan.abholen = plan.holt = None
        return plan

    # Mittagszeit in der Kita: Wird das Kind erst danach gebracht oder schon davor abgeholt, ist die Teilnahme am
    # Mittagessen unklar. Die Eltern entscheiden (z. B. "Isst nicht mit" eintragen oder bewusst bestellt lassen).
    if plan.essen_geplant and ((plan.bringen and plan.bringen > MITTAG_VON) or (plan.abholen and plan.abholen < MITTAG_BIS)):
        plan.essen_unklar = True

    # Ist die zuständige Person zur Bring- oder Abholzeit nicht verfügbar, wird die Aufgabe offen.
    for grund in nicht_verfuegbar(daten, tag):
        if plan.holt == grund["person"] and plan.abholen and grund["von"] <= plan.abholen < grund["bis"] and plan.abholung_offen_wegen is None:
            plan.holt = None
            plan.abholung_offen_wegen = grund
        if plan.bringt == grund["person"] and plan.bringen and grund["von"] <= plan.bringen < grund["bis"] and plan.bringen_offen_wegen is None:
            plan.bringt = None
            plan.bringen_offen_wegen = grund

    # Reguläre Zuständigkeit während der eigenen Arbeitszeit: ebenfalls offen. Eine per Ausnahme
    # ausdrücklich eingetragene Person gilt als abgesprochen (die Vorschau nennt die Arbeitszeit).
    for feld, zeit_feld, ausdruecklich, wegen in (("holt", "abholen", "holt_ausdruecklich", "abholung_offen_wegen"),
                                                 ("bringt", "bringen", "bringt_ausdruecklich", "bringen_offen_wegen")):
        person, zeitpunkt = getattr(plan, feld), getattr(plan, zeit_feld)
        if person is None or zeitpunkt is None or getattr(plan, ausdruecklich):
            continue
        for von, bis in arbeitsbloecke(daten, person, tag):
            if von <= zeitpunkt < bis:
                setattr(plan, feld, None)
                setattr(plan, wegen, {"art": "arbeitszeit", "person": person, "von": von, "bis": bis})
                break
    return plan


def arbeitsbloecke(daten: dict, person: str, tag: date) -> list[tuple[time, time]]:
    """Reguläre Arbeitszeit einer Person an einem Tag laut Wochenrhythmus."""
    version = _rhythmus_fuer(daten, tag)
    if version is None:
        return []
    return list(version.get("eltern", {}).get(person, {}).get(wochentag_kuerzel(tag), []))


def termin_fenster(termin: dict, tag: date) -> tuple[time, time] | None:
    """Teil eines Termins mit Uhrzeit, der auf diesen Tag fällt. Ganztägige und freie Termine zählen nicht."""
    if termin.get("ganztaegig") or not termin.get("beschaeftigt", True):
        return None
    start, ende = lokal(termin["start"]), lokal(termin["ende"])
    if not start.date() <= tag <= ende.date():
        return None
    von = start.time() if start.date() == tag else time.min
    bis = ende.time() if ende.date() == tag else time.max
    return (von, bis) if von < bis else None


def termin_personen(daten: dict, termin: dict) -> list[str]:
    """Erwachsene, die ein Termin bindet: Teilnehmer, sonst die Person des Kalenders (persönlich, Omi + Opa) –
    außer sie hat die Einladung ausdrücklich abgesagt."""
    personen = [t for t in termin["teilnehmer"] if t in daten["personen"]]
    if not personen and not any(t for t in termin["teilnehmer"]):
        person = daten["kalender"][termin["kalender"]].get("person")
        if person and person not in termin.get("abgesagt", []):
            personen = [person]
    return personen


def woche_unklar(kalender: dict, tag: date) -> bool:
    """Ob ein unlesbarer Termin des letzten Abrufs in die Woche dieses Tages fällt (Montag bis Sonntag). Nur diese
    Woche ist dann unbekannt, nicht der ganze abgerufene Zeitraum."""
    return wochenanfang(tag) in kalender.get("unklare_wochen", ())


def kalender_bekannt(daten: dict, termin: dict, tag: date) -> bool:
    """Ob der Kalender eines Termins für diesen Tag einen Stand hat (kein Abruffehler, im abgerufenen
    Zeitraum). Termine aus unbekanntem Stand sind kein bestimmter Konfliktgrund; die Ansicht meldet
    den Kalender dann als "Stand unklar"."""
    kal = daten["kalender"][termin["kalender"]]
    return (not kal.get("abruf_fehler") and kal.get("abgerufen") is not None
            and kal["abgedeckt_von"] <= tag <= kal["abgedeckt_bis"] and not woche_unklar(kal, tag))


def termine_in_kitazeit(daten: dict, plan: "TagesPlan") -> list[tuple[time, time, dict]]:
    """Termine eines Kindes, die in seine Kita-Zeit fallen (zwischen Bringen und Abholen)."""
    if not plan.kita or plan.bringen is None or plan.abholen is None:
        return []
    treffer = []
    for termin in daten["termine"]:
        if plan.kind not in termin["teilnehmer"] or not kalender_bekannt(daten, termin, plan.datum):
            continue
        fenster = termin_fenster(termin, plan.datum)
        if fenster and fenster[0] < plan.abholen and fenster[1] > plan.bringen:
            treffer.append((fenster[0], fenster[1], termin))
    return sorted(treffer, key=lambda t: t[0])


def nicht_verfuegbar(daten: dict, tag: date) -> list[dict]:
    """Zeitfenster, in denen eine Person an diesem Tag nicht verfügbar ist: Ausnahmen der Eltern und
    Kalendertermine mit Uhrzeit, die als beschäftigt gelten. Ausgewertet werden nur Zeit und Person."""
    gruende = []
    for ausnahme in daten["ausnahmen"]:
        art = ausnahme["art"]
        if art not in ("nicht_verfuegbar", "laenger_arbeiten", "dienstreise") or not _betrifft_tag(ausnahme, tag):
            continue
        if art == "dienstreise":
            von, bis = time.min, time.max
        else:
            von, bis = ausnahme.get("von", time.min), ausnahme.get("bis", time.max)
        gruende.append({"art": art, "person": ausnahme["person"], "von": von, "bis": bis,
                        "id": ausnahme["id"], "notiz": ausnahme.get("notiz")})
    for termin in daten["termine"]:
        fenster = termin_fenster(termin, tag)
        if fenster is None or not kalender_bekannt(daten, termin, tag):
            continue
        for person in termin_personen(daten, termin):
            gruende.append({"art": "termin", "person": person, "von": fenster[0], "bis": fenster[1],
                            "titel": termin["titel"], "vertraulich": termin["vertraulich"], "kalender": termin["kalender"],
                            "teilnehmer": termin["teilnehmer"]})
    return gruende


def ortszeit_gibt_es(tag: date, uhrzeit: time) -> bool:
    """Ob es diese Uhrzeit an diesem Tag in Europe/Berlin gibt (bei der Umstellung auf Sommerzeit fehlt eine Stunde)."""
    ortszeit = datetime.combine(tag, uhrzeit, tzinfo=ZEITZONE)
    return ortszeit.astimezone(timezone.utc).astimezone(ZEITZONE).replace(tzinfo=None) == ortszeit.replace(tzinfo=None)


def ortszeit_mehrdeutig(tag: date, uhrzeit: time) -> bool:
    """Ob es diese Uhrzeit an diesem Tag in Europe/Berlin zweimal gibt (Umstellung auf Winterzeit)."""
    erste = datetime.combine(tag, uhrzeit, tzinfo=ZEITZONE)
    # In der Lücke der Sommerzeit-Umstellung unterscheiden sich die Versätze ebenfalls; dort gibt es die Uhrzeit gar nicht.
    return ortszeit_gibt_es(tag, uhrzeit) and erste.utcoffset() != erste.replace(fold=1).utcoffset()


def frist_abgelaufen(jetzt: datetime, grenze: datetime) -> bool:
    """Vergleich auf der durchgehenden Zeitachse (UTC). Bei gleicher Zone vergleicht Python sonst die Wanduhrzeit,
    und eine Frist in der doppelten Herbststunde würde nach Ablauf wieder öffnen. Eine mehrdeutige Fristuhrzeit gilt
    beim ersten Vorkommen."""
    return lokal(jetzt).astimezone(timezone.utc) > grenze.astimezone(timezone.utc)


def tag_vergangen(tag: date, jetzt: datetime) -> bool:
    """Ob ein Tag (Europe/Berlin) schon vorbei ist."""
    return tag < lokal(jetzt).date()


def frist(tag: date, tage_vorher: int | None, bis: time | None) -> datetime | None:
    """Zeitpunkt, bis zu dem für einen Tag bestellt oder abbestellt werden kann (Europe/Berlin).

    Fällt die Fristuhrzeit in die Stunde, die bei der Umstellung auf Sommerzeit ausfällt (z. B. 02:30), gilt die Frist
    bis zum Umstellen: 03:00 Uhr Sommerzeit. Angezeigt und geprüft wird derselbe Zeitpunkt; nie ein späterer.
    """
    if tage_vorher is None or bis is None:
        return None
    fristtag = tag - timedelta(days=tage_vorher)
    if not ortszeit_gibt_es(fristtag, bis):
        uhrzeit = datetime.combine(fristtag, bis)
        while not ortszeit_gibt_es(fristtag, uhrzeit.time()):  # erste Ortszeit nach der Lücke (höchstens 1 Stunde)
            uhrzeit += timedelta(minutes=1)
            if uhrzeit.date() != fristtag:
                raise ValueError("Fristuhrzeit nicht bestimmbar")
        bis = uhrzeit.time().replace(second=0, microsecond=0)
    return datetime.combine(fristtag, bis, tzinfo=ZEITZONE)


def ist_veraltet(abgerufen: datetime, jetzt: datetime, max_alter: timedelta) -> bool:
    """Zu alt ist ein Stand erst, wenn er älter als der Grenzwert ist. Zukunftswerte sind ungültig."""
    # In UTC rechnen: Gleiche Zone würde Python als Wanduhrzeit subtrahieren (Fehler bei Zeitumstellung).
    alter = lokal(jetzt).astimezone(timezone.utc) - lokal(abgerufen).astimezone(timezone.utc)
    return alter > max_alter or alter < timedelta(0)


def essensstatus(plan: TagesPlan, eintrag: dict | None, jetzt: datetime, einstellungen: Einstellungen) -> EssenErgebnis:
    """Status und Hinweis für das Essen eines Kindes an einem Tag.

    "Essen fehlt" nur bei geplantem Essen und aktuell bestätigtem "nicht bestellt" (oder
    "abbestellt"). Fehler und zu alte Stände ergeben "Mittagessen prüfen".
    """
    max_alter = timedelta(hours=einstellungen.mensamax_max_alter_stunden)
    abruf_fehler = bool(eintrag and eintrag.get("abruf_fehler"))
    veraltet = bool(eintrag and not abruf_fehler and ist_veraltet(eintrag["abgerufen"], jetzt, max_alter))
    belastbar = eintrag is not None and not abruf_fehler and not veraltet
    anbieter = eintrag.get("status") if belastbar else None

    if not plan.plan_bekannt:
        return EssenErgebnis(anbieter or UNBEKANNT, None, veraltet, abruf_fehler)

    if not plan.essen_geplant:
        if abruf_fehler or veraltet:
            return EssenErgebnis(UNBEKANNT, MITTAGESSEN_PRUEFEN, veraltet, abruf_fehler)
        if anbieter == BESTELLT:
            # Bestellt, obwohl das Kind nicht in der Kita ist oder nicht mitessen soll.
            return EssenErgebnis(BESTELLT, MITTAGESSEN_PRUEFEN, veraltet, abruf_fehler)
        if anbieter == ABBESTELLT:
            return EssenErgebnis(ABBESTELLT, None, veraltet, abruf_fehler)
        return EssenErgebnis(KEIN_ESSEN_GEPLANT, None, veraltet, abruf_fehler)

    if not belastbar:
        return EssenErgebnis(UNBEKANNT, MITTAGESSEN_PRUEFEN, veraltet, abruf_fehler)
    if plan.essen_unklar and anbieter in (BESTELLT, NICHT_BESTELLT, ABBESTELLT, KEIN_ANGEBOT):
        # Geänderte Kita-Zeit: weder "Essen fehlt" noch stillschweigend "bestellt" – die Eltern entscheiden.
        return EssenErgebnis(anbieter, MITTAGESSEN_PRUEFEN, grund=(
            f"Betreuungszeit geändert: zur Mittagszeit ({MITTAG_VON:%H:%M}–{MITTAG_BIS:%H:%M}) nicht in der Betreuung. "
            "Bitte entscheiden, ob das Kind mitisst."))
    if anbieter == BESTELLT:
        return EssenErgebnis(BESTELLT, None)
    if anbieter in (NICHT_BESTELLT, ABBESTELLT):
        return EssenErgebnis(anbieter, ESSEN_FEHLT)
    if anbieter == KEIN_ANGEBOT:
        # MensaMax zeigt noch kein Gericht; Bestellen ist trotzdem möglich. Kein Grund für eine
        # Warnung (Nutzerentscheidung 30.11.2026).
        return EssenErgebnis(KEIN_ANGEBOT, None)
    return EssenErgebnis(UNBEKANNT, MITTAGESSEN_PRUEFEN)


def essen_eintrag(daten: dict, kind: str, tag: date) -> dict | None:
    for eintrag in daten["essen"]["eintraege"]:
        if eintrag["kind"] == kind and eintrag["datum"] == tag:
            return eintrag
    return None


def kalenderstand(kalender: dict, tag: date, jetzt: datetime, einstellungen: Einstellungen) -> str:
    """Stand eines Kalenders für einen Tag: aktuell, veraltet oder unbekannt.

    Außerhalb des abgerufenen Zeitraums oder nach einem Fehler ist der Stand unbekannt. Ein
    leerer Kalender heißt dann nicht "keine Termine".
    """
    if kalender.get("abruf_fehler") or kalender.get("abgerufen") is None:
        return STAND_UNBEKANNT
    if not kalender["abgedeckt_von"] <= tag <= kalender["abgedeckt_bis"] or woche_unklar(kalender, tag):
        return STAND_UNBEKANNT
    max_alter = timedelta(minutes=einstellungen.kalender_max_alter_minuten)
    if ist_veraltet(kalender["abgerufen"], jetzt, max_alter):
        return VERALTET
    return AKTUELL


def termine_am(daten: dict, tag: date) -> list[dict]:
    treffer = []
    for termin in daten["termine"]:
        if termin.get("ganztaegig"):
            if termin["datum"] == tag:
                treffer.append(termin)
        elif lokal(termin["start"]).date() <= tag <= lokal(termin["ende"]).date():
            treffer.append(termin)
    return sorted(treffer, key=lambda t: (not t.get("ganztaegig", False), t.get("start") or datetime.min))
