#!/usr/bin/env bash
#
# ConvoyPlan — Kopie außer Haus einrichten (einmal, auf dem Server).
#
# Legt <Installation>/offsite/ziele/<id>/ an (Verzeichnisse 700), je Ziel:
#   rclone.conf  (600)  Ziel-Remote convoyplan-ziel und crypt-Remote
#                       convoyplan-offsite darüber, Passwort und Salt über
#                       `rclone obscure` verschleiert
#   ziel.env     (600)  OFFSITE_NAME, OFFSITE_ART, OFFSITE_LOESCHEN=anbieter|server,
#                       OFFSITE_AUFBEWAHRUNG_TAGE, OFFSITE_PAUSIERT, OFFSITE_AKTIV_AB,
#                       OFFSITE_ANGELEGT_VON, OFFSITE_VORLAGE, bei rclone_typ OFFSITE_RC_TYP
#                       (Felder wie scripts/offsite.sh sie liest)
# Mit --neu entsteht dasselbe unter ziele/<id>/neu/ (wartende Änderung eines
# bestehenden Ziels; offsite.sh liest neu/ nie). Die alte Ablage
# (offsite/rclone.conf + offsite.env) wird beim Aufruf nach ziele/standard/ verschoben.
# Nie etwas in BACKUP_DIR: die Schlüssel gehören nicht in die Sicherung.
#
# Vor dem Speichern beweist es, dass das Ziel taugt: eine kleine Datei hoch und
# wieder herunter, und bei „anbieter“ die Löschprobe — das endgültige Löschen
# genau der hochgeladenen Version muss der Anbieter ablehnen (Object Lock mit
# Standard-Sperrfrist am Bucket). Gelingt es, wird nichts gespeichert.
# Erst ziel.env macht die Einrichtung wirksam (scripts/offsite.sh).
#
# rclone läuft als Wegwerf-Container mit dem Image, das scripts/offsite.sh
# festlegt (eine Stelle für Tag und Digest).
#
# Das Skript lässt sich mit OFFSITE_EINRICHTEN_LIB=1 als Bibliothek laden, ohne
# dass es etwas tut — so prüft scripts/tests/test_offsite_einrichten.sh es.
# Testhaken: RCLONE (Befehl statt docker run), OFFSITE_TTY (statt des Terminals),
# OFFSITE_KONFIG_DIR (das Ziel-Verzeichnis selbst statt <Installation>/offsite/ziele/<id>),
# SSH_KEYSCAN und SSH_KEYGEN (Befehle statt ssh-keyscan und ssh-keygen).
#
# Arten: s3, rclone (fertige Remote-Konfiguration), webdav, sftp, onedrive und rclone_typ
# (ein Ziel aus der Positivliste RC-REGISTER, Werte nur über OFFSITE_RC_*). Nur s3 kennt
# „anbieter“ (Object Lock); alle anderen löschen selbst („server“). Bei sftp liegt der
# Host-Key neben der rclone.conf (known_hosts, 600) und sein Fingerabdruck steht als
# OFFSITE_HOSTKEY in ziel.env. --nur-loeschprobe wiederholt nur die Löschprobe gegen ein
# bestehendes S3-Ziel und schreibt nichts.
#
# Meldungsdatei (--meldung-datei): genau ein Code je Lauf, eine Zeile, nie ein Wert:
#   ok eingabe vorhanden ziel_unlesbar ziel_belegt crypt_passt_nicht probe
#   loeschprobe_keine_sperre loeschprobe_unschluessig hostkey rclone_image
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Namen in rclone.conf; offsite.sh geht nur über das crypt-Remote.
ZIEL_REMOTE="convoyplan-ziel"
CRYPT_REMOTE="convoyplan-offsite"

# ── Positivliste der Art rclone_typ ──────────────────────────────────────────
# Was hier nicht steht, kommt nicht in die rclone.conf — keine Option, die einen
# Befehl ausführt oder eine Datei auf dem Host liest (ssh, *_command, key_file,
# service_account_file, ca_cert …). Der Block ist ein Vertrag: der Updater liest
# Spalte 1 (`--typen` ohne Ausführen), backend/tests/test_offsite_register.py
# vergleicht ihn mit dem Register des Backends. Registerzeilen haben genau sechs
# Felder, getrennt durch |:
#   typ|backend|option|muster|verschleiern(0/1)|pflicht(0/1)
#   typ|backend|option|=wert|0|0        feste Option, nie aus dem Auftrag
#   typ|backend|@basis|muster|0|1       Ordner am Ziel (OFFSITE_RC_BASIS)
# muster ist ein ERE ohne | und ohne POSIX-Klassen (Python re liest es gleich) oder
# @name aus _RC_MUSTER. Die Reihenfolge der Zeilen ist die in der rclone.conf.
# Typen nie umbenennen: sie stehen als OFFSITE_RC_TYP in ziel.env. Die Optionen eines
# vorhandenen Typs nie erweitern, sondern einen neuen Typ anlegen: der Spiegel
# (offsite.typen) nennt nur Typen, nicht ihre Optionen, und ein Host mit dem Skript des
# letzten Releases lehnte eine neue Option erst nach der Pflichtmail ab (eingabe).
# RC-REGISTER-ANFANG
declare -A _RC_MUSTER=(
    [@bool]='^(true|false)$'
    [@token]='^\{[ -~]*\}$'
    [@json]='^\{[ -~]*\}$'
    [@pcloud_host]='^(api|eapi)\.pcloud\.com$'
    [@drive_type]='^(personal|business|documentLibrary)$'
    [@host]='^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$'
    [@port]='^[1-9][0-9]{0,4}$'
    [@druckbar]='^[ -~]{1,255}[ -~]{0,255}[ -~]{0,2}$'
    [@url_https]='^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/[!-~]*$'
)
_RC_REGISTER="$(cat <<'RC_REGISTER'
b2|b2|account|^[A-Za-z0-9]{1,128}$|0|1
b2|b2|key|^[A-Za-z0-9+/=._-]{1,255}$|0|1
b2|b2|hard_delete|=false|0|0
b2|b2|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
gcs|gcs|service_account_credentials|@json|0|1
gcs|gcs|bucket_policy_only|@bool|0|0
gcs|gcs|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
azureblob_key|azureblob|account|^[a-z0-9]{3,24}$|0|1
azureblob_key|azureblob|key|^[A-Za-z0-9+/=]{1,255}$|0|1
azureblob_key|azureblob|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
azureblob_sas|azureblob|sas_url|@url_https|0|1
azureblob_sas|azureblob|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
gdrive|drive|token|@token|0|1
gdrive|drive|client_id|^[A-Za-z0-9._-]{1,255}$|0|0
gdrive|drive|client_secret|^[A-Za-z0-9._-]{1,255}$|0|0
gdrive|drive|scope|=drive|0|0
gdrive|drive|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
dropbox|dropbox|token|@token|0|1
dropbox|dropbox|client_id|^[A-Za-z0-9._-]{1,255}$|0|0
dropbox|dropbox|client_secret|^[A-Za-z0-9._-]{1,255}$|0|0
dropbox|dropbox|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
onedrive_token|onedrive|token|@token|0|1
onedrive_token|onedrive|drive_id|^[A-Za-z0-9!._-]{1,128}$|0|1
onedrive_token|onedrive|drive_type|@drive_type|0|1
onedrive_token|onedrive|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
box|box|token|@token|0|1
box|box|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
pcloud|pcloud|token|@token|0|1
pcloud|pcloud|hostname|@pcloud_host|0|1
pcloud|pcloud|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
mega|mega|user|@druckbar|0|1
mega|mega|pass|@druckbar|1|1
mega|mega|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
smb|smb|host|@host|0|1
smb|smb|port|@port|0|0
smb|smb|user|@druckbar|0|1
smb|smb|pass|@druckbar|1|1
smb|smb|domain|^[A-Za-z0-9._-]{1,64}$|0|0
smb|smb|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
ftp|ftp|host|@host|0|1
ftp|ftp|port|@port|0|0
ftp|ftp|user|@druckbar|0|1
ftp|ftp|pass|@druckbar|1|1
ftp|ftp|tls|@bool|0|0
ftp|ftp|explicit_tls|@bool|0|0
ftp|ftp|@basis|^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$|0|1
RC_REGISTER
)"
# RC-REGISTER-ENDE

_hilfe() {
cat <<'HILFE'
ConvoyPlan — Kopie außer Haus einrichten

Aufruf:  scripts/offsite-einrichten.sh [Optionen]

Fragt, was fehlt. Mit --yes fragt es nichts; fehlt ein Pflichtwert, bricht es ab.
Jede Frage gibt es als Option und als Umgebungsvariable (die Option gewinnt).

  -y, --yes                 Keine Rückfragen                  (OFFSITE_YES=1)
      --dir PFAD            Installationsverzeichnis          (CONVOYPLAN_DIR)
                            Standard: das über diesem Skript
      --ziel ID             Kennung des Ziels (a–z, 0–9, -; höchstens 32 Zeichen);
                            es entsteht unter offsite/ziele/<ID>/ und darf noch
                            nicht existieren. Standard: standard   (OFFSITE_ZIEL)
      --name TEXT           Anzeigename des Ziels. Standard: Standard (OFFSITE_NAME)
      --aktiv-ab ZEIT       Das Ziel wird erst ab diesem Zeitpunkt benutzt (UTC,
                            JJJJ-MM-TTThh:mm:ssZ). Standard: sofort (OFFSITE_AKTIV_AB)
      --angelegt-von TEXT   Wer es angelegt hat (nur Anzeige)   (OFFSITE_ANGELEGT_VON)
      --neu                 Wartende Änderung eines bestehenden Ziels: schreibt nach
                            ziele/<ID>/neu/ und lässt das Ziel selbst unberührt;
                            das Ziel muss existieren           (OFFSITE_NEU=1)
      --crypt-aus-bestand   Mit --neu: Passwort und Salt der Verschlüsselung aus
                            ziele/<ID>/rclone.conf übernehmen (bleibt dieselbe Kopie);
                            keine Schlüsselausgabe, keine Bestätigung
                                                              (OFFSITE_CRYPT_AUS_BESTAND=1)
      --meldung-datei PFAD  Schreibt am Ende genau einen Ergebniscode (eine Zeile,
                            nie Werte): ok, eingabe, vorhanden, ziel_unlesbar,
                            ziel_belegt, crypt_passt_nicht, probe,
                            loeschprobe_keine_sperre, loeschprobe_unschluessig,
                            hostkey, rclone_image            (OFFSITE_MELDUNG_DATEI)
      --art s3|rclone|webdav|sftp|onedrive|rclone_typ
                            s3 = S3-kompatibel (auch mit Object Lock),
                            rclone = anderes rclone-Ziel (fertige Konfiguration),
                            webdav, sftp, onedrive = wie benannt,
                            rclone_typ = ein Ziel aus der Positivliste (--typen)
                            Standard: s3                      (OFFSITE_ART)
      --vorlage NAME        Eintrag im Portal, zu dem das Ziel gehört (a–z, 0–9, _;
                            nur Anzeige, steht in ziel.env). Bei rclone_typ
                            Standard: der Typ                 (OFFSITE_VORLAGE)
      --typen               Nennt die Typen von rclone_typ, einen je Zeile, und endet
                            (ohne Docker, ohne Konfiguration)
      --nur-loeschprobe     Nur die Löschprobe gegen die bestehende rclone.conf des
                            Ziels (nur S3); schreibt nichts, meldet ok oder
                            loeschprobe_*                     (OFFSITE_NUR_LOESCHPROBE=1)
      --loeschen anbieter|server
                            anbieter = der Server löscht nie; die Sperrfrist am
                            Bucket (Object Lock) und eine Lifecycle-Regel räumen
                            auf. Nur mit S3, und nur wenn die Löschprobe zeigt,
                            dass der Anbieter das Löschen ablehnt.
                            server = der Server löscht, was älter ist als die
                            Aufbewahrung. Jede andere Art kann nur server.
                            Standard: anbieter bei s3        (OFFSITE_LOESCHEN)
      --tage N              Aufbewahrung in Tagen; bei anbieter gleich der
                            Standard-Sperrfrist des Buckets.
                            Standard: 30             (OFFSITE_AUFBEWAHRUNG_TAGE)
  S3:
      --s3-endpoint URL     leer = AWS                        (OFFSITE_S3_ENDPOINT)
      --s3-bucket NAME      Bucket, optional mit Präfix: bucket/präfix
                                                              (OFFSITE_S3_BUCKET)
      --s3-region REGION    optional                          (OFFSITE_S3_REGION)
      Zugangsschlüssel nur über die Umgebung (eine Option stünde in der
      Prozessliste):                 OFFSITE_S3_ACCESS_KEY, OFFSITE_S3_SECRET_KEY
  rclone_typ (Ziele aus der Positivliste RC-REGISTER in diesem Skript):
      --rc-typ TYP          Typ, z. B. b2, gdrive, smb (--typen)  (OFFSITE_RC_TYP)
      Optionen und Ordner nur über die Umgebung:
        OFFSITE_RC_OPTIONEN  base64 von Zeilen option=<base64(wert)>; nur die
                             Optionen des Typs aus der Positivliste, ohne
                             Zeilenumbruch, Wagenrücklauf und NUL im Wert.
                             Beide Stufen ohne Umbruch kodieren (base64 -w0):
                             printf 'token=%s\n' "$(printf '%s' "$T" | base64 -w0)" \
                               | base64 -w0
        OFFSITE_RC_BASIS     Ordner am Ziel, z. B. bucket/convoyplan (ohne . und ..)
      Passwörter werden mit rclone obscure verschleiert. Bei einer wartenden Änderung
      bleiben nicht angegebene Optionen und der Ordner wie in der bisherigen
      rclone.conf; der Typ wechselt nicht.
  rclone-Ziel:
      --remote-konfig DATEI Fertige Remote-Konfiguration mit genau einem
                            Abschnitt, z. B. aus `rclone config` für OneDrive;
                            sie wird als convoyplan-ziel übernommen.
                            Interaktiv ohne Angabe: rclone config im Container.
                                                              (OFFSITE_REMOTE_KONFIG)
  WebDAV:
      --webdav-url URL      https://…                         (OFFSITE_WEBDAV_URL)
      --webdav-vendor ART   nextcloud, owncloud oder other (Standard)
                                                              (OFFSITE_WEBDAV_VENDOR)
      --webdav-user NAME                                      (OFFSITE_WEBDAV_USER)
      Passwort nur über die Umgebung: OFFSITE_WEBDAV_PASS
  SFTP:
      --sftp-host NAME      Rechnername                       (OFFSITE_SFTP_HOST)
      --sftp-port N         Standard: 22                      (OFFSITE_SFTP_PORT)
      --sftp-user NAME                                        (OFFSITE_SFTP_USER)
      --sftp-pfad PFAD      Ordner am Server. Standard: convoyplan
                                                              (OFFSITE_SFTP_PFAD)
      Anmeldung nur über die Umgebung, eins von beiden: OFFSITE_SFTP_PASS oder
      OFFSITE_SFTP_KEY_B64 (base64 eines privaten Schlüssels im PEM-Format).
      Den Host-Key holt das Skript mit ssh-keyscan und zeigt den Fingerabdruck
      (SHA256) — mit dem Server vergleichen; er wird danach fest vorgegeben.
  OneDrive:
      --onedrive-client-id ID                                 (OFFSITE_ONEDRIVE_CLIENT_ID)
      --onedrive-drive-id ID                                  (OFFSITE_ONEDRIVE_DRIVE_ID)
      --onedrive-drive-type personal|business|documentLibrary (OFFSITE_ONEDRIVE_DRIVE_TYPE)
      Token (einzeiliges JSON mit access_token, refresh_token, expiry) nur über
      die Umgebung: OFFSITE_ONEDRIVE_TOKEN
  Verschlüsselung (rclone crypt):
      Passwort und Salt erzeugt das Skript; zum Wiederverwenden (neuer Server,
      dieselbe Kopie) über die Umgebung: OFFSITE_CRYPT_PASSWORT, OFFSITE_CRYPT_SALT
      (mindestens 16 Zeichen, ohne Leerzeichen). Liegt am Ziel schon eine Kopie,
      sind beide Pflicht und müssen deren Namen entschlüsseln — sonst Abbruch.
      Interaktiv zeigt es beide einmal und verlangt die letzten vier Zeichen des
      Passworts. Mit --yes werden sie nur ausgegeben und nicht bestätigt.

  -h, --help                Diese Hilfe

Empfehlung für anbieter: Object Lock im Modus COMPLIANCE (GOVERNANCE lässt sich
mit entsprechendem Recht umgehen — dann schützt die Sperrfrist nicht vor dem Server).
Ohne Passwort und Salt ist die Kopie wertlos — getrennt vom Server aufbewahren.
Die Probedateien liegen unter .probe/ neben den Sicherungen; bei anbieter bleiben
sie bis zum Ende der Sperrfrist liegen.
HILFE
}

# ── Optionen ─────────────────────────────────────────────────────────────────
OPT_YES="${OFFSITE_YES:-}"
OPT_DIR="${CONVOYPLAN_DIR:-}"
OPT_ZIEL="${OFFSITE_ZIEL:-}"
OPT_NAME="${OFFSITE_NAME:-}"
OPT_NAME_GESETZT="${OFFSITE_NAME:+1}"
OPT_AKTIV_AB="${OFFSITE_AKTIV_AB:-}"
OPT_ANGELEGT_VON="${OFFSITE_ANGELEGT_VON:-}"
OPT_ANGELEGT_VON_GESETZT="${OFFSITE_ANGELEGT_VON:+1}"
OPT_NEU="${OFFSITE_NEU:-}"
OPT_CRYPT_AUS_BESTAND="${OFFSITE_CRYPT_AUS_BESTAND:-}"
OPT_MELDUNG_DATEI="${OFFSITE_MELDUNG_DATEI:-}"
OPT_ART="${OFFSITE_ART:-}"
OPT_LOESCHEN="${OFFSITE_LOESCHEN:-}"
OPT_TAGE="${OFFSITE_AUFBEWAHRUNG_TAGE:-}"
OPT_ENDPOINT="${OFFSITE_S3_ENDPOINT:-}"
OPT_ENDPOINT_GESETZT="${OFFSITE_S3_ENDPOINT+1}"
OPT_BUCKET="${OFFSITE_S3_BUCKET:-}"
OPT_REGION="${OFFSITE_S3_REGION:-}"
OPT_REGION_GESETZT="${OFFSITE_S3_REGION+1}"
OPT_ACCESS="${OFFSITE_S3_ACCESS_KEY:-}"
OPT_SECRET="${OFFSITE_S3_SECRET_KEY:-}"
OPT_NUR_LOESCHPROBE="${OFFSITE_NUR_LOESCHPROBE:-}"
OPT_WEBDAV_URL="${OFFSITE_WEBDAV_URL:-}"
OPT_WEBDAV_VENDOR="${OFFSITE_WEBDAV_VENDOR:-}"
OPT_WEBDAV_USER="${OFFSITE_WEBDAV_USER:-}"
OPT_WEBDAV_PASS="${OFFSITE_WEBDAV_PASS:-}"
OPT_SFTP_HOST="${OFFSITE_SFTP_HOST:-}"
OPT_SFTP_PORT="${OFFSITE_SFTP_PORT:-}"
OPT_SFTP_USER="${OFFSITE_SFTP_USER:-}"
OPT_SFTP_PASS="${OFFSITE_SFTP_PASS:-}"
OPT_SFTP_KEY_B64="${OFFSITE_SFTP_KEY_B64:-}"
OPT_SFTP_PFAD="${OFFSITE_SFTP_PFAD:-}"
OPT_OD_CLIENT_ID="${OFFSITE_ONEDRIVE_CLIENT_ID:-}"
OPT_OD_TOKEN="${OFFSITE_ONEDRIVE_TOKEN:-}"
OPT_OD_DRIVE_ID="${OFFSITE_ONEDRIVE_DRIVE_ID:-}"
OPT_OD_DRIVE_TYPE="${OFFSITE_ONEDRIVE_DRIVE_TYPE:-}"
OPT_REMOTE_KONFIG="${OFFSITE_REMOTE_KONFIG:-}"
OPT_REMOTE_KONFIG_GESETZT="${OFFSITE_REMOTE_KONFIG+1}"
OPT_RC_TYP="${OFFSITE_RC_TYP:-}"
OPT_VORLAGE="${OFFSITE_VORLAGE:-}"
CRYPT_PASSWORT="${OFFSITE_CRYPT_PASSWORT:-}"
CRYPT_PASSWORT_GEGEBEN="${OFFSITE_CRYPT_PASSWORT:+1}"
CRYPT_SALT="${OFFSITE_CRYPT_SALT:-}"
CRYPT_SALT_GEGEBEN="${OFFSITE_CRYPT_SALT:+1}"

_fehler() { echo "FEHLER: $*" >&2; }

# Ergebniscode für --meldung-datei: der erste gewinnt, geschrieben wird am Ende
# (_beenden). Nur Wörter aus der festen Liste, nie Werte.
MELDUNG=""
MELDUNG_UNTERDRUECKEN=""
_meldung() { [ -n "$MELDUNG" ] || MELDUNG="$1"; }

# _optionen_lesen "$@" — setzt OPT_*; Rückgabe 2 bei falschem Aufruf.
_optionen_lesen() {
    while [ $# -gt 0 ]; do
        case "$1" in
            -y|--yes) OPT_YES=1 ;;
            --neu) OPT_NEU=1 ;;
            --crypt-aus-bestand) OPT_CRYPT_AUS_BESTAND=1 ;;
            --nur-loeschprobe) OPT_NUR_LOESCHPROBE=1 ;;
            --meldung-datei|--ziel|--name|--aktiv-ab|--angelegt-von|\
            --dir|--art|--loeschen|--tage|--s3-endpoint|--s3-bucket|--s3-region|--remote-konfig|\
            --webdav-url|--webdav-vendor|--webdav-user|--sftp-host|--sftp-port|--sftp-user|--sftp-pfad|\
            --onedrive-client-id|--onedrive-drive-id|--onedrive-drive-type|--rc-typ|--vorlage)
                if [ $# -lt 2 ]; then _fehler "$1 braucht einen Wert."; return 2; fi
                case "$1" in
                    --dir) OPT_DIR="$2" ;;
                    --ziel) OPT_ZIEL="$2" ;;
                    --name) OPT_NAME="$2"; OPT_NAME_GESETZT=1 ;;
                    --aktiv-ab) OPT_AKTIV_AB="$2" ;;
                    --angelegt-von) OPT_ANGELEGT_VON="$2"; OPT_ANGELEGT_VON_GESETZT=1 ;;
                    --meldung-datei) OPT_MELDUNG_DATEI="$2" ;;
                    --art) OPT_ART="$2" ;;
                    --loeschen) OPT_LOESCHEN="$2" ;;
                    --tage) OPT_TAGE="$2" ;;
                    --s3-endpoint) OPT_ENDPOINT="$2"; OPT_ENDPOINT_GESETZT=1 ;;
                    --s3-bucket) OPT_BUCKET="$2" ;;
                    --s3-region) OPT_REGION="$2"; OPT_REGION_GESETZT=1 ;;
                    --remote-konfig) OPT_REMOTE_KONFIG="$2"; OPT_REMOTE_KONFIG_GESETZT=1 ;;
                    --webdav-url) OPT_WEBDAV_URL="$2" ;;
                    --webdav-vendor) OPT_WEBDAV_VENDOR="$2" ;;
                    --webdav-user) OPT_WEBDAV_USER="$2" ;;
                    --sftp-host) OPT_SFTP_HOST="$2" ;;
                    --sftp-port) OPT_SFTP_PORT="$2" ;;
                    --sftp-user) OPT_SFTP_USER="$2" ;;
                    --sftp-pfad) OPT_SFTP_PFAD="$2" ;;
                    --onedrive-client-id) OPT_OD_CLIENT_ID="$2" ;;
                    --onedrive-drive-id) OPT_OD_DRIVE_ID="$2" ;;
                    --onedrive-drive-type) OPT_OD_DRIVE_TYPE="$2" ;;
                    --rc-typ) OPT_RC_TYP="$2" ;;
                    --vorlage) OPT_VORLAGE="$2" ;;
                esac
                shift ;;
            -h|--help) MELDUNG_UNTERDRUECKEN=1; _hilfe; exit 0 ;;
            --typen) MELDUNG_UNTERDRUECKEN=1; _rc_typen; exit 0 ;;
            *) _fehler "Unbekannte Option '$1' (--help zeigt alle)."; return 2 ;;
        esac
        shift
    done
    case "$OPT_YES" in 1|true|yes|ja) OPT_YES=1 ;; *) OPT_YES="" ;; esac
    case "$OPT_NEU" in 1|true|yes|ja) OPT_NEU=1 ;; *) OPT_NEU="" ;; esac
    case "$OPT_CRYPT_AUS_BESTAND" in 1|true|yes|ja) OPT_CRYPT_AUS_BESTAND=1 ;; *) OPT_CRYPT_AUS_BESTAND="" ;; esac
    OPT_ZIEL="${OPT_ZIEL:-standard}"
    OPT_NAME="${OPT_NAME:-Standard}"
    _ziel_id_gueltig "$OPT_ZIEL" || { _fehler "--ziel: nur a–z, 0–9 und -, höchstens 32 Zeichen (nicht '$OPT_ZIEL')."; return 2; }
    _text_gueltig "$OPT_NAME" 1 || { _fehler "--name: 1 bis 80 Zeichen, ohne Steuerzeichen und Anführungszeichen."; return 2; }
    _text_gueltig "$OPT_ANGELEGT_VON" 0 || { _fehler "--angelegt-von: höchstens 80 Zeichen, ohne Steuerzeichen und Anführungszeichen."; return 2; }
    _zeitpunkt_gueltig "$OPT_AKTIV_AB" || { _fehler "--aktiv-ab: Format JJJJ-MM-TTThh:mm:ssZ (UTC), leer = sofort."; return 2; }
    if [ -n "$OPT_CRYPT_AUS_BESTAND" ] && [ -z "$OPT_NEU" ]; then
        _fehler "--crypt-aus-bestand gibt es nur mit --neu."; return 2
    fi
    if [ -n "$OPT_CRYPT_AUS_BESTAND" ] && { [ -n "$CRYPT_PASSWORT" ] || [ -n "$CRYPT_SALT" ]; }; then
        _fehler "--crypt-aus-bestand und OFFSITE_CRYPT_PASSWORT/OFFSITE_CRYPT_SALT schließen sich aus."; return 2
    fi
    case "$OPT_NUR_LOESCHPROBE" in 1|true|yes|ja) OPT_NUR_LOESCHPROBE=1 ;; *) OPT_NUR_LOESCHPROBE="" ;; esac
    if [ -n "$OPT_NUR_LOESCHPROBE" ] && [ -n "$OPT_NEU" ]; then
        _fehler "--nur-loeschprobe prüft das bestehende Ziel und gibt es nicht zusammen mit der wartenden Änderung."; return 2
    fi
    case "$OPT_ART" in ''|s3|rclone|webdav|sftp|onedrive|rclone_typ) ;;
        *) _fehler "--art kennt nur 's3', 'rclone', 'webdav', 'sftp', 'onedrive' oder 'rclone_typ' (nicht '$OPT_ART')."; return 2 ;;
    esac
    _vorlage_gueltig "$OPT_VORLAGE" || { _fehler "--vorlage (OFFSITE_VORLAGE): nur a–z, 0–9 und _, höchstens 32 Zeichen."; return 2; }
    case "$OPT_LOESCHEN" in ''|anbieter|server) ;;
        *) _fehler "--loeschen kennt nur 'anbieter' oder 'server' (nicht '$OPT_LOESCHEN')."; return 2 ;;
    esac
    return 0
}

# ── Prüfungen (rein) ─────────────────────────────────────────────────────────
# Wiederholungen in einem Muster höchstens {…,255}: musl (Updater-Image, Alpine)
# lehnt größere Zahlen beim Übersetzen ab, und [[ =~ ]] wäre dann immer falsch.
# Längere Grenzen deshalb mit + und ${#…} (Bytes, LC_ALL=C).
# Was in rclone.conf landet, steht dort als INI-Wert: kein Zeilenumbruch, kein
# Leerzeichen, nur druckbares ASCII.
_wert_gueltig() { local LC_ALL=C; [[ "$1" =~ ^[!-~]+$ ]] && [ "${#1}" -le 512 ]; }
_bucket_gueltig() { [[ "$1" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/[A-Za-z0-9._-]+)*$ ]]; }
_endpoint_gueltig() { [[ -z "$1" || "$1" =~ ^(https?://)?[A-Za-z0-9.-]+(:[0-9]{1,5})?/?$ ]]; }
_region_gueltig() { [[ "$1" =~ ^[A-Za-z0-9-]{0,64}$ ]]; }
_ziel_id_gueltig() { [[ "$1" =~ ^[a-z0-9-]{1,32}$ ]]; }
# Freitext für ziel.env (wird als KEY=value gelesen, Anführungszeichen entfernt offsite.sh)
_text_gueltig() {   # _text_gueltig WERT MIN
    local LC_ALL=C re='[[:cntrl:]"'"'"'\\]' zeichen
    # Zeichen zählen, nicht Bytes: UTF-8-Folgebytes (0x80–0xBF) fallen weg.
    zeichen="${1//[$'\x80'-$'\xbf']/}"
    [ "${#zeichen}" -ge "$2" ] && [ "${#zeichen}" -le 80 ] && [[ ! "$1" =~ $re ]]
}
_vorlage_gueltig() { [[ -z "$1" || "$1" =~ ^[a-z0-9_]{1,32}$ ]]; }
_zeitpunkt_gueltig() { [[ -z "$1" || "$1" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]]; }
_tage_gueltig() { [[ "$1" =~ ^[1-9][0-9]{0,4}$ ]]; }
_crypt_gueltig() { local LC_ALL=C; [[ "$1" =~ ^[!-~]+$ ]] && [ "${#1}" -ge 16 ] && [ "${#1}" -le 256 ]; }
_webdav_url_gueltig() {
    local re='^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%/-]*)?$'
    [[ "$1" =~ $re ]]
}
_webdav_vendor_gueltig() { [ "$1" = nextcloud ] || [ "$1" = owncloud ] || [ "$1" = other ]; }
# Anmeldename und Passwort: druckbares ASCII mit Leerzeichen (wie es rclone obscure per stdin bekommt).
_name_gueltig() { local LC_ALL=C re='^[ -~]+$'; [[ "$1" =~ $re ]] && [ "${#1}" -le 256 ]; }
_passwort_gueltig() { local LC_ALL=C re='^[ -~]+$'; [[ "$1" =~ $re ]] && [ "${#1}" -le 512 ]; }
# Rechnername: nie mit - beginnen (ssh-keyscan läse ihn als Option).
_sftp_host_gueltig() { [[ "$1" =~ ^[A-Za-z0-9.-]{1,253}$ && "$1" != -* ]]; }
_sftp_port_gueltig() { [[ "$1" =~ ^[0-9]{1,5}$ ]] && [ "$((10#$1))" -ge 1 ] && [ "$((10#$1))" -le 65535 ]; }
# Ein abschließendes / fällt weg (_sftp_fragen); nicht „/“ allein, keine leeren und keine .-Abschnitte.
_sftp_pfad_gueltig() {
    local p q LC_ALL=C
    [[ "$1" =~ ^/?[A-Za-z0-9._/-]+$ && "$1" != *..* ]] || return 1
    p="${1#/}"; [ "${#p}" -le 256 ] || return 1
    p="${1%/}"; q="${p#/}"
    [ -n "$q" ] || return 1
    case "/$q/" in */./*|*//*) return 1 ;; esac
}
_od_client_gueltig() { [[ "$1" =~ ^[A-Za-z0-9-]{1,64}$ ]]; }
_od_drive_id_gueltig() { [[ "$1" =~ ^[A-Za-z0-9!._-]{1,128}$ ]]; }
_od_drive_type_gueltig() { [ "$1" = personal ] || [ "$1" = business ] || [ "$1" = documentLibrary ]; }
# Einzeiliges JSON mit den drei Feldern, die rclone braucht; nichts davon wird je ausgegeben.
_od_token_gueltig() {
    local LC_ALL=C re='^\{[ -~]+\}$'
    [[ "$1" =~ $re ]] && [ "${#1}" -le 8002 ] || return 1
    case "$1" in *'"access_token"'*) ;; *) return 1 ;; esac
    case "$1" in *'"refresh_token"'*) ;; *) return 1 ;; esac
    case "$1" in *'"expiry"'*) ;; *) return 1 ;; esac
}

# 32 Zeichen A–Z a–z 0–9 (rund 190 Bit).
_geheimnis_erzeugen() {
    local roh=""
    while [ "${#roh}" -lt 32 ]; do
        roh="$roh$(head -c 256 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9')"
    done
    printf '%s' "${roh:0:32}"
}

# Pfad ohne ./.. und Verweise, auch wenn er noch nicht existiert.
# GNU realpath -m; ohne (macOS, busybox) über das nächste vorhandene Verzeichnis.
# Nur die Ausgabe eines erfolgreichen realpath zählt: busybox kennt -m nicht, gibt
# einen vorhandenen Pfad trotzdem aus und endet mit 1 — sonst stünde er doppelt da.
_pfad_normal() {
    local d
    if d="$(realpath -m -- "$1" 2>/dev/null)"; then printf '%s\n' "$d"; return 0; fi
    d="$1"
    while [ ! -d "$d" ]; do d="$(dirname "$d")"; done
    printf '%s%s\n' "$(cd "$d" && pwd -P)" "${1#"$d"}"
}
# _liegt_in A B — A ist B oder liegt darunter
_liegt_in() { [ "$1" = "$2" ] || [ "${1#"$2"/}" != "$1" ]; }

# Das rclone-Image legt offsite.sh fest (Tag und Digest) — hier nur gelesen.
_rclone_image() {
    local img
    img="$(sed -n 's/^RCLONE_IMAGE="\([^"]*\)"$/\1/p' "$SCRIPT_DIR/offsite.sh" 2>/dev/null | head -n 1)"
    if [[ ! "$img" =~ ^rclone/rclone:[0-9][0-9.]*@sha256:[0-9a-f]{64}$ ]]; then
        _fehler "scripts/offsite.sh fehlt oder ist zu alt — Installer erneut ausführen."
        _meldung rclone_image
        return 1
    fi
    printf '%s\n' "$img"
}

# ── Rückfragen ───────────────────────────────────────────────────────────────
# Gelesen wird nur hier, nie mit --yes (dann ist es ein Programmfehler).
_tty_oeffnen() {
    [ -z "${_TTY_OFFEN:-}" ] || return 0
    if [ -n "$OPT_YES" ]; then _fehler "interner Fehler: Rückfrage trotz --yes"; exit 3; fi
    local tty="${OFFSITE_TTY:-/dev/tty}"
    if ! ( : <"$tty" ) 2>/dev/null; then
        _fehler "Kein Terminal für Rückfragen — mit --yes und Umgebungsvariablen aufrufen (--help)."
        return 1
    fi
    exec 7<"$tty"
    _TTY_OFFEN=1
}
_tty_lesen() {   # _tty_lesen [-s] VARIABLE
    local still=""
    if [ "$1" = -s ]; then still=1; shift; fi
    _tty_oeffnen || return 1
    if [ -n "$still" ]; then
        IFS= read -rs "$1" <&7 || { _fehler "Eingabe beendet."; return 1; }
        echo >&2
    else
        IFS= read -r "$1" <&7 || { _fehler "Eingabe beendet."; return 1; }
    fi
}

# _frage VARIABLE "Text" STANDARD HINWEIS PRÜFFUNKTION [frei] [geheim]
# Mit --yes: Standard, oder Abbruch, wenn es keinen gibt (außer bei „frei“).
_frage() {
    local var="$1" text="$2" std="$3" hinweis="$4" pruef="$5" frei="${6:-}" geheim="${7:-}" wert
    if [ -n "$OPT_YES" ]; then
        if [ -z "$std" ] && [ -z "$frei" ]; then
            _fehler "$text fehlt — mit --yes bitte $hinweis angeben."
            return 1
        fi
        printf -v "$var" '%s' "$std"
        return 0
    fi
    while true; do
        if [ -n "$std" ]; then printf '%s [%s]: ' "$text" "$std" >&2; else printf '%s: ' "$text" >&2; fi
        if [ -n "$geheim" ]; then _tty_lesen -s wert || return 1; else _tty_lesen wert || return 1; fi
        wert="${wert:-$std}"
        if [ -z "$wert" ] && [ -z "$frei" ]; then echo "  Dieses Feld ist Pflicht." >&2; continue; fi
        if "$pruef" "$wert"; then break; fi
        echo "  Ungültig — $hinweis" >&2
    done
    printf -v "$var" '%s' "$wert"
}

# _pruefen WERT PRÜFFUNKTION "Name" — für Werte aus Option oder Umgebung
_pruefen() {
    "$2" "$1" && return 0
    _fehler "$3 ist ungültig."
    return 2
}

# ── Pfade ────────────────────────────────────────────────────────────────────
INSTALL_DIR=""; ZIEL_DIR=""; KONFIG_DIR=""; BACKUP_DIR_WIRKLICH=""; KONFIG_DIR_ANGELEGT=""

# ZIEL_DIR = offsite/ziele/<id>; KONFIG_DIR = dort, bei --neu darunter neu/.
_pfade_bestimmen() {
    local backup
    INSTALL_DIR="$(_pfad_normal "${OPT_DIR:-$(dirname "$SCRIPT_DIR")}")"
    ZIEL_DIR="$(_pfad_normal "${OFFSITE_KONFIG_DIR:-$INSTALL_DIR/offsite/ziele/$OPT_ZIEL}")"
    KONFIG_DIR="$ZIEL_DIR"
    [ -z "$OPT_NEU" ] || KONFIG_DIR="$ZIEL_DIR/neu"
    backup="${BACKUP_DIR:-}"
    if [ -z "$backup" ] && [ -f "$INSTALL_DIR/.env" ]; then
        backup="$(grep -m1 '^SICHERUNG_ZIEL=' "$INSTALL_DIR/.env" 2>/dev/null | cut -d= -f2- | tr -d "\"'\r" || true)"
    fi
    BACKUP_DIR_WIRKLICH="$(_pfad_normal "${backup:-$INSTALL_DIR/backups}")"
    if _liegt_in "$KONFIG_DIR" "$BACKUP_DIR_WIRKLICH" || _liegt_in "$BACKUP_DIR_WIRKLICH" "$KONFIG_DIR"; then
        _fehler "Die Konfiguration ($KONFIG_DIR) läge in der Sicherung ($BACKUP_DIR_WIRKLICH) — Schlüssel gehören nicht hinein."
        return 2
    fi
}

_konfig_dir_anlegen() {
    if [ ! -d "$KONFIG_DIR" ]; then
        # Auch offsite/ und offsite/ziele/ sind 700 (nur die der Installation, nicht
        # ein per OFFSITE_KONFIG_DIR gesetztes Verzeichnis).
        if [ -z "${OFFSITE_KONFIG_DIR:-}" ] && [ -z "$OPT_NEU" ]; then
            mkdir -p "$INSTALL_DIR/offsite/ziele" || return 1
            chmod 700 "$INSTALL_DIR/offsite" "$INSTALL_DIR/offsite/ziele" || return 1
        fi
        mkdir -p "$KONFIG_DIR" || return 1
        KONFIG_DIR_ANGELEGT=1
    fi
    chmod 700 "$KONFIG_DIR" || return 1
}

# Typ des Ziel-Remotes aus einer rclone.conf (nur die type-Zeile von [convoyplan-ziel]).
_ziel_remote_typ() {
    awk -v abschnitt="[$ZIEL_REMOTE]" '
        /^[ \t]*\[/ { z = $0; gsub(/[ \t\r]/, "", z); drin = (z == abschnitt); next }
        drin {
            i = index($0, "="); if (i == 0) next
            k = substr($0, 1, i - 1); gsub(/^[ \t]+|[ \t]+$/, "", k)
            if (k != "type") next
            v = substr($0, i + 1); gsub(/^[ \t]+|[ \t\r]+$/, "", v)
            print v; exit
        }' "$1" 2>/dev/null || true
}

# Die alte Ablage (offsite/rclone.conf + offsite.env) wird zum Ziel „standard“, solange
# ziele/standard/ fehlt (dieselbe Regel: offsite.sh und _offsite_alt_umziehen in
# docker/updater/sicherung.sh). OFFSITE_ART = Portal-Art: s3 bei type s3, sonst rclone.
# Gebaut wird erst unter einem Punktnamen (offsite.sh liest den nie) und dann umbenannt.
_alte_ablage_umziehen() {
    local off="${1:?}/offsite" stage typ art=rclone
    [ -f "$off/offsite.env" ] || return 0
    [ ! -e "$off/ziele/standard" ] || return 0
    stage="$off/ziele/.standard-umzug"
    rm -rf "${stage:?}"
    mkdir -p "$stage" || return 1
    chmod 700 "$off" "$off/ziele" "$stage" || return 1
    if [ -f "$off/rclone.conf" ]; then
        typ="$(_ziel_remote_typ "$off/rclone.conf")"
        [ "$typ" != s3 ] || art=s3
        cp "$off/rclone.conf" "$stage/rclone.conf" || return 1
        chmod 600 "$stage/rclone.conf" || return 1
    fi
    (
        umask 077
        {
            grep -v -e '^OFFSITE_NAME=' -e '^OFFSITE_ART=' "$off/offsite.env" || true
            echo "OFFSITE_NAME=Standard"
            echo "OFFSITE_ART=$art"
        } > "$stage/ziel.env"
    ) || return 1
    chmod 600 "$stage/ziel.env" || return 1
    mv "$stage" "$off/ziele/standard" || return 1
    rm -f "$off/offsite.env" "$off/rclone.conf"
}

# Wert aus der ziel.env des bestehenden Ziels (für --neu: Name, Pause und Anleger bleiben).
_ziel_alt_wert() { sed -n "s/^$1=//p" "$ZIEL_DIR/ziel.env" 2>/dev/null | tail -n 1 | tr -d "\"'\r"; }

# Passwort und Salt der Verschlüsselung aus der bestehenden rclone.conf des Ziels,
# bereits verschleiert und wörtlich (kein obscure, nie als Klartext bekannt).
CRYPT_PW_OBSCURED=""; CRYPT_SALT_OBSCURED=""
_crypt_aus_bestand() {
    local conf="$1"
    [ -r "$conf" ] || return 1
    _crypt_feld() {
        awk -v abschnitt="[$CRYPT_REMOTE]" -v schluessel="$1" '
            /^[ \t]*\[/ { z = $0; gsub(/[ \t\r]/, "", z); drin = (z == abschnitt); next }
            drin {
                i = index($0, "="); if (i == 0) next
                k = substr($0, 1, i - 1); gsub(/^[ \t]+|[ \t]+$/, "", k)
                if (k != schluessel) next
                v = substr($0, i + 1); gsub(/^[ \t]+|[ \t\r]+$/, "", v)
                print v; exit
            }' "$conf"
    }
    CRYPT_PW_OBSCURED="$(_crypt_feld password)"
    CRYPT_SALT_OBSCURED="$(_crypt_feld password2)"
    [ -n "$CRYPT_PW_OBSCURED" ] && [ -n "$CRYPT_SALT_OBSCURED" ] \
        && _wert_gueltig "$CRYPT_PW_OBSCURED" && _wert_gueltig "$CRYPT_SALT_OBSCURED"
}

# ── rclone ───────────────────────────────────────────────────────────────────
ARBEITSKONFIG="rclone.conf.neu"   # erst nach bestandener Probe wird sie rclone.conf

# Mit der Arbeitskonfiguration; die Sicherungen werden nie gemountet.
_rclone() {
    if [ -n "${RCLONE:-}" ]; then
        # shellcheck disable=SC2086  # Testhaken: Befehl samt Argumenten
        RCLONE_CONFIG="$KONFIG_DIR/$ARBEITSKONFIG" $RCLONE "$@"
    else
        docker run --rm -i -v "$KONFIG_DIR":/config/rclone:rw \
            -e RCLONE_CONFIG="/config/rclone/$ARBEITSKONFIG" "$(_rclone_image)" "$@"
    fi
}
# Ohne Konfiguration und ohne Mount (obscure).
_rclone_bloss() {
    if [ -n "${RCLONE:-}" ]; then
        # shellcheck disable=SC2086
        $RCLONE "$@"
    else
        docker run --rm -i "$(_rclone_image)" "$@"
    fi
}
# Geheimnis über stdin verschleiern, nie als Argument (Prozessliste).
_obscure() {
    local aus
    aus="$(printf '%s\n' "$1" | _rclone_bloss obscure -)" || return 1
    [ -n "$aus" ] && _wert_gueltig "$aus" || return 1
    printf '%s\n' "$aus"
}

# ── Ziel ─────────────────────────────────────────────────────────────────────
ZIEL_ABSCHNITT=""    # Inhalt des Abschnitts [convoyplan-ziel] ohne Kopfzeile
ZIEL_TYP=""
ZIEL_BASIS=""        # Pfad am Ziel: <basis>/sicherungen (crypt), <basis>/.probe
TEMP_REMOTE=""       # von rclone config angelegt, wird entfernt

_s3_abschnitt() {
    local provider=AWS
    [ -z "$OPT_ENDPOINT" ] || provider=Other
    ZIEL_TYP=s3
    ZIEL_BASIS="$OPT_BUCKET"
    ZIEL_ABSCHNITT="type = s3
provider = $provider
env_auth = false
access_key_id = $OPT_ACCESS
secret_access_key = $OPT_SECRET"
    [ -z "$OPT_ENDPOINT" ] || ZIEL_ABSCHNITT="$ZIEL_ABSCHNITT
endpoint = $OPT_ENDPOINT"
    [ -z "$OPT_REGION" ] || ZIEL_ABSCHNITT="$ZIEL_ABSCHNITT
region = $OPT_REGION"
    # Object Lock: der Bucket existiert, rclone soll ihn nicht anlegen wollen.
    ZIEL_ABSCHNITT="$ZIEL_ABSCHNITT
no_check_bucket = true"
}

# Eine fertige Remote-Konfiguration übernehmen: genau ein Abschnitt, beliebiger
# Name, wird zu [convoyplan-ziel].
_remote_uebernehmen() {
    local datei="$1" abschnitte name
    if [ ! -r "$datei" ]; then _fehler "Remote-Konfiguration '$datei' ist nicht lesbar."; return 2; fi
    abschnitte="$(tr -d '\r' < "$datei" | grep -cE '^[[:space:]]*\[' || true)"
    if [ "$abschnitte" != 1 ]; then
        _fehler "Die Remote-Konfiguration muss genau ein Remote enthalten (gefunden: $abschnitte)."
        return 2
    fi
    name="$(tr -d '\r' < "$datei" | sed -n 's/^[[:space:]]*\[\(.*\)\][[:space:]]*$/\1/p')"
    ZIEL_ABSCHNITT="$(tr -d '\r' < "$datei" | awk '
        /^[ \t]*\[/ { drin = 1; next }
        drin && NF { print }')"
    ZIEL_TYP="$(printf '%s\n' "$ZIEL_ABSCHNITT" | sed -n 's/^[[:space:]]*type[[:space:]]*=[[:space:]]*\([a-z0-9_-]*\)[[:space:]]*$/\1/p' | head -n 1)"
    if [ -z "$ZIEL_TYP" ]; then _fehler "Remote '$name' hat keinen gültigen type."; return 2; fi
    if [ "$ZIEL_TYP" = crypt ] || [ "$name" = "$CRYPT_REMOTE" ]; then
        _fehler "Remote '$name' ist ein crypt-Remote — die Verschlüsselung legt dieses Skript selbst an."
        return 2
    fi
    ZIEL_BASIS="convoyplan"
}

# Interaktiv: rclone config im Container, in eine eigene Datei im offsite/-Verzeichnis.
_remote_interaktiv() {
    cat <<'TEXT'

Gleich startet `rclone config` im Container. Dort genau ein Remote anlegen
(n = neues Remote, Name beliebig, Typ z. B. onedrive) und mit q beenden.
Hat dieser Server keinen Browser: bei „Use web browser to automatically
authenticate?“ n antworten, auf einem Rechner mit Browser
    rclone authorize "onedrive"
ausführen und das ausgegebene Token hier einfügen.

TEXT
    _konfig_dir_anlegen || return 1
    TEMP_REMOTE="$KONFIG_DIR/ziel-einrichten.conf"
    rm -f "$TEMP_REMOTE"
    _tty_oeffnen || return 1
    if [ -n "${RCLONE:-}" ]; then
        # shellcheck disable=SC2086
        RCLONE_CONFIG="$TEMP_REMOTE" $RCLONE config <&7 || true
    else
        docker run --rm -it --user "$(id -u):$(id -g)" -e HOME=/tmp \
            -v "$KONFIG_DIR":/config/rclone:rw \
            -e RCLONE_CONFIG=/config/rclone/ziel-einrichten.conf "$(_rclone_image)" config <&7 || true
    fi
    if [ ! -s "$TEMP_REMOTE" ]; then
        _fehler "In rclone config wurde kein Remote angelegt."
        return 1
    fi
    OPT_REMOTE_KONFIG="$TEMP_REMOTE"
}

# ── WebDAV, SFTP, OneDrive ───────────────────────────────────────────────────
# Zugangsdaten kommen nur über die Umgebung; Passwörter gehen über stdin an
# rclone obscure (_obscure), nie als Argument. Fehlermeldungen nennen den Namen
# der Variablen, nie den Wert.
_webdav_abschnitt() {
    local pass
    pass="$(_obscure "$OPT_WEBDAV_PASS")" || { _fehler "rclone obscure gescheitert."; _meldung rclone_image; return 1; }
    ZIEL_TYP=webdav
    ZIEL_BASIS=convoyplan
    ZIEL_ABSCHNITT="type = webdav
url = $OPT_WEBDAV_URL
vendor = $OPT_WEBDAV_VENDOR
user = $OPT_WEBDAV_USER
pass = $pass"
}
_webdav_fragen() {
    [ -n "$OPT_WEBDAV_URL" ] || _frage OPT_WEBDAV_URL "WebDAV-Adresse (https://…)" "" \
        "--webdav-url (OFFSITE_WEBDAV_URL)" _webdav_url_gueltig || return
    _pruefen "$OPT_WEBDAV_URL" _webdav_url_gueltig "OFFSITE_WEBDAV_URL" || return
    [ -n "$OPT_WEBDAV_VENDOR" ] || _frage OPT_WEBDAV_VENDOR "Server-Art: nextcloud, owncloud oder other" other \
        "--webdav-vendor nextcloud|owncloud|other" _webdav_vendor_gueltig || return
    _pruefen "$OPT_WEBDAV_VENDOR" _webdav_vendor_gueltig "OFFSITE_WEBDAV_VENDOR" || return
    [ -n "$OPT_WEBDAV_USER" ] || _frage OPT_WEBDAV_USER "WebDAV-Benutzer" "" \
        "--webdav-user (OFFSITE_WEBDAV_USER)" _name_gueltig || return
    _pruefen "$OPT_WEBDAV_USER" _name_gueltig "OFFSITE_WEBDAV_USER" || return
    [ -n "$OPT_WEBDAV_PASS" ] || _frage OPT_WEBDAV_PASS "WebDAV-Passwort (ohne Anzeige)" "" \
        "OFFSITE_WEBDAV_PASS" _passwort_gueltig "" geheim || return
    _pruefen "$OPT_WEBDAV_PASS" _passwort_gueltig "OFFSITE_WEBDAV_PASS" || return
    _webdav_abschnitt
}

# Privater Schlüssel aus base64: nur ein unverschlüsseltes PEM (BEGIN … PRIVATE KEY),
# als eine Zeile mit \n-Escapes für key_pem. SFTP_KEY_PEM bleibt im Speicher.
SFTP_KEY_PEM=""
# Das OpenSSH-Format (ssh-keygen-Standard) nennt die Verschlüsselung im Kopf des Blobs:
# "openssh-key-v1\0", dann Länge und Name der Chiffre — nur "none" ist unverschlüsselt.
_openssh_unverschluesselt() {
    local pem="$1" hex
    printf '%s\n' "$pem" | head -n 1 | grep -q 'BEGIN OPENSSH PRIVATE KEY' || return 0
    hex="$(printf '%s\n' "$pem" | sed '1d;$d' | tr -d '\n' | base64 -d 2>/dev/null | head -c 23 | od -An -tx1 -v | tr -d ' \n')"
    [ "$hex" = "6f70656e7373682d6b65792d763100000000046e6f6e65" ]
}
_sftp_key_lesen() {
    local roh pem LC_ALL=C re='^[A-Za-z0-9+/=]+$'
    roh="$(printf '%s' "$OPT_SFTP_KEY_B64" | tr -d ' \r\n')"
    [[ "$roh" =~ $re ]] && [ "${#roh}" -le 16384 ] || return 1
    pem="$(printf '%s' "$roh" | base64 -d 2>/dev/null)" || return 1
    printf '%s\n' "$pem" | head -n 1 | grep -qE '^-----BEGIN [A-Z ]*PRIVATE KEY-----$' || return 1
    printf '%s\n' "$pem" | tail -n 1 | grep -qE '^-----END [A-Z ]*PRIVATE KEY-----$' || return 1
    printf '%s\n' "$pem" | grep -qiE 'ENCRYPTED|^[A-Za-z-]+:' && return 1
    _openssh_unverschluesselt "$pem" || return 1
    # Jede Zeile: Rahmenzeile oder base64 — nichts anderes gelangt in die Konfiguration.
    if printf '%s\n' "$pem" | grep -qvE '^(-----(BEGIN|END) [A-Z ]*PRIVATE KEY-----|[A-Za-z0-9+/=]+)$'; then return 1; fi
    SFTP_KEY_PEM="$(printf '%s\n' "$pem" | tr -d '\r' | awk '{ printf "%s\\n", $0 }')"
    [ "${#SFTP_KEY_PEM}" -le 20000 ]
}
_sftp_abschnitt() {
    local anmeldung
    if [ -n "$OPT_SFTP_KEY_B64" ]; then
        anmeldung="key_pem = $SFTP_KEY_PEM"
    else
        anmeldung="pass = $(_obscure "$OPT_SFTP_PASS")" || { _fehler "rclone obscure gescheitert."; _meldung rclone_image; return 1; }
    fi
    ZIEL_TYP=sftp
    ZIEL_BASIS="$OPT_SFTP_PFAD"
    ZIEL_ABSCHNITT="type = sftp
host = $OPT_SFTP_HOST
port = $OPT_SFTP_PORT
user = $OPT_SFTP_USER
$anmeldung
known_hosts_file = /config/rclone/known_hosts"
}
_sftp_fragen() {
    [ -n "$OPT_SFTP_HOST" ] || _frage OPT_SFTP_HOST "SFTP-Rechnername" "" \
        "--sftp-host (OFFSITE_SFTP_HOST)" _sftp_host_gueltig || return
    _pruefen "$OPT_SFTP_HOST" _sftp_host_gueltig "OFFSITE_SFTP_HOST" || return
    [ -n "$OPT_SFTP_PORT" ] || _frage OPT_SFTP_PORT "SFTP-Port" 22 "--sftp-port" _sftp_port_gueltig || return
    _pruefen "$OPT_SFTP_PORT" _sftp_port_gueltig "OFFSITE_SFTP_PORT" || return
    OPT_SFTP_PORT="$((10#$OPT_SFTP_PORT))"
    [ -n "$OPT_SFTP_USER" ] || _frage OPT_SFTP_USER "SFTP-Benutzer" "" \
        "--sftp-user (OFFSITE_SFTP_USER)" _name_gueltig || return
    _pruefen "$OPT_SFTP_USER" _name_gueltig "OFFSITE_SFTP_USER" || return
    [ -n "$OPT_SFTP_PFAD" ] || _frage OPT_SFTP_PFAD "Ordner am Server" convoyplan \
        "--sftp-pfad" _sftp_pfad_gueltig || return
    _pruefen "$OPT_SFTP_PFAD" _sftp_pfad_gueltig "OFFSITE_SFTP_PFAD" || return
    OPT_SFTP_PFAD="${OPT_SFTP_PFAD%/}"
    if [ -n "$OPT_SFTP_PASS" ] && [ -n "$OPT_SFTP_KEY_B64" ]; then
        _fehler "OFFSITE_SFTP_PASS und OFFSITE_SFTP_KEY_B64 schließen sich aus — eins von beiden."
        return 2
    fi
    if [ -z "$OPT_SFTP_PASS" ] && [ -z "$OPT_SFTP_KEY_B64" ]; then
        _frage OPT_SFTP_PASS "SFTP-Passwort (ohne Anzeige; einen Schlüssel gibt es über OFFSITE_SFTP_KEY_B64)" "" \
            "OFFSITE_SFTP_PASS oder OFFSITE_SFTP_KEY_B64" _passwort_gueltig "" geheim || return
    fi
    if [ -n "$OPT_SFTP_KEY_B64" ]; then
        _sftp_key_lesen || { _fehler "OFFSITE_SFTP_KEY_B64 ist ungültig (base64 eines unverschlüsselten privaten PEM-Schlüssels)."; return 2; }
    else
        _pruefen "$OPT_SFTP_PASS" _passwort_gueltig "OFFSITE_SFTP_PASS" || return
    fi
    _sftp_abschnitt
}

# Host-Key des Servers: ssh-keyscan, nur Schlüsselzeilen in known_hosts (600) neben der
# rclone.conf, der Fingerabdruck (SHA256, ed25519 vor dem Rest) in ziel.env und auf stdout.
# Ohne Schlüssel kein Ziel: Code hostkey.
ZIEL_HOSTKEY=""
HOSTKEY_GESCHRIEBEN=""   # nur was dieser Lauf schrieb, räumt _aufraeumen wieder weg
_hostkey_holen() {
    local scan="${SSH_KEYSCAN:-ssh-keyscan}" gen="${SSH_KEYGEN:-ssh-keygen}" roh zeilen datei abdruck
    local re='^[][A-Za-z0-9.:-]+ (ssh-[a-z0-9-]+|ecdsa-sha2-nistp[0-9]+|sk-[a-z0-9@.-]+) [A-Za-z0-9+/=]+$'
    datei="$KONFIG_DIR/known_hosts"
    echo "Hole den Host-Key von $OPT_SFTP_HOST:$OPT_SFTP_PORT…"
    # shellcheck disable=SC2086  # Testhaken: Befehl samt Argumenten
    roh="$($scan -T 10 -p "$OPT_SFTP_PORT" "$OPT_SFTP_HOST" 2>/dev/null)" || roh=""
    zeilen="$(printf '%s\n' "$roh" | grep -E "$re" || true)"
    if [ -z "$zeilen" ]; then
        _fehler "Vom Server $OPT_SFTP_HOST:$OPT_SFTP_PORT kam kein Host-Key (erreichbar? SSH-Dienst auf dem Port?)."
        _meldung hostkey
        return 1
    fi
    _konfig_dir_anlegen || return 1
    HOSTKEY_GESCHRIEBEN=1
    ( umask 077; printf '%s\n' "$zeilen" > "$datei" ) || return 1
    chmod 600 "$datei" || return 1
    # shellcheck disable=SC2086
    abdruck="$($gen -lf "$datei" 2>/dev/null | awk '
        $1 ~ /^[0-9]+$/ && $2 ~ /^SHA256:/ {
            if ($NF ~ /ED25519/) { ed = $2; exit }
            if (erster == "") erster = $2
        }
        END { print (ed != "" ? ed : erster) }')" || abdruck=""
    if [[ ! "$abdruck" =~ ^SHA256:[A-Za-z0-9+/]{20,64}$ ]]; then
        _fehler "Aus dem Host-Key ließ sich kein Fingerabdruck bilden (ssh-keygen vorhanden?)."
        rm -f "$datei"
        _meldung hostkey
        return 1
    fi
    ZIEL_HOSTKEY="$abdruck"
    echo "Host-Key: $ZIEL_HOSTKEY"
    echo "  (Mit dem Fingerabdruck des Servers vergleichen — ab jetzt wird nur dieser Schlüssel akzeptiert.)"
}

_onedrive_abschnitt() {
    ZIEL_TYP=onedrive
    ZIEL_BASIS=convoyplan
    ZIEL_ABSCHNITT="type = onedrive
client_id = $OPT_OD_CLIENT_ID
client_secret =
token = $OPT_OD_TOKEN
drive_id = $OPT_OD_DRIVE_ID
drive_type = $OPT_OD_DRIVE_TYPE"
}
_onedrive_fragen() {
    [ -n "$OPT_OD_CLIENT_ID" ] || _frage OPT_OD_CLIENT_ID "OneDrive-Client-ID" "" \
        "--onedrive-client-id (OFFSITE_ONEDRIVE_CLIENT_ID)" _od_client_gueltig || return
    _pruefen "$OPT_OD_CLIENT_ID" _od_client_gueltig "OFFSITE_ONEDRIVE_CLIENT_ID" || return
    [ -n "$OPT_OD_TOKEN" ] || _frage OPT_OD_TOKEN "OneDrive-Token (einzeiliges JSON, ohne Anzeige)" "" \
        "OFFSITE_ONEDRIVE_TOKEN" _od_token_gueltig "" geheim || return
    _pruefen "$OPT_OD_TOKEN" _od_token_gueltig "OFFSITE_ONEDRIVE_TOKEN (einzeiliges JSON mit access_token, refresh_token, expiry)" || return
    [ -n "$OPT_OD_DRIVE_ID" ] || _frage OPT_OD_DRIVE_ID "OneDrive-Laufwerks-ID (drive_id)" "" \
        "--onedrive-drive-id (OFFSITE_ONEDRIVE_DRIVE_ID)" _od_drive_id_gueltig || return
    _pruefen "$OPT_OD_DRIVE_ID" _od_drive_id_gueltig "OFFSITE_ONEDRIVE_DRIVE_ID" || return
    [ -n "$OPT_OD_DRIVE_TYPE" ] || _frage OPT_OD_DRIVE_TYPE "Laufwerkstyp: personal, business oder documentLibrary" "" \
        "--onedrive-drive-type personal|business|documentLibrary" _od_drive_type_gueltig || return
    _pruefen "$OPT_OD_DRIVE_TYPE" _od_drive_type_gueltig "OFFSITE_ONEDRIVE_DRIVE_TYPE" || return
    _onedrive_abschnitt
}

# ── rclone_typ (Positivliste oben, RC-REGISTER) ──────────────────────────────
# Nur über die Umgebung, auch ohne --yes (Werte gehören nicht ins Terminal-Echo und
# nicht in die Prozessliste). Fehlermeldungen nennen Variable oder Option, nie den Wert.

# Registerschlüssel, sortiert, einer je Zeile (--typen).
_rc_typen() {
    printf '%s\n' "$_RC_REGISTER" | awk -F'|' 'NF == 6 { print $1 }' | LC_ALL=C sort -u
}
# Zeilen des Registers für einen Typ, in Registerreihenfolge (leer = unbekannt).
_rc_register_zeilen() {
    printf '%s\n' "$_RC_REGISTER" | awk -F'|' -v t="$1" 'NF == 6 && $1 == t'
}
# _rc_wert_pruefen MUSTER WERT — MUSTER ist ein ERE oder @name aus _RC_MUSTER.
_rc_wert_pruefen() {
    local LC_ALL=C re="$1"
    if [ "${re#@}" != "$re" ]; then
        re="${_RC_MUSTER[$re]:-}"
        [ -n "$re" ] || return 1
    fi
    [ "${#2}" -le 16384 ] && [[ "$2" =~ $re ]]
}
# Ordner am Ziel: nach Muster, und weder . noch .. als Abschnitt.
_rc_basis_gueltig() {   # _rc_basis_gueltig MUSTER WERT
    _rc_wert_pruefen "$1" "$2" || return 1
    case "/$2/" in */./*|*/../*) return 1 ;; esac
}
# Ein base64-Wert, dekodiert. Abgelehnt: kein base64, NUL, Zeilenumbruch,
# Wagenrücklauf (gezählt vor der Kommandoersetzung, die NUL und Zeilenenden schluckte).
# Mit drittem Argument „zeilen“ ist der Zeilenumbruch erlaubt (die Liste selbst).
_rc_b64_lesen() {   # _rc_b64_lesen BASE64 VARIABLE [zeilen]
    local LC_ALL=C _roh="$1" _weg='\000\012\015' _alle _ohne _dekodiert
    [ -z "${3:-}" ] || _weg='\000\015'
    [[ "$_roh" =~ ^[A-Za-z0-9+/]*={0,2}$ ]] || return 1
    _alle="$(printf '%s' "$_roh" | base64 -d 2>/dev/null | wc -c)" || return 1
    _ohne="$(printf '%s' "$_roh" | base64 -d 2>/dev/null | tr -d "$_weg" | wc -c)" || return 1
    [ "$_alle" -gt 0 ] && [ "$_alle" -eq "$_ohne" ] || return 1
    # Ein Zeilenende am Schluss schluckt die Kommandoersetzung — bei Werten ist es oben schon abgelehnt.
    _dekodiert="$(printf '%s' "$_roh" | base64 -d 2>/dev/null)" || return 1
    printf -v "$2" '%s' "$_dekodiert"
}

# _rc_abschnitt — baut ZIEL_TYP, ZIEL_BASIS, ZIEL_ABSCHNITT aus Register und Umgebung
# (OFFSITE_RC_TYP, OFFSITE_RC_OPTIONEN, OFFSITE_RC_BASIS). Mit --neu kommen fehlende
# Optionen und die Basis aus der bisherigen rclone.conf des Ziels — nur Optionen dieses
# Typs, verschleierte wörtlich (wie Passwort und Salt der Verschlüsselung).
RC_TYP=""
_rc_abschnitt() {
    local zeilen liste zeile name b64 wert alt_conf="" alt_typ alt_remote typ backend option muster versch pflicht
    local -A werte=() erlaubt=() verschleiert=()
    RC_TYP="$OPT_RC_TYP"
    if [ -z "$RC_TYP" ] || ! zeilen="$(_rc_register_zeilen "$RC_TYP")" || [ -z "$zeilen" ]; then
        _fehler "OFFSITE_RC_TYP fehlt oder ist unbekannt (scripts/offsite-einrichten.sh --typen nennt die bekannten)."
        return 2
    fi
    if [ -n "$OPT_NEU" ]; then
        alt_typ="$(_ziel_alt_wert OFFSITE_RC_TYP)"
        if [ "$(_ziel_alt_wert OFFSITE_ART)" != rclone_typ ] || [ "$alt_typ" != "$RC_TYP" ]; then
            _fehler "OFFSITE_RC_TYP: Die Art eines Ziels wechselt beim Ändern nicht — dafür ein neues Ziel anlegen."
            return 2
        fi
        alt_conf="$ZIEL_DIR/rclone.conf"
    fi
    # Erlaubte Optionen dieses Typs
    while IFS='|' read -r typ backend option muster versch pflicht; do
        [ "$option" != @basis ] || continue
        case "$muster" in =*) continue ;; esac
        erlaubt[$option]="$muster"
        [ "$versch" != 1 ] || verschleiert[$option]=1
    done <<< "$zeilen"
    # Optionen aus dem Auftrag: base64 von Zeilen option=<base64(wert)>
    if [ -n "${OFFSITE_RC_OPTIONEN:-}" ]; then
        if ! _rc_b64_lesen "$OFFSITE_RC_OPTIONEN" liste zeilen; then
            _fehler "OFFSITE_RC_OPTIONEN ist kein gültiges base64."
            return 2
        fi
        while IFS= read -r zeile || [ -n "$zeile" ]; do
            [ -n "$zeile" ] || continue
            name="${zeile%%=*}"; b64="${zeile#*=}"
            if [ "$name" = "$zeile" ] || [[ ! "$name" =~ ^[a-z0-9_]{1,64}$ ]]; then
                _fehler "OFFSITE_RC_OPTIONEN: eine Zeile ist keine Option der Form name=base64."
                return 2
            fi
            if [ -z "${erlaubt[$name]+x}" ]; then
                _fehler "OFFSITE_RC_OPTIONEN: Option '$name' gibt es für $RC_TYP nicht (Positivliste)."
                return 2
            fi
            if [ -n "${werte[$name]+x}" ]; then
                _fehler "OFFSITE_RC_OPTIONEN: Option '$name' steht doppelt."
                return 2
            fi
            if ! _rc_b64_lesen "$b64" wert || [ -z "$wert" ] || ! _rc_wert_pruefen "${erlaubt[$name]}" "$wert"; then
                _fehler "OFFSITE_RC_OPTIONEN: Wert der Option '$name' ist ungültig."
                return 2
            fi
            # GCS: nur ein Dienstkonto (wie offsite_register._dienstkonto). Ein external_account mit
            # credential_source liefe als Befehl oder Dateizugriff auf dem Host.
            if [ "$name" = service_account_credentials ] \
                && { [[ ! "$wert" =~ \"type\"[[:space:]]*:[[:space:]]*\"service_account\" ]] || [[ "$wert" == *credential_source* ]]; }; then
                _fehler "OFFSITE_RC_OPTIONEN: service_account_credentials ist kein Dienstkonto (type service_account)."
                return 2
            fi
            werte[$name]="$wert"
        done <<< "$liste"
    fi
    # Eigene OAuth-App nur ganz (wie offsite_register.PAARE): mit einer Hälfte bestünde die
    # Probe, und die erste Erneuerung des Tokens scheiterte erst nach der Wartezeit.
    if [ -n "${erlaubt[client_id]+x}" ] && [ -n "${erlaubt[client_secret]+x}" ] \
        && [ "${werte[client_id]+x}" != "${werte[client_secret]+x}" ]; then
        _fehler "OFFSITE_RC_OPTIONEN: client_id und client_secret nur zusammen (eigene OAuth-App)."
        return 2
    fi
    # Basis
    ZIEL_BASIS="${OFFSITE_RC_BASIS:-}"
    if [ -z "$ZIEL_BASIS" ] && [ -n "$alt_conf" ]; then
        alt_remote="$(_konf_wert "$CRYPT_REMOTE" remote "$alt_conf")"
        ZIEL_BASIS="${alt_remote#"$ZIEL_REMOTE":}"
        ZIEL_BASIS="${ZIEL_BASIS%/sicherungen}"
        [ "$ZIEL_BASIS" != "$alt_remote" ] || ZIEL_BASIS=""
    fi
    muster="$(printf '%s\n' "$zeilen" | awk -F'|' '$3 == "@basis" { print $4; exit }')"
    if [ -z "$ZIEL_BASIS" ] || ! _rc_basis_gueltig "$muster" "$ZIEL_BASIS"; then
        _fehler "OFFSITE_RC_BASIS fehlt oder ist ungültig (Ordner am Ziel, z. B. bucket/convoyplan; ohne . und ..)."
        return 2
    fi
    # Abschnitt in Registerreihenfolge; Verschleiern über stdin (_obscure), nie als Argument.
    backend="$(printf '%s\n' "$zeilen" | head -n 1 | cut -d'|' -f2)"
    ZIEL_TYP="$backend"
    ZIEL_ABSCHNITT="type = $backend"
    while IFS='|' read -r typ backend option muster versch pflicht; do
        [ "$option" != @basis ] || continue
        case "$muster" in
            =*) ZIEL_ABSCHNITT="$ZIEL_ABSCHNITT
$option = ${muster#=}"; continue ;;
        esac
        if [ -n "${werte[$option]+x}" ]; then
            wert="${werte[$option]}"
            if [ -n "${verschleiert[$option]+x}" ]; then
                wert="$(_obscure "$wert")" || { _fehler "rclone obscure gescheitert."; _meldung rclone_image; return 1; }
            fi
        elif [ -n "$alt_conf" ] && wert="$(_konf_wert "$ZIEL_REMOTE" "$option" "$alt_conf")" && [ -n "$wert" ]; then
            if [ -n "${verschleiert[$option]+x}" ]; then
                _wert_gueltig "$wert" || wert=""
            else
                _rc_wert_pruefen "$muster" "$wert" || wert=""
            fi
            if [ -z "$wert" ]; then
                _fehler "Option '$option' in der bisherigen rclone.conf ist ungültig — bitte neu angeben."
                return 2
            fi
        else
            if [ "$pflicht" = 1 ]; then
                _fehler "OFFSITE_RC_OPTIONEN: Pflichtoption '$option' fehlt."
                return 2
            fi
            continue
        fi
        ZIEL_ABSCHNITT="$ZIEL_ABSCHNITT
$option = $wert"
    done <<< "$zeilen"
}

# ── Fragen ───────────────────────────────────────────────────────────────────
_art_und_loeschen_pruefen() {
    if [ "$OPT_LOESCHEN" = anbieter ] && [ -n "$OPT_ART" ] && [ "$OPT_ART" != s3 ]; then
        _fehler "Löschen durch den Anbieter (Object Lock) geht nur mit S3 — ein Ziel der Art '$OPT_ART' kann nur 'server'."
        return 2
    fi
}

# Mit --neu bleibt die Vorlage, was sie war, aber nur bei gleicher Art: ein Wasabi-Ziel,
# dessen Zugang auf WebDAV wechselt, hieße sonst in Liste und Mails weiter „Wasabi“.
_vorlage_erben() {
    [ -n "$OPT_NEU" ] && [ -z "$OPT_VORLAGE" ] || return 0
    [ "$OPT_ART" = "$(_ziel_alt_wert OFFSITE_ART)" ] || return 0
    OPT_VORLAGE="$(_ziel_alt_wert OFFSITE_VORLAGE)"
    _vorlage_gueltig "$OPT_VORLAGE" || OPT_VORLAGE=""
}

_fragen() {
    [ -n "$OPT_ART" ] || _frage OPT_ART "Art des Ziels: s3 (S3, auch mit Object Lock), webdav, sftp, onedrive, rclone (fertige Konfiguration) oder rclone_typ (nur über OFFSITE_RC_*)" \
        s3 "--art s3|rclone|webdav|sftp|onedrive|rclone_typ" _art_gueltig || return
    _art_und_loeschen_pruefen || return
    _vorlage_erben
    if [ "$OPT_ART" = s3 ]; then
        if [ -z "$OPT_ENDPOINT_GESETZT" ]; then
            _frage OPT_ENDPOINT "S3-Endpoint (leer = AWS)" "" "--s3-endpoint" _endpoint_gueltig frei || return
        fi
        _pruefen "$OPT_ENDPOINT" _endpoint_gueltig "OFFSITE_S3_ENDPOINT" || return
        [ -n "$OPT_BUCKET" ] || _frage OPT_BUCKET "Bucket (optional mit Präfix: bucket/präfix)" "" \
            "--s3-bucket (OFFSITE_S3_BUCKET)" _bucket_gueltig || return
        _pruefen "$OPT_BUCKET" _bucket_gueltig "OFFSITE_S3_BUCKET" || return
        [ -n "$OPT_ACCESS" ] || _frage OPT_ACCESS "S3-Zugangsschlüssel (Access Key)" "" \
            "OFFSITE_S3_ACCESS_KEY" _wert_gueltig || return
        _pruefen "$OPT_ACCESS" _wert_gueltig "OFFSITE_S3_ACCESS_KEY" || return
        [ -n "$OPT_SECRET" ] || _frage OPT_SECRET "S3-Geheimschlüssel (Secret Key, ohne Anzeige)" "" \
            "OFFSITE_S3_SECRET_KEY" _wert_gueltig "" geheim || return
        _pruefen "$OPT_SECRET" _wert_gueltig "OFFSITE_S3_SECRET_KEY" || return
        if [ -z "$OPT_REGION_GESETZT" ]; then
            _frage OPT_REGION "S3-Region (leer = keine)" "" "--s3-region" _region_gueltig frei || return
        fi
        _pruefen "$OPT_REGION" _region_gueltig "OFFSITE_S3_REGION" || return
        [ -n "$OPT_LOESCHEN" ] || _frage OPT_LOESCHEN \
            "Wer löscht alte Kopien? anbieter (Object Lock, Sperrfrist am Bucket) oder server" \
            anbieter "--loeschen anbieter|server" _loeschen_gueltig || return
        _s3_abschnitt
    elif [ "$OPT_ART" = webdav ]; then
        _webdav_fragen || return
        OPT_LOESCHEN=server
    elif [ "$OPT_ART" = sftp ]; then
        _sftp_fragen || return
        OPT_LOESCHEN=server
    elif [ "$OPT_ART" = onedrive ]; then
        _onedrive_fragen || return
        OPT_LOESCHEN=server
    elif [ "$OPT_ART" = rclone_typ ]; then
        _rc_abschnitt || return
        # Ohne eigene Vorlage heißt sie wie der Registerschlüssel.
        [ -n "$OPT_VORLAGE" ] || OPT_VORLAGE="$RC_TYP"
        OPT_LOESCHEN=server
    else
        if [ -z "$OPT_REMOTE_KONFIG_GESETZT" ] && [ -z "$OPT_YES" ]; then
            _frage OPT_REMOTE_KONFIG "Pfad zu einer fertigen Remote-Konfiguration (leer = jetzt mit rclone config anlegen)" \
                "" "--remote-konfig" _immer frei || return
        fi
        if [ -z "$OPT_REMOTE_KONFIG" ]; then
            if [ -n "$OPT_YES" ]; then
                _fehler "Mit --yes und --art rclone bitte OFFSITE_REMOTE_KONFIG (--remote-konfig) angeben."
                return 2
            fi
            _remote_interaktiv || return
        fi
        _remote_uebernehmen "$OPT_REMOTE_KONFIG" || return
        _art_und_loeschen_pruefen || return
        OPT_LOESCHEN=server
    fi
    if [ -z "$OPT_TAGE" ]; then
        local text="Aufbewahrung in Tagen"
        [ "$OPT_LOESCHEN" != anbieter ] || text="$text (gleich der Standard-Sperrfrist des Buckets)"
        _frage OPT_TAGE "$text" 30 "--tage N" _tage_gueltig || return
    fi
    _pruefen "$OPT_TAGE" _tage_gueltig "OFFSITE_AUFBEWAHRUNG_TAGE" || return
}
_art_gueltig() {
    case "$1" in s3|rclone|webdav|sftp|onedrive|rclone_typ) return 0 ;; *) return 1 ;; esac
}
_loeschen_gueltig() { [ "$1" = anbieter ] || [ "$1" = server ]; }
_immer() { return 0; }

_geheimnisse() {
    [ -z "$OPT_CRYPT_AUS_BESTAND" ] || return 0   # kommt verschleiert aus dem Bestand
    if [ -z "$CRYPT_PASSWORT" ]; then
        CRYPT_PASSWORT="$(_geheimnis_erzeugen)"
    elif ! _crypt_gueltig "$CRYPT_PASSWORT"; then
        _fehler "OFFSITE_CRYPT_PASSWORT: mindestens 16 Zeichen, ohne Leerzeichen."; return 2
    fi
    if [ -z "$CRYPT_SALT" ]; then
        CRYPT_SALT="$(_geheimnis_erzeugen)"
    elif ! _crypt_gueltig "$CRYPT_SALT"; then
        _fehler "OFFSITE_CRYPT_SALT: mindestens 16 Zeichen, ohne Leerzeichen."; return 2
    fi
}

# ── Schreiben ────────────────────────────────────────────────────────────────
CRYPT_ABSCHNITT=""

# _konfig_schreiben DIR — rclone.conf als Arbeitsdatei (600, Verzeichnis 700);
# rclone.conf und ziel.env entstehen erst in _uebernehmen.
_konfig_schreiben() {
    local dir="$1" pw salz
    if [ -n "$OPT_CRYPT_AUS_BESTAND" ]; then
        pw="$CRYPT_PW_OBSCURED"; salz="$CRYPT_SALT_OBSCURED"
    else
        pw="$(_obscure "$CRYPT_PASSWORT")" || { _fehler "rclone obscure gescheitert."; _meldung rclone_image; return 1; }
        salz="$(_obscure "$CRYPT_SALT")" || { _fehler "rclone obscure gescheitert."; _meldung rclone_image; return 1; }
    fi
    CRYPT_ABSCHNITT="[$CRYPT_REMOTE]
type = crypt
remote = $ZIEL_REMOTE:$ZIEL_BASIS/sicherungen
filename_encryption = standard
directory_name_encryption = true
password = $pw
password2 = $salz"
    _konfig_dir_anlegen || return 1
    (
        umask 077
        {
            echo "# ConvoyPlan — Kopie außer Haus, eingerichtet mit scripts/offsite-einrichten.sh"
            echo "# am $(date -u +%Y-%m-%dT%H:%M:%SZ). scripts/offsite.sh geht nur über [$CRYPT_REMOTE]."
            echo
            echo "[$ZIEL_REMOTE]"
            printf '%s\n' "$ZIEL_ABSCHNITT"
            echo
            printf '%s\n' "$CRYPT_ABSCHNITT"
        } > "$dir/$ARBEITSKONFIG"
    ) || return 1
    chmod 600 "$dir/$ARBEITSKONFIG" || return 1
}

# _uebernehmen DIR — macht die Einrichtung wirksam: rclone.conf, dann ziel.env.
_uebernehmen() {
    local dir="$1"
    mv -f "$dir/$ARBEITSKONFIG" "$dir/rclone.conf"
    chmod 600 "$dir/rclone.conf"
    (
        umask 077
        {
            echo "# ConvoyPlan — Kopie außer Haus (scripts/offsite-einrichten.sh, $(date -u +%Y-%m-%dT%H:%M:%SZ))"
            echo "# Gelesen von scripts/offsite.sh als KEY=value, nicht ausgeführt."
            echo "OFFSITE_NAME=$OPT_NAME"
            echo "OFFSITE_ART=$OPT_ART"
            echo "OFFSITE_LOESCHEN=$OPT_LOESCHEN"
            echo "OFFSITE_AUFBEWAHRUNG_TAGE=$OPT_TAGE"
            echo "OFFSITE_PAUSIERT=${ZIEL_PAUSIERT:-0}"
            echo "OFFSITE_AKTIV_AB=$OPT_AKTIV_AB"
            echo "OFFSITE_ANGELEGT_VON=$OPT_ANGELEGT_VON"
            echo "OFFSITE_VORLAGE=$OPT_VORLAGE"
            [ "$OPT_ART" != rclone_typ ] || echo "OFFSITE_RC_TYP=$RC_TYP"
            [ -z "${ZIEL_HOSTKEY:-}" ] || echo "OFFSITE_HOSTKEY=$ZIEL_HOSTKEY"
        } > "$dir/.ziel.env.tmp"
    )
    chmod 600 "$dir/.ziel.env.tmp"
    mv -f "$dir/.ziel.env.tmp" "$dir/ziel.env"
}

# ── Proben ───────────────────────────────────────────────────────────────────
PROBE=""
PROBE_INHALT=""

# Ist der Ordner der Sicherungen am Ziel schon belegt (frühere Einrichtung),
# passt ein neu erzeugtes Passwort nicht zu dem, was dort liegt: crypt
# überspränge die fremden Namen still, und neue und alte Kopie lägen unlesbar
# nebeneinander. Dann nur mit Passwort UND Salt der alten Einrichtung
# (OFFSITE_CRYPT_PASSWORT, OFFSITE_CRYPT_SALT), und die Namen müssen sich damit
# entschlüsseln lassen: das crypt-Remote muss etwas listen. Ein Tippfehler in
# einem der beiden Werte zeigt sich so hier und nicht erst nach dem Upload.
_ziel_belegt_pruefen() {
    local rc=0 inhalt klar
    inhalt="$(_rclone lsf --max-depth 1 "$ZIEL_REMOTE:$ZIEL_BASIS/sicherungen")" || rc=$?
    case "$rc" in
        0|3) ;;
        *) _fehler "Das Ziel ist nicht lesbar (Zugang, Bucket, Netz?)."; _meldung ziel_unlesbar; return 1 ;;
    esac
    [ -n "$inhalt" ] || return 0
    if [ -z "$OPT_CRYPT_AUS_BESTAND" ] && { [ -z "$CRYPT_PASSWORT_GEGEBEN" ] || [ -z "$CRYPT_SALT_GEGEBEN" ]; }; then
        _fehler "Am Ziel liegt unter $ZIEL_BASIS/sicherungen schon etwas (frühere Einrichtung?)."
        _fehler "Entweder einen anderen Bucket/Präfix wählen, oder Passwort UND Salt der alten"
        _fehler "Einrichtung über OFFSITE_CRYPT_PASSWORT und OFFSITE_CRYPT_SALT mitgeben."
        _fehler "Siehe Wiki, Installation und Setup, „Kopie außer Haus“."
        _meldung ziel_belegt
        return 1
    fi
    rc=0
    klar="$(_rclone lsf --max-depth 1 "$CRYPT_REMOTE:")" || rc=$?
    if [ "$rc" -ne 0 ] || [ -z "$klar" ]; then
        _fehler "Passwort oder Salt passen nicht zur vorhandenen Kopie am Ziel: die Namen lassen"
        _fehler "sich damit nicht entschlüsseln. Es wurde nichts eingerichtet. Werte prüfen oder"
        _fehler "einen anderen Bucket/Präfix wählen — Siehe Wiki, Installation und Setup, „Kopie außer Haus“."
        _meldung crypt_passt_nicht
        return 1
    fi
}

# Erreichbarkeit über das crypt-Remote. Ob Passwort und Salt zu Vorhandenem
# passen, sagt das nicht (crypt überspringt unlesbare Namen) — dafür
# _ziel_belegt_pruefen. Exit 3 = Verzeichnis fehlt, beim ersten Mal normal.
_crypt_pruefen() {
    local rc=0
    _rclone lsf --max-depth 1 "$CRYPT_REMOTE:" >/dev/null || rc=$?
    case "$rc" in
        0|3) return 0 ;;
        *) _fehler "Das Ziel ist über $CRYPT_REMOTE nicht lesbar (Zugang, Bucket, Netz?)."; _meldung ziel_unlesbar; return 1 ;;
    esac
}

# _probe — kleine Datei hoch, herunter, vergleichen. Unter <basis>/.probe/, außerhalb
# des crypt-Ordners: offsite.sh sieht sie nie als Sicherung.
_probe() {
    local zeit zurueck
    zeit="$(date -u +%Y%m%dT%H%M%SZ)"
    PROBE="$ZIEL_REMOTE:$ZIEL_BASIS/.probe/convoyplan-$zeit-$(_geheimnis_erzeugen | head -c 8).txt"
    PROBE_INHALT="ConvoyPlan-Probe $zeit $(_geheimnis_erzeugen)"
    echo "Probe: lade eine kleine Datei hoch ($PROBE)…"
    if ! printf '%s\n' "$PROBE_INHALT" | _rclone rcat "$PROBE"; then
        _fehler "Probe-Upload gescheitert (Zugang, Bucket, Netz?)."; _meldung probe; return 1
    fi
    if ! zurueck="$(_rclone cat "$PROBE")"; then
        _fehler "Probe-Download gescheitert."; _meldung probe; return 1
    fi
    if [ "$zurueck" != "$PROBE_INHALT" ]; then
        _fehler "Probe-Download weicht vom Upload ab — das Ziel liefert nicht, was es bekommen hat."; _meldung probe; return 1
    fi
    echo "  ✓ Probe hoch- und heruntergeladen, Inhalt gleich."
}

# _loeschprobe — nur bei anbieter (S3). Ein Löschen ohne Version-ID legt auf
# einem versionierten Bucket nur einen Löschmarker an und bewiese nichts; rclone
# schickt die Version-ID nur bei einem Namen mit Versionsendung
# (-vJJJJ-MM-TT-HHMMSS-mmm, lib/version) und --s3-versions. Die aktuelle Version
# trägt in der Liste keine Endung. Deshalb:
#   1. Löschmarker setzen (einfaches Löschen) — die Probe wird eine ältere Version,
#   2. `lsf --s3-versions` nennt sie jetzt mit Endung, genau eine,
#   3. genau diese Version endgültig löschen — muss scheitern,
#   4. danach muss sie noch in der Liste stehen.
# Bestanden nur bei 3 gescheitert und 4 vorhanden; gelöscht und weg = keine
# Sperrfrist; alles andere = nicht schlüssig. Nie im Zweifel annehmen.
# Ein Scheitern in 3 zählt nur, wenn es eine Ablehnung ist: rclone wiederholt
# Netzfehler zwar selbst, gibt aber nach ein paar Versuchen auf — und ein
# Zeitüberlauf beim Löschen bei danach erreichbarer Liste sähe sonst aus wie
# eine Sperre. Meldet rclone einen Netz- oder Serverfehler, ist es nicht schlüssig.
_LOESCH_NETZFEHLER='timeout|timed out|connection refused|connection reset|no such host|dial tcp|unexpected eof|tls handshake|network is unreachable|internalerror|internal error|serviceunavailable|service unavailable|slowdown|requesttimeout|bad gateway|gateway timeout|status code: 5[0-9][0-9]|http 5[0-9][0-9]'
_netzfehler() { printf '%s\n' "$1" | grep -qiE -- "$_LOESCH_NETZFEHLER"; }
_versionen_der_probe() {   # gibt die Namen der Probe mit Versionsendung aus
    local verz="$1" name="$2" basis endung liste
    basis="${name%.*}"; endung="${name##*.}"
    liste="$(_rclone lsf --s3-versions "$verz")" || return 1
    printf '%s\n' "$liste" | grep -E "^${basis}-v[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{6}-[0-9]{3}\.${endung}\$" || true
}
_nicht_schluessig() {
    _fehler "Löschprobe nicht schlüssig: $1"
    _fehler "Object Lock (mit Versionierung) und eine Standard-Sperrfrist am Bucket prüfen,"
    _fehler "oder mit --loeschen server einrichten. Es wurde nichts gespeichert."
    _meldung loeschprobe_unschluessig
    return 1
}
_loeschprobe() {
    local verz name version nachher
    verz="${PROBE%/*}"; name="${PROBE##*/}"
    echo "Löschprobe: versuche, genau die Version der Probe endgültig zu löschen…"
    _rclone deletefile "$PROBE" || { _nicht_schluessig "Der Löschmarker ließ sich nicht setzen."; return 1; }
    version="$(_versionen_der_probe "$verz" "$name")" \
        || { _nicht_schluessig "Die Versionen am Ziel ließen sich nicht auflisten."; return 1; }
    if [ -z "$version" ] || [ "$(printf '%s\n' "$version" | wc -l | tr -d ' ')" != 1 ]; then
        _nicht_schluessig "Keine eindeutige Version der Probe gefunden (Bucket ohne Versionierung?)."
        return 1
    fi
    local fehlertext rc=0
    fehlertext="$(_rclone deletefile --s3-versions "$verz/$version" 2>&1 >/dev/null)" || rc=$?
    # Die Ausgabe von rclone gehört auf den Schirm dessen, der einrichtet.
    [ -z "$fehlertext" ] || printf '%s\n' "$fehlertext" >&2
    if [ "$rc" -eq 0 ]; then
        nachher="$(_versionen_der_probe "$verz" "$name")" \
            || { _nicht_schluessig "Die Versionen am Ziel ließen sich nicht auflisten."; return 1; }
        if ! printf '%s\n' "$nachher" | grep -Fxq -- "$version"; then
            _fehler "Die Probe ließ sich endgültig löschen: Am Bucket fehlt eine Standard-Sperrfrist"
            _fehler "(Object Lock, Default Retention). Ein übernommener Server könnte die Kopie löschen."
            _fehler "Sperrfrist am Bucket einstellen (Wiki: Installation und Setup, Kopie außer Haus)"
            _fehler "oder mit --loeschen server einrichten. Es wurde nichts gespeichert."
            _meldung loeschprobe_keine_sperre
            return 1
        fi
        _nicht_schluessig "Das Löschen meldete Erfolg, die Version steht aber noch da."
        return 1
    fi
    if _netzfehler "$fehlertext"; then
        _nicht_schluessig "Der Löschversuch scheiterte an einem Netz- oder Serverfehler, nicht an einer Sperre — später erneut versuchen."
        return 1
    fi
    nachher="$(_versionen_der_probe "$verz" "$name")" \
        || { _nicht_schluessig "Die Versionen am Ziel ließen sich nach dem Versuch nicht auflisten."; return 1; }
    if ! printf '%s\n' "$nachher" | grep -Fxq -- "$version"; then
        _nicht_schluessig "Das Löschen scheiterte, die Version ist aber weg."
        return 1
    fi
    echo "  ✓ Der Anbieter lehnt das endgültige Löschen mit diesem Zugang ab (Object Lock"
    echo "    oder fehlendes Löschrecht) — auch ein übernommener Server kann nicht löschen."
    echo "  Die Probe bleibt bis zum Ende der Sperrfrist liegen: ${verz#*:}/$version"
    echo "  (unter .probe/, außerhalb der Sicherungen — offsite.sh fasst sie nicht an)."
}

# Bei server darf die Probe wieder weg; scheitert das, bleibt sie eben liegen.
_probe_wegraeumen() {
    _rclone deletefile "$PROBE" >/dev/null 2>&1 || true
    _rclone rmdir "$ZIEL_REMOTE:$ZIEL_BASIS/.probe" >/dev/null 2>&1 || true
}

# ── Schlüssel bestätigen ────────────────────────────────────────────────────
_bestaetigen() {
    local i eingabe
    if [ -n "$OPT_CRYPT_AUS_BESTAND" ]; then
        echo "Verschlüsselung: Passwort und Salt des bestehenden Ziels übernommen (nichts Neues zu notieren)."
        return 0
    fi
    cat <<TEXT

════════════════════════════════════════════════════════════════════════
 Schlüssel der Kopie außer Haus — jetzt notieren und GETRENNT vom Server
 aufbewahren. Ohne beide ist die Kopie wertlos; angezeigt wird das nur jetzt.

   crypt-Passwort: $CRYPT_PASSWORT
   crypt-Salt:     $CRYPT_SALT

 Ausschnitt der rclone.conf zum Aufheben (Zugang zum Ziel gibt es notfalls
 neu beim Anbieter):

$CRYPT_ABSCHNITT
════════════════════════════════════════════════════════════════════════

TEXT
    if [ -n "$OPT_YES" ]; then
        echo "(--yes: Die Schlüssel wurden nur ausgegeben, nicht bestätigt.)"
        return 0
    fi
    for i in 1 2 3; do
        printf 'Zur Bestätigung die letzten vier Zeichen des Passworts eingeben: ' >&2
        _tty_lesen eingabe || return 1
        [ "$eingabe" = "${CRYPT_PASSWORT: -4}" ] && return 0
        [ "$i" -lt 3 ] && echo "  Stimmt nicht — bitte noch einmal vom Notierten abschreiben." >&2
    done
    _fehler "Dreimal falsch bestätigt — es wurde nichts gespeichert."
    _meldung eingabe
    return 1
}

# ── Ablauf ───────────────────────────────────────────────────────────────────
FERTIG=""
NUR_PROBE=""   # --nur-loeschprobe: die bestehende rclone.conf ist die Arbeitskonfiguration, nichts wird entfernt
_aufraeumen() {
    [ -z "$KONFIG_DIR" ] && return 0
    [ -z "$NUR_PROBE" ] || return 0
    if [ -z "$FERTIG" ]; then
        rm -f "${KONFIG_DIR:?}/$ARBEITSKONFIG" "${KONFIG_DIR:?}/.ziel.env.tmp"
    fi
    [ -z "$TEMP_REMOTE" ] || rm -f "$TEMP_REMOTE"
    if [ -z "$FERTIG" ] && [ -n "$HOSTKEY_GESCHRIEBEN" ]; then rm -f "${KONFIG_DIR:?}/known_hosts"; fi
    [ -z "$KONFIG_DIR_ANGELEGT" ] || [ -n "$FERTIG" ] || rmdir "$KONFIG_DIR" 2>/dev/null || true
}

# EXIT: Aufräumen und der eine Ergebniscode. Ohne eigenen Code: Erfolg = ok, jeder
# andere Ausgang = eingabe (falscher Aufruf, fehlender Wert, kein Terminal).
_beenden() {
    local rc=$?
    _aufraeumen
    if [ -n "$OPT_MELDUNG_DATEI" ] && [ -z "$MELDUNG_UNTERDRUECKEN" ]; then
        if [ "$rc" -eq 0 ]; then MELDUNG=ok; else _meldung eingabe; fi
        printf '%s\n' "$MELDUNG" > "$OPT_MELDUNG_DATEI" 2>/dev/null || true
    fi
    return "$rc"
}

# Vorab: gibt es das Ziel (bzw. bei --neu: ohne neu/), und woher kommen die Vorgaben?
ZIEL_PAUSIERT=""
_ziel_pruefen() {
    if [ -n "$OPT_NEU" ]; then
        if [ ! -f "$ZIEL_DIR/ziel.env" ] || [ ! -f "$ZIEL_DIR/rclone.conf" ]; then
            _fehler "--neu: das Ziel '$OPT_ZIEL' ist nicht eingerichtet ($ZIEL_DIR)."
            _meldung eingabe
            return 2
        fi
        if [ -e "$KONFIG_DIR" ]; then
            _fehler "Für das Ziel '$OPT_ZIEL' wartet schon eine Änderung ($KONFIG_DIR)."
            _fehler "Erst aktivieren oder verwerfen, dann neu anlegen."
            _meldung vorhanden
            return 1
        fi
        # Name, Anleger und Pause bleiben, was sie waren.
        [ -n "$OPT_NAME_GESETZT" ] || OPT_NAME="$(_ziel_alt_wert OFFSITE_NAME)"
        [ -n "$OPT_NAME" ] || OPT_NAME="$OPT_ZIEL"
        [ -n "$OPT_ANGELEGT_VON_GESETZT" ] || OPT_ANGELEGT_VON="$(_ziel_alt_wert OFFSITE_ANGELEGT_VON)"
        ZIEL_PAUSIERT="$(_ziel_alt_wert OFFSITE_PAUSIERT)"
        if [ -n "$OPT_CRYPT_AUS_BESTAND" ] && ! _crypt_aus_bestand "$ZIEL_DIR/rclone.conf"; then
            _fehler "--crypt-aus-bestand: in $ZIEL_DIR/rclone.conf stehen Passwort und Salt von [$CRYPT_REMOTE] nicht."
            _meldung eingabe
            return 2
        fi
    elif [ -e "$ZIEL_DIR" ]; then
        _fehler "Das Ziel '$OPT_ZIEL' ist in $ZIEL_DIR bereits eingerichtet."
        _fehler "Zum Neueinrichten $ZIEL_DIR beiseitelegen (umbenennen, nicht löschen)."
        _fehler "Dasselbe Ziel weiter nutzen: Passwort und Salt der alten Einrichtung über"
        _fehler "OFFSITE_CRYPT_PASSWORT und OFFSITE_CRYPT_SALT mitgeben — mit neuen wäre die"
        _fehler "vorhandene Kopie nicht mehr lesbar."
        _meldung vorhanden
        return 1
    fi
}

# Wert aus einem Abschnitt einer rclone.conf (nur lesen).
_konf_wert() {   # _konf_wert ABSCHNITT SCHLÜSSEL DATEI
    awk -v abschnitt="[$1]" -v schluessel="$2" '
        /^[ \t]*\[/ { z = $0; gsub(/[ \t\r]/, "", z); drin = (z == abschnitt); next }
        drin {
            i = index($0, "="); if (i == 0) next
            k = substr($0, 1, i - 1); gsub(/^[ \t]+|[ \t]+$/, "", k)
            if (k != schluessel) next
            v = substr($0, i + 1); gsub(/^[ \t]+|[ \t\r]+$/, "", v)
            print v; exit
        }' "$3" 2>/dev/null || true
}

# --nur-loeschprobe: Probe und Löschprobe gegen die bestehende rclone.conf eines S3-Ziels.
# Schreibt nichts (NUR_PROBE hält _aufraeumen davon ab, die Konfiguration anzufassen).
_nur_loeschprobe() {
    local conf="$ZIEL_DIR/rclone.conf" remote basis
    if [ ! -f "$conf" ]; then
        _fehler "--nur-loeschprobe: das Ziel '$OPT_ZIEL' ist nicht eingerichtet ($ZIEL_DIR)."
        _meldung eingabe
        return 2
    fi
    if [ "$(_ziel_remote_typ "$conf")" != s3 ]; then
        _fehler "--nur-loeschprobe gibt es nur für S3-Ziele (Object Lock)."
        _meldung eingabe
        return 2
    fi
    remote="$(_konf_wert "$CRYPT_REMOTE" remote "$conf")"
    basis="${remote#"$ZIEL_REMOTE":}"; basis="${basis%/sicherungen}"
    if [ "$basis" = "$remote" ] || ! _bucket_gueltig "$basis"; then
        _fehler "--nur-loeschprobe: in $conf steht kein lesbarer Ablageort für [$CRYPT_REMOTE]."
        _meldung eingabe
        return 2
    fi
    NUR_PROBE=1
    KONFIG_DIR="$ZIEL_DIR"
    ARBEITSKONFIG="rclone.conf"
    ZIEL_BASIS="$basis"
    echo "Prüfe die Sperre am Ziel '$OPT_ZIEL' (es wird nichts gespeichert)…"
    _probe || return 1
    _loeschprobe || return 1
}

main() {
    trap _beenden EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    _optionen_lesen "$@" || exit 2
    _pfade_bestimmen || exit 2
    _art_und_loeschen_pruefen || exit 2
    [ -n "${RCLONE:-}" ] || _rclone_image >/dev/null || exit 1
    if [ -n "$OPT_NUR_LOESCHPROBE" ]; then
        local prc=0
        _nur_loeschprobe || prc=$?
        exit "$prc"
    fi
    # Ablage der Einrichtung von vor den Zielen: wird zum Ziel „standard“.
    if [ -z "${OFFSITE_KONFIG_DIR:-}" ]; then
        _alte_ablage_umziehen "$INSTALL_DIR" || { _fehler "Die alte Ablage ließ sich nicht umziehen."; exit 1; }
    fi
    local rc=0
    _ziel_pruefen || rc=$?
    [ "$rc" -eq 0 ] || exit "$rc"
    _fragen || rc=$?
    [ "$rc" -eq 0 ] || exit "$rc"
    _art_und_loeschen_pruefen || exit 2
    _geheimnisse || exit 2

    echo "Richte ein: Ziel '$OPT_ZIEL' vom Typ $ZIEL_TYP, Löschen: $OPT_LOESCHEN, Aufbewahrung $OPT_TAGE Tage."
    [ "$ZIEL_TYP" != sftp ] || _hostkey_holen || exit 1
    _konfig_schreiben "$KONFIG_DIR" || exit 1
    _ziel_belegt_pruefen || exit 1
    _crypt_pruefen || exit 1
    _probe || exit 1
    if [ "$OPT_LOESCHEN" = anbieter ]; then
        _loeschprobe || exit 1
    else
        _probe_wegraeumen
    fi
    _bestaetigen || exit 1
    _uebernehmen "$KONFIG_DIR"
    FERTIG=1
    echo
    if [ -n "$OPT_NEU" ]; then
        echo "✓ Änderung für Ziel '$OPT_ZIEL' vorbereitet ($KONFIG_DIR) — das Ziel selbst ist unverändert."
    else
        echo "✓ Kopie außer Haus eingerichtet: Ziel '$OPT_ZIEL' ($KONFIG_DIR)."
    fi
    if [ -n "$OPT_AKTIV_AB" ]; then
        echo "  Das Ziel wird wirksam ab $OPT_AKTIV_AB; bis dahin wird nichts hochgeladen."
    else
        echo "  Hochgeladen wird nach der nächsten Sicherung oder im Portal mit „Jetzt hochladen“."
    fi
}

[ -n "${OFFSITE_EINRICHTEN_LIB:-}" ] || main "$@"
