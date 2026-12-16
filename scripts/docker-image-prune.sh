#!/usr/bin/env bash
# Räumt ungenutzte Docker-Images auf dem ConvoyPlan-Host auf.
#
# Hintergrund: der Updater pullt alle ~5 min :latest. Jeder neue Build lässt das
# alte Image liegen — ohne Aufräumen wachsen die Layer bis die Platte voll ist
# (16.12.2026: 773 Images / 271 GB, davon 252 GB tot).
#
# Images, die von laufenden Containern benutzt werden, fasst prune nie an.
# Das until-Fenster hält zusätzlich die letzten 7 Tage vor, damit ein Rollback
# auf eine kürzlich deployte Version ohne frischen Registry-Pull möglich bleibt.
#
# Installiert als systemd-Timer (convoyplan-image-prune.timer), läuft täglich.
# Safe to re-run; no-op wenn nichts aufzuräumen ist.
set -euo pipefail

KEEP_WINDOW="${1:-168h}"

before=$(docker system df --format '{{.Type}}\t{{.Size}}' | awk -F'\t' '$1=="Images"{print $2}')

reclaimed=$(docker image prune -a -f --filter "until=${KEEP_WINDOW}" | tail -1)

after=$(docker system df --format '{{.Type}}\t{{.Size}}' | awk -F'\t' '$1=="Images"{print $2}')
count=$(docker images -q | wc -l)

echo "Image-Prune (until=${KEEP_WINDOW}): ${before} -> ${after}, ${count} Images verbleiben"
echo "${reclaimed}"
