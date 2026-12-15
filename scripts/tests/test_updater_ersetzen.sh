#!/usr/bin/env bash
# Prueft scripts/updater-ersetzen.sh ohne Docker.
#
# Teil 1 laedt das Skript als Bibliothek und prueft die Bausteine.
# Teil 2 faehrt ganze Laeufe gegen eine docker-Attrappe. Die Zusagen:
#   - geprueft wird die Signatur des gezogenen Digests, mit cosign im ALTEN Updater,
#     bevor irgendetwas angehalten wird; scheitert sie, bleibt alles, wie es war;
#   - compose bekommt Projekt, Stack-Datei und .env der Installation, dazu
#     --no-deps --force-recreate --pull never und nur den Dienst updater;
#   - wird dabei ein anderer Container neu erstellt, endet das Skript mit Fehler;
#   - ein beschaeftigter Updater wird nicht angehalten;
#   - --update stoesst das regulaere Update erst nach allen Pruefungen an.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SKRIPT="$(cd "$HERE/.." && pwd)/updater-ersetzen.sh"
FAILED=0

check() {
    if [ "$2" = "$3" ]; then
        echo "ok   — $1"
    else
        echo "FAIL — $1"
        echo "       erwartet: $(printf '%q' "$3")"
        echo "       bekam:    $(printf '%q' "$2")"
        FAILED=1
    fi
}
enthaelt() { if grep -qF -- "$2" "$1"; then echo ja; else echo nein; fi; }
ja() { if "$@"; then echo ja; else echo nein; fi; }

TMP="$(mktemp -d)"
trap '[ -n "${BEHALTEN:-}" ] || rm -rf "$TMP"' EXIT

# ── Teil 1: Bausteine ───────────────────────────────────────────────────────
(
    set +e
    CONVOYPLAN_UPDATER_ERSETZEN_LIB=1 . "$SKRIPT"
    set +e +u

    _optionen_lesen --dir /srv/cp/ --yes --update --wait 30
    check "Optionen: --dir ohne Schraegstrich" "$OPT_DIR" /srv/cp
    check "Optionen: --yes" "$OPT_YES" 1
    check "Optionen: --update" "$OPT_UPDATE" 1
    check "Optionen: --wait" "$OPT_WARTEN" 30
    check "Optionen: --wait ohne Zahl" "$(_optionen_lesen --wait bald 2>/dev/null; echo $?)" 2
    check "Optionen: unbekannt" "$(_optionen_lesen --force 2>/dev/null; echo $?)" 2

    check "Repo: Tag" "$(_repo ghcr.io/retttechsolutions/convoyplan/updater:latest)" ghcr.io/retttechsolutions/convoyplan/updater
    check "Repo: Port im Registry-Teil" "$(_repo registry.local:5000/cp/updater:beta)" registry.local:5000/cp/updater
    check "Repo: Digest" "$(_repo ghcr.io/x/updater@sha256:$(printf 'a%.0s' {1..64}))" ghcr.io/x/updater

    D1="sha256:$(printf '1%.0s' {1..64})"; D2="sha256:$(printf '2%.0s' {1..64})"
    check "Digest: passendes Repository" \
        "$(_digest_fuer ghcr.io/x/updater "[\"other.io/y@$D1\",\"ghcr.io/x/updater@$D2\"]")" "$D2"
    check "Digest: keins" "$(_digest_fuer ghcr.io/x/updater '[]')" ""

    check "Image: Tag" "$(ja _image_gueltig ghcr.io/retttechsolutions/convoyplan/updater:nightly)" ja
    check "Image: Registry mit Port" "$(ja _image_gueltig localhost:5000/cp/updater:neu)" ja
    check "Image: Leerzeichen" "$(ja _image_gueltig 'ghcr.io/x/updater:latest; rm -rf /')" nein

    printf 'COMPOSE_PROJECT_NAME="cp2"\nUPDATER_IMAGE=a\nUPDATER_IMAGE=b\n' > "$TMP/e"
    check ".env: Anfuehrungszeichen" "$(_env_wert "$TMP/e" COMPOSE_PROJECT_NAME)" cp2
    check ".env: letzter Wert gilt" "$(_env_wert "$TMP/e" UPDATER_IMAGE)" b

    check "beschaeftigt: compose pull" "$(printf 'bash /update-images.sh\ndocker compose -p cp pull\n' | ja _beschaeftigt)" ja
    check "beschaeftigt: Regionswechsel" "$(printf 'bash /switch-region.sh\n' | ja _beschaeftigt)" ja
    check "beschaeftigt: Backup" "$(printf 'bash /x/scripts/backup.sh\n' | ja _beschaeftigt)" ja
    check "frei: schlafende Schleife" "$(printf 'bash /update-images.sh\nsleep 10\n' | ja _beschaeftigt)" nein
    exit "$FAILED"
) || FAILED=1

# ── Teil 2: ganze Laeufe gegen eine docker-Attrappe ─────────────────────────
NEU_ID="sha256:neu"
DIGEST="sha256:$(printf 'd%.0s' {1..64})"
REPO=ghcr.io/retttechsolutions/convoyplan/updater

attrappe() {   # Zustand in $S; jeder Aufruf landet in $S/aufrufe
    mkdir -p "$TMP/bin"
    cat > "$TMP/bin/docker" <<'EOF'
#!/usr/bin/env bash
# Der Zustand steht in einer Datei: compose ruft das Skript mit `env -i` auf.
S="$(cat "$(dirname "$0")/../aktuell")"
. "$S/konst"
printf '%s\n' "$*" >> "$S/aufrufe"
case "$1" in
  info) exit 0 ;;
  compose)
    [ "$2" = version ] && exit 0
    printf 'STACK_FILE_PATH=%s ZUFALL=%s\n' "${STACK_FILE_PATH:-}" "${ZUFALL:-}" >> "$S/compose-env"
    [ -f "$S/compose-scheitert" ] && exit 1
    # Updater neu: neue ID, neues Image. Optional auch das Backend (der Fehlerfall).
    sed -i 's/^updater .*/updater upd2/' "$S/bestand"
    echo "upd2 $NEU_ID true" > "$S/updater"
    [ -f "$S/compose-backend-auch" ] && sed -i 's/^backend .*/backend be2/' "$S/bestand"
    exit 0 ;;
  ps)
    if printf '%s' "$*" | grep -q 'service=updater'; then cut -d' ' -f1 "$S/updater"; else cat "$S/bestand"; fi ;;
  inspect)
    fmt="$3"; id="${4:-}"
    case "$fmt" in
      *Config.Env*) printf 'STACK_FILE_PATH=%s\nFOO=bar\n' "$(cat "$S/stack")" ;;
      *State.Running*) cut -d' ' -f3 "$S/updater" ;;
      *.Image*) cut -d' ' -f2 "$S/updater" ;;
    esac ;;
  image)
    case "$4" in
      *RepoDigests*) echo "[\"$REPO@$DIGEST\"]" ;;
      *) echo "$NEU_ID" ;;
    esac ;;
  pull) exit 0 ;;
  exec)
    if [ "$3" = cosign ]; then [ -f "$S/signatur-falsch" ] && exit 1; exit 0; fi
    exit 0 ;;
  top)
    if [ -f "$S/beschaeftigt" ]; then echo ARGS; echo "docker compose -p cp up -d"; else echo ARGS; echo "sleep 10"; fi ;;
  stop) sed -i 's/ true$/ false/' "$S/updater" ;;
  start) sed -i 's/ false$/ true/' "$S/updater" ;;
esac
exit 0
EOF
    chmod +x "$TMP/bin/docker"
}
attrappe

lauf() {   # lauf NAME [Optionen…]; Ergebnis: $S, Exit in $S/exit
    S="$TMP/$1"; shift
    mkdir -p "$S/inst"
    : > "$S/aufrufe"
    printf 'COMPOSE_PROJECT_NAME=cp\nUPDATER_IMAGE=%s:latest\n' "$REPO" > "$S/inst/.env"
    echo "services: {}" > "$S/inst/docker-compose.yml"
    printf 'backend be1\ndb db1\nupdater upd1\n' > "$S/bestand"
    echo "upd1 sha256:alt true" > "$S/updater"
    echo "$S/inst/docker-compose.yml" > "$S/stack"
    printf 'REPO=%s\nNEU_ID=%s\nDIGEST=%s\n' "$REPO" "$NEU_ID" "$DIGEST" > "$S/konst"
    echo "$S" > "$TMP/aktuell"
}
start() {
    ( export PATH="$TMP/bin:$PATH" ZUFALL=aus-der-shell
      bash "$SKRIPT" --dir "$S/inst" --yes --wait 0 "$@" > "$S/ausgabe" 2>&1; echo $? > "$S/exit" )
}

# Gutfall
lauf gut; start --update
check "Gut: Exit 0" "$(cat "$S/exit")" 0
check "Gut: Signatur am Digest, im alten Updater" \
    "$(enthaelt "$S/aufrufe" "exec upd1 cosign verify --certificate-identity-regexp ^https://github.com/RettTechSolutions/ConvoyPlan/ --certificate-oidc-issuer https://token.actions.githubusercontent.com $REPO@$DIGEST")" ja
check "Gut: erst pruefen, dann anhalten" \
    "$(grep -n -e 'cosign verify' -e '^stop' "$S/aufrufe" | cut -d: -f2 | cut -c1-4 | tr '\n' ' ')" "exec stop "
check "Gut: compose nur fuer den Updater, mit .env und ohne Abhaengigkeiten" \
    "$(enthaelt "$S/aufrufe" "compose -p cp -f $S/inst/docker-compose.yml --env-file $S/inst/.env up -d --no-build --no-deps --force-recreate --pull never updater")" ja
check "Gut: Shell-Variablen erreichen compose nicht, STACK_FILE_PATH schon" \
    "$(cat "$S/compose-env")" "STACK_FILE_PATH=$S/inst/docker-compose.yml ZUFALL="
check "Gut: Update erst danach angestossen" "$(tail -n1 "$S/aufrufe")" "exec upd2 touch /update_status/trigger"
check "Gut: meldet Backend und Datenbank unveraendert" "$(enthaelt "$S/ausgabe" "Backend und Datenbank unverändert")" ja

# Ohne --update: nur der Hinweis
lauf ohne_update; start
check "Ohne --update: kein Trigger" "$(enthaelt "$S/aufrufe" "touch /update_status/trigger")" nein
check "Ohne --update: Hinweis aufs Portal" "$(enthaelt "$S/ausgabe" "Jetzt updaten")" ja

# Signatur falsch: nichts angehalten, nichts erzeugt
lauf signatur; touch "$S/signatur-falsch"; start --update
check "Signatur falsch: Exit 1" "$(cat "$S/exit")" 1
check "Signatur falsch: nicht angehalten" "$(enthaelt "$S/aufrufe" "stop")" nein
check "Signatur falsch: kein compose up" "$(enthaelt "$S/aufrufe" "up -d")" nein

# Signaturpruefung bewusst abgeschaltet (air-gapped)
lauf ohne_signatur; echo "UPDATE_VERIFY_SIGNATURES=false" >> "$S/inst/.env"; touch "$S/signatur-falsch"; start
check "Ohne Signaturpruefung: Exit 0" "$(cat "$S/exit")" 0
check "Ohne Signaturpruefung: kein cosign" "$(enthaelt "$S/aufrufe" "cosign")" nein

# compose erzeugt das Backend mit neu: laut scheitern
lauf backend; touch "$S/compose-backend-auch"; start --update
check "Backend neu erstellt: Exit 1" "$(cat "$S/exit")" 1
check "Backend neu erstellt: gemeldet" "$(enthaelt "$S/ausgabe" "Außer dem Updater wurden Container neu erstellt")" ja
check "Backend neu erstellt: kein Update angestossen" "$(enthaelt "$S/aufrufe" "touch /update_status/trigger")" nein

# compose scheitert: alter Updater wieder an
lauf compose_kaputt; touch "$S/compose-scheitert"; start
check "compose scheitert: Exit 1" "$(cat "$S/exit")" 1
check "compose scheitert: alter Updater wieder gestartet" "$(tail -n1 "$S/aufrufe")" "start upd1"

# Beschaeftigt: nicht anhalten
lauf beschaeftigt; touch "$S/beschaeftigt"; start
check "Beschaeftigt: Exit 1" "$(cat "$S/exit")" 1
check "Beschaeftigt: nicht angehalten" "$(enthaelt "$S/aufrufe" "stop")" nein

# Updater gehoert zu einer anderen Installation
lauf fremd; echo "/srv/andere/docker-compose.yml" > "$S/stack"; start
check "Fremde Installation: Exit 1" "$(cat "$S/exit")" 1
check "Fremde Installation: nichts gezogen" "$(enthaelt "$S/aufrufe" "pull")" nein

# Schon das Ziel-Image: nichts tun
lauf schon; echo "upd1 $NEU_ID true" > "$S/updater"; start
check "Schon aktuell: Exit 0" "$(cat "$S/exit")" 0
check "Schon aktuell: nicht angehalten" "$(enthaelt "$S/aufrufe" "stop")" nein

exit "$FAILED"
