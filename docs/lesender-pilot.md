# Lesender Pilot: echte Daten nur lesen

homebase kann den Google-Kalender und den MensaMax-Bestellstand **lesen** und zeigt sie in „Heute“,
„Woche“ und „Essen“. homebase ändert dabei nichts: Es bestellt nichts, bestellt nichts ab und
ändert keinen Termin. Bestellen und Abbestellen laufen standardmäßig nur über den Simulator mit
Beispieldaten. Echtes Bestellen und Abbestellen bei MensaMax (vorgezogene Etappe E) ist ein eigener
Schalter, standardmäßig aus: Abschnitt „Bestellen und Abbestellen bei MensaMax“ unten.

## Entscheidungen (01.12.2026, Nutzer)

| Frage | Entscheidung |
|---|---|
| Wo läuft homebase? | Zuerst **lokal auf dem Windows-PC**. Echte Daten bleiben auf diesem PC. Abweichend von E3 vorerst ohne Home-Lab-Server; festgehalten als ADR im Home-Lab-Repo. |
| Google-Zugang | **Google Calendar API** mit OAuth und zwei reinen Leserechten: Termine lesen und Kalenderliste lesen (für die Auswahl in den Einstellungen). Freiwillig seit 01/2027 ein drittes Recht nur für einen eigenen Kalender ([`arbeitskalender.md`](arbeitskalender.md)). |
| Einstellungen | Kinder, Personen, Kalender und MensaMax-Konten pflegt ihr unter **Profil → Kinder und Erwachsene**, die Google-Verbindung unter **Profil → Google Kalender**. Kennwörter und die Google-Verbindung lassen sich auf dem Windows-PC **nur direkt am PC** einrichten (`http://localhost`), auf dem Home-Lab-Server auch in der App ([`server-betrieb.md`](server-betrieb.md)). |
| MensaMax-Zugang | Lesecode aus dem Prototyp, gehärtet (L15), mit **Playwright** und Microsoft Edge. Playwright braucht nur der Lesedienst. |
| Zugangsdaten | Nur im Windows-Anmeldespeicher, unter eigenen Namen `homebase/ordner-…/…`. Der Teil `ordner-…` ist eine zufällige Kennung des Datenordners: Jeder Datenordner hat eigene Zugänge, Trennen und Widerruf betreffen nur ihn. Ein neuer oder zweiter Datenordner wird deshalb neu eingerichtet. Nie im Repo, nie in der Familiendatei. Eine Dateiablage (`HOMEBASE_GEHEIMORDNER`) lehnt homebase unter Windows ab. |

## So funktioniert es

```text
Aufgabenplanung ──► python -m homebase.abruf google|mensamax ──► homebase.sqlite3 ◄── homebase (Webansicht)
                         │ nur lesen                                (Datenordner)        zeigt den letzten Stand
                         ├─ Google Calendar API (Termine)
                         └─ MensaMax über Edge (Bestellstand, Guthaben)
```

- Der **Abruf** läuft getrennt von der Webansicht. Läuft er nicht, wird der Stand nach den
  Grenzwerten aus den Einstellungen „veraltet“ bzw. „Stand unbekannt“ (Kalender nach 15 Minuten,
  MensaMax nach 30 Stunden; E4).
- Ein Fehler betrifft nur den Kalender bzw. das Kind und die Woche, in der er auftritt. Er erscheint
  als „Stand unbekannt“, nie als „keine Termine“, „nicht bestellt“ oder „kein Angebot“.
- Ist ein Termin eines Kalenders nicht lesbar, ist nur **seine Woche** (bei mehrtägigen Terminen alle
  seine Wochen, Montag bis Sonntag) „Stand unbekannt“. Ist sein Ende nicht lesbar oder fehlt es
  (bei ganztägigen Terminen), gelten alle Wochen ab seinem Beginn bis zum Ende des Abrufzeitraums als
  unbekannt, weil er so lange dauern könnte. Das Enddatum ganztägiger Termine ist wie bei Google
  exklusiv: Ein Termin mit Ende am Montag belegt noch die Woche davor. Der übrige Zeitraum gilt weiter, die lesbaren
  Termine werden gespeichert, der Abruf meldet „Stand unbekannt für einzelne Wochen“ (Rückgabewert 1).
  Lässt sich bei einem unlesbaren Termin gar kein Datum erkennen, kann homebase keine Woche benennen:
  Dann gilt der Abruf als unvollständig, der letzte vollständige Stand bleibt gespeichert und der
  ganze Kalender zeigt „Stand unbekannt“.
- Wird einem Kalender ein anderer Google-Kalender oder Zugang zugeordnet oder einem Kind ein anderes
  oder kein MensaMax-Konto, ist der Stand sofort „unbekannt“, bis die neue Quelle gelesen wurde.
  Ergebnisse der alten Zuordnung erscheinen nicht mehr. Dasselbe gilt nach „Trennen“ oder einer
  neuen Google-Verbindung unter demselben Namen.
- Lässt sich eine Menüzelle im Speiseplan keiner Zeile zuordnen, zeigt dieser Tag „Stand
  unbekannt“, nie „kein Angebot“ oder „nicht bestellt“.
- Findet homebase auf der MensaMax-Seite keine Menüzellen, keine Bestellmarkierung oder die Zeile
  „Tagesessen Kita“ nicht, oder lässt sich eine Menüzelle keinem Tag der Woche zuordnen, gilt die
  ganze Woche als „Stand unbekannt“ (L15). Ist an einem Tag ein
  anderes Menü als „Tagesessen Kita“ ausgewählt, ist der Tag ebenfalls „Stand unbekannt“.
- Ausnahme Schließzeiten (geklärt 12/2026): Zeigt MensaMax eine Woche ohne Menüzellen, aber unter jedem
  Tageskopf von Montag bis Freitag genau eine sichtbare Meldung „Keine Ausgabe“ (z. B. „Weihnachts-Betriebsferien“) in der
  Zeile „Tagesessen Kita“, gilt die Woche als „kein Angebot“. Meldungen in weiteren Menüzeilen (z. B. „Tagesessen“, seit
  12/2026) zählen nicht mit, solange jede genau einer anderen erkannten Zeile gehört. In der App heißt der Status dann „Keine Ausgabe (Grund)“, ohne Bestellknopf; ist
  der Stand veraltet, zeigt sie nur „Stand unbekannt“. Fehlt die sichtbare Meldung an
  einem Tag, steht eine Meldung ohne eindeutigen Tag oder passt ein Tageskopf nicht zur Woche, bleibt es bei
  „Stand unbekannt“.
- Termine: ab dem Montag der laufenden Woche für den eingestellten **Abrufzeitraum** (Standard
  12 Monate), Serien aufgelöst, abgesagte Termine entfallen (zu einzelnen abgesagten Serienvorkommen siehe
  unten „Entfällt“). Außerhalb des Zeitraums ist der Stand
  „unbekannt“, nie „keine Termine“. Termine, die
  in Google als **privat** markiert sind (Sichtbarkeit „privat“ oder „vertraulich“), und Termine
  ohne lesbaren Titel erscheinen auf dem Familienbildschirm als „Privater Termin“ (Ergänzung zu E2).
  Gäste werden über ihre E-Mail-Adresse einer Person oder einem Kind zugeordnet; wer abgesagt hat,
  zählt nicht. Ändert ihr E-Mail-Adressen oder die Person eines Kalenders, gelten die gespeicherten
  Termine bis zum nächsten Abruf als „Stand unbekannt“, weil ihre Zuordnung veraltet sein kann.
- **Entfällt (abgesagte Serienvorkommen):** Löscht ihr ein einzelnes Vorkommen einer Google-Serie,
  zeigt homebase es als Ausnahme: „Entfällt: <Titel> (15:00)“ in der Tagesansicht (auch unter „Tag
  bearbeiten“) und kurz in der Wochenansicht, immer als Text. Der Abruf nutzt dafür `showDeleted=true`
  und merkt sich nur Einträge mit Status „cancelled“, Serienkennung und Originalzeitpunkt. Sie sind
  **keine Termine**: kein Konflikt, keine Anwesenheit, nicht umplanbar. Ein gelöschter Einzeltermin
  erscheint weiterhin nirgends. Fehlt der Titel im abgesagten Vorkommen, nimmt homebase den Titel der
  Serie (andere Vorkommen im Abruf, sonst einmal je Serie eine lesende Anfrage `events.get`, höchstens 20
  je Abruf). Ist die Sichtbarkeit der Serie nicht zu klären (Google garantiert bei Absagen nur Kennung
  und Originalzeitpunkt) oder der Titel unbekannt, steht dort „Entfällt: <Titel>“ bzw. „Entfällt: Termin“
  nur für Eltern; der Familienbildschirm zeigt „Privater Termin entfällt“, nie den Titel. Bei Abruffehler, unklarer Woche, außerhalb des abgerufenen
  Zeitraums, veraltetem Kalenderstand oder offline angezeigtem Stand gibt es keine „Entfällt“-Aussage;
  ebenso, wenn Google dieselbe Termin-Kennung zugleich bestätigt und abgesagt liefert (Kalender unklar).
- Bekannte Einschränkung: Liest homebase sowohl den Familienkalender als auch einen persönlichen
  Kalender, in dem dieselbe Einladung als Kopie liegt, erscheint der Termin zweimal (mit doppeltem
  Hinweis). Das Zusammenführen folgt in einem eigenen PR.
- **Abrufzeitraum** (Profil → Erweitert, nur im Lesebetrieb sichtbar): 2 Wochen, 1, 3, 6 oder
  12 Monate, Standard 12 Monate. Die Monate sind Kalendermonate ab dem Montag der laufenden Woche: Ab
  Montag, 30.11., reicht „1 Monat“ bis einschließlich 29.12., „12 Monate“ bis 29.11. des Folgejahres. Er gilt für die geplante Aufgabe, den Kommandozeilen-Abruf und
  „Kalender abrufen“ ab dem nächsten Abruf. Jeder Abruf holt den ganzen Zeitraum: Ein Familienkalender
  hat auch mit einzeln aufgelösten Serien nur einige hundert bis wenige tausend Termine im Jahr
  (Google liefert 250 je Seite), das sind wenige Anfragen und nur Sekunden. Ein Aufteilen in einen
  häufigen Nah- und einen seltenen Fernabruf ist deshalb nicht nötig. Bricht ein Kalender die
  Obergrenze von 10 000 Terminen bzw. 50 Seiten, endet sein Abruf mit „Stand unbekannt“ und dem Hinweis,
  den Zeitraum zu verkürzen.
- **Abrufe beim Datenstand:** Der Abrufknopf neben „Stand 06:40“ im Kopf der Übersicht ruft Kalender und die gezeigten
  Wochen aus MensaMax ab. Ein Tipp auf „Stand …“ öffnet das Fenster mit beiden Abrufen einzeln. Beide Knöpfe
  haben je einen eigenen Lade- und Ergebnistext. Im Beispielbetrieb sind sie deaktiviert. Die
  Abrufe sind auch direkt bei unklarem Stand verfügbar (siehe „Neu abrufen“ unten).
  - **„Kalender abrufen“** (früher „Jetzt abrufen“): liest die Google-Kalender sofort, damit ein gerade
    angelegter Termin erscheint. Der Knopf zeigt „Wird abgerufen …“, das Ergebnis steht als Text darunter
    („Kalender abgerufen um 07:05 Uhr“ oder „… mit Problemen“), danach lädt die Ansicht neu. Läuft schon ein
    Abruf (Webansicht, geplante Aufgabe oder Kommandozeile), erscheint sofort eine Meldung statt einer
    Wartezeit; höchstens ein Abruf je Minute.
  - **„MensaMax abrufen“** mit Auswahl **Zeitraum** (1, 2, 4 oder 13 Wochen = alles Abrufbare) ab der
    laufenden Woche; unter Organisieren → Essen liest das Aktualisieren-Symbol oben den dort angezeigten
    Zeitraum. Der Abruf dauert (Browser, Sekunden bis eine Minute je Woche) und läuft deshalb **im Hintergrund**: Der Server antwortet sofort („läuft“), die
    Webansicht fragt den Stand alle 1,5 Sekunden ab und zeigt den Fortschritt als Text („Kind 1 von 2,
    Woche 3 von 4 …“). **Abbrechen** beendet den Lauf nach der gerade gelesenen Woche; nicht gelesene
    Wochen bleiben auf ihrem bisherigen Stand (sie werden weder „unbekannt“ noch „nicht bestellt“).
    Das Ergebnis steht als Text („MensaMax um 07:05 Uhr abgerufen für 4 Wochen ab 14.12.2026“,
    „… mit Problemen“ oder „… abgebrochen: 3 von 8 Kind-Wochen gelesen“), danach lädt die Ansicht neu.
    Wer die Seite während des Abrufs neu lädt, sieht ihn weiterlaufen. Wahl des Verfahrens: Eine
    blockierende Anfrage wie beim Kalender würde bei einer langsamen Anmeldung in MensaMax
    Zeitüberschreitungen von Browser und Proxy riskieren und die Seite blockieren.
  - **„Neu abrufen“** neben „Mittagessen prüfen“ / „Stand unbekannt“ (Hinweislisten in Heute, Tag und
    Woche, im Essens-Detailfenster und unter „Tag bearbeiten → Mittagessen“): liest genau dieses
    **Kind und die Woche dieses Tages** neu (andere Kinder und Wochen bleiben unberührt). Das Ergebnis
    steht als Text am selben Ort (auch in Heute, Tag und Woche am angeklickten Kind und Tag, wenn der Hinweis nach dem Abruf verschwindet), danach zeigt die Ansicht den neuen Stand. Bei einem Kalender mit
    unbekanntem Stand (Tag, Woche, „Tag bearbeiten → Termine“) steht dort „Kalender abrufen“. Für
    vergangene oder zu weit entfernte Wochen und solange ein Essensauftrag noch geklärt wird, gibt es
    den Knopf nicht. Läuft schon ein Abruf, ist der Knopf inaktiv und nennt den Grund als Text.
  - Das Küchentablet hat dieselben Knöpfe wie die Eltern (seit 07.12.2026); ohne Anmeldung lehnt der
    Server mit 401 ab, im Beispielbetrieb mit 409.
- **MensaMax-Abruf, Regeln des Servers** (`POST /api/quellen/mensamax/abrufen` mit `woche`, optional
  `anzahl` und `kind`; `POST /api/quellen/mensamax/abbrechen` mit der `nr` des angezeigten Laufs (ein Tab mit veralteter Anzeige beendet so nie einen neueren Lauf, sonst 409); Status `GET /api/quellen/mensamax/abruf`):
  - **Erlaubte Wochen:** die laufende Woche (Berliner Zeit) und die folgenden **12 Wochen**
    (`MENSAMAX_MAX_WOCHEN_VORAUS`), also höchstens 13 Wochen. Die Grenze wurde am 17.12.2026 von 8 auf 12 Wochen angehoben
    (LunchLoop zeigt zwölf Wochen; Wochen, die MensaMax noch nicht zeigt, bleiben „Stand unbekannt“); der Lesedienst
    blättert je Woche eine Seite weiter, ein Lauf über 13 Wochen und zwei Kinder dauert einige Minuten
    (deshalb gibt es den Abbruch). Vergangene Wochen und alles darüber hinaus lehnt der Server mit einer
    verständlichen Meldung ab (400); auch die **letzte** gelesene Woche muss im Bereich liegen, der
    Server kürzt nie stillschweigend. `anzahl` ist eine ganze Zahl von 1 bis 13, `kind` ein Kind mit
    MensaMax-Konto; andere Werte und unbekannte Felder ergeben 400. Das Datum wird als `JJJJ-MM-TT`
    streng geprüft; der Server liest die Woche des Datums (Montag bis Sonntag).
  - **Sperre und Drosselung:** dieselbe Sperre wie bei der Kommandozeile und beim Kalenderknopf; läuft
    schon ein Abruf, erscheint sofort eine Meldung (409) statt einer Wartezeit. Höchstens ein
    MensaMax-Abruf je Minute (429). Das Küchentablet hat den Knopf wie die Eltern; ohne Anmeldung 401,
    im Beispielbetrieb 409.
  - **Unklare Woche:** Zeigt MensaMax für die Woche keine lesbaren Menüzellen (z. B. weil der
    Speiseplan noch nicht veröffentlicht ist **oder** weil sich die Seite geändert hat), ist die ganze
    Woche „Stand unbekannt“ – nie „nicht bestellt“ oder „kein Angebot“. Homebase kann beide Fälle von außen nicht
    unterscheiden und behauptet deshalb nichts über den Grund: Das Ergebnis nennt „Stand unbekannt“ mit
    der Fehlermeldung. Ein Fehler betrifft nur seine Woche und sein Kind; andere Wochen bleiben
    unverändert. Ändert sich die Zuordnung eines Kindes während des Abrufs, wird nichts gespeichert.
  - **Fehlende Programme:** Fehlen Playwright oder pywin32, meldet der Knopf das sofort und mit dem
    Befehl `python -m pip install -r requirements.txt`; ebenso der Kommandozeilen-Abruf
    `python -m homebase.abruf mensamax` vor dem Lesen. Ist Microsoft Edge nicht installiert, steht
    „Browser für MensaMax nicht startbar. Ist Microsoft Edge installiert?“ im Ergebnis.
  - Der geplante Abruf (`python -m homebase.abruf mensamax`) bleibt unverändert: laufende und nächste Woche.
- In der Webansicht steht unter dem Datenstand „Echte Daten · nur lesen“. Bestell-, Abbestell- und
  Umplanen-Knöpfe fehlen; der Server lehnt diese Aktionen im Lesebetrieb zusätzlich ab. Mit
  `HOMEBASE_BUCHEN=ein` erscheinen die Bestell- und Abbestellknöpfe für MensaMax (nicht fürs Umplanen
  von Terminen), siehe nächster Abschnitt.

## Bestellen und Abbestellen bei MensaMax (vorgezogene Etappe E, Schalter)

**Standardmäßig aus, auf dem PC nicht einschalten.** Betriebsweg ist seit 07.12.2026 homebase auf dem
Home-Lab-Server (`docs/server-betrieb.md`). Echtes Buchen (`HOMEBASE_BUCHEN=ein` zusammen mit
`HOMEBASE_QUELLEN=echt`) wird nur dort eingeschaltet, in der Reihenfolge der [Home-Lab-Anleitung, Abschnitt 9](https://github.com/blorbeer-cmd/Home-Lab/blob/main/docs/anleitungen/homebase-echte-daten.md#9-buchen-einschalten-erst-wenn-du-es-willst).
Im lesenden Piloten auf dem PC bleibt es aus: Der Server antwortet auf Bestellen und Abbestellen mit 409
und die Oberfläche zeigt keine Knöpfe. Der Windows-Prototyp „Familienmensa“ ist nur noch Rückweg. Es bucht
nie mehr als eine Stelle: Alle prüfen vor dem Klick den Zustand in MensaMax (nichts doppelt), stimmen sich
aber nicht untereinander ab.

**Wo?** Organisieren → Essen (einzelne Tage und Zeiträume, mehrere Kinder), „Tag bearbeiten“ und per
Tipp auf das Essens-Symbol („Bestellen“ bzw. „Abbestellen“ je Kind oder für beide, danach eine Bestätigung im
selben Fenster; bei unklarem Stand liest homebase die Woche vorher selbst bei MensaMax). Eltern und Küchentablet (seit 07.12.2026, gleiche Vorschau und Bestätigung); ohne Anmeldung 401.

**Ablauf und Zustände** stehen in `docs/mensamax-buchen.md`. Kurz: Vorschau mit Kind, Tagen, Preis und
Frist, Bestätigen, dann sendet homebase nur diese Tage, liest jeden Tag bei MensaMax erneut und meldet
je Kind und Tag „gebucht“, „nicht gebucht“ (mit Grund) oder „unklar“. Gebucht heißt: MensaMax zeigt den
Zielzustand. Was nach einem Abbruch offen bleibt, liest homebase nach (automatisch bei Start und
Abrufen, auch per `POST /api/essen/nachlesen`); es wird nie automatisch erneut gesendet. Offene Tage
stehen als „Stand unbekannt“.

**Grenzen:** automatische Aufteilung in bis zu 40 Essen je Browserlauf. Nur
„Tagesessen Kita“ mit Menüzelle und Preis (das Gericht darf noch fehlen); keine Änderung, wenn Preis, Zustand oder
Seitenaufbau nicht zur bestätigten Vorschau passen; Guthaben, Fristen und Sperren entscheidet
MensaMax (dann steht „nicht gebucht“ mit dem Hinweis, dort zu prüfen).

## Wem gehört ein Termin?

| Kalender | Zuordnung |
|---|---|
| Familienkalender | Die eingeladenen Gäste, erkannt an den E-Mail-Adressen der Personen und Kinder. Ohne erkannte Gäste gehört der Termin niemandem: Er wird angezeigt, löst aber keinen Konflikt aus. |
| Persönlicher Kalender | Die Person, der der Kalender gehört. Hat der Termin erkannte Gäste, zählen diese (die Organisatorin steht bei Google dann meist selbst in der Gästeliste). |
| Großeltern | Die Person des Kalenders, sonst wie oben. |

Wer abgesagt hat, zählt nicht, auch nicht als Besitzerin bzw. Besitzer eines persönlichen
Kalenders. Die eigene Antwort im eigenen Kalender erkennt homebase auch ohne hinterlegte
E-Mail-Adresse (Google markiert sie dort als „self“). Unbekannte Adressen werden weder zugeordnet
noch gespeichert. Kinder
ohne Google-Konto bekommen eine eigene Adresse (z. B. einen Mail-Alias), damit Kindertermine im
Familienkalender zugeordnet werden.

## Familie und Google Kalender im Profil

Unter Profil → „Kinder und Erwachsene“ steht eine Liste aller Kinder, Erwachsenen und gemeinsamen Kalender mit
einem Status als Text (z. B. „Kennwort fehlt“, „Google nicht verbunden“). Ein Eintrag öffnet seine
eigene Seite mit eigenem „Speichern“. Unter Profil → „Google Kalender“ steht die Google-Verbindung (nur Eltern):

- **Kinder:** Name, Kürzel, E-Mail-Adressen, MensaMax-Konto (Projekt, Einrichtung, Benutzer) und
  am PC das MensaMax-Kennwort. Ein, zwei oder bis zu sechs Kinder sind möglich. Ein neues Kind hat
  zunächst an keinem Tag Kita; den Wochenrhythmus unter „Profil → Wochenrhythmus“ pflegen. Ein MensaMax-Konto
  gehört genau einem Kind. Wird ein Konto entfernt und wieder zugeordnet, zeigt homebase „Stand
  unbekannt“, bis es neu gelesen wurde.
- **Erwachsene:** Name, Rolle (Elternteil oder Großeltern), E-Mail-Adressen. Mindestens ein
  Elternteil. Bei jeder Person stehen ihre eigenen Kalender („Kalender zuordnen“): Name, Art und
  welcher Google-Kalender gelesen wird. Wird eine Person entfernt, entfallen ihre Kalender mit.
  „Gehört zu“ ordnet einen Kalender einer anderen Person zu oder macht ihn zum gemeinsamen Kalender;
  er behält dabei seine Kennung in homebase.
- **Gemeinsame Kalender:** Familienkalender, deren Termine den eingeladenen Personen gehören. Auch
  hier lässt sich über „Gehört zu“ eine Person wählen; der Kalender steht danach bei ihr.
- **Google-Kalender wählen:** Ist Google verbunden, lädt die Seite die Liste aller Kalender, die
  das Google-Konto sieht, und bietet sie zur Auswahl an; homebase liest trotzdem nur die
  zugeordneten. Ohne Verbindung lässt sich die Kalender-ID eintragen.
- **Google-Zugänge (Quellen):** Client-Datei von Google auswählen, „Mit Google verbinden“, dann den Link zur
  Google-Anmeldung öffnen und die Häkchen setzen (zwei Leserechte, das dritte nur für Blocker im Arbeitskalender). „Trennen“ entfernt den Zugang. Zeigt die
  Seite „bitte neu verbinden“, gehört der gespeicherte Zugang nicht zu dieser Datenbank (ältere
  Version, neuer Datenordner): Der Abruf meldet dann „Stand unbekannt“ und liest nichts, bis der
  Zugang neu verbunden ist.
- **Entfernen** eines Kindes, einer Person oder eines Kalenders (auch eines eigenen Kalenders einer Person) zeigt vorher die Folgen
  (Wochenrhythmus, Ausnahmen, offene Bring- und Abholdienste, nicht mehr gelesene Kalender) und
  speichert erst nach „So entfernen“ (beim eigenen Kalender einer Person: „So speichern“). Jede
  weitere Änderung verwirft diese Bestätigung. Bei Kindern und Personen prüft zusätzlich der Server,
  dass sich die Folgen seit der Vorschau nicht geändert haben; bei Kalendern zeigt nur die
  Oberfläche die Vorschau.
- Bedient wird je Eintrag; jedes „Speichern“ sendet die ganze Familie mit Prüfung des Stands und
  speichert sie in `homebase.sqlite3`. Die Familiendatei liefert nur die Startwerte.
  Ungespeicherte Eingaben bleiben beim Wechsel zwischen Einträgen erhalten (Liste: „Nicht
  gespeichert“). Hat ein anderes Gerät den Eintrag inzwischen geändert, speichert homebase nicht
  darüber; „Verwerfen“ lädt den aktuellen Stand. Hat ein anderes Gerät nur einen anderen Eintrag
  gespeichert, lädt „Speichern“ den aktuellen Stand, behält die Eingaben und bittet, erneut zu
  speichern. Während des Speicherns ist der Eintrag nur lesbar.
- Ist der Windows-Anmeldespeicher nicht lesbar, zeigt die Liste bei Kalendern „Google: Stand
  unbekannt“ statt „Google nicht verbunden“; neu verbinden ist dann nicht nötig.
- Zugänge (Kennwort, Google) nimmt der Server nur an, wenn die Anfrage vom PC selbst kommt
  (Absender 127.0.0.1 und Adresse `localhost`). Gespeicherte Kennwörter zeigt homebase nie an, nur
  „gespeichert“ oder „fehlt“.

Die Befehle unten (`python -m homebase.einrichten …`) bleiben als Alternative bestehen.

## Einrichtung auf dem Windows-PC

Voraussetzung: Python 3.12 und die Pakete aus `requirements.txt` (wie beim Prototyp), Microsoft Edge.

### 1. Ordner und Familiendatei

1. Einen Datenordner außerhalb des Repos anlegen, z. B. `%LOCALAPPDATA%\homebase`.
   Dieser Ordner gehört danach nur dem Lesebetrieb: Ohne `HOMEBASE_QUELLEN=echt` (Beispieldaten)
   startet homebase mit ihm nicht, damit die echte Familie nie im Beispielbetrieb oder im Heimnetz
   erscheint. Für die Beispieldaten einen anderen Datenordner verwenden. Umgekehrt lassen sich
   Kennwörter und der Google-Zugang nur im Lesebetrieb einrichten, nie mit den Beispieldaten.
2. `homebase\beispieldaten\familie-vorlage.json` dorthin als `familie.json` kopieren und anpassen:
   - `personen[].emails` und optional `kinder[].emails`: E-Mail-Adressen, über die Einladungen
     zugeordnet werden.
   - `kalender[].google_id`: Kennung des Kalenders (Google Kalender → Einstellungen des Kalenders →
     „Kalender integrieren“ → „Kalender-ID“). Für den Hauptkalender eines Kontos ist das die
     E-Mail-Adresse. Die Kalender der anderen Personen müssen für das lesende Konto mindestens mit
     „Alle Termindetails sehen“ freigegeben sein.
   - `kalender[].google_konto` (optional): eigener Name, falls Kalender über zwei Google-Konten
     gelesen werden; Standard ist `standard`.
   - `kinder[].mensamax`: Projekt, Einrichtung und Benutzername wie bei der Anmeldung in MensaMax.
   - Wochenrhythmus wie in Etappe B. Essen und Termine gehören nicht in die Datei; sie kommen nur
     aus dem Abruf.
3. Die Datei enthält echte Namen: Sie bleibt im Datenordner und wird nie ins Repo kopiert
   (`.gitignore` schließt `familie.json` zusätzlich aus).

### 2. Google-Zugang (einmalig)

1. In der Google Cloud Console ein eigenes Projekt anlegen und die **Google Calendar API**
   aktivieren.
2. OAuth-Zustimmungsbildschirm: Typ „Extern“, eigene Adresse als Testnutzer. Als Bereiche
   `https://www.googleapis.com/auth/calendar.events.readonly` (Termine lesen) und
   `https://www.googleapis.com/auth/calendar.calendarlist.readonly` (Kalenderliste lesen), für Blocker im Arbeitskalender zusätzlich
   `https://www.googleapis.com/auth/calendar.app.created` ([`arbeitskalender.md`](arbeitskalender.md)).
   Danach den Veröffentlichungsstatus auf **„In Produktion“** stellen. Im Status „Testing“ läuft
   der Zugang nach 7 Tagen ab, dann zeigt homebase „Stand unbekannt“ und verlangt eine neue
   Einrichtung ([Google Cloud Hilfe](https://support.google.com/cloud/answer/15549945?hl=en),
   Stand 12/2026). Weil die App nicht von Google geprüft ist, zeigt die Anmeldung einen
   Warnhinweis; für die eigene Familie über „Erweitert“ fortfahren. Die Cloud Console heißt dort
   inzwischen „Google Auth Platform“ (Branding, Zielgruppe, Clients, Datenzugriff); „In Produktion“
   verlangt URLs für Startseite und Datenschutzerklärung, sonst bleibt es beim Status „Test“ (Zugang
   verfällt nach etwa 7 Tagen). Beide Seiten liegen im Repo unter `seite/`; Schritte zum
   Veröffentlichen und Umstellen: [`google-produktion.md`](google-produktion.md).
3. Anmeldedaten → „OAuth-Client-ID“ → Typ **Desktop-App** → JSON herunterladen.
4. In PowerShell im Repo-Ordner:

   ```powershell
   $env:HOMEBASE_DATEN = "$env:LOCALAPPDATA\homebase\familie.json"
   $env:HOMEBASE_DATENORDNER = "$env:LOCALAPPDATA\homebase"
   python -m homebase.einrichten google --client "$HOME\Downloads\client_secret_….json"
   ```

   Der Browser öffnet die Google-Anmeldung. Beide Leserechte erlauben, das dritte ist freiwillig. homebase prüft, dass
   Google keine anderen Rechte erteilt hat, und speichert den Zugang im
   Windows-Anmeldespeicher. Danach die heruntergeladene JSON-Datei löschen.

**Noch zu prüfen bei der Einrichtung:** Die Angaben zu Google (Bereiche
`calendar.events.readonly` und `calendar.calendarlist.readonly`, Kalenderliste über
`calendarList`, Rückleitung an `127.0.0.1` mit PKCE, Feld
`visibility` mit den Werten `private` und `confidential`) stammen aus der Google-Dokumentation
nach Wissensstand 06/2026; die Seiten waren bei der Umsetzung am 01.12.2026 nicht erreichbar.
Steht das Projekt im Status „Testing“, laufen Refresh-Tokens nach Googles Dokumentation nach 7
Tagen ab; dann meldet der Abruf „Google-Zugang abgelaufen“ und die Einrichtung muss wiederholt
werden. Abhilfe: App auf „In Produktion“ stellen (ohne Überprüfung durch Google, Warnhinweis bei
der Zustimmung bestätigen).

### 3. MensaMax-Kennwort (einmalig)

```powershell
python -m homebase.einrichten mensamax
```

Fragt je Kind das Kennwort ab (Eingabe unsichtbar) und speichert es unter `homebase/ordner-…/mensamax/…` im
Windows-Anmeldespeicher. Der Name ist eine Prüfsumme aus Projekt, Einrichtung und Benutzer. So passt
jede Angabe, auch mit Umlauten, und der Benutzername steht nicht im Eintrag. Der Prototyp nutzt eigene
Einträge und bleibt unberührt.
`python -m homebase.einrichten status` zeigt nur, ob Zugänge vorhanden sind, nie die Werte.

### 4. Erster Abruf und Start

```powershell
python -m homebase.abruf alle
$env:HOMEBASE_QUELLEN = "echt"
$env:HOMEBASE_CODE_ELTERN = "…"; $env:HOMEBASE_CODE_FAMILIE = "…"
python -m homebase
```

Der Abruf nennt je Kalender die Anzahl der Termine und je Kind und Woche „gelesen“ oder den
Fehler, nie Titel oder Gerichte. `python -m homebase.abruf protokoll` zeigt die letzten Abrufe.
homebase ist im Lesebetrieb nur auf diesem PC erreichbar. Ist `HOMEBASE_HOST` auf etwas anderes
als `127.0.0.1` oder `localhost` gesetzt, startet homebase im Lesebetrieb nicht. Einzige Ausnahme ist
der Home-Lab-Server mit `HOMEBASE_SERVER=ein` und den Bedingungen aus [`server-betrieb.md`](server-betrieb.md)
(hinter Traefik, persönliche Codes, Zugangsdaten auf eigenem Datenträger).

### 5. Abruf planen (Windows-Aufgabenplanung)

- Google alle 10 Minuten: `python -m homebase.abruf google` (liest den Zeitraum aus den Einstellungen; ein
  neuer Termin erscheint spätestens nach 10 Minuten oder sofort mit „Kalender abrufen“)
- MensaMax z. B. täglich 6:00 und 14:00 Uhr: `python -m homebase.abruf mensamax` (laufende und nächste
  Woche; eine gerade gebuchte oder weiter vorn liegende Woche holt „MensaMax abrufen“ in der Webansicht)

Beide Aufgaben brauchen dieselben Umgebungsvariablen `HOMEBASE_DATEN` und `HOMEBASE_DATENORDNER`
und laufen nur, wenn der PC an ist und der Nutzer angemeldet ist (Anmeldespeicher). Zwei Abrufe
gleichzeitig verhindert homebase. Ein Abruf mit Fehler endet mit einem Rückgabewert ungleich 0
(Bedeutung der Werte: `python -m homebase.abruf` ohne Befehl).

### Widerruf und Löschen

1. `python -m homebase.einrichten loeschen` entfernt jeden Zugang dieses Datenordners aus dem
   Anmeldespeicher (alle Einträge `homebase/ordner-…/…`, auch früher zugeordnete) und alle abgerufenen
   Daten samt Protokoll aus `homebase.sqlite3`. Läuft gerade ein Abruf, löscht der Befehl nichts
   und meldet das; danach erneut ausführen. Eine gerade wartende Einrichtung (Google-Anmeldung auf
   der Webseite, `einrichten google` oder die Kennworteingabe von `einrichten mensamax`) verwirft
   ihren Zugang danach, statt ihn zu speichern.
   In der Einstellungsseite macht „Trennen“ auch eine noch wartende Google-Anmeldung ungültig.
2. Im Google-Konto unter „Sicherheit → Drittanbieter-Apps mit Kontozugriff“ den Zugriff des
   eigenen Projekts entfernen.
3. Wer alles entfernen will, löscht zusätzlich den Datenordner (Familiendatei, Planungsdaten).

## Datensteckbrief: Google Kalender

| Punkt | Inhalt |
|---|---|
| Zweck | Termine der Familie und der Erwachsenen für „Heute“ und „Woche“, Konflikte mit Abholung und Kita-Zeit |
| Felder | Je Termin (bis zu 12 Monate im Voraus, siehe Löschfrist): Titel, Beginn und Ende bzw. Datum (ganztägig), Kennzeichen für eine nicht festgelegte Endzeit, Kalender, zugeordnete Personen und Kinder (aus Gast-E-Mails), privat ja/nein, beschäftigt ja/nein, Link zu Google. Je abgesagtem Serienvorkommen („Entfällt“): Titel (der Serie, sonst „Termin“), Datum und Uhrzeit des ausgefallenen Vorkommens, Kalender, privat ja/nein; gleiche Löschfrist wie Termine. Gespeicherte Kennung ist ein Hash, nicht die Google-Kennung. Nicht gespeichert: Beschreibung, Ort, Gästeliste, E-Mail-Adressen fremder Gäste. Je Kalender: Abrufzeit, Zeitraum, Montage der Wochen mit unlesbaren Terminen, letzter Fehler |
| Empfänger | Eltern: alles. Familienbildschirm: private Termine nur als „Privater Termin“ mit Person, private abgesagte Serienvorkommen nur als „Privater Termin entfällt“, keine Links und Kennungen privater Termine (andere Termine mit Link und Kennung zum Umplanen, seit 07.12.2026). Niemand außerhalb des PCs |
| Ablage | `homebase.sqlite3` im Datenordner auf dem Windows-PC. Zugang (Client und Refresh-Token) nur im Windows-Anmeldespeicher |
| Löschfrist | Nur der letzte Stand des eingestellten Abrufzeitraums (ab laufender Woche, bis zu 12 Monate, auch Titel persönlicher Kalender, nur lokal auf dem PC); jeder erfolgreiche Abruf ersetzt ihn, auch Wochen mit unlesbaren Terminen werden neu bewertet. Entfernt oder ändert ihr die Zuordnung eines Kalenders, werden seine gespeicherten Termine sofort gelöscht; liefert ein Kalender nur noch Fehler oder ruht der Abruf, spätestens ein Jahr nach dem letzten erfolgreichen Abruf (auch ohne weitere Abrufe, solange homebase läuft). Abrufprotokoll (Zeit, Kalender, Anzahl, Fehlerart) 1 Jahr (E7) |
| Widerruf | `python -m homebase.einrichten loeschen` und Zugriff im Google-Konto entfernen (siehe oben) |

## Datensteckbrief: Familie und Zuordnung

| Punkt | Inhalt |
|---|---|
| Zweck | Wer zur Familie gehört und welche Kalender und MensaMax-Konten homebase liest |
| Felder | Namen und Kürzel der Kinder, Namen und Rolle der Personen, E-Mail-Adressen für die Zuordnung von Einladungen, Kalendernamen und Google-Kalender-IDs, MensaMax-Projekt, -Einrichtung und -Benutzer. Freiwillig je Kind eine Farbe und ein kleines Foto (192 × 192 Punkte, im Browser zugeschnitten; das Original und seine Zusatzdaten wie Ort und Gerät werden nicht gesendet). Kennwörter und Google-Zugang nur im Windows-Anmeldespeicher |
| Empfänger | Nur Eltern (Einstellungsseite). Der Familienbildschirm (Küchentablet) sieht Namen, Kürzel, Farbe und Foto der Kinder, keine Adressen, IDs oder Konten |
| Ablage | Familiendatei (Startwerte) und `homebase.sqlite3` im Datenordner auf dem Windows-PC |
| Löschfrist | Solange die Familie homebase nutzt; entfernte Kinder und Personen erscheinen nicht mehr, ihre Planungsdaten bleiben bis zum Löschen des Datenordners gespeichert. Farbe und Foto eines entfernten Kindes löscht homebase sofort (Sicherungen des Datenordners enthalten sie bis zu deren Ablauf) |
| Widerruf | „Foto entfernen“ beim Kind, Einträge in der Einstellungsseite entfernen bzw. Datenordner löschen |

## Datensteckbrief: MensaMax

| Punkt | Inhalt |
|---|---|
| Zweck | Bestellstand des Mittagessens je Kind und Tag für „Essen fehlt“ und „Mittagessen prüfen“, Guthaben für die Eltern |
| Felder | Je Kind und Tag: Status (bestellt, nicht bestellt, kein Angebot oder unbekannt), Gericht, Preis, Abrufzeit, Hinweis bei unbekanntem Stand. Je Kind: Guthaben mit Abrufzeit. Zeitraum der gespeicherten Stände: die Wochen, die ein Abruf gelesen hat – geplant die laufende und die nächste Woche, per „MensaMax abrufen“ ein gewählter Zeitraum (1 bis 13 Wochen, bis 12 Wochen nach der laufenden Woche) für alle Kinder oder per „Neu abrufen“ für ein Kind und eine Woche; ein abgebrochener Abruf speichert nur die gelesenen Wochen; ein neuer Abruf ersetzt den Stand der gelesenen Woche, ältere Abrufe bleiben im Verlauf (siehe Löschfrist). Hinweise des Bestandsvergleichs (Kind, Datum, Art, kurzer Text mit Datum und gegebenenfalls Preis, gesehen ja/nein; `docs/mensamax-buchen.md` Abschnitt 7) und die Pause nach einer geänderten Seite (Beginn und fehlende Seitenteile, ohne Kinderdaten). Nicht gespeichert: Kennwort, Seiteninhalte, Bildschirmfotos |
| Empfänger | Eltern und Küchentablet (seit 07.12.2026): alles |
| Ablage | `homebase.sqlite3` im Datenordner auf dem Windows-PC. Kennwort nur im Windows-Anmeldespeicher, Benutzername in der lokalen Familiendatei |
| Löschfrist | Verlauf aller Abrufe (Status, Gericht, Preis, Guthaben), Hinweise des Bestandsvergleichs (auch gesehene) und Abrufprotokoll 1 Jahr, danach automatisch gelöscht (E7): bei jedem Abruf und, solange homebase läuft, stündlich auch ohne Abrufe |
| Widerruf | `python -m homebase.einrichten loeschen`; das Kennwort kann zusätzlich in MensaMax geändert werden |

### Zusatz bei eingeschaltetem Buchen: Aktionsprotokoll

| Punkt | Inhalt |
|---|---|
| Zweck | Jede Bestellung oder Abbestellung bei MensaMax nachvollziehbar und nie doppelt ausführen (L5, E5) |
| Felder | Je Aktion, Kind und Tag: Aktionskennung, Aktion (bestellen, abbestellen), bestätigter Preis, Zustand (geplant, gesendet, bestätigt, nicht gebucht, unklar), Grund als Text, Zeitpunkte (geplant, gesendet, beendet); dazu das Ergebnis des Auftrags (Tage mit Preis, Gründe). Sagt MensaMax nach dem Senden etwas, das homebase nicht bestätigt (unbekannter Dialog), steht der Wortlaut der Frage (bis 120 Zeichen) im Grund, im Ergebnis und im Abrufprotokoll; er kann Namen oder Beträge enthalten und wird wie das übrige Aktionsprotokoll lokal gespeichert und gelöscht. Nicht gespeichert: Kennwort, Seiteninhalte, Bildschirmfotos |
| Empfänger | Eltern und Küchentablet (Ergebnis und Status des Auftrags, seit 07.12.2026) |
| Ablage | `homebase.sqlite3` im Datenordner (Tabellen `buchungen`, `bestellanfragen`) |
| Löschfrist | abgeschlossene Aktionen 1 Jahr, danach automatisch gelöscht; offene (geplant, gesendet, unklar) bleiben, bis sie geklärt sind |
| Widerruf | `python -m homebase.einrichten loeschen` löscht das Aktionsprotokoll mit den Abrufen |

## Datensteckbrief: Mitteilungen (seit 28.12.2026)

| Punkt | Inhalt |
|---|---|
| Zweck | Hinter der Glocke nachlesen, was bestellt, abgelehnt oder in MensaMax geändert wurde |
| Felder | Die Liste entsteht aus Aktionsprotokoll, Abrufprotokoll und Bestandsvergleich. Zusätzlich gespeichert: der Grund eines Auftrags, der nichts gesendet hat, ob ein Auftrag abgebrochen wurde, und je Zugang, welche Mitteilungen gelesen sind |
| Empfänger | Eltern und Küchentablet; nie Termine, Gründe von Ausnahmen oder technische Meldungen |
| Ablage | `homebase.sqlite3` im Datenordner (Tabellen `mitteilungen`, `mitteilungen_gelesen`) |
| Löschfrist | sichtbar 30 Tage, danach automatisch gelöscht |
| Widerruf | `python -m homebase.einrichten loeschen` löscht sie mit den Abrufen |

## Prüfschritte für den ersten echten Lauf (Nutzer)

1. `python -m homebase.einrichten status`: Google und beide MensaMax-Konten „eingerichtet“.
2. `python -m homebase.abruf alle`: keine Meldung „Stand unbekannt“.
3. In „Woche“ je Kind drei Tage mit MensaMax vergleichen (bestellt, nicht bestellt, kein Angebot).
4. Einen privaten Termin anlegen und als Familienbildschirm anmelden: Er erscheint nur als
   „Privater Termin“.
5. Einen Termin in drei Monaten anlegen: Er erscheint nach **„Stand …“ → Kalender abrufen** in der
   Wochenansicht dieses Tages. Den Abrufzeitraum im Profil auf 2 Wochen stellen und erneut abrufen:
   Der Tag zeigt „Stand unklar“, nicht „keine Termine“.
6. **Prüfschritt zu „Entfällt“ (Google-Testkalender):** Das Google-Verhalten bei `singleEvents=true` und
   `showDeleted=true` (welche Felder ein abgesagtes Vorkommen liefert) ist nach Doku-Stand 06/2026
   nicht gesichert und noch nicht an einem echten Kalender geprüft. Im Testkalender mit erfundenen
   Terminen eine wöchentliche Serie anlegen und ein Vorkommen löschen („Nur dieser Termin“; ein
   solches Vorkommen habt ihr dort bereits gelöscht). „Kalender abrufen“, dann den Tag öffnen: Es soll
   „Entfällt: <Titel der Serie> (Uhrzeit)“ erscheinen, die übrigen Vorkommen bleiben normale Termine,
   kein Konflikt am Tag der Absage. Dasselbe mit einem gelöschten Einzeltermin: nichts erscheint. Als
   Familienbildschirm anmelden (Serie als „privat“): „Privater Termin entfällt“, kein Titel. Erscheint
   nichts oder steht „Entfällt: Termin“, hat Google Felder anders geliefert: Ergebnis melden,
   keine Daten oder Titel aus dem echten Kalender weitergeben.
7. In „Organisieren → Essen“ eine spätere Woche wählen und oben auf das Aktualisieren-Symbol tippen: Dort steht
   „Wird gelesen …“ (am PC „MensaMax wird gelesen …“), danach das Ergebnis. Zeigt MensaMax für die Woche (noch) keinen
   Speiseplan, steht „Stand unbekannt“, nicht „nicht bestellt“. Danach in MensaMax einen Tag buchen und
   erneut abrufen: Der Tag zeigt „bestellt“.
   Dann über **„Stand …“** „MensaMax abrufen“ mit Zeitraum „2 Wochen“ starten: Der Fortschritt
   („Kind 1 von 2, Woche 1 von 2 …“) steht als Text, „Abbrechen“ beendet den Lauf, nicht gelesene
   Wochen behalten ihren Stand. Wo „Mittagessen prüfen“ steht, „Neu abrufen“ wählen: Nur dieses
   Kind und diese Woche werden gelesen, das Ergebnis steht dort als Text.
8. Internet kurz trennen und `python -m homebase.abruf alle` ausführen: Kalender und Essen zeigen
   „Stand unbekannt“, nicht „keine Termine“ oder „nicht bestellt“.
9. **Erste echte Buchung (auf dem Server nach Home-Lab-Anleitung `homebase-echte-daten.md` Abschnitt 9; macht der
   Nutzer selbst, ein einzelner Tag):** Vorher im Prototyp „Familienmensa“ nicht mehr buchen. „MensaMax abrufen“ für die Woche, dann bei einem Kind einen
   künftigen Tag mit Kita-Essen und Preis wählen (Organisieren → Essen oder „Tag bearbeiten“ → „Bestellen“).
   Die Vorschau zeigt Kind, Tag, Preis und Frist; „Jetzt bestellen“ bestätigen. Erwartet: „✓ Gebucht
   (von MensaMax bestätigt)“, und in MensaMax selbst ist der Tag bestellt (Guthaben um den Preis
   gesunken). Dann denselben Tag wieder abbestellen („Abbestellen“, Erstattung in der Vorschau):
   „✓ Abbestellt“, in MensaMax ist der Tag nicht mehr bestellt. Ein schneller zweiter Tipp auf
   „Jetzt bestellen“ darf nichts doppelt buchen. Zum Prüfen des Fehlerwegs: Tag nach Ablauf der
   Abbestellfrist wählen (steht in der Vorschau als „Frist abgelaufen“, wird nicht gesendet).
   Auffälligkeiten (Dialogtexte, Zielseiten, Meldungen von MensaMax) ohne Namen und Beträge melden.
10. Eine Woche Familienbetrieb (Etappe C), Auffälligkeiten mit `python -m homebase.abruf protokoll`
   festhalten, ohne Termintitel oder Gerichte weiterzugeben.

## Grenzen

- Kein Server-Betrieb, kein Zugriff von unterwegs, kein Backup durch das Home-Lab. Das Backup des
  Datenordners liegt beim Nutzer.
- Pushnachrichten nur zu Bestellungen und nur nach dem Einschalten je Gerät (`docs/push.md`). Aktionen bei echten Diensten nur mit eingeschaltetem Buchen (MensaMax); Google bleibt
  nur lesend.
- Getestet wurde nur gegen Simulatoren und eine lokale Testseite. Ein Lauf gegen das echte Google
  und das echte MensaMax hat noch nicht stattgefunden; er ist der erste Prüfschritt des Nutzers.
