# AGENTS.md

Verbindlicher Einstiegspunkt für Coding-Agents (Claude Code, Codex und andere) im Repository
homebase. homebase ist eine eigene App des Home-Labs für den Familienalltag (Home-Lab-Repo,
ADR 0005).

## Pflichtlektüre

Vor Analyse, Planung oder Änderung vollständig lesen:

1. [`GEMEINSAME_REGELN.md`](GEMEINSAME_REGELN.md): Regeln für alle Home-Lab-Repos (Git, Tests,
   Design, Review und Merge). Wortgleich mit dem Home-Lab-Repo.
2. [`DEVELOPMENT_GUIDELINES.md`](DEVELOPMENT_GUIDELINES.md): Ziele, Technik, Tests und Design
   dieser App.
3. [`AUFTRAG.md`](AUFTRAG.md): aktueller Auftrag und seine Grenzen.

Bei Arbeiten am Bestellweg, an der Automatik oder am MensaMax-Kern zusätzlich lesen

- [Gemeinsamer Bestellprozess von Homebase und LunchLoop](docs/gemeinsamer-bestellprozess.md) (Entscheidung vom 20.12.2026). Die Umstellung erfolgt in eigenen Arbeitspaketen.
- [Abgleich des Bestellprozesses und Plan der Pakete 2 bis 6](docs/bestellkern-abgleich.md) (Arbeitspaket 1): verbleibende Unterschiede mit Grund.

## Prüfbefehl

`bash scripts/qa.sh` – vor dem Abschluss jeder Änderung genau einmal ausführen. Die CI führt die
Prüfungen bei jedem PR unter Linux aus (Browsertests ab „Ready for review“); Windows läuft nur
nachts und auf Knopfdruck (`DEVELOPMENT_GUIDELINES.md`, Abschnitt 4).

## Repository-Landkarte

- `PROJEKTKONZEPT.md`, `FAMILIENALLTAG-REGELN.md`: Ziele, Architektur, fachliche Regeln
- `DESIGN.md`, `design/homebase.html`: Ansichten, Zustände, klickbarer Entwurf
- `MARKTVERGLEICH.md`: geprüfte fertige Angebote
- `CHANGELOG.md`, `homebase/aenderungen.py`: was sich ändert, nach Datum, für alle und technisch, in der App unter Profil → Changelog (Regel in `DEVELOPMENT_GUIDELINES.md`, Abschnitt 6)
- `homebase/quellen/` (Google Kalender, Zuordnung der Konten), `homebase/abruf.py`, `homebase/einrichten.py`, `homebase/familie.py`: lesender
  Pilot (Google, MensaMax) und Profil-Seiten „Kinder und Erwachsene“ und „Google Kalender“, Bedienung in `docs/lesender-pilot.md`
- `homebase/zeitplan.py`, `docs/server-betrieb.md`: echte Daten auf dem Home-Lab-Server (Schalter `HOMEBASE_SERVER`, Startregel,
  geplante Abrufe, Einrichtung per SSH)
- `homebase/bestellkern/`, `tests/kern/`, `scripts/kern_abgleich.py`: gemeinsamer Bestellkern, byte-gleiche Kopie aus LunchLoop
  (Paket 3; nie hier ändern, Stand in `scripts/kern_stand.json`; Ablauf `kern-neuere.yml` meldet wöchentlich neuere Tags). App und Tests importieren
  direkt daraus; die Steuerung der Aufträge erbt `server.Zustand` von `bestellkern.steuerung.Bestellsteuerung`
- `homebase/static/bestellung/`: gemeinsame Bestelloberfläche, Teil derselben byte-gleichen Kopie (nie hier ändern).
  `homebase/static/essen-neu.js`, `essen-neu.css`: Anbindung der Essen-Ansicht (nur mit echten Daten; im Beispielbetrieb steht dort ein Hinweis); dazu Farbe und Foto je Kind (Profil → Kinder und Erwachsene, `kinderzeichen` in `speicher.py`)
- `homebase/bestellkern/buchungen.py`, `docs/mensamax-buchen.md`: Bestellen und Abbestellen bei echtem MensaMax (Schalter
  `HOMEBASE_BUCHEN`, standardmäßig aus)
- `homebase/bestellkern/automatik.py`: automatisch bestellen einmal je Woche (Profil → Automatisch bestellen, standardmäßig aus, wirkt nur mit
  `HOMEBASE_BUCHEN`; `docs/mensamax-buchen.md` Abschnitt 7)
- `homebase/`: Web-App (Etappen A und B) mit Regeln, API, Speicher (`speicher.py`, SQLite),
  Oberfläche (`static/`) und Beispieldaten
- `tests/`: Tests der Web-App (Regeln, API und Rechte, Browser); `tests/live/`: Tests gegen das
  Google-Testkonto, CI-Ablauf „Google-Testkonto“ (`docs/google-testkonto.md`)
- `Dockerfile`, `compose.yaml`: lokaler Start der Web-App (Browser für MensaMax im Image: `docs/server-browser.md`), Bedienung in `docs/etappe-a.md` und
  `docs/etappe-b.md` (Planen)
- `*.py`, `familienmensa.pyw`, `test_mensa.py`: Windows-Prototyp „Familienmensa“ und Offline-Tests
- `homebase/access.py`, `docs/fernzugang.md`: Fernzugang über Cloudflare Access (externer Eingang, Schalter `HOMEBASE_ACCESS`,
  standardmäßig aus)
- `android/versuch/`: Testversion der Android-App für den befristeten Versuch der Anmeldung (Home-Lab-Repo, ADR 0009, Schritt 1), CI-Ablauf
  „Android-Versuch“; Server-Seite nur mit Beispieldaten (`HOMEBASE_ACCESS_APP_AUD`, `docs/fernzugang.md`)
- `homebase/static/sw.js`, `manifest.webmanifest`, `docs/pwa.md`: Installation als App und Start ohne Netz (Oberfläche
  im Service Worker, letzter Stand im Browserspeicher)
- `homebase/push.py`, `homebase/static/push.js`, `docs/push.md`: Pushnachrichten an die Geräte der Eltern (Web Push, je Gerät einzuschalten; auf dem
  Sperrbildschirm nie Namen, Beträge oder Gründe); `homebase/erinnerung.py`: Erinnerung am Vorabend
- `homebase/arbeitskalender.py`, `docs/arbeitskalender.md`: Blocker im Arbeitskalender als neutrale Google-Einladung, wenn ein Elternteil durch eine Ausnahme bringt oder abholt (je Elternteil, standardmäßig aus)
- `homebase/mitteilungen.py`, `homebase/static/mitteilungen.js`: Mitteilungen der letzten 30 Tage hinter der Glocke, gelesen je Zugang (`DESIGN.md`, „Mitteilungen“)
- `docs/windows-prototyp.md`: Bedienung des Prototyps (nur für Betriebsaufträge)
- `docs/manual-pr-review.md`: Ablauf für Review und Merge
- `seite/`, `docs/google-produktion.md`: öffentliche Startseite und Datenschutzerklärung für die Google-App
  (GitHub Pages, Ablauf `seite.yml`), damit sie im Status „In Produktion“ läuft
- `scripts/`: Prüfbefehl
- `.github/`: CI, PR-Vorlage; `image.yml` veröffentlicht nach jedem grünen Merge auf `main` das
  Image in der GitHub Container Registry (Server-Betrieb: Home-Lab-Repo, ADR 0006)

## Harte Grenzen (gelten immer)

- **Keine echten Familiendaten:** keine echten Namen von Kindern, Gesundheitsgründe, Guthaben,
  Buchungen, Termine, Kalenderexporte, Mails oder Screenshots in Repo, Tests, PRs und Logs.
  Nur erfundene Beispieldaten.
- **Keine Zugangsdaten:** Kennwörter liegen ausschließlich im Windows-Anmeldespeicher bzw. später
  auf dem Server. Nie lesen, ausgeben oder committen. Lokale App-Daten
  (`%LOCALAPPDATA%\Familienmensa`) für Entwicklung und Review nicht lesen.
- **Kein Zugriff auf echte Konten:** MensaMax, Google, Arbeits-Outlook und ähnliche Dienste nur
  bei ausdrücklichem Betriebsauftrag für den konkreten Schritt (`docs/windows-prototyp.md`).
  Keine Einladung, Buchung oder Nachricht versenden. Ein Beispiel oder eine Frage ist kein
  Buchungsauftrag. **Einzige Ausnahme:** das Google-Testkonto mit nur erfundenen Daten. Darauf
  dürfen Tests lesen und schreiben, ausschließlich über `tests/live/google_test.py` und dessen
  Schutzregeln (nur Kalender „homebase-test“, `sendUpdates=none`, Gäste nur unter `example.org`,
  nur markierte Termine löschen). Zugang nur als GitHub-Secret (`docs/google-testkonto.md`).
- **Rechte prüft der Server.** Ein ausgeblendeter Knopf oder ein simulierter Rollenwechsel im
  Entwurf ist keine Rechteprüfung.
- **Kein Approve, kein Push auf `main`.** Merge nur nach ausdrücklicher Freigabe für genau diesen
  PR (`GEMEINSAME_REGELN.md`, Abschnitt 8).
- Betriebsweg ist homebase auf dem Home-Lab-Server (Entscheidung des Nutzers vom 07.12.2026). Echtes Buchen schaltet
  nur der Nutzer selbst ein (Home-Lab-Anleitung `homebase-echte-daten.md` Abschnitt 9): erst Buchen im Windows-Prototyp
  und seine geplanten Aufgaben beenden, dann `HOMEBASE_BUCHEN` auf dem Server einschalten und die erste Buchung in
  MensaMax prüfen. Der Prototyp bleibt Rückweg, erst nach Ausschalten des Buchens auf dem Server und Klären offener
  Aufträge (Abschnitt „Rückweg“). Nie zwei Stellen gleichzeitig buchen lassen.

## Review guidelines

Diese Hinweise gelten für automatische und manuelle Reviews (auch Codex-Reviews auf GitHub).
Antworten auf Deutsch. Priorität P0 (kritisch) bis P3 (gering).

- **P0/P1 – immer melden:**
  - Zugangsdaten, echte Familiendaten oder lokale App-Daten im Diff.
  - Zugriff auf echte Konten oder Versand von Buchungen, Einladungen oder Nachrichten ohne
    ausdrücklichen Auftrag; Tests, die echte Dienste ansprechen.
  - Buchungen oder Abmeldungen, die doppelt ausgeführt werden, ein nicht gewähltes Kind oder
    einen nicht gewählten Tag betreffen oder einen Erfolg melden, der beim Anbieter nicht
    bestätigt ist.
  - Fehlende Rechteprüfung auf dem Server; Titel privater Termine, private Gründe der
    Erwachsenen oder der Grund einer Krankheit in Antworten für das Küchentablet (Guthaben, Preise
    und die übrigen Notizen zu Ausnahmen der Kinder darf es seit 07.12.2026 sehen,
    `DEVELOPMENT_GUIDELINES.md` Abschnitt 1).
  - Ein Abruffehler oder veralteter Stand wird als „nicht bestellt“, „abgesagt“ oder „geklärt“
    angezeigt statt als „Stand unbekannt“.
- **P2 – melden:** fehlende Tests für geänderte Regeln (Kita-Tage, Essensstatus, Ausnahmen,
  Zeitzone Europe/Berlin), Verstöße gegen `DESIGN.md` oder den Design-Mindeststandard,
  Widersprüche zwischen Konzept, Regeln und Code, fehlender Eintrag in `CHANGELOG.md`
  (außer der PR nennt die Entscheidung des Nutzers dagegen; weitere Ausnahmen: `DEVELOPMENT_GUIDELINES.md`, Abschnitt 6).
- **Nur für das Codex-Review auf GitHub (`@codex review`):** Es meldet nur P0 und P1. Die
  P2-Punkte dort deshalb als P1 melden und im Text mit „(P2)“ kennzeichnen. Alle anderen Reviews
  behalten die Einstufung oben.
- **P3 – nur wenn es Klarheit für Nicht-Profis deutlich verbessert.** Keine reinen Stilwünsche.
