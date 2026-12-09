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
        [ ! -f "$TMP/hooks.sh" ] || source "$TMP/hooks.sh"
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


echo "── Attrappen: docker und curl ──────────────────────────────────────────"
# docker: fuehrt `run … IMAGE sh -c SKRIPT sh args…` lokal aus. Das geht, weil der
# Updater Pfade unter demselben absoluten Pfad mountet; abweichende Mounts
# (/sd) werden im Skript auf die lokale Quelle umgeschrieben. --mount scheitert wie
# bei Docker, wenn die Quelle fehlt (-v legte sie an).
mkdir -p "$TMP/bin"
cat > "$TMP/bin/docker" <<'D'
#!/bin/bash
echo "$*" >> "$DOCKER_PROTO"
[ "$1" = run ] || exit 0
case "$*" in *"-v /:/host:ro"*) [ -z "${FAKE_DOCKER_FAIL_AUFLOESEN:-}" ] || { echo "docker: error" >&2; exit 125; } ;; esac
shift
maps=()
while [ $# -gt 0 ]; do
    case "$1" in
        --rm|-i) shift ;;
        -v) v="$2"; shift 2
            src="${v%%:*}"; rest="${v#*:}"; dst="${rest%%:*}"
            [ "$src" != /etc/systemd/system ] || src="$FAKE_SYSTEMD_DIR"
            [ "$src" != / ] || src="${FAKE_ROOT:-/}"
            maps+=("$dst=$src") ;;
        --mount) m="$2"; shift 2
            src="${m#*src=}"; src="${src%%,*}"
            dst="${m#*dst=}"; dst="${dst%%,*}"
            # Testwurzel: ein Pfad direkt unter / liegt in FAKE_ROOT
            if [ ! -d "$src" ] && [ -n "${FAKE_ROOT:-}" ] && [ -d "$FAKE_ROOT$src" ]; then maps+=("$dst=$FAKE_ROOT$src"); continue; fi
            [ -d "$src" ] || { echo "bind source path does not exist: $src" >&2; exit 125; } ;;
        *) break ;;
    esac
done
shift   # Image
if [ "$1" = sh ] && [ "$2" = -c ]; then
    skript="$3"; shift 3
    args=()
    for a in "$@"; do
        for m in "${maps[@]}"; do
            dst="${m%%=*}"; src="${m#*=}"
            [ "$dst" = "$src" ] || case "$a" in "$dst"|"$dst"/*) a="$src${a#"$dst"}"; break ;; esac
        done
        args+=("$a")
    done
    set -- "${args[@]}"
    for m in "${maps[@]}"; do
        dst="${m%%=*}"; src="${m#*=}"
        [ "$dst" = "$src" ] || skript="${skript//$dst/$src}"
    done
    exec sh -c "$skript" "$@"
fi
exec "$@"
D
cat > "$TMP/bin/curl" <<'C'
#!/bin/bash
url=""; out=""
while [ $# -gt 0 ]; do
    case "$1" in
        -o) out="$2"; shift 2 ;;
        https://*) url="$1"; shift ;;
        *) shift ;;
    esac
done
echo "$url" >> "$DOCKER_PROTO"
f="$RELEASE_DIR/$(basename "$url")"
[ -f "$f" ] || exit 22
cp "$f" "$out"
C
chmod +x "$TMP/bin/docker" "$TMP/bin/curl"
export PATH="$TMP/bin:$PATH" DOCKER_PROTO="$TMP/docker.proto" FAKE_SYSTEMD_DIR="$TMP/sd" RELEASE_DIR="$TMP/release"
: > "$DOCKER_PROTO"; mkdir -p "$FAKE_SYSTEMD_DIR" "$RELEASE_DIR"

echo "── Fall 4c: Pfadregel ──────────────────────────────────────────────────"
PI="$TMP/pi"
pfad_ok()  { lauf _sich_pfad_pruefen "$1" "$PI" >"$TMP/pfad.out"; r=$?; [ $r = 0 ] && [ ! -s "$TMP/pfad.out" ]; check $? "Pfadregel gueltig: $1"; }
pfad_bad() { lauf _sich_pfad_pruefen "$1" "$PI" >"$TMP/pfad.out"; r=$?; [ $r = 1 ] && [ -s "$TMP/pfad.out" ]; check $? "Pfadregel ungueltig: $1"; }
for p in /srv/sich /etc2/x "$PI/backups" "$PI/backups/alt" /var/lib/dockerx/v /var/lib/x; do pfad_ok "$p"; done
for p in / relativ /srv/../etc /srv/./x /srv//x /srv/x/ /etc /etc/x /usr/local/b /var/lib/docker /var/lib/docker/v /proc/1 /run/x /boot/x \
         "$PI" "$PI/daten" "$PI/backups2" "$PI/scripts/x" "/srv/a b" '/srv/$x' '/srv/a;b' ''; do pfad_bad "$p"; done
lauf _sich_pfad_pruefen /opt /opt/convoyplan >/dev/null; [ $? = 1 ]; check $? "Pfadregel ungueltig: /opt bei Installation /opt/convoyplan (Elternverzeichnis)"
lauf _sich_pfad_pruefen /opt2 /opt/convoyplan; check $? "Pfadregel gueltig: /opt2 bei Installation /opt/convoyplan"
lauf _sich_pfad_pruefen /srv/b "" ; check $? "ohne Installation: nur die uebrigen Regeln"

# Test-Aufbau fuer Einbinden
E="$TMP/e"; EI="$E/inst"; AUF="$TMP/status/auftraege"
UUID=11111111-2222-3333-4444-555555555555
b64() { printf '%s' "$1" | base64 -w0; }
einbinden_aufbau() {
    rm -rf "$E" "$TMP/status/auftraege" "$TMP/status/einbinden-ermittelt.json" "$TMP/spawn.env" "$TMP/sd"
    mkdir -p "$EI/scripts" "$AUF" "$TMP/sd" "$RELEASE_DIR"
    chmod 700 "$AUF"
    cp "$UPDATER_DIR/../../docker-compose.yml" "$EI/docker-compose.yml"
    printf 'FOO=bar\n# kommentar\nBACKUP_RETENTION_DAYS=60\nSICHERUNG_ZIEL=/alt\nMFA=a=b=c\n' > "$EI/.env"; chmod 600 "$EI/.env"
    printf 'SICHERUNG_INSTALLATION: x\n' > "$E/compose-neu.yml"
    for s in backup.sh offsite.sh offsite-einrichten.sh restore.sh; do printf '#!/bin/bash\n# %s\n' "$s" > "$RELEASE_DIR/$s"; done
    cat > "$TMP/hooks.sh" <<H
_spawn_restart_helper() { env | grep '^SICHERUNG_' > "$TMP/spawn.env"; }
_release_ref_kanal() { RELEASE_REF=v9.9.9; }
H
    : > "$DOCKER_PROTO"
}
einbinden_env() { export STACK_FILE_PATH="$EI/docker-compose.yml" SICHERUNG_COMPOSE_FILE="$E/compose-neu.yml"; }
auftrag_schreiben() { # art [ziel]
    local z=""; [ -z "${2:-}" ] || z=",\"ziel\":\"$(b64 "$2")\""
    printf '{"art":"%s","von":"%s"%s}\n' "$(b64 "$1")" "$(b64 admin)" "$z" > "$AUF/$UUID.json"; chmod 600 "$AUF/$UUID.json"
}
jq_py() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); $2" "$1"; }

echo "── Fall 4d: Ermitteln ──────────────────────────────────────────────────"
einbinden_aufbau; einbinden_env
ER="$TMP/status/einbinden-ermittelt.json"
cat > "$TMP/sd/convoyplan-backup.service" <<'U'
[Service]
Environment="BACKUP_DIR=/srv/b"
Environment="BACKUP_RETENTION_DAYS=14"
ExecStart=/x/scripts/backup.sh
U
: > "$TMP/sd/convoyplan-backup.timer"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['moeglich'] is True and d['grund'] is None and d['ziel']=='/srv/b' and d['ziel_quelle']=='unit' and d['unit_ohne_ausloeser'] is True and d['timer_gefunden'] is True and d['installation']=='$EI', d"
check $? "Unit mit BACKUP_DIR: Ziel aus der Unit, ohne Ausloeser, Timer gefunden"
grep -q 'run --rm -v /etc/systemd/system:/sd:ro' "$DOCKER_PROTO"; check $? "Unit ueber Verzeichnis-Mount /etc/systemd/system:/sd:ro gelesen"
grep -E 'convoyplan-backup\.(service|timer):' "$DOCKER_PROTO" >/dev/null; [ $? -ne 0 ]; check $? "nie ein Datei-Mount der Unit"
jq_py "$ER" "assert d['skripte_veraltet'] is True and d['befehl']=='curl -sSL https://convoyplan.de/install.sh | bash -s -- --update --yes --dir $EI', d"
check $? "Skripte fehlen: veraltet; Befehl mit --dir"
printf '#!/bin/bash\n# BACKUP_ZEITPLAN\n' > "$EI/scripts/backup.sh"; printf '#!/bin/bash\n# offsite/ziele\n' > "$EI/scripts/offsite.sh"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['skripte_veraltet'] is False, d"; check $? "Skripte mit den Marken: nicht veraltet"
printf '#!/bin/bash\n# BACKUP_ZEITPLAN\n' > "$EI/scripts/offsite.sh"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['skripte_veraltet'] is True, d"; check $? "offsite.sh ohne offsite/ziele: veraltet"
sed -i 's|^Environment="BACKUP_DIR=/srv/b"|&\nEnvironment="BACKUP_AUSLOESER=timer"|' "$TMP/sd/convoyplan-backup.service"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['unit_ohne_ausloeser'] is False, d"; check $? "Unit mit BACKUP_AUSLOESER: nicht ohne Ausloeser"
sed -i 's|BACKUP_DIR=/srv/b|BACKUP_DIR=/etc/b|' "$TMP/sd/convoyplan-backup.service"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['moeglich'] is False and d['ziel']=='/etc/b' and '/etc' in d['grund'], d"; check $? "Ziel der Unit verletzt die Pfadregel: nicht moeglich"
rm -rf "$TMP/sd"; mkdir "$TMP/sd"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['ziel']=='$EI/backups' and d['ziel_quelle']=='vorschlag' and d['timer_gefunden'] is False and d['unit_ohne_ausloeser'] is False and '--dir $EI' in d['befehl'], d"
check $? "keine Unit, kein backups: Vorschlag <inst>/backups, Befehl mit --dir"
mkdir "$EI/backups"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['ziel_quelle']=='verzeichnis' and d['moeglich'] is True, d"; check $? "vorhandenes <inst>/backups: ziel_quelle verzeichnis"
printf 'services: {}\n' > "$E/compose-neu.yml"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['moeglich'] is False and 'Update' in d['grund'], d"; check $? "Compose ohne SICHERUNG_INSTALLATION: nicht moeglich, Grund nennt das Update"
einbinden_env; rm -f "$TMP/hooks.sh"; printf 'SICHERUNG_INSTALLATION: x\n' > "$E/compose-neu.yml"
lauf sicherung_ermitteln
jq_py "$ER" "assert d['moeglich'] is False and 'Image-Updater' in d['grund'], d"; check $? "ohne _spawn_restart_helper (update.sh): nicht moeglich"
STACK_FILE_PATH=/dev/null lauf sicherung_ermitteln
jq_py "$ER" "assert d['moeglich'] is False and d['installation'] is None and d['ziel'] is None and d['befehl'] is None, d"; check $? "STACK_FILE_PATH /dev/null: nicht moeglich, nichts geraten"
python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$ER"; check $? "gueltiges JSON"
ls "$TMP/status" | grep -q 'einbinden-ermittelt.json.tmp'; [ $? -ne 0 ]; check $? "keine tmp-Reste"
# Spiegel traegt es
einbinden_aufbau; einbinden_env
CONVOYPLAN_DIR="$EI" BACKUP_DIR="" lauf sicherung_ermitteln
CONVOYPLAN_DIR="" BACKUP_DIR="" lauf sicherung_spiegeln
jq_py "$J" "assert d['einbinden']['moeglich'] is True and d['ziel'] is None, d"; check $? "Spiegel: einbinden eingebettet, ziel null ohne BACKUP_DIR"
CONVOYPLAN_DIR="$EI" BACKUP_DIR="$BK" lauf sicherung_spiegeln
jq_py "$J" "assert d['ziel']=='$BK', d"; check $? "Spiegel: ziel = BACKUP_DIR"

echo "── Fall 4e: Auftrag einbinden ──────────────────────────────────────────"
einbinden_aufbau; einbinden_env
cp "$EI/.env" "$E/env.vorher"
auftrag_schreiben einbinden
lauf auftraege_runde
ERG="$AUF/$UUID.ergebnis.json"
[ ! -e "$AUF/$UUID.json" ]; check $? "Auftragsdatei geloescht"
jq_py "$ERG" "assert d['ok'] is True and d['code']=='ok' and d['art']=='einbinden' and d['auftrag']=='$UUID' and d['meldung'] and d['ende'], d"; check $? "Ergebnis ok"
[ "$(stat -c %a "$ERG")" = 644 ]; check $? "Ergebnisdatei 644"
for s in backup.sh offsite.sh offsite-einrichten.sh restore.sh; do
    [ -f "$EI/scripts/$s" ] && [ "$(stat -c %a "$EI/scripts/$s")" = 755 ] && grep -q "# $s" "$EI/scripts/$s"
    check $? "scripts/$s vom Release, 755"
done
ls -A "$EI/scripts" | grep -q '^\.einbinden'; [ $? -ne 0 ]; check $? "keine Reste im scripts-Verzeichnis"
[ "$(stat -c %a "$EI/.env")" = 600 ]; check $? ".env bleibt 600"
grep -q '^FOO=bar$' "$EI/.env" && grep -q '^# kommentar$' "$EI/.env" && grep -q '^MFA=a=b=c$' "$EI/.env"; check $? ".env behaelt Fremdzeilen"
[ "$(grep -c '^BACKUP_RETENTION_DAYS=' "$EI/.env")" = 1 ] && grep -q '^BACKUP_RETENTION_DAYS=60$' "$EI/.env"; check $? "vorhandenes BACKUP_RETENTION_DAYS=60 bleibt"
grep -q "^SICHERUNG_INSTALLATION=$EI\$" "$EI/.env" && grep -q "^SICHERUNG_ZIEL=$EI/backups\$" "$EI/.env" \
    && grep -q '^BACKUP_ZEITPLAN=updater$' "$EI/.env" && grep -q '^BACKUP_UHRZEIT=03:15$' "$EI/.env"; check $? ".env hat die Schluessel"
[ "$(grep -c '^SICHERUNG_ZIEL=' "$EI/.env")" = 1 ]; check $? "vorhandenes SICHERUNG_ZIEL ersetzt, nicht doppelt"
[ -d "$EI/backups" ] && [ "$(stat -c %a "$EI/backups")" = 700 ]; check $? "Ziel angelegt, 700"
grep -q "^SICHERUNG_ZIEL=$EI/backups\$" "$TMP/spawn.env" && grep -q "^SICHERUNG_INSTALLATION=$EI\$" "$TMP/spawn.env"; check $? "Restart-Helper sieht SICHERUNG_ZIEL und SICHERUNG_INSTALLATION"
grep -q 'raw.githubusercontent.com/.*/v9.9.9/scripts/restore.sh' "$DOCKER_PROTO"; check $? "Skripte vom Ref des Kanals"
[ -s "$TMP/status/auftraege.log" ]; check $? "auftraege.log geschrieben"
grep -q "$EI" "$TMP/status/auftraege.log" 2>/dev/null; [ $? -ne 0 ]; check $? "auftraege.log ohne Werte (Pfade)"
grep -q '/etc/systemd/system' "$ERG"; [ $? -ne 0 ]; check $? "Ergebnis ohne Details"
jq_py "$TMP/status/einbinden-ermittelt.json" "assert d['ziel']=='$EI/backups'"; check $? "nach dem Einbinden neu ermittelt"

echo "── Fall 4f: Einbinden mit Ziel ausserhalb ──────────────────────────────"
einbinden_aufbau; einbinden_env
mkdir -p "$E/srv"
auftrag_schreiben einbinden "$E/srv/b"
lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is True, d"; check $? "Ziel ausserhalb der Installation: ok"
[ -d "$E/srv/b" ] && [ "$(stat -c %a "$E/srv/b")" = 700 ]; check $? "Ziel ausserhalb angelegt, 700"
grep -q -- "--mount type=bind,src=$E/srv,dst=$E/srv" "$DOCKER_PROTO"; check $? "Hilfscontainer mountet den vorhandenen Elternteil unter gleichem Pfad"
grep -q "^SICHERUNG_ZIEL=$E/srv/b\$" "$EI/.env"; check $? ".env nennt das Ziel"
# Mehrere fehlende Ebenen: naechster vorhandener Elternteil
einbinden_aufbau; einbinden_env; mkdir -p "$E/srv"
auftrag_schreiben einbinden "$E/srv/tief/b"
lauf auftraege_runde
[ -d "$E/srv/tief/b" ] && [ "$(stat -c %a "$E/srv/tief/b")" = 700 ]; check $? "mehrere fehlende Ebenen: mkdir -p"
# Kein vorhandener Elternteil unterhalb der Wurzel
einbinden_aufbau; einbinden_env
auftrag_schreiben einbinden "/gibtsnichtxyz/b"
lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is False and d['code']=='pfad', d"; check $? "kein Elternverzeichnis: Code pfad"
cmp -s "$EI/.env" "$E/env.vorher" 2>/dev/null || [ ! -e "$E/env.vorher" ]; check $? "kein Elternverzeichnis: .env unveraendert"
# Symlinks im Pfad werden auf dem Host aufgeloest, bevor irgendetwas rw gemountet wird
einbinden_aufbau; einbinden_env; mkdir -p "$E/srv"; ln -s /proc "$E/srv/link"
cp "$EI/.env" "$E/env.vorher"
auftrag_schreiben einbinden "$E/srv/link/systemd/x"
lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is False and d['code']=='pfad', d"; check $? "Symlink /srv/link -> /proc, Ziel link/systemd/x: abgelehnt (pfad)"
[ ! -e "$EI/scripts/backup.sh" ] && cmp -s "$EI/.env" "$E/env.vorher"; check $? "Symlink-Ziel: nichts angelegt, nichts geschrieben"
grep -q -- '--mount' "$DOCKER_PROTO"; [ $? -ne 0 ]; check $? "Symlink-Ziel: kein --mount"
grep -Eq -- '-v /:/host( |$)' "$DOCKER_PROTO"; [ $? -ne 0 ]; check $? "Symlink-Ziel: auch kein schreibender Wurzel-Mount"
grep -q -- '-v /:/host:ro' "$DOCKER_PROTO"; check $? "Aufloesung ueber Wurzel-Mount nur lesend"
# Link auf Wurzelebene (Testwurzel statt echtem /)
einbinden_aufbau; einbinden_env
FR="$TMP/root"; rm -rf "$FR"; mkdir -p "$FR/etc"; ln -s /etc "$FR/backup"
auftrag_schreiben einbinden "/backup/x"
FAKE_ROOT="$FR" lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='pfad', d"; check $? "Wurzelebene /backup -> /etc: abgelehnt (pfad)"
[ ! -e "$FR/etc/x" ]; check $? "Wurzelebene: nichts angelegt"
# relativer Link in erlaubtem Gebiet
einbinden_aufbau; einbinden_env; mkdir -p "$E/srv/real" "$E/srv/sub"; ln -s ../real "$E/srv/sub/rel"
auftrag_schreiben einbinden "$E/srv/sub/rel/b"
lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is True, d"; check $? "relativer Link (mit ..) in erlaubtem Gebiet: ok"
[ -d "$E/srv/real/b" ] && [ "$(stat -c %a "$E/srv/real/b")" = 700 ]; check $? "relativer Link: hinter dem Link angelegt, 700"
grep -q "^SICHERUNG_ZIEL=$E/srv/real/b\$" "$EI/.env"; check $? "relativer Link: .env nennt den aufgeloesten Pfad"
# Schleife
einbinden_aufbau; einbinden_env; mkdir -p "$E/srv"; ln -s l2 "$E/srv/l1"; ln -s l1 "$E/srv/l2"
auftrag_schreiben einbinden "$E/srv/l1/x"
lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='pfad', d"; check $? "Link-Schleife: pfad"
# direkt unter /: Testwurzel, laeuft immer (die Attrappe schreibt -v /:… auf FAKE_ROOT um)
einbinden_aufbau; einbinden_env
FR="$TMP/root2"; rm -rf "$FR"; mkdir -p "$FR/x"; chmod 755 "$FR/x"
auftrag_schreiben einbinden "/x"
FAKE_ROOT="$FR" lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is True, d"; check $? "vorhandenes Ziel /x direkt unter /: ok"
grep -q '^SICHERUNG_ZIEL=/x$' "$EI/.env"; check $? "/x: .env nennt das Ziel"
einbinden_aufbau; einbinden_env
auftrag_schreiben einbinden "/y"
FAKE_ROOT="$FR" lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is True, d"; check $? "fehlendes Ziel /y direkt unter /: ok"
[ -d "$FR/y" ] && [ "$(stat -c %a "$FR/y")" = 700 ]; check $? "/y: in der Testwurzel angelegt, 700"
grep -q '^SICHERUNG_ZIEL=/y$' "$EI/.env"; check $? "/y: .env nennt das Ziel"
# Ziel innerhalb der Installation als Symlink: auf dem Host aufloesen
einbinden_aufbau; einbinden_env; mkdir -p "$E/srv"; ln -s "$E/srv/x" "$EI/backups"
auftrag_schreiben einbinden "$EI/backups"
lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is True, d"; check $? "<inst>/backups -> erlaubtes Ziel: ok"
[ -d "$E/srv/x" ] && [ "$(stat -c %a "$E/srv/x")" = 700 ]; check $? "Link in der Installation: am aufgeloesten Pfad angelegt, 700"
grep -q "^SICHERUNG_ZIEL=$E/srv/x\$" "$EI/.env"; check $? "Link in der Installation: .env nennt den aufgeloesten Pfad"
einbinden_aufbau; einbinden_env; ln -s /proc/x "$EI/backups"
cp "$EI/.env" "$E/env.vorher"
auftrag_schreiben einbinden "$EI/backups"
lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is False and d['code']=='pfad', d"; check $? "<inst>/backups -> /proc/x: pfad"
[ ! -e "$EI/scripts/backup.sh" ] && cmp -s "$EI/.env" "$E/env.vorher"; check $? "Link in verbotenes Gebiet: nichts geschrieben"
# Der Aufloeser selbst scheitert (Image, Docker): intern, nicht pfad
einbinden_aufbau; einbinden_env
auftrag_schreiben einbinden "$E/srv/z"
FAKE_DOCKER_FAIL_AUFLOESEN=1 lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is False and d['code']=='intern' and d['meldung'], d"; check $? "Aufloesung scheitert technisch: code intern"
[ ! -e "$E/srv/z" ] && [ ! -e "$EI/scripts/backup.sh" ]; check $? "Aufloesung scheitert: nichts angelegt"

echo "── Fall 4g: Einbinden, Fehlerfaelle ────────────────────────────────────"
einbinden_aufbau; einbinden_env
rm "$RELEASE_DIR/restore.sh"; cp "$EI/.env" "$E/env.vorher"
auftrag_schreiben einbinden
lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is False and d['code']=='download', d"; check $? "restore.sh fehlt im Release: code download"
[ -z "$(ls -A "$EI/scripts")" ]; check $? "download teilweise: kein Skript geschrieben"
cmp -s "$EI/.env" "$E/env.vorher"; check $? "download teilweise: .env unveraendert"
[ ! -e "$EI/backups" ]; check $? "download teilweise: Ziel nicht angelegt"
einbinden_aufbau; einbinden_env; echo '_release_ref_kanal() { return 1; }' >> "$TMP/hooks.sh"
auftrag_schreiben einbinden
lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='download', d"; check $? "Ref nicht ermittelbar: code download"
tail -n 5 "$TMP/status/auftraege.log" | grep -q 'Ref nicht ermittelbar'; check $? "Ref nicht ermittelbar: Zeile in auftraege.log"
einbinden_aufbau; einbinden_env
: > "$RELEASE_DIR/offsite.sh"
auftrag_schreiben einbinden
lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='download', d"; check $? "leere Datei im Release: code download"
einbinden_aufbau; einbinden_env
printf 'kein shebang\n' > "$RELEASE_DIR/backup.sh"
auftrag_schreiben einbinden
lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='download', d"; check $? "Datei ohne #! in Zeile 1: code download"
einbinden_aufbau; einbinden_env
auftrag_schreiben einbinden "/etc/x"
lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='pfad', d"; check $? "Ziel aus dem Auftrag verletzt die Pfadregel: code pfad"
einbinden_aufbau; einbinden_env; printf 'services: {}\n' > "$E/compose-neu.yml"
auftrag_schreiben einbinden
lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='nicht_moeglich', d"; check $? "Compose zu alt: code nicht_moeglich"
einbinden_aufbau; einbinden_env; rm -f "$TMP/hooks.sh"
auftrag_schreiben einbinden
lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='nicht_moeglich', d"; check $? "update.sh-Variante: code nicht_moeglich"

echo "── Fall 4g2: .env atomar ───────────────────────────────────────────────"
einbinden_aufbau; einbinden_env; cp -p "$EI/.env" "$E/env.vorher"
mkdir -p "$TMP/fakecat"
cat > "$TMP/fakecat/cat" <<'F'
#!/bin/bash
# Ohne Argumente (Schreiben aus stdin): halb schreiben und scheitern wie ein voller Datentraeger.
if [ $# -eq 0 ]; then printf 'halb'; exit 1; fi
exec /bin/cat "$@"
F
chmod +x "$TMP/fakecat/cat"
auftrag_schreiben einbinden
PATH="$TMP/fakecat:$PATH" lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is False and d['code']=='env', d"; check $? "Schreibfehler an der .env: code env"
cmp -s "$EI/.env" "$E/env.vorher"; check $? "Schreibfehler: .env byteidentisch"
[ "$(stat -c %a "$EI/.env")" = 600 ]; check $? "Schreibfehler: .env weiter 600"
[ ! -e "$EI/.env.einbinden.tmp" ]; check $? "Schreibfehler: keine Kopie zurueck"
einbinden_aufbau; einbinden_env; chmod 640 "$EI/.env"
auftrag_schreiben einbinden
lauf auftraege_runde
[ "$(stat -c %a "$EI/.env")" = 640 ] && [ ! -e "$EI/.env.einbinden.tmp" ]; check $? "Erfolg: Rechte der .env bleiben, keine Kopie zurueck"

echo "── Fall 4h: Auftraege warten, unbekannte und fremde Dateien ────────────"
einbinden_aufbau; einbinden_env
auftrag_schreiben einbinden
echo '{}' > "$BK/.laeuft"
BACKUP_DIR="$BK" lauf auftraege_runde
[ -f "$AUF/$UUID.json" ] && [ ! -e "$ERG" ]; check $? "Backup laeuft: Auftrag bleibt liegen, kein Ergebnis"
rm -f "$BK/.laeuft"
: > "$TMP/status/trigger"
TRIGGER_FILE="$TMP/status/trigger" lauf auftraege_runde
[ -f "$AUF/$UUID.json" ] && [ ! -e "$ERG" ]; check $? "manueller Update-Trigger liegt: Auftrag wartet"
rm -f "$TMP/status/trigger"
mkdir -p "$TMP/region"; : > "$TMP/region/lock"
echo 'region_switch_blocked() { [ -f "'"$TMP"'/region/lock" ]; }' >> "$TMP/hooks.sh"
lauf auftraege_runde
[ -f "$AUF/$UUID.json" ] && [ ! -e "$ERG" ]; check $? "Regionswechsel laeuft: Auftrag wartet"
rm -f "$TMP/region/lock"
echo '{}' > "$BK/.offsite-laeuft"; sperre_an
BACKUP_DIR="$BK" lauf auftraege_runde
[ -f "$AUF/$UUID.json" ] && [ ! -e "$ERG" ]; check $? "Upload laeuft: Auftrag wartet"
sperre_aus; rm -f "$BK/.offsite-laeuft" "$BK/.offsite.lock"
BACKUP_DIR="$BK" lauf auftraege_runde
[ ! -e "$AUF/$UUID.json" ] && [ -f "$ERG" ]; check $? "nichts beschaeftigt: Auftrag wird ausgefuehrt"
# unbekannte Art
einbinden_aufbau; einbinden_env
auftrag_schreiben rm_rf
lauf auftraege_runde
[ ! -e "$AUF/$UUID.json" ]; check $? "unbekannte Art: Datei geloescht"
jq_py "$ERG" "assert d['ok'] is False and d['code']=='art', d"; check $? "unbekannte Art: Ergebnis code art"
[ ! -e "$EI/scripts/backup.sh" ]; check $? "unbekannte Art: nichts ausgefuehrt"
# Dateinamen
einbinden_aufbau; einbinden_env
printf '{"art":"%s"}\n' "$(b64 einbinden)" > "$TMP/status/x.json"
printf '{"art":"%s"}\n' "$(b64 einbinden)" > "$AUF/zu-kurz.json"
printf '{"art":"%s"}\n' "$(b64 einbinden)" > "$AUF/AAAAAAAA-2222-3333-4444-555555555555.json"
ln -s /etc/passwd "$AUF/22222222-2222-3333-4444-555555555555.json"
lauf auftraege_runde
[ -f "$TMP/status/x.json" ]; check $? "Datei ausserhalb des Verzeichnisses (../x.json) nie angefasst"
[ ! -e "$AUF/zu-kurz.json" ] && [ ! -e "$AUF/AAAAAAAA-2222-3333-4444-555555555555.json" ] && [ ! -L "$AUF/22222222-2222-3333-4444-555555555555.json" ]; check $? "ungueltige Namen und Symlinks geloescht"
[ -z "$(ls "$AUF" | grep ergebnis)" ] && [ ! -e "$EI/scripts/backup.sh" ]; check $? "ungueltige Namen: nichts ausgefuehrt, kein Ergebnis"
# ohne Verzeichnis: nichts
rm -rf "$AUF"
lauf auftraege_runde; [ ! -e "$AUF" ]; check $? "ohne auftraege/: Updater legt es nie an"
# der Wert-Leser
printf '{"art":"%s","ziel":"%s"}\n' "$(b64 einbinden)" 'ungueltig!!' > "$TMP/w.json"
[ "$(lauf _auftrag_wert "$TMP/w.json" art)" = einbinden ]; check $? "_auftrag_wert liest base64"
[ -z "$(lauf _auftrag_wert "$TMP/w.json" ziel)" ] && [ -z "$(lauf _auftrag_wert "$TMP/w.json" fehlt)" ]; check $? "_auftrag_wert: ungueltige Zeichen oder fehlend = leer"
# _log_filtern
printf 'ok zeile\nmy password=x\nSecretKey\nnoch ok\n' | lauf _log_filtern > "$TMP/lf.out"
[ "$(cat "$TMP/lf.out")" = "$(printf 'ok zeile\nnoch ok')" ]; check $? "_log_filtern verwirft Zeilen mit pass/secret/token/key/password"
rm -f "$TMP/hooks.sh"
# _sich_env_ergaenzen
printf 'A=1\nB=2\r\nC=3' | lauf _sich_env_ergaenzen A=9 'D?=4' 'B?=x' E=5 > "$TMP/env.out"
[ "$(cat "$TMP/env.out")" = "$(printf 'A=9\nB=2\r\nC=3\nD=4\nE=5')" ]; check $? "_sich_env_ergaenzen: setzen, nur-falls-fehlt, Rest unveraendert"

echo "── Fall 4h2: Auftrag verzeichnis ───────────────────────────────────────"
ALT="$E/alt"; NEU="$E/neu"
verz_aufbau() {
    einbinden_aufbau; einbinden_env
    printf '#!/bin/bash\n# letzter-lauf.json\n' > "$EI/scripts/backup.sh"
    mkdir -p "$ALT/20261201-010000" "$ALT/20261202-010000"
    echo a > "$ALT/20261201-010000/dump.sql"; echo b > "$ALT/20261202-010000/dump.sql"
    echo '{}' > "$ALT/sicherungen.json"; echo '{}' > "$ALT/letzter-lauf.json"; echo '{}' > "$ALT/offsite.json"
    echo '{}' > "$ALT/offsite-a.json"; : > "$ALT/.lock"; : > "$ALT/.offsite.lock"; echo x > "$ALT/unbekannt.txt"
    cp -p "$EI/.env" "$E/env.vorher"
}
verz_schreiben() { # ziel mitnehmen
    local z="" m=""; [ -z "${1:-}" ] || z=",\"ziel\":\"$(b64 "$1")\""; [ -z "${2:-}" ] || m=",\"mitnehmen\":\"$(b64 "$2")\""
    printf '{"art":"%s","von":"%s"%s%s}\n' "$(b64 verzeichnis)" "$(b64 admin)" "$z" "$m" > "$AUF/$UUID.json"; chmod 600 "$AUF/$UUID.json"
}
verz_los() { CONVOYPLAN_DIR="$EI" BACKUP_DIR="$ALT" lauf auftraege_runde; }
verz_code() { jq_py "$ERG" "assert d['ok'] is $2 and d['code']=='$1' and d['meldung'], d"; }
alt_stand() { (cd "$ALT" && find . | sort); }

verz_aufbau; alt_stand > "$E/alt.vorher"
verz_schreiben "$NEU" 1; verz_los
verz_code ok True; check $? "Verzeichnis mit Mitnahme: ok"
[ -f "$NEU/20261201-010000/dump.sql" ] && [ -f "$NEU/20261202-010000/dump.sql" ] && [ -f "$NEU/sicherungen.json" ] \
    && [ -f "$NEU/letzter-lauf.json" ] && [ -f "$NEU/offsite.json" ] && [ -f "$NEU/offsite-a.json" ]; check $? "Mitnahme: Ordner und Statusdateien in neu"
ls -d "$ALT"/20* "$ALT/sicherungen.json" "$ALT/letzter-lauf.json" "$ALT/offsite.json" "$ALT/offsite-a.json" >/dev/null 2>&1; [ $? -ne 0 ]; check $? "Mitnahme: Originale weg"
[ -f "$ALT/.lock" ] && [ -f "$ALT/.offsite.lock" ] && [ -f "$ALT/unbekannt.txt" ]; check $? "Mitnahme: Sperren und Unbekanntes bleiben im alten Verzeichnis"
[ ! -e "$NEU/.lock" ] && [ ! -e "$NEU/unbekannt.txt" ]; check $? "Mitnahme: Sperren und Unbekanntes nicht kopiert"
[ "$(stat -c %a "$NEU")" = 700 ]; check $? "neues Verzeichnis 700"
[ "$(grep -c '^SICHERUNG_ZIEL=' "$EI/.env")" = 1 ] && grep -q "^SICHERUNG_ZIEL=$NEU\$" "$EI/.env" && grep -q '^FOO=bar$' "$EI/.env" && [ "$(stat -c %a "$EI/.env")" = 600 ]; check $? ".env: SICHERUNG_ZIEL neu, Rest und Rechte unveraendert"
grep -q "^SICHERUNG_ZIEL=$NEU\$" "$TMP/spawn.env"; check $? "Restart-Helper sieht SICHERUNG_ZIEL"
jq_py "$TMP/status/einbinden-ermittelt.json" "assert d['installation']=='$EI'"; check $? "danach neu ermittelt"
grep -q -- "--mount type=bind,src=$ALT,dst=$ALT" "$DOCKER_PROTO" && grep -q -- "--mount type=bind,src=$E,dst=$E" "$DOCKER_PROTO"; check $? "Hilfscontainer mountet altes Verzeichnis und Vorfahr des neuen"
grep -Eq -- '-v /:/host( |$)' "$DOCKER_PROTO"; [ $? -ne 0 ]; check $? "kein schreibender Wurzel-Mount"
ls "$EI" | grep -q 'env.einbinden.tmp'; [ $? -ne 0 ]; check $? "keine .env-Reste"

verz_aufbau; alt_stand > "$E/alt.vorher"
verz_schreiben "$NEU" 0; verz_los
verz_code ok True; check $? "Verzeichnis ohne Mitnahme: ok"
alt_stand | cmp -s - "$E/alt.vorher"; check $? "ohne Mitnahme: altes Verzeichnis unveraendert"
[ -d "$NEU" ] && [ -z "$(ls -A "$NEU")" ] && grep -q "^SICHERUNG_ZIEL=$NEU\$" "$EI/.env"; check $? "ohne Mitnahme: neu leer, .env umgestellt"

verz_aufbau
for w in 2 x ""; do
    rm -f "$ERG"; verz_schreiben "$NEU" "$w"; verz_los
    verz_code eingabe False && [ ! -e "$NEU" ] && cmp -s "$EI/.env" "$E/env.vorher"; check $? "mitnehmen '$w': code eingabe, nichts angelegt"
done
rm -f "$ERG"; verz_schreiben "$NEU"; verz_los
verz_code eingabe False; check $? "mitnehmen fehlt: code eingabe"

echo "── Fall 4h3: Mitnahme scheitert, Ziel belegt, .env-Fehler ──────────────"
verz_aufbau; alt_stand > "$E/alt.vorher"
mkdir -p "$TMP/fakecp"
cat > "$TMP/fakecp/cp" <<F
#!/bin/bash
n=\$(( \$(cat "$TMP/cp.zaehler" 2>/dev/null || echo 0) + 1 )); echo \$n > "$TMP/cp.zaehler"
if [ \$n -ge 2 ]; then mkdir -p "\${@: -1}/\$(basename "\${@: -2:1}")"; echo halb > "\${@: -1}/\$(basename "\${@: -2:1}")/halb"; exit 1; fi
exec /bin/cp "\$@"
F
chmod +x "$TMP/fakecp/cp"; rm -f "$TMP/cp.zaehler"
verz_schreiben "$NEU" 1
PATH="$TMP/fakecp:$PATH" verz_los
verz_code mitnahme False; check $? "cp scheitert beim zweiten Ordner: code mitnahme"
alt_stand | cmp -s - "$E/alt.vorher"; check $? "Mitnahme scheitert: altes Verzeichnis vollstaendig"
ls -d "$NEU"/20* "$NEU"/*.json >/dev/null 2>&1; [ $? -ne 0 ]; check $? "Mitnahme scheitert: nichts Kopiertes in neu (auch der halbe Ordner nicht)"
cmp -s "$EI/.env" "$E/env.vorher" && [ ! -e "$TMP/spawn.env" ]; check $? "Mitnahme scheitert: .env alt, kein Restart"

verz_aufbau; mkdir -p "$NEU/20250101-000000"; echo mein > "$NEU/20250101-000000/f"
verz_schreiben "$NEU" 1; verz_los
verz_code ziel_belegt False; check $? "neu enthaelt einen 20*-Ordner: code ziel_belegt"
[ "$(cat "$NEU/20250101-000000/f")" = mein ] && [ -d "$ALT/20261201-010000" ] && cmp -s "$EI/.env" "$E/env.vorher"; check $? "ziel_belegt: nichts veraendert"
rm -rf "$NEU"; mkdir -p "$NEU"; echo '{}' > "$NEU/sicherungen.json"; rm -f "$ERG"
verz_schreiben "$NEU" 0; verz_los
verz_code ziel_belegt False; check $? "neu enthaelt eine Statusdatei: code ziel_belegt (auch ohne Mitnahme)"

verz_aufbau; alt_stand > "$E/alt.vorher"
verz_schreiben "$NEU" 1
PATH="$TMP/fakecat:$PATH" verz_los
verz_code env False; check $? ".env-Schreibfehler nach der Kopie: code env"
cmp -s "$EI/.env" "$E/env.vorher" && [ "$(stat -c %a "$EI/.env")" = 600 ] && [ ! -e "$EI/.env.einbinden.tmp" ]; check $? ".env-Fehler: .env byteidentisch"
alt_stand | cmp -s - "$E/alt.vorher"; check $? ".env-Fehler: Originale da"
[ ! -e "$NEU" ] && [ ! -e "$TMP/spawn.env" ]; check $? ".env-Fehler: Kopie zurueckgenommen (neu, von uns angelegt, entfernt), kein Restart"
verz_aufbau; mkdir -p "$NEU"
verz_schreiben "$NEU" 1
PATH="$TMP/fakecat:$PATH" verz_los
[ -d "$NEU" ] && [ -z "$(ls -A "$NEU")" ]; check $? ".env-Fehler: vorhandenes neu bleibt, ohne Kopie"

echo "── Fall 4h4: Pfade, Links, Aufloesung ──────────────────────────────────"
verz_aufbau; ln -s /etc "$E/link"; ln -s /proc "$E/plink"
verz_schreiben "$E/link/sich" 1; verz_los
verz_code pfad False; check $? "Elternteil -> /etc: code pfad"
[ ! -e /etc/sich ] && alt_stand | grep -q 20261201 && cmp -s "$EI/.env" "$E/env.vorher"; check $? "Elternteil -> /etc: nichts angelegt"
rm -f "$ERG"; verz_schreiben "$E/plink/a/sich" 1; verz_los
verz_code pfad False; check $? "Link hoeher im Pfad (-> /proc, fehlende Ebene): code pfad"
grep -q -- '--mount' "$DOCKER_PROTO"; [ $? -ne 0 ]; check $? "Link-Ziele: kein schreibender Mount"
verz_aufbau
for z in "$ALT" "$ALT/unter" "$E"; do
    rm -f "$ERG"; verz_schreiben "$z" 1; verz_los
    verz_code pfad False; check $? "Ziel $z gleich, in oder ueber dem alten Verzeichnis: pfad"
done
rm -f "$ERG"; verz_schreiben "/etc/x" 1; verz_los
verz_code pfad False; check $? "Ziel unter /etc: pfad"
verz_aufbau; ln -s "$ALT" "$E/altlink"
verz_schreiben "$E/altlink/neu" 1; verz_los
verz_code pfad False && [ ! -e "$ALT/neu" ]; check $? "Ziel ueber Link im alten Verzeichnis: pfad"
verz_aufbau; verz_schreiben "$NEU" 1
FAKE_DOCKER_FAIL_AUFLOESEN=1 verz_los
verz_code intern False && [ ! -e "$NEU" ]; check $? "Aufloesung scheitert technisch: code intern, nichts angelegt"
verz_aufbau; verz_schreiben "/gibtsnichtxyz/b" 1; verz_los
verz_code pfad False; check $? "kein vorhandener Vorfahr: pfad"
verz_aufbau; verz_schreiben "$NEU" 1
CONVOYPLAN_DIR="" BACKUP_DIR="" lauf auftraege_runde
verz_code nicht_moeglich False; check $? "nicht eingebunden: nicht_moeglich"
verz_aufbau; verz_schreiben "$NEU" 1
printf 'services: {}\n' > "$E/compose-neu.yml"; verz_los
verz_code nicht_moeglich False; check $? "Compose zu alt: nicht_moeglich"

echo "── Fall 4h5: Ziel direkt unter / und Warten ────────────────────────────"
verz_aufbau; FR="$TMP/root3"; rm -rf "$FR"; mkdir -p "$FR"
verz_schreiben "/y" 1; FAKE_ROOT="$FR" verz_los
verz_code ok True && [ -d "$FR/y/20261201-010000" ] && [ "$(stat -c %a "$FR/y")" = 700 ] && grep -q '^SICHERUNG_ZIEL=/y$' "$EI/.env"; check $? "Ziel /y direkt unter /: angelegt, 700, Mitnahme, .env"
[ ! -e "$ALT/20261201-010000" ]; check $? "Ziel /y: Originale entfernt"

verz_aufbau; verz_schreiben "$NEU" 1
echo '{}' > "$ALT/.offsite-laeuft"; BK="$ALT" sperre_an
verz_los
[ -f "$AUF/$UUID.json" ] && [ ! -e "$ERG" ] && [ ! -e "$NEU" ]; check $? "Upload laeuft: Auftrag bleibt liegen"
BK="$ALT" sperre_aus; rm -f "$ALT/.offsite-laeuft"
echo '{}' > "$ALT/.laeuft"; verz_los
[ -f "$AUF/$UUID.json" ] && [ ! -e "$ERG" ]; check $? "Backup laeuft: Auftrag bleibt liegen"
rm -f "$ALT/.laeuft"; verz_los
verz_code ok True; check $? "nichts mehr beschaeftigt: Auftrag laeuft"
rm -f "$TMP/hooks.sh"

echo "── Fall 4h6: Mounts, sync, Fehlschlaege beim Aufraeumen ────────────────"
mkdir -p "$TMP/fakesync" "$TMP/fakerm"
cat > "$TMP/fakesync/sync" <<F
#!/bin/bash
n=\$(( \$(cat "$TMP/sync.zaehler" 2>/dev/null || echo 0) + 1 )); echo \$n > "$TMP/sync.zaehler"
echo "sync \$n" >> "$TMP/sync.log"
[ "\${SYNC_FAIL:-}" != "\$n" ] || exit 1
[ "\${SYNC_NEUER:-}" != "\$n" ] || echo neuer > "$ALT/letzter-lauf.json"
exit 0
F
cat > "$TMP/fakerm/rm" <<F
#!/bin/bash
for a in "\$@"; do case "\$a" in \${RM_FAIL:-/nie/}*) exit 1 ;; esac; done
exec /bin/rm "\$@"
F
chmod +x "$TMP/fakesync/sync" "$TMP/fakerm/rm"
# Anzahl der docker-Aufrufe im Protokoll (ein Aufruf kann mehrzeilig sein), die Muster 1 und 2 enthalten
proto_n() { python3 -c "
import re,sys
t=open(sys.argv[1]).read()
print(sum(1 for r in re.split(r'(?m)^(?=run )', t) if re.search(sys.argv[2], r) and (len(sys.argv)<4 or re.search(sys.argv[3], r))))" "$DOCKER_PROTO" "$@"; }
sync_neu() { rm -f "$TMP/sync.zaehler" "$TMP/sync.log"; }

# Mounts: Wurzel rw nur beim Anlegen; Kopieren und Loeschen mounten neu selbst
verz_aufbau; sync_neu; FR="$TMP/root4"; rm -rf "$FR"; mkdir -p "$FR"
verz_schreiben "/y" 1; FAKE_ROOT="$FR" PATH="$TMP/fakesync:$PATH" verz_los
verz_code ok True; check $? "Ziel /y: ok"
[ "$(proto_n '-v /:/host ')" = 1 ] && [ "$(proto_n '-v /:/host ' ' anlegen 1 ')" = 1 ]; check $? "Wurzel rw genau einmal, beim Anlegen"
[ "$(proto_n '--mount type=bind,src=/y,dst=/y' ' kopieren 1 ')" = 1 ] && [ "$(proto_n '--mount type=bind,src=/y,dst=/y' ' loeschen 1 ')" = 1 ]; check $? "Kopieren und Loeschen mounten /y selbst"
verz_aufbau; sync_neu; verz_schreiben "$E/n1/neu" 1; PATH="$TMP/fakesync:$PATH" verz_los
verz_code ok True; check $? "Ziel mit fehlender Ebene: ok"
[ "$(proto_n "--mount type=bind,src=$E,dst=$E" " anlegen 1 ")" = 1 ] && [ "$(proto_n "--mount type=bind,src=$E/n1/neu,dst=$E/n1/neu")" = 2 ]; check $? "Vorfahr nur beim Anlegen gemountet, danach neu selbst"
[ "$(cat "$TMP/sync.log")" = "$(printf 'sync 1\nsync 2')" ]; check $? "sync nach dem Kopieren und vor dem Loeschen"
# sync scheitert nach dem Kopieren: Mitnahme, alles zurueck, Originale da
verz_aufbau; sync_neu; alt_stand > "$E/alt.vorher"; verz_schreiben "$E/n1/n2/neu" 1
SYNC_FAIL=1 PATH="$TMP/fakesync:$PATH" verz_los
verz_code mitnahme False && alt_stand | cmp -s - "$E/alt.vorher" && [ ! -e "$E/n1" ] && cmp -s "$EI/.env" "$E/env.vorher"; check $? "sync scheitert: code mitnahme, zwei neue Ebenen weg, Originale und .env da"
# Zwei fehlende Ebenen, Rollback nach .env-Fehler und nach Kopierfehler; Vorhandenes bleibt
verz_aufbau; sync_neu; mkdir -p "$E/n1"; verz_schreiben "$E/n1/n2/neu" 1
PATH="$TMP/fakecat:$TMP/fakesync:$PATH" verz_los
verz_code env False && [ -d "$E/n1" ] && [ ! -e "$E/n1/n2" ]; check $? ".env-Fehler: nur die selbst angelegten Ebenen entfernt, vorhandene bleibt"
verz_aufbau; sync_neu; rm -f "$TMP/cp.zaehler"; verz_schreiben "$E/n1/n2/neu" 1
PATH="$TMP/fakecp:$TMP/fakesync:$PATH" verz_los
verz_code mitnahme False && [ ! -e "$E/n1" ]; check $? "Kopierfehler: beide neuen Ebenen entfernt"
# Aufraeumen scheitert: protokolliert, Ergebnis bleibt ok
verz_aufbau; sync_neu; verz_schreiben "$NEU" 1
RM_FAIL="$ALT/20" PATH="$TMP/fakerm:$TMP/fakesync:$PATH" verz_los
verz_code ok True && grep -q 'Originale nicht vollständig entfernt' "$TMP/status/auftraege.log"; check $? "rm der Originale scheitert: Ergebnis ok, Log-Zeile"
verz_aufbau; sync_neu; verz_schreiben "$NEU" 1
RM_FAIL="$NEU/20" PATH="$TMP/fakecat:$TMP/fakerm:$TMP/fakesync:$PATH" verz_los
verz_code env False && grep -q 'Kopie nach .env-Fehler nicht entfernt' "$TMP/status/auftraege.log"; check $? "rm der Kopie scheitert: Log-Zeile"
# Statusdatei im alten Verzeichnis inzwischen neuer: bleibt
verz_aufbau; sync_neu; verz_schreiben "$NEU" 1
SYNC_NEUER=2 PATH="$TMP/fakesync:$PATH" verz_los
verz_code ok True && [ "$(cat "$ALT/letzter-lauf.json")" = neuer ] && [ ! -e "$ALT/sicherungen.json" ] && [ ! -e "$ALT/20261201-010000" ]; check $? "geaenderte Statusdatei bleibt, identische und Ordner gehen"
[ "$(grep -c 'inzwischen neuer' "$TMP/status/auftraege.log")" = 1 ]; check $? "dazu genau eine Log-Zeile"
# Schleife im alten Verzeichnis: eigener Logtext
verz_aufbau; mkdir -p "$E/ls"; ln -s l2 "$E/ls/l1"; ln -s l1 "$E/ls/l2"; verz_schreiben "$NEU" 1
CONVOYPLAN_DIR="$EI" BACKUP_DIR="$E/ls/l1" lauf auftraege_runde
verz_code pfad False && tail -n 1 "$TMP/status/auftraege.log" | grep -q 'altes Verzeichnis nicht auflösbar' ; check $? "Schleife im alten Verzeichnis: pfad, eigener Logtext"
rm -f "$TMP/hooks.sh"

echo "── Fall 4i: täglicher Zeitplan ─────────────────────────────────────────"
ZI="$TMP/zi"; ZB="$TMP/zb"
zeitplan_aufbau() { # [env-Zeilen]
    rm -rf "$ZI" "$ZB" "$TMP/status/backup-zeitplan.tag" "$TMP/status/backup.log"
    mkdir -p "$ZI/scripts" "$ZB"
    cat > "$ZI/scripts/backup.sh" <<'B'
#!/bin/bash
# BACKUP_ZEITPLAN, letzter-lauf.json
echo "ausloeser=${BACKUP_AUSLOESER:-} dir=${BACKUP_DIR:-}" >> "$BACKUP_DIR/zeitplan-aufruf.txt"
B
    printf 'FOO=bar\nBACKUP_ZEITPLAN=updater\n%s' "${1:-}" > "$ZI/.env"
}
zp() { _sich_heute() { echo "${ZP_TAG:-2026-12-09}"; }; _sich_jetzt_hm() { echo "$ZP_HM"; }; sicherung_zeitplan_pruefen; }
zp_los() { CONVOYPLAN_DIR="$ZI" BACKUP_DIR="$ZB" ZP_HM="$1" ZP_TAG="${2:-2026-12-09}" lauf zp; }
zp_warten() { for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$ZB/zeitplan-aufruf.txt" ] && break; sleep 0.3; done; }
zp_aufrufe() { [ -f "$ZB/zeitplan-aufruf.txt" ] && wc -l < "$ZB/zeitplan-aufruf.txt" || echo 0; }

zeitplan_aufbau
zp_los 03:20; zp_warten
grep -q "ausloeser=zeitplan dir=$ZB" "$ZB/zeitplan-aufruf.txt"; check $? "Zeitplan 03:15/03:20: backup.sh mit BACKUP_AUSLOESER=zeitplan"
[ "$(cat "$TMP/status/backup-zeitplan.tag")" = 2026-12-09 ]; check $? "Zeitplan: Merker = heute"
zp_los 04:00; sleep 0.5
[ "$(zp_aufrufe)" = 1 ]; check $? "Zeitplan: am selben Tag nur einmal"
zp_los 03:15 2026-12-10; for _ in 1 2 3 4 5 6 7 8 9 10; do [ "$(zp_aufrufe)" = 2 ] && break; sleep 0.3; done
[ "$(zp_aufrufe)" = 2 ] && [ "$(cat "$TMP/status/backup-zeitplan.tag")" = 2026-12-10 ]; check $? "Zeitplan: neuer Tag startet wieder"

zeitplan_aufbau
zp_los 03:14; sleep 0.4
[ "$(zp_aufrufe)" = 0 ] && [ ! -e "$TMP/status/backup-zeitplan.tag" ]; check $? "Zeitplan: vor der Uhrzeit nichts"
zeitplan_aufbau 'BACKUP_UHRZEIT=25:00
'
zp_los 03:14; sleep 0.4
[ "$(zp_aufrufe)" = 0 ]; check $? "ungueltige Uhrzeit: wie 03:15 (03:14 nichts)"
zp_los 03:15; zp_warten
[ "$(zp_aufrufe)" = 1 ]; check $? "ungueltige Uhrzeit: wie 03:15 (03:15 startet)"
zeitplan_aufbau 'BACKUP_UHRZEIT=05:30
'
zp_los 05:29; sleep 0.4
[ "$(zp_aufrufe)" = 0 ]; check $? "eigene Uhrzeit 05:30: 05:29 nichts"
zp_los 05:30; zp_warten
[ "$(zp_aufrufe)" = 1 ]; check $? "eigene Uhrzeit 05:30: 05:30 startet"

# Zeitzone: eine date-Attrappe protokolliert TZ
mkdir -p "$TMP/datebin"
cat > "$TMP/datebin/date" <<D
#!/bin/bash
echo "\${TZ-<leer>}" >> "$TMP/date.tz"
exec /bin/date "\$@"
D
chmod +x "$TMP/datebin/date"
: > "$TMP/date.tz"
( unset TZ SICHERUNG_TZ; PATH="$TMP/datebin:$PATH" lauf _sich_heute >/dev/null; PATH="$TMP/datebin:$PATH" lauf _sich_jetzt_hm >/dev/null )
[ -s "$TMP/date.tz" ] && [ "$(sort -u "$TMP/date.tz")" = Europe/Berlin ]; check $? "Zeitzone: ohne SICHERUNG_TZ und TZ sieht date Europe/Berlin"
: > "$TMP/date.tz"
( unset SICHERUNG_TZ; export TZ=UTC; PATH="$TMP/datebin:$PATH" lauf _sich_heute >/dev/null; PATH="$TMP/datebin:$PATH" lauf _sich_jetzt_hm >/dev/null )
[ -s "$TMP/date.tz" ] && [ "$(sort -u "$TMP/date.tz")" = UTC ]; check $? "Zeitzone: TZ=UTC des Updaters gilt"
: > "$TMP/date.tz"
( export TZ=UTC SICHERUNG_TZ=Asia/Tokyo; PATH="$TMP/datebin:$PATH" lauf _sich_heute >/dev/null )
[ "$(sort -u "$TMP/date.tz")" = Asia/Tokyo ]; check $? "Zeitzone: SICHERUNG_TZ geht vor TZ"

zeitplan_aufbau; sed -i '/BACKUP_ZEITPLAN/d' "$ZI/.env"
zp_los 12:00; sleep 0.4
[ "$(zp_aufrufe)" = 0 ] && [ ! -e "$TMP/status/backup-zeitplan.tag" ]; check $? "Zeitplan Timer (BACKUP_ZEITPLAN fehlt): nie"
zeitplan_aufbau; sed -i 's/^BACKUP_ZEITPLAN=updater/BACKUP_ZEITPLAN=timer/' "$ZI/.env"
zp_los 12:00; sleep 0.4
[ "$(zp_aufrufe)" = 0 ]; check $? "Zeitplan timer: nie"
zeitplan_aufbau; printf '#!/bin/bash\n# letzter-lauf.json\n' > "$ZI/scripts/backup.sh"
zp_los 12:00; sleep 0.4
[ "$(zp_aufrufe)" = 0 ] && [ ! -e "$TMP/status/backup-zeitplan.tag" ]; check $? "altes backup.sh ohne Marker: nie"
zeitplan_aufbau
echo '{}' > "$ZB/.laeuft"
zp_los 12:00; sleep 0.4
[ "$(zp_aufrufe)" = 0 ] && [ ! -e "$TMP/status/backup-zeitplan.tag" ]; check $? "Sicherung laeuft: nichts, Merker unveraendert"
rm -f "$ZB/.laeuft"
zeitplan_aufbau; echo 2026-12-08 > "$TMP/status/backup-zeitplan.tag"
echo '{}' > "$ZB/.laeuft"; zp_los 12:00; sleep 0.3
[ "$(cat "$TMP/status/backup-zeitplan.tag")" = 2026-12-08 ]; check $? "Sicherung laeuft: Merker bleibt der alte"
rm -f "$ZB/.laeuft"
rm -f "$TMP/status/backup-zeitplan.tag"
CONVOYPLAN_DIR="" BACKUP_DIR="" ZP_HM=12:00 lauf zp; [ ! -e "$TMP/status/backup-zeitplan.tag" ]; check $? "nicht eingebunden: nie"

# Spiegel
zeitplan_aufbau 'BACKUP_UHRZEIT=04:05
BACKUP_RETENTION_DAYS=21
'
echo 2026-12-08 > "$TMP/status/backup-zeitplan.tag"
CONVOYPLAN_DIR="$ZI" BACKUP_DIR="$ZB" SICHERUNG_TZ=Europe/Berlin lauf sicherung_spiegeln
grep -q '"zeitplan": {"art": "updater"' "$J"; check $? "Spiegel enthaelt \"zeitplan\": {\"art\": \"updater\""
jq_py "$J" "z=d['zeitplan']; assert z=={'art':'updater','uhrzeit':'04:05','aufbewahrung_tage':21,'letzter_start_tag':'2026-12-08','tz':'Europe/Berlin'}, z"; check $? "Spiegel: Zeitplan mit Uhrzeit, Aufbewahrung, letztem Tag, Zeitzone"
sed -i '/BACKUP_ZEITPLAN/d;/BACKUP_RETENTION_DAYS/d;/BACKUP_UHRZEIT/d' "$ZI/.env"; rm -f "$TMP/status/backup-zeitplan.tag"
( unset TZ SICHERUNG_TZ; CONVOYPLAN_DIR="$ZI" BACKUP_DIR="$ZB" lauf sicherung_spiegeln )
jq_py "$J" "z=d['zeitplan']; assert z=={'art':'timer','uhrzeit':'03:15','aufbewahrung_tage':None,'letzter_start_tag':None,'tz':'Europe/Berlin'}, z"; check $? "Spiegel: Timer, Vorgaben, null"
CONVOYPLAN_DIR="" BACKUP_DIR="" lauf sicherung_spiegeln
jq_py "$J" "assert d['zeitplan']['art']=='timer', d"; check $? "Spiegel: Zeitplan auch ohne Einbindung"

# Auftrag
zeitplan_auftrag() { # uhrzeit tage
    local u="" t=""
    [ -z "$1" ] || u=",\"uhrzeit\":\"$(b64 "$1")\""
    [ -z "$2" ] || t=",\"aufbewahrung_tage\":\"$(b64 "$2")\""
    printf '{"art":"%s","von":"%s"%s%s}\n' "$(b64 zeitplan)" "$(b64 admin)" "$u" "$t" > "$AUF/$UUID.json"; chmod 600 "$AUF/$UUID.json"
}
einbinden_aufbau; einbinden_env
printf 'FOO=bar\n# kommentar\nBACKUP_UHRZEIT=03:15\nBACKUP_RETENTION_DAYS=14\nMFA=a=b=c\n' > "$EI/.env"; chmod 600 "$EI/.env"
zeitplan_auftrag 05:45 30
echo '{}' > "$BK/.laeuft"; echo x > "$TMP/status/backup-zeitplan.tag"
BACKUP_DIR="$BK" lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is True and d['code']=='ok' and d['art']=='zeitplan', d"; check $? "Auftrag zeitplan: ok, auch waehrend eine Sicherung laeuft (Stack unberuehrt)"
rm -f "$BK/.laeuft"
grep -q '^BACKUP_UHRZEIT=05:45$' "$EI/.env" && grep -q '^BACKUP_RETENTION_DAYS=30$' "$EI/.env" \
    && grep -q '^FOO=bar$' "$EI/.env" && grep -q '^# kommentar$' "$EI/.env" && grep -q '^MFA=a=b=c$' "$EI/.env" \
    && [ "$(grep -c '^BACKUP_UHRZEIT=' "$EI/.env")" = 1 ]; check $? "Auftrag zeitplan: .env hat neue Werte, Fremdzeilen bleiben"
[ "$(stat -c %a "$EI/.env")" = 600 ] && [ ! -e "$EI/.env.einbinden.tmp" ]; check $? "Auftrag zeitplan: .env 600, keine Kopie"
[ ! -e "$TMP/spawn.env" ]; check $? "Auftrag zeitplan: kein Neustart"
for bad in "24:00 30" "5:45 30" "05:45 0" "05:45 366" "05:45 abc" "05:4x 30"; do
    set -- $bad
    einbinden_aufbau; einbinden_env; printf 'FOO=bar\nBACKUP_UHRZEIT=03:15\n' > "$EI/.env"; cp -p "$EI/.env" "$E/env.vorher"
    zeitplan_auftrag "$1" "$2"
    lauf auftraege_runde
    jq_py "$ERG" "assert d['ok'] is False and d['code']=='eingabe', d" && cmp -s "$EI/.env" "$E/env.vorher"; check $? "Auftrag zeitplan '$bad': code eingabe, .env unveraendert"
done
einbinden_aufbau; einbinden_env; cp -p "$EI/.env" "$E/env.vorher"
zeitplan_auftrag "" ""
lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='eingabe', d"; check $? "Auftrag zeitplan ohne Felder: eingabe"
einbinden_aufbau; einbinden_env; cp -p "$EI/.env" "$E/env.vorher"
zeitplan_auftrag 06:00 7
PATH="$TMP/fakecat:$PATH" lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is False and d['code']=='env', d"; check $? "Auftrag zeitplan: Schreibfehler an der .env: code env"
cmp -s "$EI/.env" "$E/env.vorher" && [ ! -e "$EI/.env.einbinden.tmp" ]; check $? "Auftrag zeitplan: Schreibfehler, .env byteidentisch"
einbinden_aufbau; unset STACK_FILE_PATH; zeitplan_auftrag 06:00 7
STACK_FILE_PATH=/dev/null lauf auftraege_runde
jq_py "$ERG" "assert d['code']=='nicht_moeglich', d"; check $? "Auftrag zeitplan ohne Installationspfad: nicht_moeglich"
einbinden_aufbau; einbinden_env; zeitplan_auftrag 06:00 7
lauf auftraege_runde
jq_py "$ERG" "assert d['ok'] is True, d"; check $? "Auftrag zeitplan: ok"
rm -f "$TMP/hooks.sh"

grep -q 'tzdata' "$UPDATER_DIR/Dockerfile" && grep -q 'openssh-client' "$UPDATER_DIR/Dockerfile"; check $? "Dockerfile enthaelt tzdata und openssh-client"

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
grep -q 'sicherung_ermitteln' "$UPDATER_DIR/update.sh"; check $? "update.sh ruft sicherung_ermitteln vor der Schleife"
grep -q 'sicherung_ermitteln' "$UPDATER_DIR/update-images.sh"; check $? "update-images.sh ruft sicherung_ermitteln vor der Schleife"
sed -n '/^sicherung_runde() {/,/^}/p' "$UPDATER_DIR/sicherung.sh" | grep -q auftraege_runde; check $? "sicherung_runde enthaelt auftraege_runde"
sed -n '/^_update_stack_file() {/,/^}/p' "$UPDATER_DIR/update-images.sh" | grep -q '_release_ref_kanal'; check $? "_update_stack_file ruft _release_ref_kanal"
grep -q 'COPY sicherung.sh /sicherung.sh' "$UPDATER_DIR/Dockerfile"; check $? "Dockerfile kopiert sicherung.sh"
grep -q 'chmod +x.*/sicherung.sh' "$UPDATER_DIR/Dockerfile"; check $? "Dockerfile chmod"
for t in test_update_lock_precedence.sh test_image_signatures.sh test_graphhopper_import_deploy.sh; do
    grep -q 'sicherung.sh:/sicherung.sh:ro' "$HERE/$t"; check $? "$t mountet sicherung.sh"
done

echo
[ "$FAILED" = 0 ] && echo "ALLE TESTS GRUEN" || echo "TESTS FEHLGESCHLAGEN"
exit "$FAILED"
