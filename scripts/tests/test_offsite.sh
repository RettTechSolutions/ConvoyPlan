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
ziel_pfad() { echo "$FAKE_ZIEL/${1#convoyplan-offsite:}"; }
case "${pos[0]:-}" in
    lsf)
        [ -z "${FAKE_LSF_FEHLER:-}" ] || exit "$FAKE_LSF_FEHLER"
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
check "laedt: offsite.json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite.json")" ja
check "laedt: ergebnis ok" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" ok
check "laedt: ordner_neu 1" "$(feld "$TMP/$F/b/offsite.json" 'd["ordner_neu"]')" 1
check "laedt: bytes_neu > 0" "$(feld "$TMP/$F/b/offsite.json" 'd["bytes_neu"] > 0')" True
check "laedt: fehlender Ordner kopiert" "$(ja test -f "$TMP/$F/z/20261205-030000/database.sql.gz")" ja
check "laedt: status.json mitkopiert" "$(ja test -f "$TMP/$F/z/20261205-030000/status.json")" ja
check "laedt: vorhandener nicht erneut kopiert" "$(anzahl "$TMP/$F/rclone.log" '^copy /data/20261201-030000 ')" 0
check "laedt: Ziel ist convoyplan-offsite:<ordner>" \
    "$(anzahl "$TMP/$F/rclone.log" '^copy /data/20261205-030000 convoyplan-offsite:20261205-030000')" 2
check "unvollstaendig bleibt lokal" "$(ja test -e "$TMP/$F/z/20261206-030000")" nein
check "unvollstaendig: kein copy" "$(anzahl "$TMP/$F/rclone.log" '20261206-030000')" 0
check "laedt: modus anbieter" "$(feld "$TMP/$F/b/offsite.json" 'd["modus"]')" anbieter
check "laedt: aufbewahrung_tage 30" "$(feld "$TMP/$F/b/offsite.json" 'd["aufbewahrung_tage"]')" 30
check "laedt: anbieter = Typ des Ziels" "$(feld "$TMP/$F/b/offsite.json" 'd["anbieter"]')" s3
check "laedt: ausloeser portal" "$(feld "$TMP/$F/b/offsite.json" 'd["ausloeser"]')" portal
check "laedt: meldung null" "$(feld "$TMP/$F/b/offsite.json" 'd["meldung"]')" None
check "laedt: beginn/ende ISO" \
    "$(feld "$TMP/$F/b/offsite.json" 'all(__import__("re").fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", d[k]) for k in ("beginn","ende"))')" True
check "laedt: Laufmarke entfernt" "$(ja test -e "$TMP/$F/b/.offsite-laeuft")" nein
check "laedt: Rechte 644" "$(rechte "$TMP/$F/b/offsite.json")" 644
check "laedt: Felder genau wie vereinbart" "$(feld "$TMP/$F/b/offsite.json" '" ".join(sorted(d))')" \
    "anbieter aufbewahrung_tage ausloeser beginn bytes_neu ende ergebnis letzte_erfolgreiche meldung modus ordner_neu"
check "anbieter loescht nie (delete)" "$(anzahl "$TMP/$F/rclone.log" '^delete')" 0
check "anbieter loescht nie (rmdirs)" "$(anzahl "$TMP/$F/rclone.log" '^rmdirs')" 0

# ── Zweiter Lauf: nichts Neues ──────────────────────────────────────────────
: > "$TMP/$F/rclone.log"
check "zweiter Lauf: Exit 0" "$(lauf $F)" 0
check "zweiter Lauf: ordner_neu 0" "$(feld "$TMP/$F/b/offsite.json" 'd["ordner_neu"]')" 0
check "zweiter Lauf: kein copy" "$(anzahl "$TMP/$F/rclone.log" '^copy')" 0

# ── test_zu_alt_wird_nicht_geladen ─────────────────────────────────────────
F=alt; vorbereiten $F; konfig "$TMP/$F/k" server 7
ordner "$TMP/$F/b" 20261120-030000 10   # älter als 7 Tage
ordner "$TMP/$F/b" 20261204-030000 3
check "zu alt: Exit 0" "$(lauf $F)" 0
check "zu alt: nicht geladen" "$(ja test -e "$TMP/$F/z/20261120-030000")" nein
check "zu alt: juengerer geladen" "$(ja test -f "$TMP/$F/z/20261204-030000/status.json")" ja
check "zu alt: ordner_neu 1" "$(feld "$TMP/$F/b/offsite.json" 'd["ordner_neu"]')" 1
check "zu alt: aufbewahrung_tage 7" "$(feld "$TMP/$F/b/offsite.json" 'd["aufbewahrung_tage"]')" 7

# ── test_server_loescht ────────────────────────────────────────────────────
check "server: delete --min-age 7d" "$(anzahl "$TMP/$F/rclone.log" '^delete .*--min-age 7d')" 1
check "server: delete auf convoyplan-offsite:" "$(anzahl "$TMP/$F/rclone.log" '^delete convoyplan-offsite: ')" 1
check "server: rmdirs" "$(anzahl "$TMP/$F/rclone.log" '^rmdirs convoyplan-offsite:')" 1
check "server: Loeschen nach dem Upload" \
    "$(awk '/^copy/{c=NR} /^delete/{d=NR} END{print (c<d)?"ja":"nein"}' "$TMP/$F/rclone.log")" ja
check "server: modus" "$(feld "$TMP/$F/b/offsite.json" 'd["modus"]')" server

# ── Halb hochgeladener Ordner wird nachgeholt ──────────────────────────────
F=halb; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ordner "$TMP/$F/b" 20261205-030000 2
mkdir -p "$TMP/$F/z/20261205-030000"   # Ordner da, status.json fehlt (Abbruch)
check "halb: Exit 0" "$(lauf $F)" 0
check "halb: nachgeholt" "$(ja test -f "$TMP/$F/z/20261205-030000/status.json")" ja
check "halb: ordner_neu 1" "$(feld "$TMP/$F/b/offsite.json" 'd["ordner_neu"]')" 1

# ── test_fehler_mittendrin ─────────────────────────────────────────────────
F=fehler; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261203-030000 4
ordner "$TMP/$F/b" 20261204-030000 3
ordner "$TMP/$F/b" 20261205-030000 2
check "Fehler: Exit 1" "$(lauf $F FAKE_FEHLER_ORDNER=20261204-030000)" 1
check "Fehler: offsite.json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite.json")" ja
check "Fehler: ergebnis fehler" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" fehler
check "Fehler: meldung fester Text" "$(feld "$TMP/$F/b/offsite.json" 'd["meldung"]')" \
    "Upload von 20261204-030000 gescheitert"
check "Fehler: ordner_neu zaehlt die gelungenen" "$(feld "$TMP/$F/b/offsite.json" 'd["ordner_neu"]')" 1
check "Fehler: Laufmarke entfernt" "$(ja test -e "$TMP/$F/b/.offsite-laeuft")" nein
check "Fehler: Sperrdatei bleibt lesbar" "$(rechte "$TMP/$F/b/.offsite.lock")" 644
check "Fehler: kein Aufraeumen nach Fehler" "$(anzahl "$TMP/$F/rclone.log" '^delete')" 0
check "Fehler: rclone-Ausgabe im Log" "$(ja grep -q 'access denied' "$TMP/$F/out.log")" ja

F=lsf; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ordner "$TMP/$F/b" 20261205-030000 2
check "Ziel nicht erreichbar: Exit 1" "$(lauf $F FAKE_LSF_FEHLER=1)" 1
check "Ziel nicht erreichbar: meldung" "$(feld "$TMP/$F/b/offsite.json" 'd["meldung"]')" \
    "Ziel nicht erreichbar"
check "Ziel nicht erreichbar: kein copy" "$(anzahl "$TMP/$F/rclone.log" '^copy')" 0

# Erster Lauf gegen ein Ziel mit Ordnern: Wurzel fehlt, lsf endet mit 3
F=leer; vorbereiten $F; konfig "$TMP/$F/k" anbieter
ordner "$TMP/$F/b" 20261205-030000 2
check "Ziel leer (lsf Exit 3): Exit 0" "$(lauf $F FAKE_LSF_FEHLER=3)" 0
check "Ziel leer: ergebnis ok" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" ok
check "Ziel leer: ordner_neu 1" "$(feld "$TMP/$F/b/offsite.json" 'd["ordner_neu"]')" 1
check "Ziel leer: hochgeladen" "$(ja test -f "$TMP/$F/z/20261205-030000/status.json")" ja
check "Ziel leer: nur lsf und copy, nichts angelegt" "$(grep -cvE '^(lsf|copy) ' "$TMP/$F/rclone.log")" 0

F=env; vorbereiten $F; konfig "$TMP/$F/k" irgendwas
check "falscher Modus: Exit 1" "$(lauf $F)" 1
check "falscher Modus: ergebnis fehler" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" fehler
check "falscher Modus: modus null" "$(feld "$TMP/$F/b/offsite.json" 'd["modus"]')" None
check "falscher Modus: kein rclone" "$(wc -l < "$TMP/$F/rclone.log" | tr -d ' ')" 0
konfig "$TMP/$F/k" server 0
check "Tage 0: Exit 1" "$(lauf $F)" 1
check "Tage 0: kein rclone" "$(wc -l < "$TMP/$F/rclone.log" | tr -d ' ')" 0
konfig "$TMP/$F/k" server 30; rm -f "$TMP/$F/k/rclone.conf"
check "ohne rclone.conf: Exit 1" "$(lauf $F)" 1
check "ohne rclone.conf: ergebnis fehler" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" fehler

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
check "Typ: anbieter onedrive" "$(feld "$TMP/$F/b/offsite.json" 'd["anbieter"]')" onedrive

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
check "ohne flock: ergebnis ok" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" ok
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
check "geheim: offsite.json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite.json")" ja
for wort in bucket-geheim convoyplan-ziel convoyplan-offsite SCHLUESSEL-GEHEIM PASSWORT-GEHEIM \
            KRYPTO-GEHEIM SALZ-GEHEIM ionoscloud IONOS "$TMP/$F/k"; do
    check "geheim: '$wort' nicht in offsite.json" "$(ja grep -q -- "$wort" "$TMP/$F/b/offsite.json")" nein
done
lauf $F FAKE_STDERR='ERROR : bucket-geheim: AccessDenied' >/dev/null
check "geheim: auch bei Erfolg gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite.json")" ja
check "geheim: bucket nicht bei Erfolg" "$(ja grep -q bucket-geheim "$TMP/$F/b/offsite.json")" nein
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
check "nur lesend: ergebnis ok" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" ok
check "nur lesend: keine chmod-Meldung" "$(ja grep -q 'Read-only' "$TMP/$F/out.log")" nein
rm -f "$BIN/chmod"

# ── letzte_erfolgreiche bleibt nach einem Fehler ───────────────────────────
F=letzte; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
check "letzte: Exit 0" "$(lauf $F)" 0
check "letzte: bei ok = ende" "$(feld "$TMP/$F/b/offsite.json" 'd["letzte_erfolgreiche"] == d["ende"] != None')" True
ERSTE="$(feld "$TMP/$F/b/offsite.json" 'd["letzte_erfolgreiche"]')"
ordner "$TMP/$F/b" 20261206-030000 2
lauf $F FAKE_FEHLER_ORDNER=20261206-030000 >/dev/null
check "letzte: Fehler" "$(feld "$TMP/$F/b/offsite.json" 'd["ergebnis"]')" fehler
check "letzte: nach Fehler uebernommen" "$(feld "$TMP/$F/b/offsite.json" 'd["letzte_erfolgreiche"]')" "$ERSTE"
check "letzte: json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite.json")" ja
rm -f "$TMP/$F/k/offsite.env"
lauf $F >/dev/null
check "letzte: nicht eingerichtet uebernimmt" "$(feld "$TMP/$F/b/offsite.json" 'd["letzte_erfolgreiche"]')" "$ERSTE"
F=letzte2; vorbereiten $F; konfig "$TMP/$F/k" server
ordner "$TMP/$F/b" 20261205-030000 2
echo '{"ergebnis": "ok", "letzte_erfolgreiche": "gestern; rm -rf"}' > "$TMP/$F/b/offsite.json"
lauf $F FAKE_FEHLER_ORDNER=20261205-030000 >/dev/null
check "letzte: Muell in alter Datei -> null" "$(feld "$TMP/$F/b/offsite.json" 'd["letzte_erfolgreiche"]')" None
check "letzte: Muell, json gueltig" "$(ja json_gueltig "$TMP/$F/b/offsite.json")" ja

if [ "$FAILED" -ne 0 ]; then
    echo "test_offsite: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_offsite: alles ok"
