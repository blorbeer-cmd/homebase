# Review des Konzepts vor der Umsetzung

| | |
|---|---|
| **Stand** | 30.11.2026 |
| **Auftrag** | [`AUFTRAG.md`](../AUFTRAG.md): Review vor Umsetzung |
| **Geprüft** | `PROJEKTKONZEPT.md`, `FAMILIENALLTAG-REGELN.md`, `DESIGN.md`, `design/homebase.html`, `MARKTVERGLEICH.md`, Windows-Prototyp (`*.py`, `familienmensa.pyw`, `test_mensa.py`), Home-Lab-Repo (Stand nach PR #6) |
| **Reviewer** | Claude Code (Opus 5.5) |

## Kurzfazit

Das Konzept ist gründlich und in den Grundsätzen stimmig: eine Quelle je Information, erfundene
Daten in der Entwicklung, Rechteprüfung auf dem Server, kein falscher Erfolg. Bevor programmiert
wird, fehlen vor allem **vier Festlegungen**: wer sich wie anmeldet (Eltern, Küchentablet), ab
wann ein Stand als „zu alt“ gilt, welche Fristen die Kita für Bestellung und Abbestellung hat
und wie ein unterbrochener Auftrag wieder anläuft. Dazu kommen uneinheitliche Statusbegriffe
zwischen Konzept, Regeln und Prototyp, und der vorhandene MensaMax-Lesecode muss vor dem Pilot
gehärtet werden (L15).

Empfehlung: Die erste Etappe ist eine **eigene, kleine Web-App mit Beispieldaten** für „Heute“
und „Woche“, ohne Google und ohne MensaMax. Sie lässt sich sofort lokal bauen und testen und
hängt nicht vom Ausbau des Home-Labs ab. Yuvomi als Grundlage bringt für diese Etappe keinen
Vorteil (Abschnitt 4).

## 1. Wichtigste Lücken und Widersprüche

Geordnet nach Auswirkung. „Hoch“ heißt: Ohne Klärung wird falsch gebaut oder es entstehen
falsche Aussagen gegenüber der Familie.

| # | Auswirkung | Befund | Fundstelle | Vorschlag |
|---|---|---|---|---|
| L1 | hoch | **Anmeldung und Rollen sind nicht festgelegt.** Das Konzept verlangt, dass das Küchentablet Guthaben und private Termindetails gar nicht erst erhält. Wer sich wie anmeldet (Eltern, Tablet, später Großeltern) und welcher Dienst das prüft, steht nirgends. | `PROJEKTKONZEPT.md` Z. 124 und 152, `DESIGN.md` Z. 11 und 41 | Zwei Rollen für den Anfang: **Eltern** (alles) und **Familienbildschirm** (nur freigegebene Felder). Rechte prüft die API, nicht die Oberfläche. Entscheidung E1. |
| L2 | hoch | **„Zu alter Stand“ ist nicht definiert.** „Bestellung prüfen“ soll bei veraltetem Stand erscheinen, MensaMax wird aber nur einmal täglich gelesen. Ohne Grenzwert zeigt die App entweder ständig „prüfen“ oder einen veralteten Stand als sicher. | `FAMILIENALLTAG-REGELN.md` Z. 19, `PROJEKTKONZEPT.md` Z. 77 | Grenzwert je Quelle festlegen, z. B. MensaMax 30 Stunden, Kalender 15 Minuten. Entscheidung E4. |
| L3 | hoch | **Statusbegriffe sind uneinheitlich.** Konzept: „Nicht bestellt / Kein Angebot / Stand unbekannt“. Regeln: „Nicht bestellt / Kein Essen geplant / Status unbekannt“, „Abbestellt“. Prototyp: „Offen“, „Unklar“, „Abgemeldet“, „Anderes Menü“. Das Konzept verlangt selbst einheitliche Begriffe. | `PROJEKTKONZEPT.md` Z. 140, `FAMILIENALLTAG-REGELN.md` Z. 17 und 44, `familienmensa.pyw` `status()` | Ein Begriffsverzeichnis mit festen Zuständen (Abschnitt 6) und dieselben Wörter in App, Push und Tests. |
| L4 | hoch | **Prototyp warnt anders als die Regeln.** `warn()` meldet „Essen fehlt“ auch bei „kein Angebot“ und „abgemeldet“. Die Regeln verlangen für „kein Angebot“ den Hinweis „Kein Angebot · Versorgung klären“. Nach einer Abbestellung wegen Krankheit entstünde ein falscher Alarm, solange der Kita-Tag nicht ebenfalls ausgetragen ist. „Anderes Menü bestellt“ kennen die Regeln nicht. | `kita.py` `warn()`, `FAMILIENALLTAG-REGELN.md` Z. 19 | In der neuen App als getrennte Regeln mit Tests umsetzen. Den Prototyp nur ändern, wenn er weiter genutzt wird. |
| L5 | hoch | **Wiederanlauf ist nur als Ziel beschrieben.** „Höchstens eine Buchung je bestätigter Aktion“ und „kein doppelter Arbeitsblock“ sind gefordert, ein Mechanismus fehlt. Stürzt der Dienst zwischen Absenden und Kontrolle ab, ist nicht festgelegt, wer was nachprüft und wer informiert wird. | `FAMILIENALLTAG-REGELN.md` Z. 73, `PROJEKTKONZEPT.md` Z. 77 | Jede Aktion bekommt eine feste Kennung und wird mit Zustand gespeichert (geplant, gesendet, bestätigt, unklar). Nach einem Neustart werden „gesendet“ und „unklar“ beim Anbieter nachgelesen, nie blind wiederholt. Erst ab Etappe E nötig. Entscheidung E5. |
| L15 | hoch | **Lesecode meldet bei geänderter Seite „kein Angebot“ statt „unbekannt“.** `read_week` wertet eine Woche ohne Menüzellen (`td.speiseplan-menue`) als gültig, `describe_day` macht daraus für jeden Tag „kein Angebot“. Benennt MensaMax die Klasse um, zeigt die ganze Woche „Kein Angebot“; im Prototyp über `warn()` sogar „Essen fehlt“. Die Offline-Tests decken das nicht ab. | `mensa_portal.py` `read_week` (`hasMenu`) und `describe_day`, `test_mensa.py` | Vor Etappe C: Woche ohne erkennbare Menüzellen ist „Stand unbekannt“, mit Test für leere und umbenannte Speiseplan-Tabelle. Ob eine leere Woche bei Schließzeiten wirklich vorkommt, mit E4 klären. |
| L6 | mittel | **Push vor dem Versand prüfen ist im Pilot nicht möglich.** „Vor jedem Versand den Status erneut prüfen“ setzt voraus, dass der Server MensaMax lesen kann. Im Pilot kommen die Daten aber eventuell als Export vom Windows-PC, der ausgeschaltet sein kann. | `FAMILIENALLTAG-REGELN.md` Z. 69, `PROJEKTKONZEPT.md` Z. 35 | Datenweg im Pilot festlegen (Entscheidung E3). Bei Export nur Hinweise in der App, keine Push-Nachricht zu fehlendem Essen. |
| L7 | mittel | **Abholplan je Haushalt oder je Kind?** Das Konzept nennt einen gemeinsamen Plan (Mo/Fr Mama, Di Großeltern, Mi/Do Papa). Regeln und Entwurf rechnen je Kind, und der Entwurf zeigt in der Woche nur eine Person pro Tag. | `PROJEKTKONZEPT.md` Z. 75, `FAMILIENALLTAG-REGELN.md` Z. 10, Entwurf „Woche“ | Datenmodell je Kind, Anzeige zusammengefasst, solange beide Kinder gleich laufen. |
| L8 | mittel | **Kita-Tage entstehen unterschiedlich.** Im Prototyp gilt jeder Termin in einer ICS-Datei als Kita-Tag. Im Konzept gelten der Wochenrhythmus mit Ausnahmen und bestätigte Schließtage. | `kita.py`, `FAMILIENALLTAG-REGELN.md` Z. 10–13 | Neue App nutzt nur Wochenrhythmus + Ausnahmen + Schließtage. ICS höchstens als Import für Schließtage. |
| L9 | mittel | **Fristen sind offen.** Bestell- und Abbestellfristen „prüfen wir mit eurer Einrichtung“. Davon hängen Erinnerungszeit, „Frist abgelaufen“ und jede Abmeldung ab. | `FAMILIENALLTAG-REGELN.md` Z. 10 und 44 | Entscheidung E4: Fristen bei der Kita erfragen und als Einstellung hinterlegen. |
| L10 | mittel | **„Vorlauf“ für Erinnerungen ist offen.** Wann wird an eine offene Abholung erinnert? | `PROJEKTKONZEPT.md` Z. 73 | Vorschlag: am Vortag 18 Uhr und bei kurzfristiger Änderung sofort. |
| L11 | mittel | **Etappen sind dreifach unterschiedlich nummeriert.** Konzept: 1 Familienbedarf, 2 Entwurf, 3 lesender Pilot … Der Entwurf aus Etappe 2 existiert schon. `FAMILIENALLTAG-REGELN.md` hat eine eigene Dreier-Folge, `AUFTRAG.md` spricht von der „ersten Etappe“. | `PROJEKTKONZEPT.md` Z. 160–166, `FAMILIENALLTAG-REGELN.md` „Vorschlag für die Freigabe“ | Eine Reihenfolge (Abschnitt 7) übernehmen und die anderen Stellen darauf verweisen lassen. |
| L12 | mittel | **Abhängigkeit vom Home-Lab ist nicht beschrieben.** Das Konzept setzt einen laufenden Server voraus. Im Home-Lab fehlen noch Backup und Restore-Test (Phase 2), Reverse Proxy und Tailscale für die Familie (Phase 4/5). | `PROJEKTKONZEPT.md` Z. 13, Home-Lab `docs/anleitungen/phase2.md` | Echte Daten erst, wenn Backup getestet ist und die App nur über Tailscale erreichbar ist (ab Etappe C). |
| L13 | niedrig | **Home Assistant zuerst prüfen** ist vorgesehen, Home Assistant läuft aber noch nicht (Home-Lab Phase 3). | `PROJEKTKONZEPT.md` Z. 32 | Nicht darauf warten (Abschnitt 4). |
| L14 | niedrig | **Freitext im Kalender** („später Kita“) soll Vorschläge erzeugen. Das ist fehleranfällig und ein Einfallstor für fremde Inhalte. | `FAMILIENALLTAG-REGELN.md` Z. 59 | Für Pilot und erste Aktionen streichen; Ausnahmen nur in homebase erfassen, wie Z. 63 es bereits vorsieht. |

## 2. Design und klickbarer Entwurf

Geprüft im Browser in Handybreite (ca. 430 px, helles Design) sowie anhand von `DESIGN.md` und
dem Design-Mindeststandard (`GEMEINSAME_REGELN.md`, Abschnitt 7).

**Gut gelöst:**

- „Heute“ beginnt mit der offenen Entscheidung („Wer holt Mila um 12:00 ab?“), Routine steht
  darunter. Das entspricht dem Grundsatz „Ausnahmen vor Routine“.
- „Essen fehlt · Jonas“ steht als Text, nicht nur als Farbe am Kürzel.
- Die Woche ordnet die Tage auf dem Handy untereinander, der Tag mit offener Abholung ist
  hervorgehoben.
- Hell, dunkel und System sind als Auswahl vorgesehen; ein Hinweis „Beispieldaten“ ist sichtbar.

**Für die Umsetzung zu beachten:**

| # | Befund | Vorschlag |
|---|---|---|
| D1 | Die Essenskürzel „M“ und „J“ sind sehr klein. `DESIGN.md` verlangt trotz kleiner Darstellung eine große Berührungsfläche. | Berührungsfläche mindestens 44 × 44 px um das Kürzel; im Test nachmessen. |
| D2 | In der Woche steht je Tag eine Person (z. B. „Papa“), aber nicht, für welches Kind und zu welcher Uhrzeit. Siehe L7. | Bei gleichem Plan für beide Kinder eine Zeile, sonst je Kind. Uhrzeit nur bei Abweichung. |
| D3 | Der Entwurf lädt Schriften und Skripte von fremden Servern (u. a. Google Fonts, esm.sh, OpenAI) und ist ein ChatGPT-Export. | Nur als Bildvorlage verwenden. Die echte App liefert Schriften und Skripte selbst aus (kein CDN), damit keine Familiendaten-Seite Dritte anfragt. |
| D4 | Dunkles Design, Tastaturbedienung und große Systemschrift ließen sich im lokalen Vorschaufenster nicht prüfen (lokale Dateien werden dort nur hell angezeigt). | In Etappe A als automatisierte Prüfung bzw. Prüfschritt am Gerät aufnehmen. |
| D5 | Für „Kein Angebot · Versorgung klären“ gibt es im Entwurf weder Text noch Beispieltag („Status unbekannt“ ist am Freitag bei Jonas vorhanden). | Beispieldaten in Etappe A um diesen Fall ergänzen. |

## 3. Was sich aus dem Windows-Prototyp wiederverwenden lässt

| Baustein | Wiederverwenden? | Grund |
|---|---|---|
| Lesen des Wochenplans und Statuslogik (`mensa_portal.py`: `read_week`, `describe_day`, `cents`) | **ja, nach Härtung**, ab Etappe C als MensaMax-Lesedienst | Erkennt eine geänderte Bestellmarkierung und eine fehlende Menüzeile. Findet die Seite aber gar keine Menüzellen, gilt jeder Tag als „kein Angebot“ statt „unbekannt“ (L15). |
| Prüfung nach dem Klick, Preisvergleich, Dialogfilter (`change_week`) | **ja**, ab Etappe E | Erfüllt bereits „Ergebnis erneut lesen“ und „Preis geändert → überspringen“. |
| Offline-Tests mit lokaler Testseite (`test_mensa.py`) | **ja**, als Muster für den Simulator | Zeigt, wie man ohne echtes Konto testet. |
| Kalenderauswertung (`kita.py`) | teilweise | Zeitzone und abgesagte Termine korrekt; das Modell „jeder Termin = Kita-Tag“ passt nicht mehr (L8). |
| Zugangsdaten im Windows-Anmeldespeicher (`mensa_store.py`) | **nein** | Auf dem Server neu einrichten (eigener Zugang, `.env`). Der Prototyp bleibt bis zum Wechsel unverändert in Betrieb. |
| Oberfläche (`familienmensa.pyw`, Tkinter) | **nein** | Die neue App ist eine Web-Ansicht für Handy, Tablet und PC. |

## 4. Home Assistant oder Yuvomi als Grundlage?

**Prüfablauf mit Beispieldaten** (aus `MARKTVERGLEICH.md`, Prüfbeispiele 1–3): Donnerstag,
zwei Kinder. Mila soll um 12:00 statt 14:30 abgeholt werden, die Abholung ist offen. Für Jonas
fehlt Essen, Kita ist geplant. Das Küchentablet soll beides sehen, aber kein Guthaben.

| Schritt im Ablauf | Home Assistant | Yuvomi mit Zusatzmodul | eigene App |
|---|---|---|---|
| Termine aus Google lesen | Integration mit Lesemodus vorhanden | vorhanden (synchronisiert in beide Richtungen; Google bliebe nicht allein maßgeblich, wenn ihr in Yuvomi bearbeitet) | Google-Kalender-API lesend |
| Essenskürzel **am Datum** in Heute und Woche | nur mit selbst gebauten Karten | **in der Doku nicht vorgesehen** (Schlussfolgerung, ohne Testinstallation nicht ausgeschlossen): beschrieben sind nur Modulseite, Einstellungsblatt und Dashboard-Kacheln, also voraussichtlich eine zweite Wochenansicht | ja |
| Regel „Abholung offen“ aus Wochenrhythmus + Ausnahme | Automationen möglich, aber schwer lesbar und testbar | im Modul nicht vorgesehen; Hintergrundlogik muss ein **separater Dienst mit eigener Datenbank** neben Yuvomi sein | ja, mit Tests |
| Küchentablet ohne Guthaben | Benutzer und Dashboards; Rechte pro Feld schwierig | Rollen mit „voll / nur lesen / nichts“ je Modul; feldgenaue Rechte muss der eigene Dienst selbst prüfen | ja, in der eigenen API |
| Erinnerung bei offener Abholung | Benachrichtigungen über die HA-App | Push vorhanden; ob ein eigener Dienst sie auslösen darf, ist nicht dokumentiert | eigener Versand (z. B. ntfy oder Web-Push) |
| Betrieb | HA läuft noch nicht (Home-Lab Phase 3) | zusätzliche Node.js-App plus eigener Dienst, beide pflegen und sichern | eine App |

Quellen: [Yuvomi-Projektseite](https://github.com/ulsklyc/yuvomi) und
[Yuvomi MODULES.md](https://github.com/ulsklyc/yuvomi/blob/main/MODULES.md), gelesen am
30.11.2026; eine Testinstallation fand nicht statt. Laut Moduldokumentation laufen Module als
Browser-Code ohne eigenen Server und ohne Sicherheits-Sandbox; ein Modul kann alles, was das
gerade angemeldete Familienmitglied darf. Eigene Logik und Daten gehören in einen getrennten
Dienst.

**Ergebnis:** Yuvomi würde Anmeldung, Familienkonten, Wandmodus und Push mitbringen. Der Kern
von homebase (Kürzel am Datum, Regeln aus Wochenrhythmus und Ausnahmen, MensaMax, feldgenaue
Rechte) müsste nach der Dokumentation trotzdem neu gebaut werden, und zwar in einem zusätzlichen Dienst neben einer
fremden App. Das erhöht den Wartungsaufwand, statt ihn zu senken. **Empfehlung: eigene App.**
Home Assistant bleibt für Haus und Energie zuständig. Später kann homebase einzelne Werte an HA
liefern, etwa „Abholung offen“ für ein Wanddisplay.

## 5. Empfohlene erste Etappe (A): Familienansicht mit Beispieldaten

**Ziel:** Beide Eltern beantworten auf Handy und Tablet ohne Erklärung „Wer holt morgen ab und
ist das Essen geregelt?“, mit erfundenen Daten, ohne echte Dienste.

**Umfang:**

1. Kleine Web-App (Vorschlag: Python wie der Prototyp, schlanker Webserver, HTML ohne fremde CDN),
   lokal per Docker startbar.
2. Daten aus Beispieldateien: zwei Kinder, zwei Eltern, Großeltern, Wochenrhythmus je Kind,
   Ausnahmen, Schließtag, Essensstatus inklusive „unbekannt“ und „kein Angebot“, Abrufzeiten.
3. Regeln als getestete Funktionen: gültiger Plan je Kind und Tag, „Abholung offen“,
   „Essen fehlt“, „Kein Angebot · Versorgung klären“, „Bestellung prüfen“ bei zu altem oder
   fehlendem Stand, Zeitzone Europe/Berlin.
4. Ansichten „Heute“ und „Woche“ nach `DESIGN.md`, hell und dunkel, Handy bis PC.
5. Zwei Zugänge: **Eltern** und **Familienbildschirm**. Die API liefert dem Familienbildschirm
   kein Guthaben und keine privaten Termindetails.

**Nicht in Etappe A:** Google, MensaMax, Push, Ausnahmen erfassen, Bestellen oder Abmelden,
Betrieb auf dem Server.

**Abnahmekriterien (beobachtbar):**

| # | Kriterium | Nachweis |
|---|---|---|
| A1 | Für jeden Beispieltag stimmt die angezeigte Abholperson je Kind mit Wochenrhythmus und Ausnahme überein. | automatischer Test über alle 7 Tage der Demo-Woche |
| A2 | „Essen fehlt“ erscheint, wenn Kita und Essen geplant sind und der Anbieter aktuell bestätigt, dass keine aktive Bestellung vorliegt („Nicht bestellt“ oder „Abbestellt“). Bei einem fehlerhaften oder zu alten Eintrag erscheint „Bestellung prüfen“, auch wenn laut Plan kein Essen vorgesehen ist. Fehlt der Eintrag ganz, wird bei geplantem Essen ebenfalls „Bestellung prüfen“ angezeigt. | Tests mit je einem Fall pro Zustand |
| A3 | „Kein Angebot“ an einem Kita-Tag zeigt „Kein Angebot · Versorgung klären“; an Schließtagen und bei bewusstem Verzicht gibt es keinen Hinweis. | Tests |
| A4 | Die Antwort der API für den Familienbildschirm enthält keine Felder für Guthaben, Preise oder private Termintitel. | API-Test, der die Antwort auf diese Felder prüft |
| A5 | Ohne Anmeldung liefert die API nichts. | API-Test |
| A6 | „Heute“ und „Woche“ sind in 375 px Breite und am PC ohne waagerechtes Scrollen bedienbar, hell und dunkel, mit Tastatur; Essenskürzel haben mindestens 44 × 44 px Berührungsfläche und einen Namen für Screenreader. | automatisierter Browsertest plus Bildschirmfotos im PR |
| A7 | Beide Eltern finden in der Demo-Woche ohne Einweisung den Tag mit offener Abholung und sagen, welches Kind betroffen ist und was zu klären ist. | Familientest, Ergebnis im PR notiert |
| A8 | `bash scripts/qa.sh` und die CI sind grün; im Repo stehen nur erfundene Daten. | CI |

## 6. Entscheidungen der Familie

| # | Frage | Optionen | Empfehlung |
|---|---|---|---|
| E1 | **Rollen und Geräte:** Wer bekommt welchen Zugang, was sieht das Küchentablet? | nur Eltern · Eltern + Familienbildschirm · zusätzlich Großeltern | Eltern + Familienbildschirm. Großeltern vorerst ohne eigenen Zugang, Eltern tragen ihre Zusagen ein. |
| E2 | **Kalenderzuordnung:** Welcher Google-Kalender ist der Familienkalender, gibt es „Omi + Opa“ als eigenen Kalender, wie werden Termine einer Person zugeordnet? | Teilnehmer der Einladung · Kürzel im Titel · eigener Kalender je Person | Ein Familienkalender, „Omi + Opa“ separat; Zuordnung über Teilnehmer, sonst „nicht zugeordnet“ und kein Konfliktalarm. |
| E3 | **Datenweg im Pilot:** Woher kommt der Essensstatus? | Export vom Windows-PC · eigener Lesezugang auf dem Server | Eigener Lesezugang auf dem Server (neues, getrenntes Kennwort), sobald das Home-Lab-Backup getestet ist. Bis dahin Beispieldaten. |
| E4 | **Fristen und Aktualität:** Bestell- und Abbestellfrist der Kita, ab wann gilt ein Stand als zu alt, wann wird erinnert? | – | Fristen bei der Kita erfragen; Vorschlag „zu alt“: MensaMax nach 30 Stunden, Kalender nach 15 Minuten; Erinnerung am Vortag 18 Uhr. |
| E5 | **Wiederanlauf nach Fehlern:** Wer wird informiert, wenn eine Änderung unklar ausgeht, und darf die App danach selbst nachlesen? | – | Die App liest selbst nach und informiert die Person, die die Aktion ausgelöst hat; nie automatische Wiederholung einer Buchung. |
| E6 | **Begriffe:** Welche Wörter sieht die Familie? | – | Vorschlag: „Bestellt“, „Nicht bestellt“, „Kein Angebot“, „Kein Essen geplant“, „Stand unbekannt“, „Abbestellt“; Hinweise „Essen fehlt“, „Bestellung prüfen“, „Abholung offen“. |
| E7 | **Datenhaltung:** Was speichert der Server und wie lange? | nur letzter Stand · Verlauf aller Abrufe | Nur der letzte Stand je Kind und Tag (Status, Gericht, Abrufzeit) plus das Aktionsprotokoll aus L5. Guthaben nur als aktueller Wert, kein Verlauf. Termine nur als letzter bekannter Stand der laufenden und nächsten Woche (Zeit, Titel, Zuordnung), damit die Ansicht bei Ausfall und nach Neustart weiter etwas zeigt; der Familienbildschirm erhält private Titel nie. Alternative: Titel gar nicht speichern, dann zeigt der Kalender bei Ausfall nur „Stand unbekannt“. Tage älter als 60 Tage löschen. Widerruf: Zugang beim Anbieter entziehen und lokale Daten per Befehl löschen. Entscheidung vor Etappe C, festgehalten im Datensteckbrief. |

### Getroffene Entscheidungen (30.11.2026)

| # | Entscheidung der Familie |
|---|---|
| E1 | Zugänge **Eltern** und **Familienbildschirm**. Beide Eltern sind Admin (alle Rechte inkl. Einstellungen). Großeltern vorerst ohne Zugang. |
| E2 | **Familienkalender** für alles Gemeinsame; Zuordnung zu einer Person über Gast-Einladung im selben Termin (keine Kopie). **Persönliche Kalender** für Termine einer Person, von homebase **mit Titeln** gelesen; private Titel erscheinen nie auf dem Familienbildschirm. „Omi + Opa“ als eigener Kalender. Ausnahmen der Kinder werden in homebase erfasst, nicht im Kalender. |
| E3 | Eigener MensaMax-Lesezugang auf dem Server (neu eingerichtetes Kennwort), sobald das Home-Lab-Backup getestet ist. Bis dahin Beispieldaten. |
| E4 | Grenzwerte für „zu alt“ und Erinnerungszeiten sind **Einstellungen der Admins**. Startwerte: MensaMax 30 Stunden, Kalender 15 Minuten, Erinnerung am Vortag 18 Uhr, bei kurzfristiger Änderung sofort. Kita-Fristen liefert die Familie nach. |
| E5 | Unklare Aktionen liest homebase selbst nach (auch nach Neustart) und informiert die auslösende Person; keine automatische Wiederholung von Buchungen. |
| E6 | Begriffe wie in der Empfehlung oben. |
| E7 | **Mit Verlauf, 1 Jahr:** Abrufe, Essensstatus und Guthaben werden ein Jahr aufbewahrt und danach automatisch gelöscht. Zugang entziehen und alle Daten löschen ist jederzeit möglich. Verschlüsseltes Backup im Home-Lab. |

**Ergänzung zu E2 (30.11.2026, Nutzerentscheidung, Etappe B):** Termine der Erwachsenen werden
nicht mehr als Ausnahme erfasst. Ein Kalendertermin mit Uhrzeit, der eine zuständige Person zur
Bring- oder Abholzeit bindet, macht die Aufgabe offen; ausgewertet werden nur Zeit und Person.
Termine eines Kindes in der Kita-Zeit erzeugen nur einen Hinweis mit vorausgefüllter Ausnahme;
Ausnahmen der Kinder werden weiterhin in homebase gespeichert. Die Übernahme einer offenen Aufgabe
wird in homebase eingetragen („Wer übernimmt?“); ab Etappe E kann homebase dafür einen Eintrag im
Kalender der übernehmenden Person anlegen (eigene Freigabe, technische Kennung gegen Doppelalarm).

**Änderung zu A3 und E6 (30.11.2026, Nutzerentscheidung):** Der Hinweis „Bestellung prüfen“
heißt „Mittagessen prüfen“. Zeigt MensaMax noch kein Gericht an, ist Bestellen trotzdem möglich;
„Kein Angebot“ erzeugt deshalb keinen Hinweis mehr und erscheint als „Noch kein Gericht
angezeigt“. Der Hinweis „Kein Angebot · Versorgung klären“ entfällt.

**Ergänzung zu E2 (30.11.2026, Nutzerentscheidung):** Termine aus den persönlichen Kalendern
erscheinen auf dem Familienbildschirm mit Titel. Nur Termine, die in Google Kalender als
vertraulich bzw. privat markiert sind, erscheinen dort neutral als „Privater Termin“ mit Person.
Das gilt für alle Kalender. „Private Termintitel“ in Etappe A (Kriterium A4) meint diese
vertraulichen Termine.

**Änderung zu E3 und Etappe C (01.12.2026, Nutzerentscheidung):** Der lesende Pilot läuft zuerst
lokal auf dem Windows-PC, nicht auf dem Home-Lab-Server. Echte Daten bleiben auf diesem PC; Backup,
Reverse Proxy und Tailscale sind dafür keine Voraussetzung (L12 gilt erst für den Server-Betrieb).
Google wird über die Calendar API mit reinem Leserecht gelesen, MensaMax mit dem gehärteten
Lesecode des Prototyps (L15 umgesetzt in `homebase/quellen/mensamax.py`). Festgehalten als ADR im
Home-Lab-Repo; Bedienung in [`lesender-pilot.md`](lesender-pilot.md).

## 7. Reihenfolge der nächsten Etappen

Diese Reihenfolge ersetzt die drei bisherigen Zählungen (L11).

| Etappe | Inhalt | Voraussetzung | Weiter, wenn |
|---|---|---|---|
| **A** | Familienansicht mit Beispieldaten (Abschnitt 5) | Freigabe durch die Familie, E1 und E6 | A1–A8 erfüllt |
| **B** | Wochenrhythmus und Ausnahmen in homebase erfassen, Vorschau der Folgen (nur Anzeige, keine Aktionen) | E4 (Fristen) | Tests für Krankheit über mehrere Tage, spätere Bringzeit, geteilte Betreuung, Längerarbeiten; Familientest |
| **C** | Lesender Pilot: Google-Kalender und MensaMax lesend auf dem Server | Home-Lab: Backup mit Restore-Test, Reverse Proxy, Tailscale; E2, E3, E7; Lesecode gehärtet (L15) | Eine Woche Familienbetrieb; Ausfall einer Quelle oder geänderte Anbieterseite zeigt „Stand unbekannt“; Wiederherstellung getestet |
| **D** | Erinnerungen und Push (offene Abholung, fehlendes Essen) | C | Je Erinnerungszeitpunkt höchstens eine Nachricht; Erinnerung endet nach Zusage |
| **E** | Aktionen einzeln freigeben: Abholung übernehmen, Essen abmelden, später neutraler Outlook-Block | D, E5, Aktionsprotokoll (L5) | Tests für Teilfehler, Wiederholung, abgelaufene Frist; echte Buchung nur bei echtem Bedarf |
| **F** | Erweiterungen (Listen, Sprache, Energie, Unterlagen) | Nutzen belegt | Datensteckbrief und Rückweg je Erweiterung |

Der Windows-Prototyp bleibt bis zu einem eigenen Beschluss nach Etappe E der Betriebsweg.

## 8. Grenzen dieses Reviews

- Keine echten Konten, Kalender oder Zugangsdaten gelesen; nur erfundene Daten.
- Yuvomi wurde nur anhand der Dokumentation bewertet, nicht installiert.
- Der Entwurf wurde in Handybreite und hell im Vorschaufenster geprüft; dunkles Design,
  Tastatur und Tablet-Größe nicht.
- MensaMax-Fristen und das tatsächliche Verhalten von Google bei Serienausnahmen sind nicht
  geprüft; sie gehören in Etappe B bzw. C.
