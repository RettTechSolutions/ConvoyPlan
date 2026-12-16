#!/usr/bin/env bash
# docker/overpass/entrypoint.sh — eigene Overpass-Instanz.
#
# OVERPASS_LOCAL=false (Standard): schläft. Kein Import, kein Byte in /db.
# Der Dienst steht trotzdem immer in docker-compose.yml: der Updater
# überschreibt die Stack-Datei bei jedem Update, ein Profil oder eine
# Zusatzdatei verschwände dabei still (Plan, Abschnitt 2).
#
# OVERPASS_LOCAL=true: baut die Datenbank aus dem PBF, das GraphHopper im
# Volume osm_data hat, und beantwortet danach Abfragen. Alle fünf Minuten wird
# geprüft, ob Region und PBF noch zur aktiven Datenbank passen; nach einem
# Regionswechsel wird im Staging neu gebaut, während die alte weiter antwortet.
# Wofür wann was gilt, steht in lib.sh.
set -uo pipefail

# shellcheck source=lib.sh
. /overpass-lib.sh

if [ "${OVERPASS_LOCAL:-false}" != "true" ]; then
    echo "Overpass: eigene Instanz ist aus (OVERPASS_LOCAL=${OVERPASS_LOCAL:-false}) — der Container ruht."
    exec sleep infinity
fi

OSM_DIR="${OSM_DIR:-/data/osm}"
PRUEF_S="${OVERPASS_PRUEF_S:-300}"
SUPERVISOR_PID=""
IMPORT_PID=""

log() { echo "Overpass: $*"; }

_beenden() {
    log "beende…"
    [ -n "$IMPORT_PID" ] && kill -TERM "$IMPORT_PID" 2>/dev/null
    _betrieb_stoppen
    exit 0
}
trap _beenden TERM INT

# ── Wunsch: wofür müsste die aktive Datenbank gebaut sein? ────────────────
# Setzt WUNSCH (Fingerprint, leer = kein PBF), PBF, PBF_SEQ, PBF_URL, PBF_NAME.
_wunsch_ermitteln() {
    WUNSCH="" PBF="" PBF_SEQ="" PBF_URL="" PBF_NAME="" OSM_SOURCES=""
    # Dieselbe Datei wie bei GraphHopper (Kopie, tests/test_region_source_gleich.sh).
    # In einer Subshell gelesen: ein zweites Sourcen soll keine alten Werte erben.
    local werte
    werte="$(
        export OSM_DIR
        # shellcheck source=region-source.sh
        . /region-source.sh 2>/dev/null
        printf '%s\n%s\n' "${OSM_FILENAME:-}" "${OSM_SOURCES:-}"
    )"
    PBF_NAME="$(printf '%s\n' "$werte" | sed -n 1p)"
    OSM_SOURCES="$(printf '%s\n' "$werte" | sed -n 2p)"
    [ -n "$PBF_NAME" ] || return 0
    PBF="$OSM_DIR/$PBF_NAME"
    [ -s "$PBF" ] || return 0
    PBF_SEQ="$(osmium fileinfo -g header.option.osmosis_replication_sequence_number "$PBF" 2>/dev/null || true)"
    PBF_URL="$(osmium fileinfo -g header.option.osmosis_replication_base_url "$PBF" 2>/dev/null || true)"
    WUNSCH="$(op_fingerprint "$PBF_NAME" "$(stat -c %s "$PBF")" "$PBF_SEQ" "$OVERPASS_VERSION")"
}

# ── Betrieb (supervisord des Base-Images) ─────────────────────────────────
_betrieb_starten() {
    [ -f "$OP_DB/aktiv/.fertig" ] || return 0
    if [ -n "$SUPERVISOR_PID" ]; then
        kill -0 "$SUPERVISOR_PID" 2>/dev/null && return 0
        log "supervisord lief nicht mehr — starte neu."
        SUPERVISOR_PID=""
    fi
    ln -sfn aktiv "$OP_DB/db"
    # Wie /app/docker-entrypoint.sh des Base-Images, nur ohne dessen Import.
    rm -f /dev/shm/osm3s* 2>/dev/null || true
    op_sockets_aufraeumen "$OP_DB/aktiv"
    mkdir -p "$OP_DB/diffs"
    touch "$OP_DB/changes.log" "$OP_DB/replicate_id.backup"
    [ -f "$OP_DB/cookie.jar" ] || echo "# Netscape HTTP Cookie File" > "$OP_DB/cookie.jar"
    chown overpass:overpass "$OP_DB" "$OP_DB/diffs" "$OP_DB/changes.log" \
        "$OP_DB/replicate_id.backup" "$OP_DB/cookie.jar" 2>/dev/null || true
    export OVERPASS_MAX_TIMEOUT="${OVERPASS_MAX_TIMEOUT:-1000s}" OVERPASS_MAX_SIZE="${OVERPASS_MAX_SIZE:-1M}"
    # shellcheck disable=SC2016
    envsubst '${OVERPASS_MAX_TIMEOUT} ${OVERPASS_MAX_SIZE}' < /etc/nginx/nginx.conf.template > /etc/nginx/nginx.conf
    # Diff-Schleife des Base-Images (update_overpass_loop.sh) nur mit Quelle.
    if [ -s "$OP_DB/aktiv/.diff_url" ]; then
        export OVERPASS_DIFF_URL
        OVERPASS_DIFF_URL="$(cat "$OP_DB/aktiv/.diff_url")"
        export OVERPASS_UPDATE_SLEEP="${OVERPASS_UPDATE_SLEEP:-3600}"
    else
        unset OVERPASS_DIFF_URL
    fi
    log "starte Betrieb (Region $(cat "$OP_DB/aktiv/.region_name" 2>/dev/null), Diffs: ${OVERPASS_DIFF_URL:-keine})"
    /usr/bin/supervisord -c /etc/supervisor/conf.d/supervisord.conf &
    SUPERVISOR_PID=$!
}

_betrieb_stoppen() {
    [ -n "$SUPERVISOR_PID" ] || return 0
    kill -TERM "$SUPERVISOR_PID" 2>/dev/null
    wait "$SUPERVISOR_PID" 2>/dev/null
    SUPERVISOR_PID=""
}

# ── Import nach .staging ──────────────────────────────────────────────────
_importieren() {
    local st="$OP_DB/.staging"
    rm -rf "$st"
    mkdir -p "$st"
    # Fingerprint VOR dem Import: er sagt, wofür gebaut wird — nicht, dass es fertig ist.
    printf '%s' "$WUNSCH" > "$st/.fingerprint"
    printf '%s' "$PBF_NAME" > "$st/.region_name"
    op_diff_quelle "$PBF_URL" "$PBF_SEQ" "$OSM_SOURCES" > "$st/.diff_url"
    printf '%s' "$PBF_SEQ" > "$st/.replicate_seq"

    OP_IMPORT_REGION="$PBF_NAME"
    OP_IMPORT_SEIT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    op_status import
    log "Import von $PBF_NAME beginnt (läuft je nach Region Minuten bis Stunden)."

    local version flush
    version="$(osmium fileinfo -e -g data.timestamp.last "$PBF" 2>/dev/null || true)"
    flush="$(op_flush_size "${OVERPASS_FLUSH_SIZE:-}")"
    # Direkt per Pipe, ohne Zwischendatei: ein .osm.bz2 kostete bei DACH
    # zweistellige GB temporäre Platte und Stunden.
    (
        set -o pipefail
        osmium cat "$PBF" -f osm -o - \
            | /app/bin/update_database --db-dir="$st/" ${version:+--version="$version"} \
                --compression-method="${OVERPASS_COMPRESSION:-gz}" \
                --map-compression-method="${OVERPASS_COMPRESSION:-gz}" \
                --flush-size="$flush" \
        && cp -R /app/etc/rules "$st/" \
        && /app/bin/osm3s_query --progress --rules --db-dir="$st" < "$st/rules/areas.osm3s"
    ) &
    IMPORT_PID=$!
    wait "$IMPORT_PID"
    local rc=$?
    IMPORT_PID=""
    if [ "$rc" -ne 0 ] || [ ! -s "$st/osm_base_version" ]; then
        log "FEHLER: Import von $PBF_NAME gescheitert (rc=$rc). Neuer Versuch frühestens in ${OP_RETRY_S}s."
        rm -rf "$st"
        printf '%s|%s' "$WUNSCH" "$(date +%s)" > "$OP_DB/.import_fehler"
        unset OP_IMPORT_REGION OP_IMPORT_SEIT
        op_status fehler "Import gescheitert"
        return 1
    fi
    chown -R overpass:overpass "$st"
    # Erst jetzt ist sie fertig.
    touch "$st/.fertig"
    rm -f "$OP_DB/.import_fehler"
    unset OP_IMPORT_REGION OP_IMPORT_SEIT
    log "Import von $PBF_NAME fertig."
    return 0
}

# Tausch: Betrieb kurz anhalten, aktiv -> .alt, .staging -> aktiv, Diff-Stand
# auf den neuen Stand setzen, Betrieb starten, .alt löschen.
_tauschen() {
    _betrieb_stoppen
    [ -d "$OP_DB/aktiv" ] && mv "$OP_DB/aktiv" "$OP_DB/.alt"
    mv "$OP_DB/.staging" "$OP_DB/aktiv"
    ln -sfn aktiv "$OP_DB/db"
    rm -f "$OP_DB/diffs/"* "$OP_DB/replicate_id"
    if [ -s "$OP_DB/aktiv/.replicate_seq" ]; then
        cp "$OP_DB/aktiv/.replicate_seq" "$OP_DB/replicate_id"
        chown overpass:overpass "$OP_DB/replicate_id" 2>/dev/null || true
    fi
    _betrieb_starten
    rm -rf "$OP_DB/.alt"
}

mkdir -p "$OP_DB"
op_aufraeumen

# Ein fertiges Staging, das den Tausch nicht mehr erlebt hat, wird eingetauscht,
# wenn es passt; sonst verworfen.
_wunsch_ermitteln
if [ -f "$OP_DB/.staging/.fertig" ]; then
    if op_db_gueltig "$OP_DB/.staging" "$WUNSCH"; then
        log "fertiges Staging gefunden — wird eingetauscht."
        _tauschen
    else
        rm -rf "$OP_DB/.staging"
    fi
fi

while true; do
    _wunsch_ermitteln
    entscheidung="$(op_entscheiden "$WUNSCH")"
    case "$entscheidung" in
        betrieb)
            _betrieb_starten
            op_status betrieb
            ;;
        warten)
            _betrieb_starten
            op_status warten
            ;;
        gesperrt)
            _betrieb_starten
            op_status fehler "Import gescheitert"
            ;;
        import)
            _betrieb_starten
            if _importieren; then
                _tauschen
                op_status betrieb
            fi
            ;;
    esac
    sleep "$PRUEF_S" &
    wait $!
done
