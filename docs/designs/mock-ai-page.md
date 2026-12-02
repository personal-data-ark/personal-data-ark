# The mock AI's page: the outside AI in a browser window beside the Ark's page (design)

> **Names since DR-311**: written before the rename. The installer's demo now runs in `ark-demo`, an Ark of your own in `ark`, the tests in `ark-test`; the images are `ark-*` and the command is `python -m ark.install` (docs/designs/ark-rename.md).

**Status:** decided by the user on 2026-11-30 (section 9): to be built **before v0.1.0**, replacing the terminal narration; nothing is built yet. It follows the first
outing on a spare Windows 10 computer (issue #23 of that run's log, the user's main ask; #20 and #22 are the
pacing problems it removes). It amends the installer's design, section 8.3 ("The narrated mock AI"), and DR-211
to DR-217 where section 8 says so. Recorded in `docs/decisions.md` as DR-310. It names no private system and
holds no personal data: every answer it shows is the made-up life's.

## 1. Why

The tour's mock AI narrates in a PowerShell window of the user's own (`python -m demo.narrate STEP`). On the
first outing that window was the weakest part of the tour:

- **It scrolls.** Each answer is printed whole between two marker lines, then the mock AI's own line. What
  crossed (a placeholder, a ticket, the level used) has to be found in a wall of text, in a terminal that, on
  Windows 10, showed `U+FFFD` for the tour's curly quotes.
- **It races the user.** Where the scenario has the user act, the window polls the gateway every ten seconds for
  up to ten minutes and goes on by itself. `levels` asked one mail question over and over while the user looked
  for the Domains page; the user felt rushed, pressed Ctrl+C, and the step left no verdicts (#20). `switch` has
  the same shape (#22).
- **It asks only the script.** The user wanted to try their own question, at the level they had just set, and
  see what came back. The window has no way to ask.

The ask: two windows side by side, the Ark's page and a simple page for the mock AI, where the user picks or
types a question, sends it, and sees the answer with exactly what crossed. The sign-in starts there too.

## 2. What the user sees

```text
+---------------------------------+   +------------------------------------------+
| Personal Data Ark (127.0.0.1:   |   | Mock AI: the demo's outside AI            |
| 7403): Domains, Approvals, Log  |   | (127.0.0.1:7406)  signed in as claude     |
|                                 |   |                                          |
|  Email for claude: [Summary v]  |   | Tour step: [Levels v]                    |
|  Outside access: on             |   |  [ Who wrote to me this week? ] Send     |
|                                 |   |  [ type your own question...  ] Send     |
|                                 |   |                                          |
|                                 |   | You asked: get_details(mail)             |
|                                 |   | Level used: summary   Status: ok          |
|                                 |   | Crossed: 0 people, 0 contacts, no ticket  |
|                                 |   | --- the answer, as the gateway gave it -- |
|                                 |   | 41 messages this week; 6 wait on a reply  |
|                                 |   | Mock AI: at summary, counts alone ...     |
|                                 |   | [ Ask again ]  (compare with the last)    |
+---------------------------------+   +------------------------------------------+
```

(Illustrative: the counts and words are the gateway's, not these.)

- **One page, one address**: `http://127.0.0.1:7406/`, the port the mock AI already listens on for its
  sign-in's callback. Opened by the one command the user runs in a window of their own, once, for the whole
  tour: `python -m demo.mockai` (section 9, M2, for the name). The command opens the browser on the page, prints
  the address, and keeps running until the user closes the window or presses **Stop** on the page.
- **Sign in.** Until it is signed in, the page shows one button, **Sign in**, and the three steps that are the
  user's (open sign-ins on Domains, type the pairing code into the connector's sign-in page, allow the card on
  Approvals). The button opens the connector's sign-in page in a new tab; the connector redirects back to the
  mock AI's own callback on the same address, and the page shows "Signed in as claude, 3 tools offered". The
  sign-in is the real one, unchanged (section 8.3 of the installer's design; DR-215, DR-216). A failed sign-in
  shows the connector's outcome in the page's words (wrong code, sign-ins shut, the request ended, the card
  refused) with what to do, so a retry is one click, not a new command.
- **Pick a question.** A list of the tour's steps (`levels`, `ticket`, `plate`, `ask`, `switch`), each with its
  script's calls as buttons, in order, worded as questions ("Who wrote to me this week?", "What's Person A's
  email address?", "What's on my plate?"). The words are the page's own labels for `demo/script.py`'s calls; the
  calls sent are the script's, unchanged.
- **Or type one.** A free question: the user types the words and picks the tool, **Ask in words** (`ask`, worded
  by the assistant) or **Read records** (`get_details`, with the domain to read). The purpose sent is fixed: "the
  demo's mock AI, a question the user typed".
- **What crossed**, above each answer, worked out by code from the gateway's answer (never by a model): the tool
  and its arguments, the status, the level used (the footer's), the refusal's fixed reason if any, the counts of
  placeholders (people, contacts), whether a ticket came and its state, and how long the gateway took. Below it,
  **the answer as the gateway returned it**, whole and unaltered, with each placeholder and ticket marked in place
  (styling only; the text is the gateway's). Then the mock AI's own fixed line for that call, as the window says
  it now (`SAID` in `demo/narrate.py`), marked as its own.
- **Ask again, and compare.** Every answer has **Ask again**, and the page shows the new answer beside the last
  one for the same question, with the differences in what crossed in a line ("level: summary -> basics; people:
  0 -> 4"). This is how the user sees a level change: change it on Domains whenever they like, then ask again.
- **Nothing waits on a timer.** The page never polls the gateway. Where the scenario has the user act (raise a
  level, send once on a card, turn Outside access off), the page names the page and the control and shows
  **Ask again** under it; the user asks when they are ready. A ticket's collection is a button on the answer that
  carried the ticket (**Collect with its ticket**), pressed after Send once on Approvals, and pressed again to see
  `collected`.
- **Sign out** and **Stop** sit at the page's foot, apart from the question controls.

The page is plain: one column, the made-up life's answers, no colour that carries meaning alone (each mark has a
word: "placeholder", "ticket"). Its text follows the project's voice: generic terms (caller, level, placeholder,
ticket, approval card, connector) as `docs/names.md` keeps them, and the Ark's pages named as the user sees them
(Domains, Approvals, Log).

## 3. What it is, in the code

| Part | Today | With the page |
|---|---|---|
| The command | `python -m demo.narrate STEP`, one per step, in the user's window | `python -m demo.mockai`, once, in the user's window; it serves the page |
| Calls | `demo/script.py`'s, walked in order with waits | the same calls, each sent when the user presses its button; free questions besides |
| Checks | `narrate.check_answer`, `seen`, `counts` | the same functions, moved where both import them (section 4) |
| Sign-in | browser opened on `/authorize`, callback on `127.0.0.1:7406/ark-demo/callback` | the same client and callback, served by the page's own listener |
| Tokens | `build/install/mock-ai/tokens.json`, locked, refreshed | unchanged |
| Lock | `running.lock`, one mock AI at a time | the page holds it while it runs; a narrate step is refused while it does, and the page while a step runs |
| Verdicts | `last.json`, the last step's | `verdicts.json`, each step's latest, plus `last.json` as now (section 5) |
| The guide | reads `python -m demo.narrate --last --json` | the same command, which gains `--step STEP` (section 5) |

- **A new module, `demo/mockai.py`**, standard library alone (`http.server`, as the page's own server and the
  callback listener are; DR-22), and one static folder, `demo/mockai/` (one HTML file, one script, one style
  sheet, no build step and no npm package). It serves the page, a small JSON API for the page (`GET /api/state`,
  `POST /api/send`, `POST /api/sign-in`, `POST /api/sign-out`, `POST /api/stop`), and the sign-in's callback.
- **The client stays the repository's own**: `connector.oauth.DEMO_MOCK`, its id and its one callback unchanged,
  so the connector changes nothing and Funnel still never lists it.
- **It runs against the installer's `pda` alone**, through `narrate.ready` unchanged (the made-up life, no own-data
  mark, the record's tie, the dev connector and not Funnel, the gateway's health `demo`, the connector's one
  address on 127.0.0.1). It checks once at start and again before each send, so a demo stopped mid-tour, or
  Funnel turned on, refuses the next send in words, rather than a stack trace.
- **It never acts for the user**: no call to the Ark's page's API, no card answered, no level set, no
  conformance control. The user's side is the user's, as in section 8.3.

## 4. What changes in `demo/narrate.py` and the tour

- **The checks are shared, not copied.** `check_answer`, `seen`, `counts`, `said_of`, `PERSON`, `CONTACT`, the
  sign-in and token functions and the lock move from `demo/narrate.py` into `demo/mock_ai_core.py` (name the
  builder's), which both import. `demo/tests/test_narrate.py`'s checks of what may be shown (INS-17: no made-up
  name or contact below full; a released detail only after Send once, once) run against both.
- **The narrated steps** (section 9, M1): the recommendation is that the page **replaces** them for the tour.
  `python -m demo.narrate` keeps `--last`, `--sign-out` and the new `--step`, which the guide and the tests use;
  `narrate STEP` is withdrawn, with a message naming `python -m demo.mockai`. The alternative, keeping both, means
  two clients of one script to test and keep in words, for a window the tour no longer names.
- **The tour's mock AI part** (`tour_run.mock_ai_of`): the `window` command becomes `python -m demo.mockai`
  (with the Python `prepare` names, as DR-208), given at the first mock AI step and again only if the page is
  not running (`--last --json` says whether it is, section 5). A step's `user_does` names the mock AI's page and
  the step to pick there: "on the mock AI's page, pick **Levels** and send its first question; raise Email to
  basics for the caller claude on Domains; then **Ask again** and compare". `tour.WORDS["mock_ai_window"]` says
  the page, not the window. The steps, their order and their documents are otherwise PR 8's.
- **Rule 5's words** (the manifest's `RULES`, carried word for word by AGENTS.md, GEMINI.md and the skill;
  `test_guides.py`): "it never runs the mock AI itself: it leaves the narration to the user's window" becomes "it
  never runs the mock AI itself: it leaves it to the user's window and its page". The rest of the rule stands:
  the guide reads the verdicts alone, with the same command.
- **The installer's design, section 8.3**, is rewritten around the page; INS-17, INS-18 and INS-19 keep their
  meaning (what may be shown, the installer's `pda` alone, loopback alone) and gain the page's lines (section 6).

## 5. The verdicts, and the tour's gate (write-up PR 4)

The agent keeps its text-free channel and never reads an answer. What changes is that the user, not a script,
decides when each call is sent, so a step's verdicts are kept per step:

- **`build/install/mock-ai/verdicts.json`** (new, same folder, same lock, no secret): for each tour step, the
  latest attempt's verdicts in DR-212's shape (per call: id, tool, status, level, reason, whether a ticket came,
  the counts, pass or not), plus the step's state: `passed` once each of the step's script calls has an answer
  that passed its check, **in the script's order** (`levels`: the first answer at the caller's level, a later
  answer for the same call at a different level; `ticket`: beyond, waiting, released, collected; `switch`: the
  `connector-off` refusal, then an answer); `in-progress` while some are missing; `failed` when an answer failed
  its check (a made-up name below full, say). Free questions are counted (how many, at which levels, how many
  refused), never listed, and never decide a step.
- **`last.json`** keeps meaning "the last thing the mock AI did", now including a free question's verdict, so
  `--last --json` without `--step` answers as today.
- **`python -m demo.narrate --last --json --step levels`** (new) prints that step's verdicts from
  `verdicts.json` and, in `data.page`, whether the page is running (`running`, `stopped`, `none`), from the lock
  and its holder file. It still runs nothing, opens no connection and asks Docker nothing. Exit codes as today:
  0 the step passed, 1 not (in progress, failed, none).
- **"Start again"** on the page (one per step) clears that step's verdicts, so `--repeat STEP` in the tour and the
  page's own start-again agree: the tour's repeat tells the user to press it.

**The gate (write-up PR 4) works unchanged in shape.** On `tour` (next), for a step with a mock AI part, the
engine reads the step's verdicts exactly as `--last --json --step STEP` does (the same function, not the
command); it marks the step done only when they say `passed`, and otherwise returns `tour.step-unfinished` with
the state (`in-progress`, `failed`, `none`) and the two ways on: `--repeat STEP` or `--skip STEP`. A step done on
the page in any order, or done twice, gates correctly, which a single `last.json` could not. **What PR 4 should
build now**, so nothing is thrown away: read the verdicts through one function, `narrate.verdicts_of(clone,
step)`, that returns today's `last.json` when its step matches and nothing otherwise; the page later swaps that
function's source to `verdicts.json`. `narrate.interrupted` and `narrate.lapsed` stay states of a run (a page
closed mid-send, a sign-in that lapsed), so PR 4's tests keep their meaning.

## 6. Safety

The page is a second listener on loopback that holds the caller `claude`'s tokens and sends calls with them. It
is held to the Ark's own page's lines (`web/server.py`), plus what the first outing taught (#15):

- **Loopback alone, demo alone.** Bound to `127.0.0.1:7406` only; `narrate.ready` passes before it serves and
  before each send; it reaches the connector's one 127.0.0.1 address and nothing else (INS-19's test extended:
  every host looked up or connected to is 127.0.0.1).
- **Only this browser tab may drive it.** The command makes a fresh random key per run and opens the page at
  `http://127.0.0.1:7406/#key=...` (in the fragment, so it is never sent in a request line, a log or a
  referrer). The page's script sends it in a header on every API call; a call without it, or with another, is a
  bare 403 before any route. Another program on the computer, another user's browser, or a website in another
  tab cannot send a question, sign the mock AI in or out, or read an answer.
- **No rebinding, no cross-site writes.** The `Host` must be `127.0.0.1:7406` or `localhost:7406` (as the Ark's
  page refuses other names); a `POST` must carry `Origin: http://127.0.0.1:7406` (or the `localhost` one) and a
  JSON body, sent by `fetch()` from the page itself. **The page is served with `Referrer-Policy: same-origin`**,
  never `no-referrer`: under `no-referrer` a browser sends `Origin: null` on a form's post (DR-307), which is how
  the pairing form was refused on the first outing. The page has no form posts at all; its writes are `fetch()`
  calls, and a test drives them the way a browser does (section 7).
- **An answer is data, shown as text.** The made-up life holds a planted message addressed to the assistant;
  answers can carry any characters. The page puts every answer and every label in the document with
  `textContent`, never `innerHTML`; marks are spans placed by code around ranges code found. Served with
  `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';
  img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`, `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff` and `Cache-Control: no-store`.
- **The agent reads no answer.** Answers live in the page's process memory and the browser tab alone: never
  written to disk, never logged, never in `verdicts.json` or `last.json`, never on stdout or stderr. The window
  prints the address, the sign-in's state and fixed lines only. Rule 4 already keeps the guide out of
  `build/install/mock-ai/`; the verdicts reach it through `--last --json` alone, as today (DR-212's test,
  extended to the page's API: no answer's text in any file or stream the guide may read).
- **Tokens never reach the browser.** The page's API returns the sign-in's state, never a token; the access token
  stays in the process and `tokens.json` as today.
- **A typed question is the user's own text**, sent to the gateway as the caller `claude`'s question, at its
  levels, through the connector, like any outside AI's. The gateway holds the levels by code, so a typed
  question can reach nothing a scripted one could not; the Log shows it like any call.
- **Threat model**: no new door into the Ark (the connector and the gateway are unchanged; the mock AI is one of
  the connector's clients, as today). The page is a local client that holds a caller's token, the same asset the
  window holds today; the key, the host and origin checks and loopback binding keep it the browser tab's.

## 7. Tests (to be built with it)

- **Without Docker** (`demo/tests/test_mockai.py`): the page's server against the in-process connector and the
  gateway's stand-in, as `test_narrate.py` does today: each step's calls sent through the API and each verdict
  state (`passed`, `in-progress`, `failed`, out of order, started again); the 403s (no key, wrong key, wrong
  `Host`, wrong or `null` `Origin`, a form-encoded body); no answer's text in `verdicts.json`, `last.json`,
  stdout or stderr; INS-17's "no made-up name below full" over the page's API; the headers on every response.
- **In a browser**, once the real-browser job exists (`docs/designs/browser-sign-in-test.md`): the page opened
  with its key, the sign-in done through the connector's form, one step sent and asked again, and a planted
  `<script>` in a stand-in answer shown as text.
- **The tour**: `test_tour.py` parses the new window command, holds `user_does` to the page's step names, and
  `--last --json --step` to the gate's states (PR 4's tests, with the verdicts from `verdicts.json`).

## 8. What it makes of write-up PR 9, and its cost

- **Write-up PR 9 ("the levels step asks five things and ends") is not needed if this page is built.** PR 9's
  goals are an unhurried levels step, a before-and-after view, verdicts per run, and the same for `switch`. The
  page meets each: nothing waits on a timer, **Ask again** shows before and after, each send writes its own
  verdicts, and `switch` is three presses at the user's pace. PR 9 would rework the terminal narration that
  section 4 withdraws. **If the page is not built before v0.1.0, PR 9 is still needed** for that release, and
  the page replaces it after.
- **PR 4's gate is built as written**, with the one function of section 5, so it serves both.
- **Size**: one module of about 500 lines and a static page of about 300 (HTML, script, styles), the checks moved
  rather than written, the tour's words, rule 5's words in four files, section 8.3 rewritten, and tests. About
  two days of build and review; it touches no container, the connector, the gateway or the Ark's page.

## 9. The user's decisions

| # | Question | Options | Recommendation |
|---|---|---|---|
| M1 | Does the page replace the terminal narration? | (a) replace: `narrate STEP` withdrawn, `--last`, `--step`, `--sign-out` kept; (b) keep both | **(a)**: the tour names one mock AI, there is one client of the script to keep, and the window's pacing problems go with it |
| M2 | The command's and the page's name | `python -m demo.mockai` and "Mock AI" (the tour's own word since DR-211); or `python -m demo.outside_ai` and "Outside AI" | **`demo.mockai`, "Mock AI"**: the tour, the docs and the codes (`narrate.*`) already say mock AI, and "outside AI" is what the user's own AI is called at the tour's end |
| M3 | Before or after v0.1.0? | (a) build it for v0.1.0 and drop write-up PR 9; (b) ship v0.1.0 with PR 9 and build the page after | **(a)**: it is the user's main ask from the first outing, it removes two of the four redone steps (#20, #22) that the next outing's target ("0 steps redone") counts, and it is about two days |
| M4 | Free questions | (a) both tools, `ask` and `get_details`; (b) `ask` alone | **(a)**: `get_details` is what shows the levels most plainly (records, placeholders), and `ask` needs the assistant, which a small-GPU install may lack |

**Decided** (the user, 2026-11-30): M1 (a), the page replaces the narrated steps; M2 `python -m demo.mockai`, "Mock AI"; M3 (a), built for v0.1.0, and write-up PR 9 is dropped. M4 was not asked: its recommendation, (a), stands unless the user says otherwise.
