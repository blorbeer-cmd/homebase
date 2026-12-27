# Herkunft: homebase homebase/abruf.py @ 52c165bbb55ac9fb501442d5a042c523e7c950ce: INSTALLIEREN, MENSAMAX_MAX_WOCHEN_VORAUS, MENSAMAX_WOCHEN, GELESEN, playwright_pruefen, mensamax_wochen,
# mensamax_speichern, mensamax_abrufen
# Angepasst für LunchLoop: ohne Google, Familiendatei, Abrufsperre und Kommandozeile; Konten kommen aus dem Speicher, der Anbieter als Parameter. Seitenänderung merken oder aufheben: seite_pruefen (Etappe 3). Menü je Kind: der Vergleich mit den Einstellungen nutzt speicher.anbieter_parameter(). MENSAMAX_MAX_WOCHEN_VORAUS = 12 statt 8 (Teil 2 der Essen-Ansicht, 12 Wochen im Voraus; in homebase PR #55 übernommen).
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/abruf.py); INSTALLIEREN aus app.angaben().
"""Lesen des Bestellstands bei MensaMax und Speichern des Ergebnisses (Abruf)."""

from __future__ import annotations

import importlib.util
import re
from contextlib import suppress
from datetime import date, datetime, timedelta

from . import mensamax, regeln, seitencheck
from .app import angaben

MENSAMAX_WOCHEN = 2  # laufende und nächste Woche (geplanter Abruf)
MENSAMAX_MAX_WOCHEN_VORAUS = 12  # LunchLoop: zwölf statt acht Wochen; was MensaMax dahinter nicht zeigt, bleibt „Stand unbekannt“
INSTALLIEREN = angaben().installieren
GELESEN = "gelesen"  # Meldung einer gespeicherten MensaMax-Woche


class AbrufFehler(RuntimeError):
    """Abruf nicht möglich; die Meldung ist verständlich und enthält keine Kontodaten."""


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


def seite_pruefen(speicher, ergebnis: dict, jetzt: datetime, kennzeichen: dict[str, str] | None = None) -> None:
    """Merkt sich eine geänderte Mensahaus-Seite (Pause der Automatik) oder hebt die Pause auf, wenn eine Woche wieder lesbar
    ist und keine Seitenänderung gemeldet wurde. Andere Fehler (Netz, Kennwort) ändern den Zustand nicht. Nach einem Ausfall mitten im
    Abruf (ausgefallen je Woche) endet keine Pause: Eine dabei schon gesehene Seitenänderung ist mit dem Ausfall verloren."""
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
        gelesen = [w for w in werte if isinstance(w, dict)]
        if any(w.get("ausgefallen") for w in gelesen):
            return
        pause = speicher.seitencheck_laden()
        if pause and seitencheck.AKTIONEN in pause["text"] and (not any(w.get("aktionen_sichtbar") for w in gelesen)
                                                                or any(w.get("aktionen_offen") for w in gelesen)):
            # Die Pause wegen fehlender Aktionen endet erst, wenn irgendwo wieder „Bestellen“ oder „Stornieren“ angeboten wird und für
            # kein gelesenes Kind offen ist, ob sie fehlen.
            return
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
        # Das Guthaben der zuletzt gelesenen Woche: Beim Bestellen ist erst dort alles davor schon abgebucht (Review LunchLoop PR #65).
        letzte = next((w for w in reversed(wochen) if isinstance(je_woche.get(w), dict) and je_woche[w].get("guthaben_cent") is not None), None)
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
            if not speicher.essen_speichern(konto.kind, wert["tage"], wert["guthaben_cent"] if start == letzte else None,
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


def mensamax_abrufen(speicher, geheim, jetzt: datetime, kanal: str | None,
                     wochen: list[date] | None = None, kind: str | None = None, fortschritt=None, abbruch=None,
                     anbieter: dict | None = None) -> list[str]:
    """Liest MensaMax für alle Kinder mit Konto. anbieter: start_url und menue (einstellungen.Anbieter.als_parameter). wochen: Montage der zu lesenden Wochen (Webansicht); ohne Angabe die
    laufende und die nächste Woche (geplanter Abruf). kind: nur dieses Kind (Einzelabruf). fortschritt und abbruch:
    siehe mensamax.lesen; nach einem Abbruch bleiben nicht gelesene Wochen unverändert.
    Jede lesbare Woche wird sofort gespeichert (Kern 1.20.0) und ist damit zu sehen, während die übrigen noch gelesen werden. Guthaben, Pause bei
    geänderter Seite, Protokoll und Meldungen folgen am Ende mit dem vollständigen Ergebnis."""
    if wochen is None:
        start = mensamax.montag(regeln.lokal(jetzt).date())
        wochen = [start + timedelta(days=7 * i) for i in range(MENSAMAX_WOCHEN)]
    # Konten und Zuordnung aus demselben Stand, vor dem Lesen: Eine spätere Änderung verwirft dieses Ergebnis.
    with speicher.eine_transaktion():  # Konten, Kennzeichen und Menü aus demselben Stand
        konten, kennzeichen = speicher.mensamax_stand()
        aktuell = speicher.anbieter_parameter()
    if anbieter is not None and anbieter != aktuell:
        # Adresse oder Menü wurden geändert, nachdem der Lauf sie gelesen hat: nichts lesen, nichts speichern (nie das alte Menü
        # mit der Kennung des neuen).
        return [f"{kind or 'MensaMax'}: Stand unbekannt – Adresse oder Menü wurden geändert. Bitte erneut abrufen."]
    alle = len(konten)
    if kind is not None:
        konten = [k for k in konten if k.kind == kind]
    if not konten:
        # Die Zuordnung hat sich seit dem Start geändert (oder es gibt kein Konto): nie als Erfolg melden.
        ziel = kind or "MensaMax"
        return [f"{ziel}: Stand unbekannt – Es ist kein MensaMax-Konto (mehr) zugeordnet."]
    fehlertext = None
    gelesen: dict[str, dict[date, dict]] = {k.kind: {} for k in konten}

    def zwischenstand(kind_: str, woche: date, wert: dict) -> None:
        gelesen[kind_][woche] = wert
        with suppress(Exception):  # z. B. Datenträger voll: Gespeichert und gemeldet wird am Ende ohnehin alles
            speicher.essen_speichern(kind_, wert["tage"], None, jetzt, kennzeichen.get(kind_, ""))

    try:
        zusatz = {n: w for n, w in (("fortschritt", fortschritt), ("abbruch", abbruch)) if w is not None}
        zusatz["nach_woche"] = zwischenstand
        zusatz.update(anbieter or {})
        pause = speicher.seitencheck_laden()
        if pause and seitencheck.AKTIONEN in pause["text"] and len(konten) == alle:
            # Sonst endet die Pause nie, solange nur Wochen ohne änderbare Tage gelesen werden. Beim Einzelabruf nicht: Er sagt über die anderen Kinder nichts.
            zusatz["aktionen_suchen"] = True
        ergebnis = mensamax.lesen(konten, geheim, wochen, kanal, **zusatz)
    except ImportError:
        fehlertext = f"Playwright fehlt. {INSTALLIEREN}"
    except Exception:  # Browser startet nicht o. Ä.: nie "nicht bestellt", sondern unbekannt
        fehlertext = f"Browser für MensaMax nicht startbar.{' Ist Microsoft Edge installiert?' if kanal == 'msedge' else ''}"
    if fehlertext is not None:
        # Schon gelesene Wochen bleiben gelesen, heben aber keine Pause auf: Was die übrigen Wochen und Kinder gemeldet hätten, ist offen.
        # Nach einem Abbruch wird für die übrigen kein Fehler eingetragen: Ihr bisheriger Stand bleibt.
        rest = {} if abbruch and abbruch() else {w: fehlertext for w in wochen}
        ergebnis = {kind_: {"wochen": {**rest, **{w: {**wert, "ausgefallen": True} for w, wert in je_woche.items()}}}
                    for kind_, je_woche in gelesen.items()}
    return mensamax_speichern(speicher, konten, ergebnis, wochen, jetzt, kennzeichen, abgebrochen=bool(abbruch and abbruch()))
