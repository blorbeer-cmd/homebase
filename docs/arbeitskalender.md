# Blocker im Arbeitskalender

Übernimmt ein Elternteil durch eine Ausnahme das Bringen oder Abholen und fällt das in seine Arbeitszeit, lädt homebase auf Wunsch seine
Arbeitsadresse zu einem neutralen Termin **„Privat – nicht verfügbar“** ein. homebase greift dafür weder auf Outlook noch auf ein Firmenkonto zu.
Auftrag des Nutzers vom 02.01.2027. Mit beiden Arbeitgebern hat er vorher von Hand geprüft, dass private Einladungen ankommen, sich verschieben
und absagen lassen.

## 1. Einrichten

1. **Recht bei Google freigeben** (einmal): In der Google Cloud Console unter „Google Auth Platform“ → „Datenzugriff“ zusätzlich den Bereich
   `https://www.googleapis.com/auth/calendar.app.created` eintragen.
2. **Google neu verbinden:** Profil → Quellen → „Neu verbinden“ und bei Google alle Häkchen setzen. Ohne das dritte Häkchen liest homebase
   weiter Termine, kann aber nicht einladen.
3. **Je Elternteil:** mit dem persönlichen Zugang Profil → Einstellungen → „Mein Arbeitskalender“: „Blocker vorschlagen“ einschalten, Adresse der
   Arbeit eintragen und festlegen, wie viele Minuten der Blocker früher beginnt und länger dauert (je 0 bis 240, Vorgabe 30 und 30). Die
   Arbeitszeit stammt aus dem Wochenrhythmus.
4. **Einmal echt ausprobieren:** Die Einladung kommt vom eigenen Google-Kalender „Privat“, nicht von der privaten Adresse. Deshalb einmal eine
   Ausnahme eintragen, in Outlook nachsehen, die Ausnahme ändern und wieder löschen.

Standardmäßig ist alles ausgeschaltet.

## 2. Was passiert

- **Vorschlagen:** In der Vorschau der Ausnahme (auch bei „Wer übernimmt?“) steht „Arbeitskalender von … blocken“ mit Haken und änderbarer Zeit:
  Bring- oder Abholzeit, minus die Minuten davor, plus die Minuten danach. Holt jemand beide Kinder zu verschiedenen Zeiten, umfasst ein Blocker
  beide. Vorgeschlagen wird nur, was vom Wochenrhythmus abweicht, in der Zukunft liegt und sich mit der Arbeitszeit überschneidet. Der Blocker wird
  nicht auf die Arbeitszeit gekürzt. Steht nicht fest, wer übernimmt, gibt es keinen Vorschlag.
- **Senden:** Erst „Speichern“ mit Haken verschickt die Einladung, wenige Sekunden später im Hintergrund. Auch am Küchentablet lässt sich der Haken
  setzen; die Adresse zeigt homebase dort nicht.
- **Ändern und absagen:** Ändert sich die Uhrzeit, verschiebt homebase den Blocker, eine von Hand geänderte Dauer bleibt. Entfällt die Aufgabe,
  übernimmt jemand anderes oder liegt der Blocker nicht mehr in der Arbeitszeit, sagt homebase ihn ab. Das gilt auch nach einer Änderung des
  Wochenrhythmus. Ein neuer Blocker entsteht nie ohne Haken. Ein Termin im Kalender oder ein gestörter Abruf ändert an Blockern nichts.
- **Ausnahme bearbeiten:** Der Blocker geht mit, auch auf einen anderen Tag: Im Arbeitskalender wird dieselbe Einladung verschoben, statt eine abzusagen und eine neue zu
  schicken. Die Vorschau nennt die bisherige Zeit, ohne Haken sagt homebase den Blocker ab.
- **Anzeige:** Unter „Ausnahmen“ steht bei der Ausnahme „Einladung gesendet“, „wird gesendet“ oder der Grund, warum es nicht ging. **„Gesendet“
  heißt nur, dass Google die Einladung angenommen hat.** Ob Outlook sie zeigt, sieht nur der Empfänger.
- **Fehler:** homebase versucht es bis zum Ende des Blockers weiter, in Abständen bis 30 Minuten. Nach drei Fehlversuchen geht einmal eine
  Pushnachricht ohne Namen und Zeiten an die Geräte der Eltern. Fehlt das Recht bei Google, nennt die Vorschau die Zeit zum Selbsteintragen.
- **Ausschalten** oder eine andere Adresse wirkt für neue Vorschläge. Schon bestätigte Blocker pflegt homebase unter der alten Adresse weiter.

## 3. Technik

- `homebase/arbeitskalender.py` (Regeln, Abgleich, Versand), Aufrufe an Google in `homebase/quellen/google_kalender.py`, Tabelle `arbeitsblocker`.
  Der Abgleich läuft nach jeder Änderung am Plan und einmal je Minute, nur im Web-Server und nur mit echten Daten.
- Das Recht `calendar.app.created` erlaubt nur Kalender, die homebase selbst angelegt hat (Google Calendar API, Stand 01/2027:
  [events.insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert),
  [calendars.insert](https://developers.google.com/workspace/calendar/api/v3/reference/calendars/insert)). Die Familienkalender kann homebase damit
  nicht ändern. Beim ersten Blocker legt homebase den Kalender „Privat“ an und erkennt ihn später an seiner Beschreibung wieder. Er erscheint nicht
  unter den Kalendern zur Auswahl.
- Jeder Blocker hat eine feste Kennung, die vor dem Senden gespeichert ist. Geht eine Antwort verloren, liest homebase zuerst nach, deshalb
  entsteht keine zweite Einladung.
- Wird der Kalender „Privat“ in Google gelöscht, legt homebase für neue Blocker einen neuen an. Blocker aus dem alten bleiben als ungeklärt sichtbar,
  bis ihre Zeit vorbei ist: homebase kann dann nicht wissen, ob sie im Arbeitskalender noch stehen. Verbindet ihr ein anderes Google-Konto, kann homebase
  alte Blocker nicht mehr ändern und sagt das.
- Dürfen mehrere verbundene Google-Konten schreiben, bleibt homebase bei dem Konto, in dem der Kalender „Privat“ schon liegt.
  Verschickte Blocker ändert und sagt es immer über das Konto ab, aus dem sie kamen.
- Wird eine Aufgabe auf eine schon vergangene Uhrzeit vorgezogen, schickt homebase die Änderung trotzdem, damit die alte Zeit im Arbeitskalender frei
  wird. Eine Einladung, die nie angekommen ist, geht nach ihrer Zeit nicht mehr hinaus.

## 4. Datensteckbrief

| Punkt | Inhalt |
|---|---|
| Zweck | Die Zeit einer außerplanmäßigen Abholung oder eines Bringens im Arbeitskalender des Elternteils blocken |
| Felder | Je Elternteil: eingeschaltet, Arbeitsadresse, Minuten davor und danach. Je Blocker: Person, Tag, Bringen oder Abholen, Uhrzeiten, Beginn und Ende, Arbeitsadresse, Stand des Versands und letzter Fehler |
| Empfänger | Google und der Arbeitgeber erhalten Titel „Privat – nicht verfügbar“, Beginn, Ende und die Arbeitsadresse, nie Kind, Grund oder Notiz. Die Arbeitsadresse sieht in homebase nur der Elternteil selbst; Person, Zeit und Stand sehen Eltern und Küchentablet |
| Ablage | `homebase.sqlite3` im Datenordner; der Termin im Google-Kalender „Privat“ und im Postfach der Arbeit |
| Löschfrist | In homebase 30 Tage nach dem Tag des Blockers, die Einstellung bis zur Änderung. Termine bei Google und in Outlook bleiben, bis ihr sie dort löscht |
| Widerruf | In der Karte ausschalten und die Adresse löschen; `python -m homebase.einrichten loeschen` entfernt Einstellung und Blocker aus homebase (verschickte Einladungen vorher durch Löschen der Ausnahmen absagen); das Recht im Google-Konto entziehen |
