# Aktueller Auftrag: Echte Daten auf dem Home-Lab-Server (Schritt 6, ADR 0007)

**Auftrag vom 06.12.2026** (Nutzer: „mach das“ zu den Schritten 5 bis 7 aus ADR 0007 im Home-Lab-Repo): homebase liest Google und
MensaMax auf dem Mini-PC, im Heimnetz hinter Traefik, auch vor dem Fernzugang. Umsetzung hinter dem Schalter `HOMEBASE_SERVER`
(standardmäßig aus): Startregel statt „nur localhost“ (Proxy, nur persönliche Codes, Zugangsdaten auf eigenem eingehängtem
Datenträger), Einrichtung der Zugänge per SSH (Google mit eingefügter Rückleitungsadresse), Zeitplan-Dienst (Google alle 10 Minuten,
MensaMax 6 und 14 Uhr, Sperre `abruf.allein`). `HOMEBASE_BUCHEN` bleibt aus; die erste echte Buchung macht der Nutzer. Fernzugang mit
echten Daten nur im Server-Betrieb. Details: [`docs/server-betrieb.md`](docs/server-betrieb.md). Baut auf PR #15 (Fernzugang) auf.
Stack und Anleitung für den Umzug: Home-Lab-Repo (Schritt 7). Nur erfundene Daten und Simulatoren. Abschluss als Draft-PR.

## Vorheriger Auftrag: Browser für MensaMax im Image (Schritt 5, ADR 0007)

**Auftrag vom 06.12.2026** (Nutzer: „mach das“ zu den Schritten 5 bis 7 aus ADR 0007 im Home-Lab-Repo): Echte Daten sollen
auf den Home-Lab-Server. Dieser Schritt bringt Playwright und den passenden Chromium ins Image (ohne Root, schreibgeschützt,
nur `/tmp` beschreibbar) und prüft Lesen, Bestellen und Abbestellen im Image gegen ein lokales Testportal. Version, Lizenz
und Größe: [`docs/server-browser.md`](docs/server-browser.md). Der Server bleibt im Beispielbetrieb; echte Quellen folgen in
Schritt 6. Nur erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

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

## Vorheriger Auftrag: Letzten Stand offline anzeigen

**Auftrag vom 06.12.2026** (Nutzer): Ohne Netz soll die App den letzten Stand der Termine und Essensbestellungen zeigen, auf
allen Geräten (Entscheidung: die Vertraulichkeitsregel für Geräte wird dafür gelockert, weil der Zugriff auf ein Gerät ohnehin
Zugriff auf Kalender und Co. bedeutet). Der Stand steht nie als aktuell da: Zeitpunkt und „Offline“ als Text, Essen „Stand
unbekannt“, Aktionen gesperrt. Gelöscht beim Abmelden, bei 401 und nach 7 Tagen. Details: [`docs/pwa.md`](docs/pwa.md). Baut auf
PR #11 auf. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
