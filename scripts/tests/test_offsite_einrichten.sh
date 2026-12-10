#!/usr/bin/env bash
# Prueft scripts/offsite-einrichten.sh (Ziel außer Haus einrichten) ohne Docker
# und ohne Netz: eine rclone-Attrappe (Testhaken RCLONE) spielt das Ziel in einem
# Verzeichnis nach, Rueckfragen kommen aus einer Datei (Testhaken OFFSITE_TTY).
#
# Faelle: S3 mit Sperre (anbieter), S3 ohne Sperre bricht ab, rclone-Ziel ist
# server, Rechte, --yes liest nie vom Terminal, falsche Bestaetigung, kein
# Geheimnis in BACKUP_DIR, abweichender Probe-Download, Eingabepruefungen,
# Image-Pin aus offsite.sh, Verdrahtung des docker-Aufrufs.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SKRIPTE="$(cd "$HERE/.." && pwd)"
EINRICHTEN="$SKRIPTE/offsite-einrichten.sh"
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
ja() { if "$@"; then echo ja; else echo nein; fi; }
rechte() { stat -c %a "$1" 2>/dev/null; }
anzahl() { grep -c -- "$2" "$1" 2>/dev/null || true; }
enthaelt() { grep -qF -- "$2" "$1" 2>/dev/null; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

INST="$TMP/inst"
mkdir -p "$INST/scripts"
cp "$EINRICHTEN" "$SKRIPTE/offsite.sh" "$INST/scripts/"

# rclone-Attrappe, versioniert wie ein S3-Bucket mit Versionierung. Pfade
# <remote>:<pfad> liegen unter $FAKE_ZIEL/<remote>/<pfad>; ältere Versionen
# liegen daneben in .v/ unter ihrem Namen mit Versionsendung (wie rclone sie mit
# --s3-versions nennt: <stamm>-vJJJJ-MM-TT-HHMMSS-mmm.<endung>).
#   deletefile <name>                 Löschmarker: aktuelle Version wird ältere,
#                                     gelingt immer (auch mit Object Lock)
#   deletefile --s3-versions <name-v…> endgültig; FAKE_SPERRE=1 lehnt ab
#   deletefile --s3-versions <name>   wie rclone 1.76 ohne Endung: nur Löschmarker
#   lsf --s3-versions <verz>          aktuelle und ältere Versionen
# FAKE_UNVERSIONIERT=1: Löschen entfernt wirklich (keine Versionen).
# FAKE_LSF_FEHLER=1: lsf --s3-versions scheitert.
# FAKE_WEG_TROTZ_FEHLER=1: endgültiges Löschen entfernt und meldet trotzdem Fehler.
# FAKE_CAT_ANDERS=1: der Download liefert anderen Inhalt.
# FAKE_ALT_PW/FAKE_ALT_SALT: das crypt-Remote listet ein belegtes Ziel nur mit genau diesen Werten
# (sonst leer, wie rclone mit unlesbaren Namen).
# Jeder Aufruf steht in FAKE_LOG, dazu, ob die Konfiguration schon da war.
BIN="$TMP/bin"
mkdir -p "$BIN"
cat > "$BIN/rclone-attrappe" <<'ATTRAPPE'
#!/usr/bin/env bash
konf="nein"; [ -f "${RCLONE_CONFIG:-/nirgends}" ] && grep -q '^\[convoyplan-offsite\]' "$RCLONE_CONFIG" && konf="ja"
echo "$* (konf=$konf)" >> "$FAKE_LOG"
pos=() versionen=""
while [ $# -gt 0 ]; do
    case "$1" in
        --s3-versions) versionen=1 ;;
        --max-depth) shift ;;
        --*) ;;
        *) pos+=("$1") ;;
    esac
    shift
done
pfad() { echo "$FAKE_ZIEL/${1%%:*}/${1#*:}"; }
VERS='-v[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6}-[0-9]{3}'
marker() {   # aktuelle Version wird ältere
    local p="$1" d b
    d="$(dirname "$p")"; b="$(basename "$p")"
    [ -f "$p" ] || exit 3
    if [ -n "${FAKE_UNVERSIONIERT:-}" ]; then rm -f "$p"; exit 0; fi
    mkdir -p "$d/.v"
    mv "$p" "$d/.v/${b%.*}-v2026-12-07-101112-123.${b##*.}"
    exit 0
}
case "${pos[0]:-}" in
    obscure)
        [ "${pos[1]:-}" = "-" ] || { echo "obscure nur über stdin" >&2; exit 2; }
        printf 'obs-%s\n' "$(base64 -w0)"
        exit 0 ;;
    rcat)
        [ "$konf" = ja ] || exit 9
        p="$(pfad "${pos[1]}")"; mkdir -p "$(dirname "$p")"; cat > "$p"; exit 0 ;;
    cat)
        p="$(pfad "${pos[1]}")"; [ -f "$p" ] || exit 3
        if [ -n "${FAKE_CAT_ANDERS:-}" ]; then echo "anders"; else cat "$p"; fi
        exit 0 ;;
    deletefile)
        p="$(pfad "${pos[1]}")"
        if [ -n "$versionen" ] && basename "$p" | grep -qE -- "$VERS\.[a-z]+\$"; then
            v="$(dirname "$p")/.v/$(basename "$p")"
            [ -f "$v" ] || exit 3
            if [ -n "${FAKE_WEG_TROTZ_FEHLER:-}" ]; then rm -f "$v"; echo "Fehler" >&2; exit 1; fi
            if [ -n "${FAKE_LOESCH_NETZ:-}" ]; then
                echo "ERROR : Failed to delete: $FAKE_LOESCH_NETZ" >&2; exit 1
            fi
            if [ "${FAKE_SPERRE:-}" = 1 ]; then
                echo "AccessDenied: object is WORM protected" >&2; exit 1
            fi
            rm -f "$v"; exit 0
        fi
        marker "$p" ;;
    lsf)
        if [ "${pos[1]}" = "convoyplan-offsite:" ] && [ -n "${FAKE_ALT_PW:-}" ]; then
            # crypt: nur mit dem Passwort und Salt der alten Einrichtung lesbar
            alt="$FAKE_ZIEL/convoyplan-ziel/convoy-sicherung/sicherungen"
            pw="obs-$(printf '%s\n' "$FAKE_ALT_PW" | base64 -w0)"; salz="obs-$(printf '%s\n' "$FAKE_ALT_SALT" | base64 -w0)"
            if [ -d "$alt" ] && grep -qx "password = $pw" "$RCLONE_CONFIG" && grep -qx "password2 = $salz" "$RCLONE_CONFIG"; then
                echo "Sicherung-lesbar/"; exit 0
            fi
            [ -d "$alt" ] && exit 0
        fi
        p="$(pfad "${pos[1]}")"
        if [ -n "$versionen" ]; then
            [ -z "${FAKE_LSF_FEHLER:-}" ] || exit 1
            [ -d "$p" ] || exit 3
            ( cd "$p" && for f in * .v/*; do [ -f "$f" ] && basename "$f"; done; true )
            exit 0
        fi
        [ -d "$p" ] || exit 3
        ( cd "$p" && ls -A )
        exit 0 ;;
    rmdir) exit 0 ;;
    config) exit 0 ;;
esac
exit 2
ATTRAPPE
chmod +x "$BIN/rclone-attrappe"

S3_ENV=(OFFSITE_S3_ENDPOINT=https://s3.example.test OFFSITE_S3_BUCKET=convoy-sicherung
        OFFSITE_S3_ACCESS_KEY=ZUGANG123 OFFSITE_S3_SECRET_KEY=S3GEHEIMNIS-xyz OFFSITE_S3_REGION=eu-central-1)

vorbereiten() {   # vorbereiten <fall>
    mkdir -p "$TMP/$1/z" "$TMP/$1/b"
    : > "$TMP/$1/rclone.log"
}
# lauf <fall> [env…] -- [optionen…] — gibt den Exit-Code aus; Ausgabe in out.log
lauf() {
    local fall="$1"; shift
    local envs=()
    while [ $# -gt 0 ] && [ "$1" != -- ]; do envs+=("$1"); shift; done
    [ "${1:-}" = -- ] && shift
    env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" FAKE_ZIEL="$TMP/$fall/z" \
        FAKE_LOG="$TMP/$fall/rclone.log" BACKUP_DIR="$TMP/$fall/b" \
        OFFSITE_KONFIG_DIR="$TMP/$fall/k" "${envs[@]}" \
        bash "$INST/scripts/offsite-einrichten.sh" "$@" </dev/null >"$TMP/$fall/out.log" 2>&1
    echo $?
}

# ── test_s3_anbieter_mit_sperre ─────────────────────────────────────────────
F=sperre; vorbereiten $F
check "S3 mit Sperre: Exit 0" \
    "$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --art s3 --loeschen anbieter --tage 45)" 0
K="$TMP/$F/k"
check "S3 mit Sperre: ziel.env anbieter" "$(grep '^OFFSITE_LOESCHEN=' "$K/ziel.env")" "OFFSITE_LOESCHEN=anbieter"
check "S3 mit Sperre: ziel.env Tage" "$(grep '^OFFSITE_AUFBEWAHRUNG_TAGE=' "$K/ziel.env")" "OFFSITE_AUFBEWAHRUNG_TAGE=45"
check "S3: Ziel-Remote convoyplan-ziel vom Typ s3" \
    "$(awk '/^\[convoyplan-ziel\]/{d=1;next} /^\[/{d=0} d && /^type/' "$K/rclone.conf")" "type = s3"
check "S3: crypt-Remote convoyplan-offsite" \
    "$(awk '/^\[convoyplan-offsite\]/{d=1;next} /^\[/{d=0} d && /^(type|remote)/' "$K/rclone.conf")" \
    "type = crypt
remote = convoyplan-ziel:convoy-sicherung/sicherungen"
check "S3: Passwort verschleiert (rclone obscure)" \
    "$(awk '/^\[convoyplan-offsite\]/{d=1;next} /^\[/{d=0} d && /^password /' "$K/rclone.conf" | grep -c '= obs-')" 1
check "S3: Salt verschleiert (rclone obscure)" \
    "$(awk '/^\[convoyplan-offsite\]/{d=1;next} /^\[/{d=0} d && /^password2 /' "$K/rclone.conf" | grep -c '= obs-')" 1
check "S3: Zugang in rclone.conf" "$(ja enthaelt "$K/rclone.conf" "secret_access_key = S3GEHEIMNIS-xyz")" ja
check "S3: no_check_bucket (Object Lock)" "$(ja enthaelt "$K/rclone.conf" "no_check_bucket = true")" ja
check "S3: Endpoint und Region" \
    "$(grep -E '^(endpoint|region) ' "$K/rclone.conf")" "endpoint = https://s3.example.test
region = eu-central-1"
check "S3: keine Arbeitsdatei bleibt" "$(ls -A "$K" | tr '\n' ' ')" "rclone.conf ziel.env "
check "Probe: hoch unter .probe/, ausserhalb der Sicherungen" \
    "$(anzahl "$TMP/$F/rclone.log" '^rcat convoyplan-ziel:convoy-sicherung/.probe/')" 1
check "Probe: herunter und verglichen" "$(anzahl "$TMP/$F/rclone.log" '^cat convoyplan-ziel:convoy-sicherung/.probe/')" 1
check "Probe: rclone erst mit fertiger Konfiguration" "$(anzahl "$TMP/$F/rclone.log" '^rcat .*konf=ja')" 1
check "Loeschprobe: erst Löschmarker (ohne Version)" \
    "$(grep -cE '^deletefile convoyplan-ziel:convoy-sicherung/\.probe/convoyplan-[^ ]*\.txt \(' "$TMP/$F/rclone.log")" 1
check "Loeschprobe: endgültig nur mit Versionsname und --s3-versions" \
    "$(grep -cE '^deletefile --s3-versions convoyplan-ziel:convoy-sicherung/\.probe/convoyplan-[^ ]*-v[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6}-[0-9]{3}\.txt ' "$TMP/$F/rclone.log")" 1
check "Loeschprobe: nie --s3-versions mit einfachem Namen" \
    "$(grep -E '^deletefile --s3-versions' "$TMP/$F/rclone.log" | grep -cvE -- '-v[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6}-[0-9]{3}\.txt ')" 0
check "Loeschprobe: Versionen vorher und nachher gelistet" "$(anzahl "$TMP/$F/rclone.log" '^lsf --s3-versions convoyplan-ziel:convoy-sicherung/.probe ')" 2
check "Loeschprobe: Version der Probe liegt weiter" "$(find "$TMP/$F/z/convoyplan-ziel/convoy-sicherung/.probe" -type f | wc -l | tr -d ' ')" 1
check "Loeschprobe: Ausgabe nennt die liegende Probe" "$(ja grep -q '\.probe/' "$TMP/$F/out.log")" ja
check "crypt geprueft" "$(anzahl "$TMP/$F/rclone.log" '^lsf .*convoyplan-offsite:')" 1
check "Geheimnisse nie in rclone-Argumenten (S3)" "$(ja grep -q 'S3GEHEIMNIS' "$TMP/$F/rclone.log")" nein
PASS="$(sed -n 's/^ *crypt-Passwort: *//p' "$TMP/$F/out.log")"
SALZ="$(sed -n 's/^ *crypt-Salt: *//p' "$TMP/$F/out.log")"
check "--yes: Passwort einmal ausgegeben (32 Zeichen A–Z a–z 0–9)" "$(printf '%s\n' "$PASS" | grep -cE '^[A-Za-z0-9]{32}$')" 1
check "--yes: Salt einmal ausgegeben (32 Zeichen)" "$(printf '%s\n' "$SALZ" | grep -cE '^[A-Za-z0-9]{32}$')" 1
check "--yes: Passwort und Salt verschieden" "$([ "$PASS" != "$SALZ" ] && echo ja)" ja
check "Salt nie in rclone-Argumenten" "$(ja grep -q -- "$SALZ" "$TMP/$F/rclone.log")" nein
check "Geheimnisse nie in rclone-Argumenten (crypt)" "$(ja grep -q -- "$PASS" "$TMP/$F/rclone.log")" nein
check "Geheimnisse nie in ziel.env" "$(ja grep -q -- "$PASS" "$K/ziel.env")" nein
check "S3-Schluessel nicht in der Ausgabe" "$(ja grep -q 'S3GEHEIMNIS' "$TMP/$F/out.log")" nein
check "--yes: rclone.conf-Ausschnitt zum Aufheben" "$(ja grep -q '^\[convoyplan-offsite\]' "$TMP/$F/out.log")" ja
check "--yes: Ausschnitt ohne S3-Zugang" "$(ja grep -q 'ZUGANG123' "$TMP/$F/out.log")" nein

# offsite.sh liest die Einrichtung: Typ s3 aus dem crypt-Remote, Modus und Tage.
B2="$TMP/$F/b2"; mkdir -p "$B2" "$TMP/$F/ofs/ziele"
cp -r "$K" "$TMP/$F/ofs/ziele/standard"
env RCLONE="$BIN/rclone-attrappe" FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone2.log" \
    BACKUP_DIR="$B2" OFFSITE_KONFIG_DIR="$TMP/$F/ofs" bash "$INST/scripts/offsite.sh" >/dev/null 2>&1
check "offsite.sh liest die Einrichtung" \
    "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["ergebnis"], d["modus"], d["aufbewahrung_tage"], d["anbieter"])' "$B2/offsite-standard.json" 2>/dev/null)" \
    "ok anbieter 45 s3"

# ── test_rechte ─────────────────────────────────────────────────────────────
check "Rechte: Verzeichnis 700" "$(rechte "$K")" 700
check "Rechte: rclone.conf 600" "$(rechte "$K/rclone.conf")" 600
check "Rechte: ziel.env 600" "$(rechte "$K/ziel.env")" 600

# ── Schon eingerichtet: nichts überschreiben ───────────────────────────────
cp "$K/rclone.conf" "$TMP/$F/rclone.conf.vorher"
check "schon eingerichtet: Abbruch" "$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes)" 1
check "schon eingerichtet: rclone.conf unverändert" \
    "$(ja cmp -s "$K/rclone.conf" "$TMP/$F/rclone.conf.vorher")" ja
check "schon eingerichtet: Meldung" "$(ja grep -q 'bereits eingerichtet' "$TMP/$F/out.log")" ja
check "schon eingerichtet: nennt das Verzeichnis" "$(ja grep -qF "$K beiseitelegen" "$TMP/$F/out.log")" ja
check "schon eingerichtet: nennt Wiederverwendung" "$(ja grep -q 'OFFSITE_CRYPT_PASSWORT und OFFSITE_CRYPT_SALT' "$TMP/$F/out.log")" ja

# ── test_s3_anbieter_ohne_sperre_bricht_ab ──────────────────────────────────
F=ohne; vorbereiten $F
R="$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=0 -- --yes --art s3 --loeschen anbieter)"
check "ohne Sperre: Exit ≠ 0" "$([ "$R" -ne 0 ] && echo ja || echo nein)" ja
check "ohne Sperre: kein ziel.env" "$(ja test -e "$TMP/$F/k/ziel.env")" nein
check "ohne Sperre: keine rclone.conf" "$(ja test -e "$TMP/$F/k/rclone.conf")" nein
check "ohne Sperre: keine Arbeitsdatei" "$(ls -A "$TMP/$F/k" 2>/dev/null | wc -l | tr -d ' ')" 0
check "ohne Sperre: Meldung nennt Sperrfrist" "$(ja grep -q 'Sperrfrist' "$TMP/$F/out.log")" ja
check "ohne Sperre: Meldung nennt Object Lock" "$(ja grep -q 'Object Lock' "$TMP/$F/out.log")" ja

# Löschprobe nicht schlüssig: nie annehmen, nichts speichern
loeschprobe_abbruch() {   # loeschprobe_abbruch <fall> <text> <erwartete Meldung> [env…]
    local fall="$1" text="$2" meldung="$3"; shift 3
    vorbereiten "$fall"
    local r; r="$(lauf "$fall" "${S3_ENV[@]}" "$@" -- --yes --art s3 --loeschen anbieter)"
    check "$text: Exit ≠ 0" "$([ "$r" -ne 0 ] && echo ja || echo nein)" ja
    check "$text: kein ziel.env" "$(ja test -e "$TMP/$fall/k/ziel.env")" nein
    check "$text: keine rclone.conf" "$(ja test -e "$TMP/$fall/k/rclone.conf")" nein
    check "$text: Meldung" "$(ja grep -q "$meldung" "$TMP/$fall/out.log")" ja
}
loeschprobe_abbruch lsf-fehler "Versionsliste scheitert" "nicht schlüssig" FAKE_SPERRE=1 FAKE_LSF_FEHLER=1
loeschprobe_abbruch weg-trotz "Löschen scheitert, Version trotzdem weg" "nicht schlüssig" FAKE_SPERRE=1 FAKE_WEG_TROTZ_FEHLER=1
loeschprobe_abbruch unversioniert "Bucket ohne Versionierung" "nicht schlüssig" FAKE_UNVERSIONIERT=1
check "Bucket ohne Versionierung: kein endgültiges Löschen versucht" \
    "$(anzahl "$TMP/unversioniert/rclone.log" '^deletefile --s3-versions')" 0

# Am Ziel liegt schon etwas unter <basis>/sicherungen
F=belegt; vorbereiten $F
mkdir -p "$TMP/$F/z/convoyplan-ziel/convoy-sicherung/sicherungen/ALTVERSCHLUESSELT"
R="$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes)"
check "Ziel belegt, neues Passwort: Abbruch" "$R" 1
check "Ziel belegt: Meldung nennt OFFSITE_CRYPT_PASSWORT" "$(ja grep -q 'OFFSITE_CRYPT_PASSWORT' "$TMP/$F/out.log")" ja
check "Ziel belegt: kein ziel.env" "$(ja test -e "$TMP/$F/k/ziel.env")" nein
check "Ziel belegt: keine Probe hochgeladen" "$(anzahl "$TMP/$F/rclone.log" '^rcat')" 0
ALT=(FAKE_ALT_PW=MeinLangesPasswort4711 FAKE_ALT_SALT=MeinLangesSalz47110815)
belegt_fall() {   # belegt_fall <fall> <erwarteter Exit> <Beschreibung> <Umgebung…>
    local f="$1" erwartet="$2" text="$3"; shift 3
    vorbereiten "$f"
    mkdir -p "$TMP/$f/z/convoyplan-ziel/convoy-sicherung/sicherungen/ALTVERSCHLUESSELT"
    check "$text: Exit" "$(lauf "$f" "${S3_ENV[@]}" FAKE_SPERRE=1 "${ALT[@]}" "$@" -- --yes)" "$erwartet"
}
belegt_fall belegt-alt 0 "Ziel belegt, altes Passwort und Salt" \
    OFFSITE_CRYPT_PASSWORT=MeinLangesPasswort4711 OFFSITE_CRYPT_SALT=MeinLangesSalz47110815
check "Ziel belegt, passend: ziel.env geschrieben" "$(ja test -f "$TMP/belegt-alt/k/ziel.env")" ja
belegt_fall belegt-nur-pw 1 "Ziel belegt, nur Passwort" OFFSITE_CRYPT_PASSWORT=MeinLangesPasswort4711
check "Ziel belegt, nur Passwort: nennt den Salt" "$(ja grep -q 'OFFSITE_CRYPT_SALT' "$TMP/belegt-nur-pw/out.log")" ja
check "Ziel belegt, nur Passwort: nichts geschrieben" \
    "$(ja test -e "$TMP/belegt-nur-pw/k/ziel.env" -o -e "$TMP/belegt-nur-pw/k/rclone.conf")" nein
check "Ziel belegt, nur Passwort: keine Probe" "$(anzahl "$TMP/belegt-nur-pw/rclone.log" '^rcat')" 0
belegt_fall belegt-falsch 1 "Ziel belegt, falscher Salt" \
    OFFSITE_CRYPT_PASSWORT=MeinLangesPasswort4711 OFFSITE_CRYPT_SALT=FalscherSalzWert12345
check "Ziel belegt, falscher Salt: Meldung nennt das Wiki" \
    "$(ja grep -q 'Kopie außer Haus' "$TMP/belegt-falsch/out.log")" ja
check "Ziel belegt, falscher Salt: nichts geschrieben" \
    "$(ja test -e "$TMP/belegt-falsch/k/ziel.env" -o -e "$TMP/belegt-falsch/k/rclone.conf")" nein
check "Ziel belegt, falscher Salt: keine Probe" "$(anzahl "$TMP/belegt-falsch/rclone.log" '^rcat')" 0
belegt_fall belegt-falsches-pw 1 "Ziel belegt, falsches Passwort" \
    OFFSITE_CRYPT_PASSWORT=FalschesPasswort12345 OFFSITE_CRYPT_SALT=MeinLangesSalz47110815

# Standard bei S3 ist anbieter
F=standard; vorbereiten $F
check "S3 ohne --loeschen: Exit 0" "$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes)" 0
check "S3 ohne --loeschen: anbieter, 30 Tage" "$(grep -E '^OFFSITE_(LOESCHEN|AUFBEWAHRUNG_TAGE)=' "$TMP/$F/k/ziel.env")" \
    "OFFSITE_LOESCHEN=anbieter
OFFSITE_AUFBEWAHRUNG_TAGE=30"

# S3 mit server: keine Loeschprobe, Probe wird weggeraeumt
F=s3server; vorbereiten $F
check "S3 server: Exit 0" "$(lauf $F "${S3_ENV[@]}" OFFSITE_LOESCHEN=server -- --yes)" 0
check "S3 server: ziel.env server" "$(grep '^OFFSITE_LOESCHEN=' "$TMP/$F/k/ziel.env")" "OFFSITE_LOESCHEN=server"
check "S3 server: keine Loeschprobe" "$(anzahl "$TMP/$F/rclone.log" 's3-versions')" 0
check "S3 server: Probe weggeraeumt" "$(find "$TMP/$F/z" -path '*/.v' -prune -o -type f -print | wc -l | tr -d ' ')" 0

# ── test_probe_download_abweichend ──────────────────────────────────────────
F=probe; vorbereiten $F
R="$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 FAKE_CAT_ANDERS=1 -- --yes)"
check "Probe abweichend: Exit ≠ 0" "$([ "$R" -ne 0 ] && echo ja || echo nein)" ja
check "Probe abweichend: kein ziel.env" "$(ja test -e "$TMP/$F/k/ziel.env")" nein
check "Probe abweichend: keine rclone.conf" "$(ja test -e "$TMP/$F/k/rclone.conf")" nein
check "Probe abweichend: Meldung" "$(ja grep -q 'Probe' "$TMP/$F/out.log")" ja

# ── test_rclone_ziel_ist_server ─────────────────────────────────────────────
F=onedrive; vorbereiten $F
cat > "$TMP/$F/remote.conf" <<'CONF'
[meinlaufwerk]
type = onedrive
token = {"access_token":"TOKEN-GEHEIM","expiry":"2026-12-07T10:00:00Z"}
drive_id = abc
drive_type = business
CONF
check "rclone-Ziel: Exit 0" "$(lauf $F OFFSITE_REMOTE_KONFIG="$TMP/$F/remote.conf" -- --yes --art rclone)" 0
K="$TMP/$F/k"
check "rclone-Ziel: ziel.env server" "$(grep '^OFFSITE_LOESCHEN=' "$K/ziel.env")" "OFFSITE_LOESCHEN=server"
check "rclone-Ziel: als convoyplan-ziel übernommen" \
    "$(awk '/^\[convoyplan-ziel\]/{d=1;next} /^\[/{d=0} d && /^type/' "$K/rclone.conf")" "type = onedrive"
check "rclone-Ziel: alter Abschnittsname weg" "$(ja grep -q 'meinlaufwerk' "$K/rclone.conf")" nein
check "rclone-Ziel: Token übernommen" "$(ja grep -q 'TOKEN-GEHEIM' "$K/rclone.conf")" ja
check "rclone-Ziel: crypt darüber" \
    "$(awk '/^\[convoyplan-offsite\]/{d=1;next} /^\[/{d=0} d && /^remote/' "$K/rclone.conf")" \
    "remote = convoyplan-ziel:convoyplan/sicherungen"
check "rclone-Ziel: keine Loeschprobe" "$(anzahl "$TMP/$F/rclone.log" 's3-versions')" 0
check "rclone-Ziel: Token nicht in der Ausgabe" "$(ja grep -q 'TOKEN-GEHEIM' "$TMP/$F/out.log")" nein

F=onedrive-anbieter; vorbereiten $F
cp "$TMP/onedrive/remote.conf" "$TMP/$F/remote.conf"
R="$(lauf $F OFFSITE_REMOTE_KONFIG="$TMP/$F/remote.conf" -- --yes --art rclone --loeschen anbieter)"
check "rclone-Ziel mit anbieter: Abbruch" "$R" 2
check "rclone-Ziel mit anbieter: Meldung" "$(ja grep -q 'nur mit S3' "$TMP/$F/out.log")" ja
check "rclone-Ziel mit anbieter: nichts geschrieben" "$(ja test -e "$TMP/$F/k")" nein

F=interaktiv-anbieter; vorbereiten $F
printf 'rclone\n' > "$TMP/$F/tty"
R="$(lauf $F OFFSITE_TTY="$TMP/$F/tty" OFFSITE_LOESCHEN=anbieter --)"
check "interaktiv rclone gewählt, anbieter vorgegeben: Abbruch" "$R" 2
check "interaktiv rclone gewählt, anbieter vorgegeben: Meldung" "$(ja grep -q 'nur mit S3' "$TMP/$F/out.log")" ja
check "interaktiv rclone gewählt, anbieter vorgegeben: nicht überschrieben" "$(ja test -e "$TMP/$F/k/ziel.env")" nein

F=zwei-remotes; vorbereiten $F
printf '[a]\ntype = onedrive\n\n[b]\ntype = drive\n' > "$TMP/$F/remote.conf"
R="$(lauf $F OFFSITE_REMOTE_KONFIG="$TMP/$F/remote.conf" -- --yes --art rclone)"
check "Remote-Konfiguration mit zwei Abschnitten: Abbruch" "$([ "$R" -ne 0 ] && echo ja || echo nein)" ja
check "Remote-Konfiguration mit zwei Abschnitten: Meldung" "$(ja grep -q 'genau ein' "$TMP/$F/out.log")" ja

F=ohne-konfig; vorbereiten $F
R="$(lauf $F -- --yes --art rclone)"
check "rclone-Ziel --yes ohne Konfiguration: Abbruch" "$([ "$R" -ne 0 ] && echo ja || echo nein)" ja
check "rclone-Ziel --yes ohne Konfiguration: nennt OFFSITE_REMOTE_KONFIG" \
    "$(ja grep -q 'OFFSITE_REMOTE_KONFIG' "$TMP/$F/out.log")" ja

# ── test_yes_liest_nie_tty ──────────────────────────────────────────────────
# Das Terminal zeigt ins Leere: jeder Leseversuch scheiterte. setsid nimmt das
# steuernde Terminal, stdin ist /dev/null.
F=yes; vorbereiten $F
if command -v setsid >/dev/null; then
    env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" \
        BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/k" OFFSITE_TTY="$TMP/gibt-es-nicht/tty" \
        "${S3_ENV[@]}" FAKE_SPERRE=1 OFFSITE_YES=1 \
        setsid bash "$INST/scripts/offsite-einrichten.sh" </dev/null >"$TMP/$F/out.log" 2>&1
    check "--yes (OFFSITE_YES=1): ohne Terminal eingerichtet" "$?" 0
    check "--yes: ziel.env geschrieben" "$(ja test -f "$TMP/$F/k/ziel.env")" ja
fi
check "/dev/tty nur an einer Stelle" "$(grep -c '/dev/tty' "$EINRICHTEN")" 1
# Fehlt ein Pflichtwert, bricht --yes ab statt zu fragen
F=yes-fehlt; vorbereiten $F
R="$(lauf $F OFFSITE_TTY="$TMP/gibt-es-nicht/tty" OFFSITE_S3_BUCKET=convoy-sicherung -- --yes --art s3)"
check "--yes ohne Zugang: Abbruch" "$([ "$R" -ne 0 ] && echo ja || echo nein)" ja
check "--yes ohne Zugang: nennt die Variable" "$(ja grep -q 'OFFSITE_S3_ACCESS_KEY' "$TMP/$F/out.log")" ja
check "--yes ohne Zugang: kein Leseversuch" "$(ja grep -q 'gibt-es-nicht' "$TMP/$F/out.log")" nein

# ── test_bestaetigung_falsch ────────────────────────────────────────────────
F=falsch; vorbereiten $F
printf 'xxxx\nyyyy\nzzzz\n' > "$TMP/$F/tty"
R="$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 OFFSITE_TTY="$TMP/$F/tty" OFFSITE_LOESCHEN=anbieter \
    OFFSITE_AUFBEWAHRUNG_TAGE=30 OFFSITE_ART=s3 OFFSITE_CRYPT_PASSWORT=MeinLangesPasswort4711 --)"
check "Bestaetigung falsch: Exit ≠ 0" "$([ "$R" -ne 0 ] && echo ja || echo nein)" ja
check "Bestaetigung falsch: dreimal gefragt" "$(anzahl "$TMP/$F/out.log" 'letzten vier Zeichen')" 3
check "Bestaetigung falsch: kein ziel.env" "$(ja test -e "$TMP/$F/k/ziel.env")" nein
check "Bestaetigung falsch: keine rclone.conf" "$(ja test -e "$TMP/$F/k/rclone.conf")" nein
check "Bestaetigung falsch: Passwort gezeigt" "$(ja grep -q 'MeinLangesPasswort4711' "$TMP/$F/out.log")" ja

F=richtig; vorbereiten $F
printf 'xxxx\n4711\n' > "$TMP/$F/tty"
R="$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 OFFSITE_TTY="$TMP/$F/tty" OFFSITE_LOESCHEN=anbieter \
    OFFSITE_AUFBEWAHRUNG_TAGE=30 OFFSITE_ART=s3 OFFSITE_CRYPT_PASSWORT=MeinLangesPasswort4711 --)"
check "Bestaetigung im zweiten Versuch: Exit 0" "$R" 0
check "Bestaetigung im zweiten Versuch: zweimal gefragt" "$(anzahl "$TMP/$F/out.log" 'letzten vier Zeichen')" 2
check "Bestaetigung im zweiten Versuch: ziel.env" "$(ja test -f "$TMP/$F/k/ziel.env")" ja

# Interaktiv fragt es, was fehlt — der S3-Schlüssel ohne Echo
F=fragen; vorbereiten $F
printf 's3\nhttps://s3.example.test\nconvoy-sicherung\nZUGANG123\nS3GEHEIMNIS-xyz\n\nanbieter\n14\n' > "$TMP/$F/tty"
PW="$(printf 'A%.0s' 1 2 3 4 5 6 7 8 9 10 11 12)WXYZ"
printf 'WXYZ\n' >> "$TMP/$F/tty"
R="$(lauf $F FAKE_SPERRE=1 OFFSITE_TTY="$TMP/$F/tty" OFFSITE_CRYPT_PASSWORT="$PW" --)"
check "interaktiv: Exit 0" "$R" 0
check "interaktiv: Tage aus der Antwort" "$(grep '^OFFSITE_AUFBEWAHRUNG_TAGE=' "$TMP/$F/k/ziel.env")" "OFFSITE_AUFBEWAHRUNG_TAGE=14"
check "interaktiv: Bucket aus der Antwort" \
    "$(awk '/^\[convoyplan-offsite\]/{d=1;next} /^\[/{d=0} d && /^remote/' "$TMP/$F/k/rclone.conf")" \
    "remote = convoyplan-ziel:convoy-sicherung/sicherungen"
check "interaktiv: S3-Schlüssel nicht in der Ausgabe" "$(ja grep -q 'S3GEHEIMNIS' "$TMP/$F/out.log")" nein

# ── test_geheimnis_nicht_in_backup_dir ──────────────────────────────────────
for fall in sperre standard s3server onedrive richtig fragen; do
    check "kein Geheimnis in BACKUP_DIR ($fall)" "$(find "$TMP/$fall/b" -mindepth 1 | wc -l | tr -d ' ')" 0
done
F=inbackup; vorbereiten $F
R="$(env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" \
    BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/b/offsite" "${S3_ENV[@]}" FAKE_SPERRE=1 \
    bash "$INST/scripts/offsite-einrichten.sh" --yes </dev/null >"$TMP/$F/out.log" 2>&1; echo $?)"
check "Konfiguration in BACKUP_DIR: Abbruch" "$R" 2
check "Konfiguration in BACKUP_DIR: nichts angelegt" "$(find "$TMP/$F/b" -mindepth 1 | wc -l | tr -d ' ')" 0
# BACKUP_DIR aus der .env der Installation (SICHERUNG_ZIEL)
mkdir -p "$TMP/$F/inst2/scripts" "$TMP/$F/sich"
cp "$INST/scripts/"* "$TMP/$F/inst2/scripts/"
echo "SICHERUNG_ZIEL=$TMP/$F/inst2/offsite/.." > "$TMP/$F/inst2/.env"
R="$(env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" \
    "${S3_ENV[@]}" FAKE_SPERRE=1 bash "$TMP/$F/inst2/scripts/offsite-einrichten.sh" --yes \
    </dev/null >"$TMP/$F/out2.log" 2>&1; echo $?)"
check "SICHERUNG_ZIEL umfasst offsite/: Abbruch" "$R" 2

# ── Bausteine (Bibliothek) ──────────────────────────────────────────────────
(
    set +e
    # shellcheck source=../offsite-einrichten.sh
    OFFSITE_EINRICHTEN_LIB=1 source "$INST/scripts/offsite-einrichten.sh"
    set +eu
    check "Bibliothek: lädt ohne Wirkung" "$(ls -A "$INST" | tr '\n' ' ')" "scripts "
    check "Image-Pin aus offsite.sh" "$(_rclone_image)" \
        "$(sed -n 's/^RCLONE_IMAGE="\(.*\)"$/\1/p' "$SKRIPTE/offsite.sh")"
    check "Image-Pin hat Digest" "$(_rclone_image | grep -cE '^rclone/rclone:[0-9.]+@sha256:[0-9a-f]{64}$')" 1
    check "Image-Pin nur in offsite.sh (kein Digest hier)" "$(grep -cE '[0-9a-f]{64}' "$EINRICHTEN")" 0
    check "Bucket gültig" "$(ja _bucket_gueltig convoy-sicherung)" ja
    check "Bucket mit Präfix gültig" "$(ja _bucket_gueltig convoy-sicherung/instanz-a)" ja
    check "Bucket mit Leerzeichen ungültig" "$(ja _bucket_gueltig 'a b')" nein
    check "Bucket mit Doppelpunkt ungültig" "$(ja _bucket_gueltig 'a:b')" nein
    check "Endpoint https gültig" "$(ja _endpoint_gueltig https://s3.eu-central-1.ionoscloud.com)" ja
    check "Endpoint leer gültig (AWS)" "$(ja _endpoint_gueltig '')" ja
    check "Endpoint mit Leerzeichen ungültig" "$(ja _endpoint_gueltig 'https://a b')" nein
    check "Schlüssel mit Zeilenumbruch ungültig" "$(ja _wert_gueltig $'abc\ndef')" nein
    check "Schlüssel mit Leerzeichen ungültig" "$(ja _wert_gueltig 'abc def')" nein
    check "Schlüssel gültig" "$(ja _wert_gueltig 'AKIA/abc+def=')" ja
    check "Tage 30 gültig" "$(ja _tage_gueltig 30)" ja
    check "Tage 0 ungültig" "$(ja _tage_gueltig 0)" nein
    check "Tage 030 ungültig" "$(ja _tage_gueltig 030)" nein
    check "Tage abc ungültig" "$(ja _tage_gueltig abc)" nein
    check "crypt-Passwort zu kurz ungültig" "$(ja _crypt_gueltig kurz)" nein
    check "crypt-Passwort gültig" "$(ja _crypt_gueltig MeinLangesPasswort4711)" ja
    G="$(_geheimnis_erzeugen)"
    check "erzeugtes Geheimnis: 32 Zeichen A–Z a–z 0–9" "$(printf '%s' "$G" | grep -cE '^[A-Za-z0-9]{32}$')" 1
    check "erzeugte Geheimnisse verschieden" "$([ "$G" != "$(_geheimnis_erzeugen)" ] && echo ja)" ja
    _optionen_lesen --art ftp >/dev/null 2>&1
    check "--art ftp abgelehnt" "$?" 2
    _optionen_lesen --loeschen immer >/dev/null 2>&1
    check "--loeschen immer abgelehnt" "$?" 2
    OPT_ART=""; OPT_YES=""
    _optionen_lesen --yes --art rclone --tage 7 --dir /x
    check "Optionen gelesen" "$OPT_YES $OPT_ART $OPT_TAGE $OPT_DIR" "1 rclone 7 /x"
    check "Hilfe nennt die Variablen" \
        "$(_hilfe | grep -oE 'OFFSITE_(ART|LOESCHEN|AUFBEWAHRUNG_TAGE|S3_ENDPOINT|S3_BUCKET|S3_ACCESS_KEY|S3_SECRET_KEY|S3_REGION|REMOTE_KONFIG|CRYPT_PASSWORT|CRYPT_SALT|YES|ZIEL|NAME|AKTIV_AB|ANGELEGT_VON|NEU|CRYPT_AUS_BESTAND|MELDUNG_DATEI)' | sort -u | wc -l | tr -d ' ')" 19
    check "Hilfe sagt: --yes bestätigt nicht" "$(_hilfe | grep -c 'nicht bestätigt')" 1
    check "Hilfe empfiehlt COMPLIANCE" "$(_hilfe | grep -c 'COMPLIANCE')" 1
) || FAILED=1

# ── Verdrahtung: docker run mit dem Image aus offsite.sh ───────────────────
# Ohne RCLONE-Haken: eine docker-Attrappe protokolliert und reicht an die
# rclone-Attrappe weiter (stdin eingeschlossen).
cat > "$BIN/docker" <<'DOCKER'
#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_DOCKER_LOG"
shift   # run
img="" argv=()
while [ $# -gt 0 ]; do
    case "$1" in
        --rm|-i|-it|-t) shift ;;
        -v|-e|--user) shift 2 ;;
        rclone/rclone:*) img="$1"; shift; argv=("$@"); break ;;
        *) shift ;;
    esac
done
[ -n "$img" ] || exit 99
RCLONE_CONFIG="$FAKE_KONF" exec "$FAKE_RCLONE" "${argv[@]}"
DOCKER
chmod +x "$BIN/docker"
F=docker; vorbereiten $F
env PATH="$BIN:$PATH" FAKE_RCLONE="$BIN/rclone-attrappe" FAKE_DOCKER_LOG="$TMP/$F/docker.log" \
    FAKE_KONF="$TMP/$F/k/rclone.conf.neu" FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" \
    BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/k" "${S3_ENV[@]}" FAKE_SPERRE=1 \
    bash "$INST/scripts/offsite-einrichten.sh" --yes </dev/null >"$TMP/$F/out.log" 2>&1
check "docker: Exit 0" "$?" 0
IMG="$(sed -n 's/^RCLONE_IMAGE="\(.*\)"$/\1/p' "$SKRIPTE/offsite.sh")"
check "docker: obscure über stdin, ohne Mount mit dem Image aus offsite.sh" \
    "$(anzahl "$TMP/$F/docker.log" "^docker run --rm -i $IMG obscure -$")" 2
check "docker: Probe mit Konfiguration, Sicherungen nicht gemountet" \
    "$(anzahl "$TMP/$F/docker.log" "^docker run --rm -i -v $TMP/$F/k:/config/rclone:rw -e RCLONE_CONFIG=/config/rclone/rclone.conf.neu $IMG rcat convoyplan-ziel:convoy-sicherung/.probe/")" 1
check "docker: BACKUP_DIR nie gemountet" "$(ja grep -q "$TMP/$F/b" "$TMP/$F/docker.log")" nein
check "docker: Geheimnisse nie in den Argumenten" "$(ja grep -qE 'S3GEHEIMNIS|ZUGANG123' "$TMP/$F/docker.log")" nein

# Interaktiv ohne Remote-Konfiguration: rclone config im Container, eigene Datei
F=config; vorbereiten $F
printf 'rclone\n\n' > "$TMP/$F/tty"
env PATH="$BIN:$PATH" FAKE_RCLONE="$BIN/rclone-attrappe" FAKE_DOCKER_LOG="$TMP/$F/docker.log" \
    FAKE_KONF="$TMP/$F/k/rclone.conf.neu" FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" \
    BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/k" OFFSITE_TTY="$TMP/$F/tty" \
    bash "$INST/scripts/offsite-einrichten.sh" </dev/null >"$TMP/$F/out.log" 2>&1
check "rclone config: interaktiv im Container, eigene Datei, eigener Benutzer" \
    "$(grep -c "^docker run --rm -it --user [0-9]*:[0-9]* -e HOME=/tmp -v $TMP/$F/k:/config/rclone:rw -e RCLONE_CONFIG=/config/rclone/ziel-einrichten.conf $IMG config$" "$TMP/$F/docker.log")" 1
check "rclone config: Hinweis auf rclone authorize" "$(ja grep -q 'rclone authorize' "$TMP/$F/out.log")" ja
check "rclone config: ohne angelegtes Remote Abbruch, nichts bleibt" \
    "$(ls -A "$TMP/$F/k" 2>/dev/null | grep -v '^$' | wc -l | tr -d ' ')" 0

# ── test_s3_loeschprobe_netzfehler_ist_nicht_schluessig ───────────────────
# Ein Zeitüberlauf beim endgültigen Löschen ist keine Sperre, auch wenn die Version
# danach noch gelistet wird; ebenso ein 503 des Anbieters.
for netz in "dial tcp 10.0.0.1:443: i/o timeout" "SlowDown: Please reduce your request rate. status code: 503"; do
    F=netz; rm -rf "$TMP/$F"; vorbereiten $F
    check "Löschprobe Netzfehler ($netz): Abbruch" \
        "$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 FAKE_LOESCH_NETZ="$netz" -- --yes --art s3 --loeschen anbieter)" 1
    check "Löschprobe Netzfehler: nichts gespeichert" "$(ls -A "$TMP/$F/k" | tr '\n' ' ')" ""
    check "Löschprobe Netzfehler: nicht als Sperre gemeldet" "$(ja grep -q 'lehnt das endgültige Löschen' "$TMP/$F/out.log")" nein
    check "Löschprobe Netzfehler: Grund genannt" "$(ja grep -q 'Netz- oder Serverfehler, nicht an einer Sperre' "$TMP/$F/out.log")" ja
done

# ── Ablage je Ziel (ziele/<id>), wartende Änderung, Umzug, Meldungscodes ────
# Ohne OFFSITE_KONFIG_DIR: die Ablage ergibt sich aus der Installation (--dir).
lauf_inst() {   # lauf_inst <fall> [env…] -- [optionen…] — Installation unter $TMP/<fall>/i
    local fall="$1"; shift
    local envs=()
    while [ $# -gt 0 ] && [ "$1" != -- ]; do envs+=("$1"); shift; done
    [ "${1:-}" = -- ] && shift
    env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" FAKE_ZIEL="$TMP/$fall/z" \
        FAKE_LOG="$TMP/$fall/rclone.log" BACKUP_DIR="$TMP/$fall/b" "${envs[@]}" \
        bash "$INST/scripts/offsite-einrichten.sh" --dir "$TMP/$fall/i" "$@" \
        </dev/null >"$TMP/$fall/out.log" 2>&1
    echo $?
}
meldung() { cat "$TMP/$1/meldung" 2>/dev/null; }

# test_ziel_ablage
F=ziel-ablage; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "Ziel: Exit 0" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --ziel z1 --name "Büro S3" \
    --aktiv-ab 2026-12-10T08:00:00Z --angelegt-von admin@example.test --meldung-datei "$TMP/$F/meldung")" 0
Z="$TMP/$F/i/offsite/ziele/z1"
check "Ziel: Dateien" "$(ls -A "$Z" | tr '\n' ' ')" "rclone.conf ziel.env "
check "Ziel: Verzeichnis 700" "$(rechte "$Z")" 700
check "Ziel: ziele/ und offsite/ 700" "$(rechte "$TMP/$F/i/offsite/ziele") $(rechte "$TMP/$F/i/offsite")" "700 700"
check "Ziel: rclone.conf 600" "$(rechte "$Z/rclone.conf")" 600
check "Ziel: ziel.env 600" "$(rechte "$Z/ziel.env")" 600
check "Ziel: AKTIV_AB" "$(grep '^OFFSITE_AKTIV_AB=' "$Z/ziel.env")" "OFFSITE_AKTIV_AB=2026-12-10T08:00:00Z"
check "Ziel: NAME" "$(grep '^OFFSITE_NAME=' "$Z/ziel.env")" "OFFSITE_NAME=Büro S3"
check "Ziel: ART" "$(grep '^OFFSITE_ART=' "$Z/ziel.env")" "OFFSITE_ART=s3"
check "Ziel: ANGELEGT_VON" "$(grep '^OFFSITE_ANGELEGT_VON=' "$Z/ziel.env")" "OFFSITE_ANGELEGT_VON=admin@example.test"
check "Ziel: nicht pausiert" "$(grep '^OFFSITE_PAUSIERT=' "$Z/ziel.env")" "OFFSITE_PAUSIERT=0"
check "Ziel: kein offsite.env" "$(ja test -e "$TMP/$F/i/offsite/offsite.env")" nein
check "Ziel: Schlusstext nennt den Zeitpunkt" "$(ja grep -q 'wirksam ab 2026-12-10T08:00:00Z' "$TMP/$F/out.log")" ja
check "Ziel: Meldung ok" "$(meldung $F)" ok

# test_ohne_ziel_ist_standard_sofort
F=ziel-standard; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "Standard: Exit 0" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes)" 0
check "Standard: ziele/standard" "$(ls -A "$TMP/$F/i/offsite/ziele")" standard
check "Standard: AKTIV_AB leer" "$(grep '^OFFSITE_AKTIV_AB=' "$TMP/$F/i/offsite/ziele/standard/ziel.env")" "OFFSITE_AKTIV_AB="
check "Standard: NAME Standard" "$(grep '^OFFSITE_NAME=' "$TMP/$F/i/offsite/ziele/standard/ziel.env")" "OFFSITE_NAME=Standard"
check "Standard: ohne Zeitpunkt kein 'wirksam ab'" "$(ja grep -q 'wirksam ab' "$TMP/$F/out.log")" nein

# test_alte_ablage_wird_umgezogen
F=umzug; vorbereiten $F; mkdir -p "$TMP/$F/i/offsite"
chmod 755 "$TMP/$F/i/offsite"
printf '[convoyplan-ziel]\ntype = s3\naccess_key_id = ALT\n\n[convoyplan-offsite]\ntype = crypt\n' > "$TMP/$F/i/offsite/rclone.conf"
printf 'OFFSITE_LOESCHEN=anbieter\nOFFSITE_AUFBEWAHRUNG_TAGE=60\n' > "$TMP/$F/i/offsite/offsite.env"
check "Umzug: Exit 0" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --ziel z2)" 0
O="$TMP/$F/i/offsite"
check "Umzug: alte Dateien weg" "$(ls -A "$O" | tr '\n' ' ')" "ziele "
check "Umzug: standard und z2" "$(ls -A "$O/ziele" | tr '\n' ' ')" "standard z2 "
check "Umzug: LOESCHEN der alten" "$(grep '^OFFSITE_LOESCHEN=' "$O/ziele/standard/ziel.env")" "OFFSITE_LOESCHEN=anbieter"
check "Umzug: Tage der alten" "$(grep '^OFFSITE_AUFBEWAHRUNG_TAGE=' "$O/ziele/standard/ziel.env")" "OFFSITE_AUFBEWAHRUNG_TAGE=60"
check "Umzug: NAME Standard" "$(grep '^OFFSITE_NAME=' "$O/ziele/standard/ziel.env")" "OFFSITE_NAME=Standard"
check "Umzug: ART s3 aus dem Typ des Ziel-Remotes" "$(grep '^OFFSITE_ART=' "$O/ziele/standard/ziel.env")" "OFFSITE_ART=s3"
check "Umzug: rclone.conf mitgenommen" "$(ja grep -q 'access_key_id = ALT' "$O/ziele/standard/rclone.conf")" ja
check "Umzug: Rechte" "$(rechte "$O") $(rechte "$O/ziele/standard") $(rechte "$O/ziele/standard/rclone.conf") $(rechte "$O/ziele/standard/ziel.env")" "700 700 600 600"
check "Umzug: kein Staging-Rest" "$(ls -A "$O/ziele" | grep -c '^\.')" 0
# Typ ≠ s3 wird rclone; ohne Wirkung, wenn standard schon da ist
F=umzug-onedrive; vorbereiten $F; mkdir -p "$TMP/$F/i/offsite"
printf '[convoyplan-ziel]\ntype = onedrive\ntoken = GEHEIM\n' > "$TMP/$F/i/offsite/rclone.conf"
printf 'OFFSITE_LOESCHEN=server\nOFFSITE_AUFBEWAHRUNG_TAGE=30\n' > "$TMP/$F/i/offsite/offsite.env"
(
    set +e; OFFSITE_EINRICHTEN_LIB=1 source "$INST/scripts/offsite-einrichten.sh"; set +eu
    _alte_ablage_umziehen "$TMP/$F/i"
    check "Umzug (Bibliothek): ART rclone bei onedrive" \
        "$(grep '^OFFSITE_ART=' "$TMP/$F/i/offsite/ziele/standard/ziel.env")" "OFFSITE_ART=rclone"
    printf 'OFFSITE_LOESCHEN=anbieter\n' > "$TMP/$F/i/offsite/offsite.env"
    _alte_ablage_umziehen "$TMP/$F/i"
    check "Umzug (Bibliothek): standard schon da — nichts angefasst" \
        "$(ja test -e "$TMP/$F/i/offsite/offsite.env") $(grep -c 'anbieter' "$TMP/$F/i/offsite/ziele/standard/ziel.env")" "ja 0"
) || FAILED=1

# test_ziel_vorhanden_bricht_ab
F=vorhanden; vorbereiten $F; mkdir -p "$TMP/$F/i/offsite/ziele/z1"
echo "OFFSITE_NAME=Alt" > "$TMP/$F/i/offsite/ziele/z1/ziel.env"
check "vorhanden: Exit 1" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --ziel z1 --meldung-datei "$TMP/$F/meldung")" 1
check "vorhanden: Meldungscode" "$(meldung $F)" vorhanden
check "vorhanden: nichts geändert" "$(ls -A "$TMP/$F/i/offsite/ziele/z1" | tr '\n' ' ')/$(cat "$TMP/$F/i/offsite/ziele/z1/ziel.env")" "ziel.env /OFFSITE_NAME=Alt"
check "vorhanden: nichts am Ziel angefasst" "$(anzahl "$TMP/$F/rclone.log" '.')" 0
# --neu: Ziel fehlt bzw. neu/ liegt schon
F=neu-fehlt; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "--neu ohne Ziel: Abbruch" "$([ "$(lauf_inst $F "${S3_ENV[@]}" -- --yes --ziel z1 --neu --meldung-datei "$TMP/$F/meldung")" -ne 0 ] && echo ja)" ja
check "--neu ohne Ziel: Code eingabe" "$(meldung $F)" eingabe
check "--neu ohne Ziel: nichts angelegt" "$(ja test -e "$TMP/$F/i/offsite/ziele/z1")" nein
F=neu-liegt; vorbereiten $F; mkdir -p "$TMP/$F/i/offsite/ziele/z1/neu"
echo "OFFSITE_NAME=Alt" > "$TMP/$F/i/offsite/ziele/z1/ziel.env"; : > "$TMP/$F/i/offsite/ziele/z1/rclone.conf"
check "--neu mit vorhandenem neu/: Exit 1" "$(lauf_inst $F "${S3_ENV[@]}" -- --yes --ziel z1 --neu --meldung-datei "$TMP/$F/meldung")" 1
check "--neu mit vorhandenem neu/: Code vorhanden" "$(meldung $F)" vorhanden

# test_neu_mit_crypt_aus_bestand
F=neu; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "Bestand: erstes Ziel" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --ziel z1 --name Erstes --angelegt-von alt@example.test)" 0
Z="$TMP/$F/i/offsite/ziele/z1"
sed -i 's/^OFFSITE_PAUSIERT=0$/OFFSITE_PAUSIERT=1/' "$Z/ziel.env"
cp "$Z/rclone.conf" "$TMP/$F/alt.conf"
: > "$TMP/$F/rclone.log"
check "Bestand: --neu --crypt-aus-bestand" "$(lauf_inst $F OFFSITE_S3_ENDPOINT=https://s3.example.test OFFSITE_S3_BUCKET=convoy-sicherung \
    OFFSITE_S3_ACCESS_KEY=ZUGANG999 OFFSITE_S3_SECRET_KEY=NEUESGEHEIMNIS-abc FAKE_SPERRE=1 \
    FAKE_ALT_PW=- FAKE_ALT_SALT=- -- --yes --ziel z1 --neu --crypt-aus-bestand --meldung-datei "$TMP/$F/meldung")" 0
N="$Z/neu"
sektion() { awk -v s="[$2]" '$0==s{d=1;next} /^\[/{d=0} d && /^(password|password2) /' "$1"; }
check "Bestand: password/password2 byte-gleich" "$(sektion "$N/rclone.conf" convoyplan-offsite)" "$(sektion "$TMP/$F/alt.conf" convoyplan-offsite)"
check "Bestand: beide Zeilen da" "$(sektion "$N/rclone.conf" convoyplan-offsite | wc -l | tr -d ' ')" 2
check "Bestand: neues Secret" "$(ja grep -q 'secret_access_key = NEUESGEHEIMNIS-abc' "$N/rclone.conf")" ja
check "Bestand: altes Secret nicht übernommen" "$(ja grep -q 'S3GEHEIMNIS-xyz' "$N/rclone.conf")" nein
check "Bestand: obscure nie aufgerufen" "$(anzahl "$TMP/$F/rclone.log" '^obscure')" 0
check "Bestand: kein Schlüsselblock auf stdout" "$(ja grep -qE 'crypt-Passwort|crypt-Salt|^\[convoyplan-offsite\]' "$TMP/$F/out.log")" nein
check "Bestand: alte Ablage unverändert" "$(ja cmp -s "$Z/rclone.conf" "$TMP/$F/alt.conf")" ja
check "Bestand: neu/ Dateien" "$(ls -A "$N" | tr '\n' ' ')" "rclone.conf ziel.env "
check "Bestand: neu/ Rechte" "$(rechte "$N") $(rechte "$N/rclone.conf") $(rechte "$N/ziel.env")" "700 600 600"
check "Bestand: Pause und Name bleiben" "$(grep -E '^OFFSITE_(PAUSIERT|NAME|ANGELEGT_VON)=' "$N/ziel.env" | tr '\n' ' ')" \
    "OFFSITE_NAME=Erstes OFFSITE_PAUSIERT=1 OFFSITE_ANGELEGT_VON=alt@example.test "
check "Bestand: Meldung ok" "$(meldung $F)" ok
# Ziel belegt: der geerbte crypt muss die vorhandenen Namen entschlüsseln
PWA=MeinLangesPasswort4711; SALZA=MeinLangesSalz47110815
bestand_belegt() {   # bestand_belegt <fall> <FAKE_ALT_PW> <FAKE_ALT_SALT> — Exit-Code des --neu-Laufs
    local f="$1"; vorbereiten "$f"; mkdir -p "$TMP/$f/i"
    lauf_inst "$f" "${S3_ENV[@]}" FAKE_SPERRE=1 OFFSITE_CRYPT_PASSWORT=$PWA OFFSITE_CRYPT_SALT=$SALZA \
        -- --yes --ziel z1 >/dev/null
    mkdir -p "$TMP/$f/z/convoyplan-ziel/convoy-sicherung/sicherungen/ALT"
    cp -a "$TMP/$f/i/offsite/ziele/z1" "$TMP/$f/vorher"
    : > "$TMP/$f/rclone.log"
    lauf_inst "$f" "${S3_ENV[@]}" FAKE_SPERRE=1 FAKE_ALT_PW="$2" FAKE_ALT_SALT="$3" \
        -- --yes --ziel z1 --neu --crypt-aus-bestand --meldung-datei "$TMP/$f/meldung"
}
F=neu-belegt-passt
check "Bestand, Ziel belegt, Schlüssel passt: Exit 0" "$(bestand_belegt $F $PWA $SALZA)" 0
check "Bestand, Ziel belegt, Schlüssel passt: Code ok" "$(meldung $F)" ok
check "Bestand, Ziel belegt, Schlüssel passt: neu/ geschrieben" \
    "$(ls -A "$TMP/$F/i/offsite/ziele/z1/neu" | tr '\n' ' ')" "rclone.conf ziel.env "
check "Bestand, Ziel belegt, Schlüssel passt: über crypt gelesen" "$(anzahl "$TMP/$F/rclone.log" '^lsf .*convoyplan-offsite:')" 2
F=neu-belegt-falsch
check "Bestand, Ziel belegt, Schlüssel passt nicht: Exit 1" "$(bestand_belegt $F FalschesPasswort12345 $SALZA)" 1
check "Bestand, Ziel belegt, Schlüssel passt nicht: Code" "$(meldung $F)" crypt_passt_nicht
check "Bestand, Ziel belegt, Schlüssel passt nicht: kein neu/" "$(ja test -e "$TMP/$F/i/offsite/ziele/z1/neu")" nein
check "Bestand, Ziel belegt, Schlüssel passt nicht: Ziel unverändert" \
    "$(ja diff -r "$TMP/$F/vorher" "$TMP/$F/i/offsite/ziele/z1")" ja
check "Bestand, Ziel belegt, Schlüssel passt nicht: keine Probe hochgeladen" "$(anzahl "$TMP/$F/rclone.log" '^rcat')" 0
# Ohne vorhandene Schlüssel ist --crypt-aus-bestand ein Eingabefehler
F=neu-ohne; vorbereiten $F; mkdir -p "$TMP/$F/i/offsite/ziele/z1"; echo "OFFSITE_NAME=x" > "$TMP/$F/i/offsite/ziele/z1/ziel.env"
check "Bestand ohne rclone.conf: Exit 2" "$(lauf_inst $F "${S3_ENV[@]}" -- --yes --ziel z1 --neu --crypt-aus-bestand --meldung-datei "$TMP/$F/meldung")" 2
check "Bestand ohne rclone.conf: Code eingabe" "$(meldung $F)" eingabe

# test_meldung_codes
F=code-probe; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 FAKE_CAT_ANDERS=1 -- --yes --meldung-datei "$TMP/$F/meldung" >/dev/null
check "Code: probe" "$(meldung $F)" probe
check "Code: eine Zeile" "$(wc -l < "$TMP/$F/meldung" | tr -d ' ')" 1
F=code-sperre; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=0 -- --yes --meldung-datei "$TMP/$F/meldung" >/dev/null
check "Code: loeschprobe_keine_sperre" "$(meldung $F)" loeschprobe_keine_sperre
F=code-unschluessig; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 FAKE_LSF_FEHLER=1 -- --yes --meldung-datei "$TMP/$F/meldung" >/dev/null
check "Code: loeschprobe_unschluessig" "$(meldung $F)" loeschprobe_unschluessig
F=code-belegt; vorbereiten $F; mkdir -p "$TMP/$F/i" "$TMP/$F/z/convoyplan-ziel/convoy-sicherung/sicherungen/ALT"
lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --meldung-datei "$TMP/$F/meldung" >/dev/null
check "Code: ziel_belegt" "$(meldung $F)" ziel_belegt
F=code-passt; vorbereiten $F; mkdir -p "$TMP/$F/i" "$TMP/$F/z/convoyplan-ziel/convoy-sicherung/sicherungen/ALT"
lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 "${ALT[@]}" OFFSITE_CRYPT_PASSWORT=FalschesPasswort12345 \
    OFFSITE_CRYPT_SALT=MeinLangesSalz47110815 -- --yes --meldung-datei "$TMP/$F/meldung" >/dev/null
check "Code: crypt_passt_nicht" "$(meldung $F)" crypt_passt_nicht
F=code-lesbar; vorbereiten $F; mkdir -p "$TMP/$F/i"
printf '#!/usr/bin/env bash\nexit 1\n' > "$TMP/$F/kaputt"; chmod +x "$TMP/$F/kaputt"
env PATH="$BIN:$PATH" RCLONE="$TMP/$F/kaputt" FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" BACKUP_DIR="$TMP/$F/b" \
    "${S3_ENV[@]}" bash "$INST/scripts/offsite-einrichten.sh" --dir "$TMP/$F/i" --yes --meldung-datei "$TMP/$F/meldung" </dev/null >/dev/null 2>&1
check "Code: rclone obscure kaputt (Image/rclone)" "$(meldung $F)" rclone_image
F=code-eingabe; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F -- --yes --ziel "GROSS" --meldung-datei "$TMP/$F/meldung" >/dev/null
check "Code: eingabe (ungültige Ziel-ID)" "$(meldung $F)" eingabe
lauf_inst $F "${S3_ENV[@]}" -- --yes --aktiv-ab gestern --meldung-datei "$TMP/$F/meldung" >/dev/null
check "Code: eingabe (ungültiger Zeitpunkt)" "$(meldung $F)" eingabe
# Name: 80 Zeichen mit Umlauten (mehr als 80 Bytes) gelten, 81 nicht
N80="$(printf 'ä%.0s' $(seq 80))"; N81="${N80}ä"
F=name-80; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "Name mit 80 Zeichen (Umlaute): Exit 0" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --name "$N80")" 0
check "Name mit 80 Zeichen: unverändert gespeichert" "$(sed -n 's/^OFFSITE_NAME=//p' "$TMP/$F/i/offsite/ziele/standard/ziel.env")" "$N80"
F=name-81; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "Name mit 81 Zeichen: Exit 2" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --name "$N81")" 2
# Erfolg und Misserfolg: nie ein Wert in der Datei
for fall in ziel-ablage code-probe code-belegt neu; do
    check "Meldung ($fall): nur ein Wort aus der Liste" \
        "$(grep -cxE 'ok|eingabe|vorhanden|ziel_unlesbar|ziel_belegt|crypt_passt_nicht|probe|loeschprobe_keine_sperre|loeschprobe_unschluessig|hostkey|rclone_image' "$TMP/$fall/meldung")" 1
    check "Meldung ($fall): ohne Secret" "$(ja grep -qE 'S3GEHEIMNIS|NEUESGEHEIMNIS|ZUGANG' "$TMP/$fall/meldung")" nein
done
# --yes liest weder mit --ziel noch mit --neu vom Terminal
check "Hilfe nennt --ziel, --neu, --crypt-aus-bestand, --meldung-datei" \
    "$(bash "$EINRICHTEN" --help | grep -cE -- '--ziel|--neu|--crypt-aus-bestand|--meldung-datei|--aktiv-ab|--angelegt-von|--name')" 7

# ── WebDAV, SFTP, OneDrive, Löschprobe allein ───────────────────────────────
# Attrappen für ssh-keyscan und ssh-keygen (Testhaken SSH_KEYSCAN, SSH_KEYGEN): auf dem
# Prüfrechner gibt es ssh-keygen nicht überall. keyscan schreibt wie das Original auf
# stdout (Schlüssel) und stderr (Kommentare); FAKE_KEYSCAN_LEER=1 = Server antwortet nicht.
cat > "$BIN/ssh-keyscan-attrappe" <<'ATTRAPPE'
#!/usr/bin/env bash
echo "keyscan $*" >> "$FAKE_LOG"
echo "# sftp.example.test:22 SSH-2.0-Attrappe" >&2
[ -z "${FAKE_KEYSCAN_LEER:-}" ] || exit 1
echo "[sftp.example.test]:2222 ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQDattrappeRSA"
echo "[sftp.example.test]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIattrappeED25519"
echo "böse Zeile ; rm -rf / ssh-rsa AAAA"
ATTRAPPE
cat > "$BIN/ssh-keygen-attrappe" <<'ATTRAPPE'
#!/usr/bin/env bash
# ssh-keygen -lf DATEI: "<bits> SHA256:<…> <host> (<Typ>)" je Zeile; der Abdruck folgt dem Schlüsseltext.
[ "$1" = "-lf" ] || exit 2
while read -r host typ schluessel; do
    abdruck="$(printf '%s' "$schluessel" | sha256sum | cut -c1-43)"
    case "$typ" in
        ssh-rsa) art=RSA ;;
        ssh-ed25519) art=ED25519 ;;
        *) art=X ;;
    esac
    echo "256 SHA256:$abdruck $host ($art)"
done < "$2"
ATTRAPPE
chmod +x "$BIN/ssh-keyscan-attrappe" "$BIN/ssh-keygen-attrappe"
SSH_ENV=(SSH_KEYSCAN="$BIN/ssh-keyscan-attrappe" SSH_KEYGEN="$BIN/ssh-keygen-attrappe")
abschnitt() { awk -v s="[$2]" '$0==s{d=1;next} /^\[/{d=0} d' "$1"; }   # abschnitt DATEI NAME

# test_webdav_konfiguration
F=webdav; vorbereiten $F; mkdir -p "$TMP/$F/i"
WPASS='pa ss"wort-GEHEIM'
check "WebDAV: Exit 0" "$(lauf_inst $F OFFSITE_WEBDAV_URL=https://cloud.example.test/remote.php/dav/files/max \
    OFFSITE_WEBDAV_PASS="$WPASS" -- --yes --art webdav --ziel dav1 --webdav-vendor nextcloud \
    --webdav-user "max muster" --tage 20 --meldung-datei "$TMP/$F/meldung")" 0
Z="$TMP/$F/i/offsite/ziele/dav1"
check "WebDAV: Dateien" "$(ls -A "$Z" | tr '\n' ' ')" "rclone.conf ziel.env "
check "WebDAV: Typ, Adresse, vendor, user" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel | grep -E '^(type|url|vendor|user) ')" \
    "type = webdav
url = https://cloud.example.test/remote.php/dav/files/max
vendor = nextcloud
user = max muster"
OBS="$(abschnitt "$Z/rclone.conf" convoyplan-ziel | sed -n 's/^pass = obs-//p')"
check "WebDAV: pass verschleiert, Leerzeichen und \" unverändert über stdin" "$(printf '%s' "$OBS" | base64 -d)" "$WPASS"
check "WebDAV: Passwort nie im Klartext in der Konfiguration" "$(ja enthaelt "$Z/rclone.conf" "GEHEIM")" nein
check "WebDAV: Passwort nie in rclone-Argumenten" "$(ja grep -q 'GEHEIM' "$TMP/$F/rclone.log")" nein
check "WebDAV: Passwort nie in der Ausgabe" "$(ja grep -q 'GEHEIM' "$TMP/$F/out.log")" nein
check "WebDAV: obscure nur mit - (stdin)" "$(grep -c '^obscure' "$TMP/$F/rclone.log")" 3
check "WebDAV: obscure ohne weiteres Argument" "$(grep '^obscure' "$TMP/$F/rclone.log" | grep -vc '^obscure - (')" 0
check "WebDAV: crypt über convoyplan/" "$(abschnitt "$Z/rclone.conf" convoyplan-offsite | grep '^remote ')" "remote = convoyplan-ziel:convoyplan/sicherungen"
check "WebDAV: Probe unter convoyplan/.probe" "$(anzahl "$TMP/$F/rclone.log" '^rcat convoyplan-ziel:convoyplan/.probe/')" 1
check "WebDAV: ziel.env Art und Löschen" "$(grep -E '^OFFSITE_(ART|LOESCHEN)=' "$Z/ziel.env")" "OFFSITE_ART=webdav
OFFSITE_LOESCHEN=server"
check "WebDAV: kein Host-Key" "$(ja grep -q '^OFFSITE_HOSTKEY=' "$Z/ziel.env")" nein
check "WebDAV: Code ok" "$(meldung $F)" ok
F=webdav-ungueltig; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "WebDAV: http:// abgelehnt (Exit 2)" "$(lauf_inst $F OFFSITE_WEBDAV_URL=http://cloud.example.test OFFSITE_WEBDAV_PASS=x -- --yes --art webdav --webdav-user u)" 2
check "WebDAV: Anbieter ungültig (Exit 2)" "$(lauf_inst $F OFFSITE_WEBDAV_URL=https://cloud.example.test OFFSITE_WEBDAV_PASS=x -- --yes --art webdav --webdav-user u --webdav-vendor sharepoint)" 2
check "WebDAV: ohne Passwort mit --yes (Exit 1)" "$(lauf_inst $F OFFSITE_WEBDAV_URL=https://cloud.example.test -- --yes --art webdav --webdav-user u)" 1

# test_sftp_mit_schluessel_und_hostkey
# openssh-key-v1: Magie, Länge+Name der Chiffre (none = unverschlüsselt), dann Füllbytes.
openssh_pem() {   # openssh_pem <chiffre> — Name und Länge als 4 Byte big endian
    local c="$1" n
    n=${#c}
    { printf 'openssh-key-v1\0'; printf "\\x00\\x00\\x00\\x$(printf %02x "$n")"; printf '%s' "$c"; printf 'FUELLBYTES-0123456789'; } \
        | base64 -w0 | fold -w 70 | { printf -- '-----BEGIN OPENSSH PRIVATE KEY-----\n'; cat; printf -- '\n-----END OPENSSH PRIVATE KEY-----\n'; }
}
PEM="$(openssh_pem none)"$'\n'
PEM_KOERPER="$(printf '%s\n' "$PEM" | sed '1d;$d' | head -n 1)"
KEY_B64="$(printf '%s' "$PEM" | base64 -w0)"
F=sftp-key; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "SFTP mit Schlüssel: Exit 0" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_KEY_B64="$KEY_B64" -- --yes --art sftp --ziel s1 \
    --sftp-host sftp.example.test --sftp-port 2222 --sftp-user backup --sftp-pfad /srv/convoyplan --meldung-datei "$TMP/$F/meldung")" 0
Z="$TMP/$F/i/offsite/ziele/s1"
check "SFTP: Dateien" "$(ls -A "$Z" | tr '\n' ' ')" "known_hosts rclone.conf ziel.env "
check "SFTP: known_hosts 600" "$(rechte "$Z/known_hosts")" 600
check "SFTP: nur gültige Schlüsselzeilen in known_hosts" "$(wc -l < "$Z/known_hosts" | tr -d ' ')" 2
check "SFTP: keyscan mit Port und Host" "$(grep -c '^keyscan .*-p 2222 sftp.example.test$' "$TMP/$F/rclone.log")" 1
check "SFTP: Abschnitt" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel | grep -vE '^(key_pem|pass) ')" "type = sftp
host = sftp.example.test
port = 2222
user = backup
known_hosts_file = /config/rclone/known_hosts"
KP="$(abschnitt "$Z/rclone.conf" convoyplan-ziel | grep '^key_pem = ')"
check "SFTP: key_pem einzeilig mit \\n-Escapes" "$KP" "key_pem = -----BEGIN OPENSSH PRIVATE KEY-----\\n$PEM_KOERPER\\n-----END OPENSSH PRIVATE KEY-----\\n"
check "SFTP: Schlüsseltext nicht zeilenweise in der Konfiguration" "$(grep -cx "$PEM_KOERPER" "$Z/rclone.conf")" 0
check "SFTP: ohne Passwort kein pass" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel | grep -c '^pass ')" 0
check "SFTP: Schlüssel nie auf stdout/stderr" "$(ja grep -qF -e "$PEM_KOERPER" -e "PRIVATE KEY" -e "$KEY_B64" "$TMP/$F/out.log")" nein
check "SFTP: Schlüssel nie in rclone-Argumenten" "$(ja grep -qF -e "$PEM_KOERPER" -e "$KEY_B64" "$TMP/$F/rclone.log")" nein
HK="$(sed -n 's/^OFFSITE_HOSTKEY=//p' "$Z/ziel.env")"
check "SFTP: ziel.env hat OFFSITE_HOSTKEY=SHA256:…" "$(printf '%s\n' "$HK" | grep -cE '^SHA256:[A-Za-z0-9+/]{43}$')" 1
check "SFTP: Fingerabdruck ist der des ed25519-Schlüssels" "$HK" "SHA256:$(printf '%s' AAAAC3NzaC1lZDI1NTE5AAAAIattrappeED25519 | sha256sum | cut -c1-43)"
check "SFTP: stdout nennt Host-Key" "$(grep -c "^Host-Key: $HK\$" "$TMP/$F/out.log")" 1
check "SFTP: ziel.env Art" "$(grep '^OFFSITE_ART=' "$Z/ziel.env")" "OFFSITE_ART=sftp"
check "SFTP: crypt über den Pfad" "$(abschnitt "$Z/rclone.conf" convoyplan-offsite | grep '^remote ')" "remote = convoyplan-ziel:/srv/convoyplan/sicherungen"
check "SFTP: Code ok" "$(meldung $F)" ok
# Vorgaben und Passwort
F=sftp-pass; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "SFTP mit Passwort: Exit 0" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS='ss h"pw GEHEIM' -- --yes --art sftp --ziel s2 \
    --sftp-host sftp.example.test --sftp-user backup)" 0
Z="$TMP/$F/i/offsite/ziele/s2"
check "SFTP: Vorgabe Port 22 und Pfad convoyplan" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel | grep -E '^port ')|$(abschnitt "$Z/rclone.conf" convoyplan-offsite | grep '^remote ')" \
    "port = 22|remote = convoyplan-ziel:convoyplan/sicherungen"
check "SFTP: Passwort verschleiert, unverändert" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel | sed -n 's/^pass = obs-//p' | base64 -d)" 'ss h"pw GEHEIM'
check "SFTP: ohne Schlüssel kein key_pem" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel | grep -c '^key_pem')" 0
check "SFTP: Passwort nie in Ausgabe und Argumenten" "$(ja grep -q 'GEHEIM' "$TMP/$F/out.log" "$TMP/$F/rclone.log")" nein
# Eingaben
F=sftp-eingabe; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "SFTP: Host mit - am Anfang (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --art sftp --sftp-host -oProxyCommand=x --sftp-user u)" 2
check "SFTP: Port 70000 (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --art sftp --sftp-host h.example.test --sftp-port 70000 --sftp-user u)" 2
check "SFTP: Pfad mit .. (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --art sftp --sftp-host h.example.test --sftp-user u --sftp-pfad ../x)" 2
check "SFTP: Passwort und Schlüssel zugleich (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x OFFSITE_SFTP_KEY_B64="$KEY_B64" -- --yes --art sftp --sftp-host h.example.test --sftp-user u)" 2
check "SFTP: Schlüssel ohne PEM (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_KEY_B64="$(printf 'kein schluessel' | base64 -w0)" -- --yes --art sftp --sftp-host h.example.test --sftp-user u)" 2
check "SFTP: Schlüssel mit Fremdzeile (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_KEY_B64="$(printf '%s' "$PEM"$'host = evil\n' | base64 -w0)" -- --yes --art sftp --sftp-host h.example.test --sftp-user u)" 2
check "SFTP: weder Passwort noch Schlüssel mit --yes (Exit 1)" "$(lauf_inst $F "${SSH_ENV[@]}" -- --yes --art sftp --sftp-host h.example.test --sftp-user u)" 1
# --neu: known_hosts neben der wartenden rclone.conf, nicht beim laufenden Ziel
F=sftp-neu; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --ziel n1 >/dev/null
check "SFTP --neu: Exit 0" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --neu --crypt-aus-bestand --ziel n1 --art sftp \
    --sftp-host sftp.example.test --sftp-user u)" 0
check "SFTP --neu: known_hosts in neu/" "$(ls -A "$TMP/$F/i/offsite/ziele/n1/neu" | tr '\n' ' ')" "known_hosts rclone.conf ziel.env "
check "SFTP --neu: Ziel selbst ohne known_hosts" "$(ls -A "$TMP/$F/i/offsite/ziele/n1" | tr '\n' ' ')" "neu rclone.conf ziel.env "
# Fix 1: ein misslungener Lauf gegen ein bestehendes SFTP-Ziel lässt dessen known_hosts unberührt
F=sftp-bestand; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --art sftp --ziel b1 --sftp-host sftp.example.test --sftp-user u >/dev/null
KH="$TMP/$F/i/offsite/ziele/b1/known_hosts"; KH_VOR="$(sha256sum "$KH")"
check "Bestand: Eingabefehler gegen bestehendes Ziel (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --art sftp --loeschen anbieter --ziel b1 \
    --sftp-host sftp.example.test --sftp-user u)" 2
check "Bestand: known_hosts nach Eingabefehler unverändert" "$(sha256sum "$KH")" "$KH_VOR"
check "Bestand: vorhanden (Exit 1)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --art sftp --ziel b1 \
    --sftp-host sftp.example.test --sftp-user u --meldung-datei "$TMP/$F/meldung")" 1
check "Bestand: Code vorhanden" "$(meldung $F)" vorhanden
check "Bestand: known_hosts nach vorhanden unverändert" "$(sha256sum "$KH")" "$KH_VOR"
# Fix 2: verschlüsselter OpenSSH-Schlüssel
F=sftp-verschl; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "SFTP: verschlüsselter OpenSSH-Schlüssel (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_KEY_B64="$(openssh_pem aes256-ctr | base64 -w0)" -- --yes --art sftp --sftp-host h.example.test --sftp-user u)" 2
check "SFTP: Meldung nennt den Schlüssel" "$(ja grep -q 'OFFSITE_SFTP_KEY_B64' "$TMP/$F/out.log")" ja
check "SFTP: unverschlüsselter OpenSSH-Schlüssel (Exit 0)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_KEY_B64="$(openssh_pem none | base64 -w0)" -- --yes --art sftp --sftp-host sftp.example.test --sftp-user u)" 0
# Fix 3: Pfade
F=sftp-pfade; vorbereiten $F; mkdir -p "$TMP/$F/i"
for pf in / ./ . a//b a/./b /a/../b; do
    check "SFTP: Pfad '$pf' abgelehnt (Exit 2)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --art sftp --sftp-host h.example.test --sftp-user u --sftp-pfad "$pf")" 2
done
check "SFTP: Pfad mit abschließendem / (Exit 0)" "$(lauf_inst $F "${SSH_ENV[@]}" OFFSITE_SFTP_PASS=x -- --yes --art sftp --ziel pf --sftp-host sftp.example.test --sftp-user u --sftp-pfad srv/x/)" 0
check "SFTP: abschließendes / entfällt" "$(abschnitt "$TMP/$F/i/offsite/ziele/pf/rclone.conf" convoyplan-offsite | grep '^remote ')" "remote = convoyplan-ziel:srv/x/sicherungen"
# kein Host-Key: Code hostkey, nichts bleibt liegen
F=sftp-ohne-hostkey; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "SFTP ohne Host-Key: Exit 1" "$(lauf_inst $F "${SSH_ENV[@]}" FAKE_KEYSCAN_LEER=1 OFFSITE_SFTP_PASS=x -- --yes --art sftp --ziel s3x \
    --sftp-host sftp.example.test --sftp-user u --meldung-datei "$TMP/$F/meldung")" 1
check "SFTP ohne Host-Key: Code hostkey" "$(meldung $F)" hostkey
check "SFTP ohne Host-Key: nichts angelegt" "$(ja test -e "$TMP/$F/i/offsite/ziele/s3x")" nein
check "SFTP ohne Host-Key: nicht hochgeladen" "$(anzahl "$TMP/$F/rclone.log" '^rcat')" 0

# test_onedrive_konfiguration
OD_TOKEN='{"access_token":"AT-GEHEIM","token_type":"Bearer","refresh_token":"RT-GEHEIM","expiry":"2026-12-09T10:00:00Z"}'
F=onedrive; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "OneDrive: Exit 0" "$(lauf_inst $F OFFSITE_ONEDRIVE_TOKEN="$OD_TOKEN" -- --yes --art onedrive --ziel od1 \
    --onedrive-client-id 11111111-2222-3333-4444-555555555555 --onedrive-drive-id 'b!AbC-def_123' \
    --onedrive-drive-type personal --meldung-datei "$TMP/$F/meldung")" 0
Z="$TMP/$F/i/offsite/ziele/od1"
check "OneDrive: Abschnitt" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel)" "type = onedrive
client_id = 11111111-2222-3333-4444-555555555555
client_secret =
token = $OD_TOKEN
drive_id = b!AbC-def_123
drive_type = personal"
check "OneDrive: client_secret leer" "$(grep -cx 'client_secret =' "$Z/rclone.conf")" 1
check "OneDrive: token einzeilig" "$(grep -c '^token = {.*}$' "$Z/rclone.conf")" 1
check "OneDrive: Token nie in Ausgabe und Argumenten" "$(ja grep -q 'GEHEIM' "$TMP/$F/out.log" "$TMP/$F/rclone.log")" nein
check "OneDrive: ziel.env Art und Löschen" "$(grep -E '^OFFSITE_(ART|LOESCHEN)=' "$Z/ziel.env")" "OFFSITE_ART=onedrive
OFFSITE_LOESCHEN=server"
check "OneDrive: crypt über convoyplan/" "$(abschnitt "$Z/rclone.conf" convoyplan-offsite | grep '^remote ')" "remote = convoyplan-ziel:convoyplan/sicherungen"
F=onedrive-ungueltig; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "OneDrive: Token ohne refresh_token (Exit 2)" "$(lauf_inst $F OFFSITE_ONEDRIVE_TOKEN='{"access_token":"a","expiry":"x"}' -- --yes --art onedrive \
    --onedrive-client-id abc --onedrive-drive-id d1 --onedrive-drive-type personal)" 2
check "OneDrive: Laufwerkstyp ungültig (Exit 2)" "$(lauf_inst $F OFFSITE_ONEDRIVE_TOKEN="$OD_TOKEN" -- --yes --art onedrive \
    --onedrive-client-id abc --onedrive-drive-id d1 --onedrive-drive-type team)" 2
check "OneDrive: Token mit Zeilenumbruch (Exit 2)" "$(lauf_inst $F OFFSITE_ONEDRIVE_TOKEN=$'{"access_token":"a",\n"refresh_token":"r","expiry":"x"}' -- --yes --art onedrive \
    --onedrive-client-id abc --onedrive-drive-id d1 --onedrive-drive-type personal)" 2

# test_anbieter_nur_bei_s3
F=anbieter-s3; vorbereiten $F; mkdir -p "$TMP/$F/i"
for art in webdav sftp onedrive rclone rclone_typ; do
    check "--art $art --loeschen anbieter: Exit 2" "$(lauf_inst $F OFFSITE_WEBDAV_URL=https://c.example.test OFFSITE_WEBDAV_PASS=x -- --yes --art $art --loeschen anbieter \
        --meldung-datei "$TMP/$F/meldung")" 2
    check "--art $art --loeschen anbieter: Code eingabe" "$(meldung $F)" eingabe
done
check "--art unbekannt: Exit 2" "$(lauf_inst $F -- --yes --art ftp)" 2
check "Hilfe nennt die fünf Arten" "$(bash "$EINRICHTEN" --help | grep -c -- '--art s3|rclone|webdav|sftp|onedrive')" 1

# test_nur_loeschprobe_schreibt_nichts
F=nur-probe; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --ziel np >/dev/null
I="$TMP/$F/i"
stand() { ( cd "$I" && find . -print0 | sort -z | xargs -0 stat -c '%n %a %s %Y' ; find . -type f -exec sha256sum {} + | sort -k2 ) | sha256sum; }
VOR="$(stand)"
: > "$TMP/$F/rclone.log"
check "Nur Löschprobe (Sperre): Exit 0" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --nur-loeschprobe --ziel np --meldung-datei "$TMP/$F/meldung")" 0
check "Nur Löschprobe (Sperre): Code ok" "$(meldung $F)" ok
check "Nur Löschprobe (Sperre): Dateiliste, Rechte und Inhalt unverändert" "$(stand)" "$VOR"
check "Nur Löschprobe: nichts hochgeladen außer der Probe, nichts gelöscht außer ihr" "$(anzahl "$TMP/$F/rclone.log" '^rcat')" 1
check "Nur Löschprobe: auch die Umgebung gilt (OFFSITE_NUR_LOESCHPROBE=1)" "$(lauf_inst $F FAKE_SPERRE=1 OFFSITE_NUR_LOESCHPROBE=1 -- --ziel np --meldung-datei "$TMP/$F/meldung")" 0
check "Nur Löschprobe (ohne Sperre): Exit 1" "$(lauf_inst $F -- --nur-loeschprobe --ziel np --meldung-datei "$TMP/$F/meldung")" 1
check "Nur Löschprobe (ohne Sperre): Code loeschprobe_keine_sperre" "$(meldung $F)" loeschprobe_keine_sperre
check "Nur Löschprobe (ohne Sperre): rclone.conf bleibt, nichts sonst verändert" "$(stand)" "$VOR"
check "Nur Löschprobe (Netzfehler): Code loeschprobe_unschluessig" \
    "$(lauf_inst $F FAKE_SPERRE=1 FAKE_LOESCH_NETZ="connection reset by peer" -- --nur-loeschprobe --ziel np --meldung-datei "$TMP/$F/meldung")" 1
check "Nur Löschprobe (Netzfehler): Code" "$(meldung $F)" loeschprobe_unschluessig
check "Nur Löschprobe (Netzfehler): unverändert" "$(stand)" "$VOR"
F=nur-probe-fehlt; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "Nur Löschprobe ohne Ziel: Exit 2" "$(lauf_inst $F -- --nur-loeschprobe --ziel gibtsnicht --meldung-datei "$TMP/$F/meldung")" 2
check "Nur Löschprobe ohne Ziel: Code eingabe" "$(meldung $F)" eingabe
check "Nur Löschprobe ohne Ziel: nichts angelegt" "$(ja test -e "$TMP/$F/i/offsite")" nein
F=nur-probe-webdav; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F OFFSITE_WEBDAV_URL=https://c.example.test OFFSITE_WEBDAV_PASS=x -- --yes --art webdav --webdav-user u --ziel wd >/dev/null
check "Nur Löschprobe bei WebDAV: Exit 2 (nur S3)" "$(lauf_inst $F -- --nur-loeschprobe --ziel wd --meldung-datei "$TMP/$F/meldung")" 2
check "Nur Löschprobe bei WebDAV: Code eingabe" "$(meldung $F)" eingabe
check "Nur Löschprobe bei WebDAV: rclone.conf bleibt" "$(ja test -f "$TMP/$F/i/offsite/ziele/wd/rclone.conf")" ja

# ── rclone_typ: Positivliste (RC-REGISTER) ─────────────────────────────────
# OFFSITE_RC_OPTIONEN = base64 von Zeilen option=<base64(wert)>, wie das Backend sie kodiert.
rc_opt() {   # rc_opt name=wert… — Werte bytegenau, auch mit = & + / " und Leerzeichen
    local z zeilen=""
    for z in "$@"; do
        zeilen+="${z%%=*}=$(printf '%s' "${z#*=}" | base64 -w0)"$'\n'
    done
    printf '%s' "$zeilen" | base64 -w0
}
obs() { printf 'obs-%s' "$(printf '%s\n' "$1" | base64 -w0)"; }   # wie die Attrappe verschleiert

RC_TYPEN="azureblob_key
azureblob_sas
b2
box
dropbox
ftp
gcs
gdrive
mega
onedrive_token
pcloud
smb"
check "--typen: die zwölf Schlüssel, sortiert" "$(bash "$EINRICHTEN" --typen)" "$RC_TYPEN"
check "--typen: Exit 0 ohne Docker und Konfiguration" \
    "$(env PATH=/nonexistent:/usr/bin:/bin "$BASH" "$EINRICHTEN" --typen --dir /nirgends >/dev/null 2>&1; echo $?)" 0
check "Hilfe nennt base64 -w0 (GNU base64 bricht sonst nach 76 Zeichen um)" \
    "$(bash "$EINRICHTEN" --help | grep -c -- 'base64 -w0' | awk '$1>=1{print "ja"}')" ja
check "Hilfe nennt rclone_typ, --typen und OFFSITE_RC_*" \
    "$(bash "$EINRICHTEN" --help | grep -cE -- 'rclone_typ|--typen|OFFSITE_RC_TYP|OFFSITE_RC_OPTIONEN|OFFSITE_RC_BASIS|OFFSITE_VORLAGE' | awk '$1>=6{print "ja"}')" ja

TOKEN='{"access_token":"AT-GEHEIM","token_type":"Bearer","refresh_token":"RT-GEHEIM","expiry":"2026-12-10T10:00:00Z"}'
SA_JSON='{"type":"service_account","project_id":"p1","private_key":"-----BEGIN PRIVATE KEY-----\nSA-GEHEIM\n-----END PRIVATE KEY-----\n","client_email":"a@p1.iam.gserviceaccount.com"}'
SAS='https://k.blob.core.windows.net/c?sv=2022-11-02&ss=b&sig=a%2Bb%3D'

# rc_fall <typ> <basis> <erwarteter Abschnitt> <Klartext, der nicht in rclone.conf stehen darf|-> -- name=wert…
rc_fall() {
    local typ="$1" basis="$2" erwartet="$3" verdeckt="$4" F="rc-$1" Z; shift 5
    vorbereiten "$F"; mkdir -p "$TMP/$F/i"
    check "rclone_typ $typ: Exit 0" "$(lauf_inst "$F" OFFSITE_RC_TYP="$typ" OFFSITE_RC_BASIS="$basis" \
        OFFSITE_RC_OPTIONEN="$(rc_opt "$@")" -- --yes --art rclone_typ --ziel t1 --meldung-datei "$TMP/$F/meldung")" 0
    Z="$TMP/$F/i/offsite/ziele/t1"
    check "rclone_typ $typ: Meldung ok" "$(meldung "$F")" ok
    check "rclone_typ $typ: Abschnitt convoyplan-ziel" "$(abschnitt "$Z/rclone.conf" convoyplan-ziel)" "$erwartet"
    check "rclone_typ $typ: crypt auf <basis>/sicherungen" \
        "$(abschnitt "$Z/rclone.conf" convoyplan-offsite | grep -E '^(type|remote) ')" "type = crypt
remote = convoyplan-ziel:$basis/sicherungen"
    check "rclone_typ $typ: ziel.env Art, Vorlage, Typ, Löschen" \
        "$(grep -E '^OFFSITE_(ART|VORLAGE|RC_TYP|LOESCHEN)=' "$Z/ziel.env" | sort)" "OFFSITE_ART=rclone_typ
OFFSITE_LOESCHEN=server
OFFSITE_RC_TYP=$typ
OFFSITE_VORLAGE=$typ"
    check "rclone_typ $typ: Rechte" "$(rechte "$Z") $(rechte "$Z/rclone.conf") $(rechte "$Z/ziel.env")" "700 600 600"
    if [ "$verdeckt" != - ]; then
        check "rclone_typ $typ: verschleierter Wert nicht im Klartext" "$(ja grep -qF -- "$verdeckt" "$Z/rclone.conf")" nein
        check "rclone_typ $typ: verschleierter Wert nie in rclone-Argumenten" "$(ja grep -qF -- "$verdeckt" "$TMP/$F/rclone.log")" nein
    fi
    check "rclone_typ $typ: keine Geheimnisse in Ausgabe und Argumenten" \
        "$(ja grep -q 'GEHEIM' "$TMP/$F/out.log" "$TMP/$F/rclone.log")" nein
}

rc_fall b2 mein-bucket/convoyplan "type = b2
account = 0012345abcdef
key = K005abc/def+ghi=
hard_delete = false" - -- account=0012345abcdef key=K005abc/def+ghi=
rc_fall gcs gcs-bucket "type = gcs
service_account_credentials = $SA_JSON
bucket_policy_only = true" - -- service_account_credentials="$SA_JSON" bucket_policy_only=true
rc_fall azureblob_key container/ordner "type = azureblob
account = meinkonto
key = QUJDREVG+/==" - -- account=meinkonto key=QUJDREVG+/==
# test_sas_sonderzeichen: = & + / % kommen bytegleich an
rc_fall azureblob_sas c "type = azureblob
sas_url = $SAS" - -- sas_url="$SAS"
check "sas_sonderzeichen: Wert bytegleich" \
    "$(sed -n 's/^sas_url = //p' "$TMP/rc-azureblob_sas/i/offsite/ziele/t1/rclone.conf")" "$SAS"
rc_fall gdrive ConvoyPlan "type = drive
token = $TOKEN
scope = drive" - -- token="$TOKEN"
rc_fall dropbox ConvoyPlan/Sicherung "type = dropbox
token = $TOKEN
client_id = abc123
client_secret = sec456" - -- client_secret=sec456 token="$TOKEN" client_id=abc123
rc_fall onedrive_token convoyplan "type = onedrive
token = $TOKEN
drive_id = b!AbC-def_123
drive_type = business" - -- token="$TOKEN" drive_id='b!AbC-def_123' drive_type=business
rc_fall box convoyplan "type = box
token = $TOKEN" - -- token="$TOKEN"
rc_fall pcloud convoyplan "type = pcloud
token = $TOKEN
hostname = eapi.pcloud.com" - -- token="$TOKEN" hostname=eapi.pcloud.com
MEGA_PASS='Mega Pass"1-xyz'
rc_fall mega convoyplan "type = mega
user = max@example.test
pass = $(obs "$MEGA_PASS")" "$MEGA_PASS" -- user=max@example.test pass="$MEGA_PASS"
rc_fall smb backup/convoyplan "type = smb
host = nas.example.test
port = 445
user = backup
pass = $(obs SmbPass-xyz)
domain = WORKGROUP" SmbPass-xyz -- host=nas.example.test port=445 user=backup pass=SmbPass-xyz domain=WORKGROUP
rc_fall ftp convoyplan "type = ftp
host = ftp.example.test
port = 21
user = u
pass = $(obs FtpPass-xyz)
tls = false
explicit_tls = true" FtpPass-xyz -- host=ftp.example.test port=21 user=u pass=FtpPass-xyz tls=false explicit_tls=true

# Vorlage: eigener Name statt des Typs, und für die alten Arten
F="rc-vorlage"; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F OFFSITE_RC_TYP=box OFFSITE_RC_BASIS=cp OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN")" OFFSITE_VORLAGE=box_firma \
    -- --yes --art rclone_typ --ziel v1 >/dev/null
check "Vorlage: eigener Name bei rclone_typ" "$(grep '^OFFSITE_VORLAGE=' "$TMP/$F/i/offsite/ziele/v1/ziel.env")" "OFFSITE_VORLAGE=box_firma"
check "Vorlage: auch bei s3 (Exit 0)" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 OFFSITE_VORLAGE=wasabi -- --yes --ziel v2)" 0
check "Vorlage: auch bei s3 in ziel.env" "$(grep '^OFFSITE_VORLAGE=' "$TMP/$F/i/offsite/ziele/v2/ziel.env")" "OFFSITE_VORLAGE=wasabi"
check "Vorlage: s3 ohne RC_TYP-Zeile" "$(grep -c '^OFFSITE_RC_TYP=' "$TMP/$F/i/offsite/ziele/v2/ziel.env")" 0
check "Vorlage ungültig: Exit 2" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 OFFSITE_VORLAGE='Wasabi!' -- --yes --ziel v3)" 2
check "Vorlage ungültig: nichts angelegt" "$(ja test -e "$TMP/$F/i/offsite/ziele/v3")" nein
# --neu erbt die Vorlage nur bei gleicher Art (R12): Wasabi → WebDAV heißt nicht weiter „Wasabi“.
check "Vorlage --neu gleiche Art: Exit 0" "$(lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 FAKE_ALT_PW=- FAKE_ALT_SALT=- \
    -- --yes --ziel v2 --neu --crypt-aus-bestand)" 0
check "Vorlage --neu gleiche Art: geerbt" "$(grep '^OFFSITE_VORLAGE=' "$TMP/$F/i/offsite/ziele/v2/neu/ziel.env")" "OFFSITE_VORLAGE=wasabi"
rm -rf "$TMP/$F/i/offsite/ziele/v2/neu"
check "Vorlage --neu andere Art: Exit 0" "$(lauf_inst $F OFFSITE_WEBDAV_URL=https://c.example.test OFFSITE_WEBDAV_PASS=x \
    FAKE_ALT_PW=- FAKE_ALT_SALT=- -- --yes --art webdav --webdav-user u --ziel v2 --neu --crypt-aus-bestand)" 0
check "Vorlage --neu andere Art: nicht geerbt" "$(grep '^OFFSITE_VORLAGE=' "$TMP/$F/i/offsite/ziele/v2/neu/ziel.env")" "OFFSITE_VORLAGE="
rm -rf "$TMP/$F/i/offsite/ziele/v2/neu"
check "Vorlage --neu andere Art, eigene Vorlage: Exit 0" "$(lauf_inst $F OFFSITE_WEBDAV_URL=https://c.example.test OFFSITE_WEBDAV_PASS=x \
    OFFSITE_VORLAGE=nextcloud FAKE_ALT_PW=- FAKE_ALT_SALT=- -- --yes --art webdav --webdav-user u --ziel v2 --neu --crypt-aus-bestand)" 0
check "Vorlage --neu andere Art, eigene Vorlage" "$(grep '^OFFSITE_VORLAGE=' "$TMP/$F/i/offsite/ziele/v2/neu/ziel.env")" "OFFSITE_VORLAGE=nextcloud"

# Abgelehnt: Code eingabe, Wert nie in der Ausgabe, nichts angelegt, nichts am Ziel
rc_abgelehnt() {   # rc_abgelehnt <name> <env…>
    local name="$1" F=rc-abgelehnt; shift
    rm -rf "${TMP:?}/$F"; vorbereiten $F; mkdir -p "$TMP/$F/i"
    check "abgelehnt ($name): Exit 2" "$(lauf_inst $F "$@" -- --yes --art rclone_typ --ziel x1 --meldung-datei "$TMP/$F/meldung")" 2
    check "abgelehnt ($name): Code eingabe" "$(meldung $F)" eingabe
    check "abgelehnt ($name): Wert nicht in der Ausgabe" "$(ja grep -q 'WERTMARKE' "$TMP/$F/out.log")" nein
    check "abgelehnt ($name): nichts angelegt, nichts am Ziel" \
        "$(ja test -e "$TMP/$F/i/offsite/ziele/x1")$(anzahl "$TMP/$F/rclone.log" '^\(rcat\|lsf\|cat\)')" nein0
}
GD=(OFFSITE_RC_TYP=gdrive OFFSITE_RC_BASIS=cp)
rc_abgelehnt "unbekannte Option ssh" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" ssh=WERTMARKE)"
for gesperrt in password_command bearer_token_command key_file service_account_file ca_cert client_cert env_auth config_file; do
    rc_abgelehnt "Sperrliste $gesperrt" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" "$gesperrt=WERTMARKE")"
done
rc_abgelehnt "Zeilenumbruch im Wert" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" client_id=$'abc\nWERTMARKE')"
rc_abgelehnt "Wagenrücklauf im Wert" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" client_id=$'abc\rWERTMARKE')"
NUL_ZEILE="client_id=$(printf 'abc\000WERTMARKE' | base64 -w0)"
rc_abgelehnt "NUL im Wert" "${GD[@]}" \
    OFFSITE_RC_OPTIONEN="$(printf 'token=%s\n%s\n' "$(printf '%s' "$TOKEN" | base64 -w0)" "$NUL_ZEILE" | base64 -w0)"
rc_abgelehnt "Wert gegen Muster" OFFSITE_RC_TYP=onedrive_token OFFSITE_RC_BASIS=cp \
    OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" drive_id=d1 drive_type=WERTMARKE)"
rc_abgelehnt "Wert gegen Muster (pCloud-Host)" OFFSITE_RC_TYP=pcloud OFFSITE_RC_BASIS=cp \
    OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" hostname=WERTMARKE.example.test)"
# GCS nur als Dienstkonto: external_account/credential_source liefe als Befehl oder Dateizugriff am Host.
rc_abgelehnt "GCS external_account" OFFSITE_RC_TYP=gcs OFFSITE_RC_BASIS=b \
    OFFSITE_RC_OPTIONEN="$(rc_opt service_account_credentials='{"type":"external_account","credential_source":{"executable":{"command":"/bin/WERTMARKE"}}}')"
rc_abgelehnt "GCS Dienstkonto mit credential_source" OFFSITE_RC_TYP=gcs OFFSITE_RC_BASIS=b \
    OFFSITE_RC_OPTIONEN="$(rc_opt service_account_credentials='{"type":"service_account","credential_source":{"file":"/etc/WERTMARKE"}}')"
rc_abgelehnt "GCS ohne type" OFFSITE_RC_TYP=gcs OFFSITE_RC_BASIS=b \
    OFFSITE_RC_OPTIONEN="$(rc_opt service_account_credentials='{"project_id":"WERTMARKE"}')"
rc_abgelehnt "Abschnittskopf im Wert" OFFSITE_RC_TYP=smb OFFSITE_RC_BASIS=s \
    OFFSITE_RC_OPTIONEN="$(rc_opt host='[convoyplan-offsite]WERTMARKE' user=u pass=p)"
rc_abgelehnt "Abschnittskopf als Option" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" '[convoyplan-offsite]=WERTMARKE')"
rc_abgelehnt "fehlende Pflichtoption" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt client_id=WERTMARKE)"
rc_abgelehnt "keine Optionen" "${GD[@]}"
rc_abgelehnt "unbekannter Typ" OFFSITE_RC_TYP=sftp_frei OFFSITE_RC_BASIS=cp OFFSITE_RC_OPTIONEN="$(rc_opt token=WERTMARKE)"
rc_abgelehnt "ohne Typ" OFFSITE_RC_BASIS=cp OFFSITE_RC_OPTIONEN="$(rc_opt token=WERTMARKE)"
rc_abgelehnt "Basis mit .." OFFSITE_RC_TYP=gdrive OFFSITE_RC_BASIS=a/../WERTMARKE OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN")"
rc_abgelehnt "Basis mit ." OFFSITE_RC_TYP=gdrive OFFSITE_RC_BASIS=./WERTMARKE OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN")"
rc_abgelehnt "Basis mit /" OFFSITE_RC_TYP=gdrive OFFSITE_RC_BASIS=/WERTMARKE OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN")"
rc_abgelehnt "ohne Basis" OFFSITE_RC_TYP=gdrive OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" client_id=WERTMARKE client_secret=s1)"
# Eigene OAuth-App nur ganz: mit einer Hälfte bestünde die Probe und scheiterte die erste Erneuerung.
rc_abgelehnt "nur client_id" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" client_id=WERTMARKE)"
rc_abgelehnt "nur client_secret" OFFSITE_RC_TYP=dropbox OFFSITE_RC_BASIS=cp \
    OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" client_secret=WERTMARKE)"
rc_abgelehnt "Option eines anderen Typs" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" account=WERTMARKE)"
rc_abgelehnt "feste Option aus dem Auftrag" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" scope=WERTMARKE)"
rc_abgelehnt "Option doppelt" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN" client_id=a client_id=WERTMARKE)"
rc_abgelehnt "Liste kein base64" "${GD[@]}" OFFSITE_RC_OPTIONEN='WERTMARKE ist kein base64!'
rc_abgelehnt "Wert kein base64" "${GD[@]}" OFFSITE_RC_OPTIONEN="$(printf 'token=%s\nclient_id=WERTMARKE!\n' "$(printf '%s' "$TOKEN" | base64 -w0)" | base64 -w0)"

# test_aendern_teilweise: nur pass neu — host, port, user, domain, Basis und crypt bleiben
F="rc-aendern"; vorbereiten $F; mkdir -p "$TMP/$F/i"
check "ändern: smb angelegt" "$(lauf_inst $F OFFSITE_RC_TYP=smb OFFSITE_RC_BASIS=backup/convoyplan \
    OFFSITE_RC_OPTIONEN="$(rc_opt host=nas.example.test port=445 user=backup pass=AltPass-xyz domain=WORKGROUP)" \
    -- --yes --art rclone_typ --ziel s1)" 0
Z="$TMP/$F/i/offsite/ziele/s1"
cp "$Z/rclone.conf" "$TMP/$F/alt.conf"
check "ändern: nur pass (Exit 0)" "$(lauf_inst $F OFFSITE_RC_TYP=smb OFFSITE_RC_OPTIONEN="$(rc_opt pass=NeuPass-xyz)" \
    -- --yes --art rclone_typ --ziel s1 --neu --crypt-aus-bestand --meldung-datei "$TMP/$F/meldung")" 0
check "ändern: Meldung ok" "$(meldung $F)" ok
check "ändern: Abschnitt mit übernommenen Optionen" "$(abschnitt "$Z/neu/rclone.conf" convoyplan-ziel)" "type = smb
host = nas.example.test
port = 445
user = backup
pass = $(obs NeuPass-xyz)
domain = WORKGROUP"
check "ändern: crypt unverändert (Basis, Passwort, Salt)" \
    "$(abschnitt "$Z/neu/rclone.conf" convoyplan-offsite)" "$(abschnitt "$TMP/$F/alt.conf" convoyplan-offsite)"
check "ändern: ziel.env Art, Typ, Vorlage" "$(grep -E '^OFFSITE_(ART|RC_TYP|VORLAGE)=' "$Z/neu/ziel.env" | sort)" "OFFSITE_ART=rclone_typ
OFFSITE_RC_TYP=smb
OFFSITE_VORLAGE=smb"
check "ändern: Ziel selbst unverändert" "$(cmp -s "$Z/rclone.conf" "$TMP/$F/alt.conf" && echo ja)" ja
check "ändern: kein Passwort im Klartext" "$(ja grep -qF -e AltPass-xyz -e NeuPass-xyz "$Z/neu/rclone.conf" "$TMP/$F/out.log" "$TMP/$F/rclone.log")" nein
rm -rf "$Z/neu"
check "Typwechsel: Exit 2" "$(lauf_inst $F OFFSITE_RC_TYP=ftp OFFSITE_RC_OPTIONEN="$(rc_opt host=h.example.test user=u pass=p)" \
    -- --yes --art rclone_typ --ziel s1 --neu --crypt-aus-bestand --meldung-datei "$TMP/$F/meldung")" 2
check "Typwechsel: Code eingabe" "$(meldung $F)" eingabe
check "Typwechsel: kein neu/" "$(ja test -e "$Z/neu")" nein
check "ändern: Option eines anderen Typs aus dem Bestand bleibt draußen" "$(lauf_inst $F OFFSITE_RC_TYP=smb \
    OFFSITE_RC_OPTIONEN="$(rc_opt account=WERTMARKE)" -- --yes --art rclone_typ --ziel s1 --neu --crypt-aus-bestand)" 2
# Ändern eines Ziels einer anderen Art auf rclone_typ ist ein Typwechsel
F="rc-aendern-s3"; vorbereiten $F; mkdir -p "$TMP/$F/i"
lauf_inst $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes --ziel s3z >/dev/null
check "Artwechsel s3 → rclone_typ: Exit 2" "$(lauf_inst $F OFFSITE_RC_TYP=box OFFSITE_RC_BASIS=cp OFFSITE_RC_OPTIONEN="$(rc_opt token="$TOKEN")" \
    -- --yes --art rclone_typ --ziel s3z --neu --crypt-aus-bestand --meldung-datei "$TMP/$F/meldung")" 2
check "Artwechsel s3 → rclone_typ: Code eingabe" "$(meldung $F)" eingabe

# Der Block ist der Vertrag mit Updater und Backend: Marker, Heredoc, sechs Felder, keine POSIX-Klassen
BLOCK="$(sed -n '/^# RC-REGISTER-ANFANG$/,/^# RC-REGISTER-ENDE$/p' "$EINRICHTEN")"
check "Block: Marker je einmal" "$(grep -c '^# RC-REGISTER-ANFANG$' "$EINRICHTEN")$(grep -c '^# RC-REGISTER-ENDE$' "$EINRICHTEN")" 11
check "Block: zwölf Typen in Spalte 1" \
    "$(printf '%s\n' "$BLOCK" | awk -F'|' 'NF==6 && $1 ~ /^[a-z0-9_]+$/ {print $1}' | LC_ALL=C sort -u)" "$RC_TYPEN"
check "Block: jede Registerzeile hat sechs Felder" \
    "$(printf '%s\n' "$BLOCK" | grep -E '^[a-z0-9_]+\|' | awk -F'|' 'NF!=6' | wc -l | tr -d ' ')" 0
check "Block: keine POSIX-Klassen" "$(printf '%s\n' "$BLOCK" | grep -c '\[\[:')" 0
check "Block: je Typ eine Basis" \
    "$(printf '%s\n' "$BLOCK" | awk -F'|' 'NF==6 && $3=="@basis" {print $1}' | LC_ALL=C sort | uniq | wc -l | tr -d ' ')" 12
check "Block: Sperrliste nicht darin" "$(printf '%s\n' "$BLOCK" | awk -F'|' 'NF==6 {print $3}' | grep -cxE \
    'ssh|password_command|bearer_token_command|key_file|pubkey_file|known_hosts_file|service_account_file|ca_cert|client_cert|client_key|server_command|path_override|md5sum_command|sha1sum_command|env_auth|kerberos_ccache|auth_url|token_url|config_file|use_insecure_cipher')" 0

# musl (Updater-Image, Alpine) übersetzt keine Wiederholung über 255; [[ =~ ]] wäre dann immer
# falsch, und jede Einrichtung aus dem Portal scheiterte am Verschleiern. Grenzen darüber per ${#…}.
check "Muster: keine Wiederholung über {…,255}" \
    "$(grep -oE '\{[0-9]*,?[0-9]+\}' "$EINRICHTEN" | tr -d '{}' | tr ',' '\n' | awk '$1 > 255' | wc -l | tr -d ' ')" 0
(
    set +e; OFFSITE_EINRICHTEN_LIB=1 source "$INST/scripts/offsite-einrichten.sh"; set +eu
    n() { printf "%${1}s" "" | tr ' ' "$2"; }
    check "Längen: _wert_gueltig 512/513" "$(ja _wert_gueltig "$(n 512 a)")$(ja _wert_gueltig "$(n 513 a)")" janein
    check "Längen: _crypt_gueltig 15/16/256/257" \
        "$(ja _crypt_gueltig "$(n 15 a)")$(ja _crypt_gueltig "$(n 16 a)")$(ja _crypt_gueltig "$(n 256 a)")$(ja _crypt_gueltig "$(n 257 a)")" neinjajanein
    check "Längen: _passwort_gueltig 512/513, mit Leerzeichen" \
        "$(ja _passwort_gueltig "a $(n 510 b)")$(ja _passwort_gueltig "$(n 513 a)")" janein
    check "Längen: _name_gueltig 256/257" "$(ja _name_gueltig "$(n 256 a)")$(ja _name_gueltig "$(n 257 a)")" janein
    check "Längen: _sftp_pfad_gueltig 256, /+256, 257" \
        "$(ja _sftp_pfad_gueltig "$(n 256 a)")$(ja _sftp_pfad_gueltig "/$(n 256 a)")$(ja _sftp_pfad_gueltig "$(n 257 a)")" jajanein
    check "Längen: @druckbar 1/512/513, leer" \
        "$(ja _rc_wert_pruefen @druckbar x)$(ja _rc_wert_pruefen @druckbar "$(n 512 a)")$(ja _rc_wert_pruefen @druckbar "$(n 513 a)")$(ja _rc_wert_pruefen @druckbar '')" jajaneinnein
) || FAILED=1

if [ "$FAILED" -ne 0 ]; then
    echo "test_offsite_einrichten: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_offsite_einrichten: alles ok"
