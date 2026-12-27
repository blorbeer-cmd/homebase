"""Tests für .github/scripts/image-veroeffentlichen.sh (Ablauf image.yml).

Kernregel: Der Kanal :main wird nur vorwärts verschoben. Ein wiederholter Lauf für einen älteren
Commit darf :main nicht zurücksetzen, sonst wechselt der Home-Lab-Server auf alten Code.
Echtes Git, simuliertes Docker; keine Registry, kein Netzwerk.
"""

import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

SKRIPT = Path(__file__).resolve().parent.parent / ".github" / "scripts" / "image-veroeffentlichen.sh"
REPO = "ghcr.io/beispiel/homebase"

FAKE_DOCKER = textwrap.dedent(
    """\
    #!/usr/bin/env bash
    echo "$*" >> "$FAKE_LOG"
    ziel="${@: -1}"
    case "$ziel" in *:main) zustand="$FAKE_MAIN" ;; *) zustand="$FAKE_VERSION" ;; esac
    case "$1" in
      login) cat >/dev/null; exit 0 ;;  # liest das Token wie die echte CLI; sonst bricht printf davor zufällig mit SIGPIPE (141) ab
      logout|push|tag) exit 0 ;;
      manifest)
        # Löst wie die echte CLI auch verlinkte Manifeste auf (TEILMANIFEST: eines fehlt).
        case "$zustand" in
          ""|TEILMANIFEST) echo "no such manifest: $ziel"; exit 1 ;;
          FEHLER) echo "denied: permission"; exit 1 ;;
          *) echo "{}" ;;
        esac ;;
      pull)
        # SCHICHT: Tag vorhanden, eine Image-Schicht antwortet aber mit 404.
        case "$zustand" in
          ""|SCHICHT) echo "not found"; exit 1 ;;
          TEILMANIFEST) echo "manifest unknown"; exit 1 ;;
          FEHLER) echo "denied: permission"; exit 1 ;;
          *) exit 0 ;;
        esac ;;
      image)
        # Bauzeitpunkt des veröffentlichten :main (FAKE_ERSTELLT; FEHLER = nicht lesbar).
        case "$*" in *Created*)
          [ "${FAKE_ERSTELLT:-}" = FEHLER ] && exit 1
          echo "${FAKE_ERSTELLT:-2099-01-01T00:00:00.123456789Z}"; exit 0 ;;
        esac
        [ "$zustand" = LEER ] && echo "<no value>" || echo "$zustand" ;;
    esac
    """
)

# Registry-Abfrage nach dem Manifest des Tags selbst: 200 vorhanden, 404 fehlt, sonst Fehler.
FAKE_CURL = textwrap.dedent(
    """\
    #!/usr/bin/env bash
    url="${@: -1}"
    case "$url" in */token\?*) echo '{"token":"test"}'; exit 0 ;; esac
    case "$url" in */manifests/main) zustand="$FAKE_MAIN" ;; *) zustand="$FAKE_VERSION" ;; esac
    case "$zustand" in
      "") printf 404 ;;
      FEHLER) printf 403 ;;
      *) printf 200 ;;
    esac
    """
)


@unittest.skipUnless(os.name != "nt" and shutil.which("bash") and shutil.which("git"), "braucht bash und git (Linux)")
class KanalNurVorwaerts(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.docker = self.tmp / "docker"
        self.docker.write_text(FAKE_DOCKER)
        self.docker.chmod(0o755)
        self.curl = self.tmp / "curl"
        self.curl.write_text(FAKE_CURL)
        self.curl.chmod(0o755)
        self.git = self.tmp / "repo"
        self.git.mkdir()
        self._git("init", "-q")
        self.commits = []
        for nr in range(3):
            (self.git / "datei.txt").write_text(f"Stand {nr}\n")
            self._git("add", "datei.txt")
            self._git("-c", "user.name=Test", "-c", "user.email=t@example.org", "commit", "-qm", f"Stand {nr}")
            self.commits.append(self._git("rev-parse", "HEAD").strip())

        # Simulierte letzte Revision aus dem alten Repo (im Test-Repo unbekannt).
        self.alt = "7" * 40

    def _git(self, *args):
        return subprocess.run(["git", *args], cwd=self.git, check=True, capture_output=True, text=True).stdout

    def _lauf(self, kandidat, veroeffentlicht, version_vorhanden="", erstellt=None):
        log = self.tmp / "aufrufe.log"
        log.write_text("")
        env = dict(
            os.environ,
            DOCKER=str(self.docker),
            CURL=str(self.curl),
            FAKE_LOG=str(log),
            FAKE_MAIN=veroeffentlicht,
            FAKE_VERSION=version_vorhanden,
            REPO=REPO,
            VERSION=f"main-20261204-{kandidat[:7]}",
            COMMIT=kandidat,
            GH_TOKEN="test-token-kein-echter",
            GITHUB_STEP_SUMMARY="",
            ALT_REVISION=self.alt[:7],
        )
        if erstellt is not None:
            env["FAKE_ERSTELLT"] = erstellt
        ergebnis = subprocess.run(["bash", str(SKRIPT)], cwd=self.git, env=env, capture_output=True, text=True)
        return ergebnis, log.read_text().splitlines()

    def _main_gepusht(self, aufrufe):
        return f"push {REPO}:main" in aufrufe

    def _version(self, commit):
        return f"{REPO}:main-20261204-{commit[:7]}"

    def test_erste_veroeffentlichung_setzt_main(self):
        ergebnis, aufrufe = self._lauf(self.commits[0], "")
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertIn(f"push {REPO}:main-20261204-{self.commits[0][:7]}", aufrufe)
        self.assertTrue(self._main_gepusht(aufrufe))

    def test_neuerer_commit_verschiebt_main(self):
        ergebnis, aufrufe = self._lauf(self.commits[2], self.commits[0])
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertTrue(self._main_gepusht(aufrufe))
        # Feste Version kommt vor dem Kanal, damit :main nie auf ein fehlendes Image zeigt.
        self.assertLess(aufrufe.index(f"push {REPO}:main-20261204-{self.commits[2][:7]}"),
                        aufrufe.index(f"push {REPO}:main"))

    def test_wiederholter_alter_lauf_setzt_main_nicht_zurueck(self):
        ergebnis, aufrufe = self._lauf(self.commits[1], self.commits[2])
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertIn(f"push {REPO}:main-20261204-{self.commits[1][:7]}", aufrufe)
        self.assertFalse(self._main_gepusht(aufrufe))

    def test_wiederholung_desselben_commits_laesst_main_stehen(self):
        # Ein Neubau hat einen neuen Digest; der Server würde dieselbe Version sonst neu ausrollen.
        ergebnis, aufrufe = self._lauf(self.commits[1], self.commits[1])
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertIn(f"push {REPO}:main-20261204-{self.commits[1][:7]}", aufrufe)
        self.assertFalse(self._main_gepusht(aufrufe))

    def test_unbekannter_veroeffentlichter_commit_laesst_main_stehen(self):
        # Altes Image, aber nach dem neuen Commit gebaut (Standard: 2099).
        ergebnis, aufrufe = self._lauf(self.commits[2], self.alt)
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertFalse(self._main_gepusht(aufrufe))

    def test_altes_image_aus_dem_umzug_wird_ersetzt(self):
        # Umzug ins neue Repo (05.12.2026): :main zeigte auf das letzte Image des alten Repos, das
        # vor dem neuen Commit gebaut wurde. Sonst rückte :main nie mehr vor.
        ergebnis, aufrufe = self._lauf(self.commits[2], self.alt, erstellt="2000-01-01T00:00:00.5Z")
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertTrue(self._main_gepusht(aufrufe))
        self.assertIn("alten Repo", ergebnis.stdout)
        self.assertLess(aufrufe.index(f"push {REPO}:main-20261204-{self.commits[2][:7]}"),
                        aufrufe.index(f"push {REPO}:main"))

    def test_anderer_unbekannter_revisionswert_laesst_main_stehen(self):
        # Review PR #16: nur das bekannte Alt-Image ist ausgenommen, kein beliebiger fremder Wert.
        for wert in ("unknown", "f" * 40, self.alt[:7], self.alt[:7] + "x" * 33):
            with self.subTest(wert=wert):
                ergebnis, aufrufe = self._lauf(self.commits[2], wert, erstellt="2000-01-01T00:00:00Z")
                self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
                self.assertFalse(self._main_gepusht(aufrufe))

    def test_altes_image_ohne_lesbaren_bauzeitpunkt_laesst_main_stehen(self):
        for erstellt in ("FEHLER", "kein Datum", ""):
            with self.subTest(erstellt=erstellt):
                ergebnis, aufrufe = self._lauf(self.commits[2], self.alt, erstellt=erstellt)
                self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
                self.assertFalse(self._main_gepusht(aufrufe))

    def test_alter_lauf_bleibt_hinter_bekanntem_commit_trotz_altem_image(self):
        # Die Ausnahme gilt nur für unbekannte Commits: ein bekannter neuerer Stand bleibt stehen.
        ergebnis, aufrufe = self._lauf(self.commits[1], self.commits[2], erstellt="2000-01-01T00:00:00Z")
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertFalse(self._main_gepusht(aufrufe))

    def test_vorhandene_feste_version_wird_nicht_neu_hochgeladen(self):
        # Wiederholter Lauf: Die schon veröffentlichte feste Version bleibt, :main wird aus ihr gesetzt.
        ergebnis, aufrufe = self._lauf(self.commits[2], self.commits[0], version_vorhanden=self.commits[2])
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stderr)
        self.assertNotIn(f"push {self._version(self.commits[2])}", aufrufe)
        self.assertIn(f"tag {self._version(self.commits[2])} {REPO}:main", aufrufe)
        self.assertTrue(self._main_gepusht(aufrufe))

    def test_feste_version_eines_anderen_commits_bricht_ab(self):
        ergebnis, aufrufe = self._lauf(self.commits[2], self.commits[0], version_vorhanden=self.commits[1])
        self.assertNotEqual(ergebnis.returncode, 0)
        self.assertFalse(any(a.startswith("push ") for a in aufrufe))

    def test_kanal_mit_fehlendem_teilmanifest_bricht_ab(self):
        # Tag :main vorhanden, ein verlinktes Manifest fehlt: kein „Tag fehlt“, :main bleibt.
        ergebnis, aufrufe = self._lauf(self.commits[1], "TEILMANIFEST")
        self.assertNotEqual(ergebnis.returncode, 0)
        self.assertFalse(self._main_gepusht(aufrufe))

    def test_feste_version_mit_fehlendem_teilmanifest_bricht_ab(self):
        ergebnis, aufrufe = self._lauf(self.commits[2], self.commits[0], version_vorhanden="TEILMANIFEST")
        self.assertNotEqual(ergebnis.returncode, 0)
        self.assertFalse(any(a.startswith("push ") for a in aufrufe))

    def test_nicht_lesbare_feste_version_bricht_ab(self):
        ergebnis, aufrufe = self._lauf(self.commits[2], self.commits[0], version_vorhanden="FEHLER")
        self.assertNotEqual(ergebnis.returncode, 0)
        self.assertFalse(any(a.startswith("push ") for a in aufrufe))

    def test_kanal_ohne_revision_bleibt_stehen(self):
        ergebnis, aufrufe = self._lauf(self.commits[2], "LEER")
        self.assertNotEqual(ergebnis.returncode, 0)
        self.assertFalse(self._main_gepusht(aufrufe))
        self.assertIn("keine Revision", ergebnis.stderr)

    def test_kanal_mit_fehlender_schicht_bleibt_stehen(self):
        # Ein „not found“ beim Laden heißt nicht, dass :main fehlt: kein Überschreiben.
        ergebnis, aufrufe = self._lauf(self.commits[1], "SCHICHT")
        self.assertNotEqual(ergebnis.returncode, 0)
        self.assertFalse(self._main_gepusht(aufrufe))

    def test_feste_version_mit_fehlender_schicht_wird_nicht_ueberschrieben(self):
        ergebnis, aufrufe = self._lauf(self.commits[2], self.commits[0], version_vorhanden="SCHICHT")
        self.assertNotEqual(ergebnis.returncode, 0)
        self.assertFalse(any(a.startswith("push ") for a in aufrufe))

    def test_nicht_lesbarer_kanal_bricht_ab(self):
        ergebnis, aufrufe = self._lauf(self.commits[2], "FEHLER")
        self.assertNotEqual(ergebnis.returncode, 0)
        self.assertFalse(self._main_gepusht(aufrufe))
        self.assertNotIn("test-token-kein-echter", ergebnis.stdout + ergebnis.stderr)


if __name__ == "__main__":
    unittest.main()
