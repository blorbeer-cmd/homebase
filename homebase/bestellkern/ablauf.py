# Neu in Paket 2: Prüfung einer bestätigten Bestellung, bisher in lunchloop/dienst.py (Funktionen bestell_aktion bis bestaetigte_preise,
# Dienst.bestell_paare und Dienst.bestell_menues), unverändert bis auf die Konstanten MAX_KIND_TAGE und den Parameter bekannt.
"""Bestellablauf des Kerns: was eine Vorschau- oder Bestellanfrage enthalten darf und wie eine Bestätigung geprüft wird.

Der Server der App ruft diese Prüfungen auf, bevor er liest oder sendet (Rechte prüft weiterhin die App). Grenzen aus dem Konzept
(docs/gemeinsamer-bestellprozess.md): höchstens 200 Kind-Tage je Bestätigung, ein Kind an einem Datum zählt einmal; gesendet wird in
Teilen zu höchstens 40 Essen (buchungen.BLOCKGROESSE).
"""

from __future__ import annotations

from datetime import date, timedelta

from . import automatik as automatik_modul, regeln, vorschau

MAX_KIND_TAGE = 200  # je Vorschau und Bestätigung; ein Kind an einem Datum zählt einmal
ERSTES_DATUM, LETZTES_DATUM = date(2020, 1, 1), date(2100, 12, 31)  # erlaubter Bereich für Daten aus Anfragen


def bestell_aktion(eingabe) -> str:
    aktion = eingabe.get("aktion", "bestellen") if isinstance(eingabe, dict) else None
    if aktion not in ("bestellen", "abbestellen"):
        raise ValueError("Aktion: bestellen oder abbestellen.")
    return aktion


def trotz_frist_eingabe(eingabe, aktion: str, bestaetigt: frozenset) -> frozenset[date]:
    """Tage, für die die Person „Trotzdem abbestellen“ nach Ablauf der Bestellfrist bestätigt hat (Liste von Daten, nur beim
    Abbestellen, nur bestätigte Tage). Nur für diese Tage darf das Portal die Fristmeldung mit „Ja“ beantworten."""
    roh = eingabe.get("trotz_frist", [])
    if not isinstance(roh, list) or len(roh) > 62 or not all(isinstance(d, str) and len(d) == 10 for d in roh):
        raise ValueError("Ungültige Angabe zu „Trotzdem abbestellen“.")
    if roh and aktion != "abbestellen":
        raise ValueError("„Trotzdem abbestellen“ gilt nur beim Abbestellen.")
    try:
        tage = frozenset(date.fromisoformat(d) for d in roh)
    except ValueError:
        raise ValueError("Ungültige Angabe zu „Trotzdem abbestellen“.") from None
    if not {d.isoformat() for d in tage} <= {datum for _, datum in bestaetigt}:
        raise ValueError("„Trotzdem abbestellen“ nennt einen Tag, der nicht bestätigt ist.")
    return tage


def bestaetigung_eingabe(eingabe) -> tuple[frozenset, int]:
    """Die bestätigte Vorschau: Kind-Tag-Paare und Summe (muss zur aktuellen Vorschau passen)."""
    b = eingabe.get("bestaetigt") if isinstance(eingabe, dict) else None
    if not isinstance(b, dict) or not isinstance(b.get("tage"), list) or not isinstance(b.get("summe_cent"), int) or isinstance(b.get("summe_cent"), bool):
        raise ValueError("Bitte die Vorschau bestätigen.")
    if len(b["tage"]) > MAX_KIND_TAGE:
        raise ValueError(f"Die Bestätigung darf höchstens {MAX_KIND_TAGE} Essen enthalten.")
    if b.get("aktion") != eingabe.get("aktion", "bestellen"):
        # Die Bestätigung gilt nur für die Aktion der Vorschau: Eine Bestell-Vorschau bestätigt nie ein Abbestellen (und umgekehrt).
        raise ValueError("Die Bestätigung gehört zu einer anderen Aktion. Bitte die Vorschau neu anzeigen und bestätigen.")
    paare = []
    for t in b["tage"]:
        if not isinstance(t, dict) or set(t) not in ({"kind", "datum"}, {"kind", "datum", "menue"}) or not all(isinstance(t[k], str) for k in t):
            raise ValueError("Ungültige Bestätigung.")
        paare.append((t["kind"], t["datum"]))
    return frozenset(paare), b["summe_cent"]


def menue_name(wert) -> str:
    """Name einer Menüzeile aus einer Eingabe (Text, 1 bis 60 Zeichen); ob der Tag sie anbietet, prüft die Vorschau."""
    if not isinstance(wert, str) or not 1 <= len(wert.strip()) <= 60 or wert != wert.strip():
        raise ValueError("Ungültige Menüwahl.")
    return wert


def bestaetigte_menues(eingabe) -> dict[tuple[str, str], str]:
    """Menü je (Kind, ISO-Datum) der bestätigten Vorschau (nur Tage mit ausdrücklich genanntem Menü)."""
    return {(t["kind"], t["datum"]): menue_name(t["menue"]) for t in eingabe["bestaetigt"]["tage"] if "menue" in t}


def ist_automatik_kennung(kennung: str) -> bool:
    """Der Präfix der Automatik ist für die Oberfläche reserviert, unabhängig von Groß- und Kleinschreibung."""
    return kennung.lower().startswith(automatik_modul.PRAEFIX)


ANBIETER_GEAENDERT = "Adresse oder Menü wurden inzwischen geändert – nichts gesendet."
# Anfang des Grundes, wenn die App die Rückfrage von MensaMax zur abgelaufenen Bestellfrist mit „Nein“ beantwortet hat
# (mensamax.FRIST_NEIN; aus homebase server.py übernommen).
FRIST_NEIN_ANFANG = "Bestellfrist in MensaMax abgelaufen"


def bestaetigte_preise(eingabe) -> dict | None:
    preise = eingabe["bestaetigt"].get("preise") if isinstance(eingabe.get("bestaetigt"), dict) else None
    if not isinstance(preise, list):
        return None
    ergebnis = {}
    for p in preise:
        if not isinstance(p, dict) or set(p) != {"kind", "datum", "preis_cent"}:
            return None
        preis = p["preis_cent"]
        preis_ok = preis is None or (isinstance(preis, int) and not isinstance(preis, bool))  # null: MensaMax zeigt keinen Preis (Abbestellen)
        if not preis_ok or not isinstance(p["kind"], str) or not isinstance(p["datum"], str):
            return None
        ergebnis[(p["kind"], p["datum"])] = p["preis_cent"]
    return ergebnis


def bestell_paare(eingabe, bekannt: list[str], extra: set[str] = frozenset()) -> list[tuple[str, date]]:
    """Kind-Tag-Paare aus einem Zeitraum (kinder, von, bis, wochentage) oder einer Auswahl (tage). bekannt: Kinder der App in
    ihrer Reihenfolge."""
    if not isinstance(eingabe, dict):
        raise ValueError("Bitte Kinder und Tage angeben.")
    felder = set(eingabe) - extra
    if felder == {"tage"}:
        tage = eingabe["tage"]
        if isinstance(tage, list) and len(tage) > MAX_KIND_TAGE:
            raise ValueError(f"Bitte die Auswahl auf höchstens {MAX_KIND_TAGE} Tage über alle Kinder verkleinern.")
        if not isinstance(tage, list) or not tage:
            raise ValueError("Bitte mindestens einen Tag wählen.")
        paare = []
        for t in tage:
            try:
                if (not isinstance(t, dict) or set(t) not in ({"kind", "datum"}, {"kind", "datum", "menue"}) or t["kind"] not in bekannt
                        or len(t["datum"]) != 10):
                    raise ValueError
                tag = date.fromisoformat(t["datum"])
            except (ValueError, TypeError):
                raise ValueError("Ungültige Auswahl.") from None
            if not ERSTES_DATUM <= tag <= LETZTES_DATUM:
                raise ValueError("Datum liegt außerhalb des erlaubten Bereichs.")
            paare.append((t["kind"], tag))
        return list(dict.fromkeys(paare))
    if felder != {"kinder", "von", "bis", "wochentage"}:
        raise ValueError("Bitte Kinder, Zeitraum und Wochentage angeben.")
    kinder, wochentage = eingabe["kinder"], eingabe["wochentage"]
    if not isinstance(kinder, list) or not kinder or any(k not in bekannt for k in kinder) or len(set(kinder)) != len(kinder):
        raise ValueError("Bitte mindestens ein Kind wählen.")
    if not isinstance(wochentage, list) or not wochentage or any(t not in regeln.WOCHENTAGE for t in wochentage):
        raise ValueError("Bitte mindestens einen Wochentag wählen.")
    try:
        von, bis = (date.fromisoformat(w) if isinstance(w, str) and len(w) == 10 else None for w in (eingabe["von"], eingabe["bis"]))
    except ValueError:
        von = bis = None
    if von is None or bis is None or not ERSTES_DATUM <= von <= bis <= LETZTES_DATUM:
        raise ValueError("Bitte einen gültigen Zeitraum angeben (Ende nicht vor Beginn).")
    if (bis - von).days >= vorschau.MAX_BESTELLTAGE:
        raise ValueError(f"Der Zeitraum darf höchstens {vorschau.MAX_BESTELLTAGE} Tage lang sein.")
    paare = vorschau.zeitraum_paare([k for k in bekannt if k in kinder], von, bis, wochentage)
    if len(paare) > MAX_KIND_TAGE:
        raise ValueError(f"Bitte die Auswahl auf höchstens {MAX_KIND_TAGE} Tage über alle Kinder verkleinern.")
    return paare

def bestell_menues(eingabe) -> dict[tuple[str, date], str]:
    """Menü je (Kind, Tag) aus einer Auswahl (tage mit optionalem menue). Dasselbe Kind und derselbe Tag mit zwei verschiedenen
    Menüs ist ungültig. Bei einem Zeitraum gibt es keine Wahl: es gilt das Standardmenü des Kindes."""
    wahl: dict[tuple[str, date], str] = {}
    tage = eingabe.get("tage") if isinstance(eingabe, dict) else None
    for t in tage if isinstance(tage, list) else []:
        if isinstance(t, dict) and "menue" in t:
            schluessel = (t["kind"], date.fromisoformat(t["datum"]))
            menue = menue_name(t["menue"])
            if wahl.setdefault(schluessel, menue) != menue:
                raise ValueError("Ungültige Auswahl: Für einen Tag sind zwei Menüs genannt.")
    return wahl


# --- Ungelesene Tage in einem Durchgang (Kern 1.1.0, Entscheidung des Nutzers vom 21.12.2026) --------------------------------------
# Bisher (1.0.0): erst alle Wochen lesen, dann nur bestellen, wenn die Vorschau unverändert war (nach_dem_lesen). Jetzt je Woche lesen und
# gleich klicken: „Bestelle alles, was geht. Preisabweichungen etc. sind akzeptabel, weise nur danach darauf hin.“ Plan:
# vorschau.durchgang_vorschau, Senden: buchungen.ausfuehren(durchgang=True).

# Abbruch eines laufenden Auftrags auf Wunsch (Entscheidung des Nutzers vom 20.12.2026): Schon gesendete Tage bleiben, jeder weitere Tag
# bekommt vor seinem Klick diesen Grund und wird nicht gesendet. Das Ergebnis ist der Bericht.
ABGEBROCHEN_GRUND = "Auf Wunsch abgebrochen – nicht gesendet."
ABGEBROCHEN_NICHTS = "Die Bestellung wurde abgebrochen. Es wurde nichts gesendet."


def lesen_eingabe(eingabe, bekannt: list[str], aktion: str, sicher: list[tuple[str, date]]) -> list[tuple[str, date]]:
    """Ungelesene Tage einer Bestellung (eingabe["lesen"]: Liste von {kind, datum} mit optionalem menue). Nur beim Bestellen,
    bekannte Kinder, gültige Daten, nie zugleich ein sicherer Tag der Auswahl; zusammen mit den sicheren Tagen höchstens
    MAX_KIND_TAGE. Das Menü je Tag liefert bestell_menues({"tage": eingabe["lesen"]})."""
    roh = eingabe.get("lesen", []) if isinstance(eingabe, dict) else None
    if not isinstance(roh, list):
        raise ValueError("Ungültige Angabe der ungelesenen Tage.")
    if roh and aktion != "bestellen":
        raise ValueError("Ungelesene Tage gibt es nur beim Bestellen.")
    if len(roh) > MAX_KIND_TAGE:
        raise ValueError(f"Bitte die Auswahl auf höchstens {MAX_KIND_TAGE} Tage über alle Kinder verkleinern.")
    tage = []
    for t in roh:
        try:
            if not isinstance(t, dict) or set(t) not in ({"kind", "datum"}, {"kind", "datum", "menue"}) or t["kind"] not in bekannt \
                    or not isinstance(t["datum"], str) or len(t["datum"]) != 10:
                raise ValueError
            if "menue" in t:
                menue_name(t["menue"])
            tag = date.fromisoformat(t["datum"])
        except (ValueError, TypeError):
            raise ValueError("Ungültige Angabe der ungelesenen Tage.") from None
        if not ERSTES_DATUM <= tag <= LETZTES_DATUM:
            raise ValueError("Datum liegt außerhalb des erlaubten Bereichs.")
        tage.append((t["kind"], tag))
    tage = list(dict.fromkeys(tage))
    if set(tage) & set(sicher):
        raise ValueError("Ein Tag ist zugleich gelesen und ungelesen angegeben.")
    if len(tage) + len(set(sicher)) > MAX_KIND_TAGE:
        raise ValueError(f"Bitte die Auswahl auf höchstens {MAX_KIND_TAGE} Tage über alle Kinder verkleinern.")
    return tage


def lesen_wochen(lesen: list[tuple[str, date]], heute: date, max_voraus: int) -> list[date]:
    """Montage der Wochen, die der Durchgang liest (jede betroffene Woche einmal). Lesbar sind die laufende Woche und
    höchstens max_voraus Wochen danach; ein Tag außerhalb ist ein Fehler der Anfrage (ValueError), nie ein stilles Kürzen."""
    erste = heute - timedelta(days=heute.weekday())
    montage = sorted({tag - timedelta(days=tag.weekday()) for _, tag in lesen})
    if any(not erste <= m <= erste + timedelta(weeks=max_voraus) for m in montage):
        raise ValueError("Ein gewählter Tag liegt außerhalb der Wochen, die MensaMax zeigt. Es wurde nichts gesendet.")
    return montage


# --- Bestellen und abbestellen in einem Zug (Paket 2, bisher sendenBeides in lunchloop/static/app.js) --------------------------

BEIDES_GESTOPPT = "Das Bestellen wurde nicht gesendet, weil nicht jedes Abbestellen bestätigt ist. Bitte zuerst in MensaMax prüfen."
BEIDES_ABGEBROCHEN = "Auf Wunsch abgebrochen: Das Bestellen wurde nicht gesendet."
BEIDES_ENDUNG_AB, BEIDES_ENDUNG_BE = "-ab", "-be"  # Kennungen der beiden Aufträge: <Kennung>-ab, <Kennung>-be


def beides_weiter(ergebnis_ab: dict) -> bool:
    """Der Bestellteil startet nur, wenn MensaMax jede Abbestellung bestätigt hat. Ein Tag unter „nicht gebucht“ (auch „nicht
    gesendet“), „unklar“, „Stand unbekannt“ oder „übersprungen“ ist keine sichere Grundlage."""
    return not any(ergebnis_ab.get(liste) for liste in ("nicht_gebucht", "unklar", "stand_unbekannt", "uebersprungen"))
