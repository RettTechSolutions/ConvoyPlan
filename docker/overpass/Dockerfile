# Eigene Overpass-Instanz (optional): beantwortet die OpenStreetMap-Abfragen
# des Backends (Sperrungen, Brücken, Tankstellen, Rastplätze) im eigenen Haus,
# statt die geplante Route an overpass-api.de zu schicken.
# Plan: docs/superpowers/plans/2026-10-09-eigene-overpass-instanz.md
#
# Eigenes Image statt wiktorn/overpass-api direkt: nur eigene Images laufen
# durch Trivy, cosign und die Kanal-Tags des Updaters, und `build-or-reuse`
# baut nur neu, wenn sich der Entrypoint oder das Base-Image bewegt.
#
# Vom Base-Image genutzt wird nur der BETRIEB (Dispatcher, nginx, fcgiwrap,
# Diff-Schleife, Gebiete — alles per supervisord). Den Import macht
# entrypoint.sh selbst aus dem PBF, das GraphHopper ohnehin im Volume
# `osm_data` hat; das Base-Image kennt nur Download-URLs auf .osm.bz2.
#
# Overpass API steht unter der AGPL wie ConvoyPlan; Quelle:
# https://github.com/drolbr/Overpass-API, Image: https://github.com/wiktorn/Overpass-API
#
# Wer die Fassung hebt, hebt Tag und Digest zusammen und OVERPASS_VERSION mit:
# sie steht im Fingerprint der Datenbank (das Speicherformat kann wechseln),
# also baut jede Installation mit eigener Instanz danach neu.
FROM wiktorn/overpass-api:v0.7.62.11@sha256:aa5f8e2a62ab89fc866ae0b6911166757551a5d2c9d072faa235a71781fd2ec9

ENV OVERPASS_VERSION=0.7.62.11

# `DEBIAN_SICHERHEITSSTAND` erzwingt einen frischen `apt-get upgrade` (wie bei
# medien/osmium): Docker cached die RUN-Zeile sonst, solange sich weder sie
# noch das Basisimage ändern. Meldet Trivy einen Befund, den Debian schon
# behoben hat: Datum hochsetzen.
ARG DEBIAN_SICHERHEITSSTAND=2026-12-16
RUN echo "Debian-Sicherheitsstand ${DEBIAN_SICHERHEITSSTAND}" \
 && apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

LABEL org.opencontainers.image.source="https://github.com/RettTechSolutions/ConvoyPlan" \
      org.opencontainers.image.licenses="AGPL-3.0-only" \
      de.convoyplan.overpass-quelle="https://github.com/drolbr/Overpass-API"

COPY region-source.sh /region-source.sh
COPY lib.sh /overpass-lib.sh
COPY entrypoint.sh /overpass-entrypoint.sh
COPY health.sh /overpass-health.sh
RUN chmod +x /overpass-entrypoint.sh /overpass-health.sh

# /data/osm — PBF von GraphHopper, nur lesend; /db — Datenbank, Staging, Status.
VOLUME ["/db"]
EXPOSE 80

HEALTHCHECK --interval=60s --timeout=30s --start-period=300s --retries=5 CMD ["/overpass-health.sh"]
ENTRYPOINT ["/overpass-entrypoint.sh"]
CMD []
