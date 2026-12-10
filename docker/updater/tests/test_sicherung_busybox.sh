#!/usr/bin/env bash
# docker/updater/tests/test_sicherung_busybox.sh
#
# Faehrt test_sicherung.sh im Basisimage des Updaters (docker:cli, Alpine, busybox)
# mit genau den Paketen aus docker/updater/Dockerfile. test_sicherung.sh allein laeuft
# mit den GNU-Werkzeugen des Hosts und saehe nicht, wenn sicherung.sh eine Option nutzt,
# die busybox nicht kennt (date -d @…, paste -sd, grep -f leer, stat -c, readlink -f …) —
# und die Hilfsskripte, die der Updater per `docker run … sh -c` in alpine ausfuehrt,
# liefen in der lokalen sh des Runners statt in busybox ash.
#
# Zwei Dinge sind Absicht:
#   - Die Pruefung laeuft als normaler Benutzer, nicht als root (wie auf dem Runner):
#     root uebergeht Rechte und liesse Schreibfehler-Faelle gelingen.
#   - python3 braucht nur die Pruefung (JSON-Behauptungen), nicht der Updater. Es wird
#     deshalb NICHT ins System installiert, sondern in ein eigenes Wurzelverzeichnis
#     (/opt/py) und per Hilfsaufruf hinter alle Werkzeuge des Images gestellt.
#
# Optional: TEST_CA_BUNDLE=<Datei> nimmt eine zusaetzliche CA ins Image auf (Netz mit
# TLS-Pruefung durch einen Proxy; auf dem Runner nicht noetig).
# Ohne Docker-Daemon: uebersprungen.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"
IMAGE="${UPDATER_BASISIMAGE:-docker:cli}"

if ! docker info >/dev/null 2>&1; then
    echo "SKIP — Docker-Daemon nicht erreichbar, Test übersprungen."
    exit 0
fi

# Pakete aus dem Dockerfile, nicht aus einer eigenen Liste: aendert sich dort etwas,
# gilt es hier mit.
PAKETE="$(sed -n 's/.*apk add --no-cache \(.*\)$/\1/p' "$REPO/docker/updater/Dockerfile" | head -n1)"
if [ -z "$PAKETE" ]; then
    echo "FAIL — keine apk-Paketliste im Dockerfile gefunden"
    exit 1
fi
echo "Basisimage $IMAGE, Pakete: $PAKETE"

ca=()
if [ -n "${TEST_CA_BUNDLE:-}" ]; then ca=(-v "$TEST_CA_BUNDLE:/ca-zusatz.crt:ro"); fi

# -i: ohne offenes stdin liest `sh -s` das Here-Document nicht.
docker run --rm -i "${ca[@]}" -v "$REPO:$REPO:ro" -e REPO="$REPO" -e PAKETE="$PAKETE" "$IMAGE" sh -s <<'INNER'
set -eu
if [ -f /ca-zusatz.crt ]; then
    cp /ca-zusatz.crt /usr/local/share/ca-certificates/zusatz.crt
    update-ca-certificates >/dev/null 2>&1
fi
# shellcheck disable=SC2086
apk add --no-cache $PAKETE >/dev/null
# python3 abseits des Systems: nur fuer die Pruefung.
mkdir -p /opt/py /testbin
apk add --root /opt/py --initdb --no-cache --keys-dir /etc/apk/keys \
    --repositories-file /etc/apk/repositories python3 py3-yaml >/dev/null
cat > /testbin/python3 <<'PY'
#!/bin/sh
LD_LIBRARY_PATH=/opt/py/usr/lib:/opt/py/lib PYTHONHOME=/opt/py/usr exec /opt/py/usr/bin/python3 "$@"
PY
chmod +x /testbin/python3
# Beleg: wirklich busybox, und die Pruefung findet python3 nur hinter den Werkzeugen.
echo "date  -> $(readlink -f "$(command -v date)")"
echo "sh    -> $(readlink -f "$(command -v sh)")"
case "$(readlink -f "$(command -v date)")" in */busybox) ;; *) echo "FAIL — date ist nicht busybox"; exit 1 ;; esac
case "$(readlink -f "$(command -v sh)")" in */busybox) ;; *) echo "FAIL — sh ist nicht busybox"; exit 1 ;; esac
# Der Updater selbst ruft python nie auf (es gibt dort keins).
if grep -v '^[[:space:]]*#' "$REPO/docker/updater/sicherung.sh" | grep -q 'python'; then
    echo "FAIL — sicherung.sh ruft python auf, das Updater-Image hat keins"; exit 1
fi
adduser -D -u 1000 pruefer
chmod 755 /opt /opt/py
rc=0
su pruefer -s /bin/sh -c "PATH=\$PATH:/testbin; export PATH; id -u | grep -qv '^0\$' && bash '$REPO/docker/updater/tests/test_sicherung.sh'" || rc=$?
exit "$rc"
INNER
