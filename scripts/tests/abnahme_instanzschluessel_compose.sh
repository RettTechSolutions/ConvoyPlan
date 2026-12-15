#!/usr/bin/env bash
# Abnahme mit echtem Docker Compose: Ein Backend mit falscher .env überschreibt den
# Instanzschlüssel nicht, mit der richtigen ist derselbe wieder da. Von Hand, nicht
# in der CI (baut das Backend-Image; deshalb heisst die Datei nicht test_*.sh).
#
# Echtes Backend-Image aus diesem Checkout, echtes PostGIS, Neustart per
# `docker compose up -d` mit geänderter .env — wie es nach einem Update geschieht,
# das das Backend ohne die .env neu erzeugt. Geprüft:
#   - richtige .env: Schlüssel entsteht, Fingerabdruck F, verschlüsselter Wert W;
#   - falsche .env: Backend wird trotzdem gesund, meldet „Instanzschlüssel nicht
#     lesbar" (ohne Geheimnis im Log), W bleibt bytegleich, kein neuer Schlüssel;
#   - wieder richtige .env: Fingerabdruck F, Wert W.
# Die Lizenz v3 selbst prüft tests/test_instanzschluessel_unlesbar.py mit gestellter
# Kette — eine echte v3 braucht die Wurzeln des Lizenzservers.
#
# Aufruf: bash scripts/tests/abnahme_instanzschluessel_compose.sh
#   ABNAHME_BACKEND_IMAGE=<image>   statt selbst zu bauen
#   ABNAHME_POSTGIS_IMAGE=<image>   Vorgabe postgis/postgis:15-3.4
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
P=cpschluessel
TMP="$(mktemp -d)"
FAILED=0
IMG="${ABNAHME_BACKEND_IMAGE:-cp-backend:abnahme}"
PG="${ABNAHME_POSTGIS_IMAGE:-postgis/postgis:15-3.4}"
RICHTIG="$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
FALSCH="$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"

check() {
    if [ "$2" = "$3" ]; then echo "ok   — $1"; else
        echo "FAIL — $1"; echo "       erwartet: $3"; echo "       bekam:    $2"; FAILED=1; fi
}
compose() { (cd "$TMP" && docker compose -p "$P" --env-file .env "$@"); }
aufraeumen() { compose down -v -t 1 >/dev/null 2>&1 || true; rm -rf "$TMP"; }
trap aufraeumen EXIT

[ -n "${ABNAHME_BACKEND_IMAGE:-}" ] || docker build -q -t "$IMG" "$REPO/backend" >/dev/null

cat > "$TMP/docker-compose.yml" <<EOF
services:
  db:
    image: $PG
    environment:
      POSTGRES_USER: convoyplan
      POSTGRES_PASSWORD: abnahme
      POSTGRES_DB: convoyplan
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U convoyplan"]
      interval: 2s
      retries: 30
  backend:
    image: $IMG
    command: ["/app/docker-entrypoint.sh"]
    environment:
      DATABASE_URL: postgresql+asyncpg://convoyplan:abnahme@db:5432/convoyplan
      JWT_SECRET: abnahme-jwt-secret-mindestens-32-zeichen-lang
      MFA_ENCRYPTION_KEY: \${MFA_ENCRYPTION_KEY:-}
      INSTANCE_MODE: hosting
      LIZENZSERVER_URL: ""
      # Eine (hier ungültige) Lizenz v3: Mit ihr fragt das Backend beim Start nach dem
      # Schlüssel (Hosting-Erlaubnis), wie eine echte Hosting-Instanz.
      LICENSE_KEY: CPL3.abnahme.abnahme.abnahme
      UPDATE_CHECK_ENABLED: "false"
    depends_on:
      db: {condition: service_healthy}
EOF

env_setzen() { printf 'MFA_ENCRYPTION_KEY=%s\n' "$1" > "$TMP/.env"; }

gesund() {
    local i
    for i in $(seq 1 90); do
        if compose exec -T backend python -c \
            "import urllib.request;urllib.request.urlopen('http://localhost:8000/health',timeout=2)" >/dev/null 2>&1; then
            return 0
        fi
        sleep 2
    done
    compose logs backend | tail -40
    return 1
}

# Was das Backend selbst über seinen Schlüssel sagt: "PUB <fingerabdruck>" oder "NICHT_LESBAR".
schluessel() {
    compose exec -T backend python - <<'PY'
import asyncio
from app.database import AsyncSessionLocal
from app.services import instanz_identitaet
async def main():
    async with AsyncSessionLocal() as db:
        try:
            print("PUB", (await instanz_identitaet.laden(db)).pub)
        except instanz_identitaet.NichtLesbar:
            print("NICHT_LESBAR")
asyncio.run(main())
PY
}
wert() { compose exec -T db psql -U convoyplan -d convoyplan -Atc \
    "select md5(value) from system_settings where key='lizenz.instanz_schluessel'"; }
neu_vermerkt() { compose exec -T db psql -U convoyplan -d convoyplan -Atc \
    "select count(*) from system_settings where key in ('lizenz.instanz_schluessel_neu','lizenz.instanz_schluessel_alt')"; }

# ── richtige .env ───────────────────────────────────────────────────────────
env_setzen "$RICHTIG"
compose up -d >/dev/null 2>&1
gesund || { echo "Backend startet nicht"; exit 1; }
erst="$(schluessel)"
check "Richtige .env: Schlüssel lesbar" "${erst%% *}" PUB
w="$(wert)"
check "Richtige .env: Wert gespeichert" "$([ -n "$w" ] && echo ja || echo nein)" ja

# ── falsche .env (Backend neu erzeugt, wie nach dem Update) ─────────────────
env_setzen "$FALSCH"
compose up -d backend >/dev/null 2>&1
gesund && check "Falsche .env: Backend wird trotzdem gesund" ja ja || check "Falsche .env: Backend wird trotzdem gesund" nein ja
check "Falsche .env: nicht lesbar" "$(schluessel)" NICHT_LESBAR
check "Falsche .env: Wert bytegleich" "$(wert)" "$w"
check "Falsche .env: kein neuer Schlüssel vermerkt" "$(neu_vermerkt)" 0
log="$(compose logs backend 2>&1)"
check "Falsche .env: Diagnose im Log" "$(grep -c 'Instanzschlüssel nicht lesbar' <<<"$log" | sed 's/^[1-9][0-9]*$/ja/')" ja
check "Falsche .env: kein Geheimnis im Log" "$(grep -cF -e "$RICHTIG" -e "$FALSCH" <<<"$log" || true)" 0

# ── wieder richtige .env ────────────────────────────────────────────────────
env_setzen "$RICHTIG"
compose up -d backend >/dev/null 2>&1
gesund || { echo "Backend startet nicht"; exit 1; }
check "Richtige .env: derselbe Fingerabdruck" "$(schluessel)" "$erst"
check "Richtige .env: Wert bytegleich" "$(wert)" "$w"

exit "$FAILED"
