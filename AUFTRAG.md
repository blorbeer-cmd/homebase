# Aktueller Auftrag: Essen automatisch wöchentlich bestellen

**Auftrag vom 07.12.2026** (Nutzer: „einen automatismus einbauen, dass du eben automatisch einmal die Woche für die Woche in
bspw. 4 Wochen das Essen buchst“; „Erstelle dazu bitte auch eine Konfiguration in den Einstellungen. Also ob der Automatismus
laufen soll und ggf. wie weit im Voraus“): Einmal je Woche, ab Montag 6:30 Uhr, bestellt homebase die Woche in einigen Wochen
bei MensaMax, nur an Tagen mit Kita und Essen laut Wochenrhythmus ohne Ausnahme. Nur bestellen, nie abbestellen; derselbe
geprüfte Buchungsweg wie von Hand; Preisgrenze je Essen; Ergebnis im Profil sichtbar. Einstellung im Profil (an/aus, 1 bis 8
Wochen im Voraus, Preisgrenze), standardmäßig aus, wirkt nur mit `HOMEBASE_BUCHEN=ein`. Die Dauerbestellung von MensaMax wird
nicht genutzt. Details: [`docs/mensamax-buchen.md`](docs/mensamax-buchen.md) Abschnitt 7. Nur Simulatoren und erfundene Daten.
Abschluss als Draft-PR.

## Vorheriger Auftrag: Volle Funktionen auf dem Küchentablet

**Auftrag vom 06.12.2026** (Nutzer): In der Dashboard-Ansicht ließen sich keine Ausnahmen anlegen und kein Essen bestellen.
Auf dem Tablet soll alles möglich sein, was auch die Eltern können; nur die Ansicht ist anders, am besten über einen Knopf
„Dashboard“. Umsetzung (Empfehlung, Entscheidung vom 07.12.2026 siehe `DEVELOPMENT_GUIDELINES.md` Abschnitt 1): Das
Küchentablet behält seinen Gerätecode und darf im Alltag alles wie Eltern (Ausnahmen, Essen bestellen und abbestellen,
Termine umplanen, Abrufen); Titel privater Termine, private Gründe der Erwachsenen, Familie, Quellen, Einstellungen,
Wochenrhythmus und Codes bleiben bei den Eltern. Der Knopf „Dashboard“ schaltet die große Küchenansicht je Gerät ein und
aus. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
