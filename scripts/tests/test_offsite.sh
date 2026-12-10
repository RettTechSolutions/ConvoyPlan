#!/usr/bin/env bash
# Prueft scripts/offsite.sh (Kopie außer Haus) ohne Docker und ohne Netz: eine
# rclone-Attrappe (Testhaken RCLONE) protokolliert jeden Aufruf und spielt das Ziel
# in einem Verzeichnis nach.
#
# Faelle: nicht eingerichtet, laedt fehlende vollstaendige Ordner, unvollstaendige
# bleiben lokal, zu alte werden nicht geladen, ein halb hochgeladener Ordner wird
# nachgeholt, Modus server loescht, Modus anbieter loescht nie, Fehler mittendrin,
# Sperre (flock und mkdir-Rueckfall), keine Zielangaben im Status, gueltiges JSON.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OFFSITE="$(cd "$HERE/.." && pwd)/offsite.sh"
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
json_gueltig() { python3 -m json.tool "$1" >/dev/null 2>&1; }
feld() {   # feld <datei> <python-Ausdruck über d>
    python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print($2)" "$1" 2>/dev/null
}
rechte() { stat -c %a "$1" 2>/dev/null; }
anzahl() { grep -c -- "$2" "$1" 2>/dev/null || true; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

INST="$TMP/inst"
mkdir -p "$INST/scripts"
cp "$OFFSITE" "$INST/scripts/offsite.sh"

# rclone-Attrappe. /data ist BACKUP_DIR, convoyplan-offsite: ist FAKE_ZIEL.
# FAKE_FEHLER_ORDNER: copy dieses Ordners scheitert. FAKE_STDERR: auf stderr bei
# jedem Aufruf (wie eine rclone-Meldung mit Bucket-Namen).
BIN="$TMP/bin"
mkdir -p "$BIN"
cat > "$BIN/rclone-attrappe" <<'ATTRAPPE'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
echo "${OFFSITE_ZIEL_ID:-}|${OFFSITE_KONFIG_DIR:-}|$*" >> "$FAKE_LOG.ziele"
[ -z "${FAKE_STDERR:-}" ] || echo "$FAKE_STDERR" >&2
pos=() incl="" excl=""
while [ $# -gt 0 ]; do
    case "$1" in
        --include) incl="$2"; shift 2 ;;
        --exclude) excl="$2"; shift 2 ;;
        --*) shift ;;
        *) pos+=("$1"); shift ;;
    esac
done
# FAKE_JE_ZIEL=1: jedes Ziel hat sein eigenes Fake-Ziel unter $FAKE_ZIEL/<id>.
# FAKE_LSF_FEHLER_ZIEL=<id>: lsf scheitert (Exit 1) nur für dieses Ziel.
[ -z "${FAKE_JE_ZIEL:-}" ] || FAKE_ZIEL="$FAKE_ZIEL/${OFFSITE_ZIEL_ID:-}"
ziel_pfad() { echo "$FAKE_ZIEL/${1#convoyplan-offsite:}"; }
# FAKE_KILL_ZIEL=<id>: das Kind dieses Ziels stirbt hart (SIGKILL), bevor es einen
# Stand schreibt — wie bei OOM. Gesucht wird der Vorfahr mit OFFSITE_RAHMEN=1.
if [ -n "${FAKE_KILL_ZIEL:-}" ] && [ "$FAKE_KILL_ZIEL" = "${OFFSITE_ZIEL_ID:-}" ]; then
    # Alle Vorfahren dazwischen (Befehlsersetzungen sind Subshells des Kindes).
    p=$PPID; opfer=""
    while [ "$p" -gt 1 ]; do
        if tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -qx 'OFFSITE_RAHMEN=1' \
            && tr '\0' ' ' < "/proc/$p/cmdline" | grep -q 'offsite.sh'; then
            opfer="$opfer $p"
        fi
        p="$(awk '{print $4}' "/proc/$p/stat")"
    done
    # shellcheck disable=SC2086
    [ -z "$opfer" ] || kill -9 $opfer
    exit 1
fi
case "${pos[0]:-}" in
    lsf)
        [ -z "${FAKE_LSF_FEHLER:-}" ] || exit "$FAKE_LSF_FEHLER"
        [ "${FAKE_LSF_FEHLER_ZIEL:-}" != "${OFFSITE_ZIEL_ID:-}" ] || [ -z "${FAKE_LSF_FEHLER_ZIEL:-}" ] || exit 1
        mkdir -p "$FAKE_ZIEL"
        ( cd "$FAKE_ZIEL" && for f in */status.json; do [ -f "$f" ] && echo "$f"; done )
        exit 0 ;;
    copy)
        src="$BACKUP_DIR/${pos[1]#/data/}"
        dst="$(ziel_pfad "${pos[2]}")"
        ordner="$(basename "$src")"
        if [ "$ordner" = "${FAKE_FEHLER_ORDNER:-}" ]; then
            echo "Failed to copy: bucket-geheim access denied" >&2
            exit 1
        fi
        mkdir -p "$dst"
        for f in "$src"/*; do
            b="$(basename "$f")"
            if [ "$incl" = "/status.json" ] && [ "$b" != status.json ]; then continue; fi
            if [ "$excl" = "/status.json" ] && [ "$b" = status.json ]; then continue; fi
            cp "$f" "$dst/$b"
        done
        exit 0 ;;
    delete|rmdirs) exit 0 ;;
esac
exit 2
ATTRAPPE
chmod +x "$BIN/rclone-attrappe"

utc_vor_tagen() { date -u -d "@$(( $(date +%s) - $1 * 86400 ))" +%Y-%m-%dT%H:%M:%SZ; }
# ordner <BACKUP_DIR> <name> <alter in Tagen|unvollstaendig>
ordner() {
    mkdir -p "$1/$2"
    head -c 4096 /dev/zero > "$1/$2/database.sql.gz"
    if [ "$3" != unvollstaendig ]; then
        printf '{"beginn": "%s", "ende": "%s", "groesse_bytes": 4096, "version": "x"}\n' \
            "$(utc_vor_tagen "$3")" "$(utc_vor_tagen "$3")" > "$1/$2/status.json"
    fi
}
# konfig <KONFIG_DIR> <modus> [tage]
konfig() {
    mkdir -p "$1"
    cat > "$1/rclone.conf" <<'CONF'
[convoyplan-ziel]
type = s3
provider = IONOS
access_key_id = SCHLUESSEL-GEHEIM
secret_access_key = PASSWORT-GEHEIM
endpoint = s3-eu-central-1.ionoscloud.com

[convoyplan-offsite]
type = crypt
remote = convoyplan-ziel:bucket-geheim/convoyplan
password = KRYPTO-GEHEIM
password2 = SALZ-GEHEIM
CONF
    chmod 600 "$1/rclone.conf"
    printf 'OFFSITE_LOESCHEN=%s\nOFFSITE_AUFBEWAHRUNG_TAGE=%s\n' "$2" "${3:-30}" > "$1/offsite.env"
}
# lauf <fall> [env…] — setzt B, Z, K, L; gibt den Exit-Code aus
lauf() {
    local fall="$1"; shift
    env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" BACKUP_DIR="$TMP/$fall/b" \
        OFFSITE_KONFIG_DIR="$TMP/$fall/k" FAKE_ZIEL="$TMP/$fall/z" FAKE_LOG="$TMP/$fall/rclone.log" "$@" \
        bash "$INST/scripts/offsite.sh" >"$TMP/$fall/out.log" 2>&1
    echo $?
}
vorbereiten() {   # vorbereiten <fall> — legt b, z, k an (k leer)
    mkdir -p "$TMP/$1/b" "$TMP/$1/z" "$TMP/$1/k"
    : > "$TMP/$1/rclone.log"
}

# ── test_nicht_eingerichtet ────────────────────────────────────────────────
F=ne; vorbereiten $F
ordner "$TMP/$F/b" 20261205-030000 1
check "nicht eingerichtet: Exit 0" "$(lauf $F)" 0
check "nicht eingerichtet: offsite.json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite.json")" ja
check "nicht eingerichtet: ergebnis" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" nicht_eingerichtet
check "nicht eingerichtet: kein rclone-Aufruf" "$(wc -l < "$TMP/$F/rclone.log" | tr -d ' ')" 0
check "nicht eingerichtet: Rechte 644" "$(rechte "$TMP/$F/b/offsite.json")" 644
check "nicht eingerichtet: keine Laufmarke" "$(ja test -e "$TMP/$F/b/.offsite-laeuft")" nein
check "nicht eingerichtet: ausloeser Standard" "$(feld "$TMP/$F/b/offsite.json" 'd["ausloeser"]')" zeitplan
check "nicht eingerichtet: ziele leer" "$(feld "$TMP/$F/b/offsite.json" 'd["ziele"]')" "[]"
# Standardort der Konfiguration ist <Installation>/offsite
check "Standard-Konfigurationsort: <Installation>/offsite" \
    "$(env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" BACKUP_DIR="$TMP/$F/b" FAKE_LOG="$TMP/$F/rclone.log" \
        bash "$INST/scripts/offsite.sh" >/dev/null 2>&1; echo $?; feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" \
    "0
nicht_eingerichtet"
konfig "$INST/offsite" server
check "Standard-Konfigurationsort: eingerichtet" \
    "$(env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" BACKUP_DIR="$TMP/$F/b" FAKE_ZIEL="$TMP/$F/z" \
        FAKE_LOG="$TMP/$F/rclone.log" bash "$INST/scripts/offsite.sh" >/dev/null 2>&1; echo $?; \
        feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" \
    "0
ok"
rm -rf "$INST/offsite"

# ── test_laedt_fehlende_vollstaendige / test_unvollstaendig_bleibt_lokal ──
F=lade; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ordner "$TMP/$F/b" 20261201-030000 6              # schon auf dem Ziel
ordner "$TMP/$F/b" 20261205-030000 2              # fehlt auf dem Ziel
ordner "$TMP/$F/b" 20261206-030000 unvollstaendig # ohne status.json
mkdir -p "$TMP/$F/z/20261201-030000"; cp "$TMP/$F/b/20261201-030000/status.json" "$TMP/$F/z/20261201-030000/"
check "laedt: Exit 0" "$(lauf $F OFFSITE_AUSLOESER=portal)" 0
check "laedt: offsite.json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite-standard.json")" ja
check "laedt: ergebnis ok" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" ok
check "laedt: ordner_neu 1" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ordner_neu"]')" 1
check "laedt: bytes_neu > 0" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["bytes_neu"] > 0')" True
check "laedt: fehlender Ordner kopiert" "$(ja test -f "$TMP/$F/z/20261205-030000/database.sql.gz")" ja
check "laedt: status.json mitkopiert" "$(ja test -f "$TMP/$F/z/20261205-030000/status.json")" ja
check "laedt: vorhandener nicht erneut kopiert" "$(anzahl "$TMP/$F/rclone.log" '^copy /data/20261201-030000 ')" 0
check "laedt: Ziel ist convoyplan-offsite:<ordner>" \
    "$(anzahl "$TMP/$F/rclone.log" '^copy /data/20261205-030000 convoyplan-offsite:20261205-030000')" 2
check "unvollstaendig bleibt lokal" "$(ja test -e "$TMP/$F/z/20261206-030000")" nein
check "unvollstaendig: kein copy" "$(anzahl "$TMP/$F/rclone.log" '20261206-030000')" 0
check "laedt: modus anbieter" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["modus"]')" anbieter
check "laedt: aufbewahrung_tage 30" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["aufbewahrung_tage"]')" 30
check "laedt: anbieter = Typ des Ziels" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["anbieter"]')" s3
check "laedt: ausloeser portal" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ausloeser"]')" portal
check "laedt: meldung null" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["meldung"]')" None
check "laedt: beginn/ende ISO" \
    "$(feld "$TMP/$F/b/offsite-standard.json" 'all(__import__("re").fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", d[k]) for k in ("beginn","ende"))')" True
check "laedt: Laufmarke entfernt" "$(ja test -e "$TMP/$F/b/.offsite-laeuft")" nein
check "laedt: Rechte 644" "$(rechte "$TMP/$F/b/offsite-standard.json")" 644
check "laedt: offsite.json einzeiliges Objekt (F5)" "$(wc -l < "$TMP/$F/b/offsite.json" | tr -d ' ')$(head -c1 "$TMP/$F/b/offsite.json")" "1{"
check "laedt: Rahmen ergebnis ok" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" ok
check "laedt: Rahmen ausloeser" "$(feld "$TMP/$F/b/offsite.json" 'd["ausloeser"]')" portal
check "laedt: Altablage = Ziel standard, art s3" "$(feld "$TMP/$F/b/offsite.json" 'd["ziele"][0]["id"] + d["ziele"][0]["art"] + d["ziele"][0]["status"]')" standards3aktiv
check "laedt: Felder genau wie vereinbart" "$(feld "$TMP/$F/b/offsite-standard.json" '" ".join(sorted(d))')" \
    "anbieter aufbewahrung_tage ausloeser beginn bytes_neu ende ergebnis letzte_erfolgreiche meldung modus ordner_neu"
check "anbieter loescht nie (delete)" "$(anzahl "$TMP/$F/rclone.log" '^delete')" 0
check "anbieter loescht nie (rmdirs)" "$(anzahl "$TMP/$F/rclone.log" '^rmdirs')" 0

# ── Zweiter Lauf: nichts Neues ──────────────────────────────────────────────
: > "$TMP/$F/rclone.log"
check "zweiter Lauf: Exit 0" "$(lauf $F)" 0
check "zweiter Lauf: ordner_neu 0" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ordner_neu"]')" 0
check "zweiter Lauf: kein copy" "$(anzahl "$TMP/$F/rclone.log" '^copy')" 0

# ── test_zu_alt_wird_nicht_geladen ─────────────────────────────────────────
F=alt; vorbereiten $F; konfig "$TMP/$F/k" server 7
ordner "$TMP/$F/b" 20261120-030000 10   # älter als 7 Tage
ordner "$TMP/$F/b" 20261204-030000 3
check "zu alt: Exit 0" "$(lauf $F)" 0
check "zu alt: nicht geladen" "$(ja test -e "$TMP/$F/z/20261120-030000")" nein
check "zu alt: juengerer geladen" "$(ja test -f "$TMP/$F/z/20261204-030000/status.json")" ja
check "zu alt: ordner_neu 1" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ordner_neu"]')" 1
check "zu alt: aufbewahrung_tage 7" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["aufbewahrung_tage"]')" 7

# ── test_server_loescht ────────────────────────────────────────────────────
check "server: delete --min-age 7d" "$(anzahl "$TMP/$F/rclone.log" '^delete .*--min-age 7d')" 1
check "server: delete auf convoyplan-offsite:" "$(anzahl "$TMP/$F/rclone.log" '^delete convoyplan-offsite: ')" 1
check "server: rmdirs" "$(anzahl "$TMP/$F/rclone.log" '^rmdirs convoyplan-offsite:')" 1
check "server: Loeschen nach dem Upload" \
    "$(awk '/^copy/{c=NR} /^delete/{d=NR} END{print (c<d)?"ja":"nein"}' "$TMP/$F/rclone.log")" ja
check "server: modus" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["modus"]')" server

# ── Halb hochgeladener Ordner wird nachgeholt ──────────────────────────────
F=halb; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ordner "$TMP/$F/b" 20261205-030000 2
mkdir -p "$TMP/$F/z/20261205-030000"   # Ordner da, status.json fehlt (Abbruch)
check "halb: Exit 0" "$(lauf $F)" 0
check "halb: nachgeholt" "$(ja test -f "$TMP/$F/z/20261205-030000/status.json")" ja
check "halb: ordner_neu 1" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ordner_neu"]')" 1

# ── test_fehler_mittendrin ─────────────────────────────────────────────────
F=fehler; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261203-030000 4
ordner "$TMP/$F/b" 20261204-030000 3
ordner "$TMP/$F/b" 20261205-030000 2
check "Fehler: Exit 1" "$(lauf $F FAKE_FEHLER_ORDNER=20261204-030000)" 1
check "Fehler: offsite.json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite-standard.json")" ja
check "Fehler: ergebnis fehler" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" fehler
check "Fehler: meldung fester Text" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["meldung"]')" \
    "Upload von 20261204-030000 gescheitert"
check "Fehler: ordner_neu zaehlt die gelungenen" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ordner_neu"]')" 1
check "Fehler: Laufmarke entfernt" "$(ja test -e "$TMP/$F/b/.offsite-laeuft")" nein
check "Fehler: Sperrdatei bleibt lesbar" "$(rechte "$TMP/$F/b/.offsite.lock")" 644
check "Fehler: kein Aufraeumen nach Fehler" "$(anzahl "$TMP/$F/rclone.log" '^delete')" 0
check "Fehler: rclone-Ausgabe im Log" "$(ja grep -q 'access denied' "$TMP/$F/out.log")" ja

F=lsf; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ordner "$TMP/$F/b" 20261205-030000 2
check "Ziel nicht erreichbar: Exit 1" "$(lauf $F FAKE_LSF_FEHLER=1)" 1
check "Ziel nicht erreichbar: meldung" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["meldung"]')" \
    "Ziel nicht erreichbar"
check "Ziel nicht erreichbar: kein copy" "$(anzahl "$TMP/$F/rclone.log" '^copy')" 0

# Erster Lauf gegen ein Ziel mit Ordnern: Wurzel fehlt, lsf endet mit 3
F=leer; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ordner "$TMP/$F/b" 20261205-030000 2
check "Ziel leer (lsf Exit 3): Exit 0" "$(lauf $F FAKE_LSF_FEHLER=3)" 0
check "Ziel leer: ergebnis ok" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" ok
check "Ziel leer: ordner_neu 1" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ordner_neu"]')" 1
check "Ziel leer: hochgeladen" "$(ja test -f "$TMP/$F/z/20261205-030000/status.json")" ja
check "Ziel leer: nur lsf und copy, nichts angelegt" "$(grep -cvE '^(lsf|copy) ' "$TMP/$F/rclone.log")" 0

F=env; vorbereiten $F; konfig "$TMP/$F/k" irgendwas
check "falscher Modus: Exit 1" "$(lauf $F)" 1
check "falscher Modus: ergebnis fehler" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" fehler
check "falscher Modus: modus null" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["modus"]')" None
check "falscher Modus: kein rclone" "$(wc -l < "$TMP/$F/rclone.log" | tr -d ' ')" 0
konfig "$TMP/$F/k" server 0
check "Tage 0: Exit 1" "$(lauf $F)" 1
check "Tage 0: kein rclone" "$(wc -l < "$TMP/$F/rclone.log" | tr -d ' ')" 0
konfig "$TMP/$F/k" server 30; rm -f "$TMP/$F/k/rclone.conf"
check "ohne rclone.conf: Exit 1" "$(lauf $F)" 1
check "ohne rclone.conf: ergebnis fehler" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" fehler

# Typ ueber einen anders benannten Ziel-Remote (remote = <name>:)
F=typ; vorbereiten $F; konfig "$TMP/$F/k" server
cat > "$TMP/$F/k/rclone.conf" <<'CONF'
[onedrive-privat]
type = onedrive
token = {"access_token":"TOKEN-GEHEIM"}

[convoyplan-offsite]
type = crypt
remote = onedrive-privat:Sicherung/convoyplan
password = KRYPTO-GEHEIM
CONF
check "Typ: Exit 0" "$(lauf $F)" 0
check "Typ: anbieter onedrive" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["anbieter"]')" onedrive

# ── test_sperre ────────────────────────────────────────────────────────────
F=sperre; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
echo '{"ergebnis": "vorher"}' > "$TMP/$F/b/offsite.json"
echo '{"beginn": "laufend"}' > "$TMP/$F/b/.offsite-laeuft"
RC="$(env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/k" \
    FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" flock "$TMP/$F/b/.offsite.lock" \
    bash "$INST/scripts/offsite.sh" >"$TMP/$F/out.log" 2>&1; echo $?)"
check "Sperre: Exit 75" "$RC" 75
check "Sperre: offsite.json unveraendert" "$(cat "$TMP/$F/b/offsite.json")" '{"ergebnis": "vorher"}'
check "Sperre: Laufmarke des laufenden bleibt" "$(cat "$TMP/$F/b/.offsite-laeuft")" '{"beginn": "laufend"}'
check "Sperre: kein rclone" "$(wc -l < "$TMP/$F/rclone.log" | tr -d ' ')" 0
check "Sperre: nicht die Sperre der Sicherung" "$(ja test -e "$TMP/$F/b/.lock")" nein

# Ohne flock: mkdir-Sperre (wie backup.sh)
OHNE="$TMP/ohne-flock"
mkdir -p "$OHNE"
for t in bash env date mkdir chmod find du cut cat rm sed tail head awk grep \
         mv cp dirname basename stat wc tr ls sort mktemp sleep kill; do
    for d in /usr/local/bin /usr/bin /bin; do
        if [ -x "$d/$t" ]; then ln -sf "$d/$t" "$OHNE/$t"; break; fi
    done
done
F=mkdir; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
ohne() { env PATH="$BIN:$OHNE" RCLONE="$BIN/rclone-attrappe" BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/k" \
    FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" bash "$INST/scripts/offsite.sh" >"$TMP/$F/out.log" 2>&1; echo $?; }
check "ohne flock: Exit 0" "$(ohne)" 0
check "ohne flock: ergebnis ok" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" ok
check "ohne flock: Sperrverzeichnis aufgeraeumt" "$(ja test -e "$TMP/$F/b/.offsite.lock.d")" nein
mkdir -p "$TMP/$F/b/.offsite.lock.d"; echo $$ > "$TMP/$F/b/.offsite.lock.d/pid"
check "ohne flock: Sperre gehalten Exit 75" "$(ohne)" 75
echo 999999 > "$TMP/$F/b/.offsite.lock.d/pid"
check "ohne flock: verwaiste Sperre uebernommen" "$(ohne)" 0

# ── test_status_ohne_zielangaben / test_json_gueltig ──────────────────────
F=geheim; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261204-030000 3
ordner "$TMP/$F/b" 20261205-030000 2
lauf $F FAKE_STDERR='ERROR : bucket-geheim: AccessDenied' FAKE_FEHLER_ORDNER=20261205-030000 >/dev/null
check "geheim: offsite.json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite-standard.json")" ja
for wort in bucket-geheim convoyplan-ziel convoyplan-offsite SCHLUESSEL-GEHEIM PASSWORT-GEHEIM \
            KRYPTO-GEHEIM SALZ-GEHEIM ionoscloud IONOS "$TMP/$F/k"; do
    check "geheim: '$wort' nicht in offsite.json" "$(ja grep -q -- "$wort" "$TMP/$F/b/offsite-standard.json")" nein
done
lauf $F FAKE_STDERR='ERROR : bucket-geheim: AccessDenied' >/dev/null
for wort in bucket-geheim SCHLUESSEL-GEHEIM PASSWORT-GEHEIM KRYPTO-GEHEIM SALZ-GEHEIM ionoscloud "$TMP/$F/k"; do
    check "geheim: '$wort' nicht in offsite.json (Rahmen)" "$(ja grep -q -- "$wort" "$TMP/$F/b/offsite.json")" nein
done
check "geheim: auch bei Erfolg gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite-standard.json")" ja
check "geheim: bucket nicht bei Erfolg" "$(ja grep -q bucket-geheim "$TMP/$F/b/offsite-standard.json")" nein
# Laufmarke waehrend des Laufs: die Attrappe kopiert sie beim ersten Aufruf heraus
F=marke; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
cat > "$BIN/rclone-marke" <<'MARKE'
#!/usr/bin/env bash
[ -e "$FAKE_ZIEL/../marke.json" ] || cp "$BACKUP_DIR/.offsite-laeuft" "$FAKE_ZIEL/../marke.json"
[ -e "$FAKE_ZIEL/../marke.json" ] && stat -c %a "$BACKUP_DIR/.offsite-laeuft" > "$FAKE_ZIEL/../marke.rechte"
exec "$(dirname "$0")/rclone-attrappe" "$@"
MARKE
chmod +x "$BIN/rclone-marke"
check "Laufmarke: Exit 0" "$(lauf $F RCLONE="$BIN/rclone-marke" OFFSITE_AUSLOESER='por"tal')" 0
check "Laufmarke: gueltig" "$(ja json_gueltig "$TMP/$F/marke.json")" ja
check "Laufmarke: Felder" "$(feld "$TMP/$F/marke.json" '" ".join(sorted(d))')" "ausloeser beginn pid"
check "Laufmarke: ausloeser unverfaelscht" "$(feld "$TMP/$F/marke.json" 'd["ausloeser"]')" 'por"tal'
check "Laufmarke: Rechte 644" "$(cat "$TMP/$F/marke.rechte")" 644

# ── Container-Aufruf: Konfiguration beschreibbar, Sicherungen nur lesend ──
# docker-Attrappe statt RCLONE: protokolliert den Aufruf und schreibt die
# rclone.conf neu wie rclone beim Erneuern eines Tokens (hier mit 644).
F=docker; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
DBIN="$TMP/docker-bin"
mkdir -p "$DBIN"
cat > "$DBIN/docker" <<'DOCKER'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
if [ "$1" = run ]; then
    for a in "$@"; do
        case "$a" in *:/config/rclone:*)
            k="${a%%:/config/rclone:*}"
            cp "$k/rclone.conf" "$k/.neu" && mv "$k/.neu" "$k/rclone.conf" && chmod 644 "$k/rclone.conf" ;;
        esac
    done
fi
exit 0
DOCKER
chmod +x "$DBIN/docker"
RC="$(env PATH="$DBIN:$PATH" BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/k" FAKE_LOG="$TMP/$F/rclone.log" \
    bash "$INST/scripts/offsite.sh" >"$TMP/$F/out.log" 2>&1; echo $?)"
check "Container: Exit 0" "$RC" 0
check "Container: fuenf rclone-Aufrufe (lsf, 2x copy, delete, rmdirs)" "$(anzahl "$TMP/$F/rclone.log" '^run')" 5
check "Container: Konfiguration rw gemountet" \
    "$(anzahl "$TMP/$F/rclone.log" "^run .*-v $TMP/$F/k:/config/rclone:rw ")" "$(anzahl "$TMP/$F/rclone.log" '^run')"
check "Container: Konfiguration nie ro" "$(anzahl "$TMP/$F/rclone.log" '/config/rclone:ro')" 0
check "Container: Sicherungen ro gemountet" \
    "$(anzahl "$TMP/$F/rclone.log" "^run .*-v $TMP/$F/b:/data:ro ")" "$(anzahl "$TMP/$F/rclone.log" '^run')"
check "Container: festgelegtes Image" "$(anzahl "$TMP/$F/rclone.log" 'rclone/rclone:[0-9.]*@sha256:')" \
    "$(anzahl "$TMP/$F/rclone.log" '^run')"
check "Container: rclone.conf bleibt 600" "$(rechte "$TMP/$F/k/rclone.conf")" 600

# Installation nur lesend (Updater): chmod auf rclone.conf scheitert still
F=ro; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
cat > "$BIN/chmod" <<'CHMOD'
#!/usr/bin/env bash
case "$*" in *rclone.conf*) echo "chmod: Read-only file system" >&2; exit 1 ;; esac
exec /bin/chmod "$@"
CHMOD
/bin/chmod +x "$BIN/chmod"
check "nur lesend: Exit 0" "$(lauf $F)" 0
check "nur lesend: ergebnis ok" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" ok
check "nur lesend: keine chmod-Meldung" "$(ja grep -q 'Read-only' "$TMP/$F/out.log")" nein
rm -f "$BIN/chmod"

# ── letzte_erfolgreiche bleibt nach einem Fehler ───────────────────────────
F=letzte; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
check "letzte: Exit 0" "$(lauf $F)" 0
check "letzte: bei ok = ende" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["letzte_erfolgreiche"] == d["ende"] != None')" True
ERSTE="$(feld "$TMP/$F/b/offsite-standard.json" 'd["letzte_erfolgreiche"]')"
ordner "$TMP/$F/b" 20261206-030000 2
lauf $F FAKE_FEHLER_ORDNER=20261206-030000 >/dev/null
check "letzte: Fehler" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" fehler
check "letzte: nach Fehler uebernommen" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["letzte_erfolgreiche"]')" "$ERSTE"
check "letzte: json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite-standard.json")" ja
rm -f "$TMP/$F/k/offsite.env"
lauf $F >/dev/null
check "letzte: ohne Ziel nicht_eingerichtet" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" nicht_eingerichtet
check "letzte: Statusdatei des entfernten Ziels weg" "$(ja test -e "$TMP/$F/b/offsite-standard.json")" nein
F=letzte2; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
echo '{"ergebnis": "ok", "letzte_erfolgreiche": "gestern; rm -rf"}' > "$TMP/$F/b/offsite-standard.json"
lauf $F FAKE_FEHLER_ORDNER=20261205-030000 >/dev/null
check "letzte: Muell in alter Datei -> null" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["letzte_erfolgreiche"]')" None
check "letzte: Muell, json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite-standard.json")" ja

# ── Mehrere Ziele ──────────────────────────────────────────────────────────
# ziel_anlegen <fall> <id> <modus> [zusätzliche ziel.env-Zeilen…]
ziel_anlegen() {
    local f="$1" id="$2" modus="$3" d; shift 3
    d="$TMP/$f/k/ziele/$id"
    konfig "$d" "$modus"
    rm -f "$d/offsite.env"
    { printf 'OFFSITE_NAME=Ziel %s\nOFFSITE_ART=s3\nOFFSITE_LOESCHEN=%s\nOFFSITE_AUFBEWAHRUNG_TAGE=30\n' "$id" "$modus"
      [ $# -eq 0 ] || printf '%s\n' "$@"; } > "$d/ziel.env"
}
mehrlauf() { local f="$1"; shift; lauf "$f" FAKE_JE_ZIEL=1 "$@"; }
zl() { feld "$TMP/$1/b/offsite.json" "$2"; }

F=mehr; vorbereiten $F
ziel_anlegen $F a anbieter; ziel_anlegen $F b server
ordner "$TMP/$F/b" 20261205-030000 2
check "mehrere Ziele: Exit 0" "$(mehrlauf $F)" 0
check "mehrere Ziele: a bekommt den Ordner" "$(ja test -f "$TMP/$F/z/a/20261205-030000/status.json")" ja
check "mehrere Ziele: b bekommt den Ordner" "$(ja test -f "$TMP/$F/z/b/20261205-030000/status.json")" ja
check "mehrere Ziele: offsite.json gueltig, eine Zeile" "$(ja json_gueltig "$TMP/$F/b/offsite.json")$(wc -l < "$TMP/$F/b/offsite.json" | tr -d ' ')" ja1
check "mehrere Ziele: Felder des Rahmens" "$(zl $F '" ".join(sorted(d))')" "ausloeser beginn ende ergebnis ziele"
check "mehrere Ziele: zwei Eintraege in Namensreihenfolge" "$(zl $F '[z["id"] for z in d["ziele"]]')" "['a', 'b']"
check "mehrere Ziele: Eintrag-Felder" "$(zl $F '" ".join(sorted(d["ziele"][0]))')" \
    "aktiv_ab anbieter art aufbewahrung_tage beginn bytes_neu ende ergebnis id letzte_erfolgreiche meldung modus name ordner_neu pausiert status"
check "mehrere Ziele: Name und Art aus ziel.env" "$(zl $F 'd["ziele"][1]["name"] + "/" + d["ziele"][1]["art"] + "/" + d["ziele"][1]["modus"]')" "Ziel b/s3/server"
check "mehrere Ziele: ergebnis ok je Ziel" "$(zl $F 'd["ziele"][0]["ergebnis"] + d["ziele"][1]["ergebnis"] + str(d["ziele"][0]["ordner_neu"])')" okok1
check "mehrere Ziele: aktiv, nicht pausiert" "$(zl $F 'd["ziele"][0]["status"] + str(d["ziele"][0]["pausiert"]) + str(d["ziele"][0]["aktiv_ab"])')" aktivFalseNone
check "mehrere Ziele: offsite-a.json und offsite-b.json" "$(ja test -f "$TMP/$F/b/offsite-a.json" -a -f "$TMP/$F/b/offsite-b.json")" ja
check "mehrere Ziele: Statusdateien 644" "$(rechte "$TMP/$F/b/offsite-a.json")$(rechte "$TMP/$F/b/offsite.json")" 644644
check "mehrere Ziele: Konfig je Ziel gemountet (nacheinander)" "$(cut -d'|' -f1 "$TMP/$F/rclone.log.ziele" | uniq | tr '\n' ' ')" "a b "
check "mehrere Ziele: Laufmarke und Kind-Sperre weg" "$(ja test -e "$TMP/$F/b/.offsite-laeuft")" nein
check "mehrere Ziele: Marker im Skript" "$(ja grep -q 'offsite/ziele' "$OFFSITE")" ja

# test_eines_scheitert_andere_laufen
F=eins; vorbereiten $F
ziel_anlegen $F a anbieter; ziel_anlegen $F b server
ordner "$TMP/$F/b" 20261205-030000 2
check "a scheitert: Exit 1" "$(mehrlauf $F FAKE_LSF_FEHLER_ZIEL=a)" 1
check "a scheitert: b laedt trotzdem" "$(ja test -f "$TMP/$F/z/b/20261205-030000/status.json")" ja
check "a scheitert: Gesamt fehler" "$(zl $F 'd["ergebnis"]')" fehler
check "a scheitert: Eintraege fehler/ok" "$(zl $F 'd["ziele"][0]["ergebnis"] + "/" + d["ziele"][1]["ergebnis"]')" fehler/ok
check "a scheitert: feste Meldung" "$(zl $F 'd["ziele"][0]["meldung"]')" "Ziel nicht erreichbar"
check "a scheitert: Rahmen-JSON gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite.json")" ja

# test_pausiert_uebersprungen
F=pause; vorbereiten $F
ziel_anlegen $F a anbieter OFFSITE_PAUSIERT=1; ziel_anlegen $F b server
ordner "$TMP/$F/b" 20261205-030000 2
check "pausiert: Exit 0" "$(mehrlauf $F)" 0
check "pausiert: kein Aufruf mit seiner Konfig" "$(grep -c '^a|' "$TMP/$F/rclone.log.ziele")" 0
check "pausiert: nichts am Ziel" "$(ja test -e "$TMP/$F/z/a")" nein
check "pausiert: status pausiert" "$(zl $F 'd["ziele"][0]["status"] + str(d["ziele"][0]["pausiert"])')" pausiertTrue
check "pausiert: b lief" "$(zl $F 'd["ziele"][1]["status"] + d["ziele"][1]["ergebnis"]')" aktivok
check "pausiert: Gesamt ok" "$(zl $F 'd["ergebnis"]')" ok
# übersprungen: letzter Stand bleibt sichtbar
ziel_anlegen $F a anbieter
mehrlauf $F >/dev/null
ERSTE_A="$(feld "$TMP/$F/b/offsite-a.json" 'd["ende"]')"
ziel_anlegen $F a anbieter OFFSITE_PAUSIERT=1
mehrlauf $F >/dev/null
check "pausiert: letzter Stand des Ziels bleibt" "$(zl $F 'd["ziele"][0]["ergebnis"] + d["ziele"][0]["ende"]')" "ok$ERSTE_A"
check "pausiert: letzte_erfolgreiche bleibt" "$(zl $F 'd["ziele"][0]["letzte_erfolgreiche"]')" "$ERSTE_A"

# test_wartend_uebersprungen
F=wart; vorbereiten $F
SPAETER="$(date -u -d "@$(( $(date +%s) + 3600 ))" +%Y-%m-%dT%H:%M:%SZ)"
ziel_anlegen $F a anbieter "OFFSITE_AKTIV_AB=$SPAETER"
mkdir -p "$TMP/$F/k/ziele/a/neu"
printf '[convoyplan-ziel]\ntype = s3\nsecret_access_key = NEU-MARKER\n' > "$TMP/$F/k/ziele/a/neu/rclone.conf"
printf 'OFFSITE_NAME=NEU-MARKER\n' > "$TMP/$F/k/ziele/a/neu/ziel.env"
ordner "$TMP/$F/b" 20261205-030000 2
check "wartend: Exit 0" "$(mehrlauf $F)" 0
check "wartend: nichts hochgeladen" "$(ja test -e "$TMP/$F/z/a")" nein
check "wartend: status wartend mit aktiv_ab" "$(zl $F 'd["ziele"][0]["status"] + d["ziele"][0]["aktiv_ab"]')" "wartend$SPAETER"
check "wartend: neu/ nie gelesen" "$(cat "$TMP/$F/out.log" "$TMP/$F/b"/offsite*.json | grep -c 'NEU-MARKER\|/neu')" 0
check "wartend: kein Aufruf" "$(ja test -e "$TMP/$F/rclone.log.ziele")" nein
ziel_anlegen $F a anbieter "OFFSITE_AKTIV_AB=$(date -u -d "@$(( $(date +%s) - 60 ))" +%Y-%m-%dT%H:%M:%SZ)"
check "aktiv_ab erreicht: laeuft" "$(mehrlauf $F)$(zl $F 'd["ziele"][0]["status"]')" "0aktiv"

# Kein UTC-Zeitpunkt in OFFSITE_AKTIV_AB: wartend (fail closed), Anzeige = Verhalten
for wert in 1 morgen 2026-12-09 "2026-12-09 10:00:00"; do
    F=wartmuell; rm -rf "$TMP/$F"; vorbereiten $F
    ziel_anlegen $F a anbieter "OFFSITE_AKTIV_AB=$wert"
    ordner "$TMP/$F/b" 20261205-030000 2
    check "AKTIV_AB '$wert': Exit 0" "$(mehrlauf $F)" 0
    check "AKTIV_AB '$wert': wartend, nichts hochgeladen" "$(zl $F 'd["ziele"][0]["status"]')$(ja test -e "$TMP/$F/z/a")" wartendnein
    check "AKTIV_AB '$wert': kein Aufruf" "$(ja test -e "$TMP/$F/rclone.log.ziele")" nein
done

# Unbekannte OFFSITE_ART: Fehler des Ziels mit festem Text, kein Upload, andere laufen
for wert in ftp S3 "s3 x" ""; do
    F=artmuell; rm -rf "$TMP/$F"; vorbereiten $F
    ziel_anlegen $F a anbieter; ziel_anlegen $F b server
    sed -i "s/^OFFSITE_ART=.*/OFFSITE_ART=$wert/" "$TMP/$F/k/ziele/a/ziel.env"
    ordner "$TMP/$F/b" 20261205-030000 2
    check "ART '$wert': Exit 1" "$(mehrlauf $F)" 1
    check "ART '$wert': a fehler mit festem Text, art null" \
        "$(zl $F 'd["ziele"][0]["ergebnis"] + "/" + d["ziele"][0]["meldung"] + "/" + str(d["ziele"][0]["art"])')" \
        "fehler/ziel.env: OFFSITE_ART ist unbekannt/None"
    check "ART '$wert': a ohne Aufruf, nichts am Ziel" "$(grep -c '^a|' "$TMP/$F/rclone.log.ziele")$(ja test -e "$TMP/$F/z/a")" 0nein
    check "ART '$wert': b lief" "$(zl $F 'd["ziele"][1]["ergebnis"]')" ok
done
for wert in s3 rclone webdav sftp onedrive rclone_typ; do
    F=artgut; rm -rf "$TMP/$F"; vorbereiten $F; ziel_anlegen $F a anbieter
    sed -i "s/^OFFSITE_ART=.*/OFFSITE_ART=$wert/" "$TMP/$F/k/ziele/a/ziel.env"
    ordner "$TMP/$F/b" 20261205-030000 2
    check "ART '$wert': gültig, lädt" "$(mehrlauf $F)$(zl $F 'd["ziele"][0]["art"]')" "0$wert"
done

# Ein Kind stirbt, bevor es seinen Stand schreibt: Eintrag fehler, nicht der alte Stand
F=kill; vorbereiten $F
ziel_anlegen $F a anbieter; ziel_anlegen $F b server
ordner "$TMP/$F/b" 20261205-030000 2
mehrlauf $F >/dev/null
ALT_OK="$(feld "$TMP/$F/b/offsite-a.json" 'd["letzte_erfolgreiche"]')"
sleep 1
check "Kind getötet: Exit 1" "$(mehrlauf $F FAKE_KILL_ZIEL=a)" 1
check "Kind getötet: Eintrag fehler mit festem Text" "$(zl $F 'd["ziele"][0]["ergebnis"] + "/" + d["ziele"][0]["meldung"]')" "fehler/Upload des Ziels abgebrochen"
check "Kind getötet: letzte_erfolgreiche bleibt" "$(zl $F 'd["ziele"][0]["letzte_erfolgreiche"]')" "$ALT_OK"
check "Kind getötet: Gesamt fehler, b ok" "$(zl $F 'd["ergebnis"] + d["ziele"][1]["ergebnis"]')" fehlerok
check "Kind getötet: offsite-a.json gültig" "$(ja json_gueltig "$TMP/$F/b/offsite-a.json")" ja
F=kill2; vorbereiten $F; ziel_anlegen $F a anbieter
ordner "$TMP/$F/b" 20261205-030000 2
check "Kind getötet, nie gelaufen: Exit 1" "$(mehrlauf $F FAKE_KILL_ZIEL=a)" 1
check "Kind getötet, nie gelaufen: Eintrag fehler, nicht fehlend" "$(zl $F 'd["ziele"][0]["ergebnis"] + str(d["ziele"][0]["letzte_erfolgreiche"])')" fehlerNone

# test_alte_ablage_ist_standard
F=alt2; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ordner "$TMP/$F/b" 20261205-030000 2
check "Altablage: Exit 0" "$(mehrlauf $F)" 0
check "Altablage: Ziel standard geladen" "$(ja test -f "$TMP/$F/z/standard/20261205-030000/status.json")" ja
check "Altablage: offsite-standard.json" "$(feld "$TMP/$F/b/offsite-standard.json" 'd["ergebnis"]')" ok
check "Altablage: eine Eintrag standard" "$(zl $F '[z["id"] for z in d["ziele"]]')" "['standard']"
ziel_anlegen $F standard server
: > "$TMP/$F/rclone.log.ziele"
mehrlauf $F >/dev/null
check "ziele/standard/ geht vor" "$(zl $F 'd["ziele"][0]["modus"] + str(len(d["ziele"]))')" server1
check "ziele/standard/: Konfig dort" "$(grep -c "k/ziele/standard|" "$TMP/$F/rclone.log.ziele")" "$(wc -l < "$TMP/$F/rclone.log.ziele" | tr -d ' ')" 
# Altablage neben weiteren Zielen
F=alt3; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ziel_anlegen $F zweit server
ordner "$TMP/$F/b" 20261205-030000 2
mehrlauf $F >/dev/null
check "Altablage neben ziele/: beide" "$(zl $F '[z["id"] for z in d["ziele"]]')" "['standard', 'zweit']"

# test_unbekannte_statusdatei_entfernt
F=weg; vorbereiten $F
ziel_anlegen $F a anbieter
echo '{}' > "$TMP/$F/b/offsite-weg.json"
ordner "$TMP/$F/b" 20261205-030000 2
mehrlauf $F >/dev/null
check "unbekannte Statusdatei entfernt" "$(ja test -e "$TMP/$F/b/offsite-weg.json")" nein
check "bekannte Statusdatei bleibt" "$(ja test -f "$TMP/$F/b/offsite-a.json")" ja

# test_rahmen_sperre
F=rsperre; vorbereiten $F; ziel_anlegen $F a anbieter
echo '{"ergebnis": "vorher"}' > "$TMP/$F/b/offsite.json"
RC="$(env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/k" \
    FAKE_JE_ZIEL=1 FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" flock "$TMP/$F/b/.offsite.lock" \
    bash "$INST/scripts/offsite.sh" >"$TMP/$F/out.log" 2>&1; echo $?)"
check "Rahmen-Sperre: Exit 75" "$RC" 75
check "Rahmen-Sperre: offsite.json unveraendert" "$(cat "$TMP/$F/b/offsite.json")" '{"ergebnis": "vorher"}'
check "Rahmen-Sperre: kein rclone" "$(ja test -e "$TMP/$F/rclone.log.ziele")" nein

# Einzellauf ohne Rahmen: eigene Sperre, eigene Statusdatei, Laufmarke
F=einzel; vorbereiten $F; ziel_anlegen $F a anbieter
ordner "$TMP/$F/b" 20261205-030000 2
check "Einzellauf: Exit 0" "$(lauf $F FAKE_JE_ZIEL=1 OFFSITE_ZIEL_ID=a OFFSITE_KONFIG_DIR="$TMP/$F/k/ziele/a")" 0
check "Einzellauf: offsite-a.json ok" "$(feld "$TMP/$F/b/offsite-a.json" 'd["ergebnis"]')" ok
check "Einzellauf: kein offsite.json" "$(ja test -e "$TMP/$F/b/offsite.json")" nein
check "Einzellauf: Sperrdatei angelegt" "$(ja test -f "$TMP/$F/b/.offsite.lock")" ja
F=einzel2; vorbereiten $F; ziel_anlegen $F a anbieter
ordner "$TMP/$F/b" 20261205-030000 2
: > "$TMP/$F/b/.offsite.lock"
RC="$(env PATH="$BIN:$PATH" RCLONE="$BIN/rclone-attrappe" BACKUP_DIR="$TMP/$F/b" OFFSITE_KONFIG_DIR="$TMP/$F/k/ziele/a" \
    OFFSITE_RAHMEN=1 OFFSITE_ZIEL_ID=a FAKE_JE_ZIEL=1 FAKE_ZIEL="$TMP/$F/z" FAKE_LOG="$TMP/$F/rclone.log" \
    flock "$TMP/$F/b/.offsite.lock" bash "$INST/scripts/offsite.sh" >"$TMP/$F/out.log" 2>&1; echo $?)"
check "Einzellauf im Rahmen: ignoriert die Sperre des Rahmens" "$RC" 0
check "Einzellauf im Rahmen: keine Laufmarke" "$(ja test -e "$TMP/$F/b/.offsite-laeuft")" nein
check "Einzellauf: ungueltige id Exit 2" "$(lauf $F OFFSITE_ZIEL_ID='../x')" 2

# Einzellauf ohne Rahmen respektiert Pause und Wartezeit wie der Rahmen (sonst umginge er die 24 h)
SPAETER="$(date -u -d "@$(( $(date +%s) + 3600 ))" +%Y-%m-%dT%H:%M:%SZ)"
for zeile in OFFSITE_PAUSIERT=1 "OFFSITE_AKTIV_AB=$SPAETER" OFFSITE_AKTIV_AB=morgen; do
    F=einzelbremse; rm -rf "$TMP/$F"; vorbereiten $F; ziel_anlegen $F a anbieter "$zeile"
    ordner "$TMP/$F/b" 20261205-030000 2
    check "Einzellauf '$zeile': Exit 0" "$(lauf $F FAKE_JE_ZIEL=1 OFFSITE_ZIEL_ID=a OFFSITE_KONFIG_DIR="$TMP/$F/k/ziele/a")" 0
    check "Einzellauf '$zeile': nichts hochgeladen, kein rclone" \
        "$(ja test -e "$TMP/$F/z/a")$(ja test -s "$TMP/$F/rclone.log")" neinnein
    check "Einzellauf '$zeile': kein Status, keine Laufmarke" \
        "$(ja test -e "$TMP/$F/b/offsite-a.json")$(ja test -e "$TMP/$F/b/.offsite-laeuft")" neinnein
done
F=einzelbremse; rm -rf "$TMP/$F"; vorbereiten $F
ziel_anlegen $F a anbieter "OFFSITE_AKTIV_AB=$(date -u -d "@$(( $(date +%s) - 60 ))" +%Y-%m-%dT%H:%M:%SZ)"
ordner "$TMP/$F/b" 20261205-030000 2
check "Einzellauf, aktiv_ab erreicht: laedt" \
    "$(lauf $F FAKE_JE_ZIEL=1 OFFSITE_ZIEL_ID=a OFFSITE_KONFIG_DIR="$TMP/$F/k/ziele/a")$(ja test -f "$TMP/$F/z/a/20261205-030000/status.json")" 0ja

# mehrere Ziele: keine Zugangsdaten im Status
F=mehr
for wort in bucket-geheim SCHLUESSEL-GEHEIM PASSWORT-GEHEIM KRYPTO-GEHEIM SALZ-GEHEIM ionoscloud "$TMP/$F/k"; do
    check "mehrere Ziele: '$wort' in keiner offsite*.json" "$(cat "$TMP/$F/b"/offsite*.json | grep -c -- "$wort")" 0
done

if [ "$FAILED" -ne 0 ]; then
    echo "test_offsite: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_offsite: alles ok"
echo "ALLE TESTS GRUEN"
