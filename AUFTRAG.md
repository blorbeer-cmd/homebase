# Aktueller Auftrag: Essen automatisch wöchentlich bestellen

**Auftrag vom 07.12.2026** (Nutzer: „einen automatismus einbauen, dass du eben automatisch einmal die Woche für die Woche in
bspw. 4 Wochen das Essen buchst“; „Erstelle dazu bitte auch eine Konfiguration in den Einstellungen. Also ob der Automatismus
laufen soll und ggf. wie weit im Voraus“): Einmal je Woche, ab Montag 6:30 Uhr, bestellt homebase die Woche in einigen Wochen
bei MensaMax, nur an Tagen mit Kita und Essen laut Wochenrhythmus ohne Ausnahme. Nur bestellen, nie abbestellen; derselbe
geprüfte Buchungsweg wie von Hand; Preisgrenze je Essen; Ergebnis im Profil sichtbar. Einstellung im Profil (an/aus, 1 bis 8
Wochen im Voraus, Preisgrenze), standardmäßig aus, wirkt nur mit `HOMEBASE_BUCHEN=ein`. Die Dauerbestellung von MensaMax wird
nicht genutzt. Details: [`docs/mensamax-buchen.md`](docs/mensamax-buchen.md) Abschnitt 7. Nur Simulatoren und erfundene Daten.
Abschluss als Draft-PR.

## Vorheriger Auftrag: Umstellung auf Echtbetrieb

**Auftrag vom 07.12.2026** (Nutzer: „Auf dem Mini-Rechner ist alles eingerichtet und auf dem Handy läuft es auch. Ich möchte
nun direkt mit Echtdaten weitermachen, und zwar direkt alles, was geplant ist, inklusive MensaMax-Buchungen“): homebase auf dem
Home-Lab-Server ist Betriebsweg; der Windows-Prototyp wird Rückweg. Echtes Buchen schaltet der Nutzer selbst ein
(Home-Lab-Repo, `docs/anleitungen/homebase-echte-daten.md` Abschnitt 9) und macht die erste Buchung selbst. Offene Etappen aus
`docs/review-konzept.md` Abschnitt 7: Erinnerungen (Etappe D) kommen nach Entscheidung des Nutzers vom 07.12.2026 erst
später; „Abholung übernehmen“ gibt es schon über „Wer übernimmt?“ am Hinweis; der neutrale Outlook-Block (Etappe E) braucht
Schreibrechte am Google-Kalender und bleibt vorerst draußen. Kein Zugriff auf den Server,
echte Konten oder Zugangsdaten durch Agents. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
