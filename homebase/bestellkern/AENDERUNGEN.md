# Änderungen am Bestellkern

Jede Änderung im Ordner `lunchloop/bestellkern/` erhöht `VERSION` und steht hier. Freigegeben wird ein Stand mit dem Git-Tag
`kern-vX.Y.Z` in LunchLoop; homebase übernimmt nur freigegebene Stände ([Plan](../../docs/bestellkern-abgleich.md), Abschnitt 5.3).

## 1.0.0

Paket 2: Kern aus den bisherigen LunchLoop-Modulen gebündelt, ohne Änderung im Verhalten.

- Module: `mensamax`, `seitencheck`, `bestandsvergleich`, `abruf`, `buchungen` (bisher `buchen`), `vorschau` (bisher `ansicht`),
  `automatik`, `regeln`, `konto`, `sim` (bisher `mensamax_sim`), neu `ablauf` (Prüfung bestätigter Bestellungen, bisher in
  `lunchloop/dienst.py`).
- Schnittstellen zur App: `app.py` (Texte), `anbieter.py` (Mensahaus und Menüs), `schnittstellen.py` (Speicher, Anmeldespeicher,
  `GeheimFehler`).
- Plan-Haken `vorschau.bestell_vorschau(einordnen=…)` für den Familienplan von homebase; ohne Haken gelten die Wochentage des Kindes.
- Markierungen auf der MensaMax-Seite heißen `data-bestellkern-…` statt `data-lunchloop-…`.
- Bestellablauf (Schritt 2 von Paket 2, bisher in `lunchloop/static/app.js`): `ablauf.lesen_eingabe`, `lesen_wochen` und
  `nach_dem_lesen` (ungelesene Tage erst lesen, dann nur bestellen, wenn die bestätigten Tage unverändert sind und nur gelesene
  Tage hinzukommen) sowie `beides_weiter` (kombinierte Aktion: bestellen nur, wenn MensaMax jede Abbestellung bestätigt hat).
- Texte für den Abbruch eines laufenden Auftrags auf Wunsch: `ablauf.ABGEBROCHEN_GRUND` (Grund je nicht gesendetem Tag),
  `ABGEBROCHEN_NICHTS` und `BEIDES_ABGEBROCHEN`.

## 1.1.0

Ungelesene Tage in einem Durchgang (Entscheidung des Nutzers vom 21.12.2026: „Bestelle alles, was geht. Preisabweichungen etc. sind
akzeptabel, weise nur danach darauf hin.“).

- Neu `vorschau.durchgang_vorschau`: plant nur nach Regeln ohne MensaMax-Stand (Tag vorbei, Wochentag bzw. Plan-Haken, Bestellfrist,
  offene Aktion); alles andere entscheidet das Portal vor dem Klick.
- `mensamax.buchen`/`Portal.buchen_woche(preis_offen=True)`: Beim Bestellen gilt jeder Preis, den MensaMax vor dem Klick zeigt; er geht
  an `vor_senden(kind, tag, preis_cent)` und steht im Ergebnis des Tages (`preis_cent`). Neu `mensamax.SCHON_BESTELLT`.
- `buchungen.ausfuehren(durchgang=True)`: Der gelesene Preis wird vor dem Klick zusammen mit „gesendet“ zum Preis der Buchung, eine
  Abweichung oder ein unbekannter Preis als Hinweis (`preis_hinweis`). Er erscheint am bestätigten Tag im Ergebnis als `grund`, auch wenn
  erst `klaeren()` nach einem Ausfall bestätigt. Spätere Teile stoppen nach einem gesendeten, nicht bestätigten Tag und dauerhaft nach
  einer geänderten Seite (auch wenn in diesem Teil nichts gesendet wurde); andere ungesendete Tage halten sie nicht auf.
- Entfällt: `ablauf.nach_dem_lesen`, `LESEN_GEAENDERT`, `LESEN_GESCHEITERT`, `LESEN_ABGEBROCHEN` (kein Lesen vor dem Bestellen mehr).
- App-Schnittstelle: `speicher.buchung_senden(..., preis_cent=…, preis_hinweis=…)` speichert Preis und Hinweis mit „gesendet“;
  `speicher.buchungen()` liefert `preis_hinweis` (neue Spalte, ältere Datenbanken werden beim Start ergänzt).

## 1.2.0

Paket 3: homebase übernimmt den Kern. Damit homebase die Steuerung nicht doppelt baut, liegt sie jetzt im Kern.

- Neu `steuerung.Bestellsteuerung` (bisher in `lunchloop/dienst.py`): laufende Aufträge, Vorschau, Bestellen, Durchgang mit ungelesenen
  Tagen, kombinierte Aktion und „Bestellung abbrechen“; jede Methode antwortet mit (HTTP-Status, Inhalt). Die App erbt davon und
  nennt `bestell_kinder()`, `bestell_einordnen()`, `vor_klick_plan()`, `MENUEWAHL` und optional `browser_belegen()`.
- `MENUEWAHL = False` (homebase): Ein Menü je Tag in der Auswahl wird mit `steuerung.OHNE_MENUEWAHL` abgelehnt; bestellt wird immer das
  Standardmenü (Entscheidung des Nutzers vom 20.12.2026).
- Plan-Haken `einordnen(kind, tag)` darf `("pruefen", Text)` liefern: Der Tag wird nicht bestellt. Ein schon bestellter, unbekannter
  oder geschlossener Tag zeigt aber zuerst diesen gelesenen Stand. Jede andere Antwort ist ein Fehler (`ValueError`) und bestellt nie.
- `vorschau.bestellen` (Simulator) nimmt `echt` und `einordnen` wie `bestell_vorschau`; `buchungen.fortschritt` ohne Speicher liefert
  einen leeren Fortschritt.
- Gemeinsame Tests nutzen „Kita-Sonnenschein“ als erfundene Einrichtung (homebase lehnt Leerzeichen im Kürzel ab).
- `LICENSE` (MIT) liegt im Kernordner, damit die Kopie in homebase den Lizenzhinweis mitnimmt.

## 1.3.0

Paket 4: Die Bestelloberfläche liegt als eigener Ordner vor und gehört ab jetzt zum Stand des Kerns, damit Server und Oberfläche immer
zusammenpassen. Die Python-Module sind unverändert.

- Neu `lunchloop/static/bestellung/` (bisher in `static/app.js` und `static/app.css`): Tafel, Auswahl, Vorschau, Ergebnis und
  Zwölf-Wochen-Übersicht als Module mit eigenem Zustand. Einstieg `index.js`, Vertrag zur App in `README.md` dort. Die Bedienung von
  LunchLoop bleibt gleich.
- `menuewahl: false` (homebase) blendet die Menüwahl je Tag aus, passend zu `MENUEWAHL = False` im Server.
- Neues, freiwilliges Feld `planhinweis` je Tag der Übersicht: Text der App in der Zelle, ohne Einfluss auf das Bestellen.
- Für die Einbindung abgesichert: Die erste Ansicht lädt einen fehlenden Status selbst oder meldet den Fehler, und der Abgleich baut die
  Tafel nie unter einem offenen Fenster neu auf, sondern holt das danach nach und erhält den Tastaturfokus. Tage, an denen kein Kind Betreuung hat, erscheinen mit Planhinweis als
  eigene Zeile ohne Kästchen.

## 1.4.0

Bewegungen in der Bestelloberfläche (Auftrag des Nutzers vom 22.12.2026). Die Python-Module sind unverändert.

- Neu `bewegung.js`: Häkchen-Welle, rollende Zahlen, Fortschritt im Knopf, gleitende Zeitraum-Markierung, Fenster am Handy als Blatt von unten zum
  Wegziehen. Regeln im Abschnitt „Bewegungen“ der `README.md`.
- Der Bestätigungsknopf zeigt den Fortschritt ab zwei Essen (bisher erst ab 41).
- Im Ergebnis steht vor bestätigten Tagen ein Haken, vor unklaren ein Fragezeichen.
- `index.js` lädt `vorschau.js` selbst. Bisher fehlte einer App, die nur `index.js` einbindet, die Vorschau hinter dem Bestellknopf.
- Die Wochenwahl wächst mit, wenn ihr Datum umbricht (feste Höhe entfällt).

## 1.4.1

Zwölf-Wochen-Übersicht mit Betreuungstagen am Wochenende (Review homebase PR #67). Die Python-Module sind unverändert.

- Hat ein Kind an einem Samstag oder Sonntag Betreuung oder ein bestelltes Essen, zeigt der Wochenblock diesen Tag. Wochenwahl, zugänglicher
  Name, Datum im Kopf und Legende zählen ihn mit. Alle anderen Wochen bleiben bei Montag bis Freitag.
- Der Abgleich im Hintergrund baut die Übersicht neu auf, wenn ein solcher Tag in irgendeiner der zwölf Wochen dazukommt oder wegfällt. Ein
  gewählter Tag, der nicht mehr wählbar ist, fällt auch außerhalb des angezeigten Zeitraums aus der Auswahl.
- Samstag und Sonntag bleiben beim Umbruch zusammen rechts. Ohne gültigen Stand nennt der zugängliche Name weiter den gezeigten Zeitraum.

## 1.4.2

Rückfrage nach abgewählten Tagen am Handy (Review homebase PR #67). Die Python-Module sind unverändert.

- Die Rückfrage „Tag wirklich abwählen?“ hat jetzt denselben Griff wie die anderen Fenster und lässt sich am Kopf nach unten wegziehen. Das führt
  wie Escape zur Vorschau zurück, die Häkchen dort bleiben.

## 1.4.3

Fenster schließen auch in Browsern ohne `requestClose()` (Review homebase PR #71). Die Python-Module sind unverändert.

- Wegziehen, Kreuz und „Abbrechen“ der Vorschau gehen über `fensterAbbrechen` (`fenster.js`). Fehlt die Browserfunktion, löst es das Ereignis
  `cancel` selbst aus; die Rückfrage nach abgewählten Tagen bleibt damit erhalten.
- Ein weggezogenes Fenster steht nach dem Loslassen nie mehr verschoben da, auch nicht nach einem Fehler.

## 1.5.0

Kompakte Bestellansicht am Handy (bis 560 px, Rückmeldung des Nutzers vom 23.12.2026 zur neuen Ansicht in homebase). Nur Oberfläche; Python-Module und
Ansicht am PC sind unverändert.

- Kinder, Zeitraum und Wochentage liegen hinter einem Knopf, der die aktuelle Wahl nennt („1 Woche · Anna, Ben · Mo–Fr“). Aufgeklappt bleibt er beim
  Neuaufbau offen (`zustand.filterOffen`).
- Die Aktionsleiste schwebt immer sichtbar am unteren Rand und braucht meist eine Zeile. Passen die Zahlen aller Kinder nicht daneben, stehen sie
  ungekürzt in einer eigenen Zeile. Das Aktionsmenü öffnet nach oben.
- Die Häkchen-Welle bewegt am Handy die Felder statt der Zellen.
- Jedes Feld trägt am Handy das Kürzel seines Kinds. Neu in `grund.js`: `kurzname` (eindeutiges Kürzel, auch in Leiste und Gerichtszeile).
- Die Tafel zeigt je Tag eine Zeile und je Kind ein Feld zum Antippen statt Kästchen mit Text. Ein gewähltes Feld ist gefüllt und nennt „bestellen“ oder
  „abbestellen“. Das Kästchen bleibt für Tastatur und Vorleser erhalten.
- Die App muss die CSS-Variable `--leiste-unten` angeben (Höhe ihrer festen Leiste am unteren Rand, sonst `0px`).

## 1.6.0

Rückmeldungen des Nutzers vom 23.12.2026 und Fund aus dem Review von homebase PR #73. Nur Oberfläche; die Python-Module sind unverändert.

- Zwölf-Wochen-Übersicht: Über den Quadraten stehen Wochentag und Datum, das heutige Datum ist hervorgehoben (kein zweiter Rahmen am Quadrat mehr).
  Gewählte Tage haben einen Rahmen und in der Ecke einen Haken (bestellen) oder ein Kreuz (abbestellen), der Stand darunter bleibt sichtbar; die Legende
  erklärt beides. Die
  Kreise der Kinder sind kräftig gefüllt, damit sie sich von der angezeigten Woche und vom Stand der Tage abheben.
- Neue Pflichtangabe `detailtafel` für `einrichten()`. `true` ist die bisherige Ansicht. Mit `false` (nur ohne Menüwahl) entfallen Tafel, Filter und
  Zeitraum: Es bleibt die Liste der nächsten zwölf Wochen mit Guthaben. Der Kopf einer Woche klappt Gerichte, Preise und Hinweise auf, die Leiste gilt
  allein für gewählte Tage, und der Abrufknopf liest alle gezeigten Wochen.
- Der Hinweis auf einen fertigen Auftrag (`#ergebnis-hinweis`) liegt außerhalb der Bestelloberfläche. Die App hält ihn beim Scrollen sichtbar
  (`position: sticky`), weil die Leiste am Handy von jeder Stelle der Seite aus bestellt.

## 1.7.0

Farbe und Foto je Kind einstellbar (Entscheidung des Nutzers vom 23.12.2026). Am Bestellweg ändert sich nichts.

- Neues Modul `kinderzeichen.py`: `FARBEN`, `farbe_pruefen` und `foto_pruefen` (nur ein kleines JPEG als `data:`-Adresse, höchstens 32 KB).
- Neu in der Oberfläche `kinderzeichen.js`: `kinderzeichen` (rundes Zeichen eines Kindes) und `kinderzeichenFelder` (Farbe wählen, Foto wählen,
  Ausschnitt verschieben und vergrößern) für das Formular der App. Das Foto wird im Browser verkleinert; Original und Zusatzdaten (Ort, Gerät) bleiben
  auf dem Gerät. Beim Speichern wartet das Formular auf ein Foto, das noch geöffnet wird, und speichert nichts, wenn es nicht lesbar ist.
- `GET uebersicht` darf je Kind `farbe` und `foto` liefern. Fehlen sie, gilt die Farbe nach der Reihenfolge der Kinder und der Anfangsbuchstabe. Die
  Vorgabe weicht Farben aus, die ein anderes Kind gewählt hat.
- Die acht Farben stehen in `bestellung.css` und ersetzen die vier bisherigen aus den Farbvariablen der App; `--sky` und `--sky-ink` braucht
  die Oberfläche nicht mehr.

## 1.7.1

Fehlalarm „Seite geändert“ in der Weihnachtswoche behoben (Meldung des Nutzers vom 23.12.2026). Vorher genügte eine einzige Woche ohne die Knöpfe
„Bestellen“ und „Stornieren“, um Bestellen, Abbestellen und Automatik für alle Wochen zu sperren.

- `seitencheck.aktionen` und `aktionen_sichtbar` brauchen das Berliner Datum: Vergangene Tage und heute belegen keine fehlenden Knöpfe mehr.
- `mensamax.lesen`: Fehlen die Knöpfe nur in einer Woche und bietet eine andere Woche desselben Kindes sie an, bleibt der Stand lesbar und nichts
  wird pausiert. Belegt der Abruf das nicht selbst (z. B. nur eine Woche gelesen), sieht er in den Wochen danach und davor nach, bis zu
  zwölf Wochen voraus (`mensamax.NACHSEHEN_WOCHEN`). „Abbrechen“ beendet auch dieses Nachsehen. Danach oder wenn
  MensaMax dabei nicht erreichbar ist, bleibt es offen (`aktionen_offen`): keine neue Pause, eine bestehende endet nicht. Fehlen sie
  überall, bleibt es bei „Seite geändert“ mit Pause.
- `Portal.buchen_woche`: Bietet eine Woche keine Knöpfe an, wird dort nie geklickt. Zeigt eine Nachbarwoche sie (wie beim Lesen), meldet das Ergebnis die Tage
  als „nicht gesendet“ (`mensamax.WOCHE_OHNE_AKTIONEN`, schon bestellte Tage wie sonst mit `SCHON_BESTELLT`), und die übrigen Wochen desselben Laufs gehen weiter; sonst stoppt der Lauf wie bisher.
- Nach Fristende abbestellte Tage (`trotz_frist`) verlieren ihren Knopf zu Recht und gelten danach nicht als Seitenänderung. Dasselbe gilt für
  Tage, die schon vor dem ersten Klick keinen Knopf hatten (neu `seitencheck.tage_ohne_aktion`), etwa aus einem früheren Lauf.
- Die Meldung nennt die betroffene Woche. Neu `mensamax.berliner_datum()`; Tests mit festen Wochen ersetzen es.

## 1.8.0

Rückmeldung des Nutzers vom 23.12.2026: In der Wochenliste fehlten die Wahl des Zeitraums, das Bestellen aller offenen Tage darin und „Heute“. Nur
Oberfläche; die Python-Module sind unverändert, an der Ansicht mit Tafel ändert sich nur das Filterfeld am Handy.

- Die Wochenliste hat wieder denselben Kopf wie die Tafel: Pfeile, 1, 2, 4, 8 oder 12 Wochen, eigener Zeitraum, Kinder und Wochentage. Sie zeigt
  nur die Wochen des Zeitraums, voreingestellt vier.
- Ohne Haken meint die Leiste die offenen (oder bestellten) Tage des Zeitraums und schlägt sie in der Vorschau vor, mit Haken nur die gewählten Tage.
- Im Kalender genügt in der Wochenliste ein Tag, um zu seiner Woche zu springen.
- Tage ausgeblendeter Kinder und Wochentage und außerhalb eines eigenen Zeitraums sind blass und nicht wählbar.
- „Heute“ schwebt in der Wochenliste über der Leiste und erscheint nur, wenn die aktuelle Woche nicht zu sehen ist (weggescrollt, geblättert, gesprungen).
- Am Handy legt sich das aufgeklappte Filterfeld über den Inhalt, statt ihn zu verschieben. Ein Tipp daneben, Escape oder Tab über sein Ende schließt es,
  ebenso das Übernehmen im Kalender. Das gilt auch in der Ansicht mit Tafel.
- Die App springt mit `zustand.von` und `zustand.spanne` zu einer Woche, nicht mehr mit `zustand.fensterVon`.

## 1.9.0

Kopfzeile am Handy (Entscheidung des Nutzers vom 24.12.2026). Nur Oberfläche; die Python-Module sind unverändert.

- Bis 759 px Breite steht neben „Essen“ nur noch „Stand 06:56“ (bei einem Abruf von einem anderen Tag mit Datum) oder „Wird gelesen …“. Antippen zeigt den
  ganzen Abrufstand unter der Kopfzeile. Fehler, Ablehnung, Abbruch und ein nur teilweise gelesener Zeitraum stehen dort immer ausgeschrieben.
- Die Kurzform braucht `abruf.beendet` und `abruf.wochen` im Stand der App und erscheint nur, wenn der Abruf für alle Kinder (`abruf.kind` leer) alle
  angezeigten abrufbaren Wochen gelesen hat; sonst steht der ganze Text da.

## 1.10.0

Flachere Bedienung am Handy (bis 560 px, Entscheidung des Nutzers vom 24.12.2026). Nur Oberfläche; die Python-Module sind unverändert.

- Die Aktionsleiste nennt ohne Haken nur noch die Zahlen je Kind. Der Zeitraum steht schon oben (der Vorleser hört ihn weiter), „noch nicht bestellbar“
  zeigen die Tage selbst. Knöpfe und „Heute“ sind so hoch wie die übrigen Knöpfe der App (`--knopf`).
- In der Wochenliste ist die Wahl des Zeitraums eine flache Zeile und bleibt beim Scrollen oben stehen. Ein Symbol öffnet das Filterfeld, ein Punkt daran
  zeigt, dass Kinder oder Wochentage ausgeblendet sind. Nach einem Wechsel des Zeitraums beginnt die Liste wieder mit seiner ersten Woche.
- Neue CSS-Variable der App: `--leiste-oben`, die Höhe einer festen Kopfzeile (ohne Angabe `0px`).

## 1.10.1

Wunsch des Nutzers vom 24.12.2026. Nur Oberfläche; die Python-Module sind unverändert.

- Die flache Zeile der Wochenliste am Handy nennt hinter dem Datum, wie viele Wochen sie zeigt („30.11. bis 25.12. · 4 Wochen“). Bisher stand das nur im
  Filterfeld.

## 1.11.0

Kompakte Bestellvorschau (Entscheidung des Nutzers vom 24.12.2026). Nur Oberfläche; die Python-Module sind unverändert.

- Die Vorschau zeigt statt einer Zeile je Essen die Wochenliste, nur mit den Tagen der Aktion: ein Quadrat je Kind und Tag, je Woche Zahl und Kosten.
  Ein Tipp auf das Quadrat wählt den Tag ab, einer auf das Zeichen des Kindes dessen ganze Woche, das Kästchen am Kopf die Woche aller Kinder.
- Standardmenü und üblicher Preis stehen einmal je Abschnitt. Anderes Menü, anderer Preis, „Bestellfrist vorbei“, „Nichts tun“ und „außerhalb“ stehen
  immer unter der Woche, ebenso ein geprüfter Tag ohne erkennbaren Preis. Darüber steht, welches Zeichen zu welchem Kind gehört. Der Kopf klappt Gericht und Preis je Tag auf.
- Das Guthaben je Kind ist ein flacher Block mit Zahl der Essen, Kosten und geschätztem Rest. Der Hinweis auf zu wenig Guthaben ist kürzer.
- Neues Modul `static/bestellung/vorschauwochen.js`; eine App mit eigener Dateiliste (Service Worker) nimmt es auf. Die Tabellen `.vorschau-tabelle` und
  `#lesen-tabelle` entfallen.

## 1.12.0

Zeitraum durch Wischen blättern (Wunsch des Nutzers vom 24.12.2026). Nur Oberfläche; die Python-Module sind unverändert.

- Mit dem Finger nach links wischen zeigt den nächsten, nach rechts den vorherigen Zeitraum, um dieselbe Länge wie die Pfeile. Der Inhalt folgt dem Finger,
  gleitet hinaus, und der neue kommt von der anderen Seite herein; zu kurz gezogen federt er zurück. „Bewegung reduzieren“ blendet nur über.
- Gewischt wird auf der Wochenliste und der Zeile mit dem Zeitraum, mit Detailtafel auf der Tafel. Häkchen bleiben erhalten.
- Zwei Finger, eine vergrößerte Seite und eine Tafel, die breiter als ihr Rahmen ist, blättern nicht: Dort verschiebt der Finger den Ausschnitt.
- Neues Modul `static/bestellung/wischen.js`; eine App mit eigener Dateiliste (Service Worker) nimmt es auf. Ihr Hauptbereich braucht `overflow-x: clip`.

## 1.12.1

Kürzerer Guthaben-Kasten und rollende Zahlen in der Bestellvorschau (Rückmeldungen des Nutzers vom 25.12.2026). Nur Oberfläche; die Python-Module sind unverändert.

- Je Kind steht eine kurze Zeile wie in der Auswahlleiste: „Anna 8 / 4 · -16,00 €“ und „danach ca. 364,00 €“. Mit nur einer Aktion steht nur deren Zahl da.
- Die Überschrift, der Satz „Erst abbestellen …, dann bestellen …“ und die Gesamtsumme entfallen. Die Summe steht weiter im Knopf zum Bestätigen.
- Beim An- und Abwählen rollen die Zahlen wie in der Auswahlleiste: im Knopf, in den Überschriften, im Guthaben und je Woche. „Vorschau wird aktualisiert …“
  steht erst im Knopf, wenn die Antwort länger als 0,4 Sekunden dauert; gesperrt ist er sofort. „Bewegung reduzieren“ rollt nichts.

## 1.13.0

Karussell beim Wischen (Entscheidung des Nutzers vom 25.12.2026). Nur Oberfläche; die Python-Module sind unverändert.

- Die Zeiträume liegen wie die Seiten eines Würfels: Der nächste oder vorherige dreht sich schon beim Ziehen mit herein. Losgelassen rastet er ein oder alles dreht
  sich zurück.
  Bisher glitt erst der alte Inhalt hinaus und dann der neue herein.
- Meist liegt der Nachbar im schon geladenen Fenster von zwölf Wochen. Sonst wird er beim Ziehen gelesen; bis zur Antwort steht dort „wird geladen“, nie ein
  Status ohne gültigen Stand; fällt die Verbindung aus, wird auch er „Stand unbekannt“. Er ist nur ein Bild: Bedienbar ist der Zeitraum, sobald er wie bei den Pfeilen geladen ist.
- Eine neue Berührung schließt das Einrasten sofort ab: Schnell nacheinander gewischt geht kein Schritt verloren.
- „Bewegung reduzieren“ blendet weiter nur über.

## 1.14.0

Vorschau ohne „außerhalb“ und kürzere Auswahlleiste (Rückmeldung des Nutzers vom 25.12.2026). Nur Oberfläche; die Python-Module sind unverändert.

- Die Vorschau behandelt alle gewählten Tage gleich, egal ob ihre Woche gerade zu sehen ist. „Alle außerhalb“, der Vermerk „außerhalb der Ansicht“ und die
  Liste „Außerhalb · bei dieser Aktion unverändert“ entfallen.
- Gewählte Tage, die nicht zur Aktion passen, nennt ein Satz, etwa „5 weitere gewählte Tage sind schon bestellt und bleiben unverändert.“ Er zählt jetzt
  auch die Tage der gezeigten Wochen.
- In der Leiste steht statt „10 gewählt“ und dem Chip „3 außerhalb“ nur noch „✓ 10 (3)“. In Klammern stehen die gewählten Tage, die gerade nicht zu
  sehen sind; ohne solche Tage entfällt die Klammer. Tooltip und Vorleser sagen es ausgeschrieben. Die Zahlen je Kind und der Hauptknopf bleiben.
- `ausserhalbEintraege` heißt jetzt `anzahlAusserhalb` und liefert die Zahl. Entfallen: `auswahlHinweis`, `#auswahlliste`, `.chip-knopf`.

## 1.15.0

Fortschritt und Abbrechen auch bei geschlossenem Fenster (Entscheidung des Nutzers vom 25.12.2026). Am Bestellweg selbst ändert sich nichts.

- Neu in `steuerung.Bestellsteuerung`: `bestellungen()` liefert laufende Aufträge mit Fortschritt (`laufend`; eine kombinierte Aktion zählt als einer)
  und fertige, deren Ergebnis noch niemand gesehen hat (`fertig`, höchstens 20, nur bis zum Neustart des Dienstes). `laufende_tage()` nennt je Kind und
  Tag, ob ein Auftrag gerade bestellt oder abbestellt. `auftrag_laufend` nimmt dafür die Aktion entgegen.
- `laufende_paare()` enthält bei der kombinierten Aktion von Anfang an die Tage beider Teile.
- Die App liefert `GET bestellungen`, im Status das Feld `bestellungen` und in der Übersicht je Tag in Arbeit `auftrag` („bestellen“ oder „abbestellen“). Der
  `status` bleibt dort „unbekannt“, bis MensaMax die Buchung zeigt.
- Oberfläche (`laufend.js`): Die Leiste „Bestellung läuft“ zeigt über der Ansicht den Fortschritt mit „Abbrechen“, auch nach dem erneuten Öffnen und auf anderen
  Geräten. Automatische Bestellungen haben dort keinen Knopf. Danach erscheint der Hinweis „Eine Bestellung ist fertig.“ mit „Ansehen“.
- Tage in Arbeit heißen „Wird bestellt“ oder „Wird abbestellt“ statt „Stand unbekannt“ und lassen sich so lange nicht wählen.
- Geht die Antwort auf eine Bestellung verloren, fragt das Fenster weiter nach und zeigt „Bestellung läuft noch“, solange der Dienst arbeitet. „Ausgang
  unklar“ steht dort nur noch, wenn der Dienst nicht antwortet.
- Häkchen auf Tagen in Arbeit ruhen so lange. Hat der Auftrag dort nichts gesendet, sind die Tage danach wieder gewählt. Apps leeren die Auswahl mit
  `auswahlLeeren()`.
- Ein Häkchen gilt nur für die Aktion, die der Tag beim Ankreuzen anbot. Wird er woanders bestellt oder abbestellt, entfällt es, statt die Gegenaktion
  anzubieten.
- Scheitert „Abbrechen“ in der Leiste, bleibt der Grund dort stehen, bis man es erneut versucht oder der Auftrag endet.

## 1.16.0

Weitere Bestellungen einreihen (Entscheidung des Nutzers vom 25.12.2026).

- Neu `warteschlange.py`: Bestellungen von Hand laufen nacheinander in der Reihenfolge der Bestätigung, höchstens drei warten. Bisher lehnte der Dienst
  eine zweite Bestellung ab, solange die erste lief. Eine kombinierte Aktion belegt einen Platz. Auf eine sendende Automatik wird ebenfalls gewartet.
- Alle Prüfungen (Vorschau, Konto, Pause, Frist) laufen erst, wenn die Bestellung an der Reihe ist. Hat sich etwas geändert, wird nichts gesendet.
- Fehlt der vorigen Bestellung oder der Automatik, auf die gewartet wurde, eine Bestätigung von MensaMax, hält die Reihe an, bis jemand sie fortsetzt (`bestellung_fortsetzen`) oder abbricht.
- Wartende Bestellungen lassen sich einzeln abbrechen. Nach einem Neustart werden sie nie nachgeholt, sondern als „nicht gesendet“ gemeldet
  (`wartende_abschliessen`), bis eine Seite die Meldung gezeigt hat.
- `bestellungen()` nennt je Auftrag zusätzlich `wartet` und beim ersten wartenden `angehalten` (Grund). `eingereihte()` und `vorgemerkte_kosten()` liefern der
  App, was laufende und wartende Bestellungen je Kind noch verbrauchen (Feld `vorgemerkt_cent` der Übersicht).
- Neu für die App: Speicher mit `warteschlange_laden` und `warteschlange_setzen`, Weg `POST bestellen/fortsetzen`, einmal `wartende_abschliessen()` nach dem
  Start und `BELEGT`, falls `browser_belegen()` eine andere Ausnahme als `Belegt` meldet.
- Oberfläche: Die Leiste zeigt „Bestellung wartet“ mit „Abbrechen“ und bei angehaltener Reihe „Fortsetzen“. Das Bestellfenster sagt vor und nach dem
  Bestätigen, dass eingereiht wird. „danach ca.“ und die Warnung zum Guthaben ziehen laufende und wartende Bestellungen ab.
- Lädt eine fertige Bestellung weitere Wochen nach, kehrt kein Häkchen mehr auf einen Tag zurück, an dem noch eine andere Bestellung arbeitet.
- Gespeichert wird je Kind das Guthaben der zuletzt gelesenen Woche, bisher das der ersten. Nach einer Bestellung über mehrere Wochen fehlte sonst ein Teil
  der Abbuchungen.
- `bestellung_laeuft()` und `kind_bestellt_gerade()` zählen auch wartende kombinierte Aktionen. Neu `reihe_steht()`: Die App nennt damit „Fortsetzen“ statt
  „bitte warten“. Eine wartende Bestellung mit ungelesenen Tagen sperrt „Abrufen“ nicht mehr.
- Eine volle Reihe, die angehalten ist, nennt „fortsetzen oder abbrechen“ (`VOLL_ANGEHALTEN`), und das Bestellfenster verspricht kein Einreihen, wenn schon drei
  warten.
- `bestellungen()` nennt je Auftrag `kinder`, `von` und `bis`. Die Leiste zeigt sie („Ben · Di., 08.12.“), auch im zugänglichen Namen der Knöpfe.
- Eine Bestellung ohne bestätigten Tag aus der Auswahl wird sofort abgelehnt (400), statt sich einzureihen.

## 1.17.0

Zeitraum in Daumennähe (Entscheidung des Nutzers vom 26.12.2026).

- Wochenliste am Handy: Die Zeile mit dem Zeitraum (blättern, Zeitraum, Filter) steht nicht mehr oben, sondern bildet unten mit der Aktionsleiste eine
  schwebende Karte. Das Filterfeld öffnet nach oben, „Heute“ schwebt darüber. Am PC und in der Ansicht mit Detailtafel ändert sich nichts.
- `--leiste-oben` gilt weiter: Darunter beginnt die Liste nach dem Blättern. Blendet eine App die Aktionsleiste aus, rundet sie die Zeile unten selbst ab.
- Bei großer Schrift bleibt unter der Liste genau so viel Platz, wie die Karte braucht: Sie verdeckt weder angesprungene Tage noch die Legende.

## 1.18.0

Zeitraum und Auswahl als zwei Kästen (Entscheidung des Nutzers vom 26.12.2026).

- Wochenliste am Handy: Die Zeile mit dem Zeitraum und die Aktionsleiste schweben als zwei getrennte Kästen. Ganz unten steht der Zeitraum, knapp darüber
  (`--space-1`) die Aktionsleiste. Bisher bildeten beide eine Karte mit dem Zeitraum oben.
- Das Filterfeld öffnet über beiden Kästen, die Zahlen der Auswahl bleiben beim Filtern sichtbar. Aktionsmenü und Filterfeld bleiben auch im niedrigen
  Fenster unter einer festen Kopfzeile der App. Reicht der Platz über dem Knopf nicht für gut zwei Einträge, legt sich das Menü über die Kästen. Mit den Pfeiltasten bleibt
  der gewählte Eintrag dabei im Bild.
- Blendet eine App die Aktionsleiste aus, braucht die Zeile keine eigene Rundung mehr. Am PC und in der Ansicht mit Detailtafel ändert sich nichts.

## 1.19.0

Fortschritt beim Abruf und Ende einer alten Pause (Entscheidung und Meldung des Nutzers vom 27.12.2026).

- Während MensaMax gelesen wird, steht über der Ansicht „Abruf läuft“ mit „Kind 1 von 2, Woche 3 von 12“, Balken und „Abbrechen“, auch nach dem erneuten
  Öffnen und in anderen Fenstern. Bisher stand dort nur „MensaMax wird gelesen …“. Ein Abbruch liest die aktuelle Woche zu Ende, die übrigen behalten ihren Stand.
- Ohne Verbindung fragt die Oberfläche weiter nach, statt den laufenden Abruf als gescheitert zu melden.
- Neu für die App: `POST abruf/abbrechen` mit `nr`; `abruf` nennt während des Lesens `nr`, `fortschritt` und `abbruch` (README der Bestelloberfläche).
- Eine Pause wegen fehlender Knöpfe „Bestellen“ und „Stornieren“ blieb stehen, solange nur Wochen ohne änderbare Tage gelesen wurden (z. B. sonntags die
  laufende Woche), auch wenn sie noch vom Fehlalarm vor 1.7.1 stammte. Besteht so eine Pause, sieht jeder Abruf aller Kinder jetzt auch dann in den Nachbarwochen
  nach (`mensamax.lesen(aktionen_suchen=True)`). Zeigen sie die Knöpfe, endet die Pause. Sie bleibt, wenn bei einem Kind die Knöpfe überall fehlen, seine
  Seite dabei geändert aussieht oder keine seiner Wochen lesbar war (Abbruch, Verbindung, Anmeldung). Nur ein Kind ohne hinterlegtes Kennwort zählt nicht.

## 1.20.0

Tage schon während des Vorgangs aktualisieren (Entscheidung des Nutzers vom 27.12.2026).

- Abruf: Jede Woche wird gespeichert und angezeigt, sobald sie für ein Kind gelesen ist. Die übrigen Wochen behalten so lange ihren bisherigen Stand. Guthaben,
  Meldungen und die Warnung „Seite geändert“ kommen wie bisher am Ende. Eine Woche ohne die Knöpfe „Bestellen“ und „Stornieren“ wird erst am Ende bewertet
  und bis dahin nicht vorab gespeichert.
- Bestellen und Abbestellen: Nach jeder Woche, die MensaMax beim erneuten Lesen zeigt, stehen ihr Stand, der Ausgang ihrer Tage und das Guthaben sofort fest.
  Nur die übrigen Tage heißen noch „Wird bestellt“ oder „Wird abbestellt“. Bisher wechselten alle Tage eines Teils (bis 40 Essen) erst an dessen Ende.
  Eine bestellte Woche ohne lesbares Guthaben wartet auf das nächste Guthaben des Kindes oder das Ende, damit ihre Kosten nie fehlen oder doppelt zählen.
- Was bis zu einem Abbruch oder Ausfall des Browsers gelesen oder bestätigt ist, bleibt erhalten. Nach einem Ausfall beim Abruf endet keine Pause wegen
  „Seite geändert“.
- Neu für die App: `mensamax.lesen` und `mensamax.buchen` nehmen `nach_woche` an und rufen es nach jeder Woche auf. Eigene Leser und Simulatoren
  müssen den Parameter annehmen. `bestellungen` nennt je Auftrag `abgeschlossen` (Tage mit feststehendem Ausgang).

## 1.21.0

Stand von Abruf und Bestellung überall sichtbar (Wunsch des Nutzers vom 27.12.2026).

- Neu `laufkreis.js`: Kreis mit dem Fortschritt, solange MensaMax gelesen, bestellt oder abbestellt wird. Er steht so lange neben dem Abrufknopf; ist der nicht im Bild oder gibt es
  keinen, schwebt er unten rechts, in jedem Bereich der App. Antippen klappt die ausführliche Leiste mit „Abbrechen“ auf.
- Die Oberfläche fragt den Stand in jedem Bereich der App nach, solange etwas läuft (bisher nur in der Bestellansicht).
- Vertrag: neue Pflichtangaben `abrufknopf()` und `leistenUnten` in `einrichten()`.
- Python-Teil unverändert.

## 1.21.1

- Fortschrittskreis beim Scrollen: Er schwebt, sobald „Abbrechen“ der ausführlichen Leiste oben oder unten aus dem Bild ist. Bisher fehlte er, bis auch ihr letzter Rand verschwunden war (Fund aus dem Review von
  homebase PR #104).
- Tastaturfokus: Endet ein Vorgang, während der Fokus auf der aufgeklappten Karte, der ausführlichen Leiste oder dem Kreis steht, geht er auf ein sichtbares Bedienelement desselben Bereichs. „Abbrechen“ einer Bestellung behält ihn
  auch nach dem Drücken (zweiter Review von homebase PR #104).
- Abruf: Nach jeder gelesenen Woche fragt die Oberfläche auch außerhalb von Essen den Status der App ab, nach einem Fehler erneut. So kann homebase Übersicht, Tag und Woche schon währenddessen erneuern.
  Der Fortschritt wird dabei weiter abgefragt: Bleibt eine dieser Antworten aus, endet der Kreis trotzdem mit dem Abruf (Review von PR #72).
  Der Abgleich läuft bei Abruf und Bestellung immer nur einmal zugleich (`einzeln` in `grund.js`), damit gelesene Wochen auch bei langsamen Antworten schon währenddessen erscheinen.
- Antippen des Kreises klappt die Karte auch dann auf und zu, wenn die ausführliche Leiste im Bild ist. Escape schließt sie, ohne die
  Seite zu verschieben: Ist der Kreis weggescrollt, geht der Fokus auf die ausführliche Leiste (Reviews von homebase PR #104).
- Python-Teil unverändert.

## 1.21.2

- Der Fortschrittskreis schwebt immer unten rechts, der zweite Platz neben dem Abrufknopf (`#laufkreis-oben`) entfällt. Ist die ausführliche Leiste in Essen im Bild, fehlt der Kreis. Bisher blieb die oben
  aufgeklappte Karte beim Scrollen hängen und sprang dann nach unten (Rückmeldung des Nutzers vom 28.12.2026).
- Für die App: `abrufknopf()` sagt nur noch, wohin der Fokus nach einem Vorgang geht.
- Python-Teil unverändert.

## 1.22.0

Einheitliche Abstände und Knöpfe in allen Fenstern (Rückmeldung des Nutzers vom 27.12.2026).

- Jedes Fenster hat genau einen sichtbaren Knopf zum Schließen: „Abbrechen“ oder „Schließen“ unten, sonst das Kreuz oben rechts. Während des Sendens, wenn unten nur „Bestellung abbrechen“ steht, erscheint das
  Kreuz wieder. Escape, Tipp daneben und Wegziehen bleiben.
- Der Kopf ist so hoch wie der Titel (bisher machte ihn die Berührungsfläche des Kreuzes höher), über der Knopfreihe steht mehr Abstand als zwischen den Blöcken.
- Knopfreihe überall gleich: links „Abbrechen“ oder zurück, rechts die Hauptaktion. „Bestellung abbrechen“ steht beim Senden links und lässt sich erst nach einem Moment drücken: Ein Doppelklick auf „bestellen“
  bricht die Bestellung nicht ab (Review von homebase PR #105).
- In langen Fenstern bleibt die Knopfreihe unten stehen, damit „Schließen“ oder „Abbrechen“ immer zu sehen ist (Review von PR #73).
- Fehlermeldungen in Fenstern kommen über der festen Knopfreihe ins Bild, auch beim Foto (zweites Review von PR #73).
- Felder mit dem Tastaturfokus bleiben auch bei großer Schrift über der Knopfreihe: Das Fenster hält ihre gemessene Höhe frei (Codex-Review von homebase PR #105).
  Nimmt sie in einem niedrigen Fenster mehr als die Hälfte ein, läuft sie mit, und das Kreuz erscheint (Codex-Review von PR #73).
- Neu für die App: `schliessenKnopf()`, `fensterFuss()` und `fensterMeldung()` in `fenster.js`. Eigene Fenster kennzeichnen ihren Knopf zum Schließen mit `data-schliesst`.
- Python-Teil unverändert.

## 1.22.1

Kalender und Vorschau bei großer Schrift in niedrigen Fenstern (Codex-Review von homebase PR #105).

- Nimmt der Fuß von „Eigener Zeitraum“ (Stand und Knöpfe) mehr als die Hälfte des Fensters ein, läuft er mit. Bisher haftete er weiter und verdeckte bei 200 % Schrift und 300 px Höhe alle Tage.
- Ebenso in der Bestellvorschau: Bei zu wenig Höhe scrollt das ganze Fenster statt nur der Liste. In beiden erscheint dann das Kreuz.
- Python-Teil unverändert.

## 1.23.0

Meldungen überlagern nichts mehr, bis man sie wegklickt (Rückmeldung des Nutzers vom 27.12.2026).

- Neu `meldung.js`: Statt des Hinweises `#ergebnis-hinweis`, der bis „Ansehen“ stehen blieb, erscheint unten über den Leisten eine kurze Meldung mit dem Ergebnis („4 Essen bestellt, 1 nicht bestellt“). Sie
  verschwindet nach 6 Sekunden, bei Problemen nach 12, und wartet, solange jemand sie liest (Zeiger, Fokus), ein Fenster offen oder die App im Hintergrund ist. Escape schließt sie. Mehr als zwei fasst sie zusammen.
- Verschwinden heißt nicht gelesen: Jede Meldung bleibt in `meldungenOffen()`, bis ihr Ergebnis angesehen wurde, hier oder auf einem anderen Gerät. Nach dem Neuladen erscheint sie nicht noch einmal als kurze Meldung.
- Python-Teil: `bestellungen` nennt je fertigem Auftrag unter `teile` die Zahl der Essen je Aktion und Ausgang, ohne Namen. Klärt ein späterer Abruf einen
  unklaren Tag, ändern sich diese Zahlen und die Meldung dazu.
- Schon bestellte Tage zählen in der Meldung von Anfang an als „übersprungen“, nicht als „nicht bestellt“. Bei großer Schrift in niedrigen Fenstern bleibt die kurze Meldung ganz im Bild oder scrollt
  (Codex-Review von PR #75).
- Ändert sich das Ergebnis, während seine kurze Meldung zu sehen ist, wechselt nur ihr Text; der Fokus auf „Ansehen“ bleibt. Lädt „Ansehen“ das Ergebnis langsam und ist inzwischen ein anderes Fenster offen,
  ersetzt es dieses nicht, die Meldung kommt danach wieder (zweites Codex-Review von PR #75).
- Kommen mehrere Ergebnisse mit derselben Antwort, etwa beim Öffnen der App, zählt schon die erste kurze Meldung sie zusammen. „Ansehen“ bei einem anderen Auftrag hält die gezeigte Meldung nur an; nach
  dem Schließen des Fensters läuft ihre Zeit weiter (drittes Codex-Review von PR #75).
- Wer kurz nacheinander zwei Ergebnisse öffnet, sieht das zuletzt gewählte. Das andere bleibt ungelesen und wird danach wieder angekündigt (sechstes Codex-Review von PR #75).
- Vertrag: neue Pflichtangaben `meldungenGeaendert()` und `meldungenOeffnen()` in `einrichten()`; neu exportiert sind `meldungenOffen`, `meldungenLeeren` und `ergebnisMeldung`. `#ergebnis-hinweis` und seine Gestaltung in der App
  entfallen, `#banner` braucht die Bestelloberfläche nicht mehr.

## 1.23.1

Tests näher am echten MensaMax (Auftrag des Nutzers vom 27.12.2026, Seite am 29.12.2026 mit ihm gelesen). App-Code unverändert.

- Das Testportal (`tests/kern/test_testportal.py`) hat den Schalter `wie_mensamax`: Wochenseite mit Aufbau und Verhalten der echten Seite. Auch bestellte Gerichte tragen den Knopf „Bestellen“, ein Klick
  wirkt ohne Rückfrage, ein anderes Menü ersetzt das bisherige, vergangene Tage haben keinen Knopf und geschlossene Tage zeigen „Keine Ausgabe“ mit Grund.
- Neue Tests von der Anmeldung bis zum Nachlesen: Ferienwoche, einzelne Schließtage, vergangene Tage, wiederholtes Bestellen und Abbestellen, anderes bestelltes Menü, Fristende sowie abgerissene und langsame
  Antworten.

## 1.24.0

Über die App abbestellte Tage bestellt die Automatik nicht wieder (Entscheidung des Nutzers vom 30.12.2026).

- Neu `automatik.abbestellte(buchungen)`: Tage, deren letzte bestätigte Aktion je Kind eine Abbestellung ist. Eine gesendete Abbestellung mit nur in MensaMax klärbarem Ausgang zählt ebenfalls. Eine bestätigte
  Bestellung über die App hebt das auf.
- `automatik.vorschau_begrenzen` nimmt sie als `abbestellt` entgegen und lässt diese Tage mit dem Grund „in LunchLoop abbestellt“ bzw. „in homebase abbestellt“ aus. Ohne die Angabe bleibt alles wie bisher.
- Die Regel gilt nur für die Automatik. Von Hand sind die Tage wie jeder andere bestellbar. Direkt bei MensaMax Abbestelltes steht nicht im Aktionsprotokoll und wird nicht erkannt.
