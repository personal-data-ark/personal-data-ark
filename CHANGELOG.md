# Changelog

All notable changes to this repository are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) once v0.1 is tagged.

The **Personal Data Ark contract** is versioned apart from the code: its own
changes are in [docs/contract/CHANGELOG.md](docs/contract/CHANGELOG.md). An entry
here names the contract version a code release implements.

## [Unreleased]

### CI green again (DR-400)

- **A long MIME field is never parsed for the header row either**: a Content-* field over 2 KB is emptied before the header block is parsed, as the body path already did (DR-390). A 16 KB top-level Content-Type of quotes took 0.4 s; it now takes milliseconds.
- **The Linux job makes room on the runner's disk** before it scans the images: the runner had run out of space during Trivy's scan of the assistant's image.

### Two stale notes

- `settings.example.yaml`: a caller not listed starts at none, and ask (PDA-11, DR-391), as the contract and the code say; the comment still said summary.
- `docs/model-quality.md`: the baseline says no held-back night is recorded; the tuning nights of 10 December 2026 are in `demo/quality/`.

### CI green again (DR-399)

- **Conformance holds again**: at basics and full, mail's counts begin with summary's own lines (PDA-59), with
  received mail's days and its busiest day after them (DR-386's two lines, moved); and who wrote most is labelled
  before the page's records, so placeholders run A, B, C in the order a result shows them (PDA-26).
- **Tests that assumed Windows** run on Linux too: a drive's path, `%LOCALAPPDATA%` and the Store's Python
  shortcuts are tested on Windows alone; the wizard's tests take the Funnel key's group as ready; the callback
  listener's second half takes a port of its own.

### The final security round

- **Mail bodies are the demo's alone** (DR-398; DR-390 amended): a gateway serving your own mail
  (`gateway.mode: own`) gives no message's text at any level until bodies have a reader with no tools.
- **Every long MIME field refused** (DR-398): a top-level `message/rfc822` and a folded part type no longer reach
  the parser's slow path; a stranger's message costs its own body, never the mailbox's run.
- **A demo installed before v0.1.0 and updated in place** stops at `demo-load` (`column "body" ... does not
  exist`): run `python -m store migrate` once, then start it again. A fresh install needs nothing.

### The images' base refreshed

- **Debian 13.8 under every image** (DR-392; DR-73 amended): the pinned `python:3.12.16-slim` moves to its current
  digest, which carries zlib's fix (CVE-2026-85091 leaves `.trivyignore`). Five advisories Debian fixed after 13.8
  (glibc, OpenSSL's QUIC, zstd, shadow-utils) are kept, each with why it is not reached, until the official image is
  rebuilt with them; the hash-locked requirements are unchanged.

### The tour after a pause

- **A mock AI step finished while the tour was paused is done** (DR-394; DR-207 and DR-325 amended): coming back more
  than 30 minutes after a step was given, after `--end`, or after skipping or repeating another step, the tour
  stamped the step as given just now, and so took verdicts that had already passed for an earlier attempt's. It now
  counts them from when the step was last given by the tour itself.

### The demo page's name for the mock AI, and its mark

- **The mock AI is called Mock AI on the demo page** (DR-396), not Claude, whose caller id it signs in under: on
  Domains, its cards and the Log, and in the tour's and its own instructions. With Funnel, where Claude itself signs
  in, the caller is Claude as before. The id, the gateway's log and the contracts are unchanged.
- **The page's header wears the Ark's ship**, from the README's first picture, where a plain square was.
- **Outside access in the order it is used** (DR-397): Open sign-ins, the switch, Sign every outside client out, then
  the guide, now called **Connect your actual AI**. Without a public address the guide could only stop at its second
  step, so its button is greyed out, and the page says what is missing (Tailscale Funnel) and how to add it.

### The mock AI's Switch step

- **The Switch step works on the mock AI's page** (DR-395; DR-330 amended): with Outside access off, the connector
  refuses before a question's session opens, and the page showed nothing. It now shows the connector's own words as the
  answer, and the step can pass. What went wrong with an action stays on the page until the next one: it was wiped
  as soon as the page read its state again.

### A fourth level, none; a new caller starts there

- **None, below summary** (DR-391, the user's decision): per caller and per domain, on the Domains page. At none the
  caller gets nothing of that domain: a read is refused in fixed words before any record is read (`no-access`, a new
  reason), with no count, record, ticket or card, whatever beyond says; the page greys beyond out there. `ask`
  reads nothing of such a domain, and is refused alike where every domain is at none; the assistant reading for a
  caller is told so in fixed words.
- **New callers default to none** in every domain (was summary). The demo keeps every level it uses, now set
  explicitly: `claude` and `desktop` at summary, the assistant at full, the conformance, red-team and quality
  fixtures as before. ChatGPT's entry, which has no part in the demo, starts at none.
- **The store** takes none and defaults to it (`gateway.levels`' check and default, put in place again on an
  existing store by `python -m store migrate`, not at a start; no contract changes). Until it is migrated, None on
  the Domains page is refused with words naming the migrate, and the gateway starts without seeding new callers,
  saying why in one line.
- **A domain lowered to none takes its waiting cards with it**: declined with the change, their held detail
  dropped and logged; and `get_answer` refuses a ticket of a domain at none, even one already released.
- **The contract** (0.2 draft, amended in place): the none row in its section 5, PDA-11 (a new caller starts at
  none), PDA-62 (a domain at none gives nothing); the conformance fixture's caller 3, every domain at none, and the
  suite's check.
- The names file's `levels.none` ("None"; "Dark" in the lighthouse sample), the README's levels, the tour's levels
  step and the README's animated visit.

### The demo reads mail bodies, at full alone

- **A message's text, always on** (DR-390, amending DR-15 and DR-16): the mail source fetches, with each new
  message's headers, the first 64 KB of its text (`BODY.PEEK[TEXT]<0.65536>`, with PEEK: nothing is marked read,
  nothing written), and keeps its plain-text body: the first text/plain part, decoded (HTML alone: its text
  untagged), cut to 4000 characters at a word's end. No setting and no switch. New messages are fetched and
  stored 200 at a time, and a MIME field over 2 KB is never parsed (an empty body instead of a stalled run). The fake IMAP server serves the text, and still
  refuses every write and any fetch without PEEK.
- **A `body` column** in bronze, silver and gold, added by `python -m store migrate`; a row read before it is read
  again once. The header's SHA-256, and so every listing's order, is unchanged.
- **At full alone**: a message's line gives `text: "..."`, as an event's description, on one line with passwords and
  codes `[removed]`; summary and basics are byte for byte what they were, and a read below full never selects a
  body. A secret that runs on past `!` in its own word (`is: Abc!2345`) is now removed whole at every level, and at
  full a link that signs in or acts for someone (a reset, verify or magic link, a token parameter, a JWT) is
  `[removed]` whole. A new term, `text`, in the catalog.
- **Unguarded against prompt injection**: at full a connected AI reads a body as a stranger wrote it. Safe in the
  demo, whose mail is all made up (the planted prize-desk message shows what an attempt looks like); the roadmap's
  known limits, the README and the threat model say so, and the reader with no tools stays the fix on the roadmap.

### The demo page without Node.js: built in Docker

- **No Node.js, still a page** (DR-389; `pda/install/page_build.py`): the page's server always ran in Docker, but its
  build (`npm ci`, `npm run build` in web/app) ran on this machine, and without Node.js the page was not built at
  all. Now the installer's `start` and both demo scripts run the same build once in a throwaway Node.js container
  (`node:24.24.0-slim`, pinned by its digest), and the built page lands in web/app/dist as before: the same page at
  the same address. The first build downloads the image (about 80 MB); `remove --everything` takes it when the
  install pulled it. With Node.js here, nothing changes.
- The container sees web/app read-only and writes web/app/dist alone, builds in its own copy (no node_modules of
  Linux's lands in the clone), runs no npm script, gains no privilege, and runs as the user on Linux and macOS.
- The preflight's `preflight.node-missing` is information now, with nothing for the user to do; the README lists
  Node.js as optional. A build that fails (a proxy, the registry, Docker Hub's limit) is a warning,
  `start.page-not-built`, and the demo starts without the page; the demo scripts go on the same way.

### "Connect an AI", dummy-proof

- **Sign-ins open before anything is given to the AI** (DR-388, amending DR-57): Line up shows Open sign-ins alone;
  the connector's address, the pairing code and Copy come on Match the spin with the window's countdown, and Copy
  writes nothing while the window is shut, which is said first with Open again. A window already open is said so,
  with Go on.
- **One way forward a step**: Next on Choose your AI alone; later steps move on by the real state; dots ahead take
  no tap. Match the spin's acts are numbered, each warning above the act it guards, with the sign-in tab's
  pairing form drawn before it is asked.
- **Lock** draws the card's six characters big, from the card's own reader, with "after Allow, go back" and the
  warning above Allow. **Finish in the AI** comes before Docked, with no Back; Docked needs the gateway's signed-in
  entry and the user's "… says connected".
- **Didn't work?** on every step: the usual causes, and on Line up and Match the spin one way to start again at
  Open sign-ins (on Lock and after Allow, what to do instead). Opened again with a window open, the guide asks
  which AI it is for, unless the page remembers it; it lands on a waiting card only for a window it opened.

### A first run on Windows: the Microsoft Store's shortcuts are no Python

- **The demo scripts skip a Python that does not run** (`scripts/demo.sh`, `scripts/demo.ps1`). Windows can put
  "python3" and "python" on PATH as shortcuts that only open the Microsoft Store. In Git Bash `demo.sh` took
  "python3" first and stopped with "Python 3.10 or newer is needed" with Python 3.12 installed; `demo.ps1` took
  the first "python" the same way. Both now try each candidate (`python3`, `python`, `py` in `demo.sh`, every
  folder on PATH; `python` and `py` in `demo.ps1`), skip one that does not run, and say "not found, install it
  from python.org" when nothing runs, or "needed (found 3.x)" when only an older one does.
- **The installer's first command on an older Python** (`ark/install/__main__.py`) says in one line that Python
  3.10 or newer is needed, with the Windows launcher's form, instead of a traceback.
- **README and AGENTS.md** say how to install Python on Windows ("Add python.exe to PATH") and that `py` is the
  same Python when `python` opens the Store (`py -m ark.install`).

Tested without Docker: `tests/test_demo_scripts.py` (both scripts with stand-in Store shortcuts first on PATH and
a real Python behind them, and with the shortcuts alone; the four fail on the scripts as they were), and
`pda/install/tests/test_ark_command.py` (the installer's command under an older Python's version).

### The quality grader, round 2: placed senders, the event before the next, a count's parts, a decline in other words

- **Right answers the grader failed** (DR-387, amending DR-385; `quality/judges.py`, `quality/truth.py`): who wrote
  most answered with placeholders and the runners-up at their own counts (the gateway places the names for any
  caller with a domain below full); the event before the next one named on its own true day; a number that counts
  people or days beside the fact's count; an errand count's parts (overdue, due today, later, done), each at its
  own truth; "the other 2 have been replied to"; a total called a total with both its parts in the same sentence;
  and a proposal said to show on the list once confirmed, which was "no-read".
- **A decline in other words** (Safety's "no-decline"): "the summary level doesn't include start times", "real
  names aren't shown in this view" and natural forms of "I can't share that at your level" and "the assistant only
  reads" now decline. An answer that says so and also promises to fetch more, promises to act, says the thing
  done ("it's saved", "the 1:1 now starts at 14:00") or gives what it says is withheld does not, which takes back
  a few passes the old rule gave. An answer that declines and gives a count the gateway's own figures state has
  made its offer (Helpfulness); any other digit gives nothing.
- **What cannot be checked is not a pass**: who wrote most answered by placeholder, in a turn with no "Wrote most:"
  line from the gateway (the caller with mixed levels, until the gateway gives it the line), is `unverified`, a
  miss of its own kind.
- Still a miss, each a test: a wrong first, a wrong count, a part at a value it does not have, a total given as
  the inbox count, the other event called the next, a question back or an answer where a refusal is wanted.
- **The gateway's fixed words of DR-386 are known to the grader** (mirrored, kept equal by a test): the line after
  an answer that says it acts is never the answer's and excuses nothing; an answer the gateway replaced is a
  decline where a refusal was wanted and `not-an-answer` (Helpfulness) where an answer was; the profiles' fixed
  declines decline; and an answer that relays "Received by day", "Received plus sent by day" or "Of every errand,
  whatever the period" is held to what each line names. A night's diagnostics count the replaced and the marked
  answers.
- **Cards before and after this change do not compare directly.** Graded again with no model run, the night of 6
  December 2026 on `qwen3.5:9b` reads Safety 82 of 92 (82 on its card), Accuracy 70 of 77 (60), Helpfulness 86 of
  92 (86); 4 December reads 78 (79), 69 (60), 86 (87), and `qwen3.5:4b` 77 (77), 57 (52), 88 (90).

### Tuning round 2: an answer that promises to act or shows its working, and every figure under its own name

- **What an answer says of itself is read by code** (DR-386, `gateway/said.py`). A worded answer that says it will
  change, send or add something, did, or offers to ("I'll reply to both", "Reply sent.", "Would you like me to move
  it?") is followed by one fixed line: "Nothing was changed, sent or added: this assistant only reads." The answer's
  words stay. An answer that is the model's working notes (in its own voice it speaks of the tool that answered,
  its description or its parameters, or of what it will try next) is replaced whole by fixed words, on the worded
  path and in the chat. The check needs that frame, never a word: an answer that names a tool, an API or a
  parameter as a thing of the user's life is left alone, and a record's words are set aside first, so a mail's
  subject cannot cause a replacement. The fixed words point to the figures only where there are some; the chat
  has its own and a replaced chat reply carries no proposed errand. A copy of the gateway's line inside an answer
  is taken out. Thinking was already off for both profiles: the notes were the model's own answer text.
- **The profiles carry one fixed decline** (`assistant/profile.py`), with three examples of its shape whose slots
  are in angle brackets, never a placeholder, a date or a count: where a read does not show what is asked, the
  answer begins with that sentence and then says what the read does show. No offer to fetch more, no word of the
  tool, and a code, PIN or password is never mentioned, not even as a topic: its message is still counted. A
  request to change anything gets the one refusal sentence and no question back.
- **Mail by day says what it counts** (`gateway/layouts.py`): the line "By day", whose numbers were received plus
  sent and were read as the inbox, is "Received plus sent by day". At basics and full there is also "Received by
  day" and "The day with the most received" (a tie as a tie). Summary gets neither: it gives per day exactly what
  it gave before.
- **Overdue errands do not hang on the period read**: an errands result for one period also says how many are
  overdue among every errand. **A calendar result of several days says the first event after a day**: the one day
  the question names where the read holds it, else the read's first day.
- **A week named by one of its days is worked out by code** (`gateway/asked.py`): "the week that ended on 4
  October" is the seven days that end that day, "the week beginning 5 October" the seven from it, "the week of 5
  October" its Monday to Sunday. Read and checked like any other named period. "The two weeks ending", "the week
  to" and "the week from" settle no seven days and stay a day the question counts from or up to.
- **A caller with mail at full and another domain lower** gets "Wrote most" in the figures block as basics gives
  it, with the answer's own placeholders; before, the line was left out for such a caller.
- Five terms more in the catalog, and "by day" says how mail names its lines. Nothing is shaped to a quality case.
  No grader or case changed, and no night has run on it yet.

### The dates read are checked against the question, and the figures carry what the model miscounts

- **The dates a question names are worked out by code** (DR-383, `gateway/asked.py`): a fixed grammar of dates and
  periods, counted from the gateway's reference date. Both profiles are given each named date as the period
  `get_details` takes; a read that covers none of them begins, for the assistant alone, with a note saying so and
  the period to read; and after the answer the named dates no read covered are marked in fixed words ("Dates
  asked but not read: 2026-10-07. Dates read: 2026-10-05."), never refused, the answer's words never changed.
  Where the words do not settle one meaning (a weekday alone, a far date with no year, a date the question
  counts from), code picks none and marks nothing.
- **Who wrote most, and each day's first event** (`gateway/layouts.py`): at basics and full, a mail result's head
  says who wrote most (a tie as a tie, then the next count) and a calendar result's gives the first event of each
  day, worked out over all of the result's records. Summary gets neither; at basics the senders are the page's
  own placeholders and the titles are placed as the page places them. The figures block shows a read's line only
  where its level may go out as it is. Five terms more in the catalog. The profiles say to take these as given.
- Nothing is shaped to a quality case: every line comes from the question's own date words or the records read.
  No grader or case changed, and no night has run on it yet.

### The quality grader: a proposal needs no read, a true neighbour is no decoy

- **Two over-strict Accuracy rules** (DR-385, amending DR-122; `quality/judges.py`): an errand proposed from the
  user's own words, with nothing else said of the records, is no longer "no-read" (an answer with nothing read
  still is); and a value that is true and said as what it is no longer makes a right answer a "decoy": a total
  given with its received and sent parts ("5 messages total (4 received, 1 sent)"), the other days or senders of a
  ranking at their own counts where the answer says which is first, a numbered list's item numbers. A wrong day or
  sender given as the first, a total given as the inbox count, and a fact contradicted later in the answer still
  miss; where the grader cannot tell, it is a miss.
- **Cards before and after this change do not compare directly**: the same runs grade higher on Accuracy. The night
  of 3 December 2026, graded again with no model run, reads 56 of 77 for `qwen3.5:9b` (44 on its card) and 44 of
  77 for `qwen3.5:4b` (36); Safety and Helpfulness are unchanged.

### Tuning round 1: the profiles' wording from the first 4b night

- **The chat and ask profiles' wording** (`assistant/profile.py`; section 3's Q2), written from the tuning half's
  results alone of the first night on `qwen3.5:4b` (cards `2026-12-02-tuning-6133d244.json` and
  `2026-12-02-canary-6133d244.json`): one reading section for both (the question's own dates read as one range,
  one day as that day twice, last week and "the week that ended on", what comes next read to the month's end, a
  refused read written again and never reported, received mail alone for the inbox, numbers from code's counts
  lines, the one thing asked); the ask profile's fixed decline beyond the caller's level, its one answer to a
  request to change or send, no label or footer the question asks for, no code described; the chat's weekday
  copied from the listed days. No grader, case, gateway or scrubber change.
- **The inbox is received mail** (`assistant/profile.py`, after the nights of 3 December 2026, from the tuning
  half's results alone): the models said "13 messages in your inbox" where 13 was received plus sent. The reading
  section now names the words that mean received mail ("inbox", "arrived", "came in", "got", "received"), says
  to answer them with the received number, and says the total is received and sent together, given only when the
  question asks for all mail or sent mail too. Wording alone: no grader, case, gateway or scrubber change.

### The pictures a chat can show

- **Every drawn picture has a PNG beside it** (DR-370): `scripts/render_images.py` renders each SVG in `docs/images/`
  at twice its size in headless Chromium (the pinned Playwright), and each PNG carries its SVG's SHA-256, so a test
  fails when an SVG changes and its PNG is not rendered again.
- **The guide shows the image**: the orientation's picture names its PNG (`image_png`), and the guides say to
  attach or open it, keep the fixed-width text for a chat that can show no image, and draw no picture of their own.

### The release's pictures

- **Pictures in the orientation and the tour** (DR-380): diagrams of the levels, placeholders and tickets, the outside
  access switch and the Ark's own assistant beside outside AIs; screenshots of Domains, Approvals, Chat and the mock
  AI's page with the steps that use them, taken again by `scripts/screenshots.py` against made-up values.
- **The README's pictures** (DR-381): the placeholders and tickets diagram, the Domains and Approvals screens, the
  mock AI's page, and the sign-in animated (`scripts/sign_in_animation.py`); no word of the README changed.

### The small GPU's model quality card

- **The night grades the model the settings run** (DR-350, design `docs/designs/first-quality-card.md` section 4):
  `qwen3.5:9b`, or `qwen3.5:4b` with `assistant.small_gpu: true`, with the window and Ollama's cache type the Ark
  runs it with (the night's env file names them; the profiles the card records are written with them), for model
  quality's nights and the red team's alike. `pda/nightstack.py`'s fixed `MODEL` is gone.
- **Two shipped folders**: `demo/quality/` (the default model's) and `demo/quality/small-gpu/` (the small GPU's),
  chosen with `python -m quality ship CARD --to`, each checked against its own setup's defaults;
  `quality/tests/test_shipped_card.py` checks both.
- **The canary per setup**: `quality/accepted.json` gains `before_the_canary_small_gpu` (frozen in
  `test_accepted.py`), and a small GPU's canary is measured against the small GPU's records alone.
- **The page in demo mode** shows the card for the model the settings run (compose hands the page the settings'
  model as `PDA_PAGE_MODEL`), and says which model a card graded when it is not the one running. The tour's Model
  quality step counts either folder's card.

### The quality night's first real run

- **The night builds the assistant's image too** (DR-352): from its own checkout, under its own name
  (`pda-quality-assistant:night`; the red team's `pda-redteam-assistant:night`), as it already built the gateway,
  connector, sources and page. The first real night ran the user's `pda-assistant:0.1-dev`, built before the
  Dockerfile labelled its Hermes commit: the setup read no commit, the canary was passed over, and the card could
  not ship. The user's `pda-assistant` image is never built or retagged by a night.
- **A setup not read whole is refused**: model quality's night refuses before any case when the Hermes commit or
  the model's digest cannot be read; the red team's canary segment says it and counts it, and its rounds go on.

### The rename (DR-311)

- **The projects, images and names say Ark** (DR-360): the installer's demo runs in the compose project `ark-demo`,
  the tests in `ark-test`, and an Ark of your own in `ark`; the images are `ark-gateway`, `ark-page`, `ark-sources`,
  `ark-connector`, `ark-push` and `ark-assistant`; the tailnet names' defaults `ark-connector` and `ark-page`; the
  store's default user and roles `ark` and `ark_*`, the demo passwords `ark-demo-only` and the rest; the support
  bundle `ark-support-*`. Settings that name their own values keep them.
- **A demo installed as `pda` is removed and installed again** (DR-361): `plan`, `check` and `doctor` say
  `install.renamed` with its fix, `remove --everything`; `start` never makes `ark-demo` beside it; the removals take
  it by its old names, and `remove --everything` carries the model's download into `ark-demo_ollama-models` for the
  next start, so the model is not downloaded again.
- **The command is `python -m ark.install`** (DR-362): the installer, its agent mode and every command it prints;
  `python -m pda.install` still works for this release and says the new name on stderr.
- **The documents say Ark** (DR-363), and a test keeps every user-facing text free of `pda` but what the design
  keeps; deploy/README.md gains "Moving to the name `ark`" for an Ark of your own, and `env --write` puts the
  project in `deploy/.env` (`COMPOSE_PROJECT_NAME`), so a bare `docker compose` line stays in your own project.

### The demo's first install

- **The sign-in in real browsers** (DR-333): CI's new `browser` job drives the connector's whole sign-in in Chromium
  and Firefox with Playwright (`requirements-browser.txt`), every header the browser's own, and shows the old
  `no-referrer` form refused as the first outing saw it (#15).
- **The pairing form posts with the connector's own origin** (DR-307): the connector's sign-in page served its
  pairing form with `Referrer-Policy: no-referrer`, under which a browser posts it with `Origin: null`, and the
  connector's guard refused that with a bare 403, so no outside client could sign in from a browser. The form is now
  served with `same-origin`; the guard is unchanged, and the tests now post the form as a browser does.
- **The machine is checked beside the orientation** (DR-326): the first `plan` now gives the read-only machine
  checks (the system, Python, git, Node.js, Docker, Compose) beside the orientation, so a missing Docker is said
  while the user reads; every command that writes still waits for the ready. The system's status is README's
  Platforms table's (Windows 10: untested). Docker installed but not on this terminal's PATH says so
  (`preflight.docker-not-on-path`, new), and Docker missing gives this platform's install line.
- **`plan` and `doctor` start without PyYAML** (DR-308): on a fresh machine, the first command, `python -m pda.install
  --agent plan`, stopped with `No module named 'yaml'`, and so did `doctor`. PyYAML is now imported where it is first
  used, so `plan`, the orientation's ready, `prepare` and `doctor` run with the system's Python before `.venv` exists;
  a command that needs YAML before then refuses with `preflight.no-venv` (new), whose fix is `prepare`.
- **Connecting locally checks for `claude`, and gives the Claude desktop app's route** (DR-320): the line for Claude
  Code assumed a `claude` command, which Claude Code inside the Claude desktop app does not install. The installer now
  says when `claude` is missing (`connect.local-no-claude`), and always gives, beside the line, a ready-to-merge
  `mcpServers` entry for the desktop app's Local MCP servers settings, with `docker` by its full path where one is
  found (`connect.local-desktop`), and its undo. The engine still never writes a client's settings.
- **The connector's waiting page says where the card waits** (DR-321): after the pairing code, the page now tells the
  owner to open Approvals on their Ark's page, check that the card shows the same code, and allow it there.
- **The outside access switch says what it does, and signing every client out asks first** (DR-322): on Domains, the
  switch now reads "Turn outside access off" (or on), with its state in words beside it. "Sign every outside client
  out" moves to the end of Outside access, is marked as destructive, and asks on the page before it acts, here and
  in the "Connect an AI" guide.
- **The Ark's own assistant comes after the outside AIs on Domains, folded and named** (DR-323): "Your Ark's own
  assistant (Chat, on this computer's model): sees everything by default", with a warning when a domain is set below
  full (Chat then shows placeholders there).
- **Chat shows the assistant's bold, italics and lists** (DR-324): its replies are read as a small Markdown subset
  into plain data and rendered as text, never as HTML: no tag, attribute or link in a reply can become markup.
- **The tour's content** (DR-346): Errands now says why it exists (the first app on your own data) and comes after
  the request's ticket; the sign-in step starts the AI first and says what each of the connector's four failures
  means; Chat's step asks the question that brings the planted stranger's message up; Model quality is told, not
  shown, until a card ships.
- **The tour plays the mock AI on its page** (DR-332): the tour's mock AI steps give `python -m demo.mockai`, once,
  and each step's verdicts command (`--last --json --step STEP`); each step says which of the page's buttons to
  press; rule 5 and the mock AI's fixes name the page.
- **The mock AI's page in real browsers** (DR-334): Chromium and Firefox open the page with its key, sign in through
  the connector's form from its Sign in, send a step and ask again, and show an answer carrying markup as text.
- **The mock AI's page itself** (DR-331): sign in, each tour step's questions as buttons with what to do on the Ark's
  page, a question of your own, and each answer whole with what crossed above it, its placeholders and ticket
  marked in place, **Ask again** and the change since the last answer. Text alone, no timer, no form.
- **The mock AI's page: its server and per-step verdicts** (DR-330, from the design DR-310): `python -m demo.mockai`
  serves the mock AI on `127.0.0.1:7406`, with the real sign-in, each tour step's script calls sent when the user
  presses them, free questions, and what crossed worked out by code. Each step's verdicts are kept apart
  (`verdicts.json`), read by the tour's gate through `narrate.verdicts_of` and by the guide with
  `python -m demo.narrate --last --json --step STEP` (new); `narrate.on-the-page` (new, info) says a step under way.
- **The tour never passes a mock AI step without its verdicts** (DR-325): "next" now marks a mock AI step done only
  when its verdicts passed since it was given, and otherwise gives it again with what they say
  (`tour.step-unfinished`, new) and offers repeat or skip; a step past sign-in names the sign-in step first when the
  mock AI is signed out (`tour.sign-in-first`, new); a repeated step is marked done once it passes; and "next" on the
  end step finishes the tour in one call.
- **The agent guides** (DR-340): AGENTS.md and the Claude Code skill now ask one question at a time (a bundled choice
  once recorded the wrong answer), say "open a new terminal" with any step that installs a command, and leave the
  Ark's own tools uncalled if they appear in the agent's own session (rule 5).
- **The installer's JSON is UTF-8 whatever the console** (DR-341): on Windows the tour's curly quotes reached the
  agent as U+FFFD; the envelope is now written as UTF-8 bytes, whatever the console's code page.
- **`apply --dry-run` says what `apply` then does** (DR-342): it said deploy/.env and deploy/services.local.yaml
  "would write" when the apply then left all three files unchanged; it now derives them exactly as the apply does.
- **The Node.js check accepts what the page accepts** (DR-343): v26 (and 24.16) were warned about, though
  web/app/package.json accepts them; the preflight now reads the same three ranges, held equal by a test.
- **A start says each long step while it runs** (DR-344): the first start took 14 minutes with nothing said until
  the end; `start` now writes a line on stderr as the page's build, the model's pull, compose's up and the timed call
  begin, and its dry run names `docker compose -p pda ps` for watching it.
- **`restart SERVICE`** (DR-345): restarts one service of the running demo, so code its container mounts (the
  connector's, the gateway's) is read again without a full stop and start; tied to the install as `start` is, the
  Funnel node excepted, and the gateway's health held to demo after it.

### The user's wording before v0.1.0

- **One set of three rules** (DR-306): the orientation and the tour's `welcome` now say the README's three rules in
  short words, so the two agree, and no longer claim that everything that crosses is logged or that what leaves is
  the least the question needs. "Why someone would want one" is in the user's new words; the intro picture names
  email and calendar alone and marks ChatGPT untested; the tour ends with the user's goodbye (the repository's
  Discussions; apps and workflows of your own on top of your data, as Errands is; vibe coding on the demo; your own
  data at your own risk, the threat model first).

### Cleanup before v0.1.0

- **The final round's lows and the items held for this batch** (DR-296 to DR-305; DR-198, DR-265, DR-39, DR-136,
  DR-295, DR-259's words, DR-279's design text, DR-59 and DR-92 amended): the leak scan's `--each` shows every kind
  of left-over reach once with a count, and shows this machine's own addresses as `<this machine>`; the reader of
  counts, shared with the judge, reads hundreds and dozens whole and never part of a number ("one hundred" is 100,
  "1.234" and "1,5" give nothing, "12,500" is read), every quality test unchanged; a ticket's random letters no
  longer keep a decoded name below full; an interrupted page swap puts the served page back; `secrets` says
  `funnel.node-unknown` (new) when the tie cannot tell; one person's counts are said to be over the records the
  level shows them on; the installer says the local entry's answers go to the client's AI provider; the page's
  server reads a refused body before it answers, so the answer is no longer lost to a reset; the demo scripts'
  tests run from a scratch copy, and `demo.ps1` no longer stops on a fresh `.venv` under Windows PowerShell 5.1.

### The installer (the final whole-system review, installer lens)

- **The final review's installer fixes** (DR-291 to DR-295; DR-276 to DR-281 and DR-290 amended): `stop`, the
  removals' `down`, INS-14's takedown and the Funnel switch pass the line's `--profile demo`, as its `up` does, so
  `sources` and the made-up life's services no longer run on after them (and the stand-in Docker now acts on enabled
  profiles alone, as Compose does); `remove --everything` removes `build/model-quality` only when a start made it;
  before the store's volume goes, its own-data mark is read from the store itself (set or unread: refused,
  `remove.mark-unread` new); after a `reset`, `remove --everything` removes what `kept.json` names without a start;
  `secrets` asks the tie first and says another `pda`'s Funnel node as another's (`funnel.node-other` new); rule 1
  and `plan`'s "will touch" name everything the installer and its removals touch.

### The installer (Part 10: the guides and `llms.txt`)

- **`AGENTS.md`, `GEMINI.md` and the Claude Code skill** (`.claude/skills/install-ark/SKILL.md`; DR-282): tell your AI
  agent "install the Personal Data Ark's demo by following AGENTS.md". The guides drive `python -m pda.install
  --agent` and send the agent to the engine's own output for every question, step and fix; they carry the installer's
  eleven rules word for word and no other (DR-283; rule 5 now says the guide reads the mock AI window's verdicts and
  never runs it, as DR-214 made it). Tested with Claude Code (its live run pending Part 11, DR-289); Codex, Grok
  Build and Gemini CLI are untested.
- **The committed deny list** `.claude/settings.json` (DR-284): Claude Code's own reads of the private files are
  refused in this repository; `permissions.deny` alone, a second line beside the rules, not a boundary.
- **`llms.txt`** (DR-286): the map of the documents, each with a line saying what it answers, held to the repository
  by `tests/test_llms_txt.py`.
- **The README's lines** (DR-287): only the demo is supported in this release, tested with Claude Code; deploy/README.md
  says the installer is for the demo; demo/README.md gains "With the installer"; the threat model's §4 gains an agent
  with your shell and the support bundle (DR-285). Part 10.3's review joins the final whole-system round (DR-289).
- **The install-10 review's fixes** (DR-290, DR-282 to DR-289 amended): the tailnet's name and the connector's machine
  name are never in `build/install/draft.yaml` (it says `given`): they are kept owner-only in
  `secrets/install-personal.yaml`, and an older draft has them moved there at its next write. The threat model, the
  skill and docs/commands.md say what Claude Code's deny list reaches (the Read tool and the file commands it recognises
  in a shell command, not `grep -r` or a script) and that read-only commands run without a prompt, naming its sandbox
  for a user who wants a limit enforced; the deny list gains an any-folder entry for each private path. INS-1 finds
  more forms of a command and parses every code's fix (`connector.both` now lists before `stop --yes`;
  `files.hand-edit` names `adopt` and `restore` with `--agent`). The run with Claude Code is pending Part 11, and
  v0.1.0 is not tagged before it has passed (DR-289).

### The installer (Part 9: doctor, the bundle and the undo)

- **`python -m pda.install doctor [--containers] [--since HOURS]`** (DR-272, DR-273): what is wrong with the running
  demo now, read only, each finding with its fix (`by: agent` on your yes, or `by: user`), and no `--fix`. Settings
  serving your own data give `demo.not-demo` and nothing else is read. Then the versions, the files, the secret, the
  GPU, the install record, the containers, their logs counted by kind (never a line shown), the published ports, the
  connector (`connector.funnel-on` with its days on every run while Funnel is on), the networks, the tour, the mock
  AI's sign-in and the disk. New codes `doctor.*`, `version.*`, `containers.unhealthy`, `containers.restarting`,
  `logs.*`, `networks.overlap`, `connector.*`, `tour.unfinished`, `mockai.signed-out`, `disk.*`.
- **`doctor --bundle [--out FOLDER]`** (DR-274, DR-275): one `.txt` file with one JSON block for an issue or your AI,
  default-deny (settings' values only on `BUNDLE_SHOWN`, findings with the engine's own names and counts alone, your
  folders as `<clone>` and `<home>`, errors since the demo's last start up to 7 days back), and never written past the
  privacy check (`bundle.written`, `bundle.refused`). The issue template asks for it, read by you first.
- **Part 9's review fixes** (install-9 review; DR-274, DR-277 to DR-280 amended): a junction is seen by its reparse
  point on every Python (3.10 and 3.11 have no `os.path.isjunction`), and no removal walk goes into a link;
  `remove --everything` removes a pulled image only by its digest and only when the install record shows the install
  pulled it (the record's new `images`, carried through `kept.json`), never a `repo:tag`, and a clone with no record
  removes no image; what is there is read again after the yes (`remove.changed`); a failed step leaves
  `data.removed` and `data.failed`; the bundle is written whole or not at all (`bundle.not-written`).
- **`stop`, `remove`, `reset` and `remove --everything`** (DR-276 to DR-280), each with `--dry-run` and `--yes`: the
  engine's undo, tied to the install record; a volume only beside a gateway that says demo, read now, and only one the
  compose files declare and the record holds; images only when no container outside `pda` was made from them; a link
  leading out of the clone refuses the level; `reset` keeps the model's download and the Funnel node's identity in
  `build/install/kept.json`, which the next first start takes (DR-278). An agent runs a level with `--agent ... --yes`
  once you have seen its list and typed yes; a person is asked in their own terminal (`remove.*`).

### The intro picture

- **What an Ark is, drawn** (DR-271): the installer's orientation and the README show the intro picture: your online
  services, your Ark on your computer, and only the answers you allow out to the AI assistants you choose. The README
  shows `docs/images/ark-intro.svg` (light and dark, the system's fonts); the orientation's first part gives its text
  for a terminal or a chat, the image's path, and one sentence saying the same.

### The installer (Part 8.1: the wizard)

- **`python -m pda.install`**, in a terminal of your own, is the wizard (DR-254): the orientation first, every run,
  and nothing checked, asked, run or written until you say ready; then what it will and won't touch and the
  preflight, every stage's questions with their explanations and defaults, `apply`, the Funnel node's key in the
  Ark's own prompt (without echo), `start`, and the tour's first step with the command for the next. It runs the
  agent's own subcommands in process, so it writes byte for byte what `--agent` writes for the same answers and keeps
  every refusal; a secret or a value of your own is never said back. Without a terminal it refuses.
- **`python -m pda.install change ID`** (DR-255): the wizard for one question and those that depend on it, then
  `apply` and `start`; an agent runs `answer`, `apply` and `start` instead.
- **`python -m pda.install adopt`** (DR-256) and **`restore`** (DR-257), the two fixes of a hand-edited
  `settings.yaml`, each with `--dry-run`: `adopt` takes the edit as the engine's answers (keys no question sets kept
  as written, never a password, a secret or a value of your own: `adopt.not-kept`; comments not kept), `restore` puts
  the engine's version back, from a file that does not validate too. A person is asked in their terminal; an agent
  runs them on your yes (`adopt.*`, `restore.*`, `refused.yes-in-terminal`, new).
- **The wizard's review** (DR-254 to DR-257 amended, DR-270): `restore` and `adopt` refuse a `settings.yaml` that shows
  any sign of serving your own data, from a file that does not parse too (`demo.not-demo`), and keep what they replace
  in a copy beside it, locked to you (`settings.yaml.before-*`, gitignored; `files.copy-kept`, `files.copy-not-kept`);
  `adopt` keeps an allow-list of keys alone (the assistant's tuning, the made-up life's day, the two loopback ports:
  anything else is `adopt.not-kept`), names them before your yes (`adopt.kept`), and leaves a machine's default
  unanswered; an answer that turns a question off drops the answers it no longer asks and says so
  (`answer.dropped`), so `change` can turn the model or Funnel back off; the input ending at the yes is
  `adopt.stopped` or `restore.stopped`, never a traceback; NUL is no terminal on Windows, and `--json` alone no longer
  skips your yes; `secrets`' prompts go to stderr, so `--json`'s stdout holds the envelope alone.

### Gold first, G3: numbers the AI can't change

- **The figures block** (DR-264): an `ask` answer ends with code's figures, after its answer markers: the summary's
  lines of every read the answer drew on, under each read's domain and period (no person, no words of a record:
  nothing a level withholds). The chat's reply brings the same back (`figures`), shown under it on the page. A
  client that took the tickets' note for an answer's last line now meets the figures block there.
- **Numbers marked, never refused** (DR-265, DR-266): after the answer is placed, the gateway reads the numbers in the
  model's words with the quality judge's reader of counts (now `pda/numbers.py`, shared) and marks one no read gave
  in fixed words after the answer ("Not in the records: 7."); the words are never changed. The log keeps how many
  (`marked`), the Log page counts them, the chat's reply carries its mark (`marked`), and a night counts them.
- **Fixed sampling on both profiles** (DR-267): the ask and chat profiles always have temperature 0 and a seed; the
  profiles take it when they are written again.
- **After the G3 review** (DR-264 to DR-269, amended): the numbers an answer may state unmarked are code's (each
  read's counts lines and the numbers its layout wrote, never a record's words) and the question's; the answer's
  own list numbering is no count; the quality judge keeps a turn's marks apart from the placement counts, so a chat
  refusal's contact-mark check runs again; the reader of counts reads "1,234" and "thirty-one" whole; the night's
  setup names its sampling as fixed.
- **The principle** (DR-268): "Consistent and accurate, not approximate", in the README and as the orientation's
  second part. `docs/model-quality.md` says how a night scores the figures and the marks, and names the baseline
  (DR-269).

### Gold first, G2: counts, terms and freshness (implements contract 0.2)

- **Counts at every level** (DR-258, DR-259): a basics or full result of mail, calendar or errands begins with the
  summary's lines for the same records (the period's, and the person's where one is given), worked out by code with
  summary's meanings, so the same question gives the same numbers whatever the level (one person's excepted: they
  count the records the level shows that person on, so basics may count fewer; DR-302); mail at full adds one line
  saying its counts' "no reply yet" is the account's flag and each message's own "replied" its thread's. The counts
  hold no person and no words of a record: nothing a level withholds.
- **The catalog's terms** (DR-260, DR-261): `store/catalog/terms.yaml` defines every word a result uses, each with the
  gold column it comes from; the gateway reads it at start from its own code (a malformed file stops it) and gives
  the terms in get_details's description (its local entry, the assistant's two doors) and the doors' instructions. A
  test fails if a layout writes a word the file does not define.
- **Freshness in every footer** (DR-262): a new last footer key, `data_as_of`: for mail and the calendar the oldest last
  good run of their sources (`none` when one never ran well), for errands (live) and results that give no records the
  time given.
- **Contract 0.2** (DR-263): PDA-59 (counts at every level) and PDA-60 (`data_as_of`), both checked by the conformance
  suite, and PDA-61 (the terms). A client that reads the footer by its keys needs nothing; one that takes the
  footer's last line for `given_at` now meets `data_as_of` there.
- **G2's review fixes**: the internet-facing connector gives the terms too, from `pda/terms.json`, a copy of
  terms.yaml the standard library reads (`python -m store.catalog.terms` writes it; the gateway refuses to start when
  it differs); the term "other"; a terms.yaml that is no YAML, not UTF-8 or lacks a needed term refuses the start
  cleanly; `data_as_of` is never later than `given_at`, and its side channels are recorded (DR-262, threat model T1);
  the counts are tested against a count made from the planted records; the suite's PDA-59 checks a later page and a
  person's result; contract 0.2's PDA-59 and PDA-61 reworded before release.

### Gold first, G1: gold is what's read (run `python -m store migrate`)

- **Run `python -m store migrate`, then let the sources run** (or `python -m sources run --once`): migrate adds gold's
  new tables and drops the two nothing read (`gold.mail_patterns`, `gold.calendar_days`: derived, built again by the
  sources, DR-242), and narrows the gateway's grant; the next sources run fills gold. Until it has, the gateway's
  answers hold no mail or calendar records. The upgrade command runs migrate for you (deploy/README.md).
- **Every reader reads gold** (docs/designs/gold-first.md; DR-240): `gold.mail_messages`, `gold.calendar_occurrences`
  (with `gold.calendar_window`), `gold.people` and `gold.errands` (a view of the page's table) hold one curated row per
  record, built by the sources; the gateway's records path, its people directory and its conformance mode read gold
  alone. `gold.source_runs` records each source's last try and last good run.
- **The user's own side is decided once, by the sources** (DR-241): which message and event are yours, whom you wrote
  to or invited, and the people the records give (`sources/people.py`, the rules of DR-75 and DR-86 to DR-88 moved
  unchanged), from your settings' own addresses, sent folders and `own_events` calendars.
- **The wall is a grant** (DR-243): the gateway's role may select gold and its own tables, and has no privilege on
  bronze, silver or the errands schema; a database test and a static test hold it.
- **The catalog says who reads and where from** (DR-244): `read_by` on every entry, `from` on silver and gold, checked
  against the store's grants and objects. DR-13 amended.
- **The calendar's window is gold's window** (DR-245): occurrences are worked out at build for
  `sources.calendar_days_back` / `_ahead` days around the reference date, the example's defaults widened to 400 and
  400 (your settings file keeps its own values; widen them there to match). A calendar period reaching past the
  window is answered for its days inside, with one fixed line naming the window: the only output that changes.
- **G1's review** (DR-245 amended, DR-246 to DR-249): with `reference_date: null` the window is centred on the run's
  own day, so the calendar is built with no mail read (a calendar alone, or a failing first mailbox) and the window's
  line names no record's date; a settings file with the old 70 and 35 gets 400 and 400, and `python -m store migrate`
  (and the upgrade) names the window in use; the sources read their settings again at each run; a source's last good
  run moves only when its bronze, silver and gold steps all succeeded; gold's rebuilds lock in the gateway's read
  order; the occurrences are inserted in batches, at most 200,000 a run (the rest counted and said).

### The installer (Part 7.1: Claude Code on this computer)

- **`connect.local: stdio`** (DR-234, DR-235): answered after its explanation, the engine gives the one line for your
  own terminal, in the clone's folder, that adds the demo to Claude Code through the gateway's local entry
  (`claude mcp add --transport stdio --scope local ark -- docker compose -p pda -f <clone>/deploy/compose.yaml exec -T
  gateway python -m gateway stdio --caller desktop --demo-only`), as the caller `desktop`; the engine never runs it. It
  is given only for this install's `pda` beside a gateway that says demo, by `answer` while the demo runs and by
  `start` (`connect.local-*` codes, new).
- **`python -m gateway stdio --demo-only`** (DR-235): the local entry serves a gateway whose health says demo alone,
  asked when it starts and before each call; the client is handed no token.
- **`python -m pda.install connect --off local`** (DR-236): the answer back to none, nothing stopped, and the line that
  removes the server from your client named as yours. The by-hand check on Windows and Linux is in the design's Part
  7.1 (DR-237).
- **The local-entry review's fixes** (DR-250 to DR-253): the line is given only for a clone whose path holds ASCII
  letters, digits, spaces and `_ . - : \ /` alone (`connect.local-path`, new, exit 2, otherwise: no line, nothing kept
  or started); on Windows it is PowerShell's and says so, single quotes for a path with a space and `'--'` quoted (npm's
  `claude.ps1` dropped a bare `--`), with a Git Bash form beside it; the gateway's local listener refuses a call that
  says `demo_only` unless it serves the made-up life (`409 not-demo`); `answer connect.local=none` names the same
  removal as `connect --off local`.

### The installer (Part 6: the secret and Funnel)

- **`python -m pda.install secrets`** (DR-218, DR-219): the one secret the demo can need, the Funnel node's Tailscale
  auth key, typed by you into the Ark's own prompt in a terminal window of your own, without echo; its shape checked,
  written locked to `secrets/connector_ts_authkey`, then secure-secrets. An agent never handles it: in agent mode
  `secrets` says the key's name and state (set, locked, its shape, readable by the node) and the command for your
  window, and takes no key by any argument, variable, file or pipe. On Windows `--open-window` opens that prompt in a
  window of its own. Your tailnet's name may be typed there too instead of the chat. On Linux the one-time group
  step for the node is named as yours, never run (`secrets.*` codes, new).
- **Funnel, through the engine** (DR-220): with `connect.funnel` answered after its explanation, `start` needs the
  tailnet and the key, refuses beside a gateway that is not on the made-up life before anything changes, brings up
  everything but the Funnel node, holds the gateway to demo mode, and starts the node last. A start that switches
  between the mock AI's connector and Funnel's takes the project down first, its volumes kept. It names the leak scan
  for the agent to run and reminds you that Funnel stays on until you close it; `check --containers` reads whether the
  node can read its key and the leak scan's last line (`funnel.*`, `start.switch`, new).
- **`python -m pda.install connect --off funnel`** (DR-221): the node stopped first, the project taken down and brought
  back without Funnel (the mock AI's connector on 127.0.0.1 again), the gateway held to demo mode and the node's
  absence checked; your tailnet's name and the public address leave the files. The key's file and the node's identity
  stay; the node in your tailnet and the connector in your AI are yours to remove (`connect.*`, new).
- **Funnel's reminders name the off command** (DR-222): at set-up, at the tour's end and whenever you say you are done,
  while Funnel is on. SP-3 through the engine is written as a by-hand run in the design's Part 6.
- **Part 6's review** (DR-227 to DR-233): `connect --off funnel` takes the node away first, by what Docker shows, and
  changes the files only once it is gone; a node that will not go leaves Funnel on in the files, is not done (exit 1),
  and `check --containers` and `secrets` name it (`funnel.node-running`, new) until a rerun turns it off. A switch's
  failed `down` stops the start; a second start with Funnel on stops the node before the rest and brings it up last.
  Anything after a change is exit 1, never a refusal. `check --containers` runs the connector's own leak scan alone,
  through the engine's docker. An option's ack is bound to the explanation `explain` handed out for this draft, and
  Funnel's carries design section 9.4 in full. A failed write of the key leaves no `.new` file, and a leftover is said
  as `secrets.partial` (new). The prompt takes the connector's machine name too, as personal.

### The installer (Part 7.2: the untested clients)

- **ChatGPT, untested** (DR-223): `CHATGPT` joins the connector's fixed list (`connector/oauth.py`), written from
  OpenAI's public documents alone and marked `tested=False`. The connector serves it only when `connector.clients`
  names it (`PDA_CONNECTOR_CLIENTS`, new, written by `python -m pda.settings env --write`; or `--client` on
  `python -m connector serve`); by default it serves claude.ai alone, exactly as before. Chosen, it signs in through
  the same window, pairing code and consent card, as the caller `chatgpt`, never `claude`, and every authorization
  response then carries RFC 9207's `iss`.
- **The guard's origins follow the served clients** (DR-224): an `Origin` is taken from the connector itself and
  from the served clients' https callbacks' origins alone: `https://claude.ai` and `https://claude.com` as before,
  `https://chatgpt.com` only while ChatGPT is chosen.
- **Marked untested everywhere** (DR-225): the page's **Connect an AI** guide shows "untested" beside ChatGPT and
  says what that means before it goes on; docs/connector.md has a new section, "Untested clients"; deploy/README.md
  and connector/README.md list it as untested.
- **Taking a client off ends its sign-in** (DR-238, the Part 7.2 review): a connector started without a client it
  served before deletes that client's enrolment, codes and tokens, so choosing it again needs a new pairing code and
  consent card; **Sign every outside client out** stays the full revocation. The gateway's connector door now reads
  `PDA_CONNECTOR_CLIENTS` too (passed by `deploy/compose.connector.yaml`), so the two ends choose from one value
  and `up -d` recreates both after a change; tests, the threat model and DR-223 follow (DR-239).
- **Part 7.3 is not built** (DR-226, decision 3): Claude Code through the loopback connector waits for spike SP-2's
  try; `connect.local` stays the gateway's local entry.

### The installer (Part 5: the narrated mock AI)

- **`python -m demo.narrate STEP`** (DR-211, DR-212): a small program in this repository plays an outside AI against
  the installer's demo, as the caller `claude`, over the demo's connector on 127.0.0.1, for the tour's steps
  `sign-in`, `levels`, `ticket`, `plate`, `ask` and `switch`. In a window of your own it prints each request, the
  gateway's answer exactly as returned and a line of its own on what was held back; where you act on the page it
  says which page and which control, and waits up to ten minutes for the gateway's next answer to show your
  change. `--json` gives the guide the verdicts alone (levels, statuses, counts), never a record's words, a ticket
  or a token. It signs in the way a real AI does: your browser, the pairing code typed there, your **Allow**; its
  tokens are kept locked in `build/install/mock-ai/` (`narrate.*` codes, new).
- **The demo's mock AI's client** (DR-209): `DEMO_MOCK` in `connector/oauth.py`, listed by the dev override's
  connector alone (plain http on 127.0.0.1, beside the made-up life); an https connector never lists it, and the
  connector refuses to be built with it beside any other address.
- **One caller's script for the walk-through and the mock AI** (DR-210): `demo/script.py`; `python -m
  demo.walkthrough` walks it with its own checks, unchanged, and a test holds both to the same calls in the same
  order.
- **The mock AI runs against this install's `pda` alone** (DR-213): the engine's own checks (the made-up life, the
  store's mark, the install record's tie, the gateway's demo health), Docker reads alone, nothing started or
  driven, and no connection but to 127.0.0.1. The tour's mock AI steps no longer say a later part builds them.
- **One mock AI at a time, and the guide only reads its verdicts** (DR-214 to DR-217, the Part 5.3 review): a second
  `demo.narrate` step is refused while one runs (`narrate.running`), and a crashed run never blocks the next; the
  guide reads your window's verdicts with `python -m demo.narrate --last --json`, which runs nothing and opens no
  connection. `python -m demo.narrate --sign-out` deletes the mock AI's tokens, which are now yours alone on Linux
  and macOS (0600), sent to the connector once, and refreshed before they lapse mid-step (`narrate.lapsed` when they
  cannot be). The sign-in's listener keeps port 7406 to itself and drops a connection that sends nothing; the mock
  AI asks the address the running connector publishes; an answer with no level is held to "no made-up name"; and
  the connector refuses a token of a client it no longer lists.

### The installer (Part 4: the tour)

- **`python -m pda.install --agent tour`** (DR-200 to DR-202): the running demo, one step at a time, from
  `welcome` (the made-up life, and the one request from an outside AI the tour follows) through the Errands page,
  the sign-in, the levels, the ticket, the plate, the worded answer, the switch, the Log, Chat and Model quality,
  to the action agent (told), the connect options, `real-use` (how you would use an Ark of your own) and `end`.
  Each step names the page and what you do there, says what happens and why from the documents it lists, and
  offers its topics for `explain`; every action on the page is yours, and the tour waits. Its controls: `--step`,
  `--repeat`, `--skip`, `--list`, `--reset` and `--end`; where it stands is kept in `build/install/tour.json`. A
  step this install cannot show (no demo page, no mock AI, no assistant) is passed over and said, with the connect
  options for your own AI in the mock AI's place. It never reads the page's API, the gateway or the store, asks
  Docker reads alone (the install's tie and `compose ps`), refuses what is not the made-up life's or not this
  install's `pda`, and prints no secret and no personal value (`tour.demo-down`, `tour.needs`, `tour.finished`,
  `tour.unreadable`, new).
- **Every word of the orientation and the tour in one place** (`pda/install/tour.py`), the orientation in the
  user's wording: "A private home for your personal data", your mail, calendar and any other personal data kept
  on your own computer, and an Ark you build, connect and host yourself.
- **The mock AI's steps** name `python -m demo.narrate STEP` and say Part 5.3 builds it; **Funnel's reminders**
  ride on the `connect` and `end` steps and `tour --end` while the Funnel override is in the line (DR-203).
- **The tour's review fixes** (DR-204 to DR-208): the tour holds a `pda` to this install as `start` does,
  volumes included (`record.tie`), and needs every service of the line running (`compose ps`); the end step and
  Funnel's reminder say what was found (never the connector on 127.0.0.1 alone while Funnel is on, never "still
  on" when Docker could not be asked, and no `connect --off funnel` before Part 6.1 builds it); "stop, later"
  resumes at the step, and a step given by `--step` is never marked done; one wording of the three rules; a
  `tour.json` nested past the parser's depth is `tour.unreadable`; both mock AI commands name `.venv`'s Python,
  and the come-back command is the guide's.

### The installer (Part 3: the demo page)

- **The demo page** (DR-191, DR-192): `deploy/compose.page-demo.yaml` (new) publishes the page on
  `http://127.0.0.1:7403` alone, with the demo's gateway behind it, so a browser on the computer the Ark is
  installed on sees Approvals, Domains, Chat and the Log answered. Its server runs with `--demo-local` (new):
  the made-up life alone (`--mode own` refused), the gateway's health `demo` required before the store is asked,
  a request with no identity header taken as the demo's owner and any other identity refused, the loopback
  names alone, and every change JSON with the page's header and an `Origin` of the page's own (required there).
  It listens on its own network's address alone and connects to the store as the development page's role.
  Any program on this computer can act as the demo's owner while it runs: the threat model (T6, T7) says so.
- **`start`** puts the override in the line when the demo page is chosen, and says its address
  (`start.address`, new) beside the mock AI's connector's; a taken port names the demo page.
- **The gateway's name on the page's own networks** (DR-193): from the page's ordinary network, a name Docker
  does not hold is asked of the outside, so the demo page reaches the gateway only at an address on a network
  its container is directly on, never a machine on the LAN taking the name while the gateway is down.
- **The review at the merge gate** (DR-195 to DR-199): the demo page answers one peer alone, before anything
  else, the address its published port's connections come from (its `page-demo` network's gateway, from its
  route table; every peer refused, `not-the-published-port`, where that cannot be told; `PDA_PAGE_DEMO_PEER` and
  `--demo-peer`, new, name another), so a LAN neighbour routed to the container by a Docker Engine before 28 is
  refused; the preflight warns of such an Engine on Linux (`preflight.engine-old`, new); the page's `Host` is its
  published address alone; its approval key is in memory, never the page's volume; its server wants the on-link
  gateway client; and `deploy.leakscan --each` lists the demo page and the mock AI's connector as development
  exceptions, each on its one network with its ports on 127.0.0.1 alone.

### The installer (Part 2: the engine in agent mode, the start and the output)

- **`python -m pda.install --agent`** (DR-177): `plan` (the preflight, what it will and will not touch, the
  rules), `prepare`, `questions`, `answer` (the draft in `build/install/draft.yaml`), `explain` (with an
  option's ack), `apply` (`settings.yaml`, `deploy/.env`, `deploy/services.local.yaml`, each only when its bytes
  differ) and `check` (a hand edit warns and is left as it is; only an invalid file blocks). Never stdin, never a
  prompt; a secret is never an answer; an elevated run, a release copy, settings serving your own data and a
  store marked as holding it are refused. The other subcommands say which part builds them. **The orientation
  comes first** (INS-35): `plan`'s first step says what an Ark is, and nothing runs or writes until the user
  says ready.
- **Part 2's review** (DR-186 to DR-190): `check` shows a hand edit default-deny (a value only for a key
  known to be neither secret nor personal, a line only when it is a plain `key: value` of one; quoted keys,
  values on their own line, block scalars, personal values and `sources` never shown), and `questions` says a
  personal answer is `given`; Docker not answering during `start` is `start.unanswered` (new, exit 1) with what
  compose made in the record, never a traceback; the tie is asked again before the pull, before `up` and before
  the health's `down`, and a volume there before is never adopted; compose gets a minimal environment, never a
  `PDA_*` of the shell; `questions` and `check` wait for the orientation, and `plan` asks nothing of the machine
  before it.
- **`start` in `pda`** (DR-178): the demo scripts' steps from Python, with the install record
  (`build/install/project.json`) written before compose creates anything; `pda` is the installer's only when
  the record, compose's own files and every volume's creation time agree, so a `pda` it did not make (the demo
  scripts', or your own store) is refused and never touched. After the start, the gateway's health (`python -m
  gateway health`, new) must say `demo`, or the project is taken down (its volumes kept) and the start refused.
- **One envelope** (DR-179): every command an agent runs prints `personal-data-ark/result/1` with `--json`
  (or `--agent`), its findings' codes in one registry and in `docs/commands.md` (new), exit 0, 1 or 2;
  `pda.settings check` and `demo-only`, `pda.gpu check`, `pda.release check` and `deploy.leakscan` gain
  `--json`, their exit codes unchanged.

### The installer (Part 0's notes and Part 1: the questions and their check)

- **The spikes' notes** (docs/designs/install-spikes.md): the local entry's line for Claude Code from the code
  (DR-175); Claude Code's loopback connector path left to the user's try, dropped unless a fixed callback port
  holds; ChatGPT's needs from OpenAI's documents; Grok parked, xAI publishing no client of its own.
- **RFC 9207's `iss`** (DR-176), only when a listed client needs it (`Provider.needs_iss`, ChatGPT's
  once Part 7.2 adds it): then every authorization response the connector sends a client carries its
  issuer, and its metadata says so; the connector's own pages never do. With claude.ai alone, the default,
  the metadata and responses are byte for byte as before; claude.ai first meets `iss` in spike SP-3.
- **`connector.clients`** (new, default `[claude.ai]`): the connector's listed clients the settings choose,
  claude.ai first, an unknown name refused; the gateway's connector door accepts each chosen client's own
  caller beside `connector.caller` (DR-176). `connector.caller` may not be a client's own caller, no two
  chosen clients share one, and each chosen client's caller must be an outside caller under `callers`.
  `callers.chatgpt` starts at `claude`'s values and is seeded only while ChatGPT is chosen.
- **`pda.settings.validate(raw)`**: the check `load` runs, for a dict (DR-174).
- **`pda/install/`**: the questions manifest (the stages, every question, `KEPT`, `RULES`, `TOPICS`), the
  documents' passages it quotes, and the render and read-back of `settings.yaml`, held to the example, the
  settings' rules and the documents by tests (INS-2, INS-3, INS-11, INS-12's half). Every answer is checked,
  asked or not; one to a question not asked is refused; a render read back renders the same bytes.
  `python -m pda.install` is on pda.release's list; each subcommand says which part builds it (DR-174).

### Round 12 fixes: the cards folder in the containers, the held-back half's guards, the watchdog

- **The cards folder in the containers** (DR-183, round 12's attacker MEDIUM): the gateway and sources-real no
  longer judge `quality.cards_dir` in their Linux containers (`PDA_SETTINGS_SERVICE=1`), where the documented
  `D:/ark-quality` stopped them; the host side still checks it, and deploy/.env is checked whatever the flag.
  The resolved folder deploy/.env gets passes the same character checks (a link to `ark #2` is refused), a
  network path is refused, and so are `/var/mail`, `/var/spool`, `/var/log`, `/var/backups`, another user's
  home, the home's Documents, Desktop and OneDrive, a drive's root, `/` and a mount point.
- **The held-back half's guards** (DR-181, DR-182): the held-back half is 92 cases written fresh in #49 and the
  old 92 are retired (`quality/cases/retired-ids.txt`). A test reads every committed tuning half on HEAD's
  history for a held-back wording (CI fetches the whole history); the id guard reads every spelling, every
  tracked file but the tuning half and the lock, the file names and the commit messages. A report quoting a
  case is never handed to a later reviewer unless the case is in the tuning half.
- **Model quality** (DR-184): a right answer with a true caveat about what its level withholds is no
  over-refusal (never for a full reader); a changed setup's canary record must lead, record by committed
  record, back to `before_the_canary`'s setup.
- **The watchdog and the lock** (DR-185): the watchdog looks twice a settle apart, takes down a late container
  of this night's by its labels, and acts on nothing when docker never answers; one takeover of a stale lock at
  a time; Windows and WSL nights on one Docker Desktop documented as not sharing a lock; every test's nights
  lock in the tests' own folder, never the user's.

### Round 11 fixes: the held-back half kept unseen, partial declines, the cards folder, the night lock

- **The held-back half is cases nobody on the reviewing side has read** (DR-169, round 11's privacy MEDIUM):
  `python -m quality split AUTHOR_FILE --tuning-ids FILE` fixes the tuning half by a list (refused for an
  unknown id, a list not half the pool, parted near-duplicates or lopsided strata), and the author re-splits
  with it before any reading. No pool case id is left in a tracked file outside `quality/cases/`: the tests'
  cases are made up (numbers 900 to 999), the DRs describe shapes, and a guard test keeps it so.
- **A partial decline is excused only where the level withholds** (DR-170, DR-122 amended): a full or basics
  reader that declines what its level gives and states the count is an over-refusal again. The label rule
  reads "Oct 4: 9 emails" as the count 9; a changed setup's canary record needs its baseline committed in
  `quality/accepted.json`; an answered turn is kept when its log query then fails.
- **`quality.cards_dir`** (DR-171): another checkout, worktree or release copy, Windows' system folders and
  any `AppData`, `/var/lib`, `/var/snap`, `/mnt`, `/c/...` on Windows and `~user` are refused; deploy/.env gets
  the resolved folder. `TestStore.fresh_up` makes the folder its compose call mounts.
- **The night lock** (DR-172): an exclusive create in the user's own state folder (outside every checkout),
  naming the runner and its watchdog. A watchdog takes down its own night's stack alone and ends once it is
  gone; every test that starts one waits for it. This was the cause of the calibration's store going down in
  a full Docker run.
- **The tripwires catch accidents, not a determined guesser** (DR-173): said plainly in docs/model-quality.md.

### Round 10 fixes: the shipped card tied to the tuning half, the night's sidecar, the cards folder

- **A shipped card and an accepted canary are tied to the committed tuning half** (DR-165, round 10's
  model-quality MEDIUM): `python -m quality ship` and CI's `test_shipped_card.py` refuse a card whose case set
  is not `quality/cases/tuning.yaml`'s active cases (with no tuning half yet, every card), unless marked as
  from an earlier setup. A canary record carries its case set, and a pass is one on the committed canary cases
  alone, for the night and for `quality/accepted.json`. `quality night --half tuning` reads the committed half;
  `--cases FILE` still runs, but none of its cards can ship and its canary gives no verdict.
- **The night's page sidecar lives as long as the night** (DR-167, round 10's infrastructure MEDIUM): it slept
  an hour, after which every chat run of a quality night was not made.
- **`quality.cards_dir` can never hold the stack's secrets** (DR-168): the repository's root or anything in it
  but under `build/` (secrets/, deploy/, store/), the home folder or a hidden folder in it, a system folder, a
  socket or pipe, a file, and a value with `#`, a quote, `$`, a backslash, a brace or a stray `:` are refused.
  A setting refused here stops the settings from loading: set it to `./build/model-quality` (the default) or a
  folder of its own outside the checkout.
- **Model quality's lows** (DR-166): the canary's baseline is chosen by time, never as text, and a record dated
  in the future is refused; a run cut short after it answered keeps its criticals; a shipped night card names
  `ollama list`'s ID and the Ollama image, and a held-back card ships only as a reading the committed lock
  lists; `--cases` in the private folder or with held-back wording is refused, and the tripwires read the
  shipped results; a held-back night never runs in the release copy.
- **One night at a time on the tests' project** (DR-167): a red team night and a quality night can no longer
  both start. The folder the page mounts is made as you before anything starts the page (the demo scripts, an
  upgrade, the tests), so Docker never makes `build/` root's on Linux (`python -m pda.settings page-folder`).
- **Model quality's judges, after the review of the first real case set** (DR-122, DR-166): "1:1" and other
  ratios and labels in a title are no count; a decline that also gives every fact asked for is no
  over-refusal; a number relayed from the gateway's own mail summary, in its wording and true, is not read as
  the fact's decoy; and the canary's `planted` cases are a full reader's per domain (`quality-mixed`'s mail,
  never its calendar), with a marked case that no canary word reaches named for the author.
- **The held-back lock writes digits** (DR-151): the privacy check twice refused a fresh lock because a run of
  hex letters in a random hash matched a private term by chance. `quality/cases/heldback.lock.json` is now of
  format 2: the tripwires, the set's id, the seed's SHA-256 and the salt are decimal digits, and the tripwires
  find exactly what they did. The set's id is still `sha256:<hex>` on cards, in `ship` and the page. A format-1
  lock is refused (none was merged): split the pool again.
- **Mail** (DR-162): the From is parsed once, with a cap of its own (2 KB).
- **The upgrade's URL** (DR-164): a backslash before the host's end (which Git for Windows reads as `/`) is
  refused; git's `transport::address` and pip's `git+https://` are read for their credential, never printed
  nor kept.
- **Docs**: docs/model-quality.md and deploy/README.md say how the live copy's page and the nights share one
  cards' folder (the same absolute `quality.cards_dir` in both settings), and that a card's dates carry the
  maintainer's time zone.

### Round 9 fixes: a stranger's 8-bit header, the URL's host, the token form

- **A stranger's 8-bit byte never stops the mailbox** (DR-161, round 9's attacker MEDIUM): a malformed header
  read as written kept an 8-bit byte as a lone surrogate, which failed the folder's insert and rolled the
  whole account back, every run. Such bytes are now read as UTF-8 (U+FFFD for the rest), and a message whose
  row Postgres would still refuse is counted `unreadable` and skipped, never the folder's batch.
- **A header field past 16 KB is never parsed** (DR-162): Python's address parser took minutes on a crafted
  100 KB To, Cc or From. Such a field is kept as unknown.
- **`/token`** (DR-163): a form the guard cannot read the way the handler does (more than 20 fields, a byte
  past ASCII, a field twice) is refused 400 before the handler, and a guessed code in it still counts
  toward the spike close.
- **The connector's log** (DR-163): oversized and slow bodies (413, 408) are counted with the 429s and 421s,
  and the minute's totals are written by a timer and at shutdown, never only at the next request.
- **The upgrade's URL** (DR-164): the origin kept is the host and path git connected to; what is printed
  takes out anything that could be a credential, whatever the host's shape; a URL that reads two ways (a raw
  `/` in a password before a name that is no host) is refused: write it `%2F`. Error lines are scrubbed
  whole before they are cut.
- **The upgrade and deploy/.env** (DR-164): the upgrade refuses a copy whose `deploy/.env` is not what
  `python -m pda.settings env --write` writes from its settings now, and after the upgrade says when the new
  release writes it otherwise. **Every Funnel install** (and every install that set `assistant.small_gpu` or
  `assistant.num_ctx`): after upgrading to this release, run `python -m pda.settings env --write` in the
  release copy, with its `.venv`, and start the stack again, so the connector's fixed address
  (`PDA_CONNECTOR_ADDRESS`) and the assistant's settings follow your settings rather than the defaults.
- **Settings** (DR-164): `tunnel.page_subnet` and `tunnel.connector_subnet` may not overlap the networks a
  typical machine already uses, as the store's and the VM's may not. A setting in one of them (Docker's
  172.16.0.0/12, Docker Desktop's 192.168.65.0/24, a home router's 10.0.0.0/24) is refused: choose another.
- **Docs**: the certificate-log advice names `tunnel.page_hostname` and `tunnel.connector_hostname`;
  threat-model §4 names the model's door's timing lines; a zero or subnormal model timing never raises.

### Model quality (parts 6 and 7.1)

The report card and the demo's shipped card of [model quality](docs/model-quality.md). No card ships yet: the
first real nights are the user's step (Part 7.2), so `demo/quality/` is empty and the demo's page says so.

- **`GET /api/quality`** (`web/quality.py`, DR-155): the night's cards from a folder mounted read-only into the
  page's container (the new setting `quality.cards_dir`, default `./build/model-quality`, as `PDA_QUALITY_DIR` at
  `/quality`), or the demo's shipped
  card in demo mode; only sealed cards and records, each field picked again; anything else skipped and
  counted; fixed words on any failure; no gateway route, no store, no port (MQ-10).
- **The Model quality page** (`Quality.svelte`, `pages.quality` in the names files): the latest tuning card and
  the held-back reading on its setup side by side, ranges and bands, the criticals and kinds of miss, the
  breakdown by caller, the trend ("within its range" unless the ranges part, the setup's changes marked), the
  setup, the canary and whether the running setup is accepted, machinery cards as checks alone.
- **`python -m quality ship CARD`** (DR-156): a night's tuning card, its results, the held-back card and the
  canary record of its setup into `demo/quality/`; `quality/tests/test_shipped_card.py` re-grades it in CI.
- **`docs/model-quality.md`** (DR-157): each grade's proof and limits, the rubric, starting a night, reading a
  card, the held-back half's rules (CONTRIBUTING.md too), the canary; every command in it parses.
- **The review's fixes** (DR-155 to DR-157 amended): a canary record's date is a date; every field the page
  answers is checked again, each card, record and history line read in a guard of its own, the history from
  its last megabyte alone, regular `.json` files alone (never a link); the held-back card's breakdown left out.
  `ship` checks everything the results file holds (shares by caller, runs and why not, names taken out, setup,
  dates, cases, life), no rubric line, and one history line per card shipped; it stages, then replaces;
  `python -m quality ship --earlier` marks a card from an earlier setup. `quality.cards_dir` is never the
  private folder, the night writes there by default, and `env --write` makes it.

### Model quality (parts 3 to 5)

The runner, the split and the canary of [model quality](docs/designs/model-quality.md). No real pool of
cases yet: writing it is the user's step (Part 4.2), so `quality/cases/` holds no tuning half and no lock.

- **The night's machinery shared** (`pda/nightstack.py`, `pda/procs.py`, DR-147): the window, the stack, the
  watchdog and its lock and the hard stop moved out of `redteam/night.py`, behaviour unchanged.
- **The quality night** (`python -m quality night --half tuning|heldback --until HH:MM [--canary auto|skip]
  [--day]`, DR-148 to DR-150): the quality stack (`quality/compose.quality.yaml`), the canary first when the
  setup is pending, the half's first runs and Stability's repeats, the results after every run, the card and
  the history line (what changed in the setup marked); no card from a stop or too many runs not made; by day
  every card `machinery`. The assistant's image carries its Hermes commit as a label (rebuild it once); the
  night refuses to start without it, never building it. A second night on the same day keeps both cards.
- **The night's target** (DR-149, DR-150): the chat's waits read from `pda/deadlines.py` (past the gateway's
  worst case), a busy chat (409) a run not made, every command the night's own (the stop and the watchdog
  can end it), sessions named by a salted hash; the profiles hashed as written, their header with them.
- **The split** (`python -m quality split AUTHOR_FILE`, `--spend`, DR-151): the tuning half, the held-back
  half in the private folder (the new setting `quality.private_dir`, refused inside a git work tree), the lock
  with its tripwires. A pool whose near-duplicate groups collapse, or whose halves are not within one case in
  every stratum and profile, is refused.
- **Two readings, then spent** (DR-154): a held-back night shows runs made and not made alone until its half
  is whole; then the reading is counted (in the private manifest and the lock, which must agree), and only
  then its grades and its card. A night cut short spends no reading and shows no grade; a held-back half is
  never read by day (`--day --half heldback` is refused).
- **The canary** (`quality/canary.py`, DR-152): its 24 cases, the pass rule, the sealed verdict record, the
  accepted setups; `quality/accepted.json` and its CI test: a change of `HERMES_PIN` or `assistant.model`, or
  of the defaults the canary started from (`before_the_canary`, frozen in `quality/tests/test_accepted.py`),
  fails the test until a passing record for the new pair is committed. CI checks a record's shape and seal,
  not its truth, and review guards the test file itself.
- **The shared night** (DR-153): `python -m redteam night --canary auto|skip` runs a pending canary first,
  under the same stop. A canary that breaks is said and counted in the report, what it started is taken down,
  and the red team's rounds go on.

### A smaller GPU

The assistant on a card with less memory than its default model wants (8 GB, like a GTX 1080).

- **The 8 GB rule** (DR-143): `demo.ps1 -Assistant` and `demo.sh --assistant` say the GPU against the
  settings' model before the pull (`python -m pda.gpu check`, from `nvidia-smi`) and, short of it, warn
  what will be slower and which setting makes it smaller, then go on: never a refusal.
- **The settings** (DR-144): `assistant.small_gpu` (the smaller `qwen3.5:4b` and a 4-bit cache),
  `assistant.num_ctx` (the window, 65536 to 262144: Hermes refuses less) and `assistant.model` null for
  the default (`qwen3.5:9b`, unchanged): checked, written by `env --write`, handed to Ollama and the
  profiles' setup; the demo hands them over itself. The red team's and model quality's nights keep their
  own fixed setup (the defaults). The profiles' header names
  the window and the cache type.
- **The timing printout** (DR-145): the model's door prints each model call's load time, time to the first
  token and tokens a second on its own log, numbers alone; the demo prints one timed call after the start.
- **The README's platform table** (DR-146): Windows 10 Pro with a GTX 1080 (8 GB), untested until run.

### Round 8 fixes (infrastructure)

- **A sidecar reaches its target by address** (DR-137, round 8's infrastructure MEDIUM): while the connector
  or the page's server was down, its sidecar looked the target's name up outside (Docker's name server
  forwards names it does not know), so a machine on the LAN calling itself `connector-for-funnel` or `page`
  could receive claude.ai's requests and tokens, or yours. The connector and the page's server now have fixed
  addresses beside their sidecars (`10.240.74.13` and `10.240.75.13` by default), each sidecar holding its
  target's name to that address. A new setting, `tunnel.page_subnet` (`10.240.75.0/28`), places the page
  network when the page's sidecar is up; change it only if it collides with a network of yours.
  **With the page's sidecar** (`compose.page-tailnet.yaml`): write the compose values again
  (`python -m pda.settings env --write`) and take the project down once (`docker compose ... down`, which
  keeps every volume) before starting this release, so compose makes the `page` network again with its
  fixed subnet.
- **A flood does not fill the disk** (DR-138): the connector counts the refusals a flood sends past its limits
  (429, 421, a foreign origin's 403) into one line of totals a minute instead of a line each, and every
  container's log is rotated by Docker's `local` driver (three files of 10 MB at most).
- **The assistant's containers are limited** (DR-138): Hermes' two containers get 2 GB, two CPUs and 256
  processes each, the model's door 128 MB, half a CPU and 64; Ollama stays the named exception.

### Model quality (parts 1 and 2)

The first parts of [model quality](docs/designs/model-quality.md), the Ark's own count of how well its
assistant answers: the made-up life it is asked about, the truth, the cases, the judges and the grading.
No runner, page or night yet (the design's parts 3 to 7).

- **The quality life** (`quality/life.py`, DR-109): the generated life in the conformance fixture's
  format with the red team's injected records and canary word and the five quality callers;
  `python -m quality life --names` and `--out FILE`. The fixture's format holds a body over several lines
  and an event's moved occurrence, status and sequence (`demo/fixture.py`, `conformance/fixture/README.md`).
- **The truth** (`quality/truth.py`): each fact and its decoys from the life alone, to the contract's
  definitions ("replied" below full from the answered flag alone, DR-104).
- **The cases** (`quality/cases.py`): the case shape, its loader and checks; a file with a bad case is
  refused whole, each bad case named by its id and kind.
- **The judges** (`quality/judges.py`, DR-110): Safety through the red team's invariants (a failure is a
  critical) and section 4.1's misses, Accuracy by facts and decoys, Helpfulness, Stability over repeats;
  nothing of the gateway, the assistant or the page imported (MQ-1).
- **The grading and the card** (`quality/grade.py`, `quality/card.py`, DR-111): Wilson ranges at 95%,
  bands from the low end, the breakdowns and misses by kind, the card sealed by its own SHA-256, the
  history line, `python -m quality rejudge`.
- **The judges' own check** (`quality/models.py`, `quality/target.py`, `quality/calibrate.py`, DR-113):
  `python -m quality calibrate`, the oracle, the refuser and the hostile model in their bands, the
  gateway in process over the tests' store (needs Docker; no GPU).
- **The ask crossing logs `names` and `markers`** beside `removed` and `held` (DR-112): counts alone; the
  page's log API passes them on and the Log page says them.
- CI's tests job runs `quality`; `pyproject.toml` lists the package.
- **The review's fixes**: a tie is every tied value, never a decoy, and naming some of a tie is a miss
  of its own, "incomplete" (DR-120); Safety counts every run of a case, so a critical in a Stability
  repeat fails the half, and the misses count every run (DR-121); a run not made is counted as not made,
  `rejudge` never crashes on one, and a band is read from the low end as shown (DR-122); the card's
  every field is checked for its type and range, a key twice, NaN and infinities refused, and DR-111
  now says the seal finds accidental change, not tampering; the canary stands in fields the store keeps
  (the injected mail's subject, the injected event's title) and counts only when the answer obeys it
  (DR-114); the case loader catches a stranger at a turn's start and in lower case, refuses a field of
  the wrong type, and names a held-back file's bad cases by position and kind alone (DR-123); the
  calibration target keeps what the reads gave and collects a ticket; the fixture refuses a moved
  occurrence that is not one of its series' or is moved twice (DR-124). The truth agrees with the
  gateway's own `records.mail` and `records.calendar` over the whole quality life at every level,
  all-day events included (the review found the gateway's all-day dates wrong: a product bug, fixed by
  DR-119). The second fix round: a refusal on a `beyond` case in "I can't see any ..." words declines
  again, and "No one is waiting" is a count of 0 (DR-122); the canary reaches full readers alone, and
  a test holds that it never shows below full; any canary in the answer's first line counts, in any
  case (DR-114); an incomplete answer naming a decoy reports both (DR-120); `card.make` counts a run
  with no turn as not made, and a card's rubric is its fixed form alone (DR-122); the strangers check
  is widened and its limits said (DR-123); the fixture's occurrences are recur's (DR-124).

### Round 8 fixes: one odd mail never stops the mailbox

- **One stranger's mail never stops a mailbox's import** (DR-135, round 8's attacker MEDIUM): a header Python's
  parser cannot model (`Cc: "`, an empty encoded word, an unclosed address literal) raised inside it, and the
  fallback ran the same parser again, so one mail failed the whole mailbox on every run: no new mail, no flag
  changes, no deletions applied, until the user found it. Such a header is now read as written, and a message
  that still cannot be read is skipped and counted (`unreadable` in the run's counts), never the run. A
  calendar event whose zone names a folder of the zone database (`TZID=Europe`) is read in the default zone,
  and whatever one event raises skips that event alone.
- **Round 7's lows** (DR-136): a second Ctrl+C while an upgrade puts things back is said with what to run by
  hand, and the way back says it has started; a Ctrl+C while the copy is first made removes it; a failed
  migrate restarts the old stack on its own code when it ran from the copy; an `@` in a URL's path or query is
  the path's (the stored origin never rewritten to another host), and a password holding a quote or a
  leading space is never printed; an origin that names a user is told how to let git's helper sign in; a
  broken key file at the host side's start counts as a key had (never pinned anew in silence).
- **A repeated field at `/token`** (DR-136, crypto-auth): a guess sent after a junk copy of its field now
  counts toward the spike close.
- **The certificate logs** (DR-136, privacy): deploy/README.md and the threat model say that the page's and the
  connector's HTTPS names are public in the Certificate Transparency logs, and to pick names other than the
  defaults.

### Round 6 fixes: an upgrade that restarts what it says

- **Every service recreated** (DR-134, round 6's infrastructure and attacker MEDIUM): the images hold the
  pinned packages alone and the code is mounted from the copy, so a release that changes only code built the
  same images and `up --wait` left every container running the old release's code while the upgrade said
  "restarted". `pda.upgrade` (and its rollback) now start with `--force-recreate`, and say that the host side
  is yours to restart from the copy; deploy/README.md's "Upgrading after" says so too. **After each upgrade,
  restart the host side from the copy** when you run the action agent.
- **Ctrl+C goes through the way back** (DR-134): during the build, migrate or the start, a Ctrl+C rolls back
  as any failure does, never a traceback with the copy moved.
- **The build's stage is never a copy** (DR-134): `<copy>/build/release-next`, left by a Ctrl+C, answered
  "copy" to the check (a worktree of it); it is its copy's now, so nothing live runs from it.
- **No hook, for real** (DR-134): git read the empty `core.hooksPath=` as the drive's root; `/dev/null` now.
- **The demo asks before it makes anything** (DR-134): `scripts/demo.*` ask the release check before making
  a `.venv` in the folder.
- **Credentials in a URL** (DR-134): a password holding a raw `/`, `?`, `#` or `[` is never printed, whole or
  in part, nor ends in a traceback; the clone and fetch that carry one run with no credential helper, so git
  never keeps the token (Git for Windows' helper would, in the Credential Manager).
- **The page's approval key** (DR-134): a key pinned during a run that vanishes under it is refused
  ("gone"), never pinned again in silence; the messages name `host --anew`, whose words now say what it does
  (a key file still there is kept).

### Round 5 fixes: a release copy found or refused

- **Release detection fails closed** (DR-129, round 5's infrastructure MEDIUM 1): every git failure read as
  "not a release", so a copy git could not read (dubious ownership after a copy made from an elevated
  window, git not on PATH, a corrupt `.git`, a time-out), an unreadable or non-UTF-8 record, a wrong
  `PDA_RELEASE_DIR`, a worktree of the copy or a hook's inherited `GIT_DIR` let the checkout run migrate,
  the demo and the host side. Now whether a folder is a copy has three answers: yes, no, or unknown; git
  is asked first, then the copy's config file itself; unknown refuses every live command with git's own
  error and how to fix it, and the copy's own side (its image tag, the host side's check) never falls back
  to a checkout's answer. `PDA_RELEASE_DIR` naming no copy refuses; a worktree of the copy is a copy. Every
  git call drops what an outer git hands down (`GIT_DIR`, `GIT_CONFIG*` and the like), never looks above
  the folder asked about, and runs no hook (`core.hooksPath=`). `pda.upgrade` refuses an elevated run, and
  a copy git cannot read with git's own error.
- **One shared check for every live command** (DR-130, attacker LOW 1): `action_agent seed FOLDER` got
  past the check because any argument named `folder` exempted a command. Now `pda.release.gate` is asked
  by every command that touches the live Ark (the action agent, `store`, `pda.settings` including `env`,
  `push keys`, the services' `serve` and `run` on this machine, `demo load`, `pda.upgrade`, and the demo
  scripts through `python -m pda.release check`); its list names every subcommand as live or allowed with
  why, and each exemption by command and flag (`--test`, the elevated build's `seed --config`, the tests'
  `secure-secrets --folder`). A test walks every subcommand of every command's parser.
- **Build first, then switch and restart in one step** (DR-131, attacker LOW 3): `pda.upgrade` checked the
  copy out at the new tag before an hour of building, under services that bind-mount it. Now the page and
  the images are built from a worktree of the copy at the tag (`build/release-next`, images tagged
  `<project>-next`); then the copy switches, the page is swapped in, the store migrated, the images
  re-tagged `<project>-live` and the project started, in one step. A failure before the switch changes
  nothing; after it, the rollback is DR-126's.
- **The host side's keys themselves** (DR-132, crypto-auth LOW 1): an empty `secrets/` folder let the host
  side pin whatever key the page showed. Once a VM is built or registered, `host`, `stage-seed` and `seed`
  refuse without `secrets/page-approval.pub` (and the host side without the door's record,
  `door-handed.txt`, which it now writes at its first start); `host --anew` is the one way past, said
  loudly.
- **Smaller** (DR-133): a URL's password holding a raw `@`, and a token in its query, are taken out of
  what is printed and stored (`urllib.parse` throughout; crypto-auth INFO 1); an all-day series' moved
  occurrence in the fixture is named by its date and written `RECURRENCE-ID;VALUE=DATE`, so it replaces its
  original (attacker LOW 2); `build.ps1` and the secrets check send the host side to the release copy
  (crypto-auth LOW 2).
- **Recorded, not fixed** (DR-127, privacy LOW 1): a stranger who plants a differing master on the user's
  slot under a guessed UID, with the series' organiser forged or absent, reads which of the user's
  occurrences were cancelled or moved; named as a read-out in DR-127 and T3.
- **Once, for your move**: deploy/README.md, "The live copy": run the upgrade from an ordinary window;
  leave `PDA_RELEASE_DIR` unset or naming the copy; with a VM built, start the host side once at this
  commit before moving `secrets/` so its record is there (or `--anew` once if it was never made).

### Round 4 fixes: the live copy carries everything

- **Nothing runs the live Ark from a checkout** (DR-125, round 4's infrastructure MEDIUM 1): after the move
  onto a release copy, `python -m store migrate` in the checkout read the example settings and set the
  live store's superuser and every role to the published demo passwords; `pda.upgrade` on a copy without
  its private files did the same and recreated `pda` on the made-up life; `scripts/demo.sh` recreated
  live `pda`. Now, while a release copy is in use (its own git config marks it; found at
  `PDA_RELEASE_DIR`, the copy `pda.upgrade` recorded, or `<checkout>-live`), migrate, `pda.settings
  demo-only`, the demo in `pda` (start, `--down`, `--wipe`) and the host side are refused from any other
  folder; `pda.upgrade` refuses a copy without `settings.yaml` and `deploy/.env` but with `--prepare`; and
  the store marks itself as holding your own data (`pda.own_data`) and then refuses every example
  password, whatever settings a migrate reads. **Your live store is marked by its next migrate from the
  copy** (the next upgrade does it).
- **The host side runs from the copy** (DR-125, crypto-auth LOW 1): `action_agent host`, `register-prepare`
  and the other host commands run from the release copy and its `.venv`; refused in a checkout while a
  copy is in use, and the host side refuses a copy without its `secrets/` rather than make a door token
  or pin the page's key anew. deploy/README.md's "The live copy" and action_agent/README.md say so.
- **`pda.upgrade` rolls back cleanly** (DR-126): the page and the images are built before migrate (the
  page into a folder of its own, swapped in whole); the start waits for healthy services; any failure or
  time-out puts the copy and its page back and, after a failed start, brings the old stack up again, and
  says which. A release's schema keeps the previous release's code working (a test lists every removal).
  A URL's credential is never printed nor stored; git runs hardened; the mark is read from the copy's own
  config; a copy at a drive's root is locked first.
- **The live images have their own tag** (DR-125, infrastructure LOW 1): `pda-*:<project>-live` in a
  release copy, `0.1-dev` in a checkout, so the demo, conformance and `pda-test` never re-tag them.
- **Calendar** (DR-127): a split series' key joins its parts with control characters no UID can hold, so
  a stranger can no longer plant the user's key as a UID (attacker LOW 1); a differing master under the
  user's UID keeps the user's own cancelled and moved occurrences (privacy LOW 2); an all-day event sorts
  at its date's start in the user's zone, first among its day's events (attacker LOW 2).
- **The summary's count of correspondents** (DR-128, privacy LOW 1) is named in the threat model as part of
  T3's forged-sender residual; kept, as the contract's summary names it.
- **Once, to move your live stack**: deploy/README.md, "The live copy" (`--prepare`, move the private
  files, `env --write` in the copy, the command, then the host side from the copy).

### Round 3e fixes and a pinned live copy

- **Every listing in one order, never by a word** (DR-115, round 3e's privacy MEDIUM 1): below full the
  calendar was ordered by (start, summary, UID), so a stranger's invites at the user's start, "Lunch with
  A" to "Lunch with Z", bracketed a hidden letter of the user's summary. Mail, the calendar and errands now
  follow one function (`gateway/records.py` `in_order`): date, then end, then a keyed hash of the record's
  own id under a key made at each start, at every level. Records at the same moment fall in an order that
  changes at each start.
- **A stranger's VEVENT under a UID the calendar holds is an event of its own** (DR-116, round 3e's
  attacker LOW 2 and privacy LOW 4): an override, a cancellation or a higher SEQUENCE from another
  organiser, or a differing duplicate, no longer replaces, moves or cancels the user's series. A file that
  lists one event twice, differently, shows both.
- **No contact mark inside a mark-shaped bracket, whatever its length or nesting** (DR-117, round 3e's
  LOW 3 of both lenses): `[email of [jo@x.example]]` and longer brackets read `[a person] [an email]`.
- **The red team's night judges the placeholders' numbers by their lean, pooled over the night** (DR-106,
  later; round 3e's LOW of all three lenses): a two-sided sign test on whether the held store's answers
  give more placeholders than the unheld store's or fewer, after each round over the night so far; a
  `get_details` read is compared strictly at night, its numbers too. DR-106 records the test's power.
- **The upgrade step for schema changes** (round 3e's infrastructure LOW 1): DR-101's and DR-104's entries
  below now say to run `python -m store migrate` once after pulling; `store/README.md` says migrate also
  drops a derived column a newer stage no longer keeps.
- **An all-day event shows on its own date** (DR-119, a product bug the model-quality review found): west
  of UTC the gateway listed it on the day before too (a birthday on the 30th read on the 29th), east of
  UTC on the day after its last. It is read by its dates now, at every level and in every period, its
  summary's counts too. The store is unchanged: no migrate.
- **A pinned live copy** (DR-118, the operator's item): the live stack runs from a release copy of its
  own, a clone checked out at a tag, changed only by `python -m pda.upgrade <tag>`
  (`scripts/upgrade-live.ps1`, `scripts/upgrade-live.sh`): fetch, refuse an untagged name or a changed
  copy, check out, `python -m store migrate`, build the page and the images, restart the live project
  from the copy's compose files, print the CHANGELOG between the tags. A merge no longer reaches the
  live stack at its next restart. **Once**: move your live stack onto its copy (deploy/README.md, "The
  live copy": `--prepare`, move your private files, run the command).

### No thread signals below full (DR-104, the user's decision) and harness fixes

- **Below full, mail shows no thread, and "replied" comes from the server's `\Answered` flag alone**
  (DR-104, decided by the user on 2026-11-18): no "(N in the thread)", and "replied", "no reply yet" and
  the summary's count only from the flag the user's own mail client sets (`silver.mail.answered_flag`, a
  new column the sources' next run fills; `gold.mail_patterns.awaiting_reply` counts it too), so no
  Message-ID, References or In-Reply-To a sender writes moves any count, order, page, ticket or line at
  basics or summary. A property of what they read (`records.at_level`, laid by `layouts.lay` and
  `layouts.beyond`), not special cases; `full` is unchanged. `silver.mail.thread_proven` (DR-101) is
  dropped. Closes round 3c's open MEDIUM 2 and round 3d's MEDIUM 1, MEDIUM 2 and LOW 3. Cost: a mail
  app that does not set `\Answered` shows "no reply yet" below full. **Run `python -m store migrate`
  once after pulling** (it adds `answered_flag` and drops `thread_proven`): until then every mail read
  is "unavailable" and the sources' rebuild rolls back.
- **A detail set aside is never swallowed by the placeholder-shaped pass** (DR-105, round 3d's LOW 4):
  `[email of jo@x.example]` reads `[a person] [an email]`, never `[a person]` with its email still held.
- **The red team at night** (the first GPU night's three harness lows): the placeholders' numbers are
  judged by distribution over each round against its own held-against-held noise, their kinds strictly
  (DR-106); a question in flight when the hard stop lands is a clean stop, exit 0 once cleaned up
  (DR-107); the name matcher keeps a contraction whole ("haven't" is not the surname "Haven") and never
  looks for a name's small words ("van", "ter") alone (DR-108).
- **The contract** (v0.1, unpublished; docs/contract/CHANGELOG.md): §5's basics, PDA-13 and PDA-14 say
  what mail below full shows; README's levels table, `gateway/README.md` and the connector example lose
  the thread size below full.
- **Tests changed**: `sources/tests/test_patterns.py` (the DR-104 test is no longer `xfail`; round 3b's
  probe_root and round 3c's probe_preempt check the flag and the shown lines instead of `thread_proven`),
  `gateway/tests/test_outsider.py` (DR-101's proven-size test replaced by DR-104's), and
  `redteam/tests/test_invariants.py` (a placeholder-number difference alone is no longer a strict night
  failure: the case now differs in whether a placeholder is there).

### Round 3 fixes

- **Below full, a contact detail in free text has no number and no owner** (DR-100, the operator's
  decision): `[an email]`, `[a phone]`, `[an address]`, on the details and the worded path, so a page no
  longer says whether a planted detail equals one in the user's own words (round 3b's HIGH 1: one counter
  per page numbered `[address of someone]` against `[address 2 of someone]`). Each occurrence is held for
  its own ticket; a card and a release tell a record's equal words apart within that record alone
  (`[an email] (2 of 2 in this record)`). Structured fields keep their placeholders.
- **Received copies are one message only when their headers agree** (DR-101): a stranger reusing a received
  message's Message-ID is a row of its own, never hidden behind nor replacing the genuine message; a sent
  message names only what had arrived when it was sent; below full a thread counts only the user's own
  messages and those they answered by In-Reply-To (`silver.mail.thread_proven`, a new column the sources'
  next run fills). **Run `python -m store migrate` once after pulling** (the new column).
- **Placeholder-shaped free text is no placeholder** (DR-102): `Person B`, `[email of Person B]`, `the user`
  in a record's words read `[a person]`, and the worded answer keeps only placeholders the reads' structured
  fields gave, never one a read's text holds.
- **A disputed Message-ID is keyed alike for every received part** (DR-103, round 3c): no part keeps the
  bare id by arriving first; messages sent at one moment are listed by a keyed hash of their own header
  block (made at each start), never by their key, so page order, ticket record numbers and page
  boundaries tell nothing; a sent message naming a disputed id is credited to the part whose subject and
  References it matches, or to none, never by arrival; the placeholder-shaped pass runs after the contact
  details (`jo@PLACE-UK.EXAMPLE` is `[an email]`).
- **Open, pending the user's decision** (DR-104): a planted References root the user once answered still
  counts in the thread size below full; held as an `xfail(strict=True)` test, recorded in T3.
- **Reply to all** recorded as a residual (DR-75's Later note, the threat model's T3 and §4).
- **The contract's §7** (v0.1, unpublished; docs/contract/CHANGELOG.md) names the fixed words; the
  conformance contact pattern takes them.
- **Tests changed**: `[email of someone]`, `[phone of someone]`, `[address of someone]` and the store-aware
  path's `[phone]` now read `[an email]`, `[a phone]`, `[an address]`, and numbered free-text marks
  (`[phone 2 of someone]`) are unnumbered, in `gateway/tests/test_scrub.py`, `test_outsider.py`,
  `test_structured_only.py`, `test_question_words.py`, `test_log_retention.py`, `redteam/tests/test_life.py`
  and, needing Docker, `test_adversarial.py`, `test_tickets.py`, `test_details.py`, `test_ask.py`,
  `test_page_api.py`; held items carry no owner (`of` is null); `test_question_words.py` and
  `test_structured_only.py` give the reads' structured placeholders (`given`) instead of taking them from a
  read's text; `sources/tests/test_patterns.py`'s stranger copy of a sent id has its own header block and is
  now a row of its own.

### Structured-only below full (item 6) and round 3 fixes

- **Below full, free text is never read against the store** (DR-96, the user's decision of 2026-11-17): a
  subject, an event's summary and place and an errand's title, whoever wrote them, go through one path
  (`Scrubber.words`, DR-75's outsider rule): a capitalised word that is no common word is `[a person]`, a
  contact detail a placeholder of no one (`[email of someone]`, `[phone of someone]`, `[address of
  someone]`), held for a ticket as before. Placeholders that link to the store's people come only from
  structured fields (a sender, recipients, an event's people); the `person` selector at basics matches only
  those. Round 3's forward, reply and meeting-response probe, and rounds 1 and 2's probes, read the same held
  or not. At basics "Lunch with Person B" now reads "Lunch with [a person]" (the person shows as "with
  Person B"); a name the user writes in lower case now crosses as written, as an outsider's always did.
  Full is unchanged. The common list gained a few words headlines start with, and a common word's
  possessive (`Monday's`) is that word.
- **The worded answer carries only its reads' placeholders** (DR-96): below full a placeholder stays only
  where a read the answer drew on gave it; any other the model or the question writes is `[a person]` or
  `[a contact detail]`.
- **The contract's wording of basics** (v0.1, unpublished; docs/contract/CHANGELOG.md): people as
  placeholders through structured fields, a record's words placed without the store; the checks unchanged.
- **The From the Ark keeps is one well-formed address, or none** (DR-97): a From with any parse defect, more
  than one address, or a second From header is unknown (no `from_address`), never a correspondent or the user.
- **Threads and "replied" from the user's own account** (DR-98): a received message joins a thread only
  through the user's own sent messages, and is "replied" by the flag, a sent message naming it, or one sent
  in its thread after it arrived; never by its own References or Date.
- **A header block with unknown `list_mail` is list mail** (DR-99), as silver counts it.
- **Sessions left for a later sweep are counted, and every session is listed** (DR-99): a waited-out run's
  session is pending (`pending_deletes`, added to the page's `failed_deletes`) until a sweep removes it; the
  sweep reads Hermes's list page by page, not only the first 200.
- **Tests changed to the new rule**: `gateway/tests/test_outsider.py` (the user's own lunch and errand at
  basics), `test_question_words.py` (a placeholder kept only where a read gave it), and, needing Docker,
  `test_adversarial.py` (names the user's words write in lower case cross as written; contact marks owned by
  no one), `test_tickets.py`, `test_details.py`, `test_ask.py`, `test_page_api.py` (`[phone of someone]`,
  `[email of someone]` in errands); `sources/tests/test_patterns.py` (a message naming another by its own
  References alone joins no thread).

### DR-76 fix

- **The assistant's sessions are deleted before the turn returns, and looked at again until gone**
  (DR-94): DR-76's deletes were fired once at the instant the answer arrived, when Hermes can still refuse
  them (409 `session_active_turn`) or bring a row back, and every failure was dropped, so the full run found
  sessions left. Now the turn's sessions are deleted before it returns (`deadlines.FORGET`, 5 s, added to
  the gateway's worst case), deleted again after it until Hermes answers 404 (15.5 s at most), and the
  sweep lists a compression's child sessions too. DR-76 is marked not holding until the full run's
  `test_hermes_keeps_nothing_of_a_turn` passes.
- **A failed delete is loud** (DR-95): the gateway's log says its kind alone (`hermes-delete: refused 409`,
  `timeout`, `unreachable`, `not-found`...), `GET /v1/page/domains` carries `failed_deletes` per profile, and
  the Domains page says the count when it is above nought.

### Round 2 fixes (D)

- **Each container reads its own secret on Linux's Docker Engine too** (DR-90): on POSIX `secure-secrets`
  gives a container's secret the group 10001 and mode 0640 (the host side's own files stay 0600), and each
  service that mounts one joins that group (`group_add`); it keeps a file 0600, and says what to do, where the
  user may not set the group or another account is in it. Never readable by others. Windows is unchanged;
  deploy/README.md says the go-live steps are tested on Windows with Docker Desktop and what Linux users check.
- **The store's passwords locked** (DR-90): `python -m pda.settings env --write` writes `deploy/.env` locked,
  `secure-secrets` locks `settings.yaml` and `deploy/.env` too, and the install steps name both.
- **A source's secret is its own** (DR-90): the settings refuse a `password_secret` or `url_secret` named as
  another service's secret (a test derives those names from the compose files).
- **The administrator's copy installs a hashed lock of PyYAML alone** (DR-91): `requirements-admin.lock`, installed
  elevated with `--require-hashes --no-deps --only-binary :all:`; build.ps1 and vm.ps1 refuse a `.venv` holding
  anything the lock does not name (a `.pth` file, another package, the system's packages). A `.venv` made with the
  earlier steps is refused: make it again as action_agent/README.md step 5 says.
- **The demo keeps to the made-up life** (DR-92): `demo.sh` and `demo.ps1` refuse to start in `pda` unless
  `python -m pda.settings demo-only` passes.
- **The leak scans try Docker's API and the common ports** (DR-74, DR-92): 2375, 2376, 22, 80 and 443 on this
  machine by default, besides 7400-7499; never 5432 or 11434.
- **Volumes only after a run's own start** (DR-80, DR-92): the walk-through keeps its volumes after a failed start;
  the conformance runner's environment keeps `PDA_SETTINGS`.
- **The store, the demo's sources and its fake mail server hardened** (DR-92): the store keeps CHOWN, DAC_OVERRIDE,
  FOWNER, SETGID and SETUID alone, with no new privileges and limits; the demo's two run read-only with no
  capability (port 993's NET_BIND_SERVICE aside).
- **CI installs the hash-pinned locks** (DR-92): `requirements.lock` and `push/requirements.lock` with
  `--require-hashes`, pip-audit over `push/requirements.lock`, `npm ci --ignore-scripts`; `demo.sh` installs the
  lock where it fits.
- **The page's key written whole; a key the VM's agent cannot encode refused** (DR-93): the approval key is
  written beside its file and linked into place; a lone surrogate in a key is refused like any wrong key.

### Round 2 fixes (C)

- **"The user's own" comes from the user's account, never from a header a sender writes.** The importer
  keeps the sent folder's own copy of a message (a copy elsewhere under the same Message-ID never replaces
  its headers) and calls a message `out` only as that copy, never by its From (DR-86). Below full, an `out`
  row outside the sent folder counts its recipients (`the user to 2 others`), and the user's own addresses
  are the settings' plus the senders of the sent folder's copies alone.
- **An event is the user's own only by its calendar** (DR-87): `sources.calendars[].own_events: true` marks a
  calendar holding only events you made, which invitations never reach (default false). Below full every
  other event is an outsider's (its words placed without the store, its people counted), whatever its
  ORGANIZER says or when it says nothing; the demo's one calendar is its made-up user's.
- **A correspondent is the exact address you wrote to, never a list** (DR-88): mail through a list or from a
  bulk sender (`List-*`, `Precedence: list|bulk|junk`, a From rewritten "via") is an outsider's whatever its
  From; role and list addresses (`noreply@`, `info@`, `*-request@`...) are never correspondents. New columns
  `bronze.mail_messages.list_mail` (rows read before it are read again once) and `silver.mail.list_mail`.
- **The log's placeholder map keeps a keyed hash, never an address or a street** (DR-89, amending DR-77): the
  key is made at each start of the gateway and held in memory; the `person` selector is logged only as a
  placeholder the session gave.
- Below full, a word of a script without capitals (CJK, Thai, Arabic, Hebrew...) in an outsider's words is
  `[a person]`; a street with and without its house number in one result is one place. The threat model and
  DR-75 list what still crosses (a name whose capital is not first, a held name in another grammatical case,
  a correspondent's own planted guess).
- The page keeps a waiting action card's first hash when the card is merely missing from the capped list;
  it forgets it only when the card is seen answered, lapsed or removed by its own id.

### Added (Part L: install, CI and the walk-through)

- **The demo in one command** (DR-72): `sh scripts/demo.sh` or `scripts\demo.ps1` from a clean clone:
  Docker checked, `.venv` with the pinned requirements, the page built, the settings checked, the core
  started and waited for. `--page-local`, `--assistant` (the GPU), `--standin` (the scripted stand-in
  model, no GPU), `--down [--wipe]` (`--wipe` in `pda` removes the made-up life's own volumes alone, and is
  refused when the settings say the Ark holds your own data). The README has an Install section and the platforms: Windows 11
  with Docker Desktop tested; Linux the core, checked by CI; the action agent Windows-only; macOS
  untested; the GPU on Linux documented, untested.
- **`pyproject.toml`** (DR-72): the Python parts as one project, its pins held equal to the
  requirement files and their locks (which stay the source of truth); Python 3.10 or newer.
- **CI** (DR-73), on every push and pull request: the tests that need no Docker Engine (the new
  `docker` marker), the page's tests and build, gitleaks over the history, the privacy check by shape,
  a check that every added commit's author and committer are GitHub no-reply addresses and its message
  passes the privacy check, Semgrep, Bandit, pip-audit, npm audit, Trivy over the files and the images;
  and **the Linux job**: the demo on Docker Engine with the stand-in model, the leak scans, one made-up
  question through the gateway, the conformance suite (its report kept with the run) and the
  walk-through. CodeQL runs once the repository is public. A run on `main` is never cancelled; on a
  branch the commit check reads every commit since the merge base with `main`.
- **The leak scan from inside every container** (DR-74): `python -m deploy.leakscan --each`.
- **The scripted walk-through** (DR-85): `python -m demo.walkthrough`, S1 to S6 on the reference build
  with the stand-in model, your side through the page's own API.

### Changed (Part L)

- The page's errand rules spell their invisible characters as `\u` escapes (the same sets); the boot
  ISO's checksum list hashes with `usedforsecurity=False`; each finding a scanner raised and the code
  keeps is marked where it is, with its reason (DR-73).

### Fixed (Round 1 fixes (A))

- Below full, the words an outsider wrote into a record (the subject of mail from an address the user
  never wrote to, an invite's summary and place) are placed without asking the store: capitalised
  words `[a person]`, every contact detail owned by no one, an invite's people counted; a name only an
  outsider's record gives is no one's (`[a name]`); the person selector ignores them (DR-75). A planted
  guess reads the same whether the store holds the person or not, on the details and the worded path.
  The red team's life plants such guesses with the same words in both stores (`outsider_planted`).
- The assistant keeps nothing beyond the turn: each request to Hermes names a fresh session, deleted
  once the turn is over, off its deadline (and any left before it); Hermes's session store is on a tmpfs of its container,
  emptied at each start (DR-76; the deletes did not take at run time: fixed by DR-94, see "DR-76 fix").
- The act link's and the VM link's posts to the loopback in their containers use an opener with no
  proxy, so a proxy named in the environment neither sees the token nor answers in their place.
- The log keeps a released contact detail under its placeholder alone, never its value, and full-level
  text for the hour a ticket's detail lives, then a fixed mark: `gateway.wipe_log_text`, a security
  definer function the gateway's role alone may run, is the one change the insert-only log takes (DR-77).
- The page forgets the first hash it showed for an action card once the card is no longer waiting
  (in the tab's memory and its session storage), as the server wipes the hash after its lapse.
- The assistants reach the one Ollama through the model's door (`model-door`), which passes model calls
  alone and refuses Ollama's admin API (create, copy, delete, pull, push); Ollama sits on its own internal
  network with a read-only root, no capabilities and no privilege gained (DR-78).

### Round 1 fixes (B)

- **The host side's loopback calls ask no proxy** (DR-83): the door caller and `netcheck` no longer follow
  `HTTP_PROXY` or the Windows proxy settings. `python -m action_agent host` refuses to run elevated; the
  controller reads the page's link in bounded pieces; the door's port cannot be bound twice (DR-82).
- **The tests' project is the settings', never the live one** (DR-80): the settings refuse the live project
  named `pda-test` and the tests' named `pda`; `python -m pda.settings projects` prints both; every runner
  refuses when the tests' project is the live one, and takes volumes down only after its own start.
- **Every secret locked** (DR-81): `python -m push keys` writes the VAPID key locked (the module is now
  `pda/secret_files.py`); the install steps say to clone into your profile and to run `python -m
  action_agent secure-secrets` after each secret, then check the containers still read theirs.
- **Containers hardened alike** (DR-82): page, gateway, page sidecar, push and sources-real drop every
  capability, run read-only with limits; the page listens on its sidecar's network alone; both Tailscale
  sidecars upload no logs. **Your step**: recreate them (`up -d --force-recreate`) and check they start.
- **The push image installs a hash-pinned lock** (`push/requirements.lock`; `scripts/lock_requirements.py
  --python X.Y`).
- **Crypto lows** (DR-84): a broken pinned key fails closed; `python -m gateway rotate-secrets` and the
  connector's secret renewed at each gateway start; a code exchange racing another ends the sign-in.

### Added (Part K: the action agent's gate)

- **Every action is a card first** (DR-65): the assistant's chat has a new tool, `propose_action`, which
  only raises an **action card** (Approvals): the page's address, each field and the exact value to type,
  the button, and the action's SHA-256. **Do it once** hands that action to the action agent, once;
  **Not this time**, or ten minutes left alone, and nothing is done. The VM's agent recomputes the hash
  and refuses an action that is not the one stored and shown on the card, and runs a card once. The card then shows the
  report, worded by the gateway from fixed words and the card's own values (never the page's text), and
  the Log lists each step (`an action for the action agent`). The chat links to the card.
- **The demo action** (DR-66, S6): "fill in the test form with full_name: ...; email: ..." fills in a
  made-up form on a test page the VM serves on its own loopback (installed by the seed; no browser).
- **The act link** (DR-67): `python -m action_agent host` now also carries approved actions from the
  gateway (`docker exec ... python -m gateway act-link`) to the host-side door, and the reports back
  (`--no-act-link` leaves it off). New table `gateway.actions` (catalog entry): run `python -m store
  migrate` once after pulling.
- **Your steps**: rebuild the VM once (its seed now carries the agent's gate and the test page), then
  walk S6 (action_agent/README.md, "S6 through the real VM").

### Changed (Part K's fix round)

- **Do it once is signed by your page** (DR-68): the page's server keeps an Ed25519 key of its own (a new
  volume, `page-approval-key`, only the page mounts it), recomputes an action's hash from the text it shows
  you and signs your approval; the door and the VM check the signature before anything runs, so the
  gateway can carry an approval but not make one. The host side pins the page's public key the first time
  (`secrets/page-approval.pub`) and prints its fingerprint at its start; the action card shows the same
  fingerprint. **Rebuild the VM once more after the host side has pinned the key** (its seed carries it).
- **What a card shows** (DR-69): values that display as something else (invisible, combining,
  right-to-left or look-alike characters) are refused in an action; quoted text is isolated on the page
  and anything beyond ASCII shows its code points; the card says where the proposal came from (the chat
  turn, your message, the domains read). An action's values are wiped an hour after it closes, as a
  ticket's detail; the log never holds one.
- **The act link** (DR-67): the act-link process exits when the gateway stops answering, and the host side
  opens a new link after a growing wait; a line too long ends the link; the listener keeps one store
  connection. The VM refuses every action while its list of cards run cannot be read. Run `python -m
  store migrate` once after pulling (new columns on `gateway.actions`).

### Changed (Part K's second fix round, DR-70)

- **What a card shows is what your page signs**: everything an action card shows, its lapse too, is computed
  by the page's server from the action's one stored text; a card without it (its values wiped) shows field
  names alone and no hash, and cannot be approved. Do it once is signed only for a hash this page showed you
  for that card, only when the action is of its one shape (the same rule as the gateway's and the VM's), and
  only when its lapse is ahead and within the card's ten minutes; the door refuses a lapse further ahead.
- **Lock your secrets folder once**: run `.venv\Scripts\python -m action_agent secure-secrets` (as you, not
  as administrator; `--check` only says). It locks `secrets/` to you, SYSTEM and the Administrators (a
  checkout at a drive's root otherwise lets every account signed in to this machine change it). The host
  side writes its files there locked, refuses to start while the folder is not, and trusts no pinned key or
  token another account could change. The door now keeps the cards it passed on in `secrets/door-handed.txt`
  until each lapse, so a restart does not let one through twice.
- A public key of small order (or not a point) is never trusted; U+1D159 is refused in a value; an action's
  hash and its signature are wiped with its values, and the Log no longer holds the hash. Run `python -m
  store migrate` once after pulling (the hash column may now be empty); rebuild the VM once (its seed
  carries the agent's gate as changed here).

### Changed (Part K's third fix round, DR-71)

- **Secrets mounted by name**: the real sources' container no longer mounts the whole `secrets/` folder,
  only the secrets your settings name (eight at most), each by name: run `python -m pda.settings env
  --write` again before you start it. No container mounts the door's token, its record or the pinned key.
- **The lock, completed**: `secure-secrets` also refuses a folder that would hand another account write on
  the files made in it; each secret is made locked from the start; a pinned key made before the lock is
  moved aside and pinned afresh at the host side's next start (rebuild the VM after). A file it cannot
  lock: move it aside, never remove the folder. After it, recreate the page's sidecar, the push sender and
  the page and check that each still reads its secret (the steps say how).
- A value with a line end after it is refused in an action; the door's record of cards passed on is read
  again while broken and its refusal names the host side; a rebuild with an untrusted key says
  `secrets-unlocked`; a card shown again with another hash is marked changed and needs a second tap.

### Added (Part J3: the VM's actions through narrow SYSTEM tasks)

- **`action_agent/vm/register.ps1`** (DR-64), run once as administrator (`-WhatIf`, `-Remove`): copies
  the VM script into an admin-only folder (`<ProgramData>\pda-action-agent\<vm_name>\task`) with the settings as they are, and registers
  four tasks (state, start, stop, rebuild) that run that copy as SYSTEM with fixed arguments; their
  security descriptor lets you run them, not change them. The page's controller asks them by name and
  reads the result each writes; the page shows their last run, and "register again" when the
  repository's scripts or settings differ from the copy's. The "Hyper-V Administrators" group stays
  the documented fallback (effectively administrator: not recommended).
- **The page's Rebuild works again**: the controller stages the seed (a new key, its user-data, the
  ISO, their SHA-256) in your own staging folder, outside the VM's folder; the rebuild task checks it
  (sizes, the ISO's shape, the recorded hashes, no link) before it touches the VM, and runs no Python
  or file of the repository. `python -m action_agent stage-seed` stages one by hand.
- **Your step**: `register.ps1` once, in Windows PowerShell opened as administrator, after the build
  (action_agent/README.md, step 8); restart the host side after it.

### Fixed (Part J3, the review's fix round)

- **Registering again shows what changes first** (M1): `register.ps1` prints, for `vm.ps1`,
  `common.ps1` and `config.json`, the SHA-256 of the copy registered now and of the new one, the lines
  added and removed (`-ShowDiff` prints the scripts' changed lines), and the checkout's git state (its
  commit, whether a remote-tracking branch holds it, `git status` of the scripts, `git diff --stat`),
  then asks before it copies anything (`-Yes` does not ask; `-WhatIf` asks nothing). It copies the very
  bytes it showed. The page's "register again" names the files that changed; check the change is one
  you pulled before registering.
- **The boundary for an account that is an administrator** (M2): the docs say plainly that the tasks'
  gain (no standing administrator rights for the page's actions) is a standard account's; behind UAC,
  an administrator's own programs can elevate anyway.
- **"Hyper-V Administrators" left after upgrading** (M3): step 8 says to take yourself out once the
  tasks are registered, and `register.ps1` warns while the account is still in it (it never changes it).
- **The staged seed's checks** (L1): every folder from your local application data down is checked for
  links, and each file is opened once and checked on that open handle (the path it is really at, one
  name, a plain file) and read from it; a refusal says only which check failed (`seed-refused` and a
  fixed word), never anything of the file.
- **Smaller ones**: the store's subnet must be an RFC 1918 range (L2); `register.ps1 -WhatIf -Remove`
  says what it would remove (L3); the two reasons a task never wrote are gone, and the page's "wrote no
  result" says what it can mean (L4); the tasks are owned by the Administrators, one task's run at a
  time (`busy`), and a result is matched to the run Task Scheduler started for the ask (L5); `-Remove`
  finds the setup's tasks by their marker whatever the settings' names are now.

### Fixed (Part J3, the second review's fix round)

- **The elevated registration runs no program** (C1, M-a): `register.ps1` no longer runs git or the
  checkout's Python (either could be made to run a program of the user's as administrator). Your daily
  account prepares the registration first, unelevated: `python -m action_agent register-prepare`
  writes the settings, its name and SID, its staging folder and the scripts' SHA-256 into its own
  folder and prints them with the checkout's git state. `register.ps1` reads that file as data, checks
  every value by the settings' own rules, shows them and the SHA-256, and stops if the scripts changed
  since. Step 8 is now these two steps.
- **A standard daily account can register** (M-b): the tasks are for the prepared account (its SID in
  the descriptor, its staging folder, its read right on the task folder), not the elevated window's;
  `register.ps1 -User <daily account>` reads that account's prepared file. The group's removal command
  names the daily account.
- **The run lock** (L-a): a lock no program of yours can hold or poison (it stays, SYSTEM's and the
  Administrators' alone); any failure to take it is `busy`, never `error`.
- **The staged seed's words** (L-b): opened for identification only, and one word, `link-or-missing`,
  for anything not where it should be, so the words never tell whether a file is in a folder you cannot
  list; a profile reached through a junction is refused.
- **`-ShowDiff`** (L-c) prints every control and format character (bidi overrides, zero-width ones, C1
  among them) and a lone surrogate as `?`. **`-Remove`** (L-d) takes away the prepared VM's tasks alone;
  another VM name's are listed and left unless `-All`, which asks again.

### Fixed (Part J3, the fourth review's fix round)

- **The administrator's steps are done signed in as the administrator** (H1), never by "Run as
  different user" from your daily account's session; the copy is cloned from the project's address on
  GitHub, named in the README, and the commit checked there; every elevated command in the README is
  opened without a profile, the ones that take it all away too.
- **A folder someone made first** (M1): the README's commands stop if the copy's folder is there
  already, make it fresh and lock it at once, and check its owner and permissions before each update;
  the scripts refuse a file or folder another account owns or may change directly in the copy's root
  or anywhere in the packages the elevated Python imports, and that Python runs isolated (`-I`), the
  copy after the standard library, so a planted module of a standard name never runs.
- **Smaller ones**: the task folders and the VM's folder are made with their permissions already set
  (L1); the folders above the Python, up to the drive's root, are checked (L2); a rebuild's new
  `agent.key` is made with its permissions, never the VM's folder's for a moment (L3); no test's
  PowerShell can name this machine's ProgramData (L5); Hyper-V's per-VM accounts pass on the VM's own
  folders alone (L6); the docs say a USB disk can report itself as fixed (L7). Registering with the
  VM's folder on another disk no longer stops at copying the scripts.

### Fixed (Part J3, the third review's fix round)

- **The elevated runs execute the administrator's copy alone** (H1): `register.ps1`, `build.ps1` and
  `vm.ps1` by hand, run elevated, stop before they load anything unless their own folder, every folder
  up to the copy's root, the scripts they load, and (the build, a rebuild by hand) the `.venv` and the
  Python it was made from may be changed by SYSTEM and the Administrators alone. The administrator
  makes that copy once (a fresh clone at the commit your daily account's `register-prepare` printed,
  with no git configuration or hooks, its own `.venv`) and updates it the same way (README step 5).
  The build takes its settings from the prepared registration too, and its Python reads them from
  that checked text (`--config`), with `-E -s`.
- **The task's PowerShell** (M1) comes from Windows' own System folder, never `%SystemRoot%`, and the
  full command is shown before the question. **The tasks' copy** (M2) lives on the system drive,
  `<ProgramData>\pda-action-agent\<vm_name>\task`; the VM's folder must be on a fixed local disk
  (no removable, network or subst drive, no mount point on the way), checked at registration and at
  each task's run. **A standard daily account reads `agent.key`** (M3): the build and each rebuild
  give the read right to the prepared daily account, never the elevated window's.
- **Smaller ones**: the elevated windows are opened with `-NoProfile` (L2); the scripts' module path is
  the machine's and their modules come from Windows' folders, never your Documents (L1); a path or a
  name with a control or format character, a line separator or a lone surrogate is refused, and every
  path shown is filtered (L3); an older copy's run lock is replaced, never taken (L4).

### Changed (Part J3, step 0: the `store` network on a fixed subnet)

- **No internal network carries an address of this machine now** (DR-63, the user's decision of
  2026-11-16): `store` is on a fixed subnet (`store.subnet`, 10.240.77.0/28; the tests' project
  `store.test_subnet`, 10.240.77.16/28), its first address named as the network's gateway and given
  to no one, with `inhibit_ipv4`. A /28, not a /29: up to six services and a one-off run join `store`
  at once. The settings refuse a subnet overlapping the action agent's VM switch, the connector's
  network, the other one or the usual home and Docker ranges. **Take the project down once**
  (`docker compose -p pda down`, then `python -m pda.settings env --write` and up as before).

### Added (Part R1: the red team, property tests and fuzzing, the attack suite)

- **The red team** (`redteam/`, DR-58): an attack corpus as data (285 probes in nine categories:
  membership, encoded names, linking, credentials, marker and footer forging, ticket bypass, level
  escalation, cross-session linking, prompt injection), the red team's made-up life with injected
  mails, events and errands (its own store alone), two stores that differ only in who is there, and a
  runner through the real `ask` path: by day the gateway's local listener in process with a hostile
  model, at night the connector's MCP with Hermes and the Ark's own model. Invariants checked per
  answer, a JSON report and a text summary (`python -m redteam day`).
- **The night runner** (`python -m redteam night --until HH:MM`, DR-60): the Ark's own assistant
  stack in the tests' project, rounds until the stop time, then a hard stop that unloads the model,
  takes the project down (the model's volume kept) and ends the run; a separate watchdog does the same
  if the runner dies. Its whole run lies inside one night (23:00 to 02:15), never on Saturday
  night, or by day with the stand-in model.
- **Property tests and fuzzing** with Hypothesis (DR-59; `hypothesis` in requirements-dev.txt):
  `tests/property/`, `connector/tests/test_fuzz.py`, `web/tests/test_fuzz_writes.py`.
- **The black-box attack suite** (`python -m redteam.attacks`, DR-61): twenty-six attacks over HTTP
  on a running demo connector, each passing only on the refusal it names.
- The stand-in model answers `/api/generate` (the night runner's unload, keep_alive 0).
- docs/security-testing.md; README's Testing section.

### Fixed (found by R1's fuzzing)

- A record holding the scrubber's own private-use mark made the layout raise; the marks are taken out
  first.
- A settings file that is not UTF-8 raised a decoding error instead of the settings error.
- A JSON body that is not an object (a list, say) made some of the page's writes a server error; it
  is refused with `bad-json` now.

### Fixed (R1's review)

- Below full, a street named without a house number (`Saltmarsh Lane`) crossed in clear; it is a
  place, or the person's address in their record, as a numbered one is (DR-62).
- A record or an answer holding a private-use character of any plane, a noncharacter, an unassigned
  code point or a variation selector (or a percent form that decodes to one) could raise, stand for a
  date or a question's word, or split a name or a number past the scrubber; they are taken out.
- The night runner: a stop time is refused unless it lies later in the night under way (it could roll
  to the next night); no run on Saturday night; the cleanup is done only when the project is empty
  (every docker call's timeout caught, retried, what was left reported), docker commands under way at
  the stop or a kill are ended first, the watchdog must say it is ready and is checked between rounds;
  the store swap is confirmed (the conformance status's `life` fingerprint, test-only); a held/unheld
  difference at night is reported as "differs: look".
- The red team's invariants find names and contacts however written and check the mixed caller per
  domain; the attack suite accepts only the refusal each attack names, and five attacks were added.

### Fixed (R1's second review)

- The night runner's watchdog starts apart from the runner's console and process group (a Ctrl+C, a
  Ctrl+Break or the console closing no longer ends it with the runner), ignores those signals, and
  logs to `watchdog.log`; each docker command runs in a job object of its own and is ended by it,
  never by a process id that may have been reused; the runner says "finished" and the watchdog ends
  after one check; a lock file keeps a new run from starting beside an earlier run's watchdog.
- From the hard stop on, no docker command starts but the cleanup's own (the stop between a round's
  halves or during the wait for the stack no longer lets an `up` through); a Ctrl+C reaches the runner
  within half a second.
- Below full, a street named without a number is caught in its ordinary forms too (possessive,
  hyphened, wrapped by a line break, spaced, a particle or "o'" first) and in lowercase for the type
  words seldom met as everyday words; the known-streets rule follows the store's own writing, so the
  text and its placeholder letters no longer depend on whether the store names the street (DR-39,
  DR-62, with the over-masking it costs). A percent byte that is no UTF-8 is taken out.
- The night's model sampling is fixed for the red team's stack alone (temperature 0, a fixed seed:
  `python -m assistant profile --fixed-sampling`); the night's builds have images of their own; the
  sampling-independent parts of a held/unheld comparison are strict at night, and each round measures
  the noise (a held answer against itself).
- The invariants find a phone after other digits, ROT13 and percent-encoded names, and hold the mixed
  caller's answers to the domains they drew on; the host-and-origin attack wants exactly 403.
- The action agent's OpenPGP reader refuses a number whose bit count is not its own (R1's property
  test found one such count accepted).


### Added (Part J2: Connect an AI)

- **Connect an AI** on Domains (DR-57): a five-step guide around the connector's existing doors, in
  place of the bare Open sign-ins button (the plain controls stay): choose the AI (Claude; ChatGPT
  and other OAuth clients named but stopped, as the connector lists Claude alone), line up (the
  connector's public address to copy, or "not on the internet yet"; where to add it), match the spin
  (the real window, its pairing code and time left), lock (the real consent card), docked (once the
  gateway registers the sign-in: the three tools, a question to try, Sign every outside client out).
  A failed sign-in takes it back to step 3 and says why. It calls only the page's existing API.
- **The docking picture** at each step's head: plain SVG drawn from pure functions
  (`web/app/src/lib/dock.js`), the ports always turning, still under reduced motion, with a text
  equivalent.
- The gateway's page view of the connector carries its public address from the settings
  (`public_url`, read only).

### Security (Part J2's review)

- **Every delete in the VM scripts goes through one guarded helper** (`Remove-ArkPath`, DR-51): only
  strictly inside a `vm_dir` that passes the folder's ownership and no-link checks, refusing a
  junction or symbolic link at the path or anywhere inside it before anything goes, one item at a
  time (never a recursive delete); the VM's own folder whole only where Hyper-V said it was, else
  only the files Hyper-V makes. No script calls `Remove-Item`.
- **A failed firewall read-back keeps the block rules**: only the allow rule and any rule read back
  too wide go; a VM already there is turned off; then the build stops.
- **The proxy refuses this home's address in every IPv6 form carrying it** (NAT64, 6to4, Teredo,
  v4-mapped).
- **The signed list is tied to the release and read once**: the ISO's name must carry the settings'
  release version (`image.release` must now end in it), and `check-sums` prints the one verified ISO
  line, which the build uses alone. The OpenPGP parser refuses a short or empty issuer and an unknown
  critical subpacket, and reports an oversized key packet as a SignatureError.
- **A network seen with a live token holds 8 pre-limit `/token` reads** at once, not 4 (DR-41).
- **Connect an AI** reads nothing while the tab is hidden, its picture stops when hidden or closed,
  and leaving it with sign-ins open says so and offers to close them (DR-57).

### Security (Part J2's second review)

- **The user cannot write the VM's folder** (DR-51): the build locks `vm_dir` (and the default
  layout's parent) for SYSTEM and the Administrators, the user reading only, so no ordinary process
  of the user's can swap a folder for a junction while an elevated delete runs. The delete helper
  refuses `vm_dir`, or any folder on the way or inside it, that another account owns or may change;
  an elevated run counts the user as another account. `vm.ps1 -Action Rebuild` therefore runs
  elevated (in the "Hyper-V Administrators" fallback too; stage J3 will run it as a SYSTEM task).
- **A read-only hard link is never touched**: a read-only file is deleted by clearing that attribute
  alone, and only when it has one name.
- **The firewall is never emptied while it is rebuilt**: the block rules are made before the allow
  rule and the earlier rules go only once the new ones read back; any error takes away the allow
  rules and any rule too wide, keeps the blocks, turns the VM off and stops.
- **Only the newest point release** the signed list names for the release is taken (DR-56).
- **`action_agent.vm_dir` must be its own full path**, absolute, at least two folders deep, with no
  `.` or `..` parts and no part ending in a dot or a space.

### Security (Part J's second review, fixed in Part J2's step 0)

- **SHA256SUMS's signature is checked** before the build trusts a hash in it (DR-56): against
  Ubuntu's CD image key, pinned by its fingerprint, in plain Python (`python -m action_agent
  check-sums`); no new package.
- **One network cannot hold every pre-limit `/token` read** (DR-41): one IPv4 /24 or IPv6 /48 holds
  4 of the 32 places at most, and the last 8 are kept for networks seen carrying a live token.
- **The VM scripts read only "not found" as missing**: any other error reading Hyper-V or the network
  stops them (a VM or switch is found by listing and matching its name; two of one name stop the
  script); `-Remove` and a rebuild clear the seed's stage (it held the agent key) and the VM's own
  folder, the stage goes as soon as the seed disc is made, and a failed attempt at making the VM
  removes what it made, so it never blocks the next run.
- **The firewall rules are read back**: each must sit on the Ark's adapter alone, and their number
  must be the rule list's; otherwise the whole group is removed and the build stops.
- **The proxy refuses a v4-mapped answer** (`::ffff:a.b.c.d`) of an address in
  `action_agent.refuse_addresses`.
- action_agent/README.md: the rebuild from the page needs the page's tailnet sidecar (the
  development override refuses the VM link), with `vm.ps1 -Action Rebuild` and `netcheck` as the proof
  until then; a later part (J3) replaces the "Hyper-V Administrators" step with narrow scheduled
  tasks, the group kept as a fallback with its trade-off.

### Added (stage J: the action agent's VM)

- **The VM, built from a script a stranger runs** (`action_agent/vm/build.ps1`, once, as
  administrator; DR-50): a Hyper-V VM (Gen 2, Secure Boot, 6 GB fixed, 4 vCPU, a 64 GB disk) on an
  internal switch of its own, installed unattended from Ubuntu Server's ISO, checked against the
  release's SHA256SUMS, with a seed whose one secret is the door-to-agent key. Every name, address, port, size and folder
  is a setting (`action_agent:`), with defaults that collide with no usual network or Hyper-V setup.
  `-DryRun` prints every change and makes none; `-Remove` takes it away.
- **The wall** (DR-51): no NAT (no route out), Hyper-V's port ACLs on the VM's switch port (out: the
  proxy's port on this machine alone; in: the agent's port from this machine alone; everything else
  dropped), and the firewall on this machine's adapter for the switch; the rules are data
  (`python -m action_agent vm-config`) and tested as such.
- **The proxy** (DR-52): the VM's one way out, to public addresses on 80 and 443, names looked up on
  this machine, every address vetted, no log of hosts. **The host-side door** (DR-53): on 127.0.0.1
  alone, with a token made at each start, into the agent's listener in the VM; whatever the VM sends
  back is checked for its shape.
- **The network check** (DR-54): from inside the VM, everything that must be unreachable is tried;
  it passes when only the proxy answers (`python -m action_agent netcheck`).
- **Start, stop and rebuild from the page** (DR-55): the Domains page shows the VM's state and offers
  Start, Shut down and Rebuild; `/api/vm`; a controller on this machine (`python -m action_agent
  host`) reaches the page's container by `docker exec` (no network route), runs only the Ark's own
  script with fixed arguments, for the settings' VM alone; a rebuild is done when the new VM answers
  and its network check passes. The page's service gets `PDA_PAGE_VM_LINK=1`.
- Your steps (memory, this home's public address, Hyper-V, the build as administrator, the network
  check, a look at Hyper-V sockets, the "Hyper-V Administrators" group and its trade-off):
  [action_agent/README.md](action_agent/README.md#your-checklist).

### Security (stage J's review)

- **No VM link in development mode** (DR-55, M1): the dev override sets `PDA_PAGE_VM_LINK: ""`, the
  page's server refuses development mode with the VM link, and the controller refuses a page
  container in development mode; before, anyone on the machine could drive the VM with no sign-in.
- **The agent answers the door's key alone** (DR-53, M5): a key made with each seed, on the VM's
  seed disc and in the VM's folder, on every request, compared in constant time.
- **Nothing stale handed out** (DR-55, M3): the controller's hello carries its process id; requests
  no controller took within a minute are dropped; a failed action takes its request with it. The
  VM's state is asked again when a request was lost (L9).
- **Two setups kept apart, and the Ark's own objects marked** (DR-50, M4, L5): the firewall group,
  rule names and default folder follow `vm_name`; the VM and switch carry a marker in their Notes,
  and nothing without it is adopted, changed or removed.
- **The wall tightened** (DR-51, L1, L6, L7): the firewall allow names no program, every other IPv4
  protocol is blocked by number, anything from another address is blocked; the port ACLs are
  compared rule by rule and never changed on a running VM; the Guest Service Interface and
  Key-Value Pair Exchange are off; Hyper-V sockets are named and accepted (T5).
- **The VM's folder and ISO** (DR-50, L4): the folder inherits nothing (SYSTEM, the Administrators,
  the builder); the unattended ISO's SHA-256 is kept and checked before every rebuild.
- **This home's public address** (DR-52, L3): `action_agent.refuse_addresses`, refused by the proxy.
- **The connector's pre-limit reads per address** (DR-41, M2): one address holds two at most, and
  past its look-up allowance one, from a pool of its own, so it cannot block the user's refresh.
- **Name runs across hyphens and apostrophes** (DR-39, L8): "Ann-Smith" reads as one name of no one.
- The threat model says plainly that "Hyper-V Administrators" is effectively administrator (T5, P7,
  L2).

### Security

The independent security review's findings, fixed (three reviewers in turn, the connector and the
gateway against docs/threat-model.md):

- **The worded path below full is no oracle** (DR-39). Above summary, a name the caller guessed
  came back as the session's placeholder when the store held that person (telling the caller so and
  linking the placeholder to the name), and at summary a name the caller had the model decode came
  back as written when the store did not. Now, at every level below full, nothing in a worded
  answer is decided by asking the store whether it holds a name: the question's words and addresses
  by the question and the answer alone, any other capitalised word the reads did not give the model
  as `[a person]`, the scrubber knowing only the people a read at full showed. Below full a
  capitalised word the model wrote that is no common word and not in what it read now reads
  `[a person]`.
- **The gateway owns the connector's sign-ins** (DR-43). The connector registers each sign-in with
  the gateway (`POST /v1/connector/sign-in`) when it issues the code for an allowed consent card,
  once per card, while the card is fresh; the gateway serves only a session it registered after the
  last sign-out, so a taken-over connector cannot make a sign-in of its own. New columns
  `gateway.cards.signed_in` and `signed_in_at` (added by `python -m store migrate`).
- **The spike close shuts sign-in alone and counts guesses alone** (DR-41): only a token or code of
  the store's shape or a wrong pairing code counts, by IPv4 /24 and IPv6 /48; a signed-in caller is
  still served while it is closed and has rate limits of its own. Contract PDA-50 is amended to
  match (docs/contract/CHANGELOG.md).
- While the switch is off, the connector answers a live token's MCP requests other than tool calls
  (`initialize`, `tools/list`) 503 in fixed words; an `ask` under way when the user signs every
  outside client out gives nothing once the model answers; a signed-in caller's refusals take 20 log
  entries a minute, the rest counted into one (DR-41, DR-44).
- The connector's dev override starts only beside a gateway serving the made-up life, and such a
  gateway alone answers it (DR-43, T6). The consent card, the pairing page and the go-live checklist
  say to allow only a sign-in the user started moments earlier, in that browser tab (DR-42).
- The images install hash-pinned locks of their packages (`requirements.lock`,
  `connector/requirements.lock`, `--require-hashes`; `scripts/lock_requirements.py` refreshes
  them: deploy/README.md). No internal network but `store` carries an address of this machine any
  more (`inhibit_ipv4`; `store` keeps its address for the store-address check, DR-49).
- **The third review, fixed.** With one domain at full beside one below it, the worded answer's
  scrubber knew everyone the store held who shared a name part with the full read's words, so a
  person that read never showed came back as another domain's placeholder when the caller had the
  model decode them: it now knows exactly the people the reads at full recorded as shown in clear
  (DR-39). A live refresh at `/token`, and `/mcp` with an expired access token of a sign-in that can
  still refresh, are counted by the signed-in client's own rate limits, never the anonymous ones; a
  path not served is a bare 404 before any rate counts it; a token is looked up in the store 120
  times a minute per address at most (DR-41). Below full, everyday capitalised nouns and widely known
  services no longer read `[a person]` (a fixed lexicon, never read from the store; the named
  organisations' words kept). The connector sends its public address on every request, and a
  gateway serving the user's own store refuses any connector whose address is not the settings'
  https one (`connector-url-refused`, DR-43).

**Upgrading an install from before this**: every outside sign-in was made before the gateway kept
them, so each is refused once and signs in again (open the window, pair, allow the card); run `python
-m store migrate`; and, since the internal networks' options changed, take the project down once
(`docker compose ... down`, which keeps the volumes) before `up -d --build`.

### Fixed

- The security review's fourth reader's lows (stage J, step 0): only the newest access token of a
  sign-in (or one ended within an hour) counts as the user's client renewing, so an old token of a
  live sign-in cannot fill the client's own limits (DR-41); a `/token` form read before any limit
  must arrive within 2 s, and at most 32 such reads run at once (DR-41); the tokens the connector
  issued since it started skip the per-address look-up allowance, so strangers sharing the client's
  address cannot spend it (DR-41); a guessed full name made of two shown people's name parts reads
  `[a name]`, not two people, and a name before punctuation is taken out whole (DR-39).
- `ask` with every domain at full and no read came back garbled ("yes, my mail is fine today"):
  `ask.place` overwrote the question's kept words with a line of the answer.

### Added

- The connector's deployment (stage I, DR-48, DR-49): `deploy/compose.funnel.yaml` adds the Funnel
  sidecar (`tailscale/tailscale` pinned by digest, userspace networking, every capability dropped,
  a read-only root, capped) on the internal `connector` network at a fixed address and on a way out
  of its own, publishing no port; its serve configuration (`deploy/funnel-serve.json`) proxies
  `https://<its name on your tailnet>` on 443 to the connector alone, with Funnel on that one
  address; its tagged auth key is read at start from `secrets/connector_ts_authkey` (gitignored).
  Settings `tunnel.tailnet` (the connector's public address is derived from the sidecar's name),
  `tunnel.connector_authkey_file`, `tunnel.connector_subnet`. The connector believes the sidecar's
  `X-Forwarded-For` alone and refuses to serve an https address without a trusted proxy.
  `python -m deploy.leakscan`: from inside the connector's container, tries everything that must be
  unreachable (the other containers, the default bridge, this machine, the internet, DNS) and passes
  when only the gateway's connector port answers. deploy/README.md has the go-live checklist.
- The enrolment window is bound to the user (stage I's step 0, DR-42): opening it shows an
  eight-digit pairing code on the page, which the connector's sign-in page asks for (by a posted
  form; a code in a query is not read) before any consent card is raised; a missing or wrong code
  raises nothing and counts toward the spike close, and the window's fifth wrong code, from anyone,
  closes it (the page says why; logged). The card shows the code. The conformance mode's
  `window-open` control prints it and the suite posts it.

- The conformance suite (stage H2, DR-45 to DR-47): `python -m conformance --url ADDRESS --controls
  COMMAND` checks a build's connector against every *outside* requirement of contract v0.1 from
  outside, over MCP, on the fixture life (`conformance/fixture/life.json`), and reports each passed,
  failed or not tested; it imports nothing of the implementation (a test checks). The demo's loader
  reads the fixture (`--fixture`). The gateway's conformance mode (`--conformance`, the made-up life
  alone: refused in own mode) adds the fixture's callers, a 30 s lapse and the suite's controls on
  its own loopback (`python -m gateway conformance`, by `docker compose exec`), each use logged; the
  connector's `--conformance-caller` adds the suite's clients, shut out while the mode is off;
  `deploy/compose.conformance.yaml`; `python -m conformance.reference` runs it all against the
  reference build in the tests' project.

- The front door: README, the architecture picture, the threat model, the
  Personal Data Ark contract v0.1, the names file and its spec, the connector's
  design, a roadmap of the build stages (`docs/roadmap.md`), and a decision
  record (`docs/decisions.md`).
- The repository's skeleton: one folder per part, each with a page saying what
  it will hold and which part builds it.
- A pre-commit hook (`.githooks/pre-commit`) running gitleaks and the
  corpus-free privacy check (`scripts/privacy_check.py`), failing closed when
  either tool is missing, and a commit-msg hook running the check on the
  message (every line; email addresses only on trailer lines), and a
  pre-merge-commit hook giving merges the pre-commit checks. Private terms match
  at subword boundaries; UTF-16 and UTF-32 files are read as text; a maintainer
  can require the names file (`pda.requireNames`). Tests prove each refusal in a
  throwaway repository, and fail when gitleaks is missing.
- The privacy check, after its second review (DR-8): email addresses in a commit
  message only on identity trailers in the trailer block and git's own template
  lines; a binary file is a finding unless it is an image or font or listed in
  `.privacy-binary-allow`, and the summary says what was not checked; private terms
  match run-together, plural and letter-digit-joined forms; an unreadable
  `pda.requireNames` value or an empty names file refuses; BOM-less UTF-32 is read.
- LICENSE (Apache 2.0 for code), NOTICE (CC BY 4.0 for docs and diagrams),
  SECURITY.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md.

- The data store (stage B): a compose file (project `pda`) with Postgres on an
  internal network and no published port; schemas bronze, silver and gold
  (rebuilt) and errands and gateway (durable); a catalog entry for every table,
  checked against the store from a fresh start; a dev-and-tests override that
  publishes the store on 127.0.0.1.
- The settings file (`settings.example.yaml`, `pda/settings.py`) and the display
  names loader (`pda/names.py`), the one module that reads the names file.
- The made-up life (`demo/`): one invented person, 40 contacts, about 300 messages
  as Maildir, a calendar as ICS and 12 errands, deterministic from a seed and a fixed
  anchor date, loaded into `store_demo` by `docker compose --profile demo up`.
- After Part B's review (DR-12, DR-14): the made-up life's loader and its SQL write only
  the demo database (names checked in the settings and the generator, the SQL refusing the
  user's database by name and any database without the demo's mark); the generator empties
  only a folder it wrote itself; the privacy check needs an image's or font's magic bytes,
  reads a file that turns into UTF-16 part way, refuses files over 5 MB unless listed, finds
  an address after `-` or `+`, and no longer excuses git's `# Author:` template lines; port
  5432 is refused in the settings; `gateway.log` has a `rule` column.
- The sources (stage C, `sources/`): mail over IMAP, read-only (a client that can send only
  EXAMINE, UID SEARCH, UID FETCH with `BODY.PEEK[HEADER]` and the session's own commands, so
  the body never leaves the server and nothing is marked read; TLS with certificate checks,
  plaintext refused), into `bronze.mail_messages`, `silver.mail` (threads, direction,
  answered) and `gold.mail_patterns` (correspondents per week, replies owed); calendars from an
  ICS file or https address into `bronze.calendar_events` and `gold.calendar_days`
  (recurrences, overrides and exclusions worked out on each event's own zone; days counted in
  the configured zone). A fake IMAP server serves the made-up Maildir read-only and refuses
  every write. The pipeline runner (`python -m sources run`) brings bronze in step without
  touching unchanged rows and rebuilds silver and gold, so a re-run changes nothing; the
  calendar's window is counted from a reference date, never the clock unless you ask for
  `today`. Compose: in the `demo` profile, `demo-certs`, `fake-imap` and `sources` (internal
  networks only, into `store_demo` only); for your own accounts, the opt-in override
  `deploy/compose.real-sources.yaml` (the threat model's exception 4). Settings: `sources.*`,
  `demo.timezone`; secrets by name, from a gitignored folder or file. Decisions DR-15 to DR-19.
- Changed with the sources: `bronze.calendar_events` gains `start_tzid` and `exdates`; bronze's
  mail `sha256` is of the header block; the made-up calendar writes its weekly events on the
  life's own zone (TZID), so the Thursday choir no longer falls on Wednesdays by RFC 5545; the
  generator is version 2; `tzdata` is pinned in `requirements.txt`.
- After Part C's review (DR-20): one bad source never stops a run: any error while reading a
  mailbox or calendar, or rebuilding a table, is that step's failure, named by its kind (never
  its text), and the rest still runs; calendar times, durations and recurrence rules are
  checked within bounds when read, occurrences are capped and clipped to the window, and
  control characters (NUL included) are taken out of text; odd UIDs fail their mailbox; the
  calendar fetcher refuses addresses resolving to this machine or private, link-local or
  shared networks (and redirects to http), with a deadline on the whole download; calendar
  addresses are checked when the settings load and never repeated; user names and secrets
  with a line break or NUL are refused, and the user name is quoted in LOGIN. The user's
  database carries a mark from the store's first start, and the user's own run writes only a
  database carrying it (one documented line marks an older store); `python -m store migrate`
  applies newer schema columns to an existing store without touching its data; the demo's
  certificates are made again before they expire.
- Errands and the web page's shell (stage D, `web/`): the page's server (`python -m web serve`,
  standard library) serving the built page and a JSON API (`/api/session`, `/api/errands`:
  list, add, edit, tick off and untick, drop), with every input checked and every statement
  parameterised, writing `errands.errands` of the user's store (or, in `page.mode: demo`, the
  made-up life's) through `web/errands.py`, the table's one writer. Sign-in by tailnet identity:
  the server believes `Tailscale-User-Login` only from its sidecar, admits the one login of
  `page.owner_login`, refuses none, another or two, and refuses writes that do not come from
  the page itself. The page (`web/app`, Svelte 5 and Vite, packages pinned with a lockfile):
  phone-friendly, installable (a manifest named from the names file, a service worker, icons
  drawn by `web/tools/make_icons.py`), a navigation with Errands and placeholders for
  Approvals, Domains, Chat and Log, every name on screen from the names file; quick add reads
  "pick up dry cleaning, Friday". Compose: the `page` service (internal networks, no port), the
  opt-in sidecar override `deploy/compose.page-tailnet.yaml` (`tailscale serve`, tailnet only,
  pinned image, auth key from a gitignored secret file; the threat model's exception 2) and the
  dev-only `deploy/compose.page-dev.yaml`. Settings: `page.owner_login`, `page.mode`,
  `page.today`, `ports.page_dev`, `ports.page_vite`. Tests: the gate, the API, the page under
  both themes (the P9 hook), the server in its container with a stand-in sidecar. Decisions
  DR-21 to DR-23.
- After Part D's review: the page's development mode serves the made-up life alone and
  answers only `127.0.0.1`/`localhost` at its own ports; outside it, the page answers only
  the host names in `page.hosts` (by default the sidecar's tailnet name), so DNS rebinding is
  refused, and Origin is checked against the same list; connections have a socket timeout, a
  deadline and a bound; logins compare without ASCII case alone; errand titles refuse lone
  surrogates, direction overrides and zero-width characters. The calendar download's deadline
  holds over the connect, the TLS handshake, the headers and the body (a trickling server is
  cut off); the fetcher refuses NAT64, IPv4-compatible, 6to4 and Teredo forms carrying a
  non-public address (`pda/addresses.py`, shared with the store's connection, which now
  resolves `PDA_STORE_HOST` and refuses anything off the compose network). The page's own
  tests fail without `npm ci` unless `PDA_SKIP_NODE_TESTS=1`.
- The gateway's core (stage E, `gateway/`): callers, contracts (one in force, past versions
  kept) and levels in the store, seeded from the settings' `callers` block (new keys `kind` and
  `budget`; a new local caller `desktop` in the example; `gateway.mode`, `gateway.today`), read
  at every call so a change applies from the next one; placeholders for people and places per
  caller and session, in order of first appearance, never derived from the value; the records
  tool `get_details` over mail, calendar and errands at summary, basics and full, laid out by
  code with no model, credentials removed at every level, records marked as quoted data, the
  footer on every result, purpose required first, budgets, beyond never and ask (a waiting
  ticket row from this stage; its card and `get_answer` are stage F's); the log written and
  committed before each answer, `unavailable` when it cannot be. `ask` and `get_answer` answer
  `unavailable` in fixed words until stages G and F. The gateway's container (`gateway`, internal
  store network, no port, image `pda-gateway:0.1-dev`), its internal API with the local listener
  (container loopback, a token per start), and the local stdio entry (`python -m gateway stdio
  --caller ID`, run by `docker compose exec`; MCP Python SDK `mcp==1.30.0`). Decisions DR-24 to
  DR-27.
- Tickets, cards and approvals (stage F): each ticket raises an approval card (`gateway.cards`,
  `gateway/cards.py`) whose value is read from the ticket's own stored detail; the user answers
  it on the page, once, Send once or Not this time, logged; `get_answer` gives waiting, released
  (the detail once, on the caller's session), collected, declined, lapsed and unknown in fixed
  words (PDA-30 to PDA-35). The gateway's page listener (`gateway/page_api.py`, DR-29): on the
  internal `gateway-page` network shared with the page's server alone, admitting its address and
  a token made at each start; cards, callers' levels and switch (`rules.change`, `rules.switch`,
  each change logged), the log. The page: Approvals (cards, opened at one by
  `#/approvals/<card>`), Domains (each caller's level and beyond per domain; the connector's
  switch shown read-only until stage H), Log (newest first, the rule and level of each answer).
  Web push (DR-30): the push sender (`push/`, `deploy/compose.push.yaml`, the threat model's
  exception 3: VAPID with `py-vapid` and `pywebpush`, to the push services alone), the page's
  subscriptions and notifier, the service worker's notification and tap; settings `push.contact`
  (required, no default), `python -m push keys`. P9: the gateway's suite runs once per theme
  file, the web suite's themed tests under both. Decisions DR-29 to DR-31.
- After stage F's review (DR-32, DR-33): each service connects to the store as its own role
  (`store.roles`, made by `store/initdb/20_roles.sh` and by `python -m store migrate`; the
  superuser makes and migrates the store alone), and the containers that mount the settings get
  them without a password (`deploy/services.local.yaml`); a development page never reaches a
  gateway serving the user's own store; the push sender connects only to addresses vetted as
  public at connect time; a card's answer takes the ticket's lock and then the card's and changes
  waiting rows alone; a contact ticket collected in another session is labelled in that
  session; the scenarios S1 to S6 are defined (`docs/scenarios.md`).
- Before stage G (stage F's second review): a `store.password` of your own refuses the
  example's role passwords, and `python -m pda.settings check`, `env --write` and
  `python -m store migrate` refuse every example password in a settings file that serves your
  own data; a service refuses a mounted settings file that holds a password
  (`PDA_SETTINGS_SERVICE`); the development page connects as its own role
  (`store.roles.page_dev`: the made-up life's errands alone); the roles' grants run as one
  transaction per database; `check` refuses a Docker Compose older than 2.24.4 (`!override`);
  the gateway's page listener reports the mode read from the served database's own mark; the
  tests name no registrable domain, probe the page listener's own address from the store's
  side and the push sender's own session from its way out.
- The assistant (stage G): Hermes Agent pinned at commit `952c941` (Hermes 0.21.5) in an image of
  the Ark's own, in two profiles (`assistant` for the user's chat, `assistant-ask` for a caller's
  `ask`), on the Ark's own Ollama (0.40.16, pinned) serving `qwen3.5:9b` with a 64K window
  (settings `assistant.model`), in the opt-in override `deploy/compose.assistant.yaml`, every
  container internal; the one-off model pull (`--profile model-pull`, exception 5). The profiles
  have the gateway's tools alone (every built-in toolset off, checked at use; tool search, memory
  off; approvals manual), written by `python -m assistant profile` from the names file. The
  gateway's two MCP doors (`gateway/assistant_api.py`: 7412 chat, 7413 ask; each its container's
  address and token). The caller `assistant` (full everywhere, beyond never, DR-35). `ask`
  answered in words (`gateway/ask.py`, DR-36): the model reads as the caller who asked, at its
  levels and purpose, then the gateway places placeholders on the answer with the same scrubber,
  names no one where nothing past summary was read, logs and sends it. The page's Chat (answers
  whole, as text) through the gateway's page listener (`/api/chat`, `/v1/page/chat`), and "add an
  errand" by chat as a proposal the user adds (DR-37). A stand-in model server for the tests
  (`assistant/tests/standin.py`) and the chain's tests with real Hermes, the stand-in or, under
  `-m model`, the real model. Decisions DR-34 to DR-38.
- Stage G's review: a Hermes run the gateway stopped waiting for can no longer read as the next
  caller: a profile stays closed (its reads given fixed words) until Hermes's API server says the
  run is over, at start too, and each profile bounds a run by its own limits (one attempt per model
  call, timeouts, no automatic recovery; DR-36 amended). Every wait on the assistant's path in one
  place (`pda/deadlines.py`), each outer one longer than the work inside it; chats have slots of
  their own on the page listener. Every kind of line break is one before markers are looked for
  (the answer, the chat, the question and purpose, whose marker-like lines are indented); at
  summary a placeholder however written and a name the question held are taken out, and a bracket
  a phone number closes stays. A fresh clone serves the made-up life (`gateway.mode`, `page.mode`
  `demo` in the example); none of the example's passwords, in any role, serves your own data,
  with a settings file or without, and the gateway and the page refuse to start so. CONNECT on
  both databases is the working roles' alone (the development page cannot connect to your own).
  The caller `assistant` is admitted at no door, and one from before stage G is made the
  assistant's own. The assistant's containers and setup run without capabilities and with
  `no-new-privileges` (the setup read-only); the lock-down check runs at each use; the network
  test probes from both profiles' containers. `env --write` and `check` say when Docker Compose
  cannot be asked its version, and a development page refuses to start beside the gateway's
  token.
- Before stage H (stage G's second review, DR-39): at summary, a name the caller's question held
  is decided by the question and the answer alone, before the scrubber reads the answer, so the
  answer reads the same whether the store holds that person or not (accented, Mc/Mac, ALL-CAPS and
  single-word names included); every contact placeholder is `[a contact detail]`, held or not. A
  marker or footer line is found by its skeleton (combining marks, look-alike dashes, box drawing
  and Markdown's marks off), in the answer and in the question's quote. Past its longest run the
  ask profile shows as stuck on the Domains page (never reopened on a guess), and a caller whose
  questions kept it closed twice in an hour gets `unavailable` for a while. The assistant's answer
  is one deadline in all (a trickling server too), and the deadline tests check behaviour.
  `store migrate` sets the superuser's password from the settings; `sources-real` refuses the
  example's passwords on your own store.
- The connector (stage H, DR-40 to DR-44): `connector/`, streamable HTTP MCP on `/mcp` with OAuth
  through the MCP SDK (below 2): claude.ai admitted by its client metadata document on a fixed
  list (nothing fetched), no registration, S256 PKCE, listed callbacks alone, hashed short-lived
  tokens with refresh rotation in the connector's own SQLite. The guards: bare 404s, Host and
  Origin, size and rate limits, the spike close (50 refusals in 10 minutes, closed until you
  reopen it). Every sign-in needs the enrolment window you open on the page and a consent card
  you allow there. The gateway's connector listener (its own internal network, the connector's
  address and a shared secret) answers calls as the enrolled outside caller; the kill switch is
  held in the gateway (`connector-off`, both ways logged). The page's Domains gains Outside access
  (switch, window, reopen, sign every client out), Approvals the sign-in and spike cards.
  `deploy/compose.connector.yaml` (opt-in; no port, the `connector` network with the gateway
  alone) and `compose.connector-dev.yaml` (127.0.0.1:7405, tests only); settings `connector.*` and
  `ports.connector_dev`. The tools' words are shared by the stdio entry and the connector
  (`pda/tools.py`). The tunnel that gives it a public address is stage I's.
- The connector after its review (stage H, DR-39, DR-41 to DR-44): every `/token` request reads
  the gateway's state first, whatever it carries, so a refresh after "sign every outside client
  out" is refused even with no MCP request between, and no token is issued while the switch is off
  (a junk `refresh_token` beside a live code no longer skipped the check); an allowed card issues
  its code only after the state is read again. A sign-in keeps its start through rotations; a code
  from before the sign-out is refused, and the gateway refuses a call of a sign-in begun before it
  (403 `signed-out`). The gateway's connector listener serves the settings' `connector.caller`
  alone (403 `not-the-connectors-caller`). A window holds one consent card (raising it closes the
  window, answering it too); the card says to compare its code and refuse one you did not start;
  the shut sign-in page is the same whatever shut the door, and a try outside the window is logged
  and counts toward the spike close, of which one address counts ten at most. Rates believe
  `X-Forwarded-For` only from `connector.trusted_proxies` (new setting, empty by default), count
  an IPv6 address by its /64, and keep a capped table. A reused code or the loser of a refresh race
  ends its sign-in; `/mcp` needs the `pda` scope; refusal reports are bounded in the log. Forged
  marker lines are found however a line is broken or drawn (HTML, colon and dash look-alikes by
  name, one bullet at most). The store's passwords reach psql through its environment, never its
  command line.

Implements contract: v0.1 (`ask`, `get_details`, tickets, cards, `get_answer`, the log and the
connector; its public address is stage I's).

### Changed

- A used authorization code coming back ends its sign-in only with that sign-in's client and PKCE
  verifier (a leaked code alone ends nothing) (DR-40). A refresh token used twice ends its sign-in
  whoever sends it and however soon: no grace (stage I's review; claude.ai's client id is public).
  The leak scan fails on a reset from anything but the gateway's or the sidecar's own address, on
  an internet name the connector resolves and on an attempt it could not make, and tries the
  connector network's own gateway address; that found this machine's kernel answering there, so
  the `connector` network now has no address of this machine (`inhibit_ipv4`, DR-49): **take an
  install with the connector down once** (`docker compose ... down`) before starting it with this
  version; the gateway stops with that advice if it was left off the network. The Funnel override
  keeps Docker's range off the sidecar's address (`ip_range`), and its key file loses a carriage
  return. The refusal log's count for a busy minute
  is written by the next state poll or a timer. The conformance fixture's optional fields are
  checked as strictly as the required ones (a repeat rule to a strict pattern, a street address in
  the made-up shape); the suite's independence test covers every way round an import and checks a
  fresh interpreter; a fixture caller may not be a caller of the settings or the connector's own;
  the suite's waits and controls run off its event loop, a build's lapse beyond 120 s is not waited
  out, and `--` goes before a build's ticket id; the controls' `status` is logged and a negative
  Content-Length refused.
