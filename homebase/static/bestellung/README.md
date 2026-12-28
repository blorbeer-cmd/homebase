# Bestelloberfläche von LunchLoop und homebase

Tafel, Auswahl, Vorschau, Ergebnis und Zwölf-Wochen-Übersicht als eigene Dateien (JavaScript-Module ohne Framework). LunchLoop pflegt sie,
homebase übernimmt sie ab Paket 5 als byte-gleiche Kopie ([Plan](../../../docs/bestellkern-abgleich.md), Abschnitte 5.6 und 5.9). Sie gehört
zum Stand des Bestellkerns: Jede Änderung hier erhöht `lunchloop/bestellkern/VERSION` und steht in `AENDERUNGEN.md`.

Regeln für diesen Ordner:

- Kein Import von außerhalb. Alles, was die App beisteuert, kommt über `einrichten()`.
- Kein App-Name, keine Seitennamen der App und kein Wort für den Betreuungstag in sichtbaren Texten; dafür gibt es die Angaben unten.
- Entschieden wird auf dem Server. Die Oberfläche zeigt an, fragt nach und sendet nur, was in der Vorschau bestätigt wurde.
- Inhalte aus der API werden als Text eingesetzt, nie als HTML.

## Einbinden

Die App lädt `index.js` (als Modul oder mit `import()`) und `bestellung.css` und braucht auf der Seite:

- ein Element mit der Klasse `bestellung`, darin die Bestellansicht und die beiden Fenster `<dialog id="fenster" aria-labelledby="fenster-titel">`
  und `<dialog id="kalender" class="kalender" aria-labelledby="kalender-titel">`.

Beim Start ruft sie einmal `einrichten({...})` auf. Fehlt eine Angabe oder ist eine unbekannt, bricht der Aufruf mit einer Meldung ab.

| Angabe | Bedeutung | LunchLoop |
|---|---|---|
| `name` | Name der App in Texten | „LunchLoop“ |
| `tag` | Wort für einen Tag mit Betreuung, Mehrzahl mit „e“ | „Kita-Tag“ |
| `fristVon` | wessen Bestellfrist gilt | „der Kita“ |
| `leer` | Text, solange kein Kind eingerichtet ist | Verweis auf „Kinder“ |
| `spaeter` | wo ein noch offener Ausgang später steht | „LunchLoop später unter „Meldungen“ ansehen“ |
| `menuewahl` | Menü je Tag wählbar? | `true` (homebase: `false`) |
| `detailtafel` | Tafel über der Zwölf-Wochen-Übersicht (statt nur einer Wochenliste)? `menuewahl: true` braucht sie | `true` (homebase: `false`) |
| `api(methode, pfad, inhalt)` | Anfrage an den Dienst, liefert `{ok, status, daten}` und wirft nie; `status` 0 heißt „keine eindeutige Antwort“, bei Fehlern steht der Text in `daten.fehler` | `fetch("/api/" + pfad)` |
| `statusLaden()` | holt den Stand der App, gibt ihn an `statusUebernehmen()` und liefert, ob das gelang | `GET status` |
| `neuLaden()` | baut die sichtbare Ansicht neu auf | Router |
| `sichtbar()` | zeigt die App gerade die Bestellansicht? | Adresse `#/woche` |
| `abrufknopf()` | Abrufknopf des gerade gezeigten anderen Bereichs oder `null`; solange etwas läuft, steht daneben der Fortschrittskreis | `null` |
| `meldungenGeaendert()` | die Liste der Meldungen (`meldungenOffen()`) hat sich geändert | Zahl an „Meldungen“, Liste dort |
| `meldungenOeffnen()` | zeigt, wo die App diese Liste anbietet | Adresse `#/meldungen` |
| `leistenUnten` | CSS-Auswahl der Leisten, die in der App unten haften (sonst `""`) | `.navigation` |

Reihenfolge beim Start: `einrichten()`, dann den Status laden und mit `statusUebernehmen(daten)` übergeben, dann `ansicht(ziel)`. Die Ansicht braucht
aus dem Status das heutige Datum (`jetzt`, ISO-Zeit in Europe/Berlin). Fehlt es, ruft sie selbst `statusLaden()` auf; gelingt auch das nicht, zeigt sie
eine Meldung mit „Erneut laden“ statt der Tafel. Aus `abruf` nutzt die Kopfzeile am Handy `zustand`, `beendet` (ISO-Zeit), `wochen` (gelesene Montage
als ISO-Datum) und `kind` (nur bei einem Einzelabruf gesetzt) für den kurzen Stand. Er erscheint nur, wenn der Abruf für alle Kinder alle angezeigten
abrufbaren Wochen gelesen hat; sonst, und wenn `beendet` oder `wochen` fehlt, steht dort der ganze Text.

Nach jeder Statusabfrage ruft die App `statusUebernehmen(daten)` auf (ohne gültige Antwort mit `null`). In regelmäßigen Abständen und nach dem Schließen
von `#fenster` folgt `ansichtAbgleichen(ok)`, solange die Bestellansicht sichtbar ist. Eine eigene Sperre braucht die App dafür nicht: Unter einem offenen
Fenster, Formular oder Kalender baut die Funktion nichts neu auf und holt es beim nächsten Aufruf nach. Ist `ok` falsch, zeigt sie immer „Stand unbekannt“.
Deshalb muss das Versprechen von `neuLaden()` erst enden, wenn die Ansicht aufgebaut ist.

**Ohne Menüwahl** (`menuewahl: false`) gibt es keine Auswahl je Tag, und es wird nie ein Menü gesendet: Bestellt wird das Standardmenü. Ein anders
bestelltes Menü und die Kürzel in der Übersicht werden trotzdem angezeigt. Der Server der App muss ein Menü je Tag zusätzlich selbst ablehnen
(`MENUEWAHL = False` in der Steuerung des Bestellkerns).

**Ohne Detailtafel** (`detailtafel: false`) bleiben Zeitraum, Kalender, Pfeile, Kinder und Wochentage wie in der Tafel; „Heute“ schwebt über der
Leiste, sobald die aktuelle Woche nicht zu sehen ist. Am Handy ist die Wahl eine flache Zeile mit Datum und Zahl der Wochen, die ganz unten
schwebt, knapp unter der Aktionsleiste; das Filterfeld öffnet über beiden. Darüber stehen statt
Tafel und Übersicht nur die Wochen des Zeitraums (Vorgabe: vier) als Liste. Der Kopf einer Woche klappt Gerichte, Preise und Hinweise auf
(`zustand.offeneWochen`, Montage). Die Leiste meint ohne Haken die offenen Tage des Zeitraums, mit Haken nur die gewählten; was Kinder, Wochentage oder
eigener Zeitraum ausschließen, ist blass. Zu einer anderen Woche springt die App mit `zustand.von` (Montag) und bei Bedarf `zustand.spanne` (Wochen, höchstens
12) und `zustand.eigen = null`, `zustand.fensterVon = null` vor `neuLaden()`.

**Planhinweis:** Liefert die App an einem Tag der Übersicht das Feld `planhinweis` (Text), steht er in der Zelle des Kindes (ohne Detailtafel in den
aufgeklappten Einzelheiten der Woche, mit dem Namen des Kindes). Hat an
einem Tag kein Kind Betreuung (z. B. Schließtag), bekommt der Tag dafür eine eigene Zeile ohne Kästchen. Ein Hinweis ändert nichts daran, was sich bestellen
lässt. LunchLoop nutzt das Feld nicht. Die App liefert nur Hinweise, die die angemeldete Person sehen darf.

**Farbe und Foto der Kinder:** Beides ist freiwillig. Die Übersicht liefert je Kind `farbe` (Name aus `kinderzeichen.FARBEN` im Kern) und `foto` (Adresse
eines quadratischen Bildes, `data:` oder von der App selbst). Im Formular der App zeigt `kinderzeichenFelder(kinder, i)` die Felder zum Einstellen:
`feld` einsetzen, danach `zeigen()` aufrufen (auch nach jeder Änderung des Namens) und beim Speichern das Ergebnis von `await werte()` senden. Es wartet
auf ein Foto, das noch geöffnet wird; bei `null` war es nicht lesbar, dann nichts speichern. Der Server der App prüft beides mit `farbe_pruefen` und
`foto_pruefen` und liefert Fotos nur an Personen, die die Kinder sehen dürfen. Das Formular steht in einem Element mit der Klasse
`bestellung`.

**Laufende Aufträge** (`laufend.js`): Der Status enthält unter `bestellungen` das Ergebnis von `Bestellsteuerung.bestellungen()`, `GET bestellungen` liefert
dasselbe ohne den übrigen Status. Solange etwas läuft, fragt die Oberfläche alle zwei Sekunden nach, auch in anderen Bereichen der App, und zeigt die Leiste mit „Abbrechen“. Der Weg muss deshalb
schnell antworten. Häkchen auf Tagen in Arbeit ruhen (`zustand.ruhend`) und kehren zurück, wenn der Auftrag dort nichts erreicht hat; zum Leeren der Auswahl
nimmt die App deshalb `auswahlLeeren()`. In der Übersicht liefert die App an jedem Tag aus `laufende_tage()` zusätzlich `auftrag` („bestellen“ oder „abbestellen“) und lässt
`status` auf „unbekannt“. Tage mit feststehendem Ausgang nennt `laufende_tage()` nicht mehr; steigt ihre Zahl (`abgeschlossen` je Auftrag), lädt die Ansicht
neu, während der Auftrag weiterläuft. Damit fertige Aufträge gemeldet werden, ruft der Server nach jedem Bestellen `abschluss_merken()` auf. Fehlen die Angaben, bleibt die Leiste leer.

**Laufender Abruf** (`abruf.js`): Solange ein Abruf aus der App läuft (nicht, wenn die Automatik liest), steht über der Ansicht „Abruf läuft“ mit Kind, Woche, Balken und „Abbrechen“, auch wenn ein
anderes Fenster den Abruf gestartet hat oder die App dazwischen geschlossen war. Dafür enthält `abruf` im Status und in `GET abruf` während des Lesens `nr`
(Nummer des Abrufs), `fortschritt` (`kind_nr`, `kinder`, `woche_nr`, `wochen`; `null` bis zur ersten Woche) und `abbruch`. `POST abruf/abbrechen` mit `nr` beendet
genau diesen Abruf nach der aktuellen Woche, mit denselben Rechten wie der Start. Ohne `nr` bleibt die Leiste verborgen. Ändert sich `fortschritt`, lädt die Ansicht neu: Jede gelesene Woche ist dann schon gespeichert.
In anderen Bereichen ruft die Oberfläche dafür `statusLaden()` auf; zeigt die App dort Essenstage, kann sie diese am neuen `fortschritt` im Status erneuern.

**Fortschrittskreis** (`laufkreis.js`): Solange ein Abruf oder eine Bestellung läuft oder wartet, zeigt ein Kreis den Fortschritt, in jedem Bereich der App. Er steht links neben dem Abrufknopf der Ansicht
(in der Bestellansicht `#abrufen`, sonst `abrufknopf()`), der stehen bleibt. Ist der Knopf nicht im Bild oder gibt es keinen, schwebt der Kreis unten rechts
über den Leisten aus `leistenUnten`. Antippen klappt die ausführliche Leiste mit „Abbrechen“ auf. Endet der Vorgang, während der Fokus auf Karte, Leiste oder Kreis
steht, geht er auf den Abrufknopf oder, ohne einen im Bild, auf den Eintrag des Bereichs in der Navigation (`nav [aria-current="page"]`). Der Kreis selbst nennt keine Namen. Nachgefragt wird deshalb in jedem Bereich, solange etwas läuft; damit
er dort auch von selbst erscheint, übergibt die App ihren Status überall mit `statusUebernehmen()`.

**Meldungen** (`meldung.js`): Das Ergebnis eines Auftrags, dessen Fenster zu ist, kündigt eine kurze Meldung unten über den Leisten aus `leistenUnten` an (`#kurzmeldung`). Sie verschwindet von selbst und bestätigt
dabei nichts: Die Meldung bleibt in `meldungenOffen()` (neueste zuerst, je `id`, `zeit`, `text`, `problem`, `fertig`, `oeffnen()`), bis ihr Ergebnis angesehen wurde. Die App muss diese Liste anbieten, denn was nichts gesendet hat, steht in
keinem Protokoll. Meldet sich eine andere Person an, ruft sie `meldungenLeeren()` auf. `ergebnisMeldung(teile, {abgebrochen, stopp})` liefert denselben Text aus den Zahlen je Aktion. Meldungen nennen keine Namen.

**Eingereihte Bestellungen:** Wartet ein Auftrag (`wartet`), zeigt die Leiste ihn ohne Balken. `kinder`, `von` und `bis` unterscheiden mehrere Bestellungen. Steht dort `angehalten`, erscheint der Text mit „Fortsetzen“
(`POST bestellen/fortsetzen` mit `anfrage_id`, Antwort `{"fortgesetzt": …}`, dieselben Rechte wie Bestellen). Je Kind der Übersicht zieht die Oberfläche
`vorgemerkt_cent` vom Guthaben ab (`eingereihte()` vor und `vorgemerkte_kosten()` in der Transaktion lesen, in der auch das Guthaben gelesen wird). Jede wartende Bestellung hält ihre Anfrage offen; Zeitlimits des Servers und davor (Proxy) dürfen sie abbrechen, dann liest die Oberfläche nach.

## Bewegungen

`bewegung.js` und `bestellung.css` enthalten kurze Bewegungen: Häkchen-Welle, rollende Zahlen, Fortschritt im Knopf, Menü aus dem Pfeil, gleitende
Zeitraum-Markierung und am Handy Fenster als Blatt von unten, das sich am Kopf wegziehen lässt. Dafür gilt:

- Der neue Stand steht sofort in der Seite. Eine Bewegung liegt nur darüber, verzögert nichts und sperrt nichts.
- Nur eine Handlung der Person löst sie aus (`auswahlAktualisieren({bewegt: true})`, in der Vorschau das An- und Abwählen), nie ein Abgleich oder Abruf im Hintergrund.
- Der Knopf zeigt den Anteil bearbeiteter Tage und wird nie ganz voll. Der gezeichnete Haken steht erst im Ergebnis neben Tagen, die MensaMax bestätigt
  hat; unklare Tage tragen ein Fragezeichen.
- „Bewegung reduzieren“ lässt nur kurzes Überblenden übrig. Kein Vibrieren, keine Bibliothek.

Mit dem Finger lässt sich der Zeitraum blättern (`wischen.js`): nach links wischen weiter, nach rechts zurück, in derselben Schrittweite wie die Pfeile. Der
Nachbar-Zeitraum liegt wie die nächste Seite eines Würfels daneben und dreht sich beim Ziehen mit herein (`WINKEL`, `SICHT`). Er rastet ein (0,32 s; eine neue Berührung schließt das sofort ab, damit schnelles Wischen keinen Schritt verliert), danach lädt die Oberfläche den neuen Zeitraum
wie bei den Pfeilen. Bis dahin ist der Nachbar nur ein Bild (`inert`, ohne Kennungen) aus dem geladenen Fenster oder aus einem eigenen `GET uebersicht`; ohne
gültigen Stand steht dort „wird geladen“. Die App schneidet am Rand ab, was hinausgleitet: Ihr Hauptbereich braucht `overflow-x: clip` (kein Scrollcontainer, sonst haftet nichts mehr am Rand). Nicht geblättert wird
mit zwei Fingern, auf einer vergrößerten Seite und auf einer Tafel, die breiter als ihr Rahmen ist: Dort verschiebt der Finger wie gewohnt den Ausschnitt.

## Pfade der API

`GET uebersicht`, `POST vorschau`, `POST bestellen`, `POST bestellen/beides`, `POST bestellen/abbrechen`, `GET auftrag/<Kennung>`,
`GET fortschritt/<Kennung>`, `GET bestellungen`, `POST bestellen/fortsetzen`, `GET abruf`, `POST abruf`, `POST abruf/abbrechen`, `POST abschluesse/quittieren`. Ein- und Ausgaben entsprechen dem Bestellkern
(`steuerung.Bestellsteuerung`). Heißen die Pfade in einer App anders, übersetzt ihre `api`-Funktion.

Aus dem Status liest die Oberfläche `jetzt`, `abrufbar_bis`, `max_essen`, `abruf`, `abschluesse` und `bestellungen`.

## CSS-Variablen der App

Farben für hell und dunkel, Schriftgrößen, Abstände und Maße kommen aus der App. `bestellung.css` braucht:

- Flächen und Text: `--paper`, `--sheet`, `--ink`, `--muted-ink`, `--edge`, `--field-edge`, `--scrim`, `--schatten`
- Hauptfarbe: `--plum`, `--on-plum`, `--lilac`
- Zustände: `--mint`, `--pine`, `--apricot`, `--alert`, `--rose`, `--berry`, `--stone`, `--stone-ink`, `--sq-rand`
- Schrift und Maße: `--text-s`, `--text-m`, `--text-l`, `--text-xl`, `--space-1` bis `--space-5`, `--radius-s`, `--radius-m`, `--touch`, `--knopf`
- Handy: `--leiste-unten`, die Höhe einer festen Leiste der App am unteren Rand (sonst `0px`); darüber schwebt in der Wochenliste
  die Zeile mit dem Zeitraum und über ihr als eigener Kasten die Aktionsleiste; `--leiste-oben` ebenso am oberen Rand (sonst `0px`): Darunter beginnt die Liste nach dem Blättern.
  Die Höhen der beiden schwebenden Teile (`--leiste-hoehe`, `--zeile-hoehe`) misst die Oberfläche selbst, die App liefert sie nicht

Die Schriftart erbt die Oberfläche von der App.
