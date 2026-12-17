# Commands an agent runs

Every command an installing agent runs, what it prints with `--json` (or `--agent`), its exit codes, and every
finding code it can give. The installer's design is [docs/designs/install.md](designs/install.md) (sections 5.3
and 5.7); the decisions are DR-177 and DR-178 in [docs/decisions.md](decisions.md). A test holds this page's
code table equal to `pda/install/codes.py` (INS-24), and each command's exit codes to what it returns
(INS-27).

## The envelope

In agent mode, and with `--json` in any mode, a command prints exactly one JSON object on stdout and nothing
else there; what a person would read goes to stderr. `pda/output.py` writes it and `pda.output.validate`
checks it:

```json
{"format": "personal-data-ark/result/1", "command": "ark.install check",
 "version": {"ark": "v0.1.0", "commit": "0a1b2c3", "manifest": 1}, "ok": false, "exit": 1,
 "findings": [{"code": "files.env-stale", "level": "fail",
               "message": "deploy/.env is not what env --write would write now",
               "fix": {"by": "agent", "run": "python -m ark.install --agent apply"},
               "docs": "docs/commands.md#settings-and-files"}],
 "user_steps": [], "data": {}}
```

- `format` names the envelope and its version, raised when a field is removed or renamed. `version` is what
  ran (`ark`: the release tag this commit is at or after, `null` before the first).
- `ok` is true when no finding is `fail`; `exit` repeats the process's exit code.
- Each finding has a `code` (below), a `level` (`fail`, `warn`, `info`, `pass`), a `message` (the code's
  template with the values it names: a key, a file, a service, a count; never a secret's value), a `fix`
  (`run`, a command, or `say`, a step in words; `by`: `agent` when the agent may run it on the user's yes,
  `user` when only the user may) and `docs`.
- `user_steps` are the steps that are the user's alone, each `{"say", "run"?}`: a failure's fix that waits on the
  user, and, with exit 0, a step the engine hands over and cannot see taken (the line for the user's own client,
  `connect.local-line`, and its removal, `connect.local-remove`: DR-234, DR-253); `data` is the command's own payload.

## Exit codes

The installer's subcommands: **0** done (warnings allowed), **1** not done or not well (a failing finding, a
question unanswered, a file not yet applied), **2** refused (elevated, the release gate, not the made-up life, a
project not its own, a secret on the command line, a missing ack, a bad argument, a part not built yet). "Cannot
tell" is a refusal (DR-129). Docker not answering in time during `start` is not done (1, `start.unanswered`),
anywhere else "cannot tell" (2, `install.unknown`; 1 once `connect --off funnel` has changed something, DR-230),
each in the envelope (DR-187). In agent mode the installer never reads stdin and never prompts.

## The installer

`python -m ark.install [--agent] [--json] COMMAND`. A subcommand that a later part of the design builds is
parsed and gated, and refuses with `refused.not-built`, naming its part, until it is built; since Part 9 every
subcommand is built.

`python -m ark.install` with no subcommand is the **wizard**, for a person in a terminal of their own (Part 8.1,
DR-254): the orientation first, every run, and nothing checked, asked, run or written until they say ready; then
`plan`'s opt-in and preflight, every stage's questions with their explanations, `apply`, the Funnel node's key in
`secrets`' own prompt when Funnel is chosen, `start`, and the tour's first step with the command for the next. It
runs these same subcommands in process, so it writes byte for byte what `--agent` writes for the same answers and
keeps every refusal; it never says a secret or a value of the person's own back. Without a terminal it refuses
(`refused.no-terminal`); with `--agent` there is no wizard (`--agent` alone is `plan`). `change ID` is the wizard for
one question and those that depend on it, then `apply` and `start` (DR-255); an agent runs `answer`, `apply` and
`start` instead (`change` with `--agent` is `refused.bad-argument`). An answer that turns a question off (the stand-in
for the model, Funnel off) drops the answers of the questions it no longer asks and names them (`answer.dropped`).
A terminal is a console indeed: on Windows, stdin from `NUL` is none (DR-270). With `--json` the words go to stderr,
`secrets`' prompts among them, and stdout holds the envelope alone.

| Command | Exit codes | Built in |
|---|---|---|
| `python -m ark.install` | 0, 1, 2 | Part 8.1 (the wizard: 0 started, 1 not done, 2 refused) |
| `python -m ark.install plan` | 0, 2 | Part 2.1 |
| `python -m ark.install prepare` | 0, 1, 2 | Part 2.1 |
| `python -m ark.install questions` | 0, 2 | Part 2.1 |
| `python -m ark.install answer` | 0, 1, 2 | Part 2.1 |
| `python -m ark.install explain` | 0, 1, 2 | Part 2.1 |
| `python -m ark.install apply` | 0, 2 | Part 2.1 |
| `python -m ark.install check` | 0, 1, 2 | Part 2.1 |
| `python -m ark.install start` | 0, 1, 2 | Part 2.2 |
| `python -m ark.install tour` | 0, 1, 2 | Part 4.1 |
| `python -m ark.install secrets` | 0, 1, 2 | Part 6.1 |
| `python -m ark.install connect` | 0, 1, 2 | Part 6.1 (`--off funnel`), Part 7.1 (`--off local`) |
| `python -m ark.install change` | 0, 1, 2 | Part 8.1 |
| `python -m ark.install adopt` | 0, 1, 2 | Part 8.1 |
| `python -m ark.install restore` | 0, 1, 2 | Part 8.1 |
| `python -m ark.install doctor` | 0, 1, 2 | Part 9.1 (`--bundle`: Part 9.2) |
| `python -m ark.install stop` | 0, 1, 2 | Part 9.3 |
| `python -m ark.install remove` | 0, 1, 2 | Part 9.3 |
| `python -m ark.install reset` | 0, 1, 2 | Part 9.3 |

## The existing commands

They gain `--json`, printing the same envelope; their exit codes stay as they are (the demo scripts read them).

| Command | Exit codes |
|---|---|
| `python -m pda.settings check --json` | 0, 2 |
| `python -m pda.settings demo-only --json` | 0, 1 |
| `python -m pda.gpu check --json` | 0, 2 |
| `python -m pda.release check --json` | 0, 1 |
| `python -m deploy.leakscan --json` | 0, 1, 2 |

`python -m demo.narrate STEP --json`, `--last --json` and `--sign-out --json` are Part 5.3's: [The mock AI](#the-mock-ai).

## Refusals

A refusal does nothing and exits 2. An outcome after something has changed is never a refusal: it is not done
(exit 1), whatever its code, and a rerun picks up where it stopped (DR-230): `connect.sidecar-left` and anything that
stops `connect --off funnel` once it has begun, a switch whose `down` failed (`start.failed`), Docker not answering
during `start` (`start.unanswered`). The release gate (DR-130) refuses every writing subcommand from a checkout
while this clone's Ark runs from a release copy; an elevated run is refused but for `explain`, `questions` and
`tour`; a secret is never an answer (`python -m ark.install secrets`, typed by the user: [The secret](#the-secret)); an
option that needs its explanation's ack (`connect.local`, `connect.funnel`) is refused without the digest
`explain` handed out for this draft (it keeps a nonce in the draft and makes the digest from it and the explanation's
text: one computed without `explain`, an earlier wording's or another option's is refused; DR-232); the settings variable `PDA_SETTINGS` naming another file is refused. Until the user says
ready after the orientation (design section 4.00), recorded by `answer orientation.done=true`, every subcommand
that checks the machine, asks a question, runs or writes (`questions`, `check` and `tour` among them) refuses
(`refused.orientation`), and `plan` gives the orientation alone, checking nothing and running nothing, the GPU
check included (INS-35).

## The preflight

What `plan` reports and `start` asks first (design section 4.0), in order, stopping at the first refusal: the
system, Python, git, Node.js (without it the page is built in Docker: DR-389), Docker running, on Linux a Docker Engine older than 28 (a warning:
it forwards another machine's traffic to a port published on 127.0.0.1; DR-199) and Compose 2.24.4 or newer, on
Linux whether this account reaches Docker, a release copy in use, the settings serving the made-up life alone, the project `ark-demo`
tied to this install, the ports the options publish, and a settings file not in the engine's form (a warning).

**Before the user's ready** (DR-326), `plan` gives the orientation and, beside it, the machine's own read-only
checks: the system with its status from README.md's Platforms table (Windows 10 is said untested, Windows 11
tested, Linux's core checked by CI; `platform.release()` says 10 for both Windowses, so the build number tells
them apart), Python, git, Node.js, Docker running and Compose. A refusal among them is a finding beside the
orientation (exit 1), never in its place, so the user can install Docker while reading; no GPU is asked, no
settings or git origin read, nothing written, and every command that runs or writes still waits for the ready
(INS-35). Docker that does not answer is said as what it is: on Windows, installed (Docker Desktop's own
`docker.exe`, machine-wide or per user) but not on this terminal's PATH, `preflight.docker-not-on-path` (open a
new terminal); else `preflight.docker-missing`, whose fix gives the line that installs it on this platform (on
Windows `winget install -e --id Docker.DockerDesktop`), then a new terminal.

`plan`, the orientation's ready (`answer orientation.done=true`), `prepare` and `doctor` run with the system's
Python before `.venv` exists, with the standard library alone (DR-308). A command that reads YAML (the settings,
the questions' answers, `apply`, `check`, `start`) refuses there with `preflight.no-venv`, whose fix is `prepare`
and then the Python it names; `doctor` says the same finding, after the made-up life (read from the settings' text),
the versions, Docker and the disk.

## The made-up life

The installer runs the demo alone. Settings that serve your own data, a store marked as holding it
(`PDA_STORE_OWN_DATA`), or a gateway whose health is not `"mode": "demo"` after a start are refused; after such a
start the engine takes the project down (`down --remove-orphans`, never a volume).

## The install record

`build/install/project.json`, written by the first `start` before compose creates anything: the project, this
clone's folder, an install id, the first and the last start's times, and each volume with the creation time
Docker reports. `ark-demo` is this install's only when the record names it and this clone, `docker compose ls`
lists it from this clone's compose files (or not at all), and every volume labelled for it is in the record with
the same creation time. `ark-test` is refused by name.

**A demo installed as `pda`**, before the Ark's names changed (DR-311, DR-361): a record (or, after a `reset`,
`kept.json`) that names `pda` and this clone is an old demo. `plan`, `check` and `doctor` say `install.renamed`, whose
fix is `remove --everything --dry-run`, then `--yes`: nothing in it is the user's, and the demo is installed again
in `ark-demo`. `start` never makes `ark-demo` beside it: it starts the old demo's own stopped containers again, as
they are (no build: `start.old-woken`), so that the removals can read its gateway and its store, and refuses. `stop`,
`remove`, `reset` and `remove --everything` take it by its own names (`pda`, `pda_*`, `pda-*`), with every check
they make of a demo. `remove --everything` carries the model's download over: before `ark-demo_ollama-models` is removed,
it is copied into `ark-demo_ollama-models` (one `docker run --rm --network none` of the Ollama image the old start
pulled, the old volume read-only), which `build/install/kept.json` then names with the pulled images, so the next
first start takes them as it takes a reset's and downloads neither again. Without the Ollama image, nothing is
carried. When the old demo's containers are gone, its store's own-data mark cannot be read: its store's volume is
left, named, for the user to remove by hand. The engine knows the old name for one release.

## Settings and files

`answer` keeps valid answers in `build/install/draft.yaml`, but for the values of the user's own (the tailnet's
name and the connector's machine name): the draft says `given` for each, and the values are kept owner-only in
`secrets/install-personal.yaml`, a private file of rule 4's that `reset` and `remove --everything` remove with the
draft (DR-290; a draft from before has them moved there at its next write). `apply` writes `settings.yaml` (in the engine's
form), `deploy/.env` and `deploy/services.local.yaml`, each only when its bytes differ. A settings file that is
not what the engine last wrote is a hand edit: it is left as it is, and `check` shows the difference with
`adopt` and `restore` as its fixes. The difference is default-deny (DR-186): a key's value only when
the example has the key with a single value that is neither secret nor personal (`pda.settings.PERSONAL_KEYS`,
the manifest's `personal` questions) nor under `sources`, else `changed`; a key the example does not have under
the nearest name it does; a line's text only when it is a plain one-line `key: value` of such a key, every other
line `(a line not shown: it may hold a secret or a personal value)`. Only a file that fails validation blocks.

## Adopt and restore

A hand edit of `settings.yaml` is never overwritten without the user's choice, and never blocks unless it fails
validation (section 5.7, the user's decision 10). Each fix shows the difference first (`--dry-run` writes nothing);
an agent runs it with `--agent` once the user said yes, a person is asked in their own terminal (with `--json` too,
on stderr: only `--agent` skips the yes, DR-270), and without one nothing is written (`refused.yes-in-terminal`); the
input ending at the yes is `adopt.stopped` or `restore.stopped`. Both refuse a file that shows any sign of serving the
user's own data, read before anything else and from a file that does not parse too (`demo.not-demo`; DR-257
amended). Whatever either replaces is kept first, beside it: `settings.yaml.before-adopt-<time>` or
`settings.yaml.before-restore-<time>`, byte for byte, locked to the user, never printed, named by its path alone
(`files.copy-kept`; gitignored; a private file the guide never reads).

- **`adopt`** (DR-256) takes the edit as the engine's answers: refused unless the file validates and serves the
  made-up life. Each question asked with the install's answers takes its key from the file (a value this machine's
  default gives, for a question not answered, is left unanswered); every other key the file sets is kept as written,
  in the draft's `kept`, only when it is one of an allow-list that changes no trust boundary: `assistant.model`,
  `assistant.num_ctx`, `assistant.small_gpu`, `gateway.today`, `page.today`, `ports.page_dev`, `ports.connector_dev`.
  The keys kept are named before the yes (`adopt.kept`, and `kept` in the data). Any other key (a caller's contract
  or level, a store's name or user, a compose project, `connector.clients`, `demo.*`, `action_agent.*`, and a
  password, a secret, a token or a key, a value of the user's own, a source, or a key the example does not have) is
  `adopt.not-kept`, naming the key alone, and nothing is written (the edit stays, and `check` still only warns).
  `settings.yaml` is then written in the engine's form, so comments and layout are not kept (`adopt.layout`), and
  `apply` writes `deploy/` from it; `check` then shows no difference.
- **`restore`** (DR-257) puts the engine's version back: the draft's answers rendered (with the allow-list's keys an
  adopt kept), written over the edit, then `apply`. It is the way out of an edit that fails validation or does not
  parse, so the file on disk need not be readable, unless it shows a sign of the user's own data. The difference it
  shows is default-deny, as `check`'s.

## Starting the demo

`start --dry-run` prints the start line; `start` runs the demo scripts' steps in `ark-demo` (design section 5.5):
the page's mount, the page's build, the record, the model's pull with the local model, `up --wait`, the volumes
into the record, and the gateway's health. The tie is asked again just before the pull and just before `up`, and
only the volumes absent then are recorded; before the `down` that a failed health asks, it is asked again, and a
`ark-demo` no longer provably the install's is left as it is (DR-188). Compose gets a minimal environment, never a
`PDA_*` of the shell (DR-189).

While it runs, `start` says each long step on stderr, one line as each begins (`ark.install start: ...`): the page's
build, the model's pull, compose's `up --build --wait` (the first start builds and pulls the images, often 10 minutes
or more), the Funnel node, and the model's timed call; stdout still holds the one envelope, at the end (DR-344).
`start --dry-run` says so in `data.while_it_runs`, with `docker compose -p ark-demo ps` for a terminal of the user's own.

## The check

`check` compares the files with the engine's render and with `env --write`, validates them, and with
`--containers` reads the running demo: each service's state, every published port on `127.0.0.1` alone, the
gateway's health, and the install record's tie. With Funnel chosen it says the key's state (set, locked, of its
shape, readable by the node's group), and with `--containers` whether the node reads its key inside its container
and the leak scan's last line ([Funnel](#funnel)). With `--containers` it also reads the Funnel node from Docker by
compose's labels, whatever the files or the draft say: running while the answers say Funnel is off, or there at all
while a `connect --off funnel` has not finished, it fails (`funnel.node-running`, naming that command; DR-227). Every
Docker call it makes is a read or runs inside a running container (`docker exec`): it makes no container (DR-231).

## Restarting one service

`python -m ark.install --agent restart SERVICE [--dry-run]` (DR-345) restarts one service of this install's running
line with compose's own `restart` (`docker compose -p ark-demo <the line's files> --profile demo restart SERVICE`), so the
code its container mounts (the connector's, the gateway's) is read again without the full `stop` and `start`. It is
tied as `start` is (this install's `ark-demo`, running: `restart.not-running` otherwise), the service must be one of the
running line's (`restart.refused`), and the Funnel node is refused: it comes up only through `start`, beside a
gateway that has just said demo (INS-22). After the restart the gateway's health is held to demo as `start` holds it
(anything else takes the project down, never a volume, and refuses). `--dry-run` says the line and restarts nothing;
the agent runs it on the user's yes. Nothing is stopped but that service, and nothing is removed.

## Doctor

`python -m ark.install doctor [--containers] [--since HOURS]` (design section 5.7; DR-272, DR-273, DR-281) says what is
wrong with the running demo now, and is what an agent runs first when something breaks, before it guesses. It
**reads only**: it writes no file, starts, stops or recreates no container, runs no `git fetch` and opens no network
beyond Docker's own socket; with `--containers` alone it runs `check`'s two reads inside the running containers (the
gateway's health, and with Funnel the node's `test -r` of its key, each printing a word). It never takes a fix and has
no `--fix`: each finding names its fix, `by: agent` (the agent runs it on the user's yes) or `by: user`.

It reads, in order: **the made-up life** from the files alone (settings serving your own data, read from a file that
does not parse too, or a store marked as holding it, give `demo.not-demo` or `demo.store-own` and **nothing else is
read**); **versions** (the commit, the manifest, Python, the system, Docker, Compose: `version.compose-old`); **the
settings and files, the secret, the GPU and where it runs from**, as `check` says them; **the install record**
(`install.tied`, or `install.not-ours`, after which nothing of that `ark-demo` is read); **the containers** of the running
line (`containers.down`, `containers.unhealthy`, `containers.restarting`), their **logs** (`logs.unbounded` for a
driver other than Docker's bounded `local`, `logs.errors`), their **published ports** (`ports.published` beyond
127.0.0.1) and **the connector** (`connector.both` for both overrides in one line, `connector.funnel-on` with its days
on every run while Funnel is on, `connector.untested-client`); **networks** (`networks.overlap`: the demo's fixed
subnets against this computer's own networks, never shown, and the other Docker networks); **the tour and the mock
AI** (`tour.unfinished`; `mockai.signed-out`, told by the sign-in file's presence alone, never its contents); and
**disk** (`disk.low` below 10 GB free on the clone's drive, `disk.full` below 2 GB, and `docker system df`).

**Errors by kind, never by text** (DR-273). Each service's log of the window (the last 24 hours, or `--since HOURS`)
is read in doctor's own process with `docker compose ... logs --since <time> --timestamps --no-color --no-log-prefix
SERVICE` and counted against a fixed table: a Python traceback (once, its frames and its exception line its own),
the store's `FATAL`, the model's out of memory, a Tailscale node's refused key, and `other` for a line with an error
mark that matches none. The output is the service, the kind, the count and the first and last hour; never a line, a
part of one or a match. The connector's refusal totals (DR-138) are counted apart as refusals (`data.refusals`).

Exit codes: 0 nothing fails (warnings allowed), 1 a finding fails, 2 refused (elevated, the orientation not answered,
`PDA_SETTINGS` naming another file, a bad argument).

## The support bundle

`python -m ark.install doctor --bundle [--out FOLDER]` (design section 5.7; DR-274, DR-275) writes **one `.txt` file
with one JSON block**, `build/install/pda-support-<UTC date and time>.txt` (or the same name in FOLDER, which must be
there), for you to read and then attach to a GitHub issue or give your AI. It holds the **versions** (the commit, the
manifest, the system and its release, Python, Docker, Compose, Desktop or Engine, Node, the GPU, and whether `origin`
is the project's own address, yes or no); every **setting** of `settings.example.yaml`, its value only when the key is
on `BUNDLE_SHOWN` (`assistant.*`, `gateway.mode`, `page.mode`, `compose.project`, `connector.clients` and the subnets)
and the value is plain, every other key `default`, `changed` or `empty` (keys the example does not have counted, never
named); **the draft's install-only answers**; **whether the install record ties `ark-demo`** (yes or no); **doctor's
findings**, each message with only the values of the engine's own it may carry (a service, a count, a kind, a file),
every other `<not shown>`; **recent errors** by service, kind and count, since the demo was last started, up to 7 days
back, the window named; and each container's state, health, restarts and image tag. This clone's folder is written
`<clone>` and the home folder `<home>`.

It never holds a secret, a token, a login, an address (mail, or an IP of this computer), a hostname you chose, your
tailnet's name, the `origin` URL, a path under your home folder, a made-up record or a log line's text. **The privacy
check runs before it is written**: the bundle is rendered in memory and `scripts/privacy_check.py`'s checker runs over
it, with your private terms when `PDA_PRIVATE_NAMES` names a file; any finding refuses it, nothing is written, and the
output holds the findings' kinds and line numbers alone (`bundle.refused`, exit 1). A text holding the check's allow
marker is refused before the check runs. The engine never uploads it: the agent is given its path, its size and a
summary by section (`bundle.written`), and asks you to read it first. The issue template
(`.github/ISSUE_TEMPLATE/bug_report.yml`) asks for it, with a box to tick that you read it, and says never to paste
`settings.yaml`, `deploy/.env`, `secrets/`, `build/install/mock-ai/` or a log's text.

The file is written whole or not at all: to a scratch file beside it, then moved onto its name; a write that fails
(a full disk, a folder it may not write) leaves nothing (`bundle.not-written`, exit 1).

Exit codes: 0 written, 1 refused by the privacy check or not written (nothing left), 2 refused (as `doctor`, or
`--out` naming no folder, or `--since`: the bundle's window is fixed).

## Removing the demo

The engine's undo (design section 5.9; DR-276 to DR-280): four levels, each a subcommand, each listing what it will
remove and what it keeps before it does anything. They are an agent's safe undo, in place of `docker compose down
-v`, `docker volume rm` or `docker system prune`, which the guide never runs.

| Level | Removes | Keeps |
|---|---|---|
| `stop` | nothing: every container of `ark-demo` stopped (`sources` and the made-up life's services among them) | everything; `start` brings it back |
| `remove` | the mock AI's sign-in (signed out), the project's containers and networks (`down --remove-orphans`, every service of the line's `--profile demo` among them), the Ark's own built images at this clone's tag (`ark-*:<PDA_IMAGE_TAG>`) that no container outside the project was made from | every volume, `settings.yaml`, `deploy/.env`, the draft, the install record, the key's file, the images pulled from registries |
| `reset` | what `remove` removes; `settings.yaml` when it is the engine's form (a hand edit is left, and named), `deploy/.env`, `deploy/services.local.yaml`, `build/install/` with the install record last; every volume of `ark-demo` but two | `ark-demo_ollama-models` (the model's download) and `ark-demo_connector-tailscale` (the Funnel node's identity), named in `build/install/kept.json` so the next first start takes them; the key's file; the pulled images; the clone |
| `remove --everything` | what `reset` removes, every volume of `ark-demo`, `secrets/connector_ts_authkey`, the page's mount when it is the default `build/model-quality` and the install record says a start made it, and the pulled images (`postgres`, `python`, `ollama/ollama`, `tailscale/tailscale` at the pinned versions) that the install record shows the install pulled, by their digest reference, and no container outside the project was made from | the clone's folder (the engine runs from it; yours to delete, named), a pulled image that was here before the install (named), every `repo:tag` reference (`postgres:17.11-alpine` and the like: a pull of your own), `build/model-quality` when it was there before the installer's first start (the Model quality nights' cards, the red team's reports: named, `remove.kept`), anything outside Docker and the engine's own files |

The copies `adopt` and `restore` kept (`settings.yaml.before-*`) are kept by every level, and named: yours to delete.
After `reset`, the installer begins again with the orientation; `remove --everything` alone needs neither it nor a
start then: it removes exactly what `build/install/kept.json` names (its two volumes, with the tie's checks, the
pulled images it carries, the page's mount when it says a start made it) and kept.json itself, last (DR-294).

Every compose call that names the line passes the profile its `up` passed (`--profile demo`): a `stop` or `down`
without it leaves `sources` and the made-up life's services running, their volumes in use (DR-291).

**Only what the installer made.** `ark-demo` must be this install's by its record, its compose files and its volumes, and
the settings must serve the made-up life: an `ark-demo` it did not make is refused whole (`install.not-ours`), `ark-test` by
name. Before a level removes a volume (`reset`, `--everything`), the gateway's health, read now, must say demo: a demo
that is stopped or gone is `remove.needs-start` (the agent runs `start` on your yes, then the level), any other answer
`demo.health`. Before the store's volume goes, its own-data mark (`pda.own_data`, which a `store migrate` with your
own data sets and nothing unsets) is read from the store itself, through its container: set, the level is refused
(`demo.store-own`); not read, it is refused too (`remove.mark-unread`), whatever the settings say (DR-293). A volume
is removed only when it is labelled for `ark-demo`, the record holds it with its creation time, and
its name is one the installer's compose files declare; any other is left and named as yours to remove by hand
(`remove.left`). An image is removed only when the install record is there and no container outside `ark-demo` was made
from it (`remove.kept` otherwise): a clone that never started removes none. A pulled image is removed only by its
digest reference, and only when the record shows the install pulled it (absent before a start, there after it); one
that was here before is kept and named (`remove.kept`), and a `repo:tag` reference is never removed. A file or folder
only from the list above, inside the clone: a link, junction or other reparse point that leads out of it refuses the
whole level (`remove.link-out`), and one inside is removed itself, never followed. The Tailscale node, its tag and policy, the connector in your AI's settings and a Claude
Code entry (`claude mcp remove --scope local ark`) are yours, named (`remove.user-side`) and never touched. A demo the
demo scripts made is never the engine's: `scripts/demo.ps1 -Down` or `sh scripts/demo.sh --down`.

**Your yes.** `--dry-run` lists the steps (`data.remove`, each as it would run) and what is kept (`data.keep`) and
changes nothing; `--yes` then runs those same steps, call for call. An agent shows you the list, and on your typed yes
runs `python -m ark.install --agent LEVEL --yes`; with `--agent` and no `--yes` nothing is removed
(`remove.needs-yes`, exit 1). Run by a person, the level asks in your own terminal (a console indeed), `reset` and
`--everything` by typing `yes`; `--yes` is an agent's and never stands for a person's answer, and without a terminal
nothing is removed (`refused.yes-in-terminal`). After the yes, and before the first step, what is there is read
again (the tie, the health, the links, the images): a list other than the one you said yes to runs nothing
(`remove.changed`, exit 2; run it again). A step that fails once another has run is not done (`remove.failed`, exit 1;
`data.removed` lists the steps taken, `data.failed` names the one that failed): the install record goes last, so a
rerun picks up where it stopped.

Exit codes: 0 done, listed (`--dry-run`) or nothing to do, 1 not done (no `--yes`, your no, or a step that failed),
2 refused.

## The tour

`python -m ark.install --agent tour` gives the tour of the running demo one step at a time (design section 8.2),
its words from the tour manifest (`pda/install/tour.py`), where it stands kept in `build/install/tour.json`. Each
step names a page and what the user does there, says what happens and why from the documents it lists, and
offers its topics for `explain`; every action on the page is the user's, and the tour waits. It never reads the
page's API, the gateway or the store, and asks Docker reads alone (DR-204): the install's tie as `start` makes it
(`compose ls`, `volume ls`, `volume inspect`; an `ark-demo` with a volume the install record does not hold is
`install.not-ours`), then `compose ps` of the line: whether every service of this install's `ark-demo` is running
(else `tour.demo-down`, exit 1, nothing changed) and whether Funnel is in its line. The end step says what was
found (running on 127.0.0.1, running with Funnel, down, or not told) and names addresses only while it runs.
While Funnel is on, or when that cannot be told, the `connect` and `end` steps and `tour --end` carry
`data.reminders` with its closing words in the wording for what was found, each naming `python -m ark.install
--agent connect --off funnel` (`by: agent`, on the user's yes; DR-205, DR-222). The end step's `commands.come_back` is the
guide's command (`by: agent`). A step whose needs this install does not have (the demo page, the mock AI, an
assistant) is passed over and said (`tour.needs`), with what it would show; `real-use` and `end` need nothing.
The mock AI's steps name `python -m demo.mockai` (`mock_ai.window`: the mock AI's page, started once in the user's
window; DR-332) and `python -m demo.narrate --last --json --step STEP` (`mock_ai.verdicts`, the guide's: it reads that
step's verdicts and runs nothing); each step's `user_does` names the page's step and its buttons; a step that
shows something carries `pictures` (DR-380): each with its `image` in the clone (a diagram under `docs/images/`, or a
screen under `docs/images/screens/`, which `scripts/screenshots.py` takes again against made-up values), one
sentence `alt`, and a diagram's `text` for a terminal; the
end step, with the mock AI chosen, names `python -m demo.narrate --sign-out` (`commands.sign_out`): [The mock
AI](#the-mock-ai).

**The mock AI's verdicts gate its steps** (DR-325). A plain `tour` marks a mock AI step done only when that step's
verdicts passed since the step was given; missing, still running, interrupted, failed (a failed check, a change not
seen in time, a lapsed or refused sign-in) or older than the step leave it not done: the same step is given again
with `tour.step-unfinished` (exit 1), which says what the verdicts say and offers `tour --repeat STEP` and `tour
--skip STEP`, on the user's word. The engine reads them through `demo.narrate.verdicts_of(clone, step)` alone (the
window's `last.json` today), so the gate holds however the verdicts come to be kept. A mock AI step past sign-in,
given while the mock AI holds no sign-in (its tokens' file's presence alone, as `doctor` reads it), and a step whose
verdicts say it is not signed in, name the sign-in step first (`tour.sign-in-first`). A step given by `--repeat` is
marked done by the next `tour` once its verdicts pass (a told step at once); `--skip` still goes on without them. A
mock AI step whose verdicts passed while the tour was paused (the 30 minutes below, `--end`) is done: the next `tour`
gives the step after it (DR-394).

| The user says | The guide runs | The engine |
|---|---|---|
| "next", "go on" | `tour` | marks the step it gave in order done and gives the next; a mock AI step only once its verdicts passed since it was given, else it gives the step again and says what they say (`tour.step-unfinished`, exit 1, DR-325); after `tour --end`, after a step given aside, or more than 30 minutes after the step was given, gives that step again (`resumed`, DR-207); on the end step, it finishes |
| "stop", "later" | nothing | keeps `tour.json`; `tour` next time resumes at the step |
| "I'm done", "I'm leaving" | `tour --end` | the closing words; with Funnel on, its reminder; works with no tour started |
| "skip this" | `tour --skip STEP` | marks it skipped, offered again only by `--step`; skipping the current step gives the next |
| "again", "repeat that" | `tour --repeat STEP` | gives it again, from its start; the next `tour` marks it done (a mock AI step once its verdicts pass, DR-325) and gives back the step the tour stood at; a step given by `--step` is never marked done by it |
| "what is this?" | `explain TOPIC` | one of the step's topics, quoted from the documents |
| "show me the list" | `tour --list` | every step, its state and what it needs |
| "start over" | `tour --reset` | removes `tour.json` alone |

## The secret

`python -m ark.install secrets [--replace NAME] [--open-window]` (design section 6; DR-218, DR-219). The one secret
the installer asks for is the Funnel node's Tailscale auth key, `connector_ts_authkey`, and only with
`connect.funnel`. **It is typed by the user, into a terminal window of their own, never given to the agent**: the
prompt reads it without echo (`getpass`), strips one trailing line end, checks its shape (it begins `tskey-` and
holds letters, digits, `-` and `_` alone), writes it to `secrets/connector_ts_authkey` locked from the start, in a
locked folder, and runs `secure-secrets` over the secrets folder, `settings.yaml` and `deploy/.env`. The same prompt
takes the user's tailnet's name (`tunnel.tailnet`, theirs, not a secret) when they would rather not give it in the
chat; it is kept in `secrets/install-personal.yaml`, never in the draft (DR-290).

In agent mode (and with `--json`) it never prompts and never reads stdin: `data.secrets` gives each secret's name,
`state` (`set` or `missing`), `locked`, `shape` (true when it begins `tskey-`) and `readable` (on Linux's Docker
Engine, by the node's group 10001), never a value, a length, a part or a digest; `data.personal` says `given` or
`missing` for the tailnet and the connector's machine name (`tunnel.connector_hostname`, personal too; the prompt
takes it the same way, Enter keeping `demo-mcp`). A missing key is `secrets.missing` (exit 1), a `user_steps` entry with the command the
user runs in their own window (`.venv\Scripts\python -m ark.install secrets` on Windows, `.venv/bin/python -m
ark.install secrets` elsewhere); the agent runs `secrets` again once the user says done. `--replace NAME` asks again
for a key that is set (`secrets.replace`). On Windows `--open-window` opens that prompt in a console window of its
own (`secrets.window`, exit 1), whose output never reaches the agent. A key that is not locked is
`secrets.unlocked` (`python -m action_agent secure-secrets`, the agent's on the user's yes), one of another shape
`secrets.shape`, and on Linux one the node's group cannot read `secrets.group`: the one-time `sudo groupadd -g
10001 ark-secrets && sudo usermod -aG ark-secrets "$USER"`, then signing out and in, the user's alone, named and
never run. A write that failed leaves no `.new` file beside the key's; one a crash left is `state: partial`
(`secrets.partial`, exit 1, the user's: typing the key again replaces it; its contents never read; DR-233). Run by a
person outside a terminal, it refuses (`secrets.no-terminal`, exit 2). With no option that needs a secret it says so
(`secrets.not-needed`, exit 0), unless Docker shows the Funnel node running: then the key is still needed and
`funnel.node-running` says so (DR-227); a node in an `ark-demo` that is not this install's (the tie is asked first) is
another `ark-demo`'s, said so (`funnel.node-other`, the user's) and never this install's to keep a key for (DR-295);
when the tie cannot tell whose it is, it says that (`funnel.node-unknown`, the user's: DR-301).
`apply`, with Funnel chosen and the key in place, runs
`secure-secrets` too and says its lines (`secrets.secured`, this clone's folder shown as `<clone>`).

## Funnel

`connect.funnel`, answered with the ack its explanation was handed out with for this draft (INS-21, DR-232; `explain
connect.funnel` gives what it exposes as design section 9.4's Funnel part in full), puts `deploy/compose.funnel.yaml` and
`connector-sidecar` in the start line in place of the dev connector's override (DR-220). `start` then needs the
tailnet's name (`funnel.tailnet-missing`, exit 1) and the key set, locked, of its shape and readable by the node
(the `secrets.*` codes, exit 1), and, when the project answers, a gateway in demo mode (`demo.health`, nothing
changed); it brings up every service but the node, holds the gateway's health to demo (else it takes the project
down, as for any start), and only then the node. A start whose connector override differs from the running line's
takes the project down first, its volumes kept (`start.switch`); a `down` that fails, or leaves anything in
`compose ps --all`, stops it there (`start.failed`, exit 1, nothing brought up; DR-228). A start with Funnel already
on stops the node before the rest is brought up, and brings it up last again (DR-229). Its output carries `funnel.on`, the leak scan for
the agent to run (`funnel.leakscan`: `python -m deploy.leakscan --project ark-demo` must end with `passed: only the
gateway's connector port is reachable from the connector`), `secrets.revoke`, and `data.reminders` with the tour's
words for the moment Funnel is set up (`FUNNEL_FOR_DEMO`, naming `connect --off funnel`). `check` says the key's
state, and with `--containers` whether the node reads its key inside its container (`test -r`, never the key) and
the leak scan's verdict (`leak.*`): the connector's own scan alone, through the engine's docker with compose's
minimal environment, never `--each`, whose throwaway containers `python -m deploy.leakscan --each` makes by hand
(DR-231). Funnel stays on until it is turned off.

`python -m ark.install connect --off funnel` (DR-221, DR-227) takes it down, the node first, by what Docker shows
(`docker ps --all` by compose's labels, whatever the files or the draft say): the off recorded in the draft as asked,
each node container stopped and removed (`docker stop`, `docker rm`) and Docker asked again; a node that will not go
is `connect.sidecar-left` (exit 1, not done), with Funnel still on in the files and `check --containers` naming it
until a rerun turns it off. Only then the files: `connect.funnel` answered no and Funnel's own answers
(`tunnel.tailnet`, `tunnel.connector_hostname`, `connect.clients`) dropped from the draft, then `apply`, so no public
address is left in them; and while the running line holds Funnel, the running line taken down (its volumes kept),
the line without Funnel brought up (the connector on `127.0.0.1:7405` again with the mock AI), the gateway's health
held to demo, and the node's absence checked again. Anything that stops it after it has begun is exit 1 (DR-230).
Turning Funnel on again asks for its explanation again.
It keeps the key's file and the node's identity (`connector-tailscale`) and names the user's side
(`connect.user-side`): the node, its tag and policy in the tailnet, and the connector in the AI's settings. With
Funnel already off, and no node running, it changes nothing (`connect.off-already`, exit 0). `connect --off local` is
[the local entry](#the-local-entry)'s. It never runs a Tailscale command.

## The local entry

`connect.local: stdio` (design section 4.4; DR-234 to DR-236) is Claude Code on this computer, asking the demo as the
caller `desktop` through the gateway's local entry: nothing is published and nothing is started for it. Answered with
the ack its explanation was handed out with for this draft (INS-21, DR-232), the engine gives the client's setup, one
line for the user's own terminal in this clone's folder (`connect.local-line`, in `user_steps` and in `data.client`
with the command and its arguments), with this clone's absolute path. On Linux it is sh's line:

```sh
claude mcp add --transport stdio --scope local ark -- docker compose -p ark-demo -f <clone>/deploy/compose.yaml exec -T gateway python -m gateway stdio --caller desktop --demo-only
```

On Windows the line is for PowerShell, Windows' own terminal (`data.client.shell`, and the finding says so):
backslashes, no `cmd /c`, a path with a space in single quotes (literal in PowerShell), and the `--` quoted as `'--'`
(both PowerShells drop a bare `--` before a `.ps1`'s arguments, and npm's `claude` is `claude.ps1`). A second form
for Git Bash is given beside it (`data.client.git_bash`, and in the finding's words): forward slashes and sh's quoting
(DR-251, DR-252):

```powershell
claude mcp add --transport stdio --scope local ark '--' docker compose -p ark-demo -f C:\ark\deploy\compose.yaml exec -T gateway python -m gateway stdio --caller desktop --demo-only
```

**Without `claude`, and the Claude desktop app** (DR-320). The engine looks for `claude` on the PATH first: Claude
Code inside the Claude desktop app puts none there. Without it, `connect.local-no-claude` (a warning) says so, and
the line is still given. Beside the line, always, is the **Claude Desktop route** (`connect.local-desktop`, in
`user_steps`, and `data.client.desktop`): one `mcpServers` key holding the `ark` entry, with the line's own arguments
and `docker` by its full path where this computer shows one (on the PATH, or on Windows Docker Desktop's own
`C:\Program Files\Docker\Docker\resources\bin\docker.exe`, or a per-user install's under
`%LOCALAPPDATA%\Programs\DockerDesktop`): Claude Desktop starts the command with the PATH it was
started with, so a full path keeps working when Docker came after the app. For example:

```json
{"mcpServers": {"ark": {"command": "C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe",
  "args": ["compose", "-p", "ark-demo", "-f", "C:\\ark\\deploy\\compose.yaml", "exec", "-T", "gateway", "python", "-m",
           "gateway", "stdio", "--caller", "desktop", "--demo-only"]}}}
```

The words point to the app's own page (Settings, then Desktop app, then Local MCP servers, then Edit config), not to a
file's path, which differs between installs; the key goes at the top level of the file, and where `mcpServers` is
already there, the `ark` entry alone goes inside it. The app's Code tab shares these servers, so its sessions get the
Ark's tools too, and the finding says so. The engine never writes the app's file: the step is the user's.

The line is given only for a clone whose absolute path holds ASCII letters, digits, spaces and `_ . - : \ /` alone:
anything else (`$`, a backtick, a quote of any kind, a percent sign, `;`, `&`, `|`, brackets, a newline, a non-ASCII
letter) is refused before Docker is asked, by `answer` (nothing kept) and by `start` (nothing started), and no line is
given (`connect.local-path`, exit 2): the clone is moved to a plain folder first (DR-250).

It changes the client's settings, so it is the user's to run, never the agent's, and the engine never runs it. The
local scope keeps the server in the user's own Claude Code file for this folder alone and writes nothing into the
clone. The engine gives it only for this install's `ark-demo` (the tie: an `ark-demo` it cannot tie, or Docker that cannot be
asked, is refused and nothing is kept) beside a gateway whose health says demo (`demo.health` otherwise, nothing
kept): `answer` gives it while the demo runs; before the demo runs it keeps the answer and says `start` gives it
(`connect.local-after-start`), and `start` does, after the health it holds to demo. The entry itself serves the
made-up life alone (`--demo-only`: it asks the gateway's health when it starts and before each call, and refuses a
gateway serving anything else; each call it sends says `demo_only`, and the gateway's local listener refuses such a
call itself, `409 {"error": "not-demo"}`, unless it serves the made-up life: DR-253); it runs as `desktop`, with `desktop`'s levels on the Domains page and its calls in the
Log; it is handed no token: the token stays on the gateway container's tmpfs. Exit 0: the engine's part is done, and
it cannot see whether the line was run.

`python -m ark.install connect --off local` (DR-236) sets the answer back to `none` and drops its explanation's nonce
(turning it on again asks for the explanation again). Nothing ran for it, so nothing is stopped and Docker is not asked
(`connect.local-off`). The server added to the client is the user's to remove: the engine names `claude mcp remove
--scope local ark`, run in the same folder, and for Claude Desktop the `ark` entry deleted in its Local MCP servers
settings (or with its trash icon there) and the app restarted (`connect.local-remove`); `remove` takes everything else. `answer
connect.local=none`, when the answer was `stdio`, names the same removal (`connect.local-remove`, DR-253).

## The mock AI

`python -m demo.narrate STEP [--json]` (design section 8.3; DR-209 to DR-216) plays an outside AI against the
demo, as the caller `claude`, over the demo's connector on 127.0.0.1 (the dev override; `tour.mock_ai`). Its steps
are the tour's: `sign-in`, `levels`, `ticket`, `plate`, `ask`, `switch`; their calls are `demo/script.py`'s, the
walk-through's own script. In the user's window it prints each request, the gateway's answer exactly as returned,
and lines of its own marked `mock AI`; where the user acts on the page it names the page and the control and asks
the gateway again every 10 seconds, for up to ten minutes, until the answer shows the change. It never reads stdin,
never drives the page and never answers a card.

With `--json` it prints the envelope, its `data` the step's verdicts alone: for each answer its `status`, `level`,
`reason`, whether it carried a ticket, and counts (`placeholders`, `contacts`, `made_up`: the made-up life's names
and contacts found, none at `summary` or `basics`), each `passed` or not; each wait (`act`, `page`, `control`,
`seen`, `polls`); never a record's text, a ticket's id or a token. Its own fixed lines go to stderr then, and no
answer. `sign-in` opens the connector's sign-in page in the user's browser and listens on
`http://127.0.0.1:7406/ark-demo/callback` (for itself alone: a port another program holds is
`narrate.callback-taken`) until the callback on that path with its own `state` comes, anything else answered 404,
each connection given five seconds, for up to ten minutes; the pairing code is typed in the browser, never into the
mock AI. The code is exchanged at `/token` once, never sent again after a dropped connection; the tokens are kept
locked in `build/install/mock-ai/`, the host's own (0600 on POSIX; rule 4: never read by a guide). Before each
request an access token with less than ten minutes left is refreshed, once, and the new pair kept; a refresh refused
or a 401 in the middle of a step is `narrate.lapsed` (exit 1).

**One mock AI at a time** (DR-214). A step, or `--sign-out`, holds an exclusive lock in `build/install/mock-ai/`
(the operating system's, let go when the process ends, however it ends); a second one is refused,
`narrate.running` (exit 2), naming the step that runs. Every step's run keeps its verdicts, exactly what its
`--json` prints, in `build/install/mock-ai/last.json`. **The guide never runs a step**: it gives the user the
step's command for their window and, once the user says the step is done, reads that window's verdicts with
`python -m demo.narrate --last --json`, which runs nothing, opens no connection, asks Docker nothing and holds no
record's text. `--last` exits as the run it reports did; while the step still runs it is `narrate.in-progress`
(info, exit 1), a run that ended without its verdicts `narrate.interrupted` and none `narrate.no-last` (exit 1).

**`--sign-out`** (DR-216) deletes the mock AI's tokens from `build/install/mock-ai/`, asking nothing and opening
no connection (`narrate.sign-out`, exit 0; exit 2 while a step runs). The connector has no revocation endpoint: the
tokens it issued lapse there (the access token within an hour), or end at once with **Sign every outside client
out** on the Domains page. `remove`, `reset` and `remove --everything` call it ([Removing the demo](#removing-the-demo)).

It refuses (exit 2) as the engine does: settings or a store not on the made-up life, a release copy in use, the
tests' project, an `ark-demo` the install record does not tie to this clone (`install.not-ours`, `install.unknown`), the
demo without the mock AI's connector (`narrate.no-mock-ai`) or with Funnel (`narrate.funnel`), a gateway whose
health is not `demo` (`demo.health`), and a connector publishing anything but one address on 127.0.0.1
(`narrate.connector-address`: the address it asks is the running connector's, from `compose ps`, not the
settings'); its Docker calls are the tie's reads, that health and `compose ps` alone. A demo that is not running is
`narrate.demo-down` (exit 1). A `build/install/mock-ai/` another account could change is `narrate.unsafe` (exit 2).
Exit codes: 0 the step passed (`narrate.passed`), 1 not (a check, a wait of ten minutes, not signed in, a lapsed
sign-in, no answer from the connector), 2 refused.

### The mock AI's page

`python -m demo.mockai` (DR-330; [the design](designs/mock-ai-page.md)) plays the same mock AI in a browser window
beside the Ark's page: run once, in a window of the user's own, for the whole tour. It serves one page on
`127.0.0.1:7406`, the address of the sign-in's callback, opens the browser on it (`--no-browser` prints the address
alone) and keeps running until the window is closed, Ctrl+C is pressed or **Stop** is pressed on the page. On the
page the user signs in (the same client, callback and tokens as above), sends each step's questions (demo/script.py's
calls, unchanged, each when the user presses its button) or a question of their own (`ask`, or `get_details` with a
domain; the purpose is fixed), and sees each answer whole, under a line of what crossed, worked out by code from the
gateway's footer. Nothing waits on a timer. It holds the one-at-a-time lock while it runs, as `page`: a narrated step
is `narrate.running` meanwhile, and the page is refused while a step runs. It runs against the installer's `ark-demo`
alone, through the same refusals, checked before it serves and again before each send.

**Verdicts, per step.** Each send keeps that step's verdicts in `build/install/mock-ai/verdicts.json` (each answer's
tool, status, level, reason, ticket or not, counts, pass or not; never an answer's text, a ticket's id or a token)
and its state: `passed` once each of the step's script calls has an answer that passed, in the script's order;
`in-progress` while some are missing (`narrate.on-the-page`, info); `failed` when an answer failed its check. It also
keeps the step's verdicts in `last.json`, so `--last` says the last thing the mock AI did. **Start again** on the
page clears a step's verdicts. Free questions are counted (how many, at which levels, how many refused), never
listed, and decide no step. With Outside access off, the connector refuses before a question's session opens: the page
shows its words as the answer, `refused` with `connector-off` (DR-395). `python -m demo.narrate --last --json --step STEP` prints one step's verdicts, the newer
of the page's and the window's, with `data.page` saying whether the page runs (`running`, `stopped`, `none`); it runs
nothing, opens no connection and asks Docker nothing. The tour's gate reads the same through
`narrate.verdicts_of` (DR-325). Exit codes: 0 the step passed, 1 not (in progress, failed, none).

**Safety.** Bound to 127.0.0.1 alone. The page's address carries a fresh random key per run in its fragment (never in
a request line, a log or a referrer); every API call must carry it in the `X-Mock-AI-Key` header, or it is a bare
403 before any route. The `Host` must be `127.0.0.1:7406` or `localhost:7406`; a `POST` must carry that address's
`Origin` and a JSON body (a form's body is 415). Every response carries a strict Content-Security-Policy,
`Referrer-Policy: same-origin`, `X-Frame-Options: DENY`, `nosniff` and `no-store`. Answers live in its memory and the
browser tab alone: never written to a file, logged or printed. The API never returns a token.

| Command | Exit codes | Built in |
|---|---|---|
| `python -m demo.narrate STEP` | 0, 1, 2 | Part 5.3 |
| `python -m demo.narrate --last` | 0, 1, 2 | Part 5.3 |
| `python -m demo.narrate --last --step STEP` | 0, 1, 2 | DR-330 |
| `python -m demo.narrate --sign-out` | 0, 2 | Part 5.3 |
| `python -m demo.mockai` | 0, 2 | DR-330 |

## The codes

| Code | Level | Message | Fix by |
|---|---|---|---|
| `refused.elevated` | fail | {command} runs in an ordinary window, never elevated: nothing was done | user |
| `refused.release-copy` | fail | {command}: {why} | user |
| `refused.not-built` | fail | {command} is not built yet: {part} of docs/designs/install.md builds it; nothing was done | - |
| `refused.no-terminal` | fail | the wizard asks in a terminal, and this is not one: use --agent, or run this in a terminal of your own | user |
| `refused.bad-argument` | fail | {command}: {why} | agent |
| `refused.secret-answer` | fail | {id}: a secret is typed by the user: python -m ark.install secrets; nothing was kept, and the value is not repeated here | user |
| `refused.needs-ack` | fail | {id}: set up only after its explanation was given: its ack is {state} | agent |
| `refused.settings-variable` | fail | PDA_SETTINGS names another settings file; the installer reads and writes this clone's settings.yaml alone | user |
| `refused.orientation` | fail | {command} waits for the orientation: nothing is checked, asked, run or written until the user says ready (orientation.done is not set in the draft) | agent |
| `refused.test-project` | fail | {project} is the tests' compose project: the installer never touches it | - |
| `refused.both-connectors` | fail | {first} and {second} both set the connector's one public address: never in one start line | - |
| `preflight.passed` | pass | {check}: {said} | - |
| `preflight.os` | info | {system}: {said} | - |
| `preflight.git-missing` | fail | git was not found: the installer needs it | user |
| `preflight.node-missing` | info | Node.js was not found: the demo page, when the start has it, is built in Docker instead (the first time downloads Node.js's image, about 80 MB) | - |
| `preflight.node-version` | warn | Node.js {found} is not one the page is built with (web/app/package.json: 22.22.2 or newer in 22, 24.15 or newer in 24, or 26 and newer) | user |
| `preflight.docker-missing` | fail | Docker was not found, or is not running ({why}) | user |
| `preflight.docker-not-on-path` | fail | Docker is installed ({where}), but this terminal cannot see it: it was opened before Docker's installer put docker on the PATH (DR-326) | user |
| `preflight.docker-access` | fail | this account cannot reach Docker ({why}) | user |
| `preflight.engine-old` | warn | Docker Engine {version} is older than 28: it forwards another machine's traffic to a port the demo publishes on 127.0.0.1, at the container's own address (the demo page refuses every such request) | user |
| `preflight.compose-old` | fail | {said} | user |
| `preflight.compose-unread` | warn | {said} | user |
| `preflight.port-taken` | fail | 127.0.0.1:{port} is taken, and the demo publishes it ({what}) | user |
| `preflight.origin-other` | warn | this checkout's origin is {origin}, not the project's own address | user |
| `preflight.no-venv` | fail | {what} reads YAML, and this Python has no PyYAML: .venv has it, and prepare makes .venv (DR-308) | agent |
| `demo.not-demo` | fail | this Ark no longer serves the made-up life alone ({keys}): the installer does not support it; see deploy/README.md | user |
| `demo.store-own` | fail | the store is marked as holding your own data ({where}): the installer runs the demo alone | user |
| `demo.health` | fail | the gateway of {project} answered {mode}, not demo: {done} | user |
| `install.not-ours` | fail | {project} is not this install's: {why}. The engine never takes it down, recreates it or reads it | user |
| `install.unknown` | fail | whether {project} is this install's cannot be told ({why}): refused (DR-129) | user |
| `install.tied` | pass | {project}: {why} | - |
| `install.renamed` | fail | this demo was installed as {old}, before the Ark's names changed: remove it and install again. Nothing in it is yours (the made-up life), and the model's download is carried over | agent |
| `start.old-woken` | info | {project}: the old demo's containers were started again as they were (no build), so the removals can read its gateway and its store | - |
| `answer.invalid` | fail | {id}: {error} | agent |
| `answer.dropped` | info | {id}: its answer is dropped: {gate} no longer asks it | - |
| `questions.unanswered` | info | {count} of the {stage} stage's questions are not answered yet: their defaults apply | agent |
| `draft.newer` | fail | the draft was written by manifest {found}, newer than this engine's {mine} | user |
| `draft.unreadable` | fail | build/install/draft.yaml cannot be used: {why} | user |
| `draft.migrated` | info | {old}: {said} | - |
| `settings.invalid` | fail | settings.yaml cannot be used: {error} | user |
| `files.hand-edit` | warn | settings.yaml is not what the engine wrote ({keys}): it is left as it is | agent |
| `adopt.nothing` | info | settings.yaml is what the engine wrote: there is no hand edit to adopt | - |
| `adopt.not-kept` | fail | adopt takes no hand edit of this kind into the draft ({why}): nothing was written; the edit stays as it is, which check shows without blocking | user |
| `adopt.layout` | info | settings.yaml is written in the engine's form: comments and layout of the edit are not kept | - |
| `adopt.kept` | info | adopt keeps these keys as written, by name: {keys} | agent |
| `adopt.declined` | info | nothing was adopted: the edit stays as it is | - |
| `adopt.stopped` | info | nothing was adopted: the input ended before your answer; the edit stays as it is | - |
| `adopt.done` | pass | the edit is the engine's now: {count} answers changed, {kept} keys kept as written | - |
| `restore.nothing` | info | settings.yaml is what the engine wrote: there is nothing to restore | - |
| `restore.declined` | info | nothing was restored: the edit stays as it is | - |
| `restore.stopped` | info | nothing was restored: the input ended before your answer; the edit stays as it is | - |
| `restore.done` | pass | settings.yaml is the engine's again | - |
| `files.copy-kept` | info | {file} as it was is kept beside it, readable by you alone: {copy} | - |
| `files.copy-not-kept` | fail | {file} was left as it is: a copy of it could not be kept beside it ({why}) | user |
| `refused.yes-in-terminal` | fail | {command} asks your yes in a terminal, and this is not one: nothing was written | user |
| `files.not-applied` | info | {file} is not yet what the draft's answers make: apply writes it | agent |
| `files.env-stale` | fail | {file} is not what env --write would write now | agent |
| `files.cards-folder` | warn | {said} | - |
| `later.part` | info | {what}: {part} of docs/designs/install.md builds it | - |
| `gpu.small` | warn | {said} | agent |
| `gpu.said` | info | {said} | - |
| `start.up` | pass | {project} is up: {services} | - |
| `restart.dry-run` | info | restart would restart {service} alone, with compose's own restart; nothing else is stopped or removed | agent |
| `restart.done` | pass | {service} was restarted, and the gateway still says demo | - |
| `restart.not-running` | fail | {project} is not running: there is nothing to restart | agent |
| `restart.refused` | fail | {service} is not restarted: {why} | agent |
| `start.address` | info | {what} is at {address}, for this computer alone | - |
| `start.failed` | fail | {step} did not succeed ({why}) | agent |
| `start.page-not-built` | warn | the demo page's build in Docker did not succeed ({why}): the rest of the demo starts, and the page's server says how to build it | user |
| `start.unanswered` | fail | docker did not answer in time at {step} ({why}): the start is not done; {kept} | user |
| `tour.demo-down` | fail | the tour walks the running demo, and it is not running ({why}): nothing was changed in the tour | agent |
| `tour.needs` | info | {step}: it needs {needs}, which this install does not have: it is told, not shown | - |
| `tour.finished` | info | the tour is done: every step was taken or skipped (tour --list shows them, tour --step gives one again, tour --reset starts over) | - |
| `tour.step-unfinished` | fail | {step} is not marked done: the mock AI's verdicts for it say {verdict} (DR-325) | agent |
| `tour.sign-in-first` | warn | {step} needs the mock AI signed in, and it is not (or its sign-in ended): the sign-in step comes first | agent |
| `tour.unreadable` | fail | build/install/tour.json cannot be used: {why} | agent |
| `narrate.passed` | pass | the mock AI's {step}: {said} | - |
| `narrate.failed` | fail | the mock AI's {step}: {said} | user |
| `narrate.timeout` | fail | the mock AI's {step}: {waiting_for} was not seen within ten minutes; nothing was changed on the page by it | user |
| `narrate.declined` | fail | the mock AI's sign-in came back refused ({error}): it is not signed in | user |
| `narrate.signed-out` | fail | the mock AI is not signed in (or its sign-in has ended): nothing was asked | user |
| `narrate.callback-taken` | fail | the mock AI's callback {address} cannot be listened on ({why}): nothing was opened | user |
| `narrate.unanswered` | fail | the demo's connector at {address} did not answer the mock AI ({why}) | agent |
| `narrate.no-mock-ai` | fail | the demo runs without the mock AI's connector on 127.0.0.1 (tour.mock_ai, deploy/compose.connector-dev.yaml): the mock AI asks nothing | agent |
| `narrate.funnel` | fail | Funnel is in the demo's line: it replaces the mock AI's connector on 127.0.0.1, so the mock AI asks nothing while it is on | agent |
| `narrate.demo-down` | fail | the mock AI asks the running demo, and it is not running ({why}): nothing was asked | agent |
| `narrate.connector-address` | fail | the demo's connector publishes {published}, not one address on 127.0.0.1: the mock AI asks nothing | user |
| `narrate.running` | fail | the mock AI's {step} is running already, in another window: one mock AI at a time, and nothing was done | user |
| `narrate.in-progress` | info | the mock AI's {step} is still running in the user's window: its verdicts come when it ends | agent |
| `narrate.on-the-page` | info | the mock AI's {step} is under way on its page: still to come, {waiting_for} | user |
| `narrate.interrupted` | fail | the mock AI's {step} stopped before it finished (its window was closed or stopped): it left no verdicts | user |
| `narrate.no-last` | fail | no verdicts of the mock AI are kept here ({why}) | user |
| `narrate.lapsed` | fail | the mock AI's sign-in lapsed during {step} (its token was refused, or could not be refreshed): nothing more was asked | user |
| `narrate.unsafe` | fail | build/install/mock-ai/ could be changed by another account ({why}): the mock AI keeps and reads nothing there | user |
| `narrate.sign-out` | pass | the mock AI is signed out: {said} | - |
| `secrets.missing` | fail | {name} is missing: a tagged, one-use auth key from the Tailscale admin console (deploy/README.md, Going live: steps 1 and 2) is typed by you, never the agent. Open a terminal window of your own (not the agent's), in this folder, and run the command below. It asks for the auth key without showing what you type, checks its shape, and writes it locked. Tell the agent when it says done | user |
| `secrets.partial` | fail | {name} was never written whole: a write that did not finish left {name}.new in the secrets folder, which nothing reads (its contents are not read or shown). Open a terminal window of your own (not the agent's), in this folder, and run the command below: typing the key again replaces it. Tell the agent when it says done | user |
| `secrets.set` | pass | {name}: set, locked, and of a Tailscale auth key's shape (it begins tskey-) | - |
| `secrets.unlocked` | fail | {name} is not locked to you alone: another account could read or change it | agent |
| `secrets.shape` | fail | {name} does not begin tskey-, a Tailscale auth key's shape: the Funnel node would be refused. Type it again in a terminal window of your own | user |
| `secrets.group` | fail | {name} cannot be read by the Funnel node on Linux's Docker Engine: it reads its key as the group 10001, which this account is not in yet | user |
| `secrets.replace` | fail | {name} is set; the new key is typed by you, never the agent: open a terminal window of your own (not the agent's), in this folder, and run the command below. Tell the agent when it says done | user |
| `secrets.not-needed` | info | these answers need no secret: the one the installer can ask for, connector_ts_authkey, is Funnel's (connect.funnel) | - |
| `secrets.no-terminal` | fail | the key is typed into a terminal window of your own, and this is not one: nothing was asked | user |
| `secrets.window` | info | a window of its own opened for {name}: the key is typed there, never shown, and the agent never sees that window | user |
| `secrets.not-written` | fail | {name}: nothing was written ({why}) | user |
| `secrets.unsafe` | fail | the secrets folder could be changed by another account: nothing was written | agent |
| `secrets.elsewhere` | fail | tunnel.connector_authkey_file names another file than secrets/connector_ts_authkey: the installer keeps the key there alone | user |
| `secrets.secured` | info | secure-secrets: {said} | - |
| `secrets.revoke` | info | after the Funnel node's first sign-in it keeps its own key in its volume: the auth key may then be revoked in the admin console, and its file must stay in place (compose refuses to start the node without it) | user |
| `funnel.tailnet-missing` | fail | Funnel needs your tailnet's DNS name (tunnel.tailnet), which is not answered: nothing was started | agent |
| `funnel.on` | pass | Funnel is on: the demo's connector is reachable from the internet at its public address (https://<its name>.<your tailnet>) until you turn it off; nothing turns it off by itself | agent |
| `funnel.leakscan` | info | the leak scan, with Funnel up, must end with "passed: only the gateway's connector port is reachable from the connector" | agent |
| `funnel.key-unreadable` | fail | the Funnel node cannot read its key inside its container ({said}) | user |
| `start.switch` | info | the demo's connector changes from {was} to {now}: the project is taken down first (its volumes kept), as the connector network's addresses differ between them | - |
| `connect.funnel-off` | pass | Funnel is off: {done} | - |
| `connect.off-already` | info | Funnel is not on in this install: nothing was stopped or written | - |
| `connect.user-side` | info | the demo's node, its tag and its policy in your tailnet, and the connector in your AI's settings, are yours to remove; the key's file and the node's identity (the connector-tailscale volume) stay here until remove --everything | user |
| `funnel.node-running` | fail | the Funnel node is {state} while {why}: the demo's connector may still be on the internet | agent |
| `funnel.node-other` | warn | a Funnel node is {state} in a {project} that is not this install's ({why}): the installer never touches it | user |
| `funnel.node-unknown` | warn | a Funnel node is {state} in {project}, and whether {project} is this install's cannot be told ({why}): the installer does not touch it | user |
| `connect.sidecar-left` | fail | the Funnel node is still there after it was stopped ({state}): not done | user |
| `connect.local-no-claude` | warn | claude, Claude Code's command, is not on this terminal's PATH (Claude Code inside the Claude desktop app puts none there): the Claude Desktop route below needs no command; the line needs Claude Code installed first | user |
| `connect.local-line` | info | Claude Code on this computer: the line below is yours to run, in {shell}, in a terminal of your own in this clone's folder ({folder}){other}; it changes your client's settings, so the agent never runs it. Claude Code then asks the demo as the caller desktop through the gateway's local entry, and the entry refuses a gateway that is not on the made-up life | user |
| `connect.local-desktop` | info | Claude Desktop on this computer (the line's other route): in Claude Desktop, {place}, add the entry below at the top level of the file; if mcpServers is there already, add only the {name} entry inside it. It changes your client's settings, so the agent never does it. Restart the app; the Code tab shares these servers, so its sessions get the Ark's tools too | user |
| `connect.local-path` | fail | this clone's folder has a character in its path beyond ASCII letters, digits, spaces and the marks _ . - : and slashes, which a terminal could read as more than a path, so no line for Claude Code is given: {done} | user |
| `connect.local-after-start` | info | the line for Claude Code is given once the demo runs and its gateway says demo: start gives it | agent |
| `connect.local-off` | pass | the local entry is off in the installer: {done}; nothing ran for it, so nothing was stopped | - |
| `connect.local-remove` | info | the server you added to your client stays until you remove it: for Claude Code, the line below, in a terminal of your own in this clone's folder ({folder}); for Claude Desktop, {desktop}; remove takes everything else | user |
| `containers.down` | fail | {service} is {state} | agent |
| `ports.published` | fail | {service} publishes {address}, beyond 127.0.0.1 | user |
| `check.passed` | pass | {check}: {said} | - |
| `doctor.passed` | pass | {area}: {said} | - |
| `version.compose-old` | fail | {said} | user |
| `containers.unhealthy` | fail | {service} is unhealthy (restarted {count} times) | user |
| `containers.restarting` | warn | {service} has restarted {count} times (its last exit code {exit_code}) | user |
| `logs.unbounded` | warn | {service} logs through Docker's {driver} driver, not the bounded local one (DR-138) | agent |
| `logs.errors` | warn | {service}: {count} line(s) of the kind {kind}, between {first} and {last} | user |
| `networks.overlap` | warn | the demo's {network} network ({subnet}) overlaps {other} | user |
| `connector.funnel-on` | info | Funnel is on: the demo's connector has been reachable from the internet for {days} day(s), and stays so until you turn it off | agent |
| `connector.both` | fail | the running line holds both connector overrides ({first} and {second}), which set the connector's one public address | agent |
| `connector.untested-client` | info | the connector serves {client}, an untested client: its entry was written from public documentation alone and may not work | - |
| `tour.unfinished` | info | the tour is not finished: {left} step(s) not taken or skipped yet | agent |
| `mockai.signed-out` | info | the mock AI is not signed in: its steps ask nothing until it is | user |
| `disk.low` | warn | {free} GB free on this clone's drive, below 10 GB | user |
| `disk.full` | fail | {free} GB free on this clone's drive, below 2 GB: the demo may stop | user |
| `bundle.written` | pass | the support bundle is written: {path} ({size} bytes); read it yourself before you attach it anywhere | user |
| `bundle.refused` | fail | the support bundle was not written: the privacy check found {count} thing(s) in it ({kinds}) | user |
| `bundle.not-written` | fail | the support bundle could not be written ({why}): nothing of it was left | user |
| `remove.dry-run` | info | {level}: nothing was removed (--dry-run): data.remove lists what it would remove, data.keep what it keeps | agent |
| `remove.needs-yes` | fail | {level} removes only on the user's typed yes, and --yes was not given: nothing was removed | agent |
| `remove.declined` | info | nothing was removed: {level} was not confirmed | - |
| `remove.stopped` | info | nothing was removed: the input ended before your answer | - |
| `remove.done` | pass | {level}: done ({said}) | - |
| `remove.nothing` | info | {level}: nothing of this install's is there for it: nothing was done | - |
| `remove.left` | warn | {what} is left as it is: {why} | user |
| `remove.kept` | info | {what} is kept: {why} | - |
| `remove.needs-start` | fail | {level} removes volumes only beside a gateway that says demo, read now, and the demo is not running ({why}): nothing was removed | agent |
| `remove.mark-unread` | fail | {level} removes the store's volume only when the store itself says it holds no data of yours (its pda.own_data mark), and the mark could not be read ({why}): nothing was removed | user |
| `remove.link-out` | fail | {path} is a link or a junction that leads out of this clone: nothing was removed | user |
| `remove.changed` | fail | {level}: what is there changed after the list was made ({why}): nothing was removed | user |
| `remove.failed` | fail | {step} did not succeed ({why}): {done} | user |
| `remove.user-side` | info | the Tailscale node, its tag and its policy (if Funnel was ever on), the connector in your AI's settings, and a Claude Code server entry (claude mcp remove --scope local ark) are yours to remove: the engine never touches them | user |
| `remove.clone` | info | this clone's folder is left ({folder}): the engine runs from it | user |
| `settings.valid` | pass | settings: read {source}; valid | - |
| `settings.refused` | fail | {error} | - |
| `settings.compose-unread` | warn | {said} | - |
| `settings.made-up-life` | pass | settings: the made-up life alone ({source}) | - |
| `settings.own-data` | fail | settings: this Ark holds your own data ({keys}), not the made-up life alone ({source}) | - |
| `gpu.fits` | pass | {said} | - |
| `release.may-run` | pass | this folder may run {what} | - |
| `release.refused` | fail | {why} | user |
| `leak.passed` | pass | the leak scan of {project} passed ({count} verdicts) | - |
| `leak.found` | fail | the leak scan of {project} found {count} way(s) out that should be closed | - |
| `leak.could-not-run` | fail | the leak scan could not run ({why}) | - |

A released code keeps its meaning; a retired one is never reused (`codes.RETIRED`, empty so far).

## The agents

Tested with Claude Code (the design's decision 14). Codex and Grok Build (through `AGENTS.md`) and Gemini CLI
(through `GEMINI.md`) are untested: a run with any of them is welcome and recorded, never required.

| Agent | What it reads | Status |
|---|---|---|
| Claude Code | `AGENTS.md` and the skill `.claude/skills/install-ark/SKILL.md`; the committed deny list `.claude/settings.json` stops its own reads of the private files | tested (the user's scenarios, Part 11) |
| Codex | `AGENTS.md` | untested |
| Grok Build | `AGENTS.md` | untested |
| Gemini CLI | `GEMINI.md`, which brings in `AGENTS.md` and says nothing else | untested |

Each guide carries `manifest.RULES` word for word and restates no question or step; every command it names parses
with the engine's own parser (`pda/install/tests/test_guides.py`, INS-1 and INS-12; DR-282, DR-283). The deny list
is a second line, not a boundary: it stops Claude Code's Read tool and the file commands Claude Code recognises in a
shell command it can analyse (`cat`, `head`, `tail`, `sed`), not a command that reaches a file another way (`grep -r`
over a folder, a script); and Claude Code runs read-only commands such as `cat`, `grep` and `find` without a prompt,
so its prompts are no stop either. Claude Code's sandbox is the operating-system option for a user who wants a limit
enforced (docs/threat-model.md section 4; DR-284).
