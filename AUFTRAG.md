# Aktueller Auftrag: Weitere Bestellungen einreihen (Bestellkern 1.16.0)

**25.12.2026** · Auftrag des Nutzers („Starte auch das einreihen“): Während eine Bestellung läuft, lassen sich weitere abschicken. Sie warten auf dem Server,
starten von selbst nacheinander und werden vor dem Senden neu geprüft. Jede ist einzeln abbrechbar; nach einer fehlenden Bestätigung hält die Reihe an, nach
einem Neustart wird nichts nachgeholt. Umgesetzt ist das im gemeinsamen Bestellkern (LunchLoop PR #65, `kern-v1.16.0`), homebase übernimmt ihn als
byte-gleiche Kopie und bindet ihn an (Rechte, Familie, „Tag bearbeiten“, Essenssymbol). Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
