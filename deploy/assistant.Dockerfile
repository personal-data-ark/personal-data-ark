# The assistant's image: Hermes Agent at a pinned commit (Hermes 0.21.5), installed by its own
# installer at that commit into a user of its own, on a pinned Ubuntu. Nothing of the Ark is copied
# in: the start script and the profile are mounted read-only by the compose file. The installer
# needs these packages on top of a bare Ubuntu (without them it fails with no reason given). The
# build reaches the internet (Ubuntu's packages, the installer and what it installs); the running
# container never does: it sits on internal networks alone (deploy/README.md, "The assistant").
FROM ubuntu:24.04@sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852

ARG HERMES_PIN=952c941e741e922a9be8fc403c8944c6e96318bb
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates git xz-utils unzip bzip2 tar gzip \
       libatomic1 procps file \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -d /opt/hermes -u 10001 -s /bin/bash agent \
    && install -d -o agent -g agent -m 0700 /run/pda-assistant
USER agent
WORKDIR /opt/hermes
ENV PATH=/opt/hermes/.local/bin:/opt/hermes/.hermes/bin:$PATH
RUN curl -fsSL "https://raw.githubusercontent.com/NousResearch/hermes-agent/${HERMES_PIN}/scripts/install.sh" \
       -o /tmp/install.sh \
    && (bash /tmp/install.sh --commit "${HERMES_PIN}" --non-interactive > /tmp/install.log 2>&1 \
        || (tail -n 40 /tmp/install.log; exit 1)) \
    && rm -f /tmp/install.sh /tmp/install.log \
    && hermes --version
# The Hermes commit as a label, read by model quality's night (quality/night.py): a new commit makes the
# setup pending until a canary passes on it (DR-152). Last, so the layers above keep their cache.
LABEL org.personal-data-ark.hermes="${HERMES_PIN}"
CMD ["bash", "/src/assistant/start.sh"]
