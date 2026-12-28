# Fernzugang über Cloudflare Access

Stand 12/2026. Grundlage: ADR 0007 im Home-Lab-Repo („homebase über Cloudflare Tunnel und Access“), Schritt 3 der Umsetzung.
Dieser Teil steckt in homebase selbst. Tunnel, `cloudflared` und das Docker-Netz kommen mit Schritt 4 im Home-Lab-Repo.

**Schalter:** `HOMEBASE_ACCESS=ein`, standardmäßig aus. Ohne Schalter ändert sich für das Heimnetz nur zweierlei: Fehlversuche
zählen hinter Traefik je Gerät, und das Cookie trägt dort `Secure` (beides nur mit `HOMEBASE_PROXY`).

**Echte Daten nur auf dem Home-Lab-Server:** Mit `HOMEBASE_QUELLEN=echt` startet der Fernzugang nur mit `HOMEBASE_SERVER=ein`
und den Bedingungen der Startregel aus Schritt 6 (`docs/server-betrieb.md`: Proxy, persönliche Codes, eigener Datenträger für
Zugangsdaten); sonst verweigert homebase den Start.

## Zwei Eingänge

| Eingang | Port (Standard) | Docker-Netz (Schritt 4) | Anmeldung |
| --- | --- | --- | --- |
| intern | `HOMEBASE_PORT` (8080) | `proxy`, hinter Traefik | Codes wie bisher: persönliche Codes, Familienbildschirm |
| extern | `HOMEBASE_ACCESS_PORT` (8081) | nur `tunnel`, zusammen mit `cloudflared` | nur der Cloudflare-Access-Nachweis |

Welche Anmeldung gilt, entscheidet allein der Eingang, nie die angefragte Adresse (`Host`). Der externe Eingang:

- verlangt bei **jeder** Anfrage, auch für Startseite und Dateien, einen gültigen Nachweis in der Kopfzeile
  `Cf-Access-Jwt-Assertion`. Fehlt er oder ist er ungültig: 401 („Anmeldung abgelaufen oder nicht freigegeben“), ohne Daten
  und ohne Oberfläche. Das gilt auch, wenn Access in Cloudflare versehentlich abgeschaltet ist (fail-closed);
- kennt keine Code-Anmeldung (`/api/anmelden` → 403), keinen Familienbildschirm, kein Ändern von Codes und wertet kein Cookie
  von homebase aus;
- gilt nie als „am PC selbst“. Familie und Zugänge (Google, MensaMax) lassen sich darüber nur auf dem Home-Lab-Server
  (`HOMEBASE_SERVER=ein`) einrichten, mit dem persönlichen Elternzugang aus dem Nachweis (Entscheidung des Nutzers vom
  07.12.2026, [`server-betrieb.md`](server-betrieb.md)); sonst nie, auch solange intern noch der gemeinsame Eltern-Code gilt;
- meldet 503, solange die Schlüssel von Cloudflare nicht verfügbar sind. Die App behält dann ihren Stand als veraltet.

## Prüfung des Nachweises

`homebase/access.py` mit PyJWT und `cryptography` (ausdrückliche Ausnahme von „nur Standardbibliothek“, siehe
DEVELOPMENT_GUIDELINES Abschnitt 2):

- nur RS256, Schlüssel mit Kennung (`kid`) aus `https://<team>/cdn-cgi/access/certs`;
- Aussteller `https://<team>`, Anwendungskennung (`aud`) der Access-Anwendung, `exp`, `iat` und `nbf` sind Pflicht,
  30 Sekunden Spielraum für Uhrabweichung;
- die E-Mail-Adresse muss in `HOMEBASE_ACCESS_PERSONEN` einem Elternteil zugeordnet sein (Groß-/Kleinschreibung egal). Eine
  andere Adresse kommt nicht hinein, auch wenn Cloudflare sie durchlässt;
- Schlüsselwechsel: Bei unbekannter Kennung lädt homebase höchstens einmal pro Minute nach (in der Pause 503 statt
  „abgelehnt“), frischt stündlich auf und lehnt Schlüssel ab, die Cloudflare nicht mehr veröffentlicht. Schlägt das Auffrischen
  fehl, gelten die vorhandenen Schlüssel weiter.

## Einstellungen

| Variable | Bedeutung |
| --- | --- |
| `HOMEBASE_ACCESS` | `ein` schaltet den externen Eingang ein (ohne Angabe: aus) |
| `HOMEBASE_ACCESS_TEAM` | Teamadresse, z. B. `familie.cloudflareaccess.com` |
| `HOMEBASE_ACCESS_AUD` | Anwendungskennung (AUD-Tag) der Access-Anwendung, 64 Zeichen |
| `HOMEBASE_ACCESS_APP_AUD` | nur für den Versuch der App-Anmeldung mit Beispieldaten (Abschnitt unten): Anwendungskennung der zweiten Access-Anwendung |
| `HOMEBASE_ACCESS_PERSONEN` | JSON, E-Mail → Elternteil, z. B. `{"mama@example.org": "mama", "papa@example.org": "papa"}` |
| `HOMEBASE_ACCESS_PORT` | Port des externen Eingangs (Standard 8081, nicht gleich `HOMEBASE_PORT`) |
| `HOMEBASE_ACCESS_HOST` | Adresse des externen Eingangs (Standard wie `HOMEBASE_HOST`) |
| `HOMEBASE_PROXY` | Adresse oder Netz von Traefik (z. B. `172.18.0.0/24`): nur von dort zählen `X-Forwarded-For` und `X-Forwarded-Proto` |

Fehlerhafte Angaben verhindern den Start mit einer Meldung. Die E-Mail-Adressen erscheinen nicht in der Startausgabe.

## Versuch der App-Anmeldung

Vorbereitung für die Android-App (ADR 0009 im Home-Lab-Repo, Schritt 1), standardmäßig aus. Mit `HOMEBASE_ACCESS_APP_AUD` gilt am
externen Eingang für `/api/app` und alles darunter eine zweite Access-Anwendung mit eigener Kennung:

- Dort zählt nur der Nachweis der App. Er öffnet nichts außerhalb von `/api/app`, und der Nachweis der Web-App gilt dort nicht.
- Einzige Adresse ist `GET /api/app/versuch`. Sie nennt Person, Ausstellung und Ablauf des Nachweises, sonst nichts.
- homebase startet damit nur mit Beispieldaten, nie mit `HOMEBASE_QUELLEN=echt`.

Die Testversion der App liegt in `android/versuch/`, Aufbau und Abbau des Versuchs stehen im Home-Lab-Repo
(`docs/anleitungen/homebase-app-versuch.md`).

## Oberfläche am Fernzugang

- Keine Code-Eingabe. Läuft die Anmeldung ab, steht „Anmeldung abgelaufen oder beendet. Bitte neu anmelden.“ mit dem Knopf
  „Neu anmelden“ (öffnet die Anmeldeseite von Cloudflare), nicht „offline“.
- Die App sendet bei jedem Abruf `X-Requested-With: XMLHttpRequest`; Cloudflare antwortet bei abgelaufener Anmeldung dann mit
  401 statt mit einer Umleitung
  ([Cloudflare: Session management](https://developers.cloudflare.com/cloudflare-one/identity/users/session-management/),
  Stand 12/2026). Eine trotzdem gesendete Umleitung wird nicht verfolgt und gilt ebenfalls als Ablehnung.
- **Abmelden** löscht den gespeicherten Stand, schaltet das Speichern aus und öffnet `/cdn-cgi/access/logout`; das beendet die
  Cloudflare-Sitzung. Das geschieht auch, wenn homebase gerade nicht antwortet (z. B. 502); nur ohne Verbindung bleibt die
  Abmeldung offen.
- **Letzter Stand offline** nur, wenn unter Profil → Zugang → „Dieses Gerät“ eingeschaltet („Das ist mein Gerät: letzten Stand
  offline speichern“, standardmäßig aus). Dann wie im Heimnetz (`docs/pwa.md`): bis 7 Tage, als veraltet gekennzeichnet, auch
  nach einem Neustart ohne Netz. Gelöscht wird er beim Abmelden und sobald Cloudflare die Anmeldung ablehnt (401, 403 oder
  Umleitung zur Anmeldung), auch wenn das schon beim Laden der Seite passiert: Dann antwortet der Service Worker mit einer
  kleinen Löschseite, die den Stand sofort entfernt und erst danach zur Anmeldeseite von Cloudflare weiterleitet (Adresse
  `/?anmelden`); zusätzlich merkt er sich die Ablehnung, und die App löscht beim nächsten Start noch einmal. Beim Wiederverbinden
  fragt die App die Sitzung in jeder Ansicht ab (auch im Profil). Erkennt ein Tab die Ablehnung, verwerfen auch alle anderen offenen
  Tabs Sitzung und Stand. Planen, Wochenrhythmus und Profil sind bei einer Störung (offline, Tunnel weg, Serverfehler 5xx) gesperrt
  (mit Hinweis), bis ein danach begonnener Abruf erfolgreich war; ein zuvor begonnenes Speichern gibt nichts frei. Ungespeicherte
  Eingaben bleiben dabei stehen. Im Heimnetz gibt es diese Sperre nicht (wie bisher). Ohne Einschalten zeigt auch ein schon geöffneter Tab ohne
  Verbindung keine Familiendaten, nur „Stand unbekannt“, in jeder Ansicht (auch Planen und Wochenrhythmus; offene Dialoge
  schließen sich). Beim Einschalten behält der gerade angezeigte Stand seine Abrufzeit; älter als 7 Tage wird er nicht
  gespeichert. Serverfehler (5xx, z. B. Tunnel weg) lassen den Stand stehen. Bewusst in Kauf genommen (Entscheidung vom
  06.12.2026): Ein Widerruf wirkt erst, wenn das Gerät wieder online ist.
- Das App-Manifest wird mit Anmeldung geladen (`crossorigin="use-credentials"`), sonst blockiert Access die Installation.

## Ebenfalls in diesem Schritt

- **Offene Bestellaufträge nur lesend klären, auch bei ausgeschaltetem Buchen:** Für den Rückweg zu Windows liest homebase
  offene Aufträge bei MensaMax nach (automatisch und über `POST /api/essen/nachlesen`), auch wenn `HOMEBASE_BUCHEN` aus ist. Im
  Beispielbetrieb antwortet `POST /api/essen/nachlesen` mit 409 (nur im Lesebetrieb).
  Gesendet wird dabei nie etwas.

## Datensteckbrief (Ergänzung)

- **Empfänger neu:** Cloudflare (Tunnel und Access) sieht alle Seiten und Antworten des Fernzugangs unverschlüsselt sowie die
  E-Mail-Adressen und Anmeldezeiten der Eltern. Bei Anmeldung mit Google erfährt Google davon.
- **Einrichten über den Fernzugang** (seit 12/2026, `docs/server-betrieb.md` Abschnitt „Zugänge auf dem Server einrichten“):
  Wer Familie und Quellen über den Fernzugang einrichtet, schickt zusätzlich diese Felder durch Cloudflare: das
  **MensaMax-Kennwort** eines Kindes, den Inhalt der **Google-Client-Datei** (mit Client-Geheimnis) und die eingefügte
  Rückleitungsadresse mit dem **einmaligen Google-Code**. Cloudflare entschlüsselt die Verbindung (TLS endet dort) und könnte
  diese Werte deshalb lesen; homebase gibt sie nie zurück. Im Heimnetz über Traefik mit HTTPS gehen dieselben Werte direkt vom
  Gerät an den Server, ohne Cloudflare. Wer Cloudflare die Kennwörter nicht anvertrauen will, richtet im Heimnetz oder per SSH
  ein. Der Google-Code gilt nur einmal und nur zusammen mit dem Prüfwert, den allein der Server kennt (PKCE). Widerruf: Kennwort
  bei MensaMax ändern, Client-Geheimnis in der Google Cloud Console neu erzeugen.
- **In homebase:** Die E-Mail-Adressen stehen nur in der Einstellung `HOMEBASE_ACCESS_PERSONEN` (Server), nicht in der Datenbank
  und nicht in Protokollen. Der Nachweis wird je Anfrage geprüft und nicht gespeichert.
- **Im Browser:** wie `docs/pwa.md`, am Fernzugang nur nach Einschalten.
- **Widerruf:** Tunnel stoppen und Access-Anwendung löschen; `HOMEBASE_ACCESS` aus.

## Prüfschritte

Technisch geprüft (`tests/test_access.py`): falscher Aussteller, falsche Anwendungskennung, abgelaufener und noch nicht gültiger
Nachweis, fehlende Pflichtangaben, falsche Signatur, anderer Algorithmus (HS256, `none`), unbekannter und zurückgezogener
Schlüssel, Schlüsselwechsel, nicht verfügbare Schlüssel, nicht freigegebene Adresse; getrennte Eingänge (kein Code-Login,
kein Cookie, `Host` ohne Wirkung, Nachweis am internen Eingang ohne Wirkung); Sperre je Gerät und `Secure` hinter dem Proxy;
Startschalter. Browsertests mit einem Cloudflare-Simulator: keine Code-Anmeldung, ohne Einschalten kein gespeicherter Stand,
Stand bei 502 erhalten, bei 401 und bei Umleitung beim Laden gelöscht, Abmelden beendet die Cloudflare-Sitzung.

Auf echten Geräten (Schritt 2 und Abnahme laut ADR 0007, durch den Nutzer):

1. Am Rechner und als App auf iPhone und Android über Mobilfunk anmelden (Google und E-Mail-Code).
2. „Dieses Gerät“ einschalten, Flugmodus: letzter Stand mit Zeitpunkt, nach Neustart ebenso.
3. Anmeldung ablaufen lassen (kurze Sitzungsdauer im Versuch): „Anmeldung abgelaufen“, nicht „offline“; danach im Flugmodus keine
   Familiendaten.
4. Abmelden: Cloudflare-Anmeldeseite erscheint beim nächsten Öffnen; im Privatfenster bleibt nichts zurück.
5. Anfrage an den externen Eingang ohne Cloudflare (z. B. aus dem Docker-Netz `tunnel` mit `curl`): 401.
