#!/usr/bin/env bash
# docker/updater/tests/test_overpass_import_deploy.sh
#
# Prueft die Zusage aus docker/updater/graphhopper-deploy.sh, Abschnitt
# „Eigene Overpass-Instanz“: Ein Deploy erzeugt den overpass-Container NICHT
# neu, solange er importiert — und zieht ihn nach, sobald der Import durch ist.
#
# Anlass: Der Import einer grossen Region (Deutschland samt Nachbarn) dauert
# Stunden. Ein Update, das den Container mittendrin neu erzeugt, verwirft das
# halbe Staging, und der Import beginnt von vorn.
#
# Ohne Docker-Daemon: `docker` ist ein PATH-Stub, der einen laufenden
# overpass-Container und dessen status.json vorspielt. Die Verdrahtung in
# beiden Updatern wird am Quelltext geprueft.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
UPDATER_DIR="$(cd "$HERE/.." && pwd)"
FAILED=0

ok()    { echo "ok   — $1"; }
bad()   { echo "FAIL — $1"; FAILED=1; }
eq()    { if [ "$2" = "$3" ]; then ok "$1"; else echo "FAIL — $1: erwartet '$3', bekam '$2'"; FAILED=1; fi; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

BIN="$TMP/bin"; mkdir -p "$BIN"
# STUB_OP_RUNNING: es gibt einen laufenden overpass-Container.
# STUB_OP_STATUS:  Inhalt von /db/status.json darin (leer = Datei fehlt).
cat > "$BIN/docker" <<'STUB'
#!/usr/bin/env bash
if [ "${1:-}" = "ps" ] && printf '%s\n' "$@" | grep -q 'service=overpass'; then
    [ -n "${STUB_OP_RUNNING:-}" ] && echo "opcid000000"
    exit 0
fi
if [ "${1:-}" = "exec" ] && [ "${2:-}" = "opcid000000" ] && [ "${3:-}" = "cat" ]; then
    [ -n "${STUB_OP_STATUS:-}" ] || exit 1
    printf '%s\n' "$STUB_OP_STATUS"
    exit 0
fi
exit 0
STUB
chmod +x "$BIN/docker"
export PATH="$BIN:$PATH"

GRAPH="$TMP/graph"; mkdir -p "$GRAPH"; touch "$GRAPH/edges"   # GraphHopper fertig
DEFER="$TMP/overpass_deferred"
LOGF="$TMP/log.txt"

mit_funktionen() {
    ( set -uo pipefail
      : > "$LOGF"
      log() { echo "$*" >> "$LOGF"; }
      gh_deploy_graphhopper() { echo "GH-DEPLOY" >> "$LOGF"; }
      op_deploy_overpass() {
          echo "OP-DEPLOY" >> "$LOGF"
          [ -z "${STUB_DEPLOY_FAILS:-}" ]
      }
      COMPOSE_PROJECT=convoyplan
      GRAPH_DIR="$GRAPH" GH_DEFER_FILE="$TMP/gh_deferred"
      OP_DEFER_FILE="$DEFER" OP_IMPORT_GRACE="${OP_IMPORT_GRACE:-86400}"
      # shellcheck source=/dev/null
      . "$UPDATER_DIR/graphhopper-deploy.sh"
      eval "$1" )
}

ALLE="backend frontend caddy graphhopper overpass db"
IMPORT='{"version":1,"zustand":"import","region":"","import_region":"merged-x.osm.pbf"}'
BETRIEB='{"version":1,"zustand":"betrieb","region":"merged-x.osm.pbf"}'
FEHLER='{"version":1,"zustand":"fehler","region":"","fehler":"Import gescheitert"}'
plan() { mit_funktionen '_plan_deploy_services "$ALLE"; echo "$DEPLOY_SERVICES"' | tr -s ' ' | sed 's/ $//'; }

# 1 — Import laeuft: overpass raus, Marke gesetzt, Rest bleibt
rm -f "$DEFER"
out="$(STUB_OP_RUNNING=1 STUB_OP_STATUS="$IMPORT" plan)"
eq "1a im Import: overpass nicht im Deploy" "$out" "backend frontend caddy graphhopper db"
[ -s "$DEFER" ] && ok "1b im Import: Marke gesetzt" || bad "1b im Import: Marke gesetzt"
grep -q "importiert gerade" "$LOGF" && ok "1c im Import: steht im Log" || bad "1c im Import: steht im Log"

# 2 — Status mit Leerzeichen und Zeilenumbruechen (anders formatiert) zaehlt auch
rm -f "$DEFER"
out="$(STUB_OP_RUNNING=1 STUB_OP_STATUS='{ "zustand": "import" }' plan)"
eq "2  anders formatiertes status.json" "$out" "backend frontend caddy graphhopper db"

# 3 — Betrieb, Fehler, ruhend, gestoppt: normal deployen, keine Marke
for fall in "betrieb|1|$BETRIEB" "fehler|1|$FEHLER" "ruhend (kein status.json)|1|" "gestoppt|| $IMPORT"; do
    name="${fall%%|*}"; rest="${fall#*|}"; laeuft="${rest%%|*}"; status="${rest#*|}"
    rm -f "$DEFER"
    out="$(STUB_OP_RUNNING="$laeuft" STUB_OP_STATUS="$status" plan)"
    eq "3  $name: overpass wird mitgetauscht" "$out" "$ALLE"
    [ -e "$DEFER" ] && bad "3  $name: keine Marke" || ok "3  $name: keine Marke"
done

# 4 — eine alte Marke wird weggeraeumt, sobald kein Import mehr laeuft
echo "$(date +%s)" > "$DEFER"
STUB_OP_RUNNING=1 STUB_OP_STATUS="$BETRIEB" plan >/dev/null
[ -e "$DEFER" ] && bad "4  Marke nach dem Import weg" || ok "4  Marke nach dem Import weg"

# 5 — Geduldsfrist abgelaufen: trotzdem tauschen, Marke weg, im Log
echo "$(( $(date +%s) - 90000 ))" > "$DEFER"
out="$(STUB_OP_RUNNING=1 STUB_OP_STATUS="$IMPORT" plan)"
eq "5a abgelaufene Frist: overpass wird getauscht" "$out" "$ALLE"
[ -e "$DEFER" ] && bad "5b abgelaufene Frist: Marke weg" || ok "5b abgelaufene Frist: Marke weg"
grep -q "Geduldsfrist" "$LOGF" && ok "5c abgelaufene Frist: im Log" || bad "5c abgelaufene Frist: im Log"

# 6 — innerhalb der Frist bleibt die erste Marke (die Frist beginnt nicht neu)
alt=$(( $(date +%s) - 3600 )); echo "$alt" > "$DEFER"
STUB_OP_RUNNING=1 STUB_OP_STATUS="$IMPORT" plan >/dev/null
eq "6  Marke behaelt ihren Beginn" "$(cat "$DEFER")" "$alt"

# 7 — GraphHopper und Overpass zugleich im Bau: beide raus
rm -f "$DEFER"; rm -f "$GRAPH/edges"
out="$(STUB_OP_RUNNING=1 STUB_OP_STATUS="$IMPORT" STUB_GH=1 mit_funktionen '
    _graphhopper_cid() { echo ghcid; }
    _plan_deploy_services "$ALLE"; echo "$DEPLOY_SERVICES"' | tr -s ' ' | sed 's/ $//')"
eq "7  beide im Bau: beide nicht im Deploy" "$out" "backend frontend caddy db"
touch "$GRAPH/edges"

# 8 — Nachholen
echo "$(date +%s)" > "$DEFER"
STUB_OP_RUNNING=1 STUB_OP_STATUS="$IMPORT" mit_funktionen '_deploy_deferred_overpass'
grep -q OP-DEPLOY "$LOGF" && bad "8a noch im Import: nicht nachgezogen" || ok "8a noch im Import: nicht nachgezogen"
[ -e "$DEFER" ] && ok "8b noch im Import: Marke bleibt" || bad "8b noch im Import: Marke bleibt"

STUB_OP_RUNNING=1 STUB_OP_STATUS="$BETRIEB" mit_funktionen '_deploy_deferred_overpass'
grep -q OP-DEPLOY "$LOGF" && ok "8c fertig: nachgezogen" || bad "8c fertig: nachgezogen"
[ -e "$DEFER" ] && bad "8d fertig: Marke weg" || ok "8d fertig: Marke weg"

echo "$(date +%s)" > "$DEFER"
STUB_DEPLOY_FAILS=1 STUB_OP_RUNNING=1 STUB_OP_STATUS="$BETRIEB" mit_funktionen '_deploy_deferred_overpass'
[ -e "$DEFER" ] && ok "8e gescheitert: Marke bleibt" || bad "8e gescheitert: Marke bleibt"
grep -q WARNUNG "$LOGF" && ok "8f gescheitert: Warnung im Log" || bad "8f gescheitert: Warnung im Log"

rm -f "$DEFER"
STUB_OP_RUNNING=1 STUB_OP_STATUS="$BETRIEB" mit_funktionen '_deploy_deferred_overpass'
[ -s "$LOGF" ] && bad "8g ohne Marke stumm" || ok "8g ohne Marke stumm"

# 9 — Verdrahtung: beide Updater liefern op_deploy_overpass und holen nach
for u in update-images.sh update.sh; do
    f="$UPDATER_DIR/$u"
    grep -q '^op_deploy_overpass()' "$f" && ok "9  $u definiert op_deploy_overpass" || bad "9  $u definiert op_deploy_overpass"
    grep -qE '^[[:space:]]*_deploy_deferred_overpass$' "$f" && ok "9  $u holt zurueckgestellte Deploys nach" \
        || bad "9  $u holt zurueckgestellte Deploys nach"
    # vor dem source, sonst kennt graphhopper-deploy.sh sie beim Aufruf noch nicht — Reihenfolge wie bei GraphHopper
    d="$(grep -n '^op_deploy_overpass()' "$f" | cut -d: -f1)"; s="$(grep -n '^source /graphhopper-deploy.sh' "$f" | cut -d: -f1)"
    if [ -n "$d" ] && [ -n "$s" ] && [ "$d" -lt "$s" ]; then ok "9  $u: Funktion vor dem source"; else bad "9  $u: Funktion vor dem source"; fi
done

exit "$FAILED"
