#!/usr/bin/env bash
# Prueft _spawn_restart_helper aus docker/updater/update-images.sh: Der Neustart
# des Updaters fasst KEINEN anderen Dienst an.
#
# Anlass (2026-12-10): Nach einem Update mit neuem Updater-Image war der
# Instanzschluessel neu erzeugt, die gebundene Lizenz galt nicht mehr. Der
# Restart-Helper rief `docker compose up -d --force-recreate updater` — ohne
# --no-deps. Compose nimmt dann die Abhaengigkeiten mit (updater haengt an
# backend) und erzeugt jede neu, deren Konfiguration abweicht. Interpoliert
# wurde aber nur mit der Umgebung des Updaters, ohne die .env des Hosts: kein
# MFA_ENCRYPTION_KEY, kein INSTANCE_MODE. Das Backend lief danach mit einem aus
# JWT_SECRET abgeleiteten Schluessel, konnte den gespeicherten Instanzschluessel
# nicht lesen und legte einen neuen an.
#
# Die Funktion wird aus dem Original herausgeschnitten (kein Nachbau), `docker`
# ist eine Attrappe, die ihre Argumente mitschreibt.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
UPDATER_DIR="$(cd "$HERE/.." && pwd)"
FAILED=0

ok()   { echo "ok   — $1"; }
fail() { echo "FAIL — $1"; FAILED=1; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

FUNK="$TMP/funktion.sh"
awk '/^_spawn_restart_helper\(\) \{/,/^\}/' "$UPDATER_DIR/update-images.sh" > "$FUNK"
if ! grep -q '^_spawn_restart_helper() {' "$FUNK"; then
    fail "_spawn_restart_helper nicht in update-images.sh gefunden"
    exit 1
fi

docker() { printf '%s\n' "$*" >> "$TMP/docker.args"; }
log() { :; }
COMPOSE_PROJECT=convoyplan
STACK_FILE_PATH=/opt/convoyplan/docker-compose.yml
# shellcheck source=/dev/null
. "$FUNK"

( cd "$TMP" && _spawn_restart_helper )
AUFRUF="$(cat "$TMP/docker.args" 2>/dev/null)"

case "$AUFRUF" in
    *"up -d"*"updater"*) ok "Helper ruft docker compose up fuer den Updater" ;;
    *) fail "kein 'up -d … updater' im Aufruf: $AUFRUF" ;;
esac

# Die compose-Zeile im sh -c des Helpers
ZEILE="$(printf '%s\n' "$AUFRUF" | grep -o 'docker compose [^"]*updater' | head -1)"
case "$ZEILE" in
    *"--no-deps"*) ok "--no-deps: backend & Co. bleiben unangetastet" ;;
    *) fail "ohne --no-deps erzeugt Compose das Backend ohne .env neu: $ZEILE" ;;
esac
case "$ZEILE" in
    *"--force-recreate"*) ok "--force-recreate bleibt (neue Konfiguration des Updaters)" ;;
    *) fail "--force-recreate fehlt: $ZEILE" ;;
esac

# Scheitert der Tausch (der Host-Watchdog raeumte 2026-12-21 den neuen Container
# mitten darin ab), versucht der Helper es erneut — sonst gibt es keinen Updater mehr.
# Das sh -c des Helpers laeuft hier wirklich, `docker` scheitert beim ersten Mal.
mkdir -p "$TMP/bin"
printf '#!/bin/sh\necho x >> "%s/versuche"\n[ "$(wc -l < "%s/versuche")" -ge 2 ]\n' "$TMP" "$TMP" > "$TMP/bin/docker"
printf '#!/bin/sh\n:\n' > "$TMP/bin/sleep"
chmod +x "$TMP/bin/docker" "$TMP/bin/sleep"
docker() { local a; for a in "$@"; do :; done; printf '%s' "$a" > "$TMP/helper.sh"; }
( cd "$TMP" && _spawn_restart_helper )
PATH="$TMP/bin:$PATH" sh "$TMP/helper.sh"
VERSUCHE="$(wc -l < "$TMP/versuche" | tr -d ' ')"
if [ "$VERSUCHE" = 2 ]; then ok "gescheiterter Tausch wird wiederholt, nach Erfolg ist Schluss"
else fail "Versuche nach einem Fehlschlag: $VERSUCHE statt 2"; fi

# Zweiter Schutz: Kein Dienst ausser dem Updater wird genannt.
for dienst in backend db frontend caddy graphhopper retention medien dockerproxy; do
    case " $ZEILE " in
        *" $dienst "*) fail "Helper nennt Dienst $dienst" ;;
    esac
done

exit "$FAILED"
