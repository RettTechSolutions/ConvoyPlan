#!/usr/bin/env bash
# Den Updater vom Host aus ersetzen — und NUR ihn. Einmalig vor dem Update von
# 2026.12.10 (oder älter) auf 2026.12.11 oder neuer.
#
# Warum: Der Restart-Helper bis 2026.12.10 rief `docker compose up -d
# --force-recreate updater` ohne `--no-deps` und ohne die .env des Hosts. Nach
# einem Update mit neuem Updater-Image erzeugte Compose deshalb auch das Backend
# neu — ohne MFA_ENCRYPTION_KEY und INSTANCE_MODE. Das Backend konnte seinen
# Instanzschlüssel nicht lesen, erzeugte einen neuen, und eine gebundene Lizenz
# v3 galt nicht mehr (2026-12-10, #878). Der Fehler steckt im ALTEN Updater, also
# genau in dem, der das Update fährt; erst ab 2026.12.11 ist der Helper richtig.
# Dieses Skript tauscht den Updater deshalb vorher vom Host aus:
#
#   1. Ziel-Image ziehen und seine Signatur prüfen — mit cosign im noch laufenden,
#      alten Updater, gegen den Digest (das neue Image prüft sich nicht selbst).
#   2. Warten, bis der alte Updater nichts tut, und ihn anhalten (Pause).
#   3. Mit Projektname, Stack-Datei und .env der Installation:
#      docker compose up -d --no-deps --force-recreate --pull never updater
#   4. Prüfen: kein anderer Container (Backend, Datenbank …) neu erstellt, der neue
#      Updater läuft mit dem geprüften Image.
#   5. Erst danach das reguläre Update (mit --update sofort, sonst im Portal).
#
# Aufruf (als root oder mit sudo):
#   curl -fsSL https://raw.githubusercontent.com/RettTechSolutions/ConvoyPlan/main/scripts/updater-ersetzen.sh \
#     | sudo bash -s -- --dir /opt/convoyplan
#   … | sudo bash -s -- --dir /opt/convoyplan --yes --update
#
# Mit CONVOYPLAN_UPDATER_ERSETZEN_LIB=1 als Bibliothek ladbar —
# scripts/tests/test_updater_ersetzen.sh prüft so die Bausteine und fährt ganze
# Läufe gegen eine docker-Attrappe.
set -euo pipefail

_hilfe() {
  cat <<'EOF'
Ersetzt nur den Updater-Container einer ConvoyPlan-Installation (vor dem Update von
2026.12.10 oder älter). Backend und Datenbank werden nicht angefasst.

Optionen:
  --dir PFAD       Installationsverzeichnis mit docker-compose.yml und .env
                   (CONVOYPLAN_DIR, Vorgabe /opt/convoyplan)
  --yes            ohne Rückfrage
  --update         danach gleich das reguläre Update anstoßen
  --wait SEK       höchstens so lange warten, bis der alte Updater frei ist (Vorgabe 900)
  -h, --help       diese Hilfe
EOF
}

OPT_DIR="${CONVOYPLAN_DIR:-/opt/convoyplan}"
OPT_YES=""
OPT_UPDATE=""
OPT_WARTEN="${CONVOYPLAN_UPDATER_WARTEN:-900}"

_fehler() { echo "FEHLER: $*" >&2; }
_info() { echo "==> $*"; }

_optionen_lesen() {
  while (( $# )); do
    case "$1" in
      --dir)
        if (( $# < 2 )); then _fehler "--dir braucht einen Wert."; return 2; fi
        OPT_DIR="$2"; shift ;;
      --yes|-y) OPT_YES=1 ;;
      --update) OPT_UPDATE=1 ;;
      --wait)
        if (( $# < 2 )) || ! [[ "$2" =~ ^[0-9]+$ ]]; then _fehler "--wait braucht Sekunden."; return 2; fi
        OPT_WARTEN="$2"; shift ;;
      -h|--help) _hilfe; exit 0 ;;
      *) _fehler "Unbekannte Option: $1"; return 2 ;;
    esac
    shift
  done
  OPT_DIR="${OPT_DIR%/}"
}

_projekt_gueltig() { [[ "$1" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; }

# Letzter Wert einer Zeile KEY=… aus der .env, ohne Anführungszeichen.
_env_wert() {
  [[ -f "$1" ]] || return 0
  sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

_falsch() { case "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')" in 0|false|no|off|nein) return 0 ;; esac; return 1; }

# Ein Image-Ref ohne Leerzeichen und Steuerzeichen, mit Tag oder Digest.
_image_gueltig() { [[ "$1" =~ ^[a-z0-9][a-z0-9._-]*(:[0-9]+)?(/[a-z0-9][a-z0-9._-]*)*(:[A-Za-z0-9._-]+)?(@sha256:[0-9a-f]{64})?$ ]]; }

# Repository eines Refs (ohne Tag/Digest). Ein Doppelpunkt im Registry-Teil
# (Port) bleibt stehen: abgeschnitten wird nur hinter dem letzten Schrägstrich.
_repo() {
  local ref="${1%@*}" kopf rest
  if [[ "$ref" == */* ]]; then kopf="${ref%/*}"; rest="${ref##*/}"; echo "${kopf}/${rest%%:*}"
  else echo "${ref%%:*}"; fi
}

# Aus `docker image inspect --format '{{json .RepoDigests}}'` den Digest zum Repository.
_digest_fuer() {   # _digest_fuer REPO JSON
  printf '%s' "$2" | tr -d '[]" ' | tr ',' '\n' | sed -n "s|^$1@\(sha256:[0-9a-f]\{64\}\)\$|\1|p" | head -n1
}

# Arbeitet der alte Updater gerade? Argumentzeilen seiner Prozesse auf stdin.
# Ein laufendes compose (pull/up), ein Regionswechsel oder ein Backup.
_beschaeftigt() {
  grep -Eq '(docker[ -]compose|compose (pull|up|rm|stop|start)|switch-region|merge-extracts|backup\.sh|offsite\.sh|offsite-einrichten)'
}

# "<dienst> <id>"-Zeilen aller Container des Projekts außer dem Updater, sortiert.
_bestand() {
  docker ps -a --filter "label=com.docker.compose.project=$1" \
    --format '{{.Label "com.docker.compose.service"}} {{.ID}}' 2>/dev/null \
    | grep -v '^updater ' | sort || true
}

_updater_id() {
  docker ps -aq --filter "label=com.docker.compose.project=$1" \
    --filter "label=com.docker.compose.service=updater" 2>/dev/null | head -n1 || true
}

_container_env() {   # _container_env ID NAME
  docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$1" 2>/dev/null \
    | sed -n "s/^$2=//p" | head -n1 || true
}

# Compose nur mit der .env interpolieren lassen: Variablen aus der Shell (sudo -E,
# ein altes `export`) schlügen sie sonst — genau die Sorte Fehler, um die es geht.
_compose() {   # _compose DIR PROJEKT STACK_FILE … (Argumente für compose)
  local dir="$1" projekt="$2" stack="$3"; shift 3
  local keep=(PATH="$PATH" HOME="${HOME:-/root}")
  [[ -n "${DOCKER_HOST:-}" ]] && keep+=(DOCKER_HOST="$DOCKER_HOST")
  [[ -n "${DOCKER_CONFIG:-}" ]] && keep+=(DOCKER_CONFIG="$DOCKER_CONFIG")
  [[ -n "${DOCKER_CONTEXT:-}" ]] && keep+=(DOCKER_CONTEXT="$DOCKER_CONTEXT")
  ( cd "$dir" && env -i "${keep[@]}" STACK_FILE_PATH="$stack" \
      docker compose -p "$projekt" -f "$dir/docker-compose.yml" --env-file "$dir/.env" "$@" )
}

main() {
  _optionen_lesen "$@" || exit 2

  if [[ "$EUID" -ne 0 ]] && ! docker info >/dev/null 2>&1; then
    _fehler "Kein Zugriff auf Docker. Als root oder mit sudo ausführen."; exit 1
  fi
  if ! docker compose version >/dev/null 2>&1; then
    _fehler "docker compose (v2) fehlt."; exit 1
  fi

  local dir="$OPT_DIR" envdatei
  envdatei="$dir/.env"
  if [[ ! -f "$dir/docker-compose.yml" || ! -f "$envdatei" ]]; then
    _fehler "In $dir fehlen docker-compose.yml oder .env. Installationsverzeichnis mit --dir angeben."; exit 1
  fi

  local projekt
  projekt="$(_env_wert "$envdatei" COMPOSE_PROJECT_NAME)"; projekt="${projekt:-convoyplan}"
  _projekt_gueltig "$projekt" || { _fehler "COMPOSE_PROJECT_NAME '$projekt' ist ungültig."; exit 1; }

  local alt
  alt="$(_updater_id "$projekt")"
  if [[ -z "$alt" ]]; then
    _fehler "Kein Updater-Container im Projekt '$projekt'. (Quellbau-Variante oder falsches --dir?)"; exit 1
  fi
  # Gehört der Updater zu dieser Installation? STACK_FILE_PATH in seiner Umgebung
  # ist der Host-Pfad der Stack-Datei (das Compose-Label working_dir zeigt nach
  # einem Update auf /stack).
  local stack
  stack="$(_container_env "$alt" STACK_FILE_PATH)"
  if [[ -n "$stack" && "$stack" != "$dir/docker-compose.yml" ]]; then
    _fehler "Der Updater des Projekts '$projekt' gehört zu $stack, nicht zu $dir."
    echo "        Mit --dir \"$(dirname "$stack")\" aufrufen." >&2
    exit 1
  fi
  stack="$dir/docker-compose.yml"

  local image
  image="$(_env_wert "$envdatei" UPDATER_IMAGE)"
  image="${image:-ghcr.io/retttechsolutions/convoyplan/updater:latest}"
  _image_gueltig "$image" || { _fehler "UPDATER_IMAGE '$image' ist kein gültiger Image-Ref."; exit 1; }

  _info "Installation: $dir (Projekt $projekt)"
  _info "Ziel-Image:   $image"
  if [[ -z "$OPT_YES" ]]; then
    if [[ ! -r /dev/tty ]]; then _fehler "Kein Terminal für die Rückfrage. Ohne Rückfrage: --yes"; exit 2; fi
    local antwort
    read -r -p "Nur den Updater ersetzen? [j/N] " antwort </dev/tty
    [[ "$antwort" =~ ^[jJyY] ]] || { echo "Abgebrochen."; exit 0; }
  fi

  # ── 1. Ziehen und prüfen ──────────────────────────────────────────────
  _info "Ziehe $image …"
  docker pull "$image" >/dev/null
  local neu_id repo digest
  neu_id="$(docker image inspect --format '{{.Id}}' "$image")"
  repo="$(_repo "$image")"
  digest="$(_digest_fuer "$repo" "$(docker image inspect --format '{{json .RepoDigests}}' "$image")")"

  local alt_image_id
  alt_image_id="$(docker inspect --format '{{.Image}}' "$alt")"
  if [[ "$alt_image_id" == "$neu_id" ]]; then
    _info "Der laufende Updater nutzt dieses Image schon — nichts zu ersetzen."
    _anstossen "$alt"
    exit 0
  fi

  if _falsch "$(_env_wert "$envdatei" UPDATE_VERIFY_SIGNATURES)"; then
    _info "Signaturprüfung abgeschaltet (UPDATE_VERIFY_SIGNATURES in .env) — Image ungeprüft."
  else
    if [[ -z "$digest" ]]; then
      _fehler "Kein Digest für $repo — Signatur nicht prüfbar. Nichts geändert."; exit 1
    fi
    local identitaet aussteller
    identitaet="$(_env_wert "$envdatei" UPDATE_SIGNATURE_IDENTITY)"
    identitaet="${identitaet:-^https://github.com/RettTechSolutions/ConvoyPlan/}"
    aussteller="$(_env_wert "$envdatei" UPDATE_SIGNATURE_ISSUER)"
    aussteller="${aussteller:-https://token.actions.githubusercontent.com}"
    _info "Prüfe Signatur von $repo@$digest mit dem laufenden Updater …"
    if ! docker exec "$alt" cosign verify \
        --certificate-identity-regexp "$identitaet" \
        --certificate-oidc-issuer "$aussteller" \
        "$repo@$digest" >/dev/null 2>&1; then
      _fehler "Signatur von $repo@$digest nicht gültig (oder cosign fehlt im alten Updater). Nichts geändert."
      exit 1
    fi
    _info "Signatur ok."
  fi

  # ── 2. Pause: warten, bis der alte Updater frei ist, dann anhalten ─────
  local gewartet=0
  while docker top "$alt" -o args 2>/dev/null | _beschaeftigt; do
    if (( gewartet >= OPT_WARTEN )); then
      _fehler "Der Updater arbeitet seit ${OPT_WARTEN} s (Update, Regionswechsel oder Backup). Später erneut versuchen."
      exit 1
    fi
    (( gewartet == 0 )) && _info "Der Updater arbeitet gerade — warte, bis er fertig ist …"
    sleep 10; gewartet=$(( gewartet + 10 ))
  done

  local vorher
  vorher="$(_bestand "$projekt")"
  _info "Halte den alten Updater an …"
  docker stop -t 30 "$alt" >/dev/null

  # Zwischen Prüfen und Anhalten kann ein Durchlauf begonnen haben: Dann wäre
  # der Bestand jetzt ein anderer. Lieber abbrechen und den alten wieder starten.
  if [[ "$(_bestand "$projekt")" != "$vorher" ]]; then
    _fehler "Während des Anhaltens hat sich der Stack verändert — der alte Updater läuft wieder, bitte erneut versuchen."
    docker start "$alt" >/dev/null 2>&1 || true
    exit 1
  fi

  # ── 3. Nur den Updater neu erzeugen ───────────────────────────────────
  _info "Erzeuge nur den Updater neu (--no-deps) …"
  if ! _compose "$dir" "$projekt" "$stack" up -d --no-build --no-deps --force-recreate --pull never updater; then
    _fehler "docker compose ist gescheitert."
    docker start "$alt" >/dev/null 2>&1 && _info "Der alte Updater läuft wieder."
    exit 1
  fi

  # ── 4. Prüfen ─────────────────────────────────────────────────────────
  local nachher neu laeuft="" i
  nachher="$(_bestand "$projekt")"
  if [[ "$nachher" != "$vorher" ]]; then
    _fehler "Außer dem Updater wurden Container neu erstellt oder entfernt!"
    diff <(printf '%s\n' "$vorher") <(printf '%s\n' "$nachher") >&2 || true
    echo "        Backend mit der richtigen .env starten: cd $dir && docker compose --env-file .env up -d backend" >&2
    exit 1
  fi
  neu="$(_updater_id "$projekt")"
  for i in $(seq 1 15); do
    if [[ -n "$neu" && "$(docker inspect --format '{{.State.Running}}' "$neu" 2>/dev/null)" == "true" ]]; then
      laeuft=1; break
    fi
    sleep 2; neu="$(_updater_id "$projekt")"
  done
  if [[ -z "$laeuft" ]]; then
    _fehler "Der neue Updater läuft nicht. Log: docker logs $neu"; exit 1
  fi
  if [[ "$(docker inspect --format '{{.Image}}' "$neu")" != "$neu_id" ]]; then
    _fehler "Der neue Updater läuft nicht mit dem geprüften Image."; exit 1
  fi
  _info "Neuer Updater läuft (${neu:0:12}); Backend und Datenbank unverändert."

  # ── 5. Reguläres Update ───────────────────────────────────────────────
  _anstossen "$neu"
}

_anstossen() {
  if [[ -n "$OPT_UPDATE" ]]; then
    docker exec "$1" touch /update_status/trigger
    _info "Reguläres Update angestoßen (Fortschritt im Portal: System → Software-Update)."
  else
    echo "Jetzt das reguläre Update starten: Portal → System → Software-Update → „Jetzt updaten“."
    echo "(Im Modus „automatisch“ beginnt der neue Updater es bei seiner nächsten Prüfung von selbst.)"
  fi
}

[[ -n "${CONVOYPLAN_UPDATER_ERSETZEN_LIB:-}" ]] || main "$@"
