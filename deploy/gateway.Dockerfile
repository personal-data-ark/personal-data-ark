# The gateway's image: the pinned Python image and the pinned packages of requirements.txt (the
# MCP SDK among them, for the local stdio entry), nothing else. The code is mounted read-only by the
# compose file, never copied in. The running container is on the internal store network alone,
# publishes no port and has no way out; the local entry runs inside it (`docker compose exec`).
# /run/pda-gateway-page is the mount point of the volume where it leaves the page's token: made
# here, owned by its user, so the volume starts owned by it too; /run/pda-assistant/{chat,ask} the
# same for the assistant's two profiles' secrets (deploy/compose.assistant.yaml), and /run/pda-connector
# for the connector's shared secret (deploy/compose.connector.yaml).
FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# requirements.txt's packages from their hash-pinned lock (the security review; deploy/README.md).
COPY requirements.lock /opt/pda/requirements.lock
RUN python -m pip install --no-compile --require-hashes --no-deps -r /opt/pda/requirements.lock \
    && useradd --system --uid 10001 --no-create-home pda \
    && install -d -o pda -g pda -m 0700 /run/pda-gateway-page /run/pda-assistant \
       /run/pda-assistant/chat /run/pda-assistant/ask /run/pda-connector

USER pda
WORKDIR /src
