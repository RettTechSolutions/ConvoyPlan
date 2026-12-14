#!/usr/bin/env bash
# Prueft den Schritt "Abhaengigkeiten aus Forks" im Job "Security – Dependency
# Audit" (ci.yml): Ein PR aus einem Fork darf Abhaengigkeiten, Images,
# Workflows und Installer nicht aendern; ein PR aus dem Repo selbst schon.
#
# Warum es diesen Test gibt: #880 tauschte docxtpl ungefragt gegen einen einen
# Monat alten Fork seines Autors — die Bibliothek, die fremde Vorlagen
# verarbeitet. Abgefangen hat das nur Aufmerksamkeit. Der Schritt soll das
# uebernehmen, und ein Regex in YAML wird sonst still falsch.
#
# Der Schritt wird aus ci.yml herausgeschnitten, nicht nachgebaut, und gegen
# ein echtes Git-Repo mit Merge-Commit (wie refs/pull/N/merge) ausgefuehrt.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
YML="$HERE/../ci.yml"
FAILED=0

ok()  { echo "ok   — $1"; }
bad() { echo "FAIL — $1"; FAILED=1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

awk '
  /^      - name: Abhaengigkeiten aus Forks/ { drin=1; next }
  drin && /^        run: \|/                 { lesen=1; next }
  lesen && /^      - /                       { exit }
  lesen                                       { sub(/^          /, ""); print }
' "$YML" > "$WORK/schritt.sh"

if [ ! -s "$WORK/schritt.sh" ]; then
    bad "Schritt 'Abhaengigkeiten aus Forks' in ci.yml nicht gefunden"
    exit 1
fi
ok "Schritt aus ci.yml gelesen ($(wc -l < "$WORK/schritt.sh") Zeilen)"

# Der Schritt muss in einem Pflicht-Check stehen, sonst sperrt er nichts.
job="$(awk '
  /^  [a-z_-]+:$/                              { name="" }
  /^    name: /                                 { name=$0; sub(/^    name: /, "", name) }
  /^      - name: Abhaengigkeiten aus Forks/   { print name; exit }
' "$YML")"
if python3 -c '
import json, sys
ctx = [c["context"] for r in json.load(open(sys.argv[1]))["rules"]
       if r["type"] == "required_status_checks"
       for c in r["parameters"]["required_status_checks"]]
sys.exit(0 if sys.argv[2] in ctx else 1)
' "$HERE/../../rulesets/main.json" "$job"; then
    ok "steht im Pflicht-Check '$job'"
else
    bad "steht im Job '$job', der kein Pflicht-Check ist"
fi

# Nur auf pull_request; der Checkout braucht den Elterncommit.
if awk '/^      - name: Abhaengigkeiten aus Forks/ {d=1; next} d && /^        if: github.event_name == .pull_request.$/ {f=1} d && /^        run:/ {exit} END {exit !f}' "$YML"; then
    ok "laeuft nur auf pull_request"
else
    bad "Bedingung 'github.event_name == pull_request' fehlt"
fi
if awk '/^  dependency-audit:/ {d=1; next} d && /^  [a-z]/ {exit} d && /fetch-depth: 2/ {f=1} END {exit !f}' "$YML"; then
    ok "Checkout mit fetch-depth 2 (HEAD^1 vorhanden)"
else
    bad "Checkout im Job ohne fetch-depth 2 — HEAD^1 fehlte"
fi

# $1 Name, $2 head-Repo, $3.. Dateien, die der PR aendert
# Gibt den Exit-Code des Schritts zurueck.
lauf() {
    local name="$1" head_repo="$2"; shift 2
    local r="$WORK/repo-$name"
    git init -q -b main "$r"
    git -C "$r" -c user.name=t -c user.email=t@t commit -q --allow-empty -m basis
    # main laeuft nach dem Abzweigen weiter und aendert eine geschuetzte Datei
    # (keine, die ein Fall hier aendert) — das darf dem PR nicht angerechnet
    # werden.
    git -C "$r" checkout -q -b pr
    for f in "$@"; do
        mkdir -p "$r/$(dirname "$f")"; echo x > "$r/$f"
    done
    git -C "$r" add -A
    git -C "$r" -c user.name=t -c user.email=t@t commit -q --allow-empty -m pr
    git -C "$r" checkout -q main
    mkdir -p "$r/docker/osmium"; echo neu > "$r/docker/osmium/Dockerfile"
    git -C "$r" add -A
    git -C "$r" -c user.name=t -c user.email=t@t commit -q -m main-weiter
    if ! git -C "$r" -c user.name=t -c user.email=t@t merge -q --no-ff -m merge pr >/dev/null 2>&1; then
        echo "FAIL — Testaufbau: Merge fuer '$name' gescheitert"; exit 1
    fi
    (cd "$r" && HEAD_REPO="$head_repo" REPO="org/repo" GITHUB_STEP_SUMMARY="$WORK/summary-$name" \
        bash -e "$WORK/schritt.sh") > "$WORK/out-$name" 2>&1
}

erwarte() {  # $1 Beschreibung, $2 erwarteter Code (0/1), $3 Name, $4 head, Rest Dateien
    local text="$1" soll="$2"; shift 2
    lauf "$@"; local ist=$?
    if { [ "$soll" = 0 ] && [ "$ist" = 0 ]; } || { [ "$soll" = 1 ] && [ "$ist" != 0 ]; }; then
        ok "$text"
    else
        bad "$text (Exit $ist, erwartet $soll)"; sed 's/^/     /' "$WORK/out-$1" 2>/dev/null
    fi
}

erwarte "Fork aendert requirements.txt (Fall #880): gesperrt" 1 \
    f880 fremd/repo backend/requirements.txt backend/app/services/marschbefehl_vorlage.py
grep -q '::error file=backend/requirements.txt::' "$WORK/out-f880" \
    && ok "Fehler nennt die Datei" || bad "keine ::error-Zeile fuer requirements.txt"
grep -q 'marschbefehl_vorlage' "$WORK/out-f880" \
    && bad "ungeschuetzte Datei als Fehler gemeldet" || ok "nur die geschuetzte Datei gemeldet"
grep -q 'CONTRIBUTING.md' "$WORK/summary-f880" \
    && ok "Zusammenfassung verweist auf CONTRIBUTING.md" || bad "Zusammenfassung ohne Verweis"

erwarte "Fork aendert package-lock.json: gesperrt" 1 fpl fremd/repo frontend/package-lock.json
erwarte "Fork aendert package.json: gesperrt" 1 fpj fremd/repo frontend/package.json
erwarte "Fork aendert ein Dockerfile: gesperrt" 1 fdf fremd/repo docker/medien/Dockerfile
erwarte "Fork aendert docker-compose.yml: gesperrt" 1 fdc fremd/repo docker-compose.yml
erwarte "Fork aendert einen Workflow: gesperrt" 1 fwf fremd/repo .github/workflows/ci.yml
erwarte "Fork aendert dependabot.yml: gesperrt" 1 fdb fremd/repo .github/dependabot.yml
erwarte "Fork aendert install.sh: gesperrt" 1 fis fremd/repo scripts/install.sh
erwarte "Fork aendert uninstall.ps1: gesperrt" 1 fus fremd/repo scripts/uninstall.ps1
erwarte "Fork aendert .trivyignore: gesperrt" 1 ftr fremd/repo .trivyignore
erwarte "Fork aendert pyproject.toml: gesperrt" 1 fpy fremd/repo backend/pyproject.toml

erwarte "Fork aendert nur Code und Wiki: frei" 0 fok fremd/repo \
    backend/app/services/pdf.py wiki/Konvoi-Planung.md
erwarte "Fork ohne Aenderung, main aenderte ein Dockerfile: frei" 0 fleer fremd/repo
erwarte "Fork aendert scripts/backup.sh: frei (nur Installer geschuetzt)" 0 fbk fremd/repo scripts/backup.sh
erwarte "Eigener Branch aendert requirements.txt: frei" 0 eigen org/repo backend/requirements.txt
erwarte "Eigener Branch aendert Workflow: frei" 0 eigenwf org/repo .github/workflows/ci.yml

exit "$FAILED"
