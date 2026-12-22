# homebase mit echten Daten auf dem Home-Lab-Server

Schritt 6 aus ADR 0007 (Home-Lab-Repo). homebase liest Google-Kalender und MensaMax auf dem Server statt auf dem
Windows-PC. Der Betrieb selbst (Stack, Datenträger, Umzug, Rückweg) steht im Home-Lab-Repo unter `docs/apps/homebase.md`
und `docs/anleitungen/homebase-echte-daten.md`. Hier steht, was homebase dafür mitbringt.

## Schalter

| Variable | Wert auf dem Server | Bedeutung |
| --- | --- | --- |
| `HOMEBASE_QUELLEN` | `echt` | Lesebetrieb mit echten Quellen (ohne Angabe: Beispieldaten) |
| `HOMEBASE_SERVER` | `ein` | homebase läuft auf dem Home-Lab-Server. Erst damit startet der Lesebetrieb auf einer anderen Adresse als `localhost`, und nur mit den Bedingungen unten |
| `HOMEBASE_DATEN` | `/daten/familie.json` | Familiendatei mit der Zuordnung der Quellen (im Datenordner, nie im Repo) |
| `HOMEBASE_GEHEIMORDNER` | `/geheim` | Zugangsdaten (MensaMax-Kennwörter, Google-Zugang) auf dem eigenen Datenträger |
| `HOMEBASE_BUCHEN` | `aus` | Bestellen und Abbestellen bei echtem MensaMax; bleibt aus, bis Bastian es selbst einschaltet |
| `HOMEBASE_ESSEN_NEU` | `aus` | Neue Essen-Ansicht für mehrere Tage und Wochen unter Organisieren → Essen (`ein`/`aus`). Ändert weder Rechte noch `HOMEBASE_BUCHEN`; `aus` und Neustart zeigt wieder die bisherige Ansicht |

## Startregel statt „nur localhost“

Auf dem Windows-PC startet der Lesebetrieb nur auf `localhost`. Auf dem Server startet er im Heimnetz hinter Traefik,
aber nur, wenn alles davon stimmt; sonst verweigert homebase den Start mit einer verständlichen Meldung:

1. `HOMEBASE_SERVER=ein`,
2. `HOMEBASE_PROXY` ist gesetzt (nur Traefik darf die Geräteadresse und HTTPS melden: Fehlversuche zählen je Gerät,
   das Sitzungs-Cookie bekommt `Secure`),
3. es gibt nur persönliche Elternzugänge, keinen gemeinsamen Eltern-Code,
4. der Ordner für Zugangsdaten ist ein eigener eingehängter Datenträger (siehe unten).

Veröffentlichte Ports gibt es im Stack nicht; erreichbar ist homebase nur über Traefik (HTTPS). Von außen erst mit dem
Fernzugang (ADR 0007, `docs/fernzugang.md`), dort mit Cloudflare Access.

## Zugangsdaten auf eigenem Datenträger

Mit `HOMEBASE_SERVER=ein` prüfen Web-App, Zeitplan, `homebase.abruf` und `homebase.einrichten` bei jedem Zugriff auf
Zugangsdaten, dass `HOMEBASE_GEHEIMORDNER`

- ein Einhängepunkt ist und
- auf einem **anderen Gerät** liegt als der Datenordner.

Fehlt der Datenträger auf der VM, zeigt der Ordner auf die Systemplatte, auf der auch der Datenordner liegt: Dann
verweigert homebase das Lesen und Speichern von Zugangsdaten („liegt auf demselben Datenträger wie der Datenordner“).
So landen Kennwörter nie im normalen Backup oder im Update-Archiv (ADR 0006). Der Ordner muss zusätzlich die Rechte
`700` haben (wie bisher).

## Zugänge auf dem Server einrichten

**In der App** (Entscheidung des Nutzers vom 07.12.2026): Ein Elternteil richtet Familie, MensaMax-Kennwörter und die
Google-Verbindung unter **Profil → Familie** und **Profil → Quellen** ein, im Heimnetz und über den Fernzugang. Bedingungen,
geprüft vom Server:

- nur mit **persönlichem Elternzugang** (eigener Code oder Cloudflare-Anmeldung), nie mit dem gemeinsamen Eltern-Code und nie
  am Küchentablet;
- nur **verschlüsselt**: über den Fernzugang oder über Traefik mit HTTPS. Eine unverschlüsselte Anfrage (`http://`) wird
  abgelehnt, die Seite nennt den Grund;
- Kennwörter werden nur geschrieben und nie zurückgegeben; die App zeigt nur „Kennwort gespeichert“ bzw. „fehlt“.
- **Google:** Client-Datei auswählen oder ihren Inhalt einfügen, „Mit Google verbinden“, dann „Google-Anmeldung öffnen“ und
  nur die beiden Leserechte erlauben. Danach zeigt der Browser „Seite nicht erreichbar“ für `http://127.0.0.1:8799/…`. Das ist
  richtig. Die ganze Adresse aus der Adresszeile kopieren, in der App unter „Adresse der Seite ‚nicht erreichbar‘“ einfügen
  und „Anmeldung abschließen“. Eine falsche Adresse speichert nichts, die Anmeldung wartet dann weiter. Nach 15 Minuten
  verfällt eine wartende Anmeldung; „Trennen“ bricht sie sofort ab.
- **Kalender zuordnen:** Nach dem Verbinden unter **Profil → Familie** bei der jeweiligen Person (bzw. beim Familienkalender)
  den Google-Kalender aus der Liste wählen. homebase lädt die Liste mit dem Leserecht für die Kalenderliste; Kennungen muss
  niemand mehr abtippen. Die Anmeldung am Fernzugang (Cloudflare) gibt homebase keinen Zugriff auf Kalender, dafür braucht
  es diese eigene Google-Verbindung.
- **Über den Fernzugang** laufen Kennwort, Client-Datei und Google-Code durch Cloudflare (TLS endet dort), im Heimnetz über
  Traefik direkt zum Server. Details und Widerruf: Datensteckbrief in [`fernzugang.md`](fernzugang.md).

**Per SSH** auf der VM geht es weiter, im laufenden Container (Befehle mit Pfaden: Home-Lab-Anleitung):

```bash
docker compose exec homebase python -m homebase.einrichten mensamax
docker compose exec homebase python -m homebase.einrichten google --client -
docker compose exec homebase python -m homebase.einrichten status
```

- **MensaMax:** Kennwort unsichtbar eingeben, je Kind.
- **Google:** Mit `HOMEBASE_SERVER=ein` (oder `--einfuegen`) öffnet homebase keinen Browser. Es fragt nach dem Inhalt der
  Client-Datei (`--client -`, eine Zeile, Eingabe unsichtbar) und zeigt die Anmeldeadresse von Google. Diese am PC im Browser öffnen,
  zustimmen (nur die beiden Leserechte). Danach zeigt der Browser „Seite nicht erreichbar“ für `http://127.0.0.1:8799/…`:
  Das ist richtig, auf dem PC lauscht nichts. Die ganze Adresse aus der Adresszeile kopieren und ins Terminal einfügen
  (auch unsichtbar: Sie enthält den einmaligen Code). homebase prüft Adresse, `state` und löst den Code mit PKCE ein. Eine falsche oder fremde Adresse speichert nichts.
- Alle drei Eingaben brauchen ein interaktives Terminal (`docker compose exec` bzw. `run` ohne `-T`, nicht über eine Pipe).
  Kann das Terminal die Anzeige nicht abschalten, bricht homebase ab, bevor etwas gelesen ist, statt sichtbar weiterzulesen.
- Ohne `HOMEBASE_SERVER=ein` (Windows-PC) bleibt das Einrichten in der Web-App auf „am PC selbst“ (`localhost`) beschränkt.

## Geplante Abrufe

`python -m homebase.zeitplan` läuft als eigener Dienst (zweiter Container aus demselben Image, gleicher Datenordner und
Geheimordner):

- Google-Kalender alle 10 Minuten, MensaMax um 6 und 14 Uhr (Europe/Berlin), laufende und nächste Woche.
- Jeder Lauf ist genau `python -m homebase.abruf google` bzw. `mensamax`: dieselbe Sperre `abruf.allein` wie „Kalender
  abrufen“ und „MensaMax abrufen“ in der App, dieselben Regeln für „Stand unbekannt“, dasselbe Protokoll.
- Läuft gerade ein anderer Abruf, versucht der Zeitplan es eine Minute später erneut (`abruf` gibt dann 3 zurück).
- War der Dienst um 6 oder 14 Uhr nicht aktiv (Neustart, Update), holt er den MensaMax-Abruf nach, wenn seit dieser
  Zeit kein geplanter Lauf vermerkt ist (Datei `zeitplan-mensamax` im Datenordner, Startzeit des Laufs). Dieselbe
  Regel gilt im laufenden Dienst: Endet ein nachgeholter Lauf erst nach 14 Uhr, folgt der 14-Uhr-Lauf direkt danach. Ein einzelner Abruf aus der App für
  ein Kind oder eine Woche ersetzt den geplanten Lauf nicht. Ein Lauf, der schon vor dem Lesen scheiterte (z. B.
  Zugänge nicht lesbar) oder keine einzige Woche lesen konnte (z. B. Browser startet nicht, `abruf` gibt dann 4
  zurück), gilt nicht als gelaufen. Ein Teilabruf (einzelne Wochen „Stand unbekannt“, Rückgabe 1) gilt als gelaufen.
- Ohne lesbare Ablage für Zugangsdaten (im Server-Betrieb: eingehängter eigener Datenträger, Rechte 700, für den
  Dienstbenutzer les- und beschreibbar) starten Web-App und Zeitplan nicht.
  Docker zeigt ihn dann als neu startend statt gesund, etwa nach einer Wiederherstellung der VM ohne die Platte.
- Der Zeitplan bucht nie. Offene Bestellaufträge klärt die Web-App selbst (nur lesend, auch bei ausgeschaltetem Buchen).
- Docker-Prüfung: `python -m homebase.zeitplan --gesund` (Lebenszeichen in `/tmp`, höchstens 15 Minuten alt).

## Prüfung

`tests/test_server_betrieb.py` (erfundene Daten, Google-Simulator): Datenträgerprüfung (nur Ordner, gleicher
Datenträger, eigener Datenträger, fehlende Angaben, Abbruch im Abruf), Google-Einrichtung mit eingefügter Adresse
(richtig, fremder `state`, Ablehnung, kein Code, fremder Rechner oder Port, Unsinn: dann wird nie ein Code eingelöst),
Zeitplan (Uhrzeiten, Nachholen, Wiederholen bei belegter Sperre, kein Start im Beispielbetrieb, Lebenszeichen).
