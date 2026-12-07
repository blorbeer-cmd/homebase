# Aktueller Auftrag: Umstellung auf Echtbetrieb

**Auftrag vom 07.12.2026** (Nutzer: „Auf dem Mini-Rechner ist alles eingerichtet und auf dem Handy läuft es auch. Ich möchte
nun direkt mit Echtdaten weitermachen, und zwar direkt alles, was geplant ist, inklusive MensaMax-Buchungen“): homebase auf dem
Home-Lab-Server ist Betriebsweg; der Windows-Prototyp wird Rückweg. Echtes Buchen schaltet der Nutzer selbst ein
(Home-Lab-Repo, `docs/anleitungen/homebase-echte-daten.md` Abschnitt 9) und macht die erste Buchung selbst. Offene Etappen aus
`docs/review-konzept.md` Abschnitt 7: Erinnerungen (Etappe D) kommen nach Entscheidung des Nutzers vom 07.12.2026 erst
später; „Abholung übernehmen“ gibt es schon über „Wer übernimmt?“ am Hinweis; der neutrale Outlook-Block (Etappe E) braucht
Schreibrechte am Google-Kalender und bleibt vorerst draußen. Kein Zugriff auf den Server,
echte Konten oder Zugangsdaten durch Agents. Abschluss als Draft-PR.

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
