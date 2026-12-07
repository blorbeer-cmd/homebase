# Aktueller Auftrag: Volle Funktionen auf dem Küchentablet

**Auftrag vom 06.12.2026** (Nutzer): In der Dashboard-Ansicht ließen sich keine Ausnahmen anlegen und kein Essen bestellen.
Auf dem Tablet soll alles möglich sein, was auch die Eltern können; nur die Ansicht ist anders, am besten über einen Knopf
„Dashboard“. Umsetzung (Empfehlung, Entscheidung vom 07.12.2026 siehe `DEVELOPMENT_GUIDELINES.md` Abschnitt 1): Das
Küchentablet behält seinen Gerätecode und darf im Alltag alles wie Eltern (Ausnahmen, Essen bestellen und abbestellen,
Termine umplanen, Abrufen); Titel privater Termine, private Gründe der Erwachsenen, Familie, Quellen, Einstellungen,
Wochenrhythmus und Codes bleiben bei den Eltern. Der Knopf „Dashboard“ schaltet die große Küchenansicht je Gerät ein und
aus. Abschluss als Draft-PR.

## Vorheriger Auftrag: Browser für MensaMax im Image (Schritt 5, ADR 0007)

**Auftrag vom 06.12.2026** (Nutzer: „mach das“ zu den Schritten 5 bis 7 aus ADR 0007 im Home-Lab-Repo): Echte Daten sollen
auf den Home-Lab-Server. Dieser Schritt bringt Playwright und den passenden Chromium ins Image (ohne Root, schreibgeschützt,
nur `/tmp` beschreibbar) und prüft Lesen, Bestellen und Abbestellen im Image gegen ein lokales Testportal. Version, Lizenz
und Größe: [`docs/server-browser.md`](docs/server-browser.md). Der Server bleibt im Beispielbetrieb; echte Quellen folgen in
Schritt 6. Nur erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
