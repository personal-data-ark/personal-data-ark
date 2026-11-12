# The gateway's image: the pinned Python image and the pinned packages of requirements.txt (the
# MCP SDK among them, for the local stdio entry), nothing else. The code is mounted read-only by the
# compose file, never copied in. The running container is on the internal store network alone,
# publishes no port and has no way out; the local entry runs inside it (`docker compose exec`).
FROM python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

COPY requirements.txt /opt/pda/requirements.txt
RUN python -m pip install --no-compile -r /opt/pda/requirements.txt \
    && useradd --system --uid 10001 --no-create-home pda

USER pda
WORKDIR /src
