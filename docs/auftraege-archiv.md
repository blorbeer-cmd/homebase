# Abgeschlossene Aufträge

Frühere Aufträge aus [`AUFTRAG.md`](../AUFTRAG.md), neuester oben. Nur zur Nachverfolgung von Entscheidungen; maßgeblich sind der aktuelle Auftrag, Code und Dokumentation. Diese Datei wird nicht automatisch geladen.

## Blocker im Arbeitskalender, erledigt (PR #112)

**02.01.2027** · Auftrag des Nutzers („Baue es so, dass ich generell konfigurieren kann wie viel früher der blocker anfangen soll, bzw wie viel länger er gehen soll“): Übernimmt jemand durch eine Ausnahme
das Bringen oder Abholen in seiner Arbeitszeit, lädt homebase seine Arbeitsadresse (beide Eltern nutzen Outlook) über den privaten Google-Zugang zu „Privat – nicht verfügbar“ ein. Haken und änderbare Zeit in der Vorschau,
verschieben und absagen bei Änderungen, Minuten davor und danach je Elternteil. Einladungen an beide Arbeitgeber hat der Nutzer vorab geprüft. Tests nur gegen ein nachgebautes Google, Beschreibung in
[`docs/arbeitskalender.md`](arbeitskalender.md). Kein Merge durch Claude.

## Changelog einführen, erledigt (PR #111)

**31.12.2026** · Wunsch des Nutzers („Ggf eher als change log mit hinweis zur version? Auch für homebase“): Jede Änderung bekommt einen Eintrag in `CHANGELOG.md`.
homebase hat keine Versionsnummern, deshalb stehen die Einträge nach Datum mit PR-Nummer. Nachtrag vom 31.12.2026 („Die
release notes sollten aus homebase und linchloop heraus einsehbar sein oder?“): homebase zeigt sie unter Profil → Zugang als „Changelog“, ohne Fenster nach einem Update.
Technische Änderungen erscheinen dort nur auf Wunsch („die möglichkeit, die detaillierte / dev ansicht zu öffnen“). Der Nutzer kann einzelne Änderungen vom Changelog ausnehmen. Kein Merge durch Claude.

## Nächtlichen Windows-Testlauf reparieren, erledigt (PR #110)

**30.12.2026** · Auftrag des Nutzers („Ja, reparieren“): Der nächtliche Windows-Lauf war am 29. und 30.12. rot. Die Tests löschten ihren Datenordner, während im Hintergrund noch eine Anfrage der
Glocke oder eine Pushnachricht darauf zugriff, ein Test hing von der Reihenfolge zweier Anfragen ab, und langsames Speichern lief in Zeitlimits. Geändert werden nur Tests, App und Bestellkern
bleiben unverändert. Kein Merge durch Claude.

## Automatik lässt abbestellte Tage aus, erledigt (PR #109)

**30.12.2026** · Entscheidung des Nutzers („Das sollte auch in homebase so laufen“) zu LunchLoop PR #79: Tage, die über die App abbestellt wurden, bestellt die Automatik nicht wieder, bis sie
dort wieder bestellt sind. In Essen steht dazu nichts, die Regel gehört in die Erklärung zur Automatik. Sie kommt aus dem gemeinsamen Kern (1.24.0) als byte-gleiche Kopie. Baut auf PR #108
auf. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Bestellkern 1.23.1 übernehmen (PR #108)

**29.12.2026** · Folge des Auftrags „Wir machen nachher 2“ aus LunchLoop PR #77: Das nachgebaute MensaMax in den gemeinsamen Tests verhält sich jetzt wie das echte (Aufbau der Seite, Bestellen und
Abbestellen, Frist, geschlossene Tage, abgerissene Verbindung). homebase übernimmt den Kern 1.23.1 als byte-gleiche Kopie. Es ändern sich nur Tests, Versionsnummer und Doku, die App bleibt
unverändert. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## „Bleibt zuhause“ und Essen gleich miterledigen, erledigt (PR #107)

**28.12.2026** · Rückmeldung des Nutzers: Der Ausnahmegrund „Krank / bleibt zu Hause“ soll nur „Bleibt zuhause“ heißen, krank passt in die Notiz. Beim Eintragen soll ein unbekannter
Essensstand nicht erst zu klären sein: homebase liest die betroffenen Tage und bestellt gleich ab oder nach dem Löschen wieder, danach steht da, was geklappt hat und was nicht. Ist der
Stand aktuell, zeigt die Vorschau Einzelheiten oder dass nichts zu tun ist. Der Bestellkern bleibt unverändert. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Kurze Meldungen und Glocke mit Mitteilungen, erledigt (PR #106)

**28.12.2026** · Rückmeldung des Nutzers: Nachrichten wie „Bestellung erledigt“ sollen nichts überlagern, bis man sie wegklickt; dafür vielleicht ein Mitteilungscenter. Nach einem Entwurf mit
Bildern hat er „Ja, mit Glocke bauen“ gewählt: eine kurze Meldung, die von selbst verschwindet (gemeinsamer Kern, LunchLoop PR #75, Kern 1.23.0), und eine Glocke im Kopf mit den Mitteilungen der
letzten 30 Tage. Baut auf PR #105 auf. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Ausrichtung und Abstände aller Fenster (PR #105)

**27.12.2026** · Rückmeldung des Nutzers zu „Auswahl aufheben?“ am Handy: Der Abstand unter dem Titel ist zu groß, der über den Knöpfen zu klein, das Kreuz neben „Abbrechen“ wohl überflüssig.
Alle anderen Fenster sollen ebenso geprüft werden. Die Regeln stehen in `DESIGN.md`. Der gemeinsame Teil kommt aus LunchLoop (Kern 1.22.1) als byte-gleiche Kopie, die übrigen Fenster folgen
hier denselben Regeln. Baut auf PR #104 auf. Nur Oberfläche, Simulator und erfundene Daten, kein Merge durch Claude.

## Stand von Abruf und Bestellung überall sichtbar, erledigt (PR #104)

**27.12.2026** · Wunsch des Nutzers: Die Statusanzeige beim Abrufen, Bestellen und Abbestellen soll komprimiert überall sichtbar sein, auch beim Scrollen in Essen. Nach zwei
Entwürfen hat er den Kreis statt einer Zeile gewählt: Er steht neben dem Abrufknopf (Nachtrag des Nutzers), schwebt sonst unten rechts und klappt beim Antippen die große Leiste mit „Abbrechen“ auf, auch am Küchentablet.
Er kommt aus dem gemeinsamen Kern (LunchLoop PR #71 und #72, Kern 1.21.1), homebase übernimmt ihn als byte-gleiche Kopie. Übersicht, Tag und Woche laden dabei nach jeder gelesenen Woche neu. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Erinnerung am Vorabend, Krank melden und Essen abbestellen in einem Schritt, erledigt (PR #103)

**27.12.2026** · Auftrag des Nutzers („Setze 1 und 2 um“) nach sechs Vorschlägen für Regeln, die Kalender, Essen und Ausnahmen verbinden. **1:** Ist für morgen Bringen, Abholung
oder Essen offen, bekommen beide Eltern am Vorabend eine Pushnachricht ohne Namen, bei einer früheren Essensfrist entsprechend früher. **2:** Die Vorschau von „Krank“ und „Isst
nicht mit“ enthält „Essen gleich abbestellen“ mit Tagen und Frist; eine Bestätigung gilt für beides. Der Bestellkern bleibt unverändert. Nur Simulator und erfundene Daten,
kein Merge durch Claude.

## Tage schon während des Vorgangs aktualisieren, erledigt (PR #102)

**27.12.2026** · Frage des Nutzers, ob sich beim Abrufen und Bestellen die Tage schon währenddessen richtig anzeigen lassen, und sein „Ja“ zum Vorschlag: Beim Abrufen erscheint
jede Woche, sobald sie gelesen ist. Beim Bestellen und Abbestellen wechseln die Tage, sobald MensaMax ihre Woche bestätigt, auch in Heute, Tag und Woche. Umgesetzt im gemeinsamen
Kern (LunchLoop PR #70, Kern 1.20.0), homebase übernimmt ihn als byte-gleiche Kopie. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Markierung am „i“ und Abstände in „Quellen“, erledigt (PR #101)

**27.12.2026** · Rückmeldung des Nutzers: Beim Überfahren eines „i“ ist die Markierung viel zu groß, und in Profil → Quellen stimmen die Abstände von Knöpfen und Feldern nicht.
Die Markierung ist jetzt ein kleiner Kreis um das Symbol, die Berührungsfläche bleibt. Quellen bekommt Abstände und Knöpfe nach `DESIGN.md`. Nur Oberfläche und erfundene
Daten, der Bestellkern bleibt unverändert, kein Merge durch Claude.

## Fortschritt beim MensaMax-Abruf, erledigt (PR #100)

**27.12.2026** · Frage des Nutzers nach dem Fortschritt beim Abrufen und sein „ja, in lunchloop und homebase“: Während MensaMax gelesen wird, zeigt Essen Kind, Woche, Balken
und „Abbrechen“, auch nach dem erneuten Öffnen. Dazu endet die Pause „MensaMax hat seine Seite geändert“ künftig auch, wenn die gelesene Woche keine änderbaren Tage mehr hat.
Umgesetzt im gemeinsamen Kern (LunchLoop PR #69, Kern 1.19.0), homebase übernimmt ihn als byte-gleiche Kopie. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Doppelt laufende Browsertests entfernen, erledigt (PR #99)

**26.12.2026** · Auftrag des Nutzers („Entferne sie“) nach einem Hinweis aus dem Review von PR #98: 31 Browsertests liefen je Durchgang zweimal, weil `tests/test_push.py` und
`tests/test_entfaellt.py` ganze Testklassen aus anderen Testmodulen importierten. Jeder Test läuft jetzt einmal, ein neuer Test verhindert die Wiederholung. App und Bestellkern
bleiben unverändert. Kein Merge durch Claude.

## Schnellere CI, erledigt (PR #98)

**26.12.2026** · Frage des Nutzers, ob Tests und CI schneller gehen, und sein „Ja“ zum Vorschlag: Die Browsertests laufen auf vier Rechnern mit je drei Prozessen, und 78
Browsertests zum Bestellen, die inhaltlich gleich im gemeinsamen Kern stehen (`tests/kern/`), laufen nur noch einmal. App und Bestellkern bleiben
unverändert. LunchLoop folgt demselben Weg (LunchLoop PR #68). Kein Merge durch Claude.

## Flüssiger Wechsel zwischen den Bereichen, erledigt (PR #97)

**26.12.2026** · Rückmeldung des Nutzers: Der Wechsel von einem Bereich zum anderen dauert zu lange und lädt jedes Mal kurz. Übersicht, Essen und Ausnahmen stehen
künftig sofort da und lesen den Stand gleich danach neu (`homebase/static/app.js`, „Vorrat“). Der Bestellkern bleibt unverändert. Nur Simulator und
erfundene Daten, kein Merge durch Claude.

## Datumszeile der Übersicht wie in Essen, zwei Kästen in Essen, erledigt (PR #95)

**26.12.2026** · Rückmeldung des Nutzers vom Handy, Entwurf bestätigt („Passt so“): (1) Die Datumszeile der Übersicht sieht aus wie der Zeitraum in Essen, gleich hoch und an
derselben Stelle; auch der Abrufknopf oben ist derselbe. (2) In Essen sind Zeitraum und Auswahl zwei getrennte Kästen: ganz unten der Zeitraum, knapp darüber die
Auswahl. Umgesetzt im gemeinsamen Kern (LunchLoop PR #67, `kern-v1.18.0`), homebase übernimmt ihn als byte-gleiche Kopie. Nur Simulator und erfundene
Daten, kein Merge durch Claude.

## Nächtliche Windows-Tests reparieren, erledigt (PR #93)

**26.12.2026** · Freigabe des Nutzers („Ja“) auf die Frage, ob die Ursache der roten Windows-Nachtläufe vom 25. und 26.12. gesucht und behoben werden soll. Drei Ursachen: Beim Speichern
vieler Wochen auf einer langsamen Platte kam keine andere Anfrage an die Datenbank („database is locked“, `homebase/speicher.py`); ein Test verlangte am Handy noch 44 px statt
der seit 24.12. geltenden 36 px; ein Test wartete nicht auf das Ende des Ladens. Dazu zwei Funde nach der Übernahme von PR #92: Am PC klappte „Stand“ auch bei ruhender Maus auf und verdeckte die Woche
(`homebase/static/app.js`), und zwei Tests prüften, bevor Fenster und Kalender fertig aufgebaut waren. Sonst bleibt alles unverändert. Nur erfundene Daten, kein Merge durch Claude.

## Neues Logo „Licht an“, erledigt (PR #94, #96)

**26.12.2026** · Auftrag des Nutzers („Überleg dir dann nochmal für homebase ein cooles logo“), Auswahl unter zehn Entwürfen („Nimm einfach A“): Ein weißes h als Haus,
in dessen Tür Licht brennt, ersetzt das einfache „h“ in der Kopfzeile, im Browser-Tab und als App-Symbol auf Handy und Tablet. Nur Oberfläche, kein Merge durch Claude.

Teil 2 (PR #96), Wunsch des Nutzers vom 26.12.2026, 13:30 Uhr („In der app sollte es oben links aber auch noch passen oder?“): Das Logo steht auch am Handy
oben links neben dem Titel, dazu groß auf der Anmeldeseite.

## Übersicht und Ausnahmen an Essen angleichen, erledigt (PR #92)

**26.12.2026** · Auftrag des Nutzers nach vier Entwurfsrunden („Ja, mach es so“): Ausnahmen und Übersicht sollen so aussehen und sich so bedienen lassen wie
Essen. Alles in einem PR (Entscheidung vom 26.12.2026), der gemeinsame Kern vorher in einem eigenen PR in LunchLoop: (1) Ausnahmen: Liste zuerst, Eintragen, Vorschau und Löschen als Fenster, Filter wie in Essen, Zeichen je Kind. (2) Übersicht:
Datumszeile am Handy unten mit aufklappbarem Kalender und einem Knopf Tag/Woche in fester Breite, ein Zeichen je Kind, einheitlicher Abrufknopf. (3) Essen:
Datumszeile am Handy unten, im gemeinsamen Kern (zuerst LunchLoop). (4) Essen beginnt mit der Woche der
Übersicht, ohne Wahl mit der laufenden, und zeigt zwölf Wochen (Wunsch vom 26.12.2026, 11:21 Uhr). Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Pushnachrichten, erledigt (PR #91)

**26.12.2026** · Auftrag des Nutzers („Schaffe die möglichkeit, pushnachrichten zu schicken“), nachdem er wissen wollte, welche Tage einer Bestellung nicht geklappt
haben. homebase schickt Eltern auf eingeschaltete Geräte eine Nachricht, auch bei geschlossener App ([`docs/push.md`](push.md)): Anzahl und Datum der Tage, die nicht
geklappt haben oder nicht bestätigt sind, auch bei der automatischen Bestellung. Der Bestellweg und das Anhalten der Reihe bleiben unverändert. Erinnerungen
(Etappe D) sind ein eigener, späterer Auftrag. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Weitere Bestellungen einreihen (Bestellkern 1.16.0), erledigt (PR #90)

**25.12.2026** · Auftrag des Nutzers („Starte auch das einreihen“): Während eine Bestellung läuft, lassen sich weitere abschicken. Sie warten auf dem Server,
starten von selbst nacheinander und werden vor dem Senden neu geprüft. Jede ist einzeln abbrechbar; nach einer fehlenden Bestätigung hält die Reihe an, nach
einem Neustart wird nichts nachgeholt. Umgesetzt ist das im gemeinsamen Bestellkern (LunchLoop PR #65, `kern-v1.16.0`), homebase übernimmt ihn als
byte-gleiche Kopie und bindet ihn an (Rechte, Familie, „Tag bearbeiten“, Essenssymbol). Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Fortschritt der Bestellung auch bei geschlossenem Fenster (Bestellkern 1.15.0), erledigt (PR #89)

**25.12.2026** · Rückmeldung des Nutzers: Wer Fenster oder App während einer größeren Bestellung schließt, sieht nur „Stand unbekannt“. Künftig zeigt Essen
eine Leiste mit Fortschritt und „Abbrechen“, auch nach dem erneuten Öffnen und auf anderen Geräten. Die Tage heißen überall „Wird bestellt“ oder „Wird
abbestellt“, bis MensaMax sie bestätigt. Umgesetzt ist das in der gemeinsamen Bestelloberfläche (LunchLoop PR #64, `kern-v1.15.0`), homebase übernimmt sie als byte-gleiche
Kopie und passt Heute, Tag und Woche an. Weitere Bestellungen einreihen (Warteschlange) ist ein eigener, späterer Auftrag. Nur Simulator und erfundene
Daten, kein Merge durch Claude.

## Filter in Essen beim Neuladen behalten, erledigt (PR #88)

**25.12.2026** · Rückmeldung des Nutzers: Beim Aktualisieren der Seite verliert Essen die eingestellten Filter. Zeitraum, Kinder und Wochentage bleiben
jetzt erhalten, bis der Tab geschlossen wird oder man sich abmeldet (`homebase/static/essen-neu.js`). Angehakte Tage gehören nicht dazu. Der gemeinsame
Bestellkern bleibt unverändert. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Vorschau ohne „außerhalb“, kürzere Leiste (Bestellkern 1.14.0), erledigt (PR #87)

**25.12.2026** · Rückmeldung des Nutzers am Handy: Die Bestellvorschau soll nicht unterscheiden, ob gewählte Tage gerade zu sehen sind, und der Hinweis
„außerhalb“ in der Auswahlleiste ist missverständlich. Die Unterscheidung in der Vorschau entfällt; in der Leiste steht „✓ 10 (3)“, in Klammern die gewählten
Tage, die gerade nicht zu sehen sind. Umgesetzt ist das in der gemeinsamen Bestelloberfläche (LunchLoop PR #62, `kern-v1.14.0`), homebase übernimmt sie als
byte-gleiche Kopie. Kein Eingriff in den Bestellweg. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Karussell beim Wischen (Bestellkern 1.13.0), erledigt (PR #86)

**25.12.2026** · Entscheidung des Nutzers unter drei Animationen: Beim Wischen dreht sich der Nachbar wie auf einem Würfel schon beim Ziehen mit
herein, überall gleich. In Essen kommt das aus der gemeinsamen Bestelloberfläche (LunchLoop PR #60, `kern-v1.13.0`), in Tag, Woche, Tagesleiste und
Monatskalender aus `karussell` und `handyWischen` in `homebase/static/app.js`. Nachbartage und -wochen werden dafür kurz vorgeladen (nur im
Arbeitsspeicher). Der Wochenrhythmus im Profil behält seine bisherige Bewegung, weil dort Eingaben stehen. Mit demselben Kern kommen das kürzere Guthaben und die
rollenden Zahlen in der Bestellvorschau (Kern 1.12.1, LunchLoop PR #61). Kein Eingriff in den Bestellweg. Nur Simulator und
erfundene Daten, kein Merge durch Claude.

## Zeitraum durch Wischen blättern (Bestellkern 1.12.0)

**24.12.2026** · Wunsch des Nutzers: In der Essen-Übersicht soll Wischen nach links und rechts den Zeitraum weiter- oder zurückblättern, mit Animation. Umgesetzt
ist das in der gemeinsamen Bestelloberfläche (LunchLoop PR #59, `kern-v1.12.0`), homebase übernimmt sie als byte-gleiche Kopie. Kein Eingriff in den
Bestellweg. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Kompakte Bestellvorschau (Bestellkern 1.11.0)

**24.12.2026** · Rückmeldung des Nutzers am Handy: Die Vorschau zum Bestellen soll kompakter und übersichtlicher sein. Er hat Entwurf B gewählt: dieselbe Wochenliste
wie in der Essen-Ansicht, nur mit den gewählten Tagen, dazu Kosten, Guthaben und Abweichungen. Umgesetzt ist das in der gemeinsamen Bestelloberfläche (LunchLoop
PR #58, `kern-v1.11.0`), homebase übernimmt sie als byte-gleiche Kopie. Kein Eingriff in den Bestellweg. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Offene App lädt sich nach einem Update selbst neu, erledigt (PR #83)

**24.12.2026** · Rückmeldung des Nutzers vom Handy: Nach dem Update auf dem Server erschien in der noch offenen App die ganz alte Essen-Ansicht. Das alte
Programm lief im Arbeitsspeicher weiter und deutete den entfallenen Schalter als „aus“; der Hinweis auf die neue Version war aus dem Bild gescrollt. Die App
lädt sich deshalb in Übersicht und Essen selbst neu, sobald dabei nichts verloren geht (`pwa.md`, „Updates“). Nur Oberfläche, Simulator und erfundene
Daten, kein Merge durch Claude.

## Versuch der Anmeldung für die Android-App vorbereiten (PR #84)

**24.12.2026** · Der Nutzer hat ADR 0009 im Home-Lab-Repo (kleine Android-App für die Widgets) angenommen und die Vorbereitung des Versuchs
beauftragt (Schritt 1). Dazu gehören eine Testversion der App (`android/versuch/`), die nur Anmelden, Abrufen und Erneuern über Cloudflare
prüft, und die Gegenstelle `/api/app/versuch` am externen Eingang hinter `HOMEBASE_ACCESS_APP_AUD`, standardmäßig aus und nur mit
Beispieldaten. Aufbau und Abbau beschreibt die Anleitung im Home-Lab-Repo. Änderungen bei Cloudflare gibt der Nutzer gesondert frei. Widgets,
Kopplung der Geräte und Bestellen gehören nicht dazu. Kein Merge durch Claude.

## Doppeltes nach dem gemeinsamen Kern entfernen (Arbeitspaket 6, Teil 2), erledigt (PR #82)

**24.12.2026** · Abschluss der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](gemeinsamer-bestellprozess.md), nachdem die alte Essen-Ansicht
entfernt ist. Die Weiterleitungen auf den alten Pfaden (`homebase/buchen.py`, `automatik.py`, `quellen/mensamax.py` …) entfallen; App und Tests nutzen den
Kern direkt. Dazu fallen zwei ungenutzte CSS-Regeln und ein veralteter Satz in `DESIGN.md` weg. Kern (1.10.1) und Verhalten bleiben unverändert. Kein Merge
durch Claude.

## Alte Essen-Ansicht entfernen (Arbeitspaket 6, Teil 1), erledigt (PR #81)

**24.12.2026** · Freigabe des Nutzers nach dem Ausprobieren der neuen Ansicht. Die alte Essen-Ansicht und der Schalter `HOMEBASE_ESSEN_NEU` entfallen. Mit
echten Daten gibt es unter Organisieren → Essen nur noch die gemeinsame Bestelloberfläche, mit Beispieldaten einen Hinweis. Einzelne Essen gehen weiter
über „Tag bearbeiten“ und das Essenskürzel. Dazu steht am Handy klein die Zahl der Wochen beim Zeitraum (LunchLoop PR #56, `kern-v1.10.1`). Danach folgen
der Schalter im Home-Lab-Repo und die Weiterleitungsmodule in eigenen PRs. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Kleinere Bedienung am Handy (Bestellkern 1.10.0), erledigt (PR #79)

**24.12.2026** · Rückmeldung des Nutzers: Die Leiste zum Bestellen und überhaupt alle Knöpfe am Handy sind zu groß. Er hat aus einem Entwurf mit Bildern
„Stufe 2“ gewählt; die Zahlen je Kind in der Leiste bleiben, Zeitraum und „noch nicht bestellbar“ entfallen dort. Der Zeitraum bleibt beim Scrollen oben
stehen (gemeinsame Bestelloberfläche, LunchLoop PR #55, `kern-v1.10.0`). PC und Küchentablet bleiben unverändert. Kein Eingriff in den Bestellweg. Nur
Simulator und erfundene Daten, kein Merge durch Claude.

## Gleiche Kopfzeile und neue Fußleiste am Handy (Bestellkern 1.9.0), erledigt (PR #78)

**24.12.2026** · Rückmeldung des Nutzers: Am Handy sieht die Kopfzeile in jedem Bereich anders aus, die von „Organisieren“ ist groß. Er hat einen Entwurf
mit Bildern freigegeben: unten Übersicht, Essen, Ausnahmen und Profil statt „Organisieren“, überall dieselbe flache Kopfzeile, „Heute“ nur, wenn etwas
anderes zu sehen ist. Der kurze Abrufstand („Stand 06:56“) kommt aus der gemeinsamen Bestelloberfläche (LunchLoop PR #54, `kern-v1.9.0`). PC und
Küchentablet bleiben unverändert. Kein Eingriff in den Bestellweg. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Zeitraum in der Wochenliste wählen (Bestellkern 1.8.0), erledigt (PR #77)

**23.12.2026** · Rückmeldung des Nutzers nach dem Ausprobieren: In der Wochenliste ließen sich mehrere Wochen nur Tag für Tag wählen, und „Heute“ fehlte.
Entscheidung: Bedienung wie vorher mit Kalender, Wochenzahl, Pfeilen, „Heute“ und Filtern, nur ohne Detailtafel. Umgesetzt ist das in der gemeinsamen
Bestelloberfläche (LunchLoop PR #53); homebase übernimmt `kern-v1.8.0` als byte-gleiche Kopie und passt Einstiege und Prüfung nach einer Ausnahme an.
Sichtbar ist es nur mit `HOMEBASE_ESSEN_NEU`. Kein Eingriff in den Bestellweg. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Kein Fehlalarm der Seitenprüfung in der Weihnachtswoche (Bestellkern 1.7.1), erledigt (PR #76)

**23.12.2026** · homebase meldete „MensaMax hat seine Seite geändert“ und sperrte Bestellen, Abbestellen und Automatik für alle Wochen, vermutlich nur weil
die Weihnachtswoche keine Knöpfe mehr zeigt. Behoben ist das im gemeinsamen Bestellkern (LunchLoop PR #52): Vergangene Tage zählen nicht mehr mit, einzelne
Wochen ohne Knöpfe sperren nicht mehr alles, und die Meldung nennt die Woche. Bei einer echten Seitenänderung bleibt der Stopp. homebase übernimmt
`kern-v1.7.1` als byte-gleiche Kopie und berichtigt die Anleitung zur Pause. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Farbe und Foto je Kind einstellen (Bestellkern 1.7.0), erledigt (PR #75)

**23.12.2026** · Entscheidung des Nutzers: Die Kinder sollen sich in der Essen-Ansicht leichter unterscheiden lassen. Eltern stellen je Kind eine Farbe und
ein Foto unter Profil → Familie ein. Fotos liegen nur im Datenordner auf dem eigenen Server, auch das Küchentablet zeigt sie, ändern können sie nur Eltern.
Prüfung, Zeichen und Felder kommen aus dem gemeinsamen Bestellkern (LunchLoop PR #51), homebase übernimmt `kern-v1.7.0` als byte-gleiche Kopie. Sichtbar ist
beides nur mit `HOMEBASE_ESSEN_NEU`. Kein Eingriff in den Bestellweg. Nur Simulator und erfundene Daten und Bilder, kein Merge durch Claude.

## Nur noch die Wochenliste in der Essen-Ansicht (Bestellkern 1.6.0), erledigt (PR #74)

**23.12.2026** · Entscheidung des Nutzers nach dem Ausprobieren am Handy: Weil homebase keine Menüwahl hat, ersetzt die Zwölf-Wochen-Übersicht die
Detailtafel. Gericht, Preis und Hinweise erscheinen beim Antippen der Woche. Heute, Auswahl und Kinder sind klar zu unterscheiden, der Hinweis auf einen
fertigen Auftrag bleibt beim Scrollen sichtbar (Fund aus dem Review von PR #73). Umgesetzt ist das in der gemeinsamen Bestelloberfläche (LunchLoop PR #50);
homebase übernimmt den freigegebenen Bestellkern `kern-v1.6.0` als byte-gleiche Kopie und stellt die Einstiege aus Tag, Woche und Ausnahmen um. Stand in
[`docs/bestellkern-abgleich.md`](bestellkern-abgleich.md), Abschnitt 5.12 (wortgleich in LunchLoop). Die alte Ansicht und der Schalter bleiben
(Paket 6 folgt erst nach Freigabe). Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Hinweise oben in „Tag“, erledigt (PR #72)

**23.12.2026** · „Heute“ sammelt ganz oben alle offenen Punkte von heute und den nächsten sieben Tagen (Abholung, Bringen, Termine in der
Betreuungszeit, Essen) mit Frist, Aktion und Quelle. Der Server liefert sie als `feed` in `/api/tag` nach denselben Regeln und Rechten wie am
Tag selbst; die Liste ist die Grundlage für ein späteres Android-Widget. Neu ist der Hinweis „Essen noch bestellt“ mit „Abbestellen“, solange die Frist
läuft. Am Bestellweg ändert sich nichts. Wetter, Energie und die Android-App gehören nicht dazu. Nur Simulator und erfundene Daten, kein
Merge durch Claude.

## Kompakte Essen-Ansicht am Handy (Bestellkern 1.5.0), erledigt (PR #73)

**23.12.2026** · Rückmeldung des Nutzers nach dem Ausprobieren am Handy: Filter und Zeitraum zusammenklappen, die Aktionsleiste viel kleiner und schwebend, die
Kästchen moderner, übersichtlicher und kompakter. Umgesetzt ist das in der gemeinsamen Bestelloberfläche (LunchLoop PR #49). homebase übernimmt den
freigegebenen Bestellkern `kern-v1.5.0` als byte-gleiche Kopie und setzt die Leiste über die eigene Navigation. Stand in
[`docs/bestellkern-abgleich.md`](bestellkern-abgleich.md), Abschnitt 5.12 (wortgleich in LunchLoop). Die alte Ansicht und der Schalter bleiben
(Paket 6 folgt erst nach Freigabe). Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Bestellkern 1.4.3 übernehmen, erledigt (PR #71)

**22.12.2026** · Vor dem Einschalten der neuen Essen-Ansicht übernimmt homebase den freigegebenen Bestellkern `kern-v1.4.3` aus LunchLoop als
byte-gleiche Kopie: Bewegungen beim Bestellen (1.4.0), Betreuungstage am Wochenende in der Zwölf-Wochen-Übersicht (1.4.1), die Rückfrage, die
sich am Handy wegziehen lässt (1.4.2), und das Schließen der Fenster in älteren Browsern (1.4.3). Eigene Übergangslösungen in homebase entfallen; am Küchentablet bleiben alle Fenster in der Mitte. Stand in
[`docs/bestellkern-abgleich.md`](bestellkern-abgleich.md), Abschnitt 5.11 (wortgleich in LunchLoop). Der Schalter `HOMEBASE_ESSEN_NEU` bleibt
standardmäßig aus. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Neue Essen-Ansicht in homebase einbauen (Arbeitspaket 5), erledigt (PR #67)

**22.12.2026** · Fünftes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](gemeinsamer-bestellprozess.md): homebase übernimmt
den Bestellkern 1.3.0 mit der gemeinsamen Bestelloberfläche (`homebase/static/bestellung/`) als byte-gleiche Kopie und zeigt sie unter
Organisieren → Essen, wenn `HOMEBASE_ESSEN_NEU=ein` gesetzt ist. Ohne den Schalter bleibt die bisherige Ansicht unverändert; er ist auch der
Rückweg. Ohne Menüwahl. Der Familienplan steht als Planhinweis ohne Gründe an den Tagen; nach einer Ausnahme öffnet „Abbestellung prüfen“ die
Ansicht mit den betroffenen Tagen, und aus dem Essensfenster geht es zu mehreren Tagen und an dieselbe Stelle zurück. Stand in
[`docs/bestellkern-abgleich.md`](bestellkern-abgleich.md), Abschnitt 5.10 (wortgleich in LunchLoop). Nur Simulator und erfundene Daten,
kein Merge durch Claude.

## Moderne Bewegungen in der Oberfläche, erledigt (PR #68)

**22.12.2026** · Der Nutzer hat sieben Effekte an einer Demo ausprobiert und alle beauftragt („Baue alle effekte ein“). In homebase: gleitende Reiter, Menü aus
dem Knopf, Tag klappt aus der Woche auf, Fenster von unten am Handy (`homebase/static/app.js` und `app.css`, Regeln in `DESIGN.md`, Abschnitt „Bewegungen“).
Häkchen-Welle, rollende Zahlen und Fortschritt im Knopf entstehen in LunchLoop (Bestellkern 1.4.0); homebase übernimmt sie nach Arbeitspaket 5 mit dem Kern.
Bestellweg, Rechte und Daten ändern sich nicht. Nur Beispieldaten, kein Merge durch Claude.

## homebase auf den gemeinsamen Bestellkern umstellen (Arbeitspaket 3), erledigt (PR #63, #64, #65)

**21.12.2026** · Drittes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](gemeinsamer-bestellprozess.md), Plan in
[`docs/bestellkern-abgleich.md`](bestellkern-abgleich.md), Abschnitt 5: homebase übernimmt den Bestellkern aus LunchLoop als
byte-gleiche Kopie (`homebase/bestellkern/`, `tests/kern/`, geprüft von `scripts/kern_abgleich.py`). Die eigenen Module für Lesen,
Vorschau und Buchen werden Weiterleitungen auf den Kern, der Familienplan wird Plan-Haken, und die Steuerung der Aufträge kommt als
gemeinsame Klasse in den Kern, statt doppelt zu entstehen. Neu im Server: ungelesene Tage in einem Durchgang, Bestellen und
Abbestellen in einem Zug und „Bestellung abbrechen“. homebase bekommt keine Menüwahl: Es bestellt nur „Tagesessen Kita“, der Server
lehnt ein Menü je Tag ab. Die Oberfläche bleibt in diesem Paket unverändert (neue Ansicht: Paket 5). Rückweg ist der Rückfallstand
aus PR #63. Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Stand von Arbeitspaket 2 festhalten, erledigt (PR #61, #62)

**20.12.2026** · Zweites der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](gemeinsamer-bestellprozess.md): Der gemeinsame
Bestellkern entsteht in LunchLoop (LunchLoop PR #38). In homebase ändert sich dabei kein Code; homebase übernimmt den Kern erst in Paket 3
und bekommt keine Menüwahl. Hier wird nur [`docs/bestellkern-abgleich.md`](bestellkern-abgleich.md) wortgleich mit LunchLoop
gehalten (neuer Abschnitt 5.7: Stand nach Paket 2 und Abweichungen vom Plan). Nur Simulator und erfundene Daten.

## Bestellprozess angleichen (Arbeitspaket 1), erledigt (PR #59, #60)

**20.12.2026** · Erstes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](gemeinsamer-bestellprozess.md): Unterschiede
zwischen homebase und LunchLoop vollständig analysieren und bereinigen. In homebase ändert sich dabei kein Code: Alle homebase-eigenen
Funktionen und Schutzmechanismen bleiben, Korrekturen gehen nach LunchLoop (LunchLoop PR aus demselben Auftrag). Verbleibende
Unterschiede mit Grund und der technische Plan für die Pakete 2 bis 6 stehen in [`docs/bestellkern-abgleich.md`](bestellkern-abgleich.md)
(wortgleich in LunchLoop). Nur Simulator und erfundene Daten.

**Nachtrag 20.12.2026** (Nutzer: „Ja, mache das.“): Die zwei Korrekturen aus dem Review von LunchLoop #37 gelten auch für homebase und
werden hier übernommen: Die Klick-Diagnose nennt Skript- und Konsolenfehler der Seite nur als Fehlerart aus einer festen Liste und zählt
gesendete Anfragen auch ohne Antwort; die Löschfrist entfernt Zeilen und Ergebnis eines Auftrags nur gemeinsam, wenn keine Zeile mehr offen
ist und seine letzte Änderung älter als ein Jahr ist (zweite Review-Runde von LunchLoop #37).

## Gemeinsamen Bestellprozess dokumentieren

**20.12.2026** · [Gemeinsamer Bestellprozess von Homebase und LunchLoop](gemeinsamer-bestellprozess.md) in beiden Projekten wortgleich hinterlegen und verlinken. Dieser Auftrag umfasst nur die Dokumentation. Die sechs Umsetzungspakete folgen gesondert.

## MensaMax-Grenze von acht auf zwölf Wochen anheben

**Auftrag vom 17.12.2026, abends** (Nutzer: „Wie melde ich die Kernänderung?“, „Ja“ zum homebase-PR; Rückmeldung aus LunchLoop PR #19): LunchLoop zeigt, liest und bestellt jetzt bis zu zwölf Wochen im Voraus. Dieselbe Grenze gilt künftig im MensaMax-Kern von homebase: `abruf.MENSAMAX_MAX_WOCHEN_VORAUS` 8 → 12 (Abruf „MensaMax abrufen“ bis 13 Wochen), `automatik.WOCHEN_MAX` 8 → 12 („Wie weit im Voraus“ 1 bis 12), `buchen.offene_wochen` bis zwölf Wochen, Auswahlfelder in der Oberfläche. Wochen, die MensaMax noch nicht zeigt, bleiben „Stand unbekannt“ und werden nie bestellt. Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Abbestellen nach Fristende: auf das Neuladen der Seite warten

**Auftrag vom 17.12.2026, nachts** (Nutzer: „Abbestellen nach Fristende funktioniert im echten MensaMax nicht“; die Meldung nach PR #53
nannte nur „showBitteWarten“, keine Anfrage und kein Fenster. Seitencode der echten Wochenseite im eingebauten Browser nur gelesen,
nichts angeklickt; zwei Screenshots des Nutzers): Der Knopf ruft `showBitteWarten();addMenu(…)`. addMenu färbt die Zelle sofort selbst
rot („tdSelected3“) und lädt die Seite dann mit der Aktion neu; erst die Antwort des Servers zeigt das Fenster „Meldung“. homebase hielt
die rote Zelle für das Ergebnis, lud die Woche neu und brach damit das Neuladen ab. Künftig wartet homebase nach einem Klick, bis eine
gestartete Seite tatsächlich neu geladen ist, auch nach „Ja“/„Nein“ in der Meldung. Die Diagnose nennt alle Funktionen des Klickskripts.
Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR, danach ein Vorschlag für LunchLoop.

## Abbestellen nach Fristende: was geschieht im Browser nach dem Klick?

**Auftrag vom 16.12.2026, spät** (Nutzer, Screenshot nach dem Deploy von PR #51: „Der Klick auf „Bestellen“ wurde ausgeführt. homebase
fand danach kein neues Fenster und keinen neuen Hinweis …“, dann „weiter“ und ein Screenshot aus MensaMax am PC, in dem die bekannte
Fristmeldung mit „Ja“/„Nein“ neben der Zelle erscheint): Die Fristmeldung erscheint im Browser von homebase offenbar gar nicht. Damit die
Ursache sichtbar wird, nennt die Meldung nach einem ausgeführten Klick zusätzlich die Klickskripte von Knopf und Zelle (nur
Funktionsnamen), die Anfragen der Seite danach (nur Methode, Dateiname, Status) und Skriptfehler der Seite (bereinigt). Nur zur Anzeige,
das Verhalten bleibt gleich. Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Abbestellen ohne Reaktion von MensaMax eingrenzen

**Auftrag vom 16.12.2026, abends** (Nutzer, Screenshot nach dem Deploy von PR #50: Abbestellen für den 17.12. bei beiden Kindern
weiterhin „keine Änderung“, ohne jeden Zusatz): homebase hat weder eine Rückfrage bestätigt noch einen neuen Hinweis gesehen. Damit die
Meldung zeigt, ob der Klick überhaupt ausgeführt wurde, nennt sie das (mit Aufschrift des Knopfs) bzw. den Grund des gescheiterten
Klicks (nur feste Texte), ob die Seite vorher lesbar war, und dass homebase nach einem ausgeführten Klick kein neues Fenster fand. Nach dem
Screenshot des Nutzers aus MensaMax (die bekannte Fristmeldung mit „Ja“/„Nein“ erscheint dort) liest die Diagnose zusätzlich alle
Rahmen der Seite, nicht nur den Inhaltsrahmen, und nennt den Rahmen. Nur zur Anzeige,
das Verhalten bleibt gleich. Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Ferienwoche mit mehreren Menüzeilen lesen

**Auftrag vom 16.12.2026** (Nutzer, nach derselben Meldung in LunchLoop: „prüfe auch direkt, ob das in homebase auch ein problem
wäre“): In den Weihnachts-Betriebsferien zeigt MensaMax je Tag „Keine Ausgabe“ in jeder Menüzeile (Kita-Essen und Tagesessen).
homebase erwartete genau eine Meldung je Tag und meldete deshalb „Seitenaufbau unbekannt“ mit Pause der Automatik. Künftig zählt die
Meldung der Kita-Zeile; weitere Meldungen müssen je einmal in anderen erkannten Menüzeilen stehen, sonst bleibt es bei „Seitenaufbau
unbekannt“. Nur erfundene Seiten und Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Abbestellen ohne erkannte Meldung nachvollziehbar machen

**Auftrag vom 16.12.2026** (Nutzer, Screenshot nach dem Deploy: „Rune: Nicht abbestellt – MensaMax zeigt nach dem Senden keine
Änderung (Frist, Guthaben oder Portalhinweis?)“ weiterhin, ohne „MensaMax fragte/zeigte“): homebase erkennt im echten MensaMax weder
Rückfrage noch Meldung. Damit die Ursache aus der Meldung selbst hervorgeht, liest homebase nach dem Klick sichtbare Fenster und
Hinweise der Seite nur zur Anzeige mit (`docs/mensamax-buchen.md`, Abschnitt 3); es klickt dabei nichts und ändert das Verhalten
sonst nicht. Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Ausnahme für beide Kinder eintragen

**Auftrag vom 15.12.2026** (Nutzer: „bei ausnahmen eintragen sollte man auch ‚beide‘ auswählen können, nicht nur ein Kind“):
Im Formular „Ausnahme eintragen“ ist „Wer?“ ein Kästchen je Kind, auch mehrere ankreuzbar (Nutzer: „eher so, dass die kinder
anklickbar sind? … checkboxen“). Eine Vorschau
und ein Speichern legen je Kind eine eigene, einzeln löschbare Ausnahme an, alle oder keine, und eine Wiederholung legt nichts doppelt
an. Nur Simulatoren und erfundene Daten. Abschluss als Draft-PR.

## Abbestellen nach der Bestellfrist ohne hinterlegte Fristen

**Auftrag vom 15.12.2026** (Nutzer, nach dem Merge von PR #46: „Ich kann immer noch nicht essen abbestellen, wenn die
bestellfrist bereits erreicht ist“, „Und wenn ich gar keine frist hinterlegt habe?“): Ohne hinterlegte Bestellfrist warnt
homebase erst, nachdem MensaMax nachgefragt hat; beim erneuten Öffnen fehlte die Warnung, und MensaMax bekam wieder „Nein“.
homebase merkt sich diese Nachfrage je Kind und Tag und warnt beim nächsten Abbestellen gleich mit „Trotzdem abbestellen“. Laut
Screenshot des Nutzers fand homebase die Rückfrage im echten MensaMax gar nicht („MensaMax zeigt nach dem Senden keine Änderung“):
Sie erscheint erst nach dem langsamen Neuladen der Seite; homebase wartet dafür jetzt bis zu 10 Sekunden. Nur
Simulatoren und erfundene Daten. Abschluss als Draft-PR.

## Essen schneller bestellen und abbestellen

**Auftrag vom 14.12.2026** (Nutzer, nach Tests mit echtem MensaMax: „Mache alles auf einmal“): „null“ unter Datenstand →
MensaMax beheben; der Abruf beim Datenstand soll die angezeigte Woche abrufen; Bestellen und Abbestellen auch bei unklarem
Stand direkt anbieten (homebase liest vorher selbst nach); ein Abruf-Knopf statt einem je Kind; für beide Kinder zugleich mit
einer Bestätigung („bist du sicher“ reicht); weniger Text im Fenster „Tag bearbeiten“ (kein „bei echtem MensaMax“, keine
fehlende Abbestellfrist); Organisieren → Essen kompakter. Die Ursache von „Nicht abbestellt: MensaMax zeigt nach dem Senden
keine Änderung“ wird getrennt geklärt (braucht einen Blick in MensaMax bzw. das Protokoll auf dem Server). Nur Simulatoren und
erfundene Daten. Abschluss als Draft-PR.

## Fixes und Seitencheck aus LunchLoop übernehmen

**Auftrag vom 09.12.2026** (Nutzer: „Ja, mache beides“ auf den Vorschlag, Fixes und Seitencheck aus LunchLoop nach homebase zu
übernehmen; „Kann alles in einen“): homebase und LunchLoop sollen nicht auseinanderlaufen. Übernommen werden die Fixes am
gemeinsamen MensaMax-Kern aus LunchLoop PR 2 (Prüfung der Bestätigungsfrage, Stopp des ganzen Laufs nach einer unbekannten
Frage) und aus LunchLoop PR 3 (Stand `409585d`) der Seitencheck mit Pause der Automatik und der Bestandsvergleich, angepasst an
homebase (Automatik-Lauf in `server.py`, Hinweise im Profil). Nur Simulatoren und erfundene Daten. Abschluss als Draft-PR.

## Familie und Zugänge in der App einrichten

**Auftrag vom 07.12.2026** (Nutzer, beim Einrichten der echten Daten auf dem Mini-PC: „und wieso geht das nun nicht über die
app? das ist hier doch mega umständlich...“, „das darf man auch über den Fernzugang...“): Familie und Quellen
(MensaMax-Kennwörter, Google-Verbindung) lassen sich auf dem Home-Lab-Server unter Profil → Familie und Quellen einrichten,
statt per SSH-Terminal, ausdrücklich auch über den Fernzugang. Grenzen: nur persönliche Elternzugänge, nie Küchentablet oder
gemeinsamer Eltern-Code; nur verschlüsselt; Kennwörter nur schreiben, nie anzeigen; Google mit dem Kopierschritt der Adresse
`127.0.0.1` in der App. Der Windows-PC bleibt bei „nur am PC selbst“. Kein Zugriff auf den Server, echte Konten oder
Zugangsdaten durch Agents. Abschluss als Draft-PR.

## Essen automatisch wöchentlich bestellen

**Auftrag vom 07.12.2026** (Nutzer: „einen automatismus einbauen, dass du eben automatisch einmal die Woche für die Woche in
bspw. 4 Wochen das Essen buchst“; „Erstelle dazu bitte auch eine Konfiguration in den Einstellungen. Also ob der Automatismus
laufen soll und ggf. wie weit im Voraus“): Einmal je Woche, ab Montag 6:30 Uhr, bestellt homebase die Woche in einigen Wochen
bei MensaMax, nur an Tagen mit Kita und Essen laut Wochenrhythmus ohne Ausnahme. Nur bestellen, nie abbestellen; derselbe
geprüfte Buchungsweg wie von Hand; Preisgrenze je Essen; Ergebnis im Profil sichtbar. Einstellung im Profil (an/aus, 1 bis 8
Wochen im Voraus, Preisgrenze), standardmäßig aus, wirkt nur mit `HOMEBASE_BUCHEN=ein`. Die Dauerbestellung von MensaMax wird
nicht genutzt. Details: [`docs/mensamax-buchen.md`](mensamax-buchen.md) Abschnitt 7. Nur Simulatoren und erfundene Daten.
Abschluss als Draft-PR.

## Umstellung auf Echtbetrieb

**Auftrag vom 07.12.2026** (Nutzer: „Auf dem Mini-Rechner ist alles eingerichtet und auf dem Handy läuft es auch. Ich möchte
nun direkt mit Echtdaten weitermachen, und zwar direkt alles, was geplant ist, inklusive MensaMax-Buchungen“): homebase auf dem
Home-Lab-Server ist Betriebsweg; der Windows-Prototyp wird Rückweg. Echtes Buchen schaltet der Nutzer selbst ein
(Home-Lab-Repo, `docs/anleitungen/homebase-echte-daten.md` Abschnitt 9) und macht die erste Buchung selbst. Offene Etappen aus
`docs/review-konzept.md` Abschnitt 7: Erinnerungen (Etappe D) kommen nach Entscheidung des Nutzers vom 07.12.2026 erst
später; „Abholung übernehmen“ gibt es schon über „Wer übernimmt?“ am Hinweis; der neutrale Outlook-Block (Etappe E) braucht
Schreibrechte am Google-Kalender und bleibt vorerst draußen. Kein Zugriff auf den Server,
echte Konten oder Zugangsdaten durch Agents. Abschluss als Draft-PR.

## Volle Funktionen auf dem Küchentablet

**Auftrag vom 06.12.2026** (Nutzer): In der Dashboard-Ansicht ließen sich keine Ausnahmen anlegen und kein Essen bestellen.
Auf dem Tablet soll alles möglich sein, was auch die Eltern können; nur die Ansicht ist anders, am besten über einen Knopf
„Dashboard“. Umsetzung (Empfehlung, Entscheidung vom 07.12.2026 siehe `DEVELOPMENT_GUIDELINES.md` Abschnitt 1): Das
Küchentablet behält seinen Gerätecode und darf im Alltag alles wie Eltern (Ausnahmen, Essen bestellen und abbestellen,
Termine umplanen, Abrufen); Titel privater Termine, private Gründe der Erwachsenen, Familie, Quellen, Einstellungen,
Wochenrhythmus und Codes bleiben bei den Eltern. Der Knopf „Dashboard“ schaltet die große Küchenansicht je Gerät ein und
aus. Abschluss als Draft-PR.

## Echte Daten auf dem Home-Lab-Server (Schritt 6, ADR 0007)

**Auftrag vom 06.12.2026** (Nutzer: „mach das“ zu den Schritten 5 bis 7 aus ADR 0007 im Home-Lab-Repo): homebase liest Google und
MensaMax auf dem Mini-PC, im Heimnetz hinter Traefik, auch vor dem Fernzugang. Umsetzung hinter dem Schalter `HOMEBASE_SERVER`
(standardmäßig aus): Startregel statt „nur localhost“ (Proxy, nur persönliche Codes, Zugangsdaten auf eigenem eingehängtem
Datenträger), Einrichtung der Zugänge per SSH (Google mit eingefügter Rückleitungsadresse), Zeitplan-Dienst (Google alle 10 Minuten,
MensaMax 6 und 14 Uhr, Sperre `abruf.allein`). `HOMEBASE_BUCHEN` bleibt aus; die erste echte Buchung macht der Nutzer. Fernzugang mit
echten Daten nur im Server-Betrieb. Details: [`docs/server-betrieb.md`](server-betrieb.md). Baut auf PR #15 (Fernzugang) auf.
Stack und Anleitung für den Umzug: Home-Lab-Repo (Schritt 7). Nur erfundene Daten und Simulatoren. Abschluss als Draft-PR.

## Anmeldung über Cloudflare Access (Fernzugang, Schritt 3)

**Auftrag vom 06.12.2026** (Nutzer: Konzept freigegeben, ADR 0007 im Home-Lab-Repo gemergt; „mache die Anpassung bitte in einer
neuen Session“): homebase bekommt einen zweiten, getrennten Eingang für den Zugriff von unterwegs über Cloudflare Tunnel und
Access. Er prüft den Access-Nachweis selbst (PyJWT, benannte Ausnahme von „nur Standardbibliothek“), ordnet die E-Mail einem
Elternprofil zu und kennt keine Code-Anmeldung. Abmelden beendet auch die Cloudflare-Sitzung. Offline-Stand am Fernzugang nur
nach Einschalten je Browser, gelöscht bei Ablehnung durch Cloudflare, erhalten bei 5xx. Dazu: Fehlversuche je Gerät hinter Traefik,
`Secure`-Cookie, offene Bestellaufträge auch bei ausgeschaltetem Buchen nur lesend klären. Alles hinter `HOMEBASE_ACCESS`,
standardmäßig aus; vorerst nur Beispieldaten. Details: [`docs/fernzugang.md`](fernzugang.md).

**Nicht in diesem Auftrag:** `cloudflared`-Stack und Docker-Netze (Schritt 4, Home-Lab), echte Daten auf dem Server (Schritt 6).

**Grenzen:** Nur Simulatoren und erfundene Daten; kein Zugriff auf Cloudflare, echte Konten oder Zugangsdaten. Abschluss als
Draft-PR mit Cross-Review-Schleife.

## Browser für MensaMax im Image (Schritt 5, ADR 0007)

**Auftrag vom 06.12.2026** (Nutzer: „mach das“ zu den Schritten 5 bis 7 aus ADR 0007 im Home-Lab-Repo): Echte Daten sollen
auf den Home-Lab-Server. Dieser Schritt bringt Playwright und den passenden Chromium ins Image (ohne Root, schreibgeschützt,
nur `/tmp` beschreibbar) und prüft Lesen, Bestellen und Abbestellen im Image gegen ein lokales Testportal. Version, Lizenz
und Größe: [`docs/server-browser.md`](server-browser.md). Der Server bleibt im Beispielbetrieb; echte Quellen folgen in
Schritt 6. Nur erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR.

## Letzten Stand offline anzeigen

**Auftrag vom 06.12.2026** (Nutzer): Ohne Netz soll die App den letzten Stand der Termine und Essensbestellungen zeigen, auf
allen Geräten (Entscheidung: die Vertraulichkeitsregel für Geräte wird dafür gelockert, weil der Zugriff auf ein Gerät ohnehin
Zugriff auf Kalender und Co. bedeutet). Der Stand steht nie als aktuell da: Zeitpunkt und „Offline“ als Text, Essen „Stand
unbekannt“, Aktionen gesperrt. Gelöscht beim Abmelden, bei 401 und nach 7 Tagen. Details: [`docs/pwa.md`](pwa.md). Baut auf
PR #11 auf. Abschluss als Draft-PR.

## homebase als PWA

**Auftrag vom 05.12.2026** (Nutzer: „Ja“ auf den Vorschlag): homebase lässt sich als App auf dem Startbildschirm
installieren (Manifest, Symbole, Service Worker). Nur die Oberfläche wird zwischengespeichert, nie Daten:
ohne Netz erscheint „Stand unbekannt“. Strategie „erst Netz“, damit nach einem Update keine alte Version hängen
bleibt. Details und Prüfschritte: [`docs/pwa.md`](pwa.md). Nicht enthalten: Push. Abschluss als Draft-PR.

## Profil aufräumen nachtragen

**Auftrag vom 03.12.2026:** Der Bereich „Profil“ war unübersichtlich: alle Formulare von Kindern,
Personen und Kalendern standen gleichzeitig offen, mit einem „Speichern“ ganz unten. Der Nutzer hat
den Vorschlag freigegeben:

- Unter-Reiter „Zugang / Familie / Quellen / Einstellungen“ wie in den anderen Bereichen
  (Küchentablet: nur Zugang).
- **Familie** als Liste mit Status als Text; jeder Eintrag hat eine eigene Seite mit eigenem
  „Speichern“. Kalender stehen bei der Person, der sie gehören; der Familienkalender unter
  „Gemeinsame Kalender“. Den Google-Kalender wählt man aus der Liste von Google, sobald verbunden.
- **Quellen:** Google verbinden und trennen, Überblick MensaMax. **Einstellungen** in Gruppen.

Der Server bleibt im Kern unverändert (gespeichert wird weiter die ganze Familie mit Prüfung des Stands);
neu ist die Oberfläche, im Server nur Hinweistexte und die Kennzeichnung `stand_veraltet` beim
Konflikt durch eine fremde Änderung (die Oberfläche lädt dann neu und behält die Eingaben). Dazu kommt
eine Prüfung der Google-Verbindung (Codex-Review): `/api/familie` und die Kalenderliste nennen je Google-Zugang eine
abgeleitete Kennung der Verbindung (nie die Verbindung selbst). Wird ein Kalender aus der Liste gewählt, sendet die
Oberfläche diese Kennung mit (`google_verbindungen`); der Server prüft sie in derselben Datenbanktransaktion, in der er
speichert, und lehnt bei einem inzwischen neu verbundenen Zugang mit 409 (`stand_veraltet`, `google_neu`) ab. Eine von Hand
eingetippte Kalender-ID wird nicht geprüft. Das saubere Beenden abgelehnter Anfragen
(zunächst hier für eine grüne CI ergänzt) kommt inzwischen mit der Basis (PR #20); dieser PR behält
nur den Regressionstest dazu. Baut auf PR #15 auf. Abschluss als Draft-PR.

**Nachtrag 04.12.2026:** PR #17 wurde in den Branch von PR #15 gemergt, nachdem PR #15 schon auf
`main` war; die Änderungen fehlten deshalb auf `main` und kommen mit diesem PR nach. Dazu der
liegengebliebene Fix aus Etappe B: Umplanen eines nicht vorhandenen Termins meldet einen Fehler.

## Kompakte persönliche Handyansicht

**Freigegebener Entwurf:** Persönliche Zugänge zeigen auf schmalen Geräten eigene Aufgaben
vor dem Tagesablauf, ohne zusätzliche Karte für morgen. Übersicht, Organisieren und Profil
stehen als Symbol und Kurzlabel unten. Die Tagesleiste lässt sich wischen oder mit Pfeilen
verschieben. Oben gibt es den direkten Wechsel zwischen Tag und Woche und einen
aufklappbaren Monatskalender. Rauten markieren Tage mit eigenen Änderungen.

Die Wochenansicht zeigt sieben antippbare Zeilen. Die Essenskürzel stehen neben
„Tagesablauf“. Eine vorhandene Endzeit steht unter der Startzeit ohne „bis“.
Ein farbiges Etikett nennt den Kalender. Rechneransicht und Küchentablet behalten ihre
Bedienung. Nur Beispieldaten, keine Freigabe für Betrieb oder Zugriff aus dem Netz.

## Persönliche Zugänge und Küchentablet

**Auftrag vom 03.12.2026:** Zwei persönliche Elternzugänge öffnen „Mein Tag“. Auf dem Handy
stehen eigene Bring- und Abholaufgaben, Änderungen sowie offene Punkte zuerst. Am Rechner
nutzt dieselbe Ansicht den zusätzlichen Platz. Der Gerätezugang zeigt Abholung und Essen
für heute und morgen. Der gemeinsame Eltern-Code endet bei der Umstellung.

Planung für beide Kinder bleibt über beide persönlichen Zugänge möglich. Der Server prüft
die Sitzungen und liefert private Erwachsenentermine nur an zugeordnete Personen. Auf dem
Küchentablet bleiben vertrauliche Details und schreibende Aktionen gesperrt. Einrichtung und
Abnahme mit Beispieldaten stehen in [Persönliche Zugänge](persoenliche-zugaenge.md).
Die Freigabe des Zugriffs aus dem Netz bleibt ein eigener Schritt.

## Image nach jedem Merge automatisch veröffentlichen

**Auftrag vom 03.12.2026** durch den Nutzer: Änderungen sollen nach dem Merge ohne Handarbeit auf
den Home-Lab-Server kommen. Entscheidung des Nutzers: **ganz automatisch ab Merge**, ohne
zusätzlichen Versions-PR im Home-Lab-Repo (dort ADR 0006, ersetzt den Update-Weg aus ADR 0005).

**Umsetzung:**

- Neuer CI-Ablauf `.github/workflows/image.yml`: startet, wenn „QA“ für einen Push auf `main` grün
  ist (kein manueller Start; wiederholt wird per „Re-run“), baut das Image, prüft es kurz
  (Startseite 200, API ohne Anmeldung 401) und legt es privat in der GitHub Container Registry ab:
  `:main-JJJJMMTT-<commit>` (Datum des Commits) als feste Version, danach `:main` als Kanal, dem der
  Server folgt.
- Rechte des Ablaufs: nur `contents: read` und `packages: write`, kein weiteres Secret.
- `:main` wird nur vorwärts verschoben (`.github/scripts/image-veroeffentlichen.sh`): Ein später wiederholter
  Lauf für einen älteren Commit lädt nur seine feste Version hoch und setzt den Kanal nicht zurück
  (Cross-Review Runde 1, Tests in `tests/test_image_veroeffentlichen.py`). Ein wiederholter Lauf für
  denselben Commit lässt `:main` ebenfalls stehen, sonst rollt der Server dieselbe Version neu aus
  (Review vom 04.12.2026). Eine schon veröffentlichte feste Version wird nicht neu hochgeladen,
  sondern für `:main` weiterverwendet; trägt `:main` keine Revision, bricht der Lauf ab, statt den
  Kanal zu überschreiben (zweites Review vom 04.12.2026). Ob ein Tag fehlt, entscheidet nur die
  Antwort der Registry auf das Manifest des Tags selbst (200 oder 404, alles andere bricht ab; Review vom
  04.12.2026: `docker manifest inspect` meldet auch ein fehlendes verlinktes Manifest als fehlenden Tag);
  ein Fehler beim Laden eines vorhandenen Images bricht ab.
- QA auf `main` läuft je Commit in einer eigenen Gruppe (`qa.yml`), damit kein Lauf den wartenden Lauf
  eines neueren Merges verdrängt (Review vom 04.12.2026).
- `DEVELOPMENT_GUIDELINES.md`: Auslieferung bestätigt; neue Regel, dass `main` jederzeit lauffähig
  bleibt und Datenformate ohne Handarbeit übernommen werden.

**Nicht in diesem Auftrag:** Betrieb auf dem Server (Home-Lab-Repo), Lesedienst auf dem Server
(MensaMax braucht weiter den Windows-PC), Aufräumen alter Image-Versionen.

**Grenzen:** Keine Zugangsdaten im Repo; der Ablauf nutzt nur das automatische `GITHUB_TOKEN`.
Abschluss als Draft-PR.

## Bestellen und Abbestellen bei echtem MensaMax (vorgezogene Etappe E)

**Auftrag vom 03.12.2026** (Entscheidung des Nutzers; Folge zu PR #10 bis #14, alle gemergt). Die Reihenfolge ist
bewusst geändert: Etappe E wird vor Etappe D (Erinnerungen/Push) umgesetzt. Diese Änderung bucht echtes Geld.

**Entscheidungen des Nutzers (03.12.2026):**

- homebase soll im Lesebetrieb Essen bei MensaMax **bestellen und abbestellen** können: Organisieren → Essen (einzelne Tage
  und längere Zeiträume), „Tag bearbeiten“ und per Tipp auf das Essens-Symbol eines Kindes.
- Der Windows-Prototyp „Familienmensa“ bleibt Betriebsweg, bis der Nutzer den Wechsel ausdrücklich beschließt. Echtes Buchen
  ist deshalb **separat einschaltbar** (`HOMEBASE_BUCHEN=ein`, nur mit `HOMEBASE_QUELLEN=echt`), standardmäßig aus; ohne
  Einschalten bleibt der Lesebetrieb unverändert (Aktionen 409). Prototyp und homebase sollen nicht gleichzeitig für dieselben
  Tage buchen.

**Umsetzung:** Ablauf, Zustände (geplant, gesendet, bestätigt, nicht gebucht, unklar) und Fehlerfälle in
[`docs/mensamax-buchen.md`](mensamax-buchen.md); Bedienung, Datensteckbrief und Prüfschritte für die erste echte Buchung in
[`docs/lesender-pilot.md`](lesender-pilot.md). Code: `homebase/quellen/mensamax.py` (`Portal.buchen_woche`, `buchen`),
`homebase/buchen.py` (Aktionsprotokoll, Nachlesen), `homebase/server.py`.

**Entscheidungen der Umsetzung (zur Prüfung im Review):**

1. Die Anfrage (`POST /api/essen/bestellen`) bleibt eine Anfrage, die bis zum Ergebnis läuft (wie im Simulator); geht die Antwort
   verloren, klärt die Oberfläche über die Kennung (`GET /api/essen/auftrag`), ein gleichzeitiges Erneut-Senden antwortet 202
   „läuft“. Höchstens 40 Essen je Auftrag.
2. Gesendet wird nur, was nach der bestätigten Vorschau unmittelbar vor dem Klick noch zu ihr passt (Ausgangszustand, Preis, ein
   eindeutiger Knopf, bekannter Seitenaufbau); der Zustand „gesendet“ wird vor dem Klick gespeichert. Ist der Zielzustand schon
   erreicht, wird nichts gesendet (kein Doppelklick auf einen Umschalter).
3. „Gebucht“ gilt nur, wenn MensaMax den Zielzustand nach dem Neuladen zeigt. Zeigt es ihn lesbar nicht, steht „nicht gebucht“
   mit Hinweis; ist die Seite nicht lesbar, „unklar“. Offene Tage zeigen „Stand unbekannt“.
4. Nach Neustart oder Verbindungsabbruch liest homebase offene Aktionen nur nach (nie erneut senden). Für Tage, die MensaMax nicht
   mehr zeigt (vergangene Wochen), bleibt die Aktion offen, bis sie in MensaMax geprüft ist.
5. Im Lesebetrieb sind nur Tage mit belastbarem Stand, Menüzelle mit Knopf und bekanntem Preis bestellbar; das Gericht darf noch fehlen (weit in der Zukunft steht in MensaMax nur „Tagesessen“, Bestellen geht trotzdem, Hinweis des Nutzers 03.12.2026). Ohne Menüzelle („kein Angebot“) ist kein Klick möglich (Simulator: wie bisher).

**Nicht in diesem Auftrag:** Erinnerungen/Push (Etappe D), Schreibzugriffe auf Kalender, doppelte Einladungen, Umplanen von
Terminen im Lesebetrieb.

**Grenzen:** Entwicklung und Tests nur gegen Simulatoren und eine lokale Testseite; **kein Zugriff auf echtes MensaMax, echte Konten
oder Zugangsdaten durch den Agenten**. Die erste echte Buchung macht der Nutzer selbst. Abschluss als Draft-PR; wegen echter
Buchungen wird ein Cross-Review (Codex) empfohlen.

## Abrufe beim Datenstand (Kalender, MensaMax, Zeitraum, Neu abrufen)

**Auftrag vom 03.12.2026** (Rückmeldung des Nutzers aus dem Test mit echten Daten; Folge zu PR #10, #11 und #13,
alle gemergt). Nur lesend, im Lesebetrieb, nur Eltern.

**Wünsche und Umsetzung:**

1. **Beide Abrufe an einer Stelle:** Im Datenstand-Fenster (oben rechts) stehen „Kalender abrufen“ (früher „Jetzt
   abrufen“) und „MensaMax abrufen“, je mit eigenem Lade- und Ergebnistext. Der MensaMax-Knopf unter Organisieren → Essen
   bleibt; beide Stellen nutzen denselben Baustein (gleiche Begriffe, gleicher Zustand, gleiche Auswahl).
2. **MensaMax-Zeitraum:** Auswahl 1, 2, 4 oder 9 Wochen ab der laufenden (Datenstand) bzw. angezeigten Woche (Essen). Die
   Grenze „laufende Woche + 8“ aus PR #13 bleibt (Begründung: Kitas veröffentlichen Pläne nur wenige Wochen im Voraus; ein
   größerer Bereich würde fast nur „Stand unbekannt“ erzeugen und lange dauern); der Server prüft auch die **letzte** Woche und
   kürzt nie stillschweigend. Fortschritt als Text („Kind 1 von 2, Woche 3 von 4“) aus dem Lesedienst, **Abbrechen** nach der
   gerade gelesenen Woche; nicht gelesene Wochen bleiben auf ihrem bisherigen Stand (kein „unbekannt“, kein „nicht bestellt“).
3. **Neu abrufen:** Neben „Mittagessen prüfen“ / „Stand unbekannt“ (Hinweise in Heute, Tag und Woche, Essens-Detailfenster,
   „Tag bearbeiten“) liest „Neu abrufen“ nur das betroffene Kind und die Woche des Tages; bei unbekanntem Kalenderstand steht dort
   „Kalender abrufen“. Das Ergebnis steht als Text am selben Ort.

**Schnittstelle:** `POST /api/quellen/mensamax/abrufen` mit `woche`, optional `anzahl` (1 bis 9) und `kind`; neu
`POST /api/quellen/mensamax/abbrechen` (mit `nr` des angezeigten Laufs); Status mit `wochen`, `kind`, `fortschritt`, `abbruch`, Zustand auch „abgebrochen“.
Rechte, Sperre (`abruf.allein`), Drosselung (eine Minute) und Hintergrundlauf unverändert.

**Nicht in diesem Auftrag:** Bestellen oder Abbestellen bei echtem MensaMax („vorgezogene Etappe E“, eigener Auftrag danach),
Schreibzugriffe auf Google, doppelte Einladungen.

**Grenzen:** Nur Simulatoren und erfundene Daten; kein Zugriff auf echte Konten, Zugangsdaten oder lokale App-Daten.
Abschluss als Draft-PR.

## Google-Testkonto

**Freigegeben am 02.12.2026 durch den Nutzer** als eigener PR auf Basis von PR #7 (gemergt); weitergeführt am 03.12.2026 auf `main`. Ziel: Lesen und
Schreiben von homebase gegen das echte Google prüfen, mit einem eigenen Testkonto nur mit erfundenen
Daten. Einrichtung, Schutzregeln und Datensteckbrief: [`docs/google-testkonto.md`](google-testkonto.md).

**Entscheidungen des Nutzers (02.12.2026):**

- Auf das Testkonto darf geschrieben werden, wie es später im Betrieb (Etappe E) gedacht ist.
- Der Zugang mit Schreibrecht liegt nur als GitHub-Secret vor; der Familienbetrieb bleibt bis zur
  Freigabe von Etappe E nur lesend.
- Die Tests laufen in der CI (nachts und auf Knopfdruck), nicht in der Umgebung des Agenten.

**Nicht in diesem Auftrag:** Schreiben in Familienkalender, Schreibfunktionen in homebase selbst
(Etappe E), ein Testzugang für MensaMax.

## „MensaMax abrufen“ für die angezeigte Woche (Folge zu PR #10)

**Freigegeben am 03.12.2026 durch den Nutzer** nach dem Nutzertest des lesenden Pilots. Befund:
MensaMax wurde nur über `python -m homebase.abruf mensamax` und nur für die laufende und die nächste
Woche gelesen; nach dem Eintragen der Zugangsdaten zeigte „Essen“ „Stand unbekannt“, bis ein Abruf in der
Konsole lief, spätere Wochen fehlten, und fehlende Programme (pywin32) wurden erst spät gemeldet.

**Ziel:** Eltern rufen in der Webansicht (Organisieren → Essen) den MensaMax-Stand der angezeigten Woche
auf Knopfdruck ab, auch jenseits der beiden Standardwochen.

**Entscheidungen und Umsetzung:**

1. **Abruf im Hintergrund mit Statusabfrage** statt blockierender Anfrage: `POST /api/quellen/mensamax/abrufen`
   (`{"woche": "JJJJ-MM-TT"}`) startet und antwortet sofort (202, „läuft“), `GET /api/quellen/mensamax/abruf`
   liefert „läuft / fertig / fehler“ mit Ergebnistext. Begründung: Der Browser braucht Sekunden bis Minuten;
   eine lange Anfrage riskiert Zeitüberschreitungen und blockiert die Seite. Die Sperre `abruf.allein` wird
   beim Start belegt, damit laufende Abrufe (Webansicht, Kommandozeile, Kalenderknopf) sofort eine Meldung
   statt einer Wartezeit auslösen; höchstens ein Abruf je Minute.
2. **Erlaubte Wochen:** laufende Woche (Berliner Zeit) bis 8 Wochen danach (`MENSAMAX_MAX_WOCHEN_VORAUS`);
   Datum streng als `JJJJ-MM-TT` geprüft, vergangene und zu weit entfernte Wochen ergeben 400 mit Meldung.
3. Vorhandene Logik wird wiederverwendet: `abruf.mensamax_abrufen` nimmt jetzt optional die Wochen,
   Speichern und Zuordnungs-Kennzeichen bleiben in `abruf.mensamax_speichern`. Der geplante Abruf ist unverändert.
4. Eine Woche ohne lesbaren Speiseplan bleibt ganz „Stand unbekannt“; das Ergebnis behauptet keinen Grund.
5. Fehlendes Playwright oder pywin32 wird beim Start des Abrufs (Knopf und Kommandozeile) sofort mit dem
   Befehl `python -m pip install -r requirements.txt` gemeldet; fehlendes Edge steht im Ergebnis.
6. Hinweise in der Essensansicht und `docs/lesender-pilot.md` (inkl. Datensteckbrief MensaMax) angepasst.

**Nicht in diesem Auftrag:** Bestellen, Abbestellen oder Umplanen bei MensaMax (Etappe E mit eigener
Freigabe), Zugriff vom Handy, Server-Betrieb, Änderung des Google-Abrufs.

**Grenzen:** Nur Simulatoren, die lokale Testseite und erfundene Daten; kein Zugriff auf echte Konten,
Zugangsdaten oder lokale App-Daten, kein echter MensaMax-Abruf durch den Agenten (den ersten echten Lauf
macht der Nutzer). Abschluss als Draft-PR.

## Abgesagte Serienvorkommen als „Entfällt“ (PR #11)

**Freigegeben am 02.12.2026 durch den Nutzer**; Voraussetzung PR #10 ist am 03.12.2026 gemergt.
Anlass: Nutzertest mit einem Google-Testkalender (erfundene Termine): Ein gelöschtes Vorkommen einer
wöchentlichen Serie verschwand einfach; der Nutzer möchte sehen, dass der Termin an diesem Tag entfällt.

**Entscheidung des Nutzers:** Abgesagte Vorkommen einer Google-Serie werden als Ausnahme angezeigt,
z. B. „Entfällt: <Titel> (15:00)“. **Nur** einzelne abgesagte Vorkommen von Serien (Google:
`status: "cancelled"` mit `recurringEventId` und `originalStartTime`). Gelöschte Einzeltermine werden
weiterhin nicht angezeigt.

**Umsetzung:**

- Abruf mit `showDeleted=true`; abgesagte Vorkommen liegen in einer eigenen Liste (`entfaellt`) und
  zählen nie als Termin, Konflikt oder Anwesenheit.
- Titel: eigener Titel, sonst Titel der Serie (andere Vorkommen im Abruf, sonst lesend per
  `events.get`), sonst „Entfällt: Termin“. Google garantiert bei einem abgesagten Vorkommen nur Kennung,
  Serienkennung und Originalzeitpunkt: Ist die Sichtbarkeit der Serie nicht aus dem Abruf zu klären,
  fragt homebase sie per `events.get` nach (höchstens 20 je Abruf über alle Kalender); bleibt sie
  ungeklärt, gilt das Vorkommen als vertraulich (Titel nur für Eltern).
- Anzeige als Text „Entfällt: …“ in Tages- und Wochenansicht (gestrichelter Rand und Symbol nur
  zusätzlich). Familienbildschirm: vertrauliche Serien nur als „Privater Termin entfällt“; der Server
  liefert den Titel gar nicht erst aus.
- Keine Aussage bei Abruffehler, unklarer Woche (PR #10), außerhalb des abgerufenen Zeitraums,
  veraltetem Kalenderstand (die Absage kann inzwischen aufgehoben sein) oder im Offline-Zustand der
  Oberfläche (Tag, Woche und „Tag bearbeiten“). Dieselbe Google-Kennung zugleich bestätigt und
  abgesagt macht den Kalender unklar (Stand unbekannt). Ein Originalzeitpunkt ohne UTC-Offset gilt in
  der angegebenen `timeZone`, ohne gültige Zeitzone wird das Vorkommen nicht angezeigt. Fehlt der Titel
  der Serie im Abruf, wird er per `events.get` nachgefragt (gleiches Kontingent).
- Datensteckbrief in `docs/lesender-pilot.md` ergänzt. **Offen:** Das tatsächliche Google-Verhalten
  (Felder abgesagter Vorkommen bei `singleEvents=true` und `showDeleted=true`, Stand Doku 06/2026
  unsicher) prüft der Nutzer mit seinem Testkalender (Prüfschritt 6 dort).

**Nicht in diesem Auftrag:** Zusammenführen doppelter Einladungen aus Familien- und persönlichem
Kalender (offener Thread an PR #7), Draft-PR #9 („Google-Testkonto: Lesen und Schreiben“),
Schreibrechte in Google.

**Grenzen:** Nur Simulator und erfundene Daten; kein Zugriff auf echte Konten, Zugangsdaten oder
lokale App-Daten. Abschluss als Draft-PR.

## Abrufzeitraum und „Jetzt abrufen“ (PR #10, gemergt 03.12.2026)

**Freigegeben am 02.12.2026 durch den Nutzer** nach dem Test des lesenden Pilots auf dem
Windows-PC mit einem Google-Testkalender (erfundene Termine). Befund: homebase rief nur die laufende
und die nächste Woche ab; spätere Termine einer Serie fehlten, und ein neu angelegter Termin
erschien erst nach dem nächsten geplanten Abruf.

**Entscheidungen des Nutzers (02.12.2026):**

1. **Abrufzeitraum konfigurierbar, Standard 12 Monate.** Einstellung der Eltern im Profil (wie die
   Grenzwerte aus E4): 2 Wochen, 1, 3, 6 oder 12 Monate. Beginn bleibt der Montag der laufenden
   Woche.
2. **Manuell aktualisieren:** Eltern lösen in der Webansicht einen Kalenderabruf sofort aus („Jetzt
   abrufen“), damit ein gerade angelegter Termin erscheint.
3. Mehr gespeicherte Termine (bis 12 Monate, auch Titel persönlicher Kalender, lokal auf dem PC) sind
   akzeptiert. Der Datensteckbrief in `docs/lesender-pilot.md` ist angepasst; der Familienbildschirm
   erhält private Titel weiterhin nie.

**Umsetzung (Abweichungen und Begründungen):**

- Jeder Abruf holt den ganzen Zeitraum; ein Aufteilen in Nah- und Fernabruf entfällt, weil ein
  Familienkalender nur einige hundert bis wenige tausend Termine im Jahr hat (wenige Anfragen).
  Die Obergrenzen steigen auf 10 000 Termine bzw. 50 Seiten, bei Überschreitung bricht der Abruf ab.
- Ein unlesbarer Termin macht nur seine Woche(n) „Stand unbekannt“. Ist kein Datum erkennbar, bleibt
  der ganze Kalender unbekannt. Ein Abruffehler oder unklarer Stand zeigt nie „keine Termine“.
- „Jetzt abrufen“ ist eine API nur für Eltern im Lesebetrieb (Familienbildschirm 403, ohne Anmeldung
  401, Beispielbetrieb 409) mit derselben Sperre wie der Kommandozeilen-Abruf und höchstens einem
  Abruf je Minute. MensaMax gehört nicht dazu. Abruf per Kommandozeile und geplante Aufgabe bleiben
  unverändert nutzbar und lesen den Zeitraum aus den Einstellungen.

**Nicht in diesem Auftrag:** Zusammenführen doppelter Einladungen aus Familien- und persönlichem
Kalender (offener Thread an PR #7, eigener Folge-PR), Schreibrechte, MensaMax-Änderungen.

**Grenzen:** Nur Simulatoren und erfundene Daten; kein Zugriff auf echte Konten, Zugangsdaten oder
lokale App-Daten. Abschluss als Draft-PR.
