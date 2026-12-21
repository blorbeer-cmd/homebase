# Neu für LunchLoop: Prüfung der Bestätigungsfrage im Portal (Mengenangaben).
"""Eine Bestätigungsfrage mit Zahl (außer Datum) ist nie die bekannte Einzelaktion."""

import unittest

from datetime import date

from .app import mensamax

dialog_passt = mensamax.dialog_passt


class DialogTests(unittest.TestCase):
    def test_mengenangaben_werden_abgelehnt(self):
        self.assertFalse(dialog_passt("Möchten Sie 10 Essen bestellen?", True))
        self.assertFalse(dialog_passt("Wollen Sie 2 Essen stornieren?", False))
        self.assertFalse(dialog_passt("Wollen Sie wirklich 3 Tage bestellen?", True))

    def test_mehrere_tage_oder_fremdes_datum_werden_abgelehnt(self):
        tag = date(2026, 12, 7)
        self.assertFalse(dialog_passt("Möchten Sie die Essen für 07.12.2026, 08.12.2026 bestellen?", True, tag))
        self.assertFalse(dialog_passt("Möchten Sie die Essen für 07.12.2026, 08.12.2026 bestellen?", True))
        self.assertFalse(dialog_passt("Wollen Sie die Bestellung für Dienstag, 08.12.2026 wirklich stornieren?", False, tag))
        self.assertFalse(dialog_passt("Wollen Sie die Bestellung für den 07.12.2025 wirklich stornieren?", False, tag))
        self.assertTrue(dialog_passt("Wollen Sie die Bestellung für Montag, 07.12.2026 wirklich stornieren?", False, tag))
        self.assertTrue(dialog_passt("Wollen Sie die Bestellung für Montag, 07.12.26 wirklich stornieren?", False, tag))

    def test_wochentage_muessen_zum_gewaehlten_tag_passen(self):
        tag = date(2026, 12, 7)  # Montag
        self.assertFalse(dialog_passt("Möchten Sie die Essen für Montag, Dienstag bestellen?", True, tag))
        self.assertFalse(dialog_passt("Möchten Sie das Essen für Dienstag bestellen?", True, tag))
        self.assertTrue(dialog_passt("Möchten Sie das Essen für Montag bestellen?", True, tag))

    def test_bekannte_einzelfrage_mit_datum_bleibt_gueltig(self):
        self.assertTrue(dialog_passt("Möchten Sie die Bestellung für Montag, 07.12.2026 wirklich stornieren?", False))
        self.assertTrue(dialog_passt("Wollen Sie wirklich bestellen?", True))


if __name__ == "__main__":
    unittest.main()
