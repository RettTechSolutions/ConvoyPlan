#!/usr/bin/env bash
# Prueft die Art rclone_typ von scripts/offsite-einrichten.sh unter busybox, wie im
# Updater-Container (Alpine/musl, bash dazu, alle anderen Werkzeuge busybox-Applets).
# Das Portal laesst das Skript genau dort laufen; test_offsite_einrichten.sh laeuft mit
# GNU und glibc und saehe nicht, wenn ein Muster unter musl anders liest (Wiederholung
# ueber 255, POSIX-Klassen) oder eine Option nur bei GNU existiert (base64 -d, tr, sed).
#
# Aufbau wie test_offsite_busybox.sh: die rclone-Attrappe aus test_offsite_einrichten.sh
# (herausgeschnitten, nicht nachgebaut), der Container bash:5.2 fuehrt aus, der Host
# prueft danach, was liegt. Ohne Docker-Daemon: uebersprungen.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
EINRICHTEN="$(cd "$HERE/.." && pwd)/offsite-einrichten.sh"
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
abschnitt() { awk -v s="[$2]" '$0==s{d=1;next} /^\[/{d=0} d' "$1"; }
rc_opt() {   # rc_opt name=wert… — wie in test_offsite_einrichten.sh
    local z zeilen=""
    for z in "$@"; do zeilen+="${z%%=*}=$(printf '%s' "${z#*=}" | base64 -w0)"$'\n'; done
    printf '%s' "$zeilen" | base64 -w0
}
obs() { printf 'obs-%s' "$(printf '%s\n' "$1" | base64 -w0)"; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin" "$TMP/inst/scripts"
sed -n "/^cat > \"\$BIN\/rclone-attrappe\" <<'ATTRAPPE'\$/,/^ATTRAPPE\$/p" "$HERE/test_offsite_einrichten.sh" \
    | sed '1d;$d' > "$TMP/bin/rclone-attrappe"
chmod +x "$TMP/bin/rclone-attrappe"
check "Attrappe aus test_offsite_einrichten.sh herausgeschnitten" "$(grep -c '^    obscure)$' "$TMP/bin/rclone-attrappe")" 1
cp "$EINRICHTEN" "$TMP/inst/scripts/offsite-einrichten.sh"

TOKEN='{"access_token":"AT-GEHEIM","token_type":"Bearer","refresh_token":"RT-GEHEIM","expiry":"2026-12-10T10:00:00Z"}'
# Optionen auf dem Host kodiert (GNU), entschluesselt im Container (busybox base64 -d).
# smb: @host, @port, @druckbar (die Muster mit {1,255}{0,255}{0,2}), verschleiert per obscure.
printf '%s' "$(rc_opt host=nas.example.test port=445 user='back up' pass='Smb Pass"1-xyz' domain=WORKGROUP)" > "$TMP/smb.opt"
printf '%s' "$(rc_opt token="$TOKEN")" > "$TMP/gdrive.opt"
printf '%s' "$(rc_opt token="$TOKEN" ssh=WERTMARKE)" > "$TMP/ssh.opt"
printf '%s' "$(rc_opt user="$(printf 'u%.0s' $(seq 1 513))" pass=x host=h.example.test)" > "$TMP/lang.opt"

docker run --rm -i --user "$(id -u):$(id -g)" -v "$TMP:$TMP" -e T="$TMP" bash:5.2 bash -s <<'INNER'
set -u
lauf() {   # lauf <fall> <typ> <basis> <optionsdatei> — Exit-Code nach <fall>/rc
    mkdir -p "$T/$1/z" "$T/$1/b" "$T/$1/i"; : > "$T/$1/rclone.log"
    env PATH="$T/bin:$PATH" RCLONE="$T/bin/rclone-attrappe" FAKE_ZIEL="$T/$1/z" FAKE_LOG="$T/$1/rclone.log" \
        BACKUP_DIR="$T/$1/b" OFFSITE_RC_TYP="$2" OFFSITE_RC_BASIS="$3" OFFSITE_RC_OPTIONEN="$(cat "$4")" \
        bash "$T/inst/scripts/offsite-einrichten.sh" --dir "$T/$1/i" --yes --art rclone_typ --ziel t1 \
        --meldung-datei "$T/$1/meldung" </dev/null > "$T/$1/out.log" 2>&1
    echo $? > "$T/$1/rc"
}
# Belegt: dass hier wirklich busybox antwortet und nicht GNU.
readlink -f "$(command -v base64)" > "$T/base64-pfad"
lauf smb smb backup/convoyplan "$T/smb.opt"
lauf gdrive gdrive ConvoyPlan "$T/gdrive.opt"
lauf ssh gdrive cp "$T/ssh.opt"
lauf lang smb s "$T/lang.opt"
bash "$T/inst/scripts/offsite-einrichten.sh" --typen > "$T/typen" 2>&1; echo $? > "$T/typen.rc"
INNER

check "im Container antwortet busybox" "$(cat "$TMP/base64-pfad")" /bin/busybox
check "--typen: Exit 0" "$(cat "$TMP/typen.rc")" 0
check "--typen: wie unter GNU" "$(cat "$TMP/typen")" "$(bash "$EINRICHTEN" --typen)"

Z="$TMP/smb/i/offsite/ziele/t1"
check "smb: Exit 0" "$(cat "$TMP/smb/rc")" 0
check "smb: Meldung ok" "$(cat "$TMP/smb/meldung" 2>/dev/null)" ok
check "smb: Abschnitt bytegenau (Werte mit Leerzeichen und Anführungszeichen)" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel)" "type = smb
host = nas.example.test
port = 445
user = back up
pass = $(obs 'Smb Pass"1-xyz')
domain = WORKGROUP"
check "smb: crypt auf <basis>/sicherungen" "$(abschnitt "$Z/rclone.conf" convoyplan-offsite | grep '^remote ')" \
    "remote = convoyplan-ziel:backup/convoyplan/sicherungen"
check "smb: ziel.env Art und Typ" "$(grep -E '^OFFSITE_(ART|RC_TYP)=' "$Z/ziel.env" | sort | tr '\n' ' ')" \
    "OFFSITE_ART=rclone_typ OFFSITE_RC_TYP=smb "
check "smb: kein Passwort im Klartext" "$(grep -cF 'Smb Pass' "$Z/rclone.conf" "$TMP/smb/out.log" "$TMP/smb/rclone.log" | awk -F: '{s+=$2} END{print s}')" 0

Z="$TMP/gdrive/i/offsite/ziele/t1"
check "gdrive (@token): Exit 0" "$(cat "$TMP/gdrive/rc")" 0
check "gdrive: Token bytegenau" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel | grep '^token ')" "token = $TOKEN"

check "abgelehnt (ssh): Exit 2" "$(cat "$TMP/ssh/rc")" 2
check "abgelehnt (ssh): Code eingabe" "$(cat "$TMP/ssh/meldung" 2>/dev/null)" eingabe
check "abgelehnt (ssh): nichts angelegt" "$([ -e "$TMP/ssh/i/offsite/ziele/t1" ] && echo ja || echo nein)" nein
check "abgelehnt (ssh): Wert nicht in der Ausgabe" "$(grep -c WERTMARKE "$TMP/ssh/out.log")" 0
check "abgelehnt (@druckbar 513 Zeichen): Exit 2" "$(cat "$TMP/lang/rc")" 2
check "abgelehnt (@druckbar 513 Zeichen): Code eingabe" "$(cat "$TMP/lang/meldung" 2>/dev/null)" eingabe

if [ "$FAILED" = 0 ]; then echo "test_offsite_einrichten_busybox: alles ok"; else echo "test_offsite_einrichten_busybox: FEHLGESCHLAGEN"; fi
exit "$FAILED"
