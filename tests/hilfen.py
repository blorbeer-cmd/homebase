"""Erfundene Testdaten für zwei Kinder, unabhängig von der Demo-Datei."""

import copy

from homebase import daten

GRUNDDATEN = {
    "personen": [
        {"id": "mama", "name": "Mama", "art": "elternteil"},
        {"id": "papa", "name": "Papa", "art": "elternteil"},
        {"id": "omi-opa", "name": "Omi + Opa", "art": "grosseltern"},
    ],
    "kinder": [
        {"id": "anna", "name": "Anna", "kuerzel": "A"},
        {"id": "ben", "name": "Ben", "kuerzel": "B"},
    ],
    "wochenrhythmus": [
        {
            "gueltig_ab": "2026-01-01",
            "kinder": {
                kind: {
                    **{
                        tag: {"kita": True, "bringen": "08:00", "bringt": "papa", "abholen": "15:00", "holt": "mama", "essen": True}
                        for tag in ("mo", "di", "mi", "do", "fr")
                    },
                    "sa": {"kita": False},
                    "so": {"kita": False},
                }
                for kind in ("anna", "ben")
            },
        }
    ],
    "schliesstage": [],
    "ausnahmen": [],
    "essen": {"quelle": "Test", "eintraege": [], "guthaben": []},
    "kalender": [],
    "termine": [],
}


def testdaten(**aenderungen) -> dict:
    """Gibt geprüfte Testdaten zurück; Schlüssel aus aenderungen ersetzen die Grunddaten."""
    roh = copy.deepcopy(GRUNDDATEN)
    roh.update(copy.deepcopy(aenderungen))
    return daten.pruefen(roh)


def roh_mit(**aenderungen) -> dict:
    roh = copy.deepcopy(GRUNDDATEN)
    roh.update(copy.deepcopy(aenderungen))
    return roh


def ansicht_oeffnen(seite, ziel: str) -> None:
    """Wechselt im angemeldeten Browser zur Adresse `ziel` (z. B. "#/tag/2026-12-03") und wartet, bis die App diese Ansicht
    gezeichnet hat (#inhalt[data-route]). Ohne das Warten tippt ein Test nach page.goto() mitunter noch in die alte
    Ansicht; deren Dialog schließt das folgende hashchange-Ereignis dann wieder (zufällige Fehler in der CI)."""
    seite.evaluate("""ziel => {
        if (location.hash === ziel) return;
        delete document.getElementById("inhalt").dataset.route;
        location.hash = ziel;
    }""", ziel)
    seite.locator(f'#inhalt[data-route="{ziel}"]').wait_for(state="attached")


HANDY_TIPP = 36  # Berührungsfläche am Handy mit persönlichem Zugang, sonst 44 (DESIGN.md, „Stufe 2“)


def beruehrhoehe(seite, ort):
    """Höhe der Fläche, die ein Tipp auf das Element trifft (sichtbare Höhe plus unsichtbare Verlängerung).

    Textknöpfe sind 40 px hoch und reichen per ``::before`` bis 44 px (DESIGN.md, „Knöpfe, Abstände und Fenster“).
    Gemessen wird, wie weit oberhalb und unterhalb des Knopfs ein Tipp noch den Knopf selbst trifft.
    """
    kasten = ort.bounding_box()
    mitte = kasten["x"] + kasten["width"] / 2
    ort.evaluate("e => e.scrollIntoView({ block: 'center' })")
    kasten = ort.bounding_box()
    treffer = seite.evaluate("""([ort, x, oben, unten]) => {
        const knopf = ort;
        let o = 0, u = 0;
        for (let d = 1; d <= 12; d++) { const e = document.elementFromPoint(x, oben - d); if (e && (e === knopf || knopf.contains(e))) o = d; else break; }
        for (let d = 1; d <= 12; d++) { const e = document.elementFromPoint(x, unten + d); if (e && (e === knopf || knopf.contains(e))) u = d; else break; }
        return [o, u];
    }""", [ort.element_handle(), mitte, kasten["y"], kasten["y"] + kasten["height"] - 1])
    return kasten["height"] + treffer[0] + treffer[1]


def ausnahme_formular(seite) -> None:
    """Öffnet das Fenster „Ausnahme eintragen“, falls es noch zu ist (aus einem Hinweis vorausgefüllt ist es schon offen)."""
    seite.locator("#ausnahme-dialog").wait_for(state="attached")
    if not seite.locator("#ausnahme-dialog").evaluate("d => d.open"):
        seite.locator("#ausnahme-neu").click()
    seite.locator("#ausnahme-titel").wait_for()
    # Am Handy gleitet das Fenster von unten herein. Wer dabei misst und danach auf die Stelle tippt, trifft daneben (CI vom 26.12.2026).
    seite.wait_for_function("() => !document.querySelector('#ausnahme-dialog').getAnimations().length")


def ausnahme_schliessen(seite) -> None:
    """Schließt das Fenster „Ausnahme eintragen“; ein begonnener Entwurf bleibt erhalten."""
    seite.locator("#ausnahme-dialog").get_by_role("button", name="Schließen").click()
    seite.wait_for_function("() => !document.querySelector('#ausnahme-dialog')?.open")


def ausnahme_loeschen(seite, eintrag) -> None:
    """Löscht eine Ausnahme der Liste (``eintrag`` ist ihre Zeile) und bestätigt das im Fenster „Ausnahme löschen?“."""
    eintrag.get_by_role("button", name="Ausnahme löschen", exact=False).first.click()
    seite.get_by_role("dialog", name="Ausnahme löschen?").get_by_role("button", name="Löschen", exact=True).click()


def ausnahme_tage_waehlen(seite, von: str, bis: str | None = None) -> None:
    """Wählt im Monatskalender des Ausnahmeformulars einen Tag (``von``) oder einen Zeitraum (``von`` bis ``bis``).

    Datumsfelder gibt es dort nicht mehr (DESIGN.md, „Ausnahmen“); der Kalender ist der einzige Weg. Der Monat wird
    bei Bedarf mit „Nächster Monat“ weitergeblättert, genau wie von Hand.
    """
    kalender = seite.locator("form .zeitraum-monat")

    def antippen(tag: str) -> None:
        ziel = kalender.locator(f"[data-datum='{tag}']:not([data-nachbarmonat])")
        for _ in range(12):
            if ziel.count():
                break
            kalender.get_by_role("button", name="Nächster Monat").click()
        ziel.click()

    antippen(von)
    if bis and bis != von:
        antippen(bis)


def ausnahme_kinder_waehlen(seite, *kinder: str) -> None:
    """Formular „Ausnahme eintragen“: genau diese Kinder ankreuzen (Feld „Wer?“ mit Kästchen je Kind)."""
    seite.locator("#a-wer input[type=checkbox]").first.wait_for()
    for box in seite.locator("#a-wer input[type=checkbox]").all():
        box.set_checked(box.get_attribute("value") in kinder)


def ausnahme_kinder(seite) -> str:
    """Formular „Ausnahme eintragen“: angekreuzte Kinder, durch Komma getrennt."""
    return ",".join(b.get_attribute("value") for b in seite.locator("#a-wer input[type=checkbox]").all() if b.is_checked())
