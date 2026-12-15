# Google-App auf „In Produktion“ stellen

Solange die eigene Google-App in der Google Auth Platform im Status **„Test“** steht, verfällt der
Google-Zugang nach etwa 7 Tagen. homebase zeigt dann „Google-Zugang abgelaufen“, und die Termine
haben „Stand unbekannt“ ([Google Cloud Hilfe](https://support.google.com/cloud/answer/15549945?hl=en),
Stand 12/2026). Im Status **„In Produktion“** verfällt er nicht. Dafür verlangt Google eine
öffentlich erreichbare Startseite und eine Datenschutzerklärung auf einer autorisierten Domain
([Google Cloud Hilfe, Branding](https://support.google.com/cloud/answer/15549049), Stand 12/2026).

Beide Seiten liegen im Ordner [`seite/`](../seite/) (nur statisches HTML, keine Skripte, keine
Daten, keine Namen). Der Ablauf `.github/workflows/seite.yml` veröffentlicht sie über GitHub Pages.
homebase selbst wird dadurch **nicht** erreichbar: Die Seiten liegen bei GitHub, nicht auf dem
Home-Lab-Server.

## Warum eine eigene Subdomain statt `github.io`

Google nimmt als autorisierte Domain nur eine Domain an, die man besitzt. Adressen unter
`<name>.github.io` werden dort nach Berichten anderer Nutzer mit „Domain not found“ abgelehnt
([Google Developer Forum](https://discuss.google.dev/t/google-oauth-domain-not-found-for-verified-github-pages-domain/404025),
Stand 10/2026). Deshalb laufen die Seiten unter einer Subdomain der eigenen Domain, z. B.
`info.<eure-domain>`. Der DNS-Eintrag zeigt auf GitHub, nicht nach Hause, und bleibt „Nur DNS“
(kein Cloudflare-Proxy, kein Tunnel, keine Portfreigabe).

## Schritte (einmalig, durch den Nutzer)

1. **GitHub Pages einschalten:** Repo → Settings → Pages → „Build and deployment“ → Source:
   **„GitHub Actions“**.
2. **PR mergen** („Create a merge commit“). Danach läuft unter Actions der Ablauf
   „Seite veröffentlichen“. Lief er vor Schritt 1, unter Actions → „Seite veröffentlichen“ →
   „Run workflow“ (Branch `main`) erneut starten.
3. **Domain zuerst bei GitHub bestätigen** (GitHub warnt sonst: Steht der DNS-Eintrag vor der
   Einrichtung, könnte kurz eine fremde Pages-Seite unter der Adresse erscheinen,
   [GitHub-Hilfe](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages),
   Stand 12/2026): GitHub-Profilbild → Settings → Pages → „Add a domain“ → `<eure-domain>`. Den
   angezeigten TXT-Eintrag bei Cloudflare anlegen (DNS → Records → „Add record“, Typ `TXT`, Name
   und Inhalt wie angezeigt) und bei GitHub „Verify“ klicken.
4. **Eigene Domain im Repo eintragen:** Repo → Settings → Pages → „Custom domain“:
   `info.<eure-domain>` → Save.
5. **DNS bei Cloudflare:** DNS → Records → „Add record“: Typ `CNAME`, Name `info`, Ziel
   `<github-name>.github.io`, Proxy-Status **aus** („Nur DNS“). In GitHub unter Settings → Pages
   warten, bis „DNS check successful“ erscheint, dann **„Enforce HTTPS“** ankreuzen (das
   Zertifikat kann bis zu einer Stunde dauern).
6. **Prüfen:** `https://info.<eure-domain>/` und `https://info.<eure-domain>/datenschutz.html`
   öffnen sich im Browser ohne Anmeldung.
7. **Domain bei Google bestätigen:** [Google Search Console](https://search.google.com/search-console)
   → Property hinzufügen → „Domain“ → `<eure-domain>`. Den angezeigten TXT-Eintrag bei Cloudflare
   anlegen (oder die angebotene automatische Einrichtung über Cloudflare nutzen) und „Bestätigen“.
   Dasselbe Google-Konto wie für die Google Cloud Console verwenden.
8. **Google Auth Platform** ([console.cloud.google.com](https://console.cloud.google.com), das Projekt
   von homebase) → **Branding**:
   - Startseite der App: `https://info.<eure-domain>/`
   - Link zur Datenschutzerklärung: `https://info.<eure-domain>/datenschutz.html`
   - Autorisierte Domains: `<eure-domain>` hinzufügen
   - Speichern.
9. **Zielgruppe** → „App veröffentlichen“ → bestätigen. Der Status lautet danach „In Produktion“.
   Eine Überprüfung durch Google ist für die eigene Familie nicht nötig; die Anmeldung zeigt
   weiter den Hinweis „Google hat diese App nicht überprüft“, dort „Erweitert“ → fortfahren.
10. **Google in homebase neu verbinden:** Profil → Quellen → Google-Verbindung neu einrichten. Der
    alte Zugang stammt noch aus dem Status „Test“ und verfällt trotzdem; erst ein neuer Zugang hält
    dauerhaft.
11. **Nach etwa 8 Tagen prüfen**, dass der Kalender weiter abgerufen wird (Datenstand unter
    „Heute“).

Für das Google-Testkonto (`docs/google-testkonto.md`) gelten dieselben Seiten, falls es in einem
eigenen Google-Projekt liegt: dort Schritte 8 und 9 wiederholen und den Zugang danach erneuern.

## Seiten ändern

Text ändern in `seite/index.html` bzw. `seite/datenschutz.html`, per PR. Nach dem Merge
veröffentlicht der Ablauf den neuen Stand. Die Datenschutzerklärung muss zum Datensteckbrief
„Google Kalender“ in [`lesender-pilot.md`](lesender-pilot.md), zum Browserspeicher in
[`pwa.md`](pwa.md) und zum Datensteckbrief des Fernzugangs in [`fernzugang.md`](fernzugang.md) passen.
