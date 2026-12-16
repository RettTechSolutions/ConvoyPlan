#!/usr/bin/env bash
# docker/overpass/tests/test_entscheidungen.sh
#
# Prüft die Entscheidungen der eigenen Overpass-Instanz (docker/overpass/lib.sh)
# ohne Docker, ohne Overpass, ohne PBF. Der Kern ist dieselbe Lehre wie beim
# Routing-Graphen (2026-09-19): ein Fingerprint sagt, WOFÜR gebaut wird, nicht,
# DASS es fertig ist. Ohne `.fertig` ist eine Datenbank ein Torso.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
FAILED=0

check() {
    if [ "$2" = "$3" ]; then
        echo "ok   — $1"
    else
        echo "FAIL — $1: erwartet '$3', bekam '$2'"
        FAILED=1
    fi
}

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

export OP_DB="$TMP/db"
# shellcheck source=../lib.sh
. "$HERE/../lib.sh"

FP="$(op_fingerprint dach-latest.osm.pbf 4711 4200 0.7.62.11)"
check "Fingerprint nennt Datei, Größe, Stand und Fassung" "$FP" "dach-latest.osm.pbf|4711|4200|overpass: 0.7.62.11"
check "Fingerprint ohne Replikationsnummer" "$(op_fingerprint x.pbf 1 '' 1)" "x.pbf|1|-|overpass: 1"

neu() { rm -rf "$OP_DB"; mkdir -p "$OP_DB"; }
db() { # db <verzeichnis> <fingerprint> <fertig 0|1>
    mkdir -p "$OP_DB/$1"
    printf '%s' "$2" > "$OP_DB/$1/.fingerprint"
    if [ "$3" = 1 ]; then touch "$OP_DB/$1/.fertig"; fi
}

# 1 — ohne PBF wird gewartet, nicht gebaut (GraphHopper lädt noch)
neu
check "1  kein PBF -> warten" "$(op_entscheiden '')" "warten"

# 2 — leer: bauen
neu
check "2  leeres Volume -> import" "$(op_entscheiden "$FP")" "import"

# 3 — fertig und passend: Betrieb
neu; db aktiv "$FP" 1
check "3  aktiv fertig + passend -> betrieb" "$(op_entscheiden "$FP")" "betrieb"

# 4 — passender Fingerprint OHNE .fertig ist ein Torso: neu bauen
neu; db aktiv "$FP" 0
check "4  Fingerprint ohne .fertig -> import" "$(op_entscheiden "$FP")" "import"

# 5 — andere Region (Regionswechsel): neu bauen
neu; db aktiv "$(op_fingerprint berlin-latest.osm.pbf 1 1 0.7.62.11)" 1
check "5  andere Region -> import" "$(op_entscheiden "$FP")" "import"

# 6 — andere Overpass-Fassung: neu bauen (Speicherformat)
neu; db aktiv "$(op_fingerprint dach-latest.osm.pbf 4711 4200 0.7.61)" 1
check "6  andere Overpass-Fassung -> import" "$(op_entscheiden "$FP")" "import"

# 7 — derselbe Import gerade gescheitert: nicht im Kreis bauen
neu; printf '%s|%s' "$FP" 1000 > "$OP_DB/.import_fehler"
check "7  kürzlich gescheitert -> gesperrt" "$(op_entscheiden "$FP" 2000)" "gesperrt"
check "7b nach der Frist -> wieder import" "$(op_entscheiden "$FP" $((1000 + OP_RETRY_S)))" "import"
check "7c anderer Wunsch (neue Region) -> sofort import" \
    "$(op_entscheiden "$(op_fingerprint b.pbf 1 1 1)" 2000)" "import"
printf 'kaputt' > "$OP_DB/.import_fehler"
check "7d unlesbare Fehlermarke sperrt nichts" "$(op_entscheiden "$FP" 2000)" "import"

# 8 — Aufräumen: Torso weg, fertiges Staging bleibt, aktiv bleibt immer
neu; db aktiv "$FP" 1; db .staging "$FP" 0; mkdir -p "$OP_DB/.alt"
op_aufraeumen >/dev/null
check "8  unfertiges Staging wird verworfen" "$([ -d "$OP_DB/.staging" ] && echo da || echo weg)" "weg"
check "8b .alt wird verworfen" "$([ -d "$OP_DB/.alt" ] && echo da || echo weg)" "weg"
check "8c aktiv bleibt" "$([ -f "$OP_DB/aktiv/.fertig" ] && echo da || echo weg)" "da"
neu; db .staging "$FP" 1
op_aufraeumen >/dev/null
check "8d fertiges Staging (Tausch nicht erlebt) bleibt" "$([ -d "$OP_DB/.staging" ] && echo da || echo weg)" "da"

# 8e: liegengebliebene Dispatcher-Sockets nach hartem Stopp
mkdir -p "$OP_DB/sock"
python3 -c 'import socket,sys
for n in sys.argv[1:]:
    socket.socket(socket.AF_UNIX).bind(n)' "$OP_DB/sock/osm3s_osm_base" "$OP_DB/sock/osm3s_areas" "$OP_DB/sock/anderer_socket"
: > "$OP_DB/sock/osm3s_keine_datei_loeschen"
op_sockets_aufraeumen "$OP_DB/sock"
check "8e Sockets der Dispatcher weg" "$(find "$OP_DB/sock" -name 'osm3s_*' -type s | wc -l | tr -d ' ')" "0"
check "8f andere Sockets bleiben" "$([ -S "$OP_DB/sock/anderer_socket" ] && echo da || echo weg)" "da"
check "8g Dateien bleiben" "$([ -f "$OP_DB/sock/osm3s_keine_datei_loeschen" ] && echo da || echo weg)" "da"
ln -sfn sock "$OP_DB/verweis"
python3 -c 'import socket,sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "$OP_DB/sock/osm3s_osm_base"
op_sockets_aufraeumen "$OP_DB/verweis"
check "8h auch über einen Verweis (wie /db/db)" "$([ -S "$OP_DB/sock/osm3s_osm_base" ] && echo da || echo weg)" "weg"
grep -q 'op_sockets_aufraeumen "\$OP_DB/aktiv"' "$HERE/../entrypoint.sh"
check "8i der Entrypoint räumt vor dem Start auf" "$?" "0"

# 9 — Diffs nur für ein einzelnes Extrakt mit Quelle im Kopf
check "9  Geofabrik-Kopf -> Quelle" \
    "$(op_diff_quelle https://download.geofabrik.de/europe/dach-updates 4200 '')" \
    "https://download.geofabrik.de/europe/dach-updates/"
check "9b zusammengeführt -> keine" \
    "$(op_diff_quelle https://download.geofabrik.de/europe/dach-updates 4200 'europe/germany|europe/poland')" ""
check "9c ohne Nummer -> keine" "$(op_diff_quelle https://download.geofabrik.de/x-updates '' '')" ""
check "9d kein https -> keine" "$(op_diff_quelle http://example.org/x 4200 '')" ""
check "9e ohne Kopf -> keine" "$(op_diff_quelle '' '' '')" ""

# 10 — status.json: gültiges JSON, Region und Stand aus der AKTIVEN Datenbank
neu; db aktiv "$FP" 1
printf 'dach-latest.osm.pbf' > "$OP_DB/aktiv/.region_name"
printf '2026-12-01T00:00:00Z\n' > "$OP_DB/aktiv/osm_base_version"
printf 'https://download.geofabrik.de/europe/dach-updates/' > "$OP_DB/aktiv/.diff_url"
OP_IMPORT_REGION='bay"ern.pbf' OP_IMPORT_SEIT=2026-12-16T00:00:00Z op_status import
if command -v python3 >/dev/null 2>&1; then
    feld() { python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])" "$OP_DB/status.json" "$1"; }
    check "10  zustand" "$(feld zustand)" "import"
    check "10b Region der aktiven DB" "$(feld region)" "dach-latest.osm.pbf"
    check "10c Stand" "$(feld stand)" "2026-12-01T00:00:00Z"
    check "10d Aktualisierung" "$(feld aktualisierung)" "diffs"
    check "10e Anführungszeichen im Namen brechen das JSON nicht" "$(feld import_region)" 'bay"ern.pbf'
else
    check "10  zustand" "$(grep -o '"zustand":"[a-z]*"' "$OP_DB/status.json")" '"zustand":"import"'
fi
check "10f lesbar für das Backend (644)" "$(stat -c %a "$OP_DB/status.json")" "644"
check "10g keine Temporärdatei bleibt liegen" "$(find "$OP_DB" -maxdepth 1 -name '.status.json.tmp.*' | wc -l | tr -d ' ')" "0"

# 11 — ohne fertige aktive DB stehen Region und Stand leer (nicht die des Staging)
neu; db .staging "$FP" 0
op_status import
check "11  ohne aktive DB keine Region" "$(grep -o '"region":"[^"]*"' "$OP_DB/status.json")" '"region":""'

# 12 — der Entrypoint räumt nie mit Platzhalter über ganz /db auf
if grep -nE 'rm -rf "?\$OP_DB"?/\*|rm -rf "?/db"?/\*' "$HERE/../entrypoint.sh" "$HERE/../lib.sh" \
        | grep -vE '^[^:]+:[0-9]+:[[:space:]]*#'; then
    echo "FAIL — 12 Wipe über /db/* gefunden (Wipe-Regel in lib.sh)"; FAILED=1
else
    echo "ok   — 12 kein Wipe über /db/*"
fi

# 13 — OVERPASS_LOCAL=false: der Entrypoint schläft, bevor er /db anfasst
zeile_aus="$(grep -n 'exec sleep infinity' "$HERE/../entrypoint.sh" | head -1 | cut -d: -f1)"
zeile_mkdir="$(grep -n 'mkdir -p "\$OP_DB"$' "$HERE/../entrypoint.sh" | head -1 | cut -d: -f1)"
if [ -n "$zeile_aus" ] && [ -n "$zeile_mkdir" ] && [ "$zeile_aus" -lt "$zeile_mkdir" ]; then
    echo "ok   — 13 ausgeschaltet schläft der Container, bevor /db angelegt wird"
else
    echo "FAIL — 13 Reihenfolge Schlafen/Anlegen in entrypoint.sh"; FAILED=1
fi

# 14 — Flush-Größe: gültige Werte durch, alles andere die Vorgabe
check "14a leer heißt Vorgabe" "$(op_flush_size '' 2>/dev/null)" "16"
check "14b kleiner Wert für wenig RAM" "$(op_flush_size 4 2>/dev/null)" "4"
check "14c Obergrenze" "$(op_flush_size 256 2>/dev/null)" "256"
check "14d darüber: Vorgabe" "$(op_flush_size 257 2>/dev/null)" "16"
check "14e Null: Vorgabe" "$(op_flush_size 0 2>/dev/null)" "16"
check "14f keine Zahl: Vorgabe" "$(op_flush_size '8 ; rm -rf /' 2>/dev/null)" "16"
check "14g ungültig meldet es" "$(op_flush_size abc 2>&1 >/dev/null | grep -c ungültig)" "1"
if grep -q -- '--flush-size="$flush"' "$HERE/../entrypoint.sh" \
        && grep -q 'flush="$(op_flush_size' "$HERE/../entrypoint.sh"; then
    echo "ok   — 14h der Import nimmt den geprüften Wert"
else
    echo "FAIL — 14h entrypoint.sh reicht OVERPASS_FLUSH_SIZE ungeprüft durch"; FAILED=1
fi

exit "$FAILED"
