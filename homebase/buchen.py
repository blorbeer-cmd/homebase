"""Bestellen und Abbestellen bei echtem MensaMax (vorgezogene Etappe E). Ablauf: docs/mensamax-buchen.md.

Jede Aktion hat eine feste Kennung und je Kind und Tag einen Eintrag im Aktionsprotokoll (speicher.buchungen):
geplant -> gesendet -> bestaetigt | nicht_gebucht | unklar. "gesendet" wird gespeichert, bevor der Klick ausgelöst wird. Was
nach einem Abbruch offen bleibt, wird nur nachgelesen, nie blind wiederholt. Erfolg zählt nur, wenn MensaMax den Zielzustand
beim erneuten Lesen zeigt.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta

from . import ansicht, regeln
from .quellen import mensamax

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
    return {"kind": b["kind"], "name": name, "datum": b["datum"], "titel": ansicht.datum_lang(date.fromisoformat(b["datum"]))}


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
        if b["zustand"] == "bestaetigt":
            ergebnis["gebucht"].append({**eintrag, "preis_cent": b["preis_cent"]})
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
    ergebnis, senden = ansicht.bestell_ergebnis_start(vorschau, aktion, nur)
    ergebnis["simulation"] = False
    if senden:
        grund = speicher.buchung_planen(anfrage_id, aktion, [(z["kind"], z["datum"], z["preis_cent"]) for z in senden], jetzt,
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
    """Nur lesen. Eine noch nicht eingetroffene Kennung darf hier nie verworfen werden."""
    zeilen = speicher.buchungen(anfrage_id) if speicher is not None else []
    return {"bearbeitet": sum(b["zustand"] != "geplant" for b in zeilen), "gesamt": len(zeilen)}


def ausfuehren(speicher, geheim, anfrage_id: str, aktion: str, ergebnis: dict, senden: list[dict], jetzt_fn,
               kanal: str | None, buchen_fn=mensamax.buchen, frist_fn=None, sperre=None, trotz_frist: frozenset = frozenset()) -> dict:
    """Ein Auftrag, eine Kennung. Jeder Browserlauf speichert seine Ergebnisse vor dem nächsten."""
    sortiert = sorted(senden, key=lambda z: z["datum"]) if len(senden) > BLOCKGROESSE else senden
    stand = ergebnis
    for start in range(0, len(sortiert), BLOCKGROESSE):
        block = sortiert[start:start + BLOCKGROESSE]
        stand = _block(speicher, geheim, anfrage_id, aktion, stand, block, jetzt_fn, kanal,
                       buchen_fn, frist_fn, sperre, trotz_frist)
        ende = start + len(block)
        if ende == len(sortiert):
            return stand
        if len(stand["gebucht"]) != ende:
            # Auch bei unklarem Ausgang keine weiteren Klicks. Alle späteren Tage explizit abschließen.
            grund = "Nicht gesendet, weil der vorherige Teil nicht vollständig bestätigt wurde."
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


def _block(speicher, geheim, anfrage_id: str, aktion: str, ergebnis: dict, senden: list[dict], jetzt_fn,
               kanal: str | None, buchen_fn=mensamax.buchen, frist_fn=None, sperre=None, trotz_frist: frozenset = frozenset()) -> dict:
    """Sendet die geplanten Tage, liest nach und speichert Zustand, Ergebnis und gelesenen Stand. Es gibt immer ein
    Ergebnis, auch nach Fehlern: gesendet ohne Lesen heißt "unklar", nie "gebucht"."""
    from . import abruf as abruf_modul  # spät: abruf importiert den Lesedienst

    jetzt = jetzt_fn()
    grundlage = {**ergebnis, "gebucht": [], "unklar": []}
    konten, kennzeichen = speicher.mensamax_stand()
    konten = {k.kind: k for k in konten}
    geplant_konto = {(b["kind"], b["datum"]): b["konto"] for b in speicher.buchungen(anfrage_id)}
    auftraege: dict[str, dict[date, dict[date, int | None]]] = {}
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

    def vor_senden(kind: str, tag: date) -> None:
        # Mit sperre hält der Browserlauf sie über Prüfung, Übergang zu „gesendet“ und Klick (klick_sperre): Eine vorher bestätigte
        # Änderung (z. B. Automatik ausgeschaltet) rutscht nie dazwischen durch.
        # Die Zuordnung kann sich während des Browserlaufs ändern (z. B. in einem anderen Tab): Dann nie auf das neue Konto senden.
        if speicher.mensamax_kennzeichen().get(kind) != geplant_konto.get((kind, tag.isoformat())):
            raise mensamax.NichtSenden("Das MensaMax-Konto des Kindes wurde nach der Vorschau geändert – nichts gesendet.")
        grund = frist_fn(kind, tag) if frist_fn else None  # Aufträge dauern: Die Frist gilt im Augenblick des Sendens
        if grund:
            raise mensamax.NichtSenden(grund)
        speicher.buchung_senden(anfrage_id, kind, tag.isoformat(), jetzt_fn())

    ergebnisse: dict = {}
    fehler_text = None
    if auftraege:
        try:
            zusatz = {"klick_sperre": sperre} if sperre is not None else {}
            if trotz_frist and aktion == "abbestellen":  # nur für diese Tage darf das Portal die Fristmeldung mit „Ja“ bestätigen
                zusatz["trotz_frist"] = frozenset(trotz_frist)
            ergebnisse = buchen_fn([konten[k] for k in auftraege], geheim, auftraege, aktion, vor_senden, kanal, **zusatz)
        except ImportError:
            fehler_text = f"Playwright fehlt. {abruf_modul.INSTALLIEREN}"
        except Exception as fehler:  # noqa: BLE001 - Details nur als Art des Fehlers, nie Kontodaten
            fehler_text = f"Der Browser für MensaMax ist ausgefallen ({type(fehler).__name__})."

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
            if isinstance(wert, dict):
                gelesen.setdefault(kind, {})[montag] = wert["woche"]
            elif isinstance(wert, str):  # das Lesen wurde versucht und ist gescheitert: Stand unbekannt, nie der alte Stand
                gelesen.setdefault(kind, {})[montag] = wert
    if fehler_text:
        for kind, wochen in auftraege.items():
            for montag in wochen:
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
                          "homebase liest beim nächsten Abruf nach.", False)
        return None

    def abschliessen() -> dict:
        # Den gelesenen Stand wie einen Abruf speichern; Wochen ohne Lesen bleiben unverändert.
        if gelesen:
            wochen = sorted({m for w in gelesen.values() for m in w})
            abruf_modul.mensamax_speichern(speicher, [konten[k] for k in gelesen], {kind: {"wochen": w} for kind, w in gelesen.items()},
                                           wochen, jetzt_fn(), kennzeichen, abgebrochen=True)
        for b in zeilen:
            neu = zustand_von(b)
            if neu is not None:
                speicher.buchung_setzen(anfrage_id, b["kind"], b["datum"], neu[0], neu[1], jetzt_fn(), nur_aus=("geplant", "gesendet"),
                                        manuell=neu[2])
                speicher.protokollieren("mensamax-buchen", f"{b['kind']} {b['datum']} {b['aktion']}", neu[0] == "bestaetigt",
                                        f"{neu[0]}: {neu[1]}" if neu[1] else neu[0], jetzt_fn())
        return ergebnis_erneuern(speicher, speicher.daten(), anfrage_id, grundlage, jetzt_fn())

    try:
        with speicher.eine_transaktion():  # Zustände, Ergebnis und gelesener Stand gemeinsam oder gar nicht
            return abschliessen()
    except Exception:  # noqa: BLE001 - Speichern gescheitert: Die gesendeten Einträge bleiben offen, der Tag "Stand unbekannt"
        text = "Das Ergebnis konnte nicht gespeichert werden – bitte in MensaMax prüfen. homebase liest beim nächsten Abruf nach."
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
            gesendet = {(b["kind"], b["datum"]) for b in zeilen if b["zustand"] == "gesendet"}
            unklar, nicht_gebucht = [], list(ergebnis["nicht_gebucht"])
            for z in senden:
                if (z["kind"], z["datum"]) in gesendet:
                    unklar.append({**z, "grund": text})
                else:
                    nicht_gebucht.append({**z, "grund": "Nicht gesendet."})
            return {**ergebnis, "unklar": unklar, "nicht_gebucht": nicht_gebucht, "ohne_preis": ergebnis.get("ohne_preis", 0)}


def klaeren(speicher, daten: dict, laufend_fn, jetzt: datetime) -> int:
    """Klärt offene Einträge aus gespeicherten Abrufen (E5; laufend_fn liefert die Kennungen der gerade laufenden Aufträge): Ein erfolgreicher Abruf nach dem Senden zeigt, ob MensaMax den
    Zielzustand hat (bestaetigt) oder nicht (nicht_gebucht). Ohne neuen, lesbaren Abruf bleibt es offen. Nie senden.
    "geplant" ohne laufenden Auftrag wurde nie gesendet (Neustart): nicht_gebucht. Gibt die Zahl geklärter Einträge zurück."""
    geklaert, betroffen = 0, {}
    with speicher.eine_transaktion():  # Zeilen und Ergebnis gemeinsam: scheitert eines, bleibt alles offen (E5)
        kennzeichen = speicher.mensamax_kennzeichen()
        offene = speicher.buchungen(nur_offen=True)
        # Die laufenden Aufträge erst NACH den Zeilen lesen: Jede Zeile gehört zu einem Auftrag, der schon vor ihrem Anlegen als
        # laufend gemeldet war. Umgekehrt könnte ein gerade begonnener Auftrag fälschlich als liegen geblieben gelten.
        laufend = laufend_fn()
        for b in offene:
            if b["anfrage_id"] in laufend:
                continue
            if b["zustand"] == "geplant":
                if speicher.buchung_setzen(b["anfrage_id"], b["kind"], b["datum"], "nicht_gebucht",
                                           "Nicht gesendet (homebase wurde zwischendurch beendet).", jetzt, nur_aus=("geplant",)):
                    geklaert += 1
                    betroffen[b["anfrage_id"]] = True
                continue
            if b["konto"] is None or b["konto"] != kennzeichen.get(b["kind"]):
                # Zuordnung inzwischen geändert: Abrufe des neuen Kontos sagen nichts über diese Aktion. Der Eintrag schließt ohne
                # Erfolgsmeldung, damit er den Tag nicht ewig sperrt und kein nutzloses Nachlesen mehr auslöst.
                if speicher.buchung_setzen(b["anfrage_id"], b["kind"], b["datum"], "nicht_gebucht",
                                           "Das MensaMax-Konto des Kindes wurde nach dem Senden geändert – der Ausgang ist nur in MensaMax "
                                           "(altes Konto) zu klären.", jetzt, nur_aus=("gesendet", "unklar"), manuell=True):
                    geklaert += 1
                    betroffen[b["anfrage_id"]] = True
                continue
            eintrag = regeln.essen_eintrag(daten, b["kind"], date.fromisoformat(b["datum"]))
            gesendet = datetime.fromisoformat(b["gesendet"]) if b["gesendet"] else None
            if (eintrag is None or eintrag.get("abruf_fehler") or gesendet is None or "status" not in eintrag
                    or not eintrag["abgerufen"] > gesendet):
                continue
            ziel = regeln.BESTELLT if b["aktion"] == "bestellen" else regeln.NICHT_BESTELLT
            if b["manuell"]:
                # Weitere Tage wurden geändert: Ein späterer Abruf zeigt nur den Stand, nie den Erfolg dieser Aktion. Der Eintrag
                # schließt als "nicht gebucht" mit der Warnung (kein Erfolg wird behauptet), damit er den Tag nicht ewig sperrt.
                neu, grund = "nicht_gebucht", b["grund"]
            elif eintrag["status"] == ziel:
                neu, grund = "bestaetigt", None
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
    letzte = erste + timedelta(weeks=12)
    wochen = {mensamax.montag(date.fromisoformat(b["datum"])) for b in speicher.buchungen(nur_offen=True)}
    return sorted(w for w in wochen if erste <= w <= letzte)
