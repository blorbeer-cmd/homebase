#!/usr/bin/env bash
# Gemeinsame QA für homebase – lokal und in der CI identisch.
#
#   bash scripts/qa.sh
#
# Prüft: Markdown, YAML, gleiche Review-Skills, Tests der Web-App homebase, Python-Tests des
# Windows-Prototyps (nur unter Windows), Secret-Scan.
# Lokal fehlende Werkzeuge werden als "übersprungen" gemeldet; mit CI=true sind sie Pflicht.
set -uo pipefail

cd "$(dirname "$0")/.."

MARKDOWNLINT_VERSION="0.13.0"
YAMLLINT_VERSION="1.35.1"
GITLEAKS_VERSION="8.18.4"
GITLEAKS_SHA256_LINUX_X64="ba6dbb656933921c775ee5a2d1c13a91046e7952e9d919f9bac4cec61d628e7d"
TOOLS_DIR=".qa-tools"

STRICT="${CI:-false}"
failures=()
skipped=()

section() { printf '\n== %s ==\n' "$1"; }
fail()    { failures+=("$1"); printf 'FEHLER: %s\n' "$1"; }
skip() {
  if [ "$STRICT" = "true" ]; then
    fail "$1 (Werkzeug fehlt in der CI)"
  else
    skipped+=("$1"); printf 'ÜBERSPRUNGEN: %s\n' "$1"
  fi
}

# --- Markdown ---------------------------------------------------------------
section "Markdown (markdownlint-cli2 ${MARKDOWNLINT_VERSION})"
if command -v npx >/dev/null 2>&1; then
  if ! npx --yes "markdownlint-cli2@${MARKDOWNLINT_VERSION}" "**/*.md" "#node_modules" "#.qa-tools" "#.venv"; then
    fail "Markdown-Prüfung"
  fi
else
  skip "Markdown-Prüfung (npx nicht gefunden)"
fi

# --- YAML -------------------------------------------------------------------
section "YAML (yamllint)"
if ! command -v yamllint >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
  python3 -m pip install --quiet --user "yamllint==${YAMLLINT_VERSION}" >/dev/null 2>&1 || true
  export PATH="$HOME/.local/bin:$PATH"
fi
if command -v yamllint >/dev/null 2>&1; then
  if ! yamllint --strict .; then
    fail "YAML-Prüfung"
  fi
else
  skip "YAML-Prüfung (yamllint nicht verfügbar)"
fi

# --- Review-Skills synchron -------------------------------------------------
section "Review-Skills (Claude/Codex) synchron"
strip_frontmatter() { awk 'BEGIN{n=0} /^---$/ && n<2 {n++; next} n>=2 {print}' "$1"; }
if [ -f .claude/skills/pr-review/SKILL.md ] && [ -f .agents/skills/pr-review/SKILL.md ]; then
  if diff <(strip_frontmatter .claude/skills/pr-review/SKILL.md) <(strip_frontmatter .agents/skills/pr-review/SKILL.md) >/dev/null; then
    echo "OK: Prüfanleitungen identisch"
  else
    fail "Review-Skills unterscheiden sich (.claude vs. .agents)"
  fi
else
  fail "Review-Skill fehlt (.claude/skills/pr-review oder .agents/skills/pr-review)"
fi

# --- Gemeinsamer Bestellkern ------------------------------------------------------
section "Bestellkern byte-gleich mit LunchLoop (scripts/kern_abgleich.py)"
if command -v python3 >/dev/null 2>&1; then
  if ! python3 scripts/kern_abgleich.py; then
    fail "Bestellkern weicht vom übernommenen LunchLoop-Stand ab"
  fi
else
  skip "Bestellkern-Abgleich (python3 nicht gefunden)"
fi

# --- Python ---------------------------------------------------------------------
PY=""
if [ -x .venv/Scripts/python.exe ]; then
  PY=".venv/Scripts/python.exe"
elif [ "${OS:-}" = "Windows_NT" ] && command -v python >/dev/null 2>&1; then
  PY="python"
fi

# --- Tests der Web-App homebase -------------------------------------------------
# Regeln und API laufen überall. Der Browsertest (Playwright + Microsoft Edge) läuft, wo beides
# vorhanden ist; in der CI ist er im Windows-Job Pflicht (HOMEBASE_UI_PFLICHT=1).
section "Tests der Web-App homebase (Regeln, API, Oberfläche)"
HB_PY="$PY"
if [ -z "$HB_PY" ] && command -v python3 >/dev/null 2>&1; then
  HB_PY="python3"
fi
# Die Tests laufen in QA_TEILE gleichzeitigen Teilen (tests/teilen.py, Standard 3; 1 = nacheinander wie früher).
# Jeder Test läuft in genau einem Teil; die Ausgaben erscheinen danach Teil für Teil.
QA_TEILE="${QA_TEILE:-3}"
if [ -n "$HB_PY" ]; then
  if [ "$QA_TEILE" -le 1 ] 2>/dev/null; then
    if ! "$HB_PY" -m unittest discover -s tests -t . -v; then
      fail "Tests der Web-App homebase"
    fi
  else
    teile_dir="$(mktemp -d)"
    pids=()
    for nummer in $(seq 1 "$QA_TEILE"); do
      "$HB_PY" -m tests.teilen "$nummer" "$QA_TEILE" >"$teile_dir/$nummer.log" 2>&1 &
      pids+=("$!")
    done
    for nummer in $(seq 1 "$QA_TEILE"); do
      status=0
      wait "${pids[$((nummer - 1))]}" || status=$?
      printf -- '--- Teil %s von %s ---\n' "$nummer" "$QA_TEILE"
      cat "$teile_dir/$nummer.log"
      [ "$status" -eq 0 ] || fail "Tests der Web-App homebase (Teil $nummer von $QA_TEILE)"
    done
    rm -rf "$teile_dir"
  fi
else
  skip "Tests der Web-App homebase (Python nicht gefunden)"
fi

# --- Python-Tests des Prototyps ------------------------------------------------
section "Python-Tests (Windows-Prototyp, offline)"
if [ -n "$PY" ]; then
  if ! "$PY" -m unittest test_mensa -v; then
    fail "Python-Tests"
  fi
elif [ "${CI:-false}" = "true" ]; then
  echo "Läuft in der CI im eigenen Windows-Job (Tests)."
else
  skipped+=("Python-Tests (nur unter Windows mit Microsoft Edge)"); echo "ÜBERSPRUNGEN: Python-Tests (nur unter Windows)"
fi

# --- Secrets ----------------------------------------------------------------
section "Secret-Scan (gitleaks ${GITLEAKS_VERSION})"
GITLEAKS_BIN="$(command -v gitleaks || true)"
if [ -z "$GITLEAKS_BIN" ] && [ "$(uname -s)-$(uname -m)" = "Linux-x86_64" ] && command -v curl >/dev/null 2>&1; then
  mkdir -p "$TOOLS_DIR"
  archive="$TOOLS_DIR/gitleaks_${GITLEAKS_VERSION}.tar.gz"
  if [ ! -x "$TOOLS_DIR/gitleaks" ]; then
    url="https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
    if curl -fsSL -o "$archive" "$url" \
       && echo "${GITLEAKS_SHA256_LINUX_X64}  $archive" | sha256sum -c --quiet - \
       && tar -xzf "$archive" -C "$TOOLS_DIR" gitleaks; then
      rm -f "$archive"
    else
      rm -f "$archive"
      echo "Download oder Prüfsumme von gitleaks fehlgeschlagen."
    fi
  fi
  [ -x "$TOOLS_DIR/gitleaks" ] && GITLEAKS_BIN="$TOOLS_DIR/gitleaks"
fi
if [ -n "$GITLEAKS_BIN" ]; then
  # Gesamte Git-Historie (committete Stände) und vorgemerkte Änderungen (git add).
  # Lokale, per .gitignore ausgeschlossene .env-Dateien werden bewusst nicht gescannt.
  "$GITLEAKS_BIN" detect --source . --redact --no-banner || fail "Secret-Scan (Git-Historie)"
  "$GITLEAKS_BIN" protect --staged --source . --redact --no-banner || fail "Secret-Scan (vorgemerkte Änderungen)"
else
  skip "Secret-Scan (gitleaks nicht verfügbar)"
fi

# --- Ergebnis ---------------------------------------------------------------
section "Ergebnis"
if [ "${#skipped[@]}" -gt 0 ]; then
  printf 'Übersprungen (%d):\n' "${#skipped[@]}"; printf '  - %s\n' "${skipped[@]}"
fi
if [ "${#failures[@]}" -gt 0 ]; then
  printf 'Fehlgeschlagen (%d):\n' "${#failures[@]}"; printf '  - %s\n' "${failures[@]}"
  exit 1
fi
echo "QA bestanden."
