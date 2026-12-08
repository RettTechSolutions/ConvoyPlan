#!/bin/bash
# sicherung.sh — Instanz-Backup aus dem Portal: Trigger, Spiegel, Deploy-Sperre.
#
# Von BEIDEN Updater-Varianten per `source` eingebunden (wie anwesenheit.sh).
# Der Updater ist der einzige Container mit Root und Docker-Socket; BACKUP_DIR
# (chmod 700, root) kann das Backend nicht lesen. Er fuehrt deshalb
# scripts/backup.sh des Hosts aus (CONVOYPLAN_DIR/BACKUP_DIR sind unter
# identischen absoluten Pfaden gemountet) und spiegelt die Statusdateien aus
# BACKUP_DIR nach /update_status/sicherung.json, das das Backend liest.
#
# Voraussetzung beim Aufrufer, VOR dem `source`: log().
#
#   sicherung_spiegeln          schreibt sicherung.json (atomar)
#   sicherung_trigger_pruefen   backup-trigger -> backup.sh im Hintergrund
#   offsite_haelt_deploy        0 = AUTOMATISCHES Deploy zurueckstellen (.offsite-laeuft frisch);
#                               nur in den automatischen Pfaden, nie vor dem manuellen Trigger
#   sicherung_runde             beides, in jeder Trigger-Runde
#   sicherung_haelt_deploy      0 = Deploy zurueckstellen (.laeuft ist frisch) — auch
#                               ein manueller Trigger wartet, statt pg_dump abzuschiessen

SICHERUNG_STATUS_DIR="${SICHERUNG_STATUS_DIR:-/update_status}"
SICHERUNG_HOLD_MAX="${BACKUP_HOLD_MAX:-7200}"
# Upload ausser Haus (scripts/offsite.sh). Beide Fristen gehen im Spiegel als
# hold_max_s mit; das Backend rechnet mit ihnen und nur ohne sie (aelterer Updater)
# mit seinen eigenen Vorgaben (services/sicherung.HOLD_MAX_S, OFFSITE_HOLD_MAX_S).
OFFSITE_HOLD_MAX="${OFFSITE_HOLD_MAX:-21600}"

_sich_json_str() {
    local s="$1"
    s="${s//\\/\\\\}"; s="${s//\"/\\\"}"
    printf '"%s"' "${s//$'\n'/ }"
}

# Dateiinhalt als rohes JSON, oder null wenn fehlt/leer.
_sich_roh() {
    # backup.sh kann die Datei zwischen Pruefung und Lesen loeschen; unter
    # `set -e` darf das den Updater nicht beenden.
    local out=""
    if [ -s "$1" ]; then
        out="$( { tr -d '\n' < "$1"; } 2>/dev/null )" || out=""
    fi
    printf '%s' "${out:-null}"
    return 0
}

# Leer = eingebunden; sonst der Grund. Die Texte nennen die Schluessel der .env
# (SICHERUNG_*), nicht die Namen im Updater — der Betreiber sieht nur die .env.
#
# Veraltet: Der Installer holt scripts/backup.sh vom letzten Release, nicht von
# main. Ein Skript von vor dem Backup-Portal schreibt weder .laeuft noch Index;
# eingebunden zeigte das Portal dann fuer immer Altbestand, und die Deploy-Sperre
# griffe nie. Erkannt am Statusprotokoll (letzter-lauf.json) im Skript.
_sich_grund() {
    if [ -z "${CONVOYPLAN_DIR:-}" ] || [ -z "${BACKUP_DIR:-}" ]; then
        echo "SICHERUNG_INSTALLATION und SICHERUNG_ZIEL fehlen in der .env — Installer erneut ausführen."
    elif [ "${CONVOYPLAN_DIR#/}" = "${CONVOYPLAN_DIR}" ] || [ "${BACKUP_DIR#/}" = "${BACKUP_DIR}" ]; then
        echo "SICHERUNG_INSTALLATION und SICHERUNG_ZIEL in der .env müssen absolute Pfade sein (beginnen mit /) — Installer erneut ausführen."
    elif [ ! -f "${CONVOYPLAN_DIR}/scripts/backup.sh" ]; then
        echo "${CONVOYPLAN_DIR}/scripts/backup.sh fehlt — Installer erneut ausführen."
    elif ! grep -q 'letzter-lauf.json' "${CONVOYPLAN_DIR}/scripts/backup.sh" 2>/dev/null; then
        echo "scripts/backup.sh ist veraltet (meldet keinen Status) — Installer erneut ausführen."
    fi
    return 0
}

# Frist als JSON-Zahl, oder null wenn kein Wert in Sekunden.
_sich_zahl() {
    case "$1" in ''|*[!0-9]*|0*) printf 'null' ;; *) printf '%s' "$1" ;; esac
}

# 0 = die Sperre von offsite.sh ist belegt — oder es laesst sich nicht sagen.
# flock -n auf .offsite.lock: gelingt es, haelt kein Upload die Sperre. Auf einem
# Host ohne flock sperrt offsite.sh mit dem Verzeichnis .offsite.lock.d; das liegt
# dann da, und ob sein Prozess lebt, sieht der Updater nicht (anderer PID-Raum).
_offsite_sperre_belegt() {
    local lock="${BACKUP_DIR}/.offsite.lock"
    [ ! -d "${BACKUP_DIR}/.offsite.lock.d" ] || return 0
    command -v flock >/dev/null 2>&1 || return 0
    [ -f "${lock}" ] || return 1
    flock -n "${lock}" true 2>/dev/null && return 1
    return 0
}

# 0 = .offsite-laeuft liegt, aber kein Upload haelt die Sperre: Der Lauf ist
# gestorben, ohne aufzuraeumen — typisch ein Upload aus dem Portal, dessen
# Updater-Container ein Update ersetzt hat. Sonst hielte die Marke automatische
# Deploys und den Knopf bis OFFSITE_HOLD_MAX (6 h) fest. Die Marke bleibt liegen,
# damit das Portal den Abbruch zeigt; der naechste Lauf ersetzt sie.
# Geprueft wird nur, wenn die Marke liegt: Das kurze flock -n koennte sonst einem
# gerade startenden Lauf die Sperre wegschnappen (der endete mit 75).
_offsite_verwaist() {
    [ -f "${BACKUP_DIR}/.offsite-laeuft" ] || return 1
    _offsite_sperre_belegt && return 1
    return 0
}

# Wert aus offsite.env, ohne die Datei auszufuehren (wie offsite.sh). Nur
# OFFSITE_LOESCHEN und OFFSITE_AUFBEWAHRUNG_TAGE — dort stehen keine Zugangsdaten.
_offsite_env_wert() {
    sed -n "s/^$1=//p" "${CONVOYPLAN_DIR}/offsite/offsite.env" 2>/dev/null | tail -n 1 | tr -d "\"'\r"
}

# Leer = Upload einrichtbar/eingerichtet; sonst der Grund. Geprueft wird nur,
# dass offsite.env da ist — die Zugangsdaten liest der Updater nie.
_offsite_grund() {
    local g
    g="$(_sich_grund)"
    if [ -n "${g}" ]; then
        echo "${g}"
    elif [ ! -f "${CONVOYPLAN_DIR}/scripts/offsite.sh" ]; then
        echo "scripts/offsite.sh fehlt — Installer erneut ausführen"
    elif [ ! -f "${CONVOYPLAN_DIR}/offsite/offsite.env" ]; then
        echo "nicht eingerichtet"
    fi
    return 0
}

# Der Block "offsite" der Spiegeldatei.
# Neben dem Stand des letzten Laufs: Modus und Aufbewahrung aus offsite.env (die
# Karte zeigt sie so schon vor dem ersten Lauf), verwaist (siehe _offsite_verwaist)
# und hold_max_s (OFFSITE_HOLD_MAX, damit das Backend mit derselben Frist rechnet).
_offsite_json() {
    local grund status laeuft modus tage verwaist=false hold
    hold="$(_sich_zahl "${OFFSITE_HOLD_MAX}")"
    grund="$(_offsite_grund)"
    if [ -n "${grund}" ]; then
        printf '{"eingerichtet": false, "grund": %s, "status": null, "laeuft": null, "hold_max_s": %s}' \
            "$(_sich_json_str "${grund}")" "${hold}"
        return 0
    fi
    status="$(_sich_roh "${BACKUP_DIR}/offsite.json")"
    laeuft="$(_sich_roh "${BACKUP_DIR}/.offsite-laeuft")"
    # Eine kaputte Datei darf den Spiegel nicht ungueltig machen (im Updater gibt
    # es kein python/jq): nur ein einzeiliges Objekt wird roh eingebettet.
    case "${status}" in null|"{"*"}") ;; *) status=null ;; esac
    case "${laeuft}" in null|"{"*"}") ;; *) laeuft=null ;; esac
    modus="$(_offsite_env_wert OFFSITE_LOESCHEN)"
    case "${modus}" in anbieter|server) modus="\"${modus}\"" ;; *) modus=null ;; esac
    tage="$(_offsite_env_wert OFFSITE_AUFBEWAHRUNG_TAGE)"
    tage="$(_sich_zahl "${tage:-30}")"
    if _offsite_verwaist; then verwaist=true; fi
    printf '{"eingerichtet": true, "grund": null, "status": %s, "laeuft": %s, "verwaist": %s, "modus": %s, "aufbewahrung_tage": %s, "hold_max_s": %s}' \
        "${status}" "${laeuft}" "${verwaist}" "${modus}" "${tage}" "${hold}"
    return 0
}

sicherung_spiegeln() {
    local grund ziel tmp index letzter laeuft offsite
    grund="$(_sich_grund)"
    offsite="$(_offsite_json)"
    ziel="${SICHERUNG_STATUS_DIR}/sicherung.json"
    tmp="${ziel}.tmp.$$"
    if [ -n "${grund}" ]; then
        printf '{"eingebunden": false, "grund": %s, "index": null, "letzter_lauf": null, "laeuft": null, "hold_max_s": %s, "offsite": %s, "gespiegelt_at": "%s"}\n' \
            "$(_sich_json_str "${grund}")" "$(_sich_zahl "${SICHERUNG_HOLD_MAX}")" "${offsite}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
    else
        index="$(_sich_roh "${BACKUP_DIR}/sicherungen.json")"
        letzter="$(_sich_roh "${BACKUP_DIR}/letzter-lauf.json")"
        laeuft="$(_sich_roh "${BACKUP_DIR}/.laeuft")"
        printf '{"eingebunden": true, "grund": null, "index": %s, "letzter_lauf": %s, "laeuft": %s, "hold_max_s": %s, "offsite": %s, "gespiegelt_at": "%s"}\n' \
            "${index}" "${letzter}" "${laeuft}" "$(_sich_zahl "${SICHERUNG_HOLD_MAX}")" "${offsite}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
    fi
    mv -f "${tmp}" "${ziel}" 2>/dev/null || rm -f "${tmp}"
    return 0
}

sicherung_trigger_pruefen() {
    local trigger="${SICHERUNG_STATUS_DIR}/backup-trigger" grund
    _offsite_trigger_pruefen
    [ -f "${trigger}" ] || return 0
    rm -f "${trigger}"
    grund="$(_sich_grund)"
    if [ -n "${grund}" ]; then
        log "Backup angefordert, aber nicht möglich: ${grund}"
        sicherung_spiegeln
        return 0
    fi
    log "Backup aus dem Portal angefordert — starte ${CONVOYPLAN_DIR}/scripts/backup.sh"
    BACKUP_AUSLOESER=portal BACKUP_DIR="${BACKUP_DIR}" \
        bash "${CONVOYPLAN_DIR}/scripts/backup.sh" > "${SICHERUNG_STATUS_DIR}/backup.log" 2>&1 &
    sicherung_spiegeln
    return 0
}

_offsite_trigger_pruefen() {
    local trigger="${SICHERUNG_STATUS_DIR}/offsite-trigger" grund logd="${SICHERUNG_STATUS_DIR}/offsite.log"
    [ -f "${trigger}" ] || return 0
    rm -f "${trigger}"
    grund="$(_offsite_grund)"
    if [ -n "${grund}" ]; then
        log "Upload außer Haus angefordert, aber nicht möglich: ${grund}"
        printf '%s Upload nicht gestartet: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${grund}" > "${logd}" 2>/dev/null || true
        sicherung_spiegeln
        return 0
    fi
    # Laeuft schon einer (Knopf zweimal, oder der Upload nach dem Backup), endete
    # offsite.sh mit 75 — aber erst, nachdem `>` das Protokoll des laufenden geleert
    # haette. Nur die flock-Sperre zaehlt hier; die Verzeichnissperre eines Hosts ohne
    # flock prueft offsite.sh selbst (samt verwaister).
    if command -v flock >/dev/null 2>&1 && [ -f "${BACKUP_DIR}/.offsite.lock" ] \
        && ! flock -n "${BACKUP_DIR}/.offsite.lock" true 2>/dev/null; then
        log "Upload außer Haus angefordert, aber es läuft schon einer — nichts gestartet"
        sicherung_spiegeln
        return 0
    fi
    log "Upload außer Haus aus dem Portal angefordert — starte ${CONVOYPLAN_DIR}/scripts/offsite.sh"
    OFFSITE_AUSLOESER=portal BACKUP_DIR="${BACKUP_DIR}" \
        bash "${CONVOYPLAN_DIR}/scripts/offsite.sh" > "${logd}" 2>&1 &
    sicherung_spiegeln
    return 0
}

sicherung_runde() {
    sicherung_trigger_pruefen
    sicherung_spiegeln
}

# Alter der Datei ueber die Aenderungszeit (backup.sh schreibt .laeuft einmal
# beim Start; ein verwaistes nach Absturz wird so nach BACKUP_HOLD_MAX ignoriert).
# Gemeldet wird einmal je Lauf (Aenderungszeit von .laeuft): ein wartender Trigger
# fragt alle TRIGGER_POLL Sekunden und schriebe sonst stundenlang dieselbe Zeile.
_SICHERUNG_GEMELDET=""
sicherung_haelt_deploy() {
    local f mtime jetzt
    [ -n "${BACKUP_DIR:-}" ] || return 1
    f="${BACKUP_DIR}/.laeuft"
    [ -f "${f}" ] || return 1
    mtime="$(stat -c %Y "${f}" 2>/dev/null || echo 0)"
    jetzt="$(date +%s)"
    [ $((jetzt - mtime)) -lt "${SICHERUNG_HOLD_MAX}" ] || return 1
    if [ "${_SICHERUNG_GEMELDET}" != "${mtime}" ]; then
        log "Backup läuft — Update zurückgestellt bis zu seinem Ende"
        _SICHERUNG_GEMELDET="${mtime}"
    fi
    return 0
}

# Wie sicherung_haelt_deploy, aber fuer den Upload — und NUR in den automatischen
# Deploy-Pfaden aufgerufen (der manuelle Trigger wartet nicht auf einen Upload,
# der bis zu Stunden dauert; Ruling 8).
_OFFSITE_GEMELDET=""
offsite_haelt_deploy() {
    local f mtime jetzt
    [ -n "${BACKUP_DIR:-}" ] || return 1
    f="${BACKUP_DIR}/.offsite-laeuft"
    [ -f "${f}" ] || return 1
    mtime="$(stat -c %Y "${f}" 2>/dev/null || echo 0)"
    jetzt="$(date +%s)"
    [ $((jetzt - mtime)) -lt "${OFFSITE_HOLD_MAX}" ] || return 1
    # Gestorbener Lauf (Updater ersetzt): nichts mehr abzuwarten.
    _offsite_verwaist && return 1
    if [ "${_OFFSITE_GEMELDET}" != "${mtime}" ]; then
        log "Upload außer Haus läuft — Update zurückgestellt bis zu seinem Ende"
        _OFFSITE_GEMELDET="${mtime}"
    fi
    return 0
}
