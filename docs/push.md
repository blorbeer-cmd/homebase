# Pushnachrichten

homebase schickt Nachrichten auf Handy und PC, auch wenn die App geschlossen ist. Anlässe sind die Erinnerung am Vorabend und Bestellungen: Tage, die nicht
geklappt haben oder die MensaMax nicht bestätigt hat.

## Einschalten

Unter **Profil → Nachrichten und Erinnerung → „Nachrichten auf dieses Gerät“**, je Gerät und nur mit Elternzugang:

1. homebase über die gewohnte `https://`-Adresse öffnen. **iPhone und iPad:** zuerst in Safari „Teilen“ → „Zum Home-Bildschirm“ und homebase von dort öffnen
   (Vorgabe von Apple, ab iOS 16.4).
2. „Melden, wenn etwas offen ist oder nicht klappt“ einschalten und die Frage des Browsers erlauben.
3. „Testnachricht schicken“. Die Karte sagt, ob der Push-Dienst sie angenommen hat. Ob sie ankommt, zeigt nur das Gerät.

Auf Wunsch kommt mit „Auch melden, wenn eine Bestellung geklappt hat“ zusätzlich eine Nachricht zu jeder fertigen Bestellung. Ohne eingeschaltetes Gerät schickt homebase
nichts und spricht keinen Push-Dienst an. Im Beispielbetrieb und am Küchentablet gibt es die Karte nicht.

## Wann eine Nachricht kommt

| Anlass | Nachricht |
|---|---|
| Bestellung oder Abbestellung fertig, gewählte Tage fehlen (auch, weil sich der Familienplan inzwischen geändert hat) | „Bestellung: nicht alles hat geklappt“ mit den Tagen |
| MensaMax hat Tage nicht bestätigt | „Stand unbekannt“ mit den Tagen, nie „nicht bestellt“ |
| Bestellung nach mehr als 20 Sekunden abgelehnt (z. B. Stand geändert) | „Bestellung nicht gesendet“ |
| Automatische Wochenbestellung mit fehlenden Tagen oder nach dem letzten vergeblichen Versuch | „Automatische Bestellung …“ |
| Neustart von homebase, während Bestellungen warteten | „Bestellung nicht gesendet“ mit der Anzahl; bei jedem weiteren Neustart erneut, bis jemand die Meldung in homebase gesehen hat |
| Am Vorabend ist für morgen etwas offen, oder eine Essensfrist läuft vor der nächsten Erinnerung ab | „Für morgen ist noch etwas offen“ mit Tag und Aufgabe |
| Alles geklappt | nur mit „Auch melden, wenn eine Bestellung geklappt hat“ |

### Erinnerung am Vorabend

Auftrag des Nutzers vom 27.12.2026. Ab der Uhrzeit unter **Profil → Nachrichten und Erinnerung → „Erinnern am Vorabend um“** (Vorgabe 18:00 Uhr) prüft homebase einmal je Abend, was offen
ist, und schickt höchstens eine Nachricht an alle Geräte der Eltern. Es sind dieselben Hinweise wie in „Tag“ und „Woche“:

- **Für morgen:** Bringen offen, Abholung offen, Essen fehlt, Essen noch bestellt (nur solange die Abbestellfrist läuft). Ein fehlendes Essen wird auch nach der
  Bestellfrist gemeldet, weil das Kind sonst ohne Essen dasteht.
- **Für spätere Tage:** nur Essen, und nur wenn die hinterlegte Frist vor der nächsten Erinnerung abläuft. Beispiel: Bestellen bis zum Vortag 08:00 Uhr. Dann kommt die
  Erinnerung für Mittwoch schon am Montagabend. Bis zur Frist bleibt mindestens eine Stunde, wenn homebase pünktlich prüft. Ohne hinterlegte Frist gibt es nur die Erinnerung am Vorabend.
- Ist der Stand zu alt oder fehlt er, heißt es „Essen (Stand unbekannt)“, nie „nicht bestellt“. Bei einem Kind, das nicht mitisst, zählt dann die Abbestellfrist,
  sonst die Bestellfrist. Ist nach einer geänderten Betreuungszeit offen, ob das Kind mitisst, zählen beide.
- Tage, die homebase gerade bestellt oder abbestellt, zählen nicht. Klappt der Auftrag nicht, kommt dazu eine eigene Nachricht.

Die Erinnerung ändert nichts und bestellt nichts. Läuft homebase zur eingestellten Uhrzeit nicht, holt es die Erinnerung am selben Abend nach, danach nicht mehr. Eine nachgeholte
Erinnerung kommt auch dann noch, wenn bis zur Frist weniger als eine Stunde bleibt, aber nie nach ihrem Ablauf. Was erst
später am Abend offen wird, meldet homebase nicht mehr.

### Bestellungen

Die Automatik ordnet die Tage dabei genauso ein wie unter Profil → Automatisch bestellen. Tage, die sie absichtlich auslässt (z. B. „bleibt zuhause“ oder schon bestellt), stehen nur
dort. Ein Tag über der Preisgrenze fehlt dagegen und wird gemeldet.

Keine Nachricht kommt zu selbst abgebrochenen Tagen, zu Tagen, die nach „Essen gleich abbestellen“ gar nicht bestellt waren, zu Tagen, die schon die Vorschau ausgeschlossen hat, und zu einer wiederholten Anfrage desselben Auftrags.
Hält wegen einer Störung die Reihe wartender Bestellungen an, steht das mit in der Nachricht: Sie starten erst nach „Fortsetzen“ in Essen.

Alle Geräte der Eltern bekommen dieselbe Nachricht, egal wer bestellt hat. Antippen öffnet bei der Erinnerung den Tag, sonst die Woche in Essen, bei der Automatik Profil → Automatisch bestellen. Ein offenes
Fenster in homebase (z. B. eine Bestellvorschau) bleibt dabei stehen.

Endet homebase, während eine Bestellung schon gesendet wird (z. B. durch ein Update), kommt zu dieser keine Nachricht. Der Stand steht wie bisher in Essen.

Tage mit „Stand unbekannt“ liest homebase danach wie bisher selbst nach. Bestätigt MensaMax sie dabei, kommt keine zweite Nachricht; Essen zeigt den neuesten Stand.

## Was auf dem Sperrbildschirm steht

Nur Datum, Aufgabe und Anzahl der Kinder, z. B. „Nicht bestellt: Mo 07.12. (2 Kinder)“ oder „Mo 07.12.: Abholung, Essen (2 Kinder)“. Nie Namen, Gerichte, Beträge oder Gründe; die zeigt homebase nach dem Antippen.

## Störungen

Der Versand läuft im Hintergrund. Er hält nie eine Bestellung auf und ändert nie ihr Ergebnis. Ist ein Push-Dienst nicht erreichbar, versucht homebase es nach 5 und
nach 60 Sekunden erneut; danach steht der Fehler auf der Karte. Ein ausgeschaltetes Handy bekommt die Nachricht bis zu 24 Stunden später. Nachrichten sind eine
Zugabe: Maßgeblich bleibt, was homebase und MensaMax zeigen.

Ändert der Push-Dienst die Adresse des Geräts oder homebase seinen Schlüssel, meldet sich das Gerät beim nächsten Öffnen der App selbst wieder an.

## Ausschalten

- Ausschalten oder in homebase abmelden: Das Gerät bekommt nichts mehr.
- **Handy verloren:** den persönlichen Code ändern (Profil → Angemeldet). Damit bekommen alle Geräte dieses Zugangs keine Nachrichten mehr; die übrigen eigenen Geräte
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
| Zweck | Eltern erfahren bei geschlossener App, dass für morgen etwas offen ist oder Tage nicht bestellt, nicht abbestellt oder nicht bestätigt wurden |
| Felder | Je Gerät: Adresse beim Push-Dienst, zwei Schlüssel des Geräts zum Verschlüsseln, zugehöriger Zugang, gewünschter Umfang, zuletzt gesehen, Zeit und Ausgang des letzten Versands. Dazu das Datum der letzten geprüften Erinnerung (Tabelle `meta`). Kein Verlauf der Nachrichten. Im Browser des Geräts der Wunsch „ein“ oder „alles“ |
| Empfänger | Geräte der Eltern. Der Push-Dienst des Browsers (Google, Apple, Mozilla oder Microsoft) stellt zu und sieht Zeitpunkt, Größe, Gerät und die Internetadresse des Servers, nicht den Inhalt |
| Ablage | `homebase.sqlite3` im Datenordner (Tabelle `push_geraete`); der private Schlüssel von homebase nur in der Ablage für Zugangsdaten |
| Löschfrist | Bis zum Ausschalten, Abmelden oder Ändern des Codes; höchstens zehn Geräte je Zugang, das am längsten nicht gesehene weicht. Beim Abmelden und Ausschalten gibt der Browser die Adresse sofort zurück; nach dem Abmelden bleibt der wertlose Eintrag, bis er verdrängt wird. Beim Push-Dienst höchstens 24 Stunden |
| Widerruf | Ausschalten, Erlaubnis im Browser entziehen oder `python -m homebase.einrichten loeschen` |

## Prüfschritte nach dem Ausliefern (Stufe 3/4, durch den Nutzer)

1. Am Handy einschalten, Testnachricht schicken, sie erscheint. Dasselbe mit geschlossener App: Testnachricht am PC geht nur an den PC, deshalb am Handy „Auch melden, wenn
   alles geklappt hat“ anhaken, eine ohnehin geplante Bestellung abschicken und die App schließen.
2. Nachricht antippen: homebase öffnet die Woche.
3. Dasselbe über den Fernzugang ohne WLAN.
4. Für morgen bei einer Ausnahme „Wer bringt oder holt, ändert sich“ niemanden eintragen oder ein Essen offen lassen: Zur eingestellten Uhrzeit kommt genau eine Nachricht auf
   beiden Handys, Antippen öffnet den Tag.
5. Abmelden, danach kommt nichts mehr.
