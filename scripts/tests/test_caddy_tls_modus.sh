#!/usr/bin/env bash
# Prueft caddy/entrypoint.sh vor der Ersteinrichtung: welcher TLS-Modus in der
# erzeugten Caddyfile landet.
#
# Anlass: Ein Server im internen Netz bekam bis 2026-12 nur Let's Encrypt (das
# dort nie durchkommt) oder, mit IP-Adresse, reines HTTP — ohne HTTPS kein GPS
# im Fahrer-Link, keine Passkeys, kein Service Worker. CADDY_TLS_MODE=internal
# (vom Installer gesetzt) schaltet auf Caddys eigene CA.
#
# `caddy` ist eine Attrappe im PATH; der Entrypoint schreibt /tmp/Caddyfile und
# ruft sie per exec auf. Die Attrappe kopiert die Datei weg.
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

# erzeugen VAR=WERT… — gibt die Zeile mit der TLS-Anweisung bzw. die Site-Adresse aus
erzeugen() {
    env -i PATH="$TMP/bin:/usr/bin:/bin" ERGEBNIS="$TMP/Caddyfile" "$@" sh "$ENTRY" >/dev/null 2>&1
}
tls_zeile()  { grep -E '^[[:space:]]+tls( |$)' "$TMP/Caddyfile" | sed -E 's/^[[:space:]]+//' | head -n1; }
site_zeile() { grep -E '^[^[:space:]#{}][^{]* \{$' "$TMP/Caddyfile" | head -n1; }

# /certs/Caddyfile darf es nicht geben, sonst nimmt der Entrypoint die.
if [ -e /certs/Caddyfile ]; then
    echo "SKIP — /certs/Caddyfile existiert auf diesem Rechner"; exit 0
fi

erzeugen DOMAIN=convoy.example.org
check "Domain ohne Modus: Let's Encrypt (keine tls-Zeile)" "$(tls_zeile)" ""
check "Domain ohne Modus: Site ist die Domain" "$(site_zeile)" "convoy.example.org {"

erzeugen DOMAIN=convoy.intern.example CADDY_TLS_MODE=internal
check "CADDY_TLS_MODE=internal: tls internal" "$(tls_zeile)" "tls internal"
check "CADDY_TLS_MODE=internal: weiter HTTPS (kein http://)" "$(site_zeile)" "convoy.intern.example {"

erzeugen DOMAIN=convoy.intern.example CADDY_TLS_MODE=letsencrypt
check "CADDY_TLS_MODE=letsencrypt: keine tls-Zeile" "$(tls_zeile)" ""

erzeugen DOMAIN=convoy.intern.example CADDY_TLS_MODE=internal \
    CADDY_TLS_CERT=/certs/cert.pem CADDY_TLS_KEY=/certs/key.pem
check "Eigenes Zertifikat geht der internen CA vor" "$(tls_zeile)" "tls /certs/cert.pem /certs/key.pem"

erzeugen DOMAIN=localhost
check "localhost: tls internal wie bisher" "$(tls_zeile)" "tls internal"

erzeugen DOMAIN=192.168.1.10 CADDY_TLS_MODE=internal
check "IP-Adresse: bleibt HTTP" "$(site_zeile)" "http://192.168.1.10 {"

# ── Nach der Ersteinrichtung: die hinterlegte Caddyfile gilt ───────────────
# Gemeldet 2026-12-07: CADDY_TLS_MODE=internal, im Assistenten Let's Encrypt
# gewählt — die Datei hat keine tls-Zeile, und nach dem Neustart gab es kein
# Zertifikat. Der Entrypoint ändert daran nichts (die Wahl im Portal gilt),
# sagt es aber im Log.
hinterlegt() {  # hinterlegt "<tls-zeile>" VAR=WERT… — gibt stderr aus
    printf 'x.example {\n    %s\n\n    header {\n    }\n}\n' "$1" > "$TMP/persistiert"
    shift
    env -i PATH="$TMP/bin:/usr/bin:/bin" ERGEBNIS="$TMP/Caddyfile" \
        CADDY_PERSISTED_CADDYFILE="$TMP/persistiert" "$@" sh "$ENTRY" 2>&1 >/dev/null
}
warnt() { case "$1" in *"CADDY_TLS_MODE=internal"*) echo ja ;; *) echo nein ;; esac; }

check "internal + Datei ohne tls: Warnung" "$(warnt "$(hinterlegt "" CADDY_TLS_MODE=internal)")" "ja"
check "internal + Datei mit tls internal: keine Warnung" \
    "$(warnt "$(hinterlegt "tls internal" CADDY_TLS_MODE=internal)")" "nein"
check "internal + eigenes Zertifikat: keine Warnung" \
    "$(warnt "$(hinterlegt "tls /certs/cert.pem /certs/key.pem" CADDY_TLS_MODE=internal)")" "nein"
check "ohne CADDY_TLS_MODE + Datei ohne tls: keine Warnung" "$(warnt "$(hinterlegt "")")" "nein"

if [ "$FAILED" -ne 0 ]; then
    echo "test_caddy_tls_modus.sh: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_caddy_tls_modus.sh: alle Pruefungen gruen"
