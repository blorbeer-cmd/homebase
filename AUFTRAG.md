# Aktueller Auftrag: Kein Fehlalarm der Seitenprüfung in der Weihnachtswoche (Bestellkern 1.7.1)

**23.12.2026** · homebase meldete „MensaMax hat seine Seite geändert“ und sperrte Bestellen, Abbestellen und Automatik für alle Wochen, vermutlich nur weil
die Weihnachtswoche keine Knöpfe mehr zeigt. Behoben ist das im gemeinsamen Bestellkern (LunchLoop PR #52): Vergangene Tage zählen nicht mehr mit, einzelne
Wochen ohne Knöpfe sperren nicht mehr alles, und die Meldung nennt die Woche. Bei einer echten Seitenänderung bleibt der Stopp. homebase übernimmt
`kern-v1.7.1` als byte-gleiche Kopie und berichtigt die Anleitung zur Pause. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
