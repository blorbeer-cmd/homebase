# Aktueller Auftrag: Ferienwoche mit mehreren Menüzeilen lesen

**Auftrag vom 16.12.2026** (Nutzer, nach derselben Meldung in LunchLoop: „prüfe auch direkt, ob das in homebase auch ein problem
wäre“): In den Weihnachts-Betriebsferien zeigt MensaMax je Tag „Keine Ausgabe“ in jeder Menüzeile (Kita-Essen und Tagesessen).
homebase erwartete genau eine Meldung je Tag und meldete deshalb „Seitenaufbau unbekannt“ mit Pause der Automatik. Künftig zählt die
Meldung der Kita-Zeile; weitere Meldungen müssen je einmal in anderen erkannten Menüzeilen stehen, sonst bleibt es bei „Seitenaufbau
unbekannt“. Nur erfundene Seiten und Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Vorheriger Auftrag: Abbestellen ohne erkannte Meldung nachvollziehbar machen

**Auftrag vom 16.12.2026** (Nutzer, Screenshot nach dem Deploy: „Rune: Nicht abbestellt – MensaMax zeigt nach dem Senden keine
Änderung (Frist, Guthaben oder Portalhinweis?)“ weiterhin, ohne „MensaMax fragte/zeigte“): homebase erkennt im echten MensaMax weder
Rückfrage noch Meldung. Damit die Ursache aus der Meldung selbst hervorgeht, liest homebase nach dem Klick sichtbare Fenster und
Hinweise der Seite nur zur Anzeige mit (`docs/mensamax-buchen.md`, Abschnitt 3); es klickt dabei nichts und ändert das Verhalten
sonst nicht. Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
