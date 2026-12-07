"""Führt einen Teil der Tests der Web-App aus, damit die CI sie auf parallele Läufe verteilen kann.

Aufruf: ``python -m tests.teilen <nummer> <anzahl>``, etwa ``python -m tests.teilen 2 3``.

Alle Teile finden dieselben Tests wie ``python -m unittest discover -s tests -t .`` in derselben
Reihenfolge. Test Nummer i (ab 0) gehört zu Teil ``i % anzahl + 1``. So läuft jeder Test in genau einem
Teil, kein Test entfällt, und lange Testklassen (etwa die Oberflächentests) verteilen sich gleichmäßig.
Ein Modul, das sich nicht laden lässt, erscheint als fehlschlagender Test in einem der Teile.
"""
import sys
import unittest


def einzeltests(suite):
    """Alle Tests einer verschachtelten Suite in der Reihenfolge, in der unittest sie ausführt."""
    for eintrag in suite:
        if isinstance(eintrag, unittest.TestSuite):
            yield from einzeltests(eintrag)
        else:
            yield eintrag


def teil(tests, nummer, anzahl):
    """Teil ``nummer`` (1 bis ``anzahl``) der Tests; alle Teile zusammen ergeben jeden Test genau einmal."""
    if not 1 <= nummer <= anzahl:
        raise ValueError(f"Teil {nummer} gibt es bei {anzahl} Teilen nicht.")
    return [test for index, test in enumerate(tests) if index % anzahl == nummer - 1]


def main(argumente):
    try:
        nummer, anzahl = (int(wert) for wert in argumente)
        alle = list(einzeltests(unittest.defaultTestLoader.discover("tests", top_level_dir=".")))
        gewaehlt = teil(alle, nummer, anzahl)
    except ValueError as fehler:
        print(f"Aufruf: python -m tests.teilen <nummer> <anzahl> ({fehler})", file=sys.stderr)
        return 2
    print(f"Teil {nummer} von {anzahl}: {len(gewaehlt)} von {len(alle)} Tests", flush=True)
    ergebnis = unittest.TextTestRunner(verbosity=2, durations=10).run(unittest.TestSuite(gewaehlt))
    return 0 if ergebnis.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
