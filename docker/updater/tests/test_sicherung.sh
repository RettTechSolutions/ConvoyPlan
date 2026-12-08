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
grep -q 'SICHERUNG_INSTALLATION' "$J"; check $? "relative Pfade: Grund nennt die Schluessel der .env"
CONVOYPLAN_DIR="" BACKUP_DIR="" lauf sicherung_spiegeln
grep -q 'SICHERUNG_INSTALLATION' "$J" && grep -q 'SICHERUNG_ZIEL' "$J" && grep -q 'Installer erneut' "$J"
check $? "nicht eingebunden: Grund nennt SICHERUNG_INSTALLATION/SICHERUNG_ZIEL und den Installer"
grep -q 'CONVOYPLAN_DIR' "$J"; [ $? -ne 0 ]; check $? "nicht eingebunden: Grund nennt nicht die Updater-internen Namen"
# Veraltetes backup.sh (Installer lief vor dem Release): schreibt weder .laeuft
# noch Index — eingebunden waere eine Anzeige, die nie mehr stimmt.
echo '#!/bin/bash' > "$INST/scripts/backup.sh"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
grep -q '"eingebunden": false' "$J" && grep -q 'veraltet' "$J" && grep -q 'Installer erneut' "$J"
check $? "backup.sh ohne Statusprotokoll: nicht eingebunden, veraltet"
: > "$TMP/status/backup-trigger"; : > "$LOGF"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_trigger_pruefen
grep -q 'nicht möglich' "$LOGF"; check $? "veraltetes backup.sh: Trigger startet nichts"
(set -e; source "$UPDATER_DIR/sicherung.sh"; r="$(_sich_roh "$TMP/gibtsnicht")"; [ "$r" = null ] && : > "$TMP/roh_ok"); [ -e "$TMP/roh_ok" ]; check $? "_sich_roh auf fehlender Datei unter set -e: null, kein Abbruch"
echo "── Fall 2: eingebunden, Index durchgereicht ────────────────────────────"
cat > "$INST/scripts/backup.sh" <<'B'
#!/bin/bash
# kennt das Statusprotokoll: letzter-lauf.json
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
: > "$LOGF"
BACKUP_DIR="$BK" lauf bash -c 'source "'"$UPDATER_DIR"'/sicherung.sh"; log() { echo "$*" >> "'"$LOGF"'"; }; sicherung_haelt_deploy; sicherung_haelt_deploy; sicherung_haelt_deploy'
[ "$(grep -c "Backup läuft" "$LOGF")" = 1 ]; check $? "wartender Trigger: einmal je Lauf gemeldet, nicht je Abfrage"
touch -d '3 hours ago' "$BK/.laeuft"
BACKUP_DIR="$BK" lauf sicherung_haelt_deploy; [ $? -eq 1 ]; check $? "aelter als 2 h: nicht halten"
HOLD_MAX=60 BACKUP_DIR="$BK" lauf sicherung_haelt_deploy; [ $? -eq 1 ]; check $? "BACKUP_HOLD_MAX respektiert"
BACKUP_DIR="" lauf sicherung_haelt_deploy; [ $? -eq 1 ]; check $? "ohne BACKUP_DIR: nicht halten"

echo "── Fall 4b: Upload außer Haus ──────────────────────────────────────────"
# Sicherung eingebunden (backup.sh kennt das Protokoll), offsite.sh fehlt noch.
rm -rf "$INST/offsite" "$INST/scripts/offsite.sh" "$TMP/status/offsite-trigger" "$TMP/status/offsite.log" "$BK/offsite.json" "$BK/.offsite-laeuft"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); o=d['offsite']; assert o['eingerichtet'] is False and o['status'] is None and o['laeuft'] is None; assert 'scripts/offsite.sh fehlt — Installer erneut ausführen' == o['grund']" "$J"
check $? "offsite.sh fehlt: nicht eingerichtet, Grund genannt"
cat > "$INST/scripts/offsite.sh" <<'B'
#!/bin/bash
echo "ausloeser=${OFFSITE_AUSLOESER:-} dir=${BACKUP_DIR:-}" > "$BACKUP_DIR/offsite-aufruf.txt"
B
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['eingerichtet'] is False and o['grund']=='nicht eingerichtet', o" "$J"
check $? "kein offsite.env: nicht eingerichtet"
# Ohne eingebundene Sicherung: deren Grund.
CONVOYPLAN_DIR="" BACKUP_DIR="" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['eingerichtet'] is False and 'SICHERUNG_INSTALLATION' in o['grund'], o" "$J"
check $? "Sicherung nicht eingebunden: deren Grund"
mkdir -p "$INST/offsite"; echo 'OFFSITE_LOESCHEN=server' > "$INST/offsite/offsite.env"
# Modus und Aufbewahrung aus offsite.env, schon vor dem ersten Lauf (Vorgabe 30 Tage)
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['status'] is None and o['modus']=='server' and o['aufbewahrung_tage']==30 and o['verwaist'] is False, o" "$J"
check $? "vor dem ersten Lauf: Modus und Aufbewahrung aus offsite.env"
printf 'OFFSITE_LOESCHEN="anbieter"\nOFFSITE_AUFBEWAHRUNG_TAGE=45\n' > "$INST/offsite/offsite.env"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['modus']=='anbieter' and o['aufbewahrung_tage']==45, o" "$J"
check $? "offsite.env mit Anführungszeichen und eigener Aufbewahrung"
printf 'OFFSITE_LOESCHEN=irgendwas\nOFFSITE_AUFBEWAHRUNG_TAGE=viele\n' > "$INST/offsite/offsite.env"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['modus'] is None and o['aufbewahrung_tage'] is None, o" "$J"
check $? "ungültige Werte in offsite.env: null, Spiegel bleibt gültiges JSON"
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert d['hold_max_s']==7200 and d['offsite']['hold_max_s']==21600, d" "$J"
check $? "Fristen im Spiegel (hold_max_s)"
OFFSITE_HOLD_MAX=3600 CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert d['offsite']['hold_max_s']==3600, d" "$J"
check $? "OFFSITE_HOLD_MAX aus der Umgebung im Spiegel"
echo 'OFFSITE_LOESCHEN=server' > "$INST/offsite/offsite.env"
echo '{"ergebnis": "ok", "ordner_neu": 2}' > "$BK/offsite.json"
echo '{"beginn": "2026-12-07T03:00:00Z", "ausloeser": "timer", "pid": 5}' > "$BK/.offsite-laeuft"
# Ein laufender Upload haelt die Sperre (flock auf .offsite.lock, wie offsite.sh).
# flock gibt den Deskriptor an sein Kind (sleep) weiter: beide beenden, sonst haelt
# das verwaiste sleep die Sperre weiter.
sperre_an()  { : >> "$BK/.offsite.lock"; flock "$BK/.offsite.lock" sleep 60 & SPERRE_PID=$!; sleep 0.3; }
sperre_aus() { pkill -P "$SPERRE_PID" 2>/dev/null; kill "$SPERRE_PID" 2>/dev/null; wait "$SPERRE_PID" 2>/dev/null; }
sperre_an
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['eingerichtet'] is True and o['grund'] is None and o['status']['ordner_neu']==2 and o['laeuft']['pid']==5 and o['verwaist'] is False, o" "$J"
check $? "Status und Lauf durchgereicht, eingerichtet, Sperre gehalten: nicht verwaist"
sperre_aus
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['verwaist'] is True and o['laeuft']['pid']==5, o" "$J"
check $? "Laufmarke ohne gehaltene Sperre: verwaist, Marke bleibt im Spiegel"
[ -f "$BK/.offsite-laeuft" ]; check $? "verwaiste Marke wird nicht gelöscht"
mkdir "$BK/.offsite.lock.d"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['verwaist'] is False, o" "$J"
check $? "Verzeichnissperre (Host ohne flock): nicht verwaist — der Updater sieht den Prozess nicht"
rmdir "$BK/.offsite.lock.d"
echo 'kaputt' > "$BK/offsite.json"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_spiegeln
python3 -c "import json,sys; o=json.load(open(sys.argv[1]))['offsite']; assert o['status'] is None" "$J"
check $? "ungueltiges offsite.json: null, Spiegel bleibt gueltiges JSON"
rm -f "$BK/offsite.json" "$BK/.offsite-laeuft"
grep -q 'rclone.conf' "$UPDATER_DIR/sicherung.sh"; [ $? -ne 0 ]; check $? "Updater nennt/liest rclone.conf nie"
# Trigger
: > "$TMP/status/offsite-trigger"; : > "$LOGF"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_trigger_pruefen
[ ! -e "$TMP/status/offsite-trigger" ]; check $? "offsite-trigger entfernt"
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$BK/offsite-aufruf.txt" ] && break; sleep 0.3; done
grep -q "ausloeser=portal dir=$BK" "$BK/offsite-aufruf.txt"; check $? "offsite.sh mit OFFSITE_AUSLOESER=portal aufgerufen"
[ -f "$TMP/status/offsite.log" ]; check $? "offsite.log angelegt"
# Laeuft schon ein Upload: nichts starten, das Protokoll des laufenden bleibt
rm -f "$BK/offsite-aufruf.txt"
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$TMP/status/offsite.log" ] || [ ! -e "$TMP/status/offsite.log" ] && break; sleep 0.2; done
echo "protokoll des laufenden" > "$TMP/status/offsite.log"
sperre_an
: > "$TMP/status/offsite-trigger"; : > "$LOGF"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_trigger_pruefen
sleep 0.5
grep -q '^protokoll des laufenden$' "$TMP/status/offsite.log"; check $? "läuft schon: offsite.log nicht geleert"
[ ! -e "$BK/offsite-aufruf.txt" ]; check $? "läuft schon: offsite.sh nicht gestartet"
grep -q 'es läuft schon einer' "$LOGF"; check $? "läuft schon: im Updater-Log gemeldet"
[ ! -e "$TMP/status/offsite-trigger" ]; check $? "läuft schon: Trigger entfernt"
sperre_aus
# nicht eingerichtet: Fehlerzeile, nichts gestartet
rm -rf "$INST/offsite" "$BK/offsite-aufruf.txt"
: > "$TMP/status/offsite-trigger"; : > "$LOGF"; rm -f "$TMP/status/offsite.log"
CONVOYPLAN_DIR="$INST" BACKUP_DIR="$BK" lauf sicherung_trigger_pruefen
sleep 0.5
[ ! -e "$TMP/status/offsite-trigger" ]; check $? "nicht eingerichtet: Trigger trotzdem entfernt"
[ -s "$TMP/status/offsite.log" ] && grep -q 'nicht eingerichtet' "$TMP/status/offsite.log"; check $? "nicht eingerichtet: Fehlerzeile in offsite.log"
[ ! -e "$BK/offsite-aufruf.txt" ]; check $? "nicht eingerichtet: offsite.sh nicht gestartet"
# Hold
rm -f "$BK/.offsite-laeuft"; : > "$LOGF"
BACKUP_DIR="$BK" lauf offsite_haelt_deploy; [ $? -eq 1 ]; check $? "ohne .offsite-laeuft: nicht halten"
echo '{}' > "$BK/.offsite-laeuft"
BACKUP_DIR="$BK" lauf offsite_haelt_deploy; [ $? -eq 1 ]; check $? "frisches .offsite-laeuft ohne gehaltene Sperre (Lauf gestorben): nicht halten"
sperre_an
BACKUP_DIR="$BK" lauf offsite_haelt_deploy; check $? "frisches .offsite-laeuft: halten"
grep -q "Upload außer Haus läuft — Update zurückgestellt" "$LOGF"; check $? "Log-Zeile Upload"
: > "$LOGF"
BACKUP_DIR="$BK" lauf bash -c 'source "'"$UPDATER_DIR"'/sicherung.sh"; log() { echo "$*" >> "'"$LOGF"'"; }; offsite_haelt_deploy; offsite_haelt_deploy; offsite_haelt_deploy'
[ "$(grep -c "Upload außer Haus läuft" "$LOGF")" = 1 ]; check $? "Upload-Hold: einmal je Lauf gemeldet"
BACKUP_DIR="$BK" lauf sicherung_haelt_deploy; [ $? -eq 1 ]; check $? "sicherung_haelt_deploy ignoriert den Upload (manueller Trigger wartet nicht)"
touch -d '7 hours ago' "$BK/.offsite-laeuft"
BACKUP_DIR="$BK" lauf offsite_haelt_deploy; [ $? -eq 1 ]; check $? "aelter als 6 h: nicht halten"
touch -d '1 hour ago' "$BK/.offsite-laeuft"
BACKUP_DIR="$BK" lauf offsite_haelt_deploy; check $? "1 h alt: halten"
OFFSITE_HOLD_MAX=60 BACKUP_DIR="$BK" lauf offsite_haelt_deploy; [ $? -eq 1 ]; check $? "OFFSITE_HOLD_MAX respektiert"
BACKUP_DIR="" lauf offsite_haelt_deploy; [ $? -eq 1 ]; check $? "ohne BACKUP_DIR: nicht halten"
sperre_aus
rm -f "$BK/.offsite-laeuft" "$BK/.offsite.lock"

echo "── Fall 5: Verdrahtung ─────────────────────────────────────────────────"
for f in update.sh update-images.sh; do
    grep -q '^source /sicherung.sh' "$UPDATER_DIR/$f"; check $? "$f sourct /sicherung.sh"
    grep -q 'sicherung_haelt_deploy' "$UPDATER_DIR/$f"; check $? "$f ruft sicherung_haelt_deploy"
    grep -q 'sicherung_runde' "$UPDATER_DIR/$f"; check $? "$f ruft sicherung_runde in der Trigger-Schleife"
done
# Ein manueller Trigger darf ein laufendes Backup nicht abschiessen: geprueft wird,
# BEVOR der Trigger konsumiert (rm -f) wird.
python3 - "$UPDATER_DIR" <<'PY'
import sys
from pathlib import Path
d = Path(sys.argv[1])
fehler = []
for name in ("update.sh", "update-images.sh"):
    text = (d / name).read_text()
    rm = text.index('rm -f "${TRIGGER_FILE}"')
    davor = text[text.rindex("while true; do", 0, rm):rm]
    if "sicherung_haelt_deploy" not in davor:
        fehler.append(name)
if fehler:
    print("  Trigger ohne Backup-Pruefung:", ", ".join(fehler))
    sys.exit(1)
PY
check $? "manueller Trigger wartet auf ein laufendes Backup (beide Updater)"
# Der Upload haelt nur AUTOMATISCHE Deploys (Ruling 8): in beiden Updatern, aber
# nicht vor dem Konsumieren des manuellen Triggers.
for f in update.sh update-images.sh; do
    grep -q 'offsite_haelt_deploy' "$UPDATER_DIR/$f"; check $? "$f ruft offsite_haelt_deploy (automatisch)"
done
python3 - "$UPDATER_DIR" <<'PY'
import sys
from pathlib import Path
d = Path(sys.argv[1])
fehler = []
for name in ("update.sh", "update-images.sh"):
    text = (d / name).read_text()
    rm = text.index('rm -f "${TRIGGER_FILE}"')
    davor = text[text.rindex("while true; do", 0, rm):rm]
    if "offsite_haelt_deploy" in davor:
        fehler.append(name)
if fehler:
    print("  manueller Trigger wartet auf den Upload:", ", ".join(fehler))
    sys.exit(1)
PY
check $? "manueller Trigger wartet NICHT auf den Upload (beide Updater)"
python3 - "$UPDATER_DIR/../../docker-compose.yml" <<'PY'
import sys, yaml
env = yaml.safe_load(open(sys.argv[1]))["services"]["updater"]["environment"]
if isinstance(env, list):
    env = dict(e.split("=", 1) for e in env)
sys.exit(0 if "OFFSITE_HOLD_MAX" in env and "21600" in str(env["OFFSITE_HOLD_MAX"]) else 1)
PY
check $? "Updater-environment enthaelt OFFSITE_HOLD_MAX (Restart-Helper)"
grep -q 'SICHERUNG_ZIEL:-sicherung_leer' "$UPDATER_DIR/../../docker-compose.yml"; check $? "Compose nutzt SICHERUNG_ZIEL"
# Der Restart-Helper (_spawn_restart_helper) baut den Updater nur aus dessen
# eigener Umgebung neu: jede ${VAR} aus den Volumes muss dort als Schluessel stehen.
python3 - "$UPDATER_DIR/../../docker-compose.yml" <<'PY'
import re, sys, yaml
dienst = yaml.safe_load(open(sys.argv[1]))["services"]["updater"]
env = dienst.get("environment") or {}
schluessel = set(env) if isinstance(env, dict) else {e.split("=", 1)[0] for e in env}
fehlt = sorted({v for vol in dienst.get("volumes", []) for v in re.findall(r"\$\{([A-Z0-9_]+)", str(vol))} - schluessel)
if fehlt:
    print("  fehlt in environment:", ", ".join(fehlt))
    sys.exit(1)
PY
check $? "jede Volume-Variable des Updaters steht in seinem environment (Restart-Helper)"
grep -q 'COPY sicherung.sh /sicherung.sh' "$UPDATER_DIR/Dockerfile"; check $? "Dockerfile kopiert sicherung.sh"
grep -q 'chmod +x.*/sicherung.sh' "$UPDATER_DIR/Dockerfile"; check $? "Dockerfile chmod"
for t in test_update_lock_precedence.sh test_image_signatures.sh test_graphhopper_import_deploy.sh; do
    grep -q 'sicherung.sh:/sicherung.sh:ro' "$HERE/$t"; check $? "$t mountet sicherung.sh"
done

echo
[ "$FAILED" = 0 ] && echo "ALLE TESTS GRUEN" || echo "TESTS FEHLGESCHLAGEN"
exit "$FAILED"
