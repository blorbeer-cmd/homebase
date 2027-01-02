# MensaMax: Bestellen und Abbestellen im Lesebetrieb (vorgezogene Etappe E)

Stand 03.12.2026. Ablauf, Zustände und Fehlerfälle der Buchung bei echtem MensaMax. Fachliche
Grundlage: `docs/review-konzept.md` (L5, E5, Etappe E), `FAMILIENALLTAG-REGELN.md`.

## 1. Einschalten (standardmäßig aus)

Buchen ist ein eigener Schalter, getrennt vom Lesebetrieb:

```text
HOMEBASE_QUELLEN=echt
HOMEBASE_BUCHEN=ein
```

Ohne `HOMEBASE_BUCHEN=ein` bleibt alles wie vorher: Aktionen antworten mit 409, die Oberfläche
zeigt keine Bestellknöpfe. Betriebsweg ist seit 07.12.2026 homebase auf dem Home-Lab-Server. Eingeschaltet wird Buchen
nur dort, nach der [Home-Lab-Anleitung, Abschnitt 9](https://github.com/blorbeer-cmd/Home-Lab/blob/main/docs/anleitungen/homebase-echte-daten.md#9-buchen-einschalten-erst-wenn-du-es-willst): zuerst im Windows-Prototyp „Familienmensa“ nicht mehr buchen und seine geplanten Aufgaben
deaktivieren, dann `HOMEBASE_BUCHEN=ein` auf dem Server, dann die erste Buchung in MensaMax prüfen. Zurück zum Prototyp nur über
den Abschnitt „Rückweg“ derselben Anleitung (Buchen auf dem Server aus, offene Aufträge geklärt). Es bucht nie mehr als eine
Stelle; die Zustandsprüfung im Portal (siehe 3) schützt vor Doppelbuchung, stimmt zwei Stellen aber nicht ab.

## 2. Ablauf einer Buchung

1. **Vorschau** (`POST /api/essen/vorschau`): Kind, Tage, Preis, Frist aus dem Profil. Im
   Lesebetrieb zählen nur Tage mit belastbarem Stand, vorhandener Menüzelle und bekanntem Preis (das Gericht darf noch fehlen: weit in der Zukunft steht nur „Tagesessen“);
   alles andere steht als „prüfen“ in der Vorschau. Eine Bestätigung gilt für die gesamte Auswahl (bis zu 200 Kind-Tag-Paare).
   Bei mehr als 40 Essen zeigt die App den Fortschritt. Der Server verarbeitet die Tage in zeitlicher Reihenfolge
   in Teilen von höchstens 40 Essen unter derselben Kennung. Jeder Teil wird vor dem nächsten gespeichert.
   Bleibt ein Essen unbestätigt, werden die folgenden Teile nicht gesendet. Bereits bestätigte Essen bleiben gebucht.
2. **Bestätigen** (`POST /api/essen/bestellen` mit der bestätigten Vorschau und einer
   Anfrage-Kennung). Der Server prüft erneut: Weicht die aktuelle Vorschau von der bestätigten ab
   (Tage, Summe, **Einzelpreis je Kind und Tag**, **MensaMax-Zuordnung der Kinder** laut `konto_stand` der Vorschau,
   abgelaufene Frist), wird nichts gesendet (409). Die Bestätigung muss
   die Einzelpreise enthalten, sonst 400.
3. **Planen:** Je Kind und Tag entsteht in einer Transaktion ein Eintrag `geplant` im
   Aktionsprotokoll. Läuft für ein Kind und einen Tag schon eine offene Aktion, wird der Auftrag
   abgelehnt (409). Dieselbe Kennung führt nie ein zweites Mal aus.
4. **Sperre:** `abruf.allein` wie bei den Abrufen. Läuft ein Abruf, kommt sofort eine Meldung.
5. **Senden:** Der Lesedienst meldet sich an, liest die Woche und prüft je Tag (siehe 3). Unmittelbar
   vor dem Klick wird der Eintrag auf `gesendet` gesetzt und gespeichert.
6. **Nachlesen:** Die Woche wird neu geladen und vollständig gelesen. Je Kind und Tag gilt:
   MensaMax zeigt den Zielzustand → `bestaetigt`; zeigt ihn nicht → `nicht_gebucht`; Seite nicht
   lesbar oder Stand unklar → `unklar`.
7. **Ergebnis:** Die Antwort enthält je Tag gebucht, nicht gebucht oder unklar. Der gelesene Stand
   wird als normaler Abruf gespeichert, damit Heute, Tag und Woche ihn zeigen. Endgültige Zustände, Ergebnis und
   gelesener Stand werden **in einer Transaktion** gespeichert; scheitert das, bleibt der gesendete Eintrag
   offen (`unklar`) und der Tag „Stand unbekannt“. Die Oberfläche hält die Kennung eines Auftrags mit
   unklaren Tagen offen und aktualisiert die Anzeige, sobald der Server den Ausgang kennt.

## 3. Prüfungen unmittelbar vor dem Klick (je Tag, sonst nichts gesendet)

- Seitenaufbau bekannt (`woche_auswerten`): sonst ist die ganze Woche gestoppt.
- Genau eine Menüzeile „Tagesessen Kita“ für den Tag, genau ein passender Knopf, Zelle nicht gesperrt. Zum
  Bestellen „Bestellen“ an einer nicht ausgewählten Zelle; zum Abbestellen „Stornieren“ oder „Bestellen“ an einer als
  bestellt markierten Zelle (im echten MensaMax trägt auch das bestellte Gericht „Bestellen“, ein Klick storniert,
  Hinweis des Nutzers 12/2026).
- Ausgangszustand wie erwartet (zum Bestellen „nicht bestellt“, zum Abbestellen „bestellt“). Ist der
  Zielzustand schon erreicht, wird nichts gesendet; so entsteht keine Doppelbuchung.
- Preis im Portal gleich dem Preis der bestätigten Vorschau; sonst gestoppt („Preis geändert“). Nach jedem
  Klick wird die Woche vor dem nächsten Tag neu gelesen und neu geprüft.
- Das MensaMax-Konto des Kindes ist seit der Vorschau unverändert (auch während des Browserlaufs, geprüft
  unmittelbar vor dem Speichern von „gesendet“).
- **Seitencheck** (`homebase/bestellkern/seitencheck.py`, 12/2026): Vor dem Anmelden müssen alle Anmeldefelder da
  sein, danach der Menüpunkt „Essen bestellen / stornieren“, die Wochenanzeige mit lesbarem Datum, die Markierung
  „= bereits bestellt“, die Menüzeile und lesbare Kennungen der Menüzellen; mindestens eine nicht gesperrte Zelle nach
  heute muss „Bestellen“ oder „Stornieren“ anbieten, schon beim Abruf und beim Bestellen auch nach jedem Klick erneut. Vergangene
  Tage, heute und ganz gesperrte Wochen sagen darüber nichts. Fehlen die Knöpfe in einer Woche, sieht homebase in den anderen Wochen
  desselben Kindes nach, bis zu zwölf Wochen voraus. Gibt es sie dort, ist nur diese Woche nicht änderbar: Dort wird nichts gesendet,
  die übrigen Wochen laufen weiter. Fehlt etwas anderes oder fehlen die Knöpfe überall, meldet homebase
  „Seite geändert (Woche ab …): …“ mit dem fehlenden Teil, sendet im ganzen Lauf nichts mehr (auch für weitere Wochen und Kinder) und
  pausiert die Automatik (Abschnitt 7).
- Nur eine **bekannte Einzelfrage** wird bestätigt (Positivliste, `DIALOG_WOERTER` in `mensamax.py`): höchstens ein
  Dialog je Klick, genau ein Aktionswort der gewählten Art, sonst nur erlaubte Wörter. Keine Mengen („10 Essen“),
  höchstens ein Datum und ein ausgeschriebener Wochentag, und beide müssen der gerade geklickte Tag sein. Nach einer
  unbekannten Frage bricht homebase auch jede weitere Frage desselben Klicks ab und sendet im ganzen Lauf nichts mehr, auch
  nicht für die übrigen Kinder (aus LunchLoop, 12/2026). Jeder andere Text (Sammelfragen,
  Zusätze wie „einschließlich der Folgetermine“, neue Formulierungen) wird abgebrochen; die Meldung nennt dann den
  Wortlaut der Frage (lokal gespeichert, vor dem Weitergeben Namen entfernen). Der echte Wortlaut von MensaMax ist
  noch unbekannt; die erste echte Buchung zeigt, ob die Liste erweitert werden muss.
- **Meldung im Fenster der Seite** (kein Browserdialog): Nach Ablauf der Bestellfrist fragt MensaMax beim Stornieren „Die
  Bestellfrist ist bereits abgelaufen, eine erneute Bestellung für diesen Tag ist nicht mehr möglich. Wollen Sie diese
  Bestellung tatsächlich löschen?“ (Ja/Nein, gesehen am 14.12.2026). Ohne weitere Bestätigung wählt homebase „Nein“ und
  meldet „Bestellfrist in MensaMax abgelaufen“; der Tag bleibt bestellt, und das Essensfenster bietet „Trotzdem abbestellen“
  an. „Ja“ wählt homebase nur nach dieser eigenen Bestätigung mit der Warnung „Danach ist kein erneutes Bestellen für diesen
  Tag möglich“ (Entscheidung des Nutzers vom 14.12.2026), nur beim Abbestellen und nur bei genau dem vollständigen Wortlaut
  dieser Meldung. Meldungsfenster ist das nächste umgebende Dialogelement (`dialog`, `role=dialog`, `role=alertdialog`) oder
  schwebende Element der ersten sichtbaren Meldung (ausgeblendete Vorlagen zählen nicht; weitere sichtbare Meldungen müssen im selben Fenster stehen); darin dürfen nur die Knöpfe „Ja“ und „Nein“ stehen. Jedes weitere umgebende Fenster bis zur Seite muss
  denselben Text und dieselben zwei Knöpfe haben, sonst gilt ein Zusatz außen (z. B. „gilt für alle Bestellungen der Woche“)
  als unbekannt. Geprüft wird der ganze Text, geklickt wird nur im Meldungsfenster. Ist das Fenster nicht eindeutig, klickt
  homebase nichts und stoppt den Lauf. Steht vor einem Klick noch eine Rückfrage offen (z. B. eines früheren Tages, die nach „Nein“
  stehen blieb), sendet homebase ab dann nichts mehr; so gehört jede Meldung nach einem Klick zu genau diesem Tag. „Trotzdem“ gilt nur für die Tage, für die homebase gewarnt hat: Die Warnung nennt
  diese Tage, und der Server nimmt die Freigabe nur für bestätigte Tage beim Abbestellen an (Feld `trotz_frist`, Liste von
  Daten); an jedem anderen Tag wählt homebase weiter „Nein“. Nach „Ja“ ohne Änderung in MensaMax empfiehlt homebase kein weiteres
  „Trotzdem abbestellen“, sondern einen Blick in MensaMax. Nach jedem Klick wartet homebase bis zu 10 Sekunden, bis die Zelle den neuen Stand zeigt oder diese Meldung erscheint (MensaMax
  lädt die Seite dazwischen neu, über das Internet auch länger als 2,5 Sekunden; gesehen am 15.12.2026). Dabei zählt erst die neu
  geladene Seite: Der Knopf ruft im echten MensaMax `showBitteWarten();addMenu(…)`, und addMenu färbt die Zelle sofort selbst um
  (abbestellen: rot, „tdSelected3“), bevor der Server antwortet; erst seine Antwort zeigt den Stand oder die Meldung (Seitencode
  gelesen am 16.12.2026). homebase markiert deshalb vor dem Klick die Zelle (Attribut `data-homebase-klick`) und wartet, wenn danach
  ein Neuladen beginnt, bis die markierte alte Seite ersetzt ist. Ebenso nach „Ja“ oder „Nein“ in der Meldung. Beginnt binnen einer
  halben Sekunde kein Neuladen, gilt die Seite als an Ort und Stelle geändert. Hat MensaMax für ein Kind und einen Tag schon einmal so nachgefragt (Protokoll: abbestellen, nicht gebucht, Grund
  „Bestellfrist in MensaMax abgelaufen“), gilt die Bestellfrist dort auch ohne Eintrag im Profil als vorbei. Maßgeblich ist der letzte Abbestellversuch je Kind und Tag; blieb danach ein „Ja“ ohne Wirkung, gibt es keine weitere Empfehlung dazu. Ist die Bestellfrist im Profil hinterlegt und für den Tag schon vorbei, steht die Warnung in jedem
  Abbestellweg (Essenssymbol, „Tag bearbeiten“, Zeitraum) gleich in der ersten Bestätigung. Dafür muss
  die Abbestellfrist später liegen als die Bestellfrist, sonst sendet homebase gar nicht erst. Andere Meldungen mit
  „Wollen Sie …“ schließt homebase immer mit „Nein“, nennt ihren Wortlaut und sendet danach im ganzen Lauf nichts mehr (wie
  bei einer unbekannten Bestätigungsfrage).
- Bleibt nach dem Klick „keine Änderung“, ohne dass eine bekannte Meldung oder eine unbekannte Rückfrage erkannt wurde, liest
  homebase die Texte sichtbarer Fenster und Hinweise der Seite (Dialog, Hinweiszeile, schwebendes Fenster; höchstens 3, je 200
  Zeichen) und nennt sie in der Meldung („MensaMax zeigte nach dem Klick: …, nicht ausgewertet“). Das dient nur der Fehlersuche;
  homebase klickt dabei nichts und wertet den Text nicht als Erfolg oder Frist. Das gilt auch, wenn homebase vorher die bekannte
  Rückfrage des Browsers bestätigt hat; die Meldung sagt das dann („homebase hat die Rückfrage von MensaMax bestätigt“).
  - Die Meldung sagt außerdem, ob der Klick auf den Knopf ausgeführt wurde (mit seiner Aufschrift) oder warum nicht (z. B. „ein
    anderes Element der Seite lag über dem Knopf“, nur feste Texte), und „homebase fand danach kein neues Fenster und keinen
    neuen Hinweis (gelesen: …)“, wenn homebase nach einem ausgeführten Klick nichts Neues fand. Das ist eine Aussage über das,
    was homebase lesen kann (schwebende Fenster, Dialoge, Hinweise), nicht darüber, dass MensaMax nichts gezeigt hat.
  - Genannt werden nur Texte, die nach dem Klick neu sind; dauerhafte Seitenteile wie Kopfzeilen fehlen. Ist der Stand vor dem
    Klick nicht lesbar, nennt homebase nichts; ist sie danach nicht lesbar, sagt die Meldung das.
  - Ein neues Fenster wird ganz genannt, auch mit eigenem Schließknopf. Erscheint der Hinweis in einem schon vorhandenen Bereich,
    nennt die Meldung nur sein eigenes Element oder die eingefügten Wörter, nicht den ganzen Bereich.
  - Gelesen werden der Inhaltsrahmen und alle übrigen Rahmen der Seite (auch eingebettete); ein Text aus einem anderen Rahmen
    beginnt mit „(Rahmen <Name>)“. Von anderen Rahmen zählt der ganze sichtbare Text; die festen Rahmen (Logo, Navigation) stehen
    schon vor dem Klick da und fehlen deshalb.
  - Nach einem ausgeführten Klick nennt die Meldung zusätzlich, was im Browser geschah: welches Skript Knopf und Zelle beim Klick
    auslösen („Klickskripte: …“, nur Funktionsnamen aus `onclick`, alle in Reihenfolge, höchstens 4, und von jQuery gebundene
    Ereignisarten), welche Anfragen die
    Seite bis zum Ende des Wartens schickte („Anfragen der Seite danach: POST PlanForm.aspx (200)“, nur Methode, Dateiname und
    Status, ohne Adressparameter und Inhalt; höchstens 8) oder dass keine ging, und Skriptfehler der Seite (höchstens 3, je 120
    Zeichen, bereinigt). Nutzer 16.12.2026: Der Klick wurde ausgeführt, homebase sah kein Fenster, im Browser des Nutzers erscheint
    aber die Fristmeldung. Auch das dient nur der Fehlersuche und ändert nichts am Ablauf.
  - Grenzen: Ein Hinweis, der vor dem Lesen wieder
    verschwindet, fehlt. Beginnt ein Hinweis ohne eigenes Element mit denselben Wörtern wie der Text danach, kann der Ausschnitt
    um diese Wörter verschoben sein. Das Lesen wartet höchstens 2 Sekunden und entfällt, wenn die Zelle ihren Zielzustand zeigt.
- Die Bestell- bzw. Abbestellfrist gilt im Augenblick des Sendens: Sie wird unmittelbar vor dem Speichern von „gesendet“
  je Kind und Tag erneut geprüft; ein inzwischen abgelaufener Tag wird mit Grund übersprungen.
- Ändert sich nach dem Senden ein nicht gewählter Tag, gilt nichts als bestätigt (alles `unklar`, mit Warnung). Ein
  späterer Abruf schließt den Eintrag als `nicht_gebucht` mit dieser Warnung, nie als `bestaetigt`.
- Die MensaMax-Zuordnung eines Kindes lässt sich nicht ändern, solange ein Bestellauftrag läuft oder wartet (409).
- Bestellungen von Hand laufen nacheinander (Kern 1.16.0): Höchstens drei warten auf dem Server, auch auf eine laufende Automatik oder einen
  Abruf, der dazwischenkommt. Stand, Preis und Konto werden erst geprüft, wenn eine Bestellung an der Reihe ist; passt etwas nicht mehr, wird sie
  mit Grund abgelehnt und nichts gesendet. Jede wartende lässt sich einzeln abbrechen (`POST /api/essen/abbrechen`).
- Bleibt nach einer Bestellung ein gesendeter Tag ohne Bestätigung, hält die Reihe an, bis jemand sie fortsetzt
  (`POST /api/essen/fortsetzen`, gleiche Rechte wie Bestellen). Eingereihte Bestellungen von Hand laufen nach einem
  unklaren Ausgang also nie von selbst weiter (Entscheidung des Nutzers vom 26.12.2026). Die Automatik ist davon unabhängig (Abschnitt 7).

## 4. Zustände im Aktionsprotokoll

| Zustand | Bedeutung | Offen? |
|---|---|---|
| `geplant` | Auftrag angenommen, noch nichts gesendet | ja |
| `gesendet` | Klick ausgelöst, Ergebnis noch nicht nachgelesen | ja |
| `bestaetigt` | MensaMax zeigt den Zielzustand | nein |
| `nicht_gebucht` | nichts gesendet oder MensaMax zeigt nach dem Senden keine Änderung (mit Grund) | nein |
| `unklar` | nach dem Senden nicht lesbar | ja |

Offene Tage haben in der API den Status „unbekannt“. Die Oberfläche zeigt sie als „Wird bestellt“ oder „Wird abbestellt“, solange der
Auftrag läuft, sonst als „Stand unbekannt“, nie als „bestellt“ oder „nicht bestellt“. Bestätigt MensaMax eine Woche, werden Stand,
Ausgang ihrer Tage und Guthaben sofort gespeichert und angezeigt, während der Auftrag mit den übrigen Wochen weiterläuft (Kern 1.20.0).

## 5. Fehlerfälle

| Fall | Ergebnis |
|---|---|
| Frist abgelaufen, Kita-Plan ändert sich, Stand veraltet | nicht in der Vorschau bestellbar |
| Preis geändert, Knopf fehlt, Zelle gesperrt, Status geändert | Tag `nicht_gebucht`, Grund genannt |
| Unbekannte Seitenstruktur | ganze Woche `nicht_gebucht`, nichts gesendet |
| Anmeldung scheitert, Playwright oder Edge fehlt | alle Tage des Kindes `nicht_gebucht` |
| Teilfehler (ein Tag ok, einer nicht) | je Tag eigenes Ergebnis |
| Antwort an den Browser geht verloren, Fenster oder App geschlossen | Auftrag läuft weiter; in jedem Bereich zeigt ein Kreis den Fortschritt, Antippen klappt „Bestellung läuft“ mit „Abbrechen“ auf, danach erscheint ein Hinweis auf das Ergebnis |
| Seite nach dem Senden nicht lesbar | `unklar`, kein „bestellt“ |
| Neustart nach `gesendet` | ein Hintergrundlauf liest nach dem Start sofort und danach regelmäßig nach, auch ohne geöffnete App (nie blind wiederholen) |
| Neustart, während eine Bestellung noch wartet | nichts gesendet und nichts nachgeholt; Essen meldet „Eine Bestellung wurde nicht gesendet“, bis es jemand gesehen hat |
| Vorige Bestellung ohne Bestätigung | wartende Bestellungen bleiben stehen, bis jemand „Fortsetzen“ oder „Abbrechen“ tippt |
| Neustart nach `geplant` | `nicht_gebucht` (nie gesendet) |

Eine unklare Aktion löst homebase selbst: ein neuer Abruf der betroffenen Woche setzt `unklar` und
`gesendet` auf `bestaetigt` oder `nicht_gebucht`. Eine automatische Wiederholung der Buchung gibt
es nie.

## 6. Prüfschritte für die erste echte Buchung (macht der Nutzer)

Einschalten und Reihenfolge: [Home-Lab-Anleitung, Abschnitt 9](https://github.com/blorbeer-cmd/Home-Lab/blob/main/docs/anleitungen/homebase-echte-daten.md#9-buchen-einschalten-erst-wenn-du-es-willst). Was dabei in homebase zu prüfen ist (Bestellen, Abbestellen,
erneutes Senden, abgelaufene Frist): `docs/lesender-pilot.md`, Prüfschritt 9; auf dem Server genauso.

## 7. Automatisch bestellen (standardmäßig aus)

Stand 07.12.2026. Einmal je Woche bestellt homebase die Essen einer Woche im Voraus selbst (`homebase/bestellkern/automatik.py`). Die
Dauerbestellung von MensaMax wird bewusst nicht genutzt: So gelten Wochenrhythmus, Ausnahmen, Frist und Preisprüfung wie
beim Bestellen von Hand.

**Einschalten:** Profil → „Automatisch bestellen“ (nur Eltern). Einstellbar sind „Wie weit im
Voraus“ (1 bis 12 Wochen, Standard 4) und die Preisgrenze je Essen (Pflicht zum Einschalten). Die Einstellung wirkt nur mit
`HOMEBASE_BUCHEN=ein`; ohne den Schalter bestellt die Automatik nie, auch wenn sie im Profil eingeschaltet ist.

**Ablauf:**

1. Fällig ab Montag 6:30 Uhr (nach dem geplanten Abruf um 6 Uhr). Lief homebase am Montag nicht, wird der Lauf bis Sonntag
   nachgeholt. Der Lauf gehört zur Web-App (Hintergrundlauf, jede Minute geprüft); der Zeitplan-Dienst bucht weiter nie.
2. Zielwoche: Montag der laufenden Woche plus „Wie weit im Voraus“. Je Kalenderwoche gibt es höchstens einen Lauf, der etwas
   sendet: Die Woche wird vor dem ersten möglichen Senden mit dem Auftrag gespeichert und gilt auch nach einem Abbruch, Neustart
   oder geänderten Vorlauf als gelaufen, sobald ein Tag gesendet wurde. Hat ein Lauf nichts gesendet, weil der Vorlauf vor dem
   ersten Klick geändert wurde (auch wenn einzelne Tage aus anderen Gründen ausgelassen wurden), darf die neue Zielwoche in
   derselben Woche noch laufen; die ungesendete Zielwoche bleibt offen und wird bestellt, sobald sie wieder an der Reihe ist.
   Bricht ein Lauf nach der Planung und vor dem ersten Klick ab (Neustart), wird die Zielwoche mit einem neuen Versuch erneut
   gelesen und bestellt; gesendete oder noch offene Aufträge sperren sie weiter. Ob ein Versuch zu Ende lief, steht am Versuch
   selbst, nicht nur an der Kalenderwoche. Was schon vor dem ersten Klick feststeht (Stand unbekannt, übersprungene Tage mit
   Grund), wird zusammen mit den geplanten Aufträgen gespeichert; während des Laufs stehen geplante Tage als „Wird bestellt“
   da. Bricht ein Lauf nach dem Senden und vor seinem Abschluss ab, holt der Hintergrundlauf nach dem Neustart den Abschluss
   nach, sobald kein Auftrag mehr nur geplant ist: Nicht gesendete Tage ohne lesbaren Stand stehen dann als „Stand unbekannt“
   da, auch wenn ein gesendeter Auftrag noch offen ist (er wird wie sonst nachgelesen); nichts wird erneut gesendet. Brach
   ein Versuch ab, der nichts gesendet hat, zeigt das Profil seine Tage ohne lesbaren Stand ebenfalls als „Stand unbekannt“;
   der Versuch bleibt wiederholbar. Jede Zielwoche wird nur einmal bestellt.
   Kennung `auto-JJJJ-MM-TT`, weitere Versuche `…-v2` bis `…-v12` (höchstens vier Fehlversuche; Wiederholungen nach geändertem
   Vorlauf oder Neustart zählen nicht dazu). Aufträge von Hand dürfen keine Kennung mit `auto-` verwenden.
   Enthält eine eingereihte Bestellung von Hand Tage der Zielwoche, wartet der Lauf, bis sie fertig oder abgebrochen ist; das Profil
   nennt den Grund. Sonst fiele ein Tag aus beiden Wegen heraus. Er wartet höchstens bis drei Stunden vor der nächsten Bestellfrist der
   Zielwoche, ohne hinterlegte Frist nur bei mehr als sieben Tagen Abstand und nie am Sonntag, dem letzten fälligen Tag. Dann läuft
   er trotzdem und lässt nur die eingereihten Tage aus („Stand unbekannt“). So kostet eine vergessene Bestellung keinen anderen Tag.
3. Unter der Sperre `abruf.allein` wird zuerst die Zielwoche bei MensaMax gelesen (der geplante Abruf liest nur die
   laufende und nächste Woche).
4. Bestellt wird nur, was die normale Vorschau als „bestellen“ zeigt: Kita mit Essen laut Wochenrhythmus, keine Ausnahme
   (bleibt zuhause, Schließtag, isst nicht mit), frischer Stand, Frist offen, Menüzelle mit Preis. Zusätzlich nicht: Preis über der
   Grenze, oder für den Tag ist noch ein anderer Auftrag offen (dann „Stand unbekannt“).
   Tage, die über homebase abbestellt und danach nicht wieder bestellt wurden, lässt die Automatik aus (Entscheidung des Nutzers vom
   30.12.2026, Kern 1.24.0, Grund „in homebase abbestellt“). Es zählt die letzte bestätigte Aktion je Kind und Tag, auch eine
   Abbestellung wegen einer Ausnahme: Wird die Ausnahme gelöscht, ohne „Essen wieder bestellen“ zu bestätigen, bleibt der Tag aus.
   Eine gesendete Abbestellung, deren Ausgang nur in MensaMax zu klären ist, zählt ebenfalls. Direkt bei MensaMax Abbestelltes
   erkennt homebase nicht. Die Regel steht im „i“ der Automatik, in Essen steht dazu nichts.
5. Danach derselbe Weg wie von Hand (Abschnitte 2 und 3): Planen, einzeln je Kind und Tag senden, Preis und Zustand
   unmittelbar vor dem Klick prüfen (ein seit dem Lesen geänderter Preis stoppt den Tag), danach nachlesen.
   Die Einstellung gilt im Augenblick der Planung und jedes Klicks: Ausgeschaltet, Preisgrenze gesenkt oder „Wie weit im
   Voraus“ geändert, während MensaMax gelesen oder gebucht wird, wird nichts bzw. dieser Tag nicht gesendet. Die letzte
   Prüfung vor dem Klick, das Vormerken als „gesendet“ und der Klick selbst geschehen unter derselben Sperre wie das Speichern
   der Einstellung: Hat das Profil „Ausgeschaltet“ bestätigt, folgt kein Klick mehr. Während eines Klicks wartet das Speichern
   (höchstens wenige Sekunden); ein wartendes Ausschalten geht jedem weiteren Klick vor. Nur ein tatsächliches Ausschalten zählt:
   Schickt ein älteres Profil den unveränderten Schalter mit (z. B. bei einer reinen Preisänderung), läuft der Auftrag weiter.
   Eine Änderung, die der Server ablehnt (z. B. Preisgrenze 0), wird vorher erkannt und lässt keinen Tag aus. Ebenso prüft homebase vor jedem Klick Wochenrhythmus und
   Ausnahmen neu (z. B. eine gerade eingetragene Krankmeldung).
6. **Nur bestellen, nie abbestellen.** Abbestellen bleibt bei den Eltern (Hinweis „abbestellen?“ in Tag und Woche).

**Fehler:** Läuft gerade ein anderer Abruf, versucht es homebase nach 2 Minuten erneut. Ist MensaMax nicht vollständig
lesbar oder fehlen Programme oder Zugangsdaten, gibt es bis zu vier Versuche im Abstand von 30 Minuten (Zahl je Zielwoche und
Wartefrist bleiben über einen Neustart und einen Wechsel des Vorlaufs erhalten); beim letzten
Versuch wird mit dem gelesenen Stand entschieden; Tage ohne belastbaren Stand stehen als „Stand unbekannt“ im Ergebnis, nie
als „nicht bestellt“. Dasselbe gilt, wenn MensaMax beim Bestellen selbst nicht erreichbar ist: Wurde dabei nichts gesendet,
bleibt die Woche offen und wird erneut versucht. Ein ausgelassener Tag ohne lesbaren MensaMax-Stand heißt immer „Stand
unbekannt“ (mit dem Grund des Auslassens), auch wenn er aus einem anderen Grund ausgelassen wurde (z. B. kein Wochenrhythmus oder
„bleibt zuhause“ an einem Werktag). Am Wochenende bietet MensaMax kein Essen an; dort bleibt es bei „keine Kita“. Wurde ein Tag gesendet und später ohne sichere Zuordnung als
„nicht bestellt“ geschlossen, ohne dass MensaMax das Ergebnis belegt (weitere Tage geändert, MensaMax-Konto nach dem Senden
gewechselt, oder MensaMax zeigt ihn inzwischen als bestellt), steht er als „Stand unbekannt“ mit Grund da. Ein Tag, den MensaMax beim Bestellen schon als bestellt zeigt, steht als
„schon bestellt“ da. Das Protokoll nennt geplante, tatsächlich gesendete und bestätigte Tage.

**Geänderte MensaMax-Seite (Pause):** Meldet ein Abruf oder eine Buchung „Seite geändert“ (Abschnitt 3), merkt sich homebase
die Pause im Datenordner. Solange sie gilt, bestellt die Automatik nichts: Jeder Versuch liest die Zielwoche neu und zählt als
Fehlversuch; beim letzten Versuch stehen alle Tage als „Stand unbekannt“ mit dem Grund „Automatik pausiert“ im Ergebnis. Die
Pause endet von selbst mit der nächsten lesbaren Woche; fehlten die Knöpfe „Bestellen“/„Stornieren“, erst wenn sie wieder
irgendwo angeboten werden. Der geplante Abruf liest nur die laufende und die nächste Woche. Sind dort alle Tage gesperrt, vergangen
oder ohne Ausgabe, sieht jeder Abruf aller Kinder von selbst in den folgenden Wochen nach (bis zu zwölf, nur lesen). Die Pause bleibt, wenn bei einem
Kind die Knöpfe überall fehlen, seine Seite geändert aussieht oder keine seiner Wochen lesbar war (Abbruch, Verbindung, Anmeldung). Ein Kind ohne
hinterlegtes Kennwort zählt dabei nicht. Der Abruf eines einzelnen Kindes sieht nicht in weiteren Wochen nach.
Netz- oder Kennwortfehler ändern die Pause nicht. Auch Bestellen und Abbestellen von Hand sind während der Pause gesperrt; homebase nennt den Grund und sendet nichts.

**Bestandsvergleich:** Jeder gespeicherte Abruf wird mit dem letzten Stand desselben Kontos verglichen. Ein Hinweis entsteht,
wenn ein bestelltes Essen nicht mehr bestellt ist (ohne Abbestellung durch homebase seit dem letzten Abruf), eine ganze Woche
„Keine Ausgabe“ zeigt oder sich ein Preis ändert. Unbekannte Stände werden nicht verglichen. Die Hinweise stehen im Profil unter
„Bei MensaMax geändert“ und lassen sich mit „Gesehen“ ausblenden (nur Eltern); tritt dasselbe später erneut auf, erscheint der
Hinweis wieder.

**Ergebnis:** Profil → Automatisch bestellen zeigt den nächsten Lauf (nur wenn Buchen auf dem Server eingeschaltet ist; „versucht es
erneut“ nur, wenn ein Versuch tatsächlich ansteht) und die vier zuletzt gelaufenen Wochen je Kind und Tag als
bestellt, nicht bestellt (mit Grund), Stand unbekannt oder ausgelassen (schon bestellt, in homebase abbestellt, keine Kita, Ausnahme). Ein älteres,
noch offenes Profilformular übernimmt nur die darin geänderten Felder; Eingeben und Speichern gehen erst, wenn die Einstellung
geladen ist,
und während des Speicherns ist das Formular gesperrt. Geht die Antwort verloren (Ausgang unbekannt), lädt das Profil den
gespeicherten Stand neu, bevor erneut gespeichert werden kann. Während eines Laufs nennt das Profil die gerade bestellte Woche.
Die offene Karte frischt Termin, Lauf und Ergebnisse alle 30 Sekunden auf (während eines Laufs alle 5 Sekunden), ohne
ungespeicherte Eingaben zu ändern; scheitert das, steht der letzte Stand mit Uhrzeit und „nicht aktualisiert“ da. Felder, die
dort niemand geändert hat, folgen dem gespeicherten Stand; wurde ein Feld hier geändert und anderswo anders gespeichert, bleibt
die Eingabe stehen und der Unterschied wird genannt. Geöffnete Wochen und der Fokus bleiben beim Auffrischen erhalten. Eine Statusantwort, deren Abfrage vor einem Speichern
begann, wird verworfen, damit sie den gerade gespeicherten Stand nicht überschreibt.
Ist die Automatik wirksam, nennt das Menü „Abrufen und Datenstand“ neben den Buchungen von Hand auch die automatische
Wochenbestellung. Die Nachbereitung eines Laufs liest und schreibt sein Ergebnis in einer Transaktion, damit eine gleichzeitige
Klärung (Bestätigung nach einem Abruf) nicht überschrieben wird. Im Beispielbetrieb gibt es die Karte nicht. Gebuchte Tage stehen wie jeder Abruf in Heute, Tag und Woche. Wer es unter Profil → Nachrichten und Erinnerung
einschaltet, bekommt nach einem Lauf mit fehlenden Tagen eine Pushnachricht ([`push.md`](push.md)); die Erinnerung am Vorabend nennt, was für morgen noch offen ist.

## 8. Gemeinsamer Bestellkern (seit Paket 3)

Stand 21.12.2026. Lesen, Vorschau, Klick, Aktionsprotokoll, Automatik-Regeln und die Steuerung der Aufträge kommen aus dem
gemeinsamen Bestellkern von homebase und LunchLoop (`homebase/bestellkern/`, byte-gleiche Kopie aus LunchLoop, Stand in
`scripts/kern_stand.json`, Plan und Abweichungen in `docs/bestellkern-abgleich.md`). Die Abschnitte 2 bis 7 gelten weiter. Neu oder
geändert:

- **Nur „Tagesessen Kita“.** Der Server lehnt ein Menü je Tag in Vorschau und Bestellung ab (400). Ein anderes Menü der Einrichtung,
  das in MensaMax schon bestellt ist, zählt beim Lesen als „bestellt“ (bisher „Stand unbekannt“); abbestellt wird es mit dem
  gelesenen Menü. Ein unbekannter Menüname bleibt „Stand unbekannt“.
- **Familienplan als Plan-Haken.** Schließtag, Krankheit, keine Betreuung, „isst nicht mit“ und Essen nicht über MensaMax lassen den
  Tag mit Grund aus. Fehlt der Wochenrhythmus oder ist die Betreuungszeit geändert, steht der Tag als „prüfen“ in der Vorschau.
- **Ungelesene Tage in einem Durchgang** (`POST /api/essen/bestellen` mit `lesen`, Entscheidung des Nutzers vom 21.12.2026): Je Woche
  wird gelesen, gleich geklickt und nachgelesen. Jeder Preis, den MensaMax vor dem Klick zeigt, gilt; eine Abweichung steht danach als
  Hinweis am Tag (Spalte `buchungen.preis_hinweis`, mit „gesendet“ gespeichert).
- **Erst lesen, dann abbestellen** (`POST /api/essen/abbestellen` mit `anfrage_id`, `tage` und bei Bedarf `trotz_frist`, Auftrag des Nutzers vom 28.12.2026,
  `Zustand.abbestellen_lesend`): nur für „Bleibt zuhause“ und „Isst nicht mit“ bei unbekanntem Stand. Bestätigt sind Kinder und Tage. Sind auch Tage mit bekanntem Stand
  dabei, schickt die Oberfläche deren gezeigte Angaben mit (`bestaetigt`, `konto_kinder`): Hat sich dort Preis oder Menü geändert, bleibt der Tag bestellt und steht mit Grund
  im Ergebnis; bei geänderter Kontozuordnung wird nichts gesendet. homebase wartet
  höchstens zehn Minuten auf einen laufenden Abruf, liest je Kind nur die Wochen ohne belastbaren Stand und sendet über den Bestellkern nur bestellte Tage. Ist für einen
  der Tage inzwischen wieder Essen geplant (Ausnahme gelöscht oder geändert), wird nichts gesendet; das prüft homebase auch noch vor jedem Klick. Nicht lesbare Tage bleiben „Stand unbekannt“.
- **Bestellen und Abbestellen in einem Zug** (`POST /api/essen/beides` mit `anfrage_id`, `abbestellen` und `bestellen`): Erst der
  Auftrag `<Kennung>-ab`, nur wenn MensaMax jede Abbestellung bestätigt, der Auftrag `<Kennung>-be`. Zusammen höchstens 200
  Kind-Tage.
- **Bestellung abbrechen** (`POST /api/essen/abbrechen` mit `anfrage_id`, Eltern und Küchentablet): Schließen der App bricht nichts
  ab. Nach dem Abbruch bleiben gesendete Tage bestehen; jeder weitere Tag wird nicht gesendet und nennt den Abbruch als Grund.
- **Jede Ablehnung ohne Versand ist endgültig:** Die Kennung wird verworfen, eine verspätete Kopie sendet nie ohne neue Bestätigung.
  Dasselbe gilt für eine belegte Browser-Sperre (409); ein neuer Versuch braucht eine neue Kennung.
- **Stand unbekannt statt alter Stand:** Ein nicht gesendeter Tag, dessen Stand MensaMax nicht lesen ließ (Seite unbekannt, Browser
  ausgefallen), steht im Ergebnis unter „unklar“ mit „Stand unbekannt“. Ein gesendeter Tag mit „nicht gebucht“ gilt nur dann als
  „nicht bestellt“, wenn ein Abruf nach dem Senden ihn belegt (normalerweise das Nachlesen nach dem Klick), sonst als „Stand unbekannt“.
- Die neuen Wege gibt es nur mit echtem MensaMax (`HOMEBASE_BUCHEN=ein`); die Oberfläche nutzt sie unter
  Organisieren → Essen. Im Beispielbetrieb antworten sie mit 409.
