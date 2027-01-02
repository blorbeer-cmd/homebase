# Design von homebase

**Entwurf für den Review.** Das Küchentablet dient dem schnellen Überblick; Alltagsänderungen gehen dort ebenfalls (seit 07.12.2026). Das Handy ist der bevorzugte Ort für Änderungen. Die Wochenansicht unterstützt zusätzlich die Planung am PC.

Für persönliche Zugänge startet dieselbe Oberfläche auf Handy und Rechner mit **Mein Tag**.
Eigene Bring- und Abholaufgaben und Änderungen stehen zuerst, gefolgt von gemeinsam offenen
Punkten und dem Tagesablauf. Auf breiten Bildschirmen können Aufgaben und Tagesablauf
nebeneinander stehen. Der Gerätezugang öffnet den gemeinsamen Überblick mit Abholung und
ausgeschriebenem Essensstatus für heute und morgen vor dem ausführlichen Tagesablauf.

## Persönliche Handyansicht

- Bis 759 px stehen **Übersicht**, **Essen**, **Ausnahmen** und **Profil** als Symbole mit Kurzlabel
  unten (Entscheidung des Nutzers vom 24.12.2026; „Organisieren“ gibt es nur noch am PC und Küchentablet).
- **Kopfzeile am Handy:** in jedem Bereich dieselbe flache Zeile, 40 px hoch, mit Linie darunter: links das Logo (`--handy-logo`, 26 px) und
  der Titel (`--handy-titel`, 700), rechts die Knöpfe. Darüber stehen nie Reiter. Unterseiten haben statt des Logos einen Pfeil zurück.
- **Übersicht am Handy** (Entscheidung des Nutzers vom 26.12.2026): Oben steht nur „Übersicht“ und rechts **„Stand 06:40“** mit dem Abrufknopf, wie in Essen.
  Eigene Aufgaben und Tagesablauf stehen in getrennten Flächen.
- **Datumskarte:** schwebt am Handy in Daumennähe über der Fußleiste, in Tag und Woche gleich, bis 560 px Breite so flach und an derselben Stelle wie der Zeitraum in Essen (darüber, etwa quer gehalten, steht der Zeitraum in Essen oben): ‹, Datum mit Zusatz („Heute“ mit „Do., 3. Dez.“, sonst
  „Mi., 9. Dez.“ mit „in 6 Tagen“, in der Woche „KW 49“ mit „30.11. bis 06.12.“; auf schmalen Handys untereinander, ohne dass die Zeile höher wird), › und **ein** Knopf für die Ansicht. Er zeigt die gewählte Ansicht („Tag“ oder
  „Woche“) mit Wechselzeichen, ein Tipp wechselt. Er ist immer gleich breit; beim Umschalten verschiebt sich nichts in der Zeile. **Heute** schwebt darüber und erscheint nur,
  wenn ein anderer Tag bzw. eine andere Woche zu sehen ist; der Pfeil zeigt, in welcher Richtung heute liegt.
- Ein Tipp auf das Datum klappt in derselben Karte den **Monatskalender** nach oben auf. Er bleibt offen, auch nach der Wahl eines Tages, beim Blättern, beim Wechsel zwischen
  Tag und Woche und beim Neuladen der Seite, bis man ihn mit einem Tipp auf das Datum oder Escape zuklappt. Pfeile und waagerechtes Wischen wechseln den Monat.
  Die Übersicht aktualisiert sich auch bei offenem Kalender; gezeigter Monat und Fokus bleiben dabei stehen.
  Aussehen wie „Eigener Zeitraum“ in Essen: heute umrandet, die Auswahl gefüllt, die gewählte Woche als Band. Eine Raute kennzeichnet eigene Änderungen
  bei Bringen oder Abholen. Ein Fragezeichen mit einer Textlegende markiert Tage mit unklarem Änderungsstand, auch wenn bereits eine Änderung bekannt ist.
  Bei einem Abruffehler oder offline steht der Status als Text im Kalender. Vertikales Scrollen und die Zurück-Geste am Bildschirmrand bleiben beim Browser.
- Die Formulare für Zeitraum und Ausnahmen zeigen den Monatskalender direkt im Formular, ohne Datumsknopf. Waagerechtes Wischen im Tag (Aufgaben, Tagesablauf und die freie
  Fläche darunter) wechselt den Tag, in der Woche (Liste und freie Fläche darunter) und über die Essensliste die Woche.
- **Karussell beim Wischen** (Entscheidung des Nutzers vom 25.12.2026), gleich in Tag, Woche, Monatskalender und Essen: Die
  Seiten liegen wie die Seiten eines Würfels, der Nachbar dreht sich beim Ziehen mit herein. Ab einem Viertel der Breite (höchstens 80 px) oder mit
  schnellem Schwung rastet er ein (320 ms), sonst dreht sich alles zurück (260 ms). Danach leuchtet das Datum kurz auf. Bis der Nachbar geladen
  ist, steht dort „… wird geladen“, nie ein unbelegter Stand. Dauert der Abruf nach dem Einrasten länger als 0,4 s, steht „… wird aktualisiert“ darüber, auch wenn das Bild erst später kommt. Eine
  neue Berührung schließt das Einrasten sofort ab. Ein zweiter Finger bricht ab, auf einer vergrößerten Seite wird nicht geblättert. Mit
  „Bewegung reduzieren“ blendet der neue Inhalt nur über. Der Wochenrhythmus im Profil behält Hinaus- und Hereingleiten, weil dort Eingaben stehen.
- Die Woche zeigt sieben Tageszeilen: Die Zeile nennt alle Ausnahmen des Tages untereinander
  (offene Punkte zuerst und auffällig, vorläufige mit „Vorläufig: Kalender veraltet“, dann
  Abwesenheiten wie „Bleibt zuhause“ oder Schließtag, abweichendes Bringen und Abholen mit Uhrzeit, „Isst nicht
  mit“, entfallene Termine), jeweils klein darunter die Kinder und die Notiz genau dieser Ausnahme;
  gleiche Angaben mehrerer Kinder stehen in einer Zeile. Darunter stehen leise die Termine des Tages
  mit Uhrzeit, ein Termin aus veraltetem Kalender mit „(Stand veraltet)“. Ohne Ausnahme steht „Kita wie geplant“ bzw. „Keine Kita“. Ein Tipp auf die
  Zeile oder das Datum öffnet den Tag. Heute steht das Datum als dunkle Marke. Das Essen je Kind steht als kleines Zeichen (Farbe oder Foto mit Plakette)
  unter dem Datum; zusammen sind sie ein Knopf (Berührungsfläche `touch`), der das Essen des Tages mit
  ausgeschriebenem Status je Kind öffnet und von dort die Details eines Kindes. Das Essensfenster
  schließt der Knopf unten, sonst ein kleines Kreuz oben rechts, oder ein Tipp neben das Fenster. Waagerechtes Wischen über die Liste wechselt die
  Woche. Ein unklarer Stand steht einmal als Text über der Liste
  und als „?“ am Datum des Tages; eine Zeile ohne bekannte Änderung nennt dann „Stand unklar“
  statt „Kita wie geplant“.
- **Organisieren → Essen** steht am Handy ohne Reiter; Aufbau siehe Abschnitt „Essen-Ansicht“.
- **Profil** am Handy: Kopfzeile „Profil“ über der Liste, auf jeder Unterseite der Pfeil zurück vor ihrem Titel; Abschnitte als flache Zeilen mit
  Trennlinie statt Karten.
- **PC und Tablet:** Kopf der Übersicht aufgebaut wie in Essen: oben die Reiter Tag/Woche, darunter links der Titel und rechts „Stand 06:40“ mit Abrufknopf, „Heute“ (nur wenn nötig)
  und die Datumszeile in einem Rahmen (‹, Wochentag über Datum bzw. „KW 49“ über dem Zeitraum, ›). Das Datum darin öffnet die Datumsauswahl. Persönliche Zugänge am PC haben den
  Monatskalender mit Änderungsmarken fest als Spalte links (ab 1000 px Breite); das Küchentablet zeigt ihn nicht
  (gemeinsames Gerät). Im Tagesablauf steht der Kalender als Etikett am Termin und die Endzeit unter der Startzeit.
- **Ausnahmen** (Organisieren, Entscheidung des Nutzers vom 26.12.2026, gleiche Bedienung wie Essen) zeigen zuerst die **Liste**
  in den Gruppen „Heute“, „Diese und nächste Woche“ und „Später“; ab Tablet stehen die Gruppen nebeneinander. Jede Zeile hat das
  Zeichen des Kindes (Farbe und Foto aus Profil → Kinder und Erwachsene; der Name steht im zugänglichen Text und sichtbar, wenn das Zeichen nicht eindeutig ist), die Art, das Datum („Fr 4.12. bis Mo
  7.12.“, ein einzelner Tag nur einmal) und Einzelheiten; was offen ist, steht hervorgehoben als Text. Am Handy schwebt unten eine Leiste
  mit Anzahl und „Ausnahme eintragen“, am PC steht der Knopf neben dem Titel.
- **Filter der Ausnahmen:** Kinder, Grund und Zeitraum als Auswahlknöpfe wie in Essen, am Handy hinter dem Filtersymbol neben dem Titel.
  „Eigener Zeitraum …“ öffnet den Monatskalender. „n von m Ausnahmen“ und „Filter zurücksetzen“ erscheinen nur bei aktivem Filter, er bleibt
  beim Neuzeichnen erhalten. Ohne Treffer steht „Keine Ausnahme passt zu diesem Filter.“.
- **Ausnahme eintragen** ist ein Fenster (am Handy von unten) mit zwei Schritten. Zuerst die Angaben: Art, Kinder (ein Kästchen je
  Kind, das erste ist vorgewählt), Tag oder Zeitraum nur im Monatskalender (je nach Art ein Tipp oder Anfang und Ende; Tage mit einer
  Ausnahme tragen eine Marke, die Legende „Tag mit Ausnahme“ und denselben Text im zugänglichen Namen), dazu „Schon eingetragen“ für die
  gewählten Tage und die übrigen Felder. „Weiter zur Vorschau“ zeigt danach „Das ändert sich“ nach Tagen mit „Zurück“ und „Speichern“.
  Ein begonnener Entwurf bleibt beim Schließen erhalten, „Zurücksetzen“ verwirft ihn; unveränderte Vorgaben aus einem Hinweis verfallen.
  Solange gespeichert wird, bleibt das Fenster offen. Hinweise mit „Ausnahme eintragen“ öffnen es vorausgefüllt. Unter dem
  Feld „Notiz zum Kind“ steht, wer sie liest: bei „Bleibt zuhause“ nur die Eltern, sonst auch das Küchentablet. Mehrere Kinder heißt: eine
  Vorschau, ein Speichern, gespeichert wird je Kind eine eigene, einzeln löschbare Ausnahme.
- **Essen gleich abbestellen** (Aufträge des Nutzers vom 27. und 28.12.2026): In „Das ändert sich“ steht bei „Bleibt zuhause“ und „Isst nicht mit“ zuerst ein Kasten mit
  Haken, Tagen, Kindern, Frist und Erstattung; was der Haken auslöst und eine fehlende Frist stehen hinter „i“ (Rückmeldung des Nutzers vom 27.12.2026: weniger Erklärtext).
  Er nennt bestellte Tage und Tage, an denen Essen geplant, der Stand aber unbekannt ist. Diese liest homebase nach dem Speichern zuerst und bestellt nur ab, was bestellt
  ist; der Kasten sagt das in einer Zeile und nennt nie einen Klärungsbedarf dafür. Ist der Stand bekannt und nichts bestellt, steht nur „Kein Essen bestellt, nichts
  abzubestellen.“ da. Mit Haken nennt die Tagesliste darunter das Essen nicht noch einmal, ohne Haken steht dort „Essen noch bestellt“. Der Haken ist gesetzt, der Knopf
  heißt dann „Speichern und abbestellen“: eine Bestätigung für beides. Ist die Bestellfrist für einen Tag vorbei, steht die Warnung dabei und der Haken ist nicht gesetzt.
  Tage mit abgelaufener Abbestellfrist stehen mit Grund unter „Nicht dabei“. homebase speichert zuerst die Ausnahme und bestellt danach ab. Das Ergebnis steht je Kind
  und Tag in einem Fenster („Abbestellt“, „War nicht bestellt“, „Stand unbekannt“), das während des Sendens zugehen darf; es steht danach auch hinter der Glocke. Klappt
  das Abbestellen nicht, bleibt die Ausnahme gespeichert, und „Abbestellung prüfen“ führt zu Essen. Ohne echtes Buchen fehlt der Kasten.
- **Essen wieder bestellen** (Auftrag des Nutzers vom 28.12.2026): Nach dem Löschen von „Bleibt zuhause“ oder „Isst nicht mit“ bietet ein Fenster an, das Essen der wieder
  geplanten Tage zu bestellen: bekannte Tage mit Preis, unbekannte mit „Preis laut MensaMax“. Bestellt wird erst mit „Bestellen“, „Nicht jetzt“ ändert nichts. Ist
  nichts zu bestellen, erscheint kein Fenster.
- **Ausnahme löschen** fragt in einem eigenen Fenster nach und nennt, was danach gilt (Wochenrhythmus oder weitere Ausnahmen an diesen
  Tagen). Der Fokus steht auf „Behalten“. Schlägt es fehl, bleibt das Fenster mit dem Grund offen.
- **Nächste Schritte:** Nach dem Speichern oder Löschen steht das Ergebnis über der Liste, darunter ein Kasten mit Vorschlägen und dem Hinweis, dass nichts
  von selbst passiert. Bei „Bleibt zuhause“ und „Isst nicht mit“ „Abbestellung prüfen: <Kind>“ (öffnet Essen mit Aktion, Kindern und Tagen
  vorgewählt; gebucht wird erst nach der Vorschau dort; fehlt, wo homebase nicht echt bestellt, das Kind kein Essen hat, nichts bestellt ist oder die Abbestellung schon mitläuft), je nicht
  angekreuztem Kind „Dieselbe Ausnahme für <Kind>“ (Formular vorausgefüllt, mit eigener Vorschau) und je neu offenem Punkt „Wer
  übernimmt? <Kind> · <Datum>: …“ (vorausgefüllt mit der angemeldeten Person). Nach dem Löschen von „Bleibt zuhause“ oder „Isst nicht mit“ „Essen
  wieder bestellen: <Kind>“. Der Fokus springt zum Ergebnis, die Vorschläge folgen direkt in der Tab-Reihenfolge.
- Essenskürzel stehen neben **Tagesablauf**, die Bearbeitung bleibt beim Tagesablauf
  erreichbar. Die Endzeit eines Termins steht bei vorhandener Uhrzeit kleiner unter der
  Startzeit. Der Kalendername ist als farbiges Etikett sichtbar. Die immer gleiche
  Reihenfolge der Kalender hält die Farben über Tage hinweg stabil. Die Etiketten nutzen
  `lilac` und `plum`, `sky` und `ocean`, `pale-denim` und `denim-ink`, `stone` und
  `stone-ink` sowie `edge` und `ink`. Bei Google-Terminen ohne festgelegte Endzeit erscheint
  ab dem nächsten Abruf nur die Startzeit.

## Bedienstruktur

| Ansicht | Inhalt und Aktionen |
|---|---|
| **Navigation** | Auf dem Rechner und Küchentablet stehen **Übersicht** und **Organisieren** oben, **Dashboard** und Profil oben rechts. **Dashboard** ist ein Umschalter (gedrückt = an) für dieses Gerät: Er stellt die große Übersicht für die Küche ein (Abholen heute und morgen nebeneinander, größere Schrift, kein persönlicher „Mein Tag“), alle Funktionen bleiben. Ein begonnener Entwurf oder eine angezeigte Vorschau bleibt beim Umschalten stehen; die Ansicht folgt beim nächsten Wechsel. Beim Küchentablet ist er ohne eigene Wahl an, sonst aus; dieselbe Wahl steht unter Profil → Darstellung („Ansicht: Normal / Dashboard“). Die Unter-Reiter sind Übersicht „Tag / Woche“ und Organisieren „Essen / Ausnahmen“ (auch am Küchentablet, nicht am Handy: dort stehen beide in der Fußleiste); der Wochenrhythmus liegt unter Profil. Die Datumszeile enthält Pfeil zurück, Datumsauswahl und Pfeil vor; „Heute“ steht daneben, wenn etwas anderes zu sehen ist. Die persönliche Übersicht auf schmalen Geräten folgt der Bedienung oben. |
| **Tag bearbeiten** | Eltern und Küchentablet (seit 07.12.2026). Knopf im Kopf der Tagesansicht und „Bearbeiten“ unten an jeder Wochenkarte. Fenster mit offenen Punkten („Wer übernimmt?“; Punkte zum Essen stehen nur beim Mittagessen), einmal den Arten der Ausnahmen als Auswahlknöpfe (Datum vorausgefüllt, die Kinder wählt man im Formular), Mittagessen des Tages je Kind mit Zeichen, Status, Grund und „Bestellen“ bzw. „Abbestellen“ (zeigt erst Kind, Tag und Preis bzw. Erstattung, dann „Jetzt bestellen“ oder „Abbrechen“; ist keine Aktion möglich, steht der Grund am Kind, z. B. kein Menü in MensaMax oder kein Essen geplant) und den Terminen des Tages. |
| **Termin-Menü (⋯)** | Eltern und Küchentablet (am Tablet nur für nicht private Termine), an Terminen im Tagesablauf und in „Tag bearbeiten“: „In Google anzeigen“ (ab Kalenderanbindung) und „Umplanen …“ (Datum, Beginn, Ende mit Dauer; Vorschau der Folgen; nur Einzeltermine an einem Tag und nur innerhalb des abgerufenen Kalenderzeitraums). |
| **Heute** | Ganz oben **„Hinweise“** (seit 23.12.2026, alle Geräte): was heute und in den nächsten sieben Tagen zu klären ist, nach Tagen geordnet. Je Hinweis eine Zeile mit Tag, Kind und Punkt zum Aufklappen; darin Grund, Frist, Aktion und Quelle mit Uhrzeit. Hinweise von heute und morgen sind immer alle da, heutige gleich offen; insgesamt stehen mindestens zwei Zeilen da und der Rest hinter „… weitere“, damit Aufgaben und Abholung ohne Scrollen sichtbar bleiben. Gleicher unbekannter Bestellstand mehrerer Tage steht in einer Zeile. Ohne Hinweis fehlt der Bereich, auch ohne Entwarnung. Was dort steht, wiederholt sich darunter nicht; andere Tage als „Heute“ zeigen ihre Punkte weiter unter „Zu klären“. Darunter der Tagesablauf als Zeitachse: Ganztägiges und Abwesenheiten als Karten über der Achse, danach Bringen, Abholen und Termine nach Uhrzeit. Kinder mit gleichem Plan stehen in einer Zeile („Mila & Jonas“), auch bei offenen Punkten und Aufgaben: Gleiche Hinweise mehrerer Kinder stehen einmal. Ein offener Punkt ist genau einmal als Karte hervorgehoben (unter „Zu klären“, mit der Aktion „Wer übernimmt?“); im Tagesablauf, in „Meine Aufgaben“ und in der Karte „Morgen“ wiederholt er sich nicht als zweite Karte. „Wer übernimmt?“ öffnet ein Fenster in der Übersicht: Person wählen (die angemeldete ist vorgewählt), auf Wunsch eine Notiz, Vorschau „Das ändert sich“, speichern; bei gleichem Punkt mehrerer Kinder für alle zusammen (Entscheidung des Nutzers vom 26.12.2026). Bei „Mein Tag“ steht im Kopf nur der Titel; das Datum zeigt das Datumsfeld. Die Zeichen der Kinder stehen im Tagesablauf (bei „Heute“ neben dem Titel). Die reguläre Bringzeit steht im Wochenrhythmus. Daneben die Karte „Morgen“ (wer holt ab, offene Punkte) ohne eigenen Knopf zum Öffnen; dafür gibt es „Nächster Tag“ oben. Vortag, Datumsauswahl und nächster Tag stehen im Kopf. |
| **Woche** | Montag bis Sonntag als Karten. Kopf jeder Karte: Wochentag und Datum links (heute als dunkle Marke), die Zeichen der Kinder in derselben Zeile rechts; reicht der Platz nicht (schmale Karte, viele Kinder), steht die Reihe vollständig darunter. Darunter offene Punkte und dieselben Karten wie in „Heute“, kompakt und ohne Zeitleiste: Uhrzeit links, Karte rechts (Abholung, Abweichungen und Termine nach Uhrzeit, Ganztägiges darüber); ein farbiger Rand unterscheidet Kita (neutral), Familienkalender (`plum`), persönliche Kalender (`muted-ink`) und „Omi + Opa“ (`pine`), der Kalendername steht zusätzlich als Text am Termin, bei veraltetem Kalender mit „Stand veraltet“. Das Datum öffnet den Tag. Ein Zeichen öffnet den genauen Bestellstatus und das Gericht, sofern verfügbar. Vorwoche, Datumsauswahl (beliebiger Tag der gewünschten Woche) und nächste Woche stehen im Kopf. |
| **Essen** | Essen mehrerer Tage und Wochen ansehen, bestellen und abbestellen, Einzelheiten im Abschnitt „Essen-Ansicht“. Ein einzelnes Essen geht auch über das Essenskürzel und „Tag bearbeiten“. Eine offene Vorschau dort übersteht einen Verbindungsabbruch: Sie bleibt sichtbar, trägt „Stand unbekannt“ und ist gesperrt, bis der Stand wieder geprüft ist (ein Abruf, der vor dem Abbruch begann, zählt nicht). |
| **Profil** | Eine **Liste aller Themen** in den Gruppen Familie, Essen, Kalender, Dieses Gerät, Konto und App, auf jeder Breite gleich aufgebaut (am PC zweispaltig). Jede Zeile nennt rechts den aktuellen Stand („An“, „Verbunden“, „2 Kennwörter fehlen“); ist er nicht lesbar, steht dort „Stand unbekannt“, mit ungespeicherten Eingaben „Nicht gespeichert“. Eine Zeile öffnet **eine Seite mit genau einem Thema** und „‹ Profil“ zurück, es gibt keine Reiter. Seiten: Kinder und Erwachsene, Wochenrhythmus, MensaMax-Konten, Automatisch bestellen, Bestellfristen, Google Kalender, Mein Arbeitskalender, Nachrichten und Erinnerung, Darstellung, Ohne Netz (nur Fernzugang), Angemeldet, Changelog, Erweitert. Das Küchentablet und der Beispielbetrieb zeigen nur, was es dort gibt; das Küchentablet hat statt der Liste eine Seite mit Anmeldung, Darstellung und Changelog. **Angemeldet:** Abmelden, Code ändern (bisheriger Code, neuer Code, Wiederholung). **Nachrichten und Erinnerung:** für Eltern mit echten Daten zwei Schalter für dieses Gerät, Testnachricht, Ausgang der letzten Nachricht oder Grund als Text, warum es hier nicht geht (`docs/push.md`), dazu die Uhrzeit der Erinnerung für beide Eltern, die sofort gilt. **Kinder und Erwachsene:** Liste in den Gruppen Kinder, Erwachsene und Gemeinsame Kalender; je Zeile Kürzel, Name, eine Zeile Erklärung und ein Status als Text („Bereit“, „Kennwort fehlt“, „Google nicht verbunden“, „Nicht gespeichert“ …), darunter „… hinzufügen“. Ein Eintrag öffnet seine eigene Seite (PC: rechts neben der Liste, Handy: statt der Liste mit dem Pfeil zurück) mit eigener Leiste zum Speichern und „… entfernen“ getrennt davon. Kinder mit dem Haken „Essen über MensaMax bestellen“ (aus: kein Abruf, keine Bestellung, keine Automatik, keine Essenskürzel und keine Mittagsangabe im Wochenrhythmus für dieses Kind) und, wenn das Essen läuft, MensaMax-Konto und Kennwort, beides mit dem einen „Speichern“; Personen mit ihren eigenen Kalendern („Kalender von …“, „Kalender zuordnen“); „Gehört zu“ ordnet einen Kalender einer anderen Person zu oder macht ihn zum gemeinsamen Kalender (und umgekehrt), ohne ihn zu entfernen; den Google-Kalender wählt man aus der Liste von Google, sobald der Zugang verbunden ist. Ungespeicherte Eingaben bleiben beim Wechsel erhalten; hat ein anderes Gerät den Eintrag inzwischen geändert, wird nicht darüber gespeichert. Während des Speicherns ist der Eintrag nur lesbar („Wird gerade gespeichert …“). Ein Eintrag zu wählen oder zu wechseln lädt die Seite nicht neu und lässt sie nicht nach oben springen (am PC bleibt die Scrollposition, die Liste steht während des Ladens weiter). Entfernen (auch eines eigenen Kalenders) zeigt vorher die Folgen. **Google Kalender:** Zugänge verbinden und trennen. „Neu verbinden“ nimmt die gespeicherte Client-Datei, eine andere ist nur auf Wunsch nötig. Kennwort- und Google-Felder erscheinen nur, wo der Server das Einrichten erlaubt (am PC selbst; auf dem Home-Lab-Server mit persönlichem Elternzugang über HTTPS), sonst ein Hinweis mit Grund. Ohne Browser am Server (Handy, Fernzugang) folgt nach „Google-Anmeldung öffnen“ ein Feld für die Adresse der Seite „nicht erreichbar“ und „Anmeldung abschließen“. |
| **Datenstand** | Im Kopf der Übersicht steht „Stand 06:40“ (ein älterer Tag mit Datum) mit dem Abrufknopf daneben, wie in Essen. Es zählt der **älteste** Abruf hinter dem Gezeigten. Ist ein Stand veraltet oder unklar, steht dort amber und mit Warnzeichen „Veraltet: …“ bzw. „Stand unklar“. Der Abrufknopf ruft Kalender und die gezeigten Wochen aus MensaMax ab; währenddessen steht „Wird abgerufen …“, danach die neue Zeit oder „Abruf fehlgeschlagen“. Ein Tipp auf „Stand …“ öffnet das Fenster (Maus, Tastatur, Finger) mit Quelle und Abrufzeit je Kalender und für das Essen und den getrennten Knöpfen „Kalender abrufen“ und „MensaMax abrufen“. Im Beispielbetrieb fehlt der Abrufknopf, und die beiden Knöpfe im Fenster sind mit einem Hinweis auf echte Daten deaktiviert. |
| **Planen** (umgesetzt in Etappe B; Ausnahmen: Eltern und Küchentablet, Wochenrhythmus: nur Eltern) | „Ausnahme eintragen“ (nur Ausnahmen der Kinder; Termine Erwachsener kommen aus dem Kalender) mit Vorschau vor dem Speichern; der Hinweis „Termin während der Kita-Zeit“ öffnet das Fenster vorausgefüllt, Liste der anstehenden Ausnahmen mit „Löschen“ (fragt in einem Fenster nach; Einzelheiten oben unter „Ausnahmen“) und „Wochenrhythmus“ mit Wochenansicht (Mo–So, ein Tipp öffnet den Tag), je Kind Kita-Zeiten, Bring- und Abholperson, Mittagessen und je Elternteil Arbeitszeit; „Woche speichern“ speichert alle Tage gemeinsam ab „Gilt ab“. Bedienung: `docs/etappe-b.md`. |
| **Organisieren** | Eigener Einstieg für „Ausnahme eintragen“, „Essen verwalten“, „Einkaufsliste“ und „To-dos“ (der Wochenrhythmus liegt unter Profil). Schreibende Alltagsaktionen gibt es für Eltern und das Küchentablet; Wochenrhythmus, Familie, Google Kalender und die übrigen Themen im Profil sowie private Termine und private Gründe der Erwachsenen bleiben bei den Eltern. |
| **Ausnahme eintragen** | Art, betroffenes Kind und Zeitraum zuerst. Ausnahmen gibt es nur für Kinder: bleibt zuhause, später bringen, früher abholen, wer bringt oder holt ändert sich, isst nicht mit. Abwesenheiten der Erwachsenen (privater Termin, länger arbeiten, Dienstreise) kommen als Termin aus dem Kalender und erscheinen als Konflikt („Abholung offen“). Dann erscheinen die passenden Zeit- und Betreuungsfelder. Die Vorschau zeigt, welche Zuständigkeiten und Bestellungen betroffen sind. |
| **Wochenrhythmus** | Eigene Seite unter Profil; die alte Adresse unter Organisieren leitet dorthin um. Zuerst steht die **Woche**: je Tag eine Zeile mit den Betreuungszeiten (Kinder mit gleichem Tag zusammen, „Mila + Jonas 7:45–14:30“), darunter wer bringt und abholt und das Essen, dazu in derselben Form die Arbeitszeiten („Mama 8:00–14:00“, darunter „arbeitet“); ungespeicherte Tage tragen „Geändert“. Ein Tipp öffnet den **Tag** mit „‹ Woche“, dem Wochentag als Titel und einer Leiste Mo bis So zum Antippen; ein Punkt (und „geändert“ im zugänglichen Namen) kennzeichnet ungespeicherte Tage; waagerechtes Wischen über die Felder wechselt ebenfalls den Tag (Montag und Sonntag sind die Ränder). Eingaben bleiben beim Wechsel zwischen Woche und Tagen erhalten. **Uhrzeiten** sind Textfelder mit Direkteingabe („8“, „815“, „8:15“, „8.15“) und einer Vorschlagsliste im Viertelstundenraster; eine ungültige Eingabe springt auf den letzten Wert zurück und nennt den Grund. Ein neuer Kita-Tag übernimmt die Werte des Tages davor statt fester Zeiten. Im Tag übernimmt „Dieser Tag wie …“ (ein Feld oben) einen anderen Tag komplett, bei verschieden eingestellten Kindern „Wie Jonas“ den Tag des anderen Kindes, und „Übertragen …“ öffnet eine Auswahl der Wochentage („Mo–Fr wählen“ als Abkürzung), auf die der Tag kopiert wird; alles ändert nur den Entwurf. Kinder mit gleichem Tag stehen als eine Gruppe („Mila + Jonas“) und werden gemeinsam geändert, „Getrennt einstellen“ löst sie auf. „Woche speichern“ steht in der Leiste zum Speichern. Ohne konkrete Datumsangaben. Die ganze Woche lässt sich bearbeiten und gemeinsam speichern. Je Elternteil und Wochentag gibt es Arbeitsblöcke, je Kind Betreuung, Mittagsteilnahme und Bring-, Abhol- und Betreuungsregeln. Ein Gültigkeitsbeginn ist eine Einstellung für die Wochenregel. Einzelne Ausnahmen haben ihr eigenes Datum. |
| **Essen verwalten** | Gericht, tatsächlicher Bestellstatus und relevantes Guthaben. Der Änderungsablauf verlangt eine eindeutige Auswahl von Kind, Zeitraum und Aktion. Vor einer Bestellung sind Anzahl und Gesamtpreis sichtbar. |

### Essen-Ansicht

Organisieren → Essen gibt es nur mit echten Daten. Mit Beispieldaten steht dort ein Hinweis mit dem Weg zur Übersicht, wo sich einzelne Essen probeweise
bestellen und abbestellen lassen. Mit echten Daten zeigt Organisieren → Essen die gemeinsame Bestelloberfläche von homebase und LunchLoop als Wochenliste mit
Zeitraum, Filtern, Aktionsleiste, Vorschau und Ergebnis. Die Detailtafel hat nur LunchLoop, weil man dort das Menü wählt (Entscheidung des Nutzers
vom 23.12.2026). Gestaltet wird sie in LunchLoop. Für homebase gilt zusätzlich:

- Am Handy (persönlicher Zugang) steht oben die Kopfzeile wie überall: „Essen“, der kurze Abrufstand („Stand 06:56“, Antippen zeigt den ganzen Text,
  Fehler stehen immer ausgeschrieben da) und der Abrufknopf. Ein ausgeschriebener Text steht unter dieser Zeile, sie selbst bleibt gleich hoch. Auch
  Hinweise folgen erst danach. Der Zeitraum steht nur in der flachen Zeile ganz unten, in Daumennähe und auf derselben Höhe wie die Datumszeile der Übersicht (bis 560 px Breite, darüber oben). Die
  Aktionsleiste schwebt als eigener Kasten knapp darüber (Entscheidungen des Nutzers vom 26.12.2026). Das Symbol am Zeitraum öffnet die Filter über beiden Kästen, ein Punkt daran zeigt, dass Kinder oder Wochentage ausgeblendet sind.
- Je Woche steht ein Quadrat je Kind und Tag, darüber Wochentag und Datum; das heutige Datum ist hervorgehoben. Ein Tipp auf das Quadrat wählt den Tag,
  ein Tipp auf den Kopf der Woche klappt Gericht, Preis und Hinweise auf.
- Die Vorschau vor dem Bestellen zeigt dieselbe Wochenliste, nur mit den gewählten Tagen, dazu Zahl und Kosten je Woche und das geschätzte Guthaben
  danach. Ein Tipp auf ein Quadrat wählt den Tag ab. Was vom üblichen Preis abweicht oder nicht gesendet wird, steht immer unter der Woche
  (Entscheidung des Nutzers vom 24.12.2026).
- Die Aktionsleiste schwebt am unteren Rand, am Handy über der Navigation, dort nur mit den Zahlen je Kind und den Knöpfen. Ein fertiger Auftrag erscheint als kurze Meldung darüber (Abschnitt „Mitteilungen“).
- Solange eine Bestellung läuft, steht unter der Überschrift „Bestellung läuft“ mit „12 von 40 bearbeitet“, Balken und „Abbrechen“, auch nach dem erneuten
  Öffnen der App und auf anderen Geräten. Die Tage heißen dort und in Heute, Tag und Woche „Wird bestellt“ bzw. „Wird abbestellt“ statt „Stand unbekannt“;
  „Bestellt“ steht erst da, wenn MensaMax es bestätigt (Entscheidung des Nutzers vom 25.12.2026), und zwar Woche für Woche schon während des Auftrags.
- Während eines Abrufs aus der App (nicht beim geplanten Abruf und nicht, wenn die Automatik liest) steht an derselben Stelle „Abruf läuft“ mit „Kind 1 von 2, Woche 3 von 12“, Balken und „Abbrechen“, auch nach dem erneuten Öffnen
  der App und auf anderen Geräten. Ein Abbruch liest die aktuelle Woche zu Ende, die übrigen behalten ihren Stand (Entscheidung des Nutzers vom 27.12.2026).
  Jede Woche erscheint, sobald sie gelesen ist; Guthaben und Meldungen folgen am Ende.
- **Fortschrittskreis (in allen Bereichen, auch am Küchentablet):** Solange gelesen, bestellt oder abbestellt wird, schwebt unten rechts über den haftenden Leisten ein Kreis mit dem
  Fortschritt („3/10“, ab 100 in Prozent), auch wenn ein anderes Gerät es gestartet hat. Nur solange die große Leiste in Essen im Bild ist, fehlt er: Sie zeigt dasselbe (Entscheidung des Nutzers vom
  28.12.2026). Antippen klappt die große Leiste mit „Abbrechen“ auf; nochmal antippen, ein Tipp daneben oder Escape schließt sie. Laufen mehrere Vorgänge, zeigt er den wichtigsten. Eine angehaltene
  Bestellung geht vor: Der Kreis wird orange mit „!“. „?“ heißt keine Verbindung, „…“ startet, wartet oder endet gerade. Der Kreis nennt keine Namen, den ganzen Text hat
  der Vorleser. Danach zeigen Übersicht, Tag und Woche den neuen Stand von selbst.
- Weitere Bestellungen werden eingereiht (höchstens drei warten) und starten von selbst nacheinander. Die Vorschau sagt das vor dem Bestätigen. Darunter steht je
  wartender Bestellung „Bestellung wartet“ mit Kindern, Datum, Zahl der Tage und „Abbrechen“. Fehlt der vorigen eine Bestätigung von MensaMax, hält die Reihe an, bis
  jemand „Fortsetzen“ tippt. „Tag bearbeiten“ und die Schnellbestellung am Essenssymbol nennen das Warten, auch wenn die Antwort
  verloren ging. In Heute, Tag und Woche heißen die Tage „Wartet – noch nicht bestellt“; bei angehaltener Reihe stehen sie unter „Zu klären“ mit Verweis auf „Essen“.
  Nach einem Neustart wird nichts nachgeholt, sondern „nicht gesendet“ gemeldet (Entscheidung des Nutzers vom 25.12.2026).
- Wischen über die Liste blättert den Zeitraum wie die Pfeile: nach links weiter, nach rechts zurück. Der Nachbar-Zeitraum
  dreht sich beim Ziehen mit herein (Karussell wie in Tag und Woche; Wünsche des Nutzers vom 24. und 25.12.2026).
- Die Liste zeigt zuerst zwölf Wochen ab der Woche, die in der Übersicht gewählt ist, ohne Wahl ab der laufenden (Wunsch des Nutzers vom 26.12.2026). Kalender, Pfeile und „1 bis 12 Wochen“ ändern den Zeitraum. Er bleibt
  wie die Filter für Kinder und Wochentage auch beim Neuladen der Seite, bis der Tab geschlossen wird oder man sich abmeldet (Rückmeldung des Nutzers
  vom 25.12.2026). Ohne Haken gelten alle offenen Tage der gezeigten Wochen, Kinder und Wochentage (Rückmeldung des Nutzers vom 23.12.2026). „Heute“ schwebt über
  der Aktionsleiste, sobald die laufende Woche nicht zu sehen ist, auch bei ausgeschaltetem Buchen.
- Gehört das gemeinsame Datum zu einer Woche des Zeitraums, ist diese beim Öffnen in Sicht. Liegt es außerhalb, beginnt die Liste mit seiner Woche. Ein
  vergangenes Datum zeigt die Liste nicht; Übersicht und Ausnahmen machen trotzdem dort weiter.
- Nach „Abbestellung prüfen“ haftet der Hinweis zur Prüfung oben, solange Tage der Ausnahme angehakt sind, und die erste angehakte Woche steht
  darunter in Sicht. In niedrigen Fenstern (unter 600 px) haftet er nicht. Dort wird nur so weit gescrollt, wie der Hinweis ganz zu sehen bleibt.
- Vor jedem Kind steht ein Kreis in seiner Farbe, auf Wunsch mit Foto. Eltern stellen beides unter Profil → Kinder und Erwachsene beim Kind ein; ohne eigene Wahl
  gilt eine Farbe nach der Reihenfolge der Kinder. Das Foto wird im Browser zugeschnitten. Auch das Küchentablet zeigt es, ändern kann es dort niemand
  (Entscheidung des Nutzers vom 23.12.2026). Der Name steht immer daneben oder am Knopf.
- Der kurze Text „Noch nicht abgerufen.“ steht am Handy wie „Stand 06:56“ in der Kopfzeile, nicht darunter (Rückmeldung des Nutzers vom 24.12.2026).
- Der Abrufstand zählt auch die automatischen Abrufe um 6 und 14 Uhr und bleibt nach einem Neustart erhalten (Entscheidung des Nutzers vom 24.12.2026).
  Zeigt die Ansicht mehr Wochen, als gelesen wurden, nennt die Kurzform die gelesenen: „Stand 14:00 (KW 52–53)“. Bestellen, Abbestellen und das
  Nachlesen offener Buchungen ändern ihn nicht; ein laufendes Nachlesen zeigt „Wird gelesen …“. War ein automatischer Abruf unvollständig, steht das ausgeschrieben da.
- Keine Menüwahl. Planhinweise stehen als kurzer Text in den aufgeklappten Einzelheiten der Woche, ohne Grund und für alle Rollen gleich.
- Kommt man aus dem Essensfenster, steht oben „‹ Zurück zu Heute“, „zum Tag“ oder „zur Woche“, am Handy als Pfeil links
  neben „Essen“. Die Woche ist
  aufgeklappt, der Tag in Sicht und kurz farbig hervorgehoben, ohne Bewegung. Zurück geht es an dieselbe Stelle der Seite.
- Die Adresse nennt den Beginn des selbst gewählten Zeitraums, oder kein Datum, wenn er heute enthält. Er bleibt deshalb beim Wechsel zwischen den Bereichen, beim Abgleich und mit
  „Zurück“ im Browser erhalten.
- „Abbestellung prüfen“ nach einer Ausnahme wählt Tage nur aus. Die Ansicht zeigt so lange nur die Tage und Kinder der Ausnahme, beim nächsten
  gewöhnlichen Öffnen gelten Zeitraum und Filter wie davor. Eine Zeile über der Ansicht nennt Zeitraum, Anzahl und Tage mit unbekanntem Stand.
- Ohne Verbindung steht überall „Stand unbekannt“, die Aktionen sind gesperrt, und das Banner nennt den Grund.
  Kommt sie zurück, erscheint die Liste von selbst wieder, und zwar bei dem Tag, dem Rücksprung oder der Prüfung nach einer Ausnahme, mit denen sie geöffnet wurde.
  Blendet eine Störung am Fernzugang die ganze Ansicht aus, bleiben Zeitraum, Filter und eine laufende Prüfung dabei erhalten.
- Ist Buchen ausgeschaltet, sind die Quadrate reine Anzeige und die Aktionen fehlen; ein Satz erklärt es.

## Visuelle Regeln

- Die Ansichten teilen sich dieselbe Schrift, Linienführung, Icons und Abstände. Der helle Entwurf kombiniert warmen Hintergrund, dunkle Schrift und gedecktes Violett für Navigation und primäre Aktionen. Im dunklen Entwurf liegt die Schrift auf gedämpften dunklen Flächen. „Systemdesign“, „Hell“ und „Dunkel“ stehen als Auswahl zur Verfügung.
- Je Kind gibt es **ein** Zeichen in fester Haushaltsreihenfolge (Entscheidung des Nutzers vom 26.12.2026): ein Kreis mit Farbe oder Foto wie in Essen (Profil → Kinder und Erwachsene) und eine kleine Plakette für das Essen. ✓ grün: bestellt. ! amber: fehlt oder ist zu klären. … : Bestellung läuft. ? : Stand unbekannt. Ein blasser Kreis ohne Plakette: kein Essen geplant oder nichts zu tun. Auf dem Handy bleibt trotz kleiner Darstellung die Berührungsfläche groß. Jedes Zeichen hat einen Namen und Status für Screenreader. Tippen oder Tastatur öffnet Details; dort steht je Kind direkt „Bestellen“ bzw. „Abbestellen“ und im Essensfenster eines Tages zusätzlich „Bestellen: beide“ bzw. „Abbestellen: beide“, wenn das für alle Kinder passt. Danach folgt im selben Fenster genau eine Bestätigung mit Kindern und Preis (Wunsch des Nutzers vom 14.12.2026: Symbol, Aktion, Bestätigung). Ist der Stand unklar (zu alt, Abruffehler), stehen beide Aktionen da; homebase liest die Woche dann zuerst bei MensaMax und zeigt die Bestätigung mit dem frischen Stand; liest gerade ein anderes Gerät eine andere Auswahl, bleibt der Stand unbekannt und es wird nichts angeboten. Ist die Bestellfrist eines Tages schon vorbei, nennt die Bestätigung beim Abbestellen „Bestellfrist vorbei für <Tag>: Danach ist kein erneutes Bestellen für diesen Tag möglich.“ (im Zeitraum mit allen betroffenen Tagen), und der Knopf heißt „Trotzdem abbestellen“; die Freigabe gilt nur für die genannten Tage; lehnt homebase die Rückfrage von MensaMax ohne diese Bestätigung ab, bietet das Ergebnis denselben Knopf an (er nutzt den eben gelesenen Stand, ohne erneut abzurufen). Ein gemeinsamer Hinweis „Mittagessen prüfen“ mehrerer Kinder hat nur einen Knopf zum neu Abrufen. „Essen fehlt“ und „Mittagessen prüfen“ bleiben als hervorgehobene Textmeldungen sichtbar, wenn Handlungsbedarf besteht. Zeigt MensaMax noch kein Gericht an, ist das kein Handlungsbedarf (Text „Noch kein Gericht angezeigt“, blasses Zeichen).
- Amber kennzeichnet etwas zu Klärendes. Abholungen, bestehende Termine und normale Tagesabläufe bekommen eine ruhige Darstellung. Der Entwurf verwendet keine großen Finanzzahlen im Familienüberblick.
- Auf dem Handy stehen Tage und Formulare untereinander. Am Tablet können Tagesablauf und offene Punkte nebeneinander stehen. Die Woche nutzt auf ausreichend breiten Geräten bis zu sieben Spalten (mit fester Kalenderspalte am persönlichen PC höchstens vier). Fokus, lesbare Kontraste und berührbare Schaltflächen sind Teil der Abnahme.
- Alle Status müssen vorkommen können, auch offline, veraltet, keine Bestellungen, Termin ausgefallen, Aktion geplant, fehlgeschlagen oder bestätigt. Kalender, Push und MensaMax haben jeweils einen eigenen Ergebnisstatus. Auf einem gemeinsam genutzten Gerät bleibt der Anlass privater Termine neutral.

### Blocker im Arbeitskalender

Einstellung je Elternteil als eigene Seite „Mein Arbeitskalender“ im Profil. In der Vorschau einer Ausnahme steht über den Tagen ein Kasten mit Haken „Arbeitskalender von … blocken“ und den Feldern „Von“ und „Bis“, ohne Haken ohne Felder. Kann homebase nicht einladen, steht dort stattdessen die Zeit zum Selbsteintragen. In der Liste nennt jede Ausnahme den Stand der Einladung als Text, Absagen ohne Ausnahme stehen darüber. Vor dem Löschen nennt das Fenster die Absage (`docs/arbeitskalender.md`).

### Wechsel zwischen den Bereichen

Übersicht, Essen und Ausnahmen stehen nach einem Tipp in der Navigation sofort da, ohne „Lädt …“ (Wunsch des Nutzers vom 26.12.2026). homebase lädt die drei Bereiche im
Hintergrund vor und hält die Antworten höchstens sechs Minuten im Arbeitsspeicher, also kaum länger, als eine offene Ansicht bis zur nächsten Aktualisierung steht. Direkt nach dem
Öffnen liest die Ansicht den Stand beim Server neu; ist er gleich, bewegt sich nichts. Der Vorrat verfällt nach jeder Änderung, bei einer Störung, am Ende eines Abrufs
bei MensaMax oder einer Bestellung und beim Abmelden. Scheitert das Vorladen, bleibt die offene Ansicht unberührt.
Ausnahmen lassen sich erst bedienen, wenn der Server geantwortet hat; dauert das länger als 0,6 s, steht neben der Überschrift „Wird aktualisiert …“.
Läuft eine Bestellung oder ist ein Ergebnis zu melden, wartet Essen auf den Server. Bestellt wird immer erst nach der Vorschau des Servers. Fehlt der Vorrat, erscheint „Lädt …“ erst nach 0,3 s.

### Bewegungen

Kurz (unter einer halben Sekunde) und nur nach einer Bedienung (Entscheidung des Nutzers vom 22.12.2026):

- Die Markierung eines Reiters, des Umschalters Tag/Woche am PC und der unteren Navigation gleitet zum gewählten Eintrag.
- Das Menü am Termin wächst aus seinem Knopf „⋯“.
- Ein Tag klappt aus seiner Zeile in der Woche auf: Ein leerer Rahmen wächst über die Ansicht und gibt sie frei. Zurück zur Woche schrumpft er auf diese Zeile, sofern sie im Bild ist.
- Fenster kommen am Handy als Blatt von unten; am Kopf nach unten wegziehen schließt sie wie Escape. Am PC und am Küchentablet bleiben sie in der Mitte, am Küchentablet auch bei schmaler Breite.

Eine neue Ansicht steht sofort an ihrem Platz und ist bedienbar, die Bewegung liegt ohne Klickziel darüber. Menüs und Fenster bewegen sich selbst, haben aber sofort
den Fokus und reagieren auf Escape. Fehlt einem Browser eine Funktion für Bewegungen, entfällt nur die Bewegung. Automatisches Aktualisieren bewegt nichts. „Bewegung reduzieren“ lässt höchstens
Überblenden übrig. Vibriert wird nie. Die Bewegungen beim Bestellen (Häkchen, Beträge, Fortschritt) kommen mit dem Bestellkern aus LunchLoop.

## Logo

„Licht an“ (Entscheidung des Nutzers vom 26.12.2026): ein weißes h als Haus, in dessen Tür Licht brennt und nach vorn fällt, auf einem Verlauf
in Pflaume. Es sieht hell und dunkel gleich aus und steht in der Kopfzeile neben dem Namen (am Handy neben dem
Titel), auf der Anmeldeseite, im Browser-Tab und als App-Symbol. Vorlagen:
`homebase/static/icon.svg` und `icon-maskable.svg` (Vollfläche); die PNG-Dateien werden daraus erzeugt ([`docs/pwa.md`](docs/pwa.md), „Symbole“).

## Gestaltungswerte

Verbindliche Werte für die Web-App (`homebase/static/app.css`). Farben sind als Paar „hell / dunkel“
angegeben. Alle Textpaare erreichen mindestens 5:1 Kontrast (Prüfung 30.11.2026).

| Name | Hell | Dunkel | Verwendung |
|---|---|---|---|
| `paper` | `#f8f7f3` | `#1c1d27` | Seitenhintergrund |
| `sheet` | `#fffefa` | `#252633` | Karten, App-Leiste, Dialoge |
| `ink` | `#22243a` | `#f1efff` | Text |
| `muted-ink` | `#575a70` | `#b9bbcf` | Nebentext, Zeiten |
| `edge` | `#e1e0e9` | `#3e4052` | Linien, neutrale Kürzel |
| `plum` / `on-plum` | `#493a8b` / `#ffffff` | `#c7b8ff` / `#221642` | Navigation, primäre Aktion, Fokus |
| `lilac` | `#ede8fa` | `#352b54` | aktive Navigation, Hover |
| `apricot` / `alert` | `#fbefd9` / `#694114` | `#3a2b1f` / `#f0bd75` | zu Klärendes (Amber) |
| `mint` / `pine` | `#e7f1e9` / `#255842` | `#203a32` / `#addec3` | bestellt, alles geregelt |
| `rose` / `berry` | `#f8e2e2` / `#842e3e` | `#482a35` / `#ffc1cc` | nicht bestellt, Fehlermeldung |
| `sky` / `ocean` | `#e2f1f7` / `#155870` | `#203e4a` / `#a9def0` | Kalenderetikett |
| `pale-denim` / `denim-ink` | `#e0e7fb` / `#263c79` | `#2e3958` / `#c9d4fc` | Kalenderetikett (Kontrast 8,5:1 / 7,8:1) |
| `stone` / `stone-ink` | `#ece9e2` / `#51463a` | `#38332c` / `#e8dac7` | Kalenderetikett (Kontrast 7,6:1 / 9,1:1) |

| Name | Wert | Verwendung |
|---|---|---|
| Schrift | Systemschrift (`Segoe UI`, `system-ui`) | keine Schriftdateien, keine fremden Server |
| `text-s` / `text-m` / `text-l` | 13 / 16 / 18 px | Nebentext / Text / Abschnittstitel |
| `text-xl` | 24 px | Titel jeder Ansicht (überall gleich) |
| `space-1` … `space-5` | 4 / 8 / 12 / 16 / 24 px | Abstände |
| `radius-s` / `radius-m` | 8 / 14 px | Bedienelemente / Karten |
| `touch` | 44 px (Handy: 36 px) | Mindestgröße jeder Berührungsfläche, auch der Essenskürzel |
| `knopf` / `knopf-klein` | 40 / 36 px | sichtbare Höhe eines Textknopfs / eines kleinen Knopfs; die Berührungsfläche reicht unsichtbar bis `touch` |
| Fokus | 3 px Rahmen in `plum`, 2 px Abstand | sichtbarer Tastaturfokus |

**Kleinere Größen am Handy („Stufe 2“, Entscheidung des Nutzers vom 24.12.2026):** Bis 759 px mit persönlichem Zugang sind alle Bedienelemente,
Schriften und Abstände eine Nummer kleiner, damit mehr auf den Bildschirm passt: `touch` 36 px, `knopf` 32 px, `knopf-klein` 28 px, `text-s` / `text-m` /
`text-l` / `text-xl` 12 / 14 / 15 / 18 px, `space-2` … `space-5` 7 / 9 / 12 / 16 px, Kopfzeile 40 px, Fußleiste 46 px. PC und Küchentablet behalten die Werte
der Tabelle. Unter iOS bleibt die Schrift in Eingabefeldern 16 px, weil Safari sonst beim Antippen die Seite vergrößert. Die Pixelangaben unten gelten für PC und Tablet.

**Knöpfe, Abstände und Fenster (UI/UX-Review 08.12.2026):**

- **Eine Familie von Knöpfen:** `primary` (gefüllt, die eine Hauptaktion einer Gruppe), `ghost` (Rand, alles andere), `ghost abbestellen`
  (rosa Fläche für Abbestellen, nie nur ein Rand), `klein` für Knöpfe in Zeilen. Alle Textknöpfe: Schrift halbfett, 16 px Innenabstand
  seitlich, 40 px hoch (klein: 36 px, 12 px seitlich); die Berührungsfläche bleibt über eine unsichtbare Verlängerung 44 px hoch.
  Navigation (Reiter, Datumszeile, Pfeile, Symbolknöpfe, Handy-Leiste) bleibt 44 px.
- **Abstände nur aus der Skala** `space-1` … `space-5`: zwischen Knöpfen einer Reihe `space-2` (klein: `space-2`), zwischen Feld und
  Knopfreihe `space-3` bis `space-4`, zwischen Karten `space-4`, zwischen Abschnitten in einem Fenster `space-4`. Ein Knopf klebt nie am Text darüber.
- **Aufklappbare Aktionen** („Neu verbinden …“) sehen aus wie ein Knopf mit kleinem Pfeil, nicht wie eine Überschrift.
- **Fenster (Dialoge) sind alle gleich** (Rückmeldung des Nutzers vom 27.12.2026): Titel links und genau ein sichtbarer Knopf zum Schließen. Steht unten
  „Abbrechen“, „Behalten“, „Schließen“ oder „Fertig“ (`data-schliesst`), entfällt das Kreuz; sonst steht es rechts oben (zugänglicher Name „Schließen“ bzw.
  „Abbrechen“), auch solange der Knopf unten gesperrt ist. Das Kreuz macht den Kopf nicht höher und steht bündig mit dem Inhalt. Knopfreihe unten
  (`.fenster-fuss`): links zurück, rechts die Hauptaktion, die die Reihe füllt; darüber `space-4`, zwischen Titel und Inhalt `space-3`. Die Reihe haftet unten, nie über einem fokussierten Feld oder einer neuen Meldung. Nimmt sie in einem niedrigen Fenster mehr als die Hälfte ein, läuft sie mit, und ein vorhandenes Kreuz erscheint. Ein Tipp neben das
  Fenster, Esc und am Handy das Wegziehen schließen es ebenso. Ein Fenster, das gerade etwas speichert (Umplanen), schließt
  nicht. „Tag bearbeiten“ darf während eines Essensauftrags schließen: Der Auftrag läuft weiter, und das Fenster zeigt beim Öffnen
  „Wird gesendet …“ bzw. die Rückmeldung. Ein Tipp, der im Fenster beginnt (Text markieren), schließt es nicht.
- **Mitteilungen** (Entscheidung des Nutzers vom 28.12.2026): Nichts überlagert den Inhalt, bis man es wegklickt. Ein fertiger Auftrag erscheint unten über den Leisten als **kurze Meldung** und
  verschwindet nach 6 Sekunden, bei Problemen nach 12. Alles steht danach 30 Tage hinter der **Glocke**: am Handy rechts in der Kopfzeile jedes Bereichs, am PC und Küchentablet neben „Profil“. Sie zeigt die Zahl der
  neuen Mitteilungen, bei etwas zu Prüfendem „!“ (`berry`). Die Liste (am Handy von unten, sonst unter der Glocke) hat die Abschnitte „Bitte prüfen“, „Heute“ und „Früher“; Neues ist fett mit Punkt.
  Ein Tipp öffnet das Ergebnis, „Alle gelesen“ räumt die Zahl weg. Gelesen gilt je Zugang, das Küchentablet hat seinen eigenen Stand.
  Mitteilungen sagen, was **geschehen** ist: Bestellungen (auch automatische), Änderungen in MensaMax und Quellen, die nicht lesbar waren. Was noch zu **tun** ist, steht weiter unter „Hinweise“.
  Darin stehen nie Termine, Gründe von Ausnahmen oder technische Meldungen.
- **Wortwahl „Betreuung“** (Wunsch des Nutzers vom 09.12.2026): Wo ein Kind betreut wird, heißt es in der Oberfläche einheitlich „Betreuung“
  („Betreuung wie geplant“, „Keine Betreuung“, „Betreuung ab 9:00“, Haken „Betreuung“ im Wochenrhythmus), nicht Kita, Schule oder Hort.
  Es gibt keine Auswahl der Betreuungsart; die Regeln sind für alle gleich. Namen aus Kalendern (z. B. „Kita geschlossen“) bleiben, wie sie sind.
- **Uhrzeiten sind überall dasselbe Feld** (Wunsch des Nutzers vom 09.12.2026, `zeitEingabe` in `app.js`): ein Textfeld statt des
  Browser-Zeitfelds, das je Gerät anders aussieht (12 Stunden mit AM/PM, Rad, Uhr), das Tippen erschwert und nicht einfügen lässt. Immer
  24 Stunden („07:45“), Zifferntastatur am Handy (`inputmode="numeric"`), Vorschläge im Viertelstundenraster (Liste), Hinweistext „hh:mm“.
  Eingaben wie „8“, „815“, „8:15“, „8.15“, „8 Uhr“ werden zu „08:00“ bzw. „08:15“. Eine ungültige Eingabe springt auf den letzten
  gültigen Wert zurück, der Grund steht direkt unter dem Feld (`role="alert"`, `aria-invalid`). Jedes Feld hat ein Label oder einen
  zugänglichen Namen. Ein neues Zeitfeld nimmt immer `zeitEingabe`, nie `input type="time"`; Datumsfelder bleiben `type="date"`.
- **Auswählen und Einschalten (Entscheidung des Nutzers vom 02.01.2027):** In der ganzen App gilt je Aufgabe dasselbe Element. Ein neues Element im Profil wird
  auch überall sonst eingesetzt, wo dieselbe Aufgabe vorkommt.

  | Element | Wann | In `app.js` |
  |---|---|---|
  | **Schiebeschalter** | wirkt sofort, ohne „Speichern“ | `schalter` (`role="switch"`, die ganze Zeile schaltet) |
  | **Haken** | gilt erst mit „Speichern“, oder mehrere sind wählbar | `.haken` |
  | **Auswahlknöpfe** | genau eine von zwei bis vier Möglichkeiten | `wahlKnoepfe`, `wahlFeld` |
  | **Auswahlliste** | fünf oder mehr Möglichkeiten, oder zu wenig Platz (z. B. „Wer bringt?“) | `select` |

  Schalter und ein Knopf „Speichern“ stehen nie im selben Formular.
- **Leiste zum Speichern** (`speicherLeiste`): Im Profil erscheint sie erst mit der ersten Änderung und enthält „Speichern“, „Verwerfen“ und das Wort „Geändert“, am Handy
  fest über der Navigation. Je Seite gibt es genau ein „Speichern“, es nimmt alle Felder der Seite. Ungespeicherte Eingaben bleiben beim Verlassen der Seite erhalten, bis
  gespeichert, verworfen oder abgemeldet wird. Meldungen nennen das Feld mit seinem sichtbaren Namen und setzen den Fokus hinein.
- **Changelog** (Profil): für jeden Zugang aus `CHANGELOG.md`, der neueste Tag offen, frühere hinter „Frühere Änderungen“, technische Einträge nur mit dem Schalter „Technische Änderungen anzeigen“ (anfangs aus, nicht gespeichert). Nach einem Update öffnet sich nichts von selbst.
- **Hinweise hinter „i“ (Wunsch des Nutzers vom 08.12.2026):** Erklärungen stehen nicht als Dauertext in der Oberfläche, sondern hinter
  einem „i“ (Knopf mit Symbol, Berührungsfläche `touch`, Markierung und Fokusrahmen nur als kleiner Kreis um das Symbol, `aria-expanded`) neben der Überschrift; der Text klappt darunter auf. **Sichtbar bleiben:**
  Zustände und Fehler („Stand unbekannt“, „veraltet“, Abruffehler), der Grund, warum eine Aktion gesperrt ist, Texte, die vor einer
  folgenreichen Aktion oder Einstellung gelesen werden müssen (Vorschau, Frist, wer eine Notiz sieht, „Gilt ab“, abgemeldete Geräte beim
  Code-Ändern, gespeicherte Termine beim Kalenderzeitraum, automatische Bestellung, gelöschter Stand beim Abmelden) und Schrittfolgen genau dort, wo man sie
  gerade braucht. Solche Warnungen sind **eine kurze Zeile** (nicht ein Absatz); das Warum dahinter steht hinter „i“. **Hinter „i“:** Hintergrund („Gilt für dieses Gerät“, „Ab wann ein Stand zu alt gilt“), Einrichtungsanleitungen (Google
  verbinden), Beispiel- und Betriebsarten-Hinweise (auch die Betriebsart im Datenstand-Fenster), Wirkung einer Auswahl, die die Vorschau ohnehin zeigt, Preisgrenze der Automatik. **Weg:** Untertitel, die den Reiter oder Titel wiederholen.
- **Gemeinsames Datum (Wunsch des Nutzers vom 08.12.2026):** Übersicht (Tag und Woche), Essen und Ausnahmen teilen sich das zuletzt gewählte Datum.
  Es steht in der Adresse (`#/tag/<datum>`, `#/woche/<datum>`, `#/organisieren/essen/<datum>`, `#/organisieren/ausnahmen/<datum>`), und die Reiter
  und Menüpunkte (Übersicht, Organisieren, Essen, Ausnahmen) führen mit diesem Datum weiter; Tag oder Woche bleibt, wie zuletzt gewählt.
  „Heute“ setzt es zurück. Eine neue Ausnahme beginnt an diesem Tag. Der Kalender im Ausnahmeformular wählt das Datum; die Filter der Liste sind davon unabhängig.
- **Wochenansicht:** Der Zeitraum steht im Datumsfeld („30.11. – 6.12.“); rechts daneben steht nur, was offen ist. Das Feld öffnet beim Tippen
  den Kalender. Am PC öffnet die ganze Wochenkarte den Tag (Hover und Fokusrahmen zeigen das); Essenssymbole, Hinweise und Knöpfe in der Karte
  behalten ihre eigene Aktion.
- **Abrufe (Datenstand-Fenster):** Zwei getrennte Blöcke mit Überschrift, „Kalender“ und „MensaMax“. Der Zeitraum steht im Block MensaMax und
  beginnt bei der angezeigten Woche, frühestens bei der laufenden (passend zum Datenstand darunter, 14.12.2026); der
  Datenstand darunter ist in denselben Gruppen aufgeteilt.

**Zeichen je Kind:** Farbe oder Foto sagt, wer es ist, die Plakette den Status, damit er nicht nur an der Farbe hängt (oben „Je Kind gibt es ein Zeichen“).

Die Woche nutzt ab 1280 px sieben Spalten, darunter vier, zwei oder eine. Mit der festen Kalenderspalte (persönlicher Zugang am PC, ab 1000 px) bleiben es drei Spalten, ab 1400 px vier. Kopf von Tag, Woche und Essen: Reiter, darunter Titel links und Datumszeile rechts; reicht der Platz nicht, bricht die rechte Gruppe um.

## Mit Beispieldaten ausprobieren

Öffne [design/homebase.html](design/homebase.html). Die Demo-Woche reicht vom 30. November bis 6. Dezember 2026. Alle Namen, Guthaben und Regeln sind erfunden. Die vereinfachte Wochenrhythmus-Ansicht zeigt pro Elternteil einen Arbeitsblock und gemeinsame Kita-Zeiten. Die Umsetzung orientiert sich an den ausführlicheren Regeln pro Kind und kann mehrere Arbeitsblöcke abbilden.

1. **Heute und Woche:** Am Donnerstag fehlt für Jonas Essen. Öffne sein Zeichen (Plakette „!“) neben dem Titel und prüfe, dass das Gericht erst in den Details sichtbar wird. Wechsle zur Woche und zu einem regulären Tag. Die Zeichen stehen dort in derselben Reihenfolge. Am Freitag ist Jonas' Stand unbekannt. Dort steht „Mittagessen prüfen“.
2. **Später zur Kita:** Wähle unter „Organisieren → Ausnahme eintragen“ den vorbelegten Mittwoch. Prüfe die Vorschau für 9 Uhr Kita, Frühstück zu Hause, Papa bringt, verfügbar ab 9:30 Uhr. Papas Arbeitsblock beginnt im Beispiel um 8 Uhr. Die Mittagsbestellung bleibt bestehen.
3. **Krank und Betreuung geteilt:** Wähle „Bleibt zuhause“, Montag und eine Übergabe von Papa an Mama zur üblichen Abholung um 14:30 Uhr. Prüfe Betreuungs-Ausnahme, Abbestellung und den zusätzlichen Arbeitsblock für Papa. Für Mama entsteht bei regulärer Betreuung kein zusätzlicher Block.
4. **Wochenrhythmus:** Ändere Papas Arbeitsbeginn am Mittwoch und Mamas Arbeitsende am Freitag, speichere beide Änderungen mit einem Klick. Öffne die Regel erneut und prüfe beide Zeiten. Die Vorschau für eine Ausnahme verwendet die neuen Werte.
5. **Ausnahme eines Elternteils:** Trage für Mama am Freitag „Länger arbeiten“ von 14:30 bis 17 Uhr ein. Die Vorschau zeigt „Abholung klären“. Kita und Essen bleiben bestehen. Ein privater Termin innerhalb der Arbeitszeit kann einen neutralen Outlook-Block auslösen. Die Demo prüft Abholkonflikte. In der Umsetzung werden zusätzlich Bring- und Betreuungszeiten berücksichtigt.

Die Demo erzeugt keine echten Buchungen, Kalendereinträge, Push-Nachrichten oder Anmeldungen. Die Elternansicht simuliert nur die Navigation.

## Kriterien für die erste Umsetzung

- Die geplanten Abläufe funktionieren auf schmalen Handys und am Küchentablet in beiden Farbschemata, per Tastatur und ohne Überlauf.
- Ein regulärer Tag ist ruhig. Eine Abweichung beantwortet „Was ändert sich?“, „Wer übernimmt?“ und „Was muss noch geklärt werden?“.
- Automatisierte Tests prüfen pro Kind und Tag den Sollplan, abweichende Bringzeit, Krankheit über mehrere Tage, Wechsel und Lücke in der Betreuung, fehlendes und unbekanntes Essen sowie wiederholte Verarbeitung ohne doppelte Aktion.
- Getrennte Testfälle prüfen Datenzugriffe des Küchentablets und der Eltern, fehlgeschlagene Abrufe, eine abgelaufene Bestellfrist und Teilfehler beim Aktualisieren mehrerer Dienste.
- Beide Eltern können mit Beispieldaten den Status eines Essens prüfen, eine Ausnahme eintragen und die Folgen der Vorschau in ihren eigenen Worten erklären.
