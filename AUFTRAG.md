# Aktueller Auftrag: Abbestellen nach Fristende: auf das Neuladen der Seite warten

**Auftrag vom 17.12.2026, nachts** (Nutzer: „Abbestellen nach Fristende funktioniert im echten MensaMax nicht“; die Meldung nach PR #53
nannte nur „showBitteWarten“, keine Anfrage und kein Fenster. Seitencode der echten Wochenseite im eingebauten Browser nur gelesen,
nichts angeklickt; zwei Screenshots des Nutzers): Der Knopf ruft `showBitteWarten();addMenu(…)`. addMenu färbt die Zelle sofort selbst
rot („tdSelected3“) und lädt die Seite dann mit der Aktion neu; erst die Antwort des Servers zeigt das Fenster „Meldung“. homebase hielt
die rote Zelle für das Ergebnis, lud die Woche neu und brach damit das Neuladen ab. Künftig wartet homebase nach einem Klick, bis eine
gestartete Seite tatsächlich neu geladen ist, auch nach „Ja“/„Nein“ in der Meldung. Die Diagnose nennt alle Funktionen des Klickskripts.
Nur Simulator und erfundene Daten, kein Zugriff auf echte Konten. Abschluss als Draft-PR, danach ein Vorschlag für LunchLoop.

## Frühere Aufträge

Abgeschlossene Aufträge stehen in [`docs/auftraege-archiv.md`](docs/auftraege-archiv.md) (neuester oben). Sie werden nicht automatisch geladen. Beginnt ein neuer Auftrag, wandert der bisherige dorthin.
