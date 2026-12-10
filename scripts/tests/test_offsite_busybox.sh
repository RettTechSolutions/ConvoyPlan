#!/usr/bin/env bash
# Prueft scripts/offsite.sh unter busybox, wie im Updater-Container (docker:cli,
# Alpine: bash dazu, alle anderen Werkzeuge sind busybox-Applets). test_offsite.sh
# laeuft mit den GNU-Werkzeugen des Hosts und saehe nicht, wenn eine Option nur dort
# existiert (date -d @…, du -sk, flock -n, stat, sed, awk, grep -Fxq).
#
# Aufbau: Der Host legt Faelle an (GNU date fuer die Zeitstempel), der Container
# bash:5.2 (Alpine, busybox) fuehrt offsite.sh mit der rclone-Attrappe aus
# test_offsite.sh aus — herausgeschnitten, nicht nachgebaut —, und der Host prueft
# danach mit python3, was liegt. Ohne Docker-Daemon: uebersprungen.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OFFSITE="$(cd "$HERE/.." && pwd)/offsite.sh"
FAILED=0

if ! docker info >/dev/null 2>&1; then
    echo "SKIP — Docker-Daemon nicht erreichbar, Test übersprungen."
    exit 0
fi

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
ja() { if "$@"; then echo ja; else echo nein; fi; }
feld() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print($2)" "$1" 2>/dev/null; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Die Attrappe aus test_offsite.sh (Heredoc ATTRAPPE).
mkdir -p "$TMP/bin" "$TMP/inst/scripts"
sed -n "/^cat > \"\$BIN\/rclone-attrappe\" <<'ATTRAPPE'\$/,/^ATTRAPPE\$/p" "$HERE/test_offsite.sh" \
    | sed '1d;$d' > "$TMP/bin/rclone-attrappe"
chmod +x "$TMP/bin/rclone-attrappe"
check "Attrappe aus test_offsite.sh herausgeschnitten" "$(grep -c '^case "${pos\[0\]:-}" in$' "$TMP/bin/rclone-attrappe")" 1
cp "$OFFSITE" "$TMP/inst/scripts/offsite.sh"

utc_vor_tagen() { date -u -d "@$(( $(date +%s) - $1 * 86400 ))" +%Y-%m-%dT%H:%M:%SZ; }
ordner() {   # ordner <BACKUP_DIR> <name> <alter in Tagen|unvollstaendig>
    mkdir -p "$1/$2"
    head -c 8192 /dev/zero > "$1/$2/database.sql.gz"
    if [ "$3" != unvollstaendig ]; then
        printf '{"beginn": "%s", "ende": "%s"}\n' "$(utc_vor_tagen "$3")" "$(utc_vor_tagen "$3")" > "$1/$2/status.json"
    fi
}
fall() {     # fall <name> <modus> — b (Sicherungen), z (Ziel), k (Konfiguration)
    mkdir -p "$TMP/$1/b" "$TMP/$1/z" "$TMP/$1/k"
    : > "$TMP/$1/rclone.log"
    printf '[convoyplan-ziel]\ntype = s3\n\n[convoyplan-offsite]\ntype = crypt\nremote = convoyplan-ziel:bucket/cp\n' > "$TMP/$1/k/rclone.conf"
    printf 'OFFSITE_LOESCHEN=%s\nOFFSITE_AUFBEWAHRUNG_TAGE=30\n' "$2" > "$TMP/$1/k/offsite.env"
    ordner "$TMP/$1/b" 20261201-030000 2
    ordner "$TMP/$1/b" 20261202-030000 1
    ordner "$TMP/$1/b" 20261203-030000 unvollstaendig
    ordner "$TMP/$1/b" 20261001-030000 40
}
fall server server
fall anbieter anbieter
fall sperre server
# Fall mehrere: zwei Ziele unter ziele/, eines pausiert; die Attrappe legt je Ziel
# ein eigenes Fake-Ziel an (FAKE_JE_ZIEL).
fall mehrere server
rm -f "$TMP/mehrere/k/rclone.conf" "$TMP/mehrere/k/offsite.env"
for id in a b; do
    mkdir -p "$TMP/mehrere/k/ziele/$id"
    cp "$TMP/server/k/rclone.conf" "$TMP/mehrere/k/ziele/$id/rclone.conf"
    printf 'OFFSITE_NAME=Ziel %s\nOFFSITE_ART=s3\nOFFSITE_LOESCHEN=server\nOFFSITE_AUFBEWAHRUNG_TAGE=30\n' "$id" \
        > "$TMP/mehrere/k/ziele/$id/ziel.env"
done
echo OFFSITE_PAUSIERT=1 >> "$TMP/mehrere/k/ziele/b/ziel.env"
# Fall streng: a mit AKTIV_AB ohne UTC-Form (wartet), b mit unbekannter Art (Fehler,
# kein Upload), c stirbt hart vor seinem Stand (Fehler), d laeuft normal.
fall streng server
rm -f "$TMP/streng/k/rclone.conf" "$TMP/streng/k/offsite.env"
for id in a b c d; do
    mkdir -p "$TMP/streng/k/ziele/$id"
    cp "$TMP/server/k/rclone.conf" "$TMP/streng/k/ziele/$id/rclone.conf"
    printf 'OFFSITE_NAME=Ziel %s\nOFFSITE_ART=s3\nOFFSITE_LOESCHEN=server\nOFFSITE_AUFBEWAHRUNG_TAGE=30\n' "$id" \
        > "$TMP/streng/k/ziele/$id/ziel.env"
done
echo OFFSITE_AKTIV_AB=1 >> "$TMP/streng/k/ziele/a/ziel.env"
echo OFFSITE_ART=ftp >> "$TMP/streng/k/ziele/b/ziel.env"

# Derselbe absolute Pfad im Container, als aufrufender Benutzer (sonst gehoerten die
# Dateien root, und der Host raeumte sie nicht weg). -i ist zwingend: ohne offenes
# stdin liest `bash -s` das Here-Document nicht und der Container endet mit 0.
docker run --rm -i --user "$(id -u):$(id -g)" -v "$TMP:$TMP" -e T="$TMP" bash:5.2 bash -s <<'INNER'
set -u
lauf() {   # lauf <fall> — Exit-Code nach <fall>/rc
    env RCLONE="$T/bin/rclone-attrappe" BACKUP_DIR="$T/$1/b" OFFSITE_KONFIG_DIR="$T/$1/k" \
        FAKE_ZIEL="$T/$1/z" FAKE_LOG="$T/$1/rclone.log" FAKE_JE_ZIEL=1 \
        bash "$T/inst/scripts/offsite.sh" > "$T/$1/out.log" 2>&1
    echo $? > "$T/$1/rc"
}
# Belegt: dass hier wirklich busybox antwortet und nicht GNU.
readlink -f "$(command -v date)" > "$T/date-pfad"
lauf server
lauf anbieter
lauf mehrere
env RCLONE="$T/bin/rclone-attrappe" BACKUP_DIR="$T/streng/b" OFFSITE_KONFIG_DIR="$T/streng/k" \
    FAKE_ZIEL="$T/streng/z" FAKE_LOG="$T/streng/rclone.log" FAKE_JE_ZIEL=1 FAKE_KILL_ZIEL=c \
    bash "$T/inst/scripts/offsite.sh" > "$T/streng/out.log" 2>&1
echo $? > "$T/streng/rc"
# Sperre gehalten: ein zweiter Lauf endet mit 75 und laesst offsite.json unberuehrt.
: > "$T/sperre/b/.offsite.lock"
flock "$T/sperre/b/.offsite.lock" sleep 5 &
sleep 1
lauf sperre
wait
INNER

check "busybox im Container" "$(cat "$TMP/date-pfad")" /bin/busybox

F="$TMP/server"
check "server: Exit 0" "$(cat "$F/rc")" 0
check "server: offsite.json gültiges JSON" "$(feld "$F/b/offsite.json" 'd["ergebnis"]')" ok
check "server: zwei Ordner geladen (unvollständig und zu alt nicht)" "$(feld "$F/b/offsite-standard.json" 'd["ordner_neu"]')" 2
check "server: Größe aus du -sk" "$(feld "$F/b/offsite-standard.json" 'd["bytes_neu"] >= 16384')" True
check "server: Aufbewahrung gelesen" "$(feld "$F/b/offsite-standard.json" 'd["aufbewahrung_tage"]')" 30
check "server: Anbieter aus rclone.conf (awk)" "$(feld "$F/b/offsite-standard.json" 'd["anbieter"]')" s3
check "server: letzte_erfolgreiche = ende" "$(feld "$F/b/offsite-standard.json" 'd["letzte_erfolgreiche"] == d["ende"]')" True
check "server: Fertig-Marke am Ziel" "$(ja test -f "$F/z/standard/20261202-030000/status.json")" ja
check "server: zu alter Ordner nicht am Ziel (date -d @)" "$(ja test -e "$F/z/standard/20261001-030000")" nein
check "server: unvollständiger Ordner nicht am Ziel" "$(ja test -e "$F/z/standard/20261203-030000")" nein
check "server: aufgeräumt mit --min-age" "$(grep -c -- '^delete convoyplan-offsite: --min-age 30d$' "$F/rclone.log")" 1
check "server: Laufmarke weg" "$(ja test -e "$F/b/.offsite-laeuft")" nein
check "server: Rechte 644" "$(stat -c %a "$F/b/offsite.json")" 644

F="$TMP/anbieter"
check "anbieter: Exit 0" "$(cat "$F/rc")" 0
check "anbieter: kein Löschen" "$(grep -c '^delete\|^rmdirs' "$F/rclone.log")" 0

F="$TMP/mehrere"
check "mehrere: Exit 0" "$(cat "$F/rc")" 0
check "mehrere: offsite.json einzeilig und gueltig" "$(feld "$F/b/offsite.json" 'd["ergebnis"]')$(wc -l < "$F/b/offsite.json" | tr -d ' ')" ok1
check "mehrere: a aktiv und ok, b pausiert" \
    "$(feld "$F/b/offsite.json" '" ".join(z["id"] + ":" + z["status"] + ":" + str(z["ergebnis"]) for z in d["ziele"])')" "a:aktiv:ok b:pausiert:None"
check "mehrere: a geladen, b nicht" "$(ja test -f "$F/z/a/20261202-030000/status.json")$(ja test -e "$F/z/b")" janein
check "mehrere: offsite-a.json, keine offsite-b.json" "$(ja test -f "$F/b/offsite-a.json")$(ja test -e "$F/b/offsite-b.json")" janein

F="$TMP/streng"
check "streng: Exit 1" "$(cat "$F/rc")" 1
check "streng: a wartend, b und c fehler, d ok" \
    "$(feld "$F/b/offsite.json" '" ".join(z["id"] + ":" + z["status"] + ":" + str(z["ergebnis"]) for z in d["ziele"])')" \
    "a:wartend:None b:aktiv:fehler c:aktiv:fehler d:aktiv:ok"
check "streng: feste Texte für b und c" \
    "$(feld "$F/b/offsite.json" '"/".join(str(z["meldung"]) for z in d["ziele"][1:3])')" "ziel.env: OFFSITE_ART ist unbekannt/Upload des Ziels abgebrochen"
check "streng: a und b ohne Upload" "$(ja test -e "$F/z/a")$(ja test -e "$F/z/b")" neinnein
check "streng: d geladen" "$(ja test -f "$F/z/d/20261202-030000/status.json")" ja

F="$TMP/sperre"
check "Sperre (busybox flock -n): Exit 75" "$(cat "$F/rc")" 75
check "Sperre: kein offsite.json geschrieben" "$(ja test -e "$F/b/offsite.json")" nein
check "Sperre: kein rclone-Aufruf" "$(wc -l < "$F/rclone.log" | tr -d ' ')" 0

if [ "$FAILED" -ne 0 ]; then
    echo "── Ausgaben ──"
    for f in server anbieter mehrere streng sperre; do echo "[$f]"; cat "$TMP/$f/out.log" 2>/dev/null; done
fi
exit "$FAILED"
