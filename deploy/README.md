# Deployment

The compose file and what it needs. Windows 11 with Docker Desktop is the tested platform.
Stage B of the [roadmap](../docs/roadmap.md) built the first of it (the data store and the
demo's loader); stages D, F, G and I add the other containers, and stage L the one-command
install and CI. The design is in the [README](../README.md) and the
[architecture](../docs/architecture.md).

## The files

| File | What it is |
|---|---|
| `compose.yaml` | the Ark (compose project `pda`): today the data store (`store`), and in the `demo` profile the made-up life's generator and loader |
| `compose.dev.yaml` | **development and tests only**: publishes the data store on `127.0.0.1` |
| `.env` | gitignored; written from your settings file by `python -m pda.settings env --write` |

```sh
docker compose -f deploy/compose.yaml up -d                   # the data store, empty
docker compose -f deploy/compose.yaml --profile demo up -d    # and the made-up life in store_demo
```

Images are pinned by exact version and digest (`postgres:17.11-alpine`,
`python:3.12.16-slim`).

## Settings

Ports, paths, the tunnel, the callers' starting levels and the demo's seed live in one
file: copy [`settings.example.yaml`](../settings.example.yaml) to `settings.yaml`
(gitignored) and edit it; `python -m pda.settings check` validates it, and
`python -m pda.settings env --write` writes the values the compose file reads into
`deploy/.env`. Without a `.env`, the compose file uses the example values, which a test
keeps equal to `settings.example.yaml`. The example's store password is **the demo's
made-up password**, the same in every clone: set your own before the store holds your data.
The settings refuse port 5432 for any `ports.*` value (the standard Postgres port, most
likely another database on this machine), and a demo database named like your own
(`store.demo_database` equal to `store.database`). The `demo` profile cannot write your own
database even from a hand-edited `.env`: the generator refuses a demo database named like
yours, and the generated SQL refuses to run in any database but the demo's (by name, and by
the mark the store's first start puts on the demo database alone).

## Networks

Every container is on an internal network (`internal: true`: no route to this machine or
the internet), and the default start publishes **no port**. The demo's generator runs with
no network at all. The named exceptions of the [architecture](../docs/architecture.md#the-networks)
arrive with the stages that need them.

**The dev override** (`compose.dev.yaml`) is for development and tests only:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.dev.yaml up -d
```

It publishes the data store on `127.0.0.1` at `ports.store_dev` (7401 by default). Docker
does not forward a published port into an internal network, so the override also puts the
store on a second, ordinary network: **while it runs, the store has a route out**. Never
run it for a store that holds your own data. The tests use it under their own project name
(`pda-test`, port 7402) and tear it down.
