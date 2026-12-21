"""Gemeinsamer Bestellkern von LunchLoop und homebase (Arbeitspaket 2, docs/bestellkern-abgleich.md, Abschnitt 5).

MensaMax lesen und bedienen, Seitenprüfung, Buchungsprotokoll, Vorschau, Automatikregeln, Bestandsvergleich, Simulator und die
Prüfung bestätigter Bestellungen. Gepflegt wird der Kern nur in LunchLoop (`lunchloop/bestellkern/`); homebase übernimmt ihn
byte-gleich aus einem freigegebenen Stand (Tag `kern-vX.Y.Z`).

Regeln für Dateien in diesem Ordner:

- nur Standardbibliothek; Playwright wird erst beim Lesen geladen,
- keine Importe aus der App (tests/kern/test_grenzen.py prüft das),
- was eine App anders braucht, kommt über `app.py` (Texte), `anbieter.py` (Standardanbieter) und `schnittstellen.py`
  (Speicher, Anmeldespeicher) herein,
- jede Änderung erhöht `VERSION` und steht in `AENDERUNGEN.md`.
"""

from pathlib import Path

VERSION = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
