# homebase als App auf dem Startbildschirm (PWA)

homebase lässt sich wie eine App installieren: eigenes Symbol, Start im Vollbild ohne Browserleiste.
Die App bleibt dieselbe Webseite; es gibt nichts Zusätzliches zu betreiben.

## Installieren

Voraussetzung ist eine Adresse mit HTTPS (der Server hinter dem Proxy) oder `localhost`. Ohne HTTPS
funktioniert homebase weiter im Browser, nur Installation und Offline-Start entfallen.

- **Android (Chrome):** Menü → „App installieren“ bzw. „Zum Startbildschirm hinzufügen“.
- **iPhone/iPad (Safari):** Teilen-Knopf → „Zum Home-Bildschirm“.
- **PC (Edge/Chrome):** Installationssymbol in der Adressleiste.

Hinter Cloudflare Access (Fernzugriff, ADR 0007 im Home-Lab-Repo) braucht auch das Manifest das
Anmelde-Cookie. Browser laden es sonst ohne Cookie, Access leitet zur Anmeldeseite um und die Installation
scheitert („kann nicht installiert werden“). Deshalb trägt der Manifest-Link `crossorigin="use-credentials"`.

## Was gespeichert wird – und was nicht

**Service Worker** (`homebase/static/sw.js`): speichert nur die Oberfläche (Startseite, CSS, JavaScript, Symbole). Diese Dateien
sind für jeden abrufbar und enthalten keine Familiendaten. Antworten der API (`/api/…`) fasst er nie an; sie tragen
`Cache-Control: no-store`.

**Letzter Stand** (`app.js`, Browserspeicher `localStorage`, Schlüssel `homebase-letzter-stand`): Nach jedem erfolgreichen
Laden von Heute, Tag und Woche merkt sich die App genau die Antwort, die der Server diesem Zugang geliefert hat
(höchstens 8 Ansichten). Der Server liefert dem Küchentablet keine Titel privater Termine und keine privaten Gründe der Erwachsenen, also liegen dort auch keine.
Entscheidung des Nutzers vom 06.12.2026: Wer Zugriff auf ein Gerät hat, sieht Kalender und Co. sowieso; deshalb gilt das für
alle Geräte. Gelöscht wird beim Abmelden, bei einer abgelaufenen Sitzung (401) und nach 7 Tagen. Zugangscodes und Sitzungen
liegen nicht darin.
Am Fernzugang über Cloudflare speichert die App nur, wenn das im Browser eingeschaltet ist; Einzelheiten in
[`docs/fernzugang.md`](fernzugang.md).

**Zeitraum und Filter in Essen** (`essen-neu.js`, Browserspeicher `sessionStorage`, Schlüssel `homebase-essen-wahl`): Zeitraum, abgewählte Kinder (nur ihre
Kennung) und abgewählte Wochentage überstehen das Neuladen der Seite. Sie gelten nur in diesem Tab und für dieselbe Anmeldung; gelöscht wird beim Abmelden,
bei einer abgelaufenen Sitzung und mit dem Schließen des Tabs. Angehakte Tage und Bestellungen liegen nicht darin.

## Ohne Netz

Ist der Server nicht erreichbar (kein Netz, Server aus, Proxy meldet 5xx), startet die Oberfläche aus dem Zwischenspeicher und
zeigt den letzten Stand der Ansicht mit Zeitpunkt: „Offline – angezeigt wird der Stand von 18:12. Aktuelle Angaben: Stand
unbekannt.“ (bei einem anderen Tag mit Datum). Er gilt nie als aktuell: Aktionen und Bestätigungen sind gesperrt, das Essen
zeigt „Stand unbekannt“ und den letzten Abruf. Gibt es für eine Ansicht keinen gespeicherten Stand, steht „Keine Verbindung.
Stand unbekannt.“. Die Sitzung lässt sich offline nicht prüfen; wer nicht mehr angemeldet ist, wird beim nächsten erfolgreichen
Abruf zur Anmeldung geleitet und der gespeicherte Stand wird gelöscht.

## Updates

Strategie „erst Netz“: Bei erreichbarem Server lädt die App Oberfläche immer vom Server (Prüfung bei jedem
Start) und aktualisiert dabei den Zwischenspeicher. Nach einem Merge auf `main` und dem automatischen
Ausliefern gibt es deshalb keine hängen gebliebene alte Version. Der Zwischenspeicher dient nur als Notnagel und enthält immer einen zusammengehörigen Satz: Ein neuer Satz ersetzt den alten erst, wenn alle Dateien vollständig geladen sind (ein abgebrochenes Update lässt den alten Satz stehen); Fehler des Browserspeichers verhindern den Start mit Netz nie;
er trägt keine Versionsnummer, die man pflegen müsste. Ändert sich die Liste der Dateien der Oberfläche
(`HUELLE` in `sw.js`), ändert sich der Service Worker, und der Browser installiert ihn neu; alte
Zwischenspeicher mit anderem Namen werden dabei gelöscht.

Eine schon offene App läuft nach einem Update zunächst mit dem alten Programm weiter, am Handy auch tagelang im Hintergrund. Beim
Zurückkehren in die App und alle fünf Minuten vergleicht sie deshalb ihre Version mit dem Server und lädt sich in Übersicht und Essen
selbst neu. Das geschieht nur, wenn dabei nichts verloren geht und der Server gerade antwortet. Nicht neu geladen wird bei

- offenem Fenster, Vorschau oder aufgeklapptem Kalender am Handy,
- angehakten Tagen, laufender Prüfung nach einer Ausnahme oder ungelesenem Ergebnis einer Bestellung,
- Schreiben in einem Textfeld oder ungespeicherten Angaben unter Profil → Familie,
- einer gesendeten Bestellung oder anderen Änderung, deren Antwort oder Ausgang noch fehlt.

Dann und in den übrigen Bereichen bleibt die Meldung „Neue Version von homebase verfügbar“ mit „Neu laden“ oben auf der Seite. Je
Version lädt sich die App höchstens einmal selbst neu.

## Symbole

Das Logo heißt „Licht an“: ein weißes h als Haus, in dessen Tür Licht brennt ([`DESIGN.md`](../DESIGN.md), Abschnitt „Logo“).
`icon.svg` (Vorlage), `icon-maskable.svg` (Vollfläche für runde/abgerundete Symbole von Android),
daraus erzeugt: `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `apple-touch-icon.png`.
Ändert sich das Symbol, die PNG-Dateien neu aus den SVGs rendern (gleiche Größen beibehalten; der Test
`tests/test_pwa.py` prüft Größen und Erreichbarkeit).

## Prüfschritte nach dem Ausliefern (Stufe 3/4, durch den Nutzer)

1. Seite am Handy über HTTPS öffnen, installieren, vom Startbildschirm starten: Vollbild, eigenes Symbol.
2. Flugmodus an, App starten: letzter Stand mit Zeitpunkt und Hinweis „Offline“, Essen als „Stand unbekannt“.
3. Flugmodus aus, „Erneut versuchen“: normale Ansicht.
4. Küchentablet: wie 1 bis 3. Nach „Abmelden“ ist der letzte Stand gelöscht (Flugmodus: nur Anmeldeseite).

Pushnachrichten empfängt derselbe Service Worker: [`docs/push.md`](push.md).
