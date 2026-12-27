# Herkunft: homebase homebase/buchen.py @ 1a04807a7652f0ef2d266e8027fb470547269560
# Angepasst für LunchLoop: Importe (eigene Module statt homebase-Pakete), Parameter anbieter (Adresse und Menü als Einstellung), Texte; Menü je Tag: ausfuehren gibt das Menü der Zeile (senden["menue"]) als menue_je_tag an mensamax.buchen weiter; klaeren prüft das gesendete Menü und wertet eine Abbestellung auch ohne Standardmenü am Tag nur als bestätigt, wenn der Status dieses Menüs eindeutig „nicht bestellt“ gelesen wurde, sonst bleibt sie offen (an homebase zurückmelden). offene_wochen: bis zwölf statt acht Wochen voraus (in homebase PR #55 übernommen). klaeren schließt Einträge vergangener Wochen ohne Nachweis als „nicht gebucht“ (MensaMax zeigt sie nicht mehr; nur LunchLoop, homebase übernimmt es mit dem gemeinsamen Kern). fortschritt ohne Sonderfall für fehlenden Speicher (LunchLoop hat immer einen).
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/buchen.py); App-Name in Texten aus app.angaben().
# Kern 1.1.0: ausfuehren/_block mit durchgang (Preis aus MensaMax, preis_hinweis, spätere Teile bei gesendetem, unbestätigtem Tag oder geänderter Seite gestoppt);
# vor_senden speichert den angenommenen Preis und den Preishinweis zusammen mit „gesendet“ (buchung_senden); ergebnis_erneuern nennt den
# Hinweis eines bestätigten Tages als grund, auch nach klaeren().
"""Bestellen und Abbestellen bei MensaMax. Ablauf: KONZEPT.md, Abschnitt 4 („Ablauf einer Bestellung“).

Jede Aktion hat eine feste Kennung und je Kind und Tag einen Eintrag im Aktionsprotokoll (speicher.buchungen):
geplant -> gesendet -> bestaetigt | nicht_gebucht | unklar. "gesendet" wird gespeichert, bevor der Klick ausgelöst wird. Was
nach einem Abbruch offen bleibt, wird nur nachgelesen, nie blind wiederholt. Erfolg zählt nur, wenn MensaMax den Zielzustand
beim erneuten Lesen zeigt.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta

from . import mensamax, regeln, seitencheck
from . import vorschau as vorschau_modul
from .app import angaben

BLOCKGROESSE = 40  # je Browserlauf: Der Browser braucht je Woche einige Sekunden und je Tag einen Klick samt Prüfung.


class BuchungAbgelehnt(Exception):
    """Der Auftrag wurde nicht angenommen; es wurde nichts geplant oder gesendet."""


def konto_stand(konten: dict[str, str], kinder: list[str]) -> str:
    """Kennzeichen der MensaMax-Zuordnung der betroffenen Kinder. Die Vorschau trägt es; beim Senden muss es unverändert sein,
    sonst gälte eine Vorschau für ein anderes Konto."""
    inhalt = json.dumps(sorted((k, konten.get(k)) for k in set(kinder)), ensure_ascii=False)
    return hashlib.sha256(inhalt.encode("utf-8")).hexdigest()[:24]


def _zeile(daten: dict, b: dict) -> dict:
    name = next((k["name"] for k in daten["kinder"] if k["id"] == b["kind"]), b["kind"])
    return {"kind": b["kind"], "name": name, "datum": b["datum"], "titel": vorschau_modul.datum_lang(date.fromisoformat(b["datum"]))}


def ergebnis_erneuern(speicher, daten: dict, anfrage_id: str, grundlage: dict | None, jetzt: datetime) -> dict:
    """Ergebnis eines Auftrags aus dem Aktionsprotokoll (Zustand je Tag) und dem, was schon vor dem Senden feststand
    (Zähler und nicht gesendete Tage der gespeicherten Grundlage). Speichert und gibt es zurück."""
    basis = grundlage or {"simulation": False, "gebucht": [], "nicht_gebucht": [], "unklar": [], "summe_cent": 0,
                          "schon_bestellt": 0, "ohne_essen": 0}
    zeilen = speicher.buchungen(anfrage_id)
    eigene = {(b["kind"], b["datum"]) for b in zeilen}  # ihr Zustand kommt aus dem Aktionsprotokoll, nicht aus der Grundlage
    ergebnis = {**basis, "simulation": False, "gebucht": [], "unklar": [], "summe_cent": 0,
                "nicht_gebucht": [z for z in basis.get("nicht_gebucht", []) if (z["kind"], z["datum"]) not in eigene]}
    ergebnis.setdefault("aktion", zeilen[0]["aktion"] if zeilen else "bestellen")
    for b in zeilen:
        eintrag = _zeile(daten, b)
        if b["zustand"] == "bestaetigt":  # ein Grund ist hier ein Hinweis: abweichender oder unbekannter Preis im Durchgang (vor dem Klick gespeichert)
            hinweis = b["grund"] or b.get("preis_hinweis")
            ergebnis["gebucht"].append({**eintrag, "preis_cent": b["preis_cent"], **({"grund": hinweis} if hinweis else {})})
            ergebnis["summe_cent"] += b["preis_cent"] or 0
        elif b["zustand"] == "nicht_gebucht":
            ergebnis["nicht_gebucht"].append({**eintrag, "grund": b["grund"] or "Nicht gebucht."})
        else:  # geplant (läuft), gesendet, unklar: nie als gebucht
            ergebnis["unklar"].append({**eintrag, "grund": b["grund"] or "Noch nicht von MensaMax bestätigt – bitte in MensaMax prüfen."})
    ergebnis["ohne_preis"] = sum(1 for g in ergebnis["gebucht"] if g["preis_cent"] is None)
    speicher.bestellanfrage_ersetzen(anfrage_id, ergebnis, jetzt)
    return ergebnis


def planen(speicher, anfrage_id: str, aktion: str, vorschau: dict, nur: frozenset, jetzt: datetime,
           konten: dict[str, str] | None = None) -> tuple[dict, list[dict]]:
    """Legt für alle zu sendenden Tage der bestätigten Vorschau Einträge "geplant" an (alles oder nichts).
    Zurück: (Ergebnisgrundlage, zu sendende Tage). Wirft BuchungAbgelehnt, wenn ein Tag schon eine offene Aktion hat."""
    ergebnis, senden = vorschau_modul.bestell_ergebnis_start(vorschau, aktion, nur)
    ergebnis["simulation"] = False
    if senden:
        grund = speicher.buchung_planen(anfrage_id, aktion, [(z["kind"], z["datum"], z["preis_cent"], z.get("menue")) for z in senden], jetzt,
                                        speicher.mensamax_kennzeichen() if konten is None else konten)
        if grund:
            raise BuchungAbgelehnt(grund)
    else:
        ergebnis["ohne_preis"] = 0
        speicher.bestellanfrage_speichern(anfrage_id, ergebnis, jetzt)
    return ergebnis, senden


def frist_grund(einst, aktion: str, tag: date, jetzt: datetime) -> str | None:
    """Grund, warum ein Tag jetzt nicht mehr gesendet werden darf (Frist aus dem Profil abgelaufen, Tag vorbei), sonst None."""
    if regeln.tag_vergangen(tag, jetzt):
        return "Der Tag liegt inzwischen in der Vergangenheit – nichts gesendet."
    tage, bis = (einst.bestellen_tage_vorher, einst.bestellen_bis) if aktion == "bestellen" else (einst.abbestellen_tage_vorher, einst.abbestellen_bis)
    grenze = regeln.frist(tag, tage, bis)
    if grenze is not None and regeln.frist_abgelaufen(jetzt, grenze):
        return f"Die {'Bestellfrist' if aktion == 'bestellen' else 'Abbestellfrist'} ist inzwischen abgelaufen – nichts gesendet."
    return None


def fortschritt(speicher, anfrage_id: str) -> dict:
    """Nur lesen. Eine noch nicht eingetroffene Kennung darf hier nie verworfen werden. Ohne Speicher (homebase ohne Datenordner) gibt
    es keine Aufträge."""
    zeilen = speicher.buchungen(anfrage_id) if speicher is not None else []
    return {"bearbeitet": sum(b["zustand"] != "geplant" for b in zeilen), "gesamt": len(zeilen),
            "abgeschlossen": sum(b["zustand"] not in ("geplant", "gesendet") for b in zeilen)}


def ausfuehren(speicher, geheim, anfrage_id: str, aktion: str, ergebnis: dict, senden: list[dict], jetzt_fn,
               kanal: str | None, buchen_fn=mensamax.buchen, frist_fn=None, sperre=None, anbieter: dict | None = None,
               trotz_frist: frozenset = frozenset(), durchgang: bool = False) -> dict:
    """Ein Auftrag, eine Kennung. Jeder Browserlauf speichert seine Ergebnisse vor dem nächsten.

    durchgang (nur Bestellen, Entscheidung des Nutzers vom 21.12.2026): „Alles bestellen, was geht“ in einem Durchgang je Woche
    (lesen, gleich klicken, nachlesen). Jeder Preis, den MensaMax vor dem Klick zeigt, wird angenommen; ein abweichender oder
    unbekannter Preis steht danach als Hinweis am bestätigten Tag (preis_hinweis). Ein Tag, den MensaMax nicht anbietet oder schon
    bestellt zeigt, hält die übrigen Teile nicht auf; nur ein unklarer Ausgang (gesendet, aber nicht bestätigt) stoppt sie."""
    sortiert = sorted(senden, key=lambda z: z["datum"]) if len(senden) > BLOCKGROESSE else senden
    stand = ergebnis
    seitenstopp: list[str] = []  # geänderte Seite in einem Teil: auch alle späteren Teile dieses Auftrags stoppen (Review PR #39)
    for start in range(0, len(sortiert), BLOCKGROESSE):
        block = sortiert[start:start + BLOCKGROESSE]
        stand = _block(speicher, geheim, anfrage_id, aktion, stand, block, jetzt_fn, kanal,
                       buchen_fn, frist_fn, sperre, anbieter, trotz_frist, durchgang, seitenstopp)
        ende = start + len(block)
        if ende == len(sortiert):
            return stand
        if seitenstopp or (_block_unklar(speicher, anfrage_id, block) if durchgang else len(stand["gebucht"]) != ende):
            # Auch bei unklarem Ausgang keine weiteren Klicks. Alle späteren Tage explizit abschließen. Eine geänderte Seite stoppt
            # dauerhaft, auch wenn in diesem Teil nichts gesendet wurde: Ein späteres Lesen derselben Seite darf die Pause nicht aufheben
            # und so im selben Auftrag wieder Klicks erlauben.
            grund = (f"Nicht gesendet, weil MensaMax in einem vorherigen Teil eine geänderte Seite zeigte. {seitenstopp[0]}" if seitenstopp
                     else "Nicht gesendet, weil der vorherige Teil nicht vollständig bestätigt wurde.")
            rest = sortiert[ende:]
            try:
                with speicher.eine_transaktion():
                    for z in rest:
                        speicher.buchung_setzen(anfrage_id, z["kind"], z["datum"], "nicht_gebucht", grund,
                                                jetzt_fn(), nur_aus=("geplant",))
                    return ergebnis_erneuern(speicher, speicher.daten(), anfrage_id, ergebnis, jetzt_fn())
            except Exception:  # Auch bei vollem Datenträger den bekannten Teil und alle ungesendeten Tage melden.
                offen = {(z["kind"], z["datum"]) for z in rest}
                return {**stand, "unklar": [z for z in stand["unklar"] if (z["kind"], z["datum"]) not in offen],
                        "nicht_gebucht": stand["nicht_gebucht"] + [{**z, "grund": grund} for z in rest]}
    return ergebnis


def ohne_bestaetigung(b: dict) -> bool:
    """Gesendet, aber von MensaMax nicht bestätigt, oder noch offen: Danach wird ohne Rückfrage nichts weiter gesendet."""
    return b["zustand"] != "bestaetigt" and (b["zustand"] != "nicht_gebucht" or bool(b["gesendet"]) or bool(b["manuell"]))


def _block_unklar(speicher, anfrage_id: str, block: list[dict]) -> bool:
    """Im Durchgang: Wurde in diesem Teil ein Tag gesendet, den MensaMax danach nicht bestätigt (unklar, keine Änderung, unbekannte
    Frage, Fristmeldung), oder ist ein Zustand nicht lesbar? Dann keine weiteren Klicks. Ungesendete Tage (schon bestellt, kein Angebot,
    Frist, geänderte Seite vor dem Klick) halten die übrigen Teile nicht auf; jeder Teil prüft Seite, Pause und Frist vor jedem Klick neu."""
    try:
        enthalten = {(z["kind"], z["datum"]) for z in block}
        return any(ohne_bestaetigung(b)
                   for b in speicher.buchungen(anfrage_id) if (b["kind"], b["datum"]) in enthalten)
    except Exception:  # noqa: BLE001 - ohne lesbares Protokoll nie weiter senden
        return True


def preis_hinweis(vorschau_cent: int | None, gelesen_cent: int | None) -> str | None:
    """Hinweis am bestätigten Tag eines Durchgangs: Preis unbekannt oder anders als in der Vorschau. Ein ungelesener Tag hatte keinen
    Preis in der Vorschau; sein gelesener Preis ist kein Hinweis, nur der Preis des Ergebnisses."""
    if gelesen_cent is None:
        return "Bestellt, der Preis war in MensaMax nicht erkennbar – bitte dort prüfen."
    if vorschau_cent is not None and gelesen_cent != vorschau_cent:
        return f"Bestellt zu {_euro(gelesen_cent)} statt {_euro(vorschau_cent)} laut Vorschau."
    return None


def _euro(cent: int) -> str:
    return f"{cent / 100:.2f} €".replace(".", ",")


def _block(speicher, geheim, anfrage_id: str, aktion: str, ergebnis: dict, senden: list[dict], jetzt_fn,
               kanal: str | None, buchen_fn=mensamax.buchen, frist_fn=None, sperre=None, anbieter: dict | None = None,
               trotz_frist: frozenset = frozenset(), durchgang: bool = False, seitenstopp: list | None = None) -> dict:
    """Sendet die geplanten Tage, liest nach und speichert Zustand, Ergebnis und gelesenen Stand. Es gibt immer ein
    Ergebnis, auch nach Fehlern: gesendet ohne Lesen heißt "unklar", nie "gebucht". anbieter: start_url und menue."""
    from . import abruf as abruf_modul  # spät: abruf importiert den Lesedienst

    jetzt = jetzt_fn()
    grundlage = {**ergebnis, "gebucht": [], "unklar": []}
    konten, kennzeichen = speicher.mensamax_stand()
    konten = {k.kind: k for k in konten}
    geplant_konto = {(b["kind"], b["datum"]): b["konto"] for b in speicher.buchungen(anfrage_id)}
    auftraege: dict[str, dict[date, dict[date, int | None]]] = {}
    menues: dict[str, dict[date, str]] = {}  # Kind -> Tag -> Menü dieses Tages (nur, wo die Vorschau eines nennt)
    for z in senden:
        tag = date.fromisoformat(z["datum"])
        if z["kind"] not in konten:
            speicher.buchung_setzen(anfrage_id, z["kind"], z["datum"], "nicht_gebucht",
                                    "Für dieses Kind ist kein MensaMax-Konto zugeordnet – nichts gesendet.", jetzt_fn())
            continue
        if geplant_konto.get((z["kind"], z["datum"])) != kennzeichen.get(z["kind"]):
            speicher.buchung_setzen(anfrage_id, z["kind"], z["datum"], "nicht_gebucht",
                                    "Das MensaMax-Konto des Kindes wurde nach der Vorschau geändert – nichts gesendet.", jetzt_fn())
            continue
        auftraege.setdefault(z["kind"], {}).setdefault(mensamax.montag(tag), {})[tag] = z["preis_cent"]
        if z.get("menue"):
            menues.setdefault(z["kind"], {})[tag] = z["menue"]

    def vor_senden(kind: str, tag: date, *gelesen: int | None) -> None:
        # Mit sperre hält der Browserlauf sie über Prüfung, Übergang zu „gesendet“ und Klick (klick_sperre): Eine vorher bestätigte
        # Änderung (z. B. Automatik ausgeschaltet) rutscht nie dazwischen durch.
        # Die Zuordnung kann sich während des Browserlaufs ändern (z. B. in einem anderen Tab): Dann nie auf das neue Konto senden.
        if speicher.mensamax_kennzeichen().get(kind) != geplant_konto.get((kind, tag.isoformat())):
            raise mensamax.NichtSenden("Das MensaMax-Konto des Kindes wurde nach der Vorschau geändert – nichts gesendet.")
        grund = frist_fn(kind, tag) if frist_fn else None  # Aufträge dauern: Die Frist gilt im Augenblick des Sendens
        if grund:
            raise mensamax.NichtSenden(grund)
        if gelesen:  # Durchgang: Den angenommenen Preis und den Hinweis vor dem Klick speichern, nicht erst nach dem Nachlesen.
            # Fällt danach der Browser aus oder endet die App, bestätigt klaeren() den Tag mit genau diesem Preis und Hinweis.
            vorschau = auftraege[kind][mensamax.montag(tag)][tag]
            speicher.buchung_senden(anfrage_id, kind, tag.isoformat(), jetzt_fn(), preis_cent=gelesen[0],
                                    preis_hinweis=preis_hinweis(vorschau, gelesen[0]))
        else:
            speicher.buchung_senden(anfrage_id, kind, tag.isoformat(), jetzt_fn())

    def zeile_setzen(b: dict, neu: tuple[str, str | None, bool]) -> None:
        speicher.buchung_setzen(anfrage_id, b["kind"], b["datum"], neu[0], neu[1], jetzt_fn(), nur_aus=("geplant", "gesendet"), manuell=neu[2])

    def protokollieren(b: dict, neu: tuple[str, str | None, bool]) -> None:
        speicher.protokollieren("mensamax-buchen", f"{b['kind']} {b['datum']} {b['aktion']}", neu[0] == "bestaetigt",
                                f"{neu[0]}: {neu[1]}" if neu[1] else neu[0], jetzt_fn())

    gesichert: set[tuple[str, date]] = set()  # (Kind, Montag) der Wochen, die woche_sichern gespeichert hat
    # Ihre Tage kommen erst am Ende ins Protokoll, wie immer nach dem gelesenen Stand: An dieser Reihenfolge unterscheidet homebase eine
    # Bestellung von einem Abruf (letzter_mensamax_abruf).
    vorab: list[tuple[dict, tuple[str, str | None, bool]]] = []

    ungesichert: dict[str, dict[date, dict]] = {}  # Kind -> Montag -> nachgelesene Woche, die noch nicht gesichert ist

    def woche_sichern(kind: str, montag: date, wert: dict) -> None:
        """Zwischenstand (Kern 1.20.0): Eine gesendete und nachgelesene Woche gilt sofort, während die übrigen noch laufen. Ausgang, gelesener Stand,
        Guthaben und Ergebnis gehören in eine Transaktion: Ein bestätigter Tag zählt genau dann nicht mehr zu den vorgemerkten Kosten, wenn das
        Guthaben ihn schon enthält. Eine bestellte Woche ohne lesbares Guthaben wartet deshalb auf das nächste Guthaben des Kindes (es enthält sie
        dann) oder auf das Ende, eine geänderte oder nicht lesbare Seite immer auf das Ende, weil dort auch die Pause gesetzt wird."""
        woche = wert.get("woche")
        if not isinstance(woche, dict):
            return
        offen = ungesichert.setdefault(kind, {})
        offen[montag] = wert
        if aktion == "bestellen" and woche["guthaben_cent"] is None:
            return
        geschlossen = []
        try:
            with speicher.eine_transaktion():
                for m, w in offen.items():
                    if not speicher.essen_speichern(kind, w["woche"]["tage"], woche["guthaben_cent"] if m == montag else None, jetzt_fn(), kennzeichen.get(kind, "")):
                        return  # Konto inzwischen geändert: das Ende entscheidet wie bisher
                fertig = {tag.isoformat(): r for w in offen.values() for tag, r in w["tage"].items()}
                for b in speicher.buchungen(anfrage_id):
                    r = fertig.get(b["datum"]) if b["kind"] == kind else None
                    if r is not None and b["zustand"] in ("geplant", "gesendet"):
                        geschlossen.append((b, (r["ergebnis"], r["grund"], bool(r.get("manuell")))))
                        zeile_setzen(*geschlossen[-1])
                # Auch das Ergebnis: Endet die App jetzt, darf es nie hinter den schon geschlossenen Zeilen zurückbleiben.
                ergebnis_erneuern(speicher, speicher.daten(), anfrage_id, grundlage, jetzt_fn())
        except Exception:  # noqa: BLE001 - nichts davon ist gespeichert; die nächste Woche oder das Ende holt es nach
            return
        gesichert.update((kind, m) for m in offen)
        offen.clear()
        vorab.extend(geschlossen)

    ergebnisse: dict = {}
    fehler_text = None
    if auftraege:
        try:
            zusatz = {"klick_sperre": sperre} if sperre is not None else {}
            zusatz.update(anbieter or {})  # start_url und menue aus den Einstellungen (einstellungen.Anbieter)
            if menues:  # Menü je Tag (nur wenn gewählt; sonst gilt das Menü des Kindes)
                zusatz["menue_je_tag"] = menues
            if trotz_frist and aktion == "abbestellen":  # nur für diese Tage darf das Portal die Fristmeldung mit „Ja“ bestätigen
                zusatz["trotz_frist"] = frozenset(trotz_frist)
            zusatz["nach_woche"] = woche_sichern
            if durchgang and aktion == "bestellen":  # jeder Preis vor dem Klick gilt; er kommt mit dem Ergebnis zurück
                zusatz["preis_offen"] = True
            ergebnisse = buchen_fn([konten[k] for k in auftraege], geheim, auftraege, aktion, vor_senden, kanal, **zusatz)
        except ImportError:
            fehler_text = f"Playwright fehlt. {abruf_modul.INSTALLIEREN}"
        except Exception as fehler:  # noqa: BLE001 - Details nur als Art des Fehlers, nie Kontodaten
            fehler_text = f"Der Browser für MensaMax ist ausgefallen ({type(fehler).__name__})."
        if fehler_text:  # schon nachgelesen, nur noch nicht gesichert: Das bleibt trotz des Ausfalls das Ergebnis dieser Wochen
            ergebnisse = {kind: {"wochen": dict(wochen)} for kind, wochen in ungesichert.items()}

    # Endgültige Zustände zuerst nur berechnen; gespeichert wird alles zusammen mit dem gelesenen Stand in einer Transaktion.
    endgueltig: dict[tuple[str, str], tuple[str, str | None, bool]] = {}  # (Kind, Datum) -> (Zustand, Grund, manuell) aus dem Browserlauf
    nicht_gesendet: dict[tuple[str, str], str] = {}  # (Kind, Datum) -> Grund, falls die Aktion noch "geplant" ist
    gelesen: dict[str, dict] = {}
    for kind, wochen in auftraege.items():
        je_woche = ergebnisse.get(kind, {}).get("wochen", {})
        for montag, tage in wochen.items():
            wert = je_woche.get(montag)
            for tag in tage:
                if isinstance(wert, dict) and tag in wert.get("tage", {}):
                    r = wert["tage"][tag]
                    endgueltig[(kind, tag.isoformat())] = (r["ergebnis"], r["grund"], bool(r.get("manuell")))
                elif isinstance(wert, str):  # Fehlertext: in dieser Woche wurde nichts gesendet
                    nicht_gesendet[(kind, tag.isoformat())] = wert
            text = wert["woche"] if isinstance(wert, dict) else wert
            if seitenstopp is not None and not seitenstopp and seitencheck.ist_seitenfehler(text):
                seitenstopp.append(text)
            if isinstance(wert, dict):
                gelesen.setdefault(kind, {})[montag] = wert["woche"]
            elif isinstance(wert, str):  # das Lesen wurde versucht und ist gescheitert: Stand unbekannt, nie der alte Stand
                gelesen.setdefault(kind, {})[montag] = wert
    if fehler_text:
        for kind, wochen in auftraege.items():
            for montag in wochen:
                if (kind, montag) not in gesichert:  # sonst ersetzte der Ausfall den schon bestätigten Stand durch „unbekannt“
                    gelesen.setdefault(kind, {}).setdefault(montag, fehler_text)
    # Folgeblöcke bleiben geplant, frühere Ergebnisse bleiben unverändert.
    enthalten = {(z["kind"], z["datum"]) for z in senden}
    zeilen = [b for b in speicher.buchungen(anfrage_id) if (b["kind"], b["datum"]) in enthalten]

    def zustand_von(b: dict) -> tuple[str, str | None, bool] | None:
        """Neuer Zustand einer offenen Zeile. Nie "bestätigt" ohne Lesen; gesendet ohne Ergebnis heißt "unklar"."""
        schluessel = (b["kind"], b["datum"])
        if b["zustand"] == "geplant":  # nie gesendet: mit dem Grund des Portals (Preis, Zustand, Seite) oder des Fehlers
            if schluessel in endgueltig:
                return endgueltig[schluessel]
            return "nicht_gebucht", nicht_gesendet.get(schluessel) or (f"{fehler_text} Nichts gesendet." if fehler_text else "Nicht gesendet."), False
        if b["zustand"] == "gesendet":
            return endgueltig.get(schluessel) or (
                "unklar", "Die Verbindung zu MensaMax ist nach dem Senden abgebrochen – bitte in MensaMax prüfen. "
                          f"{angaben().name} liest beim nächsten Abruf nach.", False)
        return None

    def abschliessen() -> dict:
        # Den gelesenen Stand wie einen Abruf speichern; Wochen ohne Lesen bleiben unverändert.
        if gelesen:
            wochen = sorted({m for w in gelesen.values() for m in w})
            abruf_modul.mensamax_speichern(speicher, [konten[k] for k in gelesen], {kind: {"wochen": w} for kind, w in gelesen.items()},
                                           wochen, jetzt_fn(), kennzeichen, abgebrochen=True)
        for b, neu in vorab:
            protokollieren(b, neu)
        for b in zeilen:
            neu = zustand_von(b)
            if neu is not None:
                zeile_setzen(b, neu)
                protokollieren(b, neu)
        return ergebnis_erneuern(speicher, speicher.daten(), anfrage_id, grundlage, jetzt_fn())

    try:
        with speicher.eine_transaktion():  # Zustände, Ergebnis und gelesener Stand gemeinsam oder gar nicht
            return abschliessen()
    except Exception:  # noqa: BLE001 - Speichern gescheitert: Die gesendeten Einträge bleiben offen, der Tag "Stand unbekannt"
        text = f"Das Ergebnis konnte nicht gespeichert werden – bitte in MensaMax prüfen. {angaben().name} liest beim nächsten Abruf nach."
        for b in zeilen:
            try:
                if b["zustand"] == "gesendet":
                    speicher.buchung_setzen(anfrage_id, b["kind"], b["datum"], "unklar", text, jetzt_fn(), nur_aus=("gesendet",))
                elif b["zustand"] == "geplant":
                    speicher.buchung_setzen(anfrage_id, b["kind"], b["datum"], "nicht_gebucht", "Nicht gesendet.", jetzt_fn(), nur_aus=("geplant",))
            except Exception:  # noqa: BLE001 - beim nächsten Start klärt klaeren() den Rest
                pass
        try:
            return ergebnis_erneuern(speicher, speicher.daten(), anfrage_id, grundlage, jetzt_fn())
        except Exception:  # noqa: BLE001 - Antwort aus dem Speicher, wenn auch die Datenbank nicht antwortet
            # Der letzte gesicherte Stand enthält die Bestätigungen und Kosten der vorigen Teile.
            # Seine Platzhalter für die noch geplanten Tage durch den Ausgang dieses Teils ersetzen.
            # Wochen, die schon während des Laufs gesichert wurden (woche_sichern), behalten ihren Ausgang.
            je_tag = {(b["kind"], b["datum"]): b for b in zeilen}
            gebucht, unklar, nicht_gebucht = list(ergebnis["gebucht"]), [], list(ergebnis["nicht_gebucht"])
            for z in senden:
                b = je_tag.get((z["kind"], z["datum"]), {})
                if b.get("zustand") == "bestaetigt":
                    hinweis = b["grund"] or b.get("preis_hinweis")
                    gebucht.append({**z, "preis_cent": b["preis_cent"], **({"grund": hinweis} if hinweis else {})})
                elif b.get("zustand") in ("gesendet", "unklar"):
                    unklar.append({**z, "grund": b["grund"] or text})
                else:
                    nicht_gebucht.append({**z, "grund": b.get("grund") or "Nicht gesendet."})
            return {**ergebnis, "gebucht": gebucht, "unklar": unklar, "nicht_gebucht": nicht_gebucht,
                    "summe_cent": sum(z["preis_cent"] or 0 for z in gebucht), "ohne_preis": sum(z["preis_cent"] is None for z in gebucht)}


def _anderes_menue(eintrag: dict, buchung: dict, standard: str | None) -> str | None:
    """Das bestellte Menü laut Nachlesen, wenn es nicht das gesendete ist (gesendet: Menü der Bestellung, sonst das Standardmenü des
    Kindes); None, wenn es stimmt oder der gelesene Stand kein Menü nennt (Stand aus einer früheren Version)."""
    gelesen, erwartet = eintrag.get("bestellt_menue"), buchung.get("menue") or standard
    return gelesen if gelesen and erwartet and gelesen != erwartet else None


def _abbestellung_menue_stand(eintrag: dict, buchung: dict) -> str | None:
    """Nur für eine Abbestellung eines gespeicherten Menüs: der eindeutig gelesene Bestellstatus genau dieses Menüs nach dem Nachlesen
    ("bestellt" / "nicht_bestellt"); None, wenn er unbekannt ist (unbekannte Markierung, Stand aus einer früheren Version, oder das
    Menü fehlt und der Tag hat auch kein Standardmenü, das den Tag belegt). "nicht_zutreffend" ohne gespeichertes Menü."""
    menue = buchung.get("menue")
    if buchung["aktion"] != "abbestellen" or not menue:
        return "nicht_zutreffend"
    angebot = next((a for a in eintrag.get("angebote") or [] if a.get("menue") == menue), None)
    if angebot is None:  # Zelle fehlt: bestellt sein kann sie nicht; den Tag belegt dann das Standardmenü, sonst fehlt der Beleg
        return "nicht_zutreffend" if eintrag["status"] == regeln.NICHT_BESTELLT else None
    if eintrag.get("bestellt_menue") == menue:
        return regeln.BESTELLT
    return angebot.get("stand")


def klaeren(speicher, daten: dict | None, laufend_fn, jetzt: datetime) -> int:
    """Klärt offene Einträge aus gespeicherten Abrufen (E5; laufend_fn liefert die Kennungen der gerade laufenden Aufträge): Ein erfolgreicher Abruf nach dem Senden zeigt, ob MensaMax den
    Zielzustand hat (bestaetigt) oder nicht (nicht_gebucht). Ohne neuen, lesbaren Abruf bleibt es offen. Nie senden.
    "geplant" ohne laufenden Auftrag wurde nie gesendet (Neustart): nicht_gebucht. Gibt die Zahl geklärter Einträge zurück."""
    geklaert, betroffen = 0, {}
    with speicher.eine_transaktion():  # Zeilen und Ergebnis gemeinsam: scheitert eines, bleibt alles offen (E5)
        if daten is None:  # Tagesstand, Quellenkennung und offene Buchungen aus demselben Datenbankstand (ein Menüwechsel kann nicht dazwischenkommen)
            daten = speicher.daten()
        kennzeichen = speicher.mensamax_kennzeichen()
        menues = speicher.anbieter_parameter()["menue"]  # Standardmenü je Kind, falls die Bestellung kein anderes Menü nannte
        offene = speicher.buchungen(nur_offen=True)
        # Die laufenden Aufträge erst NACH den Zeilen lesen: Jede Zeile gehört zu einem Auftrag, der schon vor ihrem Anlegen als
        # laufend gemeldet war. Umgekehrt könnte ein gerade begonnener Auftrag fälschlich als liegen geblieben gelten.
        laufend = laufend_fn()
        for b in offene:
            if b["anfrage_id"] in laufend:
                continue
            if b["zustand"] == "geplant":
                if speicher.buchung_setzen(b["anfrage_id"], b["kind"], b["datum"], "nicht_gebucht",
                                           f"Nicht gesendet ({angaben().name} wurde zwischendurch beendet).", jetzt, nur_aus=("geplant",)):
                    geklaert += 1
                    betroffen[b["anfrage_id"]] = True
                continue
            eintrag = regeln.essen_eintrag(daten, b["kind"], date.fromisoformat(b["datum"]))
            gesendet = datetime.fromisoformat(b["gesendet"]) if b["gesendet"] else None
            konto_gleich = b["konto"] is not None and b["konto"] == kennzeichen.get(b["kind"])
            nachweis = (konto_gleich and eintrag is not None and not eintrag.get("abruf_fehler") and gesendet is not None
                        and "status" in eintrag and eintrag["abgerufen"] > gesendet)  # lesbarer Abruf desselben Kontos NACH dem Senden
            menue_stand = _abbestellung_menue_stand(eintrag, b) if nachweis else "nicht_zutreffend"
            if nachweis and menue_stand is None:
                nachweis = False  # der Status des abbestellten Menüs ist nicht eindeutig gelesen: bleibt offen, bis ein Abruf es belegt
            if not nachweis:
                vorbei = date.fromisoformat(b["datum"]) < mensamax.montag(regeln.lokal(jetzt).date())
                if vorbei or not konto_gleich:
                    # Die Woche ist vorbei (MensaMax zeigt sie nicht mehr) oder die Zuordnung wurde geändert (Abrufe des neuen Kontos sagen
                    # nichts über diese Aktion): Der Eintrag schließt ohne Erfolgsmeldung, damit er den Tag nicht ewig sperrt.
                    grund = ("Die Woche ist vorbei und konnte nicht mehr gelesen werden – der Ausgang ist nur in MensaMax zu klären." if vorbei else
                             "Das MensaMax-Konto des Kindes wurde nach dem Senden geändert – der Ausgang ist nur in MensaMax (altes Konto) zu klären.")
                    if speicher.buchung_setzen(b["anfrage_id"], b["kind"], b["datum"], "nicht_gebucht", grund, jetzt,
                                               nur_aus=("gesendet", "unklar"), manuell=True):
                        geklaert += 1
                        betroffen[b["anfrage_id"]] = True
                continue
            ziel = regeln.BESTELLT if b["aktion"] == "bestellen" else regeln.NICHT_BESTELLT
            if b["manuell"]:
                # Weitere Tage wurden geändert: Ein späterer Abruf zeigt nur den Stand, nie den Erfolg dieser Aktion. Der Eintrag
                # schließt als "nicht gebucht" mit der Warnung (kein Erfolg wird behauptet), damit er den Tag nicht ewig sperrt.
                neu, grund = "nicht_gebucht", b["grund"]
            elif eintrag["status"] == ziel and b["aktion"] == "bestellen" and (anderes := _anderes_menue(eintrag, b, menues.get(b["kind"]))):
                neu, grund = "nicht_gebucht", f"MensaMax zeigt „{anderes}“ als bestellt, nicht das gesendete Menü – bitte dort prüfen."
            elif ((eintrag["status"] == ziel and menue_stand in ("nicht_zutreffend", regeln.NICHT_BESTELLT))
                  or (eintrag["status"] == regeln.KEIN_ANGEBOT and menue_stand == regeln.NICHT_BESTELLT)):
                neu, grund = "bestaetigt", None  # eine Abbestellung zählt nur, wenn auch das abbestellte Menü selbst als nicht bestellt gelesen wurde
            else:
                neu = "nicht_gebucht"
                grund = "Beim Nachlesen zeigt MensaMax den Zielzustand nicht – bitte dort prüfen."
            if speicher.buchung_setzen(b["anfrage_id"], b["kind"], b["datum"], neu, grund, jetzt, nur_aus=("gesendet", "unklar")):
                geklaert += 1
                betroffen[b["anfrage_id"]] = True
        for anfrage_id in betroffen:
            frueher = speicher.bestellanfrage_laden(anfrage_id)
            grundlage = {**frueher, "gebucht": [], "unklar": []} if frueher else None
            ergebnis_erneuern(speicher, daten, anfrage_id, grundlage, jetzt)
    return geklaert


def offene_wochen(speicher, heute: date) -> list[date]:
    """Montage der Wochen mit offenen Einträgen, die MensaMax noch zeigen kann (laufende Woche bis zwölf Wochen danach)."""
    erste = mensamax.montag(heute)
    letzte = erste + timedelta(weeks=12)  # wie abruf.MENSAMAX_MAX_WOCHEN_VORAUS
    wochen = {mensamax.montag(date.fromisoformat(b["datum"])) for b in speicher.buchungen(nur_offen=True)}
    return sorted(w for w in wochen if erste <= w <= letzte)
