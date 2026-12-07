#!/usr/bin/env bash
# docker/updater/tests/test_sicherung.sh
#
# Prueft docker/updater/sicherung.sh: Spiegel des Backup-Stands fuer das Portal,
# Trigger "Backup jetzt", Deploy zurueckstellen waehrend eines Laufs.
#   Teil 1 — Funktionen ohne Docker: die echte Datei wird gesourct.
#   Teil 2 — Verdrahtung in beiden Updatern und im Dockerfile, am Quelltext.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
UPDATER_DIR="$(cd "$HERE/.." && pwd)"
FAILED=0
ok()    { echo "ok   — $1"; }
bad()   { echo "FAIL — $1"; FAILED=1; }
check() { if [ "$1" = 0 ]; then ok "$2"; else bad "$2"; fi; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
LOGF="$TMP/log.txt"

# Subshell je Fall; Pfade ueber Variablen umgelenkt.
lauf() {
    (
        export SICHERUNG_STATUS_DIR="$TMP/status" SICHERUNG_HOLD_MAX="${HOLD_MAX:-7200}"
        mkdir -p "$SICHERUNG_STATUS_DIR"
        log() { echo "$*" >> "$LOGF"; }
        # shellcheck source=/dev/null
        source "$UPDATER_DIR/sicherung.sh"
        "$@"
    )
}

echo "── Fall 1: nicht eingebunden ───────────────────────────────────────────"
rm -rf "$TMP/status"; : > "$LOGF"
CONVOYPLAN_DIR="" BACKUP_DIR="" lauf sicherung_spiegeln
J="$TMP/status/sicherung.json"
grep -q '"eingebunden": false' "$J"; check $? "eingebunden false"
grep -q '"grund": "' "$J"; check $? "Grund genannt"
grep -q '"index": null' "$J"; check $? "index null"
grep -q '"gespiegelt_at": "20' "$J"; check $? "Zeitstempel"
INST="$TMP/inst"; BK="$TMP/bk"; mkdir -p "$INST/scripts" "$BK"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
grep -q '"eingebunden": false' "$J"; check $? "ohne backup.sh nicht eingebunden"

CONVOYPLAN_DIR="./inst" BACKUP_DIR="./bk" lauf sicherung_spiegeln
grep -q '"eingebunden": false' "$J" && grep -q 'absolute Pfade' "$J"; check $? "relative Pfade: nicht eingebunden mit Grund"
(set -e; source "$UPDATER_DIR/sicherung.sh"; r="$(_sich_roh "$TMP/gibtsnicht")"; [ "$r" = null ] && : > "$TMP/roh_ok"); [ -e "$TMP/roh_ok" ]; check $? "_sich_roh auf fehlender Datei unter set -e: null, kein Abbruch"
echo "── Fall 2: eingebunden, Index durchgereicht ────────────────────────────"
cat > "$INST/scripts/backup.sh" <<'B'
#!/bin/bash
echo "ausloeser=${BACKUP_AUSLOESER:-} dir=${BACKUP_DIR:-}" > "$BACKUP_DIR/aufruf.txt"
B
echo '{"sicherungen": [{"ordner": "20261207-023000"}]}' > "$BK/sicherungen.json"
echo '{"ergebnis": "ok"}' > "$BK/letzter-lauf.json"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
grep -q '"eingebunden": true' "$J"; check $? "eingebunden true"
grep -q '"grund": null' "$J"; check $? "grund null"
grep -q '20261207-023000' "$J"; check $? "Index enthalten"
grep -q '"letzter_lauf": {"ergebnis": "ok"}' "$J"; check $? "letzter Lauf enthalten"
grep -q '"laeuft": null' "$J"; check $? "laeuft null ohne .laeuft"
python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$J"; check $? "gueltiges JSON"
ls "$TMP/status" | grep -q 'tmp'; [ $? -ne 0 ]; check $? "keine tmp-Reste"
echo '{"beginn": "2026-12-07T02:30:00Z", "pid": 1}' > "$BK/.laeuft"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
grep -q '"laeuft": {"beginn"' "$J"; check $? "laeuft durchgereicht"
rm -f "$BK/.laeuft"

echo "── Fall 3: Trigger ─────────────────────────────────────────────────────"
: > "$TMP/status/backup-trigger"; : > "$LOGF"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_trigger_pruefen
[ ! -e "$TMP/status/backup-trigger" ]; check $? "Trigger entfernt"
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$BK/aufruf.txt" ] && break; sleep 0.3; done
grep -q "ausloeser=portal dir=$BK" "$BK/aufruf.txt"; check $? "backup.sh mit BACKUP_AUSLOESER=portal aufgerufen"
[ -f "$TMP/status/backup.log" ]; check $? "backup.log angelegt"
grep -q '"eingebunden": true' "$J"; check $? "sofort gespiegelt"
: > "$TMP/status/backup-trigger"; : > "$LOGF"
CONVOYPLAN_DIR="" BACKUP_DIR="" lauf sicherung_trigger_pruefen
[ ! -e "$TMP/status/backup-trigger" ]; check $? "nicht eingebunden: Trigger trotzdem entfernt"
[ -s "$LOGF" ]; check $? "Fehlerzeile im Log"
lauf sicherung_trigger_pruefen; check $? "ohne Trigger: nichts, Exit 0"

echo "── Fall 4: Deploy zurueckstellen ───────────────────────────────────────"
rm -f "$BK/.laeuft"; : > "$LOGF"
BACKUP_DIR="$BK" lauf sicherung_haelt_deploy; [ $? -eq 1 ]; check $? "ohne .laeuft: nicht halten"
echo '{}' > "$BK/.laeuft"
BACKUP_DIR="$BK" lauf sicherung_haelt_deploy; check $? "frisches .laeuft: halten"
grep -q "Backup läuft — Update zurückgestellt" "$LOGF"; check $? "Log-Zeile"
touch -d '3 hours ago' "$BK/.laeuft"
BACKUP_DIR="$BK" lauf sicherung_haelt_deploy; [ $? -eq 1 ]; check $? "aelter als 2 h: nicht halten"
HOLD_MAX=60 BACKUP_DIR="$BK" lauf sicherung_haelt_deploy; [ $? -eq 1 ]; check $? "BACKUP_HOLD_MAX respektiert"
BACKUP_DIR="" lauf sicherung_haelt_deploy; [ $? -eq 1 ]; check $? "ohne BACKUP_DIR: nicht halten"

echo "── Fall 5: Verdrahtung ─────────────────────────────────────────────────"
for f in update.sh update-images.sh; do
    grep -q '^source /sicherung.sh' "$UPDATER_DIR/$f"; check $? "$f sourct /sicherung.sh"
    grep -q 'sicherung_haelt_deploy' "$UPDATER_DIR/$f"; check $? "$f ruft sicherung_haelt_deploy"
    grep -q 'sicherung_runde' "$UPDATER_DIR/$f"; check $? "$f ruft sicherung_runde in der Trigger-Schleife"
done
grep -q 'SICHERUNG_ZIEL:-sicherung_leer' "$UPDATER_DIR/../../docker-compose.yml"; check $? "Compose nutzt SICHERUNG_ZIEL"
grep -q 'COPY sicherung.sh /sicherung.sh' "$UPDATER_DIR/Dockerfile"; check $? "Dockerfile kopiert sicherung.sh"
grep -q 'chmod +x.*/sicherung.sh' "$UPDATER_DIR/Dockerfile"; check $? "Dockerfile chmod"
for t in test_update_lock_precedence.sh test_image_signatures.sh test_graphhopper_import_deploy.sh; do
    grep -q 'sicherung.sh:/sicherung.sh:ro' "$HERE/$t"; check $? "$t mountet sicherung.sh"
done

echo
[ "$FAILED" = 0 ] && echo "ALLE TESTS GRUEN" || echo "TESTS FEHLGESCHLAGEN"
exit "$FAILED"
