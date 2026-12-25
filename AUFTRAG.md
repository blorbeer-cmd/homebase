# Aktueller Auftrag: Fortschritt der Bestellung auch bei geschlossenem Fenster (Bestellkern 1.15.0)

**25.12.2026** · Rückmeldung des Nutzers: Wer Fenster oder App während einer größeren Bestellung schließt, sieht nur „Stand unbekannt“. Künftig zeigt Essen
eine Leiste mit Fortschritt und „Abbrechen“, auch nach dem erneuten Öffnen und auf anderen Geräten. Die Tage heißen überall „Wird bestellt“ oder „Wird
abbestellt“, bis MensaMax sie bestätigt. Umgesetzt ist das in der gemeinsamen Bestelloberfläche (LunchLoop PR #64, `kern-v1.15.0`), homebase übernimmt sie als byte-gleiche
Kopie und passt Heute, Tag und Woche an. Weitere Bestellungen einreihen (Warteschlange) ist ein eigener, späterer Auftrag. Nur Simulator und erfundene
Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
