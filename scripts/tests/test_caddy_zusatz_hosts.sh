#!/usr/bin/env bash
# Prueft caddy/entrypoint.sh mit ADDITIONAL_HOSTS: weitere Namen, unter denen
# die Instanz erreichbar sein soll (IP, .local, zweiter DNS-Eintrag).
#
# Anlass: Caddy kannte nur DOMAIN. Jeder andere Name lief ins Leere — kein
# Zertifikat, Abbruch im TLS-Handshake; per IP schickt der Browser nicht einmal
# SNI, und hinter Dockers Port-Mapping sieht Caddy als Ziel die Adresse des
# Containers. Deshalb default_sni.
#
# Dieselbe Regel steht in backend/app/services/caddy_config.py; den Abgleich
# beider prueft backend/tests/test_zusatz_hosts.py.
#
# `caddy` ist eine Attrappe im PATH. Liegt ein echtes Caddy unter CADDY_ECHT,
# wird jede erzeugte Datei zusaetzlich mit `caddy validate` geprueft.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENTRY="$(cd "$HERE/../.." && pwd)/caddy/entrypoint.sh"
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

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin"
cat > "$TMP/bin/caddy" <<'EOF'
#!/bin/sh
cp /tmp/Caddyfile "$ERGEBNIS"
EOF
chmod +x "$TMP/bin/caddy"

if [ -e /certs/Caddyfile ]; then
    echo "SKIP — /certs/Caddyfile existiert auf diesem Rechner"; exit 0
fi

CF="$TMP/Caddyfile"
erzeugen() {
    env -i PATH="$TMP/bin:/usr/bin:/bin" ERGEBNIS="$CF" "$@" sh "$ENTRY" >/dev/null 2>"$TMP/stderr"
    # Mit eigenem Zertifikat laedt validate die Dateien — die gibt es hier nicht.
    if [ -n "${CADDY_ECHT:-}" ] && [ -x "$CADDY_ECHT" ] && ! grep -q '^CADDY_TLS_CERT=' <(printf '%s\n' "$@"); then
        if ! "$CADDY_ECHT" validate --config "$CF" --adapter caddyfile >/dev/null 2>&1; then
            echo "FAIL — caddy validate lehnt die Datei ab ($*)"; FAILED=1
        fi
    fi
}
# Site-Zeilen (Adressen eines Blocks) in Reihenfolge
sites()  { grep -E '^[^[:space:]#{}][^{]* \{$' "$CF" | sed 's/ {$//' | paste -sd'|' -; }
# tls-Zeile des Blocks, der mit $1 beginnt
tls_von() { awk -v s="$1 {" '$0 == s {f=1; next} f && /^[[:space:]]+tls( |$)/ {sub(/^[[:space:]]+/, ""); print; exit} f && /^}/ {exit}' "$CF"; }
anzahl() { grep -c -- "$1" "$CF"; }

# Ohne ADDITIONAL_HOSTS: ein Block wie bisher
erzeugen DOMAIN=convoy.example.org
check "ohne Zusatznamen: nur die Domain" "$(sites)" "convoy.example.org"
check "ohne Zusatznamen: kein default_sni" "$(anzahl default_sni)" 0
check "ohne Zusatznamen: keine Marke" "$(anzahl 'ADDITIONAL_HOSTS:')" 0

# Gemischt, Let's Encrypt fuer die Domain
erzeugen DOMAIN=convoy.example.org \
    "ADDITIONAL_HOSTS=192.168.1.10, ConvoyPlan.local alias.example.org,convoy.example.org 192.168.1.10"
check "gemischt: oeffentlicher Name, dann lokale" \
    "$(sites)" "convoy.example.org|alias.example.org|192.168.1.10, convoyplan.local"
check "gemischt: oeffentlicher Name folgt der Domain (Let's Encrypt)" "$(tls_von alias.example.org)" ""
check "gemischt: IP und .local mit interner CA" "$(tls_von '192.168.1.10, convoyplan.local')" "tls internal"
check "gemischt: default_sni auf der IP" "$(grep -E '^[[:space:]]+default_sni' "$CF" | tr -s ' ')" " default_sni 192.168.1.10"
check "gemischt: jeder Block hat die MCP-Routen" "$(anzahl 'handle /.well-known/oauth-\*')" 3
check "gemischt: jeder Block hat die Sicherheitskoepfe" "$(anzahl 'X-Content-Type-Options')" 3
check "gemischt: CSP erlaubt den WebSocket je Name" "$(grep -c 'wss://convoyplan.local' "$CF")" 3
check "gemischt: Marke nennt die Namen" "$(grep '^# ADDITIONAL_HOSTS:' "$CF")" \
    "# ADDITIONAL_HOSTS: 192.168.1.10 convoyplan.local alias.example.org"

# Ungueltige Eintraege fallen heraus, die Domain bleibt erreichbar
erzeugen DOMAIN=convoy.example.org "ADDITIONAL_HOSTS=bad_host 192.168.1.300 1.2.3 ok.lan"
check "ungueltig: nur der gueltige bleibt" "$(sites)" "convoy.example.org|ok.lan"
check "ungueltig: Warnung je Eintrag" "$(grep -c 'ignoriert' "$TMP/stderr")" 3

# Interne CA fuer die Domain: oeffentliche Zusatznamen ebenso
erzeugen DOMAIN=convoy.intern.example CADDY_TLS_MODE=internal "ADDITIONAL_HOSTS=zweit.example.org"
check "interne CA: Zusatzname ebenfalls intern" "$(tls_von zweit.example.org)" "tls internal"

# Eigenes Zertifikat: oeffentliche Zusatznamen nutzen es mit, lokale nicht
erzeugen DOMAIN=convoy.example.org CADDY_TLS_CERT=/certs/cert.pem CADDY_TLS_KEY=/certs/key.pem \
    "ADDITIONAL_HOSTS=www.example.org server"
check "eigenes Zertifikat: oeffentlicher Name nutzt es" "$(tls_von www.example.org)" "tls /certs/cert.pem /certs/key.pem"
check "eigenes Zertifikat: Name ohne Punkt intern" "$(tls_von server)" "tls internal"

# IP als Domain (reines HTTP): Zusatznamen trotzdem mit HTTPS
erzeugen DOMAIN=10.0.0.5 "ADDITIONAL_HOSTS=convoy.local"
check "IP als Domain: bleibt HTTP, Zusatzname HTTPS" "$(sites)" "http://10.0.0.5|convoy.local"
check "IP als Domain: Zusatzname intern" "$(tls_von convoy.local)" "tls internal"

if [ "$FAILED" -ne 0 ]; then
    echo "test_caddy_zusatz_hosts.sh: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_caddy_zusatz_hosts.sh: alle Pruefungen gruen"
