#!/usr/bin/env bash
#
# ConvoyPlan — Kopie außer Haus: lädt fertige Instanzsicherungen verschlüsselt
# (rclone crypt) an ein Ziel außerhalb des Servers.
#
# Aufruf:  scripts/offsite.sh   (ohne Argumente; von backup.sh nach einer
#          Sicherung oder vom Updater auf „Jetzt hochladen“)
#
# Env: BACKUP_DIR, OFFSITE_AUSLOESER (zeitplan|portal|…, nur für den Status),
#      OFFSITE_KONFIG_DIR (Vorgabe <Installation>/offsite),
#      RCLONE (Testhaken: Befehl statt `docker run … rclone/rclone`)
#
# Konfiguration nur auf dem Server, nie in BACKUP_DIR:
#   <OFFSITE_KONFIG_DIR>/rclone.conf  Ziel-Remote und crypt-Remote convoyplan-offsite
#   <OFFSITE_KONFIG_DIR>/offsite.env  OFFSITE_LOESCHEN=anbieter|server,
#                                     OFFSITE_AUFBEWAHRUNG_TAGE (Vorgabe 30)
# Ohne offsite.env ist nichts eingerichtet: Ergebnis nicht_eingerichtet, Exit 0.
#
# An die Wurzel von BACKUP_DIR (Rechte 644, gespiegelt vom Updater):
#   .offsite.lock    Sperre — läuft schon ein Upload, Exit 75 ohne Änderung
#   .offsite-laeuft  {"beginn","ausloeser","pid"}, solange einer läuft
#   offsite.json     {"ergebnis":"ok"|"fehler"|"nicht_eingerichtet","beginn","ende",
#                     "ordner_neu","bytes_neu","modus","aufbewahrung_tage","anbieter",
#                     "meldung","ausloeser","letzte_erfolgreiche"}
#                    letzte_erfolgreiche: bei ok das ende dieses Laufs, sonst der Wert der
#                    vorigen offsite.json (nur UTC-Zeit, sonst null) — so bleibt die letzte
#                    gelungene Übertragung nach einem Fehler sichtbar.
# Kein Remote-Name, Bucket, Pfad, Token oder Passwort im Status: „anbieter“ ist nur
# der Typ des Ziel-Remotes (s3, onedrive, …), „meldung“ ein fester Text je Schritt.
# Die Ausgabe von rclone geht nur ins Protokoll (stdout/stderr des Aufrufers).
#
# Hochgeladen werden vollständige Ordner (mit status.json), deren beginn jünger
# als OFFSITE_AUFBEWAHRUNG_TAGE ist und die auf dem Ziel nicht vollständig liegen.
# status.json geht als letzte Datei hinaus; ein Ordner auf dem Ziel ohne sie
# (abgebrochener Upload) wird nachgeholt, rclone überspringt Vorhandenes.
# Modus server: danach `rclone delete --min-age <N>d` und `rmdirs`. Modus
# anbieter: der Server löscht nie (Object Lock, Lifecycle-Regel im Bucket).
#
# Exit: 0 ok oder nicht eingerichtet, 75 Sperre gehalten, 1 Fehler.
#
# Läuft auf dem Host (GNU coreutils) und im Updater-Container (busybox, root,
# Docker-Socket, Installation unter demselben absoluten Pfad): nur Optionen, die
# beide kennen (du -sk, date -u -d @…, flock -n), JSON ohne jq.
set -euo pipefail

# rclone als Wegwerf-Container, per Tag und Digest festgelegt (Index-Digest von
# Docker Hub, gilt für alle Architekturen). Heben: Tag und Digest zusammen.
RCLONE_IMAGE="rclone/rclone:1.76.0@sha256:7cbeec24a44f206067597c0368be4de90ae19a64d5113c7d1938bd737a81e466"
# Name des crypt-Remotes in rclone.conf; alles geht über ihn, nie am Ziel vorbei.
CRYPT_REMOTE="convoyplan-offsite"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

# ── Hilfen (wie in backup.sh; offsite.sh läuft eigenständig) ────────────────

_json_str() {
    local LC_ALL=C s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//$'\n'/\\n}"
    s="${s//$'\t'/\\t}"
    s="${s//$'\r'/\\r}"
    s="${s//[$'\001'-$'\037'$'\177']/}"
    printf '"%s"' "$s"
}
_json_str_oder_null() {
    if [ -n "$1" ]; then _json_str "$1"; else printf 'null'; fi
}
_jetzt() { date -u +%Y-%m-%dT%H:%M:%SZ; }
_groesse_bytes() {
    local kb
    kb="$(du -sk "$1" 2>/dev/null | cut -f1)" || kb=0
    case "$kb" in ''|*[!0-9]*) kb=0 ;; esac
    echo $((kb * 1024))
}
_status_schreiben() {
    local ziel="$1" tmp
    tmp="$(dirname "$ziel")/.$(basename "$ziel").tmp"
    cat > "$tmp"
    chmod 644 "$tmp"
    mv -f "$tmp" "$ziel"
}
_status_zeit() {
    local wert
    [ -f "$1" ] || return 0
    wert="$(sed -n "s/.*\"$2\": *\"\([^\"]*\)\".*/\1/p" "$1" 2>/dev/null | head -n 1)"
    case "$wert" in
        [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z) echo "$wert" ;;
    esac
}

# KEY=value aus offsite.env, ohne die Datei auszuführen; Anführungszeichen weg.
_env_wert() {
    sed -n "s/^$1=//p" "$KONFIG_DIR/offsite.env" 2>/dev/null | tail -n 1 | tr -d "\"'\r"
}

# Wert eines Schlüssels in einem Abschnitt der rclone.conf (INI); leer, wenn er fehlt.
_konf_wert() {
    awk -v abschnitt="[$1]" -v schluessel="$2" '
        /^[ \t]*\[/ { z = $0; gsub(/[ \t]/, "", z); drin = (z == abschnitt); next }
        drin {
            i = index($0, "="); if (i == 0) next
            k = substr($0, 1, i - 1); gsub(/^[ \t]+|[ \t]+$/, "", k)
            if (k != schluessel) next
            v = substr($0, i + 1); gsub(/^[ \t]+|[ \t\r]+$/, "", v)
            print v; exit
        }' "$KONFIG_DIR/rclone.conf" 2>/dev/null || true
}

# Typ des Ziel-Remotes unter dem crypt-Remote — nur der Typ, nie Name oder Pfad.
# remote = <name>:<pfad> → type des Abschnitts <name>; ohne „:“ ein lokaler Pfad.
_anbieter() {
    local remote name typ
    remote="$(_konf_wert "$CRYPT_REMOTE" remote)"
    [ -n "$remote" ] || return 0
    case "$remote" in
        *:*) name="${remote%%:*}" ;;
        *) echo local; return 0 ;;
    esac
    [ -n "$name" ] || return 0
    typ="$(_konf_wert "$name" type)"
    case "$typ" in
        ''|*[!a-z0-9_-]*) ;;
        *) echo "$typ" ;;
    esac
}

# rclone aufrufen: im Container. Die Sicherungen nur lesend; die Konfiguration
# beschreibbar, weil rclone erneuerte OAuth-Token (OneDrive u. a.) in die
# rclone.conf zurückschreibt — nur lesend verfiele der Zugang nach etwa 90 Tagen.
_rclone() {
    if [ -n "${RCLONE:-}" ]; then
        # shellcheck disable=SC2086  # Testhaken: Befehl samt Argumenten
        $RCLONE "$@"
    else
        docker run --rm \
            -v "$KONFIG_DIR":/config/rclone:rw \
            -v "$BACKUP_DIR":/data:ro \
            -e RCLONE_CONFIG=/config/rclone/rclone.conf \
            "$RCLONE_IMAGE" "$@"
    fi
}

# Sperre wie backup.sh, aber eigene Datei: ein Upload darf neben einer Sicherung laufen.
SPERRE_DIR=""
_sperren() {
    : >> "$BACKUP_DIR/.offsite.lock"
    chmod 644 "$BACKUP_DIR/.offsite.lock"
    if command -v flock >/dev/null 2>&1; then
        exec 8>>"$BACKUP_DIR/.offsite.lock"
        flock -n 8 || return 1
        return 0
    fi
    local halter
    if ! mkdir "$BACKUP_DIR/.offsite.lock.d" 2>/dev/null; then
        halter="$(cat "$BACKUP_DIR/.offsite.lock.d/pid" 2>/dev/null || true)"
        case "$halter" in ''|*[!0-9]*) halter="" ;; esac
        if [ -n "$halter" ] && kill -0 "$halter" 2>/dev/null; then
            return 1
        fi
        echo "[offsite] verwaiste Sperre (PID ${halter:-?}) wird übernommen"
        rm -rf "$BACKUP_DIR/.offsite.lock.d"
        mkdir "$BACKUP_DIR/.offsite.lock.d" 2>/dev/null || return 1
    fi
    echo $$ > "$BACKUP_DIR/.offsite.lock.d/pid"
    SPERRE_DIR="$BACKUP_DIR/.offsite.lock.d"
}

_status() {   # _status <ergebnis> — schreibt offsite.json aus den Laufvariablen
    local tage ende letzte
    case "$TAGE" in ''|*[!0-9]*) tage=null ;; *) tage="$TAGE" ;; esac
    ende="$(_jetzt)"
    if [ "$1" = ok ]; then
        letzte="$ende"
    else
        letzte="$(_status_zeit "$BACKUP_DIR/offsite.json" letzte_erfolgreiche)"
    fi
    if [ -n "$letzte" ]; then letzte="\"$letzte\""; else letzte=null; fi
    printf '{"ergebnis": "%s", "beginn": "%s", "ende": "%s", "ordner_neu": %s, "bytes_neu": %s, "modus": %s, "aufbewahrung_tage": %s, "anbieter": %s, "meldung": %s, "ausloeser": %s, "letzte_erfolgreiche": %s}\n' \
        "$1" "$BEGINN" "$ende" "$ORDNER_NEU" "$BYTES_NEU" "$(_json_str_oder_null "$MODUS")" \
        "$tage" "$(_json_str_oder_null "$ANBIETER")" "$(_json_str_oder_null "$MELDUNG")" \
        "$(_json_str "$AUSLOESER")" "$letzte" \
        | _status_schreiben "$BACKUP_DIR/offsite.json"
}

# Ende jedes Laufs nach erworbener Sperre, auch bei Abbruch (set -e, Signal).
_abschluss() {
    local rc=$? ergebnis=ok
    set +e
    if [ "$rc" -ne 0 ] || [ "$FERTIG" != 1 ]; then
        ergebnis=fehler
        [ -n "$MELDUNG" ] || MELDUNG="$SCHRITT gescheitert"
        echo "[offsite] FEHLER: $MELDUNG" >&2
    fi
    _status "$ergebnis"
    # rclone schreibt die Datei beim Erneuern eines Tokens neu; sie bleibt 600.
    # Im Updater ist die Installation nur lesend gemountet: dort scheitert chmod still.
    [ ! -f "$KONFIG_DIR/rclone.conf" ] || chmod 600 "$KONFIG_DIR/rclone.conf" 2>/dev/null || true
    rm -f "$BACKUP_DIR/.offsite-laeuft"
    [ -z "$SPERRE_DIR" ] || rm -rf "$SPERRE_DIR"
    [ "$ergebnis" = ok ] || [ "$rc" -ne 0 ] || rc=1
    exit "$rc"
}

_fehler() {   # _fehler <meldung> — fester Text, nie die Ausgabe von rclone
    MELDUNG="$1"
    exit 1
}

# ── Ablauf ──────────────────────────────────────────────────────────────────

BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
KONFIG_DIR="${OFFSITE_KONFIG_DIR:-$ROOT_DIR/offsite}"
AUSLOESER="${OFFSITE_AUSLOESER:-zeitplan}"

mkdir -p "$BACKUP_DIR"
if ! _sperren; then
    echo "[offsite] Ein Upload läuft bereits — dieser Lauf endet ohne Änderung." >&2
    exit 75   # EX_TEMPFAIL; offsite.json und .offsite-laeuft gehören dem laufenden
fi

BEGINN="$(_jetzt)"
ORDNER_NEU=0
BYTES_NEU=0
MODUS=""
TAGE=""
ANBIETER=""
MELDUNG=""
FERTIG=0
SCHRITT="Vorbereitung"

if [ ! -f "$KONFIG_DIR/offsite.env" ]; then
    echo "[offsite] keine Kopie außer Haus eingerichtet ($KONFIG_DIR/offsite.env fehlt)"
    MELDUNG="Keine Kopie außer Haus eingerichtet"
    _status nicht_eingerichtet
    [ -z "$SPERRE_DIR" ] || rm -rf "$SPERRE_DIR"
    exit 0
fi

trap _abschluss EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
printf '{"beginn": "%s", "ausloeser": %s, "pid": %s}\n' "$BEGINN" "$(_json_str "$AUSLOESER")" "$$" \
    | _status_schreiben "$BACKUP_DIR/.offsite-laeuft"

SCHRITT="Prüfung der Einrichtung"
MODUS="$(_env_wert OFFSITE_LOESCHEN)"
case "$MODUS" in
    anbieter|server) ;;
    *) MODUS=""; _fehler "offsite.env: OFFSITE_LOESCHEN muss anbieter oder server sein" ;;
esac
TAGE="$(_env_wert OFFSITE_AUFBEWAHRUNG_TAGE)"; TAGE="${TAGE:-30}"
case "$TAGE" in
    ''|*[!0-9]*|0*) TAGE=""; _fehler "offsite.env: OFFSITE_AUFBEWAHRUNG_TAGE muss eine Zahl über 0 sein" ;;
esac
[ -f "$KONFIG_DIR/rclone.conf" ] || _fehler "rclone.conf fehlt"
ANBIETER="$(_anbieter)"

# Grenze als UTC-Zeitpunkt: ISO-Zeiten in UTC lassen sich als Text vergleichen.
GRENZE="$(date -u -d "@$(( $(date +%s) - TAGE * 86400 ))" +%Y-%m-%dT%H:%M:%SZ)"

SCHRITT="Abfrage des Ziels"
echo "[offsite] Modus $MODUS, Aufbewahrung $TAGE Tage, Ziel vom Typ ${ANBIETER:-unbekannt}"
# Vollständig auf dem Ziel = <ordner>/status.json liegt dort.
# Exit 3 = Verzeichnis fehlt: beim ersten Lauf gegen ein Ziel mit Ordnern
# (OneDrive, SFTP, lokal) gibt es die Wurzel des crypt-Remotes noch nicht. Das
# Ziel gilt dann als leer; angelegt wird nichts, das tut copy selbst.
LSF_RC=0
VORHANDEN="$(_rclone lsf --files-only --recursive --max-depth 2 --include "/*/status.json" "$CRYPT_REMOTE:")" \
    || LSF_RC=$?
case "$LSF_RC" in
    0) ;;
    3) echo "[offsite] Ziel noch leer (Verzeichnis fehlt)"; VORHANDEN="" ;;
    *) _fehler "Ziel nicht erreichbar" ;;
esac

for d in "$BACKUP_DIR"/20*/; do
    [ -d "$d" ] || continue
    name="$(basename "$d")"
    case "$name" in *[!0-9A-Za-z._-]*) continue ;; esac
    if [ ! -f "$d/status.json" ]; then
        echo "[offsite] $name: unvollständig, bleibt lokal"
        continue
    fi
    beginn="$(_status_zeit "$d/status.json" beginn)"
    if [ -z "$beginn" ] || [[ "$beginn" < "$GRENZE" ]]; then
        echo "[offsite] $name: älter als $TAGE Tage oder ohne Zeit, wird nicht geladen"
        continue
    fi
    if printf '%s\n' "$VORHANDEN" | grep -Fxq "$name/status.json"; then
        continue
    fi
    echo "[offsite] lade $name hoch…"
    # Erst alles außer status.json, dann status.json: sie belegt auf dem Ziel,
    # dass der Ordner vollständig ist.
    if ! _rclone copy "/data/$name" "$CRYPT_REMOTE:$name" --exclude /status.json \
        || ! _rclone copy "/data/$name" "$CRYPT_REMOTE:$name" --include /status.json; then
        _fehler "Upload von $name gescheitert"
    fi
    ORDNER_NEU=$((ORDNER_NEU + 1))
    # Größe des lokalen Ordners (du -sk), nicht die übertragenen Bytes.
    BYTES_NEU=$((BYTES_NEU + $(_groesse_bytes "$d")))
done

if [ "$MODUS" = server ]; then
    SCHRITT="Aufräumen auf dem Ziel"
    echo "[offsite] lösche auf dem Ziel, was älter als $TAGE Tage ist…"
    _rclone delete "$CRYPT_REMOTE:" --min-age "${TAGE}d" || _fehler "Aufräumen auf dem Ziel gescheitert"
    _rclone rmdirs "$CRYPT_REMOTE:" --leave-root || _fehler "Aufräumen auf dem Ziel gescheitert"
fi

FERTIG=1
echo "[offsite] fertig — $ORDNER_NEU Ordner, $BYTES_NEU Bytes hochgeladen"
