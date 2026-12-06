# homebase als App auf dem Startbildschirm (PWA)

homebase lässt sich wie eine App installieren: eigenes Symbol, Start im Vollbild ohne Browserleiste.
Die App bleibt dieselbe Webseite; es gibt nichts Zusätzliches zu betreiben.

## Installieren

Voraussetzung ist eine Adresse mit HTTPS (der Server hinter dem Proxy) oder `localhost`. Ohne HTTPS
funktioniert homebase weiter im Browser, nur Installation und Offline-Start entfallen.

- **Android (Chrome):** Menü → „App installieren“ bzw. „Zum Startbildschirm hinzufügen“.
- **iPhone/iPad (Safari):** Teilen-Knopf → „Zum Home-Bildschirm“.
- **PC (Edge/Chrome):** Installationssymbol in der Adressleiste.

## Was zwischengespeichert wird – und was nicht

Der Service Worker (`homebase/static/sw.js`) speichert **nur die Oberfläche**: Startseite, CSS,
JavaScript, Symbole. Diese Dateien sind für jeden abrufbar und enthalten keine Familiendaten.

**Nie** zwischengespeichert werden Antworten der API (`/api/…`): Essen, Abholung, Termine, Guthaben,
Rollen, Anmeldung. Sie kommen immer frisch vom Server und tragen `Cache-Control: no-store`. Das gilt
auch auf dem Küchentablet; dort liegen keine vertraulichen Daten auf dem Gerät.

## Ohne Netz

Ist der Server nicht erreichbar (kein Netz, Server aus, Proxy meldet 5xx), startet die Oberfläche aus
dem Zwischenspeicher und zeigt „Keine Verbindung zum homebase-Server. Stand unbekannt.“ mit
„Erneut versuchen“. Es erscheint nie ein alter Stand als aktuell; „bestellt“, „nicht bestellt“ oder
Abholung werden ohne Antwort des Servers nicht angezeigt. Ein bereits geöffnetes Fenster verhält sich
wie bisher (letzter Stand, gekennzeichnet als offline).

## Updates

Strategie „erst Netz“: Bei erreichbarem Server lädt die App Oberfläche immer vom Server (Prüfung bei jedem
Start) und aktualisiert dabei den Zwischenspeicher. Nach einem Merge auf `main` und dem automatischen
Ausliefern gibt es deshalb keine hängen gebliebene alte Version. Der Zwischenspeicher dient nur als Notnagel und enthält immer einen zusammengehörigen Satz: Ein neuer Satz ersetzt den alten erst, wenn alle Dateien vollständig geladen sind (ein abgebrochenes Update lässt den alten Satz stehen); Fehler des Browserspeichers verhindern den Start mit Netz nie;
er trägt keine Versionsnummer, die man pflegen müsste. Ändert sich die Liste der Dateien der Oberfläche
(`HUELLE` in `sw.js`), ändert sich der Service Worker, und der Browser installiert ihn neu; alte
Zwischenspeicher mit anderem Namen werden dabei gelöscht.

Die vorhandene Meldung „Neue Version von homebase verfügbar“ bleibt unverändert.

## Symbole

`icon.svg` (Vorlage), `icon-maskable.svg` (Vollfläche für runde/abgerundete Symbole von Android),
daraus erzeugt: `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `apple-touch-icon.png`.
Ändert sich das Symbol, die PNG-Dateien neu aus den SVGs rendern (gleiche Größen beibehalten; der Test
`tests/test_pwa.py` prüft Größen und Erreichbarkeit).

## Prüfschritte nach dem Ausliefern (Stufe 3/4, durch den Nutzer)

1. Seite am Handy über HTTPS öffnen, installieren, vom Startbildschirm starten: Vollbild, eigenes Symbol.
2. Flugmodus an, App starten: Meldung „Stand unbekannt“, kein Essen- oder Abholstatus.
3. Flugmodus aus, „Erneut versuchen“: normale Ansicht.
4. Küchentablet: wie 1 bis 3; danach in den Browserdaten des Geräts nur Dateien der Oberfläche, keine Daten.

Nicht enthalten: Push-Benachrichtigungen (spätere Etappe, eigener Auftrag).
