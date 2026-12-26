# Aktueller Auftrag: Nächtliche Windows-Tests reparieren

**26.12.2026** · Freigabe des Nutzers („Ja“) auf die Frage, ob die Ursache der roten Windows-Nachtläufe vom 25. und 26.12. gesucht und behoben werden soll. Drei Ursachen: Beim Speichern
vieler Wochen auf einer langsamen Platte kam keine andere Anfrage an die Datenbank („database is locked“, `homebase/speicher.py`); ein Test verlangte am Handy noch 44 px statt
der seit 24.12. geltenden 36 px; ein Test wartete nicht auf das Ende des Ladens. Dazu zwei Funde nach der Übernahme von PR #92: Am PC klappte „Stand“ auch bei ruhender Maus auf und verdeckte die Woche
(`homebase/static/app.js`), und zwei Tests prüften, bevor Fenster und Kalender fertig aufgebaut waren. Sonst bleibt alles unverändert. Nur erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
