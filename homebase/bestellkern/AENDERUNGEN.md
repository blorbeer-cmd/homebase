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
