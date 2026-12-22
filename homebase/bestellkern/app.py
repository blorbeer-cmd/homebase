"""Angaben der App, die den Bestellkern nutzt: Name und Wörter in Texten für Eltern.

Der Kern ist in LunchLoop und homebase byte-gleich (docs/bestellkern-abgleich.md, Abschnitt 5). Was eine App anders nennt, steht
hier als Angabe statt im Code. Die App setzt ihre Angaben genau einmal, bevor ein anderes Modul des Kerns geladen wird (in ihrem
Paket-`__init__.py`): Meldungstexte des Kerns entstehen beim Laden. Ein späteres Ändern wird abgelehnt, damit nie zwei Fassungen
derselben Meldung im Umlauf sind.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Angaben:
    name: str  # in Sätzen wie „LunchLoop liest beim nächsten Abruf nach.“
    einrichtung: str  # Wort für die Betreuung in Fristtexten („Kita“, „Betreuung“)
    kennwort_fehlt: str  # vollständiger Satz, wenn das MensaMax-Kennwort im Anmeldespeicher fehlt
    installieren: str  # vollständiger Satz, wie Playwright nachinstalliert wird
    trotz_frist_weg: str  # wie die Person „Trotzdem abbestellen“ erreicht, z. B. „den Tag wählen → „abbestellen …“ → …“


_angaben: Angaben | None = None
_gelesen = False


def setzen(angaben: Angaben) -> None:
    """Angaben der App festlegen. Nach dem ersten Lesen nur noch mit denselben Werten erlaubt."""
    global _angaben
    if not isinstance(angaben, Angaben):
        raise TypeError("Angaben erwartet.")
    if _gelesen and angaben != _angaben:
        raise RuntimeError("Die Angaben der App wurden schon gelesen und lassen sich nicht mehr ändern.")
    _angaben = angaben


def angaben() -> Angaben:
    """Die gesetzten Angaben. Fehlen sie, ist die App falsch eingebunden (RuntimeError statt namenloser Texte)."""
    global _gelesen
    if _angaben is None:
        raise RuntimeError("Der Bestellkern braucht die Angaben der App (bestellkern.app.setzen im Paket der App).")
    _gelesen = True
    return _angaben
