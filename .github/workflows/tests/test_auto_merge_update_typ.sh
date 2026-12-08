#!/usr/bin/env bash
# Prueft den Schritt "Dependabot-Update-Typ bestimmen" in auto-merge.yml:
# Welche Dependabot-PRs gelten als Patch/Minor und werden automatisch gemergt?
#
# Warum es diesen Test gibt: Bis 2026-12 bestimmte dependabot/fetch-metadata
# den Typ. Der Ersatz liest den YAML-Block aus der Commit-Nachricht selbst —
# und entscheidet damit, ob ein Major-Update ohne Review in main landet. Das
# soll nicht still falsch werden.
#
# Ausserdem: Der Workflow darf nicht wieder auf pull_request_target laufen.
# GitHub sperrt das in oeffentlichen Repos seit dem 2026-12-02 per
# Standard-Policy; jeder Lauf endete mit startup_failure und null Jobs.
#
# Der Schritt wird NICHT nachgebaut, sondern aus auto-merge.yml
# herausgeschnitten und mit einer gh-Attrappe ausgefuehrt, ohne Netz.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
YML="$HERE/../auto-merge.yml"
FAILED=0

ok()  { echo "ok   — $1"; }
bad() { echo "FAIL — $1"; FAILED=1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

awk '
  /^      - name: Dependabot-Update-Typ bestimmen/ { drin=1; next }
  drin && /^        run: \|/                        { lesen=1; next }
  lesen && /^      - name:/                         { exit }
  lesen                                              { sub(/^          /, ""); print }
' "$YML" > "$WORK/schritt.sh"

if [ ! -s "$WORK/schritt.sh" ]; then
    bad "Schritt 'Dependabot-Update-Typ bestimmen' in auto-merge.yml nicht gefunden"
    exit 1
fi
ok "Schritt aus auto-merge.yml gelesen ($(wc -l < "$WORK/schritt.sh") Zeilen)"

if grep -q 'uses: dependabot/fetch-metadata' "$YML"; then
    bad "auto-merge.yml benutzt wieder dependabot/fetch-metadata"
else
    ok "keine Fremd-Action fuer die Metadaten"
fi

ausloeser="$(awk '/^on:/ {f=1; next} f && /^[^ ]/ {exit} f && /^  [a-z_]+:/ {sub(/:.*/, ""); sub(/^  /, ""); print}' "$YML" | paste -sd, -)"
if [ "$ausloeser" = "pull_request" ]; then
    ok "Ausloeser ist pull_request (nicht pull_request_target)"
else
    bad "Ausloeser von auto-merge.yml: '$ausloeser', erwartet nur 'pull_request'"
fi
if grep -q 'head.repo.full_name == github.repository' "$YML"; then
    ok "Fork-PRs ausgenommen (ohne Secrets und Schreibrecht)"
else
    bad "Bedingung fuer Fork-PRs fehlt im Job"
fi

# Gestapelte PRs (Basis != main) haben keine Queue; Auto-Merge scheitert dort
# rot (#864). Der Job laeuft nur gegen den Standard-Branch und zieht nach, wenn
# GitHub den PR nach dem Merge des unteren auf main umhaengt (edited + changes.base).
if grep -q 'github.event.pull_request.base.ref == github.event.repository.default_branch' "$YML"; then
    ok "nur PRs gegen den Standard-Branch"
else
    bad "Bedingung base.ref == default_branch fehlt im Job"
fi
typen_zeile="$(grep -E '^    types:' "$YML")"
if printf '%s' "$typen_zeile" | grep -qw edited; then
    if grep -qF "(github.event.action != 'edited' || github.event.changes.base.ref.from != '')" "$YML"; then
        ok "edited loest nur bei geaenderter Basis aus"
    else
        bad "edited ist Ausloeser, aber ohne Einschraenkung auf changes.base (jede Titelaenderung liefe)"
    fi
else
    bad "edited fehlt in types — ein umgehaengter Stapel-PR wuerde nie eingereiht"
fi

# gh-Attrappe: gibt die Nachricht aus $NACHRICHT_DATEI zurueck, wie
# `gh api … --jq '.[0].commit.message'` es taete, und prueft die Adresse.
mkdir -p "$WORK/bin"
cat > "$WORK/bin/gh" <<'EOF'
#!/bin/sh
[ "$1" = api ] && [ "$2" = "repos/o/r/pulls/7/commits" ] || { echo "unerwarteter Aufruf: $*" >&2; exit 2; }
cat "$NACHRICHT_DATEI"
EOF
chmod +x "$WORK/bin/gh"

# $1 = Nachricht. Ausgabe: der Wert von update-type.
typ() {
    printf '%s\n' "$1" > "$WORK/nachricht"
    : > "$WORK/out"
    PATH="$WORK/bin:$PATH" NACHRICHT_DATEI="$WORK/nachricht" GITHUB_OUTPUT="$WORK/out" \
        REPO=o/r PR_NUMBER=7 bash -eo pipefail "$WORK/schritt.sh" >/dev/null 2>"$WORK/err" \
        || { echo "ABBRUCH"; return; }
    sed -n 's/^update-type=//p' "$WORK/out"
}

pruefe() {
    local got; got="$(typ "$2")"
    if [ "$got" = "$3" ]; then ok "$1 → ${3:-leer}"; else bad "$1: erwartet '${3:-leer}', bekam '$got'"; cat "$WORK/err"; fi
}

eintrag() { # name typ
    printf -- '- dependency-name: %s\n  dependency-version: 1.0.0\n  dependency-type: direct:production\n' "$1"
    [ -n "$2" ] && printf '  update-type: version-update:semver-%s\n' "$2"
}
nachricht() { # Eintraege …
    printf 'Bump x from 1 to 2\n\nBumps x.\n\n---\nupdated-dependencies:\n'
    printf '%s\n' "$@"
    printf '...\n\nSigned-off-by: dependabot[bot] <support@github.com>\n'
}

# Echte Nachricht aus main (#812), wörtlich
ECHT='build(deps): bump sigstore/cosign-installer from 4.1.3 to 4.1.4 (#812)

Bumps [sigstore/cosign-installer](https://github.com/sigstore/cosign-installer) from 4.1.3 to 4.1.4.
- [Release notes](https://github.com/sigstore/cosign-installer/releases)

---
updated-dependencies:
- dependency-name: sigstore/cosign-installer
  dependency-version: 4.1.4
  dependency-type: direct:production
  update-type: version-update:semver-patch
...

Signed-off-by: dependabot[bot] <support@github.com>'
pruefe "echte Dependabot-Nachricht (Patch)" "$ECHT" "version-update:semver-patch"

pruefe "Minor" "$(nachricht "$(eintrag a minor)")" "version-update:semver-minor"
pruefe "Major" "$(nachricht "$(eintrag a major)")" "version-update:semver-major"
pruefe "Gruppe Patch+Minor: Minor zaehlt" "$(nachricht "$(eintrag a patch)" "$(eintrag b minor)")" "version-update:semver-minor"
pruefe "Gruppe mit einem Major: Major zaehlt" "$(nachricht "$(eintrag a patch)" "$(eintrag b major)" "$(eintrag c minor)")" "version-update:semver-major"
pruefe "Eintrag ohne update-type: unbekannt" "$(nachricht "$(eintrag a patch)" "$(eintrag b '')")" ""
pruefe "ohne Metadaten-Block: unbekannt" "Bump x from 1 to 2

Ein Mensch hat hier committet." ""
pruefe "update-type ausserhalb des Blocks zaehlt nicht" "Bump x

  update-type: version-update:semver-patch" ""
pruefe "unbekannter Typ (semver-weird): unbekannt" "$(nachricht "- dependency-name: a
  update-type: version-update:semver-weird")" ""
pruefe "angehaengter Text nach dem Typ: unbekannt" "$(nachricht "- dependency-name: a
  update-type: version-update:semver-patch; echo hacked")" ""

if [ "$FAILED" -ne 0 ]; then
    echo "test_auto_merge_update_typ.sh: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_auto_merge_update_typ.sh: alle Pruefungen gruen"
