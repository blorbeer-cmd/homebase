# Aktueller Auftrag: Doppelt laufende Browsertests entfernen

**26.12.2026** · Auftrag des Nutzers („Entferne sie“) nach einem Hinweis aus dem Review von PR #98: 31 Browsertests liefen je Durchgang zweimal, weil `tests/test_push.py` und
`tests/test_entfaellt.py` ganze Testklassen aus anderen Testmodulen importierten. Jeder Test läuft jetzt einmal, ein neuer Test verhindert die Wiederholung. App und Bestellkern
bleiben unverändert. Kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
