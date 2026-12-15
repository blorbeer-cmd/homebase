# Aktueller Auftrag: Abbestellen ohne erkannte Meldung nachvollziehbar machen

**Auftrag vom 16.12.2026** (Nutzer, Screenshot nach dem Deploy: „Rune: Nicht abbestellt – MensaMax zeigt nach dem Senden keine
Änderung (Frist, Guthaben oder Portalhinweis?)“ weiterhin, ohne „MensaMax fragte/zeigte“): homebase erkennt im echten MensaMax weder
Rückfrage noch Meldung. Damit die Ursache aus der Meldung selbst hervorgeht, liest homebase nach dem Klick sichtbare Fenster und
Hinweise der Seite nur zur Anzeige mit (`docs/mensamax-buchen.md`, Abschnitt 3); es klickt dabei nichts und ändert das Verhalten
sonst nicht. Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Vorheriger Auftrag: Ausnahme für beide Kinder eintragen

**Auftrag vom 15.12.2026** (Nutzer: „bei ausnahmen eintragen sollte man auch ‚beide‘ auswählen können, nicht nur ein Kind“):
Im Formular „Ausnahme eintragen“ ist „Wer?“ ein Kästchen je Kind, auch mehrere ankreuzbar (Nutzer: „eher so, dass die kinder
anklickbar sind? … checkboxen“). Eine Vorschau
und ein Speichern legen je Kind eine eigene, einzeln löschbare Ausnahme an, alle oder keine, und eine Wiederholung legt nichts doppelt
an. Nur Simulatoren und erfundene Daten. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
