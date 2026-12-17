# Aktueller Auftrag: MensaMax-Grenze von acht auf zwölf Wochen anheben

**Auftrag vom 17.12.2026, abends** (Nutzer: „Wie melde ich die Kernänderung?“, „Ja“ zum homebase-PR; Rückmeldung aus LunchLoop PR #19): LunchLoop zeigt, liest und bestellt jetzt bis zu zwölf Wochen im Voraus. Dieselbe Grenze gilt künftig im MensaMax-Kern von homebase: `abruf.MENSAMAX_MAX_WOCHEN_VORAUS` 8 → 12 (Abruf „MensaMax abrufen“ bis 13 Wochen), `automatik.WOCHEN_MAX` 8 → 12 („Wie weit im Voraus“ 1 bis 12), `buchen.offene_wochen` bis zwölf Wochen, Auswahlfelder in der Oberfläche. Wochen, die MensaMax noch nicht zeigt, bleiben „Stand unbekannt“ und werden nie bestellt. Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
