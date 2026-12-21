# Herkunft: homebase tests/test_quellen.py @ 7183be85ea73ad5f394b61692d779ea577dc9793: zelle, woche, woche_geschlossen, MO
# Herkunft: homebase tests/test_buchen.py @ 7183be85ea73ad5f394b61692d779ea577dc9793: browser_starten
# Angepasst für LunchLoop: eigene Datei für gemeinsame Testhilfen, Pflicht-Variable <APP>_UI_PFLICHT, Speicher mit zwei Kindern (neu).
# Gemeinsam (Paket 2): liegt byte-gleich in LunchLoop und homebase; App-Spezifisches kommt aus tests/kern/app.py.
"""Gemeinsame Hilfen der Tests: erfundene Wochenseiten (Auswertung) und der Browser. Nur erfundene Daten."""

import os
import unittest
from datetime import date, timedelta

from .app import UMGEBUNG, mensamax

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover - abhängig von der Umgebung
    expect = sync_playwright = None

# In der CI sind Playwright und Microsoft Edge Pflicht; lokal werden Browsertests ohne sie übersprungen.
PFLICHT = os.environ.get(f"{UMGEBUNG}_UI_PFLICHT") == "1"

def zelle(tag: date, nummer: int, kategorie=mensamax.MENUE, klassen=("speiseplan-menue",), text=("Nudeln",), preis="3,80 €"):
    return {"id": f"td{tag:%Y%m%d}_{nummer}", "category": kategorie, "classes": list(klassen), "text": list(text), "price": preis}


def woche(*zellen, marker="tdselected", konto="Kontostand: 23,50 €"):
    return {"marker": marker, "items": list(zellen), "accounts": [konto, ""]}


def woche_geschlossen(start: date, grund="Weihnachts-Betriebsferien", tage=5, je_kopf=1, fremd=0, konto="Kontostand: 23,50 €"):
    """Woche ohne Ausgabe wie bei MensaMax: keine Menüzelle, je Tageskopf eine Meldung "Keine Ausgabe" mit Grund darunter."""
    koepfe = [{"text": f"{'Mo Di Mi Do Fr Sa So'.split()[i]}, {start + timedelta(i):%d.%m.%Y}",
               "geschlossen": [{"text": f"Keine Ausgabe {grund}".strip(), "zeile": 0}] * je_kopf} for i in range(tage)]
    return {**woche(konto=konto), "koepfe": koepfe, "fremd": fremd, "zeilen": [mensamax.MENUE, "Frühstück"]}


MO = date(2026, 11, 30)


def browser_starten(pw):
    """Microsoft Edge wie im Betrieb; lokal ersatzweise Chromium von Playwright oder ein angegebener (<APP>_TEST_BROWSER)."""
    eigener = os.environ.get(f"{UMGEBUNG}_TEST_BROWSER")
    versuche = [{"channel": "msedge"}] + ([] if PFLICHT else [{}] + ([{"executable_path": eigener}] if eigener else []))
    letzter = None
    for optionen in versuche:
        try:
            return pw.chromium.launch(**optionen)
        except Exception as fehler:  # noqa: BLE001
            letzter = fehler
    if PFLICHT:
        raise letzter
    raise unittest.SkipTest("Kein Browser startbar")


# ---------------------------------------------------------------- Speicher mit zwei erfundenen Kindern
import tempfile  # noqa: E402
from datetime import datetime  # noqa: E402

from .app import Ablage, Speicher, kind_speichern, konto, regeln  # noqa: E402

MensaMaxKonto = konto.MensaMaxKonto

JETZT = datetime(2026, 12, 3, 7, 0, tzinfo=regeln.ZEITZONE)  # Donnerstag
ANNA = MensaMaxKonto("anna", "Testprojekt", "Kita-Sonnenschein", "anna-test")
BEN = MensaMaxKonto("ben", "Testprojekt", "Kita-Sonnenschein", "ben-test")


def speicher_mit_zwei_kindern(test: unittest.TestCase) -> tuple[Speicher, Ablage]:
    """Leerer Speicher in einem Wegwerf-Ordner mit Anna und Ben (Montag bis Freitag) und erfundenen Kennwörtern."""
    ordner = tempfile.TemporaryDirectory()
    test.addCleanup(ordner.cleanup)
    speicher = Speicher(ordner.name)
    kind_speichern(speicher, "anna", "Anna", ANNA)
    kind_speichern(speicher, "ben", "Ben", BEN)
    return speicher, Ablage({ANNA.geheimnis: "kennwort-anna", BEN.geheimnis: "kennwort-ben"})
