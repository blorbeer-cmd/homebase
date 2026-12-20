# Aktueller Auftrag: Bestellprozess angleichen (Arbeitspaket 1)

**20.12.2026** · Erstes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](docs/gemeinsamer-bestellprozess.md): Unterschiede
zwischen homebase und LunchLoop vollständig analysieren und bereinigen. In homebase ändert sich dabei kein Code: Alle homebase-eigenen
Funktionen und Schutzmechanismen bleiben, Korrekturen gehen nach LunchLoop (LunchLoop PR aus demselben Auftrag). Verbleibende
Unterschiede mit Grund und der technische Plan für die Pakete 2 bis 6 stehen in [`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md)
(wortgleich in LunchLoop). Nur Simulator und erfundene Daten.

**Nachtrag 20.12.2026** (Nutzer: „Ja, mache das.“): Die zwei Korrekturen aus dem Review von LunchLoop #37 gelten auch für homebase und
werden hier übernommen: Die Klick-Diagnose nennt Skript- und Konsolenfehler der Seite nur als Fehlerart aus einer festen Liste und zählt
gesendete Anfragen auch ohne Antwort; die Löschfrist entfernt Zeilen und Ergebnis eines Auftrags nur gemeinsam, wenn keine Zeile mehr offen
ist und seine letzte Änderung älter als ein Jahr ist (zweite Review-Runde von LunchLoop #37).

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
