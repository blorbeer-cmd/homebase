# Aktueller Auftrag: Karussell beim Wischen (Bestellkern 1.13.0)

**25.12.2026** · Entscheidung des Nutzers unter drei Animationen: Beim Wischen hängt der Nachbar direkt neben dem Gezeigten und kommt schon beim Ziehen mit
herein, überall gleich. In Essen kommt das aus der gemeinsamen Bestelloberfläche (LunchLoop PR #60, `kern-v1.13.0`), in Tag, Woche, Tagesleiste und
Monatskalender aus `karussell` und `handyWischen` in `homebase/static/app.js`. Nachbartage und -wochen werden dafür kurz vorgeladen (nur im
Arbeitsspeicher). Der Wochenrhythmus im Profil behält seine bisherige Bewegung, weil dort Eingaben stehen. Kein Eingriff in den Bestellweg. Nur Simulator und
erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
