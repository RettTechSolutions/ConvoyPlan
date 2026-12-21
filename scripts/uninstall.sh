#!/usr/bin/env bash
# ConvoyPlan-Deinstallation für Linux und macOS — Gegenstück zu install.sh.
#
#   curl -fsSL https://convoyplan.de/uninstall.sh | bash
#
# Ohne Rückfragen:
#
#   … | bash -s -- --yes --dir /opt/convoyplan                # Daten bleiben
#   … | bash -s -- --yes --dir /opt/convoyplan --delete-data  # alles weg, Backups bleiben
#
# Standard ist die zurückhaltende Seite: Container, Netz, systemd-Units,
# hosts-Eintrag und die ConvoyPlan-Images gehen; Datenbank, Uploads,
# Zertifikate, Routing-Graph und das Installationsverzeichnis mit der .env
# bleiben. Ein erneuter Lauf von install.sh mit demselben Verzeichnis nimmt
# sie wieder auf. Daten löscht nur --delete-data bzw. eine Rückfrage mit
# eingetippter Domain; Backups nur zusätzlich --delete-backups.
#
# Mit CONVOYPLAN_UNINSTALL_LIB=1 als Bibliothek ladbar — so prüft
# scripts/tests/test_uninstall.sh die Entscheidungen ohne Docker.
set -euo pipefail

IMAGE_PREFIX="ghcr.io/retttechsolutions/convoyplan/"
HOSTS_MARKE="# ConvoyPlan (Installer)"
UNITS="convoyplan-updater-watchdog convoyplan-backup convoyplan-image-prune"

_hilfe() {
cat <<'HILFE'
ConvoyPlan-Deinstallation

Aufruf:  uninstall.sh [Optionen]

Ohne Optionen fragt das Skript nach. Mit --yes fragt es nichts und nimmt für
alles, was nicht angegeben ist, den zurückhaltenden Standard (Daten bleiben).

  -y, --yes, --unattended   Keine Rückfragen                (CONVOYPLAN_YES=1)
      --dir PFAD            Installationsverzeichnis        (CONVOYPLAN_DIR)
                            Standard: $HOME/convoyplan
      --delete-data         Auch Datenbank, Uploads, Zertifikate, Routing-Graph
                            und das Installationsverzeichnis (.env!) löschen
                                                            (CONVOYPLAN_DELETE_DATA=1)
      --keep-data           Daten behalten (Standard)       (CONVOYPLAN_DELETE_DATA=0)
      --delete-backups      Mit --delete-data auch die Backups löschen
                                                            (CONVOYPLAN_DELETE_BACKUPS=1)
      --keep-images         ConvoyPlan-Images nicht löschen (CONVOYPLAN_KEEP_IMAGES=1)
  -h, --help                Diese Hilfe

Immer entfernt: Container und Netz des Stacks, Hilfscontainer des Updaters,
die systemd-Units (Watchdog, Backup-Timer, Image-Aufräumer) und der
hosts-Eintrag des Installers. Fremde Images (PostGIS, Caddy, Alpine) bleiben; die räumt
`docker image prune -a` auf, wenn sonst nichts sie braucht.
HILFE
}

# ── Optionen ─────────────────────────────────────────────────────────────────
OPT_YES="${CONVOYPLAN_YES:-}"
OPT_DIR="${CONVOYPLAN_DIR:-}"
OPT_DATEN="${CONVOYPLAN_DELETE_DATA:-}"
OPT_BACKUPS="${CONVOYPLAN_DELETE_BACKUPS:-}"
OPT_IMAGES_BEHALTEN="${CONVOYPLAN_KEEP_IMAGES:-}"
# Nur für scripts/tests/test_uninstall.sh überschreibbar.
HOSTS_DATEI="${CONVOYPLAN_HOSTS_DATEI:-/etc/hosts}"
SYSTEMD_DIR="${CONVOYPLAN_SYSTEMD_DIR:-/etc/systemd/system}"

_fehler() { echo "FEHLER: $*" >&2; }

_ja_nein() {
  case "$1" in 1|true|yes|ja) echo 1 ;; 0|false|no|nein) echo 0 ;; *) echo "" ;; esac
}

_optionen_lesen() {
  while (( $# > 0 )); do
    case "$1" in
      -y|--yes|--unattended) OPT_YES=1 ;;
      --dir)
        if (( $# < 2 )); then _fehler "--dir braucht einen Wert."; return 2; fi
        OPT_DIR="$2"; shift ;;
      --delete-data) OPT_DATEN=1 ;;
      --keep-data) OPT_DATEN=0 ;;
      --delete-backups) OPT_BACKUPS=1 ;;
      --keep-images) OPT_IMAGES_BEHALTEN=1 ;;
      -h|--help) _hilfe; exit 0 ;;
      *) _fehler "Unbekannte Option '$1' (--help zeigt alle)."; return 2 ;;
    esac
    shift
  done
  OPT_YES=$(_ja_nein "$OPT_YES"); [[ "$OPT_YES" == 1 ]] || OPT_YES=""
  OPT_DATEN=$(_ja_nein "$OPT_DATEN")
  OPT_BACKUPS=$(_ja_nein "$OPT_BACKUPS")
  OPT_IMAGES_BEHALTEN=$(_ja_nein "$OPT_IMAGES_BEHALTEN")
  if [[ "$OPT_BACKUPS" == 1 && "$OPT_DATEN" == 0 ]]; then
    _fehler "--delete-backups nur zusammen mit --delete-data."; return 2
  fi
  return 0
}

# ── Prüfungen (rein) ─────────────────────────────────────────────────────────

# Dieselbe Sperrliste wie install.sh vor `chown -R`, dazu $HOME selbst: hier
# folgt ein `rm -rf`, und ein Tippfehler darf nie den Host leeren.
_verzeichnis_gueltig() {
  local d="${1%/}"
  case "$d" in /*) : ;; *) return 1 ;; esac
  case "$d" in
    "" | "/usr" | "/usr/"* | "/etc" | "/etc/"* | "/bin" | "/sbin" | "/lib" | "/lib/"* \
    | "/var" | "/var/"* | "/boot" | "/dev" | "/proc" | "/sys" | "/home" | "/root" | "/opt" | "/tmp")
      return 1 ;;
  esac
  [[ "$d" != "${HOME%/}" ]] || return 1
  [[ "$d" != *"/.."* && "$d" != *"/./"* ]]
}

# Liegt in DIR eine ConvoyPlan-Installation? Nur dann wird das Verzeichnis
# gelöscht — ein falsches --dir soll höchstens „nichts gefunden" ergeben.
_ist_installation() {
  local d="$1"
  [[ -f "$d/.env" ]] && grep -q '^POSTGRES_PASSWORD=' "$d/.env" 2>/dev/null && return 0
  [[ -f "$d/docker-compose.yml" ]] && grep -qF "$IMAGE_PREFIX" "$d/docker-compose.yml" 2>/dev/null
}

_projekt_gueltig() { [[ "$1" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; }

# _env_wert DATEI SCHLÜSSEL — ohne `source`, wie backup.sh.
_env_wert() { [[ -f "$1" ]] || return 0; sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n1; }

# Gehört die Unit zu diesem Verzeichnis? Der Installer schreibt den Pfad in
# ExecStart. Eine Unit einer anderen Installation bleibt stehen.
_unit_gehoert_zu() { grep -qF "\"${2%/}/" "$1" 2>/dev/null; }

# BACKUP_DIR aus der Backup-Unit (Environment="BACKUP_DIR=…").
_backup_dir_aus_unit() {
  sed -nE 's/^Environment="BACKUP_DIR=(.*)"$/\1/p' "$1" 2>/dev/null | head -n1
}

# _backup_dir_ermitteln DIR — Backup-Verzeichnis: SICHERUNG_ZIEL aus der .env
# (absolut), dann BACKUP_DIR der eigenen Unit, dann DIR/backups (nur falls da).
_backup_dir_ermitteln() {
  local dir="$1" b
  b=$(_env_wert "$dir/.env" SICHERUNG_ZIEL)
  if [[ "$b" == /* ]]; then echo "$b"; return 0; fi
  if [[ -f "$SYSTEMD_DIR/convoyplan-backup.service" ]] \
     && _unit_gehoert_zu "$SYSTEMD_DIR/convoyplan-backup.service" "$dir"; then
    b=$(_backup_dir_aus_unit "$SYSTEMD_DIR/convoyplan-backup.service")
    if [[ -n "$b" ]]; then echo "$b"; return 0; fi
  fi
  [[ -d "$dir/backups" ]] && echo "$dir/backups"
  return 0
}

# _hosts_ohne_eintrag DATEI DOMAIN — gibt die Datei ohne die Zeile aus, die
# der Installer für DOMAIN geschrieben hat (erkannt an der Marke). Andere
# Einträge, auch von Hand gesetzte für dieselbe Domain, bleiben.
_hosts_ohne_eintrag() {
  awk -v d="$2" -v m="$HOSTS_MARKE" 'BEGIN { d = tolower(d) }
    {
      z = $0; k = index(z, "#")
      if (k > 0 && index(substr(z, k), m) == 1) {
        split(substr(z, 1, k - 1), f, /[ \t]+/)
        n = 0; for (i in f) if (f[i] != "") n++
        if (f[1] == "127.0.0.1" && n == 2 && tolower(f[2]) == d) next
      }
      print
    }' "$1"
}

# _behalten_unter DIR BACKUP_DIR — liegt BACKUP_DIR in DIR, der oberste
# Eintrag darunter, der stehen bleiben muss; sonst leer.
_behalten_unter() {
  local dir="${1%/}" b="${2%/}" rel
  [[ -n "$b" && "$b" == "$dir/"* ]] || return 0
  rel="${b#"$dir"/}"
  echo "${rel%%/*}"
}

# ── Rechnerzustand ───────────────────────────────────────────────────────────

_sudo() { if [[ "$EUID" -eq 0 ]]; then "$@"; else sudo "$@"; fi; }

DOCKER_DA=""
_docker() { [[ -n "$DOCKER_DA" ]] && docker "$@"; }

# Was zur Installation gehört, über die Labels von Compose — das findet auch
# ohne Compose-Datei, was sie angelegt hat. Dazu die Container, die der Updater
# selbst mit `docker run` startet (Regionswechsel, Neustart-Helfer) und
# verwaiste Updater aus alten Fassungen (siehe install.sh).
_container_ids() {
  local p="$1"
  {
    _docker ps -aq --filter "label=com.docker.compose.project=${p}" 2>/dev/null || true
    _docker ps -aq --filter "name=^convoyplan-region-import-" 2>/dev/null || true
    _docker ps -aq --filter "name=^${p}-updater-restart-" 2>/dev/null || true
    _docker ps -aq --filter "name=^[0-9a-f]{12}_${p}-updater-1$" 2>/dev/null || true
  } | sort -u
}

# Wo liegt die Installation, deren Container gerade laufen? Das Compose-Label
# working_dir taugt nicht: legt der Updater Container neu an, steht dort sein
# eigener Pfad (/stack). STACK_FILE_PATH in seiner Umgebung ist der Host-Pfad.
_projekt_verzeichnis() {
  local id pfad
  id=$(_docker ps -aq --filter "label=com.docker.compose.project=$1" \
         --filter "label=com.docker.compose.service=updater" 2>/dev/null | head -n1 || true)
  [[ -n "$id" ]] || return 0
  pfad=$(_docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$id" 2>/dev/null \
         | sed -n 's/^STACK_FILE_PATH=//p' | head -n1 || true)
  [[ -n "$pfad" ]] && dirname "$pfad"
  return 0
}

_volumes() {
  local p="$1"
  {
    _docker volume ls -q --filter "label=com.docker.compose.project=${p}" 2>/dev/null || true
    _docker volume ls -q --filter "name=^${p}_" 2>/dev/null || true
  } | grep -E "^${p}_" | sort -u || true
}

_netze() {
  _docker network ls -q --filter "label=com.docker.compose.project=$1" 2>/dev/null | sort -u || true
}

_images() {
  _docker images --format '{{.Repository}} {{.ID}}' 2>/dev/null \
    | awk -v p="$IMAGE_PREFIX" 'index($1, p) == 1 { print $2 }' | sort -u || true
}

# ── Rückfragen ───────────────────────────────────────────────────────────────

_frage_jn() {   # _frage_jn "Text" STANDARD(j|n) — Rückgabe 0 = ja
  local antwort std="$2"
  read -rp "$1 " antwort </dev/tty || true
  antwort="${antwort:-$std}"
  [[ "$antwort" == [jJyY] ]]
}

# ── Schritte ─────────────────────────────────────────────────────────────────

_units_entfernen() {
  local dir="$1" u entfernt=0
  for u in $UNITS; do
    [[ -f "$SYSTEMD_DIR/$u.service" || -f "$SYSTEMD_DIR/$u.timer" ]] || continue
    if [[ -f "$SYSTEMD_DIR/$u.service" ]] && ! _unit_gehoert_zu "$SYSTEMD_DIR/$u.service" "$dir"; then
      echo "  ! $u gehört zu einer anderen Installation — bleibt stehen."
      continue
    fi
    if command -v systemctl &>/dev/null; then
      _sudo systemctl disable --now "$u.timer" >/dev/null 2>&1 || true
      _sudo systemctl stop "$u.service" >/dev/null 2>&1 || true
    fi
    _sudo rm -f "$SYSTEMD_DIR/$u.service" "$SYSTEMD_DIR/$u.timer"
    echo "✓ systemd: $u entfernt"
    entfernt=1
  done
  if (( entfernt )) && command -v systemctl &>/dev/null; then
    _sudo systemctl daemon-reload >/dev/null 2>&1 || true
  fi
}

_stack_entfernen() {
  local dir="$1" projekt="$2" daten="$3" ids netze vols
  if [[ -z "$DOCKER_DA" ]]; then
    echo "  ! Docker nicht erreichbar — Container, Netz und Volumes übersprungen."
    return 0
  fi
  if [[ -f "$dir/docker-compose.yml" && -f "$dir/.env" ]]; then
    echo "→ Stack anhalten und entfernen..."
    if [[ "$daten" == 1 ]]; then
      docker compose --project-directory "$dir" down --remove-orphans --volumes || true
    else
      docker compose --project-directory "$dir" down --remove-orphans || true
    fi
  fi
  # Nachkehren: was `down` nicht kennt oder ohne Compose-Datei übrig blieb.
  ids=$(_container_ids "$projekt")
  if [[ -n "$ids" ]]; then
    # shellcheck disable=SC2086
    docker rm -f $ids >/dev/null 2>&1 || true
  fi
  netze=$(_netze "$projekt")
  if [[ -n "$netze" ]]; then
    # shellcheck disable=SC2086
    docker network rm $netze >/dev/null 2>&1 || true
  fi
  echo "✓ Container und Netz entfernt"
  if [[ "$daten" == 1 ]]; then
    vols=$(_volumes "$projekt")
    if [[ -n "$vols" ]]; then
      # shellcheck disable=SC2086
      docker volume rm $vols >/dev/null 2>&1 \
        || echo "  ! Nicht alle Volumes ließen sich löschen: docker volume ls --filter name=^${projekt}_"
    fi
    echo "✓ Volumes gelöscht (Datenbank, Uploads, Zertifikate, Routing-Graph)"
  fi
}

_images_entfernen() {
  local ids
  [[ -n "$DOCKER_DA" ]] || return 0
  ids=$(_images)
  [[ -n "$ids" ]] || return 0
  # shellcheck disable=SC2086
  docker rmi -f $ids >/dev/null 2>&1 || true
  echo "✓ ConvoyPlan-Images entfernt"
}

_hosts_aufraeumen() {
  local domain="$1" tmp
  [[ -n "$domain" && -r "$HOSTS_DATEI" ]] || return 0
  grep -qF "$HOSTS_MARKE" "$HOSTS_DATEI" 2>/dev/null || return 0
  tmp=$(mktemp)
  _hosts_ohne_eintrag "$HOSTS_DATEI" "$domain" > "$tmp"
  if ! cmp -s "$tmp" "$HOSTS_DATEI"; then
    # cat statt mv: Rechte, Besitzer und ein Bind-Mount (Container) bleiben.
    if _sudo sh -c 'cat "$1" > "$2"' _ "$tmp" "$HOSTS_DATEI"; then
      echo "✓ $HOSTS_DATEI: Eintrag für $domain entfernt"
    else
      echo "  ! $HOSTS_DATEI ließ sich nicht ändern — Zeile '127.0.0.1 $domain' von Hand löschen."
    fi
  fi
  rm -f "$tmp"
}

# _verzeichnis_loeschen DIR BACKUP_DIR BACKUPS_LOESCHEN
_verzeichnis_loeschen() {
  local dir="${1%/}" bdir="$2" backups="$3" behalten="" e
  _verzeichnis_gueltig "$dir" || { _fehler "Verzeichnis '$dir' wird nicht gelöscht."; return 1; }
  [[ "$backups" == 1 ]] || behalten=$(_behalten_unter "$dir" "$bdir")
  if [[ -z "$behalten" ]]; then
    _sudo rm -rf -- "$dir"
    echo "✓ $dir gelöscht"
    return 0
  fi
  for e in "$dir"/* "$dir"/.[!.]* "$dir"/..?*; do
    [[ -e "$e" || -L "$e" ]] || continue
    [[ "${e##*/}" == "$behalten" ]] && continue
    _sudo rm -rf -- "$e"
  done
  echo "✓ $dir geleert — nur ${behalten}/ mit den Backups bleibt"
}

# ── Ablauf ───────────────────────────────────────────────────────────────────

main() {
  _optionen_lesen "$@" || exit 2

  echo ""
  echo "ConvoyPlan — Deinstallation"
  echo ""

  if [[ -z "$OPT_YES" ]] && ! { : </dev/tty; } 2>/dev/null; then
    _fehler "Kein Terminal für Rückfragen. Ohne Rückfragen: --yes (und --dir, --delete-data nach Bedarf)."
    exit 2
  fi

  if command -v docker &>/dev/null && docker info &>/dev/null; then
    DOCKER_DA=1
  else
    echo "  ! Docker nicht erreichbar — Container, Volumes und Images bleiben unberührt."
  fi

  if [[ "$EUID" -ne 0 ]]; then
    if ! command -v sudo &>/dev/null; then
      _fehler "sudo nicht gefunden. Als root starten."; exit 1
    fi
    if ! sudo -n true 2>/dev/null; then
      if [[ -n "$OPT_YES" ]]; then
        _fehler "sudo verlangt ein Passwort. Ohne Rückfragen als root oder mit NOPASSWD starten."; exit 1
      fi
      echo "Für systemd-Units, hosts-Datei und von Docker als root angelegte Dateien wird sudo gebraucht:"
      sudo true || { _fehler "sudo nicht verfügbar."; exit 1; }
    fi
  fi

  local dir="$OPT_DIR"
  if [[ -z "$dir" ]]; then
    if [[ -n "$OPT_YES" ]]; then
      dir="$HOME/convoyplan"
    else
      read -rp "Installationsverzeichnis [$HOME/convoyplan]: " dir </dev/tty || true
      dir="${dir:-$HOME/convoyplan}"
    fi
  fi
  dir="${dir%/}"
  if ! _verzeichnis_gueltig "$dir"; then
    _fehler "'$dir' ist kein Installationsverzeichnis, das dieses Skript anfasst (absoluter, eigener Pfad nötig)."
    exit 1
  fi

  local installiert="" projekt domain
  _ist_installation "$dir" && installiert=1
  projekt=$(_env_wert "$dir/.env" COMPOSE_PROJECT_NAME); projekt="${projekt:-convoyplan}"
  _projekt_gueltig "$projekt" || { _fehler "COMPOSE_PROJECT_NAME '$projekt' ist ungültig."; exit 1; }
  domain=$(_env_wert "$dir/.env" DOMAIN)

  # Bestandsaufnahme
  local bdir="" u units_da="" container vols
  bdir=$(_backup_dir_ermitteln "$dir")
  for u in $UNITS; do
    [[ -f "$SYSTEMD_DIR/$u.service" ]] && _unit_gehoert_zu "$SYSTEMD_DIR/$u.service" "$dir" \
      && units_da="${units_da:+$units_da, }$u"
  done
  container=$(_container_ids "$projekt" | grep -c . || true)
  vols=$(_volumes "$projekt" | grep -c . || true)

  if [[ -z "$installiert" && -z "$units_da" && "$container" == 0 && "$vols" == 0 ]]; then
    _fehler "In '$dir' liegt keine ConvoyPlan-Installation, und Docker kennt kein Projekt '$projekt'."
    echo "        Anderes Verzeichnis mit --dir angeben." >&2
    exit 1
  fi

  # Gehört das Projekt einer anderen Installation, ist --dir falsch — sonst
  # löschte --delete-data deren Daten, während das Verzeichnis hier verschont bliebe.
  local andere
  andere=$(_projekt_verzeichnis "$projekt")
  andere="${andere%/}"
  if [[ -n "$andere" && "$andere" != "$dir" ]] && _ist_installation "$andere"; then
    _fehler "Das Docker-Projekt '$projekt' gehört zur Installation in '$andere', nicht zu '$dir'."
    echo "        Mit --dir \"$andere\" aufrufen." >&2
    exit 1
  fi

  echo "Gefunden:"
  if [[ -n "$installiert" ]]; then
    echo "  Verzeichnis:  $dir (Installation)"
  else
    echo "  Verzeichnis:  $dir (keine Installation — wird nicht gelöscht)"
  fi
  [[ -n "$domain" ]] && echo "  Domain:       $domain"
  echo "  Projekt:      $projekt — $container Container, $vols Volumes"
  [[ -n "$units_da" ]] && echo "  systemd:      $units_da"
  [[ -n "$bdir" ]] && echo "  Backups:      $bdir"
  echo ""

  # Daten löschen?
  local daten="$OPT_DATEN" backups="$OPT_BACKUPS"
  if [[ -z "$daten" ]]; then
    daten=0
    if [[ -z "$OPT_YES" ]] && _frage_jn "Auch alle Daten löschen (Datenbank, Uploads, Zertifikate, Routing-Graph, .env)? [j/N]" n; then
      local bestaetigung="" soll="${domain:-loeschen}"
      echo "  Das lässt sich nicht rückgängig machen. Vorher sichern: \"$dir/scripts/backup.sh\""
      read -rp "  Zur Bestätigung '$soll' eintippen: " bestaetigung </dev/tty || true
      if [[ "$bestaetigung" == "$soll" ]]; then
        daten=1
      else
        echo "  Keine Übereinstimmung — Daten bleiben."
      fi
    fi
  fi
  if [[ "$daten" == 1 && -z "$backups" ]]; then
    backups=0
    if [[ -z "$OPT_YES" && -n "$bdir" && -d "$bdir" ]] \
       && _frage_jn "Auch die Backups in $bdir löschen? [j/N]" n; then
      backups=1
    fi
  fi
  [[ "$daten" == 1 ]] || backups=0

  if [[ -z "$OPT_YES" ]]; then
    echo ""
    echo "Entfernt werden: Container, Netz, systemd-Units, hosts-Eintrag$( [[ "$OPT_IMAGES_BEHALTEN" == 1 ]] || echo ", Images" )"
    if [[ "$daten" == 1 ]]; then
      echo "                 UND alle Daten samt $dir$( [[ "$backups" == 1 ]] && echo " und Backups" )"
      [[ -f "$dir/.env" ]] && echo "  Wer die Backups später einspielen will, kopiert vorher die .env (JWT_SECRET) weg."
    else
      echo "Bleiben:         Daten (Volumes) und $dir mit der .env"
    fi
    _frage_jn "Fortfahren? [j/N]" n || { echo "Abgebrochen."; exit 1; }
  fi
  echo ""

  # Zuerst die Timer: der Watchdog startete einen angehaltenen Stack sonst neu.
  _units_entfernen "$dir"
  _stack_entfernen "$dir" "$projekt" "$daten"
  [[ "$OPT_IMAGES_BEHALTEN" == 1 ]] || _images_entfernen
  _hosts_aufraeumen "$domain"

  if [[ "$daten" == 1 ]]; then
    if [[ -n "$installiert" && -d "$dir" ]]; then
      _verzeichnis_loeschen "$dir" "$bdir" "$backups" || exit 1
    fi
    if [[ "$backups" == 1 && -n "$bdir" && -d "$bdir" && "${bdir%/}" != "$dir/"* ]]; then
      if _verzeichnis_gueltig "$bdir"; then
        _sudo rm -rf -- "$bdir"; echo "✓ Backups in $bdir gelöscht"
      else
        echo "  ! $bdir wird nicht gelöscht (geschützter Pfad) — von Hand entfernen."
      fi
    fi
  fi

  echo ""
  echo "ConvoyPlan ist deinstalliert."
  if [[ "$daten" != 1 ]]; then
    echo "  Daten und Konfiguration liegen noch in den Volumes '${projekt}_*' und in $dir."
    echo "  Wieder starten: install.sh --dir \"$dir\" (erkennt die Installation)."
    echo "  Endgültig löschen: dieses Skript mit --delete-data."
  elif [[ "$backups" != 1 && -n "$bdir" && -d "$bdir" ]]; then
    echo "  Die Backups liegen weiter in $bdir. Die .env ist gelöscht: ohne ihr"
    echo "  JWT_SECRET geht nach einer Wiederherstellung keine Zwei-Faktor-Anmeldung mehr."
  fi
  echo ""
}

[[ -n "${CONVOYPLAN_UNINSTALL_LIB:-}" ]] || main "$@"
