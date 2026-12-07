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
#   sicherung_runde             beides, in jeder Trigger-Runde
#   sicherung_haelt_deploy      0 = Deploy zurueckstellen (.laeuft ist frisch) — auch
#                               ein manueller Trigger wartet, statt pg_dump abzuschiessen

SICHERUNG_STATUS_DIR="${SICHERUNG_STATUS_DIR:-/update_status}"
SICHERUNG_HOLD_MAX="${BACKUP_HOLD_MAX:-7200}"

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

sicherung_spiegeln() {
    local grund ziel tmp index letzter laeuft
    grund="$(_sich_grund)"
    ziel="${SICHERUNG_STATUS_DIR}/sicherung.json"
    tmp="${ziel}.tmp.$$"
    if [ -n "${grund}" ]; then
        printf '{"eingebunden": false, "grund": %s, "index": null, "letzter_lauf": null, "laeuft": null, "gespiegelt_at": "%s"}\n' \
            "$(_sich_json_str "${grund}")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
    else
        index="$(_sich_roh "${BACKUP_DIR}/sicherungen.json")"
        letzter="$(_sich_roh "${BACKUP_DIR}/letzter-lauf.json")"
        laeuft="$(_sich_roh "${BACKUP_DIR}/.laeuft")"
        printf '{"eingebunden": true, "grund": null, "index": %s, "letzter_lauf": %s, "laeuft": %s, "gespiegelt_at": "%s"}\n' \
            "${index}" "${letzter}" "${laeuft}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
    fi
    mv -f "${tmp}" "${ziel}" 2>/dev/null || rm -f "${tmp}"
    return 0
}

sicherung_trigger_pruefen() {
    local trigger="${SICHERUNG_STATUS_DIR}/backup-trigger" grund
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
