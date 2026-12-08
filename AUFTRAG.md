# Aktueller Auftrag: Familie und Zugänge in der App einrichten

**Auftrag vom 07.12.2026** (Nutzer, beim Einrichten der echten Daten auf dem Mini-PC: „und wieso geht das nun nicht über die
app? das ist hier doch mega umständlich...“, „das darf man auch über den Fernzugang...“): Familie und Quellen
(MensaMax-Kennwörter, Google-Verbindung) lassen sich auf dem Home-Lab-Server unter Profil → Familie und Quellen einrichten,
statt per SSH-Terminal, ausdrücklich auch über den Fernzugang. Grenzen: nur persönliche Elternzugänge, nie Küchentablet oder
gemeinsamer Eltern-Code; nur verschlüsselt; Kennwörter nur schreiben, nie anzeigen; Google mit dem Kopierschritt der Adresse
`127.0.0.1` in der App. Der Windows-PC bleibt bei „nur am PC selbst“. Kein Zugriff auf den Server, echte Konten oder
Zugangsdaten durch Agents. Abschluss als Draft-PR.

## Vorheriger Auftrag: Essen automatisch wöchentlich bestellen

**Auftrag vom 07.12.2026** (Nutzer: „einen automatismus einbauen, dass du eben automatisch einmal die Woche für die Woche in
bspw. 4 Wochen das Essen buchst“; „Erstelle dazu bitte auch eine Konfiguration in den Einstellungen. Also ob der Automatismus
laufen soll und ggf. wie weit im Voraus“): Einmal je Woche, ab Montag 6:30 Uhr, bestellt homebase die Woche in einigen Wochen
bei MensaMax, nur an Tagen mit Kita und Essen laut Wochenrhythmus ohne Ausnahme. Nur bestellen, nie abbestellen; derselbe
geprüfte Buchungsweg wie von Hand; Preisgrenze je Essen; Ergebnis im Profil sichtbar. Einstellung im Profil (an/aus, 1 bis 8
Wochen im Voraus, Preisgrenze), standardmäßig aus, wirkt nur mit `HOMEBASE_BUCHEN=ein`. Die Dauerbestellung von MensaMax wird
nicht genutzt. Details: [`docs/mensamax-buchen.md`](docs/mensamax-buchen.md) Abschnitt 7. Nur Simulatoren und erfundene Daten.
Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
