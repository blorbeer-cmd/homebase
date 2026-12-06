# Aktueller Auftrag: Anmeldung über Cloudflare Access (Fernzugang, Schritt 3)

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
