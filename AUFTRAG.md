# Aktueller Auftrag: Essen schneller bestellen und abbestellen

**Auftrag vom 14.12.2026** (Nutzer, nach Tests mit echtem MensaMax: „Mache alles auf einmal“): „null“ unter Datenstand →
MensaMax beheben; der Abruf beim Datenstand soll die angezeigte Woche abrufen; Bestellen und Abbestellen auch bei unklarem
Stand direkt anbieten (homebase liest vorher selbst nach); ein Abruf-Knopf statt einem je Kind; für beide Kinder zugleich mit
einer Bestätigung („bist du sicher“ reicht); weniger Text im Fenster „Tag bearbeiten“ (kein „bei echtem MensaMax“, keine
fehlende Abbestellfrist); Organisieren → Essen kompakter. Die Ursache von „Nicht abbestellt: MensaMax zeigt nach dem Senden
keine Änderung“ wird getrennt geklärt (braucht einen Blick in MensaMax bzw. das Protokoll auf dem Server). Nur Simulatoren und
erfundene Daten. Abschluss als Draft-PR.

## Vorheriger Auftrag: Fixes und Seitencheck aus LunchLoop übernehmen

**Auftrag vom 09.12.2026** (Nutzer: „Ja, mache beides“ auf den Vorschlag, Fixes und Seitencheck aus LunchLoop nach homebase zu
übernehmen; „Kann alles in einen“): homebase und LunchLoop sollen nicht auseinanderlaufen. Übernommen werden die Fixes am
gemeinsamen MensaMax-Kern aus LunchLoop PR 2 (Prüfung der Bestätigungsfrage, Stopp des ganzen Laufs nach einer unbekannten
Frage) und aus LunchLoop PR 3 (Stand `409585d`) der Seitencheck mit Pause der Automatik und der Bestandsvergleich, angepasst an
homebase (Automatik-Lauf in `server.py`, Hinweise im Profil). Nur Simulatoren und erfundene Daten. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
