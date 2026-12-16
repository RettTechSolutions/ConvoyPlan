#!/usr/bin/env bash
# Die eigene Overpass-Instanz liest .region mit DERSELBEN Datei wie GraphHopper.
# Sie liegt als Kopie in docker/overpass, weil jeder Build-Kontext nur sein
# eigenes Verzeichnis sieht (build-or-reuse hasht genau dieses). Eine Kopie,
# die abweicht, läse eine andere Region als GraphHopper — dann antwortete
# Overpass für eine Karte, auf der gar nicht geroutet wird.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
if cmp -s "$HERE/../region-source.sh" "$HERE/../../../graphhopper/region-source.sh"; then
    echo "ok   — docker/overpass/region-source.sh gleicht graphhopper/region-source.sh"
else
    echo "FAIL — docker/overpass/region-source.sh weicht von graphhopper/region-source.sh ab:"
    echo "       cp graphhopper/region-source.sh docker/overpass/region-source.sh"
    exit 1
fi
