"""Zugänge für den lesenden Pilot einrichten, prüfen und widerrufen.

    python -m homebase.einrichten status
    python -m homebase.einrichten google --client client_secret.json [--konto standard]
    python -m homebase.einrichten mensamax [--kind ID]
    python -m homebase.einrichten loeschen

Zugangsdaten landen nur im Windows-Anmeldespeicher (bzw. HOMEBASE_GEHEIMORDNER) und werden nie
angezeigt. "loeschen" entfernt alle gespeicherten Zugänge und alle abgerufenen Daten (Widerruf, E7);
den Zugriff bei Google entzieht ihr zusätzlich im Google-Konto (siehe docs/lesender-pilot.md).
"""

from __future__ import annotations

import argparse
import getpass
import json
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import abruf, daten as daten_modul, geheim as geheim_modul, speicher as speicher_modul
from .quellen import google_kalender, konfiguration

WARTEZEIT = 300  # Sekunden für die Zustimmung im Browser


def client_aus_text(text: str) -> tuple[str, str]:
    """Client-Kennung und -Geheimnis aus dem Inhalt der von Google heruntergeladenen Datei (Typ "Desktop-App")."""
    try:
        werte = json.loads(text)["installed"]
        client_id, client_secret = werte["client_id"], werte["client_secret"]
        if not all(isinstance(w, str) and 0 < len(w) <= 300 for w in (client_id, client_secret)):
            raise ValueError
        return client_id, client_secret
    except (ValueError, KeyError, TypeError):
        raise google_kalender.KalenderFehler("Die Client-Datei hat nicht den Aufbau einer Desktop-App (Schlüssel "
                                             "'installed').") from None


def client_lesen(pfad: str) -> tuple[str, str]:
    try:
        text = Path(pfad).read_text(encoding="utf-8")
    except OSError:
        raise SystemExit("Client-Datei nicht lesbar.") from None
    return client_aus_text(text)


def rueckleitung_abwarten(zustand: str, wartezeit: float = WARTEZEIT):
    """Startet einen Empfänger nur auf 127.0.0.1 und gibt (Adresse, Abwarten-Funktion) zurück."""
    ergebnis: dict = {}
    fertig = threading.Event()

    class Empfang(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keine Ausgabe des Codes im Terminal
            pass

        def do_GET(self):  # noqa: N802
            werte = parse_qs(urlsplit(self.path).query)
            if werte.get("state", [""])[0] != zustand:
                ergebnis["fehler"] = "Antwort passt nicht zu dieser Einrichtung (state)."
            elif "error" in werte:
                ergebnis["fehler"] = "Zustimmung bei Google abgelehnt oder abgebrochen."
            elif werte.get("code"):
                ergebnis["code"] = werte["code"][0]
            else:
                ergebnis["fehler"] = "Google hat keinen Code geliefert."
            text = ("homebase: Fertig. Dieses Fenster kann geschlossen werden." if "code" in ergebnis
                    else "homebase: Einrichtung nicht abgeschlossen. Bitte das Terminal ansehen.").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text)
            fertig.set()

    server = HTTPServer(("127.0.0.1", 0), Empfang)
    faden = threading.Thread(target=server.serve_forever, daemon=True)
    faden.start()

    def abwarten() -> str:
        try:
            if not fertig.wait(wartezeit):
                raise google_kalender.KalenderFehler("Keine Antwort von Google innerhalb von 5 Minuten.")
        finally:
            server.shutdown()
            server.server_close()
        if "fehler" in ergebnis:
            raise google_kalender.KalenderFehler(ergebnis["fehler"])
        return ergebnis["code"]

    return f"http://127.0.0.1:{server.server_address[1]}", abwarten


def schreiben_ohne_widerruf(geheim, speicher, name: str, wert: str, widerruf: str | None) -> bool:
    """Speichert einen Zugang nur, wenn seit Beginn der Einrichtung (widerruf: Stand von speicher.widerruf_stand())
    kein vollständiger Widerruf lief. Erst schreiben, dann erneut prüfen: Lief der Widerruf genau dazwischen, wird
    der Zugang wieder entfernt. Läuft er danach, löscht er ihn ohnehin. Gilt für jede wartende Einrichtung."""
    if speicher is None:
        geheim.schreiben(name, wert)
        return True
    if speicher.widerruf_stand() != widerruf:
        return False
    geheim.schreiben(name, wert)
    if speicher.widerruf_stand() != widerruf:
        geheim.loeschen(name)
        return False
    return True


def google_einrichten(client_id: str, client_secret: str, konto: str, geheim, oeffnen=webbrowser.open, speicher=None,
                      auth_url: str = google_kalender.AUTH_URL, token_url: str = google_kalender.TOKEN_URL) -> None:
    zustand = secrets.token_urlsafe(24)
    pruefwert, herausforderung = google_kalender.pkce()
    widerruf = speicher.widerruf_stand() if speicher is not None else None
    rueckleitung, abwarten = rueckleitung_abwarten(zustand)
    adresse = google_kalender.anmeldeadresse(client_id, rueckleitung, zustand, herausforderung, auth_url)
    print("Im Browser mit dem Google-Konto anmelden und nur die beiden Leserechte (Termine, Kalenderliste) erlauben.")
    print("Falls sich kein Browser öffnet, diese Adresse öffnen:\n" + adresse)
    oeffnen(adresse)
    code = abwarten()
    zugang = google_kalender.code_einloesen(client_id, client_secret, code, rueckleitung, pruefwert, token_url)
    google_kalender.zugriffstoken(zugang, token_url)  # sofort prüfen, dass der Zugang funktioniert
    # Lief während des Wartens ein vollständiger Widerruf ("einrichten loeschen"), wird der Zugang verworfen.
    # Erst schreiben, dann erneut prüfen: Lief der Widerruf genau dazwischen, wieder entfernen.
    if not schreiben_ohne_widerruf(geheim, speicher, konfiguration.google_geheimnis(konto), zugang.als_text(), widerruf):
        raise google_kalender.KalenderFehler("Inzwischen wurden alle Zugänge gelöscht. Einrichtung verworfen.")
    if speicher is not None:
        speicher.google_verbindung_setzen(konto, zugang.verbindung)  # ältere Abrufstände gelten nicht mehr


def widerrufen(geheim, speicher, ordner: Path) -> int:
    """Vollständiger Widerruf (E7): alle Zugänge dieses Datenordners (auch nicht mehr zugeordnete; geheim ist sein
    geheim.Bereich) und alle abgerufenen Daten löschen. Läuft gerade ein Abruf, wird nichts gelöscht, damit er danach nichts zurückschreibt."""
    with abruf.allein(ordner):
        speicher.abrufe_loeschen()  # setzt zuerst den Widerrufsstand: eine laufende Google-Anmeldung verwirft sich
        anzahl = geheim.alle_loeschen()
    print(f"Gelöscht: {anzahl} Zugang/Zugänge und alle abgerufenen Daten. Den Zugriff im Google-Konto unter "
          "'Drittanbieter-Apps' zusätzlich entfernen.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m homebase.einrichten", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    befehle = parser.add_subparsers(dest="befehl", required=True)
    befehle.add_parser("status")
    g = befehle.add_parser("google")
    g.add_argument("--client", required=True, help="von Google heruntergeladene Client-Datei (Desktop-App)")
    g.add_argument("--konto", default="standard")
    m = befehle.add_parser("mensamax")
    m.add_argument("--kind")
    befehle.add_parser("loeschen")
    args = parser.parse_args(argv)
    try:
        roh, ordner = abruf.umgebung()
        speicher = speicher_modul.Speicher(ordner, roh, echt=True)
        quellen = konfiguration.lesen(speicher.familie())
        geheim = geheim_modul.fuer_datenordner(speicher)  # nur die Zugänge dieses Datenordners
        if args.befehl == "status":
            for name in quellen.google_konten:
                da = geheim.lesen(konfiguration.google_geheimnis(name)) is not None
                print(f"Google-Zugang '{name}': {'eingerichtet' if da else 'fehlt'}")
            for k in quellen.mensamax:
                print(f"MensaMax {k.kind}: Kennwort {'gespeichert' if geheim.lesen(k.geheimnis) else 'fehlt'}")
            return 0
        if args.befehl == "google":
            if args.konto not in quellen.google_konten:
                print(f"Kein Kalender in der Familiendatei nutzt das Google-Konto '{args.konto}'.", file=sys.stderr)
                return 2
            client_id, client_secret = client_lesen(args.client)
            google_einrichten(client_id, client_secret, args.konto, geheim, speicher=speicher)
            print(f"Google-Zugang '{args.konto}' gespeichert (nur Leserechte).")
            return 0
        if args.befehl == "mensamax":
            konten = [k for k in quellen.mensamax if args.kind in (None, k.kind)]
            if not konten:
                print("Kein passendes MensaMax-Konto in der Familiendatei.", file=sys.stderr)
                return 2
            widerruf = speicher.widerruf_stand()  # vor der Eingabe: ein Widerruf währenddessen verwirft sie
            for k in konten:
                kennwort = getpass.getpass(f"MensaMax-Kennwort für {k.kind} (Eingabe unsichtbar, leer = überspringen): ")
                if not kennwort:
                    continue
                if not schreiben_ohne_widerruf(geheim, speicher, k.geheimnis, kennwort, widerruf):
                    print("Inzwischen wurden alle Zugänge gelöscht. Eingabe verworfen, nichts gespeichert.", file=sys.stderr)
                    return 2
                print(f"Gespeichert für {k.kind}.")
            return 0
        if args.befehl == "loeschen":
            if input("Alle Zugänge und abgerufenen Daten von homebase löschen? Zum Bestätigen 'ja' eingeben: ").strip() != "ja":
                print("Abgebrochen, nichts gelöscht.")
                return 1
            return widerrufen(geheim, speicher, ordner)
    except (abruf.AbrufFehler, daten_modul.DatenFehler, geheim_modul.GeheimFehler, google_kalender.KalenderFehler) as fehler:
        print(f"Nicht möglich: {fehler}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
