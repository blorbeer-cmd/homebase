# Google-Testkonto

Ein eigenes Google-Konto nur für Tests. Damit prüft homebase sein Lesen (und später das Schreiben
aus Etappe E) gegen das echte Google statt nur gegen den Simulator: Serientermine mit Ausnahmen,
Termine über mehrere Tage, private Termine, abgesagte Einladungen, abgesagte Serienvorkommen
(„Entfällt“), Umplanen und erneutes Lesen.

**Grenzen:** Das Testkonto enthält nur erfundene Termine und ist mit keinem Familienkonto
verbunden oder geteilt. Schreiben in die Kalender der Familie bleibt Etappe E mit eigener
Freigabe. Der Familienbetrieb (`homebase/quellen/google_kalender.py`) liest weiter nur.

## Schutzregeln (im Code erzwungen, `tests/live/google_test.py`)

1. **Nur der Testkalender:** Vor jedem Zugriff prüft der Test, dass das verbundene Konto das
   erwartete Testkonto ist und der Kalender genau „homebase-test“ heißt, dem Konto gehört und
   nicht der Hauptkalender ist. Sonst bricht er ab, ohne zu schreiben.
2. **Niemand wird benachrichtigt:** Jede Änderung geht mit `sendUpdates=none` an Google.
3. **Nur erfundene Gäste:** Adressen nur unter `example.org` (reserviert, empfängt keine Mails).
4. **Nur eigene Termine löschen:** Jeder angelegte Termin trägt eine unsichtbare Markierung.
   Aufgeräumt wird nur, was sie trägt; von Hand angelegte Termine bleiben unberührt.
5. **Nach jeder Änderung erneut lesen**, mit genau dem Lesecode des Familienbetriebs.

Die Regeln 1 bis 4 haben Offline-Tests (`tests/test_google_testkonto.py`), die bei jedem PR laufen.
Dazu gehört auch ein bereits abgesagtes Vorkommen: Google liefert es ohne Markierung, es zählt nur
über seine markierte Serie. Die Lesefunktionen von homebase (`termine_lesen`, `serie_lesen`) ändern nichts.

## Abgesagte Serienvorkommen (PR #11)

Der Test `test_abgesagtes_serienvorkommen_entfaellt` sagt je ein Vorkommen von drei Serien ab (eine
normale, eine private, eine mit nur einem Termin) und liest mit dem Lesecode des Abrufs
(`termine_lesen`, `abruf.abgesagte_vorkommen_lesen`). Geprüft wird: Das Vorkommen erscheint als
„Entfällt“ mit Datum und Uhrzeit, nicht als Termin; der Titel stammt von der Serie; ein privates
Vorkommen bleibt vertraulich; ohne bekannten Titel gilt „Termin“ und vertraulich.

Welche Felder Google tatsächlich liefert, steht nicht verbindlich in der Dokumentation. Der Test
schreibt sie deshalb bei jedem Lauf ins Protokoll (nur Feldnamen und „ja/nein“, keine Inhalte), in
Zeilen `[Google liefert für abgesagtes Vorkommen …]` und `[Ergebnis] …`. **Beim ersten echten Lauf
hier eintragen, was dort steht** (noch nicht gelaufen, Stand 12/2026). Erwartet laut Google-Dokumentation:
`id`, `status: cancelled`, `recurringEventId`, `originalStartTime`; Titel und Sichtbarkeit nur unzuverlässig.

## Einrichtung (einmalig, durch den Nutzer)

1. **Google-Konto anlegen,** nur für homebase-Tests. Kein Familienmitglied als Kontakt, keine
   Freigaben von oder zu Familienkalendern.
2. **Testkalender anlegen:** Im Testkonto unter „Weitere Kalender“ einen neuen Kalender mit dem
   Namen `homebase-test` erstellen. In dessen Einstellungen die **Kalender-ID** notieren
   (endet auf `@group.calendar.google.com`).
3. **Google-Cloud-Projekt** (eigenes, nicht das des Pilots) mit diesem Konto anlegen und die
   **Google Calendar API** aktivieren.
4. **Google Auth Platform** (in der Cloud Console; früher „OAuth-Zustimmungsbildschirm“). Die Bereiche
   heißen dort Branding, Zielgruppe, Clients und Datenzugriff:
   - **Branding:** App-Name (z. B. „homebase-test“) und Kontaktadressen eintragen.
   - **Zielgruppe:** Typ „Extern“, das Testkonto als Testnutzer eintragen.
   - **Datenzugriff:** die Bereiche `https://www.googleapis.com/auth/calendar.events` (Termine lesen
     und bearbeiten) und `https://www.googleapis.com/auth/calendar.calendarlist.readonly`
     (Kalenderliste lesen) hinzufügen.
5. **Client anlegen** (Bereich „Clients“): Typ **Desktop-App**. Das **Client-Geheimnis wird nur
   einmal beim Anlegen angezeigt**: sofort die JSON-Datei herunterladen und an einem sicheren Ort
   **außerhalb des Repos** aufbewahren (sie gehört zum Testprojekt, nicht zur Familie). Sie wird für
   die Erneuerung des Zugangs gebraucht (siehe unten). Ging sie verloren, im Client ein neues
   Geheimnis anlegen.
6. **Zugang direkt an GitHub übergeben** (im Repo-Ordner, mit angemeldetem `gh`). Der Zugang
   erscheint dabei nie auf dem Bildschirm; der Befehl verweigert die Ausgabe ins Terminal:

   ```bash
   python -m tests.live.google_test zugang --client client_secret_….json \
     | gh secret set HOMEBASE_GOOGLE_TEST_ZUGANG --repo blorbeer-cmd/homebase
   gh secret set HOMEBASE_GOOGLE_TEST_KALENDER --repo blorbeer-cmd/homebase   # Kalender-ID eingeben
   gh secret set HOMEBASE_GOOGLE_TEST_KONTO --repo blorbeer-cmd/homebase      # Adresse des Testkontos
   ```

   Im Browser **nur mit dem Testkonto** anmelden und beide Rechte erlauben. Die Anmeldung zeigt
   einen Warnhinweis „nicht geprüft“; über „Erweitert“ fortfahren.
7. **Ersten Lauf starten:** GitHub → Actions → „Google-Testkonto“ → „Run workflow“. Danach läuft
   der Test jede Nacht. Solange die Secrets fehlen, wird der nächtliche Lauf übersprungen; ein
   Handstart meldet dann einen Fehler.

## Status „Test“ oder „In Produktion“ und was das für den nächtlichen Lauf bedeutet

Eine neue App steht in der Google Auth Platform (Bereich „Zielgruppe“) im Status **„Test“**
([Google Cloud Hilfe](https://support.google.com/cloud/answer/15549945?hl=en), Stand 12/2026).

| Status | Wirkung auf den Zugang | Aufwand |
|---|---|---|
| **Test** (Standard) | Der Zugang **verfällt nach etwa 7 Tagen**. Danach schlagen die Tests mit „Google-Zugang abgelaufen oder widerrufen“ fehl; der nächtliche Lauf wird rot. | Alle 7 Tage erneuern (siehe unten). |
| **In Produktion** | Der Zugang verfällt nicht nach 7 Tagen. Google verlangt dafür im Bereich „Branding“ **öffentlich erreichbare Adressen für Startseite und Datenschutzerklärung**. Ohne sie lässt sich die App nicht auf „In Produktion“ stellen und bleibt im Status „Test“. | Einmalig zwei Seiten bereitstellen. |

Die Seiten gehören nicht zu homebase und enthalten keine Daten (ein Absatz genügt: nur ein
Testkonto, nur erfundene Termine). Ob und wo der Nutzer sie veröffentlicht, entscheidet er; homebase
selbst wird dadurch nicht erreichbar. Wer das nicht möchte, bleibt im Status „Test“ und erneuert
den Zugang. Der nächtliche Lauf ist dann nur in den ersten Tagen nach der Erneuerung grün.

**Zugang erneuern** (am PC des Nutzers, nur das Secret `HOMEBASE_GOOGLE_TEST_ZUGANG` ändert sich):

```bash
python -m tests.live.google_test zugang --client client_secret_….json \
  | gh secret set HOMEBASE_GOOGLE_TEST_ZUGANG --repo blorbeer-cmd/homebase
```

Im Browser wieder nur mit dem Testkonto anmelden. Danach unter Actions „Google-Testkonto“ von Hand
starten. Die Secrets für Kalender und Konto bleiben unverändert. Ein abgelaufener Zugang ist kein
Fehler im Code, nur ein Hinweis zum Erneuern.

## Datensteckbrief

| | |
|---|---|
| Zweck | Lesen und Schreiben von homebase gegen das echte Google prüfen |
| Felder | Nur erfundene Termine, die der Test anlegt (Titel mit „(erfunden)“, Zeiten, Gäste unter `example.org`, Sichtbarkeit) |
| Empfänger | GitHub Actions dieses Repos; Ergebnisse im Lauf-Protokoll ohne Zugangsdaten |
| Ablage | Zugang (Client und Refresh-Token), Kalender-ID und Kontoadresse nur als GitHub-Secrets. Nie im Repo, nie im Chat, nie in Logs. Die Client-Datei liegt beim Nutzer außerhalb des Repos |
| Löschfrist | Jeder Lauf löscht seine Termine am Ende; Reste abgebrochener Läufe beim nächsten Lauf |
| Widerruf | Im Testkonto unter „Drittanbieter-Apps“ den Zugriff entfernen, die drei Secrets löschen und die Client-Datei vernichten |
