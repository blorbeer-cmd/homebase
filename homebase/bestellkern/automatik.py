# Herkunft: homebase homebase/automatik.py @ 52c165bbb55ac9fb501442d5a042c523e7c950ce
# Angepasst für LunchLoop: Importe, Wochenrhythmus und Ausnahmen durch feste Wochentage je Kind ersetzt (in ansicht.bestell_vorschau). Pause bei geänderter Mensahaus-Seite: pause_grund und Parameter pause (Etappe 3). WOCHEN_MAX = 12 statt 8 (in homebase PR #55 übernommen).
# Der Lauf selbst (in homebase server.py: automatik_pruefen, _automatik_lauf, _automatik_nachbereiten) folgt mit Etappe 4/5.
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/automatik.py); nur Importe.
"""Automatisch bestellen: einmal je Woche die Essen einer Woche in einigen Wochen bei MensaMax bestellen.

Ablauf (aus homebase, docs/mensamax-buchen.md Abschnitt 7; die Steuerung des Laufs kommt mit der Oberfläche, KONZEPT.md Abschnitt 8):

- Fällig ab Montag 6:30 Uhr (nach dem geplanten Abruf um 6 Uhr), nachgeholt bis Sonntag, wenn LunchLoop am Montag nicht lief.
- Zielwoche: Montag der laufenden Woche plus „Wochen im Voraus“ (Einstellung, 1 bis 12, Standard 4).
- Die Zielwoche wird zuerst bei MensaMax gelesen. Bestellt wird nur, was die normale Vorschau als „bestellen“ zeigt
  (gewählter Wochentag des Kindes, Stand frisch, Frist offen, Preis bekannt) und höchstens die Preisgrenze
  je Essen kostet. Danach derselbe Buchungsweg wie von Hand (buchen.planen und buchen.ausfuehren): einzeln je Tag, Preis und
  Zustand unmittelbar vor dem Klick geprüft, danach nachgelesen.
- Tage, die über die App abbestellt und dort nicht wieder bestellt wurden, bleiben aus (abbestellte).
- Nur bestellen, nie abbestellen. Jede Zielwoche hat eine feste Anfrage-Kennung („auto-JJJJ-MM-TT“): Sie läuft nie zweimal.
- Wirkt nur mit eingeschalteter Einstellung (standardmäßig aus).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta

from . import app, mensamax, regeln
from . import vorschau as vorschau_modul

PRAEFIX = "auto-"
START = time(6, 30)  # Montag: nach dem geplanten MensaMax-Abruf um 6 Uhr
WOCHEN_MIN, WOCHEN_MAX = 1, 12  # so viele Wochen im Voraus liest LunchLoop höchstens (abruf.MENSAMAX_MAX_WOCHEN_VORAUS)
PREIS_MAX_GRENZE = 2000  # Cent; Eingaben darüber sind sicher Tippfehler
VERSUCHE = 4  # je Zielwoche, wenn MensaMax nicht lesbar ist
KENNUNGEN = 12  # Versuche mit Auftrag je Zielwoche: Fehlversuche (VERSUCHE) plus Wiederholungen nach Vorlaufänderung oder Neustart
PAUSE = timedelta(minutes=30)  # zwischen zwei Versuchen
PAUSE_BELEGT = timedelta(minutes=2)  # wenn gerade ein anderer Abruf läuft (zählt nicht als Versuch)
UNLESBAR = "Stand unbekannt"  # Anfang jedes Grundes, der nicht „nicht bestellt“ heißen darf
VORLAUF_GEAENDERT = "„Wie weit im Voraus“ wurde inzwischen geändert – nichts gesendet."
ABBESTELLT = f"in {app.angaben().name} abbestellt"  # Grund eines Tages, den die Automatik deshalb auslässt


@dataclass(frozen=True)
class Einstellung:
    ein: bool = False
    wochen_voraus: int = 4
    preis_max_cent: int | None = None


def als_json(e: Einstellung) -> dict:
    return asdict(e)


def pruefen(alt: Einstellung, eingabe) -> Einstellung:
    """Prüft eine Änderung nach Typ und erlaubtem Bereich (ValueError mit verständlicher Meldung)."""
    if not isinstance(eingabe, dict) or not eingabe:
        raise ValueError("Bitte mindestens eine Einstellung angeben.")
    neu = als_json(alt)
    for feld, wert in eingabe.items():
        if feld == "ein":
            if not isinstance(wert, bool):
                raise ValueError("'ein' muss wahr oder falsch sein.")
        elif feld == "wochen_voraus":
            if not isinstance(wert, int) or isinstance(wert, bool) or not WOCHEN_MIN <= wert <= WOCHEN_MAX:
                raise ValueError(f"Wochen im Voraus: bitte eine ganze Zahl von {WOCHEN_MIN} bis {WOCHEN_MAX}.")
        elif feld == "preis_max_cent":
            if wert is not None and (not isinstance(wert, int) or isinstance(wert, bool) or not 1 <= wert <= PREIS_MAX_GRENZE):
                raise ValueError(f"Preisgrenze: bitte einen Betrag zwischen 0,01 € und {PREIS_MAX_GRENZE // 100} € je Essen.")
        else:
            raise ValueError(f"Unbekannte Einstellung '{feld}'.")
        neu[feld] = wert
    ergebnis = Einstellung(**neu)
    if ergebnis.ein and ergebnis.preis_max_cent is None:
        raise ValueError("Zum Einschalten bitte eine Preisgrenze je Essen angeben.")
    return ergebnis


def laden(gespeichert: dict | None) -> Einstellung:
    """Gespeicherte Einstellung; unbekannte oder ungültige Werte schalten die Automatik aus statt den Start zu verhindern."""
    if not isinstance(gespeichert, dict) or not gespeichert:
        return Einstellung()
    try:
        return pruefen(Einstellung(), {k: v for k, v in gespeichert.items() if k in Einstellung.__dataclass_fields__})
    except ValueError:
        return Einstellung()


def zielwoche(jetzt: datetime, wochen_voraus: int) -> date:
    return mensamax.montag(regeln.lokal(jetzt).date()) + timedelta(weeks=wochen_voraus)


def anfrage_id(ziel: date, versuch: int = 1) -> str:
    """Kennung eines Versuchs für die Zielwoche: der erste „auto-JJJJ-MM-TT“, weitere mit „-v2“ usw."""
    return f"{PRAEFIX}{ziel.isoformat()}" + (f"-v{versuch}" if versuch > 1 else "")


def woche_aus(kennung: str) -> str:
    return kennung.removeprefix(PRAEFIX)[:10]


def startzeit(jetzt: datetime) -> datetime:
    """Montag 6:30 Uhr (Berliner Zeit) der Woche von jetzt."""
    return datetime.combine(mensamax.montag(regeln.lokal(jetzt).date()), START, regeln.ZEITZONE)


def ergebnis_zusatz(vorschau: dict, ergebnis: dict) -> dict:
    """Ergänzt das Ergebnis eines Laufs: Tage ohne lesbaren Stand heißen „Stand unbekannt“ (nie „nicht bestellt“), und
    übersprungene Tage (schon bestellt, kein gewählter Wochentag, Grund steht dabei) stehen je Kind und Tag mit Grund da."""
    zeile = lambda k, t, grund: {"kind": k["kind"], "name": k["name"], "datum": t["datum"], "titel": t["titel"], "grund": grund}  # noqa: E731
    # Ausgelassene Tage ohne lesbaren Stand (vorschau_begrenzen): eine schon vorhandene Bestellung ist möglich, also „Stand
    # unbekannt“ mit dem Grund des Auslassens, nicht „ausgelassen“.
    unbekannt = [z for z in ergebnis["nicht_gebucht"] if z["grund"].startswith(UNLESBAR)] + [
        zeile(k, t, t["text"]) for k in vorschau["kinder"] for t in k["tage"] if t["art"] == "ausgelassen" and t["text"].startswith(UNLESBAR)]
    uebersprungen = [zeile(k, t, "schon bestellt" if t["art"] == "bestellt" else t["text"])
                     for k in vorschau["kinder"] for t in k["tage"]
                     if t["art"] == "bestellt" or (t["art"] == "ausgelassen" and not t["text"].startswith(UNLESBAR))]
    return {"nicht_gebucht": [z for z in ergebnis["nicht_gebucht"] if not z["grund"].startswith(UNLESBAR)],
            "stand_unbekannt": unbekannt, "uebersprungen": uebersprungen}


def faellig(jetzt: datetime) -> bool:
    """Ab Montag 6:30 bis Sonntagabend: Ein am Montag verpasster Lauf (LunchLoop war aus) wird in derselben Woche nachgeholt."""
    return regeln.lokal(jetzt) >= startzeit(jetzt)


def paare(daten: dict, kinder: list[str], ziel: date) -> list[tuple[str, date]]:
    """Alle Tage der Zielwoche (Montag bis Sonntag) für die Kinder mit MensaMax-Konto, in der Reihenfolge der Familie.
    Welche davon bestellt werden, entscheiden die festen Wochentage je Kind in der Vorschau."""
    reihenfolge = [k["id"] for k in daten["kinder"] if k["id"] in kinder]
    return vorschau_modul.zeitraum_paare(reihenfolge, ziel, ziel + timedelta(days=6), list(regeln.WOCHENTAGE))


def pause_grund(speicher) -> str | None:
    """Grund, warum die Automatik pausiert (Mensahaus hat seine Seite geändert, siehe seitencheck.py), sonst None."""
    pause = speicher.seitencheck_laden()
    return f"{UNLESBAR} – Automatik pausiert. {pause['text']}" if pause else None


def abbestellte(buchungen: list[dict]) -> set[tuple[str, str]]:
    """(Kind, ISO-Datum) der Tage, die über die App abbestellt und danach nicht wieder bestellt wurden (speicher.buchungen()).

    Es zählt die letzte bestätigte Aktion. Eine gesendete Abbestellung, deren Ausgang nur in MensaMax zu klären ist (manuell), zählt
    ebenfalls: Im Zweifel bestellt die Automatik nicht, was jemand abbestellen wollte. Direkt bei MensaMax Abbestelltes steht nicht
    im Aktionsprotokoll und wird deshalb nicht erkannt."""
    # Echte Zeitpunkte vergleichen, nicht die Texte: In der Stunde der Zeitumstellung im Herbst sortieren diese falsch.
    zeit = lambda text: datetime.fromisoformat(text).timestamp() if text else 0.0  # noqa: E731
    letzte = {}
    for b in sorted(buchungen, key=lambda b: (zeit(b["geplant"]), zeit(b["beendet"]))):
        if b["zustand"] == "bestaetigt" or (b["aktion"] == "abbestellen" and b["gesendet"] and b["manuell"]):
            letzte[(b["kind"], b["datum"])] = b["aktion"]
    return {tag for tag, aktion in letzte.items() if aktion == "abbestellen"}


def vorschau_begrenzen(vorschau: dict, preis_max_cent: int, offen: set[tuple[str, str]], daten: dict | None = None,
                       pause: str | None = None, abbestellt: set[tuple[str, str]] = frozenset()) -> dict:
    """Setzt Tage, die die Automatik nicht bestellen darf, auf „prüfen“ (mit Grund) und rechnet Anzahl und Summe neu:
    Preis über der Grenze, oder für den Tag läuft noch eine andere Bestellung oder Abbestellung. Mit daten: Ein ausgelassener
    Tag ohne lesbaren MensaMax-Stand heißt „Stand unbekannt“, gleich aus welchem Grund er ausgelassen wird (z. B. kein
    Wochenrhythmus) – ein Abruffehler wird nie zu „nicht bestellt“. pause (pause_grund): Mit geänderter Mensahaus-Seite wird
    gar nichts automatisch bestellt. abbestellt (abbestellte): Diese Tage lässt die Automatik mit Grund aus."""
    for kind in vorschau["kinder"]:
        summe = 0
        for t in kind["tage"]:
            tag = date.fromisoformat(t["datum"])
            # Auch ausgelassene Werktage (z. B. krank): Eine schon vorhandene Bestellung bleibt dort möglich. Am Wochenende bietet
            # MensaMax kein Essen an, dort fehlt der Stand auch nach einem erfolgreichen Abruf.
            pruefen = t["art"] == "pruefen" or (t["art"] == "ausgelassen" and tag.weekday() < 5)
            if pruefen and daten is not None and not t["text"].startswith(UNLESBAR):
                eintrag = regeln.essen_eintrag(daten, kind["kind"], tag)
                if eintrag is None or eintrag.get("abruf_fehler") or "status" not in eintrag:
                    t["text"] = f"{UNLESBAR} (MensaMax nicht lesbar) – {t['text']}"
            if t["art"] != "bestellen":
                continue
            if pause:  # geänderte Mensahaus-Seite: nichts wird automatisch bestellt
                t["art"], t["text"] = "pruefen", pause
            elif (kind["kind"], t["datum"]) in offen:
                t["art"], t["text"] = "pruefen", f"{UNLESBAR} – für diesen Tag ist noch ein anderer Auftrag offen, nicht automatisch bestellt"
            elif (kind["kind"], t["datum"]) in abbestellt:
                t["art"], t["text"] = "ausgelassen", ABBESTELLT
            elif t["preis_cent"] is None or t["preis_cent"] > preis_max_cent:
                preis = "unbekannt" if t["preis_cent"] is None else _euro(t["preis_cent"])
                t["art"], t["text"] = "pruefen", f"Preis {preis} über der Grenze von {_euro(preis_max_cent)} – nicht automatisch bestellt"
            else:
                summe += t["preis_cent"]
        kind["bestellen"] = sum(1 for t in kind["tage"] if t["art"] == "bestellen")
        kind["pruefen"] = sum(1 for t in kind["tage"] if t["art"] == "pruefen")
        kind["ausgelassen"] = sum(1 for t in kind["tage"] if t["art"] == "ausgelassen")
        kind["summe_cent"] = summe
    vorschau["anzahl"] = sum(k["bestellen"] for k in vorschau["kinder"])
    vorschau["summe_cent"] = sum(k["summe_cent"] for k in vorschau["kinder"])
    return vorschau


def _euro(cent: int) -> str:
    return f"{cent // 100},{cent % 100:02d} €"
