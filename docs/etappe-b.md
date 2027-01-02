# Etappe B: Wochenrhythmus und Ausnahmen erfassen

Eltern pflegen in homebase unter **Organisieren → Ausnahmen** Ausnahmen und unter **Profil → Einstellungen → Wochenrhythmus** die übliche Woche. Vor dem
Speichern zeigt eine Vorschau, was sich ändert. Gespeichert wird nur mit genau den Folgen dieser Vorschau;
haben sie sich inzwischen geändert (z. B. Essen auf einem anderen Gerät bestellt), zeigt homebase die neue
Vorschau und speichert erst nach erneuter Bestätigung. Bei echten Diensten bucht, bestellt, bestellt ab
oder versendet homebase nichts; Google, MensaMax und Outlook bleiben unberührt. Bestellen,
Abbestellen und Umplanen laufen in Etappe B nur gegen Simulatoren mit den Beispieldaten; echte
Aktionen brauchen die eigene Freigabe in Etappe E. Es gelten weiterhin nur
erfundene Beispieldaten.

## Voraussetzung

Das Planen (Ausnahmen und Wochenrhythmus) braucht einen Datenordner (`HOMEBASE_DATENORDNER`), genau wie das Ändern des Eltern-Codes
(siehe [`etappe-a.md`](etappe-a.md)). Ohne Datenordner zeigen diese Bereiche einen Hinweis und speichern
nichts. Mit Docker ist der Datenordner das Volume `homebase-daten`.

Beim ersten Start übernimmt homebase Wochenrhythmus und Ausnahmen aus den Beispieldaten in die
Datenbank `homebase.sqlite3`. Danach ist die Datenbank maßgeblich.

## Bedienung

- **Navigation:** „Übersicht“ (Tag | Woche) und „Organisieren“ (Essen, Ausnahmen; am Handy mit persönlichem Zugang beide direkt in der Fußleiste); der Wochenrhythmus liegt unter Profil → Einstellungen.
- **Tag bearbeiten:** in der Tagesansicht oben bzw. „Bearbeiten“ an jeder Wochenkarte. Bündelt
  offene Punkte, Ausnahmen je Kind (Datum vorausgefüllt), Mittagessen des Tages und Termine.
- **Termin-Menü (⋯):** „In Google anzeigen“ (Link kommt mit der Kalenderanbindung) und
  „Umplanen …“: Datum, Beginn und Ende ändern, Vorschau der Folgen, dann speichern. Bis zur
  Freigabe des Kalender-Schreibzugriffs (Etappe E) ändert das nur einen **Kalender-Simulator** mit
  den Beispieldaten. Wiederkehrende, ganztägige und mehrtägige Termine bitte im Kalender ändern;
  andere Teilnehmer werden nicht benachrichtigt. Ziel ist nur ein Tag, den homebase vom Kalender
  kennt (abgerufener Zeitraum); für spätere Tage meldet homebase, dass direkt im Kalender
  verschoben werden muss. Die Vorschau nennt immer den bisherigen und den neuen Zeitpunkt
  des Termins und danach die Folgen für Kita, Abholung und Essen. „Speichern“ steht unter der
  Vorschau; wurde der Termin inzwischen anders geändert (z. B. auf einem zweiten Gerät),
  speichert homebase nichts und verlangt eine neue Vorschau. Haben sich nur die Folgen geändert (z. B. eine
  Ausnahme wurde gelöscht), zeigt homebase die neue Vorschau und speichert erst nach erneuter Bestätigung. Danach bestätigt homebase den neuen
  Zeitpunkt. Uhrzeiten, die es wegen der Umstellung auf Sommerzeit nicht gibt (z. B. 02:30 Uhr am
  letzten Sonntag im März), lehnt homebase ab. Während gespeichert wird, zeigt der Dialog „Wird gespeichert …“ und
  lässt sich nicht abbrechen.

- **Ausnahme eintragen:** Art, wer betroffen ist (ein oder mehrere Kinder ankreuzen), Datum oder Zeitraum und die passenden Uhrzeiten
  wählen. „Weiter zur Vorschau“ listet je Tag die Änderungen: Kita, Bringen, Abholen, Essen, neu zu
  klärende und erledigte Punkte sowie Bring- oder Abholdienste während der eigenen Arbeitszeit.
  Würde ein Kind an einem Tag erst nach dem Abholen gebracht (auch aus zwei Ausnahmen zusammen),
  lehnt homebase die Ausnahme mit einer Meldung ab. Das gilt auch für das Löschen einer Ausnahme und für einen neuen
  Wochenrhythmus. Dasselbe gilt beim Speichern eines neuen
  Wochenrhythmus für Tage mit gespeicherten Ausnahmen. Mehrere Ausnahmen für denselben Tag gelten
  in der Reihenfolge, in der sie angelegt wurden.
  Erst „Speichern“ übernimmt die Ausnahme. Ein zweites Tippen auf „Speichern“ legt keine zweite
  Ausnahme an.
- **Arten:** bleibt zuhause (z. B. krank, der Grund passt in die Notiz), später bringen, früher abholen, wer bringt oder holt ändert sich, isst nicht
  mit. Termine der Erwachsenen (privater Termin, länger arbeiten, Dienstreise) tragt ihr einfach
  in den Kalender ein, siehe „Termine aus dem Kalender“.
- **„Wer übernimmt?“:** Am Hinweis „Abholung offen“ bzw. „Bringen offen“ öffnet der Knopf die
  Ausnahme „Wer bringt oder holt, ändert sich“ mit Kind und Datum; ihr wählt nur noch die Person.
  Nach dem Speichern ist der Hinweis erledigt.
- **Hinweis „Termin während der Kita-Zeit“:** Der Knopf „Ausnahme eintragen“ öffnet das Formular
  vorausgefüllt mit Kind, Datum und Uhrzeit (früher abholen bzw. später bringen).
- **Eingetragene Ausnahmen:** zeigt alle noch nicht vergangenen Ausnahmen. „Löschen“ fragt nach
  und stellt danach den Wochenrhythmus wieder her.
- **Ausnahme bearbeiten:** Ein Tipp auf die Ausnahme öffnet das Formular mit den bisherigen Angaben. Kind, Datum, Uhrzeit, Person und Notiz sind
  änderbar, für eine andere Art löscht ihr sie und tragt sie neu ein. Die Vorschau zeigt vorher, was sich an alten und neuen Tagen ändert. Hat ein anderes Gerät sie
  inzwischen geändert oder gelöscht, speichert homebase nichts und sagt das. Am Küchentablet fehlt bei „Bleibt zuhause“ das Notizfeld, die Notiz der Eltern bleibt erhalten.
- **Wochenrhythmus:** Die Seite zeigt zuerst die ganze Woche (je Tag eine Zeile mit Kita-Zeiten, Bringen,
  Abholen, Essen und Arbeitszeiten; ungespeicherte Tage tragen „Geändert“). Ein Tag öffnet sich per Tipp;
  im Tag wechseln die Pfeile neben dem Wochentag oder waagerechtes Wischen zum Nachbartag, „‹ Woche“ führt
  zurück. Fehlt beim Speichern eine Zeit, öffnet sich der betroffene Tag. Je Tag: je Kind Kita, Bring- und Abholzeit, wer bringt und
  abholt und ob es mittags mitisst, je Elternteil die Arbeitszeit. „Woche speichern“ speichert
  alle sieben Tage gemeinsam ab dem Datum „Gilt ab“. Frühere Tage bleiben unverändert. Als
  Vorlage lädt das Formular die Woche, die am gewählten „Gilt ab“ gilt, damit keine Werte einer
  späteren Version mitwandern. Gibt es schon ungespeicherte Eingaben, fragt homebase vorher; wer
  ablehnt, behält seine Eingaben für das neue Datum. Hat jemand den Wochenrhythmus inzwischen auf einem anderen Gerät
  gespeichert, speichert homebase nichts, lässt die Eingaben im Formular stehen und bietet
  „Neu laden“ an.

## Essen bestellen und abbestellen

Mehrere Tage und Wochen auf einmal gibt es unter Organisieren → Essen nur mit echten Daten ([`mensamax-buchen.md`](mensamax-buchen.md),
Aussehen in [`DESIGN.md`](../DESIGN.md), Abschnitt „Essen-Ansicht“). Mit Beispieldaten steht dort ein Hinweis. Einzelne Essen lassen sich über
das Essenskürzel und „Tag bearbeiten“ probeweise bestellen und abbestellen. homebase zeigt vorher Kind, Tag und Preis oder Erstattung und
sendet erst nach „Jetzt bestellen“ oder „Jetzt abbestellen“.

Gesendet werden immer genau die Tage und die Summe der bestätigten Vorschau. Hat sich der Stand
inzwischen geändert (z. B. auf einem zweiten Gerät bestellt), sendet homebase nichts und verlangt
eine neue Vorschau. Eine offene Vorschau wird beim automatischen Nachladen nicht ersetzt. Jede Vorschau nennt die hinterlegte Kita-Frist (z. B. „1 Tag
vorher bis 08:00 Uhr“), beim einzelnen Essen unter „Tag bearbeiten“ auch den Stichtag. Danach zeigt
„Tag bearbeiten“ sofort den neuen Status (unklar = „Stand unbekannt“) und anschließend den neu
gelesenen Stand. Während gesendet wird, sind die übrigen Essensaktionen im Dialog gesperrt; am Hinweis
„Essen fehlt“ startet ein Knopf direkt die Vorschau für dieses Kind. Kommt keine lesbare Rückmeldung an,
zeigt der Dialog „Stand unbekannt“ und liest den Tag neu; ein neuer Auftrag beruht auf diesem Stand.
Doppelbuchungen verhindert der Server, weil er nur ausführt, was zur bestätigten Vorschau und zum aktuellen
Stand passt. Solange ein Auftrag gesendet wird, sind weitere Aufträge gesperrt, auch nach einem
Wechsel der Ansicht.

Vergangene Tage lassen sich weder bestellen noch abbestellen (auch ohne hinterlegte Frist). Fristen werden auf
der durchgehenden Zeitachse verglichen; eine Fristuhrzeit in der doppelten Herbststunde gilt beim ersten Vorkommen.
In den Einstellungen speichert jedes Gerät nur die Felder, die dort geändert wurden.
Löschen einer Ausnahme aktualisiert nur die Liste; ein angefangener Entwurf bleibt erhalten (eine angezeigte
Vorschau muss danach neu angezeigt werden). Die Löschbestätigung nennt Ausnahmen, die an diesen Tagen weiter gelten.
Während der Wochenrhythmus gespeichert wird, sind seine Felder gesperrt.

**Woher der Essensstand kommt:** Maßgeblich ist allein der Server. Er kennt jeden laufenden Auftrag und zeigt dessen
Tage bei jedem Abruf als „Wird bestellt – noch nicht bestätigt“ (bzw. „Wird abbestellt …“), bis das Ergebnis gespeichert ist. Kommt im Browser keine
lesbare Rückmeldung an, fragt homebase beim Server anhand der Auftragsnummer nach (läuft, fertig oder nie
angekommen). Bis der Auftrag so geklärt ist und danach frische Daten für genau diese Tage geladen sind, zeigen alle
Anzeigen – Tag, Woche, Essen, „Tag bearbeiten“ und die Essensdetails – „Stand unbekannt“. „Tag bearbeiten“ übernimmt
dabei den Stand der Hauptansicht oder lädt seinen Tag selbst; gelingt das nicht, bleiben Essensaktionen gesperrt.

### Bestellen mit Rückmeldung (MensaMax-Simulator)

„Bestellen“ sendet an einen **Simulator**, der nur mit den Beispieldaten arbeitet; bei MensaMax wird
nichts bestellt. Danach liest homebase jeden Tag erneut. Die Rückmeldung zeigt je Kind und Tag:

- **Gebucht** – nur Tage, die der Anbieter als bestellt bestätigt.
- **Nicht gebucht** – mit Grund (abgelehnt, Stand unbekannt, Frist abgelaufen).
- **Unklar** – keine Bestätigung. Der Tag steht danach auf „Stand unbekannt“, nie auf „nicht
  bestellt“ – das gilt auch für eine unbestätigte Abbestellung eines bisher bestellten Essens.
  Bitte nicht erneut senden, sondern in MensaMax prüfen (E5).

Erneutes Tippen oder ein Verbindungsabbruch bucht nichts doppelt (gleiche Anfrage-Kennung). Geht
die Antwort verloren, fragt homebase mit derselben Kennung beim Server nach. Kennt der Server den
Auftrag nicht, meldet homebase „Nicht angekommen – es wurde nichts gesendet“; diese Kennung ist
dann gesperrt, ein später doch noch eintreffender Auftrag damit wird abgelehnt und bucht nichts.
Neu bestellen geht danach mit neuer Vorschau. In den
Beispieldaten lehnt der Simulator Milas Essen am 8.12. ab und antwortet für Jonas am 11.12. nicht.
Mit der MensaMax-Anbindung (Etappe E) ersetzt der echte Zugang den Simulator.

## Termine aus dem Kalender

homebase wertet nur Uhrzeit und Person eines Termins aus, nie den Titel. Termine aus einem
Kalender ohne gültigen Stand für den Tag (Abruffehler, außerhalb des abgerufenen Zeitraums) werden
nicht als bestimmter Grund genannt; die Ansicht zeigt den Kalender dann als „Stand unklar“ und nie
„Alles geregelt“. Ist der Stand eines Kalenders nur veraltet (älter als der Grenzwert aus den
Einstellungen), bleibt der Termin ein Grund, der Hinweis und die Vorschau nennen ihn aber als
„vorläufig: … ist veraltet (Stand …)“. Das gilt auch für Kindertermine während der Kita-Zeit. Die
Woche zeigt am betroffenen Hinweis „Vorläufig: Kalender veraltet“; ein daraus vorausgefülltes
Ausnahme-Formular weist oben darauf hin, Uhrzeit und Person mit dem Termin abzugleichen.

- **Erwachsene:** Ein Termin mit Uhrzeit, der eine bringende oder abholende Person zu diesem
  Zeitpunkt bindet, macht die Aufgabe offen („Abholung offen“, Grund: der Termin). Gebunden ist,
  wer als Teilnehmer eingeladen ist; ohne Teilnehmer die Person des Kalenders (persönlicher
  Kalender, „Omi + Opa“). Ganztägige und im Kalender als „frei“ markierte Termine blockieren
  nicht. Vertrauliche Termine erscheinen auf dem Familienbildschirm nur als „… nicht verfügbar“.
- **Kinder:** Ein Termin eines Kindes in seiner Kita-Zeit erzeugt nur einen Hinweis. Der Plan
  ändert sich erst, wenn ein Elternteil die passende Ausnahme speichert; dann verschwindet der
  Hinweis. Krankheit bleibt eine bewusste Eingabe unter „Ausnahmen“ (E2).
- **Beide Richtungen:** Termin im Kalender → homebase meldet die Lücke → „Wer übernimmt?“.
  Oder direkt in homebase eine Ausnahme mit abholender bzw. bringender Person anlegen. In beiden
  Fällen nennt die Vorschau den späteren Eintrag im Kalender dieser Person („Jonas abholen 14:30“).
  Geschrieben wird erst ab Etappe E nach eigener Freigabe des Kalender-Schreibzugriffs; der Eintrag
  bekommt dann eine technische Kennung, damit homebase ihn nicht als neuen Termin wertet.
- Ältere Ausnahmen „nicht verfügbar“, „länger arbeiten“ und „Dienstreise“ wirken weiter und
  lassen sich löschen, werden aber nicht mehr neu angelegt (auch der Server lehnt das ab).

## Regeln

- Liegt eine reguläre Bring- oder Abholzeit in der Arbeitszeit der zuständigen Person, gilt die
  Aufgabe als offen, mit Grund „… arbeitet … (Wochenrhythmus)“. Arbeitsende genau zur Abholzeit
  ist kein Konflikt.
- Wird eine Person per Ausnahme ausdrücklich eingetragen, gilt das als abgesprochen. Die Vorschau
  nennt dann die betroffene Arbeitszeit („Abwesenheit mit der Arbeit klären“).
- Ist an einem Tag, an dem das Kind nicht in der Kita ist, Essen bestellt, nennt die Vorschau
  das mit der Abbestellfrist. Von selbst wird nichts abbestellt. Mit echtem Buchen bietet die Vorschau „Essen gleich abbestellen“ an (seit 27.12.2026).
  Sonst geht Abbestellen über das Essenskürzel und
  „Tag bearbeiten“, mit echten Daten auch unter Organisieren → Essen; mit Beispieldaten nur als Simulation.

## Datensteckbrief: Planungsdaten

| Punkt | Inhalt |
|---|---|
| Zweck | Wochenrhythmus und Ausnahmen, damit „Heute“, „Woche“ und „Essen“ den gültigen Plan zeigen |
| Felder | Wochenrhythmus je Version: Gültigkeitsbeginn; je Kind und Wochentag Kita, Bring-/Abholzeit, bringende/abholende Person, Mittagessen; je Elternteil Arbeitszeiten. Ausnahme: Art, Kind oder Person, Datum bzw. Zeitraum, Uhrzeiten, zuständige Person, freiwillige Notiz, Anlage- und Löschzeit, technische Anfrage-Kennung (auch der letzten Bearbeitung). Als „nicht angekommen“ gemeldete Essensaufträge: nur die zufällige Anfrage-Kennung und der Zeitpunkt (sperrt einen verspätet eintreffenden Auftrag) |
| Empfänger | Beide Eltern sehen gemeinsame Kita- und Planungsnotizen. Nach Umstellung auf persönliche Zugänge bleiben private Gründe älterer Erwachsenenausnahmen beim betroffenen Konto. Küchentablet (seit 07.12.2026: legt Ausnahmen an wie die Eltern) sieht Notizen zu Ausnahmen der Kinder außer dem Grund einer Krankheit (Notiz zu „Krank“, bleibt bei den Eltern; das Formular sagt es unter dem Feld), bei Erwachsenen nur die Wirkung (z. B. „Mama nicht verfügbar“), keine privaten Gründe; den Wochenrhythmus ändern nur Eltern |
| Ablage | `homebase.sqlite3` im Datenordner (Docker: Volume `homebase-daten`), nur auf dem eigenen Rechner bzw. später dem Home-Lab-Server |
| Löschfrist | Noch keine automatische Löschung. Gelöschte Ausnahmen bleiben mit Löschzeit gespeichert, bis eine Frist nach E7 festgelegt ist (offener Punkt vor Etappe C) |
| Widerruf | homebase beenden und nur `homebase.sqlite3` im Datenordner löschen (Docker: nach `docker compose down` mit `docker compose run --rm --entrypoint rm homebase -f /daten/homebase.sqlite3`); beim nächsten Start gelten wieder die Beispieldaten. `docker compose down -v` löscht dagegen den ganzen Datenordner, auch den geänderten Eltern-Code: danach gilt wieder der Startcode aus der Umgebungsvariablen |

## Grenzen von Etappe B

Stand bei Abschluss der Etappe; Blocker im Arbeitskalender gibt es seit 01/2027 ([`arbeitskalender.md`](arbeitskalender.md)).

- Keine Aktionen: kein Abbestellen in MensaMax, keine Kalendereinträge, keine Outlook-Blöcke, kein
  Push.
- Betreuungsabschnitte mit Übergabe (z. B. „8–14 Uhr Papa, ab 14 Uhr Mama“) und Fahrtzeiten sind
  noch nicht erfasst.
- In der Oberfläche ist je Elternteil und Tag ein Arbeitsblock bearbeitbar; weitere Blöcke aus den
  Daten bleiben erhalten.
- Kita-Fristen lassen sich unter Profil → Einstellungen eintragen; die Vorschau nennt sie. Fehlt die
  Abbestellfrist, steht das nur noch hinter dem „i“ bei „Essen gleich abbestellen“. Fällt eine Fristuhrzeit in die Stunde, die bei der Umstellung auf Sommerzeit
  ausfällt (z. B. 02:30), gilt die Frist bis zum Umstellen um 03:00 Uhr; angezeigt und geprüft wird
  dieser Zeitpunkt.
