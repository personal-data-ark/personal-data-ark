#!/bin/sh
# The demo from a clean clone, in one command (stage L): Linux, macOS, or Git Bash on Windows.
# scripts/demo.ps1 is the same for PowerShell. Made-up life only: nothing of yours is read.
#
#   sh scripts/demo.sh                 the data store, the made-up life, the page's server, the gateway and
#                                      the connector (compose project `ark-demo`; refused unless the settings say made-up life alone)
#   sh scripts/demo.sh --page-local    and the page on http://127.0.0.1:7403 (deploy/compose.page-dev.yaml)
#   sh scripts/demo.sh --assistant     and the assistant on the Ark's own Ollama: pulls the model once
#                                      (about 6.6 GB); an NVIDIA GPU with 10-12 GB suits it. On less (8 GB)
#                                      it warns and goes on, slower; assistant.small_gpu makes it smaller
#   sh scripts/demo.sh --standin       the assistant on the stand-in model instead (no GPU, no download):
#                                      scripted answers, for CI and a look; the tests' project (`ark-test`)
#   sh scripts/demo.sh --down          take it down (every volume stays)
#   sh scripts/demo.sh --down --wipe   and remove the made-up life's own volumes (demo-life, demo-ca, demo-tls)
#                                      alone, never the store's data or another volume of the Ark; refused
#                                      when the settings say the Ark holds your own data. With --standin:
#                                      the tests' project, every volume of it
#
# What it does: checks Docker and Compose, makes .venv with the pinned requirements, builds the page
# (with Node.js here, or else in a Node.js container), checks the settings, and starts the containers. With --assistant: the GPU
# against the settings' model first (a warning, never a refusal), one short timed call after. Going
# online (the tunnel, the page on your phone, Claude connected) is deploy/README.md's "The connector on
# the internet".
set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

project=ark-demo
files="-f deploy/compose.yaml -f deploy/compose.connector.yaml"
assistant=""
model=""
standin=""
down=""
wipe=""
# The made-up life's own volumes in `ark-demo`: what --down --wipe removes there, and nothing else (the store's
# data, the page's approval key, the connector's state and the rest are the Ark's, whatever it holds).
DEMO_VOLUMES="demo-life demo-ca demo-tls"
for arg in "$@"; do
    case "$arg" in
        --page-local) files="$files -f deploy/compose.page-dev.yaml" ;;
        --assistant) assistant=model; model=1 ;;
        --standin) assistant=standin; standin=1; project=ark-test ;;
        --down) down=1 ;;
        --wipe) wipe=1 ;;
        -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
        *) echo "demo: unknown option $arg (see --help)" >&2; exit 2 ;;
    esac
done
if [ -n "$model" ] && [ -n "$standin" ]; then
    echo "demo: --assistant and --standin are two ways to run the assistant: pick one" >&2
    exit 2
fi
case "$assistant" in
    model) files="$files -f deploy/compose.assistant.yaml" ;;
    standin) files="$files -f deploy/compose.assistant.yaml -f assistant/tests/standin.compose.yaml" ;;
esac

command -v docker >/dev/null 2>&1 || { echo "demo: Docker was not found: install Docker Desktop (Windows, macOS) or Docker Engine (Linux)" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "demo: Docker is not running: start it, then run this again" >&2; exit 1; }

if [ -x .venv/bin/python ]; then py=.venv/bin/python; elif [ -x .venv/Scripts/python.exe ]; then py=.venv/Scripts/python.exe; else py=""; fi
base=""
if [ -z "$py" ]; then
    # Windows' "python3" and "python" can be shortcuts that only open the Microsoft Store: a candidate that does
    # not run is skipped, and every folder on PATH is tried, so a real Python later on PATH (or the "py" launcher)
    # is found even behind a shortcut of the same name.
    old=""
    for name in python3 python py; do
        saved_ifs=$IFS; IFS=:
        for dir in $PATH; do
            IFS=$saved_ifs
            for candidate in "$dir/$name" "$dir/$name.exe"; do
                [ -f "$candidate" ] && [ -x "$candidate" ] || continue
                "$candidate" -c 'import sys' >/dev/null 2>&1 || continue
                if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
                    base=$candidate; break 3
                fi
                old=$("$candidate" -c 'import platform; print(platform.python_version())' 2>/dev/null)
            done
        done
        IFS=$saved_ifs
    done
    if [ -z "$base" ]; then
        if [ -n "$old" ]; then echo "demo: Python 3.10 or newer is needed (found $old)" >&2
        else echo "demo: Python 3.10 or newer was not found: install it from python.org (on Windows, tick \"Add python.exe to PATH\")" >&2; fi
        exit 1
    fi
fi

# A checkout while the live Ark runs from its release copy (DR-118): the Ark is the copy's alone, so the
# demo neither starts, recreates nor takes it down from here (DR-125); --standin (the tests' project) still runs.
# Asked before anything is made here, a .venv included (the check needs no package: DR-134).
if [ "$project" = ark-demo ] && ! "${py:-$base}" -m pda.release check demo; then
    exit 1
fi

if [ -z "$py" ]; then
    if [ -n "$down" ]; then
        py=$base            # taking it down makes no .venv: this Python reads the settings (PyYAML) or the wipe is refused
    else
        "$base" -m venv .venv
        if [ -x .venv/bin/python ]; then py=.venv/bin/python; else py=.venv/Scripts/python.exe; fi
    fi
fi

envfile=""
if [ "$project" = ark-test ]; then
    # The tests' project on its own store subnet (DR-63), as the conformance suite runs it.
    envfile=$(mktemp)
    trap 'rm -f "$envfile"' EXIT
fi
compose() {
    if [ -n "$envfile" ]; then
        # shellcheck disable=SC2086
        docker compose -p "$project" --env-file "$envfile" $files --profile demo "$@"
    else
        # shellcheck disable=SC2086
        docker compose -p "$project" $files --profile demo "$@"
    fi
}

if [ -n "$down" ]; then
    if [ -n "$envfile" ]; then "$py" -m pda.settings env --test | grep -E '^PDA_STORE_(SUBNET|GATEWAY)=' > "$envfile"; fi
    if [ -z "$wipe" ]; then
        compose down --remove-orphans
    elif [ "$project" = ark-test ]; then
        compose down -v --remove-orphans        # the tests' project: every volume in it is the tests' own
    else
        # Your own data in `ark-demo` is refused by the settings; were it there anyway, the made-up life's alone go.
        if ! "$py" -m pda.settings demo-only; then
            echo "demo: --wipe refused: these settings say this Ark holds your own data (or could not be read)," >&2
            echo "demo: so no volume is removed; --down alone takes it down" >&2
            exit 1
        fi
        compose down --remove-orphans
        for volume in $DEMO_VOLUMES; do docker volume rm --force "${project}_$volume" >/dev/null; done
        echo "demo: removed the made-up life's own volumes ($DEMO_VOLUMES); the store's data and every other volume stay"
    fi
    exit 0
fi

requirements() {
    # The hash-pinned lock (round 2 review, infrastructure L5), resolved for the images' Python 3.12 on Linux:
    # where it fits (Python 3.12 or newer, not Windows, whose pywin32 and colorama it lacks), else the pins.
    if [ "$py" = .venv/Scripts/python.exe ] || ! "$py" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
        "$py" -m pip install --quiet --disable-pip-version-check -r requirements.txt
    else
        "$py" -m pip install --quiet --disable-pip-version-check --require-hashes -r requirements.lock
    fi
}
if [ "$project" = ark-demo ]; then
    # `ark-demo` is the demo's project (round 2 review, infrastructure L1): on an Ark that holds your own data
    # the demo's start would recreate its services from deploy/.env with compose.yaml and the connector alone
    # (no tunnel, push or page sidecar), so it starts only where the settings serve the made-up life alone.
    "$py" -c 'import yaml' >/dev/null 2>&1 || requirements      # a fresh .venv: the settings' reader first
    if ! "$py" -m pda.settings demo-only; then
        echo "demo: refused: these settings say this Ark holds your own data (or could not be read), and the demo" >&2
        echo "demo: starts in the compose project ark-demo, which would recreate your services without their tunnel, push" >&2
        echo "demo: and page sidecars; start your Ark as deploy/README.md says (or --standin, the tests' project)" >&2
        exit 1
    fi
fi
requirements
if [ -n "$envfile" ]; then "$py" -m pda.settings env --test | grep -E '^PDA_STORE_(SUBNET|GATEWAY)=' > "$envfile"; fi
"$py" -m pda.settings check
# The folder the page mounts (build/model-quality, or what the env file names), made as you before compose starts
# the page: Docker would make a missing one as root on Linux, and the nights could not write there (round 10)
if [ -n "$envfile" ]; then "$py" -m pda.settings page-folder --env-file "$envfile"; else "$py" -m pda.settings page-folder; fi

if command -v npm >/dev/null 2>&1; then
    (cd web/app && npm ci --no-audit --no-fund --ignore-scripts && npm run build)   # the build needs no install script
else
    # no Node.js here: the same build in a throwaway Node.js container (DR-389), as the installer's start does
    "$py" -m pda.install.page_build || echo "demo: the page is not built (above); the rest of the demo starts" >&2
fi

if [ "$assistant" = model ]; then
    # The settings' model, window and cache type, handed to compose (DR-144): deploy/.env may be older or absent.
    assistant_env=$("$py" -m pda.gpu env) || { echo "demo: the assistant's settings could not be read (above)" >&2; exit 1; }
    assistant_env=$(printf '%s\n' "$assistant_env" | tr -d '\r')     # Windows' Python ends its lines with CR LF
    for line in $assistant_env; do
        case "$line" in PDA_ASSISTANT_*=?*) export "$line" ;; esac
    done
    # The GPU against the model (DR-143): a warning on a smaller card, never a refusal.
    "$py" -m pda.gpu check || true
    docker compose -p "$project" -f deploy/compose.yaml -f deploy/compose.assistant.yaml --profile model-pull run --rm ollama-pull
    docker network rm "${project}_model-pull-egress" >/dev/null 2>&1 || true
fi

services="gateway connector sources page"
[ -n "$assistant" ] && services="$services assistant assistant-ask"
# shellcheck disable=SC2086
compose up -d --build --wait --wait-timeout 600 $services
echo "demo: up (compose project $project): $services"
if [ "$assistant" = model ]; then
    # One short timed call through the model's door (DR-145): numbers alone, never the answer's words.
    echo "demo: timing one short call (the first loads the model) ..."
    compose exec -T model-door python /door/model_door.py time ||
        echo "demo: the timed call did not answer; the assistant may still be loading"
fi
case "$files" in *page-dev*) echo "demo: the page is on http://127.0.0.1:7403" ;; esac
echo "demo: next, deploy/README.md: the page on your phone, and the connector on the internet for Claude"
