"""Blocker im Arbeitskalender (docs/arbeitskalender.md, Auftrag des Nutzers vom 02.01.2027).

Übernimmt jemand durch eine Ausnahme das Bringen oder Abholen und fällt das in seine Arbeitszeit, lädt homebase auf Wunsch die
Arbeitsadresse dieser Person zu einem neutralen Termin „Privat – nicht verfügbar“ ein. Der Termin liegt in einem eigenen
Google-Kalender, den homebase selbst anlegt; andere Kalender kann homebase mit seinem Recht (calendar.app.created) nicht ändern.

Regeln:
- Gesendet wird nur, was jemand in der Vorschau der Ausnahme angehakt hat. Danach gleicht homebase selbst ab: andere Uhrzeit →
  verschieben, Aufgabe entfallen, andere Person oder nicht mehr in der Arbeitszeit → absagen.
- Wird eine Ausnahme bearbeitet und liegt danach an einem anderen Tag, zieht der Blocker mit um (eine geänderte statt einer neuen Einladung).
- Je Blocker eine feste Google-Kennung, vor dem Senden gespeichert: Eine Wiederholung erzeugt keine zweite Einladung.
- „Gesendet“ heißt nur: Google hat die Einladung angenommen. Ein Fehler steht immer als solcher da, mit Uhrzeit zum Selbsteintragen.
- Nach außen gehen nur Zeit, der neutrale Titel und die Arbeitsadresse, nie Kind, Grund oder Notiz.
"""

from __future__ import annotations

import re
import secrets
import sys
import threading
from datetime import date, datetime, time, timedelta

from . import regeln
from .geheim import GeheimFehler
from .push import WOCHENTAGE
from .quellen import google_kalender, konfiguration

STANDARD = {"ein": False, "adresse": "", "vorher": 30, "nachher": 30}
MAX_MINUTEN = 240
MIN_DAUER = 15
MAX_BLOCKER = 200
PUSH_NACH = 3  # Fehlversuche, danach geht einmal eine Nachricht an die Geräte der Eltern
AUFGABEN = {"holt": ("abholen", "Abholen"), "bringt": ("bringen", "Bringen")}
_ADRESSE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63})+$")
NEU_VERBINDEN = "Google fehlt das Recht für Blocker. Bitte unter Profil → Quellen neu verbinden."
FRUEHERE_VERBINDUNG = "Der Blocker gehört zu einer früheren Google-Verbindung. Bitte in Outlook selbst anpassen."


# --- Einstellung je Person ---------------------------------------------------------------------------------------------------
def einstellung_pruefen(eingabe) -> dict:
    if not isinstance(eingabe, dict) or set(eingabe) != set(STANDARD):
        raise ValueError("Ungültige Angaben zum Arbeitskalender.")
    if not isinstance(eingabe["ein"], bool):
        raise ValueError("Ungültige Angabe zum Einschalten.")
    for feld in ("vorher", "nachher"):
        wert = eingabe[feld]
        if not isinstance(wert, int) or isinstance(wert, bool) or not 0 <= wert <= MAX_MINUTEN:
            raise ValueError(f"Bitte 0 bis {MAX_MINUTEN} Minuten angeben.")
    if eingabe["vorher"] + eingabe["nachher"] < MIN_DAUER:
        raise ValueError(f"Ein Blocker dauert mindestens {MIN_DAUER} Minuten. Bitte mehr Zeit vorher oder danach angeben.")
    adresse = eingabe["adresse"].strip() if isinstance(eingabe["adresse"], str) else None
    if adresse is None or len(adresse) > 200 or (adresse and not _ADRESSE.match(adresse)):
        raise ValueError("Bitte eine gültige E-Mail-Adresse angeben.")
    if eingabe["ein"] and not adresse:
        raise ValueError("Bitte die E-Mail-Adresse der Arbeit angeben.")
    return {**eingabe, "adresse": adresse}


# --- Rechnen (ohne Netz und Datenbank) -----------------------------------------------------------------------------------------
def _minuten(zeit: time) -> int:
    return zeit.hour * 60 + zeit.minute


def _uhr(minuten: int) -> str:
    minuten = min(max(minuten, 0), 24 * 60 - 1)
    return f"{minuten // 60:02d}:{minuten % 60:02d}"


def _verschoben(uhrzeit: str, um: int) -> str:
    return _uhr(_minuten(time.fromisoformat(uhrzeit)) + um)


def bedarf(daten: dict, tag: date) -> dict[tuple[str, str], tuple[str, ...]]:
    """Wer an diesem Tag abweichend vom Wochenrhythmus bringt oder abholt: (Person, „holt“/„bringt“) → Uhrzeiten aller Kinder.
    Die reguläre Aufgabe zur regulären Zeit zählt nicht."""
    ergebnis: dict[tuple[str, str], set[str]] = {}
    for kind in daten["kinder"]:
        plan, regel = regeln.gueltiger_plan(daten, kind["id"], tag), regeln.regelplan(daten, kind["id"], tag)
        for richtung, (zeitfeld, _) in AUFGABEN.items():
            person, zeit = getattr(plan, richtung), getattr(plan, zeitfeld)
            if plan.kita and person and zeit and (person, zeit) != (getattr(regel, richtung), getattr(regel, zeitfeld)):
                ergebnis.setdefault((person, richtung), set()).add(zeit.strftime("%H:%M"))
    return {wer: tuple(sorted(zeiten)) for wer, zeiten in ergebnis.items()}


def _ohne_termine(daten: dict) -> dict:
    """Ein bestätigter Blocker hängt am Plan, nicht an Kalenderterminen: Ein neuer Termin oder ein gestörter Abruf sagt nichts ab."""
    return {**daten, "termine": []}


def in_arbeitszeit(daten: dict, person: str, tag: date, von: str, bis: str) -> bool:
    return any(time.fromisoformat(von) < ende and beginn < time.fromisoformat(bis) for beginn, ende in regeln.arbeitsbloecke(daten, person, tag))


def _zeitpunkt(tag: str, uhrzeit: str) -> datetime:
    return datetime.combine(date.fromisoformat(tag), time.fromisoformat(uhrzeit), regeln.ZEITZONE)


def vorbei(blocker: dict, jetzt: datetime) -> bool:
    """Ein schon verschickter Blocker zählt bis zu dem Ende, das Google noch kennen kann (google_datum, google_bis): Auch eine auf eine
    vergangene Uhrzeit oder einen früheren Tag vorgezogene Abholung muss dort noch ankommen."""
    ende = (blocker["datum"], blocker["bis"])
    if blocker.get("google_bis"):
        ende = max(ende, (blocker.get("google_datum") or blocker["datum"], blocker["google_bis"]))
    return regeln.frist_abgelaufen(jetzt, _zeitpunkt(*ende))


def neuer_stand(daten: dict, blocker: dict) -> dict | None:
    """Zeiten eines bestätigten Blockers nach dem aktuellen Plan oder None, wenn er abzusagen ist. Eine von Hand geänderte Dauer bleibt:
    Verschiebt sich die Aufgabe, wandern Anfang und Ende mit."""
    tag = date.fromisoformat(blocker["datum"])
    zeiten = bedarf(_ohne_termine(daten), tag).get((blocker["person"], blocker["richtung"]))
    if not zeiten:
        return None
    alt = blocker["zeiten"]
    um = [_minuten(time.fromisoformat(n)) - _minuten(time.fromisoformat(a)) for n, a in ((zeiten[0], alt[0]), (zeiten[-1], alt[-1]))]
    von, bis = _verschoben(blocker["von"], um[0]), _verschoben(blocker["bis"], um[1])
    if von >= bis or not in_arbeitszeit(daten, blocker["person"], tag, von, bis):
        return None
    return {"zeiten": list(zeiten), "von": von, "bis": bis}


def spanne(blocker: dict) -> str:
    return f"{blocker['von']}–{blocker['bis']}"


def _tag_kurz(datum: str) -> str:
    tag = date.fromisoformat(datum)
    return f"{WOCHENTAGE[tag.weekday()]} {tag:%d.%m.}"


class Arbeitskalender:
    """Vorschläge für die Vorschau, Abgleich mit dem Plan und Versand. Der Versand läuft nur im Web-Server, nie im Zeitplan-Dienst."""

    def __init__(self, speicher, geheim, jetzt, urls: dict, push):
        self.speicher, self.geheim, self.jetzt, self.urls, self.push = speicher, geheim, jetzt, urls, push
        self._sperre = threading.Lock()  # ein Versand zur Zeit

    # --- Einstellung ---
    def einstellung(self, person: str) -> dict:
        try:
            return einstellung_pruefen({**STANDARD, **self.speicher.arbeitskalender_laden().get(person, {})})
        except (TypeError, ValueError):  # beschädigt: ausgeschaltet, die App läuft weiter
            return dict(STANDARD)

    def einstellung_antwort(self, person: str) -> dict:
        return {**self.einstellung(person), "hindernis": self.hindernis()}

    def _zugang(self) -> tuple[str, google_kalender.Zugang]:
        """Google-Zugang mit dem Recht, den eigenen Kalender zu schreiben. KalenderFehler, wenn es keinen gibt. Das Konto, in dem der
        Kalender schon liegt, geht vor."""
        verbindungen, bisher = self.speicher.google_verbindungen(), self.speicher.blocker_kalender().get("konto")
        for konto in sorted(verbindungen, key=lambda k: (k != bisher, k != "standard", k)):
            zugang = self._zugang_zu(konto, verbindungen)
            if zugang is not None:
                return konto, zugang
        raise google_kalender.KalenderFehler(NEU_VERBINDEN)

    def _zugang_zu(self, konto: str, verbindungen: dict[str, str]) -> google_kalender.Zugang | None:
        """Der Zugang dieses Kontos, wenn er verbunden ist und schreiben darf."""
        if konto not in verbindungen:
            return None
        try:
            zugang = google_kalender.Zugang.aus_text(self.geheim().lesen(konfiguration.google_geheimnis(konto)))
        except google_kalender.KalenderFehler:
            return None
        return zugang if zugang.schreiben and zugang.verbindung == verbindungen[konto] else None

    def hindernis(self) -> str | None:
        """Warum gerade keine Einladung verschickt werden kann (ohne Anfrage an Google), sonst None."""
        try:
            self._zugang()
        except (google_kalender.KalenderFehler, GeheimFehler) as fehler:
            return str(fehler)
        return None

    # --- Vorschau einer Ausnahme ---
    def vorschau(self, vorher: dict, nachher: dict, tage: list[date], umziehen: bool = False) -> dict | None:
        """Was die Ausnahme für Arbeitskalender bedeutet: Vorschläge zum Anhaken und Blocker, die homebase absagt. None: nichts.
        umziehen (eine Ausnahme wird bearbeitet): Entfällt ein Blocker an einem Tag und entsteht derselbe an einem anderen, verschiebt homebase ihn."""
        jetzt, vorschlaege, absagen, abzusagen = self.jetzt(), [], [], []
        aktive = {(b["person"], b["datum"], b["richtung"]): b for b in self.speicher.blocker(nur_aktive=True)}
        hindernis = None
        for tag in tage:
            alt = bedarf(vorher, tag)
            for (person, richtung), zeiten in sorted(bedarf(nachher, tag).items()):
                einstellung = self.einstellung(person)
                if not einstellung["ein"] or alt.get((person, richtung)) == zeiten:
                    continue
                blocker = aktive.get((person, tag.isoformat(), richtung))
                zeit = (neuer_stand(nachher, blocker) if blocker else None) or {
                    "von": _verschoben(zeiten[0], -einstellung["vorher"]), "bis": _verschoben(zeiten[-1], einstellung["nachher"])}
                vorschlag = {"person": person, "name": nachher["personen"][person]["name"], "datum": tag.isoformat(), "richtung": richtung,
                             "zeiten": list(zeiten), "von": zeit["von"], "bis": zeit["bis"], "bisher": spanne(blocker) if blocker else None}
                if in_arbeitszeit(nachher, person, tag, vorschlag["von"], vorschlag["bis"]) and not vorbei(vorschlag, jetzt):
                    vorschlaege.append(vorschlag)
            offen = {(v["person"], v["datum"], v["richtung"]) for v in vorschlaege}
            for (person, datum, richtung), blocker in aktive.items():
                if datum == tag.isoformat() and (person, datum, richtung) not in offen and not vorbei(blocker, jetzt) and neuer_stand(vorher, blocker) and not neuer_stand(nachher, blocker):
                    abzusagen.append(blocker)
        if vorschlaege:
            hindernis = self.hindernis()
        if umziehen and hindernis is None:
            for v in (v for v in vorschlaege if v["bisher"] is None):
                blocker = next((b for b in abzusagen if (b["person"], b["richtung"]) == (v["person"], v["richtung"])), None)
                if blocker is None:
                    continue
                abzusagen.remove(blocker)
                zeit = neuer_stand(nachher, {**blocker, "datum": v["datum"]})
                if zeit and not vorbei({"datum": v["datum"], **zeit}, jetzt):
                    v.update(von=zeit["von"], bis=zeit["bis"])
                v.update(bisher=f"{_tag_kurz(blocker['datum'])} {spanne(blocker)}", umzug=blocker["id"])
        for b in abzusagen:
            absagen.append({"datum": b["datum"], "person": b["person"], "text": f"Blocker im Arbeitskalender von {self._name(nachher, b['person'])} "
                            f"({spanne(b)}) wird abgesagt."})
        if not vorschlaege and not absagen:
            return None
        # einstellung: Kennzeichen ohne die Adresse. Ändert jemand die Einstellung nach der Vorschau, passt deren Stand nicht mehr.
        return {"vorschlaege": vorschlaege, "absagen": absagen, "hindernis": hindernis,
                "einstellung": {p: self.speicher.arbeitskalender_stand(p) for p in sorted({v["person"] for v in vorschlaege})}}

    @staticmethod
    def _name(daten: dict, person: str) -> str:
        return (daten["personen"].get(person) or {}).get("name", "einer früheren Person")

    def auswahl_pruefen(self, eingabe, vorschau: dict | None, daten: dict) -> list[dict] | None:
        """Die in der Vorschau angehakten Blocker. None: Die Anfrage nennt keine (ältere Oberfläche), dann gleicht homebase nur ab."""
        if eingabe is None:
            return None
        if not isinstance(eingabe, list) or len(eingabe) > MAX_BLOCKER:
            raise ValueError("Ungültige Angaben zum Arbeitskalender.")
        offen = {(v["person"], v["datum"], v["richtung"]): v for v in (vorschau or {}).get("vorschlaege", [])}
        if eingabe and (vorschau or {}).get("hindernis"):
            raise ValueError(vorschau["hindernis"])
        gewaehlt = []
        bei_google = {(b["person"], b["datum"], b["richtung"]) for b in self.speicher.blocker(nur_aktive=True) if b["kalender"]}
        for b in eingabe:
            if not isinstance(b, dict) or set(b) != {"person", "datum", "richtung", "von", "bis"} or not all(isinstance(w, str) for w in b.values()):
                raise ValueError("Ungültige Angaben zum Arbeitskalender.")
            vorschlag = offen.pop((b["person"], b["datum"], b["richtung"]), None)
            if vorschlag is None:
                raise ValueError("Diesen Blocker gibt es in der Vorschau nicht. Bitte die Vorschau neu anzeigen.")
            if not all(re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", b[f]) for f in ("von", "bis")) or b["von"] >= b["bis"]:
                raise ValueError("Der Blocker im Arbeitskalender braucht einen Anfang und ein späteres Ende.")
            tag = date.fromisoformat(b["datum"])
            if not all(regeln.ortszeit_gibt_es(tag, time.fromisoformat(b[f])) for f in ("von", "bis")):
                raise ValueError("Diese Uhrzeit gibt es am Tag der Zeitumstellung nicht.")
            if not in_arbeitszeit(daten, b["person"], tag, b["von"], b["bis"]):
                raise ValueError(f"Der Blocker liegt außerhalb der Arbeitszeit von {vorschlag['name']}. Bitte die Uhrzeit anpassen oder den Haken entfernen.")
            if (b["person"], b["datum"], b["richtung"]) not in bei_google and vorbei(b, self.jetzt()):
                raise ValueError("Der Blocker liegt schon in der Vergangenheit. Bitte die Uhrzeit anpassen oder den Haken entfernen.")
            gewaehlt.append({**b, "zeiten": vorschlag["zeiten"]})
        return gewaehlt

    def uebernehmen(self, gewaehlt: list[dict] | None, vorschau: dict | None) -> None:
        """Speichert die bestätigten Blocker (in derselben Transaktion wie die Ausnahme). Gesendet wird danach im Hintergrund."""
        if gewaehlt is None:
            return
        jetzt = self.jetzt()
        alle = self.speicher.blocker(nur_aktive=True)
        aktive, je_id = {(b["person"], b["datum"], b["richtung"]): b for b in alle}, {b["id"]: b for b in alle}
        auswahl = {(b["person"], b["datum"], b["richtung"]): b for b in gewaehlt}
        for v in (vorschau or {}).get("vorschlaege", []):
            schluessel = (v["person"], v["datum"], v["richtung"])
            neu, alt = auswahl.get(schluessel), aktive.get(schluessel) or je_id.get(v.get("umzug"))
            if neu is None:
                if alt is not None:
                    self.speicher.blocker_absagen(alt["id"], jetzt)
            elif alt is not None:
                self.speicher.blocker_aendern(alt["id"], neu, jetzt)
            else:
                # Google erlaubt für eigene Kennungen nur a–v und 0–9.
                self.speicher.blocker_anlegen({**neu, "id": f"hb{secrets.token_hex(16)}", "adresse": self.einstellung(v["person"])["adresse"]}, jetzt)

    # --- Abgleich und Versand ---
    def abgleichen(self, daten: dict) -> None:
        """Passt bestätigte Blocker an den aktuellen Plan an: verschieben oder absagen. Legt nie einen neuen an."""
        jetzt = self.jetzt()
        for b in self.speicher.blocker(nur_aktive=True):
            if vorbei(b, jetzt):
                continue
            neu = neuer_stand(daten, b)
            if neu is None:
                self.speicher.blocker_absagen(b["id"], jetzt)
            elif any(neu[f] != b[f] for f in neu):
                self.speicher.blocker_aendern(b["id"], neu, jetzt)

    def versenden(self) -> None:
        """Schickt Einladungen, Änderungen und Absagen, die fällig sind. Ein Fehler betrifft nur den jeweiligen Blocker."""
        with self._sperre:
            jetzt = self.jetzt()
            faellig = []
            for b in self.speicher.blocker(nur_offene=True):
                if vorbei(b, jetzt):
                    self.speicher.blocker_fertig(b, "abgelaufen", jetzt)
                elif b["naechster"] is None or datetime.fromisoformat(b["naechster"]) <= jetzt:
                    faellig.append(b)
            ziele: dict[str | None, tuple[str, str] | str] = {}  # je Kalender einmal: Ziel oder Meldung
            for b in faellig:
                try:
                    if b["kalender"] not in ziele:
                        try:
                            ziele[b["kalender"]] = self._ziel_fuer(b["kalender"])
                        except (google_kalender.KalenderFehler, GeheimFehler) as fehler:
                            ziele[b["kalender"]] = str(fehler)
                    ziel = ziele[b["kalender"]]
                    if isinstance(ziel, str):
                        raise google_kalender.KalenderFehler(ziel)
                    (self._absagen if b["zustand"] == "absagen" else self._einladen)(b, *ziel)
                except google_kalender.KalenderFehler as fehler:
                    self._gescheitert(b, str(fehler))

    def _ziel_fuer(self, kalender: str | None) -> tuple[str, str]:
        """Ein schon verschickter Blocker bleibt in seinem Kalender, auch wenn neue inzwischen über ein anderes Konto gehen."""
        gemerkt = self.speicher.blocker_kalender()
        if kalender is not None and kalender != gemerkt.get("google_id"):
            konto = gemerkt.get("konten", {}).get(kalender)
            zugang = self._zugang_zu(konto, self.speicher.google_verbindungen()) if konto else None
            if zugang is not None:
                return google_kalender.zugriffstoken(zugang, self.urls["token"]), kalender
        token, aktuell = self._ziel()
        if kalender not in (None, aktuell):
            raise google_kalender.KalenderFehler(FRUEHERE_VERBINDUNG)
        return token, aktuell

    def _ziel(self) -> tuple[str, str]:
        """(Zugriffstoken, Google-Kennung des eigenen Kalenders); legt den Kalender beim ersten Mal an."""
        konto, zugang = self._zugang()
        token = google_kalender.zugriffstoken(zugang, self.urls["token"])
        gemerkt = self.speicher.blocker_kalender()
        if gemerkt.get("verbindung") == zugang.verbindung:
            return token, gemerkt["google_id"]
        # Erst suchen: Nach einer neuen Verbindung oder einer verlorenen Antwort entsteht kein zweiter Kalender.
        google_id = google_kalender.eigener_kalender(token, self.urls["api"]) or google_kalender.kalender_anlegen(token, self.urls["api"])
        self.speicher.blocker_kalender_setzen({"konto": konto, "verbindung": zugang.verbindung, "google_id": google_id})
        return token, google_id

    def _einladen(self, b: dict, token: str, kalender: str) -> None:
        api = self.urls["api"]
        vorhanden = google_kalender.blocker_lesen(token, kalender, b["id"], api) if b["kalender"] else None
        if vorhanden is None:
            if vorbei({**b, "google_bis": None}, self.jetzt()):  # bei Google nie angekommen und inzwischen vorbei
                self.speicher.blocker_fertig(b, "abgelaufen", self.jetzt())
                return
            # Vor dem Senden vermerken: Geht die Antwort verloren, liest der nächste Versuch zuerst nach.
            if not self.speicher.blocker_versuch(b, kalender):
                return  # inzwischen geändert oder abgesagt: der nächste Lauf nimmt den neuen Stand
            try:
                vorhanden = google_kalender.blocker_anlegen(token, kalender, b, api)
            except google_kalender.KalenderFehler as fehler:
                if fehler.code == 404 and not b["kalender"]:  # den Kalender gibt es nicht mehr: beim nächsten Versuch neu anlegen
                    self.speicher.blocker_kalender_setzen(None)
                    self.speicher.blocker_versuch(b, None)
                raise
        elif vorhanden.get("status") == "cancelled":  # von Hand im eigenen Google-Kalender gelöscht: nicht wieder einladen
            self.speicher.blocker_fertig(b, "abgesagt", self.jetzt())
            return
        elif not google_kalender.blocker_stimmt(vorhanden, b):
            if not self.speicher.blocker_versuch(b, kalender):
                return
            vorhanden = google_kalender.blocker_verschieben(token, kalender, b, api)
        if not google_kalender.blocker_stimmt(vorhanden, b):
            raise google_kalender.KalenderFehler("Google hat den Blocker nicht wie gewünscht gespeichert.")
        self.speicher.blocker_fertig(b, "gesendet", self.jetzt())

    def _absagen(self, b: dict, token: str, kalender: str) -> None:
        google_kalender.blocker_loeschen(token, kalender, b["id"], self.urls["api"])
        self.speicher.blocker_fertig(b, "abgesagt", self.jetzt())

    def _gescheitert(self, b: dict, meldung: str) -> None:
        versuche = b["versuche"] + 1
        jetzt = self.jetzt()
        self.speicher.blocker_fehler(b, versuche, jetzt + timedelta(minutes=min(2 ** versuche, 30)), meldung)
        print(f"Arbeitskalender: Versuch {versuche} nicht erfolgreich", file=sys.stderr, flush=True)  # ohne Person und Zeit
        if versuche == PUSH_NACH:
            self.push.senden({"problem": True, "titel": "Arbeitskalender nicht aktuell", "ziel": "#/organisieren/ausnahmen",
                              "text": "Ein Blocker ließ sich nicht senden, ändern oder absagen. Bitte in homebase nachsehen."}, f"arbeitskalender-{b['id'][:10]}")

    # --- Anzeige ---
    def anzeige(self, daten: dict) -> list[dict]:
        """Blocker ab heute für die Ausnahmen-Seite, ohne Adresse. ausnahmen: die Ausnahmen, aus denen der Blocker entsteht; endet_mit: nach
        deren Löschen sagt homebase ihn ab."""
        jetzt, liste = self.jetzt(), []
        for b in self.speicher.blocker():
            if b["zustand"] not in ("senden", "gesendet", "absagen") or vorbei(b, jetzt):
                continue
            tag, name = date.fromisoformat(b["datum"]), self._name(daten, b["person"])
            zeitfeld = AUFGABEN[b["richtung"]][0]
            beteiligt = [a["id"] for a in daten["ausnahmen"] if "kind" in a and regeln._betrifft_tag(a, tag) and (b["richtung"] in a or zeitfeld in a)] \
                if b["zustand"] != "absagen" else []
            endet = [i for i in beteiligt if neuer_stand({**daten, "ausnahmen": [a for a in daten["ausnahmen"] if a["id"] != i]}, b) is None]
            if not b["meldung"]:
                text = {"senden": "Einladung wird gesendet", "gesendet": "Einladung gesendet", "absagen": "Absage wird gesendet"}[b["zustand"]]
            else:
                selbst = ("Bitte bei Bedarf selbst löschen." if b["zustand"] == "absagen" else "Bitte die Zeit bei Bedarf selbst eintragen.")
                text = f"{'Absage' if b['zustand'] == 'absagen' else 'Einladung'} noch nicht gesendet. {b['meldung']} {selbst}"
            liste.append({"id": b["id"], "datum": b["datum"], "name": name, "spanne": spanne(b), "zustand": b["zustand"], "problem": bool(b["meldung"]),
                          "text": f"Arbeitskalender {name} · {_tag_kurz(b['datum'])} {spanne(b)}: {text}", "kurz": f"Arbeitskalender {name} {spanne(b)}: {text}", "ausnahmen": beteiligt, "endet_mit": endet})
        return liste
