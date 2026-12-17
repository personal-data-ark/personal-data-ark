# Deployment

**The installer (`python -m ark.install`, AGENTS.md) is for the demo**: an Ark it installed holds the made-up
life in a compose project of its own, `ark-demo`. This guide is for an Ark of your own, and switching an installed demo to your own data is not
supported yet; if you do it anyway, run `python -m ark.install remove --everything` first (after a `reset` too: it
then removes what the reset kept, without a start), while the Ark still holds the made-up life, so its store, its demo passwords and its made-up records do not carry over, then follow
this guide from its start (the installer's design, section 9.4).

The compose file and what it needs. Windows 11 with Docker Desktop is the tested platform.
Docker Compose 2.24.4 or newer is required: the override files replace a list with `!override`,
which older versions read as a list to add, so `python -m pda.settings check` refuses an older one.
Stage B of the [roadmap](../docs/roadmap.md) built the first of it (the data store and the
demo's loader), stage C the sources (the demo's fake mail server, the pipeline runner on its
schedule, and the opt-in override for your own accounts); stages D, F, G and I add the other
containers, and stage L the one-command start (`scripts/demo.sh`, `scripts/demo.ps1`) and CI. The design is in the [README](../README.md) and the
[architecture](../docs/architecture.md).

## The files

| File | What it is |
|---|---|
| `compose.yaml` | the Ark (compose project `compose.project`: `ark` for an Ark of your own, `ark-demo` for the demo): the data store (`store`), the page's server, the gateway, and in the `demo` profile the made-up life's generator and loader, its certificates, the fake IMAP server and the sources service |
| `compose.dev.yaml` | **development and tests only**: publishes the data store on `127.0.0.1` |
| `compose.real-sources.yaml` | **your own accounts only**: the `sources-real` service, the one with a way out (below) |
| `compose.page-tailnet.yaml` | **the page on your phone**: the page's sidecar (`tailscale serve`, tailnet only), the threat model's exception 2 (below) |
| `page-serve.json` | the sidecar's `tailscale serve` configuration: HTTPS on 443 to `http://page:8080`, Funnel off |
| `compose.push.yaml` | **notifications on your phone** (stage F): the push sender, the threat model's exception 3, and the page's side of it (below) |
| `push.Dockerfile` | the push sender's image: the pinned Python image plus `push/requirements.txt` from its hash-pinned lock, `push/requirements.lock` (the code is mounted read-only) |
| `compose.page-dev.yaml` | **development only, the made-up life only**: publishes the demo's page on `127.0.0.1`, trusting any peer |
| `sources.Dockerfile` | the sources' image: the pinned Python image plus `requirements.txt`'s packages from its hash-pinned lock, `requirements.lock` (the code is mounted read-only) |
| `page.Dockerfile` | the page server's image: the same, for `web/` (the code and the built page are mounted read-only) |
| `gateway.Dockerfile` | the gateway's image: the same, for `gateway/` (stage E; the code is mounted read-only) |
| `compose.assistant.yaml` | **the assistant** (stage G): Hermes Agent in its two profiles, the Ark's own Ollama, the gateway's doors for them, and the one-off model pull, the threat model's exception 5 (below) |
| `assistant.Dockerfile` | the assistant's image: Hermes Agent at a pinned commit on a pinned Ubuntu (nothing of the Ark copied in) |
| `compose.connector.yaml` | **the connector** (stage H): the internet-facing door on its own internal network with the gateway alone, and the gateway's connector listener (below) |
| `compose.connector-dev.yaml` | **tests on this machine only, the made-up life only**: publishes the connector on `127.0.0.1` (`ports.connector_dev`, 7405); the connector refuses to start with it beside a gateway serving your own store, and such a gateway refuses it |
| `compose.funnel.yaml` | **the connector on the internet** (stage I): the Funnel sidecar on `connector` at a fixed address and a way out of its own, the connector's trusted proxy ([below](#the-connector-on-the-internet)) |
| `funnel-serve.json` | the Funnel sidecar's serve configuration: HTTPS on 443 to the connector alone, Funnel on for that one address |
| `leakscan.py` | the leak scan, `python -m deploy.leakscan`: from inside the connector's container, what it can reach (P4) |
| `compose.conformance.yaml` | **the conformance suite only, the made-up life only** (stage H2): the fixture in place of the made-up life, the gateway's conformance mode and the connector's conformance clients (below) |
| `connector.Dockerfile` | the connector's image: the pinned Python image plus `connector/requirements.txt`'s packages from its hash-pinned lock, `connector/requirements.lock` (the MCP SDK below 2, uvicorn; no database driver; the code is mounted read-only) |
| `demo-certs.sh` | makes the demo's own certificate authority and the fake IMAP server's certificate |
| `.env` | gitignored; written from your settings file by `python -m pda.settings env --write` |
| `services.local.yaml` | gitignored; your settings file without any password, written by the same command: what the gateway and `sources-real` mount |

```sh
docker compose -f deploy/compose.yaml up -d                   # the data store, empty
docker compose -f deploy/compose.yaml --profile demo up -d    # and the made-up life in store_demo
```

Once your live stack runs from its release copy ("The live copy", below), run every `docker compose` line
of this file from the copy's folder, never from a development checkout: the live project (`ark`) is the copy's.

Images are pinned by exact version and digest (`postgres:17.11-alpine`,
`python:3.12.16-slim`, `tailscale/tailscale:v1.104.4`). The sources' image (`ark-sources:0.1-dev`)
and the page server's (`ark-page:0.1-dev`) are built from the pinned Python image and the pinned
packages of `requirements.txt`; building them downloads those, at build time only.

**The images' packages** (the security review). The gateway's, the page server's and the sources'
images install `requirements.txt`'s packages from `requirements.lock`, and the connector's
`connector/requirements.txt`'s from `connector/requirements.lock`: every package each installs,
its dependencies too, pinned to a version with the SHA-256 of each of its files on PyPI, installed
with `pip install --require-hashes --no-deps`, so a build installs exactly those files or fails.
`requirements.txt` itself stays the list a developer installs on any machine. After changing a
requirement, refresh its lock (it runs the images' pinned Python image once, `docker run --rm`,
to let pip choose the versions there, then reads the hashes from PyPI), review the diff, and
rebuild:

```sh
python scripts/lock_requirements.py requirements.txt requirements.lock
python scripts/lock_requirements.py connector/requirements.txt connector/requirements.lock
python scripts/lock_requirements.py push/requirements.txt push/requirements.lock --python 3.12
```

(`--freeze FILE` takes the versions from a `pip freeze` of an image already built instead.) A test
checks each lock holds every requirement as pinned, with hashes. The push sender's image
(`push/requirements.txt`) and the assistant's (Hermes's own installer) are not locked this way yet
(the push sender's top-level packages are pinned; CI's pip-audit checks them and Trivy its built image, the assistant's image reported:
DR-73). The page
checks each lock holds every requirement as pinned, with hashes. The push sender's lock (round 1
review, DR-83) was first written with `--freeze`, from the versions this machine's `.venv` holds for
push/requirements.txt and what it needs on Linux, and `--python 3.12` (only the files the image's Python
can install: the source and that CPython's or any Python 3's wheels); one of its packages, `http_ece`, is published as
source alone, so its image build makes it with a build tool pip fetches unhashed (pip does not
hash-check a build's own tools). The assistant's image (Hermes's own installer) is not locked this
way yet: stage L of the [roadmap](../docs/roadmap.md). The page
itself is built on this machine first (`npm ci` and `npm run build` in `web/app`, with the
packages pinned in its `package-lock.json`); without it the page's server answers its API and
shows a line saying how to build the page.

**The gateway** (`gateway`, stage E) starts with the store: on the internal `store` network
alone, no port, no way out, serving your store (`gateway.mode: own`) or the made-up life
(`demo`). A client on this machine reaches it through the local stdio entry, run inside its
container: `docker compose -f deploy/compose.yaml exec -T gateway python -m gateway stdio
--caller desktop` ([gateway/README.md](../gateway/README.md)). It mounts the settings file you use
(`PDA_SETTINGS_FILE`) to copy new callers' starting levels in. From stage F it is also on
`gateway-page`, an internal network it shares with the page's server alone: its page listener
(cards, levels, the log) binds there and answers the page's server alone, with a token it writes
at each start to the `gateway-page-token` volume, which the two alone mount.

**The page's server** (`page`, stage D) starts with the store: on the internal `store` and
`page` networks, no port published, admitting only requests from its sidecar that carry the
owner's tailnet login ([web/README.md](../web/README.md#how-the-owner-signs-in)). It writes your
own errands (`page.mode: own`) or the made-up life's (`page.mode: demo`); the demo's errands are
reset whenever `demo-load` runs again.

**The demo profile, in order**: `demo-generate` writes the made-up life into the `demo-life`
volume (no network); `demo-certs` makes the demo's certificate authority (`demo-ca` volume, the
CA certificate alone: its key is deleted) and the fake server's certificate (`demo-tls`), no
network, and makes both again when either has expired or expires within 30 days; `demo-load` loads the stage B rows into `store_demo`; `fake-imap` serves the Maildir
over IMAPS, read-only, on the internal `sources` network alone; `sources` runs the pipeline
runner every `sources.interval_minutes` (30), into `store_demo` only, on the `store` and
`sources` networks, both internal.

## Where to clone, and your secrets

**Clone into your own profile** (`C:\Users\<you>\...`), not a drive's root (`C:\<folder>`). On
Windows a folder made at a drive's root inherits the root's permissions, where every account that
signs in to this machine (Authenticated Users) may read and change what is made in it; in your profile
only you, SYSTEM and the Administrators can. The checkout's gitignored `secrets/` folder holds your
mailboxes' passwords and calendars' addresses, the Tailscale sidecars' auth keys (with one, another
account could join your tailnet as the page or the connector), the push sender's VAPID private key
(with it, anyone can sign notifications as your Ark) and the action agent's host side's token and
pinned key. Beside it, **`settings.yaml`** (at the checkout's root) and **`deploy/.env`** (written from it by
`python -m pda.settings env --write`) hold the store's superuser's password and every role's: whoever reads
them can open your whole store (crypto-auth L1 of the second review). `env --write` writes `deploy/.env`
locked, and the command below locks both.

**Lock `secrets/` each time you put a secret in it** (DR-81), wherever you cloned. The steps below
say when; the command is the same each time, run as you (never elevated):

```sh
.venv/Scripts/python -m action_agent secure-secrets          # locks secrets/ and each file in it
.venv/Scripts/python -m action_agent secure-secrets --check  # says "locked already" for each
```

It sets the folder's and each file's access list to you, SYSTEM and the Administrators, inheriting
nothing, and does the same to `settings.yaml` and `deploy/.env`, and says what it changed (POSIX: 0700
and 0600; a container's secret 0640 to the group 10001, below). `python -m push keys` writes its private key
locked from the start, and refuses a `secrets/` folder that another account may change, naming this
command. **Then check that the containers still read their secrets** (Docker Desktop reads them as
you): recreate the services that mount one and ask each, for example for the page's sidecar,

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.page-tailnet.yaml up -d --force-recreate page-sidecar
docker compose -f deploy/compose.yaml -f deploy/compose.page-tailnet.yaml exec page-sidecar sh -c 'test -r /run/secrets/page_ts_authkey && echo readable'
```

which prints `readable` (nothing of the secret is printed); the same for `push` with
`/run/secrets/vapid_private.pem` (with `-f deploy/compose.push.yaml`), `page` with
`/run/secrets/vapid_public.txt`, `connector-sidecar` with `/run/secrets/connector_ts_authkey` (with
`-f deploy/compose.connector.yaml -f deploy/compose.funnel.yaml`) and `sources-real` with each
`/run/secrets/<name>` your settings name (with `-f deploy/compose.real-sources.yaml`). A service that
keeps restarting after the lock, or a check that prints nothing, means the container cannot read that
file: say so in an issue, and do not loosen the folder for it.

**Which platform this is tested on** (DR-90): the go-live steps (the lock, then each container reading its
secret) are tested on **Windows 11 with Docker Desktop**, which presents a bind-mounted file readable to the
container whatever its access list. **On Linux with Docker Engine** a bind mount keeps your file's owner and
mode, and the services that read a secret run as the account 10001 (push, page, sources-real) or as root
with every capability dropped (the two Tailscale sidecars), so neither may read a file that is yours alone.
There `secure-secrets` gives each container's secret (every file of `secrets/` but the host side's
`door.token`, `door-handed.txt` and `page-approval.pub`, which stay 0600) the group 10001 and mode 0640,
and each of those services joins that group in its compose file (`group_add: ["10001"]`); nothing is ever
made readable by others. Your account may give a file a group only if it is in that group, so once:

```sh
sudo groupadd -g 10001 ark-secrets && sudo usermod -aG ark-secrets "$USER"   # then sign out and in again
.venv/bin/python -m action_agent secure-secrets
```

(or `sudo chgrp 10001 secrets/<name>` for each file, then the command). If this machine already has a
group 10001 with another account in it, the command keeps the files 0600 and says so: those accounts could
read your secrets through it. Linux users must then run the check above for each service: it is not tested
on Linux by this project (CI's Linux job runs the demo, which mounts no secret).

### Rotating the services' secrets

The secrets the services share inside Docker (DR-84) are made by the gateway, never by you. **The
connector's** (the gateway's connector listener's) is made anew at each start of the gateway; the
connector reads it at each request, so restarting the gateway rotates it. **The assistant's profiles'**
(each profile's token for the gateway's door and the key of its own API) are kept until you rotate them,
since a profile reads them at its own start: run, with the files you start the stack with,

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.assistant.yaml exec gateway python -m gateway rotate-secrets
docker compose -f deploy/compose.yaml -f deploy/compose.assistant.yaml restart gateway assistant assistant-ask
```

The first names the files it made anew (never a value); the second has both ends read them. Rotate
after anything that may have read them (a container you no longer trust, a volume copied off this
machine). The host side's door token and act-link token are new at each of its starts already.

## The live copy

**Your live stack runs from a copy of its own, at a tag** (DR-118, DR-125, DR-126, DR-129 to DR-132). Run from a development
checkout, the live project would take whatever that checkout holds at its next restart: the compose files
mount the code (`../gateway`, `../sources`, `../web`...) from beside them, so a merge, a branch you are
trying or a half-made edit would reach your data untested. The **release copy** is a clone of its own,
checked out at a tag (never a branch), that nothing but one command changes:

```sh
sh scripts/upgrade-live.sh v0.2.0                                 # Linux, macOS, Git Bash
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\upgrade-live.ps1 v0.2.0   # Windows
```

run from your development checkout, **in an ordinary window, never an elevated one** (it refuses an
administrator's token, or root: a copy made there would belong to the administrators, and git would then
refuse your own reads of it). `python -m pda.upgrade --help` gives every option. In order it:
(1) fetches the tags into the release copy (`<checkout>-live` beside the checkout, the copy it moved last,
or `--release DIR`; a tag moved upstream since the copy fetched it is refused); (2) refuses a name that is
no tag (a branch, a commit), a copy with any change of its own (`git status`; your private files are
gitignored, so they never count), a copy git cannot read (it says git's own error, such as "dubious
ownership", and how to fix it), a copy without its `settings.yaml` and `deploy/.env` (it would run
the example's demo passwords), and a copy whose `deploy/.env` is not what `python -m pda.settings env
--write` writes from its settings now (it names the values that differ, never what they hold: run that
in the copy, then the upgrade again; DR-164); (3) **builds beside the running stack**: a worktree of the copy at the tag
(`build/release-next` inside it), the page from it (`npm ci`, `npm run build`) and the images from its
compose files (tagged `<project>-next`), while the copy itself, its page, the store and the running stack
stay as they were; then, in one step, (4) switches the copy to the tag and swaps the built page in, (5)
runs `python -m store migrate` from the copy (with its own `.venv` when it has one), and (6) re-tags the
images `<project>-live` (which no checkout's build uses) and starts the live project from the copy's
compose files, every service of it recreated (`--force-recreate`: a release that changes only code builds
the same images, and compose would otherwise leave the old processes running), the same files it runs with now (`docker compose ls`; `--file compose.push.yaml` and so on
to name them), waiting until its services are healthy; and (7) prints the CHANGELOG between the old tag
and the new. **If anything fails** before (4), nothing changed (the copy, its page, the store and the
stack are as they were). From (4) on, the copy goes back to the tag it was at, with its page; if the start
failed, the old stack is built and started again from it; the message says which (and what to run if the
old stack did not come back). Ctrl+C at any step goes through the same way back. The images hold only the pinned packages:
the code stays mounted read-only from the copy, so the code a container runs is exactly the tag's files.
A copy at a drive's root (`C:\Ark` gives `C:\Ark-live`) would inherit the root's access list: the command
locks it to you, SYSTEM and the Administrators first, as `secure-secrets` locks `secrets/`. A URL with a
user, a password or a query in it is used for its fetch alone, never printed nor kept (the origin kept is
the host and path git connected to; a URL that reads two ways, such as a raw `/` in a password before a
name that is no host, is refused: write it `%2F`). After (7), when the new release writes `deploy/.env`
otherwise (a new setting, a new address), it says so with the names that differ: run `python -m
pda.settings env --write` in the copy and start the stack again. `--dry-run` says what it would do.

**Moving your live stack onto its copy, once** (your stack runs from this checkout today):

0. Bring the checkout to a commit with this section's rules, and leave `PDA_RELEASE_DIR` unset (or set it
   to the copy's folder once the copy is made: a value that names no copy refuses every live command).
   If a VM is built, start the host side once more in the checkout at that commit (and stop it): it writes
   the door's record of cards passed on (`secrets/door-handed.txt`), which the copy needs beside the
   pinned page key (step 5).
1. Tag the commit you run now and push the tag (`git tag -a v0.1.0 -m v0.1.0 <commit>`, `git push
   origin v0.1.0`): the copy takes tags from `origin` alone.
2. From the checkout, in an ordinary window: `scripts/upgrade-live.ps1 v0.1.0 --prepare` (or `.sh`): makes the copy
   (`<checkout>-live`, or `--release DIR`: a folder in your profile if your checkout is at a drive's root)
   at the tag, records it for the checkout, and stops there: nothing built, migrated or restarted. It
   names the private files the checkout still holds.
3. **Move** (never copy: a move keeps the files' locks) your private files from the checkout into the
   same places in the copy: `settings.yaml`, `deploy/.env`, `deploy/services.local.yaml`, `secrets/`, and
   your names file if `PDA_NAMES_FILE` names one there. In the copy, make its `.venv` (`python -m venv
   .venv`, then the pinned requirements as in "Install") and run `.venv/Scripts/python -m pda.settings
   env --write` (it writes `deploy/.env` again with the copy's paths and the live images' tag) and
   `.venv/Scripts/python -m action_agent secure-secrets --check`.
4. Stop the host side if it runs (its window, Ctrl+C). From the checkout: `scripts/upgrade-live.ps1
   v0.1.0` (or `.sh`). It builds, migrates (which marks the store as holding your own data, DR-125) and
   restarts the live project from the copy (`ark`; an Ark made before the rename adds `--project pda`, DR-363). `docker compose ls` then names the copy's compose files; check each
   container still reads its secrets (above, "Where to clone, and your secrets").
5. **The host side runs from the copy now**: in the copy's folder, with the copy's `.venv`, start
   `.venv\Scripts\python -m action_agent host` (action_agent/README.md step 4), and run `register-prepare`
   there when the VM's tasks need it (step 5). Once a VM is built or registered it needs the keys
   themselves in the copy's `secrets/`, not just the folder: `page-approval.pub` and `door-handed.txt`
   (DR-132); if it says one is missing, move it from the checkout. Only if one is truly lost (the page was
   not up at the host side's first start, or no action has passed yet), start it once with `--anew`,
   compare the fingerprint it prints with the page's, and rebuild the VM. Anything else you set up that
   names the checkout's folder for the live stack (a shortcut, your own scheduled start) names the copy now.

**After the move, the checkout never runs the live Ark.** The live project, its store and the host side
are the copy's: from the checkout (or any worktree of it) every command that touches the live Ark asks one
shared check first and is refused, and says so (DR-130: `python -m store migrate`, `scripts/demo.sh` and
`demo.ps1` in the live project, `python -m pda.settings env` and `demo-only`, the host side's commands, `push keys`,
and the services' own `serve` and `run` outside their containers; the tests' `--test` alone is exempt).
When whether a copy is in use cannot be told (git cannot read a folder, the record cannot be read,
`PDA_RELEASE_DIR` names no copy), they refuse too, with git's own error and how to fix it (DR-129). The checkout keeps the tests' project (`ark-test`: `--test`,
`--standin`, the conformance suite). Every `docker compose ... -f deploy/...` line in this file is run
**from the copy's folder** (`cd` there first), never the checkout's. On the store's side, a store marked as
yours refuses the example's demo passwords whatever settings a migrate reads.

**Upgrading after**: tag the commit you want live, push the tag, run `scripts/upgrade-live.ps1 <tag>`,
and read what it prints: an entry that asks for a step of yours (a new secret, a setting) says so there.
**Then restart the host side** (when you run the action agent): stop `python -m action_agent host` and
start it again from the copy, with its `.venv`; the upgrade restarts the containers, never the host side,
which would otherwise keep the old release's code (DR-134). A release whose CHANGELOG adds a package says
to refresh the copy's `.venv` (`.venv` python `-m pip install -r requirements.txt`) first.
Going back is the same command with the older tag (migrate adds what that tag's schema needs; it
never drops your data, and a release's schema keeps the previous release's code working, DR-126).

**Model quality's cards and the copy** (DR-166, DR-167). `quality.cards_dir` is read against each checkout:
the live page (the copy's) reads the copy's `build/model-quality`, while the nights run in the development
checkout and write its own. They meet only when `cards_dir` is **the same absolute folder** in both settings
files: one folder outside both checkouts (for example `/srv/ark-quality` or `D:/ark-quality`; never in a
checkout but under its `build/`, never secrets/, deploy/, the home folder or a hidden folder in it, DR-168;
never a drive's root, a mount point, your Documents, Desktop or OneDrive themselves, DR-183),
then `python -m pda.settings env --write` in the copy and a restart. The upgrade makes the folder the copy's
page mounts before it starts the stack, as you. **Never run a held-back night inside the copy**: its reading
changes the copy's committed lock, and the next upgrade refuses the copy as changed; the runner refuses it
there.

## Settings

Ports, paths, the tunnel, the callers' starting levels and the demo's seed live in one
file: copy [`settings.example.yaml`](../settings.example.yaml) to `settings.yaml`
(gitignored) and edit it, setting `compose.project: ark` first (the example's `ark-demo` is the demo's project,
and a demo's removal takes its volumes, DR-311); `python -m pda.settings check` validates it, and
`python -m pda.settings env --write` writes the values the compose file reads into
`deploy/.env`. Without a `.env`, the compose file uses the example values, which a test
keeps equal to `settings.example.yaml`: **the made-up life** (`gateway.mode` and `page.mode`
`demo`). The example's store password is **the demo's made-up password**, the same in every
clone: set your own before the store holds your data. Both `check` and `env --write` ask Docker
Compose its version (the overrides need 2.24.4) and refuse an older one; when it cannot be asked
they say so. A development page also refuses to start where the gateway's token for the page is
mounted, which only an older compose leaves there.

**Each service its own role in the store** (DR-32): the store's superuser (`store.user`) makes
and migrates the store and loads the made-up life, and nothing else connects as it. The sources
connect as `store.roles.sources` (the mail and calendar tables alone), the page's server as
`store.roles.page` (the errands alone, nothing of the gateway's), the gateway as
`store.roles.gateway` (it reads the domain tables and writes its own); the development page
(`compose.page-dev.yaml`) as `store.roles.page_dev` (the made-up life's errands alone, nothing in
your own database). The example's role
passwords are the demo's made-up ones too: give each its own in `settings.yaml` (the settings
refuse a password used twice, refuse the example's role passwords once `store.password` is your
own, and `check`, `env --write` and `python -m store migrate` refuse any of the example's
passwords, in any role, wherever your own data is served or read: `gateway.mode` or `page.mode`
`own`, or your own accounts, from a settings file or not; the gateway and the page's server also
refuse to start in `own` mode with one, saying what to do), then `python -m pda.settings env --write`, which hands each
service its own role alone and writes `deploy/services.local.yaml`, the settings without any
password, for the containers that mount the settings (a container handed a file that holds a
password, such as a stale `.env` naming `settings.yaml` itself, refuses to start). A store made before the roles gets them
from `python -m store migrate` ([store/README.md](../store/README.md#a-store-made-by-an-earlier-stage)),
which also sets each role's password to the settings' after you change one, and the store's
superuser's to `store.password` (the store sets it at its first start alone). `sources-real`
refuses, like the gateway and the page, to read your own accounts into your own store with one of
the example's passwords.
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
the internet nor this machine), and so is the page's server (tested the same way). The named
exceptions of the [architecture](../docs/architecture.md#the-networks) arrive with the stages
that need them: stage C brought the fourth (your own sources), stage D the second (the page's
sidecar, below), stage F the third (the push sender, below), stage G the fifth (the model pull,
[below](#the-assistant)), stage I the first (the Funnel sidecar beside the connector,
[below](#the-connector-on-the-internet)). The leak scan (`python -m deploy.leakscan`) checks the
connector's side from inside its container. No internal network carries an address of this
machine (`com.docker.network.bridge.inhibit_ipv4`, the security review, DR-49; `store` since
DR-63): an internal network's bridge otherwise holds its gateway address, where this machine's own
kernel answers the containers on it. The ordinary networks (the exceptions' ways out, the dev
overrides') keep theirs. `store` is on a fixed subnet, the settings' `store.subnet` (10.240.77.0/28
by default; the tests' project uses `store.test_subnet`, 10.240.77.16/28), whose first address is
named as the network's gateway: Docker gives it to no container, so every service's store-address
check (which refuses a network's first address) passes the store, and nothing of this machine is
there. If the subnet collides with a network of yours, change it in your settings file (the check
refuses one overlapping the action agent's VM switch, the connector's network or the usual home and
Docker ranges).

**Upgrading an install from before Part J3** (the user runs it once; the volumes are kept):

    cd <your release copy>                          # or this checkout, before the live copy
    docker compose -p ark down                       # your project: compose.project
    python -m pda.settings env --write
    docker compose -f deploy/compose.yaml up -d      # with the overrides you use, as before

An install from before an earlier change of a network's options takes its project down once the
same way (`docker compose ... down`, which keeps the volumes), since
compose makes a network again when its options change.

**Your own mail and calendars** (the threat model's exception 4) are read by the
`sources-real` service of an opt-in override, the only way a source gets a route out:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.real-sources.yaml up -d   # from the release copy
```

It adds that one service, on the internal `store` network and a second, ordinary network
(`sources-egress`) to reach your IMAP and calendar hosts; it publishes no port and changes no
other service. It reads your settings as `python -m pda.settings env --write` copies them
without a password (`deploy/services.local.yaml`, which must exist; the override never creates
it), connects to the store as the sources' own role, and reads the secrets your settings name from the gitignored `secrets/` folder, one file per secret, each
mounted read-only by its own name at `/run/secrets/<name>` (never the folder whole: it also holds the host
side's door token and pinned key; eight secrets at most; `python -m pda.settings env --write` writes their
names into `deploy/.env`, so run it again after you add a mailbox or a calendar; DR-71). After you put a
secret in `secrets/`, lock it: `python -m action_agent secure-secrets`, then the containers' check
([Where to clone, and your secrets](#where-to-clone-and-your-secrets)). Mail is read over IMAPS with the certificate checked, calendars
over https; nothing is ever written to them ([sources/README.md](../sources/README.md)). A
calendar given as a `file` is for runs on this machine; in the container, give its address.

## The page on your phone

The page reaches your phone through **its sidecar** (`page-sidecar`, the threat model's
exception 2): a Tailscale node running `tailscale serve`, which carries the page to **your tailnet
only** (Funnel is off in `page-serve.json`; only the connector is ever public) and tells the
page's server who is asking. It is defined only in the opt-in override
`compose.page-tailnet.yaml`: one service, on the internal `page` network and one ordinary network,
`page-egress` (to Tailscale's coordination servers and relays), publishing no port. Its image is
pinned; its state (its node key) is kept in the `page-tailscale` volume. The same file gives the
page's server a fixed address on `page` (the one before the last of `tunnel.page_subnet`,
`10.240.75.13` by default, outside the lower half Docker hands out there), and the sidecar holds the
name it proxies to, `page`, to that address in its `/etc/hosts` (DR-137): while the page's server is
down, the name cannot reach a machine on your LAN that calls itself `page`. An install that ran this
file before that change made `page` without a fixed subnet: take the project down once
(`docker compose ... down`, which keeps every volume) and start it again with the same files.

What you need, once (the Tailscale admin console is at `login.tailscale.com/admin`):

1. **A tailnet** with your phone in it (the Tailscale app, signed in as you), and HTTPS
   certificates and MagicDNS switched on (admin console, DNS). **An HTTPS certificate is public**:
   its name (`<tunnel.page_hostname>.<your tailnet>.ts.net`) goes into the Certificate Transparency
   logs anyone can search, so the page's name, your tailnet's name and the day you set it up are
   listed there, though the page stays reachable on your tailnet alone (DR-136). Set
   `tunnel.page_hostname` in `settings.yaml` to a name other than the default `ark-page` if you would
   rather not be found by it.
2. **Your login in the settings**: in `settings.yaml`, `page.owner_login: you@example.org`,
   written exactly as the admin console's Users page shows your login. Then write the compose
   values: `python -m pda.settings env --write`.
3. **An auth key for the sidecar**: admin console, Settings, Keys, "Generate auth key" (one
   use is enough: the sidecar keeps its node key in its volume; tag it if your tailnet's policy
   uses tags). Put it alone on one line in `secrets/page_ts_authkey` (the `secrets/` folder is
   gitignored and mounted read-only; the key is read from the file at start, never put in the
   environment). Then lock it: `.venv/Scripts/python -m action_agent secure-secrets`
   ([Where to clone, and your secrets](#where-to-clone-and-your-secrets)); after step 4, the
   containers' check for `page-sidecar`.
4. **Build the page and start it all**:

   ```sh
   cd web/app && npm ci && npm run build && cd ../..
   docker compose -f deploy/compose.yaml -f deploy/compose.page-tailnet.yaml up -d
   ```

   The sidecar joins your tailnet as `tunnel.page_hostname` (`ark-page`, which must differ from
   the page server's own name, `page`; the settings refuse it otherwise) and serves
   `https://ark-page.<your tailnet>.ts.net`.
5. **On your phone**: open that address in the browser (Safari on an iPhone), signed in to the
   tailnet as yourself; your errands appear. Install it: Share, "Add to Home Screen" (iPhone), or
   the browser menu's "Install app" (Android). Open it from the home screen from then on (stage
   F's notifications reach only the installed page).

For the demo's made-up errands instead of your own, set `page.mode: demo` and start with the
`demo` profile as well. Anyone else on your tailnet who opens the address is refused (403); so is
a request that does not come through the sidecar.

## Notifications

When a caller asks for more than its level allows and the rule says ask, an approval card waits
on the page's Approvals page. With notifications on, your phone also shows fixed words (the
names file's `notification.text`); a tap opens the page at the card, where you choose **Send
once** or **Not this time** (an iPhone web app's notification has no buttons). The notification
carries the card's id and nothing of the request.

They are sent by **the push sender** (`push`, the threat model's exception 3), defined only in
the opt-in override `compose.push.yaml`: on the internal `push` network, which it shares with the
page's server alone (the page hands it a card's id, nothing else), and on its own ordinary network
`push-egress`, its way out. Its code sends only to the push services' addresses (Apple's,
Google's, Mozilla's, Microsoft's: `pda/push_services.py`), over HTTPS, following no redirect,
each connection to an address checked as public at that moment (a push service's name that
resolves to this machine, the store or another private address is refused). `push-egress` is an
ordinary network, which compose cannot limit to some hosts: the sender's code is that limit. It
mounts the private VAPID key alone; the page's server mounts the public half and keeps your
devices' subscriptions (endpoints on those services and the browser's public values, nothing
else) on the `push-subscriptions` volume, which the sender reads.

What you need, once (after "The page on your phone" above works):

1. **Your contact for the push services**: in `settings.yaml`, `push.contact:
   mailto:you@your-domain` (an address of yours) or `https://your-domain`. It goes into the
   signature of every push so a push service can reach whoever sends; Apple refuses a made-up one
   (`example.com`, `localhost`), so there is no default. Then `python -m pda.settings env --write`.
2. **The VAPID keys**, made once: `.venv/Scripts/python -m push keys` writes
   `secrets/vapid_private.pem` (the sender's, locked to you, SYSTEM and the Administrators from the
   start) and `secrets/vapid_public.txt` (the page's) into the gitignored `secrets/` folder. It
   refuses to overwrite them (`--force` makes new ones; every device must then turn notifications on
   again), and refuses a `secrets/` folder another account may change: run
   `.venv/Scripts/python -m action_agent secure-secrets` first, as it says. After step 3, the
   containers' check for `push` and `page` ([Where to clone, and your
   secrets](#where-to-clone-and-your-secrets)).
3. **Start with the override as well**:

   ```sh
   docker compose -f deploy/compose.yaml -f deploy/compose.page-tailnet.yaml -f deploy/compose.push.yaml up -d
   ```

4. **On your phone**: open the page **from its home-screen icon** (on an iPhone notifications
   reach only the installed page), go to Approvals and tap **Turn notifications on**; allow them
   when the phone asks. The page says "Notifications are on for this device".
5. **Try it**: from a local client, ask for a detail beyond a level whose rule is ask (for the
   demo, `get_details` on errands at `basics` for a caller whose errands are at summary with
   beyond ask). Your phone shows the notification; tap it; the page opens at the card; tap **Send
   once**; the client's `get_answer` with the ticket gets the detail once, and a second
   `get_answer` gets nothing more.

Without the override the page works as before and its Approvals page says notifications are not
set up; cards still wait there.

**The dev override** (`compose.dev.yaml`) is for development and tests only:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.dev.yaml up -d
```

It publishes the data store on `127.0.0.1` at `ports.store_dev` (7401 by default). Docker
does not forward a published port into an internal network, so the override also puts the
store on a second, ordinary network: **while it runs, the store has a route out**. Never
run it for a store that holds your own data. The tests use it under their own project name
(`ark-test`, port 7402) and tear it down.

**The page's dev override** (`compose.page-dev.yaml`) is for development only: it publishes the
page's server on `127.0.0.1` at `ports.page_dev` (7403) and makes it trust any peer, so you send
the identity header yourself ([web/README.md](../web/README.md#development-on-this-machine-the-made-up-life-only)).
It runs the demo's page alone (`--mode demo`; the server refuses development mode for any
other database) and answers only requests addressed to `127.0.0.1` or `localhost`. It never
reaches the gateway (DR-33): the override takes the page off the gateway's network, with no
address or token for it, so its Approvals, Domains and Log pages say the gateway is not there;
and the server refuses development mode beside any gateway that does not answer that it serves
the made-up life, which a gateway serving your own store also refuses on its side.

## The assistant

The assistant (stage G, [assistant/README.md](../assistant/README.md)) is an opt-in override:
Hermes Agent in two profiles (`assistant` for your chat on the page, `assistant-ask` for a caller's
`ask`) on a local model served by the Ark's own Ollama, all on internal networks. The assistant
reaches the gateway's two doors and its Ollama alone; Ollama reaches nothing; nothing is published.

**What it needs.** A GPU Docker can pass through (on Windows, Docker Desktop with an NVIDIA card
and a current driver: nothing more to install). **A 10-12 GB GPU suits the default model**,
`qwen3.5:9b`, which takes about 8.2 GB at its 64K window; a smaller card works slower, or with the
small-GPU settings below (DR-143). About 6.6 GB of disk for the model, 4.5 GB for
the assistant's image, 8.5 GB for Ollama's. If another program uses the same GPU (another model
server, a game), start the assistant only when at least 9 GB are free:

```sh
nvidia-smi --query-gpu=memory.free --format=csv,noheader
```

**Once: pull the model** (the threat model's exception 5: the one-off `ollama-pull` service of the
`model-pull` profile, on a way out of its own only while it runs, into the `ollama-models` volume):

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.assistant.yaml --profile model-pull run --rm ollama-pull
docker network rm ark_model-pull-egress    # its way out (`<compose.project>_model-pull-egress`), left by `run`; nothing else uses it
```

**Then start it** beside the rest (add `--profile demo` and `gateway.mode: demo`, `page.mode: demo`
for the made-up life):

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.assistant.yaml up -d
```

The first build of the assistant's image takes a few minutes (Hermes's installer at its pinned
commit). The page's Chat then talks to it; a local MCP client's `ask` gets worded answers
(answers take from a few seconds to a minute or two on the demo's model; one at a time).

**The model's door** (DR-78): the profiles reach Ollama as `ollama:7430` on `model`, which is the
`model-door` service; it passes model calls alone and refuses Ollama's admin API (create, copy, delete,
pull, push). Ollama itself is on `model-backend` with a read-only root, no capabilities and no privilege
gained.

**The model's settings** (DR-38; the defaults, see "A smaller GPU" below), in the `ollama` service: `OLLAMA_CONTEXT_LENGTH=65536` (Hermes
needs a 64K window, served by Ollama itself), `OLLAMA_FLASH_ATTENTION=1` and
`OLLAMA_KV_CACHE_TYPE=q8_0` (about 8 GB), `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`,
`OLLAMA_KEEP_ALIVE=1m` (the GPU's memory is given back a minute after the last answer). Ollama
listens on 7430 inside its network, never on a port of this machine. Another model: set
`assistant.model` in your settings (`python -m pda.settings env --write`), pull it, restart
`assistant-setup`, `assistant` and `assistant-ask`; it needs tools and a native window of at least
64K tokens.

**A smaller GPU** (DR-143, DR-144). Three settings, each checked by `python -m pda.settings check` and
written to `deploy/.env` by `env --write` (the demo hands them to compose itself):

| Setting | Default | What it does |
|---|---|---|
| `assistant.model` | null: `qwen3.5:9b`, or `qwen3.5:4b` with `small_gpu` | the tag Ollama pulls and serves, and the profiles name |
| `assistant.small_gpu` | `false` | `true`: the smaller model unless `model` names one, and Ollama's cache of the window in 4 bits (`q4_0`) instead of 8 |
| `assistant.num_ctx` | null: `65536` | the window Ollama serves (`OLLAMA_CONTEXT_LENGTH`) and the profiles say, 65536 to 262144: Hermes refuses less, so a small GPU cannot save memory here |

Before it starts the assistant, the demo runs `python -m pda.gpu check`: the card's memory (from
`nvidia-smi`) against the model's estimate at its window. Short of it, it says what will be slower and
which setting makes it smaller, then goes on: it never refuses. On the 8 GB card the default model is
about 200 MiB short (part of it runs on the processor); `small_gpu: true` wants about 4.5 GB. Run it
yourself any time; it changes nothing:

```sh
python -m pda.gpu check
```

Untested on such a card so far (the README's Platforms): an older card (a GTX 10-series) may not do
Ollama's flash attention, and without it Ollama keeps the window's cache at 16 bits, which takes more
memory; the timing printout below shows how it runs.

**The timing printout** (DR-145). The model's door prints one line on its own log after each model
call, numbers alone, never a word of the question or the answer (`docker compose ... logs model-door`):

```
model-door: timing load_s=2.41 first_token_s=3.10 tokens_per_s=21.40 tokens=118 total_s=8.62
```

`load_s` is the model's load (0 once it is loaded), `first_token_s` the time to its first token,
`tokens_per_s` the answer's speed. From Ollama's own figures where its answer carries them; on the
OpenAI-style path the assistant uses, from the door's clock and the answer's token count, with no load
time. After the start the demo makes one short timed call through the door (`python
/door/model_door.py time`, inside `model-door`) and prints its line: the first one loads the model.

**Stop it**, giving the GPU back at once:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.assistant.yaml stop ollama model-door assistant assistant-ask
```

Without the override the gateway answers `ask` with `unavailable` in fixed words, and the page's
Chat says the assistant is not set up. A GPU Docker cannot pass through leaves the model unable to
run; Ollama natively on the machine is possible but gives the assistant a route to this machine,
which the Ark does not set up for you.

## The connector

The connector (stage H, [connector/README.md](../connector/README.md), DR-40 to DR-44) is the door
an outside AI such as Claude signs in through. It is opt-in:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.connector.yaml up -d
# with worded answers too: add -f deploy/compose.assistant.yaml before the connector's file
```

- **Its container** (`ark-connector:0.1-dev`) is on the internal `connector` network alone, which it
  shares with the gateway alone; it runs as an unprivileged user with a read-only root, no
  capabilities, no new privileges, 256 MB and one CPU; its own state (enrolled clients, hashed
  tokens, a spike close) is in the `connector-state` volume. It holds no database credential and
  publishes no port. It is never on `store`, `page`, `gateway-page`, `assistant` or `model`
  (`connector/tests/test_compose_connector.py` checks it with every override added). The
  `connector` network carries no address of this machine (`inhibit_ipv4`, DR-49), so the connector
  cannot reach this machine's own services through that network's gateway. **Upgrading an install
  that ran the connector before stage I's review**: that option changes the network, so take the
  project down once (`docker compose -f ... down`, which keeps every volume) and start it again;
  otherwise compose makes the network again but leaves the running gateway off it, and the gateway
  stops saying so.
- **The gateway** joins `connector` (alias `gateway-for-connector`) and serves its connector
  listener on 7414 to the connector's address alone, with the secret it makes once in the
  `connector-secret` volume (the connector mounts it read-only).
- **Settings**: `connector.caller` (the outside caller a sign-in enrols, `claude` by default; the
  gateway's connector listener serves this caller alone), `connector.public_url` (the address
  callers reach it at: by default derived from the Funnel sidecar's name and `tunnel.tailnet`; until
  that is set `https://ark-connector.invalid`, reachable from nowhere) and `connector.trusted_proxies`
  (the proxies whose `X-Forwarded-For` the rate limits believe; the Funnel override sets its own
  sidecar's address; empty by default, so the connection's own address counts), and `connector.clients`
  (which of the connector's fixed list may sign in: `[claude.ai]` by default; `chatgpt`, **untested**,
  only when you add it, as a caller of its own: [docs/connector.md](../docs/connector.md#untested-clients)).
  Run `python -m pda.settings env --write` after a change; for `connector.clients`, then bring the connector's
  files up again (`up -d`), which recreates the connector and the gateway, both reading `PDA_CONNECTOR_CLIENTS`.
  A client taken off loses its sign-ins at the connector's start (DR-238).
- **Its public address** is the Funnel sidecar's ([below](#the-connector-on-the-internet)). For
  tests on this machine alone, add `-f deploy/compose.connector-dev.yaml`: it serves the connector as `http://127.0.0.1:7405`
  (and gives it an ordinary network for that published port; never with your own data).
- **On your page**: Domains, **Outside access**: the kill switch, **Open sign-ins** before a client
  connects, **Reopen** after a spike close, **Sign every outside client out**; a new sign-in's
  card on Approvals. Stopping the container (`docker compose ... stop connector`) is the second
  way to shut the door; turning the tunnel off (stopping `connector-sidecar`, or Funnel off in the
  admin console) the third.

## The connector on the internet

Stage I (DR-48, DR-49) gives the connector its public HTTPS address: the **Funnel sidecar**, an
opt-in override after the connector's file:

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.connector.yaml -f deploy/compose.funnel.yaml up -d
# with worded answers too: add -f deploy/compose.assistant.yaml before the connector's file
```

- **The sidecar** (`connector-sidecar`, `tailscale/tailscale` pinned by digest) is the threat model's
  exception 1: on the internal `connector` network at a fixed address (the last of
  `tunnel.connector_subnet`, `10.240.74.14` by default, outside the lower half Docker hands out to
  the other containers there, `10.240.74.0/29`) and on one ordinary network of its own
  (`connector-egress`, to Tailscale), publishing no port. It runs in userspace networking (no
  `/dev/net/tun`, no `NET_ADMIN`), with every capability dropped, no new privileges, a read-only
  root, 256 MB and one CPU; its node state is in the `connector-tailscale` volume. It is never on
  `store`, `page`, `gateway-page`, `assistant`, `model`, `push` or `sources`
  (`connector/tests/test_funnel.py` checks it with every override added).
- **Its serve configuration** (`deploy/funnel-serve.json`, checked in) proxies
  `https://<tunnel.connector_hostname>.<your tailnet>` on 443 to the connector alone
  (`connector-for-funnel:7440`), with Funnel on for that one address and nothing else. TLS ends in
  the sidecar, on this machine. The page's sidecar keeps Funnel off. The override gives the connector
  a fixed address too (the one before the sidecar's, `10.240.74.13` by default), and the sidecar holds
  `connector-for-funnel` to it in its `/etc/hosts` (DR-137): while the connector is down (a crash, a
  restart, an upgrade's recreate), claude.ai's requests and their tokens cannot reach a machine on
  your LAN that calls itself `connector-for-funnel`.
- **The trusted proxy**: the override sets the connector's `connector.trusted_proxies` to the
  sidecar's address, so its `X-Forwarded-For` (which Funnel sets to the caller's own address) is
  believed from it alone and each caller has its own rate limit and spike share. The connector
  refuses to start with an https address and no trusted proxy (the local test override's
  `http://127.0.0.1` and the `.invalid` placeholder excepted), and with a trusted proxy but the
  placeholder address (Funnel up, `tunnel.tailnet` unset).
- **Settings**: `tunnel.connector_hostname` (the sidecar's machine name, `ark-connector`; it must
  differ from the page sidecar's and from the connector's own names), `tunnel.tailnet` (your
  tailnet's DNS name; the connector's public address is derived from the two),
  `tunnel.connector_authkey_file` (`secrets/connector_ts_authkey`) and `tunnel.connector_subnet`.
  The auth key file holds the key alone (a carriage return or line feed after it, as a Windows
  editor saves it, is dropped; nothing else may be in it). The auth key is read from its file by
  the sidecar at its start alone: never in the environment,
  in `deploy/.env`, in the settings or in `docker inspect`. After the first sign-in the node keeps
  its own key in its volume (`TS_AUTH_ONCE`); keep the file in place (compose refuses to start the
  sidecar without it), even once you have revoked the key in the admin console.

### Going live: your checklist

Nothing here was tried before you do it: it needs your tailnet and a key. Use a demo deployment
for the first walk (`gateway.mode: demo`, `page.mode: demo`, `--profile demo`).

1. **The tag and Funnel in your tailnet's policy.** In the admin console
   (login.tailscale.com/admin), Access controls: add a tag for the sidecar and allow Funnel for it,
   for instance `"tagOwners": {"tag:ark-connector": ["autogroup:admin"]}` and
   `"nodeAttrs": [{"target": ["tag:ark-connector"], "attr": ["funnel"]}]`. **Give the tag no
   access to anything on your tailnet**: Funnel reaches the sidecar without any access rule, so the
   sidecar only ever receives connections, and a flaw in it reaches none of your devices. No rule
   in `acls` or `grants` may have the tag, `*` or `autogroup:tagged` as a source; the default policy's
   allow-all rule has `*`, so give it `autogroup:member` instead (your people's own devices; a
   tagged machine is not a member), and add a policy test that the tag reaches nothing, for
   instance (with the names of your own devices and ports):

   ```json
   "grants": [
     {"src": ["autogroup:member"], "dst": ["*"], "ip": ["*"]}
   ],
   "tests": [
     {"src": "tag:ark-connector", "deny": ["<one of your devices>:22", "<one of your devices>:443"]}
   ]
   ```

   The admin console refuses to save a policy whose tests fail. DNS: MagicDNS and HTTPS
   certificates on (Part D's step 1 did this for the page). Note the **tailnet DNS name** shown
   there (`<something>.ts.net`). The connector's certificate is published in the Certificate
   Transparency logs as the page's is (`<tunnel.connector_hostname>.<tailnet>.ts.net`, DR-136): set
   `tunnel.connector_hostname` in `settings.yaml` to a name other than the default `ark-connector`
   if you would rather it not say what it is.
2. **The auth key.** Settings, Keys, "Generate auth key": reusable off, ephemeral off,
   **tagged** with that tag. Save it alone on one line in `secrets/connector_ts_authkey` (the folder
   is gitignored; nothing but the key in the file). Never paste it anywhere else. Then lock it:
   `.venv/Scripts/python -m action_agent secure-secrets`, and once the override is up, the containers'
   check for `connector-sidecar` ([Where to clone, and your secrets](#where-to-clone-and-your-secrets)).
3. **The settings.** In `settings.yaml`: `tunnel:` / `  tailnet: <your tailnet DNS name>` (and
   `tunnel.connector_hostname` if `ark-connector` is taken on your tailnet). Then
   `python -m pda.settings check` and `python -m pda.settings env --write`; `deploy/.env` now gives
   the connector `https://ark-connector.<your tailnet>`.
4. **Start the override** (the command above, with `--profile demo` for the made-up life). If the
   project already runs with the connector (stage H's files, without this one), **take it down
   first** (`docker compose -f deploy/compose.yaml -f deploy/compose.connector.yaml ... down`, which
   keeps every volume): this file gives the `connector` network a fixed subnet, so compose makes it
   again, and a running gateway would be left off it (it stops, saying so). Then
   `docker compose ... logs connector-sidecar`: the sidecar signs in, gets its certificate (a few
   seconds) and serves. In the admin console the machine `ark-connector` appears with its tag; if
   Tailscale named it `ark-connector-1` (the name was taken), set `tunnel.connector_hostname` to a
   free name and start again. If the sidecar stops with a permission error under its hardening, note
   the line and see the recommendation in the notes of this stage. Check from any browser:
   `https://ark-connector.<your tailnet>/.well-known/oauth-authorization-server` answers JSON, and
   any other path answers a bare 404.
5. **The leak scan, with Funnel up** (P4): from the repository's root,
   `python -m deploy.leakscan` (add `--project ark`, or your `compose.project`, and `--host-ports 445,3389` to
   try more of this machine's ports: it always tries the Ark's 7400-7499, Docker's API on 2375 and 2376,
   and 22, 80 and 443, never 5432 or 11434). It must end with
   `passed: only the gateway's connector port is reachable from the connector`, naming the Funnel
   sidecar's address as expected if it answers on anything. A line `NOT OK` is something reached
   (a reset counts: something answered at that address) or an internet name the connector
   resolved; a line `NOT TESTED` is an attempt the scan could not make (run it again; if it stays,
   the scan has not passed).
6. **Connect Claude with the guide** (Part J2, DR-57; DR-388): on your page, Domains, Outside
   access, **Connect your actual AI**, and follow its five steps. Choose Claude, then, on Line up, **Open
   sign-ins** (if it says "not on the internet yet", step 3 of this checklist was missed). Nothing is
   given to Claude before the window is open.
7. **Add the connector and pair**, in the guide's step 3, while it counts down the window's time: it
   shows the connector's public address (`https://ark-connector.<your tailnet>/mcp`) with a Copy
   button and an eight-digit **pairing code**. In claude.ai, Settings, Connectors, "Add custom
   connector", paste the address and save it (it follows your account into every Claude client),
   then press Connect on it yourself, once; the sign-in page opens in that browser tab and asks for
   the pairing code: type it there and tap Ask for approval. The page then waits, showing a short code. (Five wrong codes, from anyone, close
   the window; the guide says so and takes you back to step 3. Open it again for a new code.) Never
   type the code into a sign-in page you reached from a link someone sent you, or one you did not
   open moments ago from your own Claude settings: the card cannot tell your claude.ai account from
   someone else's, and that link would connect their account to your Ark (DR-42).
8. **Approve the card**, in the guide's step 4 (it shows the consent card itself; Approvals and the
   notification show the same card): it carries the pairing code you typed and the short code. If
   both match, the client is claude.ai, and the sign-in is the one you started moments ago in that
   tab, **Allow**. Then go back to claude.ai and leave the sign-in tab open: it goes back by itself.
   Once the gateway has registered the sign-in and Claude says the connector is connected, tap
   **Claude says connected** in the guide, which then says "docked". (**Didn't work?**, on every
   step, lists the usual causes and starts again at Open sign-ins.) Anything else, **Not this time**. (The plain controls,
   Open sign-ins and Approvals, do the same without the guide.)
9. **Ask a question on the demo**: in a new chat, ask Claude to use the connector, for instance
   "what errands do I have this week, for planning my weekend" (a purpose). It calls `get_details`;
   the answer is at your levels for the caller `claude`, and the Log page shows the call (door
   `connector`). That is stage I's "Done when". Then try the kill switch on the page: the next call
   is refused.
10. **Afterwards**: to take it off the internet, `docker compose ... stop connector-sidecar` (or turn
    Funnel off for the machine in the admin console, from your phone too); remove the connector in
    claude.ai when you are done with the demo.

**The conformance suite by the public address** (optional, a demo deployment only, never your own
data): start the tests' project with the conformance mode and Funnel,

```sh
docker compose -p ark-test -f deploy/compose.yaml -f deploy/compose.connector.yaml -f deploy/compose.funnel.yaml \
  -f deploy/compose.conformance.yaml --profile demo up -d --build --wait gateway connector connector-sidecar sources
python -m conformance --url https://ark-connector.<your tailnet> \
  --controls "docker compose -p ark-test -f deploy/compose.yaml -f deploy/compose.connector.yaml -f deploy/compose.funnel.yaml -f deploy/compose.conformance.yaml exec -T gateway python -m gateway conformance"
docker compose -p ark-test -f deploy/compose.yaml -f deploy/compose.connector.yaml -f deploy/compose.funnel.yaml \
  -f deploy/compose.conformance.yaml --profile demo down -v
```

It signs in with the window's pairing code from the `window-open` control and reads each code from
the redirect (nothing must reach this machine). The tests' project and your own cannot both run the
Funnel sidecar under one machine name: stop yours first, or give the tests' sidecar another
`PDA_CONNECTOR_HOSTNAME` and `PDA_CONNECTOR_PUBLIC_URL` in its environment, and a fresh auth key
(its volume is the tests' own).

## The action agent's VM

Stage J (DR-50 to DR-55). The action agent's VM is not part of compose: it is a Hyper-V VM on
Windows 11 Pro that you build once, as administrator, with `action_agent/vm/build.ps1`, and a host
process you keep running beside it, `python -m action_agent host` (the VM's proxy, the host-side door
on 127.0.0.1, and the page's controller). Every name, address, port and size is `action_agent:` in
the settings. Your steps, in order, are in [action_agent/README.md](../action_agent/README.md#your-checklist):
free memory and disk, this home's public address, Hyper-V on, the host side, the build as
administrator (from the administrator's copy of the repository, an admin-only folder it makes once at
the commit you pulled: the elevated scripts run from nowhere else), the network check, a look at Hyper-V sockets, then `register-prepare` as your daily account and `register.ps1` once as
administrator for the page's controls (Part J3, DR-64: four SYSTEM tasks you may run, not change; the
"Hyper-V Administrators" group is the fallback, effectively administrator on this machine: the README
says the trade-off).

The page's service carries `PDA_PAGE_VM_LINK=1`: its server listens for the controller on its own
loopback (127.0.0.1:7416 inside the container), with a token it writes at each start to a folder only
its user reads. The controller reaches it by `docker exec -i <the page's container> python -m web
vm-link` (the container found by its compose labels in `compose.project`), so the page gains no
network route. Without the host side running, the Domains page says the VM's controls are not set up.
The development override (`compose.page-dev.yaml`) sets `PDA_PAGE_VM_LINK` to `""`: a page that trusts
any peer on this machine never has the VM's link (the server refuses both together, and the
controller refuses a page container in development mode: DR-55).

**The page's approval key** (Part K's fix round, DR-68): the page's server signs your Do it once on an
action card with an Ed25519 key it makes at its first start on the `page-approval-key` volume, which no
other service mounts (not the gateway's). Removing that volume makes a new key: the host side then reports
`THE PAGE NOW SHOWS ANOTHER KEY` and refuses its approvals until you compare the fingerprints (the page's
log and any waiting action card show it), delete `secrets/page-approval.pub` and start the host side
again, then rebuild the VM. `python -m web approval-key` (run in the page's container) prints the public
key.

**The gate** (stage K, DR-65 to DR-70): the gateway always runs its **act link** on its own container's
loopback (127.0.0.1:7417, a token in its tmpfs, new at each start); the host side reaches it the same
way, `docker exec -i <the gateway's container> python -m gateway act-link`, and carries each action you
approved on its card to the host-side door, and the report back (`--no-act-link` leaves it off). The
gateway gains no network route. After pulling stage K (and its fix round): `python -m store migrate`
once (the table `gateway.actions` and its new columns), rebuild the gateway's and the page's images, run
`python -m action_agent secure-secrets` once as you (it locks `secrets/`; the host side refuses to start
until it is locked: DR-70; then check that the containers still read their secrets, as
[action_agent/README.md](../action_agent/README.md#s6-through-the-real-vm) step 2 says: DR-71), start the host side once (it pins the page's approval key), then rebuild the VM once (its seed carries the
agent's gate, the made-up test page and the page's public key); S6 is in
[action_agent/README.md](../action_agent/README.md#s6-through-the-real-vm).

## Moving to the name `ark`

An Ark of your own made before the rename (DR-311) runs in the compose project `pda`, its settings naming it
(`compose.project: pda`), its store's users and its tailnet names; it keeps running so, with the new image names,
after a rebuild, and `env --write` keeps bare `docker compose` lines in it (`COMPOSE_PROJECT_NAME` in `deploy/.env`).
To move it to `ark`, which is your own step (the installer never runs it):

1. Stop it: `docker compose -p pda -f deploy/compose.yaml <your overrides> down` (never `-v`).
2. Copy each volume into its new name, one line each (the old volume read-only), for example the store's:
   `docker volume create ark_store-data`, then `docker run --rm --network none -v pda_store-data:/from:ro -v
   ark_store-data:/to alpine:3.20 sh -c "cp -a /from/. /to/"`. `docker volume ls --filter
   label=com.docker.compose.project=pda` lists them.
3. Set `compose.project: ark` in `settings.yaml`, then `python -m pda.settings env --write`.
4. Start it as before, with `-p ark`; check it, then remove the `pda_*` volumes yourself once you are sure.

## The conformance suite

`deploy/compose.conformance.yaml` (stage H2, DR-46) is for the conformance suite alone, in the
tests' project, after the connector's two files and with the demo profile:
`python -m conformance.reference` runs it all and takes it down again
([conformance/README.md](../conformance/README.md)). It makes `demo-generate` write the suite's
fixture (`conformance/fixture/life.json`) in place of the made-up life (the rest of the demo profile
reads it as it reads the life), starts the gateway in its **conformance mode** (the fixture's two
callers, a ticket's card lapsing after 30 s, the suite's controls on the gateway container's own
loopback, reached by `docker compose exec` alone: no port is published) and gives the connector the
suite's clients for those callers. The gateway refuses the mode unless it serves the made-up life's
database, so it never reaches your own store; every use of a control is in the log.

