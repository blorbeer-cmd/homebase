# Persönliche Zugänge und Küchentablet

## Bedienung

Beide Eltern melden sich mit ihrem eigenen Code an. **Mein Tag** zeigt ihre Bring- und
Abholaufgaben, abweichende Zeiten und die Vertretung, wenn jemand eine geplante Aufgabe
übernimmt. Grundlage ist der Vergleich des gültigen Tagesplans mit dem Wochenrhythmus.
Offene Punkte für beide Kinder erscheinen bei „Heute“ oben unter „Hinweise“, an anderen Tagen unter „Gemeinsam zu klären“. Beide Konten behalten
„Organisieren“ und die gemeinsamen Planungseinstellungen.

Am Rechner nutzt dieselbe Ansicht den zusätzlichen Platz neben „Meine Aufgaben“. Der
Gerätecode öffnet den Familienbildschirm fürs Küchentablet (Ansicht „Dashboard“). Er zeigt Abholung und Essen
für heute und morgen mit Status als Text. Die Woche bleibt über den Reiter erreichbar.

## Rechte

Der Server leitet die Person aus dem verwendeten Code ab. Der Gerätezugang darf seit 07.12.2026 im
Alltag alles wie die Eltern (Ausnahmen, Essen bestellen und abbestellen, Termine umplanen, Abrufen)
und sieht dafür Guthaben, Preise und Notizen zu Kinderausnahmen. Er erhält keine vertraulichen
Termintitel, keine privaten Gründe der Erwachsenen und nicht den Grund einer Krankheit (Notiz zu
„Bleibt zuhause“, auch nicht in Tag, Woche oder Planung); Familie, Quellen, Einstellungen,
Wochenrhythmus und Codes bleiben bei den Eltern. Änderungen vom Gerätezugang tragen keine Person.
Den Titel vertraulicher Erwachsenentermine im persönlichen Kalender sieht die zugeordnete
Person. Bei vertraulichen Terminen im gemeinsamen Kalender zählt die Zuordnung zum Termin.
Für andere Zugänge erscheint „Privater Termin“ mit Zeit und Person, damit die Verfügbarkeit
für die Familienplanung erkennbar bleibt. Bei einem Konflikt erscheint „nicht verfügbar“.
Den privaten Abwesenheitsgrund sieht nur die betroffene Person. Das gilt auch für die
Ausnahmenliste und Vorschauen. In den persönlichen Konten sind Notizen zu Kinderausnahmen
für beide Eltern sichtbar. Die Eltern sehen gemeinsame Kindertermine. Private Absagen aus
gemeinsamen Kalendern ohne Zuordnung erscheinen neutral.

Gemeinsame Einstellungen und Wochenrhythmus verwalten beide Eltern, Ausnahmen auch das Küchentablet. Im persönlichen
Betrieb lassen sich Familie und Quellen direkt am homebase-PC ändern. Elternteile mit
persönlichem Zugang können dort umbenannt werden. Ihre feste Kennung und ihr Status als
Elternteil bleiben bestehen.

## Mit Beispieldaten einrichten

Die folgenden Schritte sind für einen separaten Test-Datenordner am PC. Im Beispiel lauten die
Personenkennungen `mama` und `papa`. Für eine spätere Umstellung gelten die Kennungen aus der
eigenen Familiendatei. Alle drei Codes müssen verschieden sein und 8 bis 200 Zeichen haben.

1. Einen neuen Datenordner für die Beispieldaten anlegen und `HOMEBASE_DATENORDNER` in
   PowerShell darauf setzen. `HOMEBASE_QUELLEN` ist für den Test `beispiel`.
2. Beide persönlichen Codes und den Gerätecode verdeckt eingeben.

   ```powershell
   $mama = [pscredential]::new('homebase', (Read-Host 'Persönlicher Code Mama' -AsSecureString))
   $papa = [pscredential]::new('homebase', (Read-Host 'Persönlicher Code Papa' -AsSecureString))
   $tablet = [pscredential]::new('homebase', (Read-Host 'Gerätecode Küchentablet' -AsSecureString))
   $env:HOMEBASE_CODE_PERSONEN = @{mama = $mama.GetNetworkCredential().Password; papa = $papa.GetNetworkCredential().Password} | ConvertTo-Json -Compress
   $env:HOMEBASE_CODE_FAMILIE = $tablet.GetNetworkCredential().Password
   Remove-Variable mama, papa, tablet
   ```

3. `python -m homebase` starten und `http://localhost:8080` öffnen. Die persönlichen
   Codes werden beim ersten Start gehasht im Datenordner abgelegt. Danach braucht
   homebase `HOMEBASE_CODE_PERSONEN` nicht mehr. Der Gerätecode bleibt für jeden Start
   erforderlich. Im Profil lässt sich der persönliche Code ändern. Andere Sitzungen
   dieses Kontos werden dann beendet. Im Docker-Betrieb übernimmt Compose dieselben
   Startvariablen und verwendet den Datenordner im Volume.

## Umstellung eines bestehenden Teststands

homebase zuerst beenden. Im selben Datenordner beide neuen persönlichen Zugänge einmalig
einrichten. Mit erfolgreicher Einrichtung wird der gemeinsame Eltern-Code ungültig.
Der Neustart beendet die alten Sitzungen. Anschließend den alten Startwert
`HOMEBASE_CODE_ELTERN` aus der Startkonfiguration entfernen. Den bisherigen Gerätezugang
kann das Tablet weiterverwenden. Wochenrhythmus, Ausnahmen und Einstellungen werden aus
dem bisherigen Datenordner übernommen.

Der Zugriff auf echte Daten vom Handy benötigt eine eigene Freigabe für den Betrieb.
Der bisherige Lesepilot mit echten Daten bleibt an das lokale Gerät gebunden.

## Abnahme

1. Beide Eltern einzeln anmelden. Auf einem schmalen Handy muss die erste eigene Aufgabe
   sichtbar sein. Bei einer geänderten Abholung sehen abgebende und übernehmende Person
   dieselbe Zuständigkeit aus ihrer Perspektive.
2. In beiden Konten und am Küchentablet den Donnerstag öffnen. Der Konflikt ist in allen
   drei Zugängen erkennbar. Der private Anlass erscheint nur im zugeordneten Elternkonto.
3. Am Tablet in Hoch- und Querformat nach Abholung und Essensstatus für heute und morgen
   schauen. Den Status „Stand unbekannt“ und das Essensdetail prüfen.
4. Am Handy beim Tagesablauf die Zeichen der Kinder und bei einem Termin Endzeit und Kalenderetikett
   prüfen. In der Datumskarte unten mit den Pfeilen blättern, mit dem Knopf „Tag“ bzw. „Woche“ die Ansicht
   wechseln, das Datum für den Monatskalender antippen (er bleibt offen) und die Rauten für die eigenen
   Änderungen prüfen. In der Woche die Zeichen je Tag prüfen, über die Liste wischen
   (andere Woche) und einen Tag öffnen. Beide Eltern und das Küchentablet können eine Ausnahme
   für ein Kind planen. Den Wochenrhythmus und die Einstellungen ändern nur die Eltern: Die
   Tablet-Sitzung erhält dafür auch bei einem direkten Serveraufruf eine Ablehnung (403). Eine
   Notiz zu „Bleibt zuhause“ erscheint am Tablet nicht.
5. Zugangscode eines Kontos ändern und neu starten. Der aktuelle Code bleibt gültig. Der
   gemeinsame Eltern-Code funktioniert nicht mehr. Der andere persönliche Code und der
   Gerätecode gelten weiterhin.
