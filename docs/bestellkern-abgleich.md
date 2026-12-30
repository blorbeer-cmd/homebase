# Abgleich des Bestellprozesses (Arbeitspaket 1) und Plan für die Pakete 2 bis 6

Stand 20.12.2026 · Grundlage: [Gemeinsamer Bestellprozess](gemeinsamer-bestellprozess.md)

Verglichen wurden die Hauptzweige [homebase 1a04807](https://github.com/blorbeer-cmd/homebase/tree/1a04807a7652f0ef2d266e8027fb470547269560)
und [LunchLoop eb74603](https://github.com/blorbeer-cmd/LunchLoop/tree/eb74603f4059c83e6568364907a1f0fa7b5b27ee). Diese Datei liegt
wortgleich in beiden Projekten. Sie hält fest, welche Unterschiede es gab, welche Arbeitspaket 1 behoben hat, welche bis zur
Umstellung bewusst bleiben und wie die Pakete 2 bis 6 umgesetzt werden. Alle Prüfungen liefen nur gegen Simulator und erfundene
Daten.

## 1. Vorgehen

1. Vergleichsskript `scripts/homebase_vergleich.py` (LunchLoop) gegen homebase `main` ausgeführt.
2. Jede Funktion der gemeinsamen Module beider Apps einzeln verglichen (Python-Syntaxbaum ohne Kommentare, Docstrings und
   App-Namen): `mensamax`, `buchen`, `automatik`, `mensamax_sim`, `seitencheck`, `bestandsvergleich`, `regeln`, `ansicht`,
   `abruf`, `speicher`.
3. Die Tests beider Apps nach Fällen verglichen, die nur in einer App geprüft werden (Klickablauf, Testportal, Auswertung,
   Seitencheck, Buchungsweg, Klärung).
4. Die Bestelloberfläche von LunchLoop (`lunchloop/static/app.js`) darauf geprüft, welche Entscheidungen dort statt auf dem Server
   fallen.

## 2. Meldungen des Vergleichsskripts

Das Skript meldete vier Dateien. Alle vier gehen auf denselben homebase-PR zurück:
[homebase #57](https://github.com/blorbeer-cmd/homebase/pull/57) (große Aufträge in Teilen zu 40 Essen). LunchLoop hatte diese
Änderung bereits mit [LunchLoop #35](https://github.com/blorbeer-cmd/LunchLoop/pull/35) erhalten, nur der Vermerk war alt.

| Gemeldete Datei | Ursache in homebase | Bewertung | Ergebnis |
|---|---|---|---|
| `lunchloop/buchen.py` | `BLOCKGROESSE`, `fortschritt`, Teilaufträge in `ausfuehren`/`_block` | schon enthalten; einzige Abweichung: homebase erlaubt `fortschritt` ohne Speicher (nur homebase-Testbetrieb) | Vermerk auf 1a04807 |
| `tests/test_buchen.py` | neue Tests für Teilaufträge (Server-API) | zwei Fälle fehlten in LunchLoop: Fehler beim 41. Essen, großer Auftrag wiederholt | Tests ergänzt, Vermerk auf 1a04807 |
| `tests/hilfen.py`, `tests/test_klickablauf.py` | dieselbe Testdatei, Änderungen nur außerhalb der übernommenen Teile | nichts zu übernehmen | Vermerk auf 1a04807 |

Nach dem Abgleich meldet das Skript keine Abweichung mehr.

## 3. Unterschiede, die das Vergleichsskript nicht erkennt

Das Skript meldet nur, ob sich eine Datei **in homebase** seit dem letzten Abgleich geändert hat. Es sieht weder, was LunchLoop
selbst weiterentwickelt hat, noch Dateien ohne Vermerk, noch Logik außerhalb der übernommenen Dateien.

### 3.1 Aus homebase in LunchLoop übernommen (in diesem Paket behoben)

| Bereich | Unterschied | Übernahme |
|---|---|---|
| MensaMax-Anbindung | Die Diagnose nach einem Klick ohne erkennbare Wirkung (homebase PR #53: aufgerufene Klickskripte, Anfragen der Seite mit Seitenname und Status, Skriptfehler) fehlte in LunchLoop. | `mensamax.py` jetzt bis auf Menüwahl und Wortwahl gleich; zwei Browsertests aus homebase |
| Speicherung | homebase löscht gelesene Stände, Protokoll, Hinweise und abgeschlossene Aufträge nach einem Jahr. LunchLoop behielt alles unbegrenzt. | `Speicher.aufraeumen`, höchstens einmal je Stunde beim Klären; offene Aufträge bleiben immer |
| Buchungsweg | homebase lässt die MensaMax-Zuordnung eines Kindes nicht ändern, solange ein Auftrag für dieses Kind läuft. LunchLoop erlaubte es; der laufende Auftrag brach dann die übrigen Tage mit „Konto geändert“ ab. | `Dienst.kind_speichern` antwortet mit 409, solange das Kind bestellt wird; gilt auch für das Standardmenü, weil es in LunchLoop zur Quelle gehört. Vor dem Klick zählen nur Adresse und Menü des betroffenen Kindes; Adresse und Standardmenü der Einstellungen sind während jeder laufenden Bestellung gesperrt (Review LunchLoop #37, nur LunchLoop: homebase hat keine Menüwahl) |
| Klärung offener Aufträge | Zwei Schutzregeln waren in LunchLoop nicht durch Tests gesichert: laufende Aufträge erst nach den offenen Zeilen lesen; Zeile und Ergebnis gemeinsam speichern. | Regressionstests ergänzt |
| Vergleichsskript | `seitencheck.py` und `bestandsvergleich.py` sind in LunchLoop entstanden und wurden von homebase übernommen. Sie hatten keinen Vermerk, Änderungen in homebase blieben unbemerkt. | neuer Vermerk „Gegenstück“, das Skript vergleicht ihn wie „Herkunft“ |

### 3.1a Korrekturen aus dem Review, in beiden Apps gleich (LunchLoop #37, homebase #60)

| Bereich | Schwäche in beiden Apps | Korrektur |
|---|---|---|
| Klick-Diagnose | Skript- und Konsolenfehler der Seite gingen als bereinigter freier Text in den Grund und damit in Protokoll und Auftragsergebnis; der Text kann Namen oder Beträge der Portalseite enthalten (P1). | nur eine Fehlerart aus fester Liste wie `TypeError` oder `ReferenceError`, sonst „Fehler ohne bekannte Art“; kein Wort aus dem Text der Seite (`_fehlerart`) |
| Löschfrist | Abgeschlossene Zeilen eines Auftrags wurden einzeln gelöscht, auch wenn eine andere Zeile noch offen war; `klaeren` verlor dann bestätigte Tage im Ergebnis (P2). | Zeilen und Ergebnis eines Auftrags werden nur gemeinsam gelöscht, wenn keine Zeile mehr offen ist und seine letzte Änderung (auch eine späte Klärung) älter als ein Jahr ist |
| Klick-Diagnose | Eine gesendete Anfrage ohne Antwort bis zum Ende der Beobachtung erschien als „keine Anfrage“ (P2). | jede Anfrage zählt ab dem Senden („ohne Antwort“), Antwort oder Fehler ersetzen den Eintrag |

### 3.2 LunchLoop ist weiter (homebase übernimmt es mit dem gemeinsamen Kern in Paket 3)

Diese Unterschiede bleiben bis zur Umstellung bewusst bestehen. Beide Fassungen sind sicher: Wo homebase strenger ist, zeigt es
„Stand unbekannt“ statt eines Erfolgs.

| Bereich | homebase heute | LunchLoop (Ziel) |
|---|---|---|
| Anderes bestelltes Menü | „Stand unbekannt“ | zählt als bestellt, wenn genau ein bekanntes Mittagsmenü eindeutig ausgewählt ist |
| Lesen | – | `angebote` und `bestellt_menue` je Tag; jede Menüzelle trägt ihren eindeutig gelesenen Stand |
| Woche ohne Ausgabe | Standardzeile fehlt: Seitenfehler | sichtbare Standardzeile mit „Keine Ausgabe“ an jedem Tag bleibt lesbar, wenn andere Menüs angeboten werden (`seitencheck.wochenseite(standardzeile_ohne_ausgabe)`) |
| Klick | prüft den Stand des Standardmenüs | klickt nie, wenn irgendeine Menüzelle des Tages unbekannt markiert ist; storniert nur das bestellte Menü |
| Nachlesen | vergleicht nur den Status | vergleicht Status und bestelltes Menü; ein anderes Menü als gesendet ist nie bestätigt |
| Klärung (`buchen.klaeren`) | ohne Menü; Einträge vergangener Wochen bleiben offen | prüft das gesendete Menü; schließt Einträge vergangener Wochen ohne Nachweis als „nicht gebucht“ |
| Speicher | ohne Menüspalten | `abruf_essen.menues`, `buchungen.menue` (beim Start nachgerüstet) |
| Anbieter | Adresse und Menü fest im Code | Adresse und Menü als Einstellung; ein Wechsel entwertet den gelesenen Stand |
| Zeitraum | höchstens 92 Tage je Vorschau | 1 bis 12 Wochen oder eigener Zeitraum bis 12 Wochen |
| Vorschau | ohne Guthabenwarnung | Guthabenwarnung je Kind mit Abrufstand |
| Kombinierte Aktion, ungelesene Tage | gibt es nicht | vorhanden, aber im Browser gesteuert (siehe 4.1) |

### 3.3 Dauerhaft app-spezifisch

| homebase | LunchLoop |
|---|---|
| Keine Menüwahl: bestellt wird immer das Standardmenü „Tagesessen Kita“ (Entscheidung des Nutzers vom 20.12.2026); der Kern bekommt es fest als Standardmenü jedes Kindes, ohne Menü je Tag | Standardmenü je Kind, abweichendes Menü je Tag (`menue_von`, `menues`, `menue_je_tag`) |
| Essensstatus mit Familienplan (`regeln.essensstatus`: „Abholung klären“, „kein Essen geplant“), Ausnahmen, Kalender | Wochentage je Kind statt Familienplan |
| Schalter `HOMEBASE_BUCHEN`, Beispielbetrieb mit Simulator, Rollen, Küchentablet, Server-Zugänge, Zeitplan | Windows-Anmeldespeicher, Aufgabenplanung, Installer, Update-Hinweis, Benachrichtigung |
| Speicher mit Familie und Kalendertabellen (Löschfrist auch für Kalender), Sperrreihenfolge beim Speichern des Profils | eigenes kleineres Schema |
| Texte „homebase“, „Betreuung“; Markierungen `data-homebase-*` | Texte „LunchLoop“, „Kita“; Markierungen `data-lunchloop-*` |

Texte und Markierungen werden in Paket 2 zu Parametern des Kerns, damit der Code gleich bleibt.

## 4. Kritische Prüfung des Zielkonzepts

Das Konzept bleibt technisch sinnvoll. Die Prüfung des Codes ergibt fünf Präzisierungen. Keine widerspricht dem Konzept.

1. **Ungelesene Tage und kombinierte Aktion laufen in LunchLoop im Browser.** `lesenDannBestellen` und `vorschauBeides` in
   `lunchloop/static/app.js` lesen, holen eine neue Vorschau und senden nacheinander. Das Konzept verlangt, dass der Server liest
   und entscheidet. Für homebase ist das Pflicht (Rechte prüft der Server, Küchentablet, Fernzugang). Paket 2 verlagert den Ablauf
   deshalb in den Kern (`ablauf.py`). Die Oberfläche löst nur noch aus.
2. **Der Kern hängt an App-Modulen.** `mensamax.py` importiert `einstellungen` (Menü, Adresse), `geheim.GeheimFehler` und `konto`;
   `buchen.py` und `automatik.py` greifen auf den Speicher der App zu. Paket 2 legt dafür Schnittstellen fest (siehe 5.2).
3. **Gemeinsame Bestelllogik steckt in `lunchloop/dienst.py`.** Vorschau-Prüfung, Grenze von 200 Kind-Tagen, Guthabenwarnung und
   Auftragsstand sind dort mit Windows-Dienst, Einstellungen und Server vermischt. Sie gehören in den Kern.
4. **Einbindung als geprüfte Kopie statt Paketinstallation.** homebase nutzt nur die Standardbibliothek und baut sein Image offline.
   Eine Installation per pip aus GitHub würde beides ändern. Besser: homebase übernimmt den Kernordner byte-gleich aus einem
   freigegebenen LunchLoop-Stand und prüft die Gleichheit automatisch (5.3). Das ist keine Verdopplung im Sinne doppelter Pflege:
   Geändert wird nur in LunchLoop.
5. **Das Vergleichsskript dreht seine Richtung.** Nach Paket 3 ist LunchLoop die Quelle. `homebase_vergleich.py` wird dann durch
   die Gleichheitsprüfung in homebase ersetzt; die Herkunftsvermerke der Kerndateien entfallen.

Weitere Beobachtung: Die Übernahme der LunchLoop-Regel „anderes Menü zählt als bestellt“ ändert, was Eltern in homebase sehen
(heute „Stand unbekannt“). Das ist im Konzept so entschieden und wird in den Release-Notizen von homebase genannt.

## 5. Technischer Plan für die Pakete 2 bis 6

### 5.1 Gemeinsamer Kern (Paket 2, in LunchLoop)

Neuer Ordner `lunchloop/bestellkern/` (Python-Paket, nur Standardbibliothek; Playwright wird wie heute erst beim Lesen geladen).
Er importiert nichts aus `lunchloop/` außerhalb des Ordners. Ein Test prüft das.

| Datei im Kern | Inhalt (heute) |
|---|---|
| `mensamax.py` | `Portal`, `lesen`, `buchen`, `tag_auswerten`, `woche_auswerten`, `dialog_passt`, Fristmeldung, Diagnose (aus `lunchloop/mensamax.py`) |
| `seitencheck.py`, `bestandsvergleich.py` | unverändert |
| `buchungen.py` | Aktionsprotokoll: `planen`, `ausfuehren`, `_block`, `klaeren`, `fortschritt`, `offene_wochen`, `ergebnis_erneuern` (aus `lunchloop/buchen.py`) |
| `automatik.py` | Regeln der Wochenbestellung (unverändert); der Lauf selbst bleibt in der App |
| `vorschau.py` | `bestell_vorschau`, `_abbestell_vorschau`, `bestell_auswahl`, `bestell_ergebnis_start`, Fristtexte (aus `ansicht.py`), mit Haken `tag_einordnen` für Familienplan bzw. Wochentage |
| `ablauf.py` (neu) | Prüfung der Bestätigung, Grenze 200 Kind-Tage, Teile zu 40, ungelesene Tage lesen und neu berechnen, kombinierte Aktion (erst abbestellen, nur bei voller Bestätigung bestellen), Guthabenschätzung (aus `dienst.py` und `app.js`) |
| `regeln.py` | Zeitzone, Status, Frist, `essen_eintrag`, `ist_veraltet`, `MAX_PREIS_CENT` |
| `konto.py`, `sim.py` | `MensaMaxKonto`, Simulator |
| `schnittstellen.py` | Verträge für Speicher, Anmeldespeicher und App-Angaben |
| `VERSION` | Versionsnummer und Änderungshinweis |

App-spezifisch bleiben in LunchLoop `dienst.py`, `server.py`, `speicher.py`, `einstellungen.py`, `geheim.py`, `abruf.py`
(Steuerung), Windows-Teile und `static/` (bis Paket 4). Die bisherigen Module werden zu dünnen Weiterleitungen, damit Importe und
Tests ohne Funktionsverlust weiterlaufen.

### 5.2 Schnittstellen

- **App-Angaben** (`App`): Name in Texten („LunchLoop“/„homebase“), Präfix der Markierungen (`data-lunchloop-…`), Text bei fehlendem
  Kennwort, Wort für die Einrichtung („Kita“/„Betreuung“).
- **Anbieter**: Anmeldeadresse und Standardmenü je Kind (heute `speicher.anbieter_parameter`). homebase liefert fest Mensahaus und
  „Tagesessen Kita“ und bietet keine Menüwahl an (Entscheidung des Nutzers vom 20.12.2026). Der Kern muss deshalb ohne Menü je Tag
  vollständig funktionieren: Ohne Angabe gilt das Standardmenü; ein abweichendes Menü je Tag lehnt homebase auf dem Server ab.
- **Speicher** (Protokoll-Klasse): die Methoden, die Kern und Tests heute nutzen, u. a. `eine_transaktion`, `buchung_planen`,
  `buchung_senden`, `buchung_setzen`, `buchungen`, `bestellanfrage_*`, `anfrage_*`, `mensamax_kennzeichen`, `daten`,
  `essen_speichern`, `seitencheck_*`, `frist_gemeldet`, `aufraeumen`. Beide Apps behalten ihre eigene Datenbank.
- **Anmeldespeicher**: `lesen(name)`, Fehlerklasse aus dem Kern.
- **Plan-Haken**: `tag_einordnen(kind, datum) -> (bestellbar, grund)`. LunchLoop: Wochentage; homebase: Familienplan und
  Ausnahmen. Hinweise wie „Abholung klären“ bleiben in homebase.

### 5.3 Einbindung, Versionen, Tests und Updates

- **Version**: Der Kern trägt eine Versionsnummer (`VERSION`). Jede Änderung im Kern erhöht sie und nennt die Änderung.
  Freigegeben wird ein Stand durch einen Git-Tag `kern-vX.Y.Z` in LunchLoop.
- **Gemeinsame Tests**: `tests/kern/` in LunchLoop (Simulator, erfundene Seiten, zwei Kinder). Dazu Vertragstests für den
  Speicher, die jede App gegen ihre eigene Speicherklasse ausführt.
- **homebase**: Kopie des Kernordners unter `homebase/bestellkern/` samt `tests/kern/` und `LICENSE`-Hinweis (MIT). Ein Skript
  `scripts/kern_abgleich.py` übernimmt einen freigegebenen Tag (`--uebernehmen kern-vX.Y.Z`) und prüft in jeder QA, dass die Dateien
  byte-gleich zum eingetragenen Stand sind. Ein wöchentlicher Lauf meldet neuere Tags, ohne zu aktualisieren. Keine Downloads zur
  Laufzeit, keine neue Abhängigkeit.
- **Update**: Änderung in LunchLoop per PR → QA beider Apps → Tag → PR in homebase mit `kern_abgleich.py --uebernehmen`, eigener QA
  und Review → Merge durch den Nutzer. homebase geht nach dem Merge automatisch in Betrieb (ADR 0006); daher nie ohne grüne
  Browsertests.

### 5.4 Daten und offene Buchungen

- homebase ergänzt beim Start `abruf_essen.menues` und `buchungen.menue` (wie LunchLoop, `ALTER TABLE` ohne Datenverlust).
- Offene Einträge ohne Menü gelten als Standardmenü (schon heute so im Kern: `buchung.get("menue") or standard`).
- Gespeicherte Abrufe ohne `menues` liefern leere `angebote`; Abbestellungen mit gespeichertem Menü bleiben dann offen, bis ein
  neuer Abruf sie belegt. Nie wird aus einem alten Stand ein Erfolg.
- Anfragekennungen, Aktionsprotokoll und Automatik-Kennungen (`auto-JJJJ-MM-TT`) behalten Form und Bedeutung.

### 5.5 Rückweg

- Vor jedem Wechsel: Buchen anhalten (`HOMEBASE_BUCHEN` aus, Automatik aus), offene Aufträge klären lassen, dann wechseln.
- Erste Umstellung (Paket 3): Für den bisherigen homebase-Code gibt es keinen älteren Kerntag, und er verträgt die neuen Spalten
  nicht ohne Weiteres: `speicher.essen_speichern` schreibt `abruf_essen` ohne Spaltenliste (acht Werte), nach
  `ALTER TABLE abruf_essen ADD COLUMN menues TEXT` scheitert jeder neue Abruf („9 columns but 8 values“). Deshalb geht Paket 3 ein
  kleiner homebase-PR voraus (**Rückfallstand**): Alle Schreibzugriffe auf `abruf_essen` und `buchungen` nennen ihre Spalten
  ausdrücklich, sonst ändert sich nichts. Dieser Stand ist gemergt und als Image (`:main-JJJJMMTT-<commit>`) veröffentlicht, bevor
  Paket 3 beginnt; er ist der Rückweg der ersten Umstellung.
- Spätere Kernversionen: Die vorherige Kernversion bleibt als Tag verfügbar. Der Rückweg in homebase ist ein PR mit
  `kern_abgleich.py --uebernehmen <alter Tag> --quelle <LunchLoop-Checkout>`.
- Rückwegtest (Paket 3, danach bei jeder Schemaänderung): Datenbank mit dem neuen Stand migrieren, dann mit dem Rückfallstand bzw.
  der vorherigen Kernversion einen neuen Simulatorabruf speichern und wieder lesen, offene Aufträge klären. Geprüft wird, dass die
  Datenbank lesbar bleibt, der Abruf gespeichert wird und keine Buchung wiederholt wird.
- Oberfläche (Paket 5): Schalter `HOMEBASE_ESSEN_NEU`, standardmäßig aus. Die alte Ansicht bleibt bis Paket 6 erreichbar.

### 5.6 Pakete, Abhängigkeiten und Risiken

| Paket | Inhalt | Hängt ab von | Hauptrisiko und Gegenmaßnahme |
|---|---|---|---|
| 2 · Kern bündeln (LunchLoop) | Ordner `bestellkern/`, Schnittstellen 5.2, `ablauf.py` mit serverseitigem Lesen vor dem Bestellen und kombinierter Aktion, Oberfläche ruft nur noch den Server, gemeinsame Tests, Import-Prüfung | Paket 1 | Verhaltensänderung beim Verschieben: alle bestehenden Tests bleiben unverändert grün, neue Tests für `ablauf.py` (40/41 Essen, 200/201 Kind-Tage, Preisänderung nach dem Lesen, Abbruch, Teilerfolg, kombiniert) |
| 3 · homebase umstellen | Kern übernehmen (5.3), Module aus 3.2 ersetzen, Familienplan als Plan-Haken, Schema ergänzen, `FAMILIENALLTAG-REGELN.md`, `DEVELOPMENT_GUIDELINES.md` Abschnitt 3 und `docs/mensamax-buchen.md` anpassen, Release-Notiz „anderes Menü zählt als bestellt“; keine Menüwahl, Server lehnt ein Menü je Tag ab | Paket 2 (Tag `kern-v1.0.0`) und Rückfallstand (5.5) | Läuft nach dem Merge sofort auf dem Server: vorher Buchen aus, Probelauf im Beispielbetrieb, Rückweg 5.5 erproben |
| 4 · Oberfläche herauslösen (LunchLoop) | Tafel, Auswahl, Vorschau, Ergebnis, Zwölf-Wochen-Übersicht aus `app.js` in `static/bestellung/` mit eigenem Zustand; Farben und Schrift über CSS-Variablen der App; Planhinweise als Zusatzfeld; Menüwahl als abschaltbarer Teil (homebase ohne Menüwahl) | Paket 2 | Bedienung von LunchLoop ändert sich unbemerkt: bestehende Browsertests unverändert grün, Screenshots Handy und PC |
| 5 · homebase anbinden | neue Essen-Ansicht hinter `HOMEBASE_ESSEN_NEU` ohne Menüwahl (Menükürzel und „anderes Menü“ werden nur angezeigt), Rücksprung zu Heute/Tag/Woche, Rollen (Küchentablet ohne private Gründe), Vergleich alt/neu mit gleichen Daten | Pakete 3 und 4 | Rechte: Server liefert nur freigegebene Felder; Tests je Rolle |
| 6 · Freigeben, Doppeltes entfernen | Probelauf beider Apps am Simulator, externe Änderungen im Bestandsvergleich, Rückweg erproben, alte Ansicht und alte Module entfernen, `homebase_vergleich.py` und Herkunftsvermerke entfernen | Paket 5 und Erprobung durch den Nutzer | Zu frühes Entfernen: erst nach Freigabe des Nutzers |

Pakete 3 und 4 können nach Paket 2 parallel laufen. Gemeinsam für alle Pakete: nur Simulator und erfundene Daten, eine buchende
Installation je MensaMax-Konto, Abnahmefälle aus dem Konzept (Abschnitt „Sechs Arbeitspakete“).

### 5.7 Stand nach Paket 2 (LunchLoop PR #38)

Paket 2 ist in LunchLoop umgesetzt, in zwei Schritten in einem PR: erst der Kernordner ohne Änderung im Verhalten, danach der
Bestellablauf im Dienst. homebase bleibt bis Paket 3 unverändert. Abweichungen vom Plan in 5.1 und 5.2, jeweils mit Grund:

| Plan | Umsetzung | Grund |
|---|---|---|
| `abruf.py` bleibt app-spezifisch | `abruf.py` liegt im Kern | `buchungen.py` braucht `mensamax_speichern`, und `abruf.py` hängt von nichts aus der App ab. Die Steuerung (Zeitplan, Abrufstatus) bleibt in `dienst.py`. |
| Präfix der Markierungen als App-Angabe | feste neutrale Markierungen `data-bestellkern-…` | Die Markierungen sieht nur die geöffnete MensaMax-Seite; ein gemeinsamer Name hält den Kern byte-gleich und spart eine Angabe. |
| Plan-Haken `tag_einordnen(kind, datum) -> (bestellbar, grund)` | `bestell_vorschau(einordnen=…)` mit `einordnen(kind, datum) -> Grund oder None` | gleiche Wirkung, eine Angabe weniger; ohne Haken gelten die Wochentage des Kindes |
| Guthabenschätzung in `ablauf.py` | bleibt in `static/app.js` | Sie ist reine Anzeige vor der Bestätigung und gehört zur Oberfläche; sie zieht in Paket 4 mit nach `static/bestellung/`. |
| Ungelesene Tage und kombinierte Aktion in `ablauf.py` | Regeln in `ablauf.py` (`lesen_eingabe`, `lesen_wochen`, `beides_weiter`) und seit Kern 1.1.0 `vorschau.durchgang_vorschau`, Steuerung mit Sperren und Auftragskennungen in `Dienst` | Die Steuerung braucht Browser-Sperre, Schreibsperre und laufende Aufträge der App. In Paket 3 wird sie zusammen mit dem Server von homebase als gemeinsame Klasse in den Kern gezogen, damit sie nicht doppelt entsteht. |
| alte Module als dünne Weiterleitungen | `lunchloop/<modul>.py` ersetzt sich durch das Kernmodul (`sys.modules`) | Alte Importe und Test-Patches treffen dasselbe Modul; entfällt in Paket 6. |
| App-Angaben mit Name, Einrichtung, Kennworttext | zusätzlich Text „neu installieren“ und Weg „Trotzdem abbestellen“ | Beide Texte standen fest im Kern und nennen die App. |

Neue Server-Wege in LunchLoop: `POST /api/bestellen` mit `lesen` (ungelesene Tage in einem Durchgang, siehe unten),
`POST /api/bestellen/beides` (Kennungen `<Kennung>-ab` und `<Kennung>-be`),
`POST /api/bestellen/abbrechen`.

Abbrechen eines laufenden Auftrags (Entscheidung des Nutzers vom 20.12.2026): Schließen des Fensters oder der App bricht nichts ab;
der Auftrag läuft zu Ende, und das Ergebnis erscheint als Hinweis. Abbrechen geht nur ausdrücklich mit „Bestellung abbrechen“ (`POST
/api/bestellen/abbrechen`, auch für beide Teile der kombinierten Aktion). Vor dem ersten Klick wird dann nichts gesendet. Beim Senden
bleiben schon gesendete Tage bestehen; jeder weitere Tag bekommt vor seinem Klick den Grund `ablauf.ABGEBROCHEN_GRUND` und wird nicht
gesendet, der Bestellteil der kombinierten Aktion entfällt. Das Ergebnis ist der Bericht. Ein noch nicht eingetroffener Auftrag und
ein noch nicht gestarteter Teil der kombinierten Aktion werden vor der Bestätigung des Abbruchs dauerhaft verworfen und senden nie,
auch nicht bei einer Wiederholung nach einer Unterbrechung. Schon gesendete Tage mit unklarem Ausgang bleiben „unklar“. homebase
übernimmt den Abbruch in Paket 3.

Die kombinierte Aktion prüft beide Teile vollständig (zusammen höchstens 200 Kind-Tage), bevor sie abbestellt; lehnt der Dienst sie
ab, sind beide Kennungen gesperrt. Parallele Kopien derselben kombinierten Aktion führen nie gleichzeitig aus; die spätere hört
„läuft“ und liest nach. Allgemein gilt: Jede Ablehnung eines Auftrags ohne Versand ist endgültig. Die Kennung wird verworfen, und
eine verspätete Kopie sendet nie ohne neue Bestätigung (homebase übernimmt das in Paket 3). Einen Ausgang ohne Eintrag unter
„Meldungen“ (nichts gesendet) hält der Dienst vor (`GET /api/status`, Feld `abschluesse`; `POST /api/abschluesse/quittieren`), bis
die Oberfläche ihn gezeigt hat, auch nach dem Schließen des App-Fensters.

Ungelesene Tage in einem Durchgang (Kern 1.1.0, Entscheidung des Nutzers vom 21.12.2026: „Bestelle alles, was geht.
Preisabweichungen etc. sind akzeptabel, weise nur danach darauf hin.“): Bisher las der Dienst erst alle betroffenen Wochen und sendete
nur, wenn die neue Vorschau zur Bestätigung passte (`nach_dem_lesen`, sonst neue Bestätigung). Jetzt plant `vorschau.durchgang_vorschau`
nur nach Regeln ohne MensaMax-Stand (Tag vorbei, Wochentag bzw. Plan-Haken, Bestellfrist, offene Aktion), und
`buchungen.ausfuehren(durchgang=True)` liest je Woche, klickt gleich und liest nach (`Portal.buchen_woche(preis_offen=True)`): Jeder Preis
vor dem Klick gilt, ein abweichender oder unbekannter steht als Hinweis am bestätigten Tag (`buchungen.preis_hinweis`), der Preis der
Buchung ist der gelesene. Preis und Hinweis werden mit „gesendet“ vor dem Klick gespeichert (`speicher.buchung_senden(preis_cent=…,
preis_hinweis=…)`, neue Spalte `preis_hinweis`), damit sie auch nach einem Ausfall des Browsers bei der späteren Klärung gelten; homebase
braucht dieselbe Spalte in Paket 3. Schon bestellte Tage stehen unter „übersprungen“. Ein nicht gesendeter Tag hält spätere Teile zu 40 Essen nicht auf;
ein gesendeter, aber nicht bestätigter Tag stoppt sie wie bisher, eine geänderte Seite stoppt sie dauerhaft. Alle anderen Sperren vor dem Klick bleiben. homebase übernimmt den
Durchgang mit dem Kern in Paket 3 (homebase bestellt auch dann nur „Tagesessen Kita“).

### 5.8 Stand nach Paket 3 (homebase übernimmt den Kern, Kern 1.2.0)

homebase führt den Kern als byte-gleiche Kopie (`homebase/bestellkern/`, `tests/kern/` ohne `tests/kern/app.py`). `scripts/kern_abgleich.py`
prüft in jeder QA die Prüfsummen gegen `scripts/kern_stand.json` (übernommener LunchLoop-Stand); `--uebernehmen <Tag oder Commit> --quelle
<LunchLoop-Checkout>` übernimmt einen neuen Stand, `--neuere --quelle <LunchLoop-Checkout>` meldet neuere Tags. Abweichungen vom Plan in 5.1 bis 5.5, jeweils mit Grund:

| Plan | Umsetzung | Grund |
|---|---|---|
| Steuerung bleibt app-spezifisch (5.7) | `steuerung.Bestellsteuerung` im Kern; LunchLoop-`Dienst` und homebase-`Zustand` erben davon | Sperren, laufende Aufträge, Abbruch und die Regel „jede Ablehnung ohne Versand ist endgültig“ entstehen so nur einmal. Die App nennt `bestell_kinder()`, `bestell_einordnen()`, `vor_klick_plan()`, `MENUEWAHL` und optional `browser_belegen()`. |
| Menüwahl als abschaltbarer Teil der Oberfläche (Paket 4) | zusätzlich `MENUEWAHL = False` im Server von homebase | Rechte prüft der Server: Ein Menü je Tag wird abgelehnt, auch wenn eine Oberfläche es schickt. |
| Plan-Haken liefert Grund oder nichts | auch `("pruefen", Text)` | Fehlender Wochenrhythmus und geänderte Betreuungszeit sind in homebase „prüfen“, nicht „ohne Essen“. Ein gelesener Stand (bestellt, unbekannt, geschlossen) geht vor. |
| Freigabe nur über Tag `kern-vX.Y.Z` | erste Übernahme vom LunchLoop-Commit des Paket-3-PR, danach auf den Tag umgestellt | Beim Bau gab es noch keinen Tag. Nach dem Merge in LunchLoop wurde `kern-v1.2.0` auf den Merge von PR #40 (`e7e6978`) gesetzt und homebase mit `--uebernehmen kern-v1.2.0 --quelle <LunchLoop-Checkout>` umgestellt (homebase PR #65, gleiche Dateien). |
| Lizenzhinweis in homebase | `LICENSE` im Kernordner | Die byte-gleiche Kopie nimmt ihn so ohne eigene Datei mit. |
| Wöchentlicher Lauf meldet neuere Tags | Ablauf „Neuere Kernversion“ in homebase (`.github/workflows/kern-neuere.yml`, montags und auf Knopfdruck, ab dem Merge von homebase PR #65) mit `kern_abgleich.py --neuere --quelle <LunchLoop-Checkout>`. Ein Fund ist rot mit der Warnung „Neuere Kernversion“ und der Meldung „Neuere Kern-Stände in LunchLoop“ (Exitcode 3); rot mit „Prüfung ausgefallen“ oder „FEHLER: …“ (Exitcode 1) heißt nur, dass der Vergleich nicht lief | Eigener kleiner PR nach Paket 3. Der Ablauf liest nur das öffentliche Repo LunchLoop und ändert nichts. |

In homebase ändert sich für die Familie: Ein anderes Menü der Einrichtung zählt als „bestellt“ (Release-Notiz). Ein nicht gesendeter Tag
ohne lesbaren Stand heißt „Stand unbekannt“ statt „nicht gebucht“. Eine belegte Browser-Sperre verwirft die Kennung (seit Kern 1.16.0 nur, wenn die Bestellung nicht schon in der Reihe gewartet hat, Abschnitt 5.15); ein neuer Versuch
braucht eine neue Kennung (die Oberfläche erzeugt sie mit jeder neuen Vorschau). Neue Server-Wege `POST /api/essen/bestellen` mit `lesen`,
`POST /api/essen/beides` und `POST /api/essen/abbrechen` nutzt die Oberfläche erst ab Paket 5. Abschlüsse ohne Meldung
(`abschluesse`) bleiben LunchLoop vorbehalten; homebase zeigt Ergebnisse wie bisher über die Auftragskennung. Rückweg der ersten
Umstellung ist der Rückfallstand aus homebase PR #63 (5.5); sein Test speichert einen Abruf auf einer Datenbank mit den neuen Spalten.

### 5.9 Stand nach Paket 4 (Bestelloberfläche in LunchLoop herausgelöst, Kern 1.3.0)

Tafel, Auswahl, Vorschau, Ergebnis und Zwölf-Wochen-Übersicht liegen in LunchLoop unter `lunchloop/static/bestellung/` als JavaScript-Module
ohne Framework, mit eigenem Zustand und eigener Gestaltung (`bestellung.css`). `app.js` enthält nur noch den Rahmen von LunchLoop: Status, Navigation,
Einstellungen, Automatik und Meldungen. Die Bedienung von LunchLoop bleibt gleich: Die vorhandenen Browsertests sind unverändert, und 72 Ansichten
(Handy und PC, hell und dunkel) haben vor und nach dem Umbau denselben Text, dieselben Maße und dieselbe Gestaltung.

Was eine App beisteuert (Texte, Weg zum Server, Menüwahl ja oder nein, CSS-Variablen), steht in der `README.md` des Ordners. homebase bekommt
in diesem Paket nur diese Dokumentation. Abweichungen und Ergänzungen zum Plan in 5.6, jeweils mit Grund:

| Plan | Umsetzung | Grund |
|---|---|---|
| Oberfläche als eigener Ordner | JavaScript-Module mit einem Einstieg (`index.js`) | Die Namen der Bestelloberfläche stoßen in homebase nicht mit dem vorhandenen `app.js` zusammen; homebase kann sie erst bei Bedarf laden (`HOMEBASE_ESSEN_NEU`). |
| Menüwahl als abschaltbarer Teil | Angabe `menuewahl: false` | Es gibt dann keine Auswahl je Tag, und es wird kein Menü gesendet. Ein anders bestelltes Menü und die Menükürzel werden weiter angezeigt. Der Server lehnt ein Menü je Tag unabhängig davon ab (5.8). |
| Planhinweise als Zusatzfeld | freiwilliges Feld `planhinweis` (Text) je Kind und Tag in der Übersicht | Der Hinweis wird nur angezeigt; ob ein Tag bestellt werden darf, entscheidet weiter der Plan-Haken im Server. Welche Hinweise eine Rolle sehen darf, entscheidet ebenfalls der Server (Paket 5). |
| Farben und Schrift über CSS-Variablen | alle Regeln gelten nur innerhalb der Klasse `bestellung` | Die Gestaltung verändert die übrige App nicht. homebase fehlen dafür noch `--sq-rand`, `--sky-ink` und `--schatten` (Paket 5). |
| Freigabe des Kerns über Tags | Die Oberfläche gehört zum selben Stand (`VERSION` 1.3.0, Tag `kern-v1.3.0` nach dem Merge) | Server und Oberfläche passen so immer zusammen. `scripts/kern_abgleich.py` in homebase nimmt den Ordner in Paket 5 auf. |
| – | `lunchloop/static/pruefzugang.js` | Die vorhandenen Browsertests rufen Funktionen der Seite direkt auf. Module machen sie nicht mehr von selbst sichtbar; diese Datei gibt genau die benötigten frei. Sie gehört nicht zum gemeinsamen Ordner. |

### 5.10 Stand nach Paket 5 (neue Essen-Ansicht in homebase, Kern 1.3.0)

homebase übernimmt den Kern `kern-v1.3.0` samt `homebase/static/bestellung/` als byte-gleiche Kopie (`scripts/kern_abgleich.py` prüft beides). Die neue
Ansicht erscheint nur mit `HOMEBASE_ESSEN_NEU=ein` und nur mit echten Daten; ohne den Schalter lädt die Seite nichts davon. `homebase/static/essen-neu.js`
verbindet sie mit homebase, `essen-neu.css` hebt Regeln auf, die über gleiche Klassennamen aus `app.css` hineinwirken. Beide Ansichten lesen denselben
Bestand und bestellen über dieselbe Steuerung, der Schalter lässt sich deshalb jederzeit umlegen. In LunchLoop ändert sich nichts.

| Plan | Umsetzung | Grund |
|---|---|---|
| Planhinweise je Rolle | ein Text für alle Rollen, nie mit Grund (Schließtag, „Krank“, „Keine Betreuung“, „Isst nicht mit“, „Betreuungszeit prüfen“, „Bringen klären“, „Abholung klären“) | Was keine Rolle in der Bestellansicht sieht, kann dort auch nicht versehentlich erscheinen. |
| Neue Ansicht hinter dem Schalter | im Beispielbetrieb bleibt die bisherige Ansicht | Die Steuerung des Kerns bestellt nur über MensaMax; der Beispielbetrieb hat einen eigenen Simulator. |
| Bestellen einzelner Tage | das Essensfenster in Übersicht und Tag bleibt, neu mit „Mehrere Tage bestellen oder abbestellen“ und Rücksprung an dieselbe Stelle | Ein einzelner Tag braucht keine Mehrtagesansicht. |
| Ausnahme speichern | „Abbestellung prüfen“ hakt die betroffenen Tage an und sendet nichts; sind schon Tage ausgewählt, entscheidet eine Rückfrage | Eine Auswahl wird weder unbemerkt ersetzt noch vermischt. |
| Einziger Einstieg `index.js` | `essen-neu.js` lädt zusätzlich `vorschau.js` | `index.js` lädt die Vorschau in 1.3.0 nicht selbst; in LunchLoop kommt sie über `pruefzugang.js` mit. Behebung im Kern vorgesehen, danach entfällt die Zeile. |

### 5.11 Stand mit Kern 1.4.3 (Bewegungen, Wochenende, Fenster wegziehen)

homebase übernimmt die Kernversionen 1.4.0 bis 1.4.3 zusammen, bevor der Nutzer die neue Ansicht einschaltet. An Bestellweg, Rechten und Daten ändert sich nichts.

| Thema | Umsetzung | Grund |
|---|---|---|
| Einstieg `index.js` | lädt die Vorschau seit 1.4.0 selbst; die eigene Zeile in `essen-neu.js` entfällt | Die Abweichung aus 5.10 ist damit behoben. |
| Fenster am Handy | bis 40rem Breite zieht der Kern Vorschau, Kalender und Rückfrage selbst weg, darüber bis 759 px homebase | Die Handyansicht von homebase reicht weiter als die von LunchLoop, zum Beispiel am quer gehaltenen Handy. |
| Fenster am Küchentablet | bleiben in homebase immer in der Mitte und lassen sich nicht wegziehen (`essen-neu.css`) | So verhalten sich dort alle Fenster von homebase; LunchLoop kennt kein Küchentablet. |

### 5.12 Stand mit Kern 1.5.0 und 1.6.0 (kompakte Ansicht am Handy, Wochenliste)

Der Nutzer hat die neue Ansicht in homebase am 23.12.2026 am Handy erprobt. Zeitraum, Kinder und Wochentage, die Aktionsleiste und die Kästchen brauchten
zu viel Platz. Die Änderung liegt im gemeinsamen Ordner und gilt deshalb auch in LunchLoop. An Bestellweg, Rechten und Daten ändert sich nichts.

| Thema | Umsetzung | Grund |
|---|---|---|
| Schwebende Aktionsleiste | CSS-Variable `--leiste-unten` der App | Beide Apps haben am Handy eine eigene Navigation am unteren Rand, das Küchentablet keine. |
| Detailtafel (1.6.0) | Angabe `detailtafel`: LunchLoop `true`, homebase `false` (nur die Zwölf-Wochen-Liste, Einzelheiten je Woche zum Aufklappen) | Entscheidung des Nutzers vom 23.12.2026: Ohne Menüwahl bietet die Tafel gegenüber der Übersicht zu wenig. LunchLoop braucht sie für das Menü je Tag. |
| Heute und Auswahl in der Übersicht (1.6.0) | Auswahl mit Rahmen und Marke in der Ecke, „heute“ hervorgehoben im Datum über den Quadraten | Beide Rahmen lagen fast übereinander (Rückmeldung des Nutzers). |
| Breite | bis 560 px kompakt, darüber wie bisher | Am Tablet und PC ist genug Platz für alle Angaben. |

Offen bis zum Abschluss (Paket 6): Erprobung durch den Nutzer mit eingeschaltetem Schalter, danach entfallen alte Ansicht und Schalter.

### 5.13 Stand mit Kern 1.7.0 (Farbe und Foto je Kind)

Entscheidung des Nutzers vom 23.12.2026: Farbe und Foto der Kinder sind in beiden Apps einstellbar.

| Thema | LunchLoop | homebase |
|---|---|---|
| Einstellen | Einstellungen → Kinder | Profil → Familie (nur Eltern) |
| Speichern | Datenbank auf dem PC der Familie, Foto als `data:`-Adresse in der Übersicht | Datenordner auf dem Server, eigene Adresse mit Anmeldung |
| Wer sieht es | die App auf diesem PC | alle Angemeldeten, auch das Küchentablet |

Gemeinsam sind die Prüfung (`kinderzeichen.py`), das Zeichen und die Felder zum Einstellen (`kinderzeichen.js`). Das Foto wird im Browser zugeschnitten und
auf 192 × 192 Punkte verkleinert; das Original und seine Zusatzdaten (Ort, Gerät) verlassen das Gerät nicht. Fotos gehen an niemanden außerhalb der App.

### 5.14 Stand mit Kern 1.8.0 (Zeitraum in der Wochenliste)

Rückmeldung des Nutzers vom 23.12.2026 nach dem Einsatz der Wochenliste in homebase: Mehrere Wochen ließen sich nur einzeln wählen, und „Heute“ fehlte.
Die Bedienung ist deshalb wieder wie vor 1.6.0, nur die Detailtafel bleibt weg.

| Thema | Umsetzung | Grund |
|---|---|---|
| Zeitraum und Filter | derselbe Kopf wie über der Tafel von LunchLoop; darunter die Wochen des Zeitraums | Entscheidung des Nutzers vom 23.12.2026; ein Code für beide Apps |
| „Heute“ | in der Wochenliste ein schwebender Knopf, nur wenn die aktuelle Woche nicht zu sehen ist; in LunchLoop fest im Kopf | Wunsch des Nutzers vom 23.12.2026; neben der Tafel gibt es nichts zurückzuscrollen. |
| Filterfeld am Handy | liegt aufgeklappt über dem Inhalt, in beiden Apps | Wunsch des Nutzers vom 23.12.2026: Der Inhalt soll sich nicht verschieben. |
| Vorgabe | homebase vier Wochen, LunchLoop eine | Eine Woche füllt die Liste nicht, die Tafel schon. |
| Kalender | in der Wochenliste genügt ein Tag für seine Woche | So springt man direkt zu einer Woche; in LunchLoop geht das über die Übersicht. |

### 5.15 Stand mit Kern 1.10.0 (flachere Bedienung am Handy)

Entscheidung des Nutzers vom 24.12.2026: Die Aktionsleiste nahm am Handy zu viel Platz, und alle Bedienelemente von homebase sollen dort kleiner werden.

| Thema | Umsetzung | Grund |
|---|---|---|
| Aktionsleiste | ohne Zeitraum und ohne „noch nicht bestellbar“, Knöpfe in `--knopf`; in beiden Apps | Beides steht schon an anderer Stelle. |
| Zeitraum in der Wochenliste | flache Zeile, blieb beim Scrollen oben stehen (seit Kern 1.17.0 unten, siehe „Zeitraum in Daumennähe“); nur ohne Detailtafel, also in homebase | In LunchLoop scrollt die Tafel im selben Rahmen, dort bleibt der Kopf wie bisher. |
| Zahl der Wochen (Kern 1.10.1) | steht klein hinter dem Datum in der flachen Zeile | Wunsch des Nutzers vom 24.12.2026; sonst zeigt sie erst das Filterfeld. |
| Vorschau als Wochenliste (Kern 1.11.0) | dieselben Wochenblöcke wie in der Übersicht, nur mit den Tagen der Aktion; Abweichungen stehen unter der Woche | Entscheidung des Nutzers vom 24.12.2026 (Entwurf B); vorher brauchte jedes Essen am Handy fünf Zeilen. |
| Zeitraum durch Wischen blättern (Kern 1.12.0) | Wochenliste bzw. Tafel folgt dem Finger und gleitet hinaus, Schrittweite wie die Pfeile; in beiden Apps | Wunsch des Nutzers vom 24.12.2026; Tag und Woche in homebase lassen sich schon so blättern. |
| Guthaben-Kasten und rollende Zahlen der Vorschau (Kern 1.12.1) | je Kind eine kurze Zeile wie in der Auswahlleiste, ohne Reihenfolge und Gesamtsumme; Zahlen rollen beim Abwählen; in beiden Apps | Rückmeldung des Nutzers vom 25.12.2026. |
| Karussell beim Wischen (Kern 1.13.0) | Der Nachbar-Zeitraum dreht sich schon beim Ziehen wie auf einem Würfel mit herein; in beiden Apps | Entscheidung des Nutzers vom 25.12.2026; in homebase folgen Tag, Woche und Monat. |
| Vorschau ohne „außerhalb“, kürzere Leiste (Kern 1.14.0) | Alle gewählten Tage stehen gleich da, egal welche Woche zu sehen ist; die Leiste nennt gewählte Tage außerhalb der Ansicht in Klammern („✓ 10 (3)“); in beiden Apps | Rückmeldung des Nutzers vom 25.12.2026: In der Vorschau soll nicht unterschieden werden, der Hinweis in der Leiste war missverständlich. |
| Fortschritt und Abbrechen bei geschlossenem Fenster (Kern 1.15.0) | Leiste „Bestellung läuft“ über der Ansicht, Tage in Arbeit heißen „Wird bestellt“ oder „Wird abbestellt“; in beiden Apps | Entscheidung des Nutzers vom 25.12.2026: Bisher stand dort „Stand unbekannt“, obwohl der Auftrag weiterlief. |
| Weitere Bestellungen einreihen (Kern 1.16.0) | Bestellungen von Hand laufen nacheinander, höchstens drei warten; geprüft wird erst, wenn eine an der Reihe ist; nach einer fehlenden Bestätigung hält die Reihe bis „Fortsetzen“ an, nach einem Neustart wird nichts nachgeholt; in beiden Apps (homebase nach Übernahme des Kerns) | Entscheidung des Nutzers vom 25.12.2026: Bisher lehnte der Dienst eine zweite Bestellung ab. |
| Zeitraum in Daumennähe (Kern 1.17.0) | die flache Zeile steht am Handy unten auf der Aktionsleiste, beide schweben als eine Karte; das Filterfeld öffnet nach oben; nur ohne Detailtafel, also in homebase | Entscheidung des Nutzers vom 26.12.2026: mit einer Hand leichter erreichbar; ersetzt die oben stehende Zeile. |
| Zeitraum und Auswahl als zwei Kästen (Kern 1.18.0) | ganz unten schwebt der Zeitraum, knapp darüber als eigener Kasten die Aktionsleiste; das Filterfeld öffnet über beiden; nur ohne Detailtafel, also in homebase | Entscheidung des Nutzers vom 26.12.2026: Der Zeitraum steht damit auf derselben Höhe wie in der Übersicht von homebase; ersetzt die gemeinsame Karte. |
| Fortschritt beim Abruf (Kern 1.19.0) | Leiste „Abruf läuft“ mit Kind, Woche, Balken und „Abbrechen“ über der Ansicht; in beiden Apps | Entscheidung des Nutzers vom 27.12.2026: Bisher stand dort nur „MensaMax wird gelesen …“, ohne zu sagen, wie lange es noch dauert. |
| Tage schon während des Vorgangs (Kern 1.20.0) | Jede Woche erscheint, sobald sie gelesen ist; beim Bestellen und Abbestellen wechseln die Tage, sobald MensaMax ihre Woche bestätigt; in beiden Apps | Entscheidung des Nutzers vom 27.12.2026: Bisher änderten sich die Tage erst am Ende des Abrufs oder Auftrags. |
| Fortschrittskreis (Kern 1.21.0 bis 1.21.2) | Kreis mit dem Fortschritt von Abruf und Bestellung, unten rechts schwebend, in allen Bereichen, außer die Leiste in Essen ist im Bild; Antippen klappt die Leiste mit „Abbrechen“ auf. Abrufknopf anderer Bereiche und haftende Leisten nennt die App (`abrufknopf()`, `leistenUnten`) | Wunsch des Nutzers vom 27.12.2026: Bisher stand der Fortschritt nur oben in Essen. |
| Fenster (Kern 1.22.0) | Genau ein sichtbarer Knopf zum Schließen („Abbrechen“ oder „Schließen“ unten, sonst das Kreuz), gleiche Abstände, Knopfreihe mit der Hauptaktion rechts. Eigene Fenster der Apps nutzen dieselbe Kennzeichnung `data-schliesst` | Rückmeldung des Nutzers vom 27.12.2026: Dialoge waren uneinheitlich ausgerichtet, das Kreuz neben „Abbrechen“ überflüssig. |
| Meldungen (Kern 1.23.0) | Kurze Meldung unten, die von selbst verschwindet; bis zum Ansehen bleibt sie in LunchLoop unter „Meldungen“, in homebase hinter der Glocke | Rückmeldung des Nutzers vom 27.12.2026: Der Hinweis lag bis zum Wegklicken über dem Inhalt. |
| Abbestellte Tage (Kern 1.24.0) | Was über die App abbestellt wurde, lässt die Automatik mit Grund aus, bis es dort wieder bestellt ist. In Essen steht dazu nichts, die Erklärung zur Automatik nennt die Regel; in beiden Apps | Entscheidung des Nutzers vom 30.12.2026: Eine bewusste Abbestellung soll die Automatik nicht rückgängig machen. |
| Größen | homebase setzt am Handy kleinere Werte für `--touch`, `--knopf`, Schrift und Abstände; LunchLoop behält seine | Der Wunsch betrifft homebase; die gemeinsame Oberfläche folgt den Werten der App. |

### 5.16 Stand nach Paket 6 (Freigeben, Doppeltes entfernen)

Der Nutzer hat die neue Ansicht in homebase erprobt und am 24.12.2026 das Entfernen der alten freigegeben. Frühere Abschnitte beschreiben den Stand davor.

| Thema | Umsetzung |
|---|---|
| Alte Essen-Ansicht und Schalter `HOMEBASE_ESSEN_NEU` | entfallen (homebase PR #81). Mit Beispieldaten zeigt Organisieren → Essen nur einen Hinweis; einzelne Essen gehen weiter über „Tag bearbeiten“. |
| Weiterleitungen auf den alten Pfaden | entfallen in beiden Apps. App und Tests importieren aus `bestellkern/`. |
| Vergleich mit homebase `main` (LunchLoop) | Skript, Tests und GitHub-Ablauf entfallen. LunchLoop ist die Quelle; homebase prüft die Gleichheit mit `scripts/kern_abgleich.py`. |
| Vermerke „Herkunft“ und „Gegenstück“ | bleiben als Hinweis auf den Ursprung stehen. Sie zu löschen hieße eine neue Kernversion ohne Wirkung; das geht mit einer späteren Änderung der Datei. |
| Rückweg | Revert des jeweiligen PR. Das Datenformat hat sich nicht geändert. |

## 6. Offene Punkte für den Nutzer

- Name des Kernordners (`bestellkern`) und Form der Freigabe (Tag `kern-vX.Y.Z`) bestätigen.
- Seit Paket 3 gilt auch in homebase „anderes Menü = bestellt“; nur ein unbekannter Menüname bleibt „Stand unbekannt“.
- Entschieden am 20.12.2026: homebase braucht keine Bestellung anderer Gerichte. Es bestellt nur „Tagesessen Kita“; die Menüwahl
  je Kind und je Tag bleibt LunchLoop vorbehalten. Ein anderswo bestelltes Menü erkennt homebase nach Paket 3 trotzdem als
  „bestellt“ (Leseregel des Konzepts), bietet dort aber kein Ändern des Menüs an.
