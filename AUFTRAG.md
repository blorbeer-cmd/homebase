# Aktueller Auftrag: Browser für MensaMax im Image (Schritt 5, ADR 0007)

**Auftrag vom 06.12.2026** (Nutzer: „mach das“ zu den Schritten 5 bis 7 aus ADR 0007 im Home-Lab-Repo): Echte Daten sollen
auf den Home-Lab-Server. Dieser Schritt bringt Playwright und den passenden Chromium ins Image (ohne Root, schreibgeschützt,
nur `/tmp` beschreibbar) und prüft Lesen, Bestellen und Abbestellen im Image gegen ein lokales Testportal. Version, Lizenz
und Größe: [`docs/server-browser.md`](docs/server-browser.md). Der Server bleibt im Beispielbetrieb; echte Quellen folgen in
Schritt 6. Nur erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Vorheriger Auftrag: Letzten Stand offline anzeigen

**Auftrag vom 06.12.2026** (Nutzer): Ohne Netz soll die App den letzten Stand der Termine und Essensbestellungen zeigen, auf
allen Geräten (Entscheidung: die Vertraulichkeitsregel für Geräte wird dafür gelockert, weil der Zugriff auf ein Gerät ohnehin
Zugriff auf Kalender und Co. bedeutet). Der Stand steht nie als aktuell da: Zeitpunkt und „Offline“ als Text, Essen „Stand
unbekannt“, Aktionen gesperrt. Gelöscht beim Abmelden, bei 401 und nach 7 Tagen. Details: [`docs/pwa.md`](docs/pwa.md). Baut auf
PR #11 auf. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
