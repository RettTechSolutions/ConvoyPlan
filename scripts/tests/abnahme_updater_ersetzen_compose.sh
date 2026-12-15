#!/usr/bin/env bash
# Abnahme von scripts/updater-ersetzen.sh mit echtem Docker Compose — von Hand,
# nicht in der CI (braucht einen Docker-Daemon und eine lokale Registry; deshalb
# heisst die Datei nicht test_*.sh).
#
# Ein Abbild des Stacks: updater haengt an backend, backend an db, und backend
# bekommt MFA_ENCRYPTION_KEY aus der .env — wie in docker-compose.yml. Statt der
# echten Images genuegen alpine-Container; geprueft wird, was Compose mit ihnen tut.
#
#   1. Der Aufruf des alten Restart-Helpers (bis 2026.12.10: ohne --no-deps, nur
#      mit der Umgebung des Updaters, ohne .env) erzeugt das Backend neu, und zwar
#      ohne MFA_ENCRYPTION_KEY. Das ist der Fehler vom 2026-12-10, nachgestellt.
#   2. updater-ersetzen.sh tauscht nur den Updater gegen das neue Image: Backend
#      und Datenbank behalten ihre Container-ID, das Backend sein Geheimnis.
#
# Aufruf: bash scripts/tests/abnahme_updater_ersetzen_compose.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SKRIPT="$(cd "$HERE/.." && pwd)/updater-ersetzen.sh"
P=cpabnahme
PORT="${ABNAHME_REGISTRY_PORT:-5055}"
REG="localhost:${PORT}"
IMG="${REG}/cp/updater:latest"
TMP="$(mktemp -d)"
FAILED=0

check() {
    if [ "$2" = "$3" ]; then echo "ok   — $1"; else
        echo "FAIL — $1"; echo "       erwartet: $3"; echo "       bekam:    $2"; FAILED=1; fi
}

aufraeumen() {
    (cd "$TMP/inst" && docker compose -p "$P" --env-file .env down -t 1 >/dev/null 2>&1) || true
    docker rm -f cpabnahme-registry >/dev/null 2>&1 || true
    rm -rf "$TMP"
}
trap aufraeumen EXIT

id_von() { docker ps -aq --filter "label=com.docker.compose.project=$P" --filter "label=com.docker.compose.service=$1" | head -n1; }
mfa_von() { docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$(id_von backend)" | sed -n 's/^MFA_ENCRYPTION_KEY=//p'; }
stand_von() { docker inspect --format '{{index .Config.Labels "abnahme.stand"}}' "$(id_von updater)"; }

docker run -d --name cpabnahme-registry -p "${PORT}:5000" registry:2 >/dev/null
for _ in $(seq 1 30); do curl -fs "http://${REG}/v2/" >/dev/null 2>&1 && break; sleep 1; done

updater_bauen() {   # updater_bauen STAND
    mkdir -p "$TMP/bau-$1"
    printf 'FROM alpine:3.20\nLABEL abnahme.stand=%s\nCMD ["sleep","infinity"]\n' "$1" > "$TMP/bau-$1/Dockerfile"
    docker build -q -t "$IMG" "$TMP/bau-$1" >/dev/null
    docker push -q "$IMG" >/dev/null
}

mkdir -p "$TMP/inst" "$TMP/helfer"
cat > "$TMP/inst/docker-compose.yml" <<'EOF'
services:
  db:
    image: alpine:3.20
    command: ["sleep", "infinity"]
  backend:
    image: alpine:3.20
    command: ["sleep", "infinity"]
    environment:
      MFA_ENCRYPTION_KEY: ${MFA_ENCRYPTION_KEY:-}
      INSTANCE_MODE: ${INSTANCE_MODE:-selfhost}
    depends_on: [db]
  updater:
    image: ${UPDATER_IMAGE}
    environment:
      STACK_FILE_PATH: ${STACK_FILE_PATH:-}
      UPDATER_IMAGE: ${UPDATER_IMAGE}
    depends_on: [backend]
EOF
cat > "$TMP/inst/.env" <<EOF
COMPOSE_PROJECT_NAME=$P
MFA_ENCRYPTION_KEY=abnahme-geheimnis
INSTANCE_MODE=hosting
UPDATER_IMAGE=$IMG
STACK_FILE_PATH=$TMP/inst/docker-compose.yml
UPDATE_VERIFY_SIGNATURES=false
EOF

updater_bauen alt
(cd "$TMP/inst" && docker compose -p "$P" --env-file .env up -d >/dev/null 2>&1)
check "Start: Backend hat sein Geheimnis" "$(mfa_von)" abnahme-geheimnis
check "Start: alter Updater" "$(stand_von)" alt

# ── 1. Der alte Restart-Helper, nachgestellt ────────────────────────────────
# Er mountete die Stack-Datei nach /compose.yml (keine .env daneben) und gab
# Compose nur die Umgebung des Updaters, in der MFA_ENCRYPTION_KEY nicht steht.
backend_vorher="$(id_von backend)"
cp "$TMP/inst/docker-compose.yml" "$TMP/helfer/compose.yml"
(cd "$TMP/helfer" && env -i PATH="$PATH" HOME="$HOME" UPDATER_IMAGE="$IMG" STACK_FILE_PATH="$TMP/inst/docker-compose.yml" \
    docker compose -p "$P" -f compose.yml up -d --no-build --force-recreate updater >/dev/null 2>&1)
check "Alter Helper: Backend neu erzeugt (der Fehler)" "$([ "$(id_von backend)" != "$backend_vorher" ] && echo ja || echo nein)" ja
check "Alter Helper: Backend ohne Geheimnis" "$(mfa_von)" ""

# Wieder herstellen, wie es ein Betreiber täte.
(cd "$TMP/inst" && docker compose -p "$P" --env-file .env up -d >/dev/null 2>&1)
check "Wiederhergestellt: Geheimnis zurück" "$(mfa_von)" abnahme-geheimnis

# ── 2. updater-ersetzen.sh ──────────────────────────────────────────────────
updater_bauen neu
backend_vorher="$(id_von backend)"; db_vorher="$(id_von db)"
if bash "$SKRIPT" --dir "$TMP/inst" --yes > "$TMP/ausgabe" 2>&1; then rc=0; else rc=$?; fi
check "Ersetzen: Exit 0" "$rc" 0
[ "$rc" = 0 ] || cat "$TMP/ausgabe"
check "Ersetzen: neuer Updater läuft" "$(stand_von)" neu
check "Ersetzen: läuft" "$(docker inspect --format '{{.State.Running}}' "$(id_von updater)")" true
check "Ersetzen: Backend dieselbe Container-ID" "$(id_von backend)" "$backend_vorher"
check "Ersetzen: Datenbank dieselbe Container-ID" "$(id_von db)" "$db_vorher"
check "Ersetzen: Backend behält sein Geheimnis" "$(mfa_von)" abnahme-geheimnis

# Noch einmal: nichts zu tun.
bash "$SKRIPT" --dir "$TMP/inst" --yes > "$TMP/ausgabe2" 2>&1
check "Zweiter Lauf: nichts zu ersetzen" "$(grep -c 'nichts zu ersetzen' "$TMP/ausgabe2")" 1

exit "$FAILED"
