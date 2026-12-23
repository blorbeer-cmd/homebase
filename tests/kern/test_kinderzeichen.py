"""Farbe und Foto eines Kindes: nur angebotene Farben und nur kleine JPEG werden angenommen. Erfundene Daten."""

import base64
import re
import unittest
from pathlib import Path

from .app import kinderzeichen


def jpeg(laenge: int = 200, anfang: bytes = b"\xff\xd8\xff", ende: bytes = b"\xff\xd9") -> str:
    return "data:image/jpeg;base64," + base64.b64encode(anfang + bytes(laenge - len(anfang) - len(ende)) + ende).decode()


class Kinderzeichen(unittest.TestCase):
    def test_farbe(self):
        self.assertEqual([kinderzeichen.farbe_pruefen(w) for w in (None, "", "blau")], [None, None, "blau"])
        for falsch in ("lila", "Blau", 3, ["blau"], "blau; color: red"):
            with self.subTest(falsch=falsch), self.assertRaises(ValueError):
                kinderzeichen.farbe_pruefen(falsch)

    def test_foto(self):
        self.assertEqual([kinderzeichen.foto_pruefen(w) for w in (None, "")], [None, None])
        for laenge in (200, kinderzeichen.MAX_FOTO):
            self.assertEqual(kinderzeichen.foto_pruefen(jpeg(laenge)), jpeg(laenge))
        for falsch in (jpeg(kinderzeichen.MAX_FOTO + 1), jpeg(anfang=b"<sv"), jpeg(ende=b"xx"), jpeg()[:-3], jpeg() + "\n", 7, {},
                       "https://example.org/bild.jpg", "data:image/svg+xml;base64,PHN2Zz4=", "data:image/jpeg;base64,", "data:image/jpeg;base64,%%%"):
            with self.subTest(falsch=str(falsch)[:40]), self.assertRaises(ValueError):
                kinderzeichen.foto_pruefen(falsch)

    def test_oberflaeche_kennt_dieselben_farben(self):
        ordner = Path(kinderzeichen.__file__).parents[1] / "static" / "bestellung"
        skript, stil = (ordner / "kinderzeichen.js").read_text(encoding="utf-8"), (ordner / "bestellung.css").read_text(encoding="utf-8")
        self.assertEqual(tuple(re.findall(r'\["(\w+)", "\w+"\]', skript.split("FARBEN = ", 1)[1].split("\n", 1)[0])), kinderzeichen.FARBEN)
        self.assertEqual(tuple(re.findall(r"\.farbe-(\w+) \{ --kind: #[0-9a-f]{6}; \}", stil)), kinderzeichen.FARBEN)


if __name__ == "__main__":
    unittest.main()
