# Aktueller Auftrag: Volle Funktionen auf dem Küchentablet

**Auftrag vom 06.12.2026** (Nutzer): In der Dashboard-Ansicht ließen sich keine Ausnahmen anlegen und kein Essen bestellen.
Auf dem Tablet soll alles möglich sein, was auch die Eltern können; nur die Ansicht ist anders, am besten über einen Knopf
„Dashboard“. Umsetzung (Empfehlung, Entscheidung vom 07.12.2026 siehe `DEVELOPMENT_GUIDELINES.md` Abschnitt 1): Das
Küchentablet behält seinen Gerätecode und darf im Alltag alles wie Eltern (Ausnahmen, Essen bestellen und abbestellen,
Termine umplanen, Abrufen); Titel privater Termine, private Gründe der Erwachsenen, Familie, Quellen, Einstellungen,
Wochenrhythmus und Codes bleiben bei den Eltern. Der Knopf „Dashboard“ schaltet die große Küchenansicht je Gerät ein und
aus. Abschluss als Draft-PR.

## Vorheriger Auftrag: Anmeldung über Cloudflare Access (Fernzugang, Schritt 3)

**Auftrag vom 06.12.2026** (Nutzer: Konzept freigegeben, ADR 0007 im Home-Lab-Repo gemergt; „mache die Anpassung bitte in einer
neuen Session“): homebase bekommt einen zweiten, getrennten Eingang für den Zugriff von unterwegs über Cloudflare Tunnel und
Access. Er prüft den Access-Nachweis selbst (PyJWT, benannte Ausnahme von „nur Standardbibliothek“), ordnet die E-Mail einem
Elternprofil zu und kennt keine Code-Anmeldung. Abmelden beendet auch die Cloudflare-Sitzung. Offline-Stand am Fernzugang nur
nach Einschalten je Browser, gelöscht bei Ablehnung durch Cloudflare, erhalten bei 5xx. Dazu: Fehlversuche je Gerät hinter Traefik,
`Secure`-Cookie, offene Bestellaufträge auch bei ausgeschaltetem Buchen nur lesend klären. Alles hinter `HOMEBASE_ACCESS`,
standardmäßig aus; vorerst nur Beispieldaten. Details: [`docs/fernzugang.md`](docs/fernzugang.md).

**Nicht in diesem Auftrag:** `cloudflared`-Stack und Docker-Netze (Schritt 4, Home-Lab), echte Daten auf dem Server (Schritt 6).

**Grenzen:** Nur Simulatoren und erfundene Daten; kein Zugriff auf Cloudflare, echte Konten oder Zugangsdaten. Abschluss als
Draft-PR mit Cross-Review-Schleife.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
