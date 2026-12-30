# Ein Bestellprozess für Homebase und LunchLoop

Entscheidung vom 20.12.2026 · Zielbild und Umsetzungsplan

LunchLoop ist die Vorlage für „Essen bestellen“. Für das Lesen bei MensaMax, Bestellen, Abbestellen und die Automatik sollen in beiden Apps die Regeln von LunchLoop gelten. Homebase ergänzt den Familienplan, Ausnahmen, Kalenderhinweise, Rollen und den Serverbetrieb.

**Zuerst der gemeinsame Bestellkern, dann die gemeinsame Oberfläche.** LunchLoop pflegt beide Teile. LunchLoop bleibt eine eigenständige Windows-App für Familien. Homebase bleibt ein Familiendienst auf dem eigenen Server. Beide Apps teilen Code und Tests. Jede Installation behält ihre Konten, Datenbank und Zugangsdaten.

Diese Entscheidung legt die Richtung fest. Die Zusammenführung steht noch aus. Bis zur jeweiligen Umstellung gelten die dokumentierten Betriebs- und Schutzregeln der jeweiligen App. Dieses Konzept schaltet keine Buchungen frei.

## Ausgangslage und Reihenfolge

Grundlage sind [Homebase 7152d9a](https://github.com/blorbeer-cmd/homebase/tree/7152d9a) und [LunchLoop dec2469](https://github.com/blorbeer-cmd/LunchLoop/tree/dec2469).

- Große Aufträge mussten zweimal umgesetzt und geprüft werden, in [Homebase #57](https://github.com/blorbeer-cmd/homebase/pull/57) und [LunchLoop #35](https://github.com/blorbeer-cmd/LunchLoop/pull/35). Beide Apps verarbeiten sie bereits in Teilen zu höchstens 40 Essen.
- Der direkte Vergleich von `mensamax.py` ergibt 161 hinzugefügte und 190 entfernte Zeilen. Ein wesentlicher Unterschied ist die Menüwahl.
- Der [Herkunftsvergleich](https://github.com/blorbeer-cmd/LunchLoop/blob/dec2469/scripts/homebase_vergleich.py) meldet vier Dateien in LunchLoop. `lunchloop/buchen.py` verweist auf den Buchungsablauf in Homebase. `tests/hilfen.py`, `tests/test_buchen.py` und `tests/test_klickablauf.py` verweisen alle auf dieselbe Homebase-Testdatei. Die Meldungen zeigen Änderungen seit dem letzten Abgleich. Für jede ist zu prüfen, was bereits enthalten ist, was fehlt und was nur für eine App gilt.

Solange zwei Bestellkerne unterschiedlich entscheiden, kann derselbe Knopf in den beiden Apps unterschiedliche Folgen haben. Deshalb werden zuerst die Regeln und ihre Tests zusammengeführt.

## Gemeinsame Regeln für Essen

Fachliche Vorlage sind [LunchLoops Bedienkonzept](https://github.com/blorbeer-cmd/LunchLoop/blob/dec2469/DESIGN.md) und [LunchLoops Projektkonzept](https://github.com/blorbeer-cmd/LunchLoop/blob/dec2469/KONZEPT.md). Die folgende Tabelle beschreibt das Ziel nach der Umstellung.

| Bereich | Gemeinsames Verhalten |
|---|---|
| Zeitraum | 1, 2, 4, 8 oder 12 Wochen sowie ein eigener Zeitraum bis zwölf Wochen. Die bisherige Homebase-Grenze von 92 Tagen entfällt. MensaMax wird höchstens bis zwölf Wochen nach der laufenden Woche gelesen. Spätere Tage heißen „Noch nicht bestellbar“. |
| Auswahl | Kästchen je Tag, Woche, Kind und für alle ersetzen die getrennte Wochen- und Zeitraumbestellung. Keine zusätzlichen Knöpfe „Alle offenen“ oder „Alle bestellten“. |
| Menü | Jedes Kind hat ein Standardmenü. Die Auswahl kann je Tag abweichen. Genau ein eindeutig ausgewähltes anderes Mittagsmenü zählt als bestellt. Bei unklarer Zuordnung bleibt der Stand unbekannt. Homebase bestellt nur das Standardmenü „Tagesessen Kita“ und bietet keine Menüwahl an (Entscheidung des Nutzers vom 20.12.2026). |
| Ungelesene Tage | Nur bei „Bestellen“ dürfen lesbare Tage mit „Preis laut MensaMax“ vorgemerkt werden. Nach Zustimmung bestellt der Server in einem Durchgang: je Woche die Seite lesen und gleich jeden gewählten Tag klicken, den MensaMax offen anbietet, danach nachlesen (Entscheidung des Nutzers vom 21.12.2026: „Bestelle alles, was geht. Preisabweichungen etc. sind akzeptabel, weise nur danach darauf hin.“). Das gilt im selben Auftrag auch für die sicheren Tage. Ein abweichender oder unbekannter Preis hält nicht auf; das Ergebnis nennt ihn am bestätigten Tag. Schon bestellte, nicht angebotene oder unklare Tage werden nicht gesendet und stehen mit Grund im Ergebnis. Es gibt nur diese bestätigte Auswahl, nie zusätzliche Tage. Geänderte Seite, unbekannte Rückfrage, Frist, Pause und Kontowechsel stoppen weiterhin vor dem Klick. Wird vor dem ersten Klick abgebrochen, geht nichts raus. |
| Kombinierte Aktion | Zuerst abbestellen. Nur wenn MensaMax jede Abbestellung bestätigt hat, darf der Bestellteil starten. Ungelesene Tage bleiben bei der kombinierten Aktion ausgeschlossen. |
| Vorschau | Die Abwahl per Häkchen verändert zunächst nur die Vorschau. Beim Schließen mit Änderungen fragt die App, ob sie die Abwahl übernehmen soll. Schließen sendet nie. Bestätigen und Abbrechen bleiben erreichbar. |
| Anzahl und Fortschritt | Bis 200 Kind-Tage je Bestätigung. Ein Kind an einem Datum zählt einmal. Pro Browserlauf höchstens 40 Essen. Den Fortschritt anzeigen und jeden Teil speichern. Fehlt eine Bestätigung, bleiben spätere Teile ungesendet. Bereits bestätigte Essen und Kosten bleiben im Ergebnis erhalten. |
| Guthaben | Die Vorschau warnt je Kind und Konto, nennt den Abrufstand und schätzt in zeitlicher Reihenfolge, bis zu welchem Tag das Guthaben reicht. MensaMax entscheidet über die Buchung. |
| Fristen | Nach Fristende nur nach Warnung und ausdrücklichem „Trotzdem abbestellen“. Die App bestätigt nur eine genau bekannte Rückfrage für die freigegebenen Tage. |
| Seitenprüfung | Bei unbekanntem Seitenaufbau keine weiteren Klicks. Die Automatik pausiert. Die App erklärt, welche Prüfung fehlgeschlagen ist. |
| Automatik | Standardmäßig aus. Nur bestellen, nie abbestellen. Höchstpreis erforderlich. Das Standardmenü des Kindes gilt. Über die App abbestellte Tage bleiben aus, bis sie dort wieder bestellt sind. Welche Tage infrage kommen, bestimmt in Homebase der Familienplan. |

Ein fehlgeschlagener oder veralteter Abruf bedeutet „Stand unbekannt“. Nur ein erfolgreicher Abruf belegt „nicht bestellt“. Eine Buchung ist erst erfolgreich, wenn MensaMax sie beim erneuten Lesen für Kind, Datum und Menü bestätigt. Nach Verbindungsabbruch wird der ursprüngliche Auftrag über seine Kennung geklärt. Es gibt keine blinde Wiederholung.

## Was Homebase ergänzt

- **Familienplan und Ausnahmen.** Homebase bewertet Wochenrhythmus, Schließtage, Krankheit und geänderte Betreuungszeiten. Ein Essen kann zugleich bestellt und laut Plan nicht mehr nötig sein. Bei ungeklärter Abholung zeigt Homebase „Abholung klären“. Ein einzelner Kalendertermin löst keine Buchung aus.
- **Abbestellung aus einer Ausnahme.** Nach dem Speichern bietet Homebase „Abbestellung prüfen“ für die betroffenen Kinder und Tage an. Eine vorhandene Auswahl wird weder unbemerkt ersetzt noch mit dieser Vorauswahl vermischt.
- **Heute, Tag und Woche.** Schnellaktionen für einen Tag verwenden dieselben Prüfungen. Die Mehrtagesansicht öffnet beim betreffenden Kind und Datum. Zurück führt an die ursprüngliche Stelle. Nach der Aktion übernehmen alle Ansichten und offenen Hinweise denselben geprüften Stand.
- **Berechtigungen.** Der Server prüft jede Aktion. Das Küchentablet darf bestellen. Private Termine, private Gründe und Krankheitsnotizen gelangen nie in die gemeinsame Bestellansicht. Die Verwaltung von Profil und Einstellungen bleibt den Eltern vorbehalten.
- **Betrieb.** Der Homebase-Server verwaltet Zugänge, Zeitplan, Auftragsdaten und den Schalter `HOMEBASE_BUCHEN`. Die Bestellansicht kann ihn nicht einschalten. Offline sind Buchungen gesperrt.

## Entwurf für Homebase

Beispiel mit erfundenen Daten. Die Beträge beziehen sich nur auf die zwei markierten Essen.

~~~text
‹ Zurück zur Woche              Essen              MensaMax · heute 08:15 Uhr  ⟳
‹  KW 15 · 12.–16. April  ›     Heute              Bestellen für [Kind A] [Kind B]
[1 Woche]  2  4  8  12  Eigener Zeitraum …         Wochentage Mo Di Mi Do Fr

2 gewählt · Kind A 1 · Kind B 1                     ✕   [2 bestellen · 7,00 € | ▾]

☐ alle           ☐ Kind A                       ☐ Kind B
Mo 12.   ☐       ☑ Offen · Tagesessen 3,50 €     Bestellt · K
Di 13.   ☐       Keine Kita (Schließtag)         ☑ Offen · Tagesessen 3,50 €
Mi 14.   ☐       Abholung klären                 ☐ Stand unbekannt · Preis laut MensaMax

Nächste 12 Wochen  ■ ■ □ ? · ■ ■ ■ □ □ …
~~~

Am PC und Tablet stehen Kinder nebeneinander, darunter die Übersicht über zwölf Wochen. Am Handy erhält jeder Tag einen eigenen Block. Anzahl, Betrag und Aktion bleiben erreichbar. Status und Menükürzel sind auch als Text zugänglich.

Der Pfeil öffnet die Wahl zwischen „Bestellen“, „Abbestellen“ und „Bestellen und abbestellen“. Die Wahl sendet nichts. Die Vorschau zeigt alle ausgewählten Tage gleich, auch wenn ihre Woche gerade nicht zu sehen ist (Entscheidung vom 25.12.2026). Nach der Bestätigung zeigt die App je Kind und Tag das Ergebnis mit Grund, einschließlich nicht gesendeter und ungeklärter Tage.

## Gemeinsamer Code und getrennte Verantwortung

| Gemeinsamer Teil in LunchLoop | Ergänzung durch Homebase | Ergänzung durch LunchLoop |
|---|---|---|
| MensaMax lesen und bedienen, Seitenprüfung, Zustände im Buchungsprotokoll, Aufteilung großer Aufträge, Automatikregeln, Bestandsvergleich, Simulator und Tests | Familienplan, Ausnahmen, Kalenderhinweise, Rollen, Serverzugänge, Zeitplan und lokale Speicherung | Windows-Anmeldespeicher, Aufgabenplanung, Installer, Updates und Benachrichtigungen |
| Zeitraum, Auswahl, Tafel, Zwölf-Wochen-Übersicht, Menüwahl, Vorschau, Guthabenwarnung und Ergebnis | Navigation, Heute, Tag, Woche, Schnellaktionen und Rücksprung | Navigation und Einstellungen zu Kindern, Menüs und Fristen |

Der Kern erhält Anbieteradresse, Menüs und Speicherzugriff über klar definierte Schnittstellen. Die gemeinsame Logik legt fest, wann ein Eintrag geplant, gesendet, bestätigt oder ungeklärt ist. Jede App speichert diese Einträge in ihrer eigenen Datenbank. Es gibt keine Synchronisierung und keine Verbindung vom Homebase-Server zum Windows-PC.

**Daten je Kind und Datum.** Gericht, Preis, Angebote, bestelltes Menü, Anbieterstatus, erlaubte Aktionen mit Grund, Frist und Datenstand. Homebase ergänzt den Planhinweis. Die gemeinsame Oberfläche erhält nur die für die jeweilige Rolle freigegebenen Daten.

**Anbindung.** Homebase liefert den sichtbaren Zeitraum aus dem vorhandenen Datenbestand. Blättern startet keinen Anbieterabruf. Die Oberfläche nutzt `/api/essen/vorschau`, `/api/essen/bestellen` und `/api/essen/auftrag`. Lesen vor dem Bestellen, Rechteprüfung und Buchungsentscheidungen bleiben auf dem Server.

## Versionen, Prüfung und Rückweg

1. **Gemeinsame Tests bei jeder Kernänderung.** Beide Apps prüfen dieselben Fälle mit Simulator und erfundenen Daten. Vor der Übernahme prüft Homebase zusätzlich Familienplan, Rollen, Küchentablet und bestehende Aufträge. Homebase-spezifischer Code bleibt in Homebase.
2. **Gezielte Freigabe.** Homebase bindet Kern und Oberfläche aus einem festgelegten LunchLoop-Commit mit MIT-Lizenzhinweis ein. Keine Downloads zur Laufzeit. Nach der Umstellung prüft Homebase automatisch die Übereinstimmung mit der freigegebenen Version und meldet neuere Stände getrennt. Eine Aktualisierung erfolgt erst nach erfolgreichen Prüfungen beider Apps und eigener Freigabe.
3. **Rückweg für Kern und Oberfläche.** Die bisherige Oberfläche bleibt während der Erprobung über einen Schalter erreichbar. Für den Kern bleibt die letzte geprüfte Version verfügbar. Vor einem Wechsel Buchungen anhalten, offene Aufträge klären und die Lesbarkeit der vorhandenen Daten mit der Zielversion prüfen. Eine ältere Oberfläche allein behebt keinen Fehler im Kern. Ein Rückwechsel darf weder Buchungen wiederholen noch neuere Protokolle überschreiben.

## Eine buchende Installation je MensaMax-Konto

Für die eigene Familie bucht ausschließlich Homebase. LunchLoop darf auf denselben Konten weder von Hand noch automatisch buchen. Beide Apps weisen bei der Einrichtung darauf hin. Sonst könnte LunchLoop ein wegen einer Ausnahme abbestelltes Essen erneut bestellen.

Homebase soll Änderungen ohne passenden eigenen Auftrag als „Bestellung außerhalb von Homebase geändert“ melden. Der Vergleich macht Änderungen sichtbar. Er verhindert keine konkurrierenden Buchungen und kann den Verursacher nicht sicher bestimmen.

## Sechs Arbeitspakete mit eigener Prüfung

Jedes Paket erhält eine eigene Prüfung und Abnahme. Die folgende Reihenfolge trennt die Umstellung des Kerns vom Austausch der Oberfläche.

| Paket | Arbeit und Abnahmekriterium |
|---|---|
| 1 · Unterschiede abgleichen | Die vier Herkunftsmeldungen und die Unterschiede der Menülogik einzeln bewerten. Fehlende Korrekturen und Tests übernehmen. Für jede verbleibende Abweichung ist der Grund dokumentiert. |
| 2 · Kern in LunchLoop bündeln | Gemeinsame Funktionen in einen Ordner ohne Abhängigkeit von Windows oder der LunchLoop-Oberfläche verschieben. Lesen, Buchen, Seitenprüfung, Bestandsvergleich, Automatik und Simulator laufen mit den gemeinsamen Tests. |
| 3 · Homebase umstellen | Die bisherigen Funktionen aus `quellen/mensamax.py`, `buchen.py`, `automatik.py`, `seitencheck.py`, `bestandsvergleich.py` und `mensamax_sim.py` dem gemeinsamen Kern zuordnen. SQLite beim Start um Angebote und bestelltes Menü ergänzen. Alte offene Aufträge bleiben lesbar. Familienregeln, Entwicklungsrichtlinien, insbesondere Abschnitt 3, und Buchungsanleitung gleichzeitig aktualisieren. Beide Testreihen und der Versionsvergleich sind erfolgreich. |
| 4 · Oberfläche herauslösen | Tafel, Auswahl, Vorschau und Ergebnis aus `lunchloop/static/app.js` in eigene Dateien mit eigenem Zustand verschieben. Die Gestaltung bleibt auf den Bestellbereich begrenzt. Farben und Schrift liefert die jeweilige App. Zusätzliche Planhinweise sind ohne Homebase-Abhängigkeit möglich. LunchLoop behält seine Bedienung. |
| 5 · Homebase anbinden | Neue Ansicht hinter einem standardmäßig ausgeschalteten Schalter. Mit zwei Kindern über vier Wochen, Ausnahmen, ungelesenen Tagen und Rücksprung auf Handy, Tablet und PC erproben. Alte und neue Ansicht mit gleichen Daten lesend vergleichen. Gewollte Unterschiede bei Menüs, ungelesenen Tagen und Zeitraum separat testen. |
| 6 · Freigeben und Doppelstrukturen entfernen | Beide Apps am Simulator prüfen, externe Änderungen im Bestandsvergleich erkennen und den Rückweg erproben. Schrittweise freigeben. Die alte Ansicht und doppelte Logik erst nach erfolgreicher Erprobung entfernen. |

Zur Abnahme gehören 40 und 41 Essen, 200 Kind-Tage und die Ablehnung von 201, lange Menünamen, Doppelklick, Preisänderung im Durchgang (bestellt und gemeldet), parallele Automatik, Abbruch nach Versand, Speicherfehler, Teilerfolg und kombinierte Aktionen. Außerdem veraltete Daten, unklare Menüs, Fristwarnung, geänderte Anbieterseite, Rollen, Offline-Anzeige und Gerätewechsel prüfen.

## Abgrenzung und Prüfgrundlage

LunchLoop wird keine abgespeckte Homebase. Das Ausblenden von Funktionen ersetzt keine Rechteprüfung. Kalender- und Servercode gehören nicht in die Windows-App. Eine einmalige Kopie der Oberfläche würde die doppelte Pflege fortsetzen. Ein zentraler Dienst für alle Familien ist ausgeschlossen. Eine zusätzliche Docker-Ausgabe von LunchLoop bleibt eine spätere Option.

Die Bewertung beruht auf Quellcode und Dokumentation. Ein Vergleich der gemeinsamen Bedienung am Gerät und ein gemeinsamer Probelauf stehen noch aus.

- Homebase · [Oberfläche](https://github.com/blorbeer-cmd/homebase/blob/7152d9a/homebase/static/app.js) · [Bestellweg](https://github.com/blorbeer-cmd/homebase/blob/7152d9a/homebase/buchen.py) · [Buchungsanleitung](https://github.com/blorbeer-cmd/homebase/blob/7152d9a/docs/mensamax-buchen.md)
- LunchLoop · [Oberfläche](https://github.com/blorbeer-cmd/LunchLoop/blob/dec2469/lunchloop/static/app.js) · [Bestellweg](https://github.com/blorbeer-cmd/LunchLoop/blob/dec2469/lunchloop/buchen.py) · [Lizenz](https://github.com/blorbeer-cmd/LunchLoop/blob/dec2469/LICENSE)

Diese Entscheidung liegt in beiden Projekten unter `docs/gemeinsamer-bestellprozess.md`. Inhaltliche Änderungen in beiden Fassungen abstimmen und mit demselben Entscheidungsstand dokumentieren.
