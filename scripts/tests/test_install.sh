#!/usr/bin/env bash
# Prueft scripts/install.sh ohne Docker, ohne Netz und ohne Rueckfragen.
#
# Teil 1 laedt den Installer als Bibliothek (CONVOYPLAN_INSTALL_LIB=1) und prueft
# die Entscheidungen einzeln: Optionen, Eingabepruefungen, Regionen, die
# Schwellen der Vorabpruefung, den Stand der Stack-Dateien und die .env.
#
# Teil 2 faehrt eine ganze Installation mit --yes gegen Attrappen fuer docker,
# curl und sudo im PATH: Was landet auf der Platte, von welchem Stand kommen die
# Dateien, und bricht der Installer ab, wenn der Stack nicht startet — statt wie
# frueher „ConvoyPlan wurde gestartet!" zu melden.
#
# Die Variablen in Teil 1 liest die geladene Bibliothek (_env_schreiben, _release_ref).
# shellcheck disable=SC2034
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
INSTALL="$(cd "$HERE/.." && pwd)/install.sh"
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
ja()   { if "$@"; then echo ja; else echo nein; fi; }

# Nicht unter /tmp: Die Pfadregel für Sicherungen (_sicherungsziel_grund) lehnt /tmp ab,
# und die Installationen hier legen ihre Sicherungen unter <Installation>/backups.
BASIS="$(mktemp -d "${HOME:-$HERE}/.convoyplan-test-install.XXXXXX")"
export TMPDIR="$BASIS"
TMP="$(mktemp -d)"
trap 'rm -rf "$BASIS"' EXIT

# ── Teil 1: Bausteine ───────────────────────────────────────────────────────
# In einer Subshell, damit die Funktionen nicht in Teil 2 hineinreichen.
(
    set +e
    # shellcheck source=../install.sh
    CONVOYPLAN_INSTALL_LIB=1 . "$INSTALL"
    set +e +u

    # Backup-Pfade beim Update
    UT="$(mktemp -d)"; mkdir -p "$UT/i"; : > "$UT/i/.env"
    printf '[Service]\nEnvironment="BACKUP_DIR=/srv/unit"\n' > "$UT/unit"
    CONVOYPLAN_UNIT_DATEI="$UT/unit"
    _backup_pfade_bei_update "$UT/i" 1 0
    check "Update mit Timer: Ziel aus der Unit" "$(grep '^SICHERUNG_ZIEL=' "$UT/i/.env")" SICHERUNG_ZIEL=/srv/unit
    check "Update mit Timer: Installation" "$(grep -c "^SICHERUNG_INSTALLATION=$UT/i\$" "$UT/i/.env")" 1
    echo "SICHERUNG_ZIEL=/srv/env" > "$UT/i/.env"
    _backup_pfade_bei_update "$UT/i" 1 0
    check "Update mit Timer: .env vor Unit" "$(grep '^SICHERUNG_ZIEL=' "$UT/i/.env")" SICHERUNG_ZIEL=/srv/env
    : > "$UT/i/.env"
    _backup_pfade_bei_update "$UT/i" 0 0
    check "Update ohne Timer und Wunsch: nichts" "$(wc -c < "$UT/i/.env" | tr -d ' ')" 0
    # Ohne Ziel in .env und Unit: <Installation>/backups
    : > "$UT/i/.env"; : > "$UT/unit"
    _backup_pfade_bei_update "$UT/i" 1 0
    check "Update mit Timer ohne Ziel: <Installation>/backups" \
        "$(grep '^SICHERUNG_ZIEL=' "$UT/i/.env")" "SICHERUNG_ZIEL=$UT/i/backups"
    # Wunsch (--backup) ohne Timer: --backup-dir vor vorhandener .env
    echo "SICHERUNG_ZIEL=/srv/env" > "$UT/i/.env"
    OPT_BACKUP_DIR=/srv/opt _backup_pfade_bei_update "$UT/i" 0 1
    check "Update mit Wunsch: --backup-dir vor .env" "$(grep '^SICHERUNG_ZIEL=' "$UT/i/.env")" SICHERUNG_ZIEL=/srv/opt
    echo "SICHERUNG_ZIEL=/srv/env" > "$UT/i/.env"
    _backup_pfade_bei_update "$UT/i" 0 1
    check "Update mit Wunsch ohne --backup-dir: .env" "$(grep '^SICHERUNG_ZIEL=' "$UT/i/.env")" SICHERUNG_ZIEL=/srv/env
    # Unit einer alten Installation mit Leerzeichen im Ziel: Warnung, weiter, nichts geschrieben
    : > "$UT/i/.env"
    printf '[Service]\nEnvironment="BACKUP_DIR=/srv/mit leer"\n' > "$UT/unit"
    aus="$(_backup_pfade_bei_update "$UT/i" 1 0 2>&1)"; rc=$?
    check "Unit-Ziel mit Leerzeichen: kein Abbruch" "$rc" 0
    check "Unit-Ziel mit Leerzeichen: Warnung" "$(printf '%s' "$aus" | grep -c 'WARNUNG')" 1
    check "Unit-Ziel mit Leerzeichen: keine Schluessel" "$(grep -c 'SICHERUNG_' "$UT/i/.env")" 0
    # Ziel gleich Installation: zwei Mounts auf denselben Pfad startet Compose nicht
    : > "$UT/i/.env"
    aus="$(_backup_pfade_in_env "$UT/i" "$UT/i/" 2>&1)"; rc=$?
    check "Ziel = Installation: kein Abbruch" "$rc" 0
    check "Ziel = Installation: Warnung" "$(printf '%s' "$aus" | grep -c 'WARNUNG')" 1
    check "Ziel = Installation: keine Schluessel" "$(grep -c 'SICHERUNG_' "$UT/i/.env")" 0
    # Aufbewahrung: Portal-Laeufe lesen sie aus der .env (der Timer aus der Unit)
    : > "$UT/i/.env"
    _backup_pfade_in_env "$UT/i" /srv/b
    check "Aufbewahrung in .env (wie die Unit)" "$(grep '^BACKUP_RETENTION_DAYS=' "$UT/i/.env")" BACKUP_RETENTION_DAYS=14
    printf 'BACKUP_RETENTION_DAYS=30\n' > "$UT/i/.env"
    _backup_pfade_in_env "$UT/i" /srv/b
    check "Aufbewahrung: vorhandener Wert bleibt" "$(grep '^BACKUP_RETENTION_DAYS=' "$UT/i/.env")" BACKUP_RETENTION_DAYS=30
    # Zeitplan beim Updater: Marke und Uhrzeit, vorhandene Uhrzeit bleibt
    : > "$UT/i/.env"
    _backup_pfade_in_env "$UT/i" /srv/b
    check "Zeitplan: BACKUP_ZEITPLAN=updater" "$(grep '^BACKUP_ZEITPLAN=' "$UT/i/.env")" BACKUP_ZEITPLAN=updater
    check "Zeitplan: Uhrzeit 03:15" "$(grep '^BACKUP_UHRZEIT=' "$UT/i/.env")" BACKUP_UHRZEIT=03:15
    printf 'BACKUP_UHRZEIT=05:00\nBACKUP_ZEITPLAN=timer\n' > "$UT/i/.env"
    _backup_pfade_in_env "$UT/i" /srv/b
    check "Zeitplan: vorhandene Uhrzeit bleibt" "$(grep '^BACKUP_UHRZEIT=' "$UT/i/.env")" BACKUP_UHRZEIT=05:00
    check "Zeitplan: Marke wird gesetzt" "$(grep -c '^BACKUP_ZEITPLAN=updater$' "$UT/i/.env")" 1
    # Pfadregel: Ziel unter /tmp, /var/tmp, /lib64 oder /var selbst wird nicht eingetragen
    for p in /tmp/sich /var/tmp/sich /lib64/x /var /etc/b "$UT/i/daten"; do
        : > "$UT/i/.env"
        aus="$(_backup_pfade_in_env "$UT/i" "$p" 2>&1)"; rc=$?
        check "Pfadregel $p: kein Abbruch, Warnung" "$rc$(printf '%s' "$aus" | grep -c 'WARNUNG')" 01
        check "Pfadregel $p: keine Schluessel" "$(grep -c 'SICHERUNG_' "$UT/i/.env")" 0
    done
    : > "$UT/i/.env"
    _backup_pfade_in_env "$UT/i" /var/backups/convoyplan
    check "Pfadregel: /var/backups/convoyplan erlaubt" "$(grep '^SICHERUNG_ZIEL=' "$UT/i/.env")" SICHERUNG_ZIEL=/var/backups/convoyplan
    rm -rf "$UT"; unset CONVOYPLAN_UNIT_DATEI

    # Backup-Unit: Exit 75 (läuft schon, z. B. aus dem Portal) ist kein Fehlschlag
    UT="$(mktemp -d)"; mkdir -p "$UT/i"; : > "$UT/i/.env"
    _backup_unit /opt/convoyplan /srv/sich > "$UT/unit"
    check "Backup-Unit: Exit 75 gilt als Erfolg" "$(grep -c '^SuccessExitStatus=75$' "$UT/unit")" 1
    check "Backup-Unit: ExecStart" "$(grep '^ExecStart=' "$UT/unit")" 'ExecStart="/opt/convoyplan/scripts/backup.sh"'
    CONVOYPLAN_UNIT_DATEI="$UT/unit"
    _backup_pfade_bei_update "$UT/i" 1 0
    check "Backup-Unit: Ziel liest das Update wieder" "$(grep '^SICHERUNG_ZIEL=' "$UT/i/.env")" SICHERUNG_ZIEL=/srv/sich
    rm -rf "$UT"; unset CONVOYPLAN_UNIT_DATEI

    # Backup-Unit: ein Lauf samt Kopie außer Haus darf nicht von systemd abgebrochen werden
    BACKUP_AUFBEWAHRUNG_TAGE=14
    unit_text="$(_backup_unit /opt/cp /srv/b)"
    check "Unit: TimeoutStartSec=infinity" "$(printf '%s\n' "$unit_text" | grep -c '^TimeoutStartSec=infinity$')" 1
    check "Unit: ExecStart unveraendert" "$(printf '%s\n' "$unit_text" | grep -c '^ExecStart="/opt/cp/scripts/backup.sh"$')" 1
    check "Unit: Ausloeser timer" "$(printf '%s\n' "$unit_text" | grep -c '^Environment="BACKUP_AUSLOESER=timer"$')" 1
    check "Unit: Ziel" "$(printf '%s\n' "$unit_text" | grep -c '^Environment="BACKUP_DIR=/srv/b"$')" 1

    # Kopie außer Haus nicht ladbar: im Release noch nicht (HTTP-Fehler, curl 22) ist ein
    # Hinweis ohne FEHLER-Zeile; ein Netzfehler ist eine WARNUNG mit „erneut ausführen“.
    mkdir -p "$TMP/dl"
    curl() { case "$*" in *offsite*) return 22 ;; *) for a; do [ "$p" = -o ] && printf 'x\n' > "$a"; p="$a"; done; return 0 ;; esac; }
    ausgabe="$(_stack_dateien_holen "$TMP/dl" v1 2>&1)"
    check "Download: offsite fehlt im Release → Hinweis" "$(printf '%s\n' "$ausgabe" | grep -c 'Hinweis: scripts/offsite.sh gibt es in v1 noch nicht')" 1
    check "Download: offsite fehlt im Release → keine FEHLER-Zeile" "$(printf '%s\n' "$ausgabe" | grep -c 'FEHLER')" 0
    curl() { case "$*" in *offsite.sh*) return 6 ;; *offsite*) return 22 ;; *) for a; do [ "$p" = -o ] && printf 'x\n' > "$a"; p="$a"; done; return 0 ;; esac; }
    ausgabe="$(_stack_dateien_holen "$TMP/dl" v1 2>&1)"
    check "Download: Netzfehler bei offsite.sh → WARNUNG statt Hinweis" \
        "$(printf '%s\n' "$ausgabe" | grep -c 'WARNUNG: scripts/offsite.sh konnte nicht geladen werden (Netz?)')" 1
    check "Download: Netzfehler sagt nicht „noch nicht im Release“" \
        "$(printf '%s\n' "$ausgabe" | grep -c 'offsite.sh gibt es in')" 0
    check "Download: backup.sh trotzdem geladen" "$(ja test -x "$TMP/dl/scripts/backup.sh")" ja
    unset -f curl

    # Hinweis auf die Einrichtung der Kopie außer Haus: nur Hinweis, nie eine Frage
    mkdir -p "$TMP/h/scripts"; : > "$TMP/h/scripts/offsite-einrichten.sh"; chmod +x "$TMP/h/scripts/offsite-einrichten.sh"
    check "Hinweis Kopie außer Haus mit Skript" \
        "$(_hinweis_offsite "$TMP/h" </dev/null)" "  Kopie außer Haus einrichten: $TMP/h/scripts/offsite-einrichten.sh"

    # Optionen
    _optionen_lesen --yes --domain convoy.example.org --email it@example.org \
        --region bayern --tls internal --no-backup --https-port 8443
    check "Optionen: --yes"        "$OPT_YES" 1
    check "Optionen: --domain"     "$OPT_DOMAIN" convoy.example.org
    check "Optionen: --tls"        "$OPT_TLS" internal
    check "Optionen: --no-backup"  "$OPT_BACKUP" 0
    check "Optionen: --https-port" "$OPT_HTTPS_PORT" 8443
    check "Optionen: unbekannte Option" "$(_optionen_lesen --frobnicate 2>/dev/null; echo $?)" 2
    check "Optionen: Wert fehlt"   "$(_optionen_lesen --domain 2>/dev/null; echo $?)" 2
    check "Optionen: --tls custom gibt es im Installer nicht" \
        "$(_optionen_lesen --tls custom 2>/dev/null; echo $?)" 2
    OPT_YES=""; OPT_BACKUP=""
    CONVOYPLAN_YES=true; OPT_YES=true; _optionen_lesen
    check "Optionen: CONVOYPLAN_YES=true zaehlt als ja" "$OPT_YES" 1
    _optionen_lesen --no-hosts
    check "Optionen: --no-hosts"   "$OPT_HOSTS" 0
    _optionen_lesen --hosts
    check "Optionen: --hosts"      "$OPT_HOSTS" 1
    OPT_HOSTS=nein; _optionen_lesen
    check "Optionen: CONVOYPLAN_HOSTS=nein zaehlt als 0" "$OPT_HOSTS" 0
    OPT_HOSTS=""

    # Eigene Overpass-Instanz
    _optionen_lesen --overpass --no-overpass-fallback
    check "Optionen: --overpass" "$OPT_OVERPASS" 1
    check "Optionen: --no-overpass-fallback" "$OPT_OVERPASS_FALLBACK" 0
    OPT_OVERPASS=ja; OPT_OVERPASS_FALLBACK=true; _optionen_lesen
    check "Optionen: CONVOYPLAN_OVERPASS=ja zaehlt als 1" "$OPT_OVERPASS" 1
    check "Optionen: CONVOYPLAN_OVERPASS_FALLBACK=true zaehlt als 1" "$OPT_OVERPASS_FALLBACK" 1
    OPT_OVERPASS=""; OPT_OVERPASS_FALLBACK=""
    OP="$(mktemp -d)"
    check "Overpass vorher: ohne .env aus" "$(_overpass_vorher "$OP/.env")" "0 0"
    printf 'OVERPASS_LOCAL="true"\nOVERPASS_URLS="http://overpass/api/interpreter,https://overpass-api.de/api/interpreter"\n' > "$OP/.env"
    check "Overpass vorher: an, mit Rueckfall" "$(_overpass_vorher "$OP/.env")" "1 1"
    printf 'OVERPASS_LOCAL=true\nOVERPASS_URLS=http://overpass/api/interpreter\n' > "$OP/.env"
    check "Overpass vorher: an, ohne Rueckfall" "$(_overpass_vorher "$OP/.env")" "1 0"
    OPT_YES=1
    _overpass_waehlen 1 1 </dev/null
    check "Overpass --yes: bisheriger Wert bleibt" "$OVERPASS_AN $OVERPASS_RUECKFALL" "1 1"
    _overpass_waehlen 0 0 </dev/null
    check "Overpass --yes: Standard aus" "$OVERPASS_AN $OVERPASS_RUECKFALL" "0 0"
    OPT_OVERPASS=1; _overpass_waehlen 0 0 </dev/null
    check "Overpass --overpass: an, Rueckfall Standard nein" "$OVERPASS_AN $OVERPASS_RUECKFALL" "1 0"
    OPT_OVERPASS_FALLBACK=1; _overpass_waehlen 0 0 </dev/null
    check "Overpass --overpass-fallback" "$OVERPASS_AN $OVERPASS_RUECKFALL" "1 1"
    OPT_OVERPASS=0; _overpass_waehlen 1 1 </dev/null
    check "Overpass --no-overpass: aus, ohne Rueckfall" "$OVERPASS_AN $OVERPASS_RUECKFALL" "0 0"
    OPT_OVERPASS=""; OPT_OVERPASS_FALLBACK=""; OPT_YES=""

    printf 'DOMAIN=x\n' > "$OP/.env"; chmod 600 "$OP/.env"
    printf 'services:\n  db:\n    image: x\n' > "$OP/docker-compose.yml"
    _overpass_env "$OP" 1 0 > "$OP/aus"
    check "Overpass: alte Compose-Datei schreibt nichts" "$(grep -c '^OVERPASS_' "$OP/.env")" 0
    check "Overpass: alte Compose-Datei sagt warum" "$(grep -c 'nächsten Release' "$OP/aus")" 1
    printf 'services:\n  db:\n    image: x\n  overpass:\n    image: y\n' > "$OP/docker-compose.yml"
    _overpass_env "$OP" 1 0 >/dev/null
    check "Overpass an: OVERPASS_LOCAL" "$(grep '^OVERPASS_LOCAL=' "$OP/.env")" 'OVERPASS_LOCAL="true"'
    check "Overpass an: nur die eigene URL" "$(grep '^OVERPASS_URLS=' "$OP/.env")" \
        'OVERPASS_URLS="http://overpass/api/interpreter"'
    _overpass_env "$OP" 1 1 >/dev/null
    check "Overpass mit Rueckfall: beide URLs" "$(grep '^OVERPASS_URLS=' "$OP/.env")" \
        'OVERPASS_URLS="http://overpass/api/interpreter,https://overpass-api.de/api/interpreter"'
    check "Overpass: .env bleibt 600" "$(stat -c %a "$OP/.env" 2>/dev/null || stat -f %Lp "$OP/.env")" 600
    check "Overpass: andere Zeilen bleiben" "$(grep -c '^DOMAIN=x$' "$OP/.env")" 1
    _overpass_env "$OP" 0 0 >/dev/null
    check "Overpass aus: beide Zeilen weg" "$(grep -c '^OVERPASS_' "$OP/.env")" 0
    printf 'OVERPASS_URLS=https://eigener.example/api/interpreter\n' >> "$OP/.env"
    _overpass_env "$OP" 0 0 >/dev/null
    check "Overpass aus: fremde OVERPASS_URLS bleibt" "$(grep -c '^OVERPASS_URLS=https://eigener' "$OP/.env")" 1

    # Weitere Namen (ADDITIONAL_HOSTS)
    _optionen_lesen --additional-hosts "192.168.1.10, convoyplan.local"
    check "Optionen: --additional-hosts" "$OPT_ZUSATZ" "192.168.1.10, convoyplan.local"
    check "Optionen: --additional-hosts gilt als angegeben" "$OPT_ZUSATZ_GESETZT" 1
    OPT_ZUSATZ=x; _optionen_lesen --additional-hosts ""
    check "Optionen: --additional-hosts \"\" leert" "$OPT_ZUSATZ" ""
    check "Optionen: leer gilt trotzdem als angegeben" "$OPT_ZUSATZ_GESETZT" 1
    OPT_ZUSATZ=""; OPT_ZUSATZ_GESETZT=""
    check "Zusatznamen: normalisiert, klein, ohne Doppelte" \
        "$(_zusatz_hosts_normalisieren '192.168.1.10 ConvoyPlan.LOCAL,convoyplan.local, alias.example.org.')" \
        "192.168.1.10, convoyplan.local, alias.example.org"
    check "Zusatznamen: leer bleibt leer" "$(_zusatz_hosts_normalisieren '')" ""
    check "Zusatznamen: '-' heisst keine (wie install.ps1)" "$(_zusatz_hosts_normalisieren '-')" ""
    check "Zusatznamen: Unterstrich abgelehnt" "$(ja _zusatz_hosts_normalisieren 'bad_host')" nein
    check "Zusatznamen: Oktett ueber 255 abgelehnt" "$(ja _zusatz_hosts_normalisieren '192.168.1.300')" nein
    check "Zusatznamen: drei Oktette abgelehnt" "$(ja _zusatz_hosts_normalisieren '10.0.5')" nein
    check "Zusatznamen: Schema abgelehnt" "$(ja _zusatz_hosts_normalisieren 'https://x.de')" nein
    check "Zusatznamen: Anfuehrungszeichen abgelehnt" "$(ja _zusatz_hosts_normalisieren 'a.de"')" nein

    # hosts-Datei
    H="$TMP/hosts"
    printf '127.0.0.1\tlocalhost\n# 127.0.0.1 alt.intern\n10.0.0.5 nas.intern Convoy.Intern\n' > "$H"
    check "hosts: vorhandener Name, Gross/klein egal" "$(ja _hosts_hat "$H" convoy.intern)" ja
    check "hosts: auskommentiert zaehlt nicht" "$(ja _hosts_hat "$H" alt.intern)" nein
    check "hosts: Teilname zaehlt nicht"  "$(ja _hosts_hat "$H" intern)" nein
    check "hosts: fehlende Datei"         "$(ja _hosts_hat "$TMP/gibtsnicht" x.intern)" nein
    printf '127.0.0.1 localhost' > "$H"            # ohne Zeilenende
    _hosts_eintragen "$H" convoyplan.local
    _hosts_eintragen "$H" convoyplan.local
    check "hosts: Eintrag genau einmal" "$(grep -c 'convoyplan.local' "$H")" 1
    check "hosts: klebt nicht an der letzten Zeile" "$(sed -n 1p "$H")" "127.0.0.1 localhost"
    check "hosts: Eintrag auf 127.0.0.1" "$(awk '/convoyplan.local/ {print $1}' "$H")" 127.0.0.1

    HOSTS_DATEI="$TMP/hosts-leer"; : > "$HOSTS_DATEI"
    _domain_loest_auf() { return 1; }
    check "hosts noetig: interne CA, loest nicht auf" "$(ja _hosts_noetig convoy.intern internal)" ja
    check "hosts noetig: nicht bei Let's Encrypt"     "$(ja _hosts_noetig convoy.intern letsencrypt)" nein
    check "hosts noetig: nicht bei IP"                "$(ja _hosts_noetig 10.0.0.5 internal)" nein
    check "hosts noetig: nicht bei localhost"         "$(ja _hosts_noetig localhost internal)" nein
    _domain_loest_auf() { return 0; }
    check "hosts noetig: DNS wird nie uebersteuert"   "$(ja _hosts_noetig convoy.intern internal)" nein
    _domain_loest_auf() { return 1; }
    OPT_YES=1; OPT_HOSTS=0
    _hosts_einrichten convoy.intern internal >/dev/null </dev/null
    check "hosts: --no-hosts schreibt nichts" "$(grep -c convoy.intern "$HOSTS_DATEI")" 0
    OPT_HOSTS=""
    _hosts_einrichten convoy.intern internal >/dev/null </dev/null
    check "hosts: --yes traegt ohne Rueckfrage ein" "$(grep -c convoy.intern "$HOSTS_DATEI")" 1
    OPT_YES=""
    unset -f _domain_loest_auf

    # Domain
    check "Domain: normal"          "$(ja _domain_gueltig convoy.example.org)" ja
    check "Domain: localhost"       "$(ja _domain_gueltig localhost)" ja
    check "Domain: IP"              "$(ja _domain_gueltig 192.168.1.10)" ja
    check "Domain: Leerzeichen"     "$(ja _domain_gueltig 'a b.de')" nein
    check "Domain: Schema"          "$(ja _domain_gueltig https://a.de)" nein
    check "Domain: Punkt am Ende"   "$(ja _domain_gueltig a.de.)" nein
    check "Domain: Strichpunkt (Caddyfile-Injektion)" "$(ja _domain_gueltig 'a.de;x')" nein
    check "Domain: leer"            "$(ja _domain_gueltig '')" nein
    check "IP erkannt"              "$(ja _ist_ip 10.0.0.1)" ja
    check "Name ist keine IP"       "$(ja _ist_ip convoy.example.org)" nein

    # E-Mail
    check "E-Mail: normal"          "$(ja _email_gueltig it@example.org)" ja
    check "E-Mail: ohne Domain"     "$(ja _email_gueltig it@)" nein
    check "E-Mail: Dollar"          "$(ja _email_gueltig 'i$t@example.org')" nein

    # Datenbankpasswort: steht in DATABASE_URL und ungequotet in der .env
    check "DB-Passwort: erzeugtes ist gueltig" "$(ja _db_passwort_gueltig "$(_db_passwort_erzeugen)")" ja
    check "DB-Passwort: @ bricht die URL"      "$(ja _db_passwort_gueltig 'geheim@geheim123')" nein
    check "DB-Passwort: \$ bricht Compose"     "$(ja _db_passwort_gueltig 'geheim$geheim123')" nein
    check "DB-Passwort: # bricht die .env"     "$(ja _db_passwort_gueltig 'geheim#geheim123')" nein
    check "DB-Passwort: zu kurz"               "$(ja _db_passwort_gueltig 'kurz')" nein
    check "DB-Passwort: erlaubte Zeichen"      "$(ja _db_passwort_gueltig 'Ab3.Cd_ef~gh-ij')" ja

    check "Lizenz: leer erlaubt"     "$(ja _lizenz_gueltig '')" ja
    check "Lizenz: base64url"        "$(ja _lizenz_gueltig 'eyJ2IjoyfQ.c2lnbmF0dXJl')" ja
    check "Lizenz: Leerzeichen"      "$(ja _lizenz_gueltig 'eyJ 2')" nein
    check "Port: 443"                "$(ja _port_gueltig 443)" ja
    check "Port: 70000"              "$(ja _port_gueltig 70000)" nein

    # Regionen
    _region_aufloesen bayern
    check "Region bayern: Datei"     "$OSM_FILE" bayern-latest.osm.pbf
    check "Region bayern: Heap"      "$XMX_GB" 3
    _region_aufloesen 1
    check "Region 1 = DACH"          "$OSM_FILE" dach-latest.osm.pbf
    _region_aufloesen "https://download.geofabrik.de/europe/austria/austria-latest.osm.pbf"
    check "Region aus URL: Datei"    "$OSM_FILE" austria-latest.osm.pbf
    check "Region: http abgelehnt"   "$(ja _region_aufloesen http://download.geofabrik.de/x/x-latest.osm.pbf)" nein
    check "Region: Unsinn abgelehnt" "$(ja _region_aufloesen mars)" nein
    check "Region: URL mit Sonderzeichen abgelehnt" \
        "$(ja _region_aufloesen 'https://a.de/$(id).osm.pbf')" nein
    check "Heap aus JAVA_OPTS (g)"   "$(_xmx_gb_aus '-Xmx6g -Xms1g')" 6
    check "Heap aus JAVA_OPTS (m)"   "$(_xmx_gb_aus '-Xmx3072m')" 3
    check "Heap ohne Angabe"         "$(_xmx_gb_aus '')" 4

    # Vorabpruefung — RAM_MB FREI_MB XMX PLATTE PORTS DNS ARCH
    check "Vorab: alles gut" "$(_preflight_bewerten 16384 102400 8 30 '' ok x86_64)" ""
    check "Vorab: RAM unter Heap ist ein Fehler" \
        "$(_preflight_bewerten 4096 102400 8 30 '' ok x86_64 | cut -c1-6)" FEHLER
    check "Vorab: RAM knapp ist eine Warnung" \
        "$(_preflight_bewerten 9216 102400 8 30 '' ok x86_64 | cut -c1-7)" WARNUNG
    check "Vorab: Platte unter der Haelfte ist ein Fehler" \
        "$(_preflight_bewerten 16384 10240 8 30 '' ok x86_64 | cut -c1-6)" FEHLER
    check "Vorab: belegte Ports je ein Fehler" \
        "$(_preflight_bewerten 16384 102400 8 30 '80 443' ok x86_64 | grep -c '^FEHLER: Port')" 2
    check "Vorab: Domain loest nicht auf" \
        "$(_preflight_bewerten 16384 102400 8 30 '' fehlt x86_64 | grep -c 'tls internal')" 1
    check "Vorab: arm64 warnt" \
        "$(_preflight_bewerten 16384 102400 8 30 '' ok aarch64 | grep -c 'amd64')" 1
    check "Vorab: unbekannte Werte (0) pruefen nichts" "$(_preflight_bewerten 0 0 8 30 '' - '')" ""

    # Stand der Stack-Dateien
    curl() { echo '{"url": "x", "tag_name": "v2026.12.1", "name": "y"}'; }
    check "Ref: letztes Release"     "$(_release_ref 2>/dev/null)" v2026.12.1
    curl() { return 22; }
    check "Ref: GitHub weg -> main"  "$(_release_ref 2>/dev/null)" main
    curl() { echo '{"tag_name": "v1; rm -rf /"}'; }
    check "Ref: seltsamer Tag -> main" "$(_release_ref 2>/dev/null)" main
    OPT_REF=nightly-test
    check "Ref: --ref gewinnt"       "$(_release_ref 2>/dev/null)" nightly-test
    unset -f curl; OPT_REF=""

    # .env
    INSTALL_DIR=/opt/convoyplan DB_PASSWORD=abcdefabcdef123 JWT_SECRET=j DOMAIN=convoy.example.org
    ACME_EMAIL=it@example.org HTTP_PORT=80 HTTPS_PORT=443 OSM_URL=u OSM_FILE=f
    JAVA_OPTS="-Xmx3g -Xms512m" INSTANCE_MODE=selfhost TLS_MODE=internal LICENSE_KEY="" GITHUB_TOKEN=""
    _env_schreiben "$TMP/env1"
    check ".env: Rechte 600" "$(stat -c %a "$TMP/env1" 2>/dev/null || stat -f %Lp "$TMP/env1")" 600
    check ".env: interne CA" "$(grep -c '^CADDY_TLS_MODE=internal$' "$TMP/env1")" 1
    check ".env: JAVA_OPTS gequotet" "$(grep '^JAVA_OPTS=' "$TMP/env1")" 'JAVA_OPTS="-Xmx3g -Xms512m"'
    check ".env: kein LICENSE_KEY ohne Schluessel" "$(grep -c '^LICENSE_KEY=' "$TMP/env1")" 0
    check ".env: ohne Zusatznamen keine ADDITIONAL_HOSTS" "$(grep -c '^ADDITIONAL_HOSTS=' "$TMP/env1")" 0
    ZUSATZ_HOSTS="192.168.1.10, convoyplan.local"
    _env_schreiben "$TMP/env3"
    check ".env: ADDITIONAL_HOSTS gequotet" "$(grep '^ADDITIONAL_HOSTS=' "$TMP/env3")" \
        'ADDITIONAL_HOSTS="192.168.1.10, convoyplan.local"'
    ZUSATZ_HOSTS=""
    _env_zeile_setzen "$TMP/env3" ADDITIONAL_HOSTS "10.0.0.5"
    check ".env setzen: ersetzt statt doppelt" "$(grep -c '^ADDITIONAL_HOSTS=' "$TMP/env3")" 1
    check ".env setzen: neuer Wert" "$(grep '^ADDITIONAL_HOSTS=' "$TMP/env3")" 'ADDITIONAL_HOSTS="10.0.0.5"'
    check ".env setzen: Rechte bleiben 600" "$(stat -c %a "$TMP/env3" 2>/dev/null || stat -f %Lp "$TMP/env3")" 600
    check ".env setzen: Rest bleibt" "$(grep -c '^POSTGRES_PASSWORD=' "$TMP/env3")" 1
    _env_zeile_setzen "$TMP/env3" ADDITIONAL_HOSTS ""
    check ".env setzen: leer entfernt" "$(grep -c '^ADDITIONAL_HOSTS=' "$TMP/env3")" 0
    TLS_MODE=letsencrypt LICENSE_KEY=abc.def
    _env_schreiben "$TMP/env2"
    check ".env: Let's Encrypt ohne CADDY_TLS_MODE" "$(grep -c CADDY_TLS_MODE "$TMP/env2")" 0
    check ".env: Lizenz" "$(grep '^LICENSE_KEY=' "$TMP/env2")" LICENSE_KEY=abc.def

    # Rueckfrage mit --yes: Standard nehmen oder abbrechen, nie lesen
    OPT_YES=1
    _frage "Domain" "" WERT --domain 2>/dev/null; rc=$?
    check "--yes: Pflichtwert ohne Standard bricht ab" "$rc" 1
    _frage "Verzeichnis" /opt/x WERT --dir </dev/null
    check "--yes: Standard ohne Rueckfrage" "$WERT" /opt/x
    exit "$FAILED"
) || FAILED=1

# ── Teil 2: ganze Installation gegen Attrappen ──────────────────────────────
BIN="$TMP/bin"; mkdir -p "$BIN"
PROTO="$TMP/protokoll"; : > "$PROTO"
export PROTO

# docker: beantwortet, was der Installer fragt; `up -d` scheitert, wenn
# DOCKER_UP_SCHEITERT gesetzt ist, das Backend ist dann nie gesund.
cat > "$BIN/docker" <<'EOF'
#!/usr/bin/env bash
echo "docker $*" >> "$PROTO"
case "$*" in
  "compose version"|info) exit 0 ;;
  "info --format"*) echo "" ; exit 0 ;;
  *" config --services") printf 'db\nbackend\nfrontend\ncaddy\n' ;;
  *" pull") echo " db Pulled"; echo " backend Pulled" ;;
  *" up -d") [ -n "${DOCKER_UP_SCHEITERT:-}" ] && { echo "Error: port is already allocated" >&2; exit 1; }; exit 0 ;;
  *" ps -q backend") echo backend-id ;;
  *" ps -q caddy") echo caddy-id ;;
  "inspect -f "*" backend-id") echo healthy ;;
  "inspect -f "*" caddy-id") echo running ;;
  "ps -q --filter"*|"ps -a --filter"*) ;;
  *" logs "*) echo "log-zeile" ;;
esac
exit 0
EOF
# curl: GitHub-API nennt ein Release, Raw-Dateien werden mit ihrem Pfad als
# Inhalt geschrieben — so sieht der Test, von welchem Stand jede Datei kam.
cat > "$BIN/curl" <<'EOF'
#!/usr/bin/env bash
url="" out=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift ;;
    http*) url="$1" ;;
  esac
  shift
done
echo "curl $url" >> "$PROTO"
case "$url" in
  https://api.github.com/*) echo '{"tag_name": "v2026.12.1"}' ;;
  https://raw.githubusercontent.com/*) printf '#!/bin/sh\n# %s\n' "$url" > "$out" ;;
  *) exit 22 ;;
esac
EOF
# getent: kein Name loest auf — wie eine Domain ohne DNS-Eintrag.
printf '#!/bin/sh\nexit 2\n' > "$BIN/getent"
# sudo: Optionen (-n fuer „ohne Passwort?") ueberspringen, dann ausfuehren.
printf '#!/bin/sh\nwhile [ "${1#-}" != "$1" ]; do shift; done\nexec "$@"\n' > "$BIN/sudo"
chmod +x "$BIN"/*

installieren() {
    PATH="$BIN:$PATH" HOME="$TMP/home" CONVOYPLAN_PLAIN=1 CONVOYPLAN_START_FRIST_S=10 \
        CONVOYPLAN_NO_SYSTEMD=1 CONVOYPLAN_HOSTS_DATEI="$TMP/etc-hosts" \
        bash "$INSTALL" "$@" </dev/null > "$TMP/ausgabe" 2>&1
}

ZIEL="$TMP/convoyplan"
installieren --yes --dir "$ZIEL" --domain convoy.example.org --email it@example.org \
    --region berlin --tls internal --no-backup --skip-preflight
rc=$?
check "Installation mit --yes: Exit 0" "$rc" 0
[ "$rc" -eq 0 ] || sed 's/^/       | /' "$TMP/ausgabe"
check "Installation: .env geschrieben, 600" \
    "$(stat -c %a "$ZIEL/.env" 2>/dev/null || stat -f %Lp "$ZIEL/.env")" 600
check "Installation: Domain in der .env" "$(grep '^DOMAIN=' "$ZIEL/.env")" DOMAIN=convoy.example.org
check "Installation: interne CA in der .env" "$(grep '^CADDY_TLS_MODE=' "$ZIEL/.env")" CADDY_TLS_MODE=internal
pw="$(grep '^POSTGRES_PASSWORD=' "$ZIEL/.env" | cut -d= -f2-)"
check "Installation: DB-Passwort erzeugt (48 hex)" "$(printf '%s' "$pw" | grep -cE '^[0-9a-f]{48}$')" 1
check "Installation: Compose-Datei vom Release, nicht von main" \
    "$(grep -c 'ConvoyPlan/v2026.12.1/docker-compose.yml' "$ZIEL/docker-compose.yml")" 1
check "Installation: Caddy-Entrypoint vom Release" \
    "$(grep -c 'v2026.12.1/caddy/entrypoint.sh' "$ZIEL/caddy/entrypoint.sh")" 1
check "Installation: backup.sh liegt auf dem Host" "$(ja test -x "$ZIEL/scripts/backup.sh")" ja
check "Installation: restore.sh liegt auf dem Host" "$(ja test -x "$ZIEL/scripts/restore.sh")" ja
check "Installation: offsite.sh liegt auf dem Host" "$(ja test -x "$ZIEL/scripts/offsite.sh")" ja
check "Installation: offsite-einrichten.sh liegt auf dem Host" "$(ja test -x "$ZIEL/scripts/offsite-einrichten.sh")" ja
check "Installation: offsite.sh vom Release" "$(grep -c 'v2026.12.1/scripts/offsite.sh' "$ZIEL/scripts/offsite.sh")" 1
check "Installation: Hinweis Kopie außer Haus" \
    "$(grep -cF "Kopie außer Haus einrichten: $ZIEL/scripts/offsite-einrichten.sh" "$TMP/ausgabe")" 1
check "Installation: nichts von main geladen" "$(grep -c '/main/' "$PROTO")" 0
check "Installation: Hinweis auf die Wurzel der internen CA" \
    "$(grep -c 'pki/authorities/local/root.crt' "$TMP/ausgabe")" 1
check "Installation: Setup-Adresse genannt" \
    "$(grep -c 'https://convoy.example.org/setup' "$TMP/ausgabe")" 1
# Der Befehl muss von ueberall gehen: ohne --project-directory findet Compose
# die Installation nur aus ihrem Verzeichnis heraus.
check "Installation: Logs-Befehl mit Installationsverzeichnis" \
    "$(grep -cF "docker compose --project-directory \"$ZIEL\" logs -f graphhopper" "$TMP/ausgabe")" 1
check "Installation: kein Logs-Befehl ohne Verzeichnis" \
    "$(grep -c 'docker compose logs' "$TMP/ausgabe")" 0
check "Installation: interne CA ohne DNS -> hosts-Eintrag" \
    "$(awk '$2 == "convoy.example.org" {print $1}' "$TMP/etc-hosts")" 127.0.0.1
check "Installation: ohne Option keine ADDITIONAL_HOSTS" "$(grep -c '^ADDITIONAL_HOSTS=' "$ZIEL/.env")" 0
check "Installation: ohne Option keine eigene Overpass-Instanz" "$(grep -cE '^OVERPASS_(LOCAL|URLS)=' "$ZIEL/.env")" 0

# Zweiter Lauf mit --yes: bestehende Installation wird aktualisiert, die .env
# (Passwort, Secret) bleibt.
cp "$ZIEL/.env" "$TMP/env-vorher"
: > "$PROTO"
installieren --yes --dir "$ZIEL" --no-backup
check "Update mit --yes: Exit 0" "$?" 0
check "Update: Passwort und JWT_SECRET bleiben" \
    "$(grep -E '^(POSTGRES_PASSWORD|JWT_SECRET)=' "$ZIEL/.env")" \
    "$(grep -E '^(POSTGRES_PASSWORD|JWT_SECRET)=' "$TMP/env-vorher")"
check "Update: meldet Aktualisierung" "$(grep -c 'wurde aktualisiert' "$TMP/ausgabe")" 1

# Update mit --additional-hosts: die Zeile kommt in die .env, ohne Neukonfiguration.
installieren --yes --dir "$ZIEL" --no-backup --additional-hosts "192.168.1.10 convoyplan.local"
check "Update mit --additional-hosts: Exit 0" "$?" 0
check "Update: ADDITIONAL_HOSTS in der .env" "$(grep '^ADDITIONAL_HOSTS=' "$ZIEL/.env")" \
    'ADDITIONAL_HOSTS="192.168.1.10, convoyplan.local"'
installieren --yes --dir "$ZIEL" --no-backup
check "Update ohne Option: ADDITIONAL_HOSTS bleibt" "$(grep -c '^ADDITIONAL_HOSTS=' "$ZIEL/.env")" 1
installieren --yes --dir "$ZIEL" --no-backup --additional-hosts "x_y"
check "Update mit ungueltigem Namen: Exit 2" "$?" 2
installieren --yes --dir "$ZIEL" --no-backup --additional-hosts ""
check "Update mit leerer Liste: ADDITIONAL_HOSTS entfernt" "$(grep -c '^ADDITIONAL_HOSTS=' "$ZIEL/.env")" 0

# Update mit --overpass: die Compose-Datei der Attrappe kennt den Dienst nicht
# (sie kommt vom letzten Release) — also Warnung statt einer URL ins Leere.
installieren --yes --dir "$ZIEL" --no-backup --overpass
check "Update mit --overpass, alte Compose-Datei: Exit 0" "$?" 0
check "Update mit --overpass, alte Compose-Datei: nichts geschrieben" "$(grep -c '^OVERPASS_URLS=' "$ZIEL/.env")" 0
check "Update mit --overpass, alte Compose-Datei: Hinweis" "$(grep -c 'nächsten Release' "$TMP/ausgabe")" 1

# Ohne Pflichtwerte: Abbruch mit Hinweis statt Lesefehler an /dev/tty
installieren --yes --dir "$TMP/leer" --no-backup --skip-preflight
check "--yes ohne --domain: Exit 2" "$?" 2
check "--yes ohne --domain: Hinweis auf die Option" "$(grep -c -- '--domain' "$TMP/ausgabe")" 1

# Ohne Terminal und ohne --yes: verstaendlicher Abbruch. setsid nimmt dem
# Prozess das steuernde Terminal, sonst ginge /dev/tty auf einem Entwicklerrechner auf.
if command -v setsid >/dev/null; then
    PATH="$BIN:$PATH" HOME="$TMP/home" CONVOYPLAN_NO_SYSTEMD=1 setsid bash "$INSTALL" --dir "$TMP/leer" </dev/null > "$TMP/ausgabe" 2>&1
    check "Ohne Terminal: Exit 2" "$?" 2
    check "Ohne Terminal: Hinweis auf --yes" "$(grep -c -- '--yes' "$TMP/ausgabe")" 1
fi

# Stack startet nicht: Fehler statt Erfolgsmeldung
DOCKER_UP_SCHEITERT=1 installieren --yes --dir "$TMP/kaputt" --domain convoy.example.org \
    --email it@example.org --region berlin --no-backup --skip-preflight
check "Start scheitert: Exit ungleich 0" "$([ $? -ne 0 ] && echo ja || echo nein)" ja
check "Start scheitert: keine Erfolgsmeldung" "$(grep -c 'wurde gestartet' "$TMP/ausgabe")" 0
check "Start scheitert: Hinweis auf die Logs" "$(grep -c 'logs --tail' "$TMP/ausgabe")" 1

# Backup ohne systemd: Skripte liegen da, die crontab-Zeile wird genannt
installieren --yes --dir "$TMP/mitbackup" --domain convoy.example.org --email it@example.org \
    --region berlin --backup --backup-dir "$TMP/sicherung" --skip-preflight \
    --additional-hosts "10.0.0.5,Convoy.LAN"
check "Backup ohne systemd: Exit 0" "$?" 0
check "Abschluss nennt den Deinstaller mit Verzeichnis" \
    "$(grep -c -- "uninstall.sh | bash -s -- --dir \"$TMP/mitbackup\"" "$TMP/ausgabe")" 1
check "Neuinstallation: ADDITIONAL_HOSTS normalisiert in der .env" \
    "$(grep '^ADDITIONAL_HOSTS=' "$TMP/mitbackup/.env")" 'ADDITIONAL_HOSTS="10.0.0.5, convoy.lan"'
check "Backup ohne systemd: crontab-Zeile mit Ziel" \
    "$(grep -c "BACKUP_DIR=\"$TMP/sicherung\"" "$TMP/ausgabe")" 1
check "Let's Encrypt: kein hosts-Eintrag" "$(wc -l < "$TMP/etc-hosts" | tr -d ' ')" 1
check "Backup: Zielverzeichnis 700" \
    "$(stat -c %a "$TMP/sicherung" 2>/dev/null || stat -f %Lp "$TMP/sicherung")" 700

# Backup-Pfade in der .env (absolut, genau einmal, unter den SICHERUNG_*-Namen)
ENVB="$TMP/mitbackup/.env"
check "Backup: SICHERUNG_INSTALLATION in .env" \
    "$(grep -c "^SICHERUNG_INSTALLATION=$TMP/mitbackup\$" "$ENVB")" 1
check "Backup: SICHERUNG_ZIEL in .env" "$(grep -c "^SICHERUNG_ZIEL=$TMP/sicherung\$" "$ENVB")" 1
check "Backup: Zeitplan beim Updater in .env" "$(grep -c '^BACKUP_ZEITPLAN=updater$' "$ENVB")" 1
check "Backup: alte Namen nicht in .env" "$(grep -cE '^(CONVOYPLAN_DIR|BACKUP_DIR)=' "$ENVB")" 0
installieren --yes --dir "$TMP/mitbackup" --domain convoy.example.org --email it@example.org \
    --region berlin --backup --backup-dir "$TMP/sicherung" --skip-preflight
check "Backup, zweiter Lauf: kein Duplikat" \
    "$(grep -cE '^SICHERUNG_(INSTALLATION|ZIEL)=' "$ENVB")" 2
installieren --yes --dir "$TMP/relativ" --domain convoy.example.org --email it@example.org \
    --region berlin --backup --backup-dir "rel/ziel/" --skip-preflight
check "Backup: relatives Ziel wird absolut" \
    "$(grep -c "^SICHERUNG_ZIEL=$PWD/rel/ziel\$" "$TMP/relativ/.env")" 1
rm -rf "$PWD/rel"
# Ein Pfad mit Leerzeichen taugt nicht fuer die .env, wohl aber fuer den Timer:
# Warnung, keine Schluessel (Portal: nicht eingebunden), Installation laeuft weiter.
installieren --yes --dir "$TMP/mitleer" --domain convoy.example.org --email it@example.org \
    --region berlin --backup --backup-dir "$TMP/mit leer" --skip-preflight
check "Backup: Pfad mit Leerzeichen: Exit 0" "$?" 0
check "Backup: Pfad mit Leerzeichen: Warnung" "$(grep -c 'WARNUNG: .*SICHERUNG_' "$TMP/ausgabe")" 1
check "Backup: Pfad mit Leerzeichen: keine Schluessel" "$(grep -c '^SICHERUNG_' "$TMP/mitleer/.env")" 0
# Dasselbe beim Update einer bestehenden Installation
installieren --yes --dir "$TMP/ohnebackup" --domain convoy.example.org --email it@example.org \
    --region berlin --no-backup --skip-preflight
installieren --yes --dir "$TMP/ohnebackup" --backup --backup-dir "$TMP/mit leer"
check "Update mit Leerzeichen im Ziel: Exit 0" "$?" 0
check "Update mit Leerzeichen im Ziel: Warnung" "$(grep -c 'WARNUNG: .*SICHERUNG_' "$TMP/ausgabe")" 1
check "Update mit Leerzeichen im Ziel: meldet Aktualisierung" "$(grep -c 'wurde aktualisiert' "$TMP/ausgabe")" 1
check "Update mit Leerzeichen im Ziel: keine Schluessel" "$(grep -c '^SICHERUNG_' "$TMP/ohnebackup/.env")" 0
rm -rf "$TMP/ohnebackup"
installieren --yes --dir "$TMP/ohnebackup" --domain convoy.example.org --email it@example.org \
    --region berlin --no-backup --skip-preflight
check "Kein Backup: nichts in .env" "$(grep -c SICHERUNG_ "$TMP/ohnebackup/.env")" 0
# Neu konfigurieren (Datei wird neu geschrieben) behaelt die Schluessel
DB_PASSWORD=x JWT_SECRET=y DOMAIN=d ACME_EMAIL=e HTTP_PORT=80 HTTPS_PORT=443 OSM_URL=u OSM_FILE=f \
    JAVA_OPTS=j INSTANCE_MODE=selfhost TLS_MODE=letsencrypt LICENSE_KEY="" GITHUB_TOKEN="" \
    INSTALL_DIR="$TMP/mitbackup" bash -c 'CONVOYPLAN_INSTALL_LIB=1 . "$0"; _env_schreiben "$1"' "$INSTALL" "$ENVB"
check "Neu schreiben: Schluessel bleiben" "$(grep -cE '^SICHERUNG_(INSTALLATION|ZIEL)=' "$ENVB")" 2
check "Neu schreiben: Aufbewahrung bleibt" "$(grep -c '^BACKUP_RETENTION_DAYS=14$' "$ENVB")" 1
check "Neu schreiben: Zeitplan bleibt" "$(grep -c '^BACKUP_ZEITPLAN=updater$' "$ENVB")" 1
check "Neu schreiben: Uhrzeit bleibt" "$(grep -c '^BACKUP_UHRZEIT=03:15$' "$ENVB")" 1

# Ungueltiges Datenbankpasswort aus der Umgebung
CONVOYPLAN_DB_PASSWORD='geheim@geheim123' installieren --yes --dir "$TMP/pw" \
    --domain convoy.example.org --email it@example.org --region berlin --no-backup --skip-preflight
check "DB-Passwort mit @: Exit 2" "$?" 2

if [ "$FAILED" -ne 0 ]; then
    echo "test_install.sh: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_install.sh: alle Pruefungen gruen"
