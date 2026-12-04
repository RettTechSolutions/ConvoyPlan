#!/usr/bin/env bash
# Prueft den Schritt "Tag baut auf dem vorigen Release auf" in release.yml.
#
# Warum es diesen Test gibt: Am 2026-12-04 wurde v2026.12.2 in einer
# veralteten Arbeitskopie getaggt — auf einen Commit vom 20.10., 122 Commits
# hinter main. Als hoechste Nummer bekam er :latest; die Installationen
# zeigten "Neuer als letztes Release", und "Jetzt updaten" haette sie um
# sechs Wochen und rund 20 Migrationen zurueckgeworfen.
#
# Der Schritt wird aus release.yml herausgeschnitten und in einem
# Wegwerf-Repository ausgefuehrt, mit echten Tags und echtem origin/main.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
YML="$HERE/../release.yml"
FAILED=0

ok()  { echo "ok   — $1"; }
bad() { echo "FAIL — $1"; FAILED=1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

awk '
  /^      - name: Tag baut auf dem vorigen Release auf/ { drin=1; next }
  drin && /^        run: \|/                            { lesen=1; next }
  lesen && /^      - name:/                             { exit }
  lesen                                                  { sub(/^          /, ""); print }
' "$YML" > "$WORK/schritt.sh"

if [ ! -s "$WORK/schritt.sh" ]; then
    bad "Schritt 'Tag baut auf dem vorigen Release auf' in release.yml nicht gefunden"
    exit 1
fi
ok "Schritt aus release.yml gelesen ($(wc -l < "$WORK/schritt.sh") Zeilen)"

# Historie: alt -> v1 -> v2 -> kopf (= main), dazu ein Seitenzweig ab v2.
# $1 = Commit, auf dem der neue Tag steht; $2 = seine Version.
# Ausgabe: Exit-Code des Schritts.
pruefen() {
    local ziel="$1" version="$2"
    local d="$WORK/fall$RANDOM"
    git init -q --bare "$d/ursprung.git"
    git init -q "$d/repo"
    (
        cd "$d/repo"
        git config user.email t@t; git config user.name t
        git remote add origin "$d/ursprung.git"
        c() { echo "$1" > datei; git add -A; git commit -q -m "$1"; }
        c alt;  git tag merk-alt
        c eins; git tag v2026.12.0
        c zwei; git tag v2026.12.1
        git checkout -q -b seite; c seite; git tag merk-seite
        git checkout -q -; c kopf; git tag merk-kopf
        git push -q origin HEAD:main 2>/dev/null
        git fetch -q origin
        git tag "v${version}" "${ziel}"
        git checkout -q --detach "v${version}"
        GITHUB_REF="refs/tags/v${version}" VERSION="${version}" \
            bash "$WORK/schritt.sh" >/dev/null 2>&1
        echo $?
    )
}

# Der Fall vom 04.12.: der neue Tag auf einem Stand vor dem vorigen Release.
[ "$(pruefen merk-alt 2026.12.2)" != "0" ] \
    && ok "Tag auf älterem Stand als v2026.12.1 wird abgelehnt" \
    || bad "Tag auf älterem Stand wurde durchgelassen"

# Normalfall: der Kopf von main.
[ "$(pruefen merk-kopf 2026.12.2)" = "0" ] \
    && ok "Tag auf main über v2026.12.1 geht durch" \
    || bad "Tag auf main wurde abgelehnt"

# Dasselbe Commit wie das vorige Release (Release ohne Änderung) ist erlaubt.
[ "$(pruefen v2026.12.1 2026.12.2)" = "0" ] \
    && ok "Tag auf demselben Commit wie v2026.12.1 geht durch" \
    || bad "Tag auf demselben Commit wurde abgelehnt"

# Enthält das vorige Release, liegt aber nicht auf main.
[ "$(pruefen merk-seite 2026.12.2)" != "0" ] \
    && ok "Tag auf einem Seitenzweig wird abgelehnt" \
    || bad "Tag auf einem Seitenzweig wurde durchgelassen"

# Zweistellige Master-Nummer: v2026.10.0 ist der Nachfolger von v2026.9.x,
# nicht sein Vorgänger.
pruefen_zweistellig() {
    local d="$WORK/zwei$RANDOM"
    git init -q --bare "$d/ursprung.git"
    git init -q "$d/repo"
    (
        cd "$d/repo"
        git config user.email t@t; git config user.name t
        git remote add origin "$d/ursprung.git"
        echo a > datei; git add -A; git commit -q -m a; git tag v2026.9.4
        echo b > datei; git add -A; git commit -q -m b
        git push -q origin HEAD:main 2>/dev/null; git fetch -q origin
        git tag v2026.10.0
        GITHUB_REF="refs/tags/v2026.10.0" VERSION="2026.10.0" \
            bash "$WORK/schritt.sh" >/dev/null 2>&1
        echo $?
    )
}
[ "$(pruefen_zweistellig)" = "0" ] \
    && ok "v2026.10.0 wird gegen v2026.9.4 geprüft, nicht umgekehrt" \
    || bad "v2026.10.0 nach v2026.9.4 wurde abgelehnt"

exit $FAILED
