# Änderungen

Was sich in homebase ändert, neuester Tag oben: zuerst, was man in der App bemerkt, darunter das Technische. homebase hat keine Versionsnummern: Jede Änderung läuft kurz nach dem Merge ihres PR auf dem Server.
Das Datum ist der Tag des Eintrags, die PR-Nummer führt zur genauen Änderung. Die Regel für neue Einträge steht in
[`DEVELOPMENT_GUIDELINES.md`](DEVELOPMENT_GUIDELINES.md), Abschnitt 6.

## 02.01.2027

- Das Profil ist neu aufgebaut: eine Liste aller Themen mit dem aktuellen Stand, je Thema eine eigene Seite. Gespeichert wird überall mit derselben Leiste, die erst nach einer Änderung erscheint. ([#113](https://github.com/blorbeer-cmd/homebase/pull/113))
- Ungespeicherte Eingaben im Profil bleiben erhalten, wenn man die Seite wechselt. ([#113](https://github.com/blorbeer-cmd/homebase/pull/113))
- Im Wochenrhythmus lassen sich die Tage direkt antippen, und Kinder mit gleichem Tag werden gemeinsam eingestellt. ([#113](https://github.com/blorbeer-cmd/homebase/pull/113))
- Behoben: „Speichern“ beim Kind übernimmt jetzt auch ein eingegebenes MensaMax-Kennwort. ([#113](https://github.com/blorbeer-cmd/homebase/pull/113))
- Google lässt sich neu verbinden, ohne die Client-Datei noch einmal einzufügen. ([#113](https://github.com/blorbeer-cmd/homebase/pull/113))
- Übernimmt ein Elternteil das Bringen oder Abholen während der Arbeitszeit, blockt homebase die Zeit auf Wunsch im Arbeitskalender, verschiebt den Blocker bei Änderungen und sagt ihn wieder ab.
  Jeder Elternteil schaltet das unter Profil → Mein Arbeitskalender ein und legt fest, wie viel früher der Blocker beginnt und wie viel länger er dauert. ([#112](https://github.com/blorbeer-cmd/homebase/pull/112))

### Technisch

- Schalter, Haken, Auswahlknöpfe und Listen folgen in der ganzen App einer Regel (DESIGN.md, Auswählen und Einschalten). ([#113](https://github.com/blorbeer-cmd/homebase/pull/113))
- Einladungen laufen über einen eigenen Google-Kalender mit dem zusätzlichen Recht calendar.app.created. Dafür ist Google einmal neu zu verbinden, ohne das Recht bleibt alles Übrige wie bisher. ([#112](https://github.com/blorbeer-cmd/homebase/pull/112))

## 31.12.2026

- Unter Profil → Zugang steht jetzt ein Changelog: was sich zuletzt geändert hat, auf Wunsch auch technisch. ([#111](https://github.com/blorbeer-cmd/homebase/pull/111))

### Technisch

- CHANGELOG.md wird mit der App ausgeliefert und über /api/aenderungen gelesen. Jeder PR braucht einen Eintrag. ([#111](https://github.com/blorbeer-cmd/homebase/pull/111))
- Der nächtliche Windows-Testlauf scheitert nicht mehr an noch geöffneten Dateien und langsamem Speichern (nur Tests).
  ([#110](https://github.com/blorbeer-cmd/homebase/pull/110))

## 30.12.2026

- Die Automatik bestellt Tage nicht wieder, die in homebase abbestellt wurden, bis sie dort wieder bestellt sind.
  ([#109](https://github.com/blorbeer-cmd/homebase/pull/109))

### Technisch

- Gemeinsamer Bestellkern 1.24.0 aus LunchLoop übernommen. ([#109](https://github.com/blorbeer-cmd/homebase/pull/109))
- Das nachgebaute MensaMax in den Tests verhält sich wie das echte (Bestellkern 1.23.1). ([#108](https://github.com/blorbeer-cmd/homebase/pull/108))

## 29.12.2026

- Der Ausnahmegrund heißt nur noch „Bleibt zuhause“. Beim Eintragen bestellt homebase das Essen auf Wunsch gleich ab, auch wenn der Stand vorher unbekannt war.
  Beim Löschen bietet homebase an, es wieder zu bestellen.
  ([#107](https://github.com/blorbeer-cmd/homebase/pull/107))

### Technisch

- Neuer Weg /api/essen/abbestellen: liest die betroffenen Wochen und bestellt ab, ganz auf dem Server. ([#107](https://github.com/blorbeer-cmd/homebase/pull/107))

## 28.12.2026

- Meldungen wie „Bestellung erledigt“ verschwinden von selbst. Die Mitteilungen der letzten 30 Tage stehen hinter der neuen Glocke.
  ([#106](https://github.com/blorbeer-cmd/homebase/pull/106))
- Alle Fenster haben einheitliche Abstände und nur noch einen Knopf zum Schließen. ([#105](https://github.com/blorbeer-cmd/homebase/pull/105))
- Ein kleiner Kreis zeigt in allen Bereichen, wie weit Abruf oder Bestellung sind. Antippen zeigt Einzelheiten und „Abbrechen“.
  ([#104](https://github.com/blorbeer-cmd/homebase/pull/104))

### Technisch

- Bestellkern 1.23.0, neue Tabelle für Mitteilungen. ([#106](https://github.com/blorbeer-cmd/homebase/pull/106))
- Bestellkern 1.22.1 mit einheitlichen Fensterregeln. ([#105](https://github.com/blorbeer-cmd/homebase/pull/105))
- Bestellkern 1.21.1 mit Fortschrittskreis; der Stand wird in allen Bereichen mitgelesen. ([#104](https://github.com/blorbeer-cmd/homebase/pull/104))
- Versuch der Android-Anmeldung vorbereitet, nur mit Beispieldaten. ([#84](https://github.com/blorbeer-cmd/homebase/pull/84))

## 27.12.2026

- Ist für morgen Bringen, Abholen oder Essen offen, kommt am Vorabend eine Pushnachricht an die Geräte, auf denen sie eingeschaltet ist.
  ([#103](https://github.com/blorbeer-cmd/homebase/pull/103))
- Krank melden und Essen abbestellen geht in einem Schritt. ([#103](https://github.com/blorbeer-cmd/homebase/pull/103))
- Beim Abrufen, Bestellen und Abbestellen wechseln die Tage ihren Stand schon währenddessen. ([#102](https://github.com/blorbeer-cmd/homebase/pull/102))
- Beim Abrufen zeigt Essen den Fortschritt je Kind und Woche und lässt sich abbrechen. ([#100](https://github.com/blorbeer-cmd/homebase/pull/100))
- Unter Profil → Quellen passen die Abstände, und die Markierung um das „i“ ist kleiner. ([#101](https://github.com/blorbeer-cmd/homebase/pull/101))

### Technisch

- Neues Modul für die Erinnerung am Vorabend, der Bestellkern bleibt unverändert. ([#103](https://github.com/blorbeer-cmd/homebase/pull/103))
- Bestellkern 1.20.0: Der Stand wird je gelesener oder bestätigter Woche geliefert. ([#102](https://github.com/blorbeer-cmd/homebase/pull/102))
- Bestellkern 1.19.0: Fortschritt beim Abruf. ([#100](https://github.com/blorbeer-cmd/homebase/pull/100))

## Davor

Ältere Änderungen sind hier nicht nachgetragen. Sie stehen nach Auftrag geordnet in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md).
