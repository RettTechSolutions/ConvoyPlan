#!/usr/bin/env bash
# graphhopper/tests/test_entrypoint_graph_zustand.sh
#
# Prueft die Wipe-Entscheidung in graphhopper/entrypoint.sh: Wann wird ein
# vorhandenes Graph-Verzeichnis weggeworfen und neu gebaut?
#
# Anlass ist der Ausfall vom 2026-09-19. Im Volume lag ein TORSO: ein
# location_index aus einem abgebrochenen Import, kein Graph, dazu ein PASSENDER
# .graph_fingerprint — der Entrypoint schreibt ihn, bevor der Import beginnt,
# er beweist also nichts ueber Vollstaendigkeit. Der Entrypoint sah "Fingerprint
# stimmt", liess alles liegen, GraphHopper importierte 13 Minuten neu, las danach
# den fremden location_index und starb an
#   "location index was opened with incorrect graph: 6730092 vs. 30456657".
# `restart: unless-stopped` startete neu — Endlosschleife ohne Routing.
#
# Der Test schneidet den ECHTEN Block zwischen den Marken GRAPH_ZUSTAND_ANFANG
# und GRAPH_ZUSTAND_ENDE aus entrypoint.sh heraus und sourct ihn, statt ihn
# nachzubauen: ein Nachbau prueft nur, ob die Kopie stimmt. Gleiches Vorgehen
# wie in test_entrypoint_region.sh und test_first_start_composed.sh.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENTRYPOINT="$HERE/../entrypoint.sh"
FAILED=0

check() {
    if [ "$2" = "$3" ]; then
        echo "ok   — $1"
    else
        echo "FAIL — $1: erwartet '$3', bekam '$2'"
        FAILED=1
    fi
}

for marke in GRAPH_ZUSTAND_ANFANG GRAPH_ZUSTAND_ENDE; do
    if ! grep -q "$marke" "$ENTRYPOINT"; then
        echo "FAIL — Marke $marke fehlt in entrypoint.sh (siehe Kommentar oben)"
        exit 1
    fi
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

BLOCK="$TMP/graph_zustand.sh"
sed -n '/^# ── GRAPH_ZUSTAND_ANFANG/,/^# ── GRAPH_ZUSTAND_ENDE/p' "$ENTRYPOINT" > "$BLOCK"

GH_VERSION_TEST='10.2'
FP="dach-latest.osm.pbf|car_access, car_average_speed, road_class, max_speed, max_height, max_weight, max_weight_except, max_axle_load, hgv, road_access|turn_costs: motorcar, motor_vehicle|graphhopper: $GH_VERSION_TEST"

# Fuehrt den echten Block gegen ein vorbereitetes Verzeichnis aus und gibt den
# gewaehlten REBUILD_REASON zurueck ("KEINER", wenn nicht neu gebaut wird).
run_block() {
    local dir="$1" downloaded="${2:-0}" filename="${3:-dach-latest.osm.pbf}"
    (
        export GRAPH_DIR="$dir" OSM_FILENAME="$filename" DOWNLOADED="$downloaded" \
            GH_VERSION="$GH_VERSION_TEST"
        # shellcheck source=/dev/null
        . "$BLOCK" >/dev/null 2>&1
        echo "${REBUILD_REASON:-KEINER}"
    )
}

# ── Fall 1: Torso — location_index ohne edges, Fingerprint passt ─────────────
# Der Kern dieses Tests: genau die Lage, die in die Crash-Schleife fuehrte.
D1="$TMP/torso"; mkdir -p "$D1"
printf 'x' > "$D1/location_index"
: > "$D1/gh.lock"
printf '%s' "$FP" > "$D1/.graph_fingerprint"
grund="$(run_block "$D1")"
case "$grund" in
    *Unvollstaendig*) r=ja ;;
    *)                r="nein ($grund)" ;;
esac
check "Torso (location_index ohne edges) loest den Neuaufbau aus" "$r" "ja"
[ -e "$D1/location_index" ] && r=liegt_noch || r=weg
check "der fremde location_index wird weggeraeumt" "$r" "weg"
[ -e "$D1/gh.lock" ] && r=liegt_noch || r=weg
check "die verwaiste gh.lock wird weggeraeumt" "$r" "weg"
check "der Fingerprint steht danach wieder da" "$(cat "$D1/.graph_fingerprint")" "$FP"

# ── Fall 2: vollstaendiger Graph, Fingerprint passt — nichts anfassen ───────
# Regressionsschutz: Diese Pruefung laeuft bei JEDEM Start. Wuerde sie hier
# anspringen, baute jede Installation ihren Graphen bei jedem Neustart neu.
D2="$TMP/vollstaendig"; mkdir -p "$D2"
for f in edges nodes geometry location_index properties; do printf 'x' > "$D2/$f"; done
printf '%s' "$FP" > "$D2/.graph_fingerprint"
check "vollstaendiger Graph wird nicht neu gebaut" "$(run_block "$D2")" "KEINER"
[ -e "$D2/edges" ] && r=da || r=weg
check "vollstaendiger Graph bleibt unangetastet" "$r" "da"

# ── Fall 3: leeres Verzeichnis (Erststart) ──────────────────────────────────
D3="$TMP/leer"; mkdir -p "$D3"
check "leeres Verzeichnis ist kein Neuaufbau, sondern ein Erstbau" "$(run_block "$D3")" "KEINER"
check "der Erstbau hinterlaesst den Fingerprint" "$(cat "$D3/.graph_fingerprint")" "$FP"

# ── Fall 4: Regionswechsel — bestehendes Verhalten bleibt ───────────────────
D4="$TMP/andere_region"; mkdir -p "$D4"
printf 'x' > "$D4/edges"
printf '%s' "berlin-latest.osm.pbf|car_access" > "$D4/.graph_fingerprint"
grund="$(run_block "$D4")"
case "$grund" in
    *Kartenregion*) r=ja ;;
    *)              r="nein ($grund)" ;;
esac
check "geaenderter Fingerprint schlaegt weiter durch (und nicht der neue Zweig)" "$r" "ja"

# ── Fall 4b: Bestand ohne Abbiegeverbote wird neu gebaut ────────────────────
# Graphen von vor 2026-10 haben Profile ohne turn_costs. GraphHopper laedt sie
# mit der neuen Konfiguration nicht, und ohne Neubau blieben die Abbiegeverbote
# aus. Derselbe Fingerprint wie damals, nur ohne den turn_costs-Teil.
D4b="$TMP/ohne_abbiegeverbote"; mkdir -p "$D4b"
printf 'x' > "$D4b/edges"
printf '%s' "${FP%|turn_costs*}" > "$D4b/.graph_fingerprint"
grund="$(run_block "$D4b")"
case "$grund" in
    *Profile*) r=ja ;;
    *)         r="nein ($grund)" ;;
esac
check "Graph ohne turn_costs im Fingerprint wird neu gebaut" "$r" "ja"

# ── Fall 4d: Bestand ohne hgv/road_access wird neu gebaut ───────────────────
# Graphen von vor 2026-12 kennen keine Lkw-Verbote. Ohne Neubau fiele das Backend
# dauerhaft auf Routing ohne sie zurueck. Derselbe Fingerprint wie damals.
D4d="$TMP/ohne_lkw_verbote"; mkdir -p "$D4d"
printf 'x' > "$D4d/edges"
printf '%s' "${FP/, hgv, road_access/}" > "$D4d/.graph_fingerprint"
grund="$(run_block "$D4d")"
case "$grund" in
    *"Encoded Values"*) r=ja ;;
    *)                  r="nein ($grund)" ;;
esac
check "Graph ohne hgv/road_access im Fingerprint wird neu gebaut" "$r" "ja"

# ── Fall 4c: Graph einer anderen GraphHopper-Fassung wird neu gebaut ────────
# Das Speicherformat wechselt zwischen den Versionen (9.1 -> 10.2: edges 22 ->
# 23). Ein vollstaendiger Graph der alten Fassung hat `edges` und — ohne die
# Version im Fingerprint — einen passenden Fingerprint; der Server scheiterte
# dann an ihm, bei jedem Neustart. Fingerprint wie unter 9.1 geschrieben:
# ohne den graphhopper-Teil.
D4c="$TMP/andere_gh_fassung"; mkdir -p "$D4c"
printf 'x' > "$D4c/edges"
printf '%s' "${FP%|graphhopper:*}" > "$D4c/.graph_fingerprint"
grund="$(run_block "$D4c")"
case "$grund" in
    *GraphHopper-Version*) r=ja ;;
    *)                     r="nein ($grund)" ;;
esac
check "Graph einer anderen GraphHopper-Fassung wird neu gebaut" "$r" "ja"
[ -e "$D4c/edges" ] && r=liegt_noch || r=weg
check "der Graph der alten Fassung wird weggeraeumt" "$r" "weg"

# ── Fall 5: frisch geladene OSM-Datei — bestehendes Verhalten bleibt ───────
D5="$TMP/neu_geladen"; mkdir -p "$D5"
printf 'x' > "$D5/edges"
printf '%s' "$FP" > "$D5/.graph_fingerprint"
grund="$(run_block "$D5" 1)"
case "$grund" in
    *"Neue OSM-Daten"*) r=ja ;;
    *)                  r="nein ($grund)" ;;
esac
check "frisch geladene OSM-Datei schlaegt weiter durch" "$r" "ja"

# ── Fall 6: der Wipe laesst die Regionswechsel-Verzeichnisse stehen ────────
# switch-region.sh baut den neuen Graphen in $GRAPH_DIR/.staging und legt den
# alten nach $GRAPH_DIR/.old. Beide beginnen mit einem Punkt, und `rm -rf
# "$GRAPH_DIR"/*` fasst Punktdateien in der POSIX-Shell nicht an — darauf
# verlaesst sich switch-region.sh ausdruecklich (siehe Kommentar dort um
# Zeile 770). Wer den Wipe auf `find -delete` oder dotglob umstellt, loescht
# einem laufenden Regionswechsel den halb gebauten Graphen unter den Fuessen.
D6="$TMP/mit_staging"; mkdir -p "$D6/.staging" "$D6/.old"
printf 'x' > "$D6/location_index"
printf 'NEU' > "$D6/.staging/edges"
printf 'ALT' > "$D6/.old/edges"
printf '%s' "$FP" > "$D6/.graph_fingerprint"
run_block "$D6" >/dev/null
check ".staging bleibt beim Wipe erhalten" "$(cat "$D6/.staging/edges" 2>/dev/null)" "NEU"
check ".old bleibt beim Wipe erhalten"     "$(cat "$D6/.old/edges" 2>/dev/null)"     "ALT"

# ── Fall 7: Landmarks sind kein Grund fuer einen Neuaufbau ──────────────────
# Sie stehen bewusst nicht im Fingerprint: einem fertigen Graphen ohne
# Landmarks rechnet der Entrypoint sie nach, statt neu zu importieren.
D7="$TMP/ohne_lm"; mkdir -p "$D7"
printf 'x' > "$D7/edges"
printf '%s' "$FP" > "$D7/.graph_fingerprint"
check "Graph ohne Landmarks wird nicht neu gebaut" "$(run_block "$D7")" "KEINER"

# ── Fall 8: ein Neuaufbau raeumt die Punktdateien der Landmarks mit weg ─────
# Sonst hielte eine alte .lm_vorbereitung den Deploy zurueck, oder ein altes
# .lm_gescheitert verhinderte die Landmarks des neuen Graphen.
D8="$TMP/lm_reste"; mkdir -p "$D8"
printf 'x' > "$D8/location_index"
: > "$D8/.lm_vorbereitung"
printf 'alt' > "$D8/.lm_gescheitert"
printf '%s' "$FP" > "$D8/.graph_fingerprint"
run_block "$D8" >/dev/null
check "Neuaufbau: .lm_vorbereitung und .lm_gescheitert weg" \
    "$(ls -A "$D8" | grep -c '^\.lm_')" "0"

exit $FAILED
