# Etappe A: Familienansicht mit Beispieldaten

Die Web-App zeigt „Heute“ und „Woche“ für die erfundene Demo-Woche vom 30. November bis
6. Dezember 2026. Sie spricht keine echten Dienste an: kein Google, kein MensaMax, kein Outlook.
Alle Namen, Termine, Guthaben und Bestellungen stehen in
[`homebase/beispieldaten/demo-woche.json`](../homebase/beispieldaten/demo-woche.json).

Diese Anleitung beschreibt den bisherigen Zugang. Für die Einrichtung von „Mein Tag“ und die
Umstellung auf zwei persönliche Logins gilt [Persönliche Zugänge](persoenliche-zugaenge.md).

## Starten

Zuerst in PowerShell zwei verschiedene, eigene Zugangscodes mit je 8 bis 200 Zeichen eingeben.
Die Eingabe ist verdeckt. Die App übernimmt die Codes aus der Umgebung dieses Terminals.

```powershell
$env:HOMEBASE_CODE_ELTERN = [pscredential]::new('homebase', (Read-Host 'Code für Eltern' -AsSecureString)).GetNetworkCredential().Password
$env:HOMEBASE_CODE_FAMILIE = [pscredential]::new('homebase', (Read-Host 'Code für Familienbildschirm' -AsSecureString)).GetNetworkCredential().Password
```

Mit Docker Desktop (empfohlen):

```powershell
docker compose up --build
```

Ohne Docker, mit der Python-Umgebung des Prototyps:

```powershell
.\.venv\Scripts\python.exe -m homebase
```

Danach im Browser `http://localhost:8080` öffnen. Die App ist nur auf diesem PC erreichbar.

Die Codes in einem neuen Terminal erneut eingeben.

**Gemeinsamen Eltern-Code vor der Umstellung ändern:** Eltern ändern den gemeinsamen Code unter „Profil“. homebase speichert
nur einen Hash (keine Klartext-Kopie) in der Datei `zugang.json` im Datenordner. Mit Docker
liegt sie im Volume `homebase-daten`; ohne Docker vorher einen Ordner außerhalb des Repos
anlegen und `HOMEBASE_DATENORDNER` darauf setzen. Ohne Datenordner ist Ändern abgeschaltet.
Nach einer Änderung gilt der neue Code, auch nach einem Neustart; der Eltern-Startcode aus der
Umgebung wird dann nicht mehr angenommen. Andere Geräte mit Eltern-Zugang werden abgemeldet.
Code vergessen: homebase beenden, nur `zugang.json` im Datenordner löschen (bei Docker: nach
`docker compose down` mit `docker compose run --rm --entrypoint rm homebase -f /daten/zugang.json`),
dann gilt wieder der Startcode. Wochenrhythmus, Ausnahmen und Einstellungen in `homebase.sqlite3`
bleiben erhalten. Nicht `docker compose down -v` verwenden: Das löscht den ganzen Datenordner. Zehn falsche Versuche sperren die Anmeldung
für zehn Minuten. Bei einer unterbrochenen Abmeldung bleibt die Ansicht gesperrt, bis der Server sie
bestätigt. Die App versucht es beim nächsten Start, beim Zurückkehren in die App und wenn das Netz zurück ist
von selbst erneut (ein Anstoß während eines laufenden Versuchs wird danach nachgeholt), außerdem über „Erneut versuchen“.
Offene Tabs desselben Browsers melden nacheinander ab, nie gleichzeitig. Verlangt der Fernzugang (Cloudflare) eine neue
Anmeldung, sagt die App das: homebase einmal im Browser öffnen und dort anmelden, dann in die App zurückkehren.

**Uhrzeit der Demo:** Die App tut so, als wäre es Montag, 30. November 2026, 7:30 Uhr, damit die
Beispieldaten immer gleich aussehen. Mit `HOMEBASE_ECHTZEIT=1` gilt die echte Uhrzeit; dann gelten
die Beispieldaten bald als veraltet und die App zeigt „Stand unbekannt“ bzw. „Mittagessen prüfen“.

## Zugänge

| Zugang | sieht | sieht nicht |
|---|---|---|
| **Eltern** | alles inklusive Preise, Guthaben, Titel vertraulicher Termine, Grund einer Ausnahme; dürfen Einstellungen ändern | – |
| **Familienbildschirm** (Küchentablet) | seit 07.12.2026 alles für den Alltag wie die Eltern (Guthaben, Preise, Notizen zu Ausnahmen der Kinder außer dem Grund einer Krankheit); als vertraulich markierte Termine nur als „Privater Termin“ mit Person | Titel vertraulicher Termine, private Gründe der Erwachsenen, Grund einer Krankheit, Familie, Quellen, Einstellungen |

Die Trennung macht der Server: Der Familienbildschirm erhält diese Angaben gar nicht erst.
Ob ein Termin vertraulich ist, kommt aus dem Kalender (in Google Kalender: Sichtbarkeit „Privat“);
in den Beispieldaten steht dafür `"vertraulich": true`. Die Angabe ist bei jedem
Termin Pflicht; fehlt sie, startet die App nicht.

## Was die Demo-Woche zeigt

| Tag | Besonderheit |
|---|---|
| Mo 30.11. | Mila „Bleibt zuhause“ (die Notiz mit dem Grund sehen nur Eltern), Essen abbestellt |
| Di 1.12. | Omi + Opa holen ab; Jonas hat 10–11 Uhr Kinderarzt → „Termin während der Kita-Zeit“; Essen „Stand unbekannt“: bei Mila Abruf fehlgeschlagen, bei Jonas Stand zu alt → „Mittagessen prüfen“ |
| Mi 2.12. | Jonas kommt erst um 9:00, Papa bringt; bei Mila „Noch kein Gericht angezeigt“ (kein Hinweis) |
| Do 3.12. | **Jonas: 14:30 Abholung offen** (Mama hat einen vertraulichen Termin im Kalender) und „Essen fehlt“ |
| Fr 4.12. | Kita geschlossen (Teamtag), kein Hinweis zum Essen; Papas Elternabend erscheint mit Titel |
| Sa/So | Familientermine; der Kalender „Omi + Opa“ ist absichtlich veraltet |

## Bedienung

Dieser Stand enthält auch Etappe B. Planen, Bestellen mit dem Simulator, „Tag bearbeiten“ und das
Termin-Menü beschreibt [`etappe-b.md`](etappe-b.md) (Abschnitt „Bedienung“).

- **Navigation:** „Übersicht“ (Unter-Reiter **Tag** | **Woche**) und „Organisieren“ (**Essen**,
  für Eltern zusätzlich Ausnahmen), **Profil** oben rechts. Am Handy mit persönlichem Zugang stehen Übersicht, Essen, Ausnahmen und Profil unten.
- Im Kopf jeder Ansicht wechseln Pfeile zum vorherigen oder nächsten Tag bzw. zur Woche; die
  Datumsauswahl springt direkt zu einem Tag oder zur Woche, die diesen Tag enthält.
- **Datenstand:** Rechts im Kopf der Übersicht steht „Stand 06:40“, die Zeit des ältesten Abrufs hinter dem Gezeigten.
  Beim Überfahren, Antippen oder per Tastatur steht dort, wann Kalender und Essen zuletzt gelesen wurden. „Veraltet: …“
  oder „Stand unklar“ mit amberfarbenem Warnzeichen heißt: Mindestens eine Angabe ist zu alt oder fehlt.
- **Profil:** Farbschema (gilt für dieses Gerät), Abmelden und für Eltern „Eltern-Code ändern“
  und die Einstellungen.
- **Organisieren → Essen:** mehrere Tage und Wochen, nur mit echten Daten. Einzelne Essen gehen über das Essenskürzel und „Tag bearbeiten“: Nach der
  Vorschau senden „Bestellen“ und „Abbestellen“ mit Beispieldaten an einen **MensaMax-Simulator**; bei MensaMax wird nichts bestellt. Ablauf und Rückmeldung: [`etappe-b.md`](etappe-b.md), Abschnitt
  „Bestellen mit Rückmeldung“.

## Familientest (Abnahmekriterium A7)

Beide Eltern machen den Test einzeln, ohne Erklärung vorab, am eigenen Handy oder Tablet. Solange
die App nur auf dem PC erreichbar ist, geht das am PC-Browser in schmaler Fensterbreite.

1. Als **Familienbildschirm** anmelden. Startseite „Heute“ ansehen.
2. Frage: „Wer holt morgen die Kinder ab und ist das Essen geregelt?“ Erwartet: Omi + Opa um
   15 Uhr; Essen ist nicht sicher, beide Kinder „Mittagessen prüfen“.
3. Frage: „An welchem Tag dieser Woche ist eine Abholung offen, welches Kind ist betroffen und
   was ist zu klären?“ Erwartet: Donnerstag, Jonas, 14:30 – Mama ist nicht verfügbar, jemand muss
   übernehmen; außerdem fehlt Jonas' Essen.
4. Ein Essenskürzel antippen. Frage: „Was bedeutet das Zeichen?“ Erwartet: Status und Gericht
   werden erklärt.
5. Abmelden, als **Eltern** anmelden, Donnerstag öffnen. Frage: „Warum ist die Abholung offen?“
   Erwartet: Grund des Termins ist sichtbar. Unter „Tag bearbeiten“ zeigt „Bestellen“ für das
   fehlende Essen zuerst eine Vorschau mit Preis (gesendet wird nur an den Simulator).

Notiert im PR je Elternteil: gefunden ja/nein, benötigte Zeit, wo gezögert wurde.

## Prüfungen

`bash scripts/qa.sh` führt alle Tests aus. Bildschirmfotos aus dem Browsertest liegen in
[`docs/screenshots/etappe-a/`](screenshots/etappe-a/).

## Grenzen von Etappe A

- Einstellungen (Grenzwerte für „zu alt“, Kita-Fristen) speichert homebase mit Datenordner
  dauerhaft in `homebase.sqlite3` (bei Docker im Volume `homebase-daten`); ohne Datenordner gelten
  sie bis zum Neustart.
- Ausnahmen, Wochenrhythmus und Bestellen mit dem Simulator: siehe [`etappe-b.md`](etappe-b.md).
  Echtes Bestellen bei MensaMax, Push und echte Datenquellen folgen in späteren Etappen.
- Vor der Umstellung teilen sich beide Eltern einen Code. Den Gerätecode des Familienbildschirms
  legt weiterhin der Start fest.
- Die Beispieldaten sind keine neue Datenquelle; ein Datensteckbrief entsteht mit Etappe C.
