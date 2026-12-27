# Browser für MensaMax im Container-Image

Schritt 5 aus ADR 0007 (Home-Lab-Repo): Das homebase-Image bringt einen eigenen Browser mit, damit der
Lesedienst MensaMax auch auf dem Home-Lab-Server lesen und (nur wenn ausdrücklich eingeschaltet) buchen
kann. Auf dem Windows-PC bleibt Microsoft Edge der Browser.

## Was im Image steckt

| Teil | Version (Stand 12/2026) | Lizenz | Quelle |
| --- | --- | --- | --- |
| Playwright für Python | 1.65.2 (gleich wie `requirements.txt` des Windows-PCs) | Apache-2.0 | PyPI |
| greenlet (von Playwright benötigt) | 3.5.6 | MIT und PSF-2.0 | PyPI |
| Chromium „Headless Shell“ | 159.0.8154.6 (Chrome for Testing, Build 1255), genau die zu Playwright 1.65.2 gehörende Version | BSD-3-Clause (Chromium) | `python -m playwright install --only-shell chromium` |
| Systembibliotheken für Chromium | aus Debian trixie beim Bauen | jeweilige Debian-Lizenzen | Chromium-Liste von Playwright für Debian 13, ohne Xvfb und Testschriften |

Warum diese Wahl:

- **Fest zu Playwright passender Chromium:** Playwright unterstützt neben seinem eigenen Chromium auch Google Chrome und
  Microsoft Edge (Kanäle Stable und Beta, [Playwright-Doku](https://playwright.dev/python/docs/browsers), Stand 12/2026).
  Der eigene Chromium gehört aber genau zu einer Playwright-Version und wird im ausgelieferten Image mitgetestet; ein
  Chromium aus Debian oder ein separat aktualisierter Chrome könnte auseinanderlaufen. Die Version folgt deshalb immer der
  Playwright-Version in `homebase/requirements.txt`.
- **Nur die „Headless Shell“**: homebase startet den Browser immer ohne Fenster (`headless=True`). Die Headless Shell
  ist der kleinere Teil von Chromium ohne Bildschirmoberfläche; der volle Browser wird nicht installiert.
- **Kein FFmpeg:** `playwright install` legt FFmpeg (Build 1013) zusätzlich ab; Playwright braucht es nur für
  Videoaufnahmen, die homebase nie macht. Das Dockerfile löscht es direkt danach wieder, die CI prüft, dass es fehlt.
- **Sicherheitslage:** Chromium bekommt Sicherheitskorrekturen nur mit neuen Playwright-Versionen (etwa monatlich).
  Der Browser öffnet ausschließlich die MensaMax-Seite des Anbieters (`START_URL` in `homebase/bestellkern/mensamax.py`),
  keine beliebigen Seiten. Updates von Playwright kommen per PR (wie alle fremden Pakete); dabei
  `homebase/requirements.txt` und `requirements.txt` gemeinsam anheben.

Größe: Das Image wächst durch Browser und Bibliotheken deutlich. `docker image ls` zeigt im CI-Lauf rund 1,2 GB statt
rund 0,2 GB (Stand 06.12.2026; die aktuelle Zahl steht in jedem CI-Lauf „Docker“ im Schritt „Image-Größe“). Davon sind
etwa 280 MB der Browser und 160 MB Playwright samt Node-Treiber; heruntergeladen wird komprimiert deutlich weniger, und
nur beim ersten Update mit Browser. `--with-deps` hätte zusätzlich Xvfb und große Schriftpakete für Testläufe geholt
(rund 150 MB mehr) und wird deshalb nicht genutzt. Beim Abruf braucht der Browser kurzzeitig etwa 200 bis 400 MB Arbeitsspeicher; danach
wird er beendet. Das passt zur VM `apps` (Home-Lab-Repo, ADR 0004).

## Laufzeit im Container

- `HOMEBASE_BROWSER_KANAL` ist im Image leer: Der Lesedienst nimmt den mitgelieferten Chromium statt Microsoft Edge.
  Auf Windows bleibt der Standard `msedge`.
- Der Container läuft **ohne Root** (Benutzer 65534) und mit **schreibgeschütztem Dateisystem**. Der Browser braucht nur
  `/tmp` beschreibbar (Profil und Zwischendateien je Abruf, danach gelöscht); `HOME` zeigt im Image auf `/tmp`. Dafür
  braucht jeder Container ein `tmpfs` auf `/tmp` (256 MB): Die lokale `compose.yaml` dieses Repos hat es. Der Stack im
  Home-Lab-Repo (`stacks/homebase/compose.yaml`) bekommt es mit Schritt 7 (Home-Lab PR #13). **Voraussetzung:** Echte
  Quellen (Schritt 6) erst einschalten, wenn der Server-Stack dieses `tmpfs` hat, sonst scheitert jeder MensaMax-Abruf.
- Playwright startet Chromium ohne dessen eigene Sandbox (Playwright-Standard). Die Grenze ist der Container:
  kein Root, `cap_drop: ALL`, `no-new-privileges`. Mehr Rechte (`SYS_ADMIN`, `seccomp` aus) werden bewusst nicht vergeben.
- `/dev/shm` wird nicht gebraucht: Playwright startet Chromium mit `--disable-dev-shm-usage`.

## Prüfung

- `tests/kern/test_testportal.py` (gemeinsamer Kern): Der Lesedienst startet den Browser selbst und arbeitet gegen ein frei erfundenes,
  lokales Portal (Anmeldung, Rahmen, Wochenseite): zwei Kinder lesen, falsches Kennwort betrifft nur ein Kind,
  bestellen, abbestellen und wiederholtes Bestellen ohne zweiten Klick. Keine echten Konten, kein Netz nach außen: Der
  Test-Browser schickt jede Verbindung außer zum Testportal an einen Proxy, der nichts annimmt (gilt auch nach
  Weiterleitungen und für andere lokale Ports); zusätzlich bricht eine Route jede fremde Anfrage ab und lässt den Test
  scheitern (alle Läufe), im CI-Job „Docker“ kommt `--network none` dazu. Gegenproben: eine erfundene Adresse und eine
  Weiterleitung des Testportals zu einem zweiten lokalen Server werden nie erreicht.
- CI-Job „Docker“: dieselben Tests **im gebauten Image**, verteilt auf drei gleichzeitige Container, jeder mit `--network none`, `--read-only`, `--tmpfs /tmp`,
  `--cap-drop ALL`, `no-new-privileges` und als Benutzer 65534.
- Lokal ohne Docker: `HOMEBASE_TEST_BROWSER=<Pfad zu chrome-headless-shell>` erlaubt einen Ersatz-Browser, wenn kein
  Edge installiert ist.

Nicht in diesem Schritt: echte Quellen auf dem Server (Schritt 6), Stack-Änderungen im Home-Lab-Repo (Schritt 7).

Quellen (Stand 12/2026): [Playwright Release Notes](https://playwright.dev/python/docs/release-notes),
`python -m playwright install --dry-run chromium` mit Playwright 1.65.2 (nennt Chrome for Testing 159.0.8154.6),
PyPI-Angaben zu Playwright und greenlet.
