"""Ablage für Zugangsdaten der echten Quellen (lesender Pilot).

Unter Windows liegen Zugangsdaten ausschließlich im Windows-Anmeldespeicher (Anmeldeinformationsverwaltung),
wie beim Windows-Prototyp, aber unter eigenen Namen ("homebase/..."). Auf anderen Systemen (später der
Home-Lab-Server) liegen sie als einzelne Dateien in einem eigenen Ordner mit Rechten nur für den Dienst
(HOMEBASE_GEHEIMORDNER), nie im Datenordner und nie im Repo. Werte werden nie ausgegeben oder protokolliert.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from .bestellkern import schnittstellen as _kern_schnittstellen

PRAEFIX = "homebase/"
_NAME = re.compile(r"^[a-z0-9._@/-]{1,200}$")


GeheimFehler = _kern_schnittstellen.GeheimFehler  # dieselbe Klasse wie im gemeinsamen Bestellkern (mensamax.lesen fängt sie)


def _pruefen(name: str) -> str:
    name = name.strip().casefold()
    if not _NAME.match(name) or ".." in name:
        raise GeheimFehler("Ungültiger Name für einen Zugang.")
    return PRAEFIX + name


class Speicher:
    """Schnittstelle: lesen (None, wenn nicht vorhanden), schreiben, loeschen."""

    def lesen(self, name: str) -> str | None:  # pragma: no cover - Schnittstelle
        raise NotImplementedError

    def schreiben(self, name: str, wert: str) -> None:  # pragma: no cover - Schnittstelle
        raise NotImplementedError

    def loeschen(self, name: str) -> bool:  # pragma: no cover - Schnittstelle
        raise NotImplementedError

    def alle_loeschen(self, praefix: str = "") -> int:  # pragma: no cover - Schnittstelle
        """Löscht alle Zugänge von homebase, deren Name mit praefix beginnt ("" = alle)."""
        """Widerruf: löscht jeden von homebase gespeicherten Zugang, auch nicht mehr zugeordnete."""
        raise NotImplementedError


class Windows(Speicher):
    """Windows-Anmeldespeicher über pywin32 (wie der Prototyp)."""

    NICHT_GEFUNDEN = 1168

    def __init__(self):
        try:
            import pywintypes  # noqa: F401
            import win32cred
        except ImportError as fehler:
            raise GeheimFehler("pywin32 fehlt. Bitte 'python -m pip install -r requirements.txt' ausführen.") from fehler
        self._cred = win32cred

    def lesen(self, name: str) -> str | None:
        import pywintypes
        try:
            eintrag = self._cred.CredRead(_pruefen(name), self._cred.CRED_TYPE_GENERIC)
        except pywintypes.error as fehler:
            if fehler.winerror == self.NICHT_GEFUNDEN:
                return None
            raise GeheimFehler("Windows-Anmeldespeicher nicht lesbar.") from None
        return eintrag["CredentialBlob"].decode("utf-16-le")

    def schreiben(self, name: str, wert: str) -> None:
        import pywintypes
        try:
            self._cred.CredWrite({"Type": self._cred.CRED_TYPE_GENERIC, "TargetName": _pruefen(name),
                                  "UserName": "homebase", "CredentialBlob": wert,
                                  "Persist": self._cred.CRED_PERSIST_LOCAL_MACHINE})
        except pywintypes.error:
            raise GeheimFehler("Windows-Anmeldespeicher nicht änderbar; Zugang nicht gespeichert.") from None

    def loeschen(self, name: str) -> bool:
        import pywintypes
        try:
            self._cred.CredDelete(_pruefen(name), self._cred.CRED_TYPE_GENERIC)
        except pywintypes.error as fehler:
            if fehler.winerror == self.NICHT_GEFUNDEN:
                return False
            raise GeheimFehler("Windows-Anmeldespeicher nicht änderbar.") from None
        return True

    def alle_loeschen(self, praefix: str = "") -> int:
        import pywintypes
        anfang = _pruefen(praefix) if praefix else PRAEFIX
        try:
            eintraege = self._cred.CredEnumerate(anfang + "*", 0) or []
        except pywintypes.error as fehler:
            if fehler.winerror == self.NICHT_GEFUNDEN:
                return 0
            raise GeheimFehler("Windows-Anmeldespeicher nicht lesbar.") from None
        anzahl = 0
        for eintrag in eintraege:
            name = eintrag["TargetName"]
            if name.startswith(anfang) and eintrag["Type"] == self._cred.CRED_TYPE_GENERIC:
                try:
                    self._cred.CredDelete(name, self._cred.CRED_TYPE_GENERIC)
                except pywintypes.error:
                    raise GeheimFehler("Windows-Anmeldespeicher nicht änderbar; nicht alle Zugänge gelöscht.") from None
                anzahl += 1
        return anzahl


class Ordner(Speicher):
    """Je Zugang eine Datei (Rechte 600) in einem Ordner nur für den Dienst (Rechte 700)."""

    def __init__(self, ordner: Path | str):
        self.ordner = Path(ordner)
        if not self.ordner.is_dir():
            raise GeheimFehler(f"Ordner für Zugangsdaten '{self.ordner}' existiert nicht.")
        if os.name != "nt" and self.ordner.stat().st_mode & 0o077:
            raise GeheimFehler(f"Ordner für Zugangsdaten '{self.ordner}' ist für andere lesbar (chmod 700 nötig).")
        if not os.access(self.ordner, os.R_OK | os.W_OK | os.X_OK):
            # Schon beim Start melden, nicht erst beim ersten Abruf (Codex-Review PR #18): z. B. nach einem Umzug gehört der
            # Ordner noch root, homebase läuft aber als eigener Benutzer.
            raise GeheimFehler(f"Ordner für Zugangsdaten '{self.ordner}' ist für homebase nicht les- und beschreibbar. Der "
                               f"Ordner muss dem Benutzer gehören, unter dem homebase läuft (Server: chown 65534:65534).")

    def _unterordner(self, name: str) -> Path:
        """Je erstem Namensteil (Bereich eines Datenordners) ein Unterordner; der Name verrät nichts."""
        erster = _pruefen(name).removeprefix(PRAEFIX).split("/")[0]
        return self.ordner / ("b" + hashlib.sha256(erster.encode("utf-8")).hexdigest()[:32])

    def _datei(self, name: str) -> Path:
        return self._unterordner(name) / hashlib.sha256(_pruefen(name).encode("utf-8")).hexdigest()

    def lesen(self, name: str) -> str | None:
        try:
            return self._datei(name).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError):
            raise GeheimFehler("Ordner für Zugangsdaten nicht lesbar.") from None

    def schreiben(self, name: str, wert: str) -> None:
        ziel = self._datei(name)
        try:
            ziel.parent.mkdir(mode=0o700, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=ziel.parent, delete=False) as datei:
                os.chmod(datei.name, 0o600)
                datei.write(wert)
            os.replace(datei.name, ziel)
        except OSError:
            raise GeheimFehler("Ordner für Zugangsdaten nicht beschreibbar; Zugang nicht gespeichert.") from None

    def loeschen(self, name: str) -> bool:
        try:
            self._datei(name).unlink()
        except FileNotFoundError:
            return False
        except OSError:
            raise GeheimFehler("Ordner für Zugangsdaten nicht änderbar.") from None
        return True

    def alle_loeschen(self, praefix: str = "") -> int:
        """Der Ordner gehört nur homebase: jede Zugangsdatei (64 Hex-Zeichen) löschen, mit praefix nur die seines
        Bereichs (erster Namensteil, z. B. "ordner-…/")."""
        if praefix and not praefix.endswith("/"):
            raise GeheimFehler("Löschen nur für einen ganzen Bereich.")
        ordner = [self._unterordner(praefix + "x")] if praefix else \
            [self.ordner, *(d for d in self.ordner.iterdir() if d.is_dir() and d.name.startswith("b"))]
        anzahl = 0
        try:
            for o in ordner:
                for datei in (o.iterdir() if o.is_dir() else []):
                    if datei.is_file() and len(datei.name) == 64 and all(z in "0123456789abcdef" for z in datei.name):
                        datei.unlink()
                        anzahl += 1
        except OSError:
            raise GeheimFehler("Ordner für Zugangsdaten nicht änderbar; nicht alle Zugänge gelöscht.") from None
        return anzahl


class Speicherintern(Speicher):
    """Nur für Tests: hält Werte im Arbeitsspeicher."""

    def __init__(self, werte: dict[str, str] | None = None):
        self.werte = {_pruefen(k): v for k, v in (werte or {}).items()}

    def lesen(self, name: str) -> str | None:
        return self.werte.get(_pruefen(name))

    def schreiben(self, name: str, wert: str) -> None:
        self.werte[_pruefen(name)] = wert

    def loeschen(self, name: str) -> bool:
        return self.werte.pop(_pruefen(name), None) is not None

    def alle_loeschen(self, praefix: str = "") -> int:
        anfang = _pruefen(praefix) if praefix else PRAEFIX
        namen = [n for n in self.werte if n.startswith(anfang)]
        for n in namen:
            del self.werte[n]
        return len(namen)


_BEREICH = re.compile(r"^ordner-[0-9a-f]{16}$")


class Bereich(Speicher):
    """Zugänge eines Datenordners. Der Anmeldespeicher ist für alle Datenordner auf dem PC gemeinsam; jeder Datenordner
    hat deshalb einen eigenen Namensbereich (homebase/<kennung>/…). Lesen, Trennen und Widerruf betreffen nur ihn."""

    def __init__(self, ablage: Speicher, kennung: str):
        if not _BEREICH.match(kennung):
            raise GeheimFehler("Ungültige Kennung des Datenordners.")
        self.ablage, self.kennung = ablage, kennung

    def _name(self, name: str) -> str:
        return f"{self.kennung}/{name}"

    def lesen(self, name: str) -> str | None:
        return self.ablage.lesen(self._name(name))

    def schreiben(self, name: str, wert: str) -> None:
        self.ablage.schreiben(self._name(name), wert)

    def loeschen(self, name: str) -> bool:
        return self.ablage.loeschen(self._name(name))

    def alle_loeschen(self, praefix: str = "") -> int:
        return self.ablage.alle_loeschen(self._name(praefix))


def fuer_datenordner(speicher, ablage: Speicher | None = None) -> Bereich:
    """Zugänge des Datenordners von speicher (speicher.Speicher) im gemeinsamen Anmeldespeicher."""
    return Bereich(ablage if ablage is not None else standard(), speicher.geheim_bereich())


def server_betrieb() -> bool:
    """HOMEBASE_SERVER=ein: homebase läuft auf dem Home-Lab-Server (ADR 0007, Schritt 6; docs/server-betrieb.md)."""
    wert = os.environ.get("HOMEBASE_SERVER", "").strip().lower()
    if wert not in ("", "aus", "ein"):
        raise GeheimFehler("HOMEBASE_SERVER muss 'ein' oder 'aus' sein (ohne Angabe: aus).")
    return wert == "ein"


def eigener_datentraeger_pruefen(ordner: Path | str, datenordner: Path | str | None) -> None:
    """Server: Der Ordner für Zugangsdaten muss ein eigener, eingehängter Datenträger sein (ADR 0007), nicht nur ein Ordner.

    Geprüft wird, dass er ein Einhängepunkt ist und auf einem anderen Gerät liegt als der Datenordner. Fehlt der Datenträger
    auf der VM, zeigt der Pfad auf einen leeren Ordner der Systemplatte: dann teilt er sich das Gerät mit dem Datenordner
    (beide auf der Systemplatte) und der Start wird verweigert, statt Zugangsdaten in die normale Sicherung zu schreiben.
    """
    pfad = Path(ordner)
    hinweis = ("Den eigenen Datenträger für Zugangsdaten auf der VM einhängen (docs/server-betrieb.md) und homebase "
               "neu starten.")
    try:
        geheim_geraet = pfad.stat().st_dev
        daten_geraet = Path(datenordner).stat().st_dev if datenordner else None
    except OSError:
        raise GeheimFehler(f"Ordner für Zugangsdaten '{pfad}' fehlt. {hinweis}") from None
    if not os.path.ismount(pfad):
        raise GeheimFehler(f"Ordner für Zugangsdaten '{pfad}' ist kein eingehängter Datenträger. {hinweis}")
    if daten_geraet is None or geheim_geraet == daten_geraet:
        raise GeheimFehler(f"Ordner für Zugangsdaten '{pfad}' liegt auf demselben Datenträger wie der Datenordner. {hinweis}")


def standard() -> Speicher:
    """Windows-Anmeldespeicher unter Windows (verbindlich), sonst HOMEBASE_GEHEIMORDNER (Server: eigener Datenträger)."""
    ordner = os.environ.get("HOMEBASE_GEHEIMORDNER")
    if os.name == "nt":
        # Unter Windows nie eine Dateiablage: Dort fehlt die Rechteprüfung, Werte lägen im Klartext.
        if ordner:
            raise GeheimFehler("HOMEBASE_GEHEIMORDNER ist unter Windows nicht erlaubt. Zugangsdaten liegen nur im "
                               "Windows-Anmeldespeicher. Bitte die Variable entfernen.")
        if server_betrieb():
            raise GeheimFehler("HOMEBASE_SERVER=ein gilt nur auf dem Home-Lab-Server, nicht unter Windows.")
        return Windows()
    if server_betrieb():
        if not ordner:
            raise GeheimFehler("HOMEBASE_SERVER=ein braucht HOMEBASE_GEHEIMORDNER auf dem eigenen Datenträger.")
        eigener_datentraeger_pruefen(ordner, os.environ.get("HOMEBASE_DATENORDNER"))
    if ordner:
        return Ordner(ordner)
    raise GeheimFehler("Keine Ablage für Zugangsdaten: unter Windows den Anmeldespeicher nutzen, sonst "
                       "HOMEBASE_GEHEIMORDNER auf einen Ordner mit Rechten 700 setzen.")
