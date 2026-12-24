# Aktueller Auftrag: Versuch der Anmeldung für die Android-App

**24.12.2026** · Der Nutzer hat ADR 0009 im Home-Lab-Repo (kleine Android-App für die Widgets) angenommen und die Vorbereitung des Versuchs
beauftragt (Schritt 1). Dazu gehören eine Testversion der App (`android/versuch/`), die nur Anmelden, Abrufen und Erneuern über Cloudflare
prüft, und die Gegenstelle `/api/app/versuch` am externen Eingang hinter `HOMEBASE_ACCESS_APP_AUD`, standardmäßig aus und nur mit
Beispieldaten. Aufbau und Abbau beschreibt die Anleitung im Home-Lab-Repo. Änderungen bei Cloudflare gibt der Nutzer gesondert frei. Widgets,
Kopplung der Geräte und Bestellen gehören nicht dazu. Kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
