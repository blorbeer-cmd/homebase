# Aktueller Auftrag: homebase auf den gemeinsamen Bestellkern umstellen (Arbeitspaket 3)

**21.12.2026** · Drittes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](docs/gemeinsamer-bestellprozess.md), Plan in
[`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md), Abschnitt 5: homebase übernimmt den Bestellkern aus LunchLoop als
byte-gleiche Kopie (`homebase/bestellkern/`, `tests/kern/`, geprüft von `scripts/kern_abgleich.py`). Die eigenen Module für Lesen,
Vorschau und Buchen werden Weiterleitungen auf den Kern, der Familienplan wird Plan-Haken, und die Steuerung der Aufträge kommt als
gemeinsame Klasse in den Kern, statt doppelt zu entstehen. Neu im Server: ungelesene Tage in einem Durchgang, Bestellen und
Abbestellen in einem Zug und „Bestellung abbrechen“. homebase bekommt keine Menüwahl: Es bestellt nur „Tagesessen Kita“, der Server
lehnt ein Menü je Tag ab. Die Oberfläche bleibt in diesem Paket unverändert (neue Ansicht: Paket 5). Rückweg ist der Rückfallstand
aus PR #63. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
