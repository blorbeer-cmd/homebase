# Aktueller Auftrag: Fixes und Seitencheck aus LunchLoop übernehmen

**Auftrag vom 09.12.2026** (Nutzer: „Ja, mache beides“ auf den Vorschlag, Fixes und Seitencheck aus LunchLoop nach homebase zu
übernehmen; „Kann alles in einen“): homebase und LunchLoop sollen nicht auseinanderlaufen. Übernommen werden die Fixes am
gemeinsamen MensaMax-Kern aus LunchLoop PR 2 (Prüfung der Bestätigungsfrage, Stopp des ganzen Laufs nach einer unbekannten
Frage) und aus LunchLoop PR 3 (Stand `409585d`) der Seitencheck mit Pause der Automatik und der Bestandsvergleich, angepasst an
homebase (Automatik-Lauf in `server.py`, Hinweise im Profil). Nur Simulatoren und erfundene Daten. Abschluss als Draft-PR.

## Vorheriger Auftrag: Familie und Zugänge in der App einrichten

**Auftrag vom 07.12.2026** (Nutzer, beim Einrichten der echten Daten auf dem Mini-PC: „und wieso geht das nun nicht über die
app? das ist hier doch mega umständlich...“, „das darf man auch über den Fernzugang...“): Familie und Quellen
(MensaMax-Kennwörter, Google-Verbindung) lassen sich auf dem Home-Lab-Server unter Profil → Familie und Quellen einrichten,
statt per SSH-Terminal, ausdrücklich auch über den Fernzugang. Grenzen: nur persönliche Elternzugänge, nie Küchentablet oder
gemeinsamer Eltern-Code; nur verschlüsselt; Kennwörter nur schreiben, nie anzeigen; Google mit dem Kopierschritt der Adresse
`127.0.0.1` in der App. Der Windows-PC bleibt bei „nur am PC selbst“. Kein Zugriff auf den Server, echte Konten oder
Zugangsdaten durch Agents. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
