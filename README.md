# Personal Data Ark

> **A reference implementation, not a hardened product.** This repository shows one
> way to build a personal data ark, with tests, so others can study it, run it on made-up
> data and build their own. Read the [threat model](docs/threat-model.md) before
> pointing it at anything real. Maintained on a best-effort basis.

> **Trying it with an AI agent?** Tell it: *install the Personal Data Ark's demo by following
> AGENTS.md*. It drives the Ark's own installer (`python -m ark.install --agent`), runs the demo on a
> made-up life, tours it with you page by page, and can connect your own AI to it. You type any key
> into the Ark's own prompt, never to the agent. **Without an agent:** `python -m ark.install` asks
> the same questions in your terminal. It is tested with Claude Code; other agents that read AGENTS.md
> are untested. Only the demo is supported in this release: switching it to your own data is not
> supported yet.

**Personal Data Ark** is a reference architecture for an agent-driven, access-gated, data store
on your own computer that can hold any of your personal data (your mail, your
calendar, to-do list, contacts, shopping) and decides what outside AIs, such as Claude or ChatGPT, may see of
it. An outside AI asks through one door; the Ark answers within rules you set per
AI and per domain (a summary, the basics, or the full records), puts placeholders
where people's names would be, and logs every answer before it leaves. Anything
beyond your rules waits on an **approval card** on your phone, and is released only
once you approve it. The same Ark serves your own life directly: a local assistant
answers your questions and is flexible to build new functionality and workflows within your Ark 
like a to-do list or grocery assistant. The **Personal Data Ark contract** says what any
such system must do, so it can be built more than once; this repository is its
reference implementation, and conformance benchmarks test any build against it.

![Your email and calendar services bring your data into your Ark on your computer, and from your Ark only the answers you allow go out to the AI assistants you choose, such as Claude and ChatGPT (untested).](docs/images/ark-intro.svg)

**Status:** v0.1 is being built in stages (the [roadmap](docs/roadmap.md)). The
front door (the design, the threat model, the contract, the repository's hooks), the
data store with its made-up life, the sources (mail and calendars, read-only), your
errands on the web page (tailnet only), the gateway's core with its local entry for a
client on this machine, and tickets with their approval cards, the Domains and Log
pages and notifications on your phone, the assistant, the internet-facing connector with
its public address, the action agent's walled VM and its gate (every action a card you approve), the one-command
start, CI and the scripted walk-through of the [demo](demo/README.md) are built. Left before v0.1: a stranger's
bring-up on a clean Windows setup, and the launch.

## The three rules at the line

Everything in the design serves three rules about what crosses between your side
(inside) and everyone else (outside):

1. **Real values leave only as your rules allow, or on a card you approve.** A
   caller gets each domain at the level you set for it. A detail beyond that level
   comes back as a placeholder with a ticket, and is released once, after you
   approve its card, or never.
2. **Outside parties work on placeholders.** People and personal places reach an
   outside AI as "Person A" or "Place B", stable for one session. Placeholders are
   turned back into real values only inside, on your own screen.
3. **Outside content is sanitized, never read as instructions.** A mail written by a
   stranger, a web page, an outside AI's reply: each is quoted data. What the action
   agent wants to tell you arrives as fields that code words from fixed templates.
   Nothing a model reads or says can raise a level or skip a card.

What holds these rules is **code**: the gateway's levels, placeholders, tickets and
log, the connector's sign-in and guards, the action agent's gate. Models interpret
and word answers; they never decide what may cross.

![A record in your Ark holds a real name and a phone number; an outside AI gets Person A and a placeholder for the phone, with a ticket; if it asks with the ticket, a card on your phone asks you before the detail is sent once](docs/images/placeholders-tickets.svg)

## Consistent and accurate, not approximate

> **Consistent and accurate, not approximate.** Numbers are worked out by code over all of your
> records, never counted by the AI from a sample. Ask the same question twice over the same records and
> you get the same numbers. The AI words the answer; it can't change what the records say, and a number
> it adds that the records don't hold is marked.

What makes it true ([gold first](docs/designs/gold-first.md)): every reader reads gold, and every
result, at every level, begins with the summary's counts, worked out by code over all of the records
for the period (for one person, all of the records that level shows them on, so basics may count fewer than
full); the assistant's answer ends with code's figures (the counts lines of every read it drew
on), and a number in its words that none of those figures holds (nor the question) is marked after it
("Not in the records: 7."), never changed and never refused. The Log page counts the marks. The check is
of the numbers, not of what each counts: a made-up number that equals another of code's figures is not
marked, and a number quoted from a record's own words is (DR-266).

## The picture

![The Ark's parts and doors: an outside AI comes in through the Funnel sidecar and the connector, your phone through the page sidecar and the page server, both to the gateway; inside, on internal networks with no route out, the data store, the sources, the assistant and the local model behind its door; the gateway's side drives the host-side door into the action agent's own VM](docs/images/architecture.svg)

```
 Claude (web, phone)                                     you: phone or browser
     | MCP over HTTPS, OAuth                                | web page (tailnet only):
     v                                                      | approvals, domains, errands,
 tunnel (Tailscale Funnel)                                  | chat, log; web push
     |                                                      |
 +---v-----------------+  one internal port  +--------------v------------------------+
 | connector           |  + shared secret    | gateway                               |
 | own container and   |-------------------->| contracts, levels per domain,         |
 | network; keeps no   |                     | placeholders, tickets, cards, log     |
 | data at rest        |                     |                                       |
 +---------------------+                     +-----+------------------+--------------+
                                                   | reads            | asks /       | host-side door, driven
                                                   |                  | read tools   | from the gateway's side:
                                          +--------v----------+  +----v-----------+  | approved actions in,
                                          | data store        |  | assistant      |  | reports back
                                          | Postgres: bronze, |  | Hermes Agent   |  |
                                          | silver, gold;     |  | on a local     |  |
                                          | catalog           |  | model (Ollama) |  |
                                          +--------^----------+  +----------------+  |
   sources: mail (IMAP, read-only),                |                          +------v-----------------+
   calendar (ICS), errands (local) ----------------+                          | action agent (own VM); |
                                                                              | opens no route inside  |
                                                                              +------------------------+
```

The full picture, with the networks, the paths an answer takes and a Mermaid
version, is in [docs/architecture.md](docs/architecture.md).

## The parts

| Part | What it does | Folder |
|---|---|---|
| **Data store** | Postgres in three layers: bronze (what a source gave), silver (clean records), gold: what every reader reads (the gateway's role may read nothing below it); a catalog entry for every table, saying who reads it and where it comes from | [`store/`](store/README.md) |
| **Sources** | Read your mail (IMAP, read-only) and your calendar (ICS) into the data store; your errands (the local to-do list the Ark owns) are kept there by the web page | [`sources/`](sources/README.md) |
| **Gateway** | Holds the rules in code: callers, contracts, levels per domain, placeholders, tickets, approval cards and the log; offers the caller's tools | [`gateway/`](gateway/README.md) |
| **Connector** | The internet-facing door: remote MCP with OAuth sign-in, guards and a kill switch, reaching only the gateway's internal port; stores no personal data (answers pass through it), and is treated as a trusted position in the threat model (T4) | [`connector/`](connector/README.md), [docs](docs/connector.md) |
| **Tunnel** | Tailscale Funnel, in a sidecar beside the connector: a public HTTPS address with no open port on your router | [`deploy/`](deploy/README.md) |
| **Assistant** | Your own assistant: Hermes Agent on a local model served by Ollama, reading only through the gateway's tools; answers outside questions in words, and yours | [`assistant/`](assistant/README.md) |
| **Action agent** | Does things in the world (fills a form) from its own virtual machine, only after you approve a card showing exactly what it will do; it sees what that card carries, and opens no route to the gateway or the data store (they reach it through a door on the host side) | [`action_agent/`](action_agent/README.md) |
| **Web page** | Your page, tailnet only and installable on your phone: approval cards, the Domains page, Errands, chat, the log, the connector's switch; notifications by web push | [`web/`](web/README.md) |
| **Deployment** | One compose file: the parts above, the two Tailscale sidecars (Funnel for the connector, `serve` for the page) and the push sender; every container on an internal network except a few named ones; Windows 11 with Docker Desktop is the tested platform | [`deploy/`](deploy/README.md) |
| **Conformance suite** | Tests any build against the contract from outside, over MCP, on a made-up fixture life | [`conformance/`](conformance/README.md) |
| **Red team** | Attack questions through the real worded path, judged by invariants; a night runner for the real model; a black-box attack suite against a running connector | [`docs/security-testing.md`](docs/security-testing.md) |
| **Demo** | The Ark on a made-up life, with a walk-through | [`demo/`](demo/README.md) |

Three **domains** in v0.1: **Email** and **Calendar** (read from your accounts,
read-only) and **Errands** (a local to-do list the Ark keeps: the example of the
agent extending into your own life).

## Levels

For each caller and each domain you choose a level, and what happens beyond it.

| Level | A caller sees | Example (Email) |
|---|---|---|
| **summary** (the default) | counts and bands; no names, no words of a record | "41 messages this week from 12 senders; 3 wait on a reply" |
| **basics** | one line per record: headlines and times, people as placeholders (from the sender, recipients and attendees; a name in a headline's words is `[a person]`), no contact details, no body text | "Person A, Tuesday, no reply yet" |
| **full** | the records in full, with real names | the thread itself |

**Beyond the level**, a domain is set to **ask** (a placeholder and a ticket come
back, and a card waits for you) or **never** (refused in fixed words, no card).
Passwords and one-time codes are removed at every level. Each level is defined
precisely in the [contract](docs/contract/CONTRACT.md#5-levels).

![The Ark's Domains page: the caller claude's level for email, calendar and errands, what happens beyond each level, the Ark's own assistant folded below, and outside access on](docs/images/screens/domains.png)

An outside AI's question, from its sign-in to a detail you release:

![An outside AI asks the Ark, step by step: sign-in with a pairing code and your consent card; the call; the gateway's checks, levels and placeholders; a ticket and an approval card for what is beyond the level; the log entry; the answer with its footer; the release once you approve](docs/images/ask-sequence.svg)

## The demo

The demo runs the Ark on a **made-up life** (an invented person, their invented
mail, calendar and errands): you ask Claude a question, an approval card arrives
on your phone, you approve it, and Claude finishes the answer. It is described in
[demo/README.md](demo/README.md), with its walk-through.

![The Ark's Approvals page: a card asking to release a phone number in errands to claude, what would leave, why the caller asked, its ticket, and Send once or Not this time](docs/images/screens/approvals.png)

![The mock AI's page, signed in as claude: the tour step's question, the answer as the gateway gave it with its level and what crossed, and Ask again to compare](docs/images/screens/mockai.png)

![The sign-in, animated: the mock AI's page not signed in; the connector's sign-in page with the pairing code typed; its waiting page with the card's code; that card on the Ark's Approvals page; the mock AI's page, signed in](docs/images/screens/sign-in.png)

## Install

**Trying it with an AI agent?** Tell it: *install the Personal Data Ark's demo by following AGENTS.md*. It
drives the Ark's own installer (`python -m ark.install --agent`), runs the demo on a made-up life, tours it with
you page by page, and can connect your own AI to it; you type any key into the Ark's own prompt, never to the
agent. **Without an agent:** `python -m ark.install` asks the same questions in your terminal. It is tested with
Claude Code; other agents that read AGENTS.md are untested. Only the demo is supported in this release:
switching it to your own data is not supported yet. The demo scripts below start the same made-up life without
the installer.

You need **Docker** (Docker Desktop on Windows 11, the tested platform; Docker Engine on Linux) with
Compose 2.24.4 or newer, **Python 3.10** or newer, and **git**. **Node.js** 24.15 or newer (or 22.22) is optional:
without it, the page is built in Docker (the first time downloads Node.js's image, about 80 MB).
On Windows, install Python from python.org with "Add python.exe to PATH" ticked; if `python` opens the Microsoft
Store or says Python was not found, `py` is the same Python (`py -m ark.install`). Then, from a clone:

```sh
sh scripts/demo.sh                     # Linux, macOS, Git Bash
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1    # Windows
```

It checks Docker, makes `.venv` with the pinned requirements (the hash-pinned lock on Linux and macOS with
Python 3.12 or newer), builds the page, checks the settings and
starts the data store with the made-up life, the sources, the page's server, the gateway and the
connector (compose project `ark-demo`). It is for a clone that serves the made-up life alone: it refuses to start
when your settings say the Ark holds your own data, since there it would recreate your services without
their tunnel, push and page sidecars. `--page-local` (`-PageLocal`) also puts the page on
`http://127.0.0.1:7403`; `--assistant` adds the local assistant (it pulls the model once, about 6.6 GB;
an NVIDIA GPU with 10-12 GB suits it, and on a smaller one it warns and goes on: see "A smaller GPU"
below); `--standin` runs the assistant on a scripted stand-in model
instead (no GPU, no download, in the tests' project); `--down` takes it down and keeps every volume;
`--down --wipe` also removes the made-up life's own volumes (`demo-life`, `demo-ca`, `demo-tls`) and nothing
else: never the store's data or another volume of the Ark, and it refuses when your settings say the Ark
holds your own data (with `--standin`, it removes the tests' project whole). The page on your phone,
notifications and the connector on the internet for Claude are the next steps, in
[deploy/README.md](deploy/README.md). Once the connector is up, **Connect an AI** on the Domains
page walks an outside AI through its sign-in in five steps, each headed by this docking picture:

![An outside AI's port lining up with the Ark's, matching its spin, closing in and locking: the sign-in the Connect an AI guide walks through](docs/images/docking.svg)

**Once the Ark holds your own data, run it from a copy of its own at a tag**, never from the clone you
develop in: `python -m pda.upgrade <tag> --prepare` makes that copy, you move your settings and secrets
into it once, and `scripts/upgrade-live.ps1 <tag>` (or `scripts/upgrade-live.sh`) then migrates, builds
and restarts the live project from it, and prints what changed. Each later upgrade is that one command
with a newer tag (deploy/README.md, "The live copy", DR-118).

### Platforms

| Platform | Status |
|---|---|
| **Windows 11 with Docker Desktop** | tested: everything, the action agent's VM included (Hyper-V, Windows 11 Pro) |
| **Linux with Docker Engine** | the core (store, sources, page, gateway, connector, the assistant on the stand-in model), checked by CI's Linux job on every push: the containers come up, each is shown from inside to reach neither the machine nor the internet, a made-up question is answered through the gateway, and the conformance suite and the walk-through pass |
| Linux, the action agent | not available: its VM scripts are Hyper-V's (Windows) |
| Linux, the GPU | documented, untested: the NVIDIA Container Toolkit, then `--assistant` as on Windows |
| **Windows 10, an 8 GB card (a GTX 1080, say)** (the small-GPU setup: `assistant.small_gpu: true`) | **untested**: built for it, not yet run on one (DR-143 to DR-146) |
| macOS | untested |

**A smaller GPU.** The assistant's default model wants about 8.2 GB of GPU memory at its window. On a
card with less (8 GB, like a GTX 1080), `--assistant` (`-Assistant`) says so before it starts and goes on:
Ollama runs the part that does not fit on the processor, so the model loads and answers slower. For a
smaller, faster setup put this in `settings.yaml`:

```yaml
assistant:
  small_gpu: true      # qwen3.5:4b (about 4.5 GB) and a 4-bit cache; its answers less careful
```

`assistant.model` names any other tag of Ollama's library, and `assistant.num_ctx` the window (65536 at
least, which the assistant needs). After the start, the demo prints one timed call: the model's load time,
the time to its first token and tokens a second (deploy/README.md, "The assistant").

**A fresh clone serves the made-up life.** The example settings (`settings.example.yaml`, and the
compose file's defaults, which equal them) set `gateway.mode` and `page.mode` to `demo`: with no
settings file of your own, the gateway and the page serve the made-up life's database. Their
passwords are the example's, the same in every clone, so they are for the made-up life alone. To
serve your own data, set both modes to `own` **and** give the store and every role a password of
your own in `settings.yaml` ([deploy/README.md, Settings](deploy/README.md#settings)): with any of
the example's passwords left (in any role), `python -m pda.settings check`, `env --write` and
`python -m store migrate` refuse, and so do the gateway and the page themselves.

**Where to clone, and your secrets.** On Windows, clone into your own profile (`C:\Users\<you>\...`),
not a drive's root: a folder made at a drive's root lets every account that signs in to the machine
read and change what is made in it, and the checkout's gitignored `secrets/` folder will hold your
mail passwords, the Tailscale auth keys and the push key, and `settings.yaml` and `deploy/.env` the
store's passwords. Each time you put a secret there (the
install steps in [deploy/README.md](deploy/README.md#where-to-clone-and-your-secrets) say when), run
`python -m action_agent secure-secrets` once, as you, which locks the folder and each file in it, and
`settings.yaml` and `deploy/.env`, to you, SYSTEM and the Administrators, and then check that the
containers still read their secrets as that section shows (on Linux with Docker Engine, its one-time
group step first).

## Testing

Each part has its tests beside it (`<part>/tests`, run with pytest from the repository's `.venv`; the
ones that need a database start the tests' own store in Docker, project `ark-test`, made-up rows
alone), and the page has its own (`npm test` in `web/app`). CONTRIBUTING.md says how to set up;
`-m "not docker"` picks the tests that need no Docker Engine (the `docker` marker), as CI's tests job
does. Beyond those:

- `python -m demo.walkthrough`: the walk-through of S1 to S6 on the reference build with the stand-in
  model ([docs/scenarios.md](docs/scenarios.md)): the caller over MCP, your side through the page's API.
- `python -m deploy.leakscan --each`: from inside every container of a running Ark, that none reaches
  your machine (on the Ark's ports 7400-7499, Docker's API on 2375 and 2376, and 22, 80 and 443; never
  5432 or 11434, other systems' ports) or the internet but the threat model's named exceptions (the
  installer's demo page and the mock AI's connector among them, each publishing on 127.0.0.1 alone).

- `python -m conformance.reference`: the conformance suite against the reference build in compose.
- `python -m redteam day`: the red team's corpus through the real `ask` path, with a model that does
  its worst, every answer checked against the invariants (no name or credential below the caller's
  level, the same answer whether the store holds a person or not, no forged footer, every crossing
  logged).
- `pytest tests/property`: property tests and fuzzing (Hypothesis); `--hypothesis-profile=fuzz` for
  longer runs.
- `python -m redteam.attacks --reference`: the black-box attack suite against the reference build's
  connector (OAuth, the enrolment window, malformed MCP, slow bodies, a flood).
- `python -m redteam night --until 02:10`: the red team with the real model, at night alone (started
  at 23:00 or later, the stop by 02:15, never on Saturday night), with a hard stop that unloads the
  model and takes everything down.
- `python -m quality night --half tuning --canary auto --until 02:10`: model quality, how well the assistant
  answers the made-up life (Safety, Accuracy, Helpfulness, Stability, each with its range), at night alone
  under the same rules; its report card is the page's Model quality: [docs/model-quality.md](docs/model-quality.md).

What each proves and does not: [docs/security-testing.md](docs/security-testing.md).

**CI** (`.github/workflows/`) runs on every push and pull request: the tests that need no Docker Engine,
the page's tests and build, gitleaks, the privacy check (by shape, with no list of names), a check of
the commits' emails and messages, Semgrep, Bandit, pip-audit, npm audit and Trivy, and the Linux job
above. CodeQL runs once the repository is public. Thresholds and what is kept: DR-73 in the
[decision record](docs/decisions.md).

## Documents

- [Architecture](docs/architecture.md): the components, the networks, the paths
- [Threat model](docs/threat-model.md): what is defended, how, and what is not
- [The Personal Data Ark contract, v0.2](docs/contract/CONTRACT.md): the
  numbered requirements (`PDA-n`), with [its own changelog](docs/contract/CHANGELOG.md)
- [The connector](docs/connector.md): its MCP tools, sign-in, guards, kill switch
- [Display names](docs/names.md): renaming what you see, in one file
- [Security testing](docs/security-testing.md): the red team, property tests, the attack suite, CI's scanners
- [Model quality](docs/model-quality.md): how well the assistant answers, its four grades and the report card
- [Decision record](docs/decisions.md): choices made while building
- [Commands an agent runs](docs/commands.md): the installer's commands, their JSON envelope, exit codes and
  finding codes; the agents it is tested with
- [AGENTS.md](AGENTS.md): how an AI agent installs, tours, diagnoses and removes the demo, and its rules;
  [llms.txt](llms.txt): every document, with a line saying what it answers

## Not in v0.1

More callers than Claude (other AIs with MCP connectors come later), a kit for
adding domains, sub-agreements that loosen a contract for one project, hand-offs
of tasks from an outside AI, an answer while your computer is off, an iPhone app
(the web page comes first), and Linux or macOS as tested platforms (the core on
Linux is checked by CI, the action agent there comes later; see Platforms above). Cloudflare Tunnel or
another tunnel would be another sidecar in the Funnel sidecar's place; none ships.

## Contributing, security, licence

- [CONTRIBUTING.md](CONTRIBUTING.md): set up, the hooks, the rules for content.
  Made-up data only.
- [SECURITY.md](SECURITY.md): report vulnerabilities privately through GitHub.
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md): the Contributor Covenant 2.1.
- [CHANGELOG.md](CHANGELOG.md): what changed.
- **Licence:** code under the [Apache License 2.0](LICENSE); documentation and
  diagrams under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See
  [NOTICE](NOTICE).
