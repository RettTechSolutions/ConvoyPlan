#!/usr/bin/env bash
# docker/overpass/lib.sh — Entscheidungen der eigenen Overpass-Instanz.
#
# Von entrypoint.sh gesourct und von tests/test_entscheidungen.sh ohne Docker,
# ohne Overpass und ohne echtes PBF geprüft (dasselbe Muster wie decide.sh in
# .github/actions/build-or-reuse). Hier steht nichts, was startet oder
# importiert — nur, WAS geschehen soll.
#
# Aufbau von /db (Volume `overpass_db`):
#
#   /db/aktiv/            Datenbank, die gerade antwortet
#   /db/.staging/         Datenbank im Bau (Punktverzeichnis: siehe Wipe-Regel)
#   /db/db -> aktiv       Symlink; jedes Skript des Base-Images nimmt fest /db/db
#   /db/status.json       Zustand für das Backend (lesender Mount)
#   /db/.import_fehler    "<fingerprint>|<epoch>" des letzten gescheiterten Imports
#
# In jeder Datenbank (aktiv wie staging):
#
#   .fingerprint   VOR dem Import geschrieben — sagt, WOFÜR gebaut wird
#   .fertig        NACH dem Import (samt Gebieten) — sagt, DASS es fertig ist
#   .region_name   OSM_FILENAME, aus dem gebaut wurde (für status.json)
#   .diff_url      Replikationsquelle aus dem PBF-Kopf, leer = keine Diffs
#   .replicate_seq Sequenznummer des PBF-Stands (Start der Diffs)
#
# Die Lehre vom 2026-09-19 (GraphHopper) gilt hier genauso: der Fingerprint
# allein belegt nichts. Eine Datenbank ohne `.fertig` ist ein Torso.
#
# Wipe-Regel: Aufgeräumt wird nur mit Namen. Nie `rm -rf /db/*` — das träfe
# zwar keine Punktverzeichnisse, aber die nächste Änderung „mit dotglob“
# löschte einem laufenden Import das Staging.

OP_DB="${OP_DB:-/db}"
# Erneuter Versuch nach einem gescheiterten Import frühestens nach so vielen
# Sekunden — sonst importierte ein kaputtes PBF im Kreis, Stunde um Stunde CPU.
OP_RETRY_S="${OP_RETRY_S:-21600}"

# Flush-Größe des Imports (update_database --flush-size): wie viele Elemente
# es im Speicher sammelt, bevor es schreibt. Kleiner heißt weniger RAM und
# langsamer. Ein Tippfehler in der .env darf den Import nicht scheitern lassen —
# er liefe sonst alle OP_RETRY_S erneut ins selbe Ende. Ungültig: Vorgabe 16
# mit Hinweis auf stderr.
#   op_flush_size <wert>
op_flush_size() {
    case "${1:-}" in
        '') echo 16; return 0 ;;
    esac
    if [[ "$1" =~ ^[1-9][0-9]{0,2}$ ]] && [ "$1" -le 256 ]; then
        echo "$1"
    else
        echo "Overpass: OVERPASS_FLUSH_SIZE='$1' ungültig (1–256), nehme 16." >&2
        echo 16
    fi
}

# Fingerprint aus Dateiname, Größe, Replikationsnummer und Overpass-Fassung.
#   op_fingerprint <name> <groesse> <seq> <fassung>
op_fingerprint() {
    printf '%s|%s|%s|overpass: %s' "$1" "$2" "${3:--}" "$4"
}

# Gültig ist eine Datenbank nur mit `.fertig` UND passendem Fingerprint.
#   op_db_gueltig <verzeichnis> <wunsch-fingerprint>
op_db_gueltig() {
    local dir="$1" wunsch="$2"
    [ -n "$wunsch" ] || return 1
    [ -f "$dir/.fertig" ] && [ -f "$dir/.fingerprint" ] || return 1
    [ "$(cat "$dir/.fingerprint")" = "$wunsch" ]
}

# Was jetzt zu tun ist.
#   op_entscheiden <wunsch-fingerprint> [<jetzt-epoch>]
# Ausgabe:
#   betrieb   aktiv passt — antworten, nichts bauen
#   warten    kein PBF (GraphHopper lädt noch) — vorhandene DB antwortet weiter
#   import    neu bauen (Staging), vorhandene DB antwortet weiter
#   gesperrt  derselbe Import ist vor kurzem gescheitert — nicht im Kreis bauen
op_entscheiden() {
    local wunsch="$1" jetzt="${2:-$(date +%s)}"
    if [ -z "$wunsch" ]; then
        echo warten
        return
    fi
    if op_db_gueltig "$OP_DB/aktiv" "$wunsch"; then
        echo betrieb
        return
    fi
    if [ -f "$OP_DB/.import_fehler" ]; then
        local zeile fp zeit
        zeile="$(cat "$OP_DB/.import_fehler")"
        fp="${zeile%|*}"
        zeit="${zeile##*|}"
        case "$zeit" in ''|*[!0-9]*) zeit=0 ;; esac
        if [ "$fp" = "$wunsch" ] && [ $((jetzt - zeit)) -lt "$OP_RETRY_S" ]; then
            echo gesperrt
            return
        fi
    fi
    echo import
}

# Reste wegräumen, die beim Start nichts bedeuten können.
#   - .staging ohne .fertig: abgebrochener Import (Torso) — weg.
#   - .staging MIT .fertig: Import fertig, Tausch nicht mehr erlebt — bleibt;
#     op_entscheiden/der Entrypoint tauscht ihn ein, wenn er passt.
#   - .alt: Rest eines Tauschs — weg.
op_aufraeumen() {
    if [ -d "$OP_DB/.staging" ] && [ ! -f "$OP_DB/.staging/.fertig" ]; then
        echo "Overpass: unfertiges Staging gefunden (abgebrochener Import) — wird verworfen."
        rm -rf "$OP_DB/.staging"
    fi
    if [ -d "$OP_DB/.alt" ]; then
        rm -rf "$OP_DB/.alt"
    fi
}

# Sockets der Dispatcher (osm3s_osm_base, osm3s_areas), die ein harter Stopp
# (docker kill, OOM, Stromausfall) in der Datenbank liegen lässt. Das Aufräumen
# in dispatcher_start.sh des Base-Images greift hier nicht: /db/db ist bei uns
# ein Verweis, und `find /db/db -maxdepth 1` folgt ihm nicht. Ohne das startete
# der Dispatcher nie wieder ("Address already in use"), und die Instanz bliebe
# nach dem ersten Absturz für immer stumm. Nur Sockets, nie Dateien.
#   op_sockets_aufraeumen <db-verzeichnis>
op_sockets_aufraeumen() {
    [ -d "$1" ] || return 0
    find "$1/" -maxdepth 1 -type s -name 'osm3s_*' -exec rm -f {} + 2>/dev/null || true
}

# Diffs nur für ein einzelnes Extrakt mit Replikationsquelle im Kopf.
# Ein zusammengeführtes (OSM_SOURCES) trägt höchstens den Kopf EINES Teils;
# dessen Diffs hielten einen Teil der Karte aktuell und den Rest nicht —
# ein Stand, dem man nicht ansieht, wie alt er wo ist.
#   op_diff_quelle <base_url> <seq> <osm_sources>
op_diff_quelle() {
    local url="$1" seq="$2" quellen="$3"
    [ -z "$quellen" ] || return 0
    case "$seq" in ''|*[!0-9]*) return 0 ;; esac
    case "$url" in
        https://*) printf '%s' "${url%/}/" ;;
    esac
}

# JSON-Zeichenkette (Werte sind Dateinamen, Zeitstempel und feste Texte —
# trotzdem escapen, ein Dateiname darf kein JSON brechen).
op_json() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//$'\n'/ }"
    printf '"%s"' "$s"
}

# status.json atomar schreiben (Temporärdatei + mv), 644: das Backend liest
# ohne root über einen lesenden Mount.
#   op_status <zustand> [<fehler>]
# Liest aus /db/aktiv: Region, Stand, Diff-Quelle; aus OP_IMPORT_*: den Bau.
op_status() {
    local zustand="$1" fehler="${2:-}" region="" stand="" aktualisierung="keine"
    if [ -f "$OP_DB/aktiv/.fertig" ]; then
        region="$(cat "$OP_DB/aktiv/.region_name" 2>/dev/null || true)"
        stand="$(tr -d '\n\r ' < "$OP_DB/aktiv/osm_base_version" 2>/dev/null || true)"
        [ -s "$OP_DB/aktiv/.diff_url" ] && aktualisierung="diffs"
    fi
    local tmp="$OP_DB/.status.json.tmp.$$"
    {
        printf '{"version":1,"zustand":%s' "$(op_json "$zustand")"
        printf ',"region":%s' "$(op_json "$region")"
        printf ',"stand":%s' "$(op_json "$stand")"
        printf ',"aktualisierung":%s' "$(op_json "$aktualisierung")"
        printf ',"import_region":%s' "$(op_json "${OP_IMPORT_REGION:-}")"
        printf ',"import_seit":%s' "$(op_json "${OP_IMPORT_SEIT:-}")"
        printf ',"fehler":%s' "$(op_json "$fehler")"
        printf ',"geschrieben":%s}\n' "$(op_json "$(date -u +%Y-%m-%dT%H:%M:%SZ)")"
    } > "$tmp" && chmod 644 "$tmp" && mv -f "$tmp" "$OP_DB/status.json"
}
