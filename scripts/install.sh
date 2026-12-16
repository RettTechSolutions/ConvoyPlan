#!/usr/bin/env bash
# ConvoyPlan-Installer für Linux und macOS.
#
#   curl -fsSL https://convoyplan.de/install.sh | bash
#
# Ohne Rückfragen (Ansible, Cloud-Init, Rollout bei mehreren Organisationen):
#
#   curl -fsSL https://convoyplan.de/install.sh | bash -s -- --yes \
#       --domain convoy.example.org --email it@example.org --region bayern
#
# Alle Optionen: `bash install.sh --help`. Jede Option gibt es auch als
# Umgebungsvariable (CONVOYPLAN_DOMAIN, …); die Kommandozeile gewinnt.
#
# Das Skript lässt sich mit CONVOYPLAN_INSTALL_LIB=1 als Bibliothek laden, ohne
# dass es etwas tut — so prüft scripts/tests/test_install.sh die Entscheidungen
# (Optionen, Prüfungen, .env) ohne Docker.
set -euo pipefail

REPO="RettTechSolutions/ConvoyPlan"
REPO_RAW_BASE="https://raw.githubusercontent.com/${REPO}"

_banner() {
cat <<'BANNER'

   ____                            ____  _
  / ___|___  _ ____   _____  _   _|  _ \| | __ _ _ __
 | |   / _ \| '_ \ \ / / _ \| | | | |_) | |/ _` | '_ \
 | |__| (_) | | | \ V / (_) | |_| |  __/| | (_| | | | |
  \____\___/|_| |_|\_/ \___/ \__, |_|   |_|\__,_|_| |_|
                             |___/            Installer

  _________ ___    _________ ___       __*__
 |_________|__|\  |_________|__|\   __/__|__\_
==(o)(o)====(o)====(o)(o)====(o)===='-(o)--(o)'=======

BANNER
}

_hilfe() {
cat <<'HILFE'
ConvoyPlan-Installer

Aufruf:  install.sh [Optionen]
         curl -fsSL https://convoyplan.de/install.sh | bash -s -- [Optionen]

Ohne Optionen fragt der Installer alles ab. Mit --yes fragt er nichts und
nimmt für alles, was nicht angegeben ist, den Standard bzw. den Wert der
bestehenden Installation; fehlt ein Pflichtwert, bricht er ab.

  -y, --yes, --unattended   Keine Rückfragen                (CONVOYPLAN_YES=1)
      --dir PFAD            Installationsverzeichnis        (CONVOYPLAN_DIR)
                            Standard: $HOME/convoyplan
      --domain NAME         Domain der Instanz               (CONVOYPLAN_DOMAIN)
      --email ADRESSE       E-Mail für Let's Encrypt         (CONVOYPLAN_EMAIL)
      --region REGION       dach | germany | bayern | berlin | https://…osm.pbf
                            Standard: dach                   (CONVOYPLAN_REGION)
      --tls MODUS           letsencrypt | internal           (CONVOYPLAN_TLS)
                            internal = Caddys eigene CA, für Server, die aus
                            dem Internet nicht erreichbar sind. Ein eigenes
                            Zertifikat lädt man im Setup-Assistenten hoch.
      --license SCHLÜSSEL   Lizenzschlüssel (leer = Demo)    (CONVOYPLAN_LICENSE)
      --http-port PORT      Standard 80                      (CONVOYPLAN_HTTP_PORT)
      --https-port PORT     Standard 443                     (CONVOYPLAN_HTTPS_PORT)
      --backup / --no-backup
                            Tägliches Backup per systemd-Timer (CONVOYPLAN_BACKUP=1|0)
      --backup-dir PFAD     Ziel der Backups                 (CONVOYPLAN_BACKUP_DIR)
                            Standard: <Installationsverzeichnis>/backups
      --additional-hosts LISTE
                            Weitere Namen der Instanz: IP, .local-Name, zweiter
                            DNS-Eintrag; Komma oder Leerzeichen getrennt. IPs und
                            lokale Namen bekommen Caddys eigene CA. "" oder "-"
                            entfernt sie, auch mit --update.
                                                       (CONVOYPLAN_ADDITIONAL_HOSTS)
      --hosts / --no-hosts  Domain in /etc/hosts auf 127.0.0.1 eintragen, wenn
                            sie auf dem Server nicht auflöst (nur --tls internal).
                            Standard: eintragen              (CONVOYPLAN_HOSTS=1|0)
      --overpass / --no-overpass
                            Eigene OpenStreetMap-Abfrage-Instanz (Overpass) für
                            Brücken, Tankstellen und Baustellen, aus derselben
                            Kartenregion wie das Routing. Braucht zusätzlich
                            Platte und beim Aufbau Stunden.
                            Standard: nein (bisheriger Wert) (CONVOYPLAN_OVERPASS=1|0)
      --overpass-fallback / --no-overpass-fallback
                            Mit eigener Instanz: solange sie baut, overpass-api.de
                            fragen (dann geht die Route dorthin).
                            Standard: nein               (CONVOYPLAN_OVERPASS_FALLBACK=1|0)
      --update              Bestehende Installation nur aktualisieren
      --reconfigure         Bestehende Installation neu konfigurieren
      --skip-preflight      Vorabprüfung (RAM, Platte, Ports, DNS) überspringen
      --ref REF             Stand der Stack-Dateien (Tag/Branch), Standard:
                            letztes Release                  (CONVOYPLAN_REF)
  -h, --help                Diese Hilfe

Umgebung:  CONVOYPLAN_NO_SYSTEMD=1 legt keine systemd-Units an (Watchdog,
           Backup-Timer), CONVOYPLAN_PLAIN=1 schaltet die Animation ab.

Das Datenbankpasswort wird zufällig erzeugt. Wer ein eigenes braucht, setzt
CONVOYPLAN_DB_PASSWORD (bewusst keine Option: die stünde in der Prozessliste).
Erlaubt sind A–Z a–z 0–9 . _ ~ - und mindestens 12 Zeichen — es steht in der
Datenbank-URL und in der .env, und jedes andere Zeichen bräche eine der beiden.
HILFE
}

# ── Optionen ─────────────────────────────────────────────────────────────────
# Kommandozeile > Umgebung > bestehende .env > Rückfrage/Standard.
OPT_YES="${CONVOYPLAN_YES:-}"
OPT_DIR="${CONVOYPLAN_DIR:-}"
OPT_DOMAIN="${CONVOYPLAN_DOMAIN:-}"
OPT_EMAIL="${CONVOYPLAN_EMAIL:-}"
OPT_REGION="${CONVOYPLAN_REGION:-}"
OPT_TLS="${CONVOYPLAN_TLS:-}"
OPT_LICENSE="${CONVOYPLAN_LICENSE:-}"
OPT_HTTP_PORT="${CONVOYPLAN_HTTP_PORT:-}"
OPT_HTTPS_PORT="${CONVOYPLAN_HTTPS_PORT:-}"
OPT_BACKUP="${CONVOYPLAN_BACKUP:-}"
OPT_BACKUP_DIR="${CONVOYPLAN_BACKUP_DIR:-}"
OPT_HOSTS="${CONVOYPLAN_HOSTS:-}"
OPT_OVERPASS="${CONVOYPLAN_OVERPASS:-}"
OPT_OVERPASS_FALLBACK="${CONVOYPLAN_OVERPASS_FALLBACK:-}"
# Gesetzt (auch leer) heißt: ausdrücklich angegeben — leer entfernt die Namen.
OPT_ZUSATZ="${CONVOYPLAN_ADDITIONAL_HOSTS:-}"
OPT_ZUSATZ_GESETZT="${CONVOYPLAN_ADDITIONAL_HOSTS+1}"
# Nur für scripts/tests/test_install.sh überschreibbar — die echte Datei
# fasst ein Test nicht an.
HOSTS_DATEI="${CONVOYPLAN_HOSTS_DATEI:-/etc/hosts}"
OPT_MODUS=""            # update | reconfigure | leer = fragen
OPT_SKIP_PREFLIGHT=""
OPT_REF="${CONVOYPLAN_REF:-}"
OPT_DB_PASSWORD="${CONVOYPLAN_DB_PASSWORD:-}"

_fehler() { echo "FEHLER: $*" >&2; }

# _optionen_lesen "$@" — setzt OPT_*; Rückgabe 2 bei falschem Aufruf.
_optionen_lesen() {
  while (( $# > 0 )); do
    case "$1" in
      -y|--yes|--unattended) OPT_YES=1 ;;
      --dir|--domain|--email|--region|--tls|--license|--http-port|--https-port|--backup-dir|--ref|--additional-hosts)
        if (( $# < 2 )); then _fehler "$1 braucht einen Wert."; return 2; fi
        case "$1" in
          --dir) OPT_DIR="$2" ;;
          --domain) OPT_DOMAIN="$2" ;;
          --email) OPT_EMAIL="$2" ;;
          --region) OPT_REGION="$2" ;;
          --tls) OPT_TLS="$2" ;;
          --license) OPT_LICENSE="$2" ;;
          --http-port) OPT_HTTP_PORT="$2" ;;
          --https-port) OPT_HTTPS_PORT="$2" ;;
          --backup-dir) OPT_BACKUP_DIR="$2" ;;
          --ref) OPT_REF="$2" ;;
          --additional-hosts) OPT_ZUSATZ="$2"; OPT_ZUSATZ_GESETZT=1 ;;
        esac
        shift ;;
      --backup) OPT_BACKUP=1 ;;
      --no-backup) OPT_BACKUP=0 ;;
      --hosts) OPT_HOSTS=1 ;;
      --no-hosts) OPT_HOSTS=0 ;;
      --overpass) OPT_OVERPASS=1 ;;
      --no-overpass) OPT_OVERPASS=0 ;;
      --overpass-fallback) OPT_OVERPASS_FALLBACK=1 ;;
      --no-overpass-fallback) OPT_OVERPASS_FALLBACK=0 ;;
      --update) OPT_MODUS=update ;;
      --reconfigure) OPT_MODUS=reconfigure ;;
      --skip-preflight) OPT_SKIP_PREFLIGHT=1 ;;
      -h|--help) _hilfe; exit 0 ;;
      *) _fehler "Unbekannte Option '$1' (--help zeigt alle)."; return 2 ;;
    esac
    shift
  done
  case "$OPT_YES" in 1|true|yes|ja) OPT_YES=1 ;; *) OPT_YES="" ;; esac
  case "$OPT_BACKUP" in 1|true|yes|ja) OPT_BACKUP=1 ;; 0|false|no|nein) OPT_BACKUP=0 ;; *) OPT_BACKUP="" ;; esac
  case "$OPT_HOSTS" in 1|true|yes|ja) OPT_HOSTS=1 ;; 0|false|no|nein) OPT_HOSTS=0 ;; *) OPT_HOSTS="" ;; esac
  case "$OPT_OVERPASS" in 1|true|yes|ja) OPT_OVERPASS=1 ;; 0|false|no|nein) OPT_OVERPASS=0 ;; *) OPT_OVERPASS="" ;; esac
  case "$OPT_OVERPASS_FALLBACK" in
    1|true|yes|ja) OPT_OVERPASS_FALLBACK=1 ;; 0|false|no|nein) OPT_OVERPASS_FALLBACK=0 ;; *) OPT_OVERPASS_FALLBACK="" ;;
  esac
  if [[ -n "$OPT_TLS" ]] && ! _tls_gueltig "$OPT_TLS"; then
    _fehler "--tls kennt nur 'letsencrypt' oder 'internal' (nicht '$OPT_TLS')."; return 2
  fi
  return 0
}

# ── Prüfungen (rein, ohne Seiteneffekte) ─────────────────────────────────────

_tls_gueltig() { [[ "$1" == letsencrypt || "$1" == internal ]]; }

_ist_ip() { [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; }

# Dieselben Zeichen wie caddy/entrypoint.sh und der Setup-Assistent zulassen,
# dazu: kein Punkt/Bindestrich am Rand, keine leeren Labels.
_domain_gueltig() {
  local d="$1"
  [[ -n "$d" && ${#d} -le 253 ]] || return 1
  [[ "$d" =~ ^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*$ ]]
}

# _zusatz_hosts_normalisieren LISTE — gibt die Namen als "a, b" aus (klein,
# ohne Doppelte); Rückgabe 1, sobald einer weder IPv4 noch Hostname ist. Caddy
# und Backend ließen ihn nur mit einer Warnung fallen — hier fällt es auf.
# Dieselbe Regel in install.ps1 (Get-ZusatzHosts), caddy/entrypoint.sh und
# backend/app/services/caddy_config.py.
_zusatz_hosts_normalisieren() {
  local liste="" h
  [[ "$1" == "-" ]] && return 0   # "-" = keine (wie in install.ps1)
  for h in $(printf '%s' "$1" | tr ',' ' ' | tr 'A-Z' 'a-z'); do
    h="${h%.}"
    [[ -n "$h" ]] || continue
    if _ist_ip "$h"; then
      _ipv4_gueltig "$h" || return 1
    elif [[ "$h" =~ ^[0-9.]+$ ]]; then
      return 1
    else
      _domain_gueltig "$h" || return 1
    fi
    case ", $liste, " in *", $h, "*) continue ;; esac
    liste="${liste:+$liste, }$h"
  done
  printf '%s' "$liste"
}

_ipv4_gueltig() {
  local IFS=. o
  for o in $1; do (( 10#$o <= 255 )) || return 1; done
}

_email_gueltig() { [[ "$1" =~ ^[^@[:space:]\"\'\$]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; }

# Steht in DATABASE_URL (postgresql+asyncpg://user:PASSWORT@db/…) und
# ungequotet in der .env: '@', '/', ':', '#', '$', Leerzeichen und Anführungs-
# zeichen brächen das eine oder das andere. Lieber hier ablehnen als nach dem
# Start ein Backend, das die Datenbank nicht findet.
_db_passwort_gueltig() { [[ "$1" =~ ^[A-Za-z0-9._~-]{12,128}$ ]]; }

_db_passwort_erzeugen() { openssl rand -hex 24; }

# Lizenzschlüssel sind signierte base64url-Nutzlasten. Alles mit Leerzeichen,
# Anführungszeichen oder '$' wäre in der .env ohnehin kaputt.
_lizenz_gueltig() { [[ -z "$1" || "$1" =~ ^[A-Za-z0-9._~+/=:-]+$ ]]; }

_port_gueltig() { [[ "$1" =~ ^[0-9]{1,5}$ ]] && (( $1 >= 1 && $1 <= 65535 )); }

# _region_aufloesen SCHLÜSSEL|URL — setzt OSM_URL, OSM_FILE, JAVA_OPTS,
# XMX_GB (Heap des Imports) und PLATTE_GB (grob: Images, Extrakt, Graph,
# Datenbank). Die RAM-Angaben sind die, auf die sich
# backend/app/services/region_estimate.py und ihre Tests beziehen.
_region_aufloesen() {
  case "$1" in
    1|dach)
      OSM_URL="https://download.geofabrik.de/europe/dach/dach-latest.osm.pbf"
      OSM_FILE="dach-latest.osm.pbf"; JAVA_OPTS="-Xmx8g -Xms1g -XX:+UseG1GC"
      XMX_GB=8; PLATTE_GB=30 ;;
    2|germany|deutschland)
      OSM_URL="https://download.geofabrik.de/europe/germany/germany-latest.osm.pbf"
      OSM_FILE="germany-latest.osm.pbf"; JAVA_OPTS="-Xmx6g -Xms1g -XX:+UseG1GC"
      XMX_GB=6; PLATTE_GB=25 ;;
    3|bayern)
      OSM_URL="https://download.geofabrik.de/europe/germany/bayern/bayern-latest.osm.pbf"
      OSM_FILE="bayern-latest.osm.pbf"; JAVA_OPTS="-Xmx3g -Xms512m -XX:+UseG1GC"
      XMX_GB=3; PLATTE_GB=12 ;;
    4|berlin)
      OSM_URL="https://download.geofabrik.de/europe/germany/berlin/berlin-latest.osm.pbf"
      OSM_FILE="berlin-latest.osm.pbf"; JAVA_OPTS="-Xmx1g -Xms256m -XX:+UseG1GC"
      XMX_GB=1; PLATTE_GB=8 ;;
    https://*.osm.pbf)
      [[ "$1" =~ ^https://[A-Za-z0-9./_-]+\.osm\.pbf$ ]] || return 1
      OSM_URL="$1"; OSM_FILE="${1##*/}"; JAVA_OPTS="-Xmx4g -Xms1g -XX:+UseG1GC"
      XMX_GB=4; PLATTE_GB=25 ;;
    *) return 1 ;;
  esac
}

# Heap aus vorhandenen JAVA_OPTS lesen (Neukonfiguration mit beibehaltener Region).
_xmx_gb_aus() {
  local v
  v=$(printf '%s' "$1" | sed -nE 's/.*-Xmx([0-9]+)([gGmM]).*/\1 \2/p')
  [[ -n "$v" ]] || { echo 4; return; }
  set -- $v
  case "$2" in g|G) echo "$1" ;; *) echo $(( ($1 + 1023) / 1024 )) ;; esac
}

# _preflight_bewerten RAM_MB PLATTE_FREI_MB XMX_GB PLATTE_GB BELEGTE_PORTS DNS(ok|fehlt|-) ARCH
# Schreibt je Befund eine Zeile "FEHLER: …" oder "WARNUNG: …". Rein, damit der
# Test die Schwellen ohne passenden Rechner prüfen kann.
_preflight_bewerten() {
  local ram_mb="$1" frei_mb="$2" xmx_gb="$3" platte_gb="$4" ports="$5" dns="$6" arch="$7"
  local ram_gb=$(( ram_mb / 1024 ))
  if (( ram_mb > 0 )); then
    if (( ram_mb < xmx_gb * 1024 )); then
      echo "FEHLER: ${ram_gb} GB RAM, der Import des Routing-Graphen braucht ${xmx_gb} GB Heap — er bricht ab und startet im Kreis neu. Kleinere Region wählen (--region bayern) oder RAM aufstocken."
    elif (( ram_mb < (xmx_gb + 2) * 1024 )); then
      echo "WARNUNG: ${ram_gb} GB RAM ist knapp: ${xmx_gb} GB für den Graph-Import plus ca. 2 GB für Datenbank, Backend und Proxy."
    fi
  fi
  if (( frei_mb > 0 )); then
    if (( frei_mb < platte_gb * 1024 / 2 )); then
      echo "FEHLER: nur $(( frei_mb / 1024 )) GB frei, gebraucht werden ca. ${platte_gb} GB (Images, OSM-Extrakt, Graph, Datenbank)."
    elif (( frei_mb < platte_gb * 1024 )); then
      echo "WARNUNG: $(( frei_mb / 1024 )) GB frei, empfohlen sind ${platte_gb} GB — für Updates des Graphen wird es eng."
    fi
  fi
  local p
  for p in $ports; do
    echo "FEHLER: Port ${p} ist schon belegt (anderer Webserver?). Dienst beenden oder --http-port/--https-port setzen."
  done
  if [[ "$dns" == fehlt ]]; then
    echo "WARNUNG: Die Domain löst nicht auf. Let's Encrypt kann so kein Zertifikat ausstellen. DNS-Eintrag anlegen oder für ein internes Netz --tls internal wählen."
  fi
  case "$arch" in
    x86_64|amd64|"") ;;
    *) echo "WARNUNG: Architektur '${arch}': Die ConvoyPlan-Images gibt es nur für x86_64 (amd64)." ;;
  esac
}

# ── Rechnerzustand (mit Seiteneffekten, im Test ersetzbar) ───────────────────

# Zuerst Docker fragen: Unter Docker Desktop (macOS, Windows) zählt der
# Speicher der VM, nicht der des Rechners — und der ist meist viel kleiner.
_ram_mb() {
  local bytes
  bytes=$(docker info --format '{{.MemTotal}}' 2>/dev/null || true)
  if [[ "$bytes" =~ ^[0-9]+$ ]] && (( bytes > 0 )); then
    echo $(( bytes / 1024 / 1024 ))
  elif [[ -r /proc/meminfo ]]; then
    awk '/^MemTotal:/ { print int($2 / 1024); exit }' /proc/meminfo
  elif command -v sysctl &>/dev/null; then
    echo $(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1024 / 1024 ))
  else
    echo 0
  fi
}

# Freier Platz dort, wo das Verzeichnis liegt bzw. liegen wird. Docker legt die
# Volumes allerdings unter seinem eigenen Wurzelverzeichnis an; gemessen wird
# deshalb das knappere von beiden.
_platte_frei_mb() {
  local ziel="$1" d frei min=0
  d="$ziel"; while [[ ! -d "$d" && "$d" != / ]]; do d=$(dirname "$d"); done
  for d in "$d" "$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || true)"; do
    [[ -n "$d" && -d "$d" ]] || continue
    frei=$(df -Pk "$d" 2>/dev/null | awk 'NR == 2 { print int($4 / 1024) }')
    [[ -n "$frei" ]] || continue
    if (( min == 0 || frei < min )); then min=$frei; fi
  done
  echo "$min"
}

_port_belegt() {
  local p="$1"
  if command -v ss &>/dev/null; then
    [[ -n "$(ss -Hltn "sport = :${p}" 2>/dev/null)" ]]
  elif command -v lsof &>/dev/null; then
    lsof -nP -iTCP:"$p" -sTCP:LISTEN &>/dev/null
  else
    return 1
  fi
}

_domain_loest_auf() {
  local d="$1"
  if command -v getent &>/dev/null; then
    getent ahosts "$d" &>/dev/null
  elif command -v dscacheutil &>/dev/null; then
    [[ -n "$(dscacheutil -q host -a name "$d" 2>/dev/null)" ]]
  elif command -v host &>/dev/null; then
    host "$d" &>/dev/null
  else
    return 0
  fi
}

# ── hosts-Datei ──────────────────────────────────────────────────────────────
# Mit interner CA hat die Domain oft keinen DNS-Eintrag (convoy.intern,
# convoyplan.local). Auf dem Server selbst kam der Browser dann nicht an die
# eigene Instanz. Eingetragen wird nur auf 127.0.0.1 und nur, wenn der Name
# nicht schon auflöst — ein vorhandener DNS-Eintrag wird nie übersteuert.
# Die Arbeitsplätze brauchen weiter DNS oder ihren eigenen Eintrag.

# _hosts_hat DATEI DOMAIN — steht der Name (nicht auskommentiert) schon darin?
_hosts_hat() {
  [[ -r "$1" ]] || return 1
  awk -v d="$2" 'BEGIN { d = tolower(d) }
    { sub(/#.*/, ""); for (i = 2; i <= NF; i++) if (tolower($i) == d) f = 1 }
    END { exit !f }' "$1"
}

# _hosts_noetig DOMAIN TLS — braucht diese Domain einen Eintrag?
_hosts_noetig() {
  local domain="$1" tls="$2"
  [[ "$tls" == internal ]] || return 1          # Let's Encrypt braucht echtes DNS
  _ist_ip "$domain" && return 1
  [[ "$domain" == localhost ]] && return 1
  _hosts_hat "$HOSTS_DATEI" "$domain" && return 1
  ! _domain_loest_auf "$domain"
}

# _hosts_eintragen DATEI DOMAIN — hängt "127.0.0.1 DOMAIN" an, höchstens einmal.
_hosts_eintragen() {
  local datei="$1" domain="$2"
  local vorweg=""
  _hosts_hat "$datei" "$domain" && return 0
  # Ohne Zeilenende am Schluss klebte der Eintrag an der letzten Zeile.
  [[ -s "$datei" && -n "$(tail -c1 "$datei")" ]] && vorweg=$'\n'
  printf '%s127.0.0.1\t%s\t# ConvoyPlan (Installer)\n' "$vorweg" "$domain" \
    | _sudo tee -a "$datei" >/dev/null
}

# _hosts_einrichten DOMAIN TLS — Rückfrage bzw. --hosts/--no-hosts; ein
# Fehlschlag bricht die Installation nicht ab.
_hosts_einrichten() {
  local domain="$1" tls="$2" antwort=""
  _hosts_noetig "$domain" "$tls" || return 0
  if [[ -z "$OPT_HOSTS" && -z "$OPT_YES" ]]; then
    echo ""
    echo "'$domain' löst auf diesem Server nicht auf."
    read -rp "In $HOSTS_DATEI auf 127.0.0.1 eintragen? [J/n]: " antwort </dev/tty || true
    [[ "$antwort" == [nN] ]] && OPT_HOSTS=0
  fi
  if [[ "$OPT_HOSTS" == 0 ]]; then
    echo "  Hinweis: '$domain' löst nicht auf — auf diesem Server per DNS oder"
    echo "           '127.0.0.1 $domain' in $HOSTS_DATEI erreichbar machen."
    return 0
  fi
  if _hosts_eintragen "$HOSTS_DATEI" "$domain"; then
    echo "✓ $HOSTS_DATEI: 127.0.0.1 $domain"
  else
    echo "  WARNUNG: $HOSTS_DATEI ließ sich nicht ändern. Von Hand eintragen:"
    echo "           127.0.0.1 $domain"
  fi
  return 0
}

# _preflight DIR XMX_GB PLATTE_GB DOMAIN TLS HTTP_PORT HTTPS_PORT PROJEKT
# Rückgabe 1, wenn abgebrochen werden soll.
_preflight() {
  local dir="$1" xmx="$2" platte="$3" domain="$4" tls="$5" http="$6" https="$7" projekt="$8"
  local ports="" dns="-" befund
  if [[ -n "$OPT_SKIP_PREFLIGHT" ]]; then
    echo "  (Vorabprüfung übersprungen)"; return 0
  fi
  # Ports nur prüfen, wenn sie nicht schon die eigene Instanz hält.
  if [[ -z "$(docker ps -q --filter "name=^${projekt}-caddy-1$" 2>/dev/null)" ]]; then
    _port_belegt "$http" && ports="$http"
    _port_belegt "$https" && ports="${ports:+$ports }$https"
  fi
  if [[ "$tls" == letsencrypt ]] && ! _ist_ip "$domain" && [[ "$domain" != localhost ]]; then
    if _domain_loest_auf "$domain"; then dns=ok; else dns=fehlt; fi
  fi
  befund=$(_preflight_bewerten "$(_ram_mb)" "$(_platte_frei_mb "$dir")" "$xmx" "$platte" \
           "$ports" "$dns" "$(uname -m 2>/dev/null || true)")
  if [[ -z "$befund" ]]; then
    echo "✓ Vorabprüfung: RAM, Platte, Ports und DNS in Ordnung"
    return 0
  fi
  echo ""
  echo "Vorabprüfung:"
  printf '%s\n' "$befund" | sed 's/^/  /'
  echo ""
  if grep -q '^FEHLER' <<<"$befund"; then
    echo "Abbruch. Wer es trotzdem versuchen will: --skip-preflight."
    return 1
  fi
  if [[ -z "$OPT_YES" ]]; then
    local weiter
    read -rp "Trotzdem fortfahren? [j/N]: " weiter </dev/tty || true
    [[ "$weiter" == [jJyY] ]] || { echo "Abgebrochen."; return 1; }
  fi
  return 0
}

# ── Stand der Stack-Dateien ──────────────────────────────────────────────────
# Die Images heißen :latest, also stabiles Release — die Compose-Datei muss
# vom selben Stand kommen. Bis 2026-12 kam sie von main: eine frische
# Installation lief mit einer Compose-Datei, die den Images vorauslief, bis der
# Updater sie beim ersten Lauf auf den Release-Tag zurückdrehte
# (update-images.sh, _update_stack_file).
_release_ref() {
  if [[ -n "$OPT_REF" ]]; then echo "$OPT_REF"; return; fi
  local tag
  tag=$(curl -sf --max-time 15 "https://api.github.com/repos/${REPO}/releases/latest" 2>/dev/null \
        | tr -d '\n' | sed -nE 's/.*"tag_name"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/p' || true)
  if [[ "$tag" =~ ^v[0-9A-Za-z.+-]+$ ]]; then
    echo "$tag"
  else
    echo "  WARNUNG: Letztes Release nicht ermittelbar (GitHub nicht erreichbar?) — nehme 'main'." >&2
    echo "main"
  fi
}

# _herunterladen REF PFAD ZIEL [optional] — 0 geladen; 2 vom Server abgelehnt
# (curl -f: HTTP-Fehler, meist 404 = gibt es in REF nicht); 1 sonst (Netz, leer).
# Mit „optional“ ist eine Ablehnung kein Fehler: dann ohne FEHLER-Zeile, der
# Aufrufer sagt es selbst.
_herunterladen() {
  local ref="$1" pfad="$2" ziel="$3" optional="${4:-}" tmp rc=0
  tmp="${ziel}.neu"
  curl -sSfL --max-time 60 "${REPO_RAW_BASE}/${ref}/${pfad}" -o "$tmp" || rc=$?
  if [[ "$rc" -eq 0 && ! -s "$tmp" ]]; then rc=1; fi
  if [[ "$rc" -ne 0 ]]; then
    rm -f "$tmp"
    if [[ "$rc" -eq 22 ]]; then
      [[ -n "$optional" ]] || _fehler "${pfad} (${ref}) konnte nicht heruntergeladen werden (vom Server abgelehnt)."
      return 2
    fi
    _fehler "${pfad} (${ref}) konnte nicht heruntergeladen werden."
    return 1
  fi
  mv -f "$tmp" "$ziel"
}

_sudo() { if [[ "$EUID" -eq 0 ]]; then "$@"; else sudo "$@"; fi; }

# ── Konvoi-Ladebalken ────────────────────────────────────────────────────────
# Lange Schritte laufen im Hintergrund, während ein Konvoi über die Straße
# fährt. Wo der Fortschritt messbar ist (Images ziehen), fährt er genau so weit;
# sonst rollt er langsam aus und erreicht das Ziel erst, wenn der Schritt fertig
# ist. Die Ausgabe des Befehls landet in einer Logdatei und wird nur bei einem
# Fehler gezeigt. Ohne Terminal (Pipe, CI, CONVOYPLAN_PLAIN=1) läuft alles wie
# früher mit voller Ausgabe.
_KONVOI_LKW=(
  ' _________ ___ '
  '|_________|__|\'
  ' (o)(o)    (o) '
)
_KONVOI_KDOW=(
  '    __*__   '
  ' __/__|__\_ '
  " '-(o)--(o)'"
)
_KONVOI_HOEHE=5   # drei Zeilen Fahrzeuge, Straße, Statuszeile

_konvoi_moeglich() {
  [[ -t 1 && "${TERM:-dumb}" != "dumb" && -z "${CONVOYPLAN_PLAIN:-}" ]] || return 1
  local cols; cols=$(tput cols 2>/dev/null || echo 0)
  (( cols >= 60 ))
}

# Zeichnet ein Bild. $1 = Fortschritt in Promille, $2 = Bildnummer, $3 = Statuszeile
_konvoi_bild() {
  local promille="$1" bild="$2" status="$3"
  local cols breite strecke x i zeile licht strasse
  cols=$(tput cols 2>/dev/null || echo 80)
  breite=$(( cols > 101 ? 100 : cols - 1 ))
  # Konvoi = LKW, LKW, KdoW vorneweg (fährt nach rechts)
  local konvoi_breite=$(( ${#_KONVOI_LKW[0]} * 2 + ${#_KONVOI_KDOW[0]} + 4 ))
  strecke=$(( breite - konvoi_breite ))
  x=$(( strecke * promille / 1000 ))

  # Blaulicht blinkt; mit Farbe blau, ohne Farbe an/aus
  if [[ -z "${NO_COLOR:-}" ]]; then
    (( bild % 2 )) && licht=$'\e[1;34m*\e[0m' || licht=$'\e[1;36m*\e[0m'
  else
    (( bild % 2 )) && licht='*' || licht=' '
  fi

  for i in 0 1 2; do
    zeile="$(printf '%*s' "$x" '')${_KONVOI_LKW[$i]}  ${_KONVOI_LKW[$i]}  ${_KONVOI_KDOW[$i]}"
    (( i == 0 )) && zeile="${zeile/\*/$licht}"
    printf '\e[2K%s\n' "$zeile"
  done

  # Fahrbahnmarkierung zieht unter dem Konvoi nach links weg
  strasse=""
  for (( i = 0; i < breite; i++ )); do
    (( (i + bild) % 4 < 2 )) && strasse+="=" || strasse+="-"
  done
  printf '\e[2K%s\n' "$strasse"
  printf '\e[2K  %s\n' "$status"
}

# Fortschritt beim Ziehen: fertige Dienste / alle Dienste
_konvoi_fortschritt_pull() {
  local log="$1" fertig
  fertig=$(grep -cE ' (Pulled|Skipped)' "$log" 2>/dev/null || true)
  fertig=${fertig:-0}
  (( _KONVOI_GESAMT > 0 )) || { echo -1; return; }
  (( fertig > _KONVOI_GESAMT )) && fertig=$_KONVOI_GESAMT
  echo $(( fertig * 1000 / _KONVOI_GESAMT )) "${fertig}/${_KONVOI_GESAMT}"
}

# _konvoi "Beschriftung" fortschrittsfunktion|- befehl...
_konvoi() {
  local beschriftung="$1" fortschritt_fn="$2"; shift 2
  if ! _konvoi_moeglich; then
    echo "→ ${beschriftung}..."
    "$@"
    return
  fi

  local log; log=$(mktemp)
  "$@" >"$log" 2>&1 &
  local pid=$! bild=0 promille=0 ziel anzeige rc=0 rest

  tput civis 2>/dev/null || true
  trap 'kill "$pid" 2>/dev/null; tput cnorm 2>/dev/null; rm -f "$log"; echo; exit 130' INT TERM
  echo ""
  for (( rest = 0; rest < _KONVOI_HOEHE; rest++ )); do echo; done

  while kill -0 "$pid" 2>/dev/null; do
    anzeige=""
    ziel=-1
    if [[ "$fortschritt_fn" != "-" ]]; then
      read -r ziel anzeige < <("$fortschritt_fn" "$log")
    fi
    if (( ziel < 0 )); then
      # Nicht messbar: nähert sich 95 %, ohne es zu erreichen
      ziel=$(( 950 * bild / (bild + 80) ))
    else
      # Messbar, aber vielleicht nicht erkannt (anderes Ausgabeformat von
      # Compose): langsam weiterrollen statt stehenzubleiben
      local kriechen=$(( 950 * bild / (bild + 2000) ))
      (( kriechen > ziel )) && ziel=$kriechen
    fi
    (( ziel > 950 )) && ziel=950
    # Sanft hinfahren statt springen
    (( promille < ziel )) && promille=$(( promille + (ziel - promille + 9) / 10 ))
    printf '\e[%dA' "$_KONVOI_HOEHE"
    _konvoi_bild "$promille" "$bild" "${beschriftung}${anzeige:+  [$anzeige]}"
    bild=$(( bild + 1 ))
    sleep 0.12
  done
  wait "$pid" || rc=$?

  printf '\e[%dA' "$_KONVOI_HOEHE"
  if (( rc == 0 )); then
    _konvoi_bild 1000 0 "✓ ${beschriftung}"
  else
    _konvoi_bild "$promille" 0 "✗ ${beschriftung} fehlgeschlagen (Exit ${rc}):"
    # Fortschrittszeilen der Schichten ausblenden, sonst bestehen die letzten
    # 20 Zeilen nur aus "Downloading 1.049MB" und der Fehler geht unter
    grep -vE ' (Downloading|Extracting|Waiting|Verifying Checksum|Download complete|Pull complete|Pulling fs layer|Already exists)' "$log" \
      | tail -n 20 | sed 's/^/    /' || true
  fi
  tput cnorm 2>/dev/null || true
  trap - INT TERM
  rm -f "$log"
  return "$rc"
}

_KONVOI_GESAMT=0
# Bis zu drei Versuche: ein Timeout zur Registry (Docker Hub, ghcr.io) ist
# meist vorübergehend, und bereits geladene Schichten bleiben liegen.
_images_ziehen() {
  # $(( )) statt nackt: wc -l rückt die Zahl unter macOS mit Leerzeichen ein
  _KONVOI_GESAMT=$(( $(docker compose --project-directory "$1" config --services 2>/dev/null | wc -l) ))
  local versuch rc=0 beschriftung="Images laden (kann einige Minuten dauern)"
  for versuch in 1 2 3; do
    rc=0
    _konvoi "$beschriftung" _konvoi_fortschritt_pull \
      docker compose --project-directory "$1" pull || rc=$?
    (( rc == 0 )) && return 0
    if (( versuch < 3 )); then
      echo "  Neuer Versuch in $(( versuch * 10 )) s; bereits geladene Schichten bleiben erhalten."
      sleep $(( versuch * 10 ))
      beschriftung="Images laden (Versuch $(( versuch + 1 ))/3)"
    fi
  done
  echo ""
  echo "FEHLER: Die Images ließen sich nicht laden. Meist ist die Verbindung zur"
  echo "        Registry gestört (Docker Hub, ghcr.io): Netzwerk, Proxy oder DNS prüfen."
  echo "        Danach den Installer erneut starten und [J] Nur aktualisieren wählen."
  echo "        Die Einstellungen sind bereits gespeichert."
  return "$rc"
}

# ── Cleanup orphan hex-prefixed updater containers ───────────────────────────
# Releases from before this fix could leave a `<hex>_convoyplan-updater-1`
# container in Created/Exited state when the updater's self-restart raced.
# Remove them so `docker compose up -d` starts the stack cleanly.
_cleanup_orphan_updaters() {
  local project="${1:-convoyplan}"
  local orphans
  orphans=$(docker ps -a \
      --filter "name=^[0-9a-f]{12}_${project}-updater-1$" \
      --format "{{.Names}}" 2>/dev/null || true)
  for c in $orphans; do
    echo "  → räume Orphan-Updater-Container ${c} auf"
    docker rm -f "${c}" >/dev/null 2>&1 || true
  done
}

# ── Install systemd watchdog timer ───────────────────────────────────────────
# Belt-and-suspenders: even if the updater's in-container self-restart fails,
# the watchdog runs on the host every ~2 min and recovers a stuck stack.
# Silently skipped on non-systemd systems.
_install_watchdog() {
  local install_dir="$1" ref="$2"

  if ! _systemd_da; then
    echo "  → systemd nicht erkannt — Watchdog wird übersprungen"
    return 0
  fi

  echo "→ Self-healing-Watchdog (systemd-Timer) installieren..."
  _herunterladen "$ref" scripts/updater-watchdog.sh "$install_dir/updater-watchdog.sh" \
    || { echo "  WARNUNG: Watchdog-Skript konnte nicht heruntergeladen werden — Watchdog wird übersprungen"; return 0; }
  chmod +x "$install_dir/updater-watchdog.sh"

  _sudo tee /etc/systemd/system/convoyplan-updater-watchdog.service >/dev/null <<UNIT
[Unit]
Description=ConvoyPlan updater self-healing watchdog
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart="${install_dir}/updater-watchdog.sh" "${install_dir}"
UNIT

  _sudo tee /etc/systemd/system/convoyplan-updater-watchdog.timer >/dev/null <<UNIT
[Unit]
Description=Run ConvoyPlan updater watchdog every 2 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=2min
Unit=convoyplan-updater-watchdog.service
Persistent=true

[Install]
WantedBy=timers.target
UNIT

  _sudo systemctl daemon-reload
  _sudo systemctl enable --now convoyplan-updater-watchdog.timer >/dev/null 2>&1
  echo "  ✓ Watchdog aktiv (alle 2 Min.)"
}

# ── Install systemd image-prune timer ────────────────────────────────────────
# Der Updater pullt laufend :latest; jeder neue Build lässt das alte Image
# liegen. Ohne Aufräumen füllen die toten Layer die Platte (auf einem Host im
# Dez. 2026: 773 Images, 271 GB, davon 252 GB ungenutzt).
# Silently skipped on non-systemd systems.
_install_prune_timer() {
  local install_dir="$1" ref="$2"

  if ! _systemd_da; then
    echo "  → systemd nicht erkannt — Image-Prune wird übersprungen"
    return 0
  fi

  echo "→ Image-Aufräumer (systemd-Timer) installieren..."
  _herunterladen "$ref" scripts/docker-image-prune.sh "$install_dir/docker-image-prune.sh" \
    || { echo "  WARNUNG: Prune-Skript konnte nicht heruntergeladen werden — Image-Prune wird übersprungen"; return 0; }
  chmod +x "$install_dir/docker-image-prune.sh"

  _sudo tee /etc/systemd/system/convoyplan-image-prune.service >/dev/null <<UNIT
[Unit]
Description=ConvoyPlan unused Docker image cleanup
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart="${install_dir}/docker-image-prune.sh" 168h
UNIT

  _sudo tee /etc/systemd/system/convoyplan-image-prune.timer >/dev/null <<UNIT
[Unit]
Description=Run ConvoyPlan image cleanup daily

[Timer]
OnCalendar=*-*-* 04:30:00
RandomizedDelaySec=15min
Unit=convoyplan-image-prune.service
Persistent=true

[Install]
WantedBy=timers.target
UNIT

  _sudo systemctl daemon-reload
  _sudo systemctl enable --now convoyplan-image-prune.timer >/dev/null 2>&1
  echo "  ✓ Image-Aufräumer aktiv (täglich, behält 7 Tage)"
}

# ── Rückfragen ───────────────────────────────────────────────────────────────

# _frage "Text" STANDARD VARIABLE OPTION — mit --yes ohne Rückfrage: Standard
# oder Abbruch, wenn es keinen gibt.
_frage() {
  local msg="$1" default="$2" varname="$3" option="$4" val
  if [[ -n "$OPT_YES" ]]; then
    if [[ -z "$default" ]]; then
      _fehler "${msg} fehlt — mit --yes bitte ${option} angeben."
      return 1
    fi
    printf -v "$varname" '%s' "$default"
    return 0
  fi
  if [[ -n "$default" ]]; then
    read -rp "$msg [$default]: " val </dev/tty
    printf -v "$varname" '%s' "${val:-$default}"
  else
    while true; do
      read -rp "$msg: " val </dev/tty
      [[ -n "$val" ]] && break
      echo "  Dieses Feld ist Pflicht."
    done
    printf -v "$varname" '%s' "$val"
  fi
}

# _frage_bis_gueltig "Text" STANDARD VARIABLE OPTION PRÜFFUNKTION HINWEIS
_frage_bis_gueltig() {
  local msg="$1" default="$2" varname="$3" option="$4" pruef="$5" hinweis="$6"
  while true; do
    _frage "$msg" "$default" "$varname" "$option" || return 1
    "$pruef" "${!varname}" && return 0
    if [[ -n "$OPT_YES" ]]; then _fehler "${option} '${!varname}': ${hinweis}"; return 1; fi
    echo "  ${hinweis}"
    default=""
  done
}

# ── .env ─────────────────────────────────────────────────────────────────────

_ev() { grep -m1 "^${1}=" "$INSTALL_DIR/.env" 2>/dev/null | cut -d= -f2- || true; }

# _env_schreiben DATEI — aus den Variablen DB_PASSWORD, JWT_SECRET, DOMAIN,
# ACME_EMAIL, HTTP_PORT, HTTPS_PORT, OSM_URL, OSM_FILE, JAVA_OPTS,
# INSTANCE_MODE, TLS_MODE, LICENSE_KEY, GITHUB_TOKEN, INSTALL_DIR, ZUSATZ_HOSTS.
# Rechte 600 von Anfang an: DB-Passwort und JWT_SECRET stehen darin.
_env_schreiben() {
  local datei="$1" sicherung
  # Neu konfigurieren schreibt die Datei von Grund auf: Backup-Pfade und Aufbewahrung überleben das.
  sicherung="$(grep -E '^(SICHERUNG_(INSTALLATION|ZIEL)|BACKUP_(RETENTION_DAYS|ZEITPLAN|UHRZEIT))=' "$datei" 2>/dev/null)" || true
  ( umask 077; : > "$datei" )
  cat > "$datei" <<ENVEOF
POSTGRES_USER=convoyplan
POSTGRES_PASSWORD=${DB_PASSWORD}
POSTGRES_DB=convoyplan
JWT_SECRET=${JWT_SECRET}
DOMAIN=${DOMAIN}
ACME_EMAIL=${ACME_EMAIL}
HTTP_PORT=${HTTP_PORT}
HTTPS_PORT=${HTTPS_PORT}
OSM_DOWNLOAD_URL=${OSM_URL}
OSM_FILENAME=${OSM_FILE}
JAVA_OPTS="${JAVA_OPTS}"
BACKEND_IMAGE=ghcr.io/retttechsolutions/convoyplan/backend:latest
FRONTEND_IMAGE=ghcr.io/retttechsolutions/convoyplan/frontend:latest
GRAPHHOPPER_IMAGE=ghcr.io/retttechsolutions/convoyplan/graphhopper:latest
UPDATER_IMAGE=ghcr.io/retttechsolutions/convoyplan/updater:latest
REGION_MERGE_IMAGE=ghcr.io/retttechsolutions/convoyplan/osmium:latest
MEDIEN_IMAGE=ghcr.io/retttechsolutions/convoyplan/medien:latest
OVERPASS_IMAGE=ghcr.io/retttechsolutions/convoyplan/overpass:latest
GITHUB_REPO=RettTechSolutions/ConvoyPlan
# Betriebsart: selfhost = eigene Instanz einer Organisation. Meldungen aus der
# Anwendung gehen zusätzlich an den Hersteller (CENTRAL_URL= leer schaltet das ab).
INSTANCE_MODE=${INSTANCE_MODE}
# Interne Ports (Docker-Netzwerk, nicht nach außen exponiert — bei Bedarf anpassen)
FRONTEND_PORT=3000
BACKEND_PORT=8000
# Auto-Updater: Pfad zu dieser Compose-Datei auf dem HOST (wird ins Updater-Image gemountet)
STACK_FILE_PATH=${INSTALL_DIR}/docker-compose.yml
# Caddy-Entrypoint-Skript auf dem HOST (wird per Bind-Mount in den Caddy-Container geladen)
CADDY_ENTRYPOINT_PATH=${INSTALL_DIR}/caddy/entrypoint.sh
# Docker-Compose-Projektname — muss mit dem Namen übereinstimmen, den Compose beim Start verwendet
COMPOSE_PROJECT_NAME=convoyplan
ENVEOF
  if [[ "$TLS_MODE" == internal ]]; then
    {
      echo "# HTTPS über Caddys eigene CA (Server ohne Erreichbarkeit aus dem Internet)."
      echo "# Gilt bis zur Ersteinrichtung; der Setup-Assistent schlägt denselben Modus vor."
      echo "CADDY_TLS_MODE=internal"
    } >> "$datei"
  fi
  if [[ -n "$LICENSE_KEY" ]]; then
    echo "LICENSE_KEY=${LICENSE_KEY}" >> "$datei"
  else
    echo "# Lizenzschlüssel nach dem Setup im Admin-Panel unter System → Lizenz eintragen" >> "$datei"
    echo "# LICENSE_KEY=" >> "$datei"
  fi
  if [[ -n "$GITHUB_TOKEN" ]]; then
    echo "GITHUB_TOKEN=${GITHUB_TOKEN}" >> "$datei"
  fi
  if [[ -n "${ZUSATZ_HOSTS:-}" ]]; then
    echo "# Weitere Namen der Instanz (IP, .local, zweiter DNS-Eintrag)" >> "$datei"
    echo "ADDITIONAL_HOSTS=\"${ZUSATZ_HOSTS}\"" >> "$datei"
  fi
  [[ -n "$sicherung" ]] && printf '%s\n' "$sicherung" >> "$datei"
  chmod 600 "$datei"
}

# _env_zeile_setzen DATEI SCHLÜSSEL WERT — ersetzt die Zeile oder hängt sie an;
# leerer WERT entfernt sie. Schreibt mit `cat >`, damit die Rechte (600) bleiben.
_env_zeile_setzen() {
  local datei="$1" key="$2" val="$3" neu
  neu=$(grep -v "^${key}=" "$datei" 2>/dev/null || true)
  [[ -n "$val" ]] && neu="${neu}"$'\n'"${key}=\"${val}\""
  printf '%s\n' "$neu" | sed '/./,$!d' > "$datei.tmp" && cat "$datei.tmp" > "$datei" && rm -f "$datei.tmp"
}

# ── Stack-Dateien ────────────────────────────────────────────────────────────

_stack_dateien_holen() {
  local dir="$1" ref="$2"
  echo "→ Stack-Konfiguration herunterladen (Stand: ${ref})..."
  mkdir -p "$dir/caddy" "$dir/scripts"
  _herunterladen "$ref" docker-compose.yml "$dir/docker-compose.yml" || return 1
  _herunterladen "$ref" caddy/entrypoint.sh "$dir/caddy/entrypoint.sh" || return 1
  chmod +x "$dir/caddy/entrypoint.sh"
  # Backup und Wiederherstellung gehören auf jeden Host, nicht nur in einen
  # Klon des Repos — vorher stand im Wiki `scripts/backup.sh`, und auf einer
  # installierten Instanz gab es das Verzeichnis gar nicht.
  local s rc
  for s in backup.sh restore.sh offsite.sh offsite-einrichten.sh; do
    rc=0
    case "$s" in
      offsite*) _herunterladen "$ref" "scripts/$s" "$dir/scripts/$s" optional || rc=$? ;;
      *) _herunterladen "$ref" "scripts/$s" "$dir/scripts/$s" || rc=$? ;;
    esac
    if [[ "$rc" -eq 0 ]]; then
      chmod +x "$dir/scripts/$s"
      continue
    fi
    case "$s:$rc" in
      offsite*:2)
        # Neu seit der Kopie außer Haus: im letzten Release (_release_ref) noch nicht enthalten.
        echo "  Hinweis: scripts/$s gibt es in ${ref} noch nicht — die Kopie außer Haus kommt mit dem"
        echo "  nächsten Release; Installer dann erneut ausführen. Das Backup selbst ist nicht betroffen." ;;
      offsite*)
        echo "  WARNUNG: scripts/$s konnte nicht geladen werden (Netz?) — Installer erneut ausführen," \
             "sonst fehlt die Kopie außer Haus. Das Backup selbst ist nicht betroffen." ;;
      *)
        echo "  WARNUNG: scripts/$s fehlt — Backup von Hand einrichten (Wiki: Installation und Setup)." ;;
    esac
  done
}

# ── Backup ───────────────────────────────────────────────────────────────────

# CONVOYPLAN_NO_SYSTEMD=1: keine Units anlegen (Hosts, die Timer selbst
# verwalten, und der Test, der sonst auf dem CI-Runner echte Units schriebe).
_systemd_da() {
  [[ -z "${CONVOYPLAN_NO_SYSTEMD:-}" ]] && command -v systemctl &>/dev/null && [[ -d /run/systemd/system ]]
}

_backup_timer_aktiv() { _systemd_da && systemctl is-enabled convoyplan-backup.timer &>/dev/null; }

# _pfad_absolut PFAD — absolut machen (ohne dass er existieren muss), ohne
# Schrägstrich am Ende. Compose verlangt für die Container-Seite eines Volumes
# einen absoluten Pfad.
_pfad_absolut() {
  local p="$1"
  [[ "$p" == /* ]] || p="${PWD%/}/$p"
  while [[ "$p" == */ && "$p" != / ]]; do p="${p%/}"; done
  echo "$p"
}

# Aufbewahrung des Backups in Tagen: in der Unit und in der .env (Läufe aus dem Portal).
BACKUP_AUFBEWAHRUNG_TAGE=14

# Steht ungequotet in der .env und in einem Volume-Eintrag der Compose-Datei.
_sicherungspfad_gueltig() { [[ "$1" =~ ^/[A-Za-z0-9._/@+-]+$ ]]; }

# _sicherungsziel_grund ZIEL INSTALLATION — die Pfadregel für Sicherungsverzeichnisse,
# dieselbe wie _sich_pfad_pruefen im Updater (docker/updater/sicherung.sh) und
# services/sicherung_pfad.py im Backend; backend/tests/test_sicherung_pfad.py vergleicht
# alle drei. Wer eine ändert, zieht die anderen mit. Gültig: Exit 0 ohne Ausgabe; sonst
# Exit 1 und der Grund auf stdout. Ein Ziel, das der Updater ablehnt, könnte das Portal
# nie verschieben — und unter /tmp überlebt es oft keinen Neustart.
_sicherungsziel_grund() {
  local p="$1" i="${2:-}" v
  case "$p" in
    "") echo "Kein Verzeichnis angegeben."; return 1 ;;
    /*) ;;
    *) echo "Der Pfad muss absolut sein (mit / beginnen)."; return 1 ;;
  esac
  case "$p" in
    *[!A-Za-z0-9._/@+-]*) echo "Der Pfad enthält Zeichen außerhalb von A–Z a–z 0–9 . _ / @ + -."; return 1 ;;
  esac
  case "$p" in
    /) echo "Das Wurzelverzeichnis ist nicht erlaubt."; return 1 ;;
    *//*|*/) echo "Der Pfad enthält leere Segmente (// oder / am Ende)."; return 1 ;;
    */./*|*/.|*/../*|*/..) echo "Der Pfad darf kein . oder .. enthalten."; return 1 ;;
  esac
  for v in /proc /sys /dev /etc /usr /bin /sbin /lib /lib64 /boot /run /tmp /var/tmp /var/run /var/lib/docker; do
    case "$p" in
      "$v"|"$v"/*) echo "Unter $v darf keine Sicherung liegen."; return 1 ;;
    esac
  done
  case "$p" in
    /var) echo "Nicht /var selbst — ein eigenes Unterverzeichnis wählen (etwa /var/backups/convoyplan)."; return 1 ;;
  esac
  if [[ -n "$i" ]]; then
    case "$i" in
      "$p"/*) echo "Die Sicherung darf nicht das Verzeichnis sein, in dem die Installation liegt."; return 1 ;;
    esac
    case "$p" in
      "$i") echo "Die Sicherung darf nicht im Installationsverzeichnis selbst liegen."; return 1 ;;
      "$i"/backups|"$i"/backups/*) ;;
      "$i"/*) echo "Innerhalb der Installation ist nur $i/backups erlaubt."; return 1 ;;
    esac
  fi
  return 0
}

# _env_setzen DATEI SCHLÜSSEL WERT — ersetzt eine vorhandene Zeile oder hängt an.
# Auch die auskommentierte Vorlage (# SCHLÜSSEL=) bleibt stehen; es zählt die aktive Zeile.
_env_setzen() {
  local datei="$1" key="$2" val="$3" tmp
  if grep -q "^${key}=" "$datei" 2>/dev/null; then
    tmp="$(mktemp "${datei}.XXXXXX")"
    awk -v k="$key" -v v="$val" 'BEGIN{p=k"="} index($0,p)==1 && !g {print p v; g=1; next} index($0,p)==1 {next} {print}' "$datei" > "$tmp"
    cat "$tmp" > "$datei"; rm -f "$tmp"
  else
    echo "${key}=${val}" >> "$datei"
  fi
}

# _backup_pfade_in_env INSTALL_DIR BACKUP_DIR — die Pfade für den Updater
# (Sicherungsstatus im Portal); beide absolut. Taugt ein Pfad dafür nicht
# (Zeichen außerhalb von A–Z a–z 0–9 . _ / @ + -, Ziel = Installation, was
# zwei Mounts auf denselben Pfad ergäbe und den Updater nicht starten ließe, oder ein
# Ziel gegen die Pfadregel, _sicherungsziel_grund):
# Warnung, nichts schreiben, weiter — das Backup selbst geht trotzdem, das Portal
# zeigt „nicht eingebunden“. Dazu die Aufbewahrung, falls sie fehlt: der Timer hat
# sie aus der Unit, ein Lauf aus dem Portal liest sie aus der .env (backup.sh).
_backup_pfade_in_env() {
  local inst ziel
  inst="$(_pfad_absolut "$1")"; ziel="$(_pfad_absolut "$2")"
  if ! _sicherungspfad_gueltig "$inst" || ! _sicherungspfad_gueltig "$ziel"; then
    echo "  WARNUNG: SICHERUNG_INSTALLATION/SICHERUNG_ZIEL nicht in die .env geschrieben —" \
      "Installations- und Backup-Verzeichnis dürfen nur A–Z a–z 0–9 . _ / @ + - enthalten" \
      "(${inst}, ${ziel}). Das Backup läuft trotzdem; das Admin-Portal zeigt es nicht an." >&2
    return 0
  fi
  if [[ "$inst" == "$ziel" ]]; then
    echo "  WARNUNG: SICHERUNG_INSTALLATION/SICHERUNG_ZIEL nicht in die .env geschrieben —" \
      "das Backup-Verzeichnis darf nicht das Installationsverzeichnis selbst sein (${ziel})." \
      "Das Admin-Portal zeigt das Backup nicht an." >&2
    return 0
  fi
  local grund
  if ! grund="$(_sicherungsziel_grund "$ziel" "$inst")"; then
    echo "  WARNUNG: SICHERUNG_INSTALLATION/SICHERUNG_ZIEL nicht in die .env geschrieben —" \
      "${grund} (${ziel}). Das Backup läuft trotzdem; das Admin-Portal zeigt es nicht an." >&2
    return 0
  fi
  _env_setzen "$inst/.env" SICHERUNG_INSTALLATION "$inst"
  _env_setzen "$inst/.env" SICHERUNG_ZIEL "$ziel"
  grep -q '^BACKUP_RETENTION_DAYS=' "$inst/.env" 2>/dev/null \
    || _env_setzen "$inst/.env" BACKUP_RETENTION_DAYS "$BACKUP_AUFBEWAHRUNG_TAGE"
  # Den Zeitplan führt der Updater (Portal); die Uhrzeit nur vorgeben, wenn keine steht.
  _env_setzen "$inst/.env" BACKUP_ZEITPLAN updater
  grep -q '^BACKUP_UHRZEIT=' "$inst/.env" 2>/dev/null \
    || _env_setzen "$inst/.env" BACKUP_UHRZEIT 03:15
}

# Zielverzeichnis eines schon eingerichteten Backups: .env, dann die systemd-Unit
# (CONVOYPLAN_UNIT_DATEI nur für Tests), sonst leer.
_backup_ziel_bestehend() {
  local dir="$1" z unit="${CONVOYPLAN_UNIT_DATEI:-/etc/systemd/system/convoyplan-backup.service}"
  z="$(grep -m1 '^SICHERUNG_ZIEL=' "$dir/.env" 2>/dev/null | cut -d= -f2-)" || true
  if [[ "$z" == /* ]]; then echo "$z"; return; fi
  z="$(sed -n 's/^Environment="\{0,1\}BACKUP_DIR=\([^"]*\)"\{0,1\}$/\1/p' "$unit" 2>/dev/null | head -n1)" || true
  [[ "$z" == /* ]] && echo "$z"
  return 0
}

# _backup_pfade_bei_update DIR TIMER WUNSCH — bei laufendem Timer (TIMER=1) immer,
# sonst nur mit Wunsch (WUNSCH=1); sonst nichts. Vorhandene Schlüssel entfallen nie.
_backup_pfade_bei_update() {
  local dir="$1" timer="$2" wunsch="$3" ziel
  if [[ "$timer" == 1 ]]; then
    ziel="$(_backup_ziel_bestehend "$dir")"
  elif [[ "$wunsch" == 1 ]]; then
    ziel="${OPT_BACKUP_DIR:-$(_backup_ziel_bestehend "$dir")}"
  else
    return 0
  fi
  _backup_pfade_in_env "$dir" "${ziel:-$dir/backups}"
}

# _backup_unit DIR BACKUP_DIR — Inhalt von convoyplan-backup.service (rein).
# Exit 75 heißt bei backup.sh „läuft schon" (etwa aus dem Portal gestartet): keine
# Sicherung verloren, nur keine zweite. Ohne SuccessExitStatus stünde die Unit
# danach als „failed" in systemctl --failed und im Monitoring.
# Nach der Sicherung lädt backup.sh die Kopie außer Haus hoch, und das kann Stunden
# dauern; TimeoutStartSec=infinity macht die unbegrenzte Laufzeit ausdrücklich (bei
# Type=oneshot gilt ohnehin keine Startfrist).
# BACKUP_AUSLOESER=timer: der Zeitplan liegt beim Updater, der Timer ist nur das
# Auffangnetz — backup.sh überspringt einen Lauf des Timers, wenn die letzte
# erfolgreiche Sicherung jünger als 93600 s ist.
_backup_unit() {
  cat <<UNIT
[Unit]
Description=ConvoyPlan backup (database, uploads, certificates)
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
SuccessExitStatus=75
TimeoutStartSec=infinity
Environment="BACKUP_DIR=${2}"
Environment="BACKUP_RETENTION_DAYS=${BACKUP_AUFBEWAHRUNG_TAGE}"
Environment="BACKUP_AUSLOESER=timer"
ExecStart="${1}/scripts/backup.sh"
UNIT
}

# _backup_einrichten DIR BACKUP_DIR
_backup_einrichten() {
  local dir="$1" ziel
  ziel="$(_pfad_absolut "$2")"
  if [[ ! -x "$dir/scripts/backup.sh" ]]; then
    echo "  WARNUNG: scripts/backup.sh fehlt — Backup-Timer nicht eingerichtet."; return 0
  fi
  mkdir -p "$ziel"; chmod 700 "$ziel"
  if ! _systemd_da; then
    echo "  → systemd nicht erkannt. Für ein tägliches Backup diese Zeile in die crontab (root):"
    echo "    15 3 * * *  BACKUP_DIR=\"${ziel}\" \"${dir}/scripts/backup.sh\" >> /var/log/convoyplan-backup.log 2>&1"
    return 0
  fi
  echo "→ Tägliches Backup (systemd-Timer) einrichten..."
  _backup_unit "$dir" "$ziel" | _sudo tee /etc/systemd/system/convoyplan-backup.service >/dev/null
  _sudo tee /etc/systemd/system/convoyplan-backup.timer >/dev/null <<UNIT
[Unit]
Description=Daily ConvoyPlan backup

[Timer]
OnCalendar=*-*-* 03:15
RandomizedDelaySec=30min
Persistent=true
Unit=convoyplan-backup.service

[Install]
WantedBy=timers.target
UNIT
  _sudo systemctl daemon-reload
  _sudo systemctl enable --now convoyplan-backup.timer >/dev/null 2>&1
  echo "  ✓ Backup täglich gegen 03:15 nach ${ziel}, ${BACKUP_AUFBEWAHRUNG_TAGE} Tage aufbewahrt"
}

# Ob ein Backup eingerichtet werden soll: Option, sonst Rückfrage (Standard ja).
_backup_gewuenscht() {
  if [[ -n "$OPT_BACKUP" ]]; then [[ "$OPT_BACKUP" == 1 ]]; return; fi
  [[ -n "$OPT_YES" ]] && return 0
  local antwort
  read -rp "Tägliches Backup (Datenbank, Uploads, Zertifikate) einrichten? [J/n]: " antwort </dev/tty || true
  [[ "$antwort" != [nN] ]]
}

# ── Eigene Overpass-Instanz ──────────────────────────────────────────────────
# docker/overpass, Plan docs/superpowers/plans/2026-10-09-eigene-overpass-instanz.md.
# Der Dienst steht immer in der Compose-Datei und ruht ohne OVERPASS_LOCAL=true.

OVERPASS_EIGENE_URL="http://overpass/api/interpreter"
OVERPASS_OEFFENTLICH_URL="https://overpass-api.de/api/interpreter"

# _ja_nein FRAGE STANDARD(1|0) — Rückfrage mit Standard; ohne Antwort der Standard.
_ja_nein() {
  local frage="$1" std="$2" antwort zeichen="j/N"
  [[ "$std" == 1 ]] && zeichen="J/n"
  read -rp "$frage [$zeichen]: " antwort </dev/tty || true
  if [[ -z "$antwort" ]]; then [[ "$std" == 1 ]]; return; fi
  [[ "$antwort" == [jJyY]* ]]
}

# _overpass_vorher DATEI — "1 1" (an, mit Rückfall), "1 0", "0 0" aus einer vorhandenen .env.
_overpass_vorher() {
  local datei="$1" an=0 rueck=0 urls
  grep -qE '^OVERPASS_LOCAL="?true"?$' "$datei" 2>/dev/null && an=1
  urls=$(grep -m1 '^OVERPASS_URLS=' "$datei" 2>/dev/null | cut -d= -f2- | tr -d '"') || true
  [[ "$urls" == *overpass-api.de* && "$urls" == *"$OVERPASS_EIGENE_URL"* ]] && rueck=1
  echo "$an $rueck"
}

# _overpass_waehlen VORHER_AN VORHER_RUECKFALL — setzt OVERPASS_AN und OVERPASS_RUECKFALL
# (1|0): Option > --yes (bisheriger Wert) > Rückfrage mit bisherigem Wert als Standard.
_overpass_waehlen() {
  local prev_an="$1" prev_rueck="$2"
  OVERPASS_AN="$prev_an" OVERPASS_RUECKFALL="$prev_rueck"
  if [[ -n "$OPT_OVERPASS" ]]; then
    OVERPASS_AN="$OPT_OVERPASS"
  elif [[ -z "$OPT_YES" ]]; then
    echo ""
    echo "Eigene OpenStreetMap-Abfrage-Instanz (Overpass): Brücken, Tankstellen und"
    echo "Baustellen kommen dann aus dieser Installation statt von overpass-api.de —"
    echo "keine Route geht hinaus, kein fremdes Limit. Sie baut aus derselben"
    echo "Kartenregion wie das Routing, braucht zusätzlich Platte und beim Aufbau Stunden."
    _ja_nein "Eigene Instanz betreiben?" "$prev_an" && OVERPASS_AN=1 || OVERPASS_AN=0
  fi
  if [[ "$OVERPASS_AN" != 1 ]]; then OVERPASS_RUECKFALL=0; return 0; fi
  if [[ -n "$OPT_OVERPASS_FALLBACK" ]]; then
    OVERPASS_RUECKFALL="$OPT_OVERPASS_FALLBACK"
  elif [[ -z "$OPT_YES" ]]; then
    _ja_nein "Solange sie baut, overpass-api.de fragen (die Route geht dann dorthin)?" "$prev_rueck" \
      && OVERPASS_RUECKFALL=1 || OVERPASS_RUECKFALL=0
  fi
  return 0
}

# _overpass_env DIR AN RUECKFALL — schreibt OVERPASS_LOCAL und OVERPASS_URLS in DIR/.env.
# Nur, wenn die Compose-Datei den Dienst kennt: die kommt vom letzten Release, und
# ohne Dienst zeigte OVERPASS_URLS auf einen Namen, den es nicht gibt. Eine eigene,
# von Hand gesetzte OVERPASS_URLS fasst das Abschalten nicht an.
_overpass_env() {
  local dir="$1" an="$2" rueck="$3" datei="$1/.env" urls
  if [[ "$an" == 1 ]]; then
    if ! grep -qE '^  overpass:' "$dir/docker-compose.yml" 2>/dev/null; then
      echo "  WARNUNG: Diese Fassung der Stack-Dateien kennt die eigene Overpass-Instanz"
      echo "           noch nicht. Sie kommt mit dem nächsten Release; bis dahin bleibt es"
      echo "           bei overpass-api.de. Danach: Installer mit --update --overpass."
      return 0
    fi
    urls="$OVERPASS_EIGENE_URL"
    [[ "$rueck" == 1 ]] && urls="$urls,$OVERPASS_OEFFENTLICH_URL"
    _env_zeile_setzen "$datei" OVERPASS_LOCAL true
    _env_zeile_setzen "$datei" OVERPASS_URLS "$urls"
    if [[ "$rueck" == 1 ]]; then
      echo "✓ Eigene Overpass-Instanz an, solange sie baut: overpass-api.de"
    else
      echo "✓ Eigene Overpass-Instanz an (baut nach dem Start; bis dahin keine Brückensuche)"
    fi
  else
    _env_zeile_setzen "$datei" OVERPASS_LOCAL ""
    if grep -q "^OVERPASS_URLS=\"\?${OVERPASS_EIGENE_URL}" "$datei" 2>/dev/null; then
      _env_zeile_setzen "$datei" OVERPASS_URLS ""
    fi
  fi
  chmod 600 "$datei"
}

# ── Start ────────────────────────────────────────────────────────────────────

# _container_zustand DIR DIENST — "healthy", "unhealthy", "starting",
# "running" (ohne Healthcheck), "exited" … oder leer, wenn es ihn nicht gibt.
_container_zustand() {
  local id
  id=$(docker compose --project-directory "$1" ps -q "$2" 2>/dev/null | head -n1)
  [[ -n "$id" ]] || return 0
  docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id" 2>/dev/null || true
}

# Wartet, bis das Backend gesund ist (Migrationen beim ersten Start inklusive).
# GraphHopper wird bewusst nicht abgewartet: der Import dauert bis zu zwei Stunden.
_warten_auf_start() {
  local dir="$1" frist="${CONVOYPLAN_START_FRIST_S:-420}" t=0 zustand=""
  printf "→ Warten, bis das Backend bereit ist"
  while (( t < frist )); do
    zustand=$(_container_zustand "$dir" backend)
    case "$zustand" in
      healthy) echo " ✓"; break ;;
      unhealthy|exited|dead)
        echo ""
        _fehler "Das Backend startet nicht (Zustand: ${zustand}). Letzte Zeilen:"
        docker compose --project-directory "$dir" logs --tail 30 backend 2>&1 | sed 's/^/    /' || true
        return 1 ;;
    esac
    printf "."; sleep 5; t=$(( t + 5 ))
  done
  if [[ "$zustand" != healthy ]]; then
    echo ""
    echo "  WARNUNG: Backend nach ${frist} s noch nicht bereit (Zustand: ${zustand:-unbekannt})."
    echo "           Weiter beobachten: docker compose --project-directory \"$dir\" logs -f backend"
  fi
  zustand=$(_container_zustand "$dir" caddy)
  if [[ "$zustand" != running && "$zustand" != healthy ]]; then
    _fehler "Der Proxy (Caddy) läuft nicht (Zustand: ${zustand:-fehlt}). Letzte Zeilen:"
    docker compose --project-directory "$dir" logs --tail 20 caddy 2>&1 | sed 's/^/    /' || true
    return 1
  fi
  return 0
}

_starten() {
  local dir="$1" beschriftung="$2"
  if ! _konvoi "$beschriftung" - docker compose --project-directory "$dir" up -d; then
    echo ""
    _fehler "Der Stack ließ sich nicht starten. Häufige Ursachen: Port 80/443 belegt,"
    echo "        Docker-Netz voll, .env beschädigt. Prüfen mit:"
    echo "          docker compose --project-directory \"$dir\" ps"
    echo "          docker compose --project-directory \"$dir\" logs --tail 50"
    return 1
  fi
  _warten_auf_start "$dir"
}

_hinweis_interne_ca() {
  echo "  Interne CA: Browser warnen, bis sie der Wurzel vertrauen. Wurzelzertifikat holen:"
  echo "    docker compose --project-directory \"$1\" exec caddy cat /data/caddy/pki/authorities/local/root.crt > convoyplan-root.crt"
  echo "  und auf den Geräten (Fahrzeugtablets, Leitstellen-PCs) als vertrauenswürdig installieren."
}

_hinweis_backup() {
  local dir="$1"
  if _backup_timer_aktiv; then
    echo "  Backup: täglich, systemctl list-timers convoyplan-backup.timer"
    echo "  Backups auf derselben Platte schützen nicht vor deren Ausfall — Ziel auf"
    echo "  ein anderes Laufwerk/NAS legen (--backup-dir) oder regelmäßig abholen."
  elif [[ -x "$dir/scripts/backup.sh" ]]; then
    echo "  Backup: von Hand mit \"$dir/scripts/backup.sh\" (kein Timer eingerichtet)"
  fi
  echo "  Die .env (JWT_SECRET!) ist nicht im Backup — getrennt und sicher aufbewahren."
}

# Nur ein Hinweis, nie eine Frage: das Ziel (Konto, Schlüssel) gibt es nicht per
# Option, und mit --yes wird ohnehin nichts gelesen.
_hinweis_offsite() {
  [[ -x "$1/scripts/offsite-einrichten.sh" ]] || return 0
  echo "  Kopie außer Haus einrichten: $1/scripts/offsite-einrichten.sh"
}

_hinweis_deinstallation() {
  # Gegenstück nennen; Daten bleiben dort ohne --delete-data.
  echo "  Deinstallieren (Daten bleiben, außer mit --delete-data):"
  echo "    curl -fsSL https://convoyplan.de/uninstall.sh | bash -s -- --dir \"$1\""
}

# ── Ablauf ───────────────────────────────────────────────────────────────────

_aktualisieren() {
  local ref="$1"
  _patch_env() {
    local key="$1" val="$2"
    if ! grep -q "^${key}=" "$INSTALL_DIR/.env" 2>/dev/null; then
      echo "${key}=${val}" >> "$INSTALL_DIR/.env"
      echo "  + ${key} ergänzt"
    fi
  }

  echo ""
  echo "→ Fehlende Konfigurationseinträge ergänzen..."
  _patch_env "STACK_FILE_PATH"         "${INSTALL_DIR}/docker-compose.yml"
  _patch_env "CADDY_ENTRYPOINT_PATH"   "${INSTALL_DIR}/caddy/entrypoint.sh"
  _patch_env "COMPOSE_PROJECT_NAME"    "convoyplan"
  _patch_env "UPDATER_IMAGE"           "ghcr.io/retttechsolutions/convoyplan/updater:latest"
  _patch_env "BACKEND_IMAGE"           "ghcr.io/retttechsolutions/convoyplan/backend:latest"
  _patch_env "FRONTEND_IMAGE"          "ghcr.io/retttechsolutions/convoyplan/frontend:latest"
  _patch_env "GRAPHHOPPER_IMAGE"       "ghcr.io/retttechsolutions/convoyplan/graphhopper:latest"
  _patch_env "REGION_MERGE_IMAGE"      "ghcr.io/retttechsolutions/convoyplan/osmium:latest"
  _patch_env "MEDIEN_IMAGE"            "ghcr.io/retttechsolutions/convoyplan/medien:latest"
  _patch_env "OVERPASS_IMAGE"          "ghcr.io/retttechsolutions/convoyplan/overpass:latest"
  _patch_env "GITHUB_REPO"             "RettTechSolutions/ConvoyPlan"
  _patch_env "INSTANCE_MODE"           "selfhost"
  if [[ -n "$OPT_ZUSATZ_GESETZT" ]]; then
    local zusatz
    zusatz=$(_zusatz_hosts_normalisieren "$OPT_ZUSATZ") \
      || { _fehler "--additional-hosts: '$OPT_ZUSATZ' enthält einen ungültigen Namen."; exit 2; }
    _env_zeile_setzen "$INSTALL_DIR/.env" ADDITIONAL_HOSTS "$zusatz"
    echo "  ~ ADDITIONAL_HOSTS=${zusatz:-(entfernt)}"
  fi

  _sudo chown -R "$(id -u):$(id -g)" "$INSTALL_DIR"
  chmod 600 "$INSTALL_DIR/.env"

  _stack_dateien_holen "$INSTALL_DIR" "$ref" || exit 1
  # Beim Update nur auf ausdrücklichen Wunsch (--overpass/--no-overpass), ohne Rückfrage.
  if [[ -n "$OPT_OVERPASS" ]]; then
    local _op_an _op_rueck
    read -r _op_an _op_rueck < <(_overpass_vorher "$INSTALL_DIR/.env")
    OPT_YES=1 _overpass_waehlen "$_op_an" "$_op_rueck"
    _overpass_env "$INSTALL_DIR" "$OVERPASS_AN" "$OVERPASS_RUECKFALL"
  fi
  _images_ziehen "$INSTALL_DIR" || exit 1

  echo "→ Verwaiste Updater-Container aufräumen..."
  _cleanup_orphan_updaters "$(_ev COMPOSE_PROJECT_NAME)"

  local rc=0
  local timer=0 wunsch=0
  if _backup_timer_aktiv; then timer=1; elif _backup_gewuenscht; then wunsch=1; fi
  _backup_pfade_bei_update "$INSTALL_DIR" "$timer" "$wunsch"
  _starten "$INSTALL_DIR" "ConvoyPlan neu starten" || rc=$?

  _install_watchdog "$INSTALL_DIR" "$ref"
  _install_prune_timer "$INSTALL_DIR" "$ref"
  if (( wunsch == 1 )); then
    _backup_einrichten "$INSTALL_DIR" "${OPT_BACKUP_DIR:-$INSTALL_DIR/backups}"
  fi
  (( rc == 0 )) || exit "$rc"

  echo ""
  echo "╔══════════════════════════════════════════════════════════╗"
  echo "║  ConvoyPlan wurde aktualisiert!                          ║"
  printf "║  URL: https://%-43s║\n" "$(_ev DOMAIN)/"
  echo "╚══════════════════════════════════════════════════════════╝"
  [[ "$(_ev CADDY_TLS_MODE)" == internal ]] && _hinweis_interne_ca "$INSTALL_DIR"
  _hinweis_backup "$INSTALL_DIR"
  _hinweis_offsite "$INSTALL_DIR"
  echo ""
  exit 0
}

main() {
  _optionen_lesen "$@" || exit 2

  _banner

  # Ohne Terminal (Ansible, Cloud-Init, CI) gibt es kein /dev/tty für die
  # Rückfragen; bisher endete das mit einem nackten Lesefehler.
  if [[ -z "$OPT_YES" ]] && ! { : </dev/tty; } 2>/dev/null; then
    _fehler "Kein Terminal für Rückfragen. Für eine Installation ohne Rückfragen --yes"
    echo "        und mindestens --domain und --email angeben (--help zeigt alle Optionen)." >&2
    exit 2
  fi

  # Voraussetzungen prüfen
  if ! command -v docker &>/dev/null; then
    _fehler "'docker' nicht gefunden."
    echo "       Installieren: https://docs.docker.com/engine/install/"
    exit 1
  fi
  if ! docker compose version &>/dev/null; then
    _fehler "Docker Compose Plugin nicht gefunden."
    echo "       Installieren: https://docs.docker.com/compose/install/"
    exit 1
  fi
  if ! docker info &>/dev/null; then
    _fehler "Docker-Daemon nicht erreichbar. Docker starten und erneut versuchen."
    exit 1
  fi
  if ! command -v curl &>/dev/null || ! command -v openssl &>/dev/null; then
    _fehler "'curl' und 'openssl' werden gebraucht."
    exit 1
  fi
  echo "✓ Docker und Docker Compose gefunden"

  # sudo-Verfügbarkeit prüfen (für root-eigene Docker-Artefakte und systemd).
  # Als root braucht es kein sudo — auf schlanken Systemen ist es gar nicht da.
  if [[ "$EUID" -ne 0 ]]; then
    if ! command -v sudo &>/dev/null; then
      _fehler "sudo nicht gefunden. Installation als root starten."
      exit 1
    fi
    if ! sudo -n true 2>/dev/null; then
      if [[ -n "$OPT_YES" ]]; then
        _fehler "sudo verlangt ein Passwort. Ohne Rückfragen als root oder mit NOPASSWD starten."
        exit 1
      fi
      echo ""
      echo "Dieser Installer benötigt sudo-Rechte, um von Docker als root angelegte"
      echo "Verzeichnisse bereinigen zu können. Bitte sudo-Passwort einmalig eingeben:"
      sudo true || { _fehler "sudo nicht verfügbar. Installation als root starten: sudo bash"; exit 1; }
    fi
    echo "✓ sudo verfügbar"
  fi
  echo ""

  # Eingaben
  INSTALL_DIR="$OPT_DIR"
  [[ -n "$INSTALL_DIR" ]] || _frage "Installationsverzeichnis" "$HOME/convoyplan" INSTALL_DIR --dir || exit 2

  # Vor jedem `sudo chown -R "$INSTALL_DIR"`: absoluter Pfad und keines der
  # Systemverzeichnisse, damit ein Tippfehler nie den Host umeignet.
  case "$INSTALL_DIR" in
    /*) : ;;
    *) _fehler "Installationsverzeichnis muss ein absoluter Pfad sein."; exit 1 ;;
  esac
  INSTALL_DIR="${INSTALL_DIR%/}"
  case "$INSTALL_DIR" in
    "" | "/usr" | "/usr/"* | "/etc" | "/etc/"* | "/bin" | "/sbin" | "/lib" | "/lib/"* \
    | "/var" | "/var/"* | "/boot" | "/dev" | "/proc" | "/sys" | "/home" | "/root")
      _fehler "Ungültiges Installationsverzeichnis '$INSTALL_DIR' — bitte einen dedizierten Pfad wählen (z. B. \$HOME/convoyplan)."
      exit 1 ;;
  esac

  local ref
  ref=$(_release_ref)

  # ── Bestehende Installation erkennen ───────────────────────────────────────
  local PREV_DOMAIN="" PREV_EMAIL="" PREV_DB_PASS="" PREV_JWT=""
  local PREV_OSM_URL="" PREV_OSM_FILE="" PREV_JAVA_OPTS=""
  local PREV_LICENSE="" PREV_GH_TOKEN="" PREV_INSTANCE_MODE="" PREV_TLS=""
  local PREV_HTTP_PORT="" PREV_HTTPS_PORT="" PREV_ZUSATZ=""

  if [[ -f "$INSTALL_DIR/.env" ]]; then
    if [[ -n "$(_ev POSTGRES_PASSWORD)" && -n "$(_ev DOMAIN)" ]]; then
      local modus="$OPT_MODUS"
      if [[ -z "$modus" ]]; then
        if [[ -n "$OPT_YES" ]]; then
          modus=update
        else
          echo ""
          echo "Bestehende ConvoyPlan-Installation in '$INSTALL_DIR' gefunden."
          echo "  [J] Nur aktualisieren — Einstellungen beibehalten  (empfohlen)"
          echo "  [n] Neu konfigurieren — Werte als Vorauswahl laden"
          local _upd=""
          read -rp "Auswahl [J/n]: " _upd </dev/tty || true
          # Nicht ${_upd,,}: macOS bringt Bash 3.2 mit, die kennt das erst ab Bash 4.
          [[ "$_upd" == [nN] ]] && modus=reconfigure || modus=update
        fi
      fi
      [[ "$modus" == update ]] && _aktualisieren "$ref"
    elif [[ "$OPT_MODUS" == update ]]; then
      _fehler "--update: in '$INSTALL_DIR' liegt keine vollständige Installation."
      exit 1
    fi
    PREV_DOMAIN=$(_ev DOMAIN)
    PREV_EMAIL=$(_ev ACME_EMAIL)
    PREV_DB_PASS=$(_ev POSTGRES_PASSWORD)
    PREV_JWT=$(_ev JWT_SECRET)
    PREV_INSTANCE_MODE=$(_ev INSTANCE_MODE)
    PREV_OSM_URL=$(_ev OSM_DOWNLOAD_URL)
    PREV_OSM_FILE=$(_ev OSM_FILENAME)
    # Steht in Anführungszeichen in der .env — abziehen, sonst kommt bei jeder
    # Neukonfiguration eine Schicht dazu (""-Xmx8g …"" liest Compose als leer).
    PREV_JAVA_OPTS=$(_ev JAVA_OPTS | sed -E 's/^"+//; s/"+$//')
    PREV_LICENSE=$(_ev LICENSE_KEY)
    PREV_GH_TOKEN=$(_ev GITHUB_TOKEN)
    PREV_TLS=$(_ev CADDY_TLS_MODE)
    PREV_HTTP_PORT=$(_ev HTTP_PORT)
    PREV_HTTPS_PORT=$(_ev HTTPS_PORT)
    PREV_ZUSATZ=$(_ev ADDITIONAL_HOSTS | sed -E 's/^"+//; s/"+$//')
    echo "✓ Bestehende Werte geladen."
    echo ""
  elif [[ "$OPT_MODUS" == update ]]; then
    _fehler "--update: in '$INSTALL_DIR' liegt keine Installation."
    exit 1
  fi

  # Domain, TLS, E-Mail
  DOMAIN="${OPT_DOMAIN:-}"
  if [[ -n "$DOMAIN" ]]; then
    _domain_gueltig "$DOMAIN" || { _fehler "--domain '$DOMAIN' ist kein gültiger Hostname."; exit 2; }
  else
    _frage_bis_gueltig "Domain (z.B. convoy.example.com)" "$PREV_DOMAIN" DOMAIN --domain \
      _domain_gueltig "Nur Buchstaben, Ziffern, Punkte und Bindestriche." || exit 2
  fi

  TLS_MODE="${OPT_TLS:-}"
  if [[ -z "$TLS_MODE" ]]; then
    TLS_MODE="${PREV_TLS:-letsencrypt}"
    if [[ -z "$OPT_YES" ]] && ! _ist_ip "$DOMAIN"; then
      echo ""
      echo "HTTPS-Zertifikat:"
      echo "  1) Let's Encrypt — der Server ist aus dem Internet auf Port 80/443 erreichbar"
      echo "  2) Interne CA    — nur im internen Netz; Browser müssen der Wurzel vertrauen"
      echo "     (Ein eigenes Zertifikat der Organisation lädt man im Setup-Assistenten hoch.)"
      local _tls_wahl="" _std=1
      [[ "$TLS_MODE" == internal ]] && _std=2
      read -rp "Auswahl [${_std}]: " _tls_wahl </dev/tty || true
      case "${_tls_wahl:-$_std}" in
        1) TLS_MODE=letsencrypt ;;
        2) TLS_MODE=internal ;;
        *) _fehler "Ungültige Auswahl '${_tls_wahl}'."; exit 2 ;;
      esac
    fi
  fi
  if _ist_ip "$DOMAIN"; then
    echo ""
    echo "  WARNUNG: Mit einer IP-Adresse läuft ConvoyPlan nur über HTTP. Ohne HTTPS gibt es"
    echo "           kein GPS im Fahrer-Link, keine Passkeys und keine Offline-Karten."
    echo "           Besser: einen DNS-Namen vergeben und --tls internal wählen."
  fi

  ACME_EMAIL="${OPT_EMAIL:-}"
  if [[ -n "$ACME_EMAIL" ]]; then
    _email_gueltig "$ACME_EMAIL" || { _fehler "--email '$ACME_EMAIL' ist keine gültige Adresse."; exit 2; }
  else
    _frage_bis_gueltig "E-Mail für Let's Encrypt und Benachrichtigungen" "$PREV_EMAIL" ACME_EMAIL --email \
      _email_gueltig "Keine gültige E-Mail-Adresse." || exit 2
  fi

  # Weitere Namen: ohne Angabe bleibt, was in der .env stand.
  if [[ -n "$OPT_ZUSATZ_GESETZT" ]]; then
    ZUSATZ_HOSTS=$(_zusatz_hosts_normalisieren "$OPT_ZUSATZ") \
      || { _fehler "--additional-hosts: '$OPT_ZUSATZ' enthält einen ungültigen Namen."; exit 2; }
  else
    ZUSATZ_HOSTS=$(_zusatz_hosts_normalisieren "$PREV_ZUSATZ") || ZUSATZ_HOSTS=""
  fi

  # Ports
  HTTP_PORT="${OPT_HTTP_PORT:-${PREV_HTTP_PORT:-80}}"
  HTTPS_PORT="${OPT_HTTPS_PORT:-${PREV_HTTPS_PORT:-443}}"
  _port_gueltig "$HTTP_PORT" && _port_gueltig "$HTTPS_PORT" \
    || { _fehler "Ungültiger Port ($HTTP_PORT/$HTTPS_PORT)."; exit 2; }
  if [[ "$TLS_MODE" == letsencrypt && ( "$HTTP_PORT" != 80 || "$HTTPS_PORT" != 443 ) ]]; then
    echo "  WARNUNG: Let's Encrypt prüft über Port 80/443 von außen — mit anderen Ports nur hinter"
    echo "           einer Weiterleitung, die genau diese Ports auf ${HTTP_PORT}/${HTTPS_PORT} lenkt."
  fi

  # Datenbankpasswort: bestehendes bleibt, sonst Umgebung, sonst zufällig.
  if [[ -n "$OPT_DB_PASSWORD" ]]; then
    _db_passwort_gueltig "$OPT_DB_PASSWORD" || {
      _fehler "CONVOYPLAN_DB_PASSWORD: mindestens 12 Zeichen aus A–Z a–z 0–9 . _ ~ -"; exit 2; }
    if [[ -n "$PREV_DB_PASS" && "$OPT_DB_PASSWORD" != "$PREV_DB_PASS" ]]; then
      _fehler "Das Datenbankpasswort lässt sich hier nicht ändern: die Datenbank hat das alte schon."
      echo "        Erst in PostgreSQL ändern (ALTER USER), dann die .env anpassen." >&2
      exit 2
    fi
    DB_PASSWORD="$OPT_DB_PASSWORD"
  elif [[ -n "$PREV_DB_PASS" ]]; then
    DB_PASSWORD="$PREV_DB_PASS"
  else
    DB_PASSWORD=$(_db_passwort_erzeugen)
    echo "✓ Datenbankpasswort zufällig erzeugt (steht in der .env)"
  fi

  # Region
  local region="$OPT_REGION"
  if [[ -z "$region" && -n "$PREV_OSM_FILE" && ( -n "$OPT_YES" ) ]]; then
    region="-"   # beibehalten
  fi
  if [[ -z "$region" ]]; then
    if [[ -n "$OPT_YES" ]]; then
      region=dach
    else
      echo ""
      echo "OSM-Region wählen:"
      echo "  1) DACH: DE+AT+CH+LI (~6 GB Download, 8 GB Heap für den Import)"
      echo "  2) Deutschland       (~4,5 GB, 6 GB Heap)"
      echo "  3) Bayern            (~0,8 GB, 3 GB Heap)"
      echo "  4) Berlin            (~0,1 GB, für Tests)"
      echo "  5) Eigene URL eingeben (https://download.geofabrik.de/…osm.pbf)"
      if [[ -n "$PREV_OSM_FILE" ]]; then
        read -rp "Auswahl [Enter = beibehalten: $PREV_OSM_FILE]: " region </dev/tty || true
        region="${region:--}"
      else
        read -rp "Auswahl [1]: " region </dev/tty || true
        region="${region:-1}"
      fi
      if [[ "$region" == 5 ]]; then
        _frage "OSM-Download-URL" "" region --region || exit 2
      fi
    fi
  fi
  if [[ "$region" == "-" ]]; then
    OSM_URL="$PREV_OSM_URL"
    OSM_FILE="$PREV_OSM_FILE"
    JAVA_OPTS="${PREV_JAVA_OPTS:--Xmx4g -Xms1g -XX:+UseG1GC}"
    XMX_GB=$(_xmx_gb_aus "$JAVA_OPTS")
    PLATTE_GB=20
  elif ! _region_aufloesen "$region"; then
    _fehler "Unbekannte Region '$region' (dach, germany, bayern, berlin oder https://…osm.pbf)."
    exit 2
  fi

  # Lizenzschlüssel — optional. Bei einer Neukonfiguration bleibt ein
  # vorhandener Wert mit Enter erhalten.
  LICENSE_KEY="${OPT_LICENSE:-}"
  if [[ -z "$LICENSE_KEY" && -z "$OPT_YES" ]]; then
    echo ""
    if [[ -n "$PREV_LICENSE" ]]; then
      read -rp "Lizenzschlüssel [Enter = bestehenden beibehalten]: " LICENSE_KEY </dev/tty || true
    else
      read -rp "Lizenzschlüssel [Enter = Demo-Modus]: " LICENSE_KEY </dev/tty || true
    fi
  fi
  LICENSE_KEY="${LICENSE_KEY:-$PREV_LICENSE}"
  _lizenz_gueltig "$LICENSE_KEY" || { _fehler "Der Lizenzschlüssel enthält unzulässige Zeichen."; exit 2; }

  # Kein GitHub-Token: Das Repository ist öffentlich, Updater und Backend lesen
  # die GitHub-API auch ohne. Ein Token hebt nur das Rate-Limit (60 → 5000
  # Anfragen/Stunde je IP) und lässt sich bei Bedarf im Admin-Panel hinterlegen.
  # Ein vorhandener Eintrag aus einer früheren Installation bleibt erhalten.
  GITHUB_TOKEN="${PREV_GH_TOKEN:-}"
  INSTANCE_MODE="${PREV_INSTANCE_MODE:-selfhost}"
  # JWT_SECRET beibehalten oder neu generieren
  JWT_SECRET="${PREV_JWT:-$(openssl rand -hex 32)}"

  echo ""
  _preflight "$INSTALL_DIR" "$XMX_GB" "$PLATTE_GB" "$DOMAIN" "$TLS_MODE" \
    "$HTTP_PORT" "$HTTPS_PORT" convoyplan || exit 1
  _hosts_einrichten "$DOMAIN" "$TLS_MODE"

  local backup=0
  _backup_gewuenscht && backup=1
  local _op_an _op_rueck
  read -r _op_an _op_rueck < <(_overpass_vorher "$INSTALL_DIR/.env")
  _overpass_waehlen "$_op_an" "$_op_rueck"

  mkdir -p "$INSTALL_DIR"
  # Docker (Daemon läuft als root) kann Dateien und Verzeichnisse im Install-Dir
  # als root anlegen. Ownership einmalig auf den aktuellen User zurücksetzen,
  # damit alle nachfolgenden Operationen ohne sudo laufen.
  _sudo chown -R "$(id -u):$(id -g)" "$INSTALL_DIR"

  echo ""
  _stack_dateien_holen "$INSTALL_DIR" "$ref" || exit 1
  _env_schreiben "$INSTALL_DIR/.env"
  _overpass_env "$INSTALL_DIR" "$OVERPASS_AN" "$OVERPASS_RUECKFALL"
  if (( backup == 1 )); then
    _backup_pfade_in_env "$INSTALL_DIR" "${OPT_BACKUP_DIR:-$INSTALL_DIR/backups}"
  fi
  echo "✓ Konfiguration geschrieben ($INSTALL_DIR/.env, nur für den Besitzer lesbar)"

  _images_ziehen "$INSTALL_DIR" || exit 1

  local rc=0
  _starten "$INSTALL_DIR" "ConvoyPlan starten" || rc=$?

  _install_watchdog "$INSTALL_DIR" "$ref"
  _install_prune_timer "$INSTALL_DIR" "$ref"
  (( backup == 1 )) && _backup_einrichten "$INSTALL_DIR" "${OPT_BACKUP_DIR:-$INSTALL_DIR/backups}"
  (( rc == 0 )) || exit "$rc"

  echo ""
  local GH_HINT1 GH_HINT2
  # GraphHopper-Hinweis je nach Region (max. 54 ASCII-Zeichen für saubere Box)
  if [[ "$OSM_FILE" == *"dach-latest"* ]]; then
    GH_HINT1="! Routing-Graph DACH: ca. 60-120 Min. Ladezeit"
    GH_HINT2="  Voraussetzung: mind. 8 GB RAM verfuegbar"
  elif [[ "$OSM_FILE" == *"germany-latest"* ]]; then
    GH_HINT1="! Routing-Graph DE: ca. 45-90 Min. Ladezeit"
    GH_HINT2="  Voraussetzung: mind. 6 GB RAM verfuegbar"
  elif [[ "$OSM_FILE" == *"bayern"* ]]; then
    GH_HINT1="! Routing-Graph BY: ca. 10-20 Min. Ladezeit"
    GH_HINT2="  Voraussetzung: mind. 3 GB RAM verfuegbar"
  else
    GH_HINT1="i GraphHopper laedt im Hintergrund"
    GH_HINT2="  Routing steht danach bereit"
  fi

  local schema=https
  _ist_ip "$DOMAIN" && schema=http
  local port_teil=""
  [[ "$schema" == https && "$HTTPS_PORT" != 443 ]] && port_teil=":${HTTPS_PORT}"
  [[ "$schema" == http && "$HTTP_PORT" != 80 ]] && port_teil=":${HTTP_PORT}"

  echo "╔══════════════════════════════════════════════════════════╗"
  echo "║  ConvoyPlan wurde gestartet!                             ║"
  printf "║  Setup-Wizard: %-42s║\n" "${schema}://${DOMAIN}${port_teil}/setup"
  echo "╠══════════════════════════════════════════════════════════╣"
  printf "║  %-56s║\n" "$GH_HINT1"
  printf "║  %-56s║\n" "$GH_HINT2"
  echo "║  Fortschritt: Befehl unter diesem Kasten                 ║"
  echo "╠══════════════════════════════════════════════════════════╣"
  echo "║  Lizenz: Admin-Panel > System > Lizenz nach dem Setup    ║"
  echo "║  Anfrage: anfrage@convoyplan.de (mit Instanz-UUID)       ║"
  echo "╚══════════════════════════════════════════════════════════╝"
  # Mit Verzeichnis, damit der Befehl von überall geht; der Pfad passt
  # nicht in den Kasten.
  echo "  Routing-Graph beobachten:"
  echo "    docker compose --project-directory \"$INSTALL_DIR\" logs -f graphhopper"
  [[ "$TLS_MODE" == internal ]] && _hinweis_interne_ca "$INSTALL_DIR"
  _hinweis_backup "$INSTALL_DIR"
  _hinweis_offsite "$INSTALL_DIR"
  _hinweis_deinstallation "$INSTALL_DIR"
  echo ""
}

[[ -n "${CONVOYPLAN_INSTALL_LIB:-}" ]] || main "$@"
