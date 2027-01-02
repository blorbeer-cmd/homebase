"""Google Kalender über die Calendar API (nur Standardbibliothek).

Zugang: OAuth für eine Desktop-App mit zwei reinen Leserechten (SCOPES): Termine lesen und die Liste der
Kalender lesen (für die Auswahl in den Einstellungen). Client-Kennung,
Client-Geheimnis und Refresh-Token liegen als ein Eintrag im Anmeldespeicher (geheim.py); eingerichtet
mit "python -m homebase.einrichten google". Die Kalender der Familie werden nur gelesen.

Freiwillig kommt ein drittes Recht dazu (SCOPE_EIGENE, calendar.app.created): Damit legt homebase einen eigenen Kalender
an und verschickt daraus Blocker für den Arbeitskalender (arbeitskalender.py). Andere Kalender kann homebase damit nicht
ändern. Ohne dieses Recht bleibt alles Übrige nutzbar.

Regeln:
- Ein Fehler beim Lesen ergibt "Stand unbekannt" für diesen Kalender, nie "keine Termine".
- Abgesagte Termine (status "cancelled") sind keine Termine. Nur ein einzelnes abgesagtes Vorkommen einer Serie
  (mit recurringEventId und originalStartTime) wird getrennt als "entfällt" erfasst (umwandeln_mit_wochen); ein
  gelöschter Einzeltermin erscheint nirgends. Termine mit Sichtbarkeit "private" oder
  "confidential" sind vertraulich; ohne lesbaren Titel ebenfalls (Titel "Termin").
- Gäste werden über ihre E-Mail-Adresse Personen oder Kindern zugeordnet (E2); wer abgesagt hat, nicht.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..regeln import ZEITZONE, Einstellungen, wochenanfang, zeitraum_ende
from .konfiguration import GoogleKalender

SCOPE = "https://www.googleapis.com/auth/calendar.events.readonly"
SCOPE_LISTE = "https://www.googleapis.com/auth/calendar.calendarlist.readonly"
SCOPES = (SCOPE, SCOPE_LISTE)
SCOPE_EIGENE = "https://www.googleapis.com/auth/calendar.app.created"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API_URL = "https://www.googleapis.com/calendar/v3"
ZEITLIMIT = 20
# Obergrenzen je Kalender und Abruf. Ein Jahr eines Familienkalenders (Serien einzeln aufgelöst) liegt bei einigen
# hundert bis wenigen tausend Terminen; bei 250 je Seite sind 50 Seiten die Grenze von 12 500. Wird sie überschritten,
# bricht der Abruf ab (Stand unbekannt), statt einen unvollständigen Kalender zu zeigen.
MAX_SEITEN = 50
MAX_TERMINE = 10_000
MAX_TITEL = 200
VERTRAULICH = ("private", "confidential")


class KalenderFehler(RuntimeError):
    """Lesen oder Senden nicht möglich. Die Meldung enthält keine Termindaten. code: HTTP-Status von Google, soweit bekannt."""

    def __init__(self, meldung: str, code: int | None = None):
        super().__init__(meldung)
        self.code = code


@dataclass
class Zugang:
    client_id: str
    client_secret: str
    refresh_token: str
    # Kennung dieser Verbindung: Abrufstände gelten nur für die Verbindung, mit der sie gelesen wurden. Nach "Trennen"
    # oder einer neuen Verbindung unter demselben Namen sind ältere Stände sofort "unbekannt".
    verbindung: str = ""
    schreiben: bool = False  # Recht für den eigenen Kalender (SCOPE_EIGENE) erteilt; fehlt bei Zugängen vor 01/2027

    @classmethod
    def aus_text(cls, text: str | None) -> "Zugang":
        if not text:
            raise KalenderFehler("Google-Zugang fehlt. Bitte 'python -m homebase.einrichten google' ausführen.")
        try:
            werte = json.loads(text)
            return cls(werte["client_id"], werte["client_secret"], werte["refresh_token"], str(werte.get("verbindung", "")),
                       werte.get("schreiben") is True)
        except (ValueError, KeyError, TypeError):
            raise KalenderFehler("Google-Zugang ist unvollständig. Bitte neu einrichten.") from None

    def als_text(self) -> str:
        return json.dumps({"client_id": self.client_id, "client_secret": self.client_secret,
                           "refresh_token": self.refresh_token, "verbindung": self.verbindung, "schreiben": self.schreiben})


def _anfrage(url: str, daten: dict | None = None, kopf: dict | None = None, methode: str | None = None, inhalt: dict | None = None) -> dict:
    """daten: Formular (Anmeldung); inhalt: JSON (eigener Kalender). Eine leere Antwort (Löschen) ergibt {}."""
    koerper = urllib.parse.urlencode(daten).encode("ascii") if daten is not None else None
    if inhalt is not None:
        koerper, kopf = json.dumps(inhalt).encode("utf-8"), {**(kopf or {}), "Content-Type": "application/json"}
    anfrage = urllib.request.Request(url, data=koerper, headers={"User-Agent": "homebase", **(kopf or {})}, method=methode)
    try:
        with urllib.request.urlopen(anfrage, timeout=ZEITLIMIT) as antwort:
            roh = antwort.read(5_000_000)
            return {} if not roh and methode == "DELETE" else json.loads(roh)
    except urllib.error.HTTPError as fehler:
        code = fehler.code
        try:
            art = json.loads(fehler.read(10_000)).get("error")
        except (ValueError, AttributeError):
            art = None
        if art == "invalid_grant":
            # Auch für Code und Zugang aus der App: zuerst den Weg in der App nennen (Review PR #31).
            raise KalenderFehler("Google-Zugang oder Code abgelaufen bzw. widerrufen. Bitte unter Profil → Google Kalender erneut mit "
                                 "Google verbinden (oder 'python -m homebase.einrichten google' ausführen).") from None
        if code in (401, 403):
            raise KalenderFehler(f"Google verweigert den Zugriff (HTTP {code}). Kalender freigegeben?", code) from None
        if code == 404:
            raise KalenderFehler("Kalender nicht gefunden (HTTP 404). Kennung und Freigabe prüfen.", code) from None
        raise KalenderFehler(f"Google antwortet mit Fehler (HTTP {code}).", code) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise KalenderFehler("Google nicht erreichbar.") from None
    except ValueError:
        raise KalenderFehler("Antwort von Google nicht lesbar.") from None


def zugriffstoken(zugang: Zugang, token_url: str = TOKEN_URL) -> str:
    antwort = _anfrage(token_url, {"client_id": zugang.client_id, "client_secret": zugang.client_secret,
                                   "refresh_token": zugang.refresh_token, "grant_type": "refresh_token"})
    token = antwort.get("access_token") if isinstance(antwort, dict) else None
    if not isinstance(token, str) or not token:
        raise KalenderFehler("Google hat kein Zugriffstoken geliefert.")
    return token


def zeitraum(heute: date, zeitraum: str = Einstellungen.kalender_zeitraum) -> tuple[date, date]:
    """Abrufzeitraum: ab dem Montag der laufenden Woche für 2 Wochen oder 1, 3, 6, 12 Kalendermonate (Standard 12)."""
    montag = wochenanfang(heute)
    return montag, zeitraum_ende(montag, zeitraum)


def termine_lesen(kal: GoogleKalender, token: str, von: date, bis: date, api_url: str = API_URL) -> list[dict]:
    """Rohe Einträge eines Kalenders (Serien aufgelöst, mit gelöschten/abgesagten) im Zeitraum von..bis (einschließlich)."""
    beginn = datetime.combine(von, time.min, ZEITZONE)
    ende = datetime.combine(bis + timedelta(days=1), time.min, ZEITZONE)
    parameter = {"singleEvents": "true", "orderBy": "startTime", "maxResults": "250", "showDeleted": "true",
                 "timeMin": beginn.isoformat(), "timeMax": ende.isoformat(), "timeZone": "Europe/Berlin"}
    adresse = f"{api_url}/calendars/{urllib.parse.quote(kal.google_id, safe='')}/events"
    eintraege: list[dict] = []
    for _ in range(MAX_SEITEN):
        antwort = _anfrage(f"{adresse}?{urllib.parse.urlencode(parameter)}", kopf={"Authorization": f"Bearer {token}"})
        # Nur eine erkennbare Terminliste zählt: "items" vorhanden, oder ausdrücklich eine Terminliste von Google
        # ("kind": "calendar#events") ohne Einträge. Sonst wäre ein unbekannter Aufbau ein scheinbar leerer Kalender.
        items = antwort.get("items", [] if antwort.get("kind") == "calendar#events" else None) \
            if isinstance(antwort, dict) else None
        if not isinstance(items, list):
            raise KalenderFehler("Antwort von Google hat einen unbekannten Aufbau.")
        eintraege.extend(items)
        if len(eintraege) > MAX_TERMINE:
            raise KalenderFehler(f"Mehr als {MAX_TERMINE} Termine im Abrufzeitraum; Abruf abgebrochen. "
                                 "Bitte den Zeitraum unter Profil → Erweitert verkürzen.")
        weiter = antwort.get("nextPageToken")
        if not weiter:
            return eintraege
        parameter["pageToken"] = weiter
    raise KalenderFehler("Zu viele Seiten in der Antwort von Google; Abruf abgebrochen. "
                         "Bitte den Zeitraum unter Profil → Erweitert verkürzen.")


MAX_SERIENABFRAGEN = 20


def serie_lesen(kal: GoogleKalender, token: str, serie_id: str, api_url: str = API_URL) -> dict | None:
    """Titel und Sichtbarkeit einer Serie (nur lesend, events.get): {"titel", "vertraulich"} oder None, wenn nicht lesbar.
    Ein Fehler hier ist kein Abruffehler: Der Titel eines abgesagten Vorkommens bleibt dann "Termin" (vertraulich)."""
    adresse = f"{api_url}/calendars/{urllib.parse.quote(kal.google_id, safe='')}/events/{urllib.parse.quote(serie_id, safe='')}"
    try:
        antwort = _anfrage(adresse, kopf={"Authorization": f"Bearer {token}"})
    except KalenderFehler:
        return None
    if not isinstance(antwort, dict) or antwort.get("status") == "cancelled":
        return None
    titel = _titel(antwort.get("summary"))
    if titel is None:
        return None
    return {"titel": titel, "vertraulich": antwort.get("visibility") in VERTRAULICH}


def kalenderliste(token: str, api_url: str = API_URL) -> list[dict]:
    """Kalender, die das Konto mindestens lesen darf: [{"google_id", "name", "primaer"}] (für die Auswahl)."""
    parameter = {"minAccessRole": "reader", "maxResults": "250"}
    liste: list[dict] = []
    for _ in range(MAX_SEITEN):
        try:
            antwort = _anfrage(f"{api_url}/users/me/calendarList?{urllib.parse.urlencode(parameter)}",
                               kopf={"Authorization": f"Bearer {token}"})
        except KalenderFehler as fehler:
            if "HTTP 403" in str(fehler):
                raise KalenderFehler("Das Recht für die Kalenderliste fehlt. Bitte Google neu verbinden.") from None
            raise
        if not isinstance(antwort, dict) or not isinstance(antwort.get("items", []), list):
            raise KalenderFehler("Antwort von Google hat einen unbekannten Aufbau.")
        for k in antwort.get("items", []):
            if not isinstance(k, dict) or not isinstance(k.get("id"), str) or len(k["id"]) > 200:
                continue
            if k.get("description") == EIGENER_KALENDER["description"]:
                continue  # der eigene Kalender für Blocker ist keine Quelle
            name = _titel(k.get("summaryOverride")) or _titel(k.get("summary")) or k["id"]
            liste.append({"google_id": k["id"], "name": name[:100], "primaer": k.get("primary") is True})
        weiter = antwort.get("nextPageToken")
        if not weiter:
            return sorted(liste, key=lambda k: (not k["primaer"], k["name"].casefold()))
        parameter["pageToken"] = weiter
    raise KalenderFehler("Zu viele Seiten in der Antwort von Google; Abruf abgebrochen.")


# ---------- Eigener Kalender mit Blockern für den Arbeitskalender (arbeitskalender.py) ----------
# Der Name steht beim Empfänger als Absender der Einladung, deshalb neutral. An der Beschreibung erkennt homebase ihn wieder.
EIGENER_KALENDER = {"summary": "Privat", "description": "Von homebase angelegt: Blocker für den Arbeitskalender.", "timeZone": "Europe/Berlin"}
BLOCKER_TITEL = "Privat – nicht verfügbar"
BLOCKER_MARKE = {"homebase": "arbeitskalender"}


def _kopf(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def eigener_kalender(token: str, api_url: str = API_URL) -> str | None:
    """Kennung des früher angelegten eigenen Kalenders oder None."""
    parameter = {"minAccessRole": "owner", "maxResults": "250"}
    for _ in range(MAX_SEITEN):
        antwort = _anfrage(f"{api_url}/users/me/calendarList?{urllib.parse.urlencode(parameter)}", kopf=_kopf(token))
        if not isinstance(antwort, dict) or not isinstance(antwort.get("items", []), list):
            break
        for k in antwort.get("items", []):
            if isinstance(k, dict) and isinstance(k.get("id"), str) and k.get("description") == EIGENER_KALENDER["description"]:
                return k["id"]
        if not antwort.get("nextPageToken"):
            return None
        parameter["pageToken"] = antwort["nextPageToken"]
    raise KalenderFehler("Antwort von Google hat einen unbekannten Aufbau.")  # nie auf Verdacht einen zweiten anlegen


def kalender_anlegen(token: str, api_url: str = API_URL) -> str:
    antwort = _anfrage(f"{api_url}/calendars", kopf=_kopf(token), methode="POST", inhalt=EIGENER_KALENDER)
    if not isinstance(antwort, dict) or not isinstance(antwort.get("id"), str) or not antwort["id"]:
        raise KalenderFehler("Google hat den Kalender für Blocker nicht angelegt.")
    return antwort["id"]


def _blocker_adresse(kalender: str, api_url: str, kennung: str = "") -> str:
    return f"{api_url}/calendars/{urllib.parse.quote(kalender, safe='')}/events" + (f"/{kennung}" if kennung else "")


def _blocker_zeiten(b: dict) -> dict:
    return {feld: {"dateTime": f"{b['datum']}T{b[wert]}:00", "timeZone": "Europe/Berlin"} for feld, wert in (("start", "von"), ("end", "bis"))}


def blocker_lesen(token: str, kalender: str, kennung: str, api_url: str = API_URL) -> dict | None:
    """None nur, wenn der Termin sicher fehlt: Google antwortet auch dann mit 404, wenn der ganze Kalender nicht erreichbar ist."""
    try:
        return _anfrage(_blocker_adresse(kalender, api_url, kennung), kopf=_kopf(token))
    except KalenderFehler as fehler:
        if fehler.code not in (404, 410):
            raise
    try:
        _anfrage(f"{_blocker_adresse(kalender, api_url)}?maxResults=1", kopf=_kopf(token))
    except KalenderFehler as fehler:
        if fehler.code in (404, 410):
            raise KalenderFehler("Google findet den Kalender „Privat“ für Blocker nicht.") from None
        raise
    return None


def blocker_anlegen(token: str, kalender: str, b: dict, api_url: str = API_URL) -> dict:
    """Lädt b["adresse"] ein. Nach außen gehen nur Zeit und neutraler Titel; die feste Kennung verhindert eine zweite Einladung."""
    return _anfrage(f"{_blocker_adresse(kalender, api_url)}?sendUpdates=all", kopf=_kopf(token), methode="POST", inhalt={
        "id": b["id"], "summary": BLOCKER_TITEL, **_blocker_zeiten(b), "attendees": [{"email": b["adresse"]}],
        "visibility": "private", "transparency": "opaque", "guestsCanInviteOthers": False, "guestsCanSeeOtherGuests": False,
        "reminders": {"useDefault": False}, "extendedProperties": {"private": BLOCKER_MARKE}})


def blocker_verschieben(token: str, kalender: str, b: dict, api_url: str = API_URL) -> dict:
    return _anfrage(f"{_blocker_adresse(kalender, api_url, b['id'])}?sendUpdates=all", kopf=_kopf(token), methode="PATCH", inhalt=_blocker_zeiten(b))


def blocker_loeschen(token: str, kalender: str, kennung: str, api_url: str = API_URL) -> None:
    """Sagt die Einladung ab. Schon gelöscht oder nie angekommen ist auch ein Erfolg, aber nur, wenn das feststeht."""
    try:
        _anfrage(f"{_blocker_adresse(kalender, api_url, kennung)}?sendUpdates=all", kopf=_kopf(token), methode="DELETE")
    except KalenderFehler as fehler:
        if fehler.code == 410:
            return
        if fehler.code != 404:
            raise
        vorhanden = blocker_lesen(token, kalender, kennung, api_url)
        if vorhanden is not None and not (isinstance(vorhanden, dict) and vorhanden.get("status") == "cancelled"):
            raise


def blocker_stimmt(ereignis, b: dict) -> bool:
    """Ob Google den Blocker so gespeichert hat, wie homebase ihn will: Zeit, Empfänger, nicht abgesagt."""
    if not isinstance(ereignis, dict) or ereignis.get("status") == "cancelled":
        return False
    try:
        zeiten = [_zeitpunkt(ereignis.get(feld)) for feld in ("start", "end")]
    except ValueError:
        return False
    gaeste = [str(g.get("email", "")).casefold() for g in ereignis.get("attendees") or [] if isinstance(g, dict)]
    return [z and z.strftime("%Y-%m-%dT%H:%M") for z in zeiten] == [f"{b['datum']}T{b['von']}", f"{b['datum']}T{b['bis']}"] \
        and b["adresse"].casefold() in gaeste


def _kennung(kalender_id: str, ereignis_id: str, zusatz: str = "") -> str:
    wert = hashlib.sha256(f"{kalender_id}/{ereignis_id}".encode("utf-8")).hexdigest()[:24]
    return f"g{wert}{zusatz}"


def _titel(roh) -> str | None:
    if not isinstance(roh, str):
        return None
    sauber = "".join(z if z.isprintable() else " " for z in roh).strip()
    return sauber[:MAX_TITEL] or None


def _zeitpunkt(feld) -> datetime | None:
    if not isinstance(feld, dict) or not isinstance(feld.get("dateTime"), str):
        return None
    wert = datetime.fromisoformat(feld["dateTime"].replace("Z", "+00:00"))
    if wert.tzinfo is None:
        wert = wert.replace(tzinfo=ZEITZONE)
    return wert.astimezone(ZEITZONE)


def _unklare_wochen(e, von: date, bis: date) -> set[date] | None:
    """Wochen (Montage), die ein unlesbarer Termin betrifft: von der Woche seines Beginns bis zur Woche seines Endes,
    soweit erkennbar (ohne lesbares Ende bis zum Zeitraumende), begrenzt auf den Abrufzeitraum. None, wenn kein Datum erkennbar ist."""
    def tag(feld, ende=False):
        if not isinstance(feld, dict):
            return None
        wert = feld.get("date")
        if isinstance(wert, str):
            try:
                datum = date.fromisoformat(wert[:10])
            except ValueError:
                datum = None
            if datum is not None:
                # Das Enddatum eines ganztägigen Termins ist exklusiv: Letzter belegter Tag ist der Tag davor.
                return datum - timedelta(days=1) if ende else datum
        wert = feld.get("dateTime")
        if isinstance(wert, str):
            try:
                zeitpunkt = _zeitpunkt({"dateTime": wert})  # nach Europe/Berlin umgerechnet wie bei lesbaren Terminen
                # Ein Ende genau um 00:00 Uhr (exklusiv) belegt noch den Tag davor.
                return (zeitpunkt - timedelta(microseconds=1) if ende else zeitpunkt).date()
            except ValueError:
                try:
                    return date.fromisoformat(wert[:10])  # Uhrzeit kaputt, Datum erkennbar
                except ValueError:
                    return None
        return None
    if not isinstance(e, dict):
        return None
    beginn = tag(e.get("start"))
    if beginn is None:
        return None
    ende = tag(e.get("end"), ende=True)
    if ende is None:
        ende = bis  # Dauer unbekannt: Der Termin kann bis zum Ende des Zeitraums reichen, alle Wochen danach sind unklar
    elif ende < beginn:
        ende = beginn  # Ende lesbar, aber vor dem Beginn: Der Eintrag ist widersprüchlich, nicht mehrwöchig
    erste, letzte = wochenanfang(max(beginn, von)), wochenanfang(min(ende, bis))
    if letzte < erste:  # Beginn oder Ende außerhalb des Zeitraums: die nächstgelegene Woche im Zeitraum
        letzte = erste = wochenanfang(min(max(beginn, von), bis))
    return {erste + timedelta(days=7 * i) for i in range((letzte - erste).days // 7 + 1)}


def _original_zeitpunkt(feld) -> datetime | None:
    """Originalzeitpunkt eines abgesagten Vorkommens in Europe/Berlin. Google erlaubt dateTime ohne UTC-Offset, wenn
    timeZone angegeben ist: dann zählt diese Zeitzone (nicht Berlin). Ohne Offset und ohne gültige Zeitzone bleibt der
    Zeitpunkt unbekannt (None; das Vorkommen wird nicht angezeigt)."""
    if not isinstance(feld, dict) or not isinstance(feld.get("dateTime"), str):
        return None
    wert = datetime.fromisoformat(feld["dateTime"].replace("Z", "+00:00"))
    if wert.tzinfo is None:
        name = feld.get("timeZone")
        if not isinstance(name, str):
            return None
        try:
            wert = wert.replace(tzinfo=ZoneInfo(name))
        except (ZoneInfoNotFoundError, ValueError, OSError):
            return None
    return wert.astimezone(ZEITZONE)


def abgesagte_vorkommen(eintraege: list, kalender_id: str, von: date, bis: date,
                        serientitel: dict[str, dict | None] | None = None) -> tuple[list[dict], list[str]]:
    """Einzelne abgesagte Vorkommen von Serien (status "cancelled" mit recurringEventId und originalStartTime) im Zeitraum.
    Gibt (Vorkommen, Serien mit ungeklärter Sichtbarkeit) zurück. Gelöschte Einzeltermine und Einträge ohne lesbaren
    Originalzeitpunkt sind keine Vorkommen und erscheinen nirgends.

    Google garantiert bei einem abgesagten Vorkommen nur id, recurringEventId und originalStartTime: Ein Titel dort ist
    unverlässlich und eine fehlende Sichtbarkeit heißt "unbekannt", nicht "öffentlich". Geklärt ist eine Serie nur, wenn ein
    bestätigtes Vorkommen derselben Serie im Abruf steht (dort fehlt "visibility" tatsächlich nur bei "default") oder
    serie_lesen (events.get) sie geliefert hat. Ungeklärt gilt als vertraulich: Den Titel sehen dann nur Eltern.
    Titel in dieser Reihenfolge: eigener Titel, Titel der Serie (Abruf, serientitel), sonst "Termin".
    Sie sind nie Termine: Sie fließen weder in Konflikte noch in Anwesenheit ein (eigene Liste).
    """
    serien: dict[str, dict] = {}
    for e in eintraege:
        if isinstance(e, dict) and e.get("status") != "cancelled" and isinstance(e.get("recurringEventId"), str):
            wert = serien.setdefault(e["recurringEventId"], {"titel": None, "vertraulich": False})
            wert["titel"] = wert["titel"] or _titel(e.get("summary"))
            wert["vertraulich"] = wert["vertraulich"] or e.get("visibility") in VERTRAULICH
    vorkommen, offen, je_kennung = [], [], {}
    for e in eintraege:
        if not (isinstance(e, dict) and e.get("status") == "cancelled" and isinstance(e.get("id"), str)
                and isinstance(e.get("recurringEventId"), str) and isinstance(e.get("originalStartTime"), dict)):
            continue
        original = e["originalStartTime"]
        try:
            if isinstance(original.get("date"), str):
                tag, start = date.fromisoformat(original["date"]), None
            else:
                zeit = _original_zeitpunkt(original)
                if zeit is None:
                    continue
                tag, start = zeit.date(), zeit.strftime("%H:%M")
        except ValueError:
            continue
        if not von <= tag <= bis:
            continue
        if e["id"] in je_kennung:
            # Mehrere Kopien desselben Vorkommens (z. B. seitenweiser Abruf): die strengste Sichtbarkeit gilt, unabhängig
            # von der Reihenfolge; die weniger vollständige Kopie darf eine private Markierung der anderen nie verdecken.
            if e.get("visibility") in VERTRAULICH:
                je_kennung[e["id"]]["vertraulich"] = True
            continue
        serie_id = e["recurringEventId"]
        serie = serien.get(serie_id)
        gelesen = (serientitel or {}).get(serie_id)
        titel = _titel(e.get("summary")) or (serie or {}).get("titel") or (gelesen or {}).get("titel")
        versucht = serientitel is not None and serie_id in serientitel
        # Nachfragen (events.get), wenn Sichtbarkeit oder Titel der Serie fehlt und noch nicht gefragt wurde.
        if not versucht and (serie is None or titel is None) and serie_id not in offen:
            offen.append(serie_id)
        geklaert = serie is not None or gelesen is not None
        eintrag = {"id": _kennung(kalender_id, e["id"], "-x"), "kalender": kalender_id, "titel": titel or "Termin",
                   "vertraulich": (not geklaert) or titel is None or e.get("visibility") in VERTRAULICH
                   or bool((serie or {}).get("vertraulich")) or bool((gelesen or {}).get("vertraulich")),
                   "datum": tag.isoformat(), "start": start, "ganztaegig": start is None}
        je_kennung[e["id"]] = eintrag
        vorkommen.append(eintrag)
    return vorkommen, offen


def umwandeln(eintraege: list, kalender_id: str, emails: dict, von: date, bis: date,
              besitzer: str | None = None) -> tuple[list[dict], int]:
    """Wie umwandeln_mit_wochen, aber nur (Termine, übersprungen)."""
    termine, uebersprungen, _, _ = umwandeln_mit_wochen(eintraege, kalender_id, emails, von, bis, besitzer)
    return termine, uebersprungen


def umwandeln_mit_wochen(eintraege: list, kalender_id: str, emails: dict, von: date, bis: date,
                         besitzer: str | None = None) -> tuple[list[dict], int, set[date], int]:
    """Wandelt Google-Termine in das Termin-Format von homebase.
    Gibt (Termine, übersprungen, unklare Wochen, übersprungen ohne erkennbares Datum) zurück.

    besitzer: Person des Kalenders. Google markiert sie auf ihrer eigenen Kopie mit attendees[].self; so zählt ihre
    Antwort (z. B. eine Absage) auch dann, wenn ihre E-Mail-Adresse in homebase nicht hinterlegt ist.

    Unlesbare Einträge werden übersprungen und gezählt. Ihre Wochen (Montage) gelten als unbekannt; ist bei einem
    Eintrag kein Datum erkennbar, lässt sich keine Woche benennen und der Abruf (abruf.py) wertet den ganzen Kalender
    als unvollständig (letzter Stand bleibt, Stand unbekannt).
    """
    termine, uebersprungen, unklar, ohne_datum = [], 0, set(), 0
    for e in eintraege:
        try:
            if not isinstance(e, dict) or not isinstance(e.get("id"), str):
                raise ValueError
            if e.get("status") == "cancelled" or ((e.get("extendedProperties") or {}).get("private") or {}).get("homebase") == BLOCKER_MARKE["homebase"]:
                continue  # auch eigene Blocker sind keine Termine
            titel = _titel(e.get("summary"))
            vertraulich = e.get("visibility") in VERTRAULICH or titel is None
            teilnehmer, abgesagt = [], []
            for gast in e.get("attendees") or []:
                if not isinstance(gast, dict):
                    continue
                ziel = emails.get(str(gast.get("email", "")).strip().casefold()) or (besitzer if gast.get("self") is True else None)
                liste = abgesagt if gast.get("responseStatus") == "declined" else teilnehmer
                if ziel and ziel not in liste:
                    liste.append(ziel)
            link = e.get("htmlLink")
            if not (isinstance(link, str) and link.startswith("https://") and len(link) <= 500):
                link = None
            basis = {"kalender": kalender_id, "titel": titel or "Termin", "teilnehmer": teilnehmer, "abgesagt": abgesagt,
                     "vertraulich": vertraulich, "beschaeftigt": e.get("transparency") != "transparent", "link": link}
            start, ende = e.get("start") or {}, e.get("end") or {}
            if isinstance(start.get("date"), str):
                erster = date.fromisoformat(start["date"])
                if not isinstance(ende.get("date"), str):
                    raise ValueError  # Google liefert das Ende immer; fehlt es, nicht stillschweigend als eintägig lesen
                letzter = date.fromisoformat(ende["date"]) - timedelta(days=1)
                if letzter < erster:
                    raise ValueError
                # Mehrtägig: ein Eintrag je Tag im abgerufenen Zeitraum.
                tag = max(erster, von)
                while tag <= min(letzter, bis):
                    zusatz = f"-{(tag - erster).days}" if letzter > erster else ""
                    termine.append({**basis, "id": _kennung(kalender_id, e["id"], zusatz), "ganztaegig": True,
                                    "datum": tag.isoformat()})
                    tag += timedelta(days=1)
                continue
            beginn, schluss = _zeitpunkt(start), _zeitpunkt(ende)
            # In UTC vergleichen: Bei der Zeitumstellung vergleicht Python sonst die angezeigten Uhrzeiten.
            if beginn is None or schluss is None or schluss.astimezone(timezone.utc) <= beginn.astimezone(timezone.utc):
                raise ValueError
            # Google liefert auch für Termine ohne festgelegte Endzeit einen Endwert.
            if e.get("endTimeUnspecified") is True:
                basis["ende_nicht_festgelegt"] = True
            termine.append({**basis, "id": _kennung(kalender_id, e["id"]),
                            "start": beginn.isoformat(), "ende": schluss.isoformat()})
        except (ValueError, TypeError, KeyError, AttributeError):
            uebersprungen += 1
            wochen = _unklare_wochen(e, von, bis)
            if wochen is None:
                ohne_datum += 1
            else:
                unklar |= wochen
    return termine, uebersprungen, unklar, ohne_datum


# ---------- Einrichtung (OAuth für Desktop-Apps, Rückleitung an 127.0.0.1, PKCE) ----------
def pkce() -> tuple[str, str]:
    pruefwert = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode("ascii")
    herausforderung = base64.urlsafe_b64encode(hashlib.sha256(pruefwert.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return pruefwert, herausforderung


def anmeldeadresse(client_id: str, rueckleitung: str, zustand: str, herausforderung: str, auth_url: str = AUTH_URL) -> str:
    return auth_url + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": rueckleitung, "response_type": "code", "scope": " ".join((*SCOPES, SCOPE_EIGENE)),
        "access_type": "offline", "prompt": "consent", "state": zustand,
        "code_challenge": herausforderung, "code_challenge_method": "S256"})


def code_einloesen(client_id: str, client_secret: str, code: str, rueckleitung: str, pruefwert: str,
                   token_url: str = TOKEN_URL) -> Zugang:
    antwort = _anfrage(token_url, {"client_id": client_id, "client_secret": client_secret, "code": code,
                                   "redirect_uri": rueckleitung, "grant_type": "authorization_code",
                                   "code_verifier": pruefwert})
    token = antwort.get("refresh_token") if isinstance(antwort, dict) else None
    if not isinstance(token, str) or not token:
        raise KalenderFehler("Google hat kein Refresh-Token geliefert. Zugriff für homebase im Google-Konto entfernen "
                             "und Einrichtung wiederholen.")
    erlaubt = set(str(antwort.get("scope", "")).split())
    if erlaubt - {SCOPE_EIGENE} != set(SCOPES):
        raise KalenderFehler("Google hat nicht genau die nötigen Leserechte (Termine, Kalenderliste) erteilt. Beide Häkchen "
                             "bei der Zustimmung setzen. Einrichtung abgebrochen.")
    return Zugang(client_id, client_secret, token, secrets.token_hex(8), SCOPE_EIGENE in erlaubt)
