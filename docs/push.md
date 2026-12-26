# Pushnachrichten

homebase schickt Nachrichten auf Handy und PC, auch wenn die App geschlossen ist. Anlass sind bisher nur Bestellungen: Tage, die nicht geklappt haben oder die
MensaMax nicht bestätigt hat. Erinnerungen („Essen fehlt“, „Abholung offen“) sind ein eigener, späterer Auftrag und können denselben Versand nutzen.

## Einschalten

Unter **Profil → Zugang → „Nachrichten auf dieses Gerät“**, je Gerät und nur mit Elternzugang:

1. homebase über die gewohnte `https://`-Adresse öffnen. **iPhone und iPad:** zuerst in Safari „Teilen“ → „Zum Home-Bildschirm“ und homebase von dort öffnen
   (Vorgabe von Apple, ab iOS 16.4).
2. „Melden, wenn eine Bestellung nicht klappt“ anhaken und die Frage des Browsers erlauben.
3. „Testnachricht schicken“. Die Karte sagt, ob der Push-Dienst sie angenommen hat. Ob sie ankommt, zeigt nur das Gerät.

Auf Wunsch kommt mit „Auch melden, wenn alles geklappt hat“ zusätzlich eine Nachricht zu jeder fertigen Bestellung. Ohne eingeschaltetes Gerät schickt homebase
nichts und spricht keinen Push-Dienst an. Im Beispielbetrieb und am Küchentablet gibt es die Karte nicht.

## Wann eine Nachricht kommt

| Anlass | Nachricht |
|---|---|
| Bestellung oder Abbestellung fertig, gewählte Tage fehlen (auch, weil sich der Familienplan inzwischen geändert hat) | „Bestellung: nicht alles hat geklappt“ mit den Tagen |
| MensaMax hat Tage nicht bestätigt | „Stand unbekannt“ mit den Tagen, nie „nicht bestellt“ |
| Bestellung nach mehr als 20 Sekunden abgelehnt (z. B. Stand geändert) | „Bestellung nicht gesendet“ |
| Automatische Wochenbestellung mit fehlenden Tagen oder nach dem letzten vergeblichen Versuch | „Automatische Bestellung …“ |
| Neustart von homebase, während Bestellungen warteten | „Bestellung nicht gesendet“ mit der Anzahl; bei jedem weiteren Neustart erneut, bis jemand die Meldung in homebase gesehen hat |
| Alles geklappt | nur mit „Auch melden, wenn alles geklappt hat“ |

Die Automatik ordnet die Tage dabei genauso ein wie unter Profil → Einstellungen. Tage, die sie absichtlich auslässt (z. B. krank oder schon bestellt), stehen nur
dort. Ein Tag über der Preisgrenze fehlt dagegen und wird gemeldet.

Keine Nachricht kommt zu selbst abgebrochenen Tagen, zu Tagen, die schon die Vorschau ausgeschlossen hat, und zu einer wiederholten Anfrage desselben Auftrags.
Hält wegen einer Störung die Reihe wartender Bestellungen an, steht das mit in der Nachricht: Sie starten erst nach „Fortsetzen“ in Essen.

Alle Geräte der Eltern bekommen dieselbe Nachricht, egal wer bestellt hat. Antippen öffnet die Woche in Essen, bei der Automatik Profil → Einstellungen. Ein offenes
Fenster in homebase (z. B. eine Bestellvorschau) bleibt dabei stehen.

Endet homebase, während eine Bestellung schon gesendet wird (z. B. durch ein Update), kommt zu dieser keine Nachricht. Der Stand steht wie bisher in Essen.

Tage mit „Stand unbekannt“ liest homebase danach wie bisher selbst nach. Bestätigt MensaMax sie dabei, kommt keine zweite Nachricht; Essen zeigt den neuesten Stand.

## Was auf dem Sperrbildschirm steht

Nur Anzahl und Datum der Tage, z. B. „Nicht bestellt: Mo 07.12. (2 Kinder)“. Nie Namen, Gerichte, Beträge oder Gründe; die zeigt homebase nach dem Antippen.

## Störungen

Der Versand läuft im Hintergrund. Er hält nie eine Bestellung auf und ändert nie ihr Ergebnis. Ist ein Push-Dienst nicht erreichbar, versucht homebase es nach 5 und
nach 60 Sekunden erneut; danach steht der Fehler auf der Karte. Ein ausgeschaltetes Handy bekommt die Nachricht bis zu 24 Stunden später. Nachrichten sind eine
Zugabe: Maßgeblich bleibt, was homebase und MensaMax zeigen.

Ändert der Push-Dienst die Adresse des Geräts oder homebase seinen Schlüssel, meldet sich das Gerät beim nächsten Öffnen der App selbst wieder an.

## Ausschalten

- Haken entfernen oder in homebase abmelden: Das Gerät bekommt nichts mehr.
- **Handy verloren:** den persönlichen Code ändern (Profil → Zugang). Damit bekommen alle Geräte dieses Zugangs keine Nachrichten mehr; die übrigen eigenen Geräte
  melden sich nach der nächsten Anmeldung selbst wieder an. Beim Fernzugang zusätzlich die Sitzungen in Cloudflare beenden.
- `python -m homebase.einrichten loeschen` löscht alle Geräte und den Schlüssel.

## Technik

- Web Push nach RFC 8030, verschlüsselt nach RFC 8291, ausgewiesen nach RFC 8292 (`homebase/push.py`). Empfang im Service Worker (`homebase/static/sw.js`), Karte und
  Anmeldung in `homebase/static/push.js`. Keine neue Abhängigkeit: `cryptography` und PyJWT sind schon für den Fernzugang im Image.
- Kein neuer Dienst, nichts neu erreichbar. homebase baut selbst Verbindungen nach außen auf, und nur zu den Push-Diensten der Browser: `fcm.googleapis.com` und
  `jmt17.google.com` (Chrome, Edge auf Android), `*.push.apple.com` (Safari), `*.push.services.mozilla.com` (Firefox), `*.notify.windows.com` (Edge unter Windows). Andere
  Adressen lehnt der Server ab, Umleitungen folgt er nicht.

## Datensteckbrief: Pushnachrichten

| Punkt | Inhalt |
|---|---|
| Zweck | Eltern erfahren bei geschlossener App, dass Tage nicht bestellt, nicht abbestellt oder nicht bestätigt wurden |
| Felder | Je Gerät: Adresse beim Push-Dienst, zwei Schlüssel des Geräts zum Verschlüsseln, zugehöriger Zugang, gewünschter Umfang, zuletzt gesehen, Zeit und Ausgang des letzten Versands. Kein Verlauf der Nachrichten. Im Browser des Geräts der Wunsch „ein“ oder „alles“ |
| Empfänger | Geräte der Eltern. Der Push-Dienst des Browsers (Google, Apple, Mozilla oder Microsoft) stellt zu und sieht Zeitpunkt, Größe, Gerät und die Internetadresse des Servers, nicht den Inhalt |
| Ablage | `homebase.sqlite3` im Datenordner (Tabelle `push_geraete`); der private Schlüssel von homebase nur in der Ablage für Zugangsdaten |
| Löschfrist | Bis zum Ausschalten, Abmelden oder Ändern des Codes; höchstens zehn Geräte je Zugang, das am längsten nicht gesehene weicht. Beim Abmelden und Ausschalten gibt der Browser die Adresse sofort zurück; nach dem Abmelden bleibt der wertlose Eintrag, bis er verdrängt wird. Beim Push-Dienst höchstens 24 Stunden |
| Widerruf | Haken entfernen, Erlaubnis im Browser entziehen oder `python -m homebase.einrichten loeschen` |

## Prüfschritte nach dem Ausliefern (Stufe 3/4, durch den Nutzer)

1. Am Handy einschalten, Testnachricht schicken, sie erscheint. Dasselbe mit geschlossener App: Testnachricht am PC geht nur an den PC, deshalb am Handy „Auch melden, wenn
   alles geklappt hat“ anhaken, eine ohnehin geplante Bestellung abschicken und die App schließen.
2. Nachricht antippen: homebase öffnet die Woche.
3. Dasselbe über den Fernzugang ohne WLAN.
4. Abmelden, danach kommt nichts mehr.
