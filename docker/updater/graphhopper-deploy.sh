#!/bin/bash
# graphhopper-deploy.sh — einen laufenden Graph-Import nicht abwuergen.
#
# Von BEIDEN Updater-Varianten per `source` eingebunden (update.sh UND
# update-images.sh) — dieselbe Begruendung wie bei region-hook.sh: beide haben
# einen Deploy, der `docker compose up -d` ueber ALLE Dienste laufen laesst, und
# ein Fix in nur einem der beiden waere fuer die andere Installationsart nicht
# vorhanden.
#
# Das Problem: `up -d` tauscht jeden Dienst mit neuem Image aus, auch
# graphhopper — und trifft dort unter Umstaenden einen laufenden Import. Der
# Graph-Bau der groesseren Regionen dauert 45-75 Minuten; ein Deploy mitten
# darin laesst einen TORSO im Volume zurueck: Bruchstuecke plus ein
# location_index, aber kein `edges`.
#
# Am 2026-09-19 hat genau das das Routing gekostet. Der Updater lief auf
# nightly/auto und deployte mehrmals taeglich; einer dieser Deploys traf den
# Import. Danach sah der Entrypoint einen passenden Fingerprint (er schreibt ihn
# VOR dem Import, er beweist also keine Vollstaendigkeit), GraphHopper
# importierte 13 Minuten neu, las den liegengebliebenen location_index und starb
# an "location index was opened with incorrect graph" — worauf
# `restart: unless-stopped` von vorn anfing.
#
# graphhopper/entrypoint.sh erkennt so einen Torso inzwischen selbst und raeumt
# ihn weg (graphhopper/tests/test_entrypoint_graph_zustand.sh). Der Schaden ist
# damit nicht mehr dauerhaft, aber teuer bleibt er: der Import beginnt von vorn,
# und solange routet nichts. Deshalb wird graphhopper aus dem Deploy
# herausgenommen, solange er baut, und hinterher nachgezogen.
#
# Nachgewiesen wird ueber dieselbe Datei, an der auch der Entrypoint und
# switch-region.sh Vollstaendigkeit ablesen: `edges` gibt es erst bei einem
# fertigen Graphen. Ein Regionswechsel kommt dabei nicht ins Gehege — dessen
# Lock haelt jedes Update ohnehin an (region_switch_blocked in region-hook.sh).
#
# Voraussetzungen beim Aufrufer, VOR dem `source`:
#   log()                    — beide Updater-Skripte definieren sie ganz oben
#   COMPOSE_PROJECT          — Name des Compose-Projekts
#   gh_deploy_graphhopper()  — tauscht NUR den graphhopper-Dienst; der Aufruf
#                              unterscheidet sich zwischen den beiden Skripten
#                              (Image-Pull vs. Build aus dem Checkout), deshalb
#                              liegt er beim Aufrufer und nicht hier.
#
# Stellt zwei Funktionen bereit:
#
#   _plan_deploy_services "<dienste>"
#       Setzt DEPLOY_SERVICES auf die Dienste, die dieses Deploy anfassen darf.
#       Das Ergebnis steht in einer Variablen und nicht auf stdout, weil log()
#       auch auf stdout schreibt — in einer Kommandosubstitution landeten die
#       Meldungen mitten in der Dienstliste.
#
#   _deploy_deferred_graphhopper
#       Holt einen zurueckgestellten Deploy nach, sobald der Import durch ist.
#       Gehoert in die Poll-Schleife und nicht an das Ende des Deploys: zwischen
#       beidem liegt bis zu eine Stunde, und solange darf der Updater nicht
#       stehenbleiben.
#
#   _deploy_deferred_overpass
#       Dasselbe fuer die eigene Overpass-Instanz (Abschnitt unten). Braucht beim
#       Aufrufer zusaetzlich op_deploy_overpass().
#
# Eigene Overpass-Instanz (docker/overpass): Ihr Import aus dem PBF dauert bei
# Deutschland samt Nachbarn Stunden. Ein Deploy, der den Container neu erzeugt
# (neues Image, geaenderte Compose-Konfiguration), bricht ihn ab; der
# Entrypoint verwirft danach das halbe Staging und beginnt von vorn. Belegt wird
# der Import ueber den Zustand, den der Entrypoint selbst meldet
# (/db/status.json, "zustand":"import"), gelesen per `docker exec` — so braucht
# der Updater keinen weiteren Mount, und eine Compose-Datei von vor dieser
# Aenderung reicht.

# Ueberschreibbar fuer Tests; die Betriebs-Defaults bleiben unveraendert —
# dasselbe Muster wie TRIGGER_FILE und REGION_STATUS_DIR.
GRAPH_DIR="${GRAPH_DIR:-/data/graph}"
GH_DEFER_FILE="${GH_DEFER_FILE:-/update_status/graphhopper_deferred}"
# Obergrenze der Zurueckstellung. Ohne sie schnitte ein Container, der aus einem
# ANDEREN Grund nie ein `edges` schreibt (OOM im Import, Platte voll), den
# GraphHopper-Dienst dauerhaft von jedem Update ab — auch von dem, das den
# Fehler behebt. Vier Stunden liegen deutlich ueber dem laengsten bekannten
# Import (75 min) und deutlich unter "faellt niemandem auf".
GH_IMPORT_GRACE="${GH_IMPORT_GRACE:-14400}"

_graphhopper_cid() {
    docker ps -q \
        --filter "label=com.docker.compose.project=${COMPOSE_PROJECT}" \
        --filter "label=com.docker.compose.service=graphhopper" | head -1
}

# Baut GraphHopper gerade? Laufender Container UND kein fertiger Graph — oder
# ein fertiger, dem der Entrypoint gerade die Landmarks nachrechnet
# (.lm_vorbereitung, siehe graphhopper/entrypoint.sh). Ein Deploy mitten darin
# hinterliesse keinen Torso, aber die Rechnung finge von vorn an, und so lange
# routet nichts.
#
# Fehlt das Graph-Volume in diesem Container (Altinstallation ohne den Mount),
# lautet die Antwort NEIN: lieber wie bisher deployen als wegen einer Datei, die
# hier gar nicht sichtbar ist, jeden Deploy dieses Dienstes zurueckzustellen.
# Ein gestoppter Container baut nichts — dann deployt es normal.
_graphhopper_importing() {
    if [ ! -d "${GRAPH_DIR}" ]; then return 1; fi
    if [ -f "${GRAPH_DIR}/edges" ] && [ ! -f "${GRAPH_DIR}/.lm_vorbereitung" ]; then return 1; fi
    if [ -z "$(_graphhopper_cid)" ]; then return 1; fi
    return 0
}

# Epoch-Sekunden, seit wann zurueckgestellt wird; leer = gar nicht. Die Marke
# liegt im geteilten Volume und ueberlebt damit einen Neustart des Updaters —
# sonst begaenne die Geduldsfrist bei jedem Updater-Tausch von neuem.
_gh_defer_since() {
    if [ -f "${GH_DEFER_FILE}" ]; then
        tr -dc '0-9' < "${GH_DEFER_FILE}" 2>/dev/null || true
    fi
}

OP_DEFER_FILE="${OP_DEFER_FILE:-/update_status/overpass_deferred}"
# Obergrenze wie GH_IMPORT_GRACE, aber laenger: Der Import einer grossen Region
# dauert ein Vielfaches des Graphen. Ein Import, der scheitert, meldet `fehler`
# statt `import` und haelt dann nichts mehr auf; die Frist faengt nur den Fall,
# in dem der Zustand auf `import` haengen bleibt.
OP_IMPORT_GRACE="${OP_IMPORT_GRACE:-86400}"

_overpass_cid() {
    docker ps -q \
        --filter "label=com.docker.compose.project=${COMPOSE_PROJECT}" \
        --filter "label=com.docker.compose.service=overpass" | head -1
}

# Importiert die eigene Overpass-Instanz gerade? Laufender Container UND
# "zustand":"import" in seinem status.json. Kein Container, kein status.json
# (ruhende Instanz, OVERPASS_LOCAL=false) oder ein anderer Zustand: NEIN.
_overpass_importing() {
    local cid
    cid="$(_overpass_cid)"
    [ -n "${cid}" ] || return 1
    docker exec "${cid}" cat /db/status.json 2>/dev/null \
        | tr -d ' \n' | grep -q '"zustand":"import"'
}

_op_defer_since() {
    if [ -f "${OP_DEFER_FILE}" ]; then
        tr -dc '0-9' < "${OP_DEFER_FILE}" 2>/dev/null || true
    fi
}

# Nimmt overpass aus DEPLOY_SERVICES, solange importiert wird (gerufen aus
# _plan_deploy_services, nach dem GraphHopper-Teil).
_plan_overpass() {
    local since now
    if ! _overpass_importing; then
        rm -f "${OP_DEFER_FILE}" 2>/dev/null || true
        return 0
    fi
    now="$(date +%s)"
    since="$(_op_defer_since)"
    if [ -z "${since}" ]; then
        since="${now}"
        echo "${since}" > "${OP_DEFER_FILE}" 2>/dev/null || true
    fi
    if [ "$((now - since))" -ge "${OP_IMPORT_GRACE}" ]; then
        log "Overpass meldet seit $(( (now - since) / 60 )) Minuten einen Import — Geduldsfrist abgelaufen, der Dienst wird jetzt mitgetauscht."
        rm -f "${OP_DEFER_FILE}" 2>/dev/null || true
        return 0
    fi
    log "Die eigene Overpass-Instanz importiert gerade — dieser Dienst wird aus dem Deploy herausgenommen und nach dem Import nachgezogen; alle anderen werden aktualisiert."
    DEPLOY_SERVICES="$(echo "${DEPLOY_SERVICES}" | tr ' ' '\n' | grep -v '^overpass$' | tr '\n' ' ')"
}

_deploy_deferred_overpass() {
    [ -f "${OP_DEFER_FILE}" ] || return 0
    if _overpass_importing; then
        return 0
    fi
    log "Zurueckgestellter Overpass-Deploy wird nachgeholt (Import ist durch)."
    if op_deploy_overpass; then
        rm -f "${OP_DEFER_FILE}" 2>/dev/null || true
        log "Overpass laeuft auf dem aktuellen Stand."
    else
        log "WARNUNG: Nachholen des Overpass-Deploys fehlgeschlagen — der naechste Zyklus versucht es erneut."
    fi
}

DEPLOY_SERVICES=""
_plan_deploy_services() {
    _plan_graphhopper "$1"
    _plan_overpass
}

_plan_graphhopper() {
    local all="$1" since now
    DEPLOY_SERVICES="${all}"
    if ! _graphhopper_importing; then
        rm -f "${GH_DEFER_FILE}" 2>/dev/null || true
        return 0
    fi
    now="$(date +%s)"
    since="$(_gh_defer_since)"
    if [ -z "${since}" ]; then
        since="${now}"
        echo "${since}" > "${GH_DEFER_FILE}" 2>/dev/null || true
    fi
    if [ "$((now - since))" -ge "${GH_IMPORT_GRACE}" ]; then
        log "GraphHopper hat seit $(( (now - since) / 60 )) Minuten noch immer keinen fertigen Graphen (kein ${GRAPH_DIR}/edges oder Landmarks in Arbeit) — Geduldsfrist abgelaufen, der Dienst wird jetzt mitgetauscht."
        rm -f "${GH_DEFER_FILE}" 2>/dev/null || true
        return 0
    fi
    log "GraphHopper baut gerade den Routing-Graphen (kein ${GRAPH_DIR}/edges oder Landmarks in Arbeit) — dieser Dienst wird aus dem Deploy herausgenommen und nach dem Import nachgezogen; alle anderen werden aktualisiert."
    DEPLOY_SERVICES="$(echo "${all}" | tr ' ' '\n' | grep -v '^graphhopper$' | tr '\n' ' ')"
}

_deploy_deferred_graphhopper() {
    [ -f "${GH_DEFER_FILE}" ] || return 0
    if _graphhopper_importing; then
        return 0
    fi
    log "Zurueckgestellter GraphHopper-Deploy wird nachgeholt (Graph ist fertig)."
    if gh_deploy_graphhopper; then
        rm -f "${GH_DEFER_FILE}" 2>/dev/null || true
        log "GraphHopper laeuft auf dem aktuellen Stand."
    else
        log "WARNUNG: Nachholen des GraphHopper-Deploys fehlgeschlagen — der naechste Zyklus versucht es erneut."
    fi
}
