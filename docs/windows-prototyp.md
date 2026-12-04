# Windows-Prototyp „Familienmensa“: Bedienung

> **Nur für ausdrücklich erteilte Betriebsaufträge.** Die Befehle unten greifen auf die echten
> Essenskonten zu. Agents führen sie nur aus, wenn der Nutzer für genau diesen Schritt einen
> Betriebsauftrag gibt (`GEMEINSAME_REGELN.md`, Abschnitt 5). Für Entwicklung, Review und Tests
> gelten erfundene Daten und die Offline-Tests (`test_mensa.py`).

Die Datei war früher die `AGENTS.md` des Projektordners.

Für Fragen zum Essen den eingerichteten lokalen Zugang im Projekt nutzen. Die Zugangsdaten liest ausschließlich die Anwendung aus der Windows-Anmeldeinformationsverwaltung. Keine Kennwörter im Chat, in Protokollen oder im Repository ausgeben.

- **Übersicht:** `.\.venv\Scripts\python.exe mensa.py status --kinder 1 2 --tage JJJJ-MM-TT JJJJ-MM-TT`
- **Abmelden:** Bei einem konkreten Auftrag `.\.venv\Scripts\python.exe mensa.py abmelden --kinder 1 2 --tage JJJJ-MM-TT JJJJ-MM-TT` mit den tatsächlich gewünschten Konten und Daten ausführen. Beispiele, Fragen und Planungen sind keine Buchungsaufträge. Relative Daten nach Europe/Berlin auflösen. Bei einer Zeitspanne jeden gewünschten Tag als einzelnes Datum übergeben.
- „Beide“ bedeutet Konto 1 und 2. Die Anzeigenamen stehen in den lokalen Einstellungen. Wenn eine Zuordnung unklar ist, kurz nachfragen.
- Ergebnis pro Kind und Datum berichten, einschließlich Teilfehlern. Bei unklarem Ausgang zuerst den Status lesen. Aus einem Abruffehler keine fehlende Bestellung ableiten.
- Die Windows-Oberfläche startet über `Familienmensa starten.cmd`. Dort lassen sich Kita-Tage pflegen oder pro Kind separate lokale ICS-Kalenderdateien auswählen. Jeder aktive Termin in der ausgewählten Datei gilt als Kita-Anwesenheit. Datumsbezogene manuelle Angaben gehen vor. Erinnerungen erscheinen in der geöffneten Wochenübersicht.
