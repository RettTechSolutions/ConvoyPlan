#!/usr/bin/env bash
# Prueft den Schritt "Tag-Commit prüfen" in release.yml: Darf aus diesem Tag
# ein Release (und damit :latest) gebaut werden?
#
# Warum es diesen Test gibt: Am 2026-12-04 lag v2026.12.2 auf einem Commit vom
# 20.10. — getaggt in einer veralteten Arbeitskopie. Der Release-Lauf baute
# daraus :latest, und jede Stable-Installation zog den Oktober-Stand.
#
# Der Schritt wird NICHT nachgebaut, sondern aus release.yml herausgeschnitten
# und in einem Wegwerf-Klon ausgefuehrt — mit echten Tags, Branches und
# package.json, ohne Netz. Der Klon hat wie actions/checkout mit
# fetch-depth: 0 alle Branches unter refs/remotes/origin/.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
YML="$HERE/../release.yml"
FAILED=0

ok()  { echo "ok   — $1"; }
bad() { echo "FAIL — $1"; FAILED=1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

awk '
  /^      - name: Tag-Commit prüfen/ { drin=1; next }
  drin && /^        run: \|/          { lesen=1; next }
  lesen && /^      - name:/           { exit }
  lesen                                { sub(/^          /, ""); print }
' "$YML" > "$WORK/schritt.sh"

if [ ! -s "$WORK/schritt.sh" ]; then
    bad "Schritt 'Tag-Commit prüfen' in release.yml nicht gefunden"
    exit 1
fi
ok "Schritt aus release.yml gelesen ($(wc -l < "$WORK/schritt.sh") Zeilen)"

if awk '/^      - name: Tag-Commit prüfen/{a=NR} /^      - name: Determine app version/{b=NR} END{exit !(a && b && a<b)}' "$YML"; then
    ok "Prüfung läuft vor dem Bau (vor 'Determine app version')"
else
    bad "Prüfung steht nicht vor 'Determine app version'"
fi
if grep -A1 '^      - name: Tag-Commit prüfen' "$YML" | grep -q "if: startsWith(github.ref, 'refs/tags/')"; then
    ok "nur für Tags (workflow_dispatch auf einem Branch bleibt ungeprüft)"
else
    bad "Bedingung 'startsWith(github.ref, refs/tags/)' fehlt"
fi

# Aufbau des Ursprungs:
#   main:  A(2026.11.0) - B(2026.12.0) [v2026.12.0] - C [v2026.12.1]
#          - D(prep 2026.12.2) - E
#   lts/2026.11: von A aus, F [v2026.11.1] - G
#   fremd: Branch von A, nie gemergt (H)
D="$WORK/d"
git init -q --bare "$D/ursprung.git"
git init -q -b main "$D/bau"
commit() { # $1 = Version in package.json, $2 = Nachricht
    mkdir -p frontend
    printf '{\n\t"name": "frontend",\n\t"version": "%s",\n\t"private": true\n}\n' "$1" > frontend/package.json
    echo "$2" > inhalt; git add -A; git commit -q -m "$2"; git rev-parse HEAD
}
(
    cd "$D/bau"
    git config user.email t@t; git config user.name t
    A=$(commit 2026.11.0 A)
    git checkout -q -b lts/2026.11
    F=$(commit 2026.11.0 F); git tag v2026.11.1
    G=$(commit 2026.11.0 G)
    git checkout -q -b fremd "$A"
    H=$(commit 2026.11.0 H)
    git checkout -q main
    B=$(commit 2026.12.0 B); git tag v2026.12.0
    C=$(commit 2026.12.0 C); git tag v2026.12.1
    Dc=$(commit 2026.12.2 D)
    E=$(commit 2026.12.2 E)
    printf 'A=%s\nB=%s\nC=%s\nVORB=%s\nE=%s\nF=%s\nG=%s\nH=%s\n' "$A" "$B" "$C" "$Dc" "$E" "$F" "$G" "$H" > "$D/commits"
    git remote add origin "$D/ursprung.git"
    git push -q origin --all 2>/dev/null; git push -q origin --tags 2>/dev/null
)
# shellcheck disable=SC1091
. "$D/commits"

# $1 = Tag, $2 = Commit. Legt den Tag im Ursprung an, klont frisch und fuehrt
# den Schritt aus. Rueckgabe: Exit-Code des Schritts, Ausgabe in $D/out.
pruefe() {
    local tag="$1" sha="$2" k="$D/klon$RANDOM"
    git -C "$D/bau" tag -f "$tag" "$sha" >/dev/null
    git -C "$D/bau" push -q -f origin "refs/tags/$tag" 2>/dev/null
    git clone -q "$D/ursprung.git" "$k" 2>/dev/null
    (
        cd "$k"
        GITHUB_REF="refs/tags/$tag" GITHUB_REF_NAME="$tag" bash "$WORK/schritt.sh"
    ) > "$D/out" 2>&1
    local rc=$?
    git -C "$D/bau" tag -d "$tag" >/dev/null
    git -C "$D/bau" push -q origin ":refs/tags/$tag" 2>/dev/null
    return $rc
}

erwarte_ok() { # $1 Beschreibung, $2 Tag, $3 Commit
    if pruefe "$2" "$3"; then ok "$1"; else bad "$1 — abgelehnt:"; sed 's/^/       /' "$D/out"; fi
}
erwarte_nein() { # $1 Beschreibung, $2 Tag, $3 Commit, $4 Muster in der Meldung
    if pruefe "$2" "$3"; then
        bad "$1 — durchgelassen"
    elif grep -q -- "$4" "$D/out"; then
        ok "$1"
    else
        bad "$1 — abgelehnt, aber ohne '$4':"; sed 's/^/       /' "$D/out"
    fi
}

# Der Normalfall: vorbereitetes Release auf seinem Commit, oder später.
erwarte_ok "vorbereitetes 2026.12.2 auf dem Vorbereitungs-Commit" v2026.12.2 "$VORB"
erwarte_ok "vorbereitetes 2026.12.2 auf main darüber" v2026.12.2 "$E"
# Fix-Release ohne Vorbereitung (Dependabot-Welle, Korrektur): package.json
# steht unter dem Tag, auf main ebenso.
erwarte_ok "Fix-Release 2026.12.3 auf main, package.json noch 2026.12.2" v2026.12.3 "$E"
# LTS-Linie: Korrektur auf der alten Linie, obwohl main weiter ist.
erwarte_ok "LTS-Korrektur 2026.11.2 auf lts/2026.11" v2026.11.2 "$G"
# Beta auf main.
erwarte_ok "Beta 2026.12.3-beta.1 auf main" v2026.12.3-beta.1 "$E"

# Der Fall vom 04.12.: alter Commit auf main, neue Nummer.
erwarte_nein "2026.12.2 auf einem Commit vor v2026.12.1 (der Fall vom 04.12.)" v2026.12.2 "$A" "enthält v2026.12.1 nicht"
erwarte_nein "derselbe Fall meldet auch die übersprungene Vorbereitung" v2026.12.2 "$A" "vor der Release-Vorbereitung"
# Ein Commit zu früh: zwischen voriger Version und Vorbereitung.
erwarte_nein "2026.12.2 vor dem Vorbereitungs-Commit" v2026.12.2 "$C" "vor der Release-Vorbereitung"
# Nicht auf main und nicht auf einer LTS-Linie.
erwarte_nein "Commit auf einem ungemergten Branch" v2026.12.3 "$H" "weder auf main noch auf einer LTS-Linie"
# Ein Commit der LTS-Linie als neues Hauptrelease: das vorige fehlt ihm.
erwarte_nein "LTS-Commit als Hauptrelease 2026.12.3 enthält v2026.12.1 nicht" v2026.12.3 "$G" "enthält v2026.12.1 nicht"

[ "$FAILED" -eq 0 ] && echo "Alle Fälle bestanden." || echo "Es gab Fehler."
exit "$FAILED"
