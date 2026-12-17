# The sources' image: the pinned Python image and the pinned packages of requirements.txt, nothing
# else. The code is mounted read-only by the compose file, never copied in. Building it downloads
# the packages (at build time only); the running container is on internal networks alone, unless
# the opt-in override deploy/compose.real-sources.yaml gives the sources-real service a way out.
FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# requirements.txt's packages from their hash-pinned lock (the security review; deploy/README.md).
COPY requirements.lock /opt/pda/requirements.lock
RUN python -m pip install --no-compile --require-hashes --no-deps -r /opt/pda/requirements.lock \
    && useradd --system --uid 10001 --no-create-home pda

USER pda
WORKDIR /src
