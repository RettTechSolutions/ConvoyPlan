#!/usr/bin/env bash
# Zaehlt die eigenen Images an jeder Stelle, an der sie einzeln eingetragen sind.
#
# Warum es diesen Test gibt: Ein Image steht nicht an einer Stelle, sondern an
# gut einem Dutzend — Compose, Updater (Kanal-Tag, Signaturpruefung, .env),
# beide Installer, CI (Scan, Caches), beide Release-Workflows, Dependabot.
# Fehlt es an einer davon, faellt das selten sofort auf: ein Image ohne
# Signaturpruefung wird still installiert, eines ohne Kanal-Tag zieht auf
# einer Nightly-Instanz das Stable-Image, eines ohne Scan wird nie gescannt.
# Bis hierher hielt das die Disziplin zusammen; mit dem siebten Image
# (eigene Overpass-Instanz, docs/superpowers/plans/2026-10-09-eigene-overpass-
# instanz.md, Abschnitt 9) reicht das nicht mehr.
#
# Die Liste unten ist die Soll-Liste. Wer ein Image hinzufuegt, traegt es hier
# ein, und der Test nennt jede Stelle, an der es noch fehlt. Gelesen wird aus
# den Originaldateien, nichts wird nachgebaut. Jede Stelle wird auf **genau**
# diese Menge geprueft: fehlend, ueberzaehlig und doppelt sind alle ein Fehler.
set -uo pipefail

# name:VARIABLE:Kontext. osmium heisst in der Umgebung REGION_MERGE_IMAGE, weil
# es kein Stack-Dienst ist, sondern nur fuer den Regionswechsel gestartet wird.
IMAGES="
backend:BACKEND_IMAGE:backend
frontend:FRONTEND_IMAGE:frontend
graphhopper:GRAPHHOPPER_IMAGE:graphhopper
updater:UPDATER_IMAGE:docker/updater
osmium:REGION_MERGE_IMAGE:docker/osmium
medien:MEDIEN_IMAGE:docker/medien
overpass:OVERPASS_IMAGE:docker/overpass
"
PREFIX="ghcr.io/retttechsolutions/convoyplan"

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
FAILED=0

ok()  { echo "ok   — $1"; }
bad() { echo "FAIL — $1"; FAILED=1; }

# soll <format>  → eine Zeile je Image; %n Name, %v Variable, %k Kontext
soll() {
    local zeile name var kontext
    for zeile in $IMAGES; do
        IFS=: read -r name var kontext <<< "$zeile"
        local out="$1"
        out="${out//%n/$name}"
        out="${out//%v/$var}"
        out="${out//%k/$kontext}"
        echo "$out"
    done | sort
}

# pruefe <stelle> <soll> <ist>  — beide als Zeilenlisten; ist wird nur
# sortiert, nicht entdoppelt, damit ein doppelter Eintrag auffaellt.
pruefe() {
    local stelle="$1" erwartet="$2" gefunden
    gefunden="$(printf '%s\n' "$3" | sed '/^$/d' | sort)"
    if [ "$erwartet" = "$gefunden" ]; then
        ok "$stelle"
    else
        bad "$stelle"
        diff <(printf '%s\n' "$erwartet") <(printf '%s\n' "$gefunden" | sed '/^$/d') \
            | sed -n 's/^< /       fehlt:        /p; s/^> /       ueberzaehlig: /p'
    fi
}

# block <datei> <anfangszeile> <ende-regex>  → Zeilen nach der Anfangszeile bis
# vor das Ende. Die Anfangszeile wird wörtlich verglichen, nicht als Regex:
# Escape-Folgen in `awk -v` legt jede awk-Fassung anders aus (auf dem Runner
# traf `\(\) \{` nichts, lokal schon), und ein Regex, der nichts trifft, sieht
# hier aus wie „alle Images fehlen".
block() {
    awk -v a="$2" -v e="$3" '
        drin && $0 ~ e { exit }
        drin           { print }
        $0 == a        { drin = 1 }
    ' "$1"
}

COMPOSE="$ROOT/docker-compose.yml"
UPDATE="$ROOT/docker/updater/update-images.sh"
KANAL="$ROOT/docker/updater/env-kanal.sh"
CI="$ROOT/.github/workflows/ci.yml"
RELEASE="$ROOT/.github/workflows/release.yml"
NIGHTLY="$ROOT/.github/workflows/nightly-images.yml"
DEPENDABOT="$ROOT/.github/dependabot.yml"
INSTALL_SH="$ROOT/scripts/install.sh"
INSTALL_PS1="$ROOT/scripts/install.ps1"
ENV_EXAMPLE="$ROOT/.env.example"

# ── Updater: Compose, Kanal-Tag, Signaturen, .env ────────────────────────────

pruefe "docker-compose.yml: Umgebung des Updaters" \
    "$(soll "%v ${PREFIX}/%n:latest")" \
    "$(block "$COMPOSE" '  updater:' '^  [a-z]|^[a-z]' \
        | sed -nE "s#^ +([A-Z_]+_IMAGE): \\$\\{[A-Z_]+_IMAGE:-(${PREFIX}/[a-z]+:latest)\\}\$#\\1 \\2#p")"

pruefe "update-images.sh: Kanal-Tag (_apply_channel_images)" \
    "$(soll "%v ${PREFIX}/%n:latest")" \
    "$(block "$UPDATE" '_apply_channel_images() {' '^[}]' \
        | sed -nE "s#^ +export ([A-Z_]+_IMAGE)=\"\\$\\(_retag \"\\$\\{[A-Z_]+_IMAGE:-(${PREFIX}/[a-z]+:latest)\\}\".*#\\1 \\2#p")"

# Die Schleife ueber die Images, deren Signatur vor dem Pull geprueft wird.
pruefe "update-images.sh: Signaturpruefung (cosign verify)" \
    "$(soll '%v')" \
    "$(awk '/for img in .*_IMAGE/ { drin = 1 } drin { print } drin && /; do$/ { exit }' "$UPDATE" \
        | grep -oE '\$\{[A-Z_]+_IMAGE:-\}' | sed -E 's/^\$\{([A-Z_]+):-\}$/\1/')"

pruefe "env-kanal.sh: Zeilen, die beim Kanalwechsel nachgezogen werden" \
    "$(soll '%v')" \
    "$(grep -E '^ +[A-Z_]+_IMAGE=\*(\|[A-Z_]+_IMAGE=\*)*\)$' "$KANAL" \
        | grep -oE '[A-Z_]+_IMAGE')"

# ── Installer ────────────────────────────────────────────────────────────────

pruefe "install.sh: Update-Modus (_patch_env)" \
    "$(soll "%v ${PREFIX}/%n:latest")" \
    "$(sed -nE "s#^ +_patch_env \"([A-Z_]+_IMAGE)\" +\"(${PREFIX}/[a-z]+:latest)\"\$#\\1 \\2#p" "$INSTALL_SH")"

pruefe "install.sh: neue .env" \
    "$(soll "%v ${PREFIX}/%n:latest")" \
    "$(sed -nE "s#^([A-Z_]+_IMAGE)=(${PREFIX}/[a-z]+:latest)\$#\\1 \\2#p" "$INSTALL_SH")"

pruefe "install.ps1: Update-Modus (Add-EnvKeyIfMissing)" \
    "$(soll "%v ${PREFIX}/%n:latest")" \
    "$(sed -nE "s#^ +Add-EnvKeyIfMissing '([A-Z_]+_IMAGE)' +'(${PREFIX}/[a-z]+:latest)' .*#\\1 \\2#p" "$INSTALL_PS1" \
        | tr -d '\r')"

pruefe "install.ps1: neue .env" \
    "$(soll "%v ${PREFIX}/%n:latest")" \
    "$(tr -d '\r' < "$INSTALL_PS1" | sed -nE "s#^([A-Z_]+_IMAGE)=(${PREFIX}/[a-z]+:latest)\$#\\1 \\2#p")"

pruefe ".env.example: Ziel-Images der Signaturpruefung" \
    "$(soll '%n')" \
    "$(grep -oE 'der Ziel-Images \([a-z, ]+\)' "$ENV_EXAMPLE" \
        | sed -E 's/^der Ziel-Images \((.*)\)$/\1/' | tr ',' '\n' | tr -d ' ')"

# ── CI ───────────────────────────────────────────────────────────────────────

pruefe "ci.yml: Kontexte fuer den Container-Scan (changes → images)" \
    "$(soll '%n:%k')" \
    "$(sed -nE 's/^ +kontexte="(.*)"$/\1/p' "$CI" | tr ' ' '\n')"

pruefe "ci.yml: caches-images" \
    "$(soll '%n:./%k')" \
    "$(block "$CI" '  caches-images:' '^    steps:' \
        | sed -nE 's/^ +- \{ name: ([a-z]+), context: ([^ ]+) \}$/\1:\2/p')"

pruefe "dependabot.yml: Base-Images" \
    "$(soll '/%k')" \
    "$(awk '/package-ecosystem: "docker"/ { d = 1; next }
            d && /directory:/ { gsub(/.*directory: "|"$/, ""); print; d = 0 }' "$DEPENDABOT")"

# ── Release und Nightly: Metadaten, Bau, Signatur ───────────────────────────

for wf in "$RELEASE" "$NIGHTLY"; do
    n="$(basename "$wf")"
    pruefe "$n: Metadaten (meta-*)" \
        "$(soll '%n')" \
        "$(sed -nE 's/^ +id: meta-([a-z]+)$/\1/p' "$wf")"
    pruefe "$n: Bau (build-*)" \
        "$(soll '%n')" \
        "$(sed -nE 's/^ +id: build-([a-z]+)$/\1/p' "$wf")"
    # Jede Liste "name|${DIGEST_NAME}…" ist ein Schritt, der ueber alle Images
    # geht (Signieren, Kanal-Tags). Jede einzeln pruefen, damit ein fehlender
    # Eintrag in der zweiten nicht vom ersten verdeckt wird.
    listen="$(awk '
        /^ +"[a-z]+\|\$\{DIGEST_[A-Z]+\}/ { if (!drin) nr++; drin = 1; print nr " " $0; next }
        { drin = 0 }' "$wf")"
    anzahl="$(printf '%s\n' "$listen" | awk 'NF { print $1 }' | sort -u | wc -l)"
    if [ "$anzahl" -eq 0 ]; then
        bad "$n: keine Digest-Liste gefunden — Test und Workflow sind auseinandergelaufen"
    fi
    for i in $(seq 1 "$anzahl"); do
        pruefe "$n: Digest-Liste $i von $anzahl" \
            "$(soll '%n')" \
            "$(printf '%s\n' "$listen" | awk -v i="$i" '$1 == i' \
                | sed -nE 's/^[0-9]+ +"([a-z]+)\|\$\{DIGEST_([A-Z]+)\}.*/\1 \2/p' \
                | while read -r name gross; do
                      # DIGEST_<NAME> muss zum Namen passen, sonst wird das
                      # Image unter dem Digest eines anderen signiert.
                      if [ "$gross" = "$(echo "$name" | tr '[:lower:]' '[:upper:]')" ]; then
                          echo "$name"
                      else
                          echo "$name(DIGEST_$gross)"
                      fi
                  done)"
    done
done

echo
if [ "$FAILED" -ne 0 ]; then
    echo "Image-Liste: Abweichungen gefunden. Soll-Liste oben in $(basename "$0")."
    exit 1
fi
echo "Image-Liste: alle Stellen tragen dieselben $(soll '%n' | wc -l) Images."
