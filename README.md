# Personal Data Ark

**Personal Data Ark** lets an AI help with your life without handing your life to the AI.

AI assistants are most useful when they know you: your messages and calendar, contacts, purchases, your files, your apps and devices. Today, fully using AI means connecting each of your accounts and handing over everything. Ask one which airline you fly the most, and years of your travels go to a company's servers. What happens to them there is the company's call, and you can't take them back...just because you wanted to know you fly Delta the most.

The Ark is the middle setting. It holds your data on your own computer and gives each AI only what you have decided that AI may know. Your data stays home, and the AI gets answers, not access.

An outside AI, such as Claude or ChatGPT, asks through one door. The Ark answers within rules you set per AI and per kind of data (a summary, the basics, or the full records), puts placeholders where people's names would be, and logs every answer before it leaves. Anything beyond your rules waits on an **approval card** on your phone and is released only once you approve it. The design is not tied to one kind of data: this release reads mail, calendars and a to-do list, and the same gate can stand in front of any personal data you bring to it. The same Ark serves your own life directly: a local assistant answers your questions, and you can build new workflows inside it, such as a grocery assistant. The **Personal Data Ark contract** says what any such system must do, so it can be built more than once; this repository is its reference implementation, with conformance benchmarks to test any build against it.

![The Personal Data Ark in three beats, on a loop of nine seconds. One: your AI asks, "Who is waiting on a reply from me?", and the question goes to the Ark. Two: the Ark checks, by rules you set on your own computer, while it looks at your data: who is asking (they are authorized), what it can see (mail and calendar only) and how much it may see (the basics only, names as placeholders). Three: your data stays home, and the AI gets an answer, "Two people wait: Person A and the library", never the records. Your data, you decide who sees it.](docs/images/ark-in-three-beats.gif)

**Status:** v0.1 is built as a reference architecture, not a hardened product. It is presented with a demo that shows one way to build a personal data ark, with tests, so others can study it, run it on made-up data and build their own. In the demo, data is stored locally in Postgres to keep the demo self-contained. In actual use, the user's data can be accessed by the Ark through a typical connector to the online service (ie email service). To guard against prompt injection, it is recommended to set up a reversed gateway. Read the [threat model](docs/threat-model.md) before pointing it at anything real. Maintained on a best-effort basis. See [what is built and tested today](#what-is-tested-and-supported-today) and the [roadmap](docs/roadmap.md).

**Trying it with an AI agent?** Tell it: *install the Personal Data Ark's demo by following
AGENTS.md*. It drives the Ark's own installer (`python -m ark.install --agent`), runs the demo on a
made-up life, tours it with you page by page, and can connect your own AI to it. You type any key
into the Ark's own prompt, never to the agent. **Without an agent:** `python -m ark.install` asks
the same questions in your terminal. It is tested with Claude Code; other agents that read AGENTS.md
are untested. Only the demo is supported in this release: switching it to your own data is not
supported yet.

## The Three Principles

Everything in the design serves three principles about what crosses between your side
(inside) and everyone else (outside):

1. **Real values leave only as your rules allow, or on a card you approve.** A
   caller gets each domain at the level you set for it. A detail beyond that level
   comes back as a placeholder with a ticket, and is released once, after you
   approve its card, or never.
2. **Outside parties work on placeholders.** People and personal places reach an
   outside AI as "Person A" or "Place B", stable for one session. Placeholders are
   turned back into real values only inside, on your own screen.
3. **Outside content is sanitized, never read as instructions.** A mail written by a
   stranger, a web page, an outside AI's reply: each is quoted data. What a tool that acts for you
   wants to tell you arrives as fields that code words from fixed templates.
   Nothing a model reads or says can raise a level or skip a card.

What holds these principles is **code**: the gateway's levels, placeholders, tickets and
log, the connector's sign-in and guards. Models interpret
and word answers; they never decide what may cross.

![Your online services, such as email, calendar, contacts, smart home, and health and fitness, and the local data on your computer, such as apps you build, files and photos, come into your Ark on your own computer, and from your Ark, past your rules, only the answers you allow go out to the AI assistants you choose, such as Claude, ChatGPT (untested) and other local AIs, in a picture of what an Ark can hold, not of what is built today.](docs/images/ark-intro.svg)

## Consistent and accurate, not approximate

**Consistent and accurate, not approximate.** Numbers are worked out by code over all of your
records, never counted by the AI from a sample. Ask the same question twice over the same records and
you get the same numbers. The AI words the answer; it can't change what the records say, and a number
it adds that the records don't hold is marked.

![One example question, Which airline do I fly the most?, answered two ways. Without an Ark, an AI connected straight to your inbox reads a sample of your messages, with names, dates, booking references and prices on them, and guesses an answer that may be wrong. With an Ark, code on your computer counts across all your mail, and only the answer, Delta, goes out](docs/images/with-without-ark.svg)

How it works ([gold first](docs/designs/gold-first.md)):

- **Counts come from code.** Every result, at every level, begins with counts that code worked out over all of the records for the period. For one person, that is all of the records the level shows them on, so the basics may count fewer than the full records.
- **The answer ends with those figures.** The assistant's answer closes with code's counts from every read it drew on.
- **A number from nowhere is marked.** A number in the assistant's words that is in none of those figures, and not in your question, is marked after the answer ("Not in the records: 7."). The answer is never changed and never refused. The Log page counts the marks.
- **The limit.** The check is of the numbers, not of what each counts: a made-up number that equals another of code's figures is not marked, and a number quoted from a record's own words is (DR-266).

## The picture

What the Ark does with one question from an outside AI, step by step: who it lets in, what it reads on your computer, what it changes, and the little that leaves.

![A looping picture of one question through the Ark: an outside AI comes in at the gate, passes sign-in, contract and budget, and waits at the counter; the records ride a belt back from the data store through three scanners, level, scrub and approval, where names become Person A and Person B and a phone number is held with a ticket; the answer is worded, checked, logged, and handed over at the same gate; later you tap Not this time on your phone, the ticket comes back declined, and the number is never sent](docs/images/ark-visit.svg)

*An example, on a loop of about a minute, with made-up people. The parts that do this work, and the doors between them, are in the diagram below.*

### One question, stage by stage

**The gate: the MCP connector.** The question arrives at the Ark's one public door. The connector is a
remote MCP server, reached at a public HTTPS address that Tailscale Funnel gives it, so no port is open on
your router. It checks the caller's access token and applies size and rate limits before anything else, then
forwards the call to the gateway's internal port with a shared secret. It reaches nothing else, keeps no
personal data, and has a kill switch held in the gateway that shuts it at once.

**Sign-in.** Only an AI you have let in can ask. The first time, the AI signs in with OAuth (claude.ai by
its client metadata document, with PKCE), inside an enrolment window you open yourself and bound to you
by a pairing code. Then a consent card on your phone asks "Allow this AI?". After that the AI presents a
short-lived token, kept by the Ark only as a hash. A refresh token used twice ends every token of that sign-in.

**Contract.** The gateway looks up what this caller may get. A contract, such as `claude@1`, sets a
level for each domain (none, summary, basics or full), what happens to a detail beyond that level (ask you,
or never), and a budget. Contracts live in the gateway's tables and only you change them, on the Domains page.
A caller that is switched off, or unknown, is refused here, and so is a request for a domain at none.

**Budget.** Every request must say why it is asking (a purpose, such as "catching up on replies") and stay
within the caller's budget: a number of requests per period, set in its contract. Code checks both against
the log. Without a purpose the answer is `no-purpose`, and over the budget it is `over-budget`. Either way
the visit ends here, before any data is read.

**The counter: the Ark's assistant.** A question asked in words (`ask`) goes to the Ark's own assistant:
Hermes Agent on a local model that Ollama runs on your computer. The outside AI never talks to it
directly. While the question is open, the gateway answers the assistant's reads as the caller who asked,
at that caller's levels and with its purpose, one question at a time. The assistant can read nothing more
than the caller could. (A caller that asks for records with `get_details` skips the assistant: code alone
answers, with no model on the path.)

**The data store.** The records are read by code from the data store, Postgres on your own disk. The sources
have already turned your mail and calendar into clean records in its gold layer, and the gateway's database
role can read gold and nothing below it. At this point the records still hold real names and addresses, but
they are inside your computer and nothing has left.

**Level.** Each record is cut down to the caller's level for its domain. Summary gives counts, basics adds
the headlines (who, when, about what, whether you replied), and full gives the records with their words.
This is done by code with a fixed list of fields per level, so a field a level does not include, such as a
thread's internals below full, is never part of the answer, however the answer is later worded. Basics and
full begin with the same counts summary gives, so the numbers agree at every level.

**Scrub.** Below full, people's names become placeholders, such as Person A and Person B, and the same
person keeps the same placeholder for the whole session. Only your own page turns them back into names. Phone
numbers, addresses and other contact details in the text are masked (`[a phone]`), and passwords and one-time
codes are removed at every level, full included. The scrubber is code, working from the people the store
knows and from patterns, not from a model.

**Approval.** A detail beyond the caller's level, where its contract says "ask me", is held back. The gateway
puts a ticket in its place, and a card appears on your page with a notification on your phone, in fixed
words: "Send once" or "Not this time". The rest of the answer carries on without the detail. The caller can
collect the detail with the ticket later, once only, and only if you said yes. A card left alone lapses.

**The answer: worded, then checked.** For `ask`, the assistant writes the answer from what passed the
level, scrub and approval stations. Code then checks the words before they can leave. Every placeholder
must come from the reads, no other name may appear, and every number is held against code's own counts; a
number the records do not hold is marked. The model can word an answer, but it cannot widen what the reads
gave it.

**The log.** Every answer is logged before it leaves: the question, its purpose, what was read and at which
level, the answer as sent, and its status. If the log entry cannot be written, nothing is sent. The log is
yours to read on your page.

**Back out the gate.** The answer goes back through the connector the way it came. Its footer, written by
code, says the status (here `partial`, with one ticket waiting), the level, the ticket and how fresh the data
is. The caller gets placeholders and headlines, and your people's names stay home.

**Later: your phone.** When you answer the card, the ticket changes. Tap "Send once" and the caller can
collect the detail one time, and that collection is logged. Tap "Not this time" and the ticket says declined, so the detail never leaves.

![The Ark's parts and doors: an outside AI comes in through the Funnel sidecar and the connector, your phone through the page sidecar and the page server, both to the gateway; inside, on internal networks with no route out, the data store, the sources, the assistant and the local model behind its door](docs/images/architecture-core.svg)

The full picture, with every part, the networks, the paths an answer takes, a text drawing and a Mermaid
version, is in [docs/architecture.md](docs/architecture.md).

## The parts

Five words used from here on:

- A **caller** is an outside AI that asks the Ark, such as Claude.
- A **domain** is one kind of data. v0.1 has three: **Email** and **Calendar** (read from your
  accounts, read-only) and **Errands** (a to-do list the Ark keeps itself: the example of an app
  built on the Ark).
- A **contract** is what one caller may get: its level for each domain, what happens beyond that
  level, and its budget.
- **MCP** is the protocol AI assistants use to reach outside tools; the Ark is one such tool.
- Your **tailnet** is your own private Tailscale network: only your devices are on it.

| Part | What it does | Folder |
|---|---|---|
| **Data store** | Postgres in three layers: what a source gave (bronze), clean records (silver), and the records every reader reads (gold). The gateway may read nothing below gold. A catalog entry for every table says who reads it and where it comes from | [`store/`](store/README.md) |
| **Sources** | Read your mail (IMAP, read-only: a message's headers and its plain text, never marked read) and your calendar (ICS) into the data store; your errands are kept there by the web page | [`sources/`](sources/README.md) |
| **Gateway** | Holds the rules in code: callers, contracts, levels per domain, placeholders, tickets, approval cards and the log; offers the caller's tools | [`gateway/`](gateway/README.md) |
| **Connector** | The internet-facing door: remote MCP with OAuth sign-in, guards and a kill switch, reaching only the gateway's internal port. It stores no personal data (answers pass through it), and the threat model treats it as a trusted position | [`connector/`](connector/README.md), [docs](docs/connector.md) |
| **Tunnel** | Tailscale Funnel, in a container beside the connector: a public HTTPS address with no open port on your router | [`deploy/`](deploy/README.md) |
| **Assistant** | Your own assistant: Hermes Agent on a local model served by Ollama, reading only through the gateway's tools. It answers your questions in chat, and puts into words the answers an outside AI gets | [`assistant/`](assistant/README.md) |
| **Web page** | Your page, tailnet only and installable on your phone: approval cards, the Domains page, Errands, chat, the log, the connector's switch; notifications by web push | [`web/`](web/README.md) |
| **Deployment** | One compose file: the parts above, two Tailscale containers (Funnel for the connector, `serve` for the page) and the push sender. Every container is on an internal network with no route out, but the few the [threat model](docs/threat-model.md) names. Windows 11 with Docker Desktop is the tested platform | [`deploy/`](deploy/README.md) |
| **Conformance suite** | Tests any build against the contract from outside, over MCP, on a made-up fixture life | [`conformance/`](conformance/README.md) |

| **Red team** | Attack questions through the real worded path, judged by invariants; a night runner for the real model; a black-box attack suite against a running connector | [`docs/security-testing.md`](docs/security-testing.md) |
| **Demo** | The Ark on a made-up life, with a walk-through | [`demo/`](demo/README.md) |

An Ark can also be given tools that act for you, each action behind a card you approve. One is built, outside the demo: the [action agent](action_agent/README.md), which fills in a form from its own virtual machine (Windows 11 Pro with Hyper-V).

## Levels

For each caller and each domain you choose a level, and what happens beyond it.

| Level | A caller sees | Example (Email) |
|---|---|---|
| **none** (the default) | nothing of the domain, not even a count: refused in fixed words | "This request was refused: the user gives this caller no access to these records." |
| **summary** | counts and bands; no names, no words of a record | "41 messages this week from 12 senders; 3 wait on a reply" |
| **basics** | one line per record: headlines and times, people as placeholders, no contact details | "Person A, Tuesday, no reply yet" |
| **full** | the records in full, with real names | "Dana Whitlock, 'Thursday's plan', Tuesday 14:05, no reply yet" |

For Email, **full** also gives each message's text, with passwords and codes removed; below full a message's
text never appears. At full a connected AI reads that text as a stranger wrote it, unguarded against prompt
injection: safe in the demo, whose mail is all made up, and so the demo's alone: an Ark serving your own mail
gives no message's text at any level until it has a reader with no tools ([known limits](docs/roadmap.md#known-limits-of-the-demo)).

A new caller starts at none in every domain, until you give it more; the demo's callers are set at summary.

**Beyond the level**, a domain is set to **ask** (a placeholder and a ticket come
back, and a card waits for you) or **never** (refused in fixed words, no card). At none there is nothing to
go beyond, so the setting does not apply.
Passwords and one-time codes are removed at every level. Each level is defined
precisely in the [contract](docs/contract/CONTRACT.md#5-levels).

![The Ark's Domains page: the caller claude's level for email, calendar and errands, what happens beyond each level, the Ark's own assistant folded below, and outside access on](docs/images/screens/domains.png)

An outside AI's question, from its sign-in to a detail you release:

![An outside AI asks the Ark, step by step: sign-in with a pairing code and your consent card; the call; the gateway's checks, levels and placeholders; a ticket and an approval card for what is beyond the level; the log entry; the answer with its footer; the release once you approve](docs/images/ask-sequence.svg)

## The demo

The demo runs the Ark on a **made-up life** (an invented person, their invented
mail, calendar and errands): an outside AI asks a question, an approval card arrives
on your page, you approve it, and the AI collects the detail.

In the installer's tour, a **mock AI** plays the outside AI on a page of its own, on your
computer, so the demo needs no account anywhere. With the connector on the internet and a
Claude plan that allows custom connectors, Claude itself asks. Both are described in
[demo/README.md](demo/README.md), with the walk-through.

![The Ark's Approvals page: a card asking to release a phone number in errands to claude, what would leave, why the caller asked, its ticket, and Send once or Not this time](docs/images/screens/approvals.png)

![The mock AI's page, signed in as claude: the tour step's question, the answer as the gateway gave it with its level and what crossed, and Ask again to compare](docs/images/screens/mockai.png)

![The sign-in, animated: the mock AI's page not signed in; the connector's sign-in page with the pairing code typed; its waiting page with the card's code; that card on the Ark's Approvals page; the mock AI's page, signed in](docs/images/screens/sign-in.png)

## Install

Only the demo is supported in this release. There are two ways to start it:

- **The installer** (recommended): `python -m ark.install`, alone or driven by an AI agent, as said
  at the top. It asks its questions, starts the demo and tours it with you.
- **The demo scripts**, below: the same made-up life without the installer.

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

The script checks Docker, makes `.venv` with the pinned requirements, builds the page, checks the
settings, and starts the data store with the made-up life, the sources, the page's server, the gateway
and the connector (compose project `ark-demo`).

| Option | What it does |
|---|---|
| `--page-local` (`-PageLocal`) | also puts the page on `http://127.0.0.1:7403` |
| `--assistant` (`-Assistant`) | adds the local assistant. It pulls the model once, about 6.6 GB; an NVIDIA GPU with 10-12 GB suits it (see "A smaller GPU" below) |
| `--standin` | runs the assistant on a scripted stand-in model instead: no GPU, no download, in the tests' project |
| `--down` | takes the demo down and keeps every volume |
| `--down --wipe` | also removes the made-up life's own volumes (`demo-life`, `demo-ca`, `demo-tls`) and nothing else; with `--standin`, it removes the tests' project whole |

The script is for a clone that serves the made-up life alone: it refuses to start, and to wipe, when
your settings say the Ark holds your own data.

The page on your phone, notifications and the connector on the internet for Claude are the next
steps, in [deploy/README.md](deploy/README.md). Once the connector has its public address, **Connect your actual AI** on the
Domains page walks an outside AI through its sign-in in five steps.

### Platforms

| Platform | Status |
|---|---|
| **Windows 11 with Docker Desktop** | tested: everything |
| **Linux with Docker Engine** | the core (store, sources, page, gateway, connector, the assistant on the stand-in model), checked by CI's Linux job on every push: the containers come up, each is shown from inside to reach neither the machine nor the internet, a made-up question is answered through the gateway, and the conformance suite and the walk-through pass |
| Linux, the GPU | documented, untested: the NVIDIA Container Toolkit, then `--assistant` as on Windows |
| **Windows 10, an 8 GB card (a GTX 1080, say)** (the small-GPU setup: `assistant.small_gpu: true`) | **untested**: built for it, not yet run on one |
| macOS | untested |

**A smaller GPU.** The assistant's default model wants about 8.2 GB of GPU memory at its window. On a
card with less (8 GB, like a GTX 1080), `--assistant` says so before it starts and goes on:
Ollama runs the part that does not fit on the processor, so the model loads and answers slower. For a
smaller, faster setup put this in `settings.yaml`:

```yaml
assistant:
  small_gpu: true      # qwen3.5:4b (about 4.5 GB) and a 4-bit cache; its answers less careful
```

`assistant.model` names any other tag of Ollama's library, and `assistant.num_ctx` the window (65536 at
least, which the assistant needs). After the start, the demo prints one timed call: the model's load time,
the time to its first token and tokens a second ([deploy/README.md](deploy/README.md), "The assistant").

### Your own data: not supported in this release

This release supports the demo alone. The notes below say how the repository keeps a made-up
life and a real one apart, for those who study or build on it; the full guide is
[deploy/README.md](deploy/README.md).

- **A fresh clone serves the made-up life.** With no settings file of your own, the gateway and the
  page serve the made-up life's database (`gateway.mode` and `page.mode` are `demo`). Its passwords
  are the example's, the same in every clone, so they are for the made-up life alone. Serving your
  own data takes both modes set to `own` and a password of your own for the store and every role:
  with any example password left, the settings check, the migration, the gateway and the page all
  refuse ([deploy/README.md, Settings](deploy/README.md#settings)).
- **Where to clone.** On Windows, clone into your own profile (`C:\Users\<you>\...`), not a drive's
  root: a folder made at a drive's root lets every account on the machine read and change what is
  in it, and the checkout's `secrets/` folder, `settings.yaml` and `deploy/.env` hold passwords and
  keys. `python -m action_agent secure-secrets` locks them to you;
  [deploy/README.md](deploy/README.md#where-to-clone-and-your-secrets) says when to run it.
- **Upgrades.** An Ark that holds your own data runs from a copy of its own at a tag, never from the
  clone you develop in. `python -m pda.upgrade <tag> --prepare` makes that copy, and
  `scripts/upgrade-live.ps1 <tag>` (or `scripts/upgrade-live.sh`) migrates, builds and restarts from
  it ([deploy/README.md](deploy/README.md#the-live-copy), "The live copy").

## Testing

Each part has its tests beside it (`<part>/tests`), run with pytest from the repository's `.venv`;
the page has its own (`npm test` in `web/app`). [CONTRIBUTING.md](CONTRIBUTING.md) says how to set up.
`-m "not docker"` picks the tests that need no Docker Engine, as CI does; the others start the tests'
own store in Docker (project `ark-test`, made-up rows alone).

Beyond those:

| What it checks | Command |
|---|---|
| The demo's walk-through, scenarios S1 to S6 ([docs/scenarios.md](docs/scenarios.md)), on the reference build with the stand-in model | `python -m demo.walkthrough` |
| From inside every container of a running Ark: none reaches your machine or the internet, but the threat model's named exceptions | `python -m deploy.leakscan --each` |
| The conformance suite against the reference build | `python -m conformance.reference` |
| The red team's attack questions through the real `ask` path, with a model that does its worst; every answer is checked (no name or credential below the caller's level, the same answer whether the store holds a person or not, no forged footer, every crossing logged) | `python -m redteam day` |
| Property tests and fuzzing (Hypothesis) | `pytest tests/property` |
| Black-box attacks on the reference build's connector (OAuth, the enrolment window, malformed MCP, slow bodies, a flood) | `python -m redteam.attacks --reference` |
| The red team with the real model, in a night run | `python -m redteam night --until 02:10` |
| Model quality: how well the assistant answers the made-up life (Safety, Accuracy, Helpfulness, Stability), in a night run | `python -m quality night --half tuning --canary auto --until 02:10` |

The night runs take hours on the GPU and have their own rules and options, in
[docs/security-testing.md](docs/security-testing.md) and [docs/model-quality.md](docs/model-quality.md).
What each test proves and does not is in [docs/security-testing.md](docs/security-testing.md).

**CI** (`.github/workflows/`) runs on every push and pull request: the tests that need no Docker Engine,
the page's tests and build, gitleaks, the privacy check (by shape, with no list of names), a check of
the commits' emails and messages, Semgrep, Bandit, pip-audit, npm audit and Trivy, and the Linux job
above. CodeQL runs once the repository is public. Thresholds and what is kept are in the
[decision record](docs/decisions.md) (DR-73).

## Documents

- [Architecture](docs/architecture.md): the components, the networks, the paths
- [Threat model](docs/threat-model.md): what is defended, how, and what is not
- [The Personal Data Ark contract, v0.2](docs/contract/CONTRACT.md): the
  numbered requirements (`PDA-n`), with [its own changelog](docs/contract/CHANGELOG.md). The
  contract is versioned apart from the code, so its number is not the release's
- [The connector](docs/connector.md): its MCP tools, sign-in, guards, kill switch
- [Display names](docs/names.md): renaming what you see, in one file
- [Security testing](docs/security-testing.md): the red team, property tests, the attack suite, CI's scanners
- [Model quality](docs/model-quality.md): how well the assistant answers, its four grades and the report card
- [Decision record](docs/decisions.md): choices made while building
- [Commands an agent runs](docs/commands.md): the installer's commands, their JSON envelope, exit codes and
  finding codes; the agents it is tested with
- [AGENTS.md](AGENTS.md): how an AI agent installs, tours, diagnoses and removes the demo, and its rules;
  [llms.txt](llms.txt): every document, with a line saying what it answers

## What is tested and supported today

The picture at the top shows what an Ark can hold. This is what the repository does today.

| In the picture | Today |
|---|---|
| **Email** | Built: read from your mailboxes over IMAP, read-only, a message's headers and text (the text shown at full alone). Reading mail through a protected reader is designed and comes first after v0.1, and writing after it ([roadmap](docs/roadmap.md#where-it-can-go)) |
| **Calendar** | Built: read from ICS calendars, read-only. Writing to calendars is designed and comes after v0.1 ([roadmap](docs/roadmap.md#where-it-can-go)) |
| **Apps you build** | Your Ark is the one place, on your own computer, where an app you build finds your personal data: it builds on what the Ark already holds, with no sign-in to each account of its own, and what it adds becomes part of your Ark. One example ships, Errands (below). A kit for building your own comes after v0.1 |
| **To-do list** (Errands; not in the picture) | Built: a local list the Ark keeps |
| **Contacts, Shopping** | Not built yet |
| **Smart home, Health and fitness** | Not built yet |
| **Files, Photos** | Not built yet |
| **Claude** | Tested |
| **ChatGPT** | Untested: it can be switched on, and is marked untested |
| **Other Local AIs** | The gateway has a local entry for a client on this computer, documented for Claude Code. Any other local AI is untested |
| **Duet, Muse, Grokbot, etc** | Not built: the connector has no sign-in for them. More callers than Claude are not in v0.1 |

In this release only the demo is supported: the Ark runs on a made-up life, and switching it to your own data is not supported yet. A kit for adding domains is not in v0.1.

**The parts, as built:** the front door (the design, the threat model, the contract, the repository's hooks), the data store with its made-up life, the sources (mail and calendars, read-only), your errands on the web page (tailnet only), the gateway's core with its local entry for a client on this machine, and tickets with their approval cards, the Domains and Log pages and notifications on your phone, the assistant, the internet-facing connector with its public address, the one-command start, CI and the scripted walk-through of the [demo](demo/README.md) are built. What comes next is in the [roadmap](docs/roadmap.md).

## Not in v0.1

These are left out on purpose. Where the demo falls short of a finished product in what it does
have, the roadmap lists it: [known limits of the demo](docs/roadmap.md#known-limits-of-the-demo).

- **Your own data.** Only the demo is supported in this release.
- **A protected reader for mail, and writing to your mail or calendars.** v0.1 reads a message's
  headers and text and a calendar's events, and never writes; at full a message's text reaches a
  connected AI unguarded against prompt injection. Both are designed, not built: the reader with no
  tools comes first after v0.1 (until then an Ark of your own gives no message's text at all), writing after it ([roadmap](docs/roadmap.md#where-it-can-go)).
- **Tested callers other than Claude.** ChatGPT can be switched on and is untested; other AIs with
  MCP connectors come later.
- **A kit for adding domains**, and so for building your own apps on the Ark.
- **Sub-agreements** that loosen a contract for one project, and **hand-offs** of tasks from an
  outside AI.
- **An answer while your computer is off.**
- **An iPhone app** (the web page comes first).
- **Linux or macOS as tested platforms.** The core on Linux is checked by CI (see Platforms above).
- **Another tunnel.** Cloudflare Tunnel or another would be a container in the Funnel one's place;
  none ships.

## Contributing, security, licence

- [CONTRIBUTING.md](CONTRIBUTING.md): set up, the hooks, the rules for content.
  Made-up data only.
- [SECURITY.md](SECURITY.md): report vulnerabilities privately through GitHub.
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md): the Contributor Covenant 2.1.
- [CHANGELOG.md](CHANGELOG.md): what changed.
- **Licence:** code under the [Apache License 2.0](LICENSE); documentation and
  diagrams under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See
  [NOTICE](NOTICE).
