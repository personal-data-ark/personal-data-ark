# The push sender's image (stage F): the pinned Python image and the pinned packages of
# push/requirements.txt, nothing else, installed from its hash-pinned lock, push/requirements.lock
# (every package and the hash of each of its files; round 1 review, infrastructure L5;
# scripts/lock_requirements.py refreshes it, deploy/README.md). The code is mounted read-only by deploy/compose.push.yaml,
# never copied in. Its one way out is to the push services (threat model, exception 3); it is
# handed a card's id and nothing else. /var/lib/pda-push is the mount point of the subscriptions'
# volume (written by the page's server, read here), made here owned by its user.
FROM python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

COPY push/requirements.lock /opt/pda/requirements.lock
RUN python -m pip install --no-compile --require-hashes --no-deps -r /opt/pda/requirements.lock \
    && useradd --system --uid 10001 --no-create-home pda \
    && install -d -o pda -g pda -m 0700 /var/lib/pda-push

USER pda
WORKDIR /src
