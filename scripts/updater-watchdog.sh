#!/usr/bin/env bash
# Self-healing watchdog for the ConvoyPlan updater service.
#
# Installed by scripts/install.sh as a systemd timer (every ~2 min). Recovers
# the stack from:
#   - Orphan <hex>_<project>-updater-1 containers stuck in "Created" state
#     (left behind when an old broken updater self-restart raced)
#   - Main updater container missing, exited, or dead
#
# Safe to re-run; no-op when the updater is healthy.
# Argument 1: absolute path to the install directory (containing docker-compose.yml + .env)
set -euo pipefail

STACK_DIR="${1:-}"
[ -z "${STACK_DIR}" ] && { echo "FEHLER: STACK_DIR-Argument fehlt" >&2; exit 2; }
[ ! -f "${STACK_DIR}/docker-compose.yml" ] && { echo "FEHLER: keine docker-compose.yml in ${STACK_DIR}" >&2; exit 2; }

# Read COMPOSE_PROJECT_NAME from .env, fall back to the dir name (docker compose default)
PROJECT=""
if [ -f "${STACK_DIR}/.env" ]; then
    PROJECT=$(grep -m1 '^COMPOSE_PROJECT_NAME=' "${STACK_DIR}/.env" | cut -d= -f2-)
fi
PROJECT="${PROJECT:-$(basename "${STACK_DIR}")}"

# Clean up orphan hex-prefixed updater containers (Created or Exited).
# Pattern: <12-hex>_<project>-updater-1 (Docker's rename-during-recreate format)
#
# Only once they are older than ORPHAN_MIN_AGE: every regular recreate goes through
# exactly this state. Compose creates the new container under the hex name and leaves
# it in "Created" until the old one has stopped (bash as PID 1: the full 10 s).
# Removing it then makes Compose fail after the old updater is already gone — no
# updater left at all (2026-12-21).
ORPHAN_MIN_AGE=300
recreating=0
for status in created exited; do
    orphans=$(docker ps -a \
        --filter "name=^[0-9a-f]{12}_${PROJECT}-updater-1$" \
        --filter "status=${status}" \
        --format "{{.Names}}" 2>/dev/null || true)
    for c in ${orphans}; do
        created=$(docker inspect "${c}" --format '{{.Created}}' 2>/dev/null) || continue
        created=$(date -d "${created}" +%s 2>/dev/null) || continue
        if [ $(( $(date +%s) - created )) -lt "${ORPHAN_MIN_AGE}" ]; then
            recreating=1
            continue
        fi
        echo "Watchdog: räume Orphan-Container ${c} auf (${status})"
        docker rm "${c}" >/dev/null 2>&1 || true
    done
done
if [ "${recreating}" = 1 ]; then
    echo "Watchdog: Updater wird gerade ausgetauscht — keine Aktion"
    exit 0
fi

# Ensure the main updater container exists and is running.
# For a missing container `docker inspect --format` prints an empty line AND fails;
# `|| echo missing` inside the substitution yielded "\nmissing", which matched nothing.
state=$(docker inspect "${PROJECT}-updater-1" --format '{{.State.Status}}' 2>/dev/null) || state="missing"
case "${state}" in
    running)
        exit 0
        ;;
    missing|created|exited|dead)
        echo "Watchdog: Updater-Container Status=${state} — starte neu"
        docker compose --project-directory "${STACK_DIR}" up -d --no-deps updater
        ;;
    *)
        echo "Watchdog: unbekannter Status=${state} — keine Aktion"
        exit 0
        ;;
esac
