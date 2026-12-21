#!/usr/bin/env bash
# Prueft scripts/uninstall.sh ohne Docker, ohne systemd und ohne Rueckfragen.
#
# Teil 1 laedt das Skript als Bibliothek (CONVOYPLAN_UNINSTALL_LIB=1) und prueft
# die Entscheidungen einzeln: Optionen, geschuetzte Verzeichnisse, hosts-Datei,
# Zugehoerigkeit der systemd-Units, Backups im Installationsverzeichnis.
#
# Teil 2 faehrt ganze Laeufe mit --yes gegen Attrappen fuer docker, systemctl und
# sudo: Was wird geloescht, was bleibt — vor allem bleiben die Daten, solange
# niemand ausdruecklich --delete-data sagt, und die Backups, solange niemand
# --delete-backups sagt.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
UNINSTALL="$(cd "$HERE/.." && pwd)/uninstall.sh"
FAILED=0

check() {
    if [ "$2" = "$3" ]; then
        echo "ok   — $1"
    else
        echo "FAIL — $1"
        echo "       erwartet: $(printf '%q' "$3")"
        echo "       bekam:    $(printf '%q' "$2")"
        FAILED=1
    fi
}
ja() { if "$@"; then echo ja; else echo nein; fi; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# ── Teil 1: Bausteine ───────────────────────────────────────────────────────
(
    set +e
    # shellcheck source=../uninstall.sh
    CONVOYPLAN_UNINSTALL_LIB=1 . "$UNINSTALL"
    set +e +u

    _optionen_lesen --yes --dir /srv/cp --delete-data --delete-backups --keep-images
    check "Optionen: --yes"            "$OPT_YES" 1
    check "Optionen: --dir"            "$OPT_DIR" /srv/cp
    check "Optionen: --delete-data"    "$OPT_DATEN" 1
    check "Optionen: --delete-backups" "$OPT_BACKUPS" 1
    check "Optionen: --keep-images"    "$OPT_IMAGES_BEHALTEN" 1
    OPT_DATEN=""; OPT_BACKUPS=""
    check "Optionen: --delete-backups ohne Daten ist ein Fehler" \
        "$(_optionen_lesen --keep-data --delete-backups 2>/dev/null; echo $?)" 2
    check "Optionen: unbekannte Option" "$(_optionen_lesen --frobnicate 2>/dev/null; echo $?)" 2
    OPT_DATEN=nein; _optionen_lesen
    check "Optionen: CONVOYPLAN_DELETE_DATA=nein zaehlt als 0" "$OPT_DATEN" 0

    # Verzeichnisse, die nie geloescht werden
    check "Verzeichnis: normal"        "$(ja _verzeichnis_gueltig /opt/convoyplan)" ja
    check "Verzeichnis: mit Schraegstrich" "$(ja _verzeichnis_gueltig /srv/cp/)" ja
    check "Verzeichnis: relativ"       "$(ja _verzeichnis_gueltig convoyplan)" nein
    check "Verzeichnis: Wurzel"        "$(ja _verzeichnis_gueltig /)" nein
    check "Verzeichnis: /etc/x"        "$(ja _verzeichnis_gueltig /etc/convoyplan)" nein
    check "Verzeichnis: /home"         "$(ja _verzeichnis_gueltig /home)" nein
    check "Verzeichnis: /opt selbst"   "$(ja _verzeichnis_gueltig /opt)" nein
    check "Verzeichnis: HOME selbst"   "$(HOME=/srv/nutzer; ja _verzeichnis_gueltig /srv/nutzer/)" nein
    check "Verzeichnis: mit .."        "$(ja _verzeichnis_gueltig /srv/cp/../../etc)" nein

    # Erkennen einer Installation
    mkdir -p "$TMP/inst" "$TMP/fremd"
    echo "POSTGRES_PASSWORD=x" > "$TMP/inst/.env"
    echo "irgendwas" > "$TMP/fremd/.env"
    check "Installation: .env mit POSTGRES_PASSWORD" "$(ja _ist_installation "$TMP/inst")" ja
    check "Installation: fremde .env zaehlt nicht"   "$(ja _ist_installation "$TMP/fremd")" nein
    check "Projekt: Standardname"      "$(ja _projekt_gueltig convoyplan)" ja
    check "Projekt: mit Regex-Zeichen" "$(ja _projekt_gueltig 'a.*')" nein

    # hosts-Datei: nur die Zeile des Installers fuer genau diese Domain
    H="$TMP/hosts"
    printf '127.0.0.1\tlocalhost\n127.0.0.1\tconvoy.intern\t# ConvoyPlan (Installer)\n' > "$H"
    printf '127.0.0.1\tandere.intern\t# ConvoyPlan (Installer)\n10.0.0.5 convoy.intern # von Hand\n' >> "$H"
    out="$(_hosts_ohne_eintrag "$H" Convoy.Intern)"
    check "hosts: Eintrag des Installers weg" "$(grep -c '^127.0.0.1.convoy.intern' <<<"$out")" 0
    check "hosts: andere Domain bleibt"       "$(grep -c 'andere.intern' <<<"$out")" 1
    check "hosts: Eintrag von Hand bleibt"    "$(grep -c '10.0.0.5 convoy.intern' <<<"$out")" 1
    check "hosts: localhost bleibt"           "$(sed -n 1p <<<"$out")" "$(printf '127.0.0.1\tlocalhost')"

    # systemd-Units
    U="$TMP/unit.service"
    printf '[Service]\nEnvironment="BACKUP_DIR=/mnt/nas/cp"\nExecStart="/srv/cp/scripts/backup.sh"\n' > "$U"
    check "Unit: gehoert zu /srv/cp"        "$(ja _unit_gehoert_zu "$U" /srv/cp)" ja
    check "Unit: nicht zu /srv/c (Praefix)" "$(ja _unit_gehoert_zu "$U" /srv/c)" nein
    check "Unit: Backup-Ziel gelesen"       "$(_backup_dir_aus_unit "$U")" /mnt/nas/cp

    # Jede Unit, die der Installer anlegt, muss der Abbau kennen — und umgekehrt.
    check "Units: dieselben wie in install.sh" \
        "$(tr ' ' '\n' <<<"$UNITS" | sort | xargs)" \
        "$(grep -oE 'tee /etc/systemd/system/[a-z-]+\.(service|timer)' "$HERE/../install.sh" \
            | sed -E 's|.*/||; s|\.[a-z]+$||' | sort -u | xargs)"

    # Backups im Installationsverzeichnis
    check "Backups: Standardort bleibt"     "$(_behalten_unter /srv/cp /srv/cp/backups)" backups
    check "Backups: tiefer liegend"         "$(_behalten_unter /srv/cp /srv/cp/daten/backups)" daten
    check "Backups: ausserhalb"             "$(_behalten_unter /srv/cp /mnt/nas/cp)" ""
    check "Backups: Namensvetter"           "$(_behalten_unter /srv/cp /srv/cp2/backups)" ""
    exit "$FAILED"
) || FAILED=1

# ── Teil 2: ganze Laeufe gegen Attrappen ────────────────────────────────────
BIN="$TMP/bin"; mkdir -p "$BIN"
PROTO="$TMP/protokoll"
export PROTO

# docker: kennt ein Projekt "convoyplan" mit Containern, Netz, Volumes und Images.
cat > "$BIN/docker" <<'EOF'
#!/usr/bin/env bash
echo "docker $*" >> "$PROTO"
case "$*" in
  info) exit 0 ;;
  "ps -aq --filter label=com.docker.compose.project=convoyplan") printf 'c1\nc2\n' ;;
  "ps -aq --filter name=^convoyplan-region-import-") echo c3 ;;
  "ps -aq --filter label=com.docker.compose.project=convoyplan --filter label=com.docker.compose.service=updater")
      [ -n "${UPDATER_STACK:-}" ] && echo u1 ;;
  "ps -aq --filter "*) ;;
  "inspect -f "*" u1") printf 'PATH=/usr/bin\nSTACK_FILE_PATH=%s\n' "$UPDATER_STACK" ;;
  "volume ls -q --filter label=com.docker.compose.project=convoyplan") printf 'convoyplan_postgres_data\nconvoyplan_gh_graph\n' ;;
  "volume ls -q --filter name=^convoyplan_") printf 'convoyplan_postgres_data\nconvoyplan_caddy_data\n' ;;
  "network ls -q --filter label=com.docker.compose.project=convoyplan") echo n1 ;;
  "images --format "*) printf 'ghcr.io/retttechsolutions/convoyplan/backend i1\nghcr.io/retttechsolutions/convoyplan/graphhopper i2\npostgis/postgis i3\n' ;;
esac
exit 0
EOF
printf '#!/bin/sh\necho "systemctl $*" >> "$PROTO"\n' > "$BIN/systemctl"
printf '#!/bin/sh\nwhile [ "${1#-}" != "$1" ]; do shift; done\nexec "$@"\n' > "$BIN/sudo"
chmod +x "$BIN"/*

# Legt eine Installation an wie install.sh: .env, Compose-Datei, Skripte,
# Backups im Standardort, alle Units, hosts-Eintrag.
anlegen() {
    local d="$1"
    rm -rf "$d" "$TMP/units" "$TMP/etc-hosts"
    mkdir -p "$d/caddy" "$d/scripts" "$d/backups/20261201-031500" "$TMP/units"
    printf 'POSTGRES_PASSWORD=abc\nDOMAIN=convoy.intern\nCOMPOSE_PROJECT_NAME=convoyplan\n' > "$d/.env"
    echo "image: ghcr.io/retttechsolutions/convoyplan/backend:latest" > "$d/docker-compose.yml"
    echo dump > "$d/backups/20261201-031500/database.sql.gz"
    printf '[Service]\nExecStart="%s/updater-watchdog.sh" "%s"\n' "$d" "$d" > "$TMP/units/convoyplan-updater-watchdog.service"
    printf '[Timer]\n' > "$TMP/units/convoyplan-updater-watchdog.timer"
    printf '[Service]\nEnvironment="BACKUP_DIR=%s/backups"\nExecStart="%s/scripts/backup.sh"\n' "$d" "$d" \
        > "$TMP/units/convoyplan-backup.service"
    printf '[Timer]\n' > "$TMP/units/convoyplan-backup.timer"
    echo '#!/bin/sh' > "$d/docker-image-prune.sh"
    printf '[Service]\nExecStart="%s/docker-image-prune.sh" 168h\n' "$d" > "$TMP/units/convoyplan-image-prune.service"
    printf '[Timer]\n' > "$TMP/units/convoyplan-image-prune.timer"
    printf '127.0.0.1\tlocalhost\n127.0.0.1\tconvoy.intern\t# ConvoyPlan (Installer)\n' > "$TMP/etc-hosts"
}

deinstallieren() {
    : > "$PROTO"
    PATH="$BIN:$PATH" HOME="$TMP/home" CONVOYPLAN_HOSTS_DATEI="$TMP/etc-hosts" \
        CONVOYPLAN_SYSTEMD_DIR="$TMP/units" bash "$UNINSTALL" "$@" </dev/null > "$TMP/ausgabe" 2>&1
}

ZIEL="$TMP/convoyplan"

# 1) Standard: Daten bleiben
anlegen "$ZIEL"
deinstallieren --yes --dir "$ZIEL"
rc=$?
check "Standard: Exit 0" "$rc" 0
[ "$rc" -eq 0 ] || sed 's/^/       | /' "$TMP/ausgabe"
check "Standard: Watchdog zuerst abgeschaltet, vor compose down" \
    "$(grep -nE 'disable --now convoyplan-updater-watchdog.timer|compose .* down' "$PROTO" | head -n1 | grep -c watchdog)" 1
check "Standard: compose down ohne --volumes" \
    "$(grep -c "docker compose --project-directory $ZIEL down --remove-orphans$" "$PROTO")" 1
check "Standard: Container und Hilfscontainer entfernt" "$(grep -c '^docker rm -f c1 c2 c3$' "$PROTO")" 1
check "Standard: Netz entfernt"    "$(grep -c '^docker network rm n1$' "$PROTO")" 1
check "Standard: keine Volumes geloescht" "$(grep -c '^docker volume rm' "$PROTO")" 0
check "Standard: nur ConvoyPlan-Images" "$(grep '^docker rmi' "$PROTO")" "docker rmi -f i1 i2"
check "Standard: Units weg"        "$(ls "$TMP/units" | wc -l | tr -d ' ')" 0
check "Standard: Image-Aufraeumer abgeschaltet" \
    "$(grep -c 'disable --now convoyplan-image-prune.timer' "$PROTO")" 1
check "Standard: hosts-Eintrag weg" "$(grep -c convoy.intern "$TMP/etc-hosts")" 0
check "Standard: localhost bleibt" "$(grep -c localhost "$TMP/etc-hosts")" 1
check "Standard: .env bleibt"      "$(ja test -f "$ZIEL/.env")" ja
check "Standard: Backups bleiben"  "$(ja test -f "$ZIEL/backups/20261201-031500/database.sql.gz")" ja
check "Standard: Bestandsaufnahme nennt die Installation" \
    "$(grep -c "Verzeichnis:  $ZIEL (Installation)$" "$TMP/ausgabe")" 1
check "Standard: nennt den Weg zurueck" "$(grep -c 'install.sh --dir' "$TMP/ausgabe")" 1

# 2) --delete-data: Volumes und Verzeichnis weg, Backups bleiben
anlegen "$ZIEL"
deinstallieren --yes --dir "$ZIEL" --delete-data
check "Daten loeschen: Exit 0" "$?" 0
check "Daten loeschen: compose down --volumes" \
    "$(grep -c "down --remove-orphans --volumes$" "$PROTO")" 1
check "Daten loeschen: alle Volumes des Projekts, einmal" \
    "$(grep '^docker volume rm' "$PROTO")" \
    "docker volume rm convoyplan_caddy_data convoyplan_gh_graph convoyplan_postgres_data"
check "Daten loeschen: .env weg"   "$(ja test -e "$ZIEL/.env")" nein
check "Daten loeschen: Compose-Datei weg" "$(ja test -e "$ZIEL/docker-compose.yml")" nein
check "Daten loeschen: docker-image-prune.sh weg" "$(ja test -e "$ZIEL/docker-image-prune.sh")" nein
check "Daten loeschen: Backups bleiben" "$(ja test -f "$ZIEL/backups/20261201-031500/database.sql.gz")" ja
check "Daten loeschen: nur backups/ bleibt" "$(ls -A "$ZIEL")" backups

# 3) --delete-backups dazu: alles weg
anlegen "$ZIEL"
deinstallieren --yes --dir "$ZIEL" --delete-data --delete-backups
check "Mit Backups: Exit 0" "$?" 0
check "Mit Backups: Verzeichnis weg" "$(ja test -e "$ZIEL")" nein

# 4) Backups ausserhalb werden nur mit --delete-backups angefasst
anlegen "$ZIEL"
mkdir -p "$TMP/nas/cp/20261201"
sed -i.bak "s|BACKUP_DIR=.*\"|BACKUP_DIR=$TMP/nas/cp\"|" "$TMP/units/convoyplan-backup.service"
deinstallieren --yes --dir "$ZIEL" --delete-data
check "Backups extern: bleiben ohne --delete-backups" "$(ja test -d "$TMP/nas/cp/20261201")" ja
check "Backups extern: Verzeichnis ganz weg" "$(ja test -e "$ZIEL")" nein

# 4b) SICHERUNG_ZIEL aus der .env geht der Unit vor
anlegen "$ZIEL"
mkdir -p "$ZIEL/backups/neu"; echo x > "$ZIEL/backups/neu/f"
sed -i.bak "s|BACKUP_DIR=.*\"|BACKUP_DIR=/alt\"|" "$TMP/units/convoyplan-backup.service"
echo "SICHERUNG_ZIEL=$ZIEL/backups/neu" >> "$ZIEL/.env"
deinstallieren --yes --dir "$ZIEL" --delete-data
check "SICHERUNG_ZIEL vor Unit: Backups bleiben" "$(ja test -f "$ZIEL/backups/neu/f")" ja

# 5) --keep-images
anlegen "$ZIEL"
deinstallieren --yes --dir "$ZIEL" --keep-images
check "--keep-images: kein rmi" "$(grep -c '^docker rmi' "$PROTO")" 0

# 6) Unit einer anderen Installation bleibt
anlegen "$ZIEL"
printf '[Service]\nExecStart="/srv/andere/updater-watchdog.sh"\n' > "$TMP/units/convoyplan-updater-watchdog.service"
printf '[Service]\nExecStart="/srv/andere/docker-image-prune.sh" 168h\n' > "$TMP/units/convoyplan-image-prune.service"
deinstallieren --yes --dir "$ZIEL"
check "Fremde Unit: Image-Aufraeumer bleibt" "$(ls "$TMP/units" | grep -c image-prune)" 2
check "Fremde Unit: bleibt" "$(ja test -f "$TMP/units/convoyplan-updater-watchdog.service")" ja
check "Fremde Unit: nicht abgeschaltet" "$(grep -c 'disable --now convoyplan-updater-watchdog' "$PROTO")" 0
check "Fremde Unit: eigene Backup-Unit trotzdem weg" "$(ja test -f "$TMP/units/convoyplan-backup.service")" nein

# 7) Geschuetzte Pfade: Abbruch, nichts angefasst
deinstallieren --yes --dir /etc/convoyplan
check "/etc/…: Exit 1"  "$?" 1
check "/etc/…: docker nicht gerufen ausser info" "$(grep -vc '^docker info$' "$PROTO")" 0
deinstallieren --yes --dir "$TMP/home/"
check "HOME selbst: Exit 1" "$?" 1

# 8) Falsches --dir: ein fremdes Verzeichnis wird nie geloescht
mkdir -p "$TMP/fremd2"; echo wichtig > "$TMP/fremd2/datei"
sed -i.bak 's/"name=^convoyplan_"/"name=^niemand_"/' "$BIN/docker"
deinstallieren --yes --dir "$TMP/fremd2" --delete-data
check "Fremdes Verzeichnis: Datei bleibt" "$(cat "$TMP/fremd2/datei")" wichtig

# 9) Das Projekt gehoert einer anderen Installation: Abbruch, deren Daten bleiben
sed -i.bak 's/"name=^niemand_"/"name=^convoyplan_"/' "$BIN/docker"
anlegen "$ZIEL"
deinstallieren --yes --dir "$TMP/fremd2" --delete-data
check "Ohne Updater: fremdes Verzeichnis bleibt trotzdem" "$(cat "$TMP/fremd2/datei")" wichtig
UPDATER_STACK="$ZIEL/docker-compose.yml" deinstallieren --yes --dir "$TMP/fremd2" --delete-data
check "Projekt anderswo: Exit 1" "$?" 1
check "Projekt anderswo: nennt das richtige Verzeichnis" "$(grep -c -- "--dir \"$ZIEL\"" "$TMP/ausgabe")" 1
check "Projekt anderswo: keine Volumes geloescht" "$(grep -c '^docker volume rm' "$PROTO")" 0
check "Projekt anderswo: keine Container entfernt" "$(grep -c '^docker rm' "$PROTO")" 0
check "Projekt anderswo: Units bleiben" "$(ls "$TMP/units" | wc -l | tr -d ' ')" 6
UPDATER_STACK="$ZIEL/docker-compose.yml" deinstallieren --yes --dir "$ZIEL"
check "Projekt hier (Updater bestaetigt): Exit 0" "$?" 0

# 10) Ohne Terminal und ohne --yes: verstaendlicher Abbruch
if command -v setsid >/dev/null; then
    PATH="$BIN:$PATH" HOME="$TMP/home" setsid bash "$UNINSTALL" --dir "$ZIEL" </dev/null > "$TMP/ausgabe" 2>&1
    check "Ohne Terminal: Exit 2" "$?" 2
    check "Ohne Terminal: Hinweis auf --yes" "$(grep -c -- '--yes' "$TMP/ausgabe")" 1
fi

if [ "$FAILED" -ne 0 ]; then
    echo "test_uninstall.sh: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_uninstall.sh: alle Pruefungen gruen"
