"""Dauerhafte Ablage für Wochenrhythmus und Ausnahmen (SQLite im Datenordner).

Grundlage ist die Beispieldatei: Beim ersten Start werden ihr Wochenrhythmus und ihre Ausnahmen
übernommen, danach ist die Datenbank maßgeblich. Jede Änderung wird vor dem Schreiben mit der
vollständigen Datenprüfung (daten.pruefen) kontrolliert; ungültige Angaben werden nicht gespeichert.
Gelöschte Ausnahmen bleiben mit Löschzeit erhalten (nachvollziehbar), erscheinen aber nicht mehr.
"""

from __future__ import annotations

import copy
import hashlib
import json
import secrets
import sqlite3
import threading
from contextlib import closing, contextmanager, nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import daten as daten_modul, familie as familie_modul, mitteilungen, regeln
from .bestellkern import anbieter as kern_anbieter, bestandsvergleich
from .quellen import konfiguration

DATEI = "homebase.sqlite3"
SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (schluessel TEXT PRIMARY KEY, wert TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rhythmus (
    gueltig_ab TEXT PRIMARY KEY,
    inhalt TEXT NOT NULL,
    gespeichert TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kinderzeichen (
    kind TEXT PRIMARY KEY,
    farbe TEXT,
    foto TEXT
);
CREATE TABLE IF NOT EXISTS sim_bestellungen (
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    bestellt TEXT NOT NULL,
    anfrage_id TEXT NOT NULL,
    PRIMARY KEY (kind, datum)
);
CREATE TABLE IF NOT EXISTS sim_abbestellt (
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    zeit TEXT NOT NULL,
    PRIMARY KEY (kind, datum)
);
CREATE TABLE IF NOT EXISTS sim_unklar (
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    gesendet TEXT NOT NULL,
    PRIMARY KEY (kind, datum)
);
CREATE TABLE IF NOT EXISTS sim_termine (
    id TEXT PRIMARY KEY,
    start TEXT NOT NULL,
    ende TEXT NOT NULL,
    geaendert TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bestellanfragen (
    anfrage_id TEXT PRIMARY KEY,
    ergebnis TEXT NOT NULL,
    erstellt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS buchungen (
    anfrage_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    aktion TEXT NOT NULL,
    preis_cent INTEGER,
    zustand TEXT NOT NULL,
    grund TEXT,
    konto TEXT,
    manuell INTEGER NOT NULL DEFAULT 0,
    menue TEXT,
    preis_hinweis TEXT,
    geplant TEXT NOT NULL,
    gesendet TEXT,
    beendet TEXT,
    PRIMARY KEY (anfrage_id, kind, datum)
);
CREATE TABLE IF NOT EXISTS abruf_essen (
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    abgerufen TEXT NOT NULL,
    status TEXT,
    gericht TEXT,
    preis_cent INTEGER,
    hinweis TEXT,
    konto TEXT,
    menues TEXT,
    PRIMARY KEY (kind, datum, abgerufen)
);
CREATE TABLE IF NOT EXISTS hinweise (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zeit TEXT NOT NULL,
    kind TEXT NOT NULL,
    datum TEXT NOT NULL,
    art TEXT NOT NULL,
    text TEXT NOT NULL,
    quittiert INTEGER NOT NULL DEFAULT 0,
    UNIQUE (kind, datum, art, text)
);
CREATE TABLE IF NOT EXISTS abruf_guthaben (
    kind TEXT NOT NULL,
    abgerufen TEXT NOT NULL,
    betrag_cent INTEGER NOT NULL,
    konto TEXT,
    PRIMARY KEY (kind, abgerufen)
);
CREATE TABLE IF NOT EXISTS abruf_kalender (
    id TEXT PRIMARY KEY,
    abgerufen TEXT,
    von TEXT,
    bis TEXT,
    termine TEXT NOT NULL,
    versucht TEXT NOT NULL,
    fehler TEXT,
    quelle TEXT,
    unklar TEXT,
    entfaellt TEXT
);
CREATE TABLE IF NOT EXISTS abruf_protokoll (
    zeit TEXT NOT NULL,
    quelle TEXT NOT NULL,
    ziel TEXT NOT NULL,
    ok INTEGER NOT NULL,
    meldung TEXT
);
CREATE TABLE IF NOT EXISTS push_geraete (
    endpunkt TEXT PRIMARY KEY, konto TEXT NOT NULL, p256dh TEXT NOT NULL, auth TEXT NOT NULL, schluessel TEXT NOT NULL,
    auch_fertig INTEGER NOT NULL, gesehen TEXT NOT NULL, zuletzt TEXT, fehler TEXT
);
CREATE TABLE IF NOT EXISTS mitteilungen (
    id TEXT PRIMARY KEY, zeit TEXT NOT NULL, inhalt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mitteilungen_gelesen (
    konto TEXT NOT NULL, id TEXT NOT NULL, stand TEXT NOT NULL, zeit TEXT NOT NULL, PRIMARY KEY (konto, id)
);
CREATE TABLE IF NOT EXISTS arbeitsblocker (
    id TEXT PRIMARY KEY, person TEXT NOT NULL, datum TEXT NOT NULL, richtung TEXT NOT NULL, zeiten TEXT NOT NULL,
    von TEXT NOT NULL, bis TEXT NOT NULL, adresse TEXT NOT NULL, zustand TEXT NOT NULL, stand INTEGER NOT NULL DEFAULT 1,
    kalender TEXT, google_bis TEXT, versuche INTEGER NOT NULL DEFAULT 0, naechster TEXT, meldung TEXT, geaendert TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS verworfene_anfragen (
    anfrage_id TEXT PRIMARY KEY,
    verworfen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ausnahmen (
    id TEXT PRIMARY KEY,
    anfrage_id TEXT UNIQUE,
    inhalt TEXT NOT NULL,
    erstellt TEXT NOT NULL,
    geloescht TEXT,
    gruppe TEXT,
    aenderung TEXT
);
"""


def rhythmus_stand(versionen: list[dict]) -> str:
    """Kennzeichen aller gespeicherten Wochenrhythmus-Versionen (ändert sich bei jeder Änderung)."""
    inhalt = json.dumps(sorted(versionen, key=lambda v: v["gueltig_ab"]), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(inhalt.encode("utf-8")).hexdigest()[:32]


# Zustände einer Buchung bei echtem MensaMax (Aktionsprotokoll, L5). "geplant", "gesendet" und "unklar" sind offen.
BUCHUNG_OFFEN = ("geplant", "gesendet", "unklar")
BUCHUNG_ZUSTAENDE = BUCHUNG_OFFEN + ("bestaetigt", "nicht_gebucht")

# Aufbewahrung abgerufener Stände (Entscheidung E7): ein Jahr, danach automatisch gelöscht.
AUFBEWAHRUNG_TAGE = 365
NIE_ABGERUFEN = "2020-01-01"


def kalender_quelle(kal: "konfiguration.GoogleKalender", verbindung: str, emails: dict[str, str]) -> str:
    """Kennzeichen der gelesenen Quelle eines Kalenders: Google-Zugang, dessen konkrete Verbindung, Google-Kalender und
    die Zuordnung, mit der die Termine umgewandelt wurden (Gastadressen, Person des Kalenders). Gespeicherte Termine
    enthalten die daraus ermittelten Personen und Kinder; ändert sich die Zuordnung, gilt der Stand bis zum nächsten
    Abruf als unbekannt, und noch laufende Abrufe speichern nichts."""
    zuordnung = json.dumps([sorted(emails.items()), kal.person], ensure_ascii=False, separators=(",", ":"))
    return f"{kal.konto}#{verbindung}/{kal.google_id}#{hashlib.sha256(zuordnung.encode('utf-8')).hexdigest()[:16]}"



def verbindungs_kennung(verbindung: str | None) -> str | None:
    """Kurze, abgeleitete Kennung einer Google-Verbindung für die Oberfläche (nicht die gespeicherte Verbindung selbst)."""
    return hashlib.sha256(verbindung.encode()).hexdigest()[:16] if verbindung else None


class GoogleVerbindungGeaendert(daten_modul.DatenFehler):
    """Ein neu gewählter Google-Kalender stammt aus der Liste einer inzwischen ersetzten Verbindung."""


def _menues_lesen(roh) -> dict:
    """Menüs eines Tages aus der Datenbank (wie LunchLoop): angebote ([{menue, gericht, preis_cent, stand}]) und bestellt_menue;
    unlesbar oder aus einem Abruf vor Paket 3 heißt keine Angabe."""
    try:
        wert = json.loads(roh) if roh else {}
        angebote = [{"menue": str(a["menue"])[:60], "gericht": a.get("gericht"), "preis_cent": a.get("preis_cent"),
                     "stand": a.get("stand") if a.get("stand") in ("bestellt", "nicht_bestellt") else None}
                    for a in wert.get("angebote", []) if isinstance(a, dict) and isinstance(a.get("menue"), str)]
        bestellt = wert.get("bestellt")
    except (ValueError, TypeError, AttributeError, KeyError):
        return {}
    return {"angebote": angebote, "bestellt_menue": bestellt if isinstance(bestellt, str) else None} if angebote else {}


def _offene_sendungen_beruecksichtigen(db, eintraege: list[dict]) -> None:
    """Wie LunchLoop (gemeinsamer Bestellkern, Paket 3): Wurde für ein Kind und einen Tag gesendet, ist ein Abruf von vor dem Senden
    überholt. Der Stand gilt als unbekannt, bis ein späterer Abruf gelingt (auch nach einem Neustart). Das gilt für offene Einträge
    (gesendet, unklar) und ebenso für gesendete Einträge, die ohne Nachweis als „nicht gebucht“ geschlossen wurden (Woche vorbei, Konto
    geändert; wie `steuerung._ohne_nachweis`): Der alte Abruf zeigt nur den Stand vor dem Senden. eintraege: Rohform mit Datum und
    Abrufzeit als Text."""
    gesendet = {}
    for kind, datum, zeit in db.execute("SELECT kind, datum, gesendet FROM buchungen WHERE zustand IN ('gesendet', 'unklar', 'nicht_gebucht') "
                                        "AND gesendet IS NOT NULL").fetchall():
        neu = datetime.fromisoformat(zeit).astimezone(timezone.utc)  # Zeitachse UTC: Wanduhr ist in der Herbststunde doppelt
        gesendet[(kind, datum)] = max(neu, gesendet.get((kind, datum), neu))
    for e in eintraege:
        zeit = gesendet.get((e["kind"], e["datum"]))
        if zeit is not None and not e.get("abruf_fehler") and regeln.lokal(datetime.fromisoformat(e["abgerufen"])).astimezone(timezone.utc) <= zeit:
            e["abruf_fehler"] = True
            for feld in ("status", "gericht", "preis_cent", "keine_ausgabe", "angebote", "bestellt_menue"):
                e.pop(feld, None)


class Speicher:
    def __init__(self, ordner: Path | str, basis_roh: dict, echt: bool = False):
        """echt=True: Lesebetrieb mit echten Quellen. Essen, Guthaben und Termine kommen dann nur aus den
        gespeicherten Abrufen (abruf.py), nie aus der Datei und nie aus dem Simulator."""
        self.pfad = Path(ordner) / DATEI
        self.echt = echt
        self.basis = copy.deepcopy(basis_roh)
        self.sperre = threading.RLock()  # Reihenfolge überall: erst diese Sperre, dann die Datenbank (BEGIN IMMEDIATE)
        self._offen = threading.local()  # gemeinsame Transaktion (eine_transaktion)
        self._anstehen = threading.Lock()  # nur einer wartet auf die Datenbank, die übrigen hinter ihm (_Transaktion)
        with self._verbindung() as db:
            for befehl in filter(str.strip, SCHEMA.split(";")):
                db.execute(befehl)
            # Frühere Stände dieses Branches ohne Quellenangabe: Spalte ergänzen (leere Quelle passt zu nichts).
            for tabelle, spalte in (("abruf_essen", "konto"), ("abruf_guthaben", "konto"), ("abruf_kalender", "quelle"),
                                    ("abruf_kalender", "unklar"), ("abruf_kalender", "entfaellt"),
                                    ("ausnahmen", "gruppe"),  # gruppe: Anfrage einer Ausnahme für mehrere Kinder
                                    ("ausnahmen", "aenderung"),  # Anfrage der letzten Bearbeitung
                                    ("arbeitsblocker", "google_datum"),  # Tag zu google_bis, seit ein Blocker den Tag wechseln kann
                                    # Gemeinsamer Bestellkern (Paket 3): Menüs je Tag, gesendetes Menü und Preishinweis des Durchgangs
                                    ("abruf_essen", "menues"), ("buchungen", "menue"), ("buchungen", "preis_hinweis")):
                if spalte not in {z[1] for z in db.execute(f"PRAGMA table_info({tabelle})")}:
                    db.execute(f"ALTER TABLE {tabelle} ADD COLUMN {spalte} TEXT")
            stand = db.execute("SELECT wert FROM meta WHERE schluessel = 'schema'").fetchone()
            if stand is None:
                jetzt = datetime.now().isoformat(timespec="seconds")
                for version in self.basis.get("wochenrhythmus", []):
                    db.execute("INSERT INTO rhythmus VALUES (?, ?, ?)", (version["gueltig_ab"], json.dumps(version), jetzt))
                for ausnahme in self.basis.get("ausnahmen", []):
                    db.execute("INSERT INTO ausnahmen (id, inhalt, erstellt) VALUES (?, ?, ?)",
                               (ausnahme["id"], json.dumps(ausnahme), jetzt))
                db.execute("INSERT INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
            elif stand[0] != str(SCHEMA_VERSION):
                raise daten_modul.DatenFehler(f"{self.pfad}: unbekannte Version {stand[0]}")
            # Ein Datenordner mit echten Daten (Lesebetrieb) bleibt dauerhaft als solcher gekennzeichnet. Der
            # Beispielbetrieb darf ihn nie öffnen: Er würde die echte Familie laden und ist nicht auf lokal beschränkt.
            pilot = db.execute("SELECT 1 FROM meta WHERE schluessel = 'lesebetrieb' OR schluessel LIKE 'google_verbindung/%' "
                               "UNION SELECT 1 FROM abruf_protokoll LIMIT 1").fetchone() is not None
            if echt and not pilot:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('lesebetrieb', '1')")
            elif pilot and not echt:
                raise daten_modul.DatenFehler(
                    f"{self.pfad} gehört zum Lesebetrieb mit echten Daten. Für die Beispieldaten einen eigenen "
                    "Datenordner verwenden (HOMEBASE_DATENORDNER), oder HOMEBASE_QUELLEN=echt setzen.")

    def _verbindung(self):
        offen = getattr(self._offen, "db", None)
        if offen is not None:
            return nullcontext(offen)
        db = sqlite3.connect(self.pfad, timeout=10, isolation_level=None)
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA secure_delete = ON")  # Gelöschtes (z. B. das Foto eines Kindes) auch in der Datei überschreiben
        return _Transaktion(db, self._anstehen)

    @contextmanager
    def eine_transaktion(self):
        """Alle Lese- und Schreibvorgänge darin laufen über eine Verbindung und werden gemeinsam
        gespeichert oder bei einem Fehler gemeinsam verworfen."""
        if getattr(self._offen, "db", None) is not None:
            yield
            return
        with self.sperre, self._verbindung() as db:  # gleiche Reihenfolge wie alle Schreibvorgänge: erst die Sperre, dann die Datenbank
            self._offen.db = db
            try:
                yield
            finally:
                self._offen.db = None

    # --- Lesen ------------------------------------------------------------------
    def roh(self) -> dict:
        """Beispieldaten mit Wochenrhythmus und Ausnahmen aus der Datenbank."""
        with self._verbindung() as db:
            rhythmus = [json.loads(z[0]) for z in db.execute("SELECT inhalt FROM rhythmus ORDER BY gueltig_ab")]
            ausnahmen = [json.loads(z[0]) for z in db.execute(
                "SELECT inhalt FROM ausnahmen WHERE geloescht IS NULL ORDER BY rowid")]  # Anlagereihenfolge
            buchungen = db.execute("SELECT kind, datum, bestellt FROM sim_bestellungen").fetchall()
            unklar = db.execute("SELECT kind, datum, gesendet FROM sim_unklar").fetchall()
            abbestellt = db.execute("SELECT kind, datum, zeit FROM sim_abbestellt").fetchall()
            verschoben = {z[0]: (z[1], z[2]) for z in db.execute("SELECT id, start, ende FROM sim_termine")}
        roh = copy.deepcopy(self.basis)
        roh["wochenrhythmus"] = rhythmus
        roh["ausnahmen"] = ausnahmen
        gespeichert = self.familie_laden()
        if self.echt:
            return self._mit_abrufen(familie_modul.anwenden(roh, gespeichert) if gespeichert else roh)
        # Simulationsbuchungen überschreiben den Bestellstand der Beispieldaten.
        eintraege = roh.setdefault("essen", {}).setdefault("eintraege", [])
        for kind, datum, bestellt in buchungen:
            eintrag = next((e for e in eintraege if e.get("kind") == kind and e.get("datum") == datum), None)
            if eintrag is None:
                eintrag = {"kind": kind, "datum": datum}
                eintraege.append(eintrag)
            eintrag.pop("abruf_fehler", None)
            eintrag.update(status="bestellt", abgerufen=bestellt)
        for kind, datum, zeit in abbestellt:
            eintrag = next((e for e in eintraege if e.get("kind") == kind and e.get("datum") == datum), None)
            if eintrag is None:  # auch ohne früheren Menüeintrag: die gespeicherte Abbestellung gilt
                eintrag = {"kind": kind, "datum": datum}
                eintraege.append(eintrag)
            eintrag.pop("abruf_fehler", None)
            eintrag.update(status="abbestellt", abgerufen=zeit)
        # Im Kalender-Simulator umgeplante Termine: nur über die dauerhafte Kennung aus dem Kalender. Termine ohne eigene
        # Kennung (fortlaufende Nummer aus der Reihenfolge) bekommen keine gespeicherte Verschiebung, weil sich die
        # Reihenfolge der Quelle ändern kann.
        for termin in roh.get("termine", []):
            if "id" in termin and termin["id"] in verschoben:
                termin["start"], termin["ende"] = verschoben[termin["id"]]
                termin.pop("ende_nicht_festgelegt", None)
        # Gesendet, aber nicht bestätigt (Bestellung oder Abbestellung): Stand unbekannt, auch wenn vorher
        # "bestellt" galt. Erst eine bestätigte Aktion für diesen Tag löst den unklaren Stand auf.
        for kind, datum, gesendet in unklar:
            eintrag = next((e for e in eintraege if e.get("kind") == kind and e.get("datum") == datum), None)
            if eintrag is None:
                eintrag = {"kind": kind, "datum": datum}
                eintraege.append(eintrag)
            eintrag.update(abruf_fehler=True, abgerufen=gesendet)
        # Geänderte Familie (Einstellungsseite) zuletzt: entfernt auch Simulatorstände entfernter Kinder.
        return familie_modul.anwenden(roh, gespeichert) if gespeichert else roh

    def _mit_abrufen(self, roh: dict) -> dict:
        """Setzt Essen, Guthaben, Kalenderstand und Termine aus den letzten Abrufen ein.

        Es zählen nur Abrufe der aktuell zugeordneten Quelle (MensaMax-Konto je Kind, Google-Kalender und -Zugang je
        Kalender). Nach einem Wechsel oder Entfernen der Quelle ist der Stand sofort "unbekannt"; verspätete Ergebnisse
        der alten Zuordnung bleiben unsichtbar.
        """
        konten, google = self._quellen_aus(roh)
        essen, guthaben = [], []
        with self._verbindung() as db:
            for kind, konto in konten.items():
                essen += db.execute("""
                    SELECT e.kind, e.datum, e.abgerufen, e.status, e.gericht, e.preis_cent, e.hinweis, e.menues FROM abruf_essen e
                    WHERE e.kind = ? AND e.konto = ? AND e.abgerufen = (SELECT abgerufen FROM abruf_essen
                          WHERE kind = e.kind AND datum = e.datum AND konto = e.konto
                          ORDER BY julianday(abgerufen) DESC LIMIT 1)
                    ORDER BY e.datum""", (kind, konto)).fetchall()
                # julianday rechnet den gespeicherten Offset (+01:00/+02:00) in UTC um: Nach der Zeitumstellung im
                # Herbst ist 02:05+01:00 neuer als 02:55+02:00, als Text aber kleiner.
                guthaben += db.execute("""
                    SELECT kind, betrag_cent, abgerufen FROM abruf_guthaben WHERE kind = ? AND konto = ?
                    ORDER BY julianday(abgerufen) DESC LIMIT 1""", (kind, konto)).fetchall()
            kalender = {z[0]: z[1:] for z in db.execute(
                "SELECT id, abgerufen, von, bis, termine, fehler, quelle, unklar, entfaellt FROM abruf_kalender")}
        kinder = {k["id"] for k in roh.get("kinder", [])}
        bekannt = kinder | {p["id"] for p in roh.get("personen", [])}
        eintraege = []
        for kind, datum, abgerufen, status, gericht, preis, hinweis, menues in essen:
            if kind not in kinder:
                continue
            eintrag = {"kind": kind, "datum": datum, "abgerufen": abgerufen}
            if status is None:
                eintrag["abruf_fehler"] = True
            else:
                # Ohne Angebot nennt MensaMax manchmal den Grund ("Keine Ausgabe (Betriebsferien)"). Er wird zum Status des Tages,
                # solange der Stand belastbar ist (ansicht.py), nie zum Gericht.
                if status == regeln.KEIN_ANGEBOT and isinstance(hinweis, str) and hinweis.startswith("Keine Ausgabe"):
                    eintrag["keine_ausgabe"] = hinweis[:200]
                eintrag.update(status=status, gericht=gericht)
                if preis is not None:
                    eintrag["preis_cent"] = preis
                eintrag.update(_menues_lesen(menues))
            eintraege.append(eintrag)
        with self._verbindung() as db:
            _offene_sendungen_beruecksichtigen(db, eintraege)
        roh["essen"] = {"quelle": "MensaMax", "eintraege": eintraege,
                        "guthaben": [{"kind": k, "betrag_cent": b, "abgerufen": a} for k, b, a in guthaben if k in kinder]}
        termine, entfaellt = [], []
        for kal in roh.get("kalender", []):
            for feld in ("abgerufen", "abruf_fehler", "abgedeckt_von", "abgedeckt_bis", "unklare_wochen"):
                kal.pop(feld, None)
            stand = kalender.get(kal["id"])
            # Noch nie erfolgreich gelesen, nicht mehr mit Google verbunden oder andere Quelle: Stand unbekannt.
            if stand is None or stand[0] is None or kal["id"] not in google or stand[5] != google[kal["id"]]:
                kal.update(abgedeckt_von=NIE_ABGERUFEN, abgedeckt_bis=NIE_ABGERUFEN)
                continue
            abgerufen, von, bis, inhalt, fehler, _, unklar, abgesagt = stand
            kal.update(abgerufen=abgerufen, abgedeckt_von=von, abgedeckt_bis=bis, abruf_fehler=fehler is not None,
                       unklare_wochen=json.loads(unklar) if unklar else [])
            # Letzter bekannter Stand bleibt gespeichert; nach einem Fehler gilt der Kalender als "Stand unbekannt"
            # (die Ansicht zeigt dann den Hinweis statt der Termine).
            for termin in json.loads(inhalt):
                termin["teilnehmer"] = [t for t in termin.get("teilnehmer", []) if t in bekannt]
                termin["abgesagt"] = [t for t in termin.get("abgesagt", []) if t in bekannt]
                termine.append(termin)
            entfaellt.extend(json.loads(abgesagt) if abgesagt else [])
        roh["termine"] = termine
        roh["entfaellt"] = entfaellt
        return roh

    def daten(self) -> dict:
        return daten_modul.pruefen(self.roh())

    # --- Familie und Quellen (Einstellungsseite) ------------------------------------
    def familie_laden(self) -> dict | None:
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'familie'").fetchone()
        return json.loads(zeile[0]) if zeile else None

    def familie(self) -> dict:
        """Aktuelle Familie (gespeichert oder aus der Datei) mit Kennzeichen des Stands."""
        familie = self.familie_laden() or familie_modul.familie_aus(self.basis)
        stand = hashlib.sha256(json.dumps(familie, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:32]
        return {**familie, "stand": stand}

    def familie_speichern(self, neu: dict, stand: str | None, google: dict[str, str | None] | None = None) -> dict:
        """Speichert nach vollständiger Prüfung. Ein veralteter Stand (anderes Gerät) speichert nichts.

        google: erwartete Kennung der Verbindung je Google-Zugang (verbindungs_kennung), aus dessen Liste neu gewählte
        Kalender stammen. Geprüft wird in derselben Datenbanktransaktion wie das Schreiben: Ein Neuverbinden
        dazwischen (anderer Thread oder Prozess) lässt nichts speichern (GoogleVerbindungGeaendert)."""
        with self.sperre:
            if stand is not None and stand != self.familie()["stand"]:
                raise daten_modul.DatenFehler("Die Angaben wurden inzwischen geändert. Bitte neu laden.")
            geprueft = daten_modul.pruefen(familie_modul.anwenden(self.roh(), neu))
            _, quellen = self._quellen_aus(neu)
            alt_konten = {k.kind: k.geheimnis for k in konfiguration.lesen(self.familie()).mensamax}
            neu_konten = {k.kind: k.geheimnis for k in konfiguration.lesen(neu).mensamax}
            with self._verbindung() as db:
                if google:
                    aktuell = {z[0].removeprefix("google_verbindung/"): z[1] for z in db.execute(
                        "SELECT schluessel, wert FROM meta WHERE schluessel LIKE 'google_verbindung/%'")}
                    if any(verbindungs_kennung(aktuell.get(k)) != v for k, v in google.items()):
                        raise GoogleVerbindungGeaendert("Der Google-Zugang wurde inzwischen neu verbunden.")
                db.execute("INSERT OR REPLACE INTO meta VALUES ('familie', ?)", (json.dumps(neu, ensure_ascii=False),))
                for (kind,) in db.execute("SELECT kind FROM kinderzeichen").fetchall():
                    if kind not in {k["id"] for k in neu["kinder"]}:  # Farbe und Foto eines entfernten Kindes sofort löschen
                        db.execute("DELETE FROM kinderzeichen WHERE kind = ?", (kind,))
                # Geänderte, entfernte oder neu zugeordnete MensaMax-Konten: neue Zuordnung, ältere Abrufe zählen nicht.
                for kind in set(alt_konten) | set(neu_konten):
                    if alt_konten.get(kind) != neu_konten.get(kind):
                        db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (f"mensamax_zuordnung/{kind}", secrets.token_hex(8)))
                # Gespeicherte Termine entfernter oder umgestellter Kalender sofort löschen (nicht erst nach einem Jahr).
                for kalender_id, quelle in db.execute("SELECT id, quelle FROM abruf_kalender").fetchall():
                    if quellen.get(kalender_id) != quelle:
                        db.execute("DELETE FROM abruf_kalender WHERE id = ?", (kalender_id,))
                self._version_erhoehen(db)
            return geprueft

    def kinderzeichen(self) -> dict[str, dict]:
        """Farbe und Foto (data:-Adresse) je Kind, soweit eingestellt (bestellkern.kinderzeichen)."""
        abfrage = "SELECT kind, farbe, foto FROM kinderzeichen"
        offen = getattr(self._offen, "db", None)
        if offen is not None:
            zeilen = offen.execute(abfrage).fetchall()
        else:  # nur lesen, ohne Schreibsperre: Tag und Woche warten sonst, bis eine laufende Bestellung gespeichert ist
            with closing(sqlite3.connect(self.pfad, timeout=10, isolation_level=None)) as db:
                zeilen = db.execute(abfrage).fetchall()
        return {kind: {"farbe": farbe, "foto": foto} for kind, farbe, foto in zeilen}

    def kinderzeichen_setzen(self, kind: str, werte: dict) -> bool:
        """Setzt die genannten Angaben (farbe, foto; schon geprüft), die andere bleibt. False: Das Kind gibt es nicht (mehr)."""
        with self.sperre:
            if kind not in {k["id"] for k in self.familie()["kinder"]}:
                return False
            neu = {**self.kinderzeichen().get(kind, {"farbe": None, "foto": None}), **werte}
            with self._verbindung() as db:
                db.execute("INSERT OR REPLACE INTO kinderzeichen VALUES (?, ?, ?)", (kind, neu["farbe"], neu["foto"]))
            return True

    # --- Abrufe echter Quellen (lesender Pilot) ----------------------------------
    def abruf_version(self) -> str:
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'abruf_version'").fetchone()
        return zeile[0] if zeile else "0"

    @staticmethod
    def _version_erhoehen(db) -> None:
        db.execute("INSERT OR REPLACE INTO meta VALUES ('abruf_version', ?)", (secrets.token_hex(8),))

    # Zuordnung der Quellen (Einstellungsseite bzw. Familiendatei) und aktuelle Google-Verbindungen.
    def google_verbindungen(self) -> dict[str, str]:
        with self._verbindung() as db:
            return {z[0].removeprefix("google_verbindung/"): z[1] for z in db.execute(
                "SELECT schluessel, wert FROM meta WHERE schluessel LIKE 'google_verbindung/%'")}

    def geheim_bereich(self) -> str:
        """Kennung dieses Datenordners für seine Zugänge im gemeinsamen Anmeldespeicher (geheim.Bereich); beim ersten
        Aufruf zufällig angelegt. Bleibt beim Widerruf erhalten."""
        with self._verbindung() as db:  # OR IGNORE: legen zwei Prozesse gleichzeitig an, gilt die erste Kennung
            db.execute("INSERT OR IGNORE INTO meta VALUES ('geheim_bereich', ?)", ("ordner-" + secrets.token_hex(8),))
            return db.execute("SELECT wert FROM meta WHERE schluessel = 'geheim_bereich'").fetchone()[0]

    def google_verbindung_setzen(self, konto: str, verbindung: str | None) -> None:
        """Merkt die aktuelle Verbindung eines Google-Zugangs (keine Zugangsdaten); None beim Trennen."""
        with self._verbindung() as db:
            if verbindung:
                db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (f"google_verbindung/{konto}", verbindung))
            else:
                db.execute("DELETE FROM meta WHERE schluessel = ?", (f"google_verbindung/{konto}",))
            db.execute("UPDATE arbeitsblocker SET naechster = NULL")  # mit der neuen Verbindung sofort wieder versuchen
            self._version_erhoehen(db)

    def mensamax_zuordnungen(self) -> dict[str, str]:
        """Kennung der aktuellen Zuordnung je Kind; jede neue Zuordnung eines Kontos bekommt eine neue."""
        with self._verbindung() as db:
            return {z[0].removeprefix("mensamax_zuordnung/"): z[1] for z in db.execute(
                "SELECT schluessel, wert FROM meta WHERE schluessel LIKE 'mensamax_zuordnung/%'")}

    def anbieter_parameter(self) -> dict:
        """Adresse und Menü je Kind für den Bestellkern. homebase bestellt nur bei Mensahaus und immer das Standardmenü
        „Tagesessen Kita“ (Entscheidung des Nutzers vom 20.12.2026): keine Menüwahl, nichts davon ist einstellbar."""
        return {"start_url": kern_anbieter.START_URL, "menue": {k["id"]: kern_anbieter.MENUE for k in self.familie()["kinder"]}}

    def mensamax_stand(self) -> tuple[tuple, dict[str, str]]:
        """(Konten, Kennzeichen je Kind) aus demselben Datenbankstand. Der Abruf liest genau diese Konten und speichert
        mit diesem Kennzeichen; ändert sich die Zuordnung inzwischen, passt es nicht mehr und nichts wird gespeichert."""
        with self.eine_transaktion():
            familie = self.familie()
            return konfiguration.lesen(familie).mensamax, self._quellen_aus(familie)[0]

    def mensamax_kennzeichen(self) -> dict[str, str]:
        """Kennzeichen der gelesenen Quelle je Kind (Konto und Zuordnung)."""
        return self.mensamax_stand()[1]

    def _quellen_aus(self, familie: dict) -> tuple[dict[str, str], dict[str, str]]:
        """(MensaMax-Quelle je Kind, Quelle je Kalender) der Zuordnung; Kalender ohne verbundenen Zugang fehlen.
        Die MensaMax-Quelle enthält die Zuordnung: Nach Entfernen und erneutem Zuordnen desselben Kontos zählen nur
        Abrufe ab der neuen Zuordnung."""
        quellen = konfiguration.lesen(familie)
        verbindungen = self.google_verbindungen()
        zuordnungen = self.mensamax_zuordnungen()
        return ({k.kind: k.geheimnis + (f"#{zuordnungen[k.kind]}" if zuordnungen.get(k.kind) else "") for k in quellen.mensamax},
                {k.id: kalender_quelle(k, verbindungen[k.konto], quellen.emails) for k in quellen.kalender
                 if verbindungen.get(k.konto)})

    def kalender_kennzeichen(self) -> dict[str, str]:
        """Kennzeichen der aktuellen Quelle je Kalender (kalender_quelle); Kalender ohne verbundenen Zugang fehlen."""
        return self._quellen_aus(self.familie())[1]

    def widerruf_stand(self) -> str:
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'widerruf'").fetchone()
        return zeile[0] if zeile else "0"

    def essen_speichern(self, kind: str, tage: list[dict], guthaben_cent: int | None, jetzt: datetime, konto: str) -> bool:
        """tage: [{"datum": date, "status": str | None (unbekannt), "gericht", "preis_cent", "hinweis"}].
        konto: gelesenes MensaMax-Konto (MensaMaxKonto.geheimnis). Gehört es inzwischen nicht mehr zu diesem Kind
        (Einstellungen während des Abrufs geändert), wird nichts gespeichert (False)."""
        zeit = jetzt.isoformat(timespec="seconds")
        with self.eine_transaktion(), self._verbindung() as db:
            if self._quellen_aus(self.familie())[0].get(kind) != konto:
                return False
            self._bestand_vergleichen(db, kind, tage, konto, zeit)
            for t in tage:
                # Spalten ausdrücklich nennen: Spätere Stände ergänzen Spalten (Rückfallstand, bestellkern-abgleich.md 5.5).
                menues = json.dumps({"angebote": t["angebote"], "bestellt": t.get("bestellt_menue")}) if t.get("angebote") else None
                db.execute("INSERT OR REPLACE INTO abruf_essen (kind, datum, abgerufen, status, gericht, preis_cent, hinweis, konto, menues) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (kind, t["datum"].isoformat(), zeit, t.get("status"), t.get("gericht"), t.get("preis_cent"),
                            t.get("hinweis"), konto, menues))
            if guthaben_cent is not None:
                db.execute("INSERT OR REPLACE INTO abruf_guthaben VALUES (?, ?, ?, ?)", (kind, zeit, guthaben_cent, konto))
            self._version_erhoehen(db)
        return True

    def _bestand_vergleichen(self, db, kind: str, tage: list[dict], konto: str, zeit: str) -> None:
        """Vergleicht die neu gelesenen Tage mit dem letzten Stand dieses Kontos und merkt sich Hinweise (bestandsvergleich.py)."""
        alt = {}
        for datum, abgerufen, status, preis, hinweis in db.execute("""
                SELECT e.datum, e.abgerufen, e.status, e.preis_cent, e.hinweis FROM abruf_essen e
                WHERE e.kind = ? AND e.konto = ? AND e.datum BETWEEN ? AND ?
                  AND e.abgerufen = (SELECT abgerufen FROM abruf_essen WHERE kind = e.kind AND datum = e.datum AND konto = e.konto
                                     ORDER BY julianday(abgerufen) DESC LIMIT 1)""",
                (kind, konto, min(t["datum"] for t in tage).isoformat(), max(t["datum"] for t in tage).isoformat())):
            alt[datum] = {"abgerufen": abgerufen, "status": status, "preis_cent": preis, "hinweis": hinweis}
        if not alt:
            return
        # Nur eigene Abbestellungen seit dem letzten Abruf des Tages erklären verschwundenes Essen (kein Alarm); eine eigene Bestellung nie.
        eigene = set()
        for datum, gesendet in db.execute(
                "SELECT datum, gesendet FROM buchungen WHERE kind = ? AND gesendet IS NOT NULL AND aktion = 'abbestellen'", (kind,)):
            a = alt.get(datum)
            if a is not None and datetime.fromisoformat(gesendet).astimezone(timezone.utc) >= \
                    datetime.fromisoformat(a["abgerufen"]).astimezone(timezone.utc):
                eigene.add(datum)
        for h in bestandsvergleich.vergleichen(alt, tage, eigene):
            # Dasselbe Ereignis nur einmal; tritt es nach der Quittierung erneut auf, wird der Hinweis wieder geöffnet.
            db.execute("INSERT INTO hinweise (zeit, kind, datum, art, text) VALUES (?, ?, ?, ?, ?) "
                       "ON CONFLICT (kind, datum, art, text) DO UPDATE SET quittiert = 0, zeit = excluded.zeit WHERE quittiert = 1",
                       (zeit, kind, h["datum"], h["art"], h["text"]))

    def hinweise(self, offen: bool = True) -> list[dict]:
        """Hinweise des Bestandsvergleichs, neueste zuerst; offen: nur nicht quittierte."""
        with self._verbindung() as db:
            zeilen = db.execute("SELECT id, zeit, kind, datum, art, text, quittiert FROM hinweise"
                                + (" WHERE quittiert = 0" if offen else "") + " ORDER BY id DESC").fetchall()
        return [dict(zip(("id", "zeit", "kind", "datum", "art", "text", "quittiert"), z)) for z in zeilen]

    def hinweis_quittieren(self, hinweis_id: int) -> bool:
        with self.sperre, self._verbindung() as db:
            return db.execute("UPDATE hinweise SET quittiert = 1 WHERE id = ?", (hinweis_id,)).rowcount == 1

    def seitencheck_laden(self) -> dict | None:
        """Pause nach geänderter MensaMax-Seite: {"seit", "text"} oder None (Seite in Ordnung)."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'seitencheck'").fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else None
        except ValueError:
            return {"seit": None, "text": "Der Zustand des Seitenchecks ist unlesbar."}  # im Zweifel pausiert
        return wert if isinstance(wert, dict) and wert.get("text") else None

    def seitencheck_setzen(self, text: str | None, jetzt: datetime) -> None:
        """Merkt sich die Pause (text) oder hebt sie auf (None). Eine bestehende Pause behält ihren Beginn."""
        with self.sperre, self._verbindung() as db:
            if text is None:
                db.execute("DELETE FROM meta WHERE schluessel = 'seitencheck'")
                return
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'seitencheck'").fetchone()
            try:
                alt = json.loads(zeile[0]) if zeile else None
            except ValueError:
                alt = None
            seit = alt["seit"] if isinstance(alt, dict) and alt.get("seit") else jetzt.isoformat(timespec="seconds")
            db.execute("INSERT OR REPLACE INTO meta VALUES ('seitencheck', ?)", (json.dumps({"seit": seit, "text": text[:400]}),))

    def kalender_speichern(self, kalender_id: str, jetzt: datetime, termine: list[dict] | None = None,
                           von=None, bis=None, fehler: str | None = None, quelle: str | None = None,
                           unklare_wochen: list | None = None, entfaellt: list | None = None) -> bool:
        """Erfolg: Termine ersetzen den letzten Stand. unklare_wochen: Montage der Wochen mit einem unlesbaren Termin; entfaellt: abgesagte Serienvorkommen (nie Termine);
        deren Stand gilt als unbekannt, der übrige Zeitraum bleibt gültig. Fehler: letzter Stand bleibt, gilt aber als unbekannt.
        quelle: gelesene Verbindung und Kalender (kalender_quelle). Passt sie nicht mehr zur aktuellen Zuordnung
        (Kalender entfernt, umgestellt, getrennt oder neu verbunden), wird in derselben Transaktion nichts gespeichert."""
        zeit = jetzt.isoformat(timespec="seconds")
        with self.eine_transaktion(), self._verbindung() as db:
            if self._quellen_aus(self.familie())[1].get(kalender_id) != quelle:
                return False
            if fehler is None:
                db.execute("INSERT OR REPLACE INTO abruf_kalender VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
                           (kalender_id, zeit, von.isoformat(), bis.isoformat(), json.dumps(termine, ensure_ascii=False), zeit, quelle,
                            json.dumps(sorted(w.isoformat() for w in unklare_wochen or [])),
                            json.dumps(entfaellt or [], ensure_ascii=False)))
            else:
                db.execute("DELETE FROM abruf_kalender WHERE id = ? AND quelle IS NOT ?", (kalender_id, quelle))
                db.execute("INSERT OR IGNORE INTO abruf_kalender VALUES (?, NULL, NULL, NULL, '[]', ?, ?, ?, NULL, NULL)",
                           (kalender_id, zeit, fehler, quelle))
                db.execute("UPDATE abruf_kalender SET versucht = ?, fehler = ? WHERE id = ?", (zeit, fehler, kalender_id))
            self._version_erhoehen(db)
        return True

    def protokollieren(self, quelle: str, ziel: str, ok: bool, meldung: str | None, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT INTO abruf_protokoll VALUES (?, ?, ?, ?, ?)",
                       (jetzt.isoformat(timespec="seconds"), quelle, ziel, int(ok), meldung))

    def protokoll(self, anzahl: int = 50) -> list[dict]:
        with self._verbindung() as db:
            zeilen = db.execute("SELECT zeit, quelle, ziel, ok, meldung FROM abruf_protokoll ORDER BY zeit DESC, rowid DESC LIMIT ?",
                                (anzahl,)).fetchall()
        return [{"zeit": z[0], "quelle": z[1], "ziel": z[2], "ok": bool(z[3]), "meldung": z[4]} for z in zeilen]

    def letzter_mensamax_abruf(self) -> dict | None:
        """Der jüngste gespeicherte Abruf, der wie der geplante mindestens die damals laufende und die nächste Woche aller jetzt
        zugeordneten Kinder umfasst: {"zeit", "wochen": [Montage], "kinder", "probleme": nicht vollständig gelesene Kind-Wochen}.
        Bestellen, Nachlesen offener Buchungen und Automatik lesen nur die Wochen, die sie brauchen, stehen aber im selben Protokoll. Sie
        zählen nie, auch wenn sie zufällig alle Kinder und beide Wochen umfassen: Auf eine Bestellung folgen in derselben Transaktion ihre
        Einträge "mensamax-buchen", auf das Nachlesen der Vermerk "mensamax-nachlesen" mit demselben Zeitpunkt.
        Ein Abruf vor einer Änderung der Zuordnung zählt nicht: Seine Stände zeigt homebase auch nicht mehr an."""
        with self.eine_transaktion(), self._verbindung() as db:
            konten = self.mensamax_kennzeichen()
            if not konten:
                return None

            def pruefen(zeit: str, eintraege: dict[tuple[str, str], bool]) -> dict | None:
                start = regeln.lokal(datetime.fromisoformat(zeit)).date()
                start -= timedelta(days=start.weekday())
                wochen = sorted({w for _, w in eintraege if all((k, w) in eintraege for k in konten)})
                if not {start.isoformat(), (start + timedelta(weeks=1)).isoformat()} <= set(wochen):
                    return None
                for kind, konto in konten.items():
                    if not db.execute("SELECT 1 FROM abruf_essen WHERE kind = ? AND abgerufen = ? AND konto = ? LIMIT 1", (kind, zeit, konto)).fetchone():
                        return None
                return {"zeit": zeit, "wochen": wochen, "kinder": len(konten), "probleme": sum(not eintraege[(k, w)] for k in konten for w in wochen)}

            # Vom jüngsten Eintrag rückwärts, nur so weit wie nötig. Alle Einträge eines Abrufs tragen denselben Zeitpunkt (seinen Beginn).
            zeit, eintraege, danach = None, {}, None  # danach: der Eintrag direkt nach dem Abruf
            zeilen = db.execute("SELECT quelle, zeit, ziel, ok FROM abruf_protokoll "
                                "WHERE quelle IN ('mensamax', 'mensamax-buchen', 'mensamax-nachlesen') ORDER BY rowid DESC")
            for quelle, z, ziel, ok in zeilen:
                if zeit is not None and (quelle != "mensamax" or z != zeit):
                    if abruf := pruefen(zeit, eintraege):
                        return abruf
                    zeit, eintraege, danach = None, {}, None
                if quelle != "mensamax":
                    danach = (quelle, z)
                    continue
                if zeit is None:
                    zeit, zaehlt = z, danach is None or (danach[0] != "mensamax-buchen" and danach != ("mensamax-nachlesen", z))
                if zaehlt:
                    kind, _, woche = ziel.rpartition(" ")
                    eintraege.setdefault((kind, woche), bool(ok))
            return pruefen(zeit, eintraege) if zeit is not None else None

    # ---- Mitteilungen hinter der Glocke (mitteilungen.py) ----
    def mitteilungen_beginn(self, jetzt: datetime) -> None:
        """Merkt sich einmalig, seit wann es die Glocke gibt: Ältere Ereignisse gelten als gelesen."""
        with self._verbindung() as db:
            db.execute("INSERT OR IGNORE INTO meta VALUES ('mitteilungen_beginn', ?)", (jetzt.isoformat(timespec="seconds"),))

    def mitteilung_merken(self, kennung: str, inhalt: dict, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO mitteilungen VALUES (?, ?, ?)",
                       (kennung, jetzt.isoformat(timespec="seconds"), json.dumps(inhalt, ensure_ascii=False)))

    @staticmethod
    def _stoerung_vorgeschichte(db: sqlite3.Connection, ab: str, kalender: set[str]) -> str:
        """Ab wann das Google-Protokoll nötig ist, damit eine zur Zeit `ab` laufende Störung ihren wirklichen Beginn behält (von ihm hängt ihre Kennung
        ab): bis vor den ersten Fehlabruf jedes Kalenders seit seinem letzten Erfolg. War dort ein anderer Kalender gestört, gehört auch dessen Beginn dazu."""
        platz = ", ".join("?" * len(kalender))
        while True:
            frueher = db.execute(
                "WITH vorher AS (SELECT ziel, zeit, ok, julianday(zeit) AS tag FROM abruf_protokoll "
                f"WHERE quelle = 'google' AND ziel IN ({platz}) AND julianday(zeit) < julianday(?)), "
                "gelesen AS (SELECT ziel, MAX(tag) AS tag FROM vorher WHERE ok GROUP BY ziel) "
                "SELECT zeit FROM vorher v WHERE NOT ok AND tag >= COALESCE((SELECT tag FROM gelesen g WHERE g.ziel = v.ziel), 0) ORDER BY tag LIMIT 1",
                (*kalender, ab)).fetchone()
            if frueher is None:
                return ab
            ab = frueher[0]

    def mitteilungen_grundlage(self, konto: str, ab: datetime, kalender: set[str] = frozenset()) -> dict:
        """Alles, woraus die Liste entsteht, aus demselben Datenbankstand. Das Abrufprotokoll reicht weiter zurück als `ab`, damit eine lange Störung ihren
        Beginn behält: bei MensaMax (wenige Abrufe am Tag) ganz, bei Google (alle zehn Minuten) so weit wie für diese Kalender nötig."""
        grenze = (ab.isoformat(timespec="seconds"),)
        with self.eine_transaktion(), self._verbindung() as db:
            beginn = db.execute("SELECT wert FROM meta WHERE schluessel = 'mitteilungen_beginn'").fetchone()
            return {
                "beginn": beginn[0] if beginn else None,
                "gelesen": dict(db.execute("SELECT id, stand FROM mitteilungen_gelesen WHERE konto = ?", (konto,)).fetchall()),
                "eigene": {k: {**json.loads(i), "zeit": z} for k, z, i in
                           db.execute("SELECT id, zeit, inhalt FROM mitteilungen WHERE julianday(zeit) >= julianday(?)", grenze)},
                "anfragen": [(k, json.loads(e), z) for k, e, z in db.execute(
                    "SELECT anfrage_id, ergebnis, erstellt FROM bestellanfragen WHERE julianday(erstellt) >= julianday(?) "
                    "AND anfrage_id NOT IN (SELECT anfrage_id FROM buchungen WHERE zustand = 'geplant')", grenze)],
                "protokoll": [(z, q, ziel, bool(ok), m) for z, q, ziel, ok, m in db.execute(
                    "SELECT zeit, quelle, ziel, ok, meldung FROM abruf_protokoll WHERE quelle = 'mensamax' "
                    "OR (quelle = 'google' AND julianday(zeit) >= julianday(?)) ORDER BY julianday(zeit), rowid",
                    (self._stoerung_vorgeschichte(db, *grenze, kalender),))],
                "hinweise": self.hinweise(offen=False)}

    def mitteilungen_gelesen(self, konto: str, staende: dict[str, str], vorher: dict[str, str], jetzt: datetime) -> None:
        """vorher: der Lesestand, mit dem geprüft wurde. Hat ein anderer Tab dieses Zugangs seitdem einen anderen gespeichert, bleibt dessen Eintrag:
        Eine verspätete Anfrage setzt ihn nicht auf einen älteren Stand zurück (Review PR #106)."""
        with self._verbindung() as db:
            db.executemany("INSERT INTO mitteilungen_gelesen (konto, id, stand, zeit) VALUES (?, ?, ?, ?) "
                           "ON CONFLICT (konto, id) DO UPDATE SET stand = excluded.stand, zeit = excluded.zeit WHERE stand IS ?",
                           [(konto, k, stand, jetzt.isoformat(timespec="seconds"), vorher.get(k)) for k, stand in staende.items()])

    def aufraeumen(self, jetzt: datetime) -> int:
        """Löscht abgerufene Stände und Protokoll, die älter als ein Jahr sind (E7)."""
        grenze = (jetzt - timedelta(days=AUFBEWAHRUNG_TAGE)).isoformat(timespec="seconds")
        with self._verbindung() as db:
            geloescht = sum(db.execute(f"DELETE FROM {tabelle} WHERE julianday({feld}) < julianday(?)", (grenze,)).rowcount
                            for tabelle, feld in (("abruf_essen", "abgerufen"), ("abruf_guthaben", "abgerufen"),
                                                  ("abruf_protokoll", "zeit"), ("hinweise", "zeit")))
            # Mitteilungen zeigt homebase 30 Tage lang (mitteilungen.py). Der Vermerk „gelesen“ entsteht nie vor seiner Mitteilung.
            grenze_mitteilungen = (jetzt - timedelta(days=mitteilungen.TAGE + 1)).isoformat(timespec="seconds")
            for tabelle in ("mitteilungen", "mitteilungen_gelesen"):
                db.execute(f"DELETE FROM {tabelle} WHERE julianday(zeit) < julianday(?)", (grenze_mitteilungen,))
            # Blocker im Arbeitskalender (arbeitskalender.py) samt Arbeitsadresse: 30 Tage nach ihrem Tag
            db.execute("DELETE FROM arbeitsblocker WHERE datum < ?", ((jetzt - timedelta(days=30)).date().isoformat(),))
            # Aktionsprotokoll der Buchungen (und ihre gespeicherten Ergebnisse) ebenfalls nach einem Jahr; offene nie.
            # Ein Auftrag (Buchungszeilen und gespeichertes Ergebnis) wird nur als Ganzes gelöscht: erst wenn keine seiner Zeilen mehr
            # offen ist (sonst baut klaeren sein Ergebnis aus den übrigen Zeilen neu auf und verlöre die bestätigten Tage) und seine
            # letzte Änderung (geplant, gesendet oder beendet, die späteste Zeile) älter als ein Jahr ist. So zählt ein spät geklärter
            # Auftrag ab seiner Klärung, und Meldungen und Ergebnis verschwinden gemeinsam (Review PR #37).
            fertig = ("SELECT anfrage_id FROM buchungen GROUP BY anfrage_id HAVING SUM(zustand IN ('geplant', 'gesendet', 'unklar')) = 0 "
                      "AND MAX(julianday(COALESCE(beendet, gesendet, geplant))) < julianday(?)")
            db.execute(f"DELETE FROM bestellanfragen WHERE anfrage_id IN ({fertig})", (grenze,))
            geloescht += db.execute(f"DELETE FROM buchungen WHERE anfrage_id IN ({fertig})", (grenze,)).rowcount
            # Ergebnisse ohne Buchungszeilen (z. B. ein Automatik-Lauf ohne Klick) nach ihrem eigenen Alter.
            db.execute("DELETE FROM bestellanfragen WHERE julianday(erstellt) < julianday(?) AND anfrage_id NOT IN "
                       "(SELECT anfrage_id FROM buchungen)", (grenze,))
            # Gespeicherte Termine: letzter erfolgreicher Abruf älter als ein Jahr (z. B. nur noch Fehler).
            geloescht += db.execute("DELETE FROM abruf_kalender WHERE julianday(COALESCE(abgerufen, versucht)) < julianday(?)",
                                    (grenze,)).rowcount
            if geloescht:
                self._version_erhoehen(db)
        return geloescht

    def abrufe_loeschen(self) -> None:
        """Widerruf (E7): alle abgerufenen echten Daten und das Abrufprotokoll löschen. Der neue Widerrufsstand sagt einer
        gerade laufenden Google-Anmeldung im Webserver, dass sie ihren Zugang nicht behalten darf."""
        with self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('widerruf', ?)", (secrets.token_hex(8),))
            db.execute("DELETE FROM meta WHERE schluessel LIKE 'google_verbindung/%'")
            for tabelle in ("abruf_essen", "abruf_guthaben", "abruf_kalender", "abruf_protokoll", "buchungen", "hinweise",
                            "push_geraete", "mitteilungen", "mitteilungen_gelesen", "arbeitsblocker"):
                db.execute(f"DELETE FROM {tabelle}")
            db.execute("DELETE FROM meta WHERE schluessel IN ('seitencheck', 'arbeitskalender', 'arbeitskalender_stand', 'arbeitskalender_ziel')")
            db.execute("DELETE FROM bestellanfragen WHERE ergebnis LIKE '%\"simulation\": false%'")
            self._version_erhoehen(db)
        with closing(sqlite3.connect(self.pfad)) as db:
            db.execute("VACUUM")  # gelöschte Inhalte auch aus der Datei entfernen

    # --- Schreiben ------------------------------------------------------------
    def rhythmus_speichern(self, version: dict, jetzt: datetime, zusatz_pruefung=None) -> dict:
        """Speichert eine Version (ersetzt eine Version mit gleichem Gültigkeitsbeginn) nach Prüfung.
        zusatz_pruefung(geprueft) darf ValueError auslösen; dann wird nichts gespeichert."""
        with self.sperre:
            roh = self.roh()
            roh["wochenrhythmus"] = [v for v in roh["wochenrhythmus"] if v["gueltig_ab"] != version["gueltig_ab"]] + [version]
            geprueft = daten_modul.pruefen(roh)
            if zusatz_pruefung is not None:
                zusatz_pruefung(geprueft)
            with self._verbindung() as db:
                db.execute("INSERT OR REPLACE INTO rhythmus VALUES (?, ?, ?)",
                           (version["gueltig_ab"], json.dumps(version), jetzt.isoformat(timespec="seconds")))
            return geprueft

    def ausnahme_zu_anfrage(self, anfrage_id: str) -> str | None:
        """Kennung der Ausnahme, die mit dieser Anfrage-Kennung schon angelegt wurde (oder None)."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT id FROM ausnahmen WHERE anfrage_id = ?", (anfrage_id,)).fetchone()
        return zeile[0] if zeile else None

    def ausnahme_anlegen(self, ausnahme: dict, anfrage_id: str, jetzt: datetime) -> tuple[str, bool, dict]:
        """Legt eine Ausnahme an. Dieselbe Anfrage-Kennung erzeugt nie eine zweite Ausnahme."""
        ids, angelegt, geprueft = self.ausnahmen_anlegen([ausnahme], anfrage_id, jetzt)
        return ids[0], angelegt, geprueft

    def ausnahmen_anlegen(self, ausnahmen: list[dict], anfrage_id: str, jetzt: datetime) -> tuple[list[str], bool, dict]:
        """Legt eine oder mehrere Ausnahmen (z. B. dieselbe für beide Kinder) gemeinsam an: alle oder keine. Dieselbe
        Anfrage-Kennung erzeugt nie eine zweite Ausnahme. Die erste trägt die Kennung, alle gehören über die Spalte „gruppe“ zu ihr;
        weitere haben keine eigene Kennung, damit sie mit keiner früher gespeicherten Kennung zusammenstoßen."""
        if not ausnahmen:
            raise ValueError("Keine Ausnahme angegeben.")
        with self.sperre:
            with self._verbindung() as db:
                erste = db.execute("SELECT id FROM ausnahmen WHERE anfrage_id = ?", (anfrage_id,)).fetchone()
                weitere = db.execute("SELECT id FROM ausnahmen WHERE gruppe = ? AND anfrage_id IS NULL ORDER BY rowid",
                                     (anfrage_id,)).fetchall() if erste else []
            if erste:
                return [erste[0], *(w[0] for w in weitere)], False, self.daten()
            eintraege = [{**a, "id": f"x{secrets.token_hex(6)}"} for a in ausnahmen]
            roh = self.roh()
            roh["ausnahmen"].extend(eintraege)
            geprueft = daten_modul.pruefen(roh)
            zeit = jetzt.isoformat(timespec="seconds")
            with self._verbindung() as db:
                for i, eintrag in enumerate(eintraege):
                    db.execute("INSERT INTO ausnahmen (id, anfrage_id, inhalt, erstellt, gruppe) VALUES (?, ?, ?, ?, ?)",
                               (eintrag["id"], anfrage_id if i == 0 else None, json.dumps(eintrag), zeit, anfrage_id))
            return [e["id"] for e in eintraege], True, geprueft

    def ausnahmen_geaendert(self, kennungen: list[str], anfrage_id: str) -> bool:
        """Ob genau diese Anfrage die Ausnahmen zuletzt geändert hat (Wiederholung nach einer verlorenen Antwort)."""
        with self._verbindung() as db:
            staende = [db.execute("SELECT aenderung FROM ausnahmen WHERE id = ?", (k,)).fetchone() for k in kennungen]
        return bool(staende) and all(s is not None and s[0] == anfrage_id for s in staende)

    def ausnahmen_aendern(self, neue: list[dict], anfrage_id: str) -> dict:
        """Ersetzt den Inhalt vorhandener Ausnahmen (gleiche Kennung, gleicher Platz in der Reihenfolge): alle oder keine."""
        je_id = {a["id"]: a for a in neue}
        with self.sperre:
            roh = self.roh()
            if not je_id or len(je_id) != len(neue) or not set(je_id) <= {a["id"] for a in roh["ausnahmen"]}:
                raise daten_modul.DatenFehler("Ausnahme nicht gefunden")
            roh["ausnahmen"] = [je_id.get(a["id"], a) for a in roh["ausnahmen"]]
            geprueft = daten_modul.pruefen(roh)
            with self._verbindung() as db:
                for kennung, eintrag in je_id.items():
                    db.execute("UPDATE ausnahmen SET inhalt = ?, aenderung = ? WHERE id = ? AND geloescht IS NULL", (json.dumps(eintrag), anfrage_id, kennung))
            return geprueft

    def sim_buchen(self, kind: str, datum: str, anfrage_id: str, jetzt: datetime) -> None:
        """Simulationsbuchung; eine zweite Buchung desselben Tages ändert nichts."""
        with self._verbindung() as db:
            db.execute("DELETE FROM sim_unklar WHERE kind = ? AND datum = ?", (kind, datum))
            db.execute("DELETE FROM sim_abbestellt WHERE kind = ? AND datum = ?", (kind, datum))
            db.execute("INSERT OR IGNORE INTO sim_bestellungen VALUES (?, ?, ?, ?)",
                       (kind, datum, jetzt.isoformat(timespec="seconds"), anfrage_id))

    def sim_abbestellen(self, kind: str, datum: str, jetzt: datetime) -> None:
        """Simulations-Abbestellung; eine zweite Abbestellung desselben Tages ändert nichts."""
        with self._verbindung() as db:
            db.execute("DELETE FROM sim_unklar WHERE kind = ? AND datum = ?", (kind, datum))
            db.execute("DELETE FROM sim_bestellungen WHERE kind = ? AND datum = ?", (kind, datum))
            db.execute("INSERT OR IGNORE INTO sim_abbestellt VALUES (?, ?, ?)", (kind, datum, jetzt.isoformat(timespec="seconds")))

    def termin_umplanen(self, termin_id: str, start: str, ende: str, jetzt: datetime) -> dict:
        """Kalender-Simulator: verschiebt einen Termin nach vollständiger Prüfung der Daten."""
        with self.sperre:
            roh = self.roh()
            termin = next((t for t in roh["termine"] if t.get("id") == termin_id), None)
            if termin is None:
                raise daten_modul.DatenFehler(f"Termin '{termin_id}' nicht gefunden")
            termin["start"], termin["ende"] = start, ende
            geprueft = daten_modul.pruefen(roh)
            with self._verbindung() as db:
                db.execute("INSERT OR REPLACE INTO sim_termine VALUES (?, ?, ?, ?)",
                           (termin_id, start, ende, jetzt.isoformat(timespec="seconds")))
            return geprueft

    def sim_unklar(self, kind: str, datum: str, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT OR IGNORE INTO sim_unklar VALUES (?, ?, ?)", (kind, datum, jetzt.isoformat(timespec="seconds")))

    def bestellanfrage_laden(self, anfrage_id: str) -> dict | None:
        with self._verbindung() as db:
            zeile = db.execute("SELECT ergebnis FROM bestellanfragen WHERE anfrage_id = ?", (anfrage_id,)).fetchone()
        return json.loads(zeile[0]) if zeile else None

    # --- Buchungen bei echtem MensaMax (Aktionsprotokoll) ----------------------------
    def buchung_planen(self, anfrage_id: str, aktion: str, zeilen: list[tuple], jetzt: datetime,
                       konten: dict[str, str] | None = None) -> str | None:
        """Legt je Kind und Tag einen Eintrag "geplant" an (alles oder nichts). Gibt einen Grund zurück, wenn nichts geplant wurde:
        Für ein Kind und einen Tag ist noch eine andere Aktion offen. Dieselbe Kennung legt nie zweimal an (sie führt nie ein
        zweites Mal aus). zeilen: (Kind, Datum, Preis) oder (Kind, Datum, Preis, Menü); das Menü bleibt gespeichert, damit das
        spätere Nachlesen nur genau dieses Menü als Erfolg bestätigt (homebase sendet immer das Standardmenü)."""
        zeit = jetzt.isoformat(timespec="seconds")
        with self.sperre, self._verbindung() as db:
            if db.execute("SELECT 1 FROM buchungen WHERE anfrage_id = ?", (anfrage_id,)).fetchone():
                return "Diese Kennung wurde schon verwendet."
            for kind, datum, *_ in zeilen:
                offen = db.execute("SELECT 1 FROM buchungen WHERE kind = ? AND datum = ? AND zustand IN ('geplant', 'gesendet', 'unklar')",
                                   (kind, datum)).fetchone()
                if offen:
                    return (f"Für {datum} ist noch eine Bestellung oder Abbestellung offen. Bitte zuerst warten, bis homebase sie "
                            "bei MensaMax geklärt hat (Abruf), oder in MensaMax prüfen.")
            for kind, datum, preis, *menue in zeilen:
                db.execute("INSERT INTO buchungen (anfrage_id, kind, datum, aktion, preis_cent, zustand, konto, menue, geplant) "
                           "VALUES (?, ?, ?, ?, ?, 'geplant', ?, ?, ?)",
                           (anfrage_id, kind, datum, aktion, preis, (konten or {}).get(kind), menue[0] if menue else None, zeit))
        return None

    def buchung_senden(self, anfrage_id: str, kind: str, datum: str, jetzt: datetime, preis_cent: int | None | object = ...,
                       preis_hinweis: str | None = None) -> None:
        """"geplant" -> "gesendet", unmittelbar bevor der Klick ausgelöst wird. Ohne diesen Zustand wird nie gesendet.
        preis_cent (nur angegeben im Durchgang mit ungelesenen Tagen, Kern 1.1.0): der Preis, den MensaMax vor dem Klick zeigte; er
        ersetzt den Preis der Vorschau im selben Schritt, zusammen mit dem Hinweis auf eine Abweichung (preis_hinweis)."""
        preis = () if preis_cent is ... else (preis_cent, preis_hinweis)
        setzen = ", preis_cent = ?, preis_hinweis = ?" if preis else ""
        with self.sperre, self._verbindung() as db:
            geaendert = db.execute(f"UPDATE buchungen SET zustand = 'gesendet', gesendet = ?{setzen} WHERE anfrage_id = ? AND kind = ? "
                                   "AND datum = ? AND zustand = 'geplant'",
                                   (jetzt.isoformat(timespec="seconds"), *preis, anfrage_id, kind, datum)).rowcount
        if geaendert != 1:
            raise RuntimeError("Buchung nicht im Zustand 'geplant'.")

    def buchung_setzen(self, anfrage_id: str, kind: str, datum: str, zustand: str, grund: str | None, jetzt: datetime,
                       nur_aus: tuple[str, ...] = BUCHUNG_OFFEN, manuell: bool = False) -> bool:
        """Setzt den Zustand eines offenen Eintrags (nur aus den angegebenen Zuständen). manuell: Der Ausgang ist nur in MensaMax
        selbst zu klären (z. B. weitere Tage geändert); das Nachlesen bestätigt ihn nie als Erfolg."""
        if zustand not in BUCHUNG_ZUSTAENDE:
            raise ValueError(zustand)
        platz = ", ".join("?" * len(nur_aus))
        beendet = jetzt.isoformat(timespec="seconds") if zustand not in BUCHUNG_OFFEN else None
        with self.sperre, self._verbindung() as db:
            return db.execute(f"UPDATE buchungen SET zustand = ?, grund = ?, beendet = ?, manuell = ? WHERE anfrage_id = ? AND kind = ? "
                              f"AND datum = ? AND zustand IN ({platz})",
                              (zustand, grund, beendet, int(manuell), anfrage_id, kind, datum, *nur_aus)).rowcount == 1

    def buchungen(self, anfrage_id: str | None = None, nur_offen: bool = False) -> list[dict]:
        bedingung, werte = [], []
        if anfrage_id is not None:
            bedingung.append("anfrage_id = ?")
            werte.append(anfrage_id)
        if nur_offen:
            bedingung.append("zustand IN ('geplant', 'gesendet', 'unklar')")
        with self._verbindung() as db:
            zeilen = db.execute("SELECT anfrage_id, kind, datum, aktion, preis_cent, zustand, grund, konto, manuell, geplant, gesendet, beendet, "
                                "menue, preis_hinweis FROM buchungen"
                                + (" WHERE " + " AND ".join(bedingung) if bedingung else "") + " ORDER BY geplant, kind, datum", werte).fetchall()
        felder = ("anfrage_id", "kind", "datum", "aktion", "preis_cent", "zustand", "grund", "konto", "manuell", "geplant", "gesendet", "beendet",
                  "menue", "preis_hinweis")
        return [dict(zip(felder, z)) for z in zeilen]

    def frist_gemeldet(self, grund_anfang: str) -> frozenset[tuple[str, str]]:
        """(Kind, ISO-Datum) aller Abbestellungen, die MensaMax mit der Rückfrage zur abgelaufenen Bestellfrist beantwortet hat
        (homebase wählte „Nein“, Grund beginnt mit grund_anfang). Maßgeblich ist nur der letzte Abbestellversuch je Kind und Tag:
        Blieb danach ein „Ja“ ohne Wirkung, empfiehlt homebase kein weiteres „Trotzdem abbestellen“, sondern einen Blick in MensaMax."""
        with self._verbindung() as db:
            zeilen = db.execute("SELECT kind, datum, zustand, grund FROM buchungen WHERE aktion = 'abbestellen' "
                                "ORDER BY geplant, rowid").fetchall()
        letzter = {(k, d): (z, g or "") for k, d, z, g in zeilen}
        return frozenset(schluessel for schluessel, (z, g) in letzter.items()
                         if z == "nicht_gebucht" and g.startswith(grund_anfang))

    def bestellanfrage_ersetzen(self, anfrage_id: str, ergebnis: dict, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO bestellanfragen VALUES (?, ?, ?)",
                       (anfrage_id, json.dumps(ergebnis), jetzt.isoformat(timespec="seconds")))

    def bestellanfrage_speichern(self, anfrage_id: str, ergebnis: dict, jetzt: datetime) -> None:
        with self._verbindung() as db:
            db.execute("INSERT OR IGNORE INTO bestellanfragen VALUES (?, ?, ?)",
                       (anfrage_id, json.dumps(ergebnis), jetzt.isoformat(timespec="seconds")))

    def anfrage_klaeren(self, anfrage_id: str, jetzt: datetime) -> dict | None:
        """Gespeichertes Ergebnis eines Auftrags oder, falls es keines gibt, die Kennung dauerhaft verwerfen
        (Rückgabe None). Beides in einer Schreibtransaktion, damit keine Buchung dazwischen speichert."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT ergebnis FROM bestellanfragen WHERE anfrage_id = ?", (anfrage_id,)).fetchone()
            if zeile:
                return json.loads(zeile[0])
            db.execute("INSERT OR IGNORE INTO verworfene_anfragen VALUES (?, ?)", (anfrage_id, jetzt.isoformat(timespec="seconds")))
        return None

    def anfrage_verworfen(self, anfrage_id: str) -> bool:
        with self._verbindung() as db:
            return db.execute("SELECT 1 FROM verworfene_anfragen WHERE anfrage_id = ?", (anfrage_id,)).fetchone() is not None

    def einstellungen_laden(self) -> dict | None:
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'einstellungen'").fetchone()
        return json.loads(zeile[0]) if zeile else None

    def einstellungen_speichern(self, werte: dict) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('einstellungen', ?)", (json.dumps(werte),))

    def automatik_laden(self) -> dict | None:
        """Einstellung „Automatisch bestellen“ (eigener Eintrag, damit ältere Versionen die übrigen Einstellungen weiter lesen)."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'automatik'").fetchone()
        try:
            return json.loads(zeile[0]) if zeile else None
        except (TypeError, ValueError):  # beschädigt: die Automatik startet ausgeschaltet, die App startet trotzdem
            return None

    def automatik_speichern(self, werte: dict) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('automatik', ?)", (json.dumps(werte),))

    # --- Blocker im Arbeitskalender (arbeitskalender.py) --------------------------
    def _meta_json(self, schluessel: str) -> dict:
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = ?", (schluessel,)).fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else {}
        except (TypeError, ValueError):
            return {}
        return wert if isinstance(wert, dict) else {}

    def arbeitskalender_laden(self) -> dict[str, dict]:
        """Einstellung je Person (eigener Eintrag wie bei der Automatik)."""
        return self._meta_json("arbeitskalender")

    def arbeitskalender_speichern(self, person: str, werte: dict) -> None:
        with self.sperre:
            alt = self.arbeitskalender_laden()
            if alt.get(person) == werte:
                return
            neu, stand = {**alt, person: werte}, {**self._meta_json("arbeitskalender_stand"), person: secrets.token_hex(8)}
            with self._verbindung() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('arbeitskalender', ?)", (json.dumps(neu, ensure_ascii=False),))
                db.execute("INSERT OR REPLACE INTO meta VALUES ('arbeitskalender_stand', ?)", (json.dumps(stand),))

    def arbeitskalender_stand(self, person: str) -> str:
        """Zufälliges Kennzeichen der Einstellung, neu bei jeder Änderung. Verrät nichts über ihren Inhalt."""
        return self._meta_json("arbeitskalender_stand").get(person, "")

    def blocker_kalender(self) -> dict:
        """Der eigene Google-Kalender für neue Blocker: {"konto", "verbindung", "google_id"}, dazu "konten": Google-Kennung -> Konto aller bisher
        benutzten, damit verschickte Blocker nach einem Kontowechsel änderbar bleiben. Ohne Ziel fehlen die ersten drei."""
        return self._meta_json("arbeitskalender_ziel")

    def blocker_kalender_setzen(self, wert: dict | None) -> None:
        with self.sperre:
            konten = {**self.blocker_kalender().get("konten", {}), **({wert["google_id"]: wert["konto"]} if wert else {})}
            with self._verbindung() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('arbeitskalender_ziel', ?)", (json.dumps({**(wert or {}), "konten": konten}),))

    def blocker(self, nur_aktive: bool = False, nur_offene: bool = False) -> list[dict]:
        """nur_aktive: gewünschte Blocker (senden, gesendet); nur_offene: was noch an Google geht (senden, absagen)."""
        felder = ("id", "person", "datum", "richtung", "zeiten", "von", "bis", "adresse", "zustand", "stand", "kalender", "google_bis",
                  "google_datum", "versuche", "naechster", "meldung")
        wo = "WHERE zustand IN ('senden', 'gesendet')" if nur_aktive else "WHERE zustand IN ('senden', 'absagen')" if nur_offene else ""
        with self._verbindung() as db:
            zeilen = db.execute(f"SELECT {', '.join(felder)} FROM arbeitsblocker {wo} ORDER BY datum, von, id").fetchall()
        return [{**dict(zip(felder, z)), "zeiten": json.loads(z[4])} for z in zeilen]

    def blocker_anlegen(self, b: dict, jetzt: datetime) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT INTO arbeitsblocker (id, person, datum, richtung, zeiten, von, bis, adresse, zustand, geaendert) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'senden', ?)", (b["id"], b["person"], b["datum"], b["richtung"], json.dumps(b["zeiten"]),
                                                                       b["von"], b["bis"], b["adresse"], jetzt.isoformat(timespec="seconds")))

    # stand zählt jede gewollte Änderung: Das Ergebnis eines Versands gilt nur, wenn sich der Blocker währenddessen nicht geändert hat.
    def blocker_aendern(self, kennung: str, neu: dict, jetzt: datetime) -> None:
        """Neue Zeiten, mit „datum“ auch ein anderer Tag. google_datum hält dann fest, an welchem Tag Google den Blocker noch kennt."""
        with self.sperre, self._verbindung() as db:
            db.execute("UPDATE arbeitsblocker SET google_datum = CASE WHEN google_bis IS NULL THEN NULL ELSE COALESCE(google_datum, datum) END, "
                       "datum = COALESCE(?, datum), zeiten = ?, von = ?, bis = ?, zustand = 'senden', stand = stand + 1, versuche = 0, naechster = NULL, "
                       "meldung = NULL, geaendert = ? WHERE id = ? AND zustand IN ('senden', 'gesendet')",
                       (neu.get("datum"), json.dumps(neu["zeiten"]), neu["von"], neu["bis"], jetzt.isoformat(timespec="seconds"), kennung))

    def blocker_absagen(self, kennung: str, jetzt: datetime) -> None:
        """Was Google nie bekommen hat (kalender leer), ist damit schon erledigt."""
        with self.sperre, self._verbindung() as db:
            db.execute("UPDATE arbeitsblocker SET zustand = CASE WHEN kalender IS NULL THEN 'abgesagt' ELSE 'absagen' END, stand = stand + 1, versuche = 0, "
                       "naechster = NULL, meldung = NULL, geaendert = ? WHERE id = ? AND zustand IN ('senden', 'gesendet')",
                       (jetzt.isoformat(timespec="seconds"), kennung))

    def blocker_versuch(self, b: dict, kalender: str | None) -> bool:
        """Vor dem Senden. google_datum und google_bis sind das späteste Ende, das Google kennen kann, auch wenn die Antwort verloren geht."""
        bekannt = (b["google_datum"] or b["datum"], b["google_bis"]) if b["google_bis"] else ("", "")
        tag, bis = max(bekannt, (b["datum"], b["bis"])) if kalender is not None else (None, None)
        with self.sperre, self._verbindung() as db:
            return db.execute("UPDATE arbeitsblocker SET kalender = ?, google_datum = ?, google_bis = ? WHERE id = ? AND stand = ?",
                              (kalender, tag, bis, b["id"], b["stand"])).rowcount == 1

    def blocker_fertig(self, b: dict, zustand: str, jetzt: datetime) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("UPDATE arbeitsblocker SET zustand = ?1, google_bis = CASE WHEN ?1 = 'gesendet' THEN bis ELSE google_bis END, "
                       "google_datum = CASE WHEN ?1 = 'gesendet' THEN datum ELSE google_datum END, versuche = 0, "
                       "naechster = NULL, meldung = NULL, geaendert = ?2 WHERE id = ?3 AND stand = ?4",
                       (zustand, jetzt.isoformat(timespec="seconds"), b["id"], b["stand"]))

    def blocker_fehler(self, b: dict, versuche: int, naechster: datetime, meldung: str) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("UPDATE arbeitsblocker SET versuche = ?, naechster = ?, meldung = ? WHERE id = ? AND stand = ?",
                       (versuche, naechster.isoformat(timespec="seconds"), meldung, b["id"], b["stand"]))

    def automatik_woche(self) -> dict | None:
        """Lauf der Automatik in der zuletzt bearbeiteten Kalenderwoche: {"woche": Montag, "kennung", "abgeschlossen"}. Wird vor dem
        ersten möglichen Senden gespeichert, damit ein Neustart den Lauf wiedererkennt."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'automatik_woche'").fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else None
        except (TypeError, ValueError):
            return None
        return wert if isinstance(wert, dict) and isinstance(wert.get("woche"), str) else None

    def automatik_woche_setzen(self, wert: dict) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('automatik_woche', ?)", (json.dumps(wert),))

    def erinnerung_beanspruchen(self, tag: date) -> bool:
        """Merkt sich den Abend der Erinnerung, bevor sie verschickt wird. False: für diesen Abend schon erledigt (auch vor einem Neustart)."""
        with self.sperre, self._verbindung() as db:
            return db.execute("INSERT INTO meta VALUES ('erinnerung_tag', ?) ON CONFLICT (schluessel) DO UPDATE SET wert = excluded.wert "
                              "WHERE wert < excluded.wert", (tag.isoformat(),)).rowcount == 1

    def erinnerung_erledigt(self, tag: date) -> bool:
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'erinnerung_tag'").fetchone()
        return zeile is not None and zeile[0] >= tag.isoformat()

    def automatik_wartet(self) -> dict | None:
        """Fehlversuche der Automatik je noch offener Zielwoche, Wartefrist und Meldung (überdauert einen Neustart):
        {"versuche": {Zielwoche: Anzahl}, "naechster", "meldung"} oder None."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'automatik_wartet'").fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else None
        except (TypeError, ValueError):
            return None
        return wert if isinstance(wert, dict) else None

    def automatik_wartet_setzen(self, wert: dict | None) -> None:
        with self.sperre, self._verbindung() as db:
            if wert is None:
                db.execute("DELETE FROM meta WHERE schluessel = 'automatik_wartet'")
            else:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('automatik_wartet', ?)", (json.dumps(wert),))

    # --- Geräte mit Pushnachrichten (push.py) ---
    def push_geraete(self) -> list[dict]:
        with self._verbindung() as db:
            zeilen = db.execute("SELECT endpunkt, konto, p256dh, auth, schluessel, auch_fertig, zuletzt, fehler FROM push_geraete "
                                "ORDER BY gesehen DESC, rowid DESC").fetchall()
        return [dict(zip(("endpunkt", "konto", "p256dh", "auth", "schluessel", "auch_fertig", "zuletzt", "fehler"), z)) for z in zeilen]

    def push_geraet_setzen(self, konto: str, geraet: dict, schluessel: str, jetzt: datetime, hoechstens: int) -> None:
        """Trägt ein Gerät ein oder frischt es auf; je Konto bleiben die zuletzt gesehenen."""
        with self.sperre, self._verbindung() as db:
            db.execute("INSERT INTO push_geraete VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL) ON CONFLICT (endpunkt) DO UPDATE SET "
                       "konto = excluded.konto, p256dh = excluded.p256dh, auth = excluded.auth, schluessel = excluded.schluessel, "
                       "auch_fertig = excluded.auch_fertig, gesehen = excluded.gesehen",
                       (geraet["endpunkt"], konto, geraet["p256dh"], geraet["auth"], schluessel, int(geraet["auch_fertig"]),
                        jetzt.astimezone(timezone.utc).isoformat()))
            db.execute("DELETE FROM push_geraete WHERE konto = ?1 AND endpunkt <> ?2 AND endpunkt NOT IN (SELECT endpunkt FROM push_geraete "
                       "WHERE konto = ?1 AND endpunkt <> ?2 ORDER BY gesehen DESC, rowid DESC LIMIT ?3)",
                       (konto, geraet["endpunkt"], hoechstens - 1))

    def push_geraet_loeschen(self, endpunkt: str, konto: str | None = None) -> bool:
        with self.sperre, self._verbindung() as db:
            return db.execute("DELETE FROM push_geraete WHERE endpunkt = ? AND konto = COALESCE(?, konto)", (endpunkt, konto)).rowcount == 1

    def push_konto_loeschen(self, konto: str) -> None:
        with self.sperre, self._verbindung() as db:
            db.execute("DELETE FROM push_geraete WHERE konto = ?", (konto,))

    def push_ergebnis(self, endpunkt: str, fehler: str | None, jetzt: datetime) -> None:
        """Ausgang des letzten Versands an dieses Gerät (für Profil → Zugang)."""
        with self.sperre, self._verbindung() as db:
            db.execute("UPDATE push_geraete SET zuletzt = ?, fehler = ? WHERE endpunkt = ?",
                       (jetzt.isoformat(timespec="seconds"), fehler, endpunkt))

    def warteschlange_laden(self) -> list[list[str]]:
        """Bestellungen, die beim Ende der App noch in der Warteschlange standen (Bestellkern)."""
        with self._verbindung() as db:
            zeile = db.execute("SELECT wert FROM meta WHERE schluessel = 'warteschlange'").fetchone()
        try:
            wert = json.loads(zeile[0]) if zeile else []
        except (TypeError, ValueError):
            return []
        return [e for e in wert if isinstance(e, list) and all(isinstance(k, str) for k in e)] if isinstance(wert, list) else []

    def warteschlange_setzen(self, kennungen: list[list[str]]) -> None:
        with self.sperre, self._verbindung() as db:
            if kennungen:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('warteschlange', ?)", (json.dumps(kennungen),))
            else:
                db.execute("DELETE FROM meta WHERE schluessel = 'warteschlange'")

    def bestellanfragen(self, praefix: str, anzahl: int) -> list[tuple[str, dict, str]]:
        """Die neuesten gespeicherten Ergebnisse, deren Kennung mit `praefix` beginnt: (Kennung, Ergebnis, erstellt)."""
        muster = praefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        with self._verbindung() as db:
            zeilen = db.execute("SELECT anfrage_id, ergebnis, erstellt FROM bestellanfragen WHERE anfrage_id LIKE ? ESCAPE '\\' "
                                "ORDER BY erstellt DESC, anfrage_id DESC LIMIT ?", (muster, anzahl)).fetchall()
        return [(a, json.loads(e), z) for a, e, z in zeilen]

    def ausnahme_loeschen(self, ausnahme_id: str, jetzt: datetime) -> bool:
        with self.sperre, self._verbindung() as db:
            geaendert = db.execute("UPDATE ausnahmen SET geloescht = ? WHERE id = ? AND geloescht IS NULL",
                                   (jetzt.isoformat(timespec="seconds"), ausnahme_id)).rowcount
            return geaendert == 1


class _Transaktion:
    """Eine Verbindung je Vorgang; alles darin wird gemeinsam gespeichert oder verworfen.

    SQLite kennt keine Reihenfolge: Wer wartet, fragt in Abständen bis 0,1 Sekunden nach. Schreibt ein Abruf viele Wochen dicht
    hintereinander, käme eine Anfrage sonst nie dazwischen und bräche mit „database is locked“ ab. `anstehen` hält deshalb, wer
    gerade auf die Datenbank wartet; der nächste Schreibvorgang stellt sich dahinter an. Die Sperre endet mit dem Beginn der
    Transaktion. Nach WARTEN Sekunden geht es ohne sie weiter, damit sich lange Wartezeiten nicht aufaddieren."""

    WARTEN = 10

    def __init__(self, db: sqlite3.Connection, anstehen: threading.Lock):
        self.db = db
        self.anstehen = anstehen

    def __enter__(self) -> sqlite3.Connection:
        dran = self.anstehen.acquire(timeout=self.WARTEN)
        try:
            self.db.execute("BEGIN IMMEDIATE")
        finally:
            if dran:
                self.anstehen.release()
        return self.db

    def __exit__(self, typ, wert, spur):
        with closing(self.db):
            if typ is None:
                self.db.execute("COMMIT")
            else:
                self.db.execute("ROLLBACK")
        return False
