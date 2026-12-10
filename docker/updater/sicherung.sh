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

# Leer = Upload einrichtbar/eingerichtet; sonst der Grund. Eingerichtet ist, sobald
# ein Ziel (ziele/<id>/ziel.env) oder die alte Ablage (offsite.env) liegt — die
# Zugangsdaten liest der Updater nie.
_offsite_grund() {
    local g
    g="$(_sich_grund)"
    if [ -n "${g}" ]; then
        echo "${g}"
    elif [ ! -f "${CONVOYPLAN_DIR}/scripts/offsite.sh" ]; then
        echo "scripts/offsite.sh fehlt — Installer erneut ausführen"
    elif [ -z "$(_offsite_ziele_auflisten)" ]; then
        echo "nicht eingerichtet"
    fi
    return 0
}

# Der Block "offsite" der Spiegeldatei.
# Neben dem Stand des letzten Laufs (status = offsite.json roh): Modus und Aufbewahrung
# aus der alten Ablage offsite.env, verwaist (siehe _offsite_verwaist), hold_max_s
# (OFFSITE_HOLD_MAX, damit das Backend mit derselben Frist rechnet), die Ziele aus
# ihren ziel.env (_offsite_ziele_json), die Aktivierungen (_offsite_aktiviert_json) und
# die Typen der Art rclone_typ, die das Skript auf dem Host kennt (_offsite_typen_json).
_offsite_json() {
    local grund status laeuft modus tage verwaist=false hold
    hold="$(_sich_zahl "${OFFSITE_HOLD_MAX}")"
    grund="$(_offsite_grund)"
    if [ -n "${grund}" ]; then
        printf '{"eingerichtet": false, "grund": %s, "status": null, "laeuft": null, "hold_max_s": %s, "ziele": %s, "aktiviert": %s, "typen": %s}' \
            "$(_sich_json_str "${grund}")" "${hold}" "$(_offsite_ziele_json)" "$(_offsite_aktiviert_json)" "$(_offsite_typen_json)"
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
    printf '{"eingerichtet": true, "grund": null, "status": %s, "laeuft": %s, "verwaist": %s, "modus": %s, "aufbewahrung_tage": %s, "hold_max_s": %s, "ziele": %s, "aktiviert": %s, "typen": %s}' \
        "${status}" "${laeuft}" "${verwaist}" "${modus}" "${tage}" "${hold}" "$(_offsite_ziele_json)" "$(_offsite_aktiviert_json)" "$(_offsite_typen_json)"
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
    _sich_skript_kennt_zeitplan
}

# backup.sh des Hosts kennt BACKUP_ZEITPLAN (nur dann kann der Updater den Zeitplan fuehren).
_sich_skript_kennt_zeitplan() {
    grep -q 'BACKUP_ZEITPLAN' "${1:-${CONVOYPLAN_DIR:-}}/scripts/backup.sh" 2>/dev/null
}

# art nach Wirkung, nicht nach Wunsch: "updater" nur, wenn _sich_zeitplan_updater gilt.
# Steht BACKUP_ZEITPLAN=updater in der .env, ist backup.sh aber zu alt, sichert weiter der
# Timer mit dem BACKUP_DIR der Unit — "updater" liesse dann einen Verzeichniswechsel zu,
# nach dem in zwei Verzeichnisse gesichert wuerde. uebernehmbar: das Portal kann den
# Zeitplan an den Updater geben (Auftrag zeitplan), weil backup.sh neu genug ist.
_zeitplan_json() {
    local art=timer tage tag=null uebernehmbar=false
    if [ -n "${CONVOYPLAN_DIR:-}" ] && _sich_zeitplan_updater; then art=updater; fi
    if [ -n "${CONVOYPLAN_DIR:-}" ] && _sich_skript_kennt_zeitplan; then uebernehmbar=true; fi
    tage="$(_sich_env_lesen BACKUP_RETENTION_DAYS)"
    case "${tage}" in ""|*[!0-9]*) tage=null ;; esac
    if [ -f "${SICHERUNG_STATUS_DIR}/backup-zeitplan.tag" ]; then
        tag="$(head -n 1 "${SICHERUNG_STATUS_DIR}/backup-zeitplan.tag" 2>/dev/null | tr -d '\r')"
        case "${tag}" in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) tag="\"${tag}\"" ;; *) tag=null ;; esac
    fi
    printf '{"art": "%s", "uebernehmbar": %s, "uhrzeit": "%s", "aufbewahrung_tage": %s, "letzter_start_tag": %s, "tz": %s}' \
        "${art}" "${uebernehmbar}" "$(_sich_uhrzeit)" "${tage}" "${tag}" "$(_sich_json_str "$(_sich_tz)")"
}

# ── Start einer Sicherung ────────────────────────────────────────────────────
# backup.sh legt .laeuft erst nach Konfiguration und Sperre an. Startete der Updater es
# nur mit `&`, saehen ein Deploy (update-images.sh) und ein einbinden/verzeichnis-Auftrag
# derselben Runde noch kein .laeuft — und tauschten den DB-Container mitten im pg_dump.
# Deshalb entsteht VOR dem `&` eine Startmarke backup-startet.* in SICHERUNG_STATUS_DIR;
# die Huelle um backup.sh entfernt sie, sobald es endet — auch bei Exit 75 (eine andere
# Sicherung haelt die Sperre, deren .laeuft zaehlt) oder einem fruehen Fehler. Nicht
# .laeuft selbst: das gehoert backup.sh, und eins vom Updater bliebe bei Exit 75 liegen
# und hielte jeden Deploy bis BACKUP_HOLD_MAX fest.
# Die Marke zaehlt nur SICHERUNG_START_FRIST lang (Vorgabe 120 s): bis dahin hat backup.sh
# .laeuft geschrieben, und das traegt den Rest. Eine aeltere ist verwaist (der Updater
# starb samt Huelle) und wird entfernt.
SICHERUNG_START_FRIST="${SICHERUNG_START_FRIST:-120}"
_backup_starten() {   # _backup_starten <ausloeser>
    local marke
    marke="$(mktemp "${SICHERUNG_STATUS_DIR}/backup-startet.XXXXXX" 2>/dev/null)" || marke=""
    [ -n "${marke}" ] || log "Startmarke der Sicherung nicht angelegt — Deploy sieht den Start erst an .laeuft"
    (
        trap '[ -z "${marke}" ] || rm -f "${marke}"' EXIT
        BACKUP_AUSLOESER="$1" BACKUP_DIR="${BACKUP_DIR}" \
            bash "${CONVOYPLAN_DIR}/scripts/backup.sh" > "${SICHERUNG_STATUS_DIR}/backup.log" 2>&1
    ) &
    return 0
}

# 0 = eine vom Updater gestartete Sicherung ist unterwegs (Startmarke juenger als die Frist).
_backup_startet() {
    local m mtime jetzt
    jetzt="$(date +%s)"
    for m in "${SICHERUNG_STATUS_DIR}"/backup-startet.*; do
        [ -f "${m}" ] || continue
        mtime="$(stat -c %Y "${m}" 2>/dev/null || echo 0)"
        [ $((jetzt - mtime)) -lt "${SICHERUNG_START_FRIST}" ] && return 0
        rm -f "${m}" 2>/dev/null || true
    done
    return 1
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
    _backup_startet && return 0
    f="${BACKUP_DIR}/.laeuft"
    if [ -f "${f}" ]; then
        mtime="$(stat -c %Y "${f}" 2>/dev/null || echo 0)"
        [ $(( $(date +%s) - mtime )) -lt "${SICHERUNG_HOLD_MAX}" ] && return 0
    fi
    printf '%s\n' "${heute}" > "${merker}" 2>/dev/null || return 0
    log "Tägliche Sicherung (${heute}, ab $(_sich_uhrzeit)) — starte ${CONVOYPLAN_DIR}/scripts/backup.sh"
    _backup_starten zeitplan
    return 0
}

# Auftragsarten, die dieser Updater ausfuehrt, als JSON-Liste. Das Backend legt einen
# Auftrag (und schickt die Pflichtmail dazu) nur ab, wenn seine Art hier steht — ein
# aelterer Updater ohne das Feld fuehrte ihn nie aus.
_auftraege_json() {
    local a out=""
    for a in ${AUFTRAEGE_ARTEN}; do
        declare -F "_auftrag_${a}" >/dev/null 2>&1 || continue
        out="${out:+${out}, }\"${a}\""
    done
    printf '[%s]' "${out}"
}

sicherung_spiegeln() {
    local grund ziel tmp index letzter laeuft offsite einbinden bziel zeitplan auftraege
    grund="$(_sich_grund)"
    offsite="$(_offsite_json)"
    einbinden="$(_sich_roh "${SICHERUNG_STATUS_DIR}/einbinden-ermittelt.json")"
    case "${einbinden}" in null|"{"*"}") ;; *) einbinden=null ;; esac
    zeitplan="$(_zeitplan_json)"
    auftraege="$(_auftraege_json)"
    bziel=null
    [ -z "${BACKUP_DIR:-}" ] || bziel="$(_sich_json_str "${BACKUP_DIR}")"
    ziel="${SICHERUNG_STATUS_DIR}/sicherung.json"
    tmp="${ziel}.tmp.$$"
    if [ -n "${grund}" ]; then
        printf '{"eingebunden": false, "grund": %s, "index": null, "letzter_lauf": null, "laeuft": null, "hold_max_s": %s, "offsite": %s, "einbinden": %s, "zeitplan": %s, "auftraege": %s, "ziel": %s, "gespiegelt_at": "%s"}\n' \
            "$(_sich_json_str "${grund}")" "$(_sich_zahl "${SICHERUNG_HOLD_MAX}")" "${offsite}" "${einbinden}" "${zeitplan}" "${auftraege}" "${bziel}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
    else
        index="$(_sich_roh "${BACKUP_DIR}/sicherungen.json")"
        letzter="$(_sich_roh "${BACKUP_DIR}/letzter-lauf.json")"
        laeuft="$(_sich_roh "${BACKUP_DIR}/.laeuft")"
        printf '{"eingebunden": true, "grund": null, "index": %s, "letzter_lauf": %s, "laeuft": %s, "hold_max_s": %s, "offsite": %s, "einbinden": %s, "zeitplan": %s, "auftraege": %s, "ziel": %s, "gespiegelt_at": "%s"}\n' \
            "${index}" "${letzter}" "${laeuft}" "$(_sich_zahl "${SICHERUNG_HOLD_MAX}")" "${offsite}" "${einbinden}" "${zeitplan}" "${auftraege}" "${bziel}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "${tmp}" 2>/dev/null || { rm -f "${tmp}"; return 0; }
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
    _backup_starten portal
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
    _ziel_reste_entfernen
    sicherung_trigger_pruefen
    sicherung_zeitplan_pruefen
    # Erst die Auftraege (ein Abbrechen soll vor der Aktivierung derselben Runde
    # greifen), dann die Aktivierung, dann der Spiegel mit dem neuen Stand.
    auftraege_runde
    offsite_aktivieren
    sicherung_spiegeln
}

# Alter der Datei ueber die Aenderungszeit (backup.sh schreibt .laeuft einmal
# beim Start; ein verwaistes nach Absturz wird so nach BACKUP_HOLD_MAX ignoriert).
# Gemeldet wird einmal je Lauf (Aenderungszeit von .laeuft): ein wartender Trigger
# fragt alle TRIGGER_POLL Sekunden und schriebe sonst stundenlang dieselbe Zeile.
_SICHERUNG_GEMELDET=""
sicherung_haelt_deploy() {
    local f mtime jetzt
    # Gerade gestartet, .laeuft vielleicht noch nicht da (siehe _backup_starten).
    if _backup_startet; then
        if [ "${_SICHERUNG_GEMELDET}" != start ]; then
            log "Backup startet — Update zurückgestellt bis zu seinem Ende"
            _SICHERUNG_GEMELDET=start
        fi
        return 0
    fi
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
# /usr /bin /sbin /lib /lib64 /boot /run /tmp /var/tmp /var/run /var/lib/docker, nicht
# /var selbst (/tmp und /var/tmp ueberleben oft keinen Neustart). Steht dreimal
# (Backend, hier, Installer); der Backend-Test vergleicht mit dieser Funktion.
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
    for _sv in /proc /sys /dev /etc /usr /bin /sbin /lib /lib64 /boot /run /tmp /var/tmp /var/run /var/lib/docker; do
        case "${_sp}" in
            "${_sv}"|"${_sv}"/*) echo "Unter ${_sv} darf keine Sicherung liegen."; return 1 ;;
        esac
    done
    case "${_sp}" in
        /var) echo "Nicht /var selbst — ein eigenes Unterverzeichnis wählen (etwa /var/backups/convoyplan)."; return 1 ;;
    esac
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
# Die Ziel-Auftraege (ziel_*) fassen den Stack nicht an und warten nicht: ein
# Abbrechen darf nie hinter einem Upload liegen bleiben (die 24 h liefen weiter),
# und ein wartender Auftrag verfiele nach 600 s beim Backend. Was waehrend eines
# Uploads nicht geschehen darf — rclone.conf tauschen —, tut nur offsite_aktivieren,
# und das wartet selbst (_offsite_laeuft).
AUFTRAEGE_ARTEN="einbinden skripte verzeichnis zeitplan ziel_anlegen ziel_aendern ziel_pausieren ziel_fortsetzen ziel_entfernen ziel_abbrechen"
AUFTRAEGE_STACK_ARTEN="einbinden skripte verzeichnis"
# Verfallsfrist wie VERFALL_S im Backend (services/sicherung_auftrag.py): Was laenger
# liegt, zeigt das Portal schon als "verfallen" — ausgefuehrt wird es dann auch nicht mehr
# (sonst liefe etwa die Aktivierung nach einem verfallenen Abbrechen doch). Ergebnis-Code
# "verfallen"; das Backend liest ihn als Status "verfallen".
AUFTRAG_VERFALL_S=600
_AUFTRAG_UUID=""
_AUFTRAG_ART=""
# Eingang des Auftrags (Aenderungszeit der Datei, Sekunden), fuer ziel_abbrechen.
_AUFTRAG_EINGANG=""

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

# <code> [art] — die Ziel-Auftraege (ziel_*) haben eigene Texte; dieselben Codes
# kommen dort aus scripts/offsite-einrichten.sh.
_auftrag_text() {
    [ "$1" != verfallen ] || { echo "Der Auftrag lag zu lange und wurde verworfen."; return 0; }
    case "${2:-}" in ziel_*) _auftrag_ziel_text "$1"; return 0 ;; esac
    case "$1" in
        ok) echo "Erledigt." ;;
        art) echo "Unbekannter Auftrag." ;;
        pfad) echo "Das Verzeichnis ist nicht erlaubt." ;;
        download) echo "Die Skripte konnten nicht vollständig geladen werden." ;;
        schreiben) echo "Die Skripte konnten nicht ins Installationsverzeichnis geschrieben werden." ;;
        anlegen) echo "Das Verzeichnis konnte nicht angelegt werden." ;;
        env) echo "Die .env konnte nicht angepasst werden." ;;
        eingabe) echo "Uhrzeit oder Aufbewahrung sind ungültig." ;;
        nicht_moeglich) echo "Das ist mit dieser Installation nicht möglich." ;;
        ziel_belegt) echo "Im neuen Verzeichnis liegen schon Sicherungen." ;;
        zeitplan) echo "Der Zeitplan liegt noch beim systemd-Timer des Hosts — erst den Zeitplan im Portal übernehmen, dann das Verzeichnis ändern." ;;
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
        "$(_sich_json_str "$(_auftrag_text "$4" "$2")")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${zusatz}" \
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
    local name uuid art f tmp mtime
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
        mtime="$(stat -c %Y "${f}" 2>/dev/null || echo 0)"
        if [ $(( $(date +%s) - mtime )) -gt "${AUFTRAG_VERFALL_S}" ]; then
            rm -f "${f}" 2>/dev/null || true
            _auftrag_ergebnis "${uuid}" "${art}" false verfallen
            _auftrag_log "Auftrag ${uuid} (${art}) älter als ${AUFTRAG_VERFALL_S} s — verworfen"
            continue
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
        _AUFTRAG_EINGANG="$(stat -c %Y "${f}" 2>/dev/null || true)"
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

# Laedt die Skripte aus _einbinden_skripte vom Release-Ref des Kanals nach DIR —
# alle oder keines: 0 und alle in DIR, sonst != 0 und DIR leer geraeumt. Jede Datei
# muss nicht leer sein und mit #! beginnen. Gemeinsam fuer einbinden und skripte;
# die Protokollzeilen tragen die Art des laufenden Auftrags.
_skripte_laden() {
    local dir="$1" repo s
    _release_ref_kanal "Skripte nicht geladen" >/dev/null || {
        _auftrag_log "${_AUFTRAG_ART}: Ref nicht ermittelbar"
        return 1; }
    repo="${GITHUB_REPO:-RettTechSolutions/ConvoyPlan}"
    for s in ${_einbinden_skripte}; do
        if ! curl -sf --max-time 30 "https://raw.githubusercontent.com/${repo}/${RELEASE_REF}/scripts/${s}" -o "${dir}/${s}" \
            || [ ! -s "${dir}/${s}" ] || [ "$(head -c 2 "${dir}/${s}")" != "#!" ]; then
            _auftrag_log "${_AUFTRAG_ART}: ${s} nicht geladen (${RELEASE_REF})"
            for s in ${_einbinden_skripte}; do rm -f "${dir:?}/${s}"; done
            return 1
        fi
    done
    return 0
}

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
    local inst ziel grund dl env_alt env_neu rc p aufgeloest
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
    dl="$(mktemp -d /tmp/einbinden.XXXXXX)" || { _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0; }
    if ! _skripte_laden "${dl}"; then
        rm -rf "${dl}"
        _auftrag_ergebnis "${uuid}" "${art}" false download
        return 0
    fi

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

# ── Auftrag skripte ──────────────────────────────────────────────────────────
# Die vier Host-Skripte vom Release-Ref neu laden (neue Ziel-Arten brauchen ein
# neues offsite-einrichten.sh). Alle oder keines: erst nach vollstaendigem Download
# wird geschrieben, und im Hilfscontainer liegen alle als .<name>.neu bereit (mit
# Rechten und Eigentuemer der vorhandenen Datei; fehlt sie, 755 und der Eigentuemer
# des Helfers, also root), bevor der erste per mv getauscht wird. Exit 1 = nichts
# getauscht. Argumente: <inst> <skript>…
_SKRIPTE_SCHREIBEN='set -e
d="$1/scripts"; shift
t="$d/.skripte.$$"
aufraeumen() { rm -rf "$t"; for f in "$@"; do rm -f "$d/.$f.neu"; done; }
trap "aufraeumen $*" EXIT
[ -d "$d" ] || mkdir -p "$d"
mkdir "$t"
tar -x -C "$t"
for f in "$@"; do
    n="$d/.$f.neu"
    cp "$t/$f" "$n"
    if [ -f "$d/$f" ] && [ ! -L "$d/$f" ]; then
        chown "$(stat -c %u:%g "$d/$f")" "$n"
        chmod "$(stat -c %a "$d/$f")" "$n"
    else
        chmod 755 "$n"
    fi
done
for f in "$@"; do mv -f "$d/.$f.neu" "$d/$f"; done'

_auftrag_skripte() {
    local uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}" inst grund dl
    grund="$(_einbinden_stack_grund)"
    if [ -n "${grund}" ]; then
        _auftrag_log "skripte nicht möglich: ${grund}"
        _auftrag_ergebnis "${uuid}" "${art}" false nicht_moeglich
        return 0
    fi
    inst="$(dirname "${STACK_FILE_PATH}")"
    case "${inst}" in /*[!A-Za-z0-9._/@+-]*|[!/]*)
        _auftrag_log "skripte: Installationspfad enthält unerlaubte Zeichen"
        _auftrag_ergebnis "${uuid}" "${art}" false nicht_moeglich
        return 0 ;;
    esac
    dl="$(mktemp -d /tmp/skripte.XXXXXX)" || { _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0; }
    if ! _skripte_laden "${dl}"; then
        rm -rf "${dl}"
        _auftrag_ergebnis "${uuid}" "${art}" false download
        return 0
    fi
    # shellcheck disable=SC2086
    if ! tar -c -C "${dl}" ${_einbinden_skripte} | _sich_helfer "${inst}" "${_SKRIPTE_SCHREIBEN}" "${inst}" ${_einbinden_skripte} >/dev/null 2>&1; then
        rm -rf "${dl}"
        _auftrag_log "skripte: nicht geschrieben"
        _auftrag_ergebnis "${uuid}" "${art}" false schreiben
        return 0
    fi
    rm -rf "${dl}"
    _auftrag_ergebnis "${uuid}" "${art}" true ok
    _auftrag_log "skripte: fertig (${RELEASE_REF})"
    sicherung_ermitteln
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
    # Nur mit dem Zeitplan beim Updater: Sonst sichert der systemd-Timer weiter in das
    # BACKUP_DIR seiner Unit, und es gaebe zwei Sicherungsverzeichnisse (backup.sh nimmt
    # SICHERUNG_ZIEL nur bei BACKUP_ZEITPLAN=updater).
    if ! _sich_zeitplan_updater; then
        _auftrag_log "verzeichnis: Zeitplan liegt nicht beim Updater"
        _auftrag_ergebnis "${uuid}" "${art}" false zeitplan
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
# Uhrzeit und Aufbewahrung in die .env (atomar, wie einbinden), dazu
# BACKUP_ZEITPLAN=updater, wenn backup.sh es kennt — so uebernimmt das Portal einen
# Zeitplan, der noch beim systemd-Timer liegt (Voraussetzung fuer "verzeichnis"). Fasst den Stack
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
    # Ein Zeitplan aus dem Portal liegt beim Updater — aber nur, wenn backup.sh das kennt;
    # ein altes Skript liefe sonst zusaetzlich vom Timer (Installer erneut ausfuehren).
    if _sich_skript_kennt_zeitplan "${inst}"; then
        args+=("BACKUP_ZEITPLAN=updater")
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


# ── Kopie außer Haus: Ziele ──────────────────────────────────────────────────
# Je Ziel <inst>/offsite/ziele/<id>/ mit rclone.conf (liest der Updater NIE) und
# ziel.env (OFFSITE_NAME, _ART, _LOESCHEN, _AUFBEWAHRUNG_TAGE, _PAUSIERT, _AKTIV_AB,
# _ANGELEGT_VON, _HOSTKEY — keine Zugangsdaten). Eine wartende Aenderung liegt in
# ziele/<id>/neu/ und wird erst ab ihrem OFFSITE_AKTIV_AB getauscht (offsite_aktivieren).
# Die alte Ablage (offsite/offsite.env + Konfiguration daneben) gilt als Ziel
# "standard" und wird vor jedem Auftrag an "standard" umgezogen (_offsite_alt_umziehen).
#
# Bremse: Alles, was Daten aus dem Haus bringt oder am Ziel loescht (anlegen,
# Zugangsdaten aendern, Modus auf server, Aufbewahrung senken), wird fruehestens
# OFFSITE_WARTEZEIT_S nach Eingang wirksam — der Updater erzwingt das selbst, egal
# was der Auftrag sagt. Fest, kein Haken aus der Umgebung.
OFFSITE_WARTEZEIT_S=86400
# Fail closed: Ein OFFSITE_AKTIV_AB, das kein UTC-Zeitpunkt ist, gilt ueberall als
# "wartet noch" — im Spiegel steht dafuer dieser Zeitpunkt.
_OFFSITE_AB_UNGUELTIG="9999-12-31T23:59:59Z"
OFFSITE_AKTIVIERT_MAX=20
_ZIEL_ARTEN="s3 rclone webdav sftp onedrive rclone_typ"

_sich_jetzt_utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
_sich_iso() { [[ "$1" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]]; }
_ziel_id_gueltig() { [[ "$1" =~ ^[a-z0-9-]{1,32}$ ]]; }
_ziel_art_gueltig() { case " ${_ZIEL_ARTEN} " in *" $1 "*) [ -n "$1" ] ;; *) return 1 ;; esac; }
# Registerschluessel (rc_typ) und Vorlage: dieselbe Form wie im Skript (_vorlage_gueltig).
_rc_schluessel_gueltig() { [[ "$1" =~ ^[a-z0-9_]{1,32}$ ]]; }

# Typen der Art rclone_typ, die scripts/offsite-einrichten.sh auf dem Host kennt: Spalte 1
# der Zeilen mit sechs Feldern zwischen den Marken RC-REGISTER, sortiert, eindeutig. Nur
# gelesen (sed/awk), nie ausgefuehrt. 1 = Skript fehlt oder hat keinen Block (altes Skript).
_offsite_typen() {
    local skript="${CONVOYPLAN_DIR:-}/scripts/offsite-einrichten.sh"
    [ -n "${CONVOYPLAN_DIR:-}" ] && [ -f "${skript}" ] || return 1
    grep -qx '# RC-REGISTER-ANFANG' "${skript}" 2>/dev/null && grep -qx '# RC-REGISTER-ENDE' "${skript}" 2>/dev/null || return 1
    sed -n '/^# RC-REGISTER-ANFANG$/,/^# RC-REGISTER-ENDE$/p' "${skript}" \
        | awk -F'|' 'NF == 6 && $1 ~ /^[a-z0-9_]+$/ && length($1) <= 32 { print $1 }' | LC_ALL=C sort -u
}
_offsite_typ_bekannt() {   # _offsite_typ_bekannt <rc_typ>
    local liste
    _rc_schluessel_gueltig "$1" || return 1
    liste="$(_offsite_typen)" || return 1
    case $'\n'"${liste}"$'\n' in *$'\n'"$1"$'\n'*) return 0 ;; esac
    return 1
}
_offsite_typen_json() {
    local liste t aus=""
    liste="$(_offsite_typen)" || { printf 'null'; return 0; }
    for t in ${liste}; do aus="${aus:+${aus}, }\"${t}\""; done
    printf '[%s]' "${aus}"
}
# Anzeigename: 1–80 Zeichen, keine Steuerzeichen, keine Anfuehrungszeichen, kein
# Backslash, $ oder ` (ziel.env wird als KEY=value gelesen).
_ziel_name_gueltig() {
    local re='[[:cntrl:]"'"'"'\\$`]' z
    z="${1//[$'\x80'-$'\xbf']/}"
    [ "${#z}" -ge 1 ] && [ "${#z}" -le 80 ] && [[ ! "$1" =~ $re ]]
}

# 0 = Zeitpunkt erreicht. Leer = sofort (wie offsite.sh); kein UTC-Zeitpunkt = wartet.
# ISO-Zeiten in UTC vergleichen sich als Text.
_ab_faellig() {   # _ab_faellig <aktiv_ab> [jetzt]
    [ -n "$1" ] || return 0
    _sich_iso "$1" || return 1
    local jetzt="${2:-}"
    [ -n "${jetzt}" ] || jetzt="$(_sich_jetzt_utc)"
    [[ "$1" < "${jetzt}" ]] || [ "$1" = "${jetzt}" ]
}

# Fruehester erlaubter Zeitpunkt: max(Wunsch, jetzt + Wartezeit). Ein Wunsch, der
# kein UTC-Zeitpunkt ist, zaehlt nicht.
_ziel_aktiv_ab() {   # _ziel_aktiv_ab <wunsch>
    local min
    min="$(date -u -d "@$(( $(date +%s) + OFFSITE_WARTEZEIT_S ))" +%Y-%m-%dT%H:%M:%SZ)"
    if _sich_iso "$1" && [[ "$1" > "${min}" ]]; then printf '%s' "$1"; else printf '%s' "${min}"; fi
}

# Wert aus ziel.env bzw. offsite.env, ohne die Datei auszufuehren; Anfuehrungszeichen
# und Steuerzeichen weg (der Wert geht in JSON).
_ziel_env_wert() {   # _ziel_env_wert <datei> <schluessel>
    sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n 1 | tr -d "\"'\\000-\\037"
    return 0
}

# <id><TAB><env-datei>, nach Kennung sortiert; die alte Ablage als "standard",
# solange ziele/standard fehlt (dieselbe Regel wie offsite.sh).
_offsite_ziele_auflisten() {
    local off="${CONVOYPLAN_DIR:-}/offsite" d id
    [ -n "${CONVOYPLAN_DIR:-}" ] || return 0
    {
        if [ ! -d "${off}/ziele/standard" ] && [ -f "${off}/offsite.env" ]; then
            printf 'standard\t%s\n' "${off}/offsite.env"
        fi
        for d in "${off}"/ziele/*/; do
            [ -f "${d}ziel.env" ] || continue
            id="$(basename "${d}")"
            _ziel_id_gueltig "${id}" || continue
            printf '%s\t%s\n' "${id}" "${d}ziel.env"
        done
    } | LC_ALL=C sort
    return 0
}

_ab_json() {
    if [ -z "$1" ]; then printf 'null'
    elif _sich_iso "$1"; then printf '"%s"' "$1"
    else printf '"%s"' "${_OFFSITE_AB_UNGUELTIG}"; fi
}

# Ein Ziel fuer den Spiegel — nur die Schluessel der Positivliste.
_offsite_ziel_json() {   # _offsite_ziel_json <id> <env-datei>
    local id="$1" datei="$2" dir name art modus tage pausiert=false aend=null hk von w vorlage
    dir="$(dirname "${datei}")"
    name="$(_ziel_env_wert "${datei}" OFFSITE_NAME)"; [ -n "${name}" ] || name="${id}"
    art="$(_ziel_env_wert "${datei}" OFFSITE_ART)"
    if _ziel_art_gueltig "${art}"; then art="\"${art}\""; else art=null; fi
    modus="$(_ziel_env_wert "${datei}" OFFSITE_LOESCHEN)"
    case "${modus}" in anbieter|server) modus="\"${modus}\"" ;; *) modus=null ;; esac
    tage="$(_ziel_env_wert "${datei}" OFFSITE_AUFBEWAHRUNG_TAGE)"
    tage="$(_sich_zahl "${tage:-30}")"
    [ "$(_ziel_env_wert "${datei}" OFFSITE_PAUSIERT)" != 1 ] || pausiert=true
    if [ "$(basename "${datei}")" = ziel.env ] && [ -f "${dir}/neu/ziel.env" ]; then
        w="$(_ziel_env_wert "${dir}/neu/ziel.env" OFFSITE_AKTIV_AB)"
        # Leer in neu/ heisst wartend (fail closed), wie in offsite_aktivieren.
        [ -n "${w}" ] || w="${_OFFSITE_AB_UNGUELTIG}"
        aend="$(_ab_json "${w}")"
    fi
    hk="$(_ziel_env_wert "${datei}" OFFSITE_HOSTKEY)"
    if [[ "${hk}" =~ ^SHA256:[A-Za-z0-9+/]{20,64}$ ]]; then hk="\"${hk}\""; else hk=null; fi
    von="$(_ziel_env_wert "${datei}" OFFSITE_ANGELEGT_VON)"
    vorlage="$(_ziel_env_wert "${datei}" OFFSITE_VORLAGE)"
    if _rc_schluessel_gueltig "${vorlage}"; then vorlage="\"${vorlage}\""; else vorlage=null; fi
    printf '{"id": %s, "name": %s, "art": %s, "modus": %s, "aufbewahrung_tage": %s, "pausiert": %s, "aktiv_ab": %s, "aenderung_ab": %s, "hostkey": %s, "angelegt_von": %s, "vorlage": %s}' \
        "$(_sich_json_str "${id}")" "$(_sich_json_str "${name}")" "${art}" "${modus}" "${tage}" "${pausiert}" \
        "$(_ab_json "$(_ziel_env_wert "${datei}" OFFSITE_AKTIV_AB)")" "${aend}" "${hk}" "$(_sich_json_opt "${von}")" "${vorlage}"
}

_offsite_ziele_json() {
    local id datei aus=""
    while IFS="$(printf '\t')" read -r id datei; do
        [ -n "${id}" ] || continue
        aus="${aus:+${aus}, }$(_offsite_ziel_json "${id}" "${datei}")"
    done < <(_offsite_ziele_auflisten)
    printf '[%s]' "${aus}"
}

# Aktivierungen (offsite_aktivieren): Zeilen je Ereignis, die letzten OFFSITE_AKTIVIERT_MAX
# als einzeiliges Array in offsite-aktiviert.json; im Spiegel roh, das Backend mailt.
_OFFSITE_AKTIVIERT_ZEILEN() { printf '%s' "${SICHERUNG_STATUS_DIR}/offsite-aktiviert.zeilen"; }
_offsite_aktiviert_json() {
    local roh
    roh="$(_sich_roh "${SICHERUNG_STATUS_DIR}/offsite-aktiviert.json")"
    case "${roh}" in "["*"]") printf '%s' "${roh}" ;; *) printf '[]' ;; esac
}

_offsite_ereignis() {   # _offsite_ereignis <schluessel> <id> <env-datei> <true|false>
    local zeilen out tmp name art
    zeilen="$(_OFFSITE_AKTIVIERT_ZEILEN)"; out="${SICHERUNG_STATUS_DIR}/offsite-aktiviert.json"
    name="$(_ziel_env_wert "$3" OFFSITE_NAME)"; [ -n "${name}" ] || name="$2"
    art="$(_ziel_env_wert "$3" OFFSITE_ART)"
    if _ziel_art_gueltig "${art}"; then art="\"${art}\""; else art=null; fi
    printf '{"schluessel": %s, "id": %s, "name": %s, "art": %s, "aenderung": %s, "at": "%s"}\n' \
        "$(_sich_json_str "$1")" "$(_sich_json_str "$2")" "$(_sich_json_str "${name}")" "${art}" "$4" "$(_sich_jetzt_utc)" \
        >> "${zeilen}" 2>/dev/null || return 0
    tmp="${zeilen}.tmp.$$"
    tail -n "${OFFSITE_AKTIVIERT_MAX}" "${zeilen}" > "${tmp}" 2>/dev/null && mv -f "${tmp}" "${zeilen}" || rm -f "${tmp}"
    tmp="${out}.tmp.$$"
    { printf '['; paste -sd, "${zeilen}" | tr -d '\n'; printf ']\n'; } > "${tmp}" 2>/dev/null \
        && mv -f "${tmp}" "${out}" 2>/dev/null || rm -f "${tmp}"
    return 0
}

# Die Sperre von offsite.sh fuer die Dauer eines Tauschs nehmen, nicht blockierend.
# Die Laufmarke allein genuegt nicht: offsite.sh schreibt .offsite-laeuft erst nach
# der Sperre, und ein Upload aus derselben Runde (_offsite_trigger_pruefen) oder vom
# Timer des Hosts kann gerade dazwischen stehen. Belegt -> 1, naechste Runde erneut;
# ein Upload, der waehrenddessen startet, endet mit 75 und wird nachgeholt.
# Mit flock wie offsite.sh (fd 7, eigene Datei .offsite.lock); liegt .offsite.lock.d,
# sperrt ein Host ohne flock — dann belegt. Ohne flock im Updater die Verzeichnissperre.
_OFFSITE_SPERRE_ART=""
_offsite_sperre_nehmen() {
    local lock="${BACKUP_DIR}/.offsite.lock"
    _OFFSITE_SPERRE_ART=""
    [ ! -d "${BACKUP_DIR}/.offsite.lock.d" ] || return 1
    if command -v flock >/dev/null 2>&1; then
        exec 7>>"${lock}" 2>/dev/null || return 1
        if ! flock -n 7 2>/dev/null; then exec 7>&-; return 1; fi
        # Zwischen Pruefung und flock kann ein Host ohne flock das Verzeichnis angelegt haben.
        if [ -d "${BACKUP_DIR}/.offsite.lock.d" ]; then exec 7>&-; return 1; fi
        _OFFSITE_SPERRE_ART=flock
        return 0
    fi
    mkdir "${BACKUP_DIR}/.offsite.lock.d" 2>/dev/null || return 1
    echo $$ > "${BACKUP_DIR}/.offsite.lock.d/pid" 2>/dev/null || true
    _OFFSITE_SPERRE_ART=verzeichnis
    return 0
}
_offsite_sperre_geben() {
    case "${_OFFSITE_SPERRE_ART}" in
        flock) exec 7>&- ;;
        verzeichnis) rm -rf "${BACKUP_DIR}/.offsite.lock.d" ;;
    esac
    _OFFSITE_SPERRE_ART=""
    return 0
}

# 0 = ein Upload laeuft (Laufmarke frisch, Lauf nicht gestorben) — wie
# offsite_haelt_deploy, ohne Meldung.
_offsite_laeuft() {
    local f mtime
    [ -n "${BACKUP_DIR:-}" ] || return 1
    f="${BACKUP_DIR}/.offsite-laeuft"
    [ -f "${f}" ] || return 1
    mtime="$(stat -c %Y "${f}" 2>/dev/null || echo 0)"
    [ $(( $(date +%s) - mtime )) -lt "${OFFSITE_HOLD_MAX}" ] || return 1
    _offsite_verwaist && return 1
    return 0
}

# 0 = fuer dieses Ziel liegt ein ziel_abbrechen in der Warteschlange: dann wird in
# dieser Runde weder getauscht noch gemeldet.
_offsite_abbruch_wartet() {   # _offsite_abbruch_wartet <id>
    local f
    [ -d "${AUFTRAEGE_DIR}" ] || return 1
    for f in "${AUFTRAEGE_DIR}"/*.json; do
        case "${f}" in *.ergebnis.json) continue ;; esac
        [ -f "${f}" ] && [ ! -L "${f}" ] || continue
        [ "$(_auftrag_wert "${f}" art)" = ziel_abbrechen ] || continue
        [ "$(_auftrag_wert "${f}" ziel_id)" = "$1" ] && return 0
    done
    return 1
}

# Hilfscontainer (busybox sh). Alte Ablage -> ziele/standard (dieselbe Regel wie
# _alte_ablage_umziehen in scripts/offsite-einrichten.sh): nur solange ziele/standard
# fehlt; gebaut unter einem Punktnamen (offsite.sh liest ihn nie), dann umbenannt.
# Aus der Konfiguration wird NUR die type-Zeile von [convoyplan-ziel] gelesen, und
# nur hier im Container: type s3 -> OFFSITE_ART=s3, sonst rclone. Nichts davon geht
# auf die Ausgabe.
_OFFSITE_UMZUG="$(cat <<'SH'
set -e
off="$1/offsite"
[ -f "$off/offsite.env" ] || exit 0
[ ! -e "$off/ziele/standard" ] || exit 0
umask 077
stage="$off/ziele/.standard-umzug"
rm -rf "$stage"
mkdir -p "$stage"
chmod 700 "$off" "$off/ziele" "$stage"
art=rclone
if [ -f "$off/rclone.conf" ]; then
    typ="$(awk '
        /^[ \t]*\[/ { z = $0; gsub(/[ \t\r]/, "", z); drin = (z == "[convoyplan-ziel]"); next }
        drin {
            i = index($0, "="); if (i == 0) next
            k = substr($0, 1, i - 1); gsub(/^[ \t]+|[ \t]+$/, "", k)
            if (k != "type") next
            v = substr($0, i + 1); gsub(/^[ \t]+|[ \t\r]+$/, "", v)
            print v; exit
        }' "$off/rclone.conf" 2>/dev/null || true)"
    [ "$typ" != s3 ] || art=s3
    cp "$off/rclone.conf" "$stage/rclone.conf"
    chmod 600 "$stage/rclone.conf"
fi
{ grep -v -e '^OFFSITE_NAME=' -e '^OFFSITE_ART=' "$off/offsite.env" || true
  echo "OFFSITE_NAME=Standard"
  echo "OFFSITE_ART=$art"; } > "$stage/ziel.env"
chmod 600 "$stage/ziel.env"
mv "$stage" "$off/ziele/standard"
rm -f "$off/offsite.env" "$off/rclone.conf"
SH
)"

# Eine env-Datei eines Ziels atomar schreiben: Inhalt von stdin, Kopie im selben
# Verzeichnis (600), nicht leer, dann mv -f. Argumente: Verzeichnis, Dateiname,
# "anlegen" = das Verzeichnis (neu/) anlegen (700), sonst muss die Datei schon liegen.
_ZIEL_ENV_SCHREIBEN="$(cat <<'SH'
set -e
if [ "$3" = anlegen ]; then mkdir -p "$1"; chmod 700 "$1"; fi
cd "$1"
[ -f "$2" ] || [ "$3" = anlegen ]
umask 077
t=".$2.tmp"
trap 'rm -f "$t"' EXIT
cat > "$t"
[ -s "$t" ]
chmod 600 "$t"
mv -f "$t" "$2"
SH
)"

# Wartende Aenderung an ihren Platz: jede Datei aus neu/ (rclone-Konfiguration,
# known_hosts, …) per mv (gleiche Partition), ziel.env zuletzt — sie macht die Aenderung
# wirksam und ist das, woran ein abgebrochener Tausch in der naechsten Runde weitergeht.
_OFFSITE_NEU_TAUSCHEN="$(cat <<'SH'
set -e
cd "$1"
[ -f neu/ziel.env ]
for f in neu/* neu/.[!.]* neu/..?*; do
    [ -f "$f" ] || continue
    b="${f#neu/}"
    [ "$b" != ziel.env ] || continue
    [ ! -d "$b" ] || continue
    mv -f "$f" "$b"
done
mv -f neu/ziel.env ziel.env
rm -rf neu
SH
)"

# 0 = umgezogen oder nichts zu tun. Nur geprueft, ob die alte Ablage liegt.
_offsite_alt_umziehen() {   # _offsite_alt_umziehen <inst>
    [ -f "$1/offsite/offsite.env" ] || return 0
    [ ! -e "$1/offsite/ziele/standard" ] || return 0
    _sich_helfer "$1" "${_OFFSITE_UMZUG}" "$1" </dev/null >/dev/null 2>&1 || return 1
    _auftrag_log "Ziel standard: alte Ablage nach ziele/standard umgezogen"
    return 0
}

# ── Aktivierung (je Runde) ───────────────────────────────────────────────────
# neu/ mit faelligem AKTIV_AB -> getauscht, Ereignis "aenderung": true. Ein Ziel, dessen
# AKTIV_AB erreicht ist und das noch nicht gemeldet wurde -> Ereignis "aenderung": false.
# Gemeldet ist, was in offsite-aktiviert.bekannt steht (Schluessel <id>:<aktiv_ab>, nur
# die der heute aktiven Ziele) — nicht die letzten 20 Ereignisse, sonst meldete sich
# bei mehr Zielen ein altes erneut. Waehrend eines Uploads wird nicht getauscht: rclone
# schreibt erneuerte OAuth-Token in seine Konfiguration zurueck und ueberschriebe so
# eine frisch getauschte.
offsite_aktivieren() {
    local inst="${CONVOYPLAN_DIR:-}" d id ab jetzt bekannt tmp liste="" schl
    [ -z "$(_sich_grund)" ] || return 0
    case "${inst}" in *[!A-Za-z0-9._/@+-]*) return 0 ;; esac
    [ -d "${inst}/offsite/ziele" ] || return 0
    if _offsite_laeuft; then return 0; fi
    jetzt="$(_sich_jetzt_utc)"
    bekannt="${SICHERUNG_STATUS_DIR}/offsite-aktiviert.bekannt"
    for d in "${inst}"/offsite/ziele/*/; do
        id="$(basename "${d}")"
        _ziel_id_gueltig "${id}" || continue
        if _offsite_abbruch_wartet "${id}"; then
            # Bekannte Schluessel des Ziels bleiben bekannt, sonst meldete es sich erneut.
            liste="${liste}$(grep -F -- "${id}:" "${bekannt}" 2>/dev/null | grep -E "^${id}:" || true)"$'\n'
            continue
        fi
        if [ -f "${d}neu/ziel.env" ]; then
            ab="$(_ziel_env_wert "${d}neu/ziel.env" OFFSITE_AKTIV_AB)"
            # Leer heisst hier wartend: eine wartende Aenderung traegt immer ihren Zeitpunkt.
            if [ -n "${ab}" ] && _ab_faellig "${ab}" "${jetzt}"; then
                if ! _offsite_sperre_nehmen; then
                    _auftrag_log "Ziel ${id}: wartende Änderung nicht getauscht (Upload hält die Sperre) — nächste Runde"
                elif _sich_helfer "${inst}" "${_OFFSITE_NEU_TAUSCHEN}" "${d%/}" </dev/null >/dev/null 2>&1; then
                    _offsite_sperre_geben
                    _auftrag_log "Ziel ${id}: wartende Änderung wirksam"
                    schl="${id}:${ab}"
                    if ! grep -Fxq -- "${schl}" "${bekannt}" 2>/dev/null; then
                        _offsite_ereignis "${schl}" "${id}" "${d}ziel.env" true
                        printf '%s\n' "${schl}" >> "${bekannt}" 2>/dev/null || true
                    fi
                else
                    _offsite_sperre_geben
                    _auftrag_log "Ziel ${id}: wartende Änderung nicht getauscht (Hilfscontainer)"
                fi
            fi
        fi
        [ -f "${d}ziel.env" ] || continue
        ab="$(_ziel_env_wert "${d}ziel.env" OFFSITE_AKTIV_AB)"
        [ -n "${ab}" ] || continue
        _ab_faellig "${ab}" "${jetzt}" || continue
        schl="${id}:${ab}"
        liste="${liste}${schl}"$'\n'
        if ! grep -Fxq -- "${schl}" "${bekannt}" 2>/dev/null; then
            _offsite_ereignis "${schl}" "${id}" "${d}ziel.env" false
            printf '%s\n' "${schl}" >> "${bekannt}" 2>/dev/null || true
            _auftrag_log "Ziel ${id}: jetzt aktiv"
        fi
    done
    tmp="${bekannt}.tmp.$$"
    if printf '%s' "${liste}" > "${tmp}" 2>/dev/null; then mv -f "${tmp}" "${bekannt}" 2>/dev/null || rm -f "${tmp}"; fi
    return 0
}

# ── Auftraege an Ziele ───────────────────────────────────────────────────────
_auftrag_ziel_text() {
    case "$1" in
        ok) echo "Erledigt." ;;
        eingabe) echo "Die Angaben zum Ziel sind ungültig." ;;
        vorhanden) echo "Das Ziel gibt es schon, oder für das Ziel wartet schon eine Änderung — erst abbrechen." ;;
        unbekannt) echo "Dieses Ziel gibt es nicht." ;;
        ziel_unlesbar) echo "Das Ziel ist nicht lesbar — Zugang, Bucket und Netz prüfen." ;;
        ziel_belegt) echo "Am Ziel liegt schon eine Kopie — Passwort und Salt der alten Einrichtung eingeben oder einen anderen Ordner wählen." ;;
        crypt_passt_nicht) echo "Passwort oder Salt passen nicht zur Kopie, die am Ziel liegt." ;;
        probe) echo "Die Probe am Ziel ist gescheitert — Adresse, Zugang und Netz prüfen." ;;
        loeschprobe_keine_sperre) echo "Am Bucket fehlt eine Sperrfrist (Object Lock) — mit Modus „server“ einrichten oder die Sperrfrist einstellen." ;;
        loeschprobe_unschluessig) echo "Die Löschprobe war nicht schlüssig — Object Lock mit Versionierung und Standard-Sperrfrist am Bucket prüfen." ;;
        hostkey) echo "Vom Server kam kein brauchbarer Host-Key — Rechnername und Port prüfen." ;;
        rclone_image) echo "scripts/offsite.sh fehlt oder ist zu alt — Installer erneut ausführen." ;;
        schon_aktiv) echo "Die Änderung ist bereits wirksam." ;;
        nicht_moeglich) echo "Das ist mit dieser Installation nicht möglich." ;;
        pfad) echo "Der Installationspfad enthält unerlaubte Zeichen." ;;
        intern) echo "Interner Fehler beim Ausführen des Auftrags." ;;
        *) echo "Der Auftrag ist fehlgeschlagen." ;;
    esac
}

# Positivliste: Auftragsfeld -> Variable fuer offsite-einrichten.sh (F16). Jedes andere
# Feld im Auftrag wird nie durchgereicht.
# rc_typ und rc_optionen (rclone_typ) reicht der Updater ungedeutet weiter: rc_optionen ist
# nach dem Lesen des Auftrags noch einmal base64 (Zeilen option=<base64(wert)>), das Skript
# dekodiert und prueft es gegen seine Positivliste. OFFSITE_RC_TYP schreibt nur das Skript.
_ZIEL_FELDER_ZUGANG="s3_endpoint s3_bucket s3_region s3_access_key s3_secret_key webdav_url webdav_vendor webdav_user webdav_pass sftp_host sftp_port sftp_user sftp_pass sftp_key_b64 sftp_pfad onedrive_client_id onedrive_token onedrive_drive_id onedrive_drive_type rc_optionen rc_basis"
_ZIEL_FELDER_ANLEGEN="name ziel_art loeschen aufbewahrung_tage von crypt_passwort crypt_salt rc_typ vorlage ${_ZIEL_FELDER_ZUGANG}"
_ZIEL_FELDER_AENDERN="name ziel_art loeschen aufbewahrung_tage rc_typ vorlage ${_ZIEL_FELDER_ZUGANG}"
_ziel_variable() {
    case "$1" in
        ziel_art) echo OFFSITE_ART ;;
        von) echo OFFSITE_ANGELEGT_VON ;;
        *) echo "OFFSITE_${1^^}" ;;
    esac
}
# Felder, deren Werte nie im Protokoll stehen duerfen (zusaetzlich zum Wortfilter).
_ziel_feld_geheim() { case "$1" in name|ziel_art|loeschen|aufbewahrung_tage|rc_typ|vorlage) return 1 ;; esac; return 0; }

_ZIEL_ENV=()
_ZIEL_GEHEIM=()
# Felder aus dem Auftrag in _ZIEL_ENV ("KEY=wert") und _ZIEL_GEHEIM. 1 = ein Wert ist
# mehrzeilig (eine env-Datei kennt nur Zeilen; ungueltiges UTF-8 lehnt docker create ab).
_ziel_env_aus_auftrag() {   # _ziel_env_aus_auftrag <auftragsdatei> <felder>
    local f w
    for f in $2; do
        w="$(_auftrag_wert "$1" "${f}")"
        [ -n "${w}" ] || continue
        case "${w}" in *$'\n'*|*$'\r'*) return 1 ;; esac
        _ZIEL_ENV+=("$(_ziel_variable "${f}")=${w}")
        if _ziel_feld_geheim "${f}"; then _ZIEL_GEHEIM+=("${w}"); fi
        if [ "${f}" = rc_optionen ]; then _ziel_rc_geheim "${w}"; fi
    done
    return 0
}
# rc_optionen ist base64 von Zeilen option=<base64(wert)>: im Filter steht sonst nur die
# aeussere Kodierung, und ein Wert, den rclone ausgibt (Benutzer, Rechner, SAS-URL), kaeme ins
# Protokoll. Jeder entschluesselte Wert ab 4 Zeichen kommt dazu (kuerzere filterten zu viel),
# ausser Schaltern (true/false) und reinen Zahlen (Port): die sind kein Geheimnis und
# filterten sonst jede Zeile, in der sie vorkommen. Gedeutet wird sonst nichts, Ungueltiges
# prueft das Skript.
_ziel_rc_geheim() {   # _ziel_rc_geheim <rc_optionen>
    local liste zeile wert
    liste="$( { printf '%s' "$1" | base64 -d; } 2>/dev/null)" || return 0
    while IFS= read -r zeile || [ -n "${zeile}" ]; do
        case "${zeile}" in *=*) ;; *) continue ;; esac
        wert="$( { printf '%s' "${zeile#*=}" | base64 -d; } 2>/dev/null)" || continue
        case "${wert}" in *$'\n'*|*$'\r'*) continue ;; esac
        case "${wert}" in [Tt][Rr][Uu][Ee]|[Ff][Aa][Ll][Ss][Ee]) continue ;; esac
        case "${wert}" in *[!0-9]*) ;; *) continue ;; esac
        if [ "${#wert}" -ge 4 ]; then _ZIEL_GEHEIM+=("${wert}"); fi
    done <<< "${liste}"
    return 0
}

_ZIEL_CODE=""
_ZIEL_HOSTKEY=""
# Hoechstdauer eines Einrichten-Containers (Proben, Hostkey, Loeschprobe), in Sekunden.
OFFSITE_EINRICHTEN_FRIST="${OFFSITE_EINRICHTEN_FRIST:-600}"
case "${OFFSITE_EINRICHTEN_FRIST}" in ''|*[!0-9]*|0) OFFSITE_EINRICHTEN_FRIST=600 ;; esac
_ZIEL_LABEL="de.convoyplan.ziel-einrichten=1"
_ZE_ENVF=""; _ZE_MUSTER=""; _ZE_CID=""; _ZE_AUS=""; _ZE_PID=""

# Temporaere Dateien und angelegten Container des laufenden _ziel_einrichten entfernen.
_ziel_aufraeumen() {
    [ -z "${_ZE_PID}" ] || kill "${_ZE_PID}" 2>/dev/null || true
    [ -z "${_ZE_ENVF}" ] || rm -f "${_ZE_ENVF}"
    [ -z "${_ZE_MUSTER}" ] || rm -f "${_ZE_MUSTER}"
    [ -z "${_ZE_AUS}" ] || rm -f "${_ZE_AUS}"
    [ -z "${_ZE_CID}" ] || docker rm -f "${_ZE_CID}" >/dev/null 2>&1 || true
    _ZE_ENVF=""; _ZE_MUSTER=""; _ZE_CID=""; _ZE_AUS=""; _ZE_PID=""
    return 0
}
_ziel_einrichten_ende() {
    _ziel_aufraeumen
    trap - EXIT TERM INT
    return 0
}

# Beim Start: Reste eines Updaters, der in _ziel_einrichten hart beendet wurde
# (SIGKILL — dort hilft kein Trap): Dateien mit Zugangsdaten und Container mit ihnen
# in der Konfiguration.
_ZIEL_RESTE_GEPRUEFT=""
_ziel_reste_entfernen() {
    local c
    [ -z "${_ZIEL_RESTE_GEPRUEFT}" ] || return 0
    _ZIEL_RESTE_GEPRUEFT=1
    rm -f /tmp/ziel-env.* /tmp/ziel-muster.* /tmp/ziel-aus.* 2>/dev/null || true
    # Container gibt es nur, wenn die Sicherung eingebunden ist (sonst laeuft keine
    # Einrichtung) — und ohne sie fragt der Updater Docker hier gar nicht erst.
    [ -z "$(_sich_grund)" ] || return 0
    for c in $(docker ps -aq --filter "label=${_ZIEL_LABEL}" 2>/dev/null || true); do
        docker rm -f "${c}" >/dev/null 2>&1 || true
    done
    return 0
}
_ZIEL_CODES="ok eingabe vorhanden ziel_unlesbar ziel_belegt crypt_passt_nicht probe loeschprobe_keine_sperre loeschprobe_unschluessig hostkey rclone_image"
# scripts/offsite-einrichten.sh in einem Wegwerf-Container aus dem Updater-Image
# (bash, docker-cli, ssh-keyscan), Docker-Socket und Installation unter demselben
# absoluten Pfad. Die Werte aus _ZIEL_ENV gehen nur ueber eine env-Datei (umask 077),
# nie als Argument; sie wird gleich nach `docker create` geloescht, auch wenn das
# scheitert, und der Container (der sie in seiner Konfiguration haelt) nach dem Lauf
# entfernt. Der Ergebniscode kommt aus --meldung-datei <inst>/offsite/.meldung-<uuid>,
# gelesen ueber den :ro-Mount, danach per Hilfscontainer geloescht. Die Ausgabe geht
# gefiltert ins Protokoll: ohne Zeilen mit den Werten selbst und ohne Zeilen, die nach
# Zugangsdaten aussehen. Setzt _ZIEL_CODE (intern bei Docker-Fehlern) und _ZIEL_HOSTKEY.
_ziel_einrichten() {   # _ziel_einrichten <inst> <id> <optionen…>
    local inst="$1" id="$2" mel rc=0 out kv code
    shift 2
    _ZIEL_CODE=intern; _ZIEL_HOSTKEY=""
    if [ ! -d "${inst}/offsite" ]; then
        _sich_helfer "${inst}" 'mkdir -p "$1/offsite" && chmod 700 "$1/offsite"' "${inst}" </dev/null >/dev/null 2>&1 || {
            _auftrag_log "Ziel ${id}: offsite/ nicht angelegt"; return 0; }
    fi
    _ZE_ENVF=""; _ZE_MUSTER=""; _ZE_CID=""; _ZE_AUS=""; _ZE_PID=""
    # Stirbt der Updater mittendrin (Update, docker stop), bleiben sonst Dateien mit
    # Zugangsdaten in /tmp und ein angelegter Container, der sie in seiner Konfiguration
    # traegt. Beides raeumt der Trap weg; was ein SIGKILL hinterlaesst, _ziel_reste_entfernen
    # beim Start.
    trap '_ziel_aufraeumen' EXIT
    trap '_ziel_aufraeumen; exit 143' TERM INT
    _ZE_ENVF="$(umask 077; mktemp /tmp/ziel-env.XXXXXX)" || { _ziel_einrichten_ende; return 0; }
    _ZE_MUSTER="$(umask 077; mktemp /tmp/ziel-muster.XXXXXX)" || { _ziel_einrichten_ende; return 0; }
    for kv in "${_ZIEL_ENV[@]}"; do printf '%s\n' "${kv}"; done > "${_ZE_ENVF}"
    for kv in "${_ZIEL_GEHEIM[@]}"; do [ -z "${kv}" ] || printf '%s\n' "${kv}"; done > "${_ZE_MUSTER}"
    mel="${inst}/offsite/.meldung-${_AUFTRAG_UUID}"
    _ZE_CID="$(docker create --rm --label "${_ZIEL_LABEL}" --env-file "${_ZE_ENVF}" \
        -v /var/run/docker.sock:/var/run/docker.sock -v "${inst}:${inst}" \
        --entrypoint bash "${UPDATER_IMAGE:-ghcr.io/retttechsolutions/convoyplan/updater:latest}" \
        "${inst}/scripts/offsite-einrichten.sh" --yes --ziel "${id}" "$@" --meldung-datei "${mel}" 2>/dev/null)" || rc=$?
    rm -f "${_ZE_ENVF}"; _ZE_ENVF=""
    if [ "${rc}" != 0 ] || [ -z "${_ZE_CID}" ]; then
        _ZE_CID=""
        _ziel_einrichten_ende
        _auftrag_log "Ziel ${id}: Container für die Einrichtung nicht angelegt"
        return 0
    fi
    rc=0
    # Gedeckelt: eine haengende Probe hielte sonst die ganze Updater-Schleife an,
    # Deploys eingeschlossen. Nach der Frist wird der Container entfernt (rm -f beendet ihn).
    # Im Hintergrund mit wait: nur so greift der TERM-Trap sofort (auf eine
    # Befehlsersetzung wartete bash bis zu ihrem Ende).
    _ZE_AUS="$(umask 077; mktemp /tmp/ziel-aus.XXXXXX)" || { _ziel_einrichten_ende; return 0; }
    timeout "${OFFSITE_EINRICHTEN_FRIST}" docker start -a "${_ZE_CID}" > "${_ZE_AUS}" 2>&1 &
    _ZE_PID=$!
    wait "${_ZE_PID}" || rc=$?
    _ZE_PID=""
    out="$(cat "${_ZE_AUS}" 2>/dev/null || true)"
    docker rm -f "${_ZE_CID}" >/dev/null 2>&1 || true
    _ZE_CID=""
    _ZIEL_HOSTKEY="$(printf '%s\n' "${out}" | sed -n 's/^Host-Key: \(SHA256:[A-Za-z0-9+/]\{20,64\}\)$/\1/p' | tail -n 1)"
    printf '%s\n' "${out}" | grep -vF -f "${_ZE_MUSTER}" \
        | grep -viE 'pass|secret|token|key|salt|crypt|remote|═' \
        | sed 's/^/    einrichten: /' >> "${SICHERUNG_STATUS_DIR}/auftraege.log" 2>/dev/null || true
    _ziel_einrichten_ende
    out=""
    code="$(head -n 1 "${mel}" 2>/dev/null | tr -d '\r' || true)"
    case " ${_ZIEL_CODES} " in *" ${code} "*) [ -n "${code}" ] || code=intern ;; *) code=intern ;; esac
    if [ -e "${mel}" ]; then
        _sich_helfer "${inst}" 'rm -f "$1"' "${mel}" </dev/null >/dev/null 2>&1 || _auftrag_log "Ziel ${id}: Meldungsdatei nicht entfernt"
    fi
    if [ "${rc}" = 124 ] || [ "${rc}" = 143 ]; then
        _auftrag_log "Ziel ${id}: Einrichtung nach ${OFFSITE_EINRICHTEN_FRIST} s abgebrochen"
        code=intern
    fi
    if [ "${code}" = ok ] && [ "${rc}" != 0 ]; then code=intern; fi
    _auftrag_log "Ziel ${id}: Einrichtung endete mit ${code}"
    _ZIEL_CODE="${code}"
    return 0
}

# Gemeinsamer Anfang: Sicherung eingebunden, Installationspfad, Ziel-Kennung, alte
# Ablage umgezogen. Setzt _ZI, _ZID, _ZDIR. 1 = Ergebnis schon geschrieben.
_ZI=""; _ZID=""; _ZDIR=""
_ziel_start() {   # _ziel_start <auftragsdatei>
    local uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}"
    if [ -n "$(_sich_grund)" ]; then
        _auftrag_log "${art}: Sicherung nicht eingebunden"
        _auftrag_ergebnis "${uuid}" "${art}" false nicht_moeglich; return 1
    fi
    _ZI="${CONVOYPLAN_DIR}"
    case "${_ZI}" in *[!A-Za-z0-9._/@+-]*)
        _auftrag_log "${art}: Installationspfad enthält unerlaubte Zeichen"
        _auftrag_ergebnis "${uuid}" "${art}" false pfad; return 1 ;;
    esac
    _ZID="$(_auftrag_wert "$1" ziel_id)"
    if ! _ziel_id_gueltig "${_ZID}"; then
        _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 1
    fi
    _ZDIR="${_ZI}/offsite/ziele/${_ZID}"
    if [ "${_ZID}" = standard ] && ! _offsite_alt_umziehen "${_ZI}"; then
        _auftrag_log "${art}: alte Ablage nicht umgezogen"
        _auftrag_ergebnis "${uuid}" "${art}" false intern; return 1
    fi
    return 0
}

# env-Datei eines Ziels mit geaenderten Schluesseln schreiben (Hilfscontainer, atomar).
# Gelesen wird die bestehende Datei ueber den :ro-Mount (sie traegt keine Zugangsdaten).
_ziel_env_setzen() {   # _ziel_env_setzen <quelle> <zielverzeichnis> <anlegen|""> KEY=VAL…
    local quelle="$1" dir="$2" modus="$3" neu
    shift 3
    neu="$(_sich_env_ergaenzen "$@" < "${quelle}")" || return 1
    [ -n "${neu}" ] || return 1
    printf '%s\n' "${neu}" | _sich_helfer "${_ZI}" "${_ZIEL_ENV_SCHREIBEN}" "${dir}" ziel.env "${modus}" >/dev/null 2>&1
}

# Braucht die Aenderung die Wartezeit? Zugangsdaten, Modus auf server, Aufbewahrung am
# Ziel gesenkt. Die Regel steht zweimal: hier und im Backend (offsite_ziele.braucht_wartezeit);
# wer eine aendert, zieht die andere mit. Unbekannter alter Stand zaehlt als "braucht".
_ziel_braucht_wartezeit() {   # <zugang 0|1> <alt_loeschen> <neu_loeschen> <alt_tage> <neu_tage>
    [ "$1" != 1 ] || return 0
    if [ "$3" = server ] && [ "$2" != server ]; then return 0; fi
    if [ -n "$5" ]; then
        case "$4" in ''|*[!0-9]*) return 0 ;; esac
        [ "$5" -ge "$4" ] || return 0
    fi
    return 1
}

# Regeln fuer rclone_typ und vorlage vor dem Start eines Containers: Vorlage in der Form
# eines Registerschluessels; rc_typ nur mit rclone_typ und nur einer, den das Skript auf
# dem Host kennt (_offsite_typen); rclone_typ loescht selbst (kein anbieter). 1 = eingabe.
_ziel_rc_pruefen() {   # _ziel_rc_pruefen <ziel_art> <rc_typ> <vorlage> <loeschen>
    if [ -n "$3" ] && ! _rc_schluessel_gueltig "$3"; then
        _auftrag_log "${_AUFTRAG_ART}: Vorlage ungültig"; return 1
    fi
    if [ "$1" = rclone_typ ]; then
        if ! _offsite_typ_bekannt "$2"; then
            _auftrag_log "${_AUFTRAG_ART}: Typ für rclone_typ fehlt oder ist dem Skript unbekannt"; return 1
        fi
        if [ "$4" = anbieter ]; then
            _auftrag_log "${_AUFTRAG_ART}: Löschen durch den Anbieter nur bei S3"; return 1
        fi
    elif [ -n "$2" ]; then
        _auftrag_log "${_AUFTRAG_ART}: rc_typ nur mit der Art rclone_typ"; return 1
    fi
    return 0
}

_auftrag_ziel_anlegen() {
    local datei="$1" uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}" ab
    _ziel_start "${datei}" || return 0
    if [ ! -f "${_ZI}/scripts/offsite-einrichten.sh" ]; then
        _auftrag_ergebnis "${uuid}" "${art}" false nicht_moeglich; return 0
    fi
    if ! _ziel_rc_pruefen "$(_auftrag_wert "${datei}" ziel_art)" "$(_auftrag_wert "${datei}" rc_typ)" \
        "$(_auftrag_wert "${datei}" vorlage)" "$(_auftrag_wert "${datei}" loeschen)"; then
        _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0
    fi
    ab="$(_ziel_aktiv_ab "$(_auftrag_wert "${datei}" aktiv_ab)")"
    _ZIEL_ENV=(); _ZIEL_GEHEIM=()
    if ! _ziel_env_aus_auftrag "${datei}" "${_ZIEL_FELDER_ANLEGEN}"; then
        _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0
    fi
    _ziel_einrichten "${_ZI}" "${_ZID}" --aktiv-ab "${ab}"
    _ZIEL_ENV=(); _ZIEL_GEHEIM=()
    if [ "${_ZIEL_CODE}" != ok ]; then
        _auftrag_ergebnis "${uuid}" "${art}" false "${_ZIEL_CODE}"; return 0
    fi
    _auftrag_ergebnis "${uuid}" "${art}" true ok "\"aktiv_ab\": \"${ab}\", \"hostkey\": $(_sich_json_opt "${_ZIEL_HOSTKEY}")"
    _auftrag_log "ziel_anlegen: Ziel ${_ZID} wartet bis ${ab}"
    return 0
}

_auftrag_ziel_aendern() {
    local datei="$1" uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}"
    local name loeschen tage zart zugang=0 f env a_name a_loeschen a_tage a_art ab ziel_loeschen rctyp a_rctyp
    local -a setzen=()
    _ziel_start "${datei}" || return 0
    env="${_ZDIR}/ziel.env"
    if [ ! -f "${env}" ]; then _auftrag_ergebnis "${uuid}" "${art}" false unbekannt; return 0; fi
    if [ -e "${_ZDIR}/neu" ]; then
        _auftrag_log "ziel_aendern: für Ziel ${_ZID} wartet schon eine Änderung"
        _auftrag_ergebnis "${uuid}" "${art}" false vorhanden; return 0
    fi
    name="$(_auftrag_wert "${datei}" name)"
    loeschen="$(_auftrag_wert "${datei}" loeschen)"
    tage="$(_auftrag_wert "${datei}" aufbewahrung_tage)"
    zart="$(_auftrag_wert "${datei}" ziel_art)"
    rctyp="$(_auftrag_wert "${datei}" rc_typ)"
    for f in ${_ZIEL_FELDER_ZUGANG}; do
        [ -z "$(_auftrag_wert "${datei}" "${f}")" ] || zugang=1
    done
    if { [ -n "${name}" ] && ! _ziel_name_gueltig "${name}"; } \
        || { [ -n "${loeschen}" ] && [ "${loeschen}" != anbieter ] && [ "${loeschen}" != server ]; } \
        || { [ -n "${tage}" ] && [[ ! "${tage}" =~ ^[1-9][0-9]{0,4}$ ]]; } \
        || { [ -n "${zart}" ] && ! _ziel_art_gueltig "${zart}"; } \
        || { [ -n "${zart}" ] && [ "${zugang}" != 1 ]; } \
        || { [ -n "${rctyp}" ] && [ "${zugang}" != 1 ]; } \
        || { [ -z "${name}${loeschen}${tage}" ] && [ "${zugang}" != 1 ]; }; then
        _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0
    fi
    a_name="$(_ziel_env_wert "${env}" OFFSITE_NAME)"
    a_loeschen="$(_ziel_env_wert "${env}" OFFSITE_LOESCHEN)"
    a_tage="$(_ziel_env_wert "${env}" OFFSITE_AUFBEWAHRUNG_TAGE)"; a_tage="${a_tage:-30}"
    a_art="$(_ziel_env_wert "${env}" OFFSITE_ART)"
    a_rctyp="$(_ziel_env_wert "${env}" OFFSITE_RC_TYP)"
    ziel_loeschen="${loeschen:-${a_loeschen}}"
    # rclone_typ: Art und Typ wechseln beim Aendern nicht (dafuer ein neues Ziel).
    if { [ -n "${zart}" ] && [ "${zart}" != "${a_art}" ] && { [ "${zart}" = rclone_typ ] || [ "${a_art}" = rclone_typ ]; }; } \
        || { [ -n "${rctyp}" ] && [ "${rctyp}" != "${a_rctyp}" ]; }; then
        _auftrag_log "ziel_aendern: Art oder Typ eines rclone_typ-Ziels wechselt nicht"
        _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0
    fi
    # Der Typ muss dem Skript nur bekannt sein, wenn es laeuft (Zugang); Name und
    # Aufbewahrung gehen auch, wenn ein altes Skript den Typ nicht mehr kennt.
    if [ "${zugang}" = 1 ] && [ "${zart:-${a_art}}" = rclone_typ ]; then
        _ziel_rc_pruefen rclone_typ "${rctyp:-${a_rctyp}}" "$(_auftrag_wert "${datei}" vorlage)" "${ziel_loeschen}" \
            || { _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0; }
    elif ! _ziel_rc_pruefen "" "" "$(_auftrag_wert "${datei}" vorlage)" ""; then
        _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0
    fi
    if [ "${ziel_loeschen}" = anbieter ] && [ "${zart:-${a_art}}" != s3 ]; then
        _auftrag_log "ziel_aendern: Löschen durch den Anbieter nur bei S3"
        _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0
    fi

    if _ziel_braucht_wartezeit "${zugang}" "${a_loeschen}" "${loeschen}" "${a_tage}" "${tage}"; then
        ab="$(_ziel_aktiv_ab "$(_auftrag_wert "${datei}" aktiv_ab)")"
        if [ "${zugang}" = 1 ]; then
            [ -f "${_ZI}/scripts/offsite-einrichten.sh" ] || { _auftrag_ergebnis "${uuid}" "${art}" false nicht_moeglich; return 0; }
            _ZIEL_ENV=(); _ZIEL_GEHEIM=()
            if ! _ziel_env_aus_auftrag "${datei}" "${_ZIEL_FELDER_AENDERN}"; then
                _auftrag_ergebnis "${uuid}" "${art}" false eingabe; return 0
            fi
            # --neu erbt Loeschen und Aufbewahrung nicht: aus dem bestehenden Ziel.
            [ -n "${name}" ] || [ -z "${a_name}" ] || _ZIEL_ENV+=("OFFSITE_NAME=${a_name}")
            [ -n "${zart}" ] || [ -z "${a_art}" ] || _ZIEL_ENV+=("OFFSITE_ART=${a_art}")
            [ -n "${rctyp}" ] || [ -z "${a_rctyp}" ] || [ "${a_art}" != rclone_typ ] || _ZIEL_ENV+=("OFFSITE_RC_TYP=${a_rctyp}")
            [ -n "${loeschen}" ] || [ -z "${a_loeschen}" ] || _ZIEL_ENV+=("OFFSITE_LOESCHEN=${a_loeschen}")
            [ -n "${tage}" ] || _ZIEL_ENV+=("OFFSITE_AUFBEWAHRUNG_TAGE=${a_tage}")
            _ziel_einrichten "${_ZI}" "${_ZID}" --neu --crypt-aus-bestand --aktiv-ab "${ab}"
            _ZIEL_ENV=(); _ZIEL_GEHEIM=()
            if [ "${_ZIEL_CODE}" != ok ]; then
                _auftrag_ergebnis "${uuid}" "${art}" false "${_ZIEL_CODE}"; return 0
            fi
            _auftrag_ergebnis "${uuid}" "${art}" true ok "\"aktiv_ab\": \"${ab}\", \"hostkey\": $(_sich_json_opt "${_ZIEL_HOSTKEY}")"
        else
            if [ "${loeschen}" = anbieter ] && [ "${a_loeschen}" != anbieter ]; then
                _ziel_loeschprobe || return 0
            fi
            [ -z "${name}" ] || setzen+=("OFFSITE_NAME=${name}")
            [ -z "${loeschen}" ] || setzen+=("OFFSITE_LOESCHEN=${loeschen}")
            [ -z "${tage}" ] || setzen+=("OFFSITE_AUFBEWAHRUNG_TAGE=${tage}")
            if ! _ziel_env_setzen "${env}" "${_ZDIR}/neu" anlegen "${setzen[@]}" "OFFSITE_AKTIV_AB=${ab}"; then
                _auftrag_log "ziel_aendern: neu/ziel.env nicht geschrieben"
                _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0
            fi
            _auftrag_ergebnis "${uuid}" "${art}" true ok "\"aktiv_ab\": \"${ab}\", \"hostkey\": null"
        fi
        _auftrag_log "ziel_aendern: Änderung an Ziel ${_ZID} wartet bis ${ab}"
        return 0
    fi

    # Sofort: Name, Aufbewahrung hoeher, Modus auf anbieter (erst nach bestandener Loeschprobe).
    if [ "${loeschen}" = anbieter ] && [ "${a_loeschen}" != anbieter ]; then
        _ziel_loeschprobe || return 0
    fi
    [ -z "${name}" ] || setzen+=("OFFSITE_NAME=${name}")
    [ -z "${loeschen}" ] || setzen+=("OFFSITE_LOESCHEN=${loeschen}")
    [ -z "${tage}" ] || setzen+=("OFFSITE_AUFBEWAHRUNG_TAGE=${tage}")
    if ! _ziel_env_setzen "${env}" "${_ZDIR}" "" "${setzen[@]}"; then
        _auftrag_log "ziel_aendern: ziel.env nicht geschrieben"
        _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0
    fi
    _auftrag_ergebnis "${uuid}" "${art}" true ok
    _auftrag_log "ziel_aendern: Ziel ${_ZID} sofort geändert"
    return 0
}

# Loeschprobe gegen das bestehende S3-Ziel (schreibt nichts). 1 = Ergebnis geschrieben.
_ziel_loeschprobe() {
    [ -f "${_ZI}/scripts/offsite-einrichten.sh" ] || { _auftrag_ergebnis "${_AUFTRAG_UUID}" "${_AUFTRAG_ART}" false nicht_moeglich; return 1; }
    _ZIEL_ENV=("OFFSITE_ART=s3" "OFFSITE_LOESCHEN=anbieter"); _ZIEL_GEHEIM=()
    _ziel_einrichten "${_ZI}" "${_ZID}" --nur-loeschprobe
    _ZIEL_ENV=()
    if [ "${_ZIEL_CODE}" != ok ]; then
        _auftrag_log "${_AUFTRAG_ART}: Löschprobe für Ziel ${_ZID} nicht bestanden — Modus bleibt"
        _auftrag_ergebnis "${_AUFTRAG_UUID}" "${_AUFTRAG_ART}" false "${_ZIEL_CODE}"
        return 1
    fi
    return 0
}

# Pausieren/Fortsetzen: auch in neu/ziel.env, sonst hoebe die Aktivierung einer
# wartenden Aenderung die Pause wieder auf.
_ziel_pause() {   # _ziel_pause <auftragsdatei> <1|"">
    local uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}"
    _ziel_start "$1" || return 0
    if [ ! -f "${_ZDIR}/ziel.env" ]; then _auftrag_ergebnis "${uuid}" "${art}" false unbekannt; return 0; fi
    if ! _ziel_env_setzen "${_ZDIR}/ziel.env" "${_ZDIR}" "" "OFFSITE_PAUSIERT=$2"; then
        _auftrag_log "${art}: ziel.env nicht geschrieben"
        _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0
    fi
    if [ -f "${_ZDIR}/neu/ziel.env" ] && ! _ziel_env_setzen "${_ZDIR}/neu/ziel.env" "${_ZDIR}/neu" "" "OFFSITE_PAUSIERT=$2"; then
        _auftrag_log "${art}: neu/ziel.env nicht geschrieben"
        _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0
    fi
    _auftrag_ergebnis "${uuid}" "${art}" true ok
    _auftrag_log "${art}: Ziel ${_ZID}"
    return 0
}
_auftrag_ziel_pausieren() { _ziel_pause "$1" 1; }
_auftrag_ziel_fortsetzen() { _ziel_pause "$1" ""; }

_ziel_loeschen() {   # _ziel_loeschen <verzeichnis> — 0 = weg
    _sich_helfer "${_ZI}" 'rm -rf "$1"; [ ! -e "$1" ]' "$1" </dev/null >/dev/null 2>&1
}

# Entfernen: nur die Konfiguration auf dem Server; am Ziel wird nichts geloescht.
# offsite-<id>.json bleibt bis zum naechsten Rahmenlauf (offsite.sh raeumt ihn weg).
_auftrag_ziel_entfernen() {
    local uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}"
    _ziel_start "$1" || return 0
    if [ ! -e "${_ZDIR}" ]; then _auftrag_ergebnis "${uuid}" "${art}" false unbekannt; return 0; fi
    if ! _ziel_loeschen "${_ZDIR}"; then
        _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0
    fi
    _auftrag_ergebnis "${uuid}" "${art}" true ok
    _auftrag_log "ziel_entfernen: Ziel ${_ZID} entfernt"
    return 0
}

# Abbrechen: eine wartende Aenderung (neu/) verwerfen, sonst ein noch wartendes Ziel
# ganz. Gewartet wird gegen den Eingang des Auftrags, nicht gegen die Ausfuehrung: ein
# Abbruch kurz vor Ablauf der Frist greift auch, wenn die Runde ihn erst danach liest.
_auftrag_ziel_abbrechen() {
    local uuid="${_AUFTRAG_UUID}" art="${_AUFTRAG_ART}" ab eingang
    _ziel_start "$1" || return 0
    if [ -e "${_ZDIR}/neu" ]; then
        if ! _ziel_loeschen "${_ZDIR}/neu"; then _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0; fi
        _auftrag_ergebnis "${uuid}" "${art}" true ok
        _auftrag_log "ziel_abbrechen: wartende Änderung an Ziel ${_ZID} verworfen"
        return 0
    fi
    if [ ! -f "${_ZDIR}/ziel.env" ]; then _auftrag_ergebnis "${uuid}" "${art}" false unbekannt; return 0; fi
    eingang=""
    case "${_AUFTRAG_EINGANG}" in ''|*[!0-9]*) ;; *) eingang="$(date -u -d "@${_AUFTRAG_EINGANG}" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || true)" ;; esac
    ab="$(_ziel_env_wert "${_ZDIR}/ziel.env" OFFSITE_AKTIV_AB)"
    if [ -z "${ab}" ] || _ab_faellig "${ab}" "${eingang}"; then
        _auftrag_ergebnis "${uuid}" "${art}" false schon_aktiv; return 0
    fi
    if ! _ziel_loeschen "${_ZDIR}"; then _auftrag_ergebnis "${uuid}" "${art}" false intern; return 0; fi
    _auftrag_ergebnis "${uuid}" "${art}" true ok
    _auftrag_log "ziel_abbrechen: wartendes Ziel ${_ZID} verworfen"
    return 0
}
