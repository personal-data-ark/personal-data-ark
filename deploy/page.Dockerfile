# The page server's image: the pinned Python image and the pinned packages of requirements.txt,
# nothing else. The code and the built page (web/app/dist, made by `npm ci && npm run build` in
# web/app) are mounted read-only by the compose file, never copied in. The running container is
# on internal networks alone; the page reaches the user's tailnet through its sidecar.
# The folders are mount points of volumes (the gateway's token for the page; the push subscriptions;
# the page's own approval key, DR-68), made here owned by its user so a fresh volume starts owned by it too.
FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# requirements.txt's packages from their hash-pinned lock (the security review; deploy/README.md).
COPY requirements.lock /opt/pda/requirements.lock
RUN python -m pip install --no-compile --require-hashes --no-deps -r /opt/pda/requirements.lock \
    && useradd --system --uid 10001 --no-create-home pda \
    && install -d -o pda -g pda -m 0700 /run/pda-gateway-page /var/lib/pda-push /var/lib/pda-page-approval

USER pda
WORKDIR /src
