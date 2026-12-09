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
check "S3 mit Sperre: offsite.env anbieter" "$(grep '^OFFSITE_LOESCHEN=' "$K/offsite.env")" "OFFSITE_LOESCHEN=anbieter"
check "S3 mit Sperre: offsite.env Tage" "$(grep '^OFFSITE_AUFBEWAHRUNG_TAGE=' "$K/offsite.env")" "OFFSITE_AUFBEWAHRUNG_TAGE=45"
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
check "S3: keine Arbeitsdatei bleibt" "$(ls -A "$K" | tr '\n' ' ')" "offsite.env rclone.conf "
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
check "Geheimnisse nie in offsite.env" "$(ja grep -q -- "$PASS" "$K/offsite.env")" nein
check "S3-Schluessel nicht in der Ausgabe" "$(ja grep -q 'S3GEHEIMNIS' "$TMP/$F/out.log")" nein
check "--yes: rclone.conf-Ausschnitt zum Aufheben" "$(ja grep -q '^\[convoyplan-offsite\]' "$TMP/$F/out.log")" ja
check "--yes: Ausschnitt ohne S3-Zugang" "$(ja grep -q 'ZUGANG123' "$TMP/$F/out.log")" nein

# offsite.sh liest die Einrichtung: Typ s3 aus dem crypt-Remote, Modus und Tage.
B2="$TMP/$F/b2"; mkdir -p "$B2"
env RCLONE="$BIN/rclone-attrappe" FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone2.log" \
    BACKUP_DIR="$B2" OFFSITE_KONFIG_DIR="$K" bash "$INST/scripts/offsite.sh" >/dev/null 2>&1
check "offsite.sh liest die Einrichtung" \
    "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["ergebnis"], d["modus"], d["aufbewahrung_tage"], d["anbieter"])' "$B2/offsite-standard.json" 2>/dev/null)" \
    "ok anbieter 45 s3"

# ── test_rechte ─────────────────────────────────────────────────────────────
check "Rechte: Verzeichnis 700" "$(rechte "$K")" 700
check "Rechte: rclone.conf 600" "$(rechte "$K/rclone.conf")" 600
check "Rechte: offsite.env 600" "$(rechte "$K/offsite.env")" 600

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
check "ohne Sperre: kein offsite.env" "$(ja test -e "$TMP/$F/k/offsite.env")" nein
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
    check "$text: kein offsite.env" "$(ja test -e "$TMP/$fall/k/offsite.env")" nein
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
check "Ziel belegt: kein offsite.env" "$(ja test -e "$TMP/$F/k/offsite.env")" nein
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
check "Ziel belegt, passend: offsite.env geschrieben" "$(ja test -f "$TMP/belegt-alt/k/offsite.env")" ja
belegt_fall belegt-nur-pw 1 "Ziel belegt, nur Passwort" OFFSITE_CRYPT_PASSWORT=MeinLangesPasswort4711
check "Ziel belegt, nur Passwort: nennt den Salt" "$(ja grep -q 'OFFSITE_CRYPT_SALT' "$TMP/belegt-nur-pw/out.log")" ja
check "Ziel belegt, nur Passwort: nichts geschrieben" \
    "$(ja test -e "$TMP/belegt-nur-pw/k/offsite.env" -o -e "$TMP/belegt-nur-pw/k/rclone.conf")" nein
check "Ziel belegt, nur Passwort: keine Probe" "$(anzahl "$TMP/belegt-nur-pw/rclone.log" '^rcat')" 0
belegt_fall belegt-falsch 1 "Ziel belegt, falscher Salt" \
    OFFSITE_CRYPT_PASSWORT=MeinLangesPasswort4711 OFFSITE_CRYPT_SALT=FalscherSalzWert12345
check "Ziel belegt, falscher Salt: Meldung nennt das Wiki" \
    "$(ja grep -q 'Kopie außer Haus' "$TMP/belegt-falsch/out.log")" ja
check "Ziel belegt, falscher Salt: nichts geschrieben" \
    "$(ja test -e "$TMP/belegt-falsch/k/offsite.env" -o -e "$TMP/belegt-falsch/k/rclone.conf")" nein
check "Ziel belegt, falscher Salt: keine Probe" "$(anzahl "$TMP/belegt-falsch/rclone.log" '^rcat')" 0
belegt_fall belegt-falsches-pw 1 "Ziel belegt, falsches Passwort" \
    OFFSITE_CRYPT_PASSWORT=FalschesPasswort12345 OFFSITE_CRYPT_SALT=MeinLangesSalz47110815

# Standard bei S3 ist anbieter
F=standard; vorbereiten $F
check "S3 ohne --loeschen: Exit 0" "$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 -- --yes)" 0
check "S3 ohne --loeschen: anbieter, 30 Tage" "$(grep '^OFFSITE_' "$TMP/$F/k/offsite.env")" \
    "OFFSITE_LOESCHEN=anbieter
OFFSITE_AUFBEWAHRUNG_TAGE=30"

# S3 mit server: keine Loeschprobe, Probe wird weggeraeumt
F=s3server; vorbereiten $F
check "S3 server: Exit 0" "$(lauf $F "${S3_ENV[@]}" OFFSITE_LOESCHEN=server -- --yes)" 0
check "S3 server: offsite.env server" "$(grep '^OFFSITE_LOESCHEN=' "$TMP/$F/k/offsite.env")" "OFFSITE_LOESCHEN=server"
check "S3 server: keine Loeschprobe" "$(anzahl "$TMP/$F/rclone.log" 's3-versions')" 0
check "S3 server: Probe weggeraeumt" "$(find "$TMP/$F/z" -path '*/.v' -prune -o -type f -print | wc -l | tr -d ' ')" 0

# ── test_probe_download_abweichend ──────────────────────────────────────────
F=probe; vorbereiten $F
R="$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 FAKE_CAT_ANDERS=1 -- --yes)"
check "Probe abweichend: Exit ≠ 0" "$([ "$R" -ne 0 ] && echo ja || echo nein)" ja
check "Probe abweichend: kein offsite.env" "$(ja test -e "$TMP/$F/k/offsite.env")" nein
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
check "rclone-Ziel: offsite.env server" "$(grep '^OFFSITE_LOESCHEN=' "$K/offsite.env")" "OFFSITE_LOESCHEN=server"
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
check "interaktiv rclone gewählt, anbieter vorgegeben: nicht überschrieben" "$(ja test -e "$TMP/$F/k/offsite.env")" nein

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
    check "--yes: offsite.env geschrieben" "$(ja test -f "$TMP/$F/k/offsite.env")" ja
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
check "Bestaetigung falsch: kein offsite.env" "$(ja test -e "$TMP/$F/k/offsite.env")" nein
check "Bestaetigung falsch: keine rclone.conf" "$(ja test -e "$TMP/$F/k/rclone.conf")" nein
check "Bestaetigung falsch: Passwort gezeigt" "$(ja grep -q 'MeinLangesPasswort4711' "$TMP/$F/out.log")" ja

F=richtig; vorbereiten $F
printf 'xxxx\n4711\n' > "$TMP/$F/tty"
R="$(lauf $F "${S3_ENV[@]}" FAKE_SPERRE=1 OFFSITE_TTY="$TMP/$F/tty" OFFSITE_LOESCHEN=anbieter \
    OFFSITE_AUFBEWAHRUNG_TAGE=30 OFFSITE_ART=s3 OFFSITE_CRYPT_PASSWORT=MeinLangesPasswort4711 --)"
check "Bestaetigung im zweiten Versuch: Exit 0" "$R" 0
check "Bestaetigung im zweiten Versuch: zweimal gefragt" "$(anzahl "$TMP/$F/out.log" 'letzten vier Zeichen')" 2
check "Bestaetigung im zweiten Versuch: offsite.env" "$(ja test -f "$TMP/$F/k/offsite.env")" ja

# Interaktiv fragt es, was fehlt — der S3-Schlüssel ohne Echo
F=fragen; vorbereiten $F
printf 's3\nhttps://s3.example.test\nconvoy-sicherung\nZUGANG123\nS3GEHEIMNIS-xyz\n\nanbieter\n14\n' > "$TMP/$F/tty"
PW="$(printf 'A%.0s' 1 2 3 4 5 6 7 8 9 10 11 12)WXYZ"
printf 'WXYZ\n' >> "$TMP/$F/tty"
R="$(lauf $F FAKE_SPERRE=1 OFFSITE_TTY="$TMP/$F/tty" OFFSITE_CRYPT_PASSWORT="$PW" --)"
check "interaktiv: Exit 0" "$R" 0
check "interaktiv: Tage aus der Antwort" "$(grep '^OFFSITE_AUFBEWAHRUNG_TAGE=' "$TMP/$F/k/offsite.env")" "OFFSITE_AUFBEWAHRUNG_TAGE=14"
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
        "$(_hilfe | grep -oE 'OFFSITE_(ART|LOESCHEN|AUFBEWAHRUNG_TAGE|S3_ENDPOINT|S3_BUCKET|S3_ACCESS_KEY|S3_SECRET_KEY|S3_REGION|REMOTE_KONFIG|CRYPT_PASSWORT|CRYPT_SALT|YES)' | sort -u | wc -l | tr -d ' ')" 12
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

if [ "$FAILED" -ne 0 ]; then
    echo "test_offsite_einrichten: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_offsite_einrichten: alles ok"
