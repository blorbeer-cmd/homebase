# Aktueller Auftrag: Abbestellen nach der Bestellfrist ohne hinterlegte Fristen

**Auftrag vom 15.12.2026** (Nutzer, nach dem Merge von PR #46: „Ich kann immer noch nicht essen abbestellen, wenn die
bestellfrist bereits erreicht ist“, „Und wenn ich gar keine frist hinterlegt habe?“): Ohne hinterlegte Bestellfrist warnt
homebase erst, nachdem MensaMax nachgefragt hat; beim erneuten Öffnen fehlte die Warnung, und MensaMax bekam wieder „Nein“.
homebase merkt sich diese Nachfrage je Kind und Tag und warnt beim nächsten Abbestellen gleich mit „Trotzdem abbestellen“. Laut
Screenshot des Nutzers fand homebase die Rückfrage im echten MensaMax gar nicht („MensaMax zeigt nach dem Senden keine Änderung“):
Sie erscheint erst nach dem langsamen Neuladen der Seite; homebase wartet dafür jetzt bis zu 10 Sekunden. Nur
Simulatoren und erfundene Daten. Abschluss als Draft-PR.

## Vorheriger Auftrag: Essen schneller bestellen und abbestellen

**Auftrag vom 14.12.2026** (Nutzer, nach Tests mit echtem MensaMax: „Mache alles auf einmal“): „null“ unter Datenstand →
MensaMax beheben; der Abruf beim Datenstand soll die angezeigte Woche abrufen; Bestellen und Abbestellen auch bei unklarem
Stand direkt anbieten (homebase liest vorher selbst nach); ein Abruf-Knopf statt einem je Kind; für beide Kinder zugleich mit
einer Bestätigung („bist du sicher“ reicht); weniger Text im Fenster „Tag bearbeiten“ (kein „bei echtem MensaMax“, keine
fehlende Abbestellfrist); Organisieren → Essen kompakter. Die Ursache von „Nicht abbestellt: MensaMax zeigt nach dem Senden
keine Änderung“ wird getrennt geklärt (braucht einen Blick in MensaMax bzw. das Protokoll auf dem Server). Nur Simulatoren und
erfundene Daten. Abschluss als Draft-PR.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
