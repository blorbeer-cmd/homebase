"""Gemeinsame Einstellungen für alle Tests der Web-App.

Die Tests starten viele kleine Test-Server (``serve_forever`` in einem Hintergrund-Thread). Mit dem
Standardwert von Python prüft so ein Server nur alle 0,5 Sekunden, ob er beendet werden soll; jedes
``shutdown()`` wartet deshalb bis zu einer halben Sekunde. Über alle Tests summierte sich das auf
mehrere Minuten reines Warten. Für die Tests prüfen die Server alle 10 Millisekunden. Das ändert nur
die Wartezeit beim Beenden, nicht das Verhalten des Servers; der Produktivbetrieb ist nicht betroffen.
"""
import socketserver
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


def _server_close_wartend(self):
    _server_close(self)
    zaehler = _laufende(self)
    ende = time.monotonic() + 10
    with zaehler[1]:
        while zaehler[0] and time.monotonic() < ende:
            zaehler[1].wait(ende - time.monotonic())


socketserver.ThreadingMixIn.process_request = _process_request_gezaehlt
socketserver.ThreadingMixIn.process_request_thread = _process_request_thread_gezaehlt
socketserver.ThreadingMixIn.server_close = _server_close_wartend
