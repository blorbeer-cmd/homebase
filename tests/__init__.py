"""Gemeinsame Einstellungen für alle Tests der Web-App.

Die Tests starten viele kleine Test-Server (``serve_forever`` in einem Hintergrund-Thread). Mit dem
Standardwert von Python prüft so ein Server nur alle 0,5 Sekunden, ob er beendet werden soll; jedes
``shutdown()`` wartet deshalb bis zu einer halben Sekunde. Über alle Tests summierte sich das auf
mehrere Minuten reines Warten. Für die Tests prüfen die Server alle 10 Millisekunden. Das ändert nur
die Wartezeit beim Beenden, nicht das Verhalten des Servers; der Produktivbetrieb ist nicht betroffen.
"""
import socketserver
import sqlite3
import threading
import time

_serve_forever = socketserver.BaseServer.serve_forever


def _serve_forever_schnell(self, poll_interval=0.01):
    return _serve_forever(self, poll_interval)


socketserver.BaseServer.serve_forever = _serve_forever_schnell

# Standard sind nur 5 wartende Verbindungen. Ein Browser öffnet beim Laden der Seite mehr auf einmal; ist die Schlange auf einem
# ausgelasteten Rechner voll, weist Windows die nächste Verbindung ab (Linux lässt sie nur warten). Die Seite zeigt dann „Keine Verbindung“
# und der Test wartet vergeblich.
socketserver.TCPServer.request_queue_size = 128

# Die Server der App beantworten jede Anfrage in einem eigenen Hintergrund-Thread (daemon_threads), und
# server_close() wartet darauf nicht. Ohne die halbe Sekunde Wartezeit oben kann eine Anfrage (etwa das
# regelmäßige Nachladen des Browsers) beim Testende noch die SQLite-Datei offen halten; Windows verweigert
# dann das Löschen des Testordners (WinError 32). In den Tests wartet server_close() deshalb, bis alle
# laufenden Anfragen dieses Servers beendet sind (höchstens 10 Sekunden).

_process_request = socketserver.ThreadingMixIn.process_request
_process_request_thread = socketserver.ThreadingMixIn.process_request_thread
_server_close = socketserver.ThreadingMixIn.server_close


def _laufende(server):
    return server.__dict__.setdefault("_test_laufend", [0, threading.Condition()])


def _ende_melden(server):
    zaehler = _laufende(server)
    with zaehler[1]:
        zaehler[0] -= 1
        zaehler[1].notify_all()


def _process_request_gezaehlt(self, request, client_address):
    # Gezählt wird schon beim Annehmen, vor dem Start des Threads: Sonst könnte server_close() eine angenommene
    # Anfrage übersehen, deren Thread noch nicht läuft. Scheitert der Start, wird die Anfrage wieder abgezogen.
    zaehler = _laufende(self)
    with zaehler[1]:
        zaehler[0] += 1
    try:
        return _process_request(self, request, client_address)
    except BaseException:
        _ende_melden(self)
        raise


def _process_request_thread_gezaehlt(self, request, client_address):
    try:
        return _process_request_thread(self, request, client_address)
    finally:
        _ende_melden(self)


def anfragen_abwarten(server):
    """Wartet, bis dieser Server keine Anfrage mehr bearbeitet und keine Pushnachricht mehr verschickt (je höchstens 10 Sekunden). Für Tests mit
    gemeinsamem Server, die ihren eigenen Datenordner löschen: Die Oberfläche fragt auch nach der letzten geprüften Anzeige noch nach, etwa für die Glocke."""
    zaehler = _laufende(server)
    ende = time.monotonic() + 10
    with zaehler[1]:
        while zaehler[0] and time.monotonic() < ende:
            zaehler[1].wait(ende - time.monotonic())
    # Eine Nachricht wird erst nach der Antwort zugestellt und ihr Ausgang danach gespeichert (homebase/push.py).
    ende = time.monotonic() + 10
    for faden in threading.enumerate():
        if faden.name == "homebase-push":
            faden.join(max(0, ende - time.monotonic()))


def _server_close_wartend(self):
    _server_close(self)
    anfragen_abwarten(self)


socketserver.ThreadingMixIn.process_request = _process_request_gezaehlt
socketserver.ThreadingMixIn.process_request_thread = _process_request_thread_gezaehlt
socketserver.ThreadingMixIn.server_close = _server_close_wartend

# SQLite wartet nach jedem Speichern, bis die Platte alles geschrieben hat. Das schützt bei Stromausfall und ist im Betrieb nötig. Die Testordner
# werden gleich wieder gelöscht, und auf den Windows-Rechnern der CI dauerte das zeitweise so lange, dass Tests in ihre Zeitlimits liefen.
_connect = sqlite3.connect


def _connect_ohne_warten(*args, **kwargs):
    db = _connect(*args, **kwargs)
    # Bei gesperrter Datei sofort aufgeben: Sonst käme die Wartezeit hier zu der des Codes unter Test hinzu.
    wartezeit = db.execute("PRAGMA busy_timeout").fetchone()[0]
    db.execute("PRAGMA busy_timeout = 0")
    try:
        db.execute("PRAGMA synchronous = OFF")
    except sqlite3.DatabaseError:
        pass  # beschädigte oder gesperrte Datei: Das soll der Code unter Test selbst melden
    finally:
        db.execute(f"PRAGMA busy_timeout = {wartezeit}")
    return db


sqlite3.connect = _connect_ohne_warten
