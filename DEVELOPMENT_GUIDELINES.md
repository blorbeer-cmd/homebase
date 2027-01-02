# Entwicklungsrichtlinien für homebase

Ergänzt [`GEMEINSAME_REGELN.md`](GEMEINSAME_REGELN.md) um das, was nur für homebase gilt.
Fachlich maßgeblich sind [`PROJEKTKONZEPT.md`](PROJEKTKONZEPT.md),
[`FAMILIENALLTAG-REGELN.md`](FAMILIENALLTAG-REGELN.md) und [`DESIGN.md`](DESIGN.md). Weicht der
Code davon ab, Dokumentation und Code im selben Arbeitspaket in Einklang bringen oder die
Abweichung melden.

## 1. Ziele – in dieser Reihenfolge

1. **Datenschutz und Rechte:** Kinderdaten, Gesundheitsgründe, Guthaben und private Termine
   sehen nur berechtigte Personen. Ausnahme Küchentablet (Entscheidung des Nutzers vom 07.12.2026,
   Ergänzung zu `GEMEINSAME_REGELN.md` Abschnitt 7): Es steht im Haushalt und darf im Alltag alles,
   was Eltern dürfen (Ausnahmen, Essen bestellen, Termine umplanen, Abrufen), und sieht dafür
   Guthaben, Preise und Notizen zu Ausnahmen der Kinder. Titel privater Termine, private Gründe
   der Erwachsenen und den Grund einer Krankheit (Notiz zu „Bleibt zuhause“, `FAMILIENALLTAG-REGELN.md`)
   erhält es nie; Familie, Quellen, Einstellungen, Wochenrhythmus und Codes bleiben den Eltern
   vorbehalten.
2. **Verlässliche Aussagen:** Ein falscher Erfolg ist schlimmer als „Stand unbekannt“. Jede
   Anzeige nennt Quelle und Stand; Aktionen werden beim Anbieter erneut gelesen und pro Kind und
   Tag bestätigt.
3. **Einfache Bedienung für beide Eltern:** „Wer holt morgen ab und ist das Essen geregelt?“ ist
   ohne Erklärung beantwortbar.
4. **Schlanke Wartbarkeit durch eine Person.**

Bei Zielkonflikten gewinnt die weiter oben stehende Priorität.

## 2. Technik

| Bereich | Bestätigt | Vorschlag | Offen |
|---|---|---|---|
| Prototyp | Windows-App in Python 3.12 (Tkinter, Playwright mit Microsoft Edge, pywin32); seit 07.12.2026 nur noch Rückweg, Betriebsweg ist homebase auf dem Home-Lab-Server (Buchen dort schaltet der Nutzer nach Home-Lab-Anleitung `homebase-echte-daten.md` Abschnitt 9 ein, nachdem der Prototyp nicht mehr bucht; `docs/mensamax-buchen.md`) | – | Entfernen des Prototyps |
| Datenquellen | Google Kalender für Termine (Calendar API, OAuth mit Leserechten für Termine und Kalenderliste; freiwillig seit 01/2027 `calendar.app.created`, damit schreibt homebase nur in einen selbst angelegten Kalender mit Blockern für den Arbeitskalender, `docs/arbeitskalender.md`), MensaMax für den Bestellstatus (Playwright mit Microsoft Edge, im Container-Image mit dem zu Playwright gehörenden Chromium, `docs/server-browser.md`; nur im Bestellkern, `homebase/bestellkern/mensamax.py`); seit 12/2026 lesender Pilot lokal auf dem Windows-PC (`docs/lesender-pilot.md`); auf dem Home-Lab-Server hinter dem Schalter `HOMEBASE_SERVER` mit Zeitplan-Dienst und Zugangsdaten auf eigenem Datenträger (`docs/server-betrieb.md`, ADR 0007) | – | Listen-App |
| Datenhaltung | seit Etappe B SQLite (`homebase.sqlite3` im Datenordner) für Wochenrhythmus und Ausnahmen; jede Änderung wird vor dem Schreiben vollständig geprüft | ein Dienst mit SQLite auf dem Home-Lab-Server; je Eintrag Quelle, Abrufzeit, Gültigkeit | Rollen und Geräte |
| Web-App (seit Etappe A) | Python 3.12 nur mit Standardbibliothek (`http.server`, `zoneinfo`), Zusatzpaket nur `tzdata`; Ordner `homebase/`. **Ausnahme (ADR 0007 im Home-Lab-Repo, 12/2026):** PyJWT und `cryptography` mit fester Version, nur für die Prüfung des Cloudflare-Access-Nachweises am Fernzugang (`homebase/access.py`, geladen nur mit `HOMEBASE_ACCESS=ein`), und seit 26.12.2026 für die Verschlüsselung der Pushnachrichten (`homebase/push.py`, geladen erst beim Einschalten); Lizenzen MIT bzw. Apache-2.0/BSD | – | Framework erst bei belegtem Bedarf |
| Oberfläche | eigene responsive Webansicht nach `DESIGN.md`: HTML, CSS und JavaScript ohne Framework, ohne fremde CDN, Systemschriften (keine Schriftdateien) | – | Basis eigene App oder Yuvomi-Modul (Prüfung laut Marktvergleich) |
| Android-App (Widgets) | eigene kleine App in Kotlin mit Jetpack Glance, Code im Ordner `android/`, alle Regeln bleiben auf dem Server (Home-Lab-Repo, ADR 0009, Entscheidung des Nutzers vom 24.12.2026); zuerst ein befristeter Versuch der Anmeldung (`android/versuch/`) | – | – |
| Zugänge | Persönliche Elternzugänge und Gerätezugang fürs Küchentablet (Alltag wie Eltern, ohne Profil-Einstellungen) per Code, Sitzung als `HttpOnly`-Cookie. Die API prüft Rolle und Identität. Persönliche Codes sind in der App änderbar und werden nur als Hash (PBKDF2-SHA256, 600 000 Durchläufe) im Datenordner gespeichert. Der gemeinsame Eltern-Code ist nur vor der Umstellung verfügbar. Hinter Traefik zählen Fehlversuche je Gerät (`HOMEBASE_PROXY`), das Cookie trägt dort `Secure`. **Fernzugang** (ADR 0007, Schalter `HOMEBASE_ACCESS`, standardmäßig aus): eigener Eingang nur mit geprüftem Cloudflare-Access-Nachweis, E-Mail → Elternprofil, ohne Code-Anmeldung und Familienbildschirm (`docs/fernzugang.md`). **Einrichten von Familie und Zugängen** (MensaMax-Kennwörter, Google) in der App: am PC selbst (`localhost`); auf dem Home-Lab-Server (`HOMEBASE_SERVER=ein`) nach Entscheidung des Nutzers vom 07.12.2026 auch im Heimnetz und über den Fernzugang, aber nur mit persönlichem Elternzugang (nie gemeinsamer Eltern-Code, nie Küchentablet) und nur verschlüsselt (Fernzugang oder Traefik mit HTTPS). Kennwörter werden nur geschrieben, nie zurückgegeben; Google mit eingefügter Rückleitungsadresse (`docs/server-betrieb.md`) | – | Anbindung an Home-Lab-Anmeldung |
| Auslieferung | Container-Image mit fester Version, Betrieb über das Home-Lab-Repo (ADR 0005); Basis `python:3.12.16-slim-trixie` mit Prüfsumme (Stand 11/2026). Seit 12/2026 automatisch: Nach jedem Merge auf `main` mit grüner QA veröffentlicht die CI das Image privat in der GitHub Container Registry (`:main` und feste Version `:main-JJJJMMTT-<commit>` mit dem Datum des Commits, Ablauf `image.yml`); der Home-Lab-Server folgt `:main` von selbst (Home-Lab-Repo, ADR 0006) | – | – |

Neue Plattformen, Frameworks oder größere Abhängigkeiten nur mit Nutzen, Folgenabschätzung und
Zustimmung des Nutzers.

- **Jeder Merge auf `main` geht in Betrieb**, sobald homebase auf dem Home-Lab-Server läuft (ADR 0006
  im Home-Lab-Repo). Deshalb muss `main` jederzeit lauffähig sein: Änderungen am Datenformat im
  Datenordner (SQLite, JSON) übernehmen vorhandene Daten beim Start selbst und ohne Handarbeit;
  eine neue Version, die alte Daten nicht lesen kann, meldet das verständlich statt sie zu
  überschreiben. Nicht fertige Funktionen bleiben hinter einer Einstellung oder auf dem Branch.

## 3. Fachliche Regeln im Code

- Zeitzone ist immer Europe/Berlin. Datumsangaben im Code als Datum, nicht als Text.
- Ein leerer, nicht lesbarer oder veralteter Kalender bedeutet nie Anwesenheit oder Absage.
- Status des Essens: „bestellt“, „nicht bestellt“ (nur nach erfolgreichem Abruf), „kein Angebot“,
  „Stand unbekannt“. Ein Abruffehler erzeugt nie „nicht bestellt“.
- Kostenpflichtige oder ändernde Aktionen: vorher Vorschau mit Kind, Tagen und Preis; danach
  erneut lesen; wiederholte Ausführung erzeugt keine zweite Buchung. Ausnahme ungelesene Tage
  (Entscheidung des Nutzers vom 21.12.2026, seit Paket 3 auch in homebase): Die Vorschau nennt Kind und
  Tage mit „Preis laut MensaMax“; bestellt wird in einem Durchgang zum Preis, den MensaMax beim Klick
  zeigt, und das Ergebnis meldet jede Abweichung.
- Bestellt wird nur „Tagesessen Kita“; ein Menü je Tag lehnt der Server ab (Entscheidung des Nutzers vom
  20.12.2026). Ein anderswo bestelltes Menü der Einrichtung zählt beim Lesen als „bestellt“.
- Der gemeinsame Bestellkern (`homebase/bestellkern/`) ist eine byte-gleiche Kopie aus LunchLoop und wird
  hier nie direkt geändert, sondern in LunchLoop und dann mit `scripts/kern_abgleich.py --uebernehmen`
  übernommen (`docs/bestellkern-abgleich.md`, Abschnitt 5.3).
- Anbieterseiten können sich ändern: Unbekannte Seitenstruktur stoppt Änderungen und meldet
  einen unklaren Zustand.

## 4. Tests

- Prüfbefehl: `bash scripts/qa.sh` (Markdown, YAML, Regel-Kopien, Tests der Web-App,
  Python-Tests des Prototyps, Secret-Scan). Die Tests der Web-App laufen darin in drei gleichzeitigen
  Teilen (`QA_TEILE`, mit `QA_TEILE=1` nacheinander).
- Die Klick- und Testportal-Tests verkürzen die MensaMax-Zeitlimits (`ZEITLIMIT_MS`,
  `NACH_KLICK_SEKUNDEN`) auf wenige Sekunden, weil die Testseiten sofort antworten. Im Betrieb gelten
  die vollen Werte.
- Die Tests der Web-App liegen in `tests/`: Regeln (`test_regeln.py`), API und Rechte
  (`test_api.py`) laufen überall; die Browsertests (`test_oberflaeche.py` und je eine Klasse in
  weiteren Testdateien) brauchen Playwright und Microsoft Edge und sind in der CI im Job
  „Browsertests (Linux)“ Pflicht. Dieser Job läuft in vier parallelen Teilen
  mit je drei Prozessen (`python -m tests.teilen <nummer> 4 3`); jeder Test läuft in genau einem Teil, und vor dem Merge
  müssen alle vier grün sein. Die CI baut zusätzlich das Container-Image und prüft, dass die API
  ohne Anmeldung nichts liefert.
- Die Python-Tests (`test_mensa.py`) laufen offline gegen eine lokale Testseite und brauchen
  Windows und Microsoft Edge. In der CI laufen sie im Job „Tests (Windows)“ (Teil 1 von 3) zusammen mit einem Drittel
  der Tests der Web-App; die Teile 2 und 3 laufen gleichzeitig auf eigenen Rechnern (`python -m tests.teilen`).
- Schnelle Rückmeldung vor Gründlichkeit am falschen Ort (Stand 12/2026): Der Server läuft unter
  Linux, deshalb prüft jeder PR unter Linux. Browsertests und Docker-Prüfung laufen nach grüner QA
  und bei Code-Änderungen parallel, Browsertests bei PRs erst ab „Ready for review“. Vor jedem Merge
  muss QA für den aktuellen Head grün sein; bei Code-Änderungen zusätzlich Browsertests und Docker
  (bei reinen Doku-PRs entfallen beide). Windows läuft nur nachts und auf Knopfdruck (Actions → QA →
  Run workflow, Branch wählbar) und nie automatisch bei PRs. Wer den Prototyp (`*.py`, `*.pyw` im
  Hauptordner), `requirements.txt` oder Code mit eigenem Windows-Zweig ändert (`os.name == "nt"`,
  `msvcrt`, pywin32; derzeit Kennwortspeicher `homebase/geheim.py`, Abrufsperre
  `homebase/abruf.py`, Port-Belegung in `homebase/server.py`), startet Windows vor dem Merge einmal
  auf Knopfdruck für den aktuellen Head und nennt das Ergebnis im PR; nur dann ist Windows
  Merge-Voraussetzung. Ein roter nächtlicher Windows-Lauf wird wie ein Fehler auf `main`
  behandelt und vor weiterer Arbeit behoben.
- Was der gemeinsame Kern schon prüft (`tests/kern/`: Klickablauf und Testportal), wird in `tests/` nicht noch einmal geprüft.
- Braucht ein Testmodul etwas aus einer Testklasse eines anderen Moduls, importiert es das Modul (`from . import test_buchen`), nicht die Klasse;
  sonst laufen deren Tests doppelt (`tests/test_teilen.py` prüft das).
- Test-Server beenden sich in den Tests sofort (`tests/__init__.py`); neue Tests mit eigenem Server
  brauchen dafür nichts Zusätzliches. Nutzt ein Test den gemeinsamen Server seiner Klasse mit eigenem
  Datenordner, wartet er vor dem Löschen mit `anfragen_abwarten` (sonst scheitert Windows). Feste Wartezeiten (`wait_for_timeout`, `sleep`) nur, wenn es
  kein Ereignis gibt, auf das gewartet werden kann.
- Fremddienste werden in Tests simuliert. Keine echten Konten, keine Netzwerkzugriffe auf
  Anbieter. Ausnahme: das Google-Testkonto mit erfundenen Daten (`docs/google-testkonto.md`). Seine
  Tests (`tests/live/`) laufen im CI-Ablauf „Google-Testkonto“ (nachts und auf Knopfdruck). Im
  Prüfbefehl und in der übrigen CI fehlt der Zugang, dort werden sie übersprungen.
- Jede geänderte fachliche Regel bekommt einen Test mit erfundenen Daten für zwei Kinder,
  einschließlich Fehlerfall und wiederholter Ausführung.

## 5. Design

- Verbindlich ist [`DESIGN.md`](DESIGN.md) zusätzlich zum Design-Mindeststandard
  (`GEMEINSAME_REGELN.md`, Abschnitt 7).
- [`design/homebase.html`](design/homebase.html) ist eine Designreferenz, kein Produktcode.

## 6. Zusätzliche Definition of Done

- Jeder PR ergänzt im selben PR einen Eintrag in [`CHANGELOG.md`](CHANGELOG.md) mit PR-Nummer unter `## TT.MM.JJJJ` (Tag des Eintrags, neuester oben). Merkt man die Änderung in der
  App (Bedienung, Verhalten, behobener Fehler), steht oben ein kurzer Satz ohne Fachbegriffe; Technisches (Umbau, Tests, CI, Abhängigkeiten, Regeln) steht darunter unter `### Technisch`.
  Beides zugleich ist erlaubt. Reine Textkorrekturen der Doku und Dependabot-PRs brauchen keinen.
  Der Nutzer kann entscheiden, dass eine Änderung nicht ins Changelog kommt, auch nicht unter „Technisch“. Der PR nennt dann „Kein Changelog-Eintrag (Entscheidung des Nutzers)“, und das
  Review meldet das Fehlen nicht. Agents entscheiden das nie selbst, können es aber vorschlagen.
  Einträge sind einfacher Text ohne weitere Formatierung, weil homebase sie unter Profil → Changelog so anzeigt. Das Repo ist öffentlich: keine echten Namen oder Familiendaten.
- Für jede neue Datenquelle gibt es einen Datensteckbrief: Zweck, Felder, Empfänger, Ablage,
  Löschfrist und Widerruf.
- Für den Betrieb im Home-Lab gilt zusätzlich die App-Definition-of-Done des Home-Lab-Repos
  (`docs/konzept.md`, 5.4).
