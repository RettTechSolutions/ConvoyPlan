#!/usr/bin/env bash
#
# ConvoyPlan backup — PostgreSQL dump + uploaded files + TLS material.
# Produces a timestamped folder under ./backups (configurable via BACKUP_DIR).
#
# Usage:   scripts/backup.sh
# Cron:    0 3 * * *  /opt/convoyplan/scripts/backup.sh >> /var/log/convoyplan-backup.log 2>&1
#
# Env overrides: COMPOSE_PROJECT_NAME, POSTGRES_USER, POSTGRES_DB, DB_CONTAINER,
#                BACKEND_CONTAINER, BACKUP_DIR, BACKUP_RETENTION_DAYS,
#                BACKUP_AUSLOESER (timer|zeitplan|portal|…, nur für den Status; ohne
#                Angabe "timer"), BACKUP_ZEITPLAN (updater: der Updater führt den
#                Zeitplan, der systemd-Timer ist nur Rückfall)
# Aus der .env: SICHERUNG_ZIEL (Ziel bei Läufen vom Timer oder von Hand, wenn der
#               Zeitplan beim Updater liegt), BACKUP_RETENTION_DAYS, BACKUP_ZEITPLAN
#
# Neben den Ordnern schreibt das Skript an die Wurzel von BACKUP_DIR (Rechte 644,
# gelesen vom Updater, der sie fürs Admin-Portal spiegelt):
#   .lock              Sperre — läuft schon eine Sicherung, Exit 75 ohne Änderung
#   .laeuft            {"beginn","ausloeser","pid"}, solange eine läuft
#   letzter-lauf.json  {"ergebnis":"ok"|"fehler","beginn","ende","ordner","meldung","ausloeser"}
#   sicherungen.json   {"ziel","aufbewahrung_tage","sicherungen":[{"ordner","beginn","ende",
#                       "groesse_bytes","vollstaendig","pruefsummen_ok"}]}, neueste zuerst
#                       (nach beginn in UTC — der Ordnername trägt die Ortszeit)
# und je Ordner zuletzt status.json {"beginn","ende","groesse_bytes","version"}.
#
# Läuft auf dem Host (GNU coreutils) und im Updater-Container (busybox): nur
# Optionen, die beide kennen (du -sk, date -u +…, flock -n), JSON ohne jq.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

# ── Status für das Portal ───────────────────────────────────────────────────

# JSON-Zeichenkette samt Anführungszeichen: \ und " maskiert, Zeilenumbruch,
# Tab und CR als Escape, übrige Steuerzeichen entfernt.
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
# Wie _json_str, aber leer → null.
_json_str_oder_null() {
    if [ -n "$1" ]; then _json_str "$1"; else printf 'null'; fi
}
_jetzt() { date -u +%Y-%m-%dT%H:%M:%SZ; }
# Größe eines Verzeichnisses in Bytes (du -sk: GNU und busybox).
_groesse_bytes() {
    local kb
    kb="$(du -sk "$1" 2>/dev/null | cut -f1)" || kb=0
    case "$kb" in ''|*[!0-9]*) kb=0 ;; esac
    echo $((kb * 1024))
}
# Datei atomar und lesbar (644) an ihren Platz bringen: Inhalt kommt über stdin.
_status_schreiben() {
    local ziel="$1" tmp
    tmp="$(dirname "$ziel")/.$(basename "$ziel").tmp"
    cat > "$tmp"
    chmod 644 "$tmp"
    mv -f "$tmp" "$ziel"
}

# Zeitfeld aus einer status.json (einzeilig, von diesem Skript geschrieben);
# leer, wenn es fehlt oder kein UTC-ISO-Zeitpunkt ist.
_status_zeit() {
    local wert
    [ -f "$1" ] || return 0
    wert="$(sed -n "s/.*\"$2\": *\"\([^\"]*\)\".*/\1/p" "$1" 2>/dev/null | head -n 1)"
    case "$wert" in
        [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z) echo "$wert" ;;
    esac
}

# sicherungen.json: alle Ordner 20*, neueste zuerst — sortiert nach `beginn` aus
# status.json (UTC), nicht nach dem Namen: der Name trägt die Ortszeit dessen, der
# sicherte, und Host (Europe/Berlin) und Updater-Container (UTC) sichern beide.
# Ohne status.json zählt die Änderungszeit des Ordners (UTC), ersatzweise der Name.
# vollstaendig = status.json liegt (sie entsteht als letzte Datei). pruefsummen_ok
# ist nur für den Ordner dieses Laufs true (SHA256SUMS gerade geschrieben); alle
# anderen bleiben null — sha256sum -c über jede Sicherung bei jedem Lauf wäre bei
# großen Backups zu teuer.
_index_schreiben() {
    local d name schluessel mtime beginn ende erster=1 pruef aufbewahrung
    case "$RETENTION_DAYS" in ''|*[!0-9]*) aufbewahrung=null ;; *) aufbewahrung="$RETENTION_DAYS" ;; esac
    {
        printf '{"ziel": %s, "aufbewahrung_tage": %s, "sicherungen": [' \
            "$(_json_str "$BACKUP_DIR")" "$aufbewahrung"
        for d in "$BACKUP_DIR"/20*/; do
            [ -d "$d" ] || continue
            name="$(basename "$d")"
            schluessel="$(_status_zeit "$d/status.json" beginn)"
            if [ -z "$schluessel" ]; then
                mtime="$(stat -c %Y "$d" 2>/dev/null || true)"
                case "$mtime" in ''|*[!0-9]*) mtime="" ;; esac
                [ -z "$mtime" ] || schluessel="$(date -u -d "@$mtime" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || true)"
            fi
            printf '%s\t%s\n' "${schluessel:-$name}" "$name"
        done | sort -r | while IFS="$(printf '\t')" read -r _ name; do
            pruef=null
            if [ "$name" = "$TS" ] && [ "$PRUEFSUMMEN_OK" = 1 ]; then pruef=true; fi
            beginn="$(_status_zeit "$BACKUP_DIR/$name/status.json" beginn)"
            ende="$(_status_zeit "$BACKUP_DIR/$name/status.json" ende)"
            [ "$erster" = 1 ] || printf ', '
            erster=0
            printf '{"ordner": %s, "beginn": %s, "ende": %s, "groesse_bytes": %s, "vollstaendig": %s, "pruefsummen_ok": %s}' \
                "$(_json_str "$name")" "$(_json_str_oder_null "$beginn")" "$(_json_str_oder_null "$ende")" \
                "$(_groesse_bytes "$BACKUP_DIR/$name")" \
                "$([ -f "$BACKUP_DIR/$name/status.json" ] && echo true || echo false)" "$pruef"
        done
        printf ']}\n'
    } | _status_schreiben "$BACKUP_DIR/sicherungen.json"
}

# Sperre: flock, wo vorhanden (Host und busybox); sonst ein Verzeichnis per
# mkdir (atomar) mit PID, damit ein abgestürzter Lauf nicht ewig sperrt.
SPERRE_DIR=""
_sperren() {
    : >> "$BACKUP_DIR/.lock"
    chmod 644 "$BACKUP_DIR/.lock"
    if command -v flock >/dev/null 2>&1; then
        exec 9>>"$BACKUP_DIR/.lock"
        flock -n 9 || return 1
        return 0
    fi
    local halter
    if ! mkdir "$BACKUP_DIR/.lock.d" 2>/dev/null; then
        halter="$(cat "$BACKUP_DIR/.lock.d/pid" 2>/dev/null || true)"
        case "$halter" in ''|*[!0-9]*) halter="" ;; esac
        if [ -n "$halter" ] && kill -0 "$halter" 2>/dev/null; then
            return 1
        fi
        echo "[backup] verwaiste Sperre (PID ${halter:-?}) wird übernommen"
        rm -rf "$BACKUP_DIR/.lock.d"
        mkdir "$BACKUP_DIR/.lock.d" 2>/dev/null || return 1
    fi
    echo $$ > "$BACKUP_DIR/.lock.d/pid"
    SPERRE_DIR="$BACKUP_DIR/.lock.d"
}

# Ende jedes Laufs nach erworbener Sperre, auch bei Abbruch (set -e, exit 1,
# Signal): letzter-lauf.json und Index schreiben, .laeuft entfernen.
_abschluss() {
    local rc=$? ergebnis=ok meldung="" fehler=""
    set +e
    if [ "$rc" -ne 0 ] || [ "$FERTIG" != 1 ]; then
        ergebnis=fehler
        meldung="${SCHRITT} fehlgeschlagen"
        if [ -n "$FEHLER_LOG" ] && [ -s "$FEHLER_LOG" ]; then
            cat "$FEHLER_LOG" >&2
            fehler="$(tail -n 1 "$FEHLER_LOG")"
            [ -z "$fehler" ] || meldung="$meldung: $fehler"
        fi
        echo "[backup] FEHLER: $meldung" >&2
    fi
    _index_schreiben
    printf '{"ergebnis": "%s", "beginn": "%s", "ende": "%s", "ordner": %s, "meldung": %s, "ausloeser": %s}\n' \
        "$ergebnis" "$BEGINN" "$(_jetzt)" "$(_json_str_oder_null "$ORDNER")" \
        "$(_json_str_oder_null "$meldung")" "$(_json_str "$AUSLOESER")" \
        | _status_schreiben "$BACKUP_DIR/letzter-lauf.json"
    rm -f "$BACKUP_DIR/.laeuft"
    [ -z "$FEHLER_LOG" ] || rm -f "$FEHLER_LOG"
    [ -z "$SPERRE_DIR" ] || rm -rf "$SPERRE_DIR"
    [ "$ergebnis" = ok ] || [ "$rc" -ne 0 ] || rc=1
    # Kopie außer Haus erst jetzt: Status endgültig, .laeuft weg, Sperre frei.
    # Der Exit-Code der Sicherung bleibt, was auch immer offsite.sh meldet.
    if [ "$ergebnis" = ok ] && [ "$rc" -eq 0 ]; then
        exec 9>&-
        _offsite_nachlauf
    fi
    exit "$rc"
}

# offsite.sh startet nur, wenn es neben diesem Skript liegt und ausführbar ist
# (Installationen von vor der Funktion haben es nicht). Eigene Sperre, eigener
# Status; ein Fehler dort ändert nichts an der Sicherung.
_offsite_nachlauf() {
    [ -x "$SCRIPT_DIR/offsite.sh" ] || return 0
    echo "[backup] Kopie außer Haus…"
    OFFSITE_AUSLOESER="$AUSLOESER" BACKUP_DIR="$BACKUP_DIR" "$SCRIPT_DIR/offsite.sh" || \
        echo "[backup] Kopie außer Haus endete mit Exit $? — die Sicherung selbst ist ok." >&2
    return 0
}

# ── Konfiguration ───────────────────────────────────────────────────────────

# Read a single KEY=value from .env WITHOUT sourcing the file. Sourcing executes
# it, so an unquoted value such as `JAVA_OPTS=-Xmx6g -Xms1g …` would be run as a
# command and abort the script under `set -e` (and is a code-execution risk).
env_get() {
    [ -f "$ROOT_DIR/.env" ] || return 0
    sed -n "s/^$1=//p" "$ROOT_DIR/.env" | tail -n1
}

# Precedence: explicit environment variable > .env value > built-in default.
PROJECT="${COMPOSE_PROJECT_NAME:-$(env_get COMPOSE_PROJECT_NAME)}"; PROJECT="${PROJECT:-convoyplan}"
PG_USER="${POSTGRES_USER:-$(env_get POSTGRES_USER)}"; PG_USER="${PG_USER:-convoyplan}"
PG_DB="${POSTGRES_DB:-$(env_get POSTGRES_DB)}"; PG_DB="${PG_DB:-convoyplan}"
DB_CONTAINER="${DB_CONTAINER:-${PROJECT}-db-1}"
BACKEND_CONTAINER="${BACKEND_CONTAINER:-${PROJECT}-backend-1}"
BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
# Wer führt den Zeitplan? "updater": der Updater (Portal); der systemd-Timer sichert
# dann nur, wenn der Updater es versäumt hat.
ZEITPLAN="${BACKUP_ZEITPLAN:-$(env_get BACKUP_ZEITPLAN | tr -d '"')}"
# Leer, wenn niemand einen Auslöser nannte (Timer der Unit, Aufruf von Hand): im
# Status steht dann "timer".
AUSLOESER_GESETZT="${BACKUP_AUSLOESER:-}"
AUSLOESER="${AUSLOESER_GESETZT:-timer}"
# Auch aus der .env: ein Lauf aus dem Portal (Updater) kennt die Umgebung der
# systemd-Unit nicht; der Installer schreibt den Wert deshalb auch dorthin.
# Beim Zeitplan im Updater gilt die .env — nur sie ändert sich, wenn das Portal
# die Aufbewahrung ändert; die Unit behielte sonst ihren alten Wert.
if [ "$ZEITPLAN" = updater ]; then
    RETENTION_DAYS="$(env_get BACKUP_RETENTION_DAYS | tr -d '"')"
    RETENTION_DAYS="${RETENTION_DAYS:-${BACKUP_RETENTION_DAYS:-30}}"
else
    RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-$(env_get BACKUP_RETENTION_DAYS | tr -d '"')}"; RETENTION_DAYS="${RETENTION_DAYS:-30}"
fi
# Ziel: Läufe vom Timer oder von Hand folgen bei Zeitplan "updater" der .env
# (SICHERUNG_ZIEL), nicht dem BACKUP_DIR der Unit — sonst gäbe es zwei Verzeichnisse.
# Läufe aus dem Updater (zeitplan, portal) behalten ihr BACKUP_DIR: das ist dort
# der Mount von SICHERUNG_ZIEL.
if [ "$ZEITPLAN" = updater ] && { [ -z "$AUSLOESER_GESETZT" ] || [ "$AUSLOESER_GESETZT" = timer ]; }; then
    _ziel="$(env_get SICHERUNG_ZIEL | tr -d '"')"
    if printf '%s\n' "$_ziel" | grep -Eq '^/[A-Za-z0-9._/@+-]+$'; then
        BACKUP_DIR="$_ziel"
    fi
fi

# 0 (Erfolg), wenn in <dir> eine fertige Sicherung (20*/status.json) mit `ende` in den
# letzten 26 h liegt. UTC-Zeitpunkte als Text verglichen (Format fest, daher ordnend).
_frische_sicherung_da() {
    local grenze s ende
    grenze="$(date -u -d "@$(( $(date +%s) - 93600 ))" +%Y-%m-%dT%H:%M:%SZ)" || return 1
    for s in "$1"/20*/status.json; do
        [ -f "$s" ] || continue
        ende="$(_status_zeit "$s" ende)"
        [ -n "$ende" ] || continue
        if [ "$ende" \> "$grenze" ] || [ "$ende" = "$grenze" ]; then return 0; fi
    done
    return 1
}
# Der Timer ist nur der Rückfall: war der Updater fleißig, gibt es nichts zu tun —
# ohne Sperre, ohne Status, ohne Kopie außer Haus.
if [ "$ZEITPLAN" = updater ] && [ "$AUSLOESER_GESETZT" = timer ] && _frische_sicherung_da "$BACKUP_DIR"; then
    echo "[backup] Zeitplan beim Updater: frische Sicherung vorhanden — nichts zu tun"
    exit 0
fi

mkdir -p "$BACKUP_DIR"
if ! _sperren; then
    echo "[backup] Eine Sicherung läuft bereits — dieser Lauf endet ohne Änderung." >&2
    exit 75   # EX_TEMPFAIL; letzter-lauf.json und .laeuft gehören dem laufenden
fi

# Ab hier gehört der Status diesem Lauf.
BEGINN="$(_jetzt)"
TS="$(date +%Y%m%d-%H%M%S)"
DEST="$BACKUP_DIR/$TS"
ORDNER=""
SCHRITT="Vorbereitung"
FERTIG=0
PRUEFSUMMEN_OK=0
FEHLER_LOG=""
trap _abschluss EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
printf '{"beginn": "%s", "ausloeser": %s, "pid": %s}\n' "$BEGINN" "$(_json_str "$AUSLOESER")" "$$" \
    | _status_schreiben "$BACKUP_DIR/.laeuft"
FEHLER_LOG="$(mktemp)"

SCHRITT="Anlegen des Sicherungsordners"
mkdir -p "$DEST"
chmod 700 "$DEST"   # backup may contain TLS material / sensitive data
ORDNER="$TS"
echo "[backup] target: $DEST"

# 1) Database (compressed SQL, restorable with psql)
SCHRITT="Datenbank-Dump"
echo "[backup] dumping PostgreSQL from container '$DB_CONTAINER'…"
# stderr erst in eine Datei (die letzte Zeile geht in die Meldung), danach ins
# Protokoll — bei Erfolg hier, bei Fehler in _abschluss.
docker exec "$DB_CONTAINER" pg_dump -U "$PG_USER" -d "$PG_DB" --no-owner --clean --if-exists \
    2>"$FEHLER_LOG" \
    | gzip > "$DEST/database.sql.gz"
cat "$FEHLER_LOG" >&2
: > "$FEHLER_LOG"

# 2) Named volumes (uploaded branding logos + Caddy TLS material)
backup_volume() {
    local vol="$1" out="$2"
    SCHRITT="Sicherung des Volumes $vol"
    if docker volume inspect "$vol" >/dev/null 2>&1; then
        echo "[backup] archiving volume $vol…"
        # Fail loudly — a swallowed error here produced silent, incomplete backups.
        if ! docker run --rm -v "$vol":/src:ro -v "$DEST":/backup alpine \
                tar czf "/backup/$out" -C /src .; then
            echo "[backup] ERROR: failed to archive volume $vol" >&2
            exit 1
        fi
    else
        echo "[backup] (skip) volume $vol not found"
    fi
}
backup_volume "${PROJECT}_logo_uploads" "uploads.tar.gz"
backup_volume "${PROJECT}_cert_uploads" "certs.tar.gz"
# Caddys Zustand: Let's-Encrypt-Konten und -Zertifikate, bei der internen CA
# (CADDY_TLS_MODE=internal) auch deren Wurzelschlüssel. Ohne ihn erzeugt Caddy
# nach einer Wiederherstellung eine neue Wurzel, und jedes Gerät, dem die alte
# vertraut wurde, warnt wieder.
backup_volume "${PROJECT}_caddy_data" "caddy-data.tar.gz"

# 3) Keep the stack definition next to the data for reference
SCHRITT="Kopie der Compose-Datei"
cp "$ROOT_DIR/docker-compose.yml" "$DEST/" 2>/dev/null || true

# IMPORTANT: .env is intentionally NOT included here — it holds JWT_SECRET, from
# which the Fernet key that encrypts stored MFA secrets is derived. Back it up
# separately and securely; without it a restored database cannot decrypt MFA
# secrets (all 2FA enrolments would be unusable).
if [ -f "$ROOT_DIR/.env" ]; then
    echo "[backup] NOTE: .env is NOT in this backup — store it separately (holds JWT_SECRET)."
fi

# 4) Integrity checksums
SCHRITT="Prüfsummen"
if ( cd "$DEST" && sha256sum ./* > SHA256SUMS 2>/dev/null ); then
    PRUEFSUMMEN_OK=1
fi

# 5) status.json als letzte Datei: ihr Vorhandensein heißt „vollständig“.
SCHRITT="Abschluss der Sicherung"
VERSION="$(docker exec "$BACKEND_CONTAINER" printenv APP_VERSION 2>/dev/null || true)"
printf '{"beginn": "%s", "ende": "%s", "groesse_bytes": %s, "version": %s}\n' \
    "$BEGINN" "$(_jetzt)" "$(_groesse_bytes "$DEST")" "$(_json_str_oder_null "$VERSION")" \
    > "$DEST/status.json"

# 6) Prune backups older than the retention window
SCHRITT="Aufräumen alter Sicherungen"
if [ "$RETENTION_DAYS" -gt 0 ]; then
    find "$BACKUP_DIR" -maxdepth 1 -type d -name '20*' -mtime "+$RETENTION_DAYS" \
        -exec rm -rf {} + 2>/dev/null || true
fi

FERTIG=1
echo "[backup] done — $(du -sh "$DEST" | cut -f1)"
