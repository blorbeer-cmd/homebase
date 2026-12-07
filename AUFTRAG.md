# Aktueller Auftrag: Volle Funktionen auf dem Küchentablet

**Auftrag vom 06.12.2026** (Nutzer): In der Dashboard-Ansicht ließen sich keine Ausnahmen anlegen und kein Essen bestellen.
Auf dem Tablet soll alles möglich sein, was auch die Eltern können; nur die Ansicht ist anders, am besten über einen Knopf
„Dashboard“. Umsetzung (Empfehlung, Entscheidung vom 07.12.2026 siehe `DEVELOPMENT_GUIDELINES.md` Abschnitt 1): Das
Küchentablet behält seinen Gerätecode und darf im Alltag alles wie Eltern (Ausnahmen, Essen bestellen und abbestellen,
Termine umplanen, Abrufen); Titel privater Termine, private Gründe der Erwachsenen, Familie, Quellen, Einstellungen,
Wochenrhythmus und Codes bleiben bei den Eltern. Der Knopf „Dashboard“ schaltet die große Küchenansicht je Gerät ein und
aus. Abschluss als Draft-PR.

## Vorheriger Auftrag: Echte Daten auf dem Home-Lab-Server (Schritt 6, ADR 0007)

**Auftrag vom 06.12.2026** (Nutzer: „mach das“ zu den Schritten 5 bis 7 aus ADR 0007 im Home-Lab-Repo): homebase liest Google und
MensaMax auf dem Mini-PC, im Heimnetz hinter Traefik, auch vor dem Fernzugang. Umsetzung hinter dem Schalter `HOMEBASE_SERVER`
(standardmäßig aus): Startregel statt „nur localhost“ (Proxy, nur persönliche Codes, Zugangsdaten auf eigenem eingehängtem
Datenträger), Einrichtung der Zugänge per SSH (Google mit eingefügter Rückleitungsadresse), Zeitplan-Dienst (Google alle 10 Minuten,
MensaMax 6 und 14 Uhr, Sperre `abruf.allein`). `HOMEBASE_BUCHEN` bleibt aus; die erste echte Buchung macht der Nutzer. Fernzugang mit
echten Daten nur im Server-Betrieb. Details: [`docs/server-betrieb.md`](docs/server-betrieb.md). Baut auf PR #15 (Fernzugang) auf.
Stack und Anleitung für den Umzug: Home-Lab-Repo (Schritt 7). Nur erfundene Daten und Simulatoren. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
