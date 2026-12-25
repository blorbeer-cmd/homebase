# Aktueller Auftrag: Vorschau ohne „außerhalb“, kürzere Leiste (Bestellkern 1.14.0)

**25.12.2026** · Rückmeldung des Nutzers am Handy: Die Bestellvorschau soll nicht unterscheiden, ob gewählte Tage gerade zu sehen sind, und der Hinweis
„außerhalb“ in der Auswahlleiste ist missverständlich. Die Unterscheidung in der Vorschau entfällt; in der Leiste steht „✓ 10 (3)“, in Klammern die gewählten
Tage, die gerade nicht zu sehen sind. Umgesetzt ist das in der gemeinsamen Bestelloberfläche (LunchLoop PR #62, `kern-v1.14.0`), homebase übernimmt sie als
byte-gleiche Kopie. Kein Eingriff in den Bestellweg. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
