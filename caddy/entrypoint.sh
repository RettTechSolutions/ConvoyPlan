#!/bin/sh
set -e

# ── Besitzrechte auf /certs geraderücken ─────────────────────────────────
# Das Backend läuft als appuser (uid 1001, siehe backend/Dockerfile) und
# schreibt in dieses Volume: die hochgeladenen Zertifikate des Setup-
# Assistenten und die hinterlegte Caddyfile. Auf Installationen, deren Volume
# entstand, als das Backend noch als root lief, gehören Verzeichnis und
# Dateien weiterhin root — Docker überträgt die Besitzrechte aus dem Image nur
# beim *ersten* Mount eines leeren Volumes. Dort scheitert seitdem jeder
# Schreibversuch des Backends mit EACCES, lautlos beim Start und sichtbar,
# sobald jemand im Portal „Proxy reparieren" drückt.
#
# Caddy ist der einzige Prozess am Volume, der als root läuft, also rückt er
# das hier gerade. Idempotent, und ein Fehlschlag darf den Proxy nicht am
# Starten hindern — dann bleibt es beim alten Zustand statt bei gar keinem.
if [ -d /certs ]; then
    chown -R 1001:1001 /certs 2>/dev/null \
        || echo "[caddy] WARNING: konnte die Besitzrechte auf /certs nicht setzen — das Backend kann dort womöglich nicht schreiben" >&2
fi

# If setup wizard wrote a Caddyfile to the shared volume, use it directly.
# CADDY_PERSISTED_CADDYFILE gibt es nur für scripts/tests/test_caddy_tls_modus.sh.
PERSISTED="${CADDY_PERSISTED_CADDYFILE:-/certs/Caddyfile}"
if [ -f "$PERSISTED" ]; then
    echo "[caddy] Using persisted Caddyfile from $PERSISTED"
    # That file is written once, at setup time, so an install predating the
    # hardening headers keeps serving without them. The backend repairs it on
    # boot (app/services/caddy_config.py); flag it here too, because Caddy may
    # well start first and this is the only place the stale config is visible.
    # Nach der Ersteinrichtung gilt der TLS-Modus aus dem Portal, nicht
    # CADDY_TLS_MODE. Widersprechen sich beide, steht hier der Hinweis: Eine
    # Domain, die nur intern auflöst, bekommt ohne `tls internal` kein
    # Zertifikat — gemeldet 2026-12-07, sichtbar erst nach einem Neustart.
    # Nur der erste Site-Block (die Domain): die Blöcke aus ADDITIONAL_HOSTS
    # tragen für lokale Namen immer `tls internal` und verschwiegen sonst die Warnung.
    if [ "${CADDY_TLS_MODE:-}" = "internal" ] \
        && ! awk '/^[^[:space:]#{}][^{]* \{$/ {f=1} f {print} f && /^}$/ {exit}' "$PERSISTED" \
            | grep -Eq '^[[:space:]]+tls[[:space:]]+[^[:space:]]'; then
        echo "[caddy] WARNING: CADDY_TLS_MODE=internal, but the persisted Caddyfile uses Let's Encrypt — if the domain is not reachable from the internet there will be no certificate. Change it in the admin portal: System → HTTPS-Zertifikat" >&2
    fi
    if ! grep -q "X-Content-Type-Options" "$PERSISTED"; then
        echo "[caddy] WARNING: persisted Caddyfile has no security headers — the backend will regenerate it on start; re-run the setup wizard if this persists" >&2
    fi
    if ! grep -q "handle /.well-known/oauth-\*" "$PERSISTED"; then
        echo "[caddy] WARNING: persisted Caddyfile has no MCP/OAuth routes — /mcp would be served by the frontend; the backend regenerates it on start" >&2
    fi
    exec caddy run --config "$PERSISTED" --adapter caddyfile
fi

# Otherwise fall back to env-var-based generation (initial start before setup).
DOMAIN="${DOMAIN:-localhost}"
ACME_EMAIL="${ACME_EMAIL:-admin@example.com}"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"
BACKEND_PORT="${BACKEND_PORT:-8000}"

# CADDY_TLS_MODE=internal setzt der Installer für Server, die aus dem Internet
# nicht erreichbar sind: Let's Encrypt (HTTP-01) käme dort nie durch, und ohne
# HTTPS gibt es kein GPS im Fahrer-Link, keine Passkeys, keinen Service Worker.
# Caddys eigene CA liefert HTTPS; die Browser müssen ihrer Wurzel vertrauen.
if [ -n "$CADDY_TLS_CERT" ] && [ -n "$CADDY_TLS_KEY" ]; then
    TLS_DIRECTIVE="tls $CADDY_TLS_CERT $CADDY_TLS_KEY"
elif [ "${CADDY_TLS_MODE:-}" = "internal" ] || [ "$DOMAIN" = "localhost" ]; then
    TLS_DIRECTIVE="tls internal"
else
    TLS_DIRECTIVE=""
fi

# Validate DOMAIN to prevent Caddyfile injection
case "$DOMAIN" in
    *[!a-zA-Z0-9._-]*)
        echo "[caddy] ERROR: DOMAIN contains invalid characters: $DOMAIN" >&2
        exit 1
        ;;
esac

# For bare IP addresses Caddy would attempt ACME (which fails for private IPs).
# Force plain HTTP by prefixing with http:// when DOMAIN is an IPv4 address.
case "$DOMAIN" in
    [0-9]*.[0-9]*.[0-9]*.[0-9]*)
        SITE_ADDRESS="http://$DOMAIN"
        TLS_DIRECTIVE=""
        ;;
    *)
        SITE_ADDRESS="$DOMAIN"
        ;;
esac

# ── Weitere Namen (ADDITIONAL_HOSTS) ─────────────────────────────────────
# Caddy ordnet jede Anfrage über Host bzw. SNI einer Site zu; mit nur der Domain
# lief jede IP, jeder .local-Name und jeder zweite DNS-Eintrag ins Leere (kein
# Zertifikat, Abbruch im TLS-Handshake). Dieselben Regeln stehen in
# backend/app/services/caddy_config.py — wer eine ändert, zieht die andere mit.
ist_ip() {
    echo "$1" | grep -Eq '^((25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])\.){3}(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])$'
}
host_gueltig() {
    ist_ip "$1" && return 0
    # Nur Ziffern und Punkte, aber keine gültige IP (192.168.1.300): kein Name.
    echo "$1" | grep -Eq '^[0-9.]+$' && return 1
    [ "${#1}" -le 253 ] || return 1
    echo "$1" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$'
}
# Namen, für die keine öffentliche CA ein Zertifikat ausstellt: immer interne CA.
ist_lokal() {
    ist_ip "$1" && return 0
    case "$1" in
        *.*) ;;
        *) return 0 ;;
    esac
    case "$1" in
        *.local|*.lan|*.internal|*.intranet|*.home|*.home.arpa|*.localhost|*.corp|*.private) return 0 ;;
    esac
    return 1
}

ZUSATZ=""            # alle gültigen, in Reihenfolge, ohne Doppelte (für die CSP)
ZUSATZ_LOKAL=""      # Site-Adressen mit tls internal
ZUSATZ_WEITERE=""    # Site-Adressen mit der TLS-Wahl der Domain
DEFAULT_SNI=""
DOMAIN_KLEIN=$(echo "$DOMAIN" | tr 'A-Z' 'a-z')
for eintrag in $(echo "${ADDITIONAL_HOSTS:-}" | tr ',' ' '); do
    host=$(echo "$eintrag" | tr 'A-Z' 'a-z' | sed 's/\.$//')
    [ -n "$host" ] || continue
    if ! host_gueltig "$host"; then
        echo "[caddy] WARNING: ADDITIONAL_HOSTS: '$eintrag' ist weder IPv4-Adresse noch Hostname — ignoriert" >&2
        continue
    fi
    case " $ZUSATZ " in *" $host "*) continue ;; esac
    [ "$host" = "$DOMAIN_KLEIN" ] && continue
    ZUSATZ="${ZUSATZ:+$ZUSATZ }$host"
    if ist_lokal "$host"; then
        ZUSATZ_LOKAL="${ZUSATZ_LOKAL:+$ZUSATZ_LOKAL, }$host"
    else
        ZUSATZ_WEITERE="${ZUSATZ_WEITERE:+$ZUSATZ_WEITERE, }$host"
    fi
    # Ohne SNI (Browser bei einer IP) sucht Caddy das Zertifikat über die
    # Zieladresse — hinter Dockers Port-Mapping die des Containers.
    if [ -z "$DEFAULT_SNI" ] && ist_ip "$host"; then
        DEFAULT_SNI="$host"
    fi
done

# Content-Security-Policy. Report-Only by default (safe); CSP_ENFORCE=true enforces.
CSP_VALUE="default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; worker-src 'self' blob:; font-src 'self' data:; connect-src 'self' https://nominatim.openstreetmap.org https://photon.komoot.io ws://$DOMAIN wss://$DOMAIN"
for host in $ZUSATZ; do
    CSP_VALUE="$CSP_VALUE ws://$host wss://$host"
done
if [ "${CSP_ENFORCE:-false}" = "true" ]; then
    CSP_HEADER="Content-Security-Policy"
else
    CSP_HEADER="Content-Security-Policy-Report-Only"
fi

# Inhalt eines Site-Blocks — für die Domain und jeden Block weiterer Namen gleich.
site_inhalt() {
cat << CADDYEOF
    # ── Security headers (ISO 27001 A.8.26) ──────────────────────────────
    # The Content-Security-Policy ships in Report-Only mode by default so it
    # cannot break the map UI; set CSP_ENFORCE=true to enforce it once verified.
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        X-Content-Type-Options "nosniff"
        X-Frame-Options "SAMEORIGIN"
        Referrer-Policy "strict-origin-when-cross-origin"
        Permissions-Policy "geolocation=(self), microphone=(), camera=()"
        $CSP_HEADER "$CSP_VALUE"
        -Server
    }

    # SSE endpoint — must flush every chunk immediately, no buffering
    handle /api/admin/update-log {
        reverse_proxy backend:$BACKEND_PORT {
            flush_interval -1
        }
    }
    handle /api/* {
        reverse_proxy backend:$BACKEND_PORT
    }
    # MCP-Endpunkt. Streamable HTTP kann mit einem SSE-Stream antworten, darf
    # also nicht gepuffert werden. Immer geroutet, auch bei MCP_ENABLED=false —
    # das Backend antwortet dann mit 404, und ein späteres Einschalten braucht
    # keine Proxy-Änderung.
    handle /mcp {
        reverse_proxy backend:$BACKEND_PORT {
            flush_interval -1
        }
    }
    # OAuth-Discovery und -Endpunkte des MCP-Servers. RFC 9728 verlangt die
    # Metadaten an der Wurzel der Site, sie können nicht unter /api/ liegen.
    handle /.well-known/oauth-* {
        reverse_proxy backend:$BACKEND_PORT
    }
    handle /authorize {
        reverse_proxy backend:$BACKEND_PORT
    }
    handle /token {
        reverse_proxy backend:$BACKEND_PORT
    }
    handle /register {
        reverse_proxy backend:$BACKEND_PORT
    }
    handle /revoke {
        reverse_proxy backend:$BACKEND_PORT
    }
    handle /ws/* {
        reverse_proxy backend:$BACKEND_PORT {
            flush_interval -1
        }
    }
    handle {
        reverse_proxy frontend:$FRONTEND_PORT
    }
CADDYEOF
}

# Zieladressen weiterer Namen, die nicht lokal sind, folgen der TLS-Wahl der
# Domain; bei einer IP als Domain (reines HTTP) gilt für sie Let's Encrypt.
TLS_WEITERE="$TLS_DIRECTIVE"

{
cat << CADDYEOF
{
    admin 0.0.0.0:2019
    email $ACME_EMAIL
${DEFAULT_SNI:+    default_sni $DEFAULT_SNI
}}

$SITE_ADDRESS {
    $TLS_DIRECTIVE

CADDYEOF
site_inhalt
echo "}"
if [ -n "$ZUSATZ" ]; then
    echo ""
    echo "# ADDITIONAL_HOSTS: $ZUSATZ"
fi
if [ -n "$ZUSATZ_WEITERE" ]; then
    printf '\n%s {\n    %s\n\n' "$ZUSATZ_WEITERE" "$TLS_WEITERE"
    site_inhalt
    echo "}"
fi
if [ -n "$ZUSATZ_LOKAL" ]; then
    printf '\n%s {\n    tls internal\n\n' "$ZUSATZ_LOKAL"
    site_inhalt
    echo "}"
fi
} > /tmp/Caddyfile

[ -n "$ZUSATZ" ] && echo "[caddy] Weitere Namen: $ZUSATZ"

echo "[caddy] Starting with domain: $DOMAIN (env-var mode)"
exec caddy run --config /tmp/Caddyfile --adapter caddyfile
