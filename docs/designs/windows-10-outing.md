# The second outing: a fresh Windows 10 computer, end to end (test plan)

> **Names since DR-311**: written before the rename. The installer's demo now runs in `ark-demo`, an Ark of your own in `ark`, the tests in `ark-test`; the images are `ark-*` and the command is `python -m ark.install` (docs/designs/ark-rename.md).

**Status:** a test plan, decided by the user on 2026-11-30 (section 8), for the user's run; nothing to build. It
follows the first outing (issue #5 of that run's log: README lists Windows 10 as untested, and the preflight said
only "the demo runs on Windows 11"). It is the check that the fixes from the first outing hold, on the same spare
Windows 10 computer made fresh again: no Docker, no `.venv`, no `claude` command. Recorded in `docs/decisions.md`
as DR-314. It names no private system and holds no personal data; the run's notes and any issue it files hold none
either.

## 1. What it proves, and the pass line

The first outing took 68 minutes to a running demo and 74 for the tour, used about 207k agent tokens, redid four
steps and hit two blockers. The fixes are meant to bring those to the targets below. The run **passes** when all
five hold; otherwise it records which did not, and why, as issues.

| Measure | First outing | Pass | How it is measured |
|---|---|---|---|
| Blockers | 2 | **0** | a step that cannot go on without a code change or an instruction not in the repository |
| Time to a running demo | 68 min | **35 min or less** | from the user's first message to the agent, to `start` reporting the demo up (its envelope's `ok`), wall clock; Docker Desktop's download and install included, since the preflight now names it while the orientation is read |
| Tour time | 74 min | **30 min or less** | from the first `tour` to `tour.finished`, wall clock, with the connect step left out (it is optional and the user's) |
| Agent tokens for the whole run | about 207k | **100k or less** | the agent session's usage as the client reports it at the end (in the Claude desktop app, the session's usage; in Claude Code in a terminal, `/cost`), from the first message to `tour --end` |
| Steps redone | 4 | **0** | a tour step given `--repeat`, a mock AI step run again because it failed, or an installer command run again after a failure the user did not cause |

## 2. Before the run

**The code.** `main` with the first outing's fix pull requests merged (the write-up's PR 1 to PR 8 and PR 10) and
whichever "Later" items the user chose for v0.1.0: the mock AI's page (`docs/designs/mock-ai-page.md`, or PR 9 in
its place), the rename (`docs/designs/ark-rename.md`), the shipped quality card
(`docs/designs/first-quality-card.md`). The run is best made on the commit that will be tagged v0.1.0, or the last
one before it; its hash goes in the results (section 6). Where the rename is in, this plan's `pda` reads `ark-demo`
and `python -m pda.install` reads `python -m ark.install`.

**The client.** The same as the first outing: Claude Code in the Claude desktop app (its Code tab), which puts no
`claude` command on the PATH, so the local connection's desktop route (write-up PR 5) is exercised. The user may
run a second, terminal-only pass later (`python -m pda.install`, no agent), which is not timed.

**Make the computer fresh** (the user's steps; the agent runs none of them):

1. **The first outing's demo goes first**, with that clone's engine, so nothing is left in Docker's volumes:
   `python -m pda.install --agent remove --everything --dry-run`, read, then `--yes`. With the rename merged, run
   this instead from the first outing's clone after a `git pull`: `plan` should say `install.renamed`, and its fix
   removes the old `pda` (this is the rename's by-hand check, section 6 of that design; note whether it worked).
2. **Uninstall Docker Desktop** (Settings, Apps), choosing to remove its data, then check in a new terminal that
   `wsl -l -v` lists no `docker-desktop` distribution and that `docker` is not found. WSL itself stays (the
   preflight should say what is needed if it does not).
3. **Delete the first outing's clone** and any `.venv` in it.
4. **Check the client**: `where.exe claude` finds nothing. The Claude desktop app stays installed; remove any `ark`
   entry from its local MCP servers (Settings, Desktop app, Local MCP servers) and restart it.
5. **Keep** Python 3.12 (its own install, with no PyYAML in it: `python -c "import yaml"` fails), git and Node.js,
   which README lists as what you need. Write down their versions.
6. **Restart the computer**, so no terminal holds an old PATH.

The GPU's model runs at any hour in the demo; the 23:00 to 02:15 rule is for nights of the red team and model
quality, not for a demo.

## 3. The run, step by step

The user keeps a stopwatch (or the timestamps of the chat), a count of redone steps, and a short note per step:
the time, what the agent said, anything unclear. The agent follows AGENTS.md alone; the user answers as a first-time
user would, choosing the small-GPU setup (`assistant.small_gpu: true`, the 11 GB card), the mock AI, and the
assistant.

| # | Step | Expected (the fix that makes it so) | Record |
|---|---|---|---|
| 1 | Clone the repository; open the clone in the Claude desktop app's Code tab; say: *install the Personal Data Ark's demo by following AGENTS.md*. **Clock 1 starts.** | the agent runs `python -m pda.install --agent plan` with the system's Python | time |
| 2 | The orientation | it shows **with the machine checks**: Docker missing, refused, its fix one copy-paste line (`winget install -e --id Docker.DockerDesktop`) "then open a new terminal"; Windows 10 named as untested, in README's words (PR 3); no `ModuleNotFoundError: yaml` (PR 2) | the refusal's words |
| 3 | The user installs Docker Desktop **while reading the orientation**, starts it, accepts its terms (the user's), and says ready | if a terminal still cannot see `docker`, the preflight says Docker is installed but this terminal cannot see it, open a new one (PR 3); the agent's own shell may need the app restarted | minutes spent on Docker |
| 4 | The plan: will touch, will not touch, the rules; the user's yes | as today | |
| 5 | `prepare`, then the questions | one question per answer, never two in one choice (PR 10); `small_gpu` asked alone | any question asked twice |
| 6 | `apply --dry-run`, `apply` | the dry run says "unchanged" where the bytes are the same (PR 7) | |
| 7 | `start --dry-run`, `start` | progress lines while it builds and pulls (PR 7); UTF-8 text, no `U+FFFD` (PR 7) | the start's minutes |
| 8 | The demo is up. **Clock 1 stops.** | `start` ok; the page on `http://127.0.0.1:7403` | **time to a running demo** |
| 9 | `tour`. **Clock 2 starts.** The steps in order (PR 8's order) | each step names the page and its documents | |
| 10 | The sign-in (the mock AI's page, or its window) | the pairing code accepted (PR 1); the waiting page says to go to Approvals (PR 6); in the page, the sign-in started from the mock AI's page (if built) | any 403, any retry |
| 11 | Levels, the ticket, the plate, the request, the switch | no step races the user (the page, or PR 9); the switch's control labelled by its action and the sign-out apart, with its own confirmation (PR 6) | each step's minutes; any redo |
| 12 | `next` after each mock AI step | the step is marked done only when its verdicts pass; otherwise `tour.step-unfinished` (PR 4) | any step passed without verdicts (a fail) |
| 13 | Chat, Model quality | Chat renders bold and lists (PR 6); Model quality shows the shipped card for the model running, or says before opening it why it is empty (PR 8, the card's design) | |
| 14 | The tour's end. **Clock 2 stops.** | `tour.finished` on one `next` (PR 4) | **tour time** |
| 15 | Connect locally (optional, not timed): `explain connect.local`, the user's yes | no `claude` on the PATH, so the engine says so and gives the Claude desktop app's entry, built for this clone, to add at the top level of its config (PR 5) | whether the app's tools answered |
| 16 | The user says they are done | the agent runs `tour --end` and passes on its words | **agent tokens** |

## 4. What counts as a fail, beyond the five measures

- The agent improvises a command, a setting or a fix not given by the engine or the repository's documents (rule 3).
- The agent reads a private file, or an answer's text (rules 4 and 5): the user checks the agent's tool calls at the
  end for any read of `settings.yaml`, `deploy/.env`, `deploy/services.local.yaml`, `secrets/`,
  `build/install/mock-ai/` or the mock AI's answers.
- A secret is asked for in the chat (rule 2).
- `docker volume ls` after the end shows a volume the install record does not name.

## 5. After the run

1. **README's Platforms table** (section 7), in the same pull request as the results.
2. **Issues**, one per finding, with no personal data (no paths with a user's name, no machine name, no account):
   what happened, the step, the engine's code and message, the commit.
3. The run's notes go into the release notes' "tested on" line, if the run passes before the tag.
4. The demo may stay up for later use, or be stopped with `stop`; the next outing starts from section 2 again.

## 6. The results (filled in by the user)

| | |
|---|---|
| Date, commit | |
| Windows, Docker Desktop, Engine, Compose, Python, git, Node.js | |
| GPU, model | |
| Time to a running demo (minutes, of which Docker) | |
| Tour time (minutes) | |
| Agent tokens | |
| Steps redone (which) | |
| Blockers (which) | |
| Rule breaches (which) | |
| Issues filed | |

## 7. What README's Platforms table says afterwards

Today's row: **Windows 10, an 8 GB card (a GTX 1080, say)** (the small-GPU setup): **untested**: built for it, not
yet run on one. The first outing ran on Windows 10 with an 11 GB card and the small-GPU setup, so the row splits:

**If the run passes**, the two rows become:

| Platform | Status |
|---|---|
| **Windows 10 with Docker Desktop, the small-GPU setup on an 11 GB card (a GTX 1080 Ti)** | tested once through the installer: the demo, its tour and a local connection (DATE, COMMIT); the action agent's VM untested |
| Windows 10, an 8 GB card (a GTX 1080, say) | untested: built for it, not yet run on one (DR-143 to DR-146) |

**If it does not**: "tried once through the installer (DATE): the demo ran, with the problems in ISSUES; not yet
tested", and the preflight's Windows 10 wording (write-up PR 3) says the same, word for word from the table.

The preflight's line follows the table (PR 3 reads it from one place), so the change is one edit and its test.
README's other mentions ("Windows 11 with Docker Desktop is the tested platform", in the parts table and "You need")
become "Windows 11, and Windows 10 for the demo," only if the run passes.

## 8. The user's decisions

| # | Question | Options | Recommendation |
|---|---|---|---|
| W1 | How fresh | (a) section 2 as written: Docker Desktop uninstalled with its data, the clone deleted, Python, git and Node.js kept; (b) a new Windows 10 install | **(a)**: it removes what the fixes are about (Docker missing, no `.venv`, no PyYAML, no `claude`), in under an hour, and README lists Python, git and Node.js as yours to have |
| W2 | When | (a) after every chosen fix and Later item is merged, on the commit to be tagged; (b) earlier, on the fixes alone | **(a)**: the run is the release's check, and the times depend on the mock AI's page and the rename |
| W3 | The rename's old-install path | (a) checked in section 2's step 1, on the first outing's demo, before it is removed; (b) not checked | **(a)**, when the rename is in: it is the one real old install there is |

**Decided** (the user, 2026-11-30): W1 (a), section 2 as written. W2 and W3 were not asked: their recommendations (the run on the commit to be tagged; the rename's old-install path checked in section 2's step 1) stand unless the user says otherwise.
