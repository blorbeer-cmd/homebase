# Herkunft: homebase homebase/mensamax_sim.py @ db3d6a5ace599602f6f680738840e3ea269cd370
# Angepasst für LunchLoop: nur Kommentare.
# Paket 2: Teil des gemeinsamen Kerns (bisher lunchloop/mensamax_sim.py), unverändert.
"""MensaMax-Simulator für Beispielbetrieb und Tests.

Spricht keinen echten Dienst an. Eine Bestellung wird in der Datenbank als Simulationsbuchung
gespeichert; danach liest LunchLoop jeden Tag erneut und zählt nur bestätigte Buchungen.
Das Verhalten einzelner Tage lässt sich über das Feld "sim" des gelesenen Eintrags vorgeben:
"abgelehnt" (MensaMax lehnt ab) oder "keine_antwort" (keine Bestätigung, Stand unklar).
"""

from __future__ import annotations

from datetime import date, datetime

from . import regeln


class Simulator:
    def __init__(self, speicher):
        self.speicher = speicher

    def bestellen(self, daten: dict, kind: str, tag: date, anfrage_id: str, jetzt: datetime) -> None:
        """Sendet eine Bestellung. Das Ergebnis zählt erst nach dem erneuten Lesen."""
        eintrag = regeln.essen_eintrag(daten, kind, tag) or {}
        if eintrag.get("sim") == "keine_antwort":
            self.speicher.sim_unklar(kind, tag.isoformat(), jetzt)
            return
        if eintrag.get("sim") == "abgelehnt":
            return
        self.speicher.sim_buchen(kind, tag.isoformat(), anfrage_id, jetzt)

    def abbestellen(self, daten: dict, kind: str, tag: date, anfrage_id: str, jetzt: datetime) -> None:
        eintrag = regeln.essen_eintrag(daten, kind, tag) or {}
        if eintrag.get("sim") == "keine_antwort":
            self.speicher.sim_unklar(kind, tag.isoformat(), jetzt)
            return
        if eintrag.get("sim") == "abgelehnt":
            return
        self.speicher.sim_abbestellen(kind, tag.isoformat(), jetzt)

    def lesen(self, daten: dict, kind: str, tag: date, aktion: str = "bestellen") -> dict:
        """Liest den Stand eines Tages erneut: bestätigt, abgelehnt (mit Grund) oder unklar (None)."""
        eintrag = regeln.essen_eintrag(daten, kind, tag) or {}
        wort = "Bestellung" if aktion == "bestellen" else "Abbestellung"
        if eintrag.get("sim") == "keine_antwort":
            return {"bestaetigt": None, "grund": "Keine Bestätigung erhalten – bitte in MensaMax prüfen."}
        if eintrag.get("sim") == "abgelehnt":
            return {"bestaetigt": False, "grund": f"MensaMax hat die {wort} abgelehnt."}
        ziel = regeln.BESTELLT if aktion == "bestellen" else regeln.ABBESTELLT
        if eintrag.get("status") == ziel:
            return {"bestaetigt": True, "grund": None}
        return {"bestaetigt": False, "grund": f"Nach dem Senden nicht als {'bestellt' if aktion == 'bestellen' else 'abbestellt'} gemeldet."}
