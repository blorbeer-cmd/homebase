"""Verbindung der gemeinsamen Kerntests mit homebase. Einzige app-spezifische Datei in tests/kern/ (LunchLoop hat eine eigene).

Stellt bereit: die Module des Kerns, die Speicherklasse der App, eine Ablage für erfundene Kennwörter, das Zuordnen eines Kontos
(`kind_speichern`) und den Präfix der Umgebungsvariablen für Browsertests.
"""

import copy
from datetime import datetime, timezone

from homebase import bestellkern as kern  # noqa: F401
from homebase import speicher as _speicher_modul
from homebase.bestellkern import (  # noqa: F401
    ablauf, abruf, anbieter, app, automatik, bestandsvergleich, buchungen, kinderzeichen, konto, mensamax, regeln, schnittstellen, seitencheck, sim,
    vorschau)
from tests.hilfen import roh_mit
from homebase.geheim import Speicherintern as Ablage  # noqa: F401 - Kennwörter nur im Speicher des Tests

UMGEBUNG = "HOMEBASE"  # HOMEBASE_UI_PFLICHT, HOMEBASE_TEST_BROWSER, HOMEBASE_BROWSER_KANAL
KERN_ORDNER = "homebase/bestellkern"  # Ort des Kerns im Repo (Grenz- und Gleichheitsprüfungen)
APP_PAKET = "homebase"

# Erfundene Familie mit Anna und Ben (Montag bis Freitag in der Betreuung), noch ohne MensaMax-Konto: kind_speichern ordnet es zu.
_BASIS = roh_mit()


class Speicher(_speicher_modul.Speicher):
    """Speicher von homebase im Lesebetrieb (echte Quellen), wie auf dem Server.

    homebase gibt dem Kern seine Betreuungstage über den Plan-Haken (Familienplan und Ausnahmen, `einordnen`). Die gemeinsamen
    Tests rufen den Kern ohne Haken auf; dafür trägt `daten()` hier die Wochentage je Kind ein (wie LunchLoop), nur in den Tests."""

    def __init__(self, ordner):
        super().__init__(ordner, basis_roh=copy.deepcopy(_BASIS), echt=True)
        self.test_wochentage: dict[str, list[str]] = {}

    def daten(self) -> dict:
        daten = super().daten()
        for kind in daten["kinder"]:
            kind["wochentage"] = list(self.test_wochentage.get(kind["id"], ("mo", "di", "mi", "do", "fr")))
        self._simulation_einlesen(daten["essen"]["eintraege"])
        return daten

    def _simulation_einlesen(self, eintraege: list[dict]) -> None:
        """Buchungen des Kern-Simulators (sim.py) erscheinen beim erneuten Lesen wie ein Abruf (wie LunchLoop). homebase liest im
        Lesebetrieb nie aus dem Simulator; seinen Beispielbetrieb bildet `Speicher.roh` ab. Deshalb nur hier in den Tests."""
        index = {(e["kind"], e["datum"].isoformat()): e for e in eintraege if not e["abruf_fehler"]}
        with self._verbindung() as db:
            for tabelle, status in (("sim_bestellungen", regeln.BESTELLT), ("sim_abbestellt", regeln.ABBESTELLT)):
                for kind, datum in db.execute(f"SELECT kind, datum FROM {tabelle}").fetchall():
                    if (kind, datum) in index:
                        index[(kind, datum)]["status"] = status
            unklar = db.execute("SELECT kind, datum, gesendet FROM sim_unklar").fetchall()
        for kind, datum, zeit in unklar:
            e = index.get((kind, datum))
            if e is not None and e["abgerufen"].astimezone(timezone.utc) <= datetime.fromisoformat(zeit).astimezone(timezone.utc):
                e["sim"] = "keine_antwort"
                e["abruf_fehler"] = True
                for feld in ("status", "gericht", "preis_cent", "keine_ausgabe", "angebote", "bestellt_menue"):
                    e.pop(feld, None)


def kind_speichern(speicher: Speicher, kind: str, name: str, konto, wochentage=None) -> None:
    """Kind mit MensaMax-Konto anlegen oder neu zuordnen. homebase plant Betreuungstage über den Familienplan; die Kerntests
    geben Wochentage an; sie gelten nur in den Tests (Speicher.daten oben)."""
    familie = speicher.familie()
    stand = familie.pop("stand")
    kinder = [k for k in familie["kinder"] if k["id"] != kind]
    eintrag = next((k for k in familie["kinder"] if k["id"] == kind), {"id": kind, "name": name, "kuerzel": name[:1]})
    eintrag = {**eintrag, "name": name,
               "mensamax": {"projekt": konto.projekt, "einrichtung": konto.einrichtung, "benutzer": konto.benutzer}}
    reihenfolge = [k["id"] for k in familie["kinder"]]
    kinder.append(eintrag)
    kinder.sort(key=lambda k: reihenfolge.index(k["id"]) if k["id"] in reihenfolge else len(reihenfolge))
    speicher.familie_speichern({**familie, "kinder": kinder}, stand)
    if wochentage is not None:
        speicher.test_wochentage[kind] = list(wochentage)
