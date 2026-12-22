# Aktueller Auftrag: Neue Essen-Ansicht in homebase einbauen (Arbeitspaket 5)

**22.12.2026** · Fünftes der sechs Arbeitspakete aus dem [gemeinsamen Bestellprozess](docs/gemeinsamer-bestellprozess.md): homebase übernimmt
den Bestellkern 1.3.0 mit der gemeinsamen Bestelloberfläche (`homebase/static/bestellung/`) als byte-gleiche Kopie und zeigt sie unter
Organisieren → Essen, wenn `HOMEBASE_ESSEN_NEU=ein` gesetzt ist. Ohne den Schalter bleibt die bisherige Ansicht unverändert; er ist auch der
Rückweg. Ohne Menüwahl. Der Familienplan steht als Planhinweis ohne Gründe an den Tagen; nach einer Ausnahme öffnet „Abbestellung prüfen“ die
Ansicht mit den betroffenen Tagen, und aus dem Essensfenster geht es zu mehreren Tagen und an dieselbe Stelle zurück. Stand in
[`docs/bestellkern-abgleich.md`](docs/bestellkern-abgleich.md), Abschnitt 5.10 (wortgleich in LunchLoop). Nur Simulator und erfundene Daten,
kein Merge durch Claude.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
