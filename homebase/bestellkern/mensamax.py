# Herkunft: homebase homebase/quellen/mensamax.py @ 7183be85ea73ad5f394b61692d779ea577dc9793
# Angepasst für LunchLoop: Menüzeile je Kind (menue als Name oder Name je Kind, menue_von), Importe, Anbieter (Adresse und Menü) als Einstellung, Hinweistext bei fehlendem Kennwort; Bestätigungsfrage mit übrigen Zahlen (Mengen), mehreren Daten oder Wochentagen oder fremdem Datum und Wochentag wird abgelehnt; nach einer unbekannten Bestätigungsfrage wird im ganzen Lauf nichts mehr gesendet (an homebase zurückmelden); Seitencheck vor Anmelden, Menüpunkt, Wochenseite und Bestellen (seitencheck.py); Meldungsfenster mit data-bestellkern-Markierung und LunchLoop-Wortwahl (Fristabfrage aus homebase übernommen, Stand siehe Vermerk); Woche ohne Ausgabe auch mit „Keine Ausgabe“ in weiteren Menüzeilen (in homebase PR #52 übernommen); Diagnose nach dem Klick (homebase PR #50, #51 und #53: ob der Klick lief, Hinweise in allen Rahmen, Klickskripte, Anfragen und Skriptfehler der Seite, Skriptfehler nur als datenfreie Fehlerart (an homebase zurückmelden); Meldungstexte mit „LunchLoop“ statt „homebase“). Warten auf das Neuladen der Seite nach dem Klick und nach „Ja“/„Nein“ (homebase PR #54, Markierung data-bestellkern-klick). Text von FRIST_NEIN nennt den Knopf der neuen Oberfläche („abbestellen …“). Menü je Tag: tag_auswerten liefert zusätzlich angebote (alle Mittagsmenüs des Tages mit Gericht und Preis) und bestellt_menue; ein anderes ausgewähltes Mittagsmenü zählt als bestellt (mit dessen Gericht und Preis); buchen_woche und buchen nehmen menues bzw. menue_je_tag (Menü je Tag), klicken die Zelle dieses Menüs, stornieren nur das bestellte Menü und bestätigen nur dieses Menü; bei unbekanntem Tagesstand (auch einer Zelle in einer weiteren Menüzeile) wird nie geklickt, jedes Angebot trägt den eindeutig gelesenen Bestellstatus (stand); eine Woche, deren sichtbare Standardzeile an jedem Tag „Keine Ausgabe“ zeigt, bleibt mit anderen Menüzeilen lesbar (an homebase zurückmelden). Wartezeit nach dem Klick als Konstante NACH_KLICK_SEKUNDEN (homebase PR #56, Tests verkürzen sie; Betrieb unverändert).
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/mensamax.py); Texte mit App-Namen aus app.angaben(), Standardanbieter aus anbieter.py, GeheimFehler aus schnittstellen.py, Markierungen data-bestellkern-… statt data-lunchloop-….
# Kern 1.1.0: buchen/buchen_woche mit preis_offen (Durchgang mit ungelesenen Tagen: jeder Preis vor dem Klick gilt und kommt mit dem Ergebnis zurück), SCHON_BESTELLT.
"""MensaMax-Bestellstand lesend (lesender Pilot).

Übernimmt den Lesecode des Windows-Prototyps (mensa_portal.py: Anmeldung, Wochenwahl, read_week,
describe_day) und härtet ihn (L15). Der Prototyp selbst bleibt unverändert. Hier gibt es keinen Klick
auf "Bestellen" oder "Stornieren": Es werden nur Anmeldung, Wochen-Navigation und Lesen ausgeführt.

Regeln:
- Zeigt MensaMax für jeden Tag der Woche ausdrücklich "Keine Ausgabe" (z. B. Betriebsferien) und gibt es keine Menüzelle,
  ist die Woche "kein Angebot".
- Findet die Seite sonst keine Menüzellen, keine Bestellmarkierung oder die Menüzeile nicht, oder lässt sich
  eine Menüzelle keinem Tag der Woche zuordnen, ist die ganze Woche "Stand unbekannt" (nie "kein
  Angebot" und nie "nicht bestellt").
- "Anderes Menü bestellt" (z. B. eine andere Zeile als das Kita-Mittagessen) ist "Stand unbekannt",
  weil nicht sicher ist, dass es das Mittagessen ist.
- "Nicht bestellt" gibt es nur, wenn die Menüzelle eindeutig nicht ausgewählt ist.

Playwright ist nur für diesen Lesedienst nötig (requirements.txt) und wird erst beim Lesen geladen.

Adresse der Anmeldeseite (start_url) und Name der Menüzeile (menue) gibt die App herein (LunchLoop: Einstellungen);
Standard sind Mensahaus und „Tagesessen Kita“ (anbieter.py).
"""

from __future__ import annotations

import contextlib
import re
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from . import regeln, seitencheck
from .anbieter import MENUE, MENUE_AUSWAHL, START_URL
from .app import angaben
from .konto import MensaMaxKonto
from .schnittstellen import GeheimFehler
from .regeln import MAX_PREIS_CENT
ZEITLIMIT_MS = 12000
# Höchstens so lange wird nach einem Klick auf Neuladen, Zielzustand oder Meldung gewartet (Tests verkürzen es).
NACH_KLICK_SEKUNDEN = 10.0
# So viele Wochen voraus wird nachgesehen, ob MensaMax noch „Bestellen“ oder „Stornieren“ anbietet (wie der längste Abruf, abruf.py).
NACHSEHEN_WOCHEN = 12

# Liest die sichtbare Wochenseite; unverändert zum Prototyp bis auf die Zahl der Menüzellen.
SNAPSHOT_JS = """(label) => {
    const doc = label.ownerDocument;
    const marker = [...doc.querySelectorAll('span')].find(n => n.textContent.trim() === '= bereits bestellt');
    const cells = [...doc.querySelectorAll('td.speiseplan-menue')];
    const items = cells.map(cell => {
        const row = cell.closest('tr');
        const category = row?.querySelector(':scope > td.menueCell')?.innerText.trim().replace(/\\s+/g, ' ') || null;
        const text = [...cell.querySelectorAll('li')].map(li => {
            const copy = li.cloneNode(true);
            copy.querySelectorAll('sup.zusatzstoffe').forEach(n => n.remove());
            return copy.textContent.trim().replace(/\\s+/g, ' ');
        }).filter(Boolean);
        const aktionen = [...cell.querySelectorAll('td[title="Bestellen"], td[title="Stornieren"]')].map(n => n.getAttribute('title'));
        // Alle Hinweistexte (title) in der Zelle, nur zur Fehlermeldung: zeigt, wie MensaMax eine unbekannte Aktion benennt.
        const titel = [...new Set([cell, ...cell.querySelectorAll('[title]')].map(n => (n.getAttribute('title') || '').trim()).filter(Boolean))];
        return {id: cell.id, category, classes: cell.className.toLowerCase().trim().split(/\\s+/),
                text, price: cell.querySelector('.menue-preis')?.innerText || '', aktionen, titel};
    });
    // Tage ohne Ausgabe (z. B. Betriebsferien) zeigt MensaMax ohne Menüzelle, nur mit "Keine Ausgabe" und einem Grund. Jede
    // sichtbare Meldung wird über ihre waagerechte Lage dem Tageskopf ("Mo, 28.12.2026") derselben Tabelle zugeordnet, unter dem
    // sie steht; Meldungen ohne eindeutigen Kopf zählen als "fremd". Ausgewertet wird in Python.
    // Sichtbar heißt: hat eine Fläche, ist nicht ausgeblendet und weder das Element noch ein Vorfahr ist vollständig durchsichtig.
    // Bleibt von der Fläche r genug (mind. 4×4 px) übrig, wenn jedes Element ab start aufwärts seinen Inhalt abschneidet
    // (overflow hidden/clip)? Ein Rollbereich (auto/scroll) zählt nur, wenn er selbst keine Fläche hat; sonst kann man hinrollen.
    const flaecheBleibt = (r, start) => {
        let [links, oben, rechts, unten] = [r.left, r.top, r.right, r.bottom];
        for (let e = start; e && e.nodeType === 1 && e !== doc.documentElement && e !== doc.body; e = e.parentElement) {
            const stil = getComputedStyle(e), ueberlauf = [stil.overflowX, stil.overflowY], er = e.getBoundingClientRect();
            if (ueberlauf.some(o => o === 'hidden' || o === 'clip')
                || (ueberlauf.some(o => o === 'auto' || o === 'scroll') && (er.width < 4 || er.height < 4))) {
                links = Math.max(links, er.left); oben = Math.max(oben, er.top);
                rechts = Math.min(rechts, er.right); unten = Math.min(unten, er.bottom);
            }
        }
        return rechts - links >= 4 && unten - oben >= 4;
    };
    const sichtbarGemerkt = new Map();
    const sichtbar = n => {
        if (sichtbarGemerkt.has(n)) return sichtbarGemerkt.get(n);
        let ja = n.getClientRects().length > 0
            && !(n.checkVisibility && !n.checkVisibility({visibilityProperty: true, opacityProperty: true}));
        if (ja) {  // lesbar: weder winzig noch in unsichtbarer Schrift
            const r = n.getBoundingClientRect(), stil = getComputedStyle(n);
            if (r.width < 4 || r.height < 4 || parseFloat(stil.fontSize) < 6 || /^rgba\\(.*,\\s*0\\)$/.test(stil.color)
                || stil.color === 'transparent') ja = false;
        }
        for (let e = n; ja && e && e.nodeType === 1; e = e.parentElement) {
            const stil = getComputedStyle(e);
            if (parseFloat(stil.opacity) === 0 || stil.visibility === 'hidden' || stil.display === 'none'
                || (stil.clipPath && stil.clipPath !== 'none') || (stil.clip && stil.clip !== 'auto')) ja = false;
        }
        if (ja) ja = flaecheBleibt(n.getBoundingClientRect(), n.parentElement);
        sichtbarGemerkt.set(n, ja);
        return ja;
    };
    // Ein Textstück ist sichtbar, wenn sein Element sichtbar ist und mindestens eine seiner Zeilen innerhalb der sichtbaren Fläche
    // des eigenen Elements und aller abschneidenden Vorfahren liegt (Text kann unter einer kleinen Box mit overflow:hidden liegen).
    const textSichtbar = t => {
        const e = t.parentElement;
        if (!e || !sichtbar(e)) return false;
        if (!t.nodeValue.trim()) return true;  // Leerraum trennt nur Wörter
        const bereich = doc.createRange();
        bereich.selectNodeContents(t);
        return [...bereich.getClientRects()].some(r => flaecheBleibt(r, e));
    };
    // Nur der sichtbare Text: innerText enthielte auch durchsichtige Kinder (opacity 0) eines sichtbaren Elements.
    const sichtbarerText = n => {
        // Zeilenumbrüche (br) und Blockelemente trennen Wörter wie bei innerText (vor und nach dem Block); Inline-Formatierung
        // (b, span) nicht.
        const teile = [];
        const gehen = (e) => {
            for (const t of e.childNodes) {
                if (t.nodeType === 3) { if (textSichtbar(t)) teile.push(t.nodeValue); continue; }
                if (t.nodeType !== 1) continue;
                const block = t.tagName === 'BR' || !getComputedStyle(t).display.startsWith('inline');
                if (block) teile.push(' ');
                gehen(t);
                if (block) teile.push(' ');
            }
        };
        gehen(n);
        return teile.join('').trim().replace(/\\s+/g, ' ');
    };
    // vorab: günstiger Grobtest auf innerText (enthält mindestens den sichtbaren Text), danach der genaue auf sichtbarem Text.
    const innerste = (vorab, pruefen) => {
        const treffer = [...doc.querySelectorAll('body *')].filter(n => vorab(n.innerText || '') && sichtbar(n) && pruefen(sichtbarerText(n)));
        return treffer.filter(n => !treffer.some(t => t !== n && n.contains(t)));
    };
    // Menüzeilen (Zeilen mit Beschriftung td.menueCell) mit ihrer sichtbaren Beschriftung; unsichtbar beschriftet = null.
    const menueZeilen = [...doc.querySelectorAll('tr')].filter(tr => tr.querySelector(':scope > td.menueCell'));
    const zeilen = menueZeilen.map(tr => {
        const c = tr.querySelector(':scope > td.menueCell');
        return sichtbar(c) ? sichtbarerText(c) || null : null;
    });
    const kopfElemente = innerste(t => /\\d{2}\\.\\d{2}\\.\\d{4}/.test(t), t => /^(Mo|Di|Mi|Do|Fr|Sa|So),\\s*\\d{2}\\.\\d{2}\\.\\d{4}$/.test(t));
    const koepfe = kopfElemente.map(n => ({text: sichtbarerText(n), geschlossen: []}));
    let fremd = 0;
    for (const n of innerste(t => t.includes('Keine Ausgabe'), t => /^Keine Ausgabe\\b/.test(t))) {
        const r = n.getBoundingClientRect(), mitte = r.left + r.width / 2;
        const passend = kopfElemente.map((k, i) => [k, i]).filter(([k]) => {
            const kopfzelle = k.closest('th, td') || k;  // die ganze Spalte, nicht nur die Breite des Datumstexts
            const kr = kopfzelle.getBoundingClientRect(), tabelle = k.closest('table');
            return tabelle && tabelle.contains(n) && kr.bottom <= r.top + 1 && kr.left <= mitte && mitte <= kr.right;
        });
        // Text der ganzen Tageszelle (Grund unter einer formatierten Überschrift) und die Menüzeile, in der die Meldung steht.
        const zelle = n.closest('td');
        const zellText = zelle ? sichtbarerText(zelle) : '';
        const text = /^Keine Ausgabe\\b/.test(zellText) ? zellText : sichtbarerText(n);
        let zeile = null;  // Nummer der Menüzeile, in der die Meldung steht
        for (let tr = n.closest('tr'); tr && zeile === null; tr = tr.parentElement?.closest('tr')) {
            if (menueZeilen.includes(tr)) zeile = menueZeilen.indexOf(tr);
        }
        if (passend.length === 1) koepfe[passend[0][1]].geschlossen.push({text, zeile});
        else fremd += 1;
    }
    return {marker: marker?.previousElementSibling?.className.toLowerCase() || null, items, koepfe, fremd, zeilen,
            accounts: ['lblKontostand', 'lblVorausKontostand'].map(id => doc.getElementById(id)?.innerText || '')};
}"""


_APP = angaben()
KENNWORT_FEHLT = _APP.kennwort_fehlt


class NichtSenden(Exception):
    """Aus vor_senden: Dieser Tag wird nicht gesendet; die Meldung ist der verständliche Grund."""


class MensaMaxFehler(RuntimeError):
    """Lesen nicht möglich oder Seite unbekannt. Die Meldung enthält keine Kontodaten."""


class SeitenFehler(MensaMaxFehler):
    """Mensahaus hat seine Seite geändert: fehlt benennt, was nicht mehr da ist. Es wird nie geklickt (seitencheck.py)."""

    def __init__(self, fehlt: list[str], detail: str | None = None, woche: date | None = None):
        self.fehlt = list(fehlt)
        super().__init__(seitencheck.meldung(self.fehlt, detail, woche))


def berliner_datum() -> date:
    """Heute in Berlin (eigene Funktion, damit Tests mit festen Wochen den Tag bestimmen können)."""
    return datetime.now(regeln.ZEITZONE).date()


def montag(tag: date) -> date:
    return tag - timedelta(days=tag.weekday())


def cents(text: str) -> int | None:
    """Betrag in Cent; None ohne Betrag. ValueError bei einem Betrag, der sich nicht eindeutig lesen lässt."""
    treffer = re.search(r"(-?[\d.]+),(\d{2})\s*€", text or "")
    if treffer:
        ganz, bruch = treffer.groups()
        if not re.fullmatch(r"-?(\d{1,3}(\.\d{3})+|\d+)", ganz):
            raise ValueError("Betrag nicht lesbar.")
        return int(ganz.replace(".", "")) * 100 + int(bruch) * (-1 if ganz.startswith("-") else 1)
    return None


def _guthaben(text: str) -> int | None:
    try:
        return cents(text)
    except ValueError:  # Guthaben unbekannt; der Speiseplan bleibt lesbar
        return None


def _gericht_preis(item: dict | None) -> tuple[str | None, int | None]:
    """Gericht (gekürzt) und Preis einer Menüzelle; ein nicht lesbarer Preis heißt -1 (unplausibel)."""
    gericht = ", ".join(item["text"])[:200] if item and item.get("text") else None
    try:
        preis = cents(item.get("price", "")) if item else None
    except ValueError:  # nicht lesbarer Preis: wie ein unplausibler, nur dieser Tag
        preis = -1
    return gericht, preis


def tag_auswerten(tag: date, items: list[dict], menue: str = MENUE) -> dict:
    """Status eines Tages in den Begriffen von LunchLoop; status None heißt "Stand unbekannt".

    Zusätzlich je Tag (nur zur Anzeige und zur Wahl des Menüs je Tag): angebote = alle Menüs mit bekanntem Namen, die der Tag
    anbietet (Name, Gericht, Preis), und bestellt_menue = das ausgewählte Menü, wenn genau eines ausgewählt ist."""
    tages = [i for i in items if str(i.get("id", "")).startswith(f"td{tag:%Y%m%d}_")]
    kita = [i for i in tages if i.get("category") == menue]
    gewaehlt = [i for i in tages if "tdselected" in i.get("classes", [])]
    # Zellen ohne erkennbare Menüzeile könnten das Kita-Menü sein: dann nie "kein Angebot" oder "nicht bestellt".
    unbeschriftet = [i for i in tages if not isinstance(i.get("category"), str) or not i["category"].strip()]
    item = kita[0] if len(kita) == 1 else None
    # Ein anderes Mittagsmenü (z. B. „Allergikeressen“ statt des gewählten) zählt als bestellt, wenn genau dieses eine Menü
    # ausgewählt ist und kein Menüname fehlt; dann gelten Gericht und Preis dieser Zelle.
    mittagsmenues = set(MENUE_AUSWAHL) | {menue}
    anderes = (gewaehlt[0] if len(gewaehlt) == 1 and gewaehlt[0] is not item and not unbeschriftet
               and gewaehlt[0].get("category") in mittagsmenues else None)
    anzeige = anderes if anderes is not None else item
    gericht, preis = _gericht_preis(anzeige)
    angebote = []
    for i in tages:
        if i.get("category") in mittagsmenues and not any(a["menue"] == i["category"] for a in angebote):
            g, p = _gericht_preis(i)
            klassen = set(i.get("classes", []))
            # stand = eindeutig gelesener Bestellstatus dieser Menüzelle (bestellt / nicht bestellt); None bei unbekannter Markierung
            # oder doppelter Zelle. Nur damit lässt sich später belegen, dass genau dieses Menü nicht (mehr) bestellt ist.
            stand = (None if sum(1 for z in tages if z.get("category") == i["category"]) != 1 else regeln.BESTELLT if "tdselected" in klassen
                     else regeln.NICHT_BESTELLT if klassen <= {"speiseplan-menue", "tddisabled"} else None)
            angebote.append({"menue": i["category"], "gericht": g, "preis_cent": p if p is not None and 0 <= p <= MAX_PREIS_CENT else None,
                             "stand": stand})
    bestellt_menue = gewaehlt[0].get("category") if len(gewaehlt) == 1 and gewaehlt[0].get("category") in mittagsmenues else None
    if preis is not None and not 0 <= preis <= MAX_PREIS_CENT:
        # Unplausibler Preis heißt: Seite anders gelesen als gedacht. Nur dieser Tag wird "unbekannt".
        return {"datum": tag, "gericht": gericht, "preis_cent": None, "status": None, "angebote": [], "bestellt_menue": None,
                "hinweis": "Preis im Speiseplan nicht plausibel – Stand unbekannt, bitte in MensaMax prüfen."}
    ergebnis = {"datum": tag, "gericht": gericht, "preis_cent": preis, "angebote": angebote, "bestellt_menue": bestellt_menue}
    if len(kita) > 1 or len(gewaehlt) > 1:
        return {**ergebnis, "status": None, "bestellt_menue": None, "hinweis": "Mehrere Menüs an diesem Tag – Stand unbekannt."}
    if gewaehlt and item in gewaehlt:
        return {**ergebnis, "status": regeln.BESTELLT, "hinweis": None}
    if unbeschriftet:
        return {**ergebnis, "status": None, "bestellt_menue": None, "hinweis": "Menüzeile im Speiseplan nicht erkennbar – Stand unbekannt."}
    if anderes is not None:
        return {**ergebnis, "status": regeln.BESTELLT, "hinweis": None}
    if gewaehlt:
        return {**ergebnis, "status": None, "bestellt_menue": None, "hinweis": "Anderes Menü ausgewählt – bitte in MensaMax prüfen."}
    if item is None:
        return {**ergebnis, "status": regeln.KEIN_ANGEBOT, "hinweis": None}
    if set(item.get("classes", [])) <= {"speiseplan-menue", "tddisabled"}:
        return {**ergebnis, "status": regeln.NICHT_BESTELLT, "hinweis": None}
    return {**ergebnis, "status": None, "hinweis": "Unbekannte Markierung im Speiseplan – Stand unbekannt."}


def _ganze_woche_ohne_ausgabe(snapshot: dict, start: date, menue: str = MENUE) -> dict | None:
    """Hinweistext je Tag ({Datum: "Keine Ausgabe (Grund)"}), wenn MensaMax für jeden Werktag dieser Woche ausdrücklich "Keine Ausgabe" zeigt (z. B. Betriebsferien);
    sonst None. Nur dann ist eine Woche ohne Menüzellen "kein Angebot": Montag bis Freitag haben je einen sichtbaren Tageskopf
    dieser Woche, jeder Kopf trägt genau eine "Keine Ausgabe"-Meldung in der einzigen sichtbar beschrifteten Menüzeile des
    Kita-Essens (weitere Meldungen nur je einmal in anderen erkannten Menüzeilen), und keine Meldung steht ohne eindeutigen Kopf.
    Alles andere bleibt "Seitenaufbau unbekannt" (L15)."""
    koepfe, fremd, zeilen = snapshot.get("koepfe"), snapshot.get("fremd"), snapshot.get("zeilen")
    if not isinstance(koepfe, list) or not koepfe or len(koepfe) > 7 or fremd != 0 or not isinstance(zeilen, list):
        return None
    # Genau eine sichtbar beschriftete Kita-Menüzeile; an sie (über ihre Nummer) müssen alle Meldungen gebunden sein.
    kita = [i for i, z in enumerate(zeilen) if z == menue]
    if len(kita) != 1:
        return None
    tage = {}
    for kopf in koepfe:
        if not isinstance(kopf, dict) or not isinstance(kopf.get("text"), str) or not isinstance(kopf.get("geschlossen"), list):
            return None
        meldungen = kopf["geschlossen"]
        if not isinstance(meldungen, list) or not meldungen \
                or not all(isinstance(m, dict) and isinstance(m.get("text"), str) for m in meldungen):
            return None
        # Bens Speiseplan 12/2026: Mehrere Menüzeilen zeigen je Tag ihre eigene Meldung. Jede Meldung muss einer bekannten
        # Menüzeile gehören; genau eine davon der Kita-Zeile. Meldungen anderer Zeilen sagen nichts über das Kita-Essen.
        zeilen_nr = [m.get("zeile") for m in meldungen]
        if not all(type(z) is int and 0 <= z < len(zeilen) for z in zeilen_nr) or len(set(zeilen_nr)) != len(zeilen_nr):
            return None
        meldungen = [m for m in meldungen if m["zeile"] == kita[0]]
        if len(meldungen) != 1:
            return None
        try:
            tag = datetime.strptime(kopf["text"].split(",", 1)[1].strip(), "%d.%m.%Y").date()
        except (IndexError, ValueError):
            return None
        if tag in tage:
            return None
        grund = re.sub(r"[^\w .,:+/()-]", "", meldungen[0]["text"][len("Keine Ausgabe"):]).strip(" :-")[:80]
        tage[tag] = f"Keine Ausgabe ({grund})" if grund else "Keine Ausgabe"
    woche = {start + timedelta(days=i) for i in range(7)}
    if not set(tage) <= woche or not {start + timedelta(days=i) for i in range(5)} <= set(tage):
        return None
    # Wochenende ohne eigene Meldung: der Grund, wenn alle Werktage denselben haben, sonst der Kurztext.
    rest = set(tage.values())
    rest = rest.pop() if len(rest) == 1 else "Keine Ausgabe"
    return {t: tage.get(t, rest) for t in sorted(woche)}


def woche_auswerten(snapshot: dict, start: date, menue: str = MENUE) -> dict:
    """Wertet eine gelesene Woche aus. Unbekannte Seitenstruktur löst MensaMaxFehler aus (ganze Woche unbekannt)."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("items"), list):
        raise MensaMaxFehler("Speiseplan nicht lesbar.")
    if snapshot.get("marker") != "tdselected":
        raise MensaMaxFehler("Die Bestellmarkierung hat sich geändert.")
    items = snapshot["items"]
    if not items:  # L15: keine Menüzellen heißt nicht "kein Angebot" – außer MensaMax sagt es ausdrücklich für jeden Tag
        hinweise = _ganze_woche_ohne_ausgabe(snapshot, start, menue)
        if hinweise is None:
            raise MensaMaxFehler("Keine Menüzellen im Speiseplan gefunden – Seitenaufbau unbekannt.")
        konten = snapshot.get("accounts") or [""]
        return {"guthaben_cent": _guthaben(konten[0]),
                "tage": [{"datum": start + timedelta(days=i), "gericht": None, "preis_cent": None,
                          "status": regeln.KEIN_ANGEBOT, "hinweis": hinweise[start + timedelta(days=i)]} for i in range(7)]}
    ohne_standard = None  # {Tag: Hinweis}: Standardzeile sichtbar, aber an jedem Tag ausdrücklich „Keine Ausgabe“ (andere Menüs können bleiben)
    if not any(i.get("category") == menue for i in items):
        ohne_standard = _ganze_woche_ohne_ausgabe(snapshot, start, menue)
        if ohne_standard is None:
            raise MensaMaxFehler(f"Die Menüzeile „{menue}“ fehlt im Speiseplan.")
    # Jede Menüzelle muss über ihre Kennung genau einem Tag dieser Woche zugeordnet sein. Sonst würde eine Bestellung
    # mit geänderter Kennung übersehen und der Tag als "kein Angebot" gezeigt.
    tage = {f"{start + timedelta(days=i):%Y%m%d}" for i in range(7)}
    for item in items:
        treffer = re.fullmatch(r"td(\d{8})_\w+", str(item.get("id", "")))
        if not treffer or treffer.group(1) not in tage:
            raise MensaMaxFehler("Menüzellen lassen sich keinem Tag dieser Woche zuordnen – Seitenaufbau unbekannt.")
    konten = snapshot.get("accounts") or [""]
    tage_ = [tag_auswerten(start + timedelta(days=i), items, menue) for i in range(7)]
    if ohne_standard is not None:
        for t in tage_:
            # Nur Tage ganz ohne Angebot heißen „Keine Ausgabe“; bietet der Tag andere Menüs an, gilt die Pause nur für die Standardzeile
            # (kein Tageshinweis: sonst würden die Alternativen ausgeblendet).
            if t["status"] == regeln.KEIN_ANGEBOT and not t.get("hinweis") and not t["angebote"]:
                t["hinweis"] = ohne_standard[t["datum"]]
    return {"guthaben_cent": _guthaben(konten[0]), "tage": tage_}


# Wörter, aus denen die Bestätigungsfrage einer Einzelaktion bestehen darf (Positivliste). Datumsangaben und Satzzeichen werden vorher
# entfernt. Jedes andere Wort und jede übrige Zahl (Zusätze, Mengen, Serien, Namen) macht die Frage unbekannt: Sie wird nie bestätigt.
DIALOG_WOERTER = frozenset("""möchten wollen sie wirklich tatsächlich jetzt verbindlich die das dieses diese den dem der ihr ihre ihren ihrem
    essen menü menue bestellung tagesessen mittagessen für am kita montag dienstag mittwoch donnerstag freitag samstag sonntag""".split())
WOCHENTAGSNAMEN = ("montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag")
DIALOG_AKTIONEN = {True: frozenset({"bestellen"}), False: frozenset({"stornieren", "abbestellen", "abmelden"})}


# Meldung im Fenster der Seite (kein Browserdialog), z. B. nach Ablauf der Bestellfrist (Screenshot des Nutzers vom 14.12.2026):
# „Die Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für diesen Tag ist nicht mehr möglich. Wollen Sie diese
# Bestellung tatsächlich löschen?“ mit „Ja“ / „Nein“. LunchLoop bestätigt sie nie selbst, sondern schließt sie mit „Nein“.
SEITENMELDUNG = re.compile(r"Bestellfrist ist bereits abgelaufen|Wollen Sie\b", re.IGNORECASE)
# Vollständiger Wortlaut der Einzelstorno-Rückfrage nach Ablauf der Bestellfrist (Screenshot des Nutzers vom 14.12.2026). Nur genau
# diese Meldung darf LunchLoop mit „Ja“ beantworten; jeder Zusatz oder abweichende Text (z. B. eine Sammelfrage) bleibt „Nein“.
FRIST_WORTLAUT = ("Die Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für diesen Tag ist nicht mehr möglich. "
                  "Wollen Sie diese Bestellung tatsächlich löschen?")


# Bestimmt das Fenster einer Meldung (siehe Portal.seitenmeldung_schliessen): das nächste umgebende Dialogelement (dialog,
# role=dialog/alertdialog) oder schwebende Element (position fixed/absolute). Darin dürfen nur genau zwei sichtbare Bedienelemente
# stehen, „Ja“ und „Nein“. Markiert Fenster und Knöpfe und liefert {fenster: ganzer sichtbarer Text, aussen: [{text, bedien}] für
# jedes weitere umgebende Dialog- oder schwebende Element}; null, wenn kein solches Fenster eindeutig ist (kein Klick).
_FENSTER_MARKIEREN = """(el) => {
  for (const alt of document.querySelectorAll('[data-bestellkern-meldung], [data-bestellkern-wahl]')) {
    alt.removeAttribute('data-bestellkern-meldung'); alt.removeAttribute('data-bestellkern-wahl');
  }
  const grenze = (n) => n.matches('dialog, [role=dialog], [role=alertdialog]')
    || ['fixed', 'absolute'].includes(getComputedStyle(n).position);
  const sichtbar = (k) => k.getClientRects().length > 0;
  const bedienelemente = (n) => [...n.querySelectorAll('button, input:not([type=hidden]), select, textarea, a[href], [role=button]')]
    .filter(sichtbar);
  const grenzen = [];
  for (let n = el; n && n !== document.body && n !== document.documentElement; n = n.parentElement) if (grenze(n)) grenzen.push(n);
  if (!grenzen.length) return null;
  const fenster = grenzen[0];
  const wort = (k) => (k.tagName === 'INPUT' ? k.value : k.textContent).trim();
  const bedien = bedienelemente(fenster);
  const ja = bedien.filter((k) => wort(k) === 'Ja'), nein = bedien.filter((k) => wort(k) === 'Nein');
  if (bedien.length !== 2 || ja.length !== 1 || nein.length !== 1) return null;
  fenster.setAttribute('data-bestellkern-meldung', '');
  ja[0].setAttribute('data-bestellkern-wahl', 'Ja');
  nein[0].setAttribute('data-bestellkern-wahl', 'Nein');
  return { fenster: fenster.innerText,
           aussen: grenzen.slice(1).map((n) => ({ text: n.innerText, bedien: bedienelemente(n).length })) };
}"""


# Sichtbare Hinweise der Seite nach einem Klick, die weder Browserdialog noch bekannte Meldung sind (nur lesen, nie klicken): Elemente
# mit role dialog/alert/status, offene dialog-Elemente und schwebende Fenster (position fixed/absolute) mit Text. Dient allein der
# Fehlersuche, wenn „keine Änderung“ ohne jede erkannte Meldung bleibt (Nutzer 16.12.2026). Liefert die Texte aller Treffer
# (auch verschachtelter, höchstens 200, je bis 20 000 Zeichen,
# erst nach dem Vergleich gekürzt), damit ein neuer Hinweis in einem schon vorhandenen Bereich einzeln erkennbar bleibt.
_SICHTBARE_HINWEISE = """(ganz) => {
  const kandidat = (n) => n.matches('dialog[open], [role=dialog], [role=alertdialog], [role=alert], [role=status], [aria-modal=true]')
    || ['fixed', 'absolute'].includes(getComputedStyle(n).position);
  const texte = [];
  const wurzel = document.body || document.documentElement;
  if (ganz) {  // anderer Teil der Seite als der Inhaltsrahmen: sein ganzer sichtbarer Text zählt als ein Kandidat
    const alles = (wurzel.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 20000);
    if (alles) texte.push(alles);
  }
  for (const n of wurzel.querySelectorAll('*')) {
    if (texte.length >= 200) break;
    if (!kandidat(n) || n.getClientRects().length === 0) continue;
    const text = (n.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 20000);
    if (text && !texte.includes(text)) texte.push(text);
  }
  return texte;
}"""


# Markiert vor dem Klick die Menüzelle der alten Seite (nur ein Attribut, ändert nichts an Bestellung oder Darstellung). Lädt MensaMax die
# Seite danach neu, fehlt die Markierung; so unterscheidet LunchLoop die Antwort des Servers von der vorläufigen Färbung durch addMenu.
_KLICK_MARKE = "[data-bestellkern-klick]"
_KLICK_MARKIEREN = """(knopf) => {
  for (const alt of document.querySelectorAll('[data-bestellkern-klick]')) alt.removeAttribute('data-bestellkern-klick');
  (knopf.closest('.speiseplan-menue') || knopf).setAttribute('data-bestellkern-klick', '');
}"""


# Welche Skripte lösen Knopf und Zelle beim Klick aus? Nur Funktionsnamen aus onclick und die Ereignisarten, die jQuery daran
# gebunden hat (Nutzer 16.12.2026: Klick ausgeführt, aber MensaMax zeigt im Browser der App kein Fenster).
_AUFRUFER = """(knopf) => {
  const lesen = (el) => {
    if (!el) return null;
    const roh = el.getAttribute('onclick') || '';
    // Alle aufgerufenen Funktionen in Reihenfolge (echtes MensaMax: „showBitteWarten();addMenu(…)“, Nutzer 16.12.2026).
    const namen = [...roh.matchAll(/(?:^|[;{}\\s(])(?:javascript:\\s*)?(?:return\\s+)?([A-Za-z_$][\\w$.]*)\\s*\\(/g)].map((m) => m[1])
      .filter((n) => !['if', 'for', 'while', 'switch', 'function', 'return'].includes(n));
    let arten = [];
    try { const ev = window.jQuery && window.jQuery._data && window.jQuery._data(el, 'events'); if (ev) arten = Object.keys(ev); } catch (e) {}
    return {onclick: namen.length ? [...new Set(namen)].slice(0, 4).join(', ') : (roh ? '(Skript)' : ''), jquery: arten};
  };
  return {knopf: lesen(knopf), zelle: lesen(knopf.closest('.speiseplan-menue'))};
}"""


_FEHLERARTEN = ("ReferenceError", "TypeError", "SyntaxError", "RangeError", "URIError", "EvalError", "SecurityError",
                "NetworkError", "AbortError", "NotAllowedError", "InvalidStateError", "DOMException")


def _fehlerart(text: str, art: str | None = None) -> str:
    """Datenfreie Kategorie eines Skript- oder Konsolenfehlers der Seite: nur eine Fehlerart aus der festen Liste. Freier Text der
    Portalseite (Namen, Beträge, Meldungen, auch einzelne Wörter) wird nie übernommen, weil der Grund in Protokoll und
    Auftragsergebnis gespeichert wird (Review LunchLoop PR #37)."""
    if art in _FEHLERARTEN:
        return art
    text = " ".join(str(text or "").split())
    for kandidat in re.findall(r"\b([A-Za-z]+(?:Error|Exception))\b", text):
        if kandidat in _FEHLERARTEN:
            return kandidat
    if re.search(r"\bis not defined\b", text):
        return "ReferenceError"
    return "Fehler ohne bekannte Art"


def _seitenname(adresse: str) -> str:
    """Nur der Dateiname einer Adresse (ohne Rechner, Pfad, Parameter): z. B. „PlanForm.aspx“."""
    from urllib.parse import urlsplit
    try:
        name = urlsplit(adresse).path.rsplit("/", 1)[-1]
    except ValueError:
        name = ""
    return re.sub(r"[^\w.-]", "", name)[:40] or "/"


def _aufrufer_text(aufrufer: dict | None) -> str:
    """„Knopf ruft …, Zelle …“ aus _AUFRUFER, nur bereinigte Namen."""
    if not aufrufer:
        return ""
    teile = []
    for wer, el in (("der Knopf", aufrufer.get("knopf")), ("die Zelle", aufrufer.get("zelle"))):
        if not el:
            continue
        name = re.sub(r"[^\w$.(), ]", "", str(el.get("onclick") or ""))[:80]
        arten = [re.sub(r"[^\w]", "", str(a))[:20] for a in (el.get("jquery") or [])[:5]]
        beschreibung = (f"„{name}“" if name else "kein onclick") + (f" (jQuery: {', '.join(arten)})" if arten else "")
        teile.append(f"{wer}: {beschreibung}")
    return f"Klickskripte: {'; '.join(teile)}." if teile else ""


def _klick_grund(fehler: Exception) -> str:
    """Kurzer, datenfreier Grund, warum ein Klick nicht ausgeführt wurde (nur aus festen Mustern der Playwright-Meldung)."""
    text = str(fehler)
    for muster, grund in (("intercepts pointer events", "ein anderes Element der Seite lag über dem Knopf"),
                          ("not visible", "der Knopf war nicht sichtbar"),
                          ("not enabled", "der Knopf war gesperrt"),
                          ("not stable", "der Knopf bewegte sich noch"),
                          ("detached", "die Seite wurde während des Klicks neu aufgebaut"),
                          ("outside of the viewport", "der Knopf lag außerhalb des sichtbaren Bereichs")):
        if muster in text:
            return grund
    return "Zeitüberschreitung" if "Timeout" in text else f"Fehler {type(fehler).__name__}"


def _neuer_teil(text: str, vorher) -> str:
    """Ist `text` ein Text von vorher mit eingefügten Wörtern (gleiche Wörter am Anfang und am Ende, zusammen mindestens 80 % des
    alten Texts), nur diese Wörter; sonst der ganze Text. So erscheint ein Hinweis in einem vorhandenen Bereich ohne den Bereich.
    Verglichen wird nach Wörtern, Satzzeichen und Leerraum getrennt, damit der Schnitt nie mitten in einem Wort liegt, auch wenn
    zwischen Hinweis und folgendem Text kein Leerzeichen steht."""
    def teile(t: str) -> list[str]:
        return re.findall(r"\w+|\s+|[^\w\s]", t)

    woerter = teile(text)
    bester = woerter
    for alt_text in vorher:
        alt = teile(alt_text)
        if not alt_text or len(alt) >= len(woerter):
            continue
        vorn = 0
        while vorn < len(alt) and alt[vorn] == woerter[vorn]:
            vorn += 1
        hinten = 0
        while hinten < len(alt) - vorn and alt[-1 - hinten] == woerter[-1 - hinten]:
            hinten += 1
        if vorn + hinten >= 0.8 * len(alt) and len(woerter) - vorn - hinten < len(bester):
            bester = woerter[vorn:len(woerter) - hinten]
    return "".join(bester).strip()


def _meldungskern(text: str) -> str:
    """Text einer Meldung ohne Leerraumunterschiede, Fenstertitel „Meldung“ und Knopfbeschriftungen „Ja“/„Nein“ am Ende."""
    t = " ".join((text or "").split())
    t = re.sub(r"^Meldung\s+", "", t)
    return re.sub(r"\s*\bJa\s+Nein$", "", t)


def ist_fristmeldung(text: str) -> bool:
    """True nur für genau FRIST_WORTLAUT (Leerraum vereinheitlicht; Fenstertitel „Meldung“ und Knöpfe „Ja“/„Nein“ dürfen dabeistehen)."""
    return _meldungskern(text) == FRIST_WORTLAUT
# Grund, wenn LunchLoop diese Meldung mit „Nein“ geschlossen hat; die Oberfläche bietet daran „Trotzdem abbestellen“ an.
NICHT_ERREICHBAR = "MensaMax nicht eindeutig erreichbar."
SCHON_NICHT_BESTELLT = "MensaMax zeigt schon „nicht bestellt“ – nichts gesendet."
TAG_UNKLAR = "Der Stand dieses Tages ist in MensaMax unklar – nichts gesendet. Bitte in MensaMax prüfen."
SCHON_BESTELLT = "MensaMax zeigt schon „bestellt“ – nichts gesendet."  # beim Bestellen: Tag war schon bestellt (Durchgang: übersprungen)
FRIST_NEIN = ("Bestellfrist in MensaMax abgelaufen: Nach dem Abbestellen ist kein erneutes Bestellen für diesen Tag möglich. "
              f"{_APP.name} hat nichts gelöscht. Trotzdem abbestellen: {_APP.trotz_frist_weg}.")

# Grund, wenn vor einem Klick noch eine Rückfrage im Fenster der Seite offen war (Lauf gestoppt).
OFFENE_RUECKFRAGE = "In MensaMax ist noch eine Rückfrage offen – ab dann nichts mehr gesendet. Bitte in MensaMax prüfen."

def _stopp_text(sitzung) -> str:
    """Meldung für Wochen und Kinder, die nach einem Stopp des Laufs nicht mehr angefasst werden."""
    if getattr(sitzung, "stopp_grund", None) == OFFENE_RUECKFRAGE:
        return "In MensaMax blieb eine Rückfrage offen. Nichts gesendet."
    return "MensaMax hat eine unbekannte Bestätigungsfrage gestellt. Nichts gesendet."


_DATUM = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})?")


def dialog_passt(text: str, bestellen: bool, tag: date | None = None) -> bool:
    """Ist das genau die bekannte Frage zur Einzelaktion (genau ein Aktionswort der gewählten Art, höchstens ein Datum, das zum
    gerade freigegebenen Tag passt, sonst nur erlaubte Wörter)?"""
    klein = text.casefold()
    daten = _DATUM.findall(klein)
    if len(daten) > 1:  # mehrere Tage sind nie die Einzelaktion
        return False
    if daten and tag is not None:
        t, m, j = daten[0]
        jahr = int(j) + 2000 if j and len(j) == 2 else int(j) if j else tag.year
        if (int(t), int(m), jahr) != (tag.day, tag.month, tag.year):
            return False
    bereinigt = _DATUM.sub(" ", klein)
    if re.search(r"\d", bereinigt):  # übrig gebliebene Zahlen sind Mengen ("10 Essen") – nie die Einzelaktion
        return False
    woerter = re.findall(r"[a-zäöüß]+", bereinigt)
    if not woerter or len(woerter) > 14:
        return False
    namen = [w for w in woerter if w in WOCHENTAGSNAMEN]
    if len(namen) > 1 or (namen and tag is not None and WOCHENTAGSNAMEN.index(namen[0]) != tag.weekday()):
        return False  # ausgeschriebene Wochentage zählen wie Daten: höchstens einer, und der gewählte Tag
    aktionen = [w for w in woerter if w in DIALOG_AKTIONEN[bestellen]]
    fremde = [w for w in woerter if w not in DIALOG_WOERTER and w not in DIALOG_AKTIONEN[bestellen]]
    gegenteil = [w for w in woerter if w in DIALOG_AKTIONEN[not bestellen]]
    return len(aktionen) == 1 and not fremde and not gegenteil


class Portal:
    """Eine angemeldete MensaMax-Sitzung für ein Kind (nur Lesen)."""

    unbekannte_frage = False  # Das Portal hat eine unbekannte Bestätigungsfrage gestellt: danach wird in dieser Sitzung nichts mehr gesendet
    stopp_grund: str | None = None  # Grund dieses Stopps, falls es keine unbekannte Frage war (z. B. offen gebliebene Rückfrage)
    menue = MENUE  # Menüzeile des Kita-Essens; Unterklassen ohne Anmeldung (Tests) erben den Standard

    def __init__(self, page, konto: MensaMaxKonto, kennwort: str, start_url: str = START_URL, menue: str = MENUE):
        from playwright.sync_api import Error as BrowserFehler

        self.page = page
        self.menue = menue
        page.set_default_timeout(ZEITLIMIT_MS)
        erwartet = urlsplit(start_url).netloc
        try:
            page.goto(start_url, wait_until="domcontentloaded")
            if urlsplit(page.url).netloc != erwartet:
                raise MensaMaxFehler("Unerwartete Anmeldeseite.")
            fehlt = seitencheck.anmeldefelder(page)
            if fehlt:
                raise SeitenFehler(fehlt)
            for wert, feld in ((konto.projekt, "tbxProjekt"), (konto.einrichtung, "tbxEinrichtung"), (konto.benutzer, "tbxBenutzername")):
                eingabe = page.locator("#" + feld)
                eingabe.fill(wert)
                eingabe.press("Tab")  # Das Portal lädt nach jedem dieser Felder neu.
                page.wait_for_load_state("networkidle")
            page.locator("#tbxKennwort").fill(kennwort)
            page.locator("#btnLogin").click()
            nav = page.frame_locator('frame[name="navigationFrame"]')
            wer = nav.get_by_text("Ihr Benutzername:", exact=True).locator("xpath=ancestor::tr[1]/following-sibling::tr[1]")
            angezeigt = wer.inner_text().strip()
        except BrowserFehler:
            raise MensaMaxFehler("Anmeldung fehlgeschlagen. Kontodaten und Erreichbarkeit prüfen.") from None
        if angezeigt.casefold() != konto.benutzer.casefold():
            raise MensaMaxFehler("MensaMax zeigt ein anderes Konto. Lesen gestoppt.")
        self.leiste = page.frame_locator('frame[name="logoFrame"]')
        self.frame = page.frame_locator('frame[name="contentFrame"]')
        self.oeffnen()

    def oeffnen(self):
        from playwright.sync_api import Error as BrowserFehler

        menuepunkt = self.leiste.get_by_role("img", name="Essen bestellen / stornieren")
        try:
            with self.page.expect_event("framenavigated", predicate=lambda f: f.name == "contentFrame" and "PlanForm.aspx" in f.url):
                menuepunkt.click()
        except BrowserFehler:
            if menuepunkt.count() == 0:  # erreichbar, aber der Menüpunkt ist weg: Seite geändert (sonst Netz- oder Zeitfehler)
                raise SeitenFehler([seitencheck.MENUEPUNKT]) from None
            raise
        try:
            self.frame.locator("#lblWoche").wait_for()
        except BrowserFehler:
            if self.frame.locator("#lblWoche").count() == 0:
                raise SeitenFehler([seitencheck.WOCHENANZEIGE]) from None
            raise

    def wochenbeginn(self) -> date:
        text = self.frame.locator("#lblWoche").inner_text()
        try:
            return datetime.strptime(text.split(" - ")[0].strip(), "%d.%m.%Y").date()
        except ValueError:
            raise SeitenFehler([], "Die angezeigte Woche ist nicht lesbar (Datumsformat der Wochenanzeige geändert?).") from None

    def zeigen(self, tag: date):
        ziel, aktuell = montag(tag), self.wochenbeginn()
        for _ in range(60):
            if aktuell == ziel:
                return
            schritt = 7 if aktuell < ziel else -7
            knopf = self.frame.locator("#btnVor" if schritt > 0 else "#btnZurueck")
            if not knopf.is_visible() or not knopf.is_enabled():
                raise MensaMaxFehler("Diese Woche ist im Portal nicht verfügbar.")
            knopf.click()
            erwartet = aktuell + timedelta(days=schritt)
            self.frame.locator("#lblWoche").filter(has_text=erwartet.strftime("%d.%m.%Y")).wait_for()
            aktuell = self.wochenbeginn()
            if aktuell != erwartet:
                raise MensaMaxFehler("MensaMax hat eine andere Woche angezeigt.")
        raise MensaMaxFehler("Woche nicht erreichbar.")

    def _schnappschuss(self, start: date) -> tuple[dict, dict]:
        """Zeigt die Woche und liest sie vollständig: (Rohdaten der Seite, Auswertung). MensaMaxFehler bei unbekanntem Aufbau."""
        self.zeigen(start)
        schnappschuss = self.frame.locator("#lblWoche").evaluate(SNAPSHOT_JS)
        items = schnappschuss.get("items") if isinstance(schnappschuss, dict) else None
        standardzeile_ohne_ausgabe = (isinstance(items, list) and bool(items) and not any(i.get("category") == self.menue for i in items)
                                      and _ganze_woche_ohne_ausgabe(schnappschuss, montag(start), self.menue) is not None)
        fehlt = seitencheck.wochenseite(schnappschuss, self.menue, standardzeile_ohne_ausgabe)
        if fehlt:
            raise SeitenFehler(fehlt, woche=montag(start))
        try:
            auswertung = woche_auswerten(schnappschuss, montag(start), self.menue)
        except SeitenFehler:
            raise
        except MensaMaxFehler as fehler:  # Aufbau unbekannt (keine Menüzellen, Zellen ohne Tag dieser Woche, …): ebenfalls Seitenänderung
            raise SeitenFehler([], str(fehler), montag(start)) from None
        # für lesen() (Seitenänderung oder nur diese Woche) und zum Aufheben einer Pause
        auswertung["aktionen_sichtbar"] = seitencheck.aktionen_sichtbar(schnappschuss, self.menue, berliner_datum())
        return schnappschuss, auswertung

    def woche_lesen(self, start: date) -> dict:
        """Liest eine Woche für den Abruf. Ob fehlende Knöpfe (aktionen_sichtbar False) eine Seitenänderung sind, entscheidet erst
        lesen() über alle Wochen des Kindes (_ohne_aktionen_melden)."""
        return self._schnappschuss(start)[1]

    def _aktionen_in_nachbarwoche(self, start: date, gelesen: dict[date, bool | str | None] | None = None, abbruch=None) -> bool | None:
        """Bietet eine Woche danach oder davor (nie eine vergangene) „Bestellen“ oder „Stornieren“ an? Dann ist der Aufbau der Seite bekannt,
        und nur einzelne Wochen sind nicht änderbar. Gesucht wird in jeder Richtung Woche für Woche, höchstens NACHSEHEN_WOCHEN voraus; eine
        nicht lesbare Woche beendet die Richtung. Liest nur. None: nichts entschieden, weil abgebrochen wurde (abbruch() wird vor jeder Woche
        gefragt) oder MensaMax beim Nachsehen nicht erreichbar war.
        gelesen: aktionen_sichtbar schon gelesener Wochen (Montag -> Wert, nicht lesbar: Fehlertext); hier gelesene kommen hinzu."""
        from playwright.sync_api import Error as BrowserFehler

        gelesen = {} if gelesen is None else gelesen
        ergebnis: bool | None = False
        erste = montag(berliner_datum())
        letzte = erste + timedelta(weeks=NACHSEHEN_WOCHEN)
        for schritt in (timedelta(weeks=1), timedelta(weeks=-1)):
            woche = montag(start) + schritt
            while erste <= woche <= letzte:
                if woche not in gelesen:
                    if abbruch and abbruch():
                        return None
                    try:
                        gelesen[woche] = self._schnappschuss(woche)[1]["aktionen_sichtbar"]
                    except MensaMaxFehler as fehler:  # z. B. Woche im Portal nicht verfügbar
                        gelesen[woche] = str(fehler)
                    except BrowserFehler:
                        gelesen[woche] = NICHT_ERREICHBAR
                if gelesen[woche] is True:
                    return True
                if isinstance(gelesen[woche], str):
                    if gelesen[woche] == NICHT_ERREICHBAR:
                        ergebnis = None
                    break
                woche += schritt
        return ergebnis

    def _grund_ohne_aktionen(self, tag: date, schnappschuss: dict, vorher: dict, menue: str, ziel: str) -> str:
        """Warum ein Tag in einer Woche ohne Knöpfe nicht gesendet wird: zuerst der gelesene Stand (unklar, Ziel schon erreicht)."""
        gelesen = next((t for t in vorher["tage"] if t["datum"] == tag), None)
        if gelesen and (gelesen["status"] is None or any(a.get("stand") is None for a in gelesen["angebote"])):
            return TAG_UNKLAR
        zellen = [i for i in schnappschuss["items"] if str(i.get("id", "")).startswith(f"td{tag:%Y%m%d}_") and i.get("category") == menue]
        if gelesen and len(zellen) == 1 and tag_auswerten(tag, schnappschuss["items"], menue)["status"] == ziel:
            return SCHON_BESTELLT if ziel == regeln.BESTELLT else SCHON_NICHT_BESTELLT
        return WOCHE_OHNE_AKTIONEN

    def seitenmeldung_schliessen(self, trotz_frist: bool = False) -> dict | None:
        """Steht eine Meldung mit Rückfrage im Fenster der Seite, wird sie beantwortet: „Nein“, außer mit trotz_frist bei genau dem
        vollständigen Wortlaut FRIST_WORTLAUT („Ja“; das hat die Person vorher in LunchLoop ausdrücklich bestätigt, „Trotzdem
        abbestellen“). Geprüft wird der ganze Text des eindeutig bestimmten Meldungsfensters (_FENSTER_MARKIEREN), geklickt nur
        darin. Ist das Fenster nicht eindeutig, wird nichts geklickt.

        Rückgabe: None ohne Meldung, sonst {"text": ungekürzter Text, "eindeutig": bool, "wahl": "Ja" | "Nein" | None,
        "geklickt": bool}."""
        try:
            # Nur sichtbare Treffer zählen: Eine ausgeblendete Vorlage davor darf die offene Rückfrage nicht verdecken.
            sichtbar = [t for t in self.frame.get_by_text(SEITENMELDUNG).all() if t.is_visible()]
            if not sichtbar:
                return None
            meldung = sichtbar[0]
            text = " ".join(meldung.inner_text().split())
            fenster = meldung.evaluate(_FENSTER_MARKIEREN)
            # Weitere sichtbare Treffer müssen im selben Meldungsfenster stehen, sonst ist unklar, welche Rückfrage gemeint ist.
            if fenster is not None and not all(t.evaluate("(el) => !!el.closest('[data-bestellkern-meldung]')") for t in sichtbar[1:]):
                fenster = None
        except Exception:  # noqa: BLE001 - ohne lesbare Meldung entscheidet allein das erneute Lesen
            return None
        # Jedes weitere umgebende Dialog- oder schwebende Element darf nichts anderes enthalten als dieses Fenster; sonst ist die
        # Grenze der Meldung unklar (z. B. ein Zusatz zur ganzen Woche außerhalb eines positionierten Innenblocks).
        if fenster is not None and not all(a["bedien"] == 2 and _meldungskern(a["text"]) == _meldungskern(fenster["fenster"])
                                           for a in fenster.get("aussen", [])):
            fenster = None
        if fenster is None:  # nie raten, welcher Knopf gemeint ist; das Neuladen der Woche schließt die Meldung
            return {"text": f"(Meldungsfenster nicht eindeutig) {text}", "eindeutig": False, "wahl": None, "geklickt": False}
        text = re.sub(r"^Meldung\s+", "", " ".join(str(fenster["fenster"]).split()))
        wahl = "Ja" if trotz_frist and ist_fristmeldung(text) else "Nein"
        try:
            self.frame.locator(f'[data-bestellkern-meldung] [data-bestellkern-wahl="{wahl}"]').click(timeout=2000)
            geklickt = True
        except Exception:  # noqa: BLE001 - Klick unklar: entscheidet allein das erneute Lesen
            geklickt = False
        return {"text": text, "eindeutig": True, "wahl": wahl, "geklickt": geklickt}

    def _meldung_sichtbar(self) -> bool:
        try:
            return any(t.is_visible() for t in self.frame.get_by_text(SEITENMELDUNG).all())
        except Exception:  # noqa: BLE001 - Seite lädt gerade neu: weiter warten
            return False

    def _seitenwechsel_abwarten(self, alt: str, navigationen: list[int] | None, vorher: int, ende: float) -> None:
        """Hat ein Klick ein Neuladen der Seite gestartet, wartet dies, bis die alte Seite ersetzt ist: Das vor dem Klick markierte
        Element (`alt`) ist verschwunden. Echtes MensaMax (Nutzer 16.12.2026): addMenu färbt die Zelle sofort selbst um
        („tdSelected3“, rot) und lädt erst danach die Seite mit der Aktion neu; die Antwort des Servers bringt das Ergebnis oder
        die Fristmeldung. Die vorläufige Färbung ist kein Ergebnis. Startet binnen einer halben Sekunde kein Neuladen, ändert die
        Seite sich an Ort und Stelle, und es wird nicht weiter gewartet."""
        anfang = time.monotonic()
        while time.monotonic() < ende:
            try:
                if self.frame.locator(alt).count() == 0:
                    return
            except Exception:  # noqa: BLE001 - Seite lädt gerade neu: weiter warten
                pass
            if (navigationen is None or navigationen[0] == vorher) and time.monotonic() - anfang >= 0.5:
                return
            self.page.wait_for_timeout(100)

    def _nach_klick_abwarten(self, ziel_feld, sekunden: float | None = None, alt: str | None = None,
                             navigationen: list[int] | None = None, vorher: int = 0) -> bool:
        """Wartet nach einem Klick, bis die Zelle im Zielzustand sichtbar ist (False) oder eine Meldung mit Rückfrage erscheint
        (True). Mit `alt` zuerst, bis ein gestartetes Neuladen die alte Seite ersetzt hat (_seitenwechsel_abwarten). Danach
        entscheidet ohnehin das erneute Lesen."""
        ende = time.monotonic() + (NACH_KLICK_SEKUNDEN if sekunden is None else sekunden)
        if alt is not None:
            self._seitenwechsel_abwarten(alt, navigationen, vorher, ende)
        while time.monotonic() < ende:
            if self._meldung_sichtbar():
                return True
            try:
                if ziel_feld.count() == 1 and ziel_feld.is_visible():
                    return self._meldung_sichtbar()
            except Exception:  # noqa: BLE001 - Seite lädt gerade neu: weiter warten
                pass
            self.page.wait_for_timeout(150)
        return self._meldung_sichtbar()

    def seitenmeldung_offen(self) -> bool:
        """Steht noch eine sichtbare Meldung mit Rückfrage im Fenster der Seite? Nicht prüfbar zählt als offen."""
        try:
            return any(t.is_visible() for t in self.frame.get_by_text(SEITENMELDUNG).all())
        except Exception:  # noqa: BLE001 - im Zweifel nichts mehr klicken
            return True

    @staticmethod
    def _klick_diagnose(tag, klick_fehler, geklickt, rueckfrage_bestaetigt, hinweise_vorher, sonstige_hinweise,
                        nachher_unlesbar=frozenset(), beobachtet=None) -> str:
        """Zusatz zu „keine Änderung“ ohne erkannte Meldung, nur zur Fehlersuche: Wurde geklickt, kam eine bekannte Rückfrage, war
        die Seite vorher lesbar, und was erschien danach neu? Feste Texte; Seitentext nur aus sichtbare_hinweise (bereinigt)."""
        teile = []
        if tag in klick_fehler:
            teile.append(f"Der Klick wurde nicht ausgeführt ({klick_fehler[tag]}).")
        elif tag in geklickt:
            teile.append(f"Der Klick auf „{geklickt[tag]}“ wurde ausgeführt.")
        if tag in rueckfrage_bestaetigt:
            teile.append(f"{_APP.name} hat die Rückfrage von MensaMax bestätigt.")
        if tag in hinweise_vorher and hinweise_vorher[tag] is None:
            teile.append("Die Seite war vor dem Klick nicht lesbar, Hinweise danach wurden nicht verglichen.")
        elif tag in nachher_unlesbar:
            teile.append("Die Seite war nach dem Klick nicht lesbar, Hinweise wurden nicht verglichen.")
        elif tag in sonstige_hinweise:
            teile.append("MensaMax zeigte nach dem Klick: " + "; ".join(f"„{t}“" for t in sonstige_hinweise[tag]) + " (nicht ausgewertet).")
        elif tag in geklickt:
            teile.append(f"{_APP.name} fand danach kein neues Fenster und keinen neuen Hinweis (gelesen: schwebende Fenster, "
                         "Dialoge und Hinweise aller Rahmen).")
        # Was geschah im Browser? Nur Seitennamen, Statuscodes, Funktionsnamen und Fehlerarten (kein Text der Seite) (Nutzer 16.12.2026:
        # Klick ausgeführt, aber kein Fenster und keine Änderung).
        b = (beobachtet or {}).get(tag)
        if b and tag in geklickt:
            if b.get("aufrufer"):
                teile.append(b["aufrufer"])
            anfragen = b.get("anfragen") or []
            teile.append(f"Anfragen der Seite danach: {', '.join(anfragen)}." if anfragen
                         else "Danach schickte die Seite keine Anfrage an MensaMax.")
            if b.get("fehler"):
                teile.append("Skriptfehler der Seite: " + "; ".join(f"„{f}“" for f in b["fehler"]) + ".")
        return "".join(" " + t for t in teile)

    def _hinweise_roh(self) -> list[str] | None:
        """Texte aller sichtbaren Fenster und Hinweise der Seite (nur lesen, je Rahmen höchstens 2 Sekunden). None: Inhaltsrahmen
        nicht lesbar. Neben dem Inhaltsrahmen werden alle übrigen Rahmen der Seite gelesen (auch eingebettete), deren Texte mit
        „(Rahmen Name)“ beginnen: Nutzer 16.12.2026, MensaMax zeigt die Fristmeldung, LunchLoop fand sie im Inhaltsrahmen nicht."""
        try:
            # self.frame ist im echten Portal ein FrameLocator (ohne evaluate): das Skript läuft über ein Element im Inhaltsframe.
            texte = [str(t) for t in self.frame.locator("body").evaluate(_SICHTBARE_HINWEISE, False, timeout=2000)]
        except Exception:  # noqa: BLE001 - reine Diagnose, darf nie etwas verändern oder abbrechen
            return None
        try:
            rahmen = list(self.page.frames)
            haupt = self.page.main_frame
        except Exception:  # noqa: BLE001
            return texte
        for f in rahmen:
            # Inhaltsrahmen ist schon gelesen; in Tests ohne Rahmen ist es die Hauptseite selbst.
            if f.name == "contentFrame" or (f is haupt and len(rahmen) == 1):
                continue
            try:
                weitere = f.locator(":root").evaluate(_SICHTBARE_HINWEISE, True, timeout=2000)
            except Exception:  # noqa: BLE001
                continue
            name = re.sub(r"[^\w-]", "", f.name or "")[:30] or ("Hauptseite" if f is haupt else "Rahmen")
            texte += [f"(Rahmen {name}) {t}" for t in weitere]
        return texte

    def sichtbare_hinweise(self, vorher: list[str] | tuple[str, ...] = ()) -> list[str] | None:
        """Neue Texte sichtbarer Fenster und Hinweise gegenüber `vorher` (höchstens 3, je 200 Zeichen, ohne Sonderzeichen), nur zur
        Fehlersuche. Dauerhafte Seitenteile (Kopf, Rahmen) stehen schon vorher da und fallen so weg."""
        bekannt = set(vorher)
        roh = self._hinweise_roh()
        if roh is None:  # Seite nicht lesbar: kein Vergleich möglich (nicht dasselbe wie „nichts Neues“)
            return None
        neu = [t for t in roh if t not in bekannt]
        # Ein schon vorhandener Bereich (Kopf, Rahmen), in dem der Hinweis erscheint, ändert seinen Text mit. Davon wird nur der
        # eingefügte Teil genannt (_neuer_teil), und gar nichts, wenn der Hinweis darin ein eigenes Element hat (dann zählt dieses),
        # nie der ganze Bereich mit Namen oder Guthaben. Ein neues Fenster bleibt dagegen ganz, auch mit eigenen Unterelementen
        # (z. B. Schließknopf).
        teile = []
        for t in neu:
            teil = _neuer_teil(t, vorher)
            if teil != t and any(a != t and a in t for a in neu):
                continue
            teile.append(teil)
        neu = list(dict.fromkeys(t for t in teile if t))
        saeuber = (re.sub(r"[^\w .,:;!?+/()€%-]", "", t)[:200].strip() for t in neu[:3])
        return [t for t in saeuber if t]

    def neu_laden(self, start: date) -> None:
        """Lädt die Wochenseite vom Server neu (über eine Nachbarwoche, wie der Prototyp), damit der Stand nicht aus dem Browser kommt."""
        for knopf, schritt in (("#btnVor", 7), ("#btnZurueck", -7)):
            steuerung = self.frame.locator(knopf)
            if steuerung.is_visible() and steuerung.is_enabled():
                self.zeigen(start + timedelta(days=schritt))
                return
        self.oeffnen()

    def buchen_woche(self, start: date, tage: dict[date, int | None], aktion: str, vor_senden, klick_sperre=None,
                     trotz_frist: frozenset = frozenset(), menues: dict[date, str] | None = None, preis_offen: bool = False) -> dict:
        """Bestellt ("bestellen") oder storniert ("abbestellen") die angegebenen Tage einer Woche (Tag -> bestätigter Preis in Cent).

        Gesendet wird je Tag nur, wenn unmittelbar vorher alles zur bestätigten Vorschau passt (siehe docs/mensamax-buchen.md,
        Abschnitt 3). vor_senden(tag) wird unmittelbar vor dem Klick gerufen und muss den Zustand "gesendet" speichern; löst es
        eine Ausnahme aus, wird dieser Tag nicht gesendet. klick_sperre (optional) umschließt vor_senden und den Klick gemeinsam:
        Eine Änderung, die der Aufrufer unter derselben Sperre bestätigt (z. B. Automatik ausgeschaltet), liegt dann ganz vor der
        Prüfung oder ganz nach dem Klick. Nach dem Senden wird die Woche neu geladen und gelesen; nur ein dort
        sichtbarer Zielzustand zählt als bestätigt.

        menues (optional): Menü je Tag (Name der Menüzeile). Ohne Angabe gilt das Menü des Portals. Beim Bestellen wird die Zelle
        dieses Menüs geklickt und nur bestätigt, wenn danach genau dieses Menü bestellt ist; beim Abbestellen muss genau dieses
        Menü bestellt sein (ein anderes bestelltes Menü wird nie storniert).

        preis_offen (nur Bestellen, ein Durchgang mit ungelesenen Tagen, Entscheidung des Nutzers vom 21.12.2026): Jeder Preis, den
        MensaMax unmittelbar vor dem Klick zeigt, wird angenommen, auch ein unbekannter oder von der Vorschau abweichender. Der so
        gelesene Preis geht vor dem Klick an vor_senden(tag, preis_cent), damit der Aufrufer ihn mit "gesendet" dauerhaft speichert,
        und steht zusätzlich im Ergebnis des Tages ("preis_cent"); der Aufrufer meldet Abweichungen danach. Alle anderen Prüfungen
        (Stand, Menü, Knopf, Seitenaufbau) gelten unverändert.

        Rückgabe: {"woche": Auswertung der Woche oder Fehlertext, "tage": {Tag: {"gesendet": bool, "ergebnis": "bestaetigt" |
        "nicht_gebucht" | "unklar", "grund": str | None}}}. MensaMaxFehler (Seite unbekannt) wird nicht abgefangen: Es wurde nichts gesendet.
        """
        bestellen = aktion == "bestellen"
        erwartet = regeln.NICHT_BESTELLT if bestellen else regeln.BESTELLT
        ziel = regeln.BESTELLT if bestellen else regeln.NICHT_BESTELLT
        knopf_titel = "Bestellen" if bestellen else "Stornieren"
        # Echtes MensaMax (Hinweis des Nutzers 12/2026): Auch ein bestelltes Gericht trägt die Aufschrift „Bestellen“; ein Klick
        # darauf storniert. Zum Abbestellen gilt deshalb genau einer der beiden Knöpfe, und nur an einer als bestellt markierten
        # Zelle. Ob storniert wurde, entscheidet wie immer allein das erneute Lesen.
        erlaubt = ["Bestellen"] if bestellen else ["Stornieren", "Bestellen"]
        schnappschuss, vorher = self._schnappschuss(start)
        fehlt = seitencheck.aktionen(schnappschuss, self.menue, berliner_datum())
        if fehlt:  # vor dem ersten Klick stoppen: nur diese Woche ist nicht änderbar, oder der Aufbau der Aktionen ist unbekannt
            belegt = self._aktionen_in_nachbarwoche(start)
            if belegt:
                return {"woche": vorher, "tage": {tag: {"gesendet": False, "ergebnis": "nicht_gebucht", "grund": self._grund_ohne_aktionen(
                    tag, schnappschuss, vorher, (menues or {}).get(tag, self.menue), ziel)} for tag in tage}}
            if belegt is None:
                raise MensaMaxFehler(NICHT_ERREICHBAR)
            raise SeitenFehler(fehlt, woche=montag(start))
        je_tag = {t["datum"]: t for t in vorher["tage"]}
        ergebnis: dict[date, dict] = {}
        gesendet: list[date] = []
        # Nach Fristende abbestellte Tage lassen sich nicht neu bestellen: Ihr Knopf verschwindet zu Recht.
        nach_frist = frozenset(trotz_frist) if aktion == "abbestellen" else frozenset()
        schon_ohne = seitencheck.tage_ohne_aktion(schnappschuss, self.menue)  # hatten schon vor dem ersten Klick keinen Knopf

        def nein(tag: date, grund: str) -> None:
            ergebnis[tag] = {"gesendet": False, "ergebnis": "nicht_gebucht", "grund": grund}

        seite_geaendert: SeitenFehler | None = None  # nach einem Klick erkannte Seitenänderung: stoppt alle weiteren Klicks der Woche
        klick_tag: list[date | None] = [None]  # der Tag, dessen Klick gerade läuft
        dialoge: list[str] = []
        unbekannte_dialoge: list[str] = []
        seitenmeldungen: dict[date, dict] = {}  # Meldung im Fenster der Seite je Tag (nie bestätigt)
        hinweise_vorher: dict[date, list[str] | None] = {}  # None: Stand vor dem Klick nicht lesbar
        geklickt: dict[date, str] = {}  # Aufschrift des Knopfs, dessen Klick ausgeführt wurde (Diagnose)
        klick_fehler: dict[date, str] = {}  # Klick nicht ausgeführt: Grund (Diagnose für „keine Änderung“)
        nachher_unlesbar: set[date] = set()  # Seite nach dem Klick nicht lesbar (Diagnose)
        rueckfrage_bestaetigt: set[date] = set()  # bekannte Rückfrage des Browsers bestätigt (für die Meldung bei „keine Änderung“)
        sonstige_hinweise: dict[date, list[str]] = {}  # sichtbare Fenster/Hinweise nach dem Klick ohne bekannte Meldung (Diagnose)
        rueckfrage_offen = [False]  # eine Rückfrage blieb vor einem Klick offen: ab dann nichts mehr senden
        beobachtet: dict[date, dict] = {}  # je Tag: Klickskripte, Anfragen und Skriptfehler nach dem Klick (Diagnose)
        beobachtung: list[dict | None] = [None]  # Eintrag des Klicks, der gerade beobachtet wird

        def anfrage_eintragen(anfrage, ausgang: str, gestartet: bool = False) -> None:
            # Jede gesendete Anfrage zählt schon beim Start („ohne Antwort“); Antwort oder endgültiger Fehler ersetzen den Eintrag
            # (Review LunchLoop PR #37: eine hängende Anfrage ist nicht „keine Anfrage“).
            b = beobachtung[0]
            try:
                if b is None or anfrage.resource_type not in ("document", "xhr", "fetch"):
                    return
                eintrag = f"{anfrage.method} {_seitenname(anfrage.url)} ({ausgang})"
                if gestartet:
                    if len(b["anfragen"]) < 8:
                        b["anfragen"].append(eintrag)
                        b["offen"][id(anfrage)] = len(b["anfragen"]) - 1
                elif (stelle := b["offen"].pop(id(anfrage), None)) is not None:
                    b["anfragen"][stelle] = eintrag
                # Antworten und Fehlschläge zählen nur für eine Anfrage, deren Start in dieser Beobachtung erfasst wurde: eine
                # verspätete Antwort auf einen früheren Klick erscheint nie beim folgenden Klick (Review homebase PR #60).
            except Exception:  # noqa: BLE001 - reine Diagnose
                pass

        def antwort_merken(antwort) -> None:
            try:
                anfrage_eintragen(antwort.request, str(antwort.status))
            except Exception:  # noqa: BLE001 - reine Diagnose
                pass

        def anfrage_gescheitert(anfrage) -> None:
            anfrage_eintragen(anfrage, "gescheitert")

        def fehler_merken(text, art=None) -> None:
            b = beobachtung[0]
            if b is not None and len(b["fehler"]) < 3 and (t := _fehlerart(text, art)) not in b["fehler"]:
                b["fehler"].append(t)

        def skriptfehler(fehler) -> None:
            try:
                fehler_merken(getattr(fehler, "message", None) or fehler, getattr(fehler, "name", None))
            except Exception:  # noqa: BLE001 - reine Diagnose
                pass

        def konsole(nachricht) -> None:
            try:
                if nachricht.type == "error":
                    fehler_merken(nachricht.text)
            except Exception:  # noqa: BLE001 - reine Diagnose
                pass

        navigationen = [0]  # gestartete Seitenwechsel (auch in Rahmen): Neuladen nach einem Klick erkennen

        def anfrage_zaehlen(anfrage) -> None:
            try:
                if anfrage.is_navigation_request():
                    navigationen[0] += 1
            except Exception:  # noqa: BLE001 - ohne Zählung wird nur kürzer gewartet
                pass
            anfrage_eintragen(anfrage, "ohne Antwort", gestartet=True)

        lauscher = (("response", antwort_merken), ("requestfailed", anfrage_gescheitert), ("pageerror", skriptfehler),
                    ("console", konsole), ("request", anfrage_zaehlen))

        def dialog_pruefen(dialog) -> None:
            # Nur eine bekannte Einzelfrage wird bestätigt (Positivliste, siehe DIALOG_WOERTER), höchstens eine je Klick. Jeder andere
            # Text (Sammelfragen, Zusätze wie "einschließlich der Folgetermine", neue Formulierungen) wird abgebrochen.
            # Nach einer unbekannten Frage wird auch jede weitere Frage desselben Klicks abgebrochen.
            passend = (dialog.type == "confirm" and not dialoge and not unbekannte_dialoge
                       and dialog_passt(dialog.message, bestellen, klick_tag[0]))
            if passend:
                dialoge.append("bestaetigt")
            else:
                unbekannte_dialoge.append(" ".join(dialog.message.split())[:120])
            dialog.accept() if passend else dialog.dismiss()

        self.page.on("dialog", dialog_pruefen)
        for art, f in lauscher:
            self.page.on(art, f)
        try:
            for tag in sorted(tage):
                preis = tage[tag]
                if self.unbekannte_frage or unbekannte_dialoge:
                    nein(tag, self.stopp_grund or "MensaMax hat eine unbekannte Bestätigungsfrage gestellt – ab dann nichts mehr gesendet. "
                              "Bitte in MensaMax prüfen.")
                    continue
                if seite_geaendert:
                    nein(tag, "Die Seite hat sich nach dem vorigen Klick geändert – nichts mehr gesendet. Bitte in MensaMax prüfen.")
                    continue
                if rueckfrage_offen[0]:
                    nein(tag, OFFENE_RUECKFRAGE)
                    continue
                if gesendet:
                    # Nach einem Klick kann die Seite neu aufgebaut sein und Preise oder Zustände geändert haben: Jeder weitere
                    # Tag wird vor seinem Klick frisch gelesen und gegen die Bestätigung geprüft.
                    try:
                        schnappschuss, frisch = self._schnappschuss(start)
                    except Exception as fehler:  # noqa: BLE001 - ohne lesbare Seite wird nichts mehr gesendet
                        if isinstance(fehler, SeitenFehler):
                            seite_geaendert = fehler  # bleibt für den Rest der Woche und das Ergebnis erhalten
                        nein(tag, "Die Seite war nach dem vorigen Klick nicht lesbar – nichts gesendet.")
                        continue
                    fehlt_aktionen = seitencheck.aktionen(schnappschuss, self.menue, berliner_datum(), schon_ohne | (nach_frist & frozenset(gesendet)))
                    if fehlt_aktionen:  # Aktionen fehlen vorübergehend: Seitenänderung, auch wenn sie später wieder erscheinen
                        seite_geaendert = SeitenFehler(fehlt_aktionen, woche=montag(start))
                        nein(tag, "Die Seite hat sich nach dem vorigen Klick geändert – nichts mehr gesendet. Bitte in MensaMax prüfen.")
                        continue
                    je_tag = {t["datum"]: t for t in frisch["tage"]}
                menue_tag = (menues or {}).get(tag, self.menue)
                if tag in je_tag and (je_tag[tag]["status"] is None or any(a.get("stand") is None for a in je_tag[tag]["angebote"])):
                    # Der Tagesstand ist unbekannt (z. B. unbekannte Markierung am Standardmenü oder an irgendeinem anderen Mittagsmenü
                    # des Tages): Eine bestehende Bestellung in einer anderen Menüzeile lässt sich dann nicht ausschließen, auch nicht
                    # beim Klick auf ein anderes Menü.
                    nein(tag, TAG_UNKLAR)
                    continue
                # Der Stand des Tages gilt für das Menü dieses Tages (ohne Wahl: das Standardmenü des Kindes).
                heute = tag_auswerten(tag, schnappschuss["items"], menue_tag) if tag in je_tag else None
                zellen = [i for i in schnappschuss["items"] if str(i.get("id", "")).startswith(f"td{tag:%Y%m%d}_") and i.get("category") == menue_tag]
                if heute is None or len(zellen) != 1:
                    nein(tag, "Für diesen Tag gibt es in MensaMax kein eindeutiges Menü – nichts gesendet." if menue_tag == self.menue
                         else f"MensaMax bietet „{menue_tag}“ an diesem Tag nicht eindeutig an – nichts gesendet.")
                    continue
                zelle = zellen[0]
                if heute["status"] == ziel:
                    nein(tag, SCHON_BESTELLT if bestellen else SCHON_NICHT_BESTELLT)
                    continue
                if heute["status"] != erwartet:
                    nein(tag, "Der Stand in MensaMax hat sich geändert oder ist unklar – nichts gesendet. Bitte in MensaMax prüfen.")
                    continue
                if "tddisabled" in zelle.get("classes", []):
                    nein(tag, "MensaMax lässt für diesen Tag keine Änderung mehr zu – nichts gesendet.")
                    continue
                offen_preis = preis_offen and bestellen
                if bestellen and preis is None and not offen_preis:
                    nein(tag, "Der Preis der Vorschau fehlt – nichts gesendet.")
                    continue
                if not bestellen and heute.get("bestellt_menue") != menue_tag:
                    nein(tag, f"Bestellt ist in MensaMax ein anderes Menü als „{menue_tag}“ – nichts gesendet. Bitte die Vorschau neu anzeigen.")
                    continue
                if heute["preis_cent"] != preis and not offen_preis:
                    nein(tag, "Der Preis hat sich seit der Vorschau geändert – nichts gesendet. Bitte die Vorschau neu anzeigen.")
                    continue
                if len(zelle.get("aktionen") or []) != 1 or zelle["aktionen"][0] not in erlaubt:
                    gefunden = [re.sub(r"[^\w .,:+/()-]", "", str(t))[:30] for t in (zelle.get("titel") or [])[:5]]
                    nein(tag, f"MensaMax bietet „{knopf_titel}“ für diesen Tag nicht eindeutig an (gefunden: "
                              f"{', '.join(f'„{t}“' for t in gefunden) or 'keine Aufschrift'}) – nichts gesendet.")
                    continue
                auswahl = '[class~="tdSelected" i]' if not bestellen else ':not([class~="tdSelected" i])'
                feld = self.frame.locator(f'td[id="{zelle["id"]}"].speiseplan-menue{auswahl}')
                knopf = feld.locator('td[title="Bestellen"], td[title="Stornieren"]')
                if knopf.count() != 1 or knopf.get_attribute("title") not in erlaubt:
                    nein(tag, "Der Bestellstatus hat sich geändert – nichts gesendet. Bitte erneut prüfen.")
                    continue
                # Eine noch offene Rückfrage (z. B. eines früheren Tages, die nach „Nein“ stehen blieb) könnte den Klick abfangen und
                # danach für diesen Tag gehalten werden: dann nichts mehr senden. So gehört jede Meldung nach dem Klick zu diesem Tag.
                if self.seitenmeldung_offen():
                    rueckfrage_offen[0] = True
                    nein(tag, OFFENE_RUECKFRAGE)
                    continue
                with klick_sperre if klick_sperre is not None else contextlib.nullcontext():
                    try:
                        # speichert "gesendet", bevor irgendetwas ausgelöst wird; im Durchgang mit dem Preis, den MensaMax gerade zeigt
                        vor_senden(tag, heute["preis_cent"]) if offen_preis else vor_senden(tag)
                    except NichtSenden as grund:  # z. B. Frist inzwischen abgelaufen, Konto geändert
                        nein(tag, str(grund))
                        continue
                    except Exception:  # noqa: BLE001 - ohne gespeicherten Zustand wird nicht gesendet
                        nein(tag, "Der Auftrag konnte nicht gespeichert werden – nichts gesendet.")
                        continue
                    gesendet.append(tag)
                    klick_tag[0] = tag
                    ergebnis[tag] = {"gesendet": True, "ergebnis": "unklar", "grund": "Nach dem Senden nicht bestätigt.",
                                     **({"preis_cent": heute["preis_cent"]} if offen_preis else {})}
                    dialoge.clear()  # höchstens ein Dialog je Klick
                    hinweise_vorher[tag] = self._hinweise_roh()  # Stand vor dem Klick: nur Neues gilt als Hinweis des Klicks
                    try:
                        aufrufer = _aufrufer_text(knopf.evaluate(_AUFRUFER, timeout=1000))
                    except Exception:  # noqa: BLE001 - reine Diagnose
                        aufrufer = ""
                    beobachtet[tag] = beobachtung[0] = {"aufrufer": aufrufer, "anfragen": [], "offen": {}, "fehler": []}
                    try:  # Markiert die Zelle der alten Seite: Erst wenn sie verschwunden ist, ist ein Neuladen fertig.
                        knopf.evaluate(_KLICK_MARKIEREN, timeout=1000)
                    except Exception:  # noqa: BLE001 - ohne Markierung wird nur nicht auf das Neuladen gewartet
                        pass
                    navigationen_vorher = navigationen[0]
                    try:
                        aufschrift = knopf.get_attribute("title") or ""
                        knopf.click(timeout=4000)
                        geklickt[tag] = aufschrift
                    except Exception as fehler:  # noqa: BLE001 - Klick unklar: entscheidet allein das erneute Lesen
                        klick_fehler[tag] = _klick_grund(fehler)  # nur für die Meldung, falls danach nichts geändert ist
                # MensaMax lädt die Seite nach dem Klick neu und zeigt die Meldung erst danach, über das Internet auch nach mehr als
                # 2,5 Sekunden (Nutzer 15.12.2026: „keine Änderung“ ohne „MensaMax fragte“). Deshalb bis zu 10 Sekunden abwarten:
                # neuer Zustand der Zelle oder Meldung.
                ziel_feld = self.frame.locator(f'td[id="{zelle["id"]}"].speiseplan-menue'
                                               + (':not([class~="tdSelected" i])' if not bestellen else '[class~="tdSelected" i]'))
                if self._nach_klick_abwarten(ziel_feld, alt=_KLICK_MARKE, navigationen=navigationen, vorher=navigationen_vorher):
                    vor_antwort = navigationen[0]
                    meldung = self.seitenmeldung_schliessen(tag in trotz_frist and aktion == "abbestellen")
                    if meldung:
                        seitenmeldungen[tag] = meldung
                        if not ist_fristmeldung(meldung["text"]):  # unbekannte Rückfrage: wie ein unbekannter Dialog den ganzen Lauf stoppen
                            unbekannte_dialoge.append(meldung["text"][:300])
                        if meldung.get("wahl") == "Ja":  # nach „Ja“ verarbeitet MensaMax die Stornierung erst noch
                            self._nach_klick_abwarten(ziel_feld, alt="[data-bestellkern-meldung]", navigationen=navigationen,
                                                      vorher=vor_antwort)
                        elif meldung.get("geklickt"):  # „Nein“ kann die Seite ebenfalls neu laden: erst danach weiter
                            self._seitenwechsel_abwarten("[data-bestellkern-meldung]", navigationen, vor_antwort,
                                                         time.monotonic() + NACH_KLICK_SEKUNDEN)
                if dialoge:
                    rueckfrage_bestaetigt.add(tag)
                try:
                    ziel_erreicht = ziel_feld.count() == 1 and ziel_feld.is_visible()
                except Exception:  # noqa: BLE001 - unklar: Hinweise lesen
                    ziel_erreicht = False
                # Auch nach einer bestätigten bekannten Rückfrage lesen: Gerade dann kann MensaMax den Grund nur noch auf der Seite zeigen.
                # Ohne lesbaren Stand vor dem Klick kein Vergleich möglich: dann nichts nennen statt dauerhafter Seitenteile.
                if (not ziel_erreicht and tag not in seitenmeldungen and not unbekannte_dialoge
                        and (vorher_hinweise := hinweise_vorher.get(tag)) is not None):
                    weitere = self.sichtbare_hinweise(vorher_hinweise)
                    if weitere is None:
                        nachher_unlesbar.add(tag)
                    elif weitere:
                        sonstige_hinweise[tag] = weitere  # nur lesen: erscheint die Zeile später in der Meldung, ist sie zu prüfen
                beobachtung[0] = None  # Anfragen späterer Klicks oder des Neuladens gehören nicht mehr zu diesem Tag
        except Exception:  # noqa: BLE001 - nach einem Fehler mitten in der Woche entscheidet allein das erneute Lesen
            if not gesendet:
                raise
        finally:
            self.unbekannte_frage = self.unbekannte_frage or bool(unbekannte_dialoge)
            if rueckfrage_offen[0] and not self.unbekannte_frage:  # gilt ebenso für übrige Wochen und Kinder des Laufs
                self.unbekannte_frage, self.stopp_grund = True, OFFENE_RUECKFRAGE
            self.page.remove_listener("dialog", dialog_pruefen)
            beobachtung[0] = None
            for art, f in lauscher:
                try:
                    self.page.remove_listener(art, f)
                except Exception:  # noqa: BLE001 - reine Diagnose
                    pass
        for tag in tage:
            if tag not in ergebnis:
                nein(tag, "Nicht verarbeitet (Fehler im Browser) – nichts gesendet.")
        if not gesendet:
            return {"woche": vorher, "tage": ergebnis}
        try:
            self.neu_laden(start)
            nachher_seite, nachher = self._schnappschuss(start)
            fehlt_nachher = seitencheck.aktionen(nachher_seite, self.menue, berliner_datum(), schon_ohne | (nach_frist & frozenset(gesendet)))
        except Exception as fehler:  # noqa: BLE001 - nach dem Senden nie als Erfolg melden
            for tag in gesendet:
                ergebnis[tag]["grund"] = "Nach dem Senden war die Seite nicht lesbar – bitte in MensaMax prüfen."
            # Eine geänderte Seite bleibt als solche erkennbar (Pause der Automatik); die gesendeten Tage bleiben unklar.
            woche = (str(fehler) if isinstance(fehler, SeitenFehler) else str(seite_geaendert) if seite_geaendert
                     else "MensaMax nach dem Senden nicht lesbar.")  # eine zwischen den Klicks erkannte Änderung bleibt erhalten
            return {"woche": woche, "tage": ergebnis}
        # Verschwinden die Aktionen erst durch die Klicks, bleibt das als Seitenänderung erkennbar (Pause der Automatik); der Stand
        # der Woche gilt dann als unbekannt, die gesendeten Tage werden unten wie sonst geprüft.
        woche_wert = str(seite_geaendert) if seite_geaendert else nachher if not fehlt_nachher else str(SeitenFehler(fehlt_nachher, woche=montag(start)))
        je_tag = {t["datum"]: t for t in nachher["tage"]}
        # Sicherung gegen Seiten, die mehr ändern als gewählt (z. B. ein Sammeldialog): Ändert sich ein nicht gewählter Tag, ist
        # nichts mehr "bestätigt", sondern alles unklar und in MensaMax zu prüfen.
        vorher_je_tag = {t["datum"]: (t["status"], t.get("bestellt_menue")) for t in vorher["tage"]}  # auch ein Menüwechsel zählt als Änderung
        # Verglichen wird jeder Tag, den dieser Lauf nicht selbst gesendet hat: auch gewählte, aber vorher abgelehnte Tage
        # (Frist, Preis, gesperrt, Knopf fehlt) dürfen sich nicht verändert haben.
        unerwartet = sorted(t for t in je_tag if t not in gesendet and vorher_je_tag.get(t) != (je_tag[t]["status"], je_tag[t].get("bestellt_menue")))
        if unerwartet:
            liste = ", ".join(f"{t:%d.%m.}" for t in unerwartet)
            for tag in gesendet:
                ergebnis[tag].update(ergebnis="unklar", manuell=True,
                                     grund=f"In MensaMax haben sich auch nicht gesendete Tage geändert ({liste}) – bitte dort prüfen.")
            for tag in unerwartet:
                if tag in tage:  # gewählt, aber nicht gesendet: nicht still als "nichts gesendet" stehen lassen
                    ergebnis[tag] = {"gesendet": False, "ergebnis": "unklar", "manuell": True,
                                     "grund": f"Dieser Tag wurde nicht gesendet, hat sich in MensaMax aber geändert – bitte dort prüfen. {ergebnis[tag]['grund']}"}
            return {"woche": woche_wert, "tage": ergebnis}
        for tag in gesendet:
            menue_tag = (menues or {}).get(tag, self.menue)
            nachher_tag = tag_auswerten(tag, nachher_seite["items"], menue_tag)  # der Stand des gesendeten Menüs, nicht nur des Standardmenüs
            stand = nachher_tag["status"]
            if stand == ziel and bestellen and nachher_tag.get("bestellt_menue") != menue_tag:
                stand = None  # bestellt ist ein anderes Menü als gesendet: nie als bestätigt melden
            if stand == ziel:
                ergebnis[tag].update(ergebnis="bestaetigt", grund=None)
            elif stand is None:
                ergebnis[tag]["grund"] = "Nach dem Senden ist der Stand in MensaMax unklar – bitte dort prüfen."
            elif (m := seitenmeldungen.get(tag)) and ist_fristmeldung(m["text"]) and m["wahl"] == "Nein" and m["geklickt"]:
                ergebnis[tag].update(ergebnis="nicht_gebucht", grund=FRIST_NEIN)
            elif m and ist_fristmeldung(m["text"]):  # „Ja“ gewählt oder Klick unklar: nie erneut „Trotzdem abbestellen“ empfehlen
                tat = f"„{m['wahl']}“ gewählt" if m["geklickt"] else f"„{m['wahl']}“ gewählt, der Klick blieb aber unklar"
                ergebnis[tag].update(ergebnis="nicht_gebucht",
                                     grund=f"MensaMax fragte nach Ablauf der Bestellfrist; {_APP.name} hat {tat}. MensaMax zeigt danach "
                                           "weiter „bestellt“ – bitte dort prüfen.")
            else:
                hinweis = (f" MensaMax fragte: „{unbekannte_dialoge[0]}“ (nicht bestätigt, Wortlaut unbekannt)." if unbekannte_dialoge
                           else f" MensaMax zeigte: „{seitenmeldungen[tag]['text'][:200]}“ (nicht bestätigt)." if tag in seitenmeldungen
                           else self._klick_diagnose(tag, klick_fehler, geklickt, rueckfrage_bestaetigt, hinweise_vorher,
                                                     sonstige_hinweise, nachher_unlesbar, beobachtet))
                ergebnis[tag].update(ergebnis="nicht_gebucht",
                                     grund="MensaMax zeigt nach dem Senden keine Änderung (Frist, Guthaben oder Portalhinweis?) – "
                                           f"bitte dort prüfen.{hinweis}")
        return {"woche": woche_wert, "tage": ergebnis}


def _schliessen(objekt) -> None:
    """Schließt Kontext oder Browser; ein Fehler dabei darf bereits gelesene Wochen nicht verwerfen."""
    try:
        objekt.close()
    except Exception:  # noqa: BLE001 - das Ergebnis liegt schon vor
        pass


def menue_von(menue: str | dict[str, str], kind: str) -> str:
    """Menüzeile eines Kindes: ein Name für alle oder ein Name je Kind (fehlt das Kind, gilt der Standard)."""
    return menue.get(kind, MENUE) if isinstance(menue, dict) else menue


WOCHE_OHNE_AKTIONEN = "MensaMax bietet in dieser Woche keine Änderung an (weder „Bestellen“ noch „Stornieren“) – nichts gesendet."


def _ohne_aktionen_melden(wochen_ergebnis: dict[date, dict | str], sitzung: Portal, abbruch=None, aktionen_suchen: bool = False) -> None:
    """Wochen eines Kindes, in denen „Bestellen“ und „Stornieren“ fehlen, sind eine Seitenänderung (Pause der Automatik vor dem ersten
    Klick), außer eine andere Woche bietet sie an: Dann ist der Aufbau bekannt und nur diese Woche nicht änderbar. Belegt keine Woche des
    Abrufs das (z. B. weil nur eine gelesen wird), wird in den Nachbarwochen nachgesehen. Wird dabei abgebrochen oder ist
    MensaMax nicht erreichbar, bleibt es offen (aktionen_offen): keine neue Pause, aber eine bestehende wegen fehlender Aktionen endet auch
    nicht, selbst wenn ein anderes Kind Knöpfe hat (abruf.py). Vor einem Klick prüft buchen_woche ohnehin selbst.
    Belegt wird nur mit Wochen desselben Kindes, weil sich die Seite eines anderen Kontos unterscheiden kann.
    aktionen_suchen: Es besteht schon eine Pause wegen fehlender Aktionen. Dann wird auch nachgesehen, wenn die gelesenen Wochen nichts darüber
    sagen (vergangene Tage, Ferien); sonst bliebe die Pause nach solchen Abrufen für immer stehen.
    Sieht beim Nachsehen eine Woche geändert aus, belegen Knöpfe in einer anderen Richtung nichts: Auch dann bleibt es offen."""
    if any(isinstance(w, dict) and w.get("aktionen_sichtbar") for w in wochen_ergebnis.values()):
        return
    ohne = [start for start, wert in wochen_ergebnis.items() if isinstance(wert, dict) and wert.get("aktionen_sichtbar") is False]
    gelesen = {montag(w): wert.get("aktionen_sichtbar") if isinstance(wert, dict) else wert for w, wert in wochen_ergebnis.items()}

    def nachsehen(start: date) -> bool | None:
        belegt = sitzung._aktionen_in_nachbarwoche(start, gelesen, abbruch)
        return None if belegt and any(seitencheck.ist_seitenfehler(w) for w in gelesen.values()) else belegt
    for start in ohne:
        belegt = nachsehen(start)
        if belegt is None:
            for w in ohne:
                wochen_ergebnis[w]["aktionen_offen"] = True
            return
        if belegt:
            wochen_ergebnis[start]["aktionen_sichtbar"] = True  # für dieses Konto belegt: hebt auch eine bestehende Pause auf (abruf.py)
            return
    lesbar = [start for start, wert in wochen_ergebnis.items() if isinstance(wert, dict)]
    if aktionen_suchen and lesbar and not ohne:
        belegt = nachsehen(lesbar[-1])
        if belegt is None or (not belegt and any(w is False or seitencheck.ist_seitenfehler(w) for w in gelesen.values())):
            # nicht entschieden, oder beim Nachsehen Tage ohne Knöpfe bzw. eine geänderte Seite gefunden
            wochen_ergebnis[lesbar[-1]]["aktionen_offen"] = True
        elif belegt:
            wochen_ergebnis[lesbar[-1]]["aktionen_sichtbar"] = True
    for start in ohne:
        wochen_ergebnis[start] = str(SeitenFehler([seitencheck.AKTIONEN], woche=montag(start)))


def lesen(konten, geheim, wochen: list[date], kanal: str | None = "msedge", start_url: str = START_URL,
          portal=Portal, fortschritt=None, abbruch=None, menue: str | dict[str, str] = MENUE, aktionen_suchen: bool = False,
          nach_woche=None) -> dict:
    """Liest je Kind die angegebenen Wochen. Ergebnis je Kind: {"wochen": {start: auswertung | Fehlertext}}.

    Ein Fehler betrifft nur das Kind bzw. die Woche, in der er auftritt.
    fortschritt(kind_nr, kinder, woche_nr, wochen) wird vor jeder gelesenen Woche gerufen (Anzeige "Woche 3 von 6").
    abbruch() -> bool wird vor jedem Kind und jeder Woche gefragt, auch beim Nachsehen in Nachbarwochen; bei True endet das Lesen. Nicht gelesene Wochen
    fehlen dann im Ergebnis (sie gelten nicht als Fehler und überschreiben keinen früheren Stand).
    aktionen_suchen: siehe _ohne_aktionen_melden.
    nach_woche(kind, start, auswertung) wird nach jeder lesbaren Woche gerufen (Zwischenstand). Eine Woche ohne Knöpfe fehlt dort: Ob sie als geänderte
    Seite zählt, entscheidet erst _ohne_aktionen_melden. Maßgeblich bleibt das Ergebnis am Ende.
    """
    from playwright.sync_api import Error as BrowserFehler, sync_playwright

    ergebnis: dict[str, dict] = {}
    with sync_playwright() as treiber:
        browser = treiber.chromium.launch(channel=kanal or None, headless=True)
        try:
            for kind_nr, konto in enumerate(konten, 1):
                if abbruch and abbruch():
                    break
                wochen_ergebnis: dict[date, dict | str] = {}
                ergebnis[konto.kind] = {"wochen": wochen_ergebnis}
                try:
                    kennwort = geheim.lesen(konto.geheimnis)
                except GeheimFehler as fehler:  # betrifft nur dieses Kind
                    if abbruch and abbruch():
                        continue  # abgebrochen: nichts gelesen, kein Fehler für die ungelesenen Wochen
                    for w in wochen:
                        wochen_ergebnis[w] = str(fehler)
                    continue
                if abbruch and abbruch():
                    continue
                if not kennwort:
                    for w in wochen:
                        wochen_ergebnis[w] = KENNWORT_FEHLT
                    continue
                kontext = browser.new_context(locale="de-DE", timezone_id="Europe/Berlin")
                try:
                    try:
                        sitzung = portal(kontext.new_page(), konto, kennwort, start_url, menue_von(menue, konto.kind))
                    except (MensaMaxFehler, BrowserFehler) as fehler:
                        if abbruch and abbruch():
                            continue  # abgebrochen während der Anmeldung: nichts gelesen, kein Fehler für die ungelesenen Wochen
                        meldung = str(fehler) if isinstance(fehler, MensaMaxFehler) else NICHT_ERREICHBAR
                        for w in wochen:
                            wochen_ergebnis[w] = meldung
                        continue
                    for woche_nr, w in enumerate(wochen, 1):
                        if abbruch and abbruch():
                            break
                        if fortschritt:
                            fortschritt(kind_nr, len(konten), woche_nr, len(wochen))
                        try:
                            wochen_ergebnis[w] = sitzung.woche_lesen(w)
                        except (MensaMaxFehler, BrowserFehler) as fehler:
                            wochen_ergebnis[w] = str(fehler) if isinstance(fehler, MensaMaxFehler) else NICHT_ERREICHBAR
                        else:
                            if nach_woche and wochen_ergebnis[w].get("aktionen_sichtbar") is not False:
                                nach_woche(konto.kind, w, wochen_ergebnis[w])
                    _ohne_aktionen_melden(wochen_ergebnis, sitzung, abbruch, aktionen_suchen)
                finally:
                    _schliessen(kontext)
        finally:
            _schliessen(browser)
    if aktionen_suchen:
        _ungelesene_kinder_offen(konten, ergebnis)
    return ergebnis


def _ungelesene_kinder_offen(konten, ergebnis: dict[str, dict]) -> None:
    """Ist von einem Kind keine Woche lesbar (abgebrochen, keine Verbindung, Anmeldung gescheitert), belegen die Knöpfe der anderen Kinder nicht, dass
    eine Pause wegen fehlender Aktionen enden darf. Ob eine Anmeldung am Kennwort oder an der Verbindung scheitert, ist nicht zu unterscheiden, deshalb
    bleibt es auch dann offen. Nur ein Kind ganz ohne hinterlegtes Kennwort zählt nicht: Es kann nie gelesen werden."""
    je_kind = [list(ergebnis.get(k.kind, {}).get("wochen", {}).values()) for k in konten]
    if any(not any(isinstance(w, dict) for w in werte) and (not werte or any(w != KENNWORT_FEHLT for w in werte)) for werte in je_kind):
        for wert in (w for werte in je_kind for w in werte if isinstance(w, dict)):
            wert["aktionen_offen"] = True


def buchen(konten, geheim, auftraege: dict[str, dict[date, dict[date, int | None]]], aktion: str, vor_senden, kanal: str | None = "msedge",
           start_url: str = START_URL, portal=Portal, klick_sperre=None, menue: str | dict[str, str] = MENUE, trotz_frist: frozenset = frozenset(),
           menue_je_tag: dict[str, dict[date, str]] | None = None, preis_offen: bool = False, nach_woche=None) -> dict:
    """Bucht je Kind die Tage der Aufträge (Kind -> Wochenmontag -> Tag -> bestätigter Preis).

    Ergebnis je Kind: {"wochen": {Montag: Ergebnis von Portal.buchen_woche | Fehlertext}}. Ein Fehlertext heißt: In dieser Woche
    wurde nichts gesendet. Ein Fehler nach dem Senden steckt dagegen im Ergebnis der Woche (Tage "unklar").
    vor_senden(kind, tag) speichert den Zustand "gesendet" unmittelbar vor jedem Klick (mit preis_offen: vor_senden(kind, tag, preis_cent)
    mit dem Preis, den MensaMax vor dem Klick zeigt); klick_sperre siehe Portal.buchen_woche.
    menue_je_tag: Kind -> Tag -> Menü dieses Tages (siehe Portal.buchen_woche, menues); ohne Eintrag gilt das Menü des Kindes.
    preis_offen: siehe Portal.buchen_woche (ein Durchgang mit ungelesenen Tagen nimmt jeden Preis an und meldet ihn danach).
    nach_woche(kind, montag, ergebnis) wird gerufen, sobald Portal.buchen_woche mit einer Woche fertig ist (gesendet und nachgelesen).
    """
    from playwright.sync_api import Error as BrowserFehler, sync_playwright

    ergebnis: dict[str, dict] = {}
    with sync_playwright() as treiber:
        browser = treiber.chromium.launch(channel=kanal or None, headless=True)
        try:
            gestoppt: str | None = None  # eine unbekannte Bestätigungsfrage (oder offene Rückfrage) stoppt den ganzen Lauf, auch für die übrigen Kinder
            seitenstopp = None  # Meldung nach einer erkannten Seitenänderung: stoppt ebenso den ganzen Lauf
            for konto in konten:
                wochen = auftraege.get(konto.kind)
                if not wochen:
                    continue
                je_woche: dict[date, dict | str] = {}
                ergebnis[konto.kind] = {"wochen": je_woche}
                if seitenstopp:
                    for w in wochen:
                        je_woche[w] = seitenstopp
                    continue
                if gestoppt:
                    for w in wochen:
                        je_woche[w] = gestoppt
                    continue
                try:
                    kennwort = geheim.lesen(konto.geheimnis)
                except GeheimFehler as fehler:
                    for w in wochen:
                        je_woche[w] = str(fehler)
                    continue
                if not kennwort:
                    for w in wochen:
                        je_woche[w] = KENNWORT_FEHLT
                    continue
                kontext = browser.new_context(locale="de-DE", timezone_id="Europe/Berlin")
                try:
                    try:
                        sitzung = portal(kontext.new_page(), konto, kennwort, start_url, menue_von(menue, konto.kind))
                    except (MensaMaxFehler, BrowserFehler) as fehler:
                        meldung = str(fehler) if isinstance(fehler, MensaMaxFehler) else NICHT_ERREICHBAR
                        if isinstance(fehler, SeitenFehler):
                            seitenstopp = meldung
                        for w in wochen:
                            je_woche[w] = f"{meldung} Nichts gesendet."
                        continue
                    for w in sorted(wochen):
                        if seitenstopp:
                            je_woche[w] = seitenstopp
                            continue
                        if sitzung.unbekannte_frage:
                            je_woche[w] = _stopp_text(sitzung)
                            continue
                        try:
                            wahl = {t: m for t, m in (menue_je_tag or {}).get(konto.kind, {}).items() if t in wochen[w]}
                            je_woche[w] = sitzung.buchen_woche(w, wochen[w], aktion, lambda tag, *preis, kind=konto.kind: vor_senden(kind, tag, *preis),
                                                               klick_sperre, **({"trotz_frist": frozenset(trotz_frist)} if trotz_frist else {}),
                                                               **({"menues": wahl} if wahl else {}),
                                                               **({"preis_offen": True} if preis_offen else {}))
                            if isinstance(je_woche[w], dict) and seitencheck.ist_seitenfehler(je_woche[w].get("woche")):
                                seitenstopp = je_woche[w]["woche"]  # nach den Klicks erkannt: auch übrige Wochen und Kinder stoppen
                        except MensaMaxFehler as fehler:
                            je_woche[w] = f"{fehler} Nichts gesendet."
                            if isinstance(fehler, SeitenFehler):
                                seitenstopp = je_woche[w]  # geänderte Seite: auch die übrigen Wochen und Kinder nicht mehr anfassen
                        except BrowserFehler:
                            je_woche[w] = f"{NICHT_ERREICHBAR} Nichts gesendet."
                        else:
                            if nach_woche:
                                nach_woche(konto.kind, w, je_woche[w])
                    gestoppt = _stopp_text(sitzung) if sitzung.unbekannte_frage else None
                finally:
                    _schliessen(kontext)
        finally:
            _schliessen(browser)
    return ergebnis
