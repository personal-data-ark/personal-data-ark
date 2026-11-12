# The push sender's image (stage F): the pinned Python image and the pinned packages of
# push/requirements.txt, nothing else. The code is mounted read-only by deploy/compose.push.yaml,
# never copied in. Its one way out is to the push services (threat model, exception 3); it is
# handed a card's id and nothing else. /var/lib/pda-push is the mount point of the subscriptions'
# volume (written by the page's server, read here), made here owned by its user.
FROM python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

COPY push/requirements.txt /opt/pda/requirements.txt
RUN python -m pip install --no-compile -r /opt/pda/requirements.txt \
    && useradd --system --uid 10001 --no-create-home pda \
    && install -d -o pda -g pda -m 0700 /var/lib/pda-push

USER pda
WORKDIR /src
