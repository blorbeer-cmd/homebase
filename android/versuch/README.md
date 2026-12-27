# Testversion der Android-App (Versuch der Anmeldung)

Stand 12/2026. Grundlage: ADR 0009 im Home-Lab-Repo, Schritt 1. Diese kleine App klärt nur, ob die Anmeldung über Cloudflare
Access aus einer Android-App heraus funktioniert. Sie zeigt keine Widgets, bestellt nichts und kennt nur eine Testinstanz mit
**erfundenen Daten**. Nach dem Versuch (höchstens 14 Tage) werden Ordner und CI-Ablauf entfernt.

- **Bauen:** Ablauf „Android-Versuch“ in GitHub Actions; die Installationsdatei `app-debug.apk` liegt beim Lauf unter „Artifacts“.
  Nur die Datei aus einem selbst gestarteten Lauf auf `main` installieren (Run workflow), nie die aus einem Pull Request.
  Jeder Lauf signiert mit einem neuen Wegwerf-Schlüssel. Vor einer neueren Testversion die alte deinstallieren.
- **Aufbau, Prüfschritte und Abbau:** Home-Lab-Repo, `docs/anleitungen/homebase-app-versuch.md`.
- **Paketname:** `versuch.homebase.anmeldung`. Der spätere Paketname kommt hier absichtlich nicht vor: Er darf vor der
  Registrierung bei Google auf keinem Gerät gewesen sein.
- **Rückleitung nach der Anmeldung:** `homebase-versuch://anmeldung`
- **Protokoll in der App:** enthält keine Schlüssel, keine Testadresse und keine E-Mail-Adressen und lässt sich teilen.

| Datei | Inhalt |
| --- | --- |
| `Anmeldung.kt` | Anmeldung (OAuth mit PKCE), Erneuern, Abruf; ohne Android-Teile, mit Tests |
| `HttpNetz.kt` | Netzzugriff mit Bordmitteln, nur HTTPS, ohne Umleitungen |
| `Ablage.kt` | verschlüsselter Speicher (Android-Schlüsselspeicher), nicht in der Sicherung |
| `MainActivity.kt` | eine Seite mit den Schritten und dem Protokoll |
