# Aktueller Auftrag: Automatik lässt abbestellte Tage aus

**30.12.2026** · Entscheidung des Nutzers („Das sollte auch in homebase so laufen“) zu LunchLoop PR #79: Tage, die über die App abbestellt wurden, bestellt die Automatik nicht wieder, bis sie
dort wieder bestellt sind. In Essen steht dazu nichts, die Regel gehört in die Erklärung zur Automatik. Sie kommt aus dem gemeinsamen Kern (1.24.0) als byte-gleiche Kopie. Baut auf PR #108
auf. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
