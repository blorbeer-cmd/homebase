"""Gemeinsame Einstellungen für alle Tests der Web-App.

Die Tests starten viele kleine Test-Server (``serve_forever`` in einem Hintergrund-Thread). Mit dem
Standardwert von Python prüft so ein Server nur alle 0,5 Sekunden, ob er beendet werden soll; jedes
``shutdown()`` wartet deshalb bis zu einer halben Sekunde. Über alle Tests summierte sich das auf
mehrere Minuten reines Warten. Für die Tests prüfen die Server alle 10 Millisekunden. Das ändert nur
die Wartezeit beim Beenden, nicht das Verhalten des Servers; der Produktivbetrieb ist nicht betroffen.
"""
import socketserver

_serve_forever = socketserver.BaseServer.serve_forever


def _serve_forever_schnell(self, poll_interval=0.01):
    return _serve_forever(self, poll_interval)


socketserver.BaseServer.serve_forever = _serve_forever_schnell
