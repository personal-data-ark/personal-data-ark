# The connector's image (stage H): the pinned Python image and the pinned packages of
# connector/requirements.txt alone (the MCP SDK, uvicorn), no database driver. The code is mounted
# read-only by deploy/compose.connector.yaml, never copied in. /state is the mount point of its own
# volume (clients and hashed tokens, connector/store.py), /run/pda-connector the gateway's secret
# (read-only), both made here owned by its unprivileged user.
FROM python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

COPY connector/requirements.txt /opt/pda/requirements.txt
RUN python -m pip install --no-compile -r /opt/pda/requirements.txt \
    && useradd --system --uid 10001 --no-create-home pda \
    && install -d -o pda -g pda -m 0700 /state /run/pda-connector

USER pda
WORKDIR /src
