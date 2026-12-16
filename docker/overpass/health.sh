#!/usr/bin/env bash
# Healthcheck der eigenen Overpass-Instanz.
#
# Aus (OVERPASS_LOCAL=false): gesund — der Container ruht mit Absicht.
# Noch keine fertige Datenbank (erster Import, PBF fehlt): gesund — ein
# Import dauert Stunden, und „unhealthy“ ließe den Updater ein Deploy
# zurückrollen, das gar nichts kaputt gemacht hat (wie die lange Frist bei
# GraphHopper). Mit fertiger Datenbank: die Abfrage des Base-Images.
[ "${OVERPASS_LOCAL:-false}" = "true" ] || exit 0
[ -f /db/aktiv/.fertig ] || exit 0
exec /app/docker-healthcheck.sh
