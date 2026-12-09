FROM docker:cli
# `ALPINE_SICHERHEITSSTAND` erzwingt einen frischen `apk upgrade`, wie
# `DEBIAN_SICHERHEITSSTAND` in medien/osmium: Docker cached die RUN-Zeile,
# solange sich weder sie noch das Basisimage aendern, und dann kommen Alpines
# Sicherheitsupdates nie an. Am 2026-12-01 meldete Trivy so openssl
# CVE-2026-124709, obwohl Alpine openssl 3.5.9-r2 schon ausliefert. Meldet Trivy einen
# Befund, den Alpine schon behoben hat: Datum hochsetzen. Das bewegt auch den
# Tree-Hash, `build-or-reuse` baut das ausgelieferte Image dann neu.
ARG ALPINE_SICHERHEITSSTAND=2026-12-01
RUN echo "Alpine-Sicherheitsstand ${ALPINE_SICHERHEITSSTAND}" \
 && apk upgrade --no-cache && apk add --no-cache git bash curl tzdata openssh-client

# cosign fuer die Signaturpruefung der Images (siehe update-images.sh,
# UPDATE_VERIFY_SIGNATURES). Version und Pruefsumme sind gepinnt: ein
# Downloader, der irgendein Binary akzeptiert, waere selbst die Luecke, die er
# schliessen soll. Pruefsummen aus cosign_checksums.txt des Releases.
ARG COSIGN_VERSION=3.1.6
ARG COSIGN_SHA256_AMD64=318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6
ARG COSIGN_SHA256_ARM64=bbb2ebc765f483cf9fac42da8763dddc2b55b350ee12ea0c44a520a6d6d52334
RUN set -eu; \
    case "$(apk --print-arch)" in \
        x86_64)  cosign_arch=amd64; cosign_sha="${COSIGN_SHA256_AMD64}" ;; \
        aarch64) cosign_arch=arm64; cosign_sha="${COSIGN_SHA256_ARM64}" ;; \
        *) echo "cosign: nicht unterstuetzte Architektur $(apk --print-arch)" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /usr/local/bin/cosign \
        "https://github.com/sigstore/cosign/releases/download/v${COSIGN_VERSION}/cosign-linux-${cosign_arch}"; \
    echo "${cosign_sha}  /usr/local/bin/cosign" | sha256sum -c -; \
    chmod +x /usr/local/bin/cosign; \
    cosign version

COPY update.sh /update.sh
COPY update-images.sh /update-images.sh
COPY region-hook.sh /region-hook.sh
COPY graphhopper-deploy.sh /graphhopper-deploy.sh
COPY env-kanal.sh /env-kanal.sh
COPY anwesenheit.sh /anwesenheit.sh
COPY sicherung.sh /sicherung.sh
COPY switch-region.sh /switch-region.sh
COPY merge-extracts.sh /merge-extracts.sh
RUN chmod +x /update.sh /update-images.sh /region-hook.sh /graphhopper-deploy.sh /env-kanal.sh /anwesenheit.sh /sicherung.sh /switch-region.sh /merge-extracts.sh
# Default entrypoint: git-based updater (for install.sh deployments)
# portainer-stack.yml overrides this with update-images.sh
ENTRYPOINT ["/bin/bash", "/update.sh"]
