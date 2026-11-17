#!/bin/bash
# The assistant's container start (deploy/compose.assistant.yaml): copies this profile's config and
# SOUL.md (written by the `assistant-setup` service from the settings and the names file) into
# Hermes's home, writes Hermes's .env from the two secrets the gateway keeps for this profile (its
# API server's key, and the token for the gateway's MCP door), and runs Hermes's API server alone.
# Hermes keeps nothing between turns (DR-76): its session store (state.db and its journals) and its
# sessions folder are removed here and live on the tmpfs the compose file mounts at /run/hermes-state,
# reached through links from Hermes's home, so nothing of a turn is ever written to a disk and nothing
# outlives the container's run; the gateway's client has Hermes delete each turn's session as it ends.
set -euo pipefail
role="${PDA_ASSISTANT_ROLE:?the profile: chat or ask}"
case "$role" in chat | ask) ;; *) echo "assistant: no such profile: $role" >&2; exit 2 ;; esac
keys=/run/pda-assistant
profile="/profile/$role"
home="$HOME/.hermes"
state=/run/hermes-state
for f in "$keys/api.key" "$keys/mcp.token" "$profile/config.yaml" "$profile/SOUL.md"; do
    [ -s "$f" ] || { echo "assistant: missing $f (is the gateway up, and assistant-setup done?)" >&2; exit 1; }
done
[ -d "$state" ] && [ -w "$state" ] || { echo "assistant: $state is not mounted (a tmpfs, compose)" >&2; exit 1; }
umask 077
rm -rf "$home/state.db" "$home/state.db-wal" "$home/state.db-shm" "$home/state.db-journal" "$home/sessions"
rm -rf "${state:?}/"*
mkdir -p "$state/sessions"
ln -s "$state/state.db" "$home/state.db"
ln -s "$state/sessions" "$home/sessions"
cp "$profile/config.yaml" "$home/config.yaml"
cp "$profile/SOUL.md" "$home/SOUL.md"
{
    echo "API_SERVER_ENABLED=true"
    echo "API_SERVER_HOST=0.0.0.0"
    echo "API_SERVER_PORT=7420"
    echo "API_SERVER_KEY=$(tr -d '\r\n' < "$keys/api.key")"
    echo "PDA_GATEWAY_TOKEN=$(tr -d '\r\n' < "$keys/mcp.token")"
} > "$home/.env"
exec hermes gateway run
