#!/usr/bin/env bash
#
# ConvoyPlan — Kopie außer Haus: lädt fertige Instanzsicherungen verschlüsselt
# (rclone crypt) an ein Ziel außerhalb des Servers.
#
# Aufruf:  scripts/offsite.sh   (ohne Argumente = Rahmen: alle Ziele nacheinander; von
#          backup.sh nach einer Sicherung oder vom Updater auf „Jetzt hochladen“)
#
# Env: BACKUP_DIR, OFFSITE_AUSLOESER (zeitplan|portal|…, nur für den Status),
#      OFFSITE_KONFIG_DIR (Vorgabe <Installation>/offsite),
#      OFFSITE_ZIEL_ID, OFFSITE_RAHMEN (Einzellauf, siehe unten),
#      RCLONE (Testhaken: Befehl statt `docker run … rclone/rclone`)
#
# Konfiguration nur auf dem Server, nie in BACKUP_DIR; je Ziel ein Ordner
#   <OFFSITE_KONFIG_DIR>/ziele/<id>/   (id: ^[a-z0-9-]{1,32}$)  — Marke: offsite/ziele
#     rclone.conf   Ziel-Remote und crypt-Remote convoyplan-offsite
#     ziel.env      OFFSITE_NAME, OFFSITE_ART (s3|webdav|sftp|onedrive|rclone|rclone_typ),
#                   OFFSITE_LOESCHEN=anbieter|server, OFFSITE_AUFBEWAHRUNG_TAGE (Vorgabe 30),
#                   OFFSITE_PAUSIERT (1 = übersprungen), OFFSITE_AKTIV_AB (UTC ISO, leer =
#                   sofort; später = „wartend“), OFFSITE_ANGELEGT_VON, optional OFFSITE_HOSTKEY
#     neu/          wartende Änderung — wird hier nie gelesen
# Alte Ablage <OFFSITE_KONFIG_DIR>/offsite.env + rclone.conf gilt als Ziel „standard“,
# solange ziele/standard/ fehlt. Ohne Ziel ist nichts eingerichtet: nicht_eingerichtet, Exit 0.
#
# Rahmen (ohne OFFSITE_ZIEL_ID): Sperre, Laufmarke, je Ziel in Namensreihenfolge ein
# Kindprozess dieses Skripts als Einzellauf (OFFSITE_RAHMEN=1 OFFSITE_ZIEL_ID=… OFFSITE_KONFIG_DIR=<Zielordner>).
# Ein gescheitertes Ziel hält die anderen nicht auf. Pausierte und wartende werden
# übersprungen. Statusdateien unbekannter Ziele (offsite-<id>.json) werden gelöscht.
# Exit Rahmen: 0 alle ok oder keins, 1 mindestens eines gescheitert, 75 Sperre gehalten.
# Einzellauf mit OFFSITE_ZIEL_ID ohne OFFSITE_RAHMEN: eigene Sperre und Laufmarke.
# Pausierte und wartende Ziele überspringt auch der Einzellauf (Exit 0, Status unberührt).
#
# An die Wurzel von BACKUP_DIR (Rechte 644, gespiegelt vom Updater):
#   .offsite.lock    Sperre — läuft schon ein Upload, Exit 75 ohne Änderung
#   .offsite-laeuft  {"beginn","ausloeser","pid"}, solange einer läuft
#   offsite-<id>.json  je Ziel {"ergebnis":"ok"|"fehler"|"nicht_eingerichtet","beginn","ende",
#                     "ordner_neu","bytes_neu","modus","aufbewahrung_tage","anbieter",
#                     "meldung","ausloeser","letzte_erfolgreiche"}
#                    letzte_erfolgreiche: bei ok das ende dieses Laufs, sonst der Wert der
#                    vorigen Datei (nur UTC-Zeit, sonst null) — so bleibt die letzte
#                    gelungene Übertragung nach einem Fehler sichtbar.
#   offsite.json     EINE Zeile (der Updater bettet sie roh ein):
#                    {"ergebnis","beginn","ende","ausloeser","ziele":[{"id","name","art","modus",
#                     "aufbewahrung_tage","status":"aktiv"|"pausiert"|"wartend","pausiert",
#                     "aktiv_ab","ergebnis","beginn","ende","ordner_neu","bytes_neu","anbieter",
#                     "meldung","letzte_erfolgreiche"}]} — Ergebnisfelder aus offsite-<id>.json,
#                    bei übersprungenen der letzte Stand.
# Kein Remote-Name, Bucket, Pfad, Token oder Passwort im Status: „anbieter“ ist nur
# der Typ des Ziel-Remotes (s3, onedrive, …), „meldung“ ein fester Text je Schritt.
# Die Ausgabe von rclone geht nur ins Protokoll (stdout/stderr des Aufrufers).
#
# Hochgeladen werden vollständige Ordner (mit status.json), deren beginn jünger
# als OFFSITE_AUFBEWAHRUNG_TAGE ist und die auf dem Ziel nicht vollständig liegen.
# status.json geht als letzte Datei hinaus; ein Ordner auf dem Ziel ohne sie
# (abgebrochener Upload) wird nachgeholt, rclone überspringt Vorhandenes.
# Modus server: danach `rclone delete --min-age <N>d` und `rmdirs`. Modus
# anbieter: der Server löscht nie (Object Lock, Lifecycle-Regel im Bucket).
#
# Exit Einzellauf: 0 ok oder nicht eingerichtet, 75 Sperre gehalten, 1 Fehler.
#
# Läuft auf dem Host (GNU coreutils) und im Updater-Container (busybox, root,
# Docker-Socket, Installation unter demselben absoluten Pfad): nur Optionen, die
# beide kennen (du -sk, date -u -d @…, flock -n), JSON ohne jq.
set -euo pipefail

# rclone als Wegwerf-Container, per Tag und Digest festgelegt (Index-Digest von
# Docker Hub, gilt für alle Architekturen). Heben: Tag und Digest zusammen.
RCLONE_IMAGE="rclone/rclone:1.76.0@sha256:7cbeec24a44f206067597c0368be4de90ae19a64d5113c7d1938bd737a81e466"
# Name des crypt-Remotes in rclone.conf; alles geht über ihn, nie am Ziel vorbei.
CRYPT_REMOTE="convoyplan-offsite"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

# ── Hilfen (wie in backup.sh; offsite.sh läuft eigenständig) ────────────────

_json_str() {
    local LC_ALL=C s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//$'\n'/\\n}"
    s="${s//$'\t'/\\t}"
    s="${s//$'\r'/\\r}"
    s="${s//[$'\001'-$'\037'$'\177']/}"
    printf '"%s"' "$s"
}
_json_str_oder_null() {
    if [ -n "$1" ]; then _json_str "$1"; else printf 'null'; fi
}
_jetzt() { date -u +%Y-%m-%dT%H:%M:%SZ; }
_groesse_bytes() {
    local kb
    kb="$(du -sk "$1" 2>/dev/null | cut -f1)" || kb=0
    case "$kb" in ''|*[!0-9]*) kb=0 ;; esac
    echo $((kb * 1024))
}
_status_schreiben() {
    local ziel="$1" tmp
    tmp="$(dirname "$ziel")/.$(basename "$ziel").tmp"
    cat > "$tmp"
    chmod 644 "$tmp"
    mv -f "$tmp" "$ziel"
}
# 0 = UTC-Zeitpunkt in der Form, die sich als Text vergleichen lässt.
_ist_utc() {
    case "$1" in
        [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z) return 0 ;;
    esac
    return 1
}
_status_zeit() {
    local wert
    [ -f "$1" ] || return 0
    wert="$(sed -n "s/.*\"$2\": *\"\([^\"]*\)\".*/\1/p" "$1" 2>/dev/null | head -n 1)"
    ! _ist_utc "$wert" || echo "$wert"
}
# Portal-Arten; eine andere in ziel.env ist ein Fehler des Ziels, kein Upload.
_art_gueltig() {
    case "$1" in s3|rclone|webdav|sftp|onedrive|rclone_typ) return 0 ;; esac
    return 1
}

# KEY=value aus ziel.env bzw. offsite.env (Datei als zweites Argument, sonst ENV_DATEI),
# ohne die Datei auszuführen; Anführungszeichen weg.
_env_wert() {
    sed -n "s/^$1=//p" "${2:-$ENV_DATEI}" 2>/dev/null | tail -n 1 | tr -d "\"'\r"
}

# Wert eines Schlüssels in einem Abschnitt der rclone.conf (INI); leer, wenn er fehlt.
_konf_wert() {
    awk -v abschnitt="[$1]" -v schluessel="$2" '
        /^[ \t]*\[/ { z = $0; gsub(/[ \t]/, "", z); drin = (z == abschnitt); next }
        drin {
            i = index($0, "="); if (i == 0) next
            k = substr($0, 1, i - 1); gsub(/^[ \t]+|[ \t]+$/, "", k)
            if (k != schluessel) next
            v = substr($0, i + 1); gsub(/^[ \t]+|[ \t\r]+$/, "", v)
            print v; exit
        }' "$KONFIG_DIR/rclone.conf" 2>/dev/null || true
}

# Typ des Ziel-Remotes unter dem crypt-Remote — nur der Typ, nie Name oder Pfad.
# remote = <name>:<pfad> → type des Abschnitts <name>; ohne „:“ ein lokaler Pfad.
_anbieter() {
    local remote name typ
    remote="$(_konf_wert "$CRYPT_REMOTE" remote)"
    [ -n "$remote" ] || return 0
    case "$remote" in
        *:*) name="${remote%%:*}" ;;
        *) echo local; return 0 ;;
    esac
    [ -n "$name" ] || return 0
    typ="$(_konf_wert "$name" type)"
    case "$typ" in
        ''|*[!a-z0-9_-]*) ;;
        *) echo "$typ" ;;
    esac
}

# rclone aufrufen: im Container. Die Sicherungen nur lesend; die Konfiguration
# beschreibbar, weil rclone erneuerte OAuth-Token (OneDrive u. a.) in die
# rclone.conf zurückschreibt — nur lesend verfiele der Zugang nach etwa 90 Tagen.
_rclone() {
    if [ -n "${RCLONE:-}" ]; then
        # shellcheck disable=SC2086  # Testhaken: Befehl samt Argumenten
        $RCLONE "$@"
    else
        docker run --rm \
            -v "$KONFIG_DIR":/config/rclone:rw \
            -v "$BACKUP_DIR":/data:ro \
            -e RCLONE_CONFIG=/config/rclone/rclone.conf \
            "$RCLONE_IMAGE" "$@"
    fi
}

# Sperre wie backup.sh, aber eigene Datei: ein Upload darf neben einer Sicherung laufen.
SPERRE_DIR=""
_sperren() {
    : >> "$BACKUP_DIR/.offsite.lock"
    chmod 644 "$BACKUP_DIR/.offsite.lock"
    if command -v flock >/dev/null 2>&1; then
        exec 8>>"$BACKUP_DIR/.offsite.lock"
        flock -n 8 || return 1
        return 0
    fi
    local halter
    if ! mkdir "$BACKUP_DIR/.offsite.lock.d" 2>/dev/null; then
        halter="$(cat "$BACKUP_DIR/.offsite.lock.d/pid" 2>/dev/null || true)"
        case "$halter" in ''|*[!0-9]*) halter="" ;; esac
        if [ -n "$halter" ] && kill -0 "$halter" 2>/dev/null; then
            return 1
        fi
        echo "[offsite] verwaiste Sperre (PID ${halter:-?}) wird übernommen"
        rm -rf "$BACKUP_DIR/.offsite.lock.d"
        mkdir "$BACKUP_DIR/.offsite.lock.d" 2>/dev/null || return 1
    fi
    echo $$ > "$BACKUP_DIR/.offsite.lock.d/pid"
    SPERRE_DIR="$BACKUP_DIR/.offsite.lock.d"
}

_status() {   # _status <ergebnis> — schreibt offsite-<id>.json aus den Laufvariablen
    local tage ende letzte
    case "$TAGE" in ''|*[!0-9]*) tage=null ;; *) tage="$TAGE" ;; esac
    ende="$(_jetzt)"
    if [ "$1" = ok ]; then
        letzte="$ende"
    else
        letzte="$(_status_zeit "$STATUS_DATEI" letzte_erfolgreiche)"
    fi
    if [ -n "$letzte" ]; then letzte="\"$letzte\""; else letzte=null; fi
    printf '{"ergebnis": "%s", "beginn": "%s", "ende": "%s", "ordner_neu": %s, "bytes_neu": %s, "modus": %s, "aufbewahrung_tage": %s, "anbieter": %s, "meldung": %s, "ausloeser": %s, "letzte_erfolgreiche": %s}\n' \
        "$1" "$BEGINN" "$ende" "$ORDNER_NEU" "$BYTES_NEU" "$(_json_str_oder_null "$MODUS")" \
        "$tage" "$(_json_str_oder_null "$ANBIETER")" "$(_json_str_oder_null "$MELDUNG")" \
        "$(_json_str "$AUSLOESER")" "$letzte" \
        | _status_schreiben "$STATUS_DATEI"
}

# Ende jedes Laufs nach erworbener Sperre, auch bei Abbruch (set -e, Signal).
_abschluss() {
    local rc=$? ergebnis=ok
    set +e
    if [ "$rc" -ne 0 ] || [ "$FERTIG" != 1 ]; then
        ergebnis=fehler
        [ -n "$MELDUNG" ] || MELDUNG="$SCHRITT gescheitert"
        echo "[offsite] FEHLER: $MELDUNG" >&2
    fi
    _status "$ergebnis"
    # rclone schreibt die Datei beim Erneuern eines Tokens neu; sie bleibt 600.
    # Im Updater ist die Installation nur lesend gemountet: dort scheitert chmod still.
    [ ! -f "$KONFIG_DIR/rclone.conf" ] || chmod 600 "$KONFIG_DIR/rclone.conf" 2>/dev/null || true
    if [ -z "${OFFSITE_RAHMEN:-}" ]; then
        rm -f "$BACKUP_DIR/.offsite-laeuft"
        [ -z "$SPERRE_DIR" ] || rm -rf "$SPERRE_DIR"
    fi
    [ "$ergebnis" = ok ] || [ "$rc" -ne 0 ] || rc=1
    exit "$rc"
}

_fehler() {   # _fehler <meldung> — fester Text, nie die Ausgabe von rclone
    MELDUNG="$1"
    exit 1
}

# ── Ein Ziel (Einzellauf) ───────────────────────────────────────────────────

_ein_ziel() {
    case "$ZIEL_ID" in
        ''|*[!a-z0-9-]*) echo "[offsite] ungültige Ziel-Kennung" >&2; exit 2 ;;
    esac
    [ "${#ZIEL_ID}" -le 32 ] || { echo "[offsite] ungültige Ziel-Kennung" >&2; exit 2; }
    STATUS_DATEI="$BACKUP_DIR/offsite-$ZIEL_ID.json"
    ENV_DATEI="$KONFIG_DIR/ziel.env"
    [ -f "$ENV_DATEI" ] || ENV_DATEI="$KONFIG_DIR/offsite.env"

    # Pausiert oder wartend (OFFSITE_AKTIV_AB in der Zukunft oder kein UTC-Zeitpunkt):
    # nichts tun, auch ohne Rahmen — sonst umginge ein Einzellauf die 24 h der Bremse.
    # Dieselbe Regel wie in _rahmen; Status und Sperre bleiben unberührt.
    if [ -f "$ENV_DATEI" ]; then
        local aktiv_ab
        aktiv_ab="$(_env_wert OFFSITE_AKTIV_AB)"
        if [ "$(_env_wert OFFSITE_PAUSIERT)" = 1 ]; then
            echo "[offsite] Ziel $ZIEL_ID ist pausiert — nichts hochgeladen"
            exit 0
        fi
        if [ -n "$aktiv_ab" ] && { ! _ist_utc "$aktiv_ab" || [[ "$(_jetzt)" < "$aktiv_ab" ]]; }; then
            echo "[offsite] Ziel $ZIEL_ID wartet bis $aktiv_ab — nichts hochgeladen"
            exit 0
        fi
    fi

    if [ -z "${OFFSITE_RAHMEN:-}" ] && ! _sperren; then
        echo "[offsite] Ein Upload läuft bereits — dieser Lauf endet ohne Änderung." >&2
        exit 75   # EX_TEMPFAIL; Status und .offsite-laeuft gehören dem laufenden
    fi

    BEGINN="$(_jetzt)"
    ORDNER_NEU=0
    BYTES_NEU=0
    MODUS=""
    TAGE=""
    ANBIETER=""
    MELDUNG=""
    FERTIG=0
    SCHRITT="Vorbereitung"

    if [ ! -f "$ENV_DATEI" ]; then
        echo "[offsite] Ziel $ZIEL_ID nicht eingerichtet ($ENV_DATEI fehlt)"
        MELDUNG="Keine Kopie außer Haus eingerichtet"
        _status nicht_eingerichtet
        [ -n "${OFFSITE_RAHMEN:-}" ] || [ -z "$SPERRE_DIR" ] || rm -rf "$SPERRE_DIR"
        exit 0
    fi

    trap _abschluss EXIT
    trap 'exit 143' TERM
    trap 'exit 130' INT
    if [ -z "${OFFSITE_RAHMEN:-}" ]; then
        printf '{"beginn": "%s", "ausloeser": %s, "pid": %s}\n' "$BEGINN" "$(_json_str "$AUSLOESER")" "$$" \
            | _status_schreiben "$BACKUP_DIR/.offsite-laeuft"
    fi

    SCHRITT="Prüfung der Einrichtung"
    MODUS="$(_env_wert OFFSITE_LOESCHEN)"
    case "$MODUS" in
        anbieter|server) ;;
        *) MODUS=""; _fehler "ziel.env: OFFSITE_LOESCHEN muss anbieter oder server sein" ;;
    esac
    TAGE="$(_env_wert OFFSITE_AUFBEWAHRUNG_TAGE)"; TAGE="${TAGE:-30}"
    case "$TAGE" in
        ''|*[!0-9]*|0*) TAGE=""; _fehler "ziel.env: OFFSITE_AUFBEWAHRUNG_TAGE muss eine Zahl über 0 sein" ;;
    esac
    # Die alte Ablage (offsite.env) kennt keine Art; in ziel.env ist sie Pflicht.
    ART="$(_env_wert OFFSITE_ART)"
    if [ -n "$ART" ] || [ "$(basename "$ENV_DATEI")" = ziel.env ]; then
        _art_gueltig "$ART" || _fehler "ziel.env: OFFSITE_ART ist unbekannt"
    fi
    [ -f "$KONFIG_DIR/rclone.conf" ] || _fehler "rclone.conf fehlt"
    ANBIETER="$(_anbieter)"

    # Grenze als UTC-Zeitpunkt: ISO-Zeiten in UTC lassen sich als Text vergleichen.
    GRENZE="$(date -u -d "@$(( $(date +%s) - TAGE * 86400 ))" +%Y-%m-%dT%H:%M:%SZ)"

    SCHRITT="Abfrage des Ziels"
    echo "[offsite] Modus $MODUS, Aufbewahrung $TAGE Tage, Ziel vom Typ ${ANBIETER:-unbekannt}"
    # Vollständig auf dem Ziel = <ordner>/status.json liegt dort.
    # Exit 3 = Verzeichnis fehlt: beim ersten Lauf gegen ein Ziel mit Ordnern
    # (OneDrive, SFTP, lokal) gibt es die Wurzel des crypt-Remotes noch nicht. Das
    # Ziel gilt dann als leer; angelegt wird nichts, das tut copy selbst.
    LSF_RC=0
    VORHANDEN="$(_rclone lsf --files-only --recursive --max-depth 2 --include "/*/status.json" "$CRYPT_REMOTE:")" \
        || LSF_RC=$?
    case "$LSF_RC" in
        0) ;;
        3) echo "[offsite] Ziel noch leer (Verzeichnis fehlt)"; VORHANDEN="" ;;
        *) _fehler "Ziel nicht erreichbar" ;;
    esac

    for d in "$BACKUP_DIR"/20*/; do
        [ -d "$d" ] || continue
        name="$(basename "$d")"
        case "$name" in *[!0-9A-Za-z._-]*) continue ;; esac
        if [ ! -f "$d/status.json" ]; then
            echo "[offsite] $name: unvollständig, bleibt lokal"
            continue
        fi
        beginn="$(_status_zeit "$d/status.json" beginn)"
        if [ -z "$beginn" ] || [[ "$beginn" < "$GRENZE" ]]; then
            echo "[offsite] $name: älter als $TAGE Tage oder ohne Zeit, wird nicht geladen"
            continue
        fi
        if printf '%s\n' "$VORHANDEN" | grep -Fxq "$name/status.json"; then
            continue
        fi
        echo "[offsite] lade $name hoch…"
        # Erst alles außer status.json, dann status.json: sie belegt auf dem Ziel,
        # dass der Ordner vollständig ist.
        if ! _rclone copy "/data/$name" "$CRYPT_REMOTE:$name" --exclude /status.json \
            || ! _rclone copy "/data/$name" "$CRYPT_REMOTE:$name" --include /status.json; then
            _fehler "Upload von $name gescheitert"
        fi
        ORDNER_NEU=$((ORDNER_NEU + 1))
        # Größe des lokalen Ordners (du -sk), nicht die übertragenen Bytes.
        BYTES_NEU=$((BYTES_NEU + $(_groesse_bytes "$d")))
    done

    if [ "$MODUS" = server ]; then
        SCHRITT="Aufräumen auf dem Ziel"
        echo "[offsite] lösche auf dem Ziel, was älter als $TAGE Tage ist…"
        _rclone delete "$CRYPT_REMOTE:" --min-age "${TAGE}d" || _fehler "Aufräumen auf dem Ziel gescheitert"
        _rclone rmdirs "$CRYPT_REMOTE:" --leave-root || _fehler "Aufräumen auf dem Ziel gescheitert"
    fi

    FERTIG=1
    echo "[offsite] fertig — $ORDNER_NEU Ordner, $BYTES_NEU Bytes hochgeladen"
}

# ── Rahmen: alle Ziele nacheinander ─────────────────────────────────────────

# Ein Feld aus einer einzeiligen Statusdatei: Text (in Anführungszeichen) oder Zahl.
_status_feld() {   # _status_feld <datei> <feld>
    [ -f "$1" ] || return 0
    sed -n -e "s/.*\"$2\": *\"\([^\"]*\)\".*/\1/p" -e "s/.*\"$2\": *\([0-9][0-9]*\)[,}].*/\1/p" "$1" 2>/dev/null | head -n 1
}
_json_zahl_oder_null() {
    case "$1" in ''|*[!0-9]*) printf 'null' ;; *) printf '%s' "$1" ;; esac
}

# Ziele ausgeben: <id><TAB><Ordner>, nach Namen sortiert. Altablage = „standard“.
_ziele_auflisten() {
    local d id
    {
        if [ ! -d "$KONFIG_DIR/ziele/standard" ] && [ -f "$KONFIG_DIR/offsite.env" ]; then
            printf 'standard\t%s\n' "$KONFIG_DIR"
        fi
        for d in "$KONFIG_DIR"/ziele/*/; do
            [ -f "${d}ziel.env" ] || continue
            d="${d%/}"; id="$(basename "$d")"
            case "$id" in ''|*[!a-z0-9-]*) continue ;; esac
            [ "${#id}" -le 32 ] || continue
            printf '%s\t%s\n' "$id" "$d"
        done
    } | LC_ALL=C sort
}

# Ein Eintrag der Zusammenfassung (ohne Komma): Konfiguration aus <ordner>, Stand
# aus offsite-<id>.json.
_ziel_eintrag() {   # _ziel_eintrag <id> <ordner> <status>
    local id="$1" dir="$2" status="$3" datei st name art modus tage aktiv_ab pausiert=false
    datei="$dir/ziel.env"
    [ -f "$datei" ] || datei="$dir/offsite.env"
    st="$BACKUP_DIR/offsite-$id.json"
    name="$(_env_wert OFFSITE_NAME "$datei")"; [ -n "$name" ] || name="$id"
    art="$(_env_wert OFFSITE_ART "$datei")"
    if [ -n "$art" ]; then
        _art_gueltig "$art" || art=""
    elif [ "$(basename "$datei")" = offsite.env ]; then
        # Altablage ohne Portal-Art: s3 bleibt s3, alles andere ist ein rclone-Ziel.
        art="$(KONFIG_DIR="$dir" _anbieter)"
        case "$art" in s3) ;; *) art=rclone ;; esac
    fi
    modus="$(_env_wert OFFSITE_LOESCHEN "$datei")"
    tage="$(_env_wert OFFSITE_AUFBEWAHRUNG_TAGE "$datei")"; tage="${tage:-30}"
    aktiv_ab="$(_env_wert OFFSITE_AKTIV_AB "$datei")"
    [ "$status" != pausiert ] || pausiert=true
    printf '{"id": %s, "name": %s, "art": %s, "modus": %s, "aufbewahrung_tage": %s, "status": "%s", "pausiert": %s, "aktiv_ab": %s, "ergebnis": %s, "beginn": %s, "ende": %s, "ordner_neu": %s, "bytes_neu": %s, "anbieter": %s, "meldung": %s, "letzte_erfolgreiche": %s}' \
        "$(_json_str "$id")" "$(_json_str "$name")" "$(_json_str_oder_null "$art")" \
        "$(_json_str_oder_null "$modus")" "$(_json_zahl_oder_null "$tage")" "$status" "$pausiert" \
        "$(_json_str_oder_null "$aktiv_ab")" \
        "$(_json_str_oder_null "$(_status_feld "$st" ergebnis)")" \
        "$(_json_str_oder_null "$(_status_feld "$st" beginn)")" \
        "$(_json_str_oder_null "$(_status_feld "$st" ende)")" \
        "$(_json_zahl_oder_null "$(_status_feld "$st" ordner_neu)")" \
        "$(_json_zahl_oder_null "$(_status_feld "$st" bytes_neu)")" \
        "$(_json_str_oder_null "$(_status_feld "$st" anbieter)")" \
        "$(_json_str_oder_null "$(_status_feld "$st" meldung)")" \
        "$(_json_str_oder_null "$(_status_feld "$st" letzte_erfolgreiche)")"
}

# offsite.json: eine Zeile.
_zusammenfassung_schreiben() {   # _zusammenfassung_schreiben <ergebnis> <ziele-json>
    printf '{"ergebnis": "%s", "beginn": "%s", "ende": "%s", "ausloeser": %s, "ziele": [%s]}\n' \
        "$1" "$BEGINN" "$(_jetzt)" "$(_json_str "$AUSLOESER")" "$2" \
        | _status_schreiben "$BACKUP_DIR/offsite.json"
}

# 1 = das Kind dieses Laufs hat keinen Stand geschrieben (hart beendet, z. B. SIGKILL
# oder OOM): Dann steht dort ein Fehler, nicht der Stand eines früheren Laufs.
_kind_pruefen() {   # _kind_pruefen <id> <env-datei>
    local st="$BACKUP_DIR/offsite-$1.json" b
    b="$(_status_zeit "$st" beginn)"
    if [ -n "$b" ] && ! [[ "$b" < "$BEGINN" ]]; then return 0; fi
    echo "[offsite] Ziel $1: Lauf ohne Stand beendet" >&2
    (
        STATUS_DATEI="$st"; ORDNER_NEU=0; BYTES_NEU=0; ANBIETER=""
        MODUS="$(_env_wert OFFSITE_LOESCHEN "$2")"
        case "$MODUS" in anbieter|server) ;; *) MODUS="" ;; esac
        TAGE="$(_env_wert OFFSITE_AUFBEWAHRUNG_TAGE "$2")"
        MELDUNG="Upload des Ziels abgebrochen"
        _status fehler
    )
    return 1
}

_rahmen_ende() {
    rm -f "$BACKUP_DIR/.offsite-laeuft"
    [ -z "$SPERRE_DIR" ] || rm -rf "$SPERRE_DIR"
}

_rahmen() {
    local id dir datei status aktiv_ab liste eintraege="" rc gesamt=ok f
    if ! _sperren; then
        echo "[offsite] Ein Upload läuft bereits — dieser Lauf endet ohne Änderung." >&2
        exit 75   # EX_TEMPFAIL; offsite.json und .offsite-laeuft gehören dem laufenden
    fi
    BEGINN="$(_jetzt)"
    trap _rahmen_ende EXIT
    trap 'exit 143' TERM
    trap 'exit 130' INT

    liste="$(_ziele_auflisten)"
    for f in "$BACKUP_DIR"/offsite-*.json; do
        [ -f "$f" ] || continue
        id="$(basename "$f" .json)"; id="${id#offsite-}"
        if ! printf '%s\n' "$liste" | cut -f1 | grep -Fxq -- "$id"; then
            echo "[offsite] Statusdatei eines unbekannten Ziels entfernt"
            rm -f "$f"
        fi
    done
    if [ -z "$liste" ]; then
        echo "[offsite] keine Kopie außer Haus eingerichtet ($KONFIG_DIR/ziele leer)"
        _zusammenfassung_schreiben nicht_eingerichtet ""
        return 0
    fi
    printf '{"beginn": "%s", "ausloeser": %s, "pid": %s}\n' "$BEGINN" "$(_json_str "$AUSLOESER")" "$$" \
        | _status_schreiben "$BACKUP_DIR/.offsite-laeuft"

    while IFS="$(printf '\t')" read -r id dir; do
        [ -n "$id" ] || continue
        datei="$dir/ziel.env"; [ -f "$datei" ] || datei="$dir/offsite.env"
        aktiv_ab="$(_env_wert OFFSITE_AKTIV_AB "$datei")"
        if [ "$(_env_wert OFFSITE_PAUSIERT "$datei")" = 1 ]; then
            status=pausiert
            echo "[offsite] Ziel $id ist pausiert"
        elif [ -n "$aktiv_ab" ] && { ! _ist_utc "$aktiv_ab" || [[ "$BEGINN" < "$aktiv_ab" ]]; }; then
            # Kein UTC-Zeitpunkt: wartet (fail closed), wie im Updater-Spiegel.
            status=wartend
            echo "[offsite] Ziel $id wartet bis $aktiv_ab"
        else
            status=aktiv
            echo "[offsite] Ziel $id"
            rc=0
            env BACKUP_DIR="$BACKUP_DIR" OFFSITE_AUSLOESER="$AUSLOESER" OFFSITE_RAHMEN=1 \
                OFFSITE_ZIEL_ID="$id" OFFSITE_KONFIG_DIR="$dir" bash "${BASH_SOURCE[0]}" || rc=$?
            [ "$rc" -eq 0 ] || gesamt=fehler
            _kind_pruefen "$id" "$datei" || gesamt=fehler
        fi
        eintraege="${eintraege:+$eintraege, }$(_ziel_eintrag "$id" "$dir" "$status")"
    done <<< "$liste"
    _zusammenfassung_schreiben "$gesamt" "$eintraege"
    [ "$gesamt" = ok ] || return 1
}

# ── Ablauf ──────────────────────────────────────────────────────────────────

BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
KONFIG_DIR="${OFFSITE_KONFIG_DIR:-$ROOT_DIR/offsite}"
AUSLOESER="${OFFSITE_AUSLOESER:-zeitplan}"
ZIEL_ID="${OFFSITE_ZIEL_ID:-}"
STATUS_DATEI=""
ENV_DATEI=""

mkdir -p "$BACKUP_DIR"
if [ -n "$ZIEL_ID" ]; then
    _ein_ziel
else
    _rahmen
fi
