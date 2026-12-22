FROM python:3.15-slim

WORKDIR /app

# Nur die Sicherheitsaktualisierungen des Basisimages, sonst (fast) keine Pakete:
# Alle Python-Abhaengigkeiten kommen als fertige Wheels (cp314, amd64 und
# arm64), Shapely bringt sein GEOS selbst mit. Das frueher installierte
# libgdal-dev hat nie ein Import gebraucht — es zog nur die komplette
# GDAL/PROJ/HDF5/NetCDF-Kette samt Header in das Laufzeitimage, ein
# Vielfaches der eigentlichen Anwendung, jedes Byte davon Trivy-Angriffsflaeche.
#
# Einzige Ausnahme: fonts-dejavu-core. Marschbefehl, Roadbook und Systembericht
# (fpdf2) laden DejaVu aus /usr/share/fonts — das Slim-Image hat keine Schriften.
# Bis #521 kamen sie unbemerkt über libgdal-dev → fontconfig mit. Der `test`
# lässt den Bau scheitern, statt dass erst der erste PDF-Export mit 500 endet.
# Debian 13 security fixes for CVE-2026-124851 (libzstd1) and
# CVE-2026-107494/CVE-2026-124709 (OpenSSL), and CVE-2026-150246 (shadow:
# passwd, login.defs — fixed in trixie-security 1:4.17.5-0+deb13u1). Assert the
# installed versions so a stale base layer cannot silently leave the vulnerable
# library in place — and
# so the changed command busts the GHA layer cache, which otherwise keeps
# serving the old `apt-get upgrade` result as long as the base digest stands.
RUN apt-get update && apt-get upgrade -y \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libzstd1)" ge '1.5.7+dfsg-1+deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libssl3t64)" ge '3.5.10-1~deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' passwd)" ge '1:4.17.5-0+deb13u1' \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' login.defs)" ge '1:4.17.5-0+deb13u1' \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && test -f /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf \
    && test -f /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf

COPY requirements.txt .
# Upgrade the base image's baked-in setuptools (70.3.0, CVE-2025-47273 —
# path traversal in PackageIndex; also closes CVE-2026-59890, an sdist
# MANIFEST.in exclusion bypass fixed in 83.0.0) to a patched release. This
# is the copy actually importable/usable by anything in the image. See
# .trivyignore for why the scan still flags a residual finding after this.
# --only-binary=:all: macht die Wheel-Zusage oben pruefbar: Faellt ein Paket
# beim naechsten Hebung auf ein Quellpaket zurueck, bricht der Bau hier mit
# einer klaren Meldung ab, statt still nach einem Compiler und Headern zu
# suchen, die es in diesem Image absichtlich nicht gibt.
#
# Danach geht pip selbst aus dem Image. Gebraucht wird es nur hier beim Bau —
# der Entrypoint startet Migrationen und uvicorn, sonst nichts —, aber es
# bringt eigene Kopien von urllib3, msgpack & Co. in pip/_vendor mit, die
# Trivy zu Recht meldet und die sich nicht anheben lassen: sie kommen mit der
# pip-Fassung, und auch die neueste vendort sie ungepatcht. Was nicht im Image
# liegt, braucht keine Ausnahme in .trivyignore.
RUN pip install --no-cache-dir --upgrade "setuptools>=84.1.0" \
    && pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && pip uninstall -y pip \
    && ! python -c "import pip" 2>/dev/null

COPY . .

# Make the robust boot entrypoint executable (runs migrations, then uvicorn;
# fails closed with a clear diagnostic if the image is older than the DB schema).
RUN chmod +x /app/docker-entrypoint.sh

# Bake git SHA and release version at build time so the admin UI / footer can
# show the installed version even before the updater has written its status file.
ARG GIT_SHA=unknown
ENV GIT_SHA=${GIT_SHA}
ARG APP_VERSION=0.0.0-dev
ENV APP_VERSION=${APP_VERSION}

# Run as a non-root user to reduce the container's attack surface.
# Pre-create the volume mount-points here (owned by appuser) so that Docker
# named volumes pick up the correct owner on their first mount.
RUN useradd --uid 1001 --no-create-home --shell /sbin/nologin appuser \
    && mkdir -p /uploads /certs /update_status /tile_cache \
    && chown -R appuser:appuser /app /uploads /certs /update_status /tile_cache
USER appuser
