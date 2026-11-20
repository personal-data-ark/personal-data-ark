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
{"format": "personal-data-ark/result/1", "command": "pda.install check",
 "version": {"ark": "v0.1.0", "commit": "0a1b2c3", "manifest": 1}, "ok": false, "exit": 1,
 "findings": [{"code": "files.env-stale", "level": "fail",
               "message": "deploy/.env is not what env --write would write now",
               "fix": {"by": "agent", "run": "python -m pda.install --agent apply"},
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
- `user_steps` are the steps waiting on the user, each `{"say", "run"?}`; `data` is the command's own payload.

## Exit codes

The installer's subcommands: **0** done (warnings allowed), **1** not done or not well (a failing finding, a
question unanswered, a file not yet applied), **2** refused (elevated, the release gate, not the made-up life, a
project not its own, a secret on the command line, a missing ack, a bad argument, a part not built yet). "Cannot
tell" is a refusal (DR-129). Docker not answering in time during `start` is not done (1, `start.unanswered`),
anywhere else "cannot tell" (2, `install.unknown`), each in the envelope (DR-187). In agent mode the installer
never reads stdin and never prompts.

## The installer

`python -m pda.install [--agent] [--json] COMMAND`. A subcommand that a later part of the design builds is
parsed and gated, and refuses with `refused.not-built`, naming its part, until it is built.

| Command | Exit codes | Built in |
|---|---|---|
| `python -m pda.install plan` | 0, 2 | Part 2.1 |
| `python -m pda.install prepare` | 0, 1, 2 | Part 2.1 |
| `python -m pda.install questions` | 0, 2 | Part 2.1 |
| `python -m pda.install answer` | 0, 1, 2 | Part 2.1 |
| `python -m pda.install explain` | 0, 1, 2 | Part 2.1 |
| `python -m pda.install apply` | 0, 2 | Part 2.1 |
| `python -m pda.install check` | 0, 1, 2 | Part 2.1 |
| `python -m pda.install start` | 0, 1, 2 | Part 2.2 |
| `python -m pda.install tour` | 0, 1, 2 | Part 4.1 |
| `python -m pda.install secrets` | 2 | Part 6.1 |
| `python -m pda.install connect` | 2 | Part 6.1 |
| `python -m pda.install change` | 2 | Part 8.1 |
| `python -m pda.install adopt` | 2 | Part 8.1 |
| `python -m pda.install restore` | 2 | Part 8.1 |
| `python -m pda.install doctor` | 2 | Part 9.1 |
| `python -m pda.install stop` | 2 | Part 9.3 |
| `python -m pda.install remove` | 2 | Part 9.3 |
| `python -m pda.install reset` | 2 | Part 9.3 |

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

A refusal does nothing and exits 2. The release gate (DR-130) refuses every writing subcommand from a checkout
while this clone's Ark runs from a release copy; an elevated run is refused but for `explain`, `questions` and
`tour`; a secret is never an answer (`python -m pda.install secrets`, typed by the user, is Part 6.1's); an
option that needs its explanation's ack (`connect.local`, `connect.funnel`) is refused without the digest
`explain` returned; the settings variable `PDA_SETTINGS` naming another file is refused. Until the user says
ready after the orientation (design section 4.00), recorded by `answer orientation.done=true`, every subcommand
that checks the machine, asks a question, runs or writes (`questions`, `check` and `tour` among them) refuses
(`refused.orientation`), and `plan` gives the orientation alone, checking nothing and running nothing, the GPU
check included (INS-35).

## The preflight

What `plan` reports and `start` asks first (design section 4.0), in order, stopping at the first refusal: the
system, Python, git, Node.js (a warning), Docker running, on Linux a Docker Engine older than 28 (a warning:
it forwards another machine's traffic to a port published on 127.0.0.1; DR-199) and Compose 2.24.4 or newer, on
Linux whether this account reaches Docker, a release copy in use, the settings serving the made-up life alone, the project `pda`
tied to this install, the ports the options publish, and a settings file not in the engine's form (a warning).

## The made-up life

The installer runs the demo alone. Settings that serve your own data, a store marked as holding it
(`PDA_STORE_OWN_DATA`), or a gateway whose health is not `"mode": "demo"` after a start are refused; after such a
start the engine takes the project down (`down --remove-orphans`, never a volume).

## The install record

`build/install/project.json`, written by the first `start` before compose creates anything: the project, this
clone's folder, an install id, the first and the last start's times, and each volume with the creation time
Docker reports. `pda` is this install's only when the record names it and this clone, `docker compose ls`
lists it from this clone's compose files (or not at all), and every volume labelled for it is in the record with
the same creation time. `pda-test` is refused by name.

## Settings and files

`answer` keeps valid answers in `build/install/draft.yaml`; `apply` writes `settings.yaml` (in the engine's
form), `deploy/.env` and `deploy/services.local.yaml`, each only when its bytes differ. A settings file that is
not what the engine last wrote is a hand edit: it is left as it is, and `check` shows the difference with
`adopt` and `restore` (Part 8.1) as its fixes. The difference is default-deny (DR-186): a key's value only when
the example has the key with a single value that is neither secret nor personal (`pda.settings.PERSONAL_KEYS`,
the manifest's `personal` questions) nor under `sources`, else `changed`; a key the example does not have under
the nearest name it does; a line's text only when it is a plain one-line `key: value` of such a key, every other
line `(a line not shown: it may hold a secret or a personal value)`. Only a file that fails validation blocks.

## Starting the demo

`start --dry-run` prints the start line; `start` runs the demo scripts' steps in `pda` (design section 5.5):
the page's mount, the page's build, the record, the model's pull with the local model, `up --wait`, the volumes
into the record, and the gateway's health. The tie is asked again just before the pull and just before `up`, and
only the volumes absent then are recorded; before the `down` that a failed health asks, it is asked again, and a
`pda` no longer provably the install's is left as it is (DR-188). Compose gets a minimal environment, never a
`PDA_*` of the shell (DR-189).

## The check

`check` compares the files with the engine's render and with `env --write`, validates them, and with
`--containers` reads the running demo: each service's state, every published port on `127.0.0.1` alone, the
gateway's health, and the install record's tie.

## The tour

`python -m pda.install --agent tour` gives the tour of the running demo one step at a time (design section 8.2),
its words from the tour manifest (`pda/install/tour.py`), where it stands kept in `build/install/tour.json`. Each
step names a page and what the user does there, says what happens and why from the documents it lists, and
offers its topics for `explain`; every action on the page is the user's, and the tour waits. It never reads the
page's API, the gateway or the store, and asks Docker reads alone (DR-204): the install's tie as `start` makes it
(`compose ls`, `volume ls`, `volume inspect`; a `pda` with a volume the install record does not hold is
`install.not-ours`), then `compose ps` of the line: whether every service of this install's `pda` is running
(else `tour.demo-down`, exit 1, nothing changed) and whether Funnel is in its line. The end step says what was
found (running on 127.0.0.1, running with Funnel, down, or not told) and names addresses only while it runs.
While Funnel is on, or when that cannot be told, the `connect` and `end` steps and `tour --end` carry
`data.reminders` with its closing words in the wording for what was found; they name `connect --off funnel`
only once Part 6.1 builds it, and until then that part (DR-205). The end step's `commands.come_back` is the
guide's command (`by: agent`). A step whose needs this install does not have (the demo page, the mock AI, an
assistant) is passed over and said (`tour.needs`), with what it would show; `real-use` and `end` need nothing.
The mock AI's steps name `python -m demo.narrate STEP` (`mock_ai.window`, the user's window) and `python -m
demo.narrate --last --json` (`mock_ai.verdicts`, the guide's: it reads the window's verdicts and runs no step); the
end step, with the mock AI chosen, names `python -m demo.narrate --sign-out` (`commands.sign_out`): [The mock
AI](#the-mock-ai).

| The user says | The guide runs | The engine |
|---|---|---|
| "next", "go on" | `tour` | marks the step it gave in order done and gives the next; after `tour --end`, after a step given aside, or more than 30 minutes after the step was given, gives that step again (`resumed`, DR-207) |
| "stop", "later" | nothing | keeps `tour.json`; `tour` next time resumes at the step |
| "I'm done", "I'm leaving" | `tour --end` | the closing words; with Funnel on, its reminder; works with no tour started |
| "skip this" | `tour --skip STEP` | marks it skipped, offered again only by `--step`; skipping the current step gives the next |
| "again", "repeat that" | `tour --repeat STEP` | gives it again, from its start; a step given by `--step` or `--repeat` is never marked done by it |
| "what is this?" | `explain TOPIC` | one of the step's topics, quoted from the documents |
| "show me the list" | `tour --list` | every step, its state and what it needs |
| "start over" | `tour --reset` | removes `tour.json` alone |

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
out** on the Domains page. Part 9.3's `remove` and `reset` are to call it.

It refuses (exit 2) as the engine does: settings or a store not on the made-up life, a release copy in use, the
tests' project, a `pda` the install record does not tie to this clone (`install.not-ours`, `install.unknown`), the
demo without the mock AI's connector (`narrate.no-mock-ai`) or with Funnel (`narrate.funnel`), a gateway whose
health is not `demo` (`demo.health`), and a connector publishing anything but one address on 127.0.0.1
(`narrate.connector-address`: the address it asks is the running connector's, from `compose ps`, not the
settings'); its Docker calls are the tie's reads, that health and `compose ps` alone. A demo that is not running is
`narrate.demo-down` (exit 1). A `build/install/mock-ai/` another account could change is `narrate.unsafe` (exit 2).
Exit codes: 0 the step passed (`narrate.passed`), 1 not (a check, a wait of ten minutes, not signed in, a lapsed
sign-in, no answer from the connector), 2 refused.

| Command | Exit codes | Built in |
|---|---|---|
| `python -m demo.narrate STEP` | 0, 1, 2 | Part 5.3 |
| `python -m demo.narrate --last` | 0, 1, 2 | Part 5.3 |
| `python -m demo.narrate --sign-out` | 0, 2 | Part 5.3 |

## The codes

| Code | Level | Message | Fix by |
|---|---|---|---|
| `refused.elevated` | fail | {command} runs in an ordinary window, never elevated: nothing was done | user |
| `refused.release-copy` | fail | {command}: {why} | user |
| `refused.not-built` | fail | {command} is not built yet: {part} of docs/designs/install.md builds it; nothing was done | - |
| `refused.no-terminal` | fail | the wizard asks in a terminal, and this is not one: use --agent, or run this in a terminal of your own | user |
| `refused.bad-argument` | fail | {command}: {why} | agent |
| `refused.secret-answer` | fail | {id}: a secret is typed by the user: python -m pda.install secrets; nothing was kept, and the value is not repeated here | user |
| `refused.needs-ack` | fail | {id}: set up only after its explanation was given: its ack is {state} | agent |
| `refused.settings-variable` | fail | PDA_SETTINGS names another settings file; the installer reads and writes this clone's settings.yaml alone | user |
| `refused.orientation` | fail | {command} waits for the orientation: nothing is checked, asked, run or written until the user says ready (orientation.done is not set in the draft) | agent |
| `refused.test-project` | fail | {project} is the tests' compose project: the installer never touches it | - |
| `refused.both-connectors` | fail | {first} and {second} both set the connector's one public address: never in one start line | - |
| `preflight.passed` | pass | {check}: {said} | - |
| `preflight.os` | info | {system}: {said} | - |
| `preflight.git-missing` | fail | git was not found: the installer needs it | user |
| `preflight.node-missing` | warn | Node.js was not found: the page is not built, and its server says how to build it | user |
| `preflight.node-version` | warn | Node.js {found} is not 24.15 or 22.22, the versions the page is built with | user |
| `preflight.docker-missing` | fail | Docker was not found, or is not running ({why}) | user |
| `preflight.docker-access` | fail | this account cannot reach Docker ({why}) | user |
| `preflight.engine-old` | warn | Docker Engine {version} is older than 28: it forwards another machine's traffic to a port the demo publishes on 127.0.0.1, at the container's own address (the demo page refuses every such request) | user |
| `preflight.compose-old` | fail | {said} | user |
| `preflight.compose-unread` | warn | {said} | user |
| `preflight.port-taken` | fail | 127.0.0.1:{port} is taken, and the demo publishes it ({what}) | user |
| `preflight.origin-other` | warn | this checkout's origin is {origin}, not the project's own address | user |
| `demo.not-demo` | fail | this Ark no longer serves the made-up life alone ({keys}): the installer does not support it; see deploy/README.md | user |
| `demo.store-own` | fail | the store is marked as holding your own data ({where}): the installer runs the demo alone | user |
| `demo.health` | fail | the gateway of {project} answered {mode}, not demo: {done} | user |
| `install.not-ours` | fail | {project} is not this install's: {why}. The engine never takes it down, recreates it or reads it | user |
| `install.unknown` | fail | whether {project} is this install's cannot be told ({why}): refused (DR-129) | user |
| `install.tied` | pass | {project}: {why} | - |
| `answer.invalid` | fail | {id}: {error} | agent |
| `questions.unanswered` | info | {count} of the {stage} stage's questions are not answered yet: their defaults apply | agent |
| `draft.newer` | fail | the draft was written by manifest {found}, newer than this engine's {mine} | user |
| `draft.unreadable` | fail | build/install/draft.yaml cannot be used: {why} | user |
| `draft.migrated` | info | {old}: {said} | - |
| `settings.invalid` | fail | settings.yaml cannot be used: {error} | user |
| `files.hand-edit` | warn | settings.yaml is not what the engine wrote ({keys}): it is left as it is | agent |
| `files.not-applied` | info | {file} is not yet what the draft's answers make: apply writes it | agent |
| `files.env-stale` | fail | {file} is not what env --write would write now | agent |
| `files.cards-folder` | warn | {said} | - |
| `later.part` | info | {what}: {part} of docs/designs/install.md builds it | - |
| `gpu.small` | warn | {said} | agent |
| `gpu.said` | info | {said} | - |
| `start.up` | pass | {project} is up: {services} | - |
| `start.address` | info | {what} is at {address}, for this computer alone | - |
| `start.failed` | fail | {step} did not succeed ({why}) | agent |
| `start.unanswered` | fail | docker did not answer in time at {step} ({why}): the start is not done; {kept} | user |
| `tour.demo-down` | fail | the tour walks the running demo, and it is not running ({why}): nothing was changed in the tour | agent |
| `tour.needs` | info | {step}: it needs {needs}, which this install does not have: it is told, not shown | - |
| `tour.finished` | info | the tour is done: every step was taken or skipped (tour --list shows them, tour --step gives one again, tour --reset starts over) | - |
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
| `narrate.interrupted` | fail | the mock AI's {step} stopped before it finished (its window was closed or stopped): it left no verdicts | user |
| `narrate.no-last` | fail | no verdicts of the mock AI are kept here ({why}) | user |
| `narrate.lapsed` | fail | the mock AI's sign-in lapsed during {step} (its token was refused, or could not be refreshed): nothing more was asked | user |
| `narrate.unsafe` | fail | build/install/mock-ai/ could be changed by another account ({why}): the mock AI keeps and reads nothing there | user |
| `narrate.sign-out` | pass | the mock AI is signed out: {said} | - |
| `containers.down` | fail | {service} is {state} | agent |
| `ports.published` | fail | {service} publishes {address}, beyond 127.0.0.1 | user |
| `check.passed` | pass | {check}: {said} | - |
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
(through `GEMINI.md`) are untested: a run with any of them is welcome and recorded, never required. Part 10.1
writes `AGENTS.md`, `GEMINI.md` and the skill.
