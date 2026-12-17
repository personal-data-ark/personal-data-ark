# The connector's image (stage H): the pinned Python image and the pinned packages of
# connector/requirements.txt alone (the MCP SDK, uvicorn), no database driver, installed from its
# hash-pinned lock, connector/requirements.lock (every package and the hash of each of its files:
# the security review; scripts/lock_requirements.py refreshes it, deploy/README.md). The code is mounted
# read-only by deploy/compose.connector.yaml, never copied in. /state is the mount point of its own
# volume (clients and hashed tokens, connector/store.py), /run/pda-connector the gateway's secret
# (read-only), both made here owned by its unprivileged user.
FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

COPY connector/requirements.lock /opt/pda/requirements.lock
RUN python -m pip install --no-compile --require-hashes --no-deps -r /opt/pda/requirements.lock \
    && useradd --system --uid 10001 --no-create-home pda \
    && install -d -o pda -g pda -m 0700 /state /run/pda-connector

USER pda
WORKDIR /src
