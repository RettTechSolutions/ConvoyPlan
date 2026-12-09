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
#   sicherung_runde             alles davon plus auftraege_runde, in jeder Trigger-Runde
#   sicherung_ermitteln         Einbinden moeglich? -> einbinden-ermittelt.json (Start, nach einbinden)
#   auftraege_runde             Auftragsdateien des Backends (auftraege/<uuid>.json) ausfuehren
#   _sich_pfad_pruefen          Pfadregel fuer lokale Sicherungsverzeichnisse (Einbinden, Verzeichnis)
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

# ── Taeglicher Zeitplan ──────────────────────────────────────────────────────
# Wert aus der .env der Installation (Mount :ro), ohne sie auszufuehren. Je Runde
# neu gelesen: eine Aenderung aus dem Portal gilt ohne Neustart.
_sich_env_lesen() {
    [ -n "${CONVOYPLAN_DIR:-}" ] || return 0
    sed -n "s/^$1=//p" "${CONVOYPLAN_DIR}/.env" 2>/dev/null | tail -n 1 | tr -d "\"'\r"
    return 0
}

# Zeitzone des Zeitplans: SICHERUNG_TZ, sonst TZ des Updaters, sonst Berlin.
_sich_tz() { printf '%s' "${SICHERUNG_TZ:-${TZ:-Europe/Berlin}}"; }
_sich_heute() { TZ="${SICHERUNG_TZ:-${TZ:-Europe/Berlin}}" date +%Y-%m-%d; }
_sich_jetzt_hm() { TZ="${SICHERUNG_TZ:-${TZ:-Europe/Berlin}}" date +%H:%M; }

SICHERUNG_UHRZEIT_VORGABE="03:15"
_sich_uhrzeit_gueltig() { printf '%s' "$1" | grep -Eq '^([01][0-9]|2[0-3]):[0-5][0-9]$'; }
_sich_uhrzeit() {
    local u
    u="$(_sich_env_lesen BACKUP_UHRZEIT)"
    if _sich_uhrzeit_gueltig "${u}"; then printf '%s' "${u}"; else printf '%s' "${SICHERUNG_UHRZEIT_VORGABE}"; fi
}

# Die Sicherung plant der Updater, wenn die .env es sagt UND das backup.sh des
# Hosts neu genug ist (ein altes kennt BACKUP_ZEITPLAN nicht und liefe doppelt).
_sich_zeitplan_updater() {
    [ "$(_sich_env_lesen BACKUP_ZEITPLAN)" = updater ] || return 1
    grep -q 'BACKUP_ZEITPLAN' "${CONVOYPLAN_DIR}/scripts/backup.sh" 2>/dev/null
}

_zeitplan_json() {
    local art=timer tage tag=null
    if [ -n "${CONVOYPLAN_DIR:-}" ] && [ "$(_sich_env_lesen BACKUP_ZEITPLAN)" = updater ]; then art=updater; fi
    tage="$(_sich_env_lesen BACKUP_RETENTION_DAYS)"
    case "${tage}" in ""|*[!0-9]*) tage=null ;; esac
    if [ -f "${SICHERUNG_STATUS_DIR}/backup-zeitplan.tag" ]; then
        tag="$(head -n 1 "${SICHERUNG_STATUS_DIR}/backup-zeitplan.tag" 2>/dev/null | tr -d '\r')"
        case "${tag}" in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) tag="\"${tag}\"" ;; *) tag=null ;; esac
    fi
    printf '{"art": "%s", "uhrzeit": "%s", "aufbewahrung_tage": %s, "letzter_start_tag": %s, "tz": %s}' \
        "${art}" "$(_sich_uhrzeit)" "${tage}" "${tag}" "$(_sich_json_str "$(_sich_tz)")"
}

# Einmal je Kalendertag nach der Uhrzeit. Der Merker steht VOR dem Start: ein
# abgebrochener Lauf wird nicht in jeder Runde neu angestossen (der naechste
# Versuch ist morgen; "Jetzt sichern" bleibt). Eine laufende Sicherung (.laeuft
# frisch) lässt den Tag offen — dann kommt die naechste Runde dran.
sicherung_zeitplan_pruefen() {
    local merker="${SICHERUNG_STATUS_DIR}/backup-zeitplan.tag" heute f mtime
    [ -z "$(_sich_grund)" ] || return 0
    _sich_zeitplan_updater || return 0
    [ "$(_sich_jetzt_hm)" \< "$(_sich_uhrzeit)" ] && return 0
    heute="$(_sich_heute)"
    [ "$(head -n 1 "${merker}" 2>/dev/null)" != "${heute}" ] || return 0
    f="${BACKUP_DIR}/.laeuft"
    if [ -f "${f}" ]; then
        mtime="$(stat -c %Y "${f}" 2>/dev/null || echo 0)"
        [ $(( $(date +%s) - mtime )) -lt "${SICHERUNG_HOLD_MAX}" ] && return 0
    fi
    printf '%s\n' "${heute}" > "${merker}" 2>/dev/null || return 0
    log "Tägliche Sicherung (${heute}, ab $(_sich_uhrzeit)) — starte ${CONVOYPLAN_DIR}/scripts/backup.sh"
    BACKUP_AUSLOESER=zeitplan BACKUP_DIR="${BACKUP_DIR}" \
        bash "${CONVOYPLAN_DIR}/scripts/backup.sh" > "${SICHERUNG_STATUS_DIR}/backup.log" 2>&1 &
    return 0
}

sicherung_spiegeln() {
    local grund ziel tmp index letzter laeuft offsite einbinden bziel zeitplan
    grund="$(_sich_grund)"
    offsite="$(_offsite_json)"
    einbinden="$(_sich_roh "${SICHERUNG_STATUS_DIR}/einbinden-ermittelt.json")"
    case "${einbinden}" in null|"{"*"}") ;; *) einbinden=null ;; esac
    zeitplan="$(_zeitplan_json)"
    bziel=null
    [ -z "${BACKUP_DIR:-}" ] || bziel="$(_sich_json_str "${BACKUP_DIR}")"
    ziel="${SICHERUNG_STATUS_DIR}/sicherung.json"
    tmp="${ziel}.tmp.$$"
    if [ -n "${grund}" ]; then
        printf '{"eingebunden": false, "grund": %s, "index": null, "letzter_lauf": null, "laeuft": null, "hold_max_s": %s, "offsite": %s, "einbinden": %s, "zeitplan": %s, "ziel": %s, "gespiegelt_at": "%s"}\n' \
            "$(_sich_json_str "${grund}")" "$(_sich_zahl "${SICHERUNG_HOLD_MAX}")" "${offsite}" "${einbinden}" "${zeitplan}" "${bziel}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
    else
        index="$(_sich_roh "${BACKUP_DIR}/sicherungen.json")"
        letzter="$(_sich_roh "${BACKUP_DIR}/letzter-lauf.json")"
        laeuft="$(_sich_roh "${BACKUP_DIR}/.laeuft")"
        printf '{"eingebunden": true, "grund": null, "index": %s, "letzter_lauf": %s, "laeuft": %s, "hold_max_s": %s, "offsite": %s, "einbinden": %s, "zeitplan": %s, "ziel": %s, "gespiegelt_at": "%s"}\n' \
            "${index}" "${letzter}" "${laeuft}" "$(_sich_zahl "${SICHERUNG_HOLD_MAX}")" "${offsite}" "${einbinden}" "${zeitplan}" "${bziel}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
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
    sicherung_zeitplan_pruefen
    auftraege_runde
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

# ── Pfadregel ────────────────────────────────────────────────────────────────
# Fuer lokale Sicherungsverzeichnisse (Einbinden-Ziel, spaeter "Verzeichnis
# aendern"). Absolut, nur [A-Za-z0-9._/@+-], keine Segmente . und .., kein //,
# kein Schlusszeichen /, nicht /, nicht die Installation; innerhalb der
# Installation nur <inst>/backups und darunter; nicht unter /proc /sys /dev /etc
# /usr /bin /sbin /lib /boot /run /var/lib/docker. Steht dreimal (Backend, hier,
# Installer-Zeichensatz); der Backend-Test vergleicht mit dieser Funktion.
# POSIX-sh, weil sie per `declare -f` in Hilfscontainer (busybox ash) mitgegeben wird.
# Gueltig: Exit 0 ohne Ausgabe. Sonst Exit 1 und der Grund auf stdout.
_sich_pfad_pruefen() {
    _sp="$1"
    _si="$2"
    case "${_sp}" in
        "") echo "Kein Verzeichnis angegeben."; return 1 ;;
        /*) ;;
        *) echo "Der Pfad muss absolut sein (mit / beginnen)."; return 1 ;;
    esac
    case "${_sp}" in
        *[!A-Za-z0-9._/@+-]*)
            echo "Der Pfad enthält Zeichen außerhalb von A–Z a–z 0–9 . _ / @ + -."; return 1 ;;
    esac
    case "${_sp}" in
        /) echo "Das Wurzelverzeichnis ist nicht erlaubt."; return 1 ;;
        *//*|*/) echo "Der Pfad enthält leere Segmente (// oder / am Ende)."; return 1 ;;
        */./*|*/.|*/../*|*/..) echo "Der Pfad darf kein . oder .. enthalten."; return 1 ;;
    esac
    for _sv in /proc /sys /dev /etc /usr /bin /sbin /lib /boot /run /var/lib/docker; do
        case "${_sp}" in
            "${_sv}"|"${_sv}"/*) echo "Unter ${_sv} darf keine Sicherung liegen."; return 1 ;;
        esac
    done
    if [ -n "${_si}" ]; then
        case "${_si}" in
            "${_sp}"/*) echo "Die Sicherung darf nicht das Verzeichnis sein, in dem die Installation liegt."; return 1 ;;
        esac
        case "${_sp}" in
            "${_si}") echo "Die Sicherung darf nicht im Installationsverzeichnis selbst liegen."; return 1 ;;
            "${_si}"/backups|"${_si}"/backups/*) ;;
            "${_si}"/*) echo "Innerhalb der Installation ist nur ${_si}/backups erlaubt."; return 1 ;;
        esac
    fi
    return 0
}

# ── Hilfscontainer ───────────────────────────────────────────────────────────
# Das Installationsverzeichnis ist im Updater nur lesend gemountet; jeder
# Schreibzugriff auf den Host geht ueber einen Wegwerf-Container, der es unter
# demselben absoluten Pfad rw bekommt. SICH_HELFER_EXTRA (Leerzeichen-getrennte,
# absolute, schon geprueft sichere Pfade) haengt weitere Mounts gleichen Pfads an;
# --mount statt -v, damit ein fehlender Pfad scheitert, statt dass Docker ihn
# als root 755 anlegt. stdin geht durch.
SICHERUNG_HELFER_IMAGE="${SICHERUNG_HELFER_IMAGE:-alpine}"
SICH_HELFER_EXTRA=""
_sich_helfer() {
    local inst="$1" skript="$2" m
    local -a extra=()
    shift 2
    for m in ${SICH_HELFER_EXTRA}; do
        extra+=(--mount "type=bind,src=${m},dst=${m}")
    done
    docker run --rm -i -v "${inst}:${inst}" "${extra[@]}" "${SICHERUNG_HELFER_IMAGE}" sh -c "${skript}" sh "$@"
}

# ── Einbinden: was geht hier? ────────────────────────────────────────────────
# Gibt es keinen Grund dagegen auf Ebene des Stacks (nicht des Ziels), bleibt die
# Ausgabe leer. Der Compose-Pfad ist fuer Tests ueberschreibbar.
SICHERUNG_COMPOSE_FILE="${SICHERUNG_COMPOSE_FILE:-/stack/docker-compose.yml}"
_einbinden_stack_grund() {
    if [ -z "${STACK_FILE_PATH:-}" ] || [ "${STACK_FILE_PATH}" = "/dev/null" ]; then
        echo "Der Ort der Installation ist nicht bekannt (STACK_FILE_PATH fehlt)."
    elif ! grep -q 'SICHERUNG_INSTALLATION' "${SICHERUNG_COMPOSE_FILE}" 2>/dev/null; then
        echo "Compose-Datei zu alt — erst das nächste Update einspielen."
    elif ! declare -F _spawn_restart_helper >/dev/null 2>&1; then
        echo "Nur mit dem Image-Updater möglich."
    fi
    return 0
}

_sich_bool() { if [ "$1" = 1 ]; then printf 'true'; else printf 'false'; fi; }
_sich_json_opt() { if [ -n "$1" ]; then _sich_json_str "$1"; else printf 'null'; fi; }

# Schreibt einbinden-ermittelt.json (siehe Plan, Task 6). Die Unit wird ueber das
# VERZEICHNIS /etc/systemd/system gelesen (nur diese Datei), nie als Datei-Mount.
sicherung_ermitteln() {
    local inst="" unit="" ziel="" quelle="" grund="" moeglich=0 veraltet=0 timer=0 ohne=0 befehl=""
    local out="${SICHERUNG_STATUS_DIR}/einbinden-ermittelt.json" tmp
    tmp="${out}.tmp.$$"
    if [ -n "${STACK_FILE_PATH:-}" ] && [ "${STACK_FILE_PATH}" != "/dev/null" ]; then
        inst="$(dirname "${STACK_FILE_PATH}")"
        unit="$(docker run --rm -v /etc/systemd/system:/sd:ro "${SICHERUNG_HELFER_IMAGE}" sh -c \
            'cat /sd/convoyplan-backup.service 2>/dev/null; if [ -e /sd/convoyplan-backup.timer ]; then echo "#TIMER-GEFUNDEN"; fi; true' 2>/dev/null)" || unit=""
        case "${unit}" in *"#TIMER-GEFUNDEN"*) timer=1 ;; esac
        unit="$(printf '%s\n' "${unit}" | grep -v '^#TIMER-GEFUNDEN$' || true)"
        if [ -n "${unit//[[:space:]]/}" ]; then
            printf '%s\n' "${unit}" | grep -q 'BACKUP_AUSLOESER=' || ohne=1
            ziel="$(printf '%s\n' "${unit}" | sed -n 's/^Environment="\{0,1\}BACKUP_DIR=\([^"]*\)"\{0,1\}[[:space:]]*$/\1/p' | tail -n 1)"
        fi
        if [ -n "${ziel}" ]; then
            quelle=unit
        elif [ -d "${inst}/backups" ]; then
            ziel="${inst}/backups"; quelle=verzeichnis
        else
            ziel="${inst}/backups"; quelle=vorschlag
        fi
        if [ ! -f "${inst}/scripts/backup.sh" ] || ! grep -q 'BACKUP_ZEITPLAN' "${inst}/scripts/backup.sh" 2>/dev/null \
            || ! grep -q 'offsite/ziele' "${inst}/scripts/offsite.sh" 2>/dev/null; then
            veraltet=1
        fi
        # Der Befehl wird kopiert und in einer Shell ausgefuehrt: nur bei sicherem Pfad nennen.
        case "${inst}" in
            /*) case "${inst}" in *[!A-Za-z0-9._/@+-]*) ;; *)
                befehl="curl -sSL https://convoyplan.de/install.sh | bash -s -- --update --yes --dir ${inst}" ;; esac ;;
        esac
    fi
    grund="$(_einbinden_stack_grund)"
    if [ -z "${grund}" ] && [ -n "${ziel}" ]; then
        grund="$(_sich_pfad_pruefen "${ziel}" "${inst}")" || true
    fi
    [ -n "${grund}" ] || moeglich=1
    printf '{"moeglich": %s, "grund": %s, "installation": %s, "ziel": %s, "ziel_quelle": %s, "skripte_veraltet": %s, "timer_gefunden": %s, "unit_ohne_ausloeser": %s, "befehl": %s}\n' \
        "$(_sich_bool "${moeglich}")" "$(_sich_json_opt "${grund}")" "$(_sich_json_opt "${inst}")" \
        "$(_sich_json_opt "${ziel}")" "$(_sich_json_opt "${quelle}")" "$(_sich_bool "${veraltet}")" \
        "$(_sich_bool "${timer}")" "$(_sich_bool "${ohne}")" "$(_sich_json_opt "${befehl}")" \
        > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
    mv -f "${tmp}" "${out}" 2>/dev/null || rm -f "${tmp}"
    return 0
}

# ── Auftraege des Backends ───────────────────────────────────────────────────
# /update_status/auftraege/<uuid>.json: eine Zeile JSON, Werte base64 (nur
# [A-Za-z0-9+/=]), 600, vom Backend; das Verzeichnis legt nur das Backend an. Der
# Updater loescht die Datei VOR der Ausfuehrung und schreibt <uuid>.ergebnis.json
# (fester Text, keine Werte). Details nur in auftraege.log, ohne Werte.
AUFTRAEGE_DIR="${SICHERUNG_STATUS_DIR}/auftraege"
# Arten, die der Updater kennt, und davon die, die den Stack anfassen und deshalb
# warten (Deploy, Backup, Upload, Regionswechsel). Eine Art braucht zusaetzlich
# eine Funktion _auftrag_<art>.
AUFTRAEGE_ARTEN="einbinden verzeichnis zeitplan"
AUFTRAEGE_STACK_ARTEN="einbinden verzeichnis"
_AUFTRAG_UUID=""
_AUFTRAG_ART=""

_auftrag_log() {
    printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "${SICHERUNG_STATUS_DIR}/auftraege.log" 2>/dev/null || true
}

# Ausgabe fremder Werkzeuge (rclone) fuers Protokoll: Zeilen, die nach
# Zugangsdaten aussehen, entfallen.
_log_filtern() {
    grep -viE 'pass|secret|token|key|password' || true
}

# Wert eines Schluessels aus der einzeiligen JSON-Datei, base64-dekodiert. Nur
# [A-Za-z0-9+/=] zaehlt; alles andere oder ein fehlender Schluessel ergibt leer.
_auftrag_wert() {
    local roh
    roh="$(sed -n 's|.*"'"$2"'"[[:space:]]*:[[:space:]]*"\([A-Za-z0-9+/=]*\)".*|\1|p' "$1" 2>/dev/null | head -n 1)"
    [ -n "${roh}" ] || return 0
    printf '%s' "${roh}" | base64 -d 2>/dev/null || true
    return 0
}

_auftrag_text() {
    case "$1" in
        ok) echo "Erledigt." ;;
        art) echo "Unbekannter Auftrag." ;;
        pfad) echo "Das Verzeichnis ist nicht erlaubt." ;;
        download) echo "Die Skripte konnten nicht vollständig geladen werden." ;;
        anlegen) echo "Das Verzeichnis konnte nicht angelegt werden." ;;
        env) echo "Die .env konnte nicht angepasst werden." ;;
        eingabe) echo "Uhrzeit oder Aufbewahrung sind ungültig." ;;
        nicht_moeglich) echo "Das ist mit dieser Installation nicht möglich." ;;
        ziel_belegt) echo "Im neuen Verzeichnis liegen schon Sicherungen." ;;
        mitnahme) echo "Die vorhandenen Sicherungen konnten nicht übernommen werden." ;;
        intern) echo "Interner Fehler beim Ausführen des Auftrags." ;;
        *) echo "Der Auftrag ist fehlgeschlagen." ;;
    esac
}

# <uuid> <art> <true|false> <code> [json-zusatz, z. B. "aktiv_ab": "..."]
_auftrag_ergebnis() {
    local datei="${AUFTRAEGE_DIR}/$1.ergebnis.json" tmp zusatz=""
    tmp="${datei}.tmp.$$"
    [ -z "${5:-}" ] || zusatz=", $5"
    printf '{"auftrag": %s, "art": %s, "ok": %s, "code": %s, "meldung": %s, "ende": "%s"%s}\n' \
        "$(_sich_json_str "$1")" "$(_sich_json_str "$2")" "$3" "$(_sich_json_str "$4")" \
        "$(_sich_json_str "$(_auftrag_text "$4")")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${zusatz}" \
        > "${tmp}" 2>/dev/null && chmod 644 "${tmp}" 2>/dev/null && mv -f "${tmp}" "${datei}" 2>/dev/null \
        || { rm -f "${tmp}"; _auftrag_log "Ergebnis für $2 konnte nicht geschrieben werden"; }
    return 0
}

# 0 = der Stack ist beschaeftigt, ein Auftrag dazu wartet.
_stack_beschaeftigt() {
    sicherung_haelt_deploy && return 0
    offsite_haelt_deploy && return 0
    if declare -F region_switch_blocked >/dev/null 2>&1 && region_switch_blocked; then return 0; fi
    [ -z "${TRIGGER_FILE:-}" ] || [ ! -f "${TRIGGER_FILE}" ] || return 0
    return 1
}

# Aelteste ausfuehrbare Auftragsdatei: eine je Runde.
auftraege_runde() {
    local name uuid art f tmp
    [ -d "${AUFTRAEGE_DIR}" ] || return 0
    # ls -tr: aelteste zuerst. Namen mit Zeilenumbruch gibt es nicht (Backend legt sie an).
    while IFS= read -r name; do
        case "${name}" in *.json) ;; *) continue ;; esac
        case "${name}" in *.ergebnis.json) continue ;; esac
        f="${AUFTRAEGE_DIR}/${name}"
        if ! printf '%s' "${name}" | grep -Eq '^[0-9a-f-]{36}\.json$' || [ -L "${f}" ] || [ ! -f "${f}" ]; then
            rm -f "${f}" 2>/dev/null || true
            _auftrag_log "Datei mit ungültigem Namen oder Typ verworfen"
            continue
        fi
        uuid="${name%.json}"
        art="$(_auftrag_wert "${f}" art)"
        case " ${AUFTRAEGE_ARTEN} " in
            *" ${art} "*) [ -n "${art}" ] && declare -F "_auftrag_${art}" >/dev/null 2>&1 || art="" ;;
            *) art="" ;;
        esac
        if [ -z "${art}" ]; then
            rm -f "${f}" 2>/dev/null || true
            _auftrag_ergebnis "${uuid}" "unbekannt" false art
            _auftrag_log "Auftrag ${uuid}: unbekannte Art"
            return 0
        fi
        case " ${AUFTRAEGE_STACK_ARTEN} " in
            *" ${art} "*) if _stack_beschaeftigt; then continue; fi ;;
        esac
        tmp="/tmp/auftrag.$$"
        if ! ( umask 077; cp "${f}" "${tmp}" ) 2>/dev/null; then
            _auftrag_log "Auftrag ${uuid}: nicht lesbar"
            rm -f "${f}" "${tmp}" 2>/dev/null || true
            _auftrag_ergebnis "${uuid}" "${art}" false intern
            return 0
        fi
        rm -f "${f}" 2>/dev/null || true
        _AUFTRAG_UUID="${uuid}"; _AUFTRAG_ART="${art}"
        _auftrag_log "Auftrag ${uuid} (${art}) beginnt"
        "_auftrag_${art}" "${tmp}" || true
        [ -f "${AUFTRAEGE_DIR}/${uuid}.ergebnis.json" ] || _auftrag_ergebnis "${uuid}" "${art}" false intern
        rm -f "${tmp}" 2>/dev/null || true
        return 0
    done < <(ls -1tr "${AUFTRAEGE_DIR}" 2>/dev/null)
    return 0
}

# ── Auftrag einbinden ────────────────────────────────────────────────────────
# stdin -> stdout. Argumente: KEY=VAL setzt (ersetzt jede Zeile KEY=…),
# KEY?=VAL nur, falls KEY fehlt. Alles andere bleibt Zeile fuer Zeile unveraendert;
# fehlende Schluessel kommen am Ende dazu.
_sich_env_ergaenzen() {
    awk '
    BEGIN {
        for (i = 1; i < ARGC; i++) {
            a = ARGV[i]; ARGV[i] = ""
            p = index(a, "=")
            k = substr(a, 1, p - 1); v = substr(a, p + 1)
            nf = 0
            if (substr(k, length(k)) == "?") { nf = 1; k = substr(k, 1, length(k) - 1) }
            n++; key[n] = k; val[n] = v; nurfehlt[n] = nf; da[n] = 0
        }
    }
    {
        for (j = 1; j <= n; j++) {
            if (index($0, key[j] "=") == 1) {
                da[j] = 1
                if (!nurfehlt[j]) { print key[j] "=" val[j]; next }
            }
        }
        print
    }
    END { for (j = 1; j <= n; j++) if (!da[j]) print key[j] "=" val[j] }
    ' "$@"
}

_einbinden_skripte="backup.sh offsite.sh offsite-einrichten.sh restore.sh"

# .env atomar ersetzen: Kopie mit gleichen Rechten (cp -p) im selben Verzeichnis,
# neuer Inhalt von stdin hinein, nicht leer, dann mv -f. Scheitert ein Schritt,
# verschwindet die Kopie und die .env bleibt unberuehrt (voller Datentraeger!).
_ENV_TAUSCHEN='set -e
cd "$1"
[ -f .env ] || exit 1
t=.env.einbinden.tmp
trap "rm -f $t" EXIT
cp -p .env "$t"
cat > "$t"
[ -s "$t" ]
mv -f "$t" .env'

# Pfad auf dem Host aufloesen (jedes Ziel, auch innerhalb der Installation: ein Link
# dort laege im Container sonst auf dem falschen Dateibaum): Wurzel nur lesend unter /host, jede vorhandene
# Komponente per readlink (absolute Ziele ersetzen den Pfad, relative haengen am
# Elternteil, .. geht einen Schritt zurueck), hoechstens 40 Spruenge; ab der ersten
# fehlenden Komponente wird unveraendert angehaengt (darunter kann es keinen Link
# geben). Nur Shell-Bordmittel des Containers, nichts vom Host. Ausgabe: der
# aufgeloeste Pfad; Exit 5 bei Schleife oder zu vielen Spruengen.
_sich_aufloesen() {
    docker run --rm -v /:/host:ro "${SICHERUNG_HELFER_IMAGE}" sh -c '
cur=""; rest="${1#/}"; hops=0
while [ -n "$rest" ]; do
    comp="${rest%%/*}"
    case "$rest" in */*) rest="${rest#*/}" ;; *) rest="" ;; esac
    case "$comp" in
        ""|.) continue ;;
        ..) cur="${cur%/*}"; continue ;;
    esac
    cand="$cur/$comp"
    if [ -L "/host$cand" ]; then
        hops=$((hops + 1)); [ "$hops" -le 40 ] || exit 5
        t="$(readlink "/host$cand")" || exit 5
        case "$t" in
            /*) cur=""; rest="${t#/}${rest:+/$rest}" ;;
            *) rest="$t${rest:+/$rest}" ;;
        esac
    elif [ -e "/host$cand" ]; then
        cur="$cand"
    else
        case "$rest" in *..*) exit 5 ;; esac
        cur="$cand${rest:+/$rest}"; rest=""
    fi
done
[ -n "$cur" ] || cur=/
printf "%s" "$cur"' sh "$1" </dev/null 2>/dev/null
}


# Naechster vorhandener Vorfahr eines (noch nicht angelegten) Ziels, so wie Docker
# ihn mounten kann (--mount scheitert bei fehlendem Pfad). Ausgabe: der Pfad, "/"
# wenn nur die Wurzel bleibt.
_sich_vorfahr() {
    local p
    p="$(dirname "$1")"
    while [ "${p}" != "/" ] && ! docker run --rm --mount "type=bind,src=${p},dst=${p}" "${SICHERUNG_HELFER_IMAGE}" true >/dev/null 2>&1; do
        p="$(dirname "${p}")"
    done
    printf '%s' "${p}"
}

_auftrag_einbinden() {
    local datei="$1" uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}"
    local inst ziel grund repo dl env_alt env_neu s rc p aufgeloest
    grund="$(_einbinden_stack_grund)"
    if [ -n "${grund}" ]; then
        _auftrag_log "einbinden nicht möglich: ${grund}"
        _auftrag_ergebnis "${uuid}" "${art}" false nicht_moeglich
        return 0
    fi
    inst="$(dirname "${STACK_FILE_PATH}")"
    ziel="$(_auftrag_wert "${datei}" ziel)"
    if [ -z "${ziel}" ]; then
        sicherung_ermitteln
        ziel="$(sed -n 's/.*"ziel": "\([^"]*\)", "ziel_quelle".*/\1/p' "${SICHERUNG_STATUS_DIR}/einbinden-ermittelt.json" 2>/dev/null | head -n 1)"
    fi
    if ! _sich_pfad_pruefen "${ziel}" "${inst}" >/dev/null; then
        _auftrag_log "einbinden: Ziel verletzt die Pfadregel"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0
    fi
    case "${inst}" in *[!A-Za-z0-9._/@+-]*)
        _auftrag_log "einbinden: Installationspfad enthält unerlaubte Zeichen"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0 ;;
    esac

    # 1. Skripte vom letzten Release laden — alle oder keines.
    _release_ref_kanal "Skripte nicht geladen" >/dev/null || {
        _auftrag_log "einbinden: Ref nicht ermittelbar"
        _auftrag_ergebnis "${uuid}" "${art}" false download; return 0; }
    repo="${GITHUB_REPO:-RettTechSolutions/ConvoyPlan}"
    dl="$(mktemp -d /tmp/einbinden.XXXXXX)" || { _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0; }
    for s in ${_einbinden_skripte}; do
        if ! curl -sf --max-time 30 "https://raw.githubusercontent.com/${repo}/${RELEASE_REF}/scripts/${s}" -o "${dl}/${s}" \
            || [ ! -s "${dl}/${s}" ] || [ "$(head -c 2 "${dl}/${s}")" != "#!" ]; then
            _auftrag_log "einbinden: ${s} nicht geladen (${RELEASE_REF})"
            rm -rf "${dl}"
            _auftrag_ergebnis "${uuid}" "${art}" false download
            return 0
        fi
    done

    # 2. Ziel anlegen (700). Zuerst wird der volle Pfad auf dem Host aufgeloest
    # (Symlinks Komponente fuer Komponente, nur lesend), dann gegen die Pfadregel
    # geprueft; erst danach wird irgendetwas schreibend gemountet. Docker loest
    # einen Symlink als Mount-Quelle selbst auf — realpath im Container saehe ihn
    # nicht, ein Link hoeher im Pfad (/srv/link -> /etc) wuerde sonst durchgehen.
    rc=0
    aufgeloest="$(_sich_aufloesen "${ziel}")" || rc=$?
    if [ "${rc}" != 0 ] && [ "${rc}" != 5 ]; then
        _auftrag_log "einbinden: Auflösung des Ziels fehlgeschlagen (Code ${rc})"
        rm -rf "${dl}"
        _auftrag_ergebnis "${uuid}" "${art}" false intern
        return 0
    fi
    if [ "${rc}" = 5 ] || ! _sich_pfad_pruefen "${aufgeloest}" "${inst}" >/dev/null; then
        _auftrag_log "einbinden: Ziel nach Auflösung unerlaubt oder Schleife"
        rm -rf "${dl}"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0
    fi
    ziel="${aufgeloest}"
    p=""
    case "${ziel}" in
        "${inst}"/*) ;;
        *)
            # Vorhandener Vorfahr, unter gleichem Pfad rw gemountet (--mount scheitert
            # bei fehlendem Pfad). Direkt unter / gibt es keinen: dort geht nur der
            # Wurzel-Mount, und nur fuer genau dieses eine mkdir des geprueften Pfads.
            p="$(_sich_vorfahr "${ziel}")"
            if [ "${p}" = "/" ] && [ "$(dirname "${ziel}")" != "/" ]; then
                _auftrag_log "einbinden: kein vorhandenes Elternverzeichnis für das Ziel"
                rm -rf "${dl}"
                _auftrag_ergebnis "${uuid}" "${art}" false pfad
                return 0
            fi
            ;;
    esac
    rc=0
    if [ "${p}" = "/" ]; then
        docker run --rm -v /:/host "${SICHERUNG_HELFER_IMAGE}" sh -c \
            'set -e; mkdir -p "/host$1"; chmod 700 "/host$1"' sh "${ziel}" </dev/null >/dev/null 2>&1 || rc=$?
    else
        SICH_HELFER_EXTRA="${p}" _sich_helfer "${inst}" "$(declare -f _sich_pfad_pruefen)
set -e
mkdir -p \"\$2\" || exit 4
rz=\"\$(realpath \"\$2\")\" || exit 4
_sich_pfad_pruefen \"\$rz\" \"\$1\" >/dev/null || exit 3
chmod 700 \"\$2\" || exit 4" "${inst}" "${ziel}" </dev/null >/dev/null 2>&1 || rc=$?
        SICH_HELFER_EXTRA=""
    fi
    if [ "${rc}" != 0 ]; then
        _auftrag_log "einbinden: Ziel nicht angelegt (Code ${rc})"
        rm -rf "${dl}"
        if [ "${rc}" = 3 ]; then _auftrag_ergebnis "${uuid}" "${art}" false pfad
        else _auftrag_ergebnis "${uuid}" "${art}" false anlegen; fi
        return 0
    fi

    # 3. Skripte auf den Host (755).
    if ! tar -c -C "${dl}" ${_einbinden_skripte} | _sich_helfer "${inst}" '
set -e
d="$1/scripts"; mkdir -p "$d"
t="$d/.einbinden.$$"; mkdir "$t"
tar -x -C "$t"
for f in backup.sh offsite.sh offsite-einrichten.sh restore.sh; do
    chmod 755 "$t/$f"; mv -f "$t/$f" "$d/$f"
done
rmdir "$t"' "${inst}" >/dev/null 2>&1; then
        _auftrag_log "einbinden: Skripte nicht geschrieben"
        rm -rf "${dl}"
        _auftrag_ergebnis "${uuid}" "${art}" false intern
        return 0
    fi
    rm -rf "${dl}"

    # 4. .env: lesen, ergaenzen, mit cat > in die bestehende Datei (Rechte bleiben).
    env_alt="$(mktemp /tmp/einbinden-env.XXXXXX)"; env_neu="$(mktemp /tmp/einbinden-env.XXXXXX)"
    if _sich_helfer "${inst}" '[ -f "$1/.env" ] && cat "$1/.env"' "${inst}" </dev/null > "${env_alt}" 2>/dev/null \
        && _sich_env_ergaenzen "SICHERUNG_INSTALLATION=${inst}" "SICHERUNG_ZIEL=${ziel}" "BACKUP_ZEITPLAN=updater" \
            "BACKUP_RETENTION_DAYS?=14" "BACKUP_UHRZEIT?=03:15" < "${env_alt}" > "${env_neu}" \
        && grep -q "^SICHERUNG_ZIEL=${ziel}\$" "${env_neu}" \
        && _sich_helfer "${inst}" "${_ENV_TAUSCHEN}" "${inst}" < "${env_neu}" >/dev/null 2>&1; then
        rm -f "${env_alt}" "${env_neu}"
    else
        rm -f "${env_alt}" "${env_neu}"
        _auftrag_log "einbinden: .env nicht angepasst"
        _auftrag_ergebnis "${uuid}" "${art}" false env
        return 0
    fi

    _auftrag_ergebnis "${uuid}" "${art}" true ok
    _auftrag_log "einbinden: fertig"
    export SICHERUNG_INSTALLATION="${inst}" SICHERUNG_ZIEL="${ziel}"
    sicherung_ermitteln
    _spawn_restart_helper || _auftrag_log "einbinden: Restart-Helper nicht gestartet"
    return 0
}


# ── Auftrag verzeichnis ──────────────────────────────────────────────────────
# Lokales Sicherungsverzeichnis wechseln, auf Wunsch samt vorhandener Sicherungen.
# Welche Namen mitgehen: die 20*-Ordner und die Statusdateien, nichts sonst — Sperren
# (.lock, .offsite.lock) und Unbekanntes bleiben im alten Verzeichnis. Der Helfer
# laeuft in einem Wegwerf-Container (busybox ash); gemountet sind nur Installation,
# altes Verzeichnis und je nach Schritt der vorhandene Vorfahr des neuen (nur zum
# Anlegen und Wieder-Entfernen der neuen Ebenen) bzw. das neue Verzeichnis selbst
# (Kopieren, Zurueck, Loeschen). Modi (Argument 4):
#   anlegen    neu anlegen (mkdir -p, 700), erneut gegen die Pfadregel pruefen; Ausgabe
#              "angelegt <oberste neue Ebene>", wenn Ebenen neu entstanden; bei Fehler
#              werden genau diese Ebenen wieder entfernt
#   kopieren   (Argument 5 = 1) Namen nach neu kopieren, sync; scheitert etwas, ist alles
#              Kopierte weg (Exit 7)
#   zurueck    Kopie wieder entfernen (nach Fehler an der .env); Exit 1, wenn etwas blieb
#   entfernen  die in "anlegen" entstandenen, leeren Ebenen entfernen (Argument 6 = oberste)
#   loeschen   sync, dann Originale entfernen, aber nur, was in neu angekommen ist; eine
#              Statusdatei, die sich seit dem Kopieren geaendert hat (cmp), bleibt
#              (Ausgabe "neuer", Exit 1)
# Exit: 3 Pfadregel, 4 Anlegen, 6 Ziel belegt, 7 Mitnahme. Argument 7 = host: neu liegt
# unter /host (Wurzel-Mount, nur fuer anlegen/entfernen bei einem Ziel direkt unter /).
_VERZEICHNIS_SKRIPT='inst="$1"; alt="$2"; neu="$3"; modus="$4"; mit="$5"
pre=""
[ "$7" != host ] || pre=/host
nn="$pre$neu"
top=""; [ -z "$6" ] || top="$pre$6"
liste="$(mktemp)" || exit 9
trap "rm -f $liste" EXIT
namen() {
    for p in "$1"/20*; do
        if [ -d "$p" ] && [ ! -L "$p" ]; then printf "%s\n" "${p##*/}"; fi
    done
    for p in "$1"/sicherungen.json "$1"/letzter-lauf.json "$1"/offsite.json "$1"/offsite-*.json; do
        if [ -f "$p" ] && [ ! -L "$p" ]; then printf "%s\n" "${p##*/}"; fi
    done
    return 0
}
entf() {
    t="$nn"
    while [ -n "$top" ]; do
        rmdir "$t" 2>/dev/null || return 0
        [ "$t" != "$top" ] || return 0
        t="$(dirname "$t")"
    done
    return 0
}
weg() { while IFS= read -r m; do rm -rf "${nn:?}/$m"; done < "$liste"; }
case "$modus" in
anlegen)
    [ -d "$alt" ] || exit 4
    t="$nn"
    while [ ! -e "$t" ] && [ ! -L "$t" ]; do top="$t"; t="$(dirname "$t")"; done
    mkdir -p "$nn" || { entf; exit 4; }
    rz="$(realpath "$nn")" || { entf; exit 4; }
    [ "$rz" = "$nn" ] || { entf; exit 3; }
    _sich_pfad_pruefen "${rz#"$pre"}" "$inst" >/dev/null || { entf; exit 3; }
    for p in "$nn"/20* "$nn"/sicherungen.json "$nn"/letzter-lauf.json "$nn"/offsite.json "$nn"/offsite-*.json; do
        [ ! -e "$p" ] || exit 6
    done
    chmod 700 "$nn" || { entf; exit 4; }
    [ -z "$top" ] || echo "angelegt ${top#"$pre"}"
    ;;
kopieren)
    [ "$mit" = 1 ] || exit 0
    namen "$alt" > "$liste"
    while IFS= read -r n; do
        cp -a "$alt/$n" "$nn/" || { weg; exit 7; }
    done < "$liste"
    sync || { weg; exit 7; }
    ;;
zurueck)
    f=0
    if [ "$mit" = 1 ]; then
        namen "$alt" > "$liste"
        while IFS= read -r n; do rm -rf "${nn:?}/$n" || f=1; done < "$liste"
    fi
    exit "$f"
    ;;
entfernen)
    entf
    ;;
loeschen)
    sync || exit 8
    f=0
    namen "$alt" > "$liste"
    while IFS= read -r n; do
        [ -e "$nn/$n" ] || continue
        if [ -d "$alt/$n" ]; then
            rm -rf "${alt:?}/$n" || f=1
        elif cmp -s "$alt/$n" "$nn/$n"; then
            rm -f "${alt:?}/$n" || f=1
        else
            echo neuer; f=1
        fi
    done < "$liste"
    exit "$f"
    ;;
*) exit 9 ;;
esac
exit 0'

# <inst> <alt> <neu> <vorfahr> <modus> <mitnehmen> <oberste-neue-ebene>; Ausgabe des Helfers auf stdout.
# Root rw nur zum Anlegen/Entfernen (mkdir, chmod, rmdir); Kopieren, Zurueck und
# Loeschen mounten das neue Verzeichnis selbst.
_verzeichnis_lauf() {
    local inst="$1" alt="$2" neu="$3" p="$4" skript x="" rc
    skript="$(declare -f _sich_pfad_pruefen)
${_VERZEICHNIS_SKRIPT}"
    case "$5" in
        anlegen|entfernen)
            if [ "${p}" = "/" ]; then
                docker run --rm -i -v "${inst}:${inst}" --mount "type=bind,src=${alt},dst=${alt}" -v /:/host \
                    "${SICHERUNG_HELFER_IMAGE}" sh -c "${skript}" sh "${inst}" "${alt}" "${neu}" "$5" "$6" "$7" host </dev/null 2>/dev/null
                return $?
            fi
            case "${p}" in ""|"${inst}"|"${alt}") ;; *) x="${p}" ;; esac
            ;;
        *)
            case "${neu}" in "${inst}"/*|"${alt}") ;; *) x="${neu}" ;; esac
            ;;
    esac
    [ "${alt}" = "${inst}" ] || x="${alt} ${x}"
    SICH_HELFER_EXTRA="${x}" _sich_helfer "${inst}" "${skript}" "${inst}" "${alt}" "${neu}" "$5" "$6" "$7" "" </dev/null 2>/dev/null
    rc=$?
    SICH_HELFER_EXTRA=""
    return ${rc}
}

_auftrag_verzeichnis() {
    local datei="$1" uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}"
    local inst alt ziel mit grund rc aufgeloest alt_real p out a angelegt="" env_alt env_neu
    grund="$(_einbinden_stack_grund)"
    [ -n "${grund}" ] || grund="$(_sich_grund)"
    if [ -n "${grund}" ]; then
        _auftrag_log "verzeichnis nicht möglich: ${grund}"
        _auftrag_ergebnis "${uuid}" "${art}" false nicht_moeglich
        return 0
    fi
    inst="$(dirname "${STACK_FILE_PATH}")"
    alt="${BACKUP_DIR}"
    ziel="$(_auftrag_wert "${datei}" ziel)"
    mit="$(_auftrag_wert "${datei}" mitnehmen)"
    case "${mit}" in 1|0) ;; *) _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0 ;; esac
    case "${inst}${alt}" in *[!A-Za-z0-9._/@+-]*)
        _auftrag_log "verzeichnis: Installations- oder Sicherungspfad enthält unerlaubte Zeichen"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0 ;;
    esac
    if ! _sich_pfad_pruefen "${ziel}" "${inst}" >/dev/null; then
        _auftrag_log "verzeichnis: Ziel verletzt die Pfadregel"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0
    fi

    # Beide Pfade auf dem Host aufloesen (nur lesend), dann pruefen; erst danach wird
    # etwas schreibend gemountet.
    rc=0
    aufgeloest="$(_sich_aufloesen "${ziel}")" || rc=$?
    if [ "${rc}" != 0 ] && [ "${rc}" != 5 ]; then
        _auftrag_log "verzeichnis: Auflösung des Ziels fehlgeschlagen (Code ${rc})"
        _auftrag_ergebnis "${uuid}" "${art}" false intern
        return 0
    fi
    if [ "${rc}" = 5 ] || ! _sich_pfad_pruefen "${aufgeloest}" "${inst}" >/dev/null; then
        _auftrag_log "verzeichnis: Ziel nach Auflösung unerlaubt oder Schleife"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0
    fi
    ziel="${aufgeloest}"
    alt_real="$(_sich_aufloesen "${alt}")" || rc=$?
    if [ "${rc}" != 0 ] && [ "${rc}" != 5 ]; then
        _auftrag_log "verzeichnis: Auflösung des alten Verzeichnisses fehlgeschlagen (Code ${rc})"
        _auftrag_ergebnis "${uuid}" "${art}" false intern
        return 0
    fi
    if [ "${rc}" = 5 ]; then
        _auftrag_log "verzeichnis: altes Verzeichnis nicht auflösbar (Schleife oder zu viele Links)"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0
    fi
    for a in "${alt}" "${alt_real}"; do
        case "${ziel}" in "${a}"|"${a}"/*) rc=1 ;; esac
        case "${a}" in "${ziel}"/*) rc=1 ;; esac
    done
    if [ "${rc}" != 0 ]; then
        _auftrag_log "verzeichnis: neues und altes Verzeichnis gleich oder ineinander"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0
    fi
    p=""
    case "${ziel}" in
        "${inst}"/*) ;;
        *)
            p="$(_sich_vorfahr "${ziel}")"
            if [ "${p}" = "/" ] && [ "$(dirname "${ziel}")" != "/" ]; then
                _auftrag_log "verzeichnis: kein vorhandenes Elternverzeichnis für das Ziel"
                _auftrag_ergebnis "${uuid}" "${art}" false pfad
                return 0
            fi
            ;;
    esac

    # Anlegen (Vorfahr rw, bei einem Ziel direkt unter / die Wurzel — nur dafuer).
    rc=0
    out="$(_verzeichnis_lauf "${inst}" "${alt}" "${ziel}" "${p}" anlegen "${mit}" "")" || rc=$?
    case "${out}" in "angelegt "*) angelegt="${out#angelegt }" ;; esac
    if [ "${rc}" != 0 ]; then
        _auftrag_log "verzeichnis: Anlegen gescheitert (Code ${rc})"
        case "${rc}" in 3) rc=pfad ;; 4) rc=anlegen ;; 6) rc=ziel_belegt ;; *) rc=intern ;; esac
        _auftrag_ergebnis "${uuid}" "${art}" false "${rc}"
        return 0
    fi
    # Kopieren: das neue Verzeichnis selbst gemountet, nicht sein Vorfahr.
    if [ "${mit}" = 1 ]; then
        rc=0
        _verzeichnis_lauf "${inst}" "${alt}" "${ziel}" "${p}" kopieren 1 "" >/dev/null || rc=$?
        if [ "${rc}" != 0 ]; then
            _auftrag_log "verzeichnis: Mitnahme gescheitert (Code ${rc})"
            [ -z "${angelegt}" ] || _verzeichnis_lauf "${inst}" "${alt}" "${ziel}" "${p}" entfernen 0 "${angelegt}" >/dev/null || true
            if [ "${rc}" = 7 ]; then rc=mitnahme; else rc=intern; fi
            _auftrag_ergebnis "${uuid}" "${art}" false "${rc}"
            return 0
        fi
    fi

    # .env: nur SICHERUNG_ZIEL, atomar. Scheitert es, geht die Kopie wieder weg.
    env_alt="$(mktemp /tmp/verzeichnis-env.XXXXXX)"; env_neu="$(mktemp /tmp/verzeichnis-env.XXXXXX)"
    if _sich_helfer "${inst}" '[ -f "$1/.env" ] && cat "$1/.env"' "${inst}" </dev/null > "${env_alt}" 2>/dev/null \
        && _sich_env_ergaenzen "SICHERUNG_ZIEL=${ziel}" < "${env_alt}" > "${env_neu}" \
        && grep -q "^SICHERUNG_ZIEL=${ziel}\$" "${env_neu}" \
        && _sich_helfer "${inst}" "${_ENV_TAUSCHEN}" "${inst}" < "${env_neu}" >/dev/null 2>&1; then
        rm -f "${env_alt}" "${env_neu}"
    else
        rm -f "${env_alt}" "${env_neu}"
        _auftrag_log "verzeichnis: .env nicht angepasst"
        _verzeichnis_lauf "${inst}" "${alt}" "${ziel}" "${p}" zurueck "${mit}" "" >/dev/null \
            || _auftrag_log "verzeichnis: Kopie nach .env-Fehler nicht entfernt"
        [ -z "${angelegt}" ] || _verzeichnis_lauf "${inst}" "${alt}" "${ziel}" "${p}" entfernen 0 "${angelegt}" >/dev/null || true
        _auftrag_ergebnis "${uuid}" "${art}" false env
        return 0
    fi

    # Originale nur nach Namen und nur, was angekommen ist; ein Rest ist kein Fehler.
    if [ "${mit}" = 1 ]; then
        rc=0
        out="$(_verzeichnis_lauf "${inst}" "${alt}" "${ziel}" "${p}" loeschen 1 "")" || rc=$?
        if [ "${rc}" != 0 ]; then
            case "${out}" in
                *neuer*) _auftrag_log "verzeichnis: Statusdatei im alten Verzeichnis ist inzwischen neuer — nicht entfernt" ;;
            esac
            _auftrag_log "verzeichnis: Originale nicht vollständig entfernt"
        fi
    fi
    _auftrag_ergebnis "${uuid}" "${art}" true ok
    _auftrag_log "verzeichnis: fertig"
    export SICHERUNG_ZIEL="${ziel}"
    sicherung_ermitteln
    _spawn_restart_helper || _auftrag_log "verzeichnis: Restart-Helper nicht gestartet"
    return 0
}


# ── Auftrag zeitplan ─────────────────────────────────────────────────────────
# Uhrzeit und Aufbewahrung in die .env (atomar, wie einbinden). Fasst den Stack
# nicht an und wartet deshalb nicht auf Deploy, Backup oder Upload: ein laufendes
# backup.sh hat seine Aufbewahrung beim Start gelesen, und die .env wird als Ganzes
# getauscht. Kein Neustart: der Zeitplan wird je Runde aus der .env gelesen.
_auftrag_zeitplan() {
    local datei="$1" uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}"
    local inst uhr tage args=() env_alt env_neu
    if [ -z "${STACK_FILE_PATH:-}" ] || [ "${STACK_FILE_PATH}" = "/dev/null" ]; then
        _auftrag_ergebnis "${uuid}" "${art}" false nicht_moeglich
        return 0
    fi
    inst="$(dirname "${STACK_FILE_PATH}")"
    uhr="$(_auftrag_wert "${datei}" uhrzeit)"
    tage="$(_auftrag_wert "${datei}" aufbewahrung_tage)"
    if [ -n "${uhr}" ]; then
        _sich_uhrzeit_gueltig "${uhr}" || { _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0; }
        args+=("BACKUP_UHRZEIT=${uhr}")
    fi
    if [ -n "${tage}" ]; then
        if ! printf '%s' "${tage}" | grep -Eq '^[1-9][0-9]{0,2}$' || [ "${tage}" -gt 365 ]; then
            _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0
        fi
        args+=("BACKUP_RETENTION_DAYS=${tage}")
    fi
    if [ "${#args[@]}" = 0 ]; then
        _auftrag_ergebnis "${uuid}" "${art}" false eingabe
        return 0
    fi
    case "${inst}" in *[!A-Za-z0-9._/@+-]*)
        _auftrag_log "zeitplan: Installationspfad enthält unerlaubte Zeichen"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad
        return 0 ;;
    esac
    env_alt="$(mktemp /tmp/zeitplan-env.XXXXXX)"; env_neu="$(mktemp /tmp/zeitplan-env.XXXXXX)"
    if _sich_helfer "${inst}" '[ -f "$1/.env" ] && cat "$1/.env"' "${inst}" </dev/null > "${env_alt}" 2>/dev/null \
        && _sich_env_ergaenzen "${args[@]}" < "${env_alt}" > "${env_neu}" \
        && [ -s "${env_neu}" ] \
        && _sich_helfer "${inst}" "${_ENV_TAUSCHEN}" "${inst}" < "${env_neu}" >/dev/null 2>&1; then
        rm -f "${env_alt}" "${env_neu}"
    else
        rm -f "${env_alt}" "${env_neu}"
        _auftrag_log "zeitplan: .env nicht angepasst"
        _auftrag_ergebnis "${uuid}" "${art}" false env
        return 0
    fi
    _auftrag_ergebnis "${uuid}" "${art}" true ok
    _auftrag_log "zeitplan: fertig"
    return 0
}
