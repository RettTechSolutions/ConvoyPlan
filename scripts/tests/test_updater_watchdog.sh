#!/usr/bin/env bash
# Prueft scripts/updater-watchdog.sh gegen eine docker-Attrappe.
#
# Anlass (2026-12-21): Der Updater fehlte, der Watchdog meldete alle zwei Minuten
# "unbekannter Status=<Zeilenumbruch>missing — keine Aktion" und startete ihn nie.
# `docker inspect --format` gibt bei fehlendem Container eine Leerzeile aus UND
# scheitert. Verschwinden liess ihn womoeglich der Watchdog selbst: Beim Tausch legt
# Compose den neuen Container als <hex>_<projekt>-updater-1 in "Created" an, bis der
# alte gestoppt ist (bash als PID 1: volle 10 s), und der Watchdog raeumte ihn ab.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SKRIPT="$HERE/../updater-watchdog.sh"
FAILED=0
check() { if [ "$2" = "$3" ]; then echo "ok   — $1"; else echo "FAIL — $1: '$2' statt '$3'"; FAILED=1; fi; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin" "$TMP/stack"
touch "$TMP/stack/docker-compose.yml"
echo "COMPOSE_PROJECT_NAME=cp" > "$TMP/stack/.env"
ORPHAN=0123456789ab_cp-updater-1

# STATUS: Zustand des Updaters (leer = fehlt), ORPHAN_STATUS/ORPHAN_ALTER: Rest daneben
cat > "$TMP/bin/docker" <<'D'
#!/usr/bin/env bash
echo "$*" >> "$PROTO"
case "$1" in
  ps) if [ -n "${ORPHAN_STATUS:-}" ]; then case "$*" in *"status=${ORPHAN_STATUS}"*) echo "$ORPHAN" ;; esac; fi ;;
  inspect)
    case "$*" in
      *"$ORPHAN"*) date -u -d "-${ORPHAN_ALTER} seconds" +%Y-%m-%dT%H:%M:%S.123456789Z ;;
      *) if [ -n "${STATUS:-}" ]; then echo "$STATUS"; else echo; echo "Error: No such object" >&2; exit 1; fi ;;
    esac ;;
esac
D
chmod +x "$TMP/bin/docker"
export ORPHAN PROTO="$TMP/proto"

lauf() { : > "$PROTO"; env "$@" PATH="$TMP/bin:$PATH" bash "$SKRIPT" "$TMP/stack" > "$TMP/aus" 2>&1; }
starts() { grep -c '^compose .*up -d.* updater$' "$PROTO"; }
rms() { grep -c '^rm ' "$PROTO"; }

lauf STATUS=
check "Updater fehlt: wird gestartet" "$(starts)" 1
check "Updater fehlt: ohne --no-deps kaeme das Backend mit" "$(grep -c -- '--no-deps' "$PROTO")" 1
lauf STATUS=exited;     check "Updater beendet: wird gestartet" "$(starts)" 1
lauf STATUS=running;    check "Updater laeuft: nichts zu tun" "$(starts)" 0
lauf STATUS=restarting; check "Updater startet neu: keine Aktion" "$(starts)" 0

lauf STATUS=running ORPHAN_STATUS=created ORPHAN_ALTER=5
check "Laufender Tausch: neuer Container bleibt" "$(rms)" 0
lauf STATUS= ORPHAN_STATUS=created ORPHAN_ALTER=5
check "Laufender Tausch, alter schon weg: nichts entfernt" "$(rms)" 0
check "Laufender Tausch, alter schon weg: kein zweiter Start" "$(starts)" 0
lauf STATUS= ORPHAN_STATUS=created ORPHAN_ALTER=3600
check "Alter Rest: wird entfernt" "$(rms)" 1
check "Alter Rest: Updater wird gestartet" "$(starts)" 1
lauf STATUS=running ORPHAN_STATUS=exited ORPHAN_ALTER=3600
check "Alter beendeter Rest: wird entfernt" "$(rms)" 1

exit "$FAILED"
