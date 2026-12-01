# The rename: "pda" leaves what a user sees, before v0.1.0 (design)

**Status:** decided by the user on 2026-11-30 (section 8); nothing is built. It follows the first
outing (issue #10 of that run's log): the user wants the Docker project shown as the Ark's demo, the images named
`ark-gateway`, `ark-page` and so on, and "pda" gone from everything a user sees. It must land **before v0.1.0 is
tagged and the repository made public**, so it is scoped to be built in a day, as the last pull request before
the tag. Recorded in `docs/decisions.md` as DR-311. It names no private system and holds no personal data.

## 1. Why, and the line it draws

"pda" is the project's working abbreviation of Personal Data Ark. It reached the user in three ways: Docker
Desktop lists a project `pda` with containers `pda-gateway-1` and images `pda-gateway`; every command the user or
their agent types is `python -m pda.install ...`; and the installer's own words say "a `pda` the engine did not
make". None of it says "Ark", the name every page, the README and the tour use.

The line: **what a user of the demo sees or types says Ark; what only the code, the tests and a contributor see may
keep `pda`.** "Sees" is Docker Desktop and `docker` output, the installer's and the tour's words and commands,
the README, AGENTS.md, GEMINI.md, the skill, the documents `llms.txt` lists for the user, and anything they attach
to an issue. "Code" is module names, internal constants, environment variables in the private `deploy/.env`,
paths inside the images, and the contract's requirement ids.

## 2. The names

| Now | After | Why |
|---|---|---|
| compose project `pda` (the installer's demo) | **`ark-demo`** | Compose names are lowercase without spaces; Docker Desktop shows `ark-demo`, the nearest to "Ark demo" |
| compose project `pda` (an Ark of your own, `deploy/README.md`) | **`ark`** | section 3: the demo and an Ark of your own no longer share one project |
| compose project `pda-test` (the tests') | **`ark-test`** | the will-not-touch list names it to the user |
| images `pda-gateway`, `pda-page`, `pda-sources`, `pda-connector`, `pda-push`, `pda-assistant` | `ark-gateway`, `ark-page`, `ark-sources`, `ark-connector`, `ark-push`, `ark-assistant` | the user's ask |
| volumes and networks (`pda_store-data`, `pda_ollama-models`, `pda_connector-tailscale`, `pda_demo-life`, `pda_model-pull-egress`, ...) | `ark-demo_store-data` and so on | they take the project's name; none is renamed in the compose files, which declare them unprefixed |
| containers (`pda-gateway-1`) | `ark-demo-gateway-1` | the same |
| the installer's command `python -m pda.install` | **`python -m ark.install`** (section 4) | the one command every user types |
| `doctor --bundle`'s file `pda-support-*` | `ark-support-*` | attached to issues |
| the page's `Server` header `pda-page`, its service-worker cache `pda-page-v1`, `web/app/package.json`'s name | `ark-page`, `ark-page-v1`, `ark-page` | seen in a browser's tools; cheap |
| the tailnet machine names' defaults `pda-connector`, `pda-page` | `ark-connector`, `ark-page` | the Funnel address `ark-connector.<tailnet>.ts.net` is pasted into an AI's settings |
| the store's default superuser `pda`, roles `pda_gateway` and the rest, the demo's passwords `pda-demo-only` and the rest (`settings.example.yaml`) | `ark`, `ark_gateway`, `ark-demo-only` and the rest | the settings example is read by every user; existing settings keep their own values (they are settings) |

## 3. The demo and an Ark of your own in two projects

Today the installer runs the demo in `pda`, "which is also the project an Ark of the user's own runs in", and much
of the installer's care exists because of that: the tie proves a `pda` is the engine's (`record.py`), the
will-not-touch list names "a `pda` the engine did not make", `scripts/demo.sh` refuses to start in `pda` unless the
settings serve the made-up life, and `remove` reads the store's own-data mark before taking a volume.

**Proposed (R1): the demo is `ark-demo`, an Ark of your own is `ark`.** A demo's removal can then never name a
volume of an Ark of your own, even by mistake, and the documents stop having to warn that the two collide. The
tie, the own-data mark and every refusal stay exactly as they are (a second line of defence costs nothing); only
their words get simpler. The two still cannot run at once on one computer (they publish the same ports and
subnets), which the docs already say of the demo and an Ark of your own. When the installer later learns your own
data (`deploy/README.md` today), it starts a new `ark` with a fresh store rather than switching the demo's in place,
which is also what its design already recommends for real data (a store that never held the made-up life).

The alternative is one name, `ark`, for both, as `pda` is today: a smaller change, and the collisions stay.

## 4. The command

The Python package stays `pda` (142 files import it; renaming it this week would conflict with every open fix
pull request, for no user-visible gain beyond the command). **Proposed (R2): a thin package `ark/`** with
`ark/install/__main__.py` that runs `pda.install.__main__.main` and nothing else, so the user and their agent type
`python -m ark.install --agent plan`. The engine prints `ark.install` everywhere it prints a command
(`__main__.AGENT`, `prog`, the `next` hints, `tour.py`, `codes.py`, `engine.py`, `start.py`, `remove.py`,
`secrets.py`, `manifest.py`); `python -m pda.install` keeps working for one release, saying once on stderr that
the command is now `python -m ark.install` (an `--agent` envelope is unchanged: stdout stays one JSON object).

Left as `pda.*` for v0.1.0, since only the own-data path and contributors type them: `python -m pda.settings`,
`pda.upgrade`, `pda.gpu`, `pda.release`. They move under `ark.` when the installer takes the own-data path.

The alternatives: keep `python -m pda.install` (no change; the most-typed string keeps "pda"), or rename the
package (the cleanest result, a diff over about 150 files, best done after v0.1.0 when no fix PR is open).

## 5. What stays `pda`, and why

| Stays | Where | Why |
|---|---|---|
| the Python package `pda` and its modules | `pda/`, 142 importing files | code; section 4 |
| the `PDA_*` environment variables (about 120) | written to `deploy/.env` by `pda.settings env --write`, read by compose and the services | the private file's machine interface; a user does not type them for the demo. The few the docs name (`PDA_SETTINGS`, `PDA_RELEASE_DIR`, `PDA_PRIVATE_NAMES`) are the own-data path's and contributors'; renamed later with the package, if at all |
| the contract's requirement ids `PDA-1` to `PDA-60` | `docs/contract/` and code comments | the acronym of the contract's own name, "The Personal Data Ark contract", which keeps its ids stable by rule |
| the OAuth scope `pda` | `connector/oauth.py` | a protocol string an AI client requests; renaming it ends every existing grant. It names the contract, like `PDA-n`. The MCP server's name is already `personal-data-ark` |
| the store's own-data mark `pda.own_data` and the release copy's git setting `pda.release` and file `pda-release-copy` | `store/initdb/20_roles.sh`, `pda/release.py` | already in users' stores and clones; renaming needs a read of both for a release, for no visible gain |
| inside the images: the system user `pda`, `/opt/pda`, `/run/pda-*`, `/var/lib/pda-*`, `/pda/schema` | the Dockerfiles, compose's mounts | seen only by someone inside a container |
| the page's local-storage key `pda-first-action-hashes` | `web/app/src/lib/cards.js` | renaming it forgets which first actions the user has seen |
| the action agent's VM, switch and folder names (`pda-action-agent`, `pda-agent`) | `settings.example.yaml`, `action_agent/` | not part of the demo; renamed when the action agent ships |
| contributors' names: `pda.requireNames`, `PDA_PRIVATE_NAMES`, `PDA_TEST_*`, `pda-test.lock` | `scripts/privacy_check.py`, `conftest.py` | contributors' tooling |
| history: `docs/decisions.md`, `CHANGELOG.md`'s released entries, the designs' past sections | | records are not rewritten; a note at the top of each design says the names changed in DR-311 |

## 6. Existing installs

Two kinds exist before v0.1.0: the first outing's demo (installer-made, `pda`, a record in `build/install/`) and
any Ark of the user's own (`pda`, made from `deploy/README.md`).

**An installer-made demo (proposed, R3: remove and install again, the engine knowing the old name).** v0.1.0's
engine keeps `record.OLD_PROJECT = "pda"` for one release. The tie already reads the project from the record, so it
proves an old record's `pda` exactly as today (the record, `compose ls` listing `pda` from this clone's files,
every labelled volume's creation time):

- `plan`, `check` and `doctor` find the record naming `pda` and say so: `install.renamed`, "This demo was installed
  as `pda`, before the Ark's names changed. Remove it and install again: nothing in it is yours (the made-up life),
  and the model's download is carried over." Its fix is `by: agent`, on the user's yes:
  `python -m ark.install --agent remove --everything --dry-run`, then `--yes`.
- `stop`, `remove`, `reset` and `remove --everything` work on an old record's `pda`, with every check they make
  today (the health says demo, the own-data mark read and unset), and remove its `pda-*` images by the record.
- **The model is carried over** (proposed; optional): before `remove --everything` deletes `pda_ollama-models`,
  the next first start copies it into `ark-demo_ollama-models` with one `docker run --rm` of the Ollama image already
  pulled (`cp -a` between the two volumes, the old one read-only), so the second outing does not download the model
  again (several gigabytes for either default model). Without it, the start downloads the model as a
  first start does. `pda_connector-tailscale` is never carried over: a Funnel node is set up again by its own step.
- `start` with an old record refuses (`install.renamed`) rather than making `ark-demo` beside `pda`, so no computer
  holds two demos.
- `build/install/project.json` keeps its format; a new record names `ark-demo`. A `kept.json` naming `pda` (a
  `reset` made before the upgrade) is read the same way: `remove --everything` takes what it names.

The alternative, an in-place migration (stop `pda`, copy every volume into `ark-demo_*`, write a new record), keeps
the tour's progress and an outside AI's sign-in, at the price of a copier of the store's volume that must be tested
against a half-done copy. The demo holds nothing of the user's, so it is not worth it.

**An Ark of your own in `pda`** is never touched by the engine (as today). Its settings already name its project
(`compose.project: pda`), its store's users and its tailnet names, and those settings stay: it keeps running as
`pda` with the new image names after a rebuild. `deploy/README.md` gains a short "Moving to the name `ark`"
section for those who want it (stop, copy the volumes with the same one-line `docker run`, change
`compose.project`, start), marked as the user's own step; the installer does not run it.

**The tests' `pda-test`** is a scratch project the tests tear down; a left-over one is named by `doctor` with the
command to remove it, which is the contributor's.

**The user's own live stacks** stay as they are until the user chooses: nothing in this change runs against a
project it did not make.

## 7. Building it

One pull request, built last before the tag (after the fix waves are merged, so none conflicts with it), in this
order:

1. The names in section 2: the compose files' `name:`, `image:` and defaults; `pda/settings.py`'s
   `DEFAULT_PROJECT` and `DEFAULT_TEST_PROJECT`; `record.PROJECT` and `OLD_PROJECT`; `upgrade.TEST_PROJECTS`; the
   hard-coded `pda-test` in `check.py`, `start.py`, `demo/walkthrough.py`; `remove.py`'s volume names, built from
   the project rather than written out; `settings.example.yaml`; `scripts/demo.sh` and `demo.ps1`; the page's three
   strings; the bundle's file name; the CI workflow's project names.
2. `ark/__init__.py`, `ark/install/__init__.py`, `ark/install/__main__.py`; `pyproject.toml`'s `include`; the
   engine's printed commands; the stderr line for `python -m pda.install`.
3. `install.renamed`, the old record's paths through `stop`, `remove`, `reset`, `remove --everything`, and the
   model's carry-over; its code in `pda/install/codes.py` and `docs/commands.md`.
4. The words: the manifest's `RULES` and `WILL_NOT_TOUCH` ("any other folder, project or container (an `ark` of
   your own, and `ark-test`, among them)"), carried word for word by AGENTS.md, GEMINI.md and the skill; README,
   `deploy/README.md`, `docs/commands.md`, `docs/connector.md`, `docs/designs/install.md`'s current sections, the
   component READMEs' commands (`docker compose -p ...`), `connect.py`'s local entry line.
5. A test that no user-facing text says `pda` outside the allowed list: it scans the engine's printed strings
   (`tour.py`, `codes.py`, `manifest.py`, `__main__.py`), AGENTS.md, GEMINI.md, the skill, README.md and the
   documents `llms.txt` lists for users, for `\bpda\b` and `pda-` and `pda_`, allowing `PDA-n` ids, `pda.own_data`,
   the OAuth scope's line, `python -m pda.` for the own-data commands of section 4, and history.

**Tests**: the whole suite with `-m "not model"`, the compose tests with Docker (the test project is now
`ark-test`), and the by-hand check of section 6 on a computer holding an old demo: `plan` says `install.renamed`,
`remove --everything` takes `pda` whole, the first start of `ark-demo` carries the model over, and `docker volume ls`
shows no `pda_` volume afterwards.

**Size**: mechanical for the most part (the names are constants in a few places and words in many); the new parts
are section 6's old-record paths and the carry-over. About a day with review. It does not change the gateway's,
the connector's or the store's behaviour.

## 8. The user's decisions

| # | Question | Options | Recommendation |
|---|---|---|---|
| R1 | The projects' names | (a) `ark-demo` for the installer's demo, `ark` for an Ark of your own, `ark-test` for the tests; (b) `ark` for both demo and own data, `ark-test` | **(a)**: it is the user's "Ark demo", and the demo can never share a project with an Ark of your own |
| R2 | The command | (a) `python -m ark.install`, a thin package, internals stay `pda`; (b) keep `python -m pda.install`; (c) rename the package now | **(a)**: the most-typed string says Ark, in a day, without conflicting with the fix waves; (c) after v0.1.0 if wanted |
| R3 | Existing demos | (a) remove and install again, the engine knowing the old name for one release, the model carried over; (b) migrate in place | **(a)**: the demo holds only the made-up life, and (b)'s volume copier is the risky part |
| R4 | What stays `pda` | the list in section 5 | **as listed**: none of it is something a demo user sees or types; the `PDA_*` variables, the scope and the own-data mark can follow a package rename later |

**Decided** (the user, 2026-11-30): R1 (a), `ark-demo` for the installer's demo, `ark` for an Ark of your own, `ark-test` for the tests; R2 (a), `python -m ark.install` over the unchanged `pda` package; R3 (a), an old demo removed and installed again, the model's volume carried over. R4 was not asked: its recommendation, section 5's list as given, stands unless the user says otherwise.
