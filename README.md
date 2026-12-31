# homebase

Eigene App für den Familienalltag. Auf einen Blick soll sichtbar sein, wer die Kinder bringt und
abholt, ob das Kita-Essen bestellt ist und was heute oder diese Woche noch zu klären ist.
Betrieben wird sie im Home-Lab ([blorbeer-cmd/Home-Lab](https://github.com/blorbeer-cmd/Home-Lab),
ADR 0005).

**Status:** Etappe A – Familienansicht „Heute“ und „Woche“ mit erfundenen Beispieldaten, lokal
per Docker startbar ([docs/etappe-a.md](docs/etappe-a.md)). Der frühere Arbeitstitel war
„Familienagenda“.

[Gemeinsamer Bestellprozess von Homebase und LunchLoop](docs/gemeinsamer-bestellprozess.md) · Zielbild und geplante Umsetzung in sechs Schritten.

## Inhalt

| Datei | Inhalt |
|---|---|
| [PROJEKTKONZEPT.md](PROJEKTKONZEPT.md) | Ziele, Architektur, Datenschutz und Etappen |
| [FAMILIENALLTAG-REGELN.md](FAMILIENALLTAG-REGELN.md) | Wochenrhythmus, Ausnahmen, Essen, Betreuung, Erinnerungen |
| [DESIGN.md](DESIGN.md) und [design/homebase.html](design/homebase.html) | Ansichten, Zustände, klickbarer Entwurf mit erfundenen Daten |
| [MARKTVERGLEICH.md](MARKTVERGLEICH.md) | Geprüfte fertige Angebote und warum selbst gebaut wird |
| [CHANGELOG.md](CHANGELOG.md) | Was sich für die Familie ändert, nach Datum |
| [AUFTRAG.md](AUFTRAG.md) | Aktueller Auftrag für Code-Agenten |
| [docs/etappe-a.md](docs/etappe-a.md), `homebase/`, `tests/` | Web-App mit Beispieldaten: Start, Zugänge, Prüfschritte |
| [docs/review-konzept.md](docs/review-konzept.md) | Review des Konzepts: Lücken, Entscheidungen, erste Etappe |
| [docs/windows-prototyp.md](docs/windows-prototyp.md) und `*.py` | Bestehender Windows-Prototyp „Familienmensa“ |
| [AGENTS.md](AGENTS.md), [GEMEINSAME_REGELN.md](GEMEINSAME_REGELN.md), [DEVELOPMENT_GUIDELINES.md](DEVELOPMENT_GUIDELINES.md) | Arbeitsregeln für Claude, Codex und Menschen (gleich wie im Home-Lab) |
| [docs/manual-pr-review.md](docs/manual-pr-review.md) | Ablauf für Review und Merge |

## Windows-Prototyp

Der Prototyp liest den Essensstatus von zwei Konten und kann Essen abmelden. Zugangsdaten liegen
ausschließlich in der Windows-Anmeldeinformationsverwaltung, Einstellungen im Benutzerprofil
(`%LOCALAPPDATA%\Familienmensa`), nie im Repo.

Offline-Tests (ohne Zugriff auf den Essensanbieter, benötigt Windows und Microsoft Edge):

```powershell
.\.venv\Scripts\python.exe -m unittest test_mensa -v
```

Alle Prüfungen des Repos (Markdown, YAML, Regeln, Tests, Secret-Scan):

```bash
bash scripts/qa.sh
```

## Grundregeln

- Nur erfundene Namen, Termine, Guthaben und Buchungen in Repo, Tests und Fehlerberichten.
- Keine Zugangsdaten, `.env`-Dateien, Kalenderexporte oder lokalen App-Daten committen.
