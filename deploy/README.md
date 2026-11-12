# Deployment

The compose file and what it needs. Windows 11 with Docker Desktop is the tested platform.
Stage B of the [roadmap](../docs/roadmap.md) built the first of it (the data store and the
demo's loader), stage C the sources (the demo's fake mail server, the pipeline runner on its
schedule, and the opt-in override for your own accounts); stages D, F, G and I add the other
containers, and stage L the one-command install and CI. The design is in the [README](../README.md) and the
[architecture](../docs/architecture.md).

## The files

| File | What it is |
|---|---|
| `compose.yaml` | the Ark (compose project `pda`): today the data store (`store`), and in the `demo` profile the made-up life's generator and loader, its certificates, the fake IMAP server and the sources service |
| `compose.dev.yaml` | **development and tests only**: publishes the data store on `127.0.0.1` |
| `compose.real-sources.yaml` | **your own accounts only**: the `sources-real` service, the one with a way out (below) |
| `sources.Dockerfile` | the sources' image: the pinned Python image plus `requirements.txt` (the code is mounted read-only) |
| `demo-certs.sh` | makes the demo's own certificate authority and the fake IMAP server's certificate |
| `.env` | gitignored; written from your settings file by `python -m pda.settings env --write` |

```sh
docker compose -f deploy/compose.yaml up -d                   # the data store, empty
docker compose -f deploy/compose.yaml --profile demo up -d    # and the made-up life in store_demo
```

Images are pinned by exact version and digest (`postgres:17.11-alpine`,
`python:3.12.16-slim`). The sources' image (`pda-sources:0.1-dev`) is built from the pinned
Python image and the pinned packages of `requirements.txt`; building it downloads them, at
build time only.

**The demo profile, in order**: `demo-generate` writes the made-up life into the `demo-life`
volume (no network); `demo-certs` makes the demo's certificate authority (`demo-ca` volume, the
CA certificate alone: its key is deleted) and the fake server's certificate (`demo-tls`), no
network; `demo-load` loads the stage B rows into `store_demo`; `fake-imap` serves the Maildir
over IMAPS, read-only, on the internal `sources` network alone; `sources` runs the pipeline
runner every `sources.interval_minutes` (30), into `store_demo` only, on the `store` and
`sources` networks, both internal.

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
the internet), and the default start publishes **no port**. The demo's generator and its
certificate step run with no network at all; the demo's sources and fake mail server are on
internal networks only (a test checks from inside that the sources container reaches neither
the internet nor this machine). The named exceptions of the
[architecture](../docs/architecture.md#the-networks) arrive with the stages that need them;
stage C brings the fourth.

**Your own mail and calendars** (the threat model's exception 4) are read by the
`sources-real` service of an opt-in override, the only way a source gets a route out:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.real-sources.yaml up -d
```

It adds that one service, on the internal `store` network and a second, ordinary network
(`sources-egress`) to reach your IMAP and calendar hosts; it publishes no port and changes no
other service. It reads your `settings.yaml` (it must exist; the override never creates it)
and the secrets it names from the gitignored `secrets/` folder, one file per secret, mounted
read-only at `/run/secrets`. Mail is read over IMAPS with the certificate checked, calendars
over https; nothing is ever written to them ([sources/README.md](../sources/README.md)). A
calendar given as a `file` is for runs on this machine; in the container, give its address.

**The dev override** (`compose.dev.yaml`) is for development and tests only:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.dev.yaml up -d
```

It publishes the data store on `127.0.0.1` at `ports.store_dev` (7401 by default). Docker
does not forward a published port into an internal network, so the override also puts the
store on a second, ordinary network: **while it runs, the store has a route out**. Never
run it for a store that holds your own data. The tests use it under their own project name
(`pda-test`, port 7402) and tear it down.
