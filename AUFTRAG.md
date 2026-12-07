# Aktueller Auftrag: Familie und Zugänge in der App einrichten

**Auftrag vom 07.12.2026** (Nutzer, beim Einrichten der echten Daten auf dem Mini-PC: „und wieso geht das nun nicht über die
app? das ist hier doch mega umständlich...“, „das darf man auch über den Fernzugang...“): Familie und Quellen
(MensaMax-Kennwörter, Google-Verbindung) lassen sich auf dem Home-Lab-Server unter Profil → Familie und Quellen einrichten,
statt per SSH-Terminal, ausdrücklich auch über den Fernzugang. Grenzen: nur persönliche Elternzugänge, nie Küchentablet oder
gemeinsamer Eltern-Code; nur verschlüsselt; Kennwörter nur schreiben, nie anzeigen; Google mit dem Kopierschritt der Adresse
`127.0.0.1` in der App. Der Windows-PC bleibt bei „nur am PC selbst“. Kein Zugriff auf den Server, echte Konten oder
Zugangsdaten durch Agents. Abschluss als Draft-PR.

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
