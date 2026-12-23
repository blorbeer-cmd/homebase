# Aktueller Auftrag: Nur noch die Wochenliste in der Essen-Ansicht (Bestellkern 1.6.0)

**23.12.2026** · Entscheidung des Nutzers nach dem Ausprobieren am Handy: Weil homebase keine Menüwahl hat, ersetzt die Zwölf-Wochen-Übersicht die
Detailtafel. Gericht, Preis und Hinweise erscheinen beim Antippen der Woche. Heute, Auswahl und Kinder sind klar zu unterscheiden, der Hinweis auf einen
fertigen Auftrag bleibt beim Scrollen sichtbar (Fund aus dem Review von PR #73). Umgesetzt ist das in der gemeinsamen Bestelloberfläche (LunchLoop PR #50);
homebase übernimmt den freigegebenen Bestellkern `kern-v1.6.0` als byte-gleiche Kopie und stellt die Einstiege aus Tag, Woche und Ausnahmen um. Stand in
[`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md), Abschnitt 5.12 (wortgleich in LunchLoop). Die alte Ansicht und der Schalter bleiben
(Paket 6 folgt erst nach Freigabe). Nur Simulator und erfundene Daten, kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
