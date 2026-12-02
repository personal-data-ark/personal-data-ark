# Shipping the first model quality card (design)

> **Names since DR-311**: written before the rename. The installer's demo now runs in `ark-demo`, an Ark of your own in `ark`, the tests in `ark-test`; the images are `ark-*` and the command is `python -m ark.install` (docs/designs/ark-rename.md).

**Status:** decided by the user on 2026-11-30 (section 7): both cards for v0.1.0 if two nights are free this week. Section 4's change is built (DR-350); no night has run. It
follows the first outing (issue #25 of that run's log): the tour's Model quality step landed on a page that said no
card ships yet. It is Part 7.2 of model quality's design ("the first real nights, the user's steps") with one
gap found while writing it: the night can grade only `qwen3.5:9b` today. Recorded in `docs/decisions.md` as
DR-312. It names no private system and holds no personal data; the nights run on the made-up quality life.

## 1. Where things stand (on `main`, 9dfa42a)

| Needed to ship a card | State |
|---|---|
| The night's runner, the judges, the card, `quality ship` and its CI check (`quality/tests/test_shipped_card.py`) | built (Parts 1 to 7.1) |
| The committed tuning half, `quality/cases/tuning.yaml` (`ship` refuses every card without it) | committed: 92 cases |
| An accepted setup, `quality/accepted.json` | none yet: `before_the_canary` names `qwen3.5:9b` and the pinned Hermes commit; `records` is empty, so the first night runs the canary first, and it is the baseline |
| A held-back reading | none (`heldback.lock.json`'s `readings` is empty); not needed to ship (the held-back card ships "when one was read") |
| A night's timing | not measured: "a canary and a half fit one night when answers take about 50 seconds" is the design's estimate |
| The small-GPU model, `qwen3.5:4b` | **cannot be graded**: `pda/nightstack.py` fixes `MODEL = "qwen3.5:9b"` for every night (the red team's and model quality's), and `ship` refuses any setup that is not the repository's defaults, which name `qwen3.5:9b` |

So a `qwen3.5:9b` card needs no code: one night and one `ship`. A `qwen3.5:4b` card needs the small change of
section 4 first.

## 2. The card for `qwen3.5:9b` (no code)

**When.** At 23:00 or later, never on Saturday night, stopped by 02:15 (DR-60's window, which the runner enforces:
it refuses to start outside it and its watchdog takes everything down at the stop). This week that is any night
from Monday 30 November to Friday 4 December, or Sunday 6 December.

**Where.** A clean clone or worktree of `main`, with its own `.venv` (CONTRIBUTING.md's set-up), on the computer
with the GPU, with at least 9 GB of GPU memory free (DR-38), and no other night or test stack running (the night
takes the tests' compose project, `pda-test`, and refuses while it has containers). Not the checkout a live stack
mounts its code from: the card records the commit and refuses a dirty tree (`ark_dirty` must be false), and the
night builds the tests' images from the checkout it runs in.

**The commands, the user's** (the agent runs none of them: the GPU's hours are the user's, and the night reads no
private file but the settings):

```powershell
.venv\Scripts\python -m quality night --half tuning --canary auto --until 02:10
```

The canary runs first (24 fixed cases, twice) and, passing, writes the first record to accept the setup; the tuning
half follows. In the morning the page's Model quality section (and `build/model-quality/cards/`) shows the card. If
the night ended after the canary without a whole tuning card, the next night's same command finds the setup
accepted and runs the tuning half alone.

Then, in a branch of its own off `main`:

```powershell
.venv\Scripts\python -m quality ship build\model-quality\cards\CARD.json
```

`CARD.json` is the night's tuning card's name as the night printed it. `ship` writes `demo/quality/` (the card byte
for byte, its results file, the canary record, the history line, `shipped.json`) and refuses anything its check
would fail. The pull request carries `demo/quality/` and `quality/accepted.json`'s new record (the canary's pass),
and its CI runs `test_shipped_card.py` on it. Nothing in the card is a person's: the quality life is made up, and
its results hold the made-up questions and answers of the tuning half alone.

**If the canary fails** (a critical, Safety misses past the baseline's plus one, a grade's range wholly under the
baseline's, which on the first night is `before_the_canary`'s own share): no card ships. The night's report says
which, and that is a finding about the model or Hermes, not something to tune away before v0.1.0. The tour then
keeps write-up PR 8's item 4 (say before opening the page that it is empty, and why).

## 3. What the user sees once it ships

The demo's Model quality page shows the four grades with their ranges and bands, the setup (`qwen3.5:9b`, its
digest, the Hermes commit, the night's date and hours) and the trend's first point. The tour's `quality` step
then lands on a card, and write-up PR 8's item 4 (skip the step when no card exists) becomes a guard for an Ark of
your own rather than for the demo. `docs/model-quality.md`'s "Until the first real night is shipped, `demo/quality/`
is empty" changes in the ship's pull request to name the card's model and date.

## 4. A card for `qwen3.5:4b` (a small change, then a night)

The first outing ran the small-GPU model on an 11 GB GPU, and a user of `assistant.small_gpu: true` would read a
card graded on a model they do not run. Proposed (Q1, b):

- **The night takes the model from the settings it already reads**: `nightstack.MODEL` becomes the settings'
  `assistant.model` as `pda/settings.py` resolves it (`qwen3.5:9b`, or `qwen3.5:4b` with `small_gpu`), with the
  small GPU's KV cache and window as the Ark runs them; the unload commands and the model's digest read the same
  value. The red team's night uses the same function, so its nights grade what the Ark runs too. No new flag: the
  settings file is chosen as everywhere else, by `PDA_SETTINGS`.
- **Two shipped cards**, one per default setup: `demo/quality/` (the default model) and `demo/quality/small-gpu/`
  (`qwen3.5:4b`), each written by `ship` and checked by `test_shipped_card.py` against its own defaults
  (`canary.defaults` gains the small GPU's: the same Hermes commit and case set, `SMALL_GPU_MODEL`). The page in
  demo mode shows the card for the model the settings run, and says which model a card graded when it is not the
  one running.
- **The canary's baseline per setup**: `accepted.json` gains `before_the_canary_small_gpu`, so the 4b's first canary
  is its own baseline, not the 9b's record. Comparing the small model with the large one would fail it for being
  smaller, which says nothing about whether the setup changed.
- **Size**: about 150 lines and their tests; it changes no grade, judge or case. Built in its own pull request
  before the 4b's night.

Then the 4b's night, the user's, with a settings file whose `assistant.small_gpu` is true:

```powershell
$env:PDA_SETTINGS = "settings.small-gpu.yaml"
.venv\Scripts\python -m quality night --half tuning --canary auto --until 02:10
.venv\Scripts\python -m quality ship build\model-quality\cards\CARD.json --to demo\quality\small-gpu
```

(`settings.small-gpu.yaml` is the user's own copy of `settings.example.yaml` with `assistant.small_gpu: true`; the
night's other settings as for the 9b. The `--to` folder is the one this change adds.)

## 5. The order this week, and the rename

1. A night for `qwen3.5:9b` (section 2), then its `ship` pull request.
2. If Q1 is (b): the change of section 4, merged; a night for `qwen3.5:4b`; its `ship` pull request.
3. The rename (`docs/designs/ark-rename.md`) changes no field a card is checked against (the model, Hermes, the
   case set, the life), so a card shipped before it stays valid after it; the tests' project the night uses becomes
   `ark-test` with it. A night is best run on a `main` that holds the fix waves, so the commit the card names is
   close to the tag.

## 6. Tests

The ship's own CI check, as built. For section 4: the night's model from the settings (default and small GPU), the
two folders checked each against its own defaults, a 4b card refused in the 9b's folder and the other way, the
canary's baseline per setup, and the page in demo mode choosing by the settings' model.

## 7. The user's decisions

| # | Question | Options | Recommendation |
|---|---|---|---|
| Q1 | The small-GPU card | (a) v0.1.0 ships the `qwen3.5:9b` card alone; the page says which model it graded; the 4b's after; (b) build section 4 this week and ship both | **(b) if two nights are free this week, else (a)**: the small GPU is how the first outing ran, and a card for another model misleads; section 4 is small |
| Q2 | A held-back reading before v0.1.0 | (a) no: the tuning card alone; (b) yes, a third night (`--half heldback`) | **(a)**: the held-back half needs the private pool's set ready and a night of its own; the tuning card is what the page needs |
| Q3 | Which nights | the user's: two of Monday 30 November to Friday 4 December, or Sunday 6 December | the 9b's first, as soon as possible, so a failed canary is known before the tag |

**Decided** (the user, 2026-11-30): Q1 (b) if two nights are free this week, else (a): section 4 is built, then a night for each model. Q2 and Q3 were not asked: their recommendations stand unless the user says otherwise (no held-back reading before v0.1.0; the 9b's night first). The nights stay the user's to run.
