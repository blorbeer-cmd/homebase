#!/usr/bin/env bash
# Veröffentlicht das gebaute Image (Ablauf image.yml). Erwartet REPO, VERSION, COMMIT, GH_TOKEN.
#   1. Feste Version :main-JJJJMMTT-<commit> (Datum des Commits) nur beim ersten Mal hochladen.
#      Gibt es sie schon (wiederholter Lauf), bleibt sie unverändert und wird für :main verwendet;
#      ein Neubau hätte einen anderen Digest.
#   2. Kanal :main nur verschieben, wenn der bisher veröffentlichte Commit ein echter Vorgänger
#      ist. Ein später wiederholter Lauf für einen älteren Commit setzt :main so nie zurück; der
#      Server würde sonst auf alten Code wechseln (ADR 0006 im Home-Lab-Repo). Bei demselben
#      Commit bleibt :main ebenfalls stehen, sonst würde der Server dieselbe Version neu ausrollen.
#      Trägt :main keine Revision, bricht der Lauf ab, statt den Kanal blind zu überschreiben.
#      Einzige Ausnahme: das letzte Image aus dem alten Repo vor dem Umzug am 05.12.2026 (Commit
#      ALT_REVISION, im neuen Repo unbekannt). Es wird ersetzt, wenn es vor dem neuen Commit gebaut
#      wurde. Jeder andere unbekannte Revisionswert lässt den Kanal stehen.
# DOCKER und CURL können für Tests ersetzt werden.
set -euo pipefail
DOCKER="${DOCKER:-docker}"
CURL="${CURL:-curl}"
LABEL='{{index .Config.Labels "org.opencontainers.image.revision"}}'
ALT_REVISION="${ALT_REVISION:-72b4ab7}"  # Kurzform; verlangt wird zusätzlich eine volle 40-stellige Kennung

printf '%s' "$GH_TOKEN" | "$DOCKER" login ghcr.io -u "${GITHUB_ACTOR:-github-actions}" --password-stdin
trap '"$DOCKER" logout ghcr.io >/dev/null 2>&1 || true' EXIT

# Gibt es den Tag? 0 = ja, 1 = sicher nicht, 2 = nicht feststellbar. Gefragt wird nur die Registry
# nach dem Manifest des Tags selbst (HEAD /v2/<name>/manifests/<tag>): 200 = vorhanden, 404 = fehlt,
# alles andere bricht ab. `docker manifest inspect` taugt dafür nicht: Es löst auch die verlinkten
# Manifeste einer Manifestliste auf und meldet „manifest unknown“, wenn nur eines davon fehlt.
tag_da() {
  local ref="$1" host name tag token code
  host="${ref%%/*}"; name="${ref#*/}"; tag="${name##*:}"; name="${name%:*}"
  if ! token="$("$CURL" -fsS -u "${GITHUB_ACTOR:-github-actions}:${GH_TOKEN}" \
      "https://${host}/token?scope=repository:${name}:pull" | sed -n 's/.*"token" *: *"\([^"]*\)".*/\1/p')" \
      || [ -z "$token" ]; then
    printf 'Anmeldung an %s für %s nicht möglich.\n' "$host" "$ref" >&2
    return 2
  fi
  code="$("$CURL" -sS -o /dev/null -w '%{http_code}' -I \
    -H "Authorization: Bearer ${token}" \
    -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json' \
    "https://${host}/v2/${name}/manifests/${tag}")" || code="keine Antwort"
  case "$code" in
    200) return 0 ;;
    404) return 1 ;;
    *) printf '%s nicht lesbar (HTTP %s).\n' "$ref" "$code" >&2; return 2 ;;
  esac
}
# Liegt der Bauzeitpunkt $1 (Feld Created eines Images) vor dem Commit $2? Nur bei lesbaren
# Zeitangaben 0, sonst 1.
vor_commit_gebaut() {
  local sek commit_sek
  [ -n "$1" ] || return 1
  sek="$(date -d "$1" +%s 2>/dev/null)" || return 1
  commit_sek="$(git show -s --format=%ct "$2" 2>/dev/null)" || return 1
  [ -n "$sek" ] && [ -n "$commit_sek" ] && [ "$sek" -lt "$commit_sek" ]
}
holen() { # vorhandenes Image laden; jeder Fehler bricht ab
  "$DOCKER" pull --quiet "$1" >/dev/null 2>&1 && return 0
  printf '%s ist vorhanden, lässt sich aber nicht laden. Abbruch.\n' "$1" >&2
  exit 1
}

# 1. Feste Version
tag_da "${REPO}:${VERSION}" && status=0 || status=$?
if [ "$status" -eq 0 ]; then
  holen "${REPO}:${VERSION}"
  vorhanden="$("$DOCKER" image inspect --format "$LABEL" "${REPO}:${VERSION}")"
  if [ "$vorhanden" != "$COMMIT" ]; then
    printf '%s gehört zu Commit „%s“, nicht zu %s. Abbruch.\n' "${REPO}:${VERSION}" "$vorhanden" "$COMMIT" >&2
    exit 1
  fi
  echo "${REPO}:${VERSION} ist schon veröffentlicht und bleibt unverändert."
  version="vorhanden, unverändert"
elif [ "$status" -eq 1 ]; then
  "$DOCKER" push "${REPO}:${VERSION}"
  version="hochgeladen"
else
  exit 1
fi

# 2. Kanal :main: bisher veröffentlichten Commit aus dem Label lesen.
veroeffentlicht=""
main_erstellt=""
tag_da "${REPO}:main" && status=0 || status=$?
if [ "$status" -eq 0 ]; then
  holen "${REPO}:main"
  veroeffentlicht="$("$DOCKER" image inspect --format "$LABEL" "${REPO}:main")"
  if [ -z "$veroeffentlicht" ] || [ "$veroeffentlicht" = "<no value>" ]; then
    echo "Kanal :main ist vorhanden, trägt aber keine Revision. :main bleibt unverändert; bitte von Hand prüfen." >&2
    exit 1
  fi
  # Bauzeitpunkt vor dem Umtaggen merken (danach zeigt das lokale :main auf das neue Image).
  main_erstellt="$("$DOCKER" image inspect --format '{{.Created}}' "${REPO}:main" 2>/dev/null)" || main_erstellt=""
elif [ "$status" -eq 1 ]; then
  echo "Noch kein :main veröffentlicht."
else
  exit 1
fi
# :main zeigt immer auf das Image der festen Version (neu gebaut oder schon veröffentlicht).
"$DOCKER" tag "${REPO}:${VERSION}" "${REPO}:main"

kanal="nicht verschoben"
if [ -z "$veroeffentlicht" ]; then
  "$DOCKER" push "${REPO}:main"; kanal="gesetzt"
elif [ "$veroeffentlicht" = "$COMMIT" ]; then
  echo "::notice:::main zeigt schon auf ${COMMIT:0:7}. :main bleibt unverändert."
  kanal="unverändert (derselbe Commit)"
elif git merge-base --is-ancestor "$veroeffentlicht" "$COMMIT" 2>/dev/null; then
  "$DOCKER" push "${REPO}:main"; kanal="verschoben"
elif [[ "$veroeffentlicht" =~ ^[0-9a-f]{40}$ ]] && [ "${veroeffentlicht:0:${#ALT_REVISION}}" = "$ALT_REVISION" ] \
    && ! git cat-file -e "${veroeffentlicht}^{commit}" 2>/dev/null && vor_commit_gebaut "$main_erstellt" "$COMMIT"; then
  echo "::notice:::main zeigte auf ${veroeffentlicht:0:7} aus dem alten Repo, gebaut vor ${COMMIT:0:7}. :main wird verschoben."
  "$DOCKER" push "${REPO}:main"; kanal="verschoben (vorher letztes Image aus dem alten Repo)"
else
  echo "::notice:::main zeigt schon auf ${veroeffentlicht:0:7}, der nicht älter als ${COMMIT:0:7} ist. :main bleibt unverändert."
fi

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "### Image veröffentlicht"
    echo ""
    echo "- Version \`${REPO}:${VERSION}\`: ${version}"
    echo "- Kanal \`${REPO}:main\`: ${kanal}"
    echo "- Commit: \`${COMMIT}\`"
  } >> "$GITHUB_STEP_SUMMARY"
fi
