# Google-Prüfung (OAuth-Verifizierung) für homebase

Anleitung, damit Google die homebase-Anmeldung prüft. Danach fällt beim Verbinden die Warnung
„Google hat diese App nicht überprüft“ weg, und homebase darf mehr als 100 Konten verbinden (z. B. für
Freunde). Stand der Google-Vorgaben: 12/2026, Quellen am Ende.

**Wer macht was:** Alles, was in deinem Namen bei Google, Cloudflare oder YouTube eingereicht wird,
machst du selbst. Vorbereitet sind die Startseite, die Datenschutzerklärung, das Logo, alle Texte zum
Einfügen und das Drehbuch fürs Video.

## 1. Lohnt sich die Prüfung?

| Zustand | Was die Nutzer sehen | Grenzen |
|---|---|---|
| „Testen“ (Testing) | Warnung, nur eingetragene Testnutzer | Google-Verbindung läuft nach **7 Tagen** ab, dann neu verbinden |
| „In Produktion“, ungeprüft | Warnung „nicht überprüft“, einmal wegklicken | höchstens **100 Konten** insgesamt |
| „In Produktion“, geprüft | nur „Mit Google anmelden“ und die zwei Leserechte | keine |

Für die eigene Familie und ein paar Freunde reicht rechtlich „In Produktion, ungeprüft“ (Google nennt
das Ausnahme „Limited audience“ für weniger als 100 Nutzer). Die Prüfung lohnt sich, wenn die Warnung
Freunde abschrecken würde oder mehr Nutzer dazukommen. Sie kostet nichts. Für Kalender-Rechte ist keine
kostenpflichtige Sicherheitsprüfung (CASA) nötig; die gilt nur für „eingeschränkte“ Rechte wie Gmail
oder Drive.

**Sofort sinnvoll, unabhängig von der Prüfung:** Unter Google Auth Platform → Zielgruppe (Audience) auf
**„App veröffentlichen“ / „In Produktion“** stellen. Danach homebase einmal neu mit Google verbinden,
sonst läuft die bisherige Verbindung nach 7 Tagen trotzdem ab.

## 2. Welche Rechte homebase braucht

homebase fragt genau zwei Leserechte an (`homebase/quellen/google_kalender.py`) und bricht die
Einrichtung ab, wenn Google andere erteilt:

| Recht | Wofür | Warum kein kleineres |
|---|---|---|
| `calendar.calendarlist.readonly` | Liste der Kalender zum Auswählen (Profil → Familie) | kleinstes Recht für die Kalenderliste |
| `calendar.events.readonly` | Termine der gewählten Kalender lesen | `calendar.events.owned.readonly` liest nur eigene Kalender, nicht geteilte oder abonnierte (Partner, Kita); `calendar.freebusy` liefert keine Titel und Ganztagstermine; `calendar.readonly` wäre breiter |

Das ist schon minimal. Am Code muss für die Prüfung nichts geändert werden.

## 3. Vorab entscheiden: Name und Adresse

1. **Name auf dem Zustimmungsbildschirm.** Google prüft, ob der Name eine fremde Marke nachahmt. „Homebase“
   ist auch der Name eines bekannten US-Dienstes für Schichtplanung. Empfehlung: einen eindeutigeren
   Namen eintragen, z. B. **„homebase Familienplaner“**, und auf Startseite und Datenschutzerklärung
   denselben Namen verwenden (Überschrift in `website/index.html`). Google lehnt ab, wenn Name oder Logo
   auf der Startseite und im Zustimmungsbildschirm nicht übereinstimmen.
2. **Adresse der Startseite.** Sie muss öffentlich und ohne Anmeldung erreichbar sein und auf deiner
   eigenen Domain liegen. `homebase.<domain>` geht nicht, weil dort Cloudflare Access vor jeder Seite
   eine Anmeldung verlangt. Empfehlung: **`info.<domain>`** als reine Infoseite bei Cloudflare, ohne
   Verbindung zum Home-Lab-Server. Das braucht im Home-Lab-Repo eine ADR (Vorschlag: ADR 0008).

## 4. Seiten fertigmachen und veröffentlichen

Die Dateien liegen in `website/`: `index.html` (Startseite), `datenschutz.html`, `stil.css`, `icon.png`
und `logo-120.png` (Logo für Google, 120 × 120 Pixel).

1. In `index.html` und `datenschutz.html` die Platzhalter ersetzen: `[[NAME]]` (dein Name),
   `[[E-MAIL]]` (eine Adresse, die du liest; muss nicht die Google-Adresse sein) und in der
   Datenschutzerklärung `[[DATUM]]`. Ggf. den Namen aus Abschnitt 3 eintragen.
2. Datenschutzerklärung lesen und prüfen, ob sie zu deinem Betrieb passt. Sie ist ein sorgfältiger
   Entwurf, aber keine Rechtsberatung. Für eine Seite, die über rein Privates hinausgeht, kann eine
   Postanschrift (Impressum) nötig sein; das selbst prüfen.
3. Cloudflare → **Workers & Pages** → Anwendung erstellen → **Dateien per Drag & Drop hochladen**, Name
   z. B. `homebase-info`, den Inhalt des Ordners `website/` hochladen und veröffentlichen.
4. Im neuen Projekt unter **Benutzerdefinierte Domains** `info.<domain>` hinzufügen. Cloudflare legt
   den DNS-Eintrag selbst an.
5. Prüfen, am Handy ohne WLAN: `https://info.<domain>/` und `https://info.<domain>/datenschutz.html`
   öffnen sich ohne Anmeldung, hell und dunkel lesbar.

Die Beschriftungen bei Cloudflare ändern sich gelegentlich; gemeint ist jeweils das Hochladen einer
statischen Seite ohne Git-Anbindung.

## 5. Domain bei Google bestätigen

1. [Google Search Console](https://search.google.com/search-console) mit dem Google-Konto öffnen, das
   Inhaber oder Bearbeiter des Google-Cloud-Projekts ist.
2. Property hinzufügen → **Domain** → `<domain>` (ohne `info.`).
3. Google zeigt einen TXT-Eintrag (`google-site-verification=…`). Bei Cloudflare → DNS → Eintrag
   hinzufügen: Typ TXT, Name `@`, Inhalt einfügen, speichern.
4. In der Search Console „Bestätigen“. Kann einige Minuten dauern.

## 6. Branding in der Google Cloud eintragen

[Google Auth Platform → Branding](https://console.developers.google.com/auth/branding), im Projekt mit
dem homebase-Client:

| Feld | Eintrag |
|---|---|
| App-Name | `homebase Familienplaner` (oder dein Name aus Abschnitt 3) |
| Nutzer-Support-E-Mail | deine Google-Adresse (oder eine Google-Gruppe, die du verwaltest) |
| App-Logo | `website/logo-120.png` |
| Startseite | `https://info.<domain>/` |
| Datenschutzerklärung | `https://info.<domain>/datenschutz.html` |
| Nutzungsbedingungen | leer lassen (optional) |
| Autorisierte Domains | `<domain>` |
| Kontakt Entwickler | deine E-Mail-Adresse |

Unter **Clients** nur den homebase-Client behalten; alte Test-Clients löschen, die nicht mehr gebraucht
werden. Den Client für das Google-Testkonto nicht löschen, falls er in diesem Projekt liegt.

## 7. Datenzugriff (Data Access) eintragen

Google Auth Platform → **Datenzugriff** (Data Access) → „Bereiche
hinzufügen“: genau die zwei Rechte aus Abschnitt 2, sonst keine. Google zeigt sie unter „Sensible
Bereiche“. Für jedes Recht fragt Google nach einer Begründung (auf Englisch einfügen):

**`calendar.calendarlist.readonly`**

```text
homebase is a private family planner for a single household (school/daycare pick-up, lunch orders and family events). After connecting, parents see the list of their Google calendars and choose which ones homebase should use (for example "Family" and a shared daycare calendar). This scope is only used to display calendar names and IDs for that choice. homebase never modifies calendars. No narrower scope provides the calendar list.
```

**`calendar.events.readonly`**

```text
homebase reads events only from the calendars the parents selected, to show who is busy in the "Today" and "Week" views and to warn about conflicts with daycare pick-up times. It stores title, start/end, private flag, busy flag and the event link, nothing else (no description, location or guest list). homebase never creates, changes or deletes events. calendar.events.owned.readonly is not sufficient because families rely on calendars shared by the other parent and subscribed calendars (e.g. daycare), which they do not own. calendar.freebusy is not sufficient because parents need event titles and all-day events to plan pick-ups.
```

Feld „Wie wird die App genutzt“ bzw. Gesamtbeschreibung:

```text
homebase is a self-hosted family planner. Each family runs its own installation; data stays on that family's server. Google Calendar is optional and read-only. The OAuth client is an installed (desktop) client using a loopback redirect with PKCE.
```

## 8. Demo-Video aufnehmen

Google verlangt ein Video auf YouTube (Sichtbarkeit **„Nicht gelistet“**), das die Anmeldung auf Englisch
zeigt, den App-Namen im Zustimmungsbildschirm, die **Client-ID in der Adresszeile** und wofür jedes Recht
genutzt wird. Dauer 2 bis 4 Minuten reicht.

**Nur mit dem Google-Testkonto und erfundenen Daten aufnehmen**, nie mit echten Familienkalendern
(`docs/google-testkonto.md`). homebase dafür mit Beispieldaten oder einer Testinstallation starten, in
der die Familie erfundene Namen hat.

Vorbereitung:

- Bildschirmaufnahme am PC (Windows: Win + Alt + R oder OBS), Browserfenster groß, Adresszeile sichtbar.
- Im Testkonto vorher den Zugriff für homebase entfernen, damit der Zustimmungsbildschirm vollständig kommt.
- Im Testkalender zwei, drei erfundene Termine in der aktuellen Woche, z. B. „Swimming lesson“.

Drehbuch (Untertitel oder Texteinblendung auf Englisch genügen, Sprechen ist nicht nötig):

| # | Bild | Einblendung |
|---|---|---|
| 1 | Startseite `https://info.<domain>/` | „homebase – a private family planner. This video shows how it uses Google Calendar (read-only).“ |
| 2 | homebase → Profil → Quellen → „Google-Anmeldung öffnen“ | „The parent connects Google Calendar.“ |
| 3 | Google-Anmeldeseite. In der Adresszeile `&hl=en` an die Adresse anhängen und neu laden, damit Google Englisch zeigt. Langsam an die Adresszeile heranzoomen, bis `client_id=…` lesbar ist | „The OAuth client ID is visible in the address bar.“ |
| 4 | Testkonto auswählen, Zustimmungsbildschirm mit App-Namen und beiden Rechten zeigen, einige Sekunden stehen lassen, dann zustimmen | „homebase requests two read-only scopes: calendar list and events.“ |
| 5 | Rückkehr zu homebase (auf dem Server: Adresse der Seite „nicht erreichbar“ kopieren und in homebase einfügen, „Anmeldung abschließen“) | „The app completes the sign-in (installed app with loopback redirect).“ |
| 6 | Profil → Familie → Kalender auswählen: Liste der Kalender öffnen, „homebase-test“ wählen, speichern | „calendar.calendarlist.readonly: choose which calendars to use.“ |
| 7 | Abrufen, dann Ansicht „Woche“ mit den erfundenen Terminen | „calendar.events.readonly: events of the selected calendars appear in Today/Week. homebase never writes to Google Calendar.“ |
| 8 | Profil → Quellen → Trennen; dazu `myaccount.google.com/connections` mit homebase | „Access can be removed at any time.“ |

Hochladen: YouTube Studio → Hochladen → Sichtbarkeit „Nicht gelistet“ → Link kopieren.

## 9. Einreichen

1. Branding-Seite → **„Branding überprüfen“** (Verify branding). Die automatische Prüfung dauert meist
   Minuten, eine manuelle 2 bis 3 Werktage. Danach **„Branding veröffentlichen“**, innerhalb von 7 Tagen,
   sonst verfällt das Ergebnis. Während der Prüfung lässt sich das Branding nicht ändern.
2. [Prüfcenter (Verification Center)](https://console.developers.google.com/auth/verification) →
   Datenzugriff zur Prüfung einreichen: Video-Link, Begründungen aus Abschnitt 7.
3. Dauer: Google nennt bis zu 10 Werktage; mit Rückfragen auch mehrere Wochen. Rückfragen kommen per
   E-Mail an die Kontaktadressen, kurz beantworten. Häufigste Gründe für Rückfragen: Video zeigt den
   Zustimmungsbildschirm oder die Client-ID nicht, Datenschutzerklärung nennt nicht, was mit den
   Google-Daten passiert, Name oder Logo stimmen zwischen Startseite und Zustimmungsbildschirm nicht.
4. Nach der Freigabe: einmal in homebase neu verbinden und prüfen, dass keine Warnung mehr kommt.

## 10. Freunde

Die Prüfung gilt für den Google-Client, nicht für eine Adresse. Weil homebase einen Desktop-Client mit
Rückleitung an `127.0.0.1` nutzt, gilt sie überall dort, wo homebase mit diesem Client läuft:

- **Freunde auf deinem Server:** Jede Familie braucht eine eigene homebase-Installation (eigener
  Datenordner, eigene Adresse, eigene Cloudflare-Access-Regel). homebase ist für einen Haushalt gebaut;
  mehrere Familien in einer Installation gibt es nicht. Du bist dann für deren Daten verantwortlich (so
  steht es in der Datenschutzerklärung).
- **Freunde mit eigenem Server:** Sie können deinen geprüften Client mitnutzen. Google behandelt das
  Geheimnis eines Desktop-Clients nicht als vertraulich, trotzdem nur an Vertraute geben. Alle
  Verbindungen zählen dann für dein Projekt.

Wird es mehr, lohnt sich später ein Web-Client mit fester Rückleitungsadresse unter deiner Domain statt
des Einfügens der Adresse; das ist ein eigener Auftrag.

## Quellen (Stand 12/2026)

- [Google: Sensitive scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)
- [Google: Submit for brand verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/brand-verification)
- [Google: Ausnahmen von der Prüfung](https://support.google.com/cloud/answer/13464323)
- [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy)
- [Google Calendar API: Rechte](https://developers.google.com/calendar/api/auth)
- [Cloudflare: Direct Upload](https://developers.cloudflare.com/pages/get-started/direct-upload/)
