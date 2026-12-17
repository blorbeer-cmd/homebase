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

import importlib.util
import os
import re
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from . import daten as daten_modul, geheim as geheim_modul, regeln, speicher as speicher_modul
from .quellen import google_kalender, konfiguration, mensamax, seitencheck

SPERRDATEI = "abruf.lock"
MENSAMAX_WOCHEN = 2  # laufende und nächste Woche (geplanter Abruf)
# "MensaMax abrufen" in der Webansicht: höchstens so viele Wochen nach der laufenden Woche (laufende + 12 = 13 Wochen).
# Kitas veröffentlichen Speisepläne meist nur wenige Wochen im Voraus; drei Monate (12 Wochen) sind die Obergrenze, und der
# Lesedienst blättert je Woche eine Seite weiter (wenige Sekunden je Schritt). Weiter hinten ist es "Stand unbekannt".
MENSAMAX_MAX_WOCHEN_VORAUS = 12
INSTALLIEREN = "Bitte 'python -m pip install -r requirements.txt' ausführen."


class AbrufFehler(RuntimeError):
    pass


class AbrufBelegt(AbrufFehler):
    """Ein anderer Abruf hält die Sperre (abruf.allein)."""


BELEGT = 3  # Rückgabe von main(), wenn gerade ein anderer Abruf läuft (der Zeitplan versucht es dann bald erneut)
# Rückgabe von main(), wenn MensaMax gelesen werden sollte, aber keine einzige Woche gelesen wurde (z. B. Browser startet
# nicht). Anders als 1 (teils „Stand unbekannt“) gilt der geplante Lauf dann nicht als erledigt (Codex-Review PR #18).
NICHTS_GELESEN = 4
GELESEN = "gelesen"  # Meldung einer gespeicherten MensaMax-Woche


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


def playwright_pruefen() -> None:
    """Früh und verständlich melden, wenn Playwright (Lesedienst für MensaMax) fehlt (AbrufFehler)."""
    if importlib.util.find_spec("playwright") is None:
        raise AbrufFehler(f"Playwright fehlt. {INSTALLIEREN}")


def mensamax_wochen(datum: str, heute: date, anzahl: int = 1) -> list[date]:
    """Prüft die Eingabe der Webansicht (ISO-Datum JJJJ-MM-TT, Anzahl der Wochen) und gibt die Montage der Wochen ab der
    Woche von `datum` zurück. heute: Berliner Datum. Erlaubt sind die laufende Woche und bis zu MENSAMAX_MAX_WOCHEN_VORAUS
    Wochen danach; auch die letzte gelesene Woche muss darin liegen (nie stillschweigend kürzen).
    ValueError mit verständlicher Meldung sonst."""
    if isinstance(anzahl, bool) or not isinstance(anzahl, int) or not 1 <= anzahl <= MENSAMAX_MAX_WOCHEN_VORAUS + 1:
        raise ValueError(f"Bitte 1 bis {MENSAMAX_MAX_WOCHEN_VORAUS + 1} Wochen wählen.")
    if not isinstance(datum, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", datum):
        raise ValueError("Bitte eine Woche als Datum im Format JJJJ-MM-TT angeben.")
    try:
        tag = date.fromisoformat(datum)
    except ValueError:
        raise ValueError("Das Datum gibt es nicht.") from None
    erste = mensamax.montag(heute)
    start = mensamax.montag(tag)
    if start < erste:
        raise ValueError("Vergangene Wochen werden nicht abgerufen. Bitte die laufende oder eine spätere Woche wählen.")
    letzte = erste + timedelta(weeks=MENSAMAX_MAX_WOCHEN_VORAUS)
    # Erst der Abstand, dann keine Addition: start + timedelta kann über das größte darstellbare Datum hinauslaufen.
    if start > letzte or (letzte - start).days // 7 + 1 < anzahl:
        raise ValueError(f"Zu weit in der Zukunft: Abrufbar sind die laufende Woche und die nächsten "
                         f"{MENSAMAX_MAX_WOCHEN_VORAUS} Wochen (bis Woche ab {letzte:%d.%m.%Y}).")
    return [start + timedelta(weeks=i) for i in range(anzahl)]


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
                            "Google-Zugang passt nicht zu dieser Datenbank. Bitte unter Profil → Quellen neu verbinden.")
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


def seite_pruefen(speicher, ergebnis: dict, jetzt: datetime, kennzeichen: dict[str, str] | None = None) -> None:
    """Merkt sich eine geänderte MensaMax-Seite (Pause der Automatik) oder hebt die Pause auf, wenn eine Woche wieder lesbar
    ist und keine Seitenänderung gemeldet wurde. Andere Fehler (Netz, Kennwort) ändern den Zustand nicht."""
    if kennzeichen is not None:  # Ergebnisse eines Kontos, dessen Zuordnung sich inzwischen geändert hat, zählen nicht (wie beim Speichern)
        aktuell = speicher.mensamax_kennzeichen()
        ergebnis = {k: v for k, v in ergebnis.items() if aktuell.get(k) == kennzeichen.get(k)}
    werte = [w for k in ergebnis.values() for w in k.get("wochen", {}).values()]
    gemeldet = [w for w in werte if seitencheck.ist_seitenfehler(w)]
    if gemeldet:
        text = gemeldet[0]
        alt = speicher.seitencheck_laden()
        aktionen_fehlen = any(seitencheck.AKTIONEN in g for g in gemeldet) or bool(alt and seitencheck.AKTIONEN in alt["text"])
        if aktionen_fehlen and seitencheck.AKTIONEN not in text:
            text += f" Weiterhin offen: {seitencheck.AKTIONEN} fehlen."  # die Bedingung für das Ende der Pause bleibt erhalten
        speicher.seitencheck_setzen(text, jetzt)
    elif any(isinstance(w, dict) for w in werte):
        pause = speicher.seitencheck_laden()
        if pause and seitencheck.AKTIONEN in pause["text"] and not any(isinstance(w, dict) and w.get("aktionen_sichtbar") for w in werte):
            return  # Die Pause wegen fehlender Aktionen endet erst, wenn irgendwo wieder „Bestellen“ oder „Stornieren“ angeboten wird
        speicher.seitencheck_setzen(None, jetzt)


def mensamax_speichern(speicher, konten, ergebnis: dict, wochen: list, jetzt: datetime,
                       kennzeichen: dict[str, str] | None = None, abgebrochen: bool = False) -> list[str]:
    """Speichert das Leseergebnis. Eine Woche mit Fehler wird für alle 7 Tage als "Stand unbekannt" gespeichert.
    kennzeichen: Zuordnung je Kind zu Beginn des Abrufs; wurde sie inzwischen geändert, wird nichts gespeichert.
    abgebrochen: Nicht gelesene Wochen werden übersprungen; ihr bisheriger Stand bleibt unverändert."""
    meldungen = []
    seite_pruefen(speicher, ergebnis, jetzt, kennzeichen)
    kennzeichen = speicher.mensamax_kennzeichen() if kennzeichen is None else kennzeichen
    for konto in konten:
        quelle = kennzeichen.get(konto.kind, "")
        je_woche = ergebnis.get(konto.kind, {}).get("wochen", {})
        for start in wochen:
            if abgebrochen and start not in je_woche:
                continue
            wert = je_woche.get(start, "Kein Ergebnis für diese Woche.")
            if isinstance(wert, str):
                tage = [{"datum": start + timedelta(days=i), "status": None, "hinweis": wert} for i in range(7)]
                if not speicher.essen_speichern(konto.kind, tage, None, jetzt, quelle):
                    wert = f"{wert} (Zuordnung inzwischen geändert – nicht gespeichert.)"
                speicher.protokollieren("mensamax", f"{konto.kind} {start.isoformat()}", False, wert, jetzt)
                meldungen.append(f"{konto.kind}, Woche ab {start:%d.%m.}: Stand unbekannt – {wert}")
                continue
            if not speicher.essen_speichern(konto.kind, wert["tage"], wert["guthaben_cent"] if start == wochen[0] else None,
                                            jetzt, quelle):
                text = "Zuordnung wurde während des Abrufs geändert – nicht gespeichert."
                speicher.protokollieren("mensamax", f"{konto.kind} {start.isoformat()}", False, text, jetzt)
                meldungen.append(f"{konto.kind}, Woche ab {start:%d.%m.}: Stand unbekannt – {text}")
                continue
            unklar = sum(1 for t in wert["tage"] if t["status"] is None)
            text = GELESEN + (f", {unklar} Tage Stand unbekannt" if unklar else "")
            speicher.protokollieren("mensamax", f"{konto.kind} {start.isoformat()}", unklar == 0, text, jetzt)
            meldungen.append(f"{konto.kind}, Woche ab {start:%d.%m.}: {text}")
    return meldungen


def mensamax_abrufen(speicher, quellen: konfiguration.Quellen, geheim, jetzt: datetime, kanal: str | None,
                     wochen: list[date] | None = None, kind: str | None = None, fortschritt=None, abbruch=None) -> list[str]:
    """Liest MensaMax für alle Kinder mit Konto. wochen: Montage der zu lesenden Wochen (Webansicht); ohne Angabe die
    laufende und die nächste Woche (geplanter Abruf). kind: nur dieses Kind (Einzelabruf). fortschritt und abbruch:
    siehe mensamax.lesen; nach einem Abbruch bleiben nicht gelesene Wochen unverändert."""
    if wochen is None:
        start = mensamax.montag(regeln.lokal(jetzt).date())
        wochen = [start + timedelta(days=7 * i) for i in range(MENSAMAX_WOCHEN)]
    # Konten und Zuordnung aus demselben Stand, vor dem Lesen: Eine spätere Änderung verwirft dieses Ergebnis.
    konten, kennzeichen = speicher.mensamax_stand()
    if kind is not None:
        konten = [k for k in konten if k.kind == kind]
    if not konten:
        # Die Zuordnung hat sich seit dem Start geändert (oder es gibt kein Konto): nie als Erfolg melden.
        ziel = kind or "MensaMax"
        return [f"{ziel}: Stand unbekannt – Es ist kein MensaMax-Konto (mehr) zugeordnet."]
    fehlertext = None
    try:
        zusatz = {n: w for n, w in (("fortschritt", fortschritt), ("abbruch", abbruch)) if w is not None}
        ergebnis = mensamax.lesen(konten, geheim, wochen, kanal, **zusatz)
    except ImportError:
        fehlertext = f"Playwright fehlt. {INSTALLIEREN}"
    except Exception:  # Browser startet nicht o. Ä.: nie "nicht bestellt", sondern unbekannt
        fehlertext = f"Browser für MensaMax nicht startbar.{' Ist Microsoft Edge installiert?' if kanal == 'msedge' else ''}"
    if fehlertext is not None:
        if abbruch and abbruch():
            # Abgebrochen und danach ist das Lesen gescheitert: Es wurde keine Woche gelesen, also auch kein Fehler eingetragen;
            # der bisherige Stand bleibt.
            ergebnis = {k.kind: {"wochen": {}} for k in konten}
        else:
            ergebnis = {k.kind: {"wochen": {w: fehlertext for w in wochen}} for k in konten}
    return mensamax_speichern(speicher, konten, ergebnis, wochen, jetzt, kennzeichen, abgebrochen=bool(abbruch and abbruch()))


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
