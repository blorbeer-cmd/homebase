# Aktueller Auftrag: Zeitraum in der Wochenliste wählen (Bestellkern 1.8.0)

**23.12.2026** · Rückmeldung des Nutzers nach dem Ausprobieren: In der Wochenliste ließen sich mehrere Wochen nur Tag für Tag wählen, und „Heute“ fehlte.
Entscheidung: Bedienung wie vorher mit Kalender, Wochenzahl, Pfeilen, „Heute“ und Filtern, nur ohne Detailtafel. Umgesetzt ist das in der gemeinsamen
Bestelloberfläche (LunchLoop PR #53); homebase übernimmt `kern-v1.8.0` als byte-gleiche Kopie und passt Einstiege und Prüfung nach einer Ausnahme an.
Sichtbar ist es nur mit `HOMEBASE_ESSEN_NEU`. Kein Eingriff in den Bestellweg. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
