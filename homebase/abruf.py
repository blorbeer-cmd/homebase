"""Echte Quellen lesen und den Stand im Datenordner speichern (lesender Pilot).

    python -m homebase.abruf google      Google-Kalender lesen (alle 10 Minuten planen)
    python -m homebase.abruf mensamax    MensaMax-Bestellstand lesen (z. B. täglich 6 Uhr und 14 Uhr)
    python -m homebase.abruf alle        beides
    python -m homebase.abruf protokoll   letzte Abrufe anzeigen (ohne Inhalte)

Rückgabe: 0 alles gelesen, 1 teils „Stand unbekannt“, 2 Fehler vor dem Lesen, 3 anderer Abruf läuft,
4 MensaMax: keine einzige Woche gelesen (z. B. Browser startet nicht).

Braucht HOMEBASE_DATEN (lokale Familiendatei mit Zuordnung der Quellen) und HOMEBASE_DATENORDNER.
Nur Lesen: Dieses Programm bestellt nichts, bestellt nichts ab und ändert keinen Kalender.
Ausgaben nennen nur Quelle, Kalender bzw. Kind, Anzahl und Fehlerart, nie Termintitel oder Gerichte.
"""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from . import daten as daten_modul, geheim as geheim_modul, regeln, speicher as speicher_modul
from .bestellkern import abruf as _kern
from .quellen import google_kalender, konfiguration

# Paket 3: Lesen und Speichern des MensaMax-Stands kommen aus dem gemeinsamen Bestellkern (homebase/bestellkern/abruf.py);
# hier bleiben die Abrufsperre, Google und die Kommandozeile.
AbrufFehler = _kern.AbrufFehler
GELESEN = _kern.GELESEN
INSTALLIEREN = _kern.INSTALLIEREN
MENSAMAX_WOCHEN = _kern.MENSAMAX_WOCHEN
MENSAMAX_MAX_WOCHEN_VORAUS = _kern.MENSAMAX_MAX_WOCHEN_VORAUS
playwright_pruefen = _kern.playwright_pruefen
mensamax_wochen = _kern.mensamax_wochen
seite_pruefen = _kern.seite_pruefen
mensamax_speichern = _kern.mensamax_speichern

SPERRDATEI = "abruf.lock"


class AbrufBelegt(AbrufFehler):
    """Ein anderer Abruf hält die Sperre (abruf.allein)."""


BELEGT = 3  # Rückgabe von main(), wenn gerade ein anderer Abruf läuft (der Zeitplan versucht es dann bald erneut)
# Rückgabe von main(), wenn MensaMax gelesen werden sollte, aber keine einzige Woche gelesen wurde (z. B. Browser startet
# nicht). Anders als 1 (teils „Stand unbekannt“) gilt der geplante Lauf dann nicht als erledigt (Codex-Review PR #18).
NICHTS_GELESEN = 4


@contextmanager
def allein(ordner: Path):
    """Verhindert zwei gleichzeitige Abrufe (z. B. geplante Aufgabe und Handstart)."""
    with open(ordner / SPERRDATEI, "a+b") as datei:
        datei.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(datei.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(datei.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise AbrufBelegt("Ein anderer Abruf läuft gerade. Bitte später erneut starten.") from None
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt
                datei.seek(0)
                msvcrt.locking(datei.fileno(), msvcrt.LK_UNLCK, 1)


def abrufzeitraum(speicher) -> str:
    """Eingestellter Abrufzeitraum der Kalender (Profil, Einstellungen); ohne gültige Angabe der Standard (12 Monate)."""
    gespeichert = speicher.einstellungen_laden() or {}
    zeitraum = gespeichert.get("kalender_zeitraum")
    if isinstance(zeitraum, str) and zeitraum in regeln.KALENDER_ZEITRAEUME:
        return zeitraum
    return regeln.Einstellungen.kalender_zeitraum


def google_abrufen(speicher, quellen: konfiguration.Quellen, geheim, jetzt: datetime, *, zeitraum: str | None = None,
                   token_url: str = google_kalender.TOKEN_URL, api_url: str = google_kalender.API_URL) -> list[str]:
    """Liest alle zugeordneten Google-Kalender. Ein Fehler betrifft nur den jeweiligen Kalender.
    zeitraum: Abrufzeitraum ab dem Montag der laufenden Woche (regeln.KALENDER_ZEITRAEUME); ohne Angabe die Einstellung."""
    meldungen = []
    von, bis = google_kalender.zeitraum(regeln.lokal(jetzt).date(), abrufzeitraum(speicher) if zeitraum is None else zeitraum)
    kontingent = [google_kalender.MAX_SERIENABFRAGEN]  # lesende Serienabfragen (events.get) für den ganzen Abruf
    tokens: dict[str, tuple | google_kalender.KalenderFehler] = {}  # Konto -> (Zugriffstoken, Verbindung) oder Fehler
    for kal in quellen.kalender:
        try:
            if kal.konto not in tokens:
                try:
                    zugang = google_kalender.Zugang.aus_text(geheim.lesen(konfiguration.google_geheimnis(kal.konto)))
                    if not zugang.verbindung or zugang.verbindung != speicher.google_verbindungen().get(kal.konto):
                        # Zugang aus einer älteren Version oder zu einer anderen Datenbank: Termine würden nie angezeigt.
                        raise google_kalender.KalenderFehler(
                            "Google-Zugang passt nicht zu dieser Datenbank. Bitte unter Profil → Google Kalender neu verbinden.")
                    tokens[kal.konto] = (google_kalender.zugriffstoken(zugang, token_url), zugang.verbindung)
                except google_kalender.KalenderFehler as fehler:
                    tokens[kal.konto] = fehler
                except geheim_modul.GeheimFehler as fehler:  # betrifft nur die Kalender dieses Zugangs
                    tokens[kal.konto] = google_kalender.KalenderFehler(str(fehler))
            if isinstance(tokens[kal.konto], google_kalender.KalenderFehler):
                raise tokens[kal.konto]
            token, verbindung = tokens[kal.konto]
            roh = google_kalender.termine_lesen(kal, token, von, bis, api_url)
            termine, uebersprungen, unklar, ohne_datum = google_kalender.umwandeln_mit_wochen(
                roh, kal.id, quellen.emails, von, bis, kal.person)
            if ohne_datum:
                # Ohne erkennbares Datum lässt sich keine Woche benennen: Der Kalender ist unvollständig und ersetzt nie
                # den letzten Stand (ein fehlender Termin könnte ein Konflikt sein).
                raise google_kalender.KalenderFehler(
                    f"{uebersprungen} Termin(e) nicht lesbar, bei {ohne_datum} ohne erkennbares Datum – Kalender unvollständig.")
            termine = ohne_dubletten(termine)
            entfaellt = abgesagte_vorkommen_lesen(kal, token, roh, von, bis, api_url, kontingent)
            if not speicher.kalender_speichern(kal.id, jetzt, termine, von, bis, entfaellt=entfaellt,
                                               quelle=speicher_modul.kalender_quelle(kal, verbindung, quellen.emails),
                                               unklare_wochen=sorted(unklar)):
                raise google_kalender.KalenderFehler("Zuordnung oder Verbindung wurde während des Abrufs geändert – nicht gespeichert.")
            if unklar:
                # Nur die betroffenen Wochen sind unbekannt; der übrige Zeitraum gilt.
                text = (f"{len(termine)} Termine, {uebersprungen} nicht lesbar – {len(unklar)} Woche(n) unklar "
                        f"(ab {min(unklar):%d.%m.%Y})")
                speicher.protokollieren("google", kal.id, False, text, jetzt)
                meldungen.append(f"Kalender {kal.id}: Stand unbekannt für einzelne Wochen – {text}")
            else:
                text = f"{len(termine)} Termine"
                speicher.protokollieren("google", kal.id, True, text, jetzt)
                meldungen.append(f"Kalender {kal.id}: {text}")
        except google_kalender.KalenderFehler as fehler:
            # Fehler wird nur zur aktuell verbundenen Quelle vermerkt; ohne Verbindung ist der Stand ohnehin unbekannt.
            aktuell = speicher.kalender_kennzeichen().get(kal.id)
            if aktuell:
                speicher.kalender_speichern(kal.id, jetzt, fehler=str(fehler), quelle=aktuell)
            speicher.protokollieren("google", kal.id, False, str(fehler), jetzt)
            meldungen.append(f"Kalender {kal.id}: Stand unbekannt – {fehler}")
    return meldungen


def abgesagte_vorkommen_lesen(kal, token: str, roh: list, von, bis, api_url: str, kontingent: list[int]) -> list[dict]:
    """Abgesagte Serienvorkommen des Abrufs. Ist die Sichtbarkeit einer Serie nicht aus dem Abruf zu klären, wird sie
    höchstens einmal je Serie und nur lesend (events.get) nachgefragt. kontingent: [verbleibende Anfragen] für den ganzen
    Abruf (alle Kalender). Bleibt eine Serie ungeklärt, gilt ihr Vorkommen als vertraulich (nur Eltern sehen den Titel)."""
    # Dieselbe Google-Kennung einmal bestätigt und einmal abgesagt ist ein widersprüchlicher Abruf: nicht raten, der Kalender
    # gilt als unklar (Stand unbekannt, letzter Stand bleibt) – sonst stünde ein Termin zugleich an und abgesagt in der Ansicht.
    bestaetigt = {e["id"] for e in roh if isinstance(e, dict) and isinstance(e.get("id"), str) and e.get("status") != "cancelled"}
    if any(isinstance(e, dict) and e.get("status") == "cancelled" and e.get("id") in bestaetigt for e in roh):
        raise google_kalender.KalenderFehler("Widersprüchliche Angaben zu einem Termin (bestätigt und abgesagt) – Kalender unklar.")
    vorkommen, offen = google_kalender.abgesagte_vorkommen(roh, kal.id, von, bis)
    if offen:
        serientitel = {}
        for serie_id in offen:
            if kontingent[0] <= 0:
                break
            kontingent[0] -= 1
            serientitel[serie_id] = google_kalender.serie_lesen(kal, token, serie_id, api_url)
        vorkommen, _ = google_kalender.abgesagte_vorkommen(roh, kal.id, von, bis, serientitel)
    return ohne_dubletten(vorkommen)


def ohne_dubletten(termine: list[dict]) -> list[dict]:
    """Derselbe Termin kann bei seitenweisem Lesen doppelt kommen: gleiche Einträge zählen einmal. Widersprechen sich
    zwei Einträge mit derselben Kennung, ist der Kalender unklar (KalenderFehler, letzter Stand bleibt)."""
    eindeutig: dict[str, dict] = {}
    for t in termine:
        if t["id"] in eindeutig and eindeutig[t["id"]] != t:
            raise google_kalender.KalenderFehler("Widersprüchliche Termine mit derselben Kennung – Kalender unklar.")
        eindeutig.setdefault(t["id"], t)
    return list(eindeutig.values())


def mensamax_abrufen(speicher, quellen: konfiguration.Quellen, geheim, jetzt: datetime, kanal: str | None,
                     wochen: list[date] | None = None, kind: str | None = None, fortschritt=None, abbruch=None) -> list[str]:
    """Liest MensaMax für alle Kinder mit Konto (gemeinsamer Kern, abruf.mensamax_abrufen). quellen bleibt für die
    bisherigen Aufrufe; maßgeblich sind Konten und Zuordnung aus dem Speicher zu Beginn des Abrufs."""
    return _kern.mensamax_abrufen(speicher, geheim, jetzt, kanal, wochen, kind, fortschritt, abbruch)


def umgebung() -> tuple[dict, Path]:
    datei, ordner = os.environ.get("HOMEBASE_DATEN"), os.environ.get("HOMEBASE_DATENORDNER")
    if not datei or not ordner:
        raise AbrufFehler("HOMEBASE_DATEN (Familiendatei) und HOMEBASE_DATENORDNER setzen.")
    if Path(datei).resolve() == daten_modul.STANDARD_DATEI.resolve():
        raise AbrufFehler("Für echte Quellen eine eigene Familiendatei außerhalb des Repos verwenden, nicht die Beispieldaten.")
    if not Path(ordner).is_dir():
        raise AbrufFehler(f"Datenordner '{ordner}' existiert nicht.")
    return daten_modul.roh_laden(datei), Path(ordner)


def main(argv: list[str] | None = None) -> int:
    argumente = sys.argv[1:] if argv is None else argv
    was = argumente[0] if argumente else ""
    if was not in ("google", "mensamax", "alle", "protokoll"):
        print(__doc__)
        return 2
    try:
        roh, ordner = umgebung()
        speicher = speicher_modul.Speicher(ordner, roh, echt=True)
        speicher.daten()  # Familiendatei vollständig prüfen
        # Zuordnung wie in der Einstellungsseite gespeichert, sonst aus der Familiendatei.
        quellen = konfiguration.lesen(speicher.familie())
        if was == "protokoll":
            for z in speicher.protokoll():
                print(f"{z['zeit']}  {z['quelle']:<8} {z['ziel']:<24} {'ok    ' if z['ok'] else 'FEHLER'} {z['meldung'] or ''}")
            return 0
        if was == "mensamax" and quellen.mensamax:
            playwright_pruefen()  # früh melden, bevor Zugänge gelesen werden
        geheim = geheim_modul.fuer_datenordner(speicher)  # nur die Zugänge dieses Datenordners
        jetzt = datetime.now(regeln.ZEITZONE)
        meldungen = []
        mensamax_nichts = False
        with allein(ordner):
            if was in ("google", "alle"):
                meldungen += google_abrufen(speicher, quellen, geheim, jetzt) if quellen.kalender else ["Keine Google-Kalender zugeordnet."]
            if was in ("mensamax", "alle"):
                kanal = os.environ.get("HOMEBASE_BROWSER_KANAL", "msedge") or None
                if quellen.mensamax:
                    neu = mensamax_abrufen(speicher, quellen, geheim, jetzt, kanal)
                    mensamax_nichts = not any(m.endswith(f": {GELESEN}") or f": {GELESEN}, " in m for m in neu)
                    meldungen += neu
                else:
                    meldungen.append("Kein MensaMax-Konto zugeordnet.")
            speicher.aufraeumen(jetzt)
    except AbrufBelegt as fehler:
        print(f"Abruf nicht möglich: {fehler}", file=sys.stderr)
        return BELEGT
    except (AbrufFehler, daten_modul.DatenFehler, geheim_modul.GeheimFehler) as fehler:
        print(f"Abruf nicht möglich: {fehler}", file=sys.stderr)
        return 2
    for meldung in meldungen:
        print(meldung)
    if mensamax_nichts:
        return NICHTS_GELESEN
    return 1 if any("Stand unbekannt" in m for m in meldungen) else 0


if __name__ == "__main__":
    sys.exit(main())
