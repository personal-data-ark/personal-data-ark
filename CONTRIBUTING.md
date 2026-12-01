# Contributing

Thank you for helping. Personal Data Ark is a reference implementation of the
[Personal Data Ark contract](docs/contract/CONTRACT.md): changes should keep it
readable, small and true to the [threat model](docs/threat-model.md). By taking
part you agree to the [code of conduct](CODE_OF_CONDUCT.md).

## Set up

You need git, Python 3.10 or newer (the hooks alone run on 3.9), and [gitleaks](https://github.com/gitleaks/gitleaks) 8.x
(`winget install Gitleaks.Gitleaks` on Windows, `brew install gitleaks` on macOS,
or a release binary). Then, in your clone:

```sh
git config core.hooksPath .githooks          # turn the hooks on (once per clone)
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt -r requirements-dev.txt -r connector/requirements.txt   # .venv/bin/python on Linux and macOS
(cd web/app && npm ci)                       # the page's packages (Node.js 24.15 or newer, or 22.22)
```

## Running the tests

```sh
.venv/Scripts/python -m pytest tests pda/tests store/tests demo/tests sources/tests web/tests gateway/tests \
    push/tests assistant/tests connector/tests conformance/tests action_agent redteam -q -m "not model"
(cd web/app && npm test)
```

The whole suite takes about a quarter of an hour. Markers pick parts of it:

- `-m "not docker"`: the tests that need no Docker Engine (CI's tests job). A test marked `docker`
  starts the tests' own compose project (`pda-test`, made-up rows alone) and tears it down; without
  Docker it is skipped, saying why. Compose tests build the images once (they download the pinned
  packages); the sources' TLS tests need `sh` and `openssl` (Git for Windows has both).
- `-m model`: the tests with the real model on the GPU, only under the rule in deploy/README.md.
- `windows`: the action agent's VM scripts, run under Windows PowerShell and skipped elsewhere.
- `-m fuzz`, `--hypothesis-profile=fuzz`: the longer fuzzing (docs/security-testing.md).
- `-m browser`: the connector's sign-in driven in real browsers (Chromium and Firefox, by Playwright). Skipped,
  saying why, until you install them: `.venv/Scripts/python -m pip install -r requirements-browser.txt`, then
  `.venv/Scripts/python -m playwright install chromium firefox` (no administrator rights needed).

And the end-to-end runs, each in the `pda-test` project, one at a time: `python -m conformance.reference`
(the conformance suite), `python -m demo.walkthrough` (S1 to S6 with the stand-in model), `python -m
redteam day`. A run refuses to start while `pda-test` has containers.

## CI

`.github/workflows/ci.yml` runs on every push and pull request: the tests above with `-m "not docker
and not model and not browser"`, the sign-in in real browsers (the `browser` job), the page's tests and build, the scanners (gitleaks, the privacy check, the commit check,
Semgrep, Bandit, pip-audit, npm audit, Trivy) and the Linux job (the demo on Docker Engine, the leak
scans from inside every container, a question through the gateway, the conformance suite, the
walk-through). The thresholds, and every finding kept with its reason, are in DR-73 of the
[decision record](docs/decisions.md): a new finding is fixed, or kept with a reason there and a mark
where it is (`# nosec BNNN  # why`, `web/app/audit-allow.json`, `.trivyignore`). **Commits need a
GitHub no-reply email** (`<id>+<login>@users.noreply.github.com`, in GitHub's email settings) as author
and committer. CI's commit check fails on any other in a commit a push or pull request adds (on a branch,
every commit since it left `main`), but it runs **after** the push: the commit is on GitHub by then, and
the check blocks a merge only where it is a required check. To have GitHub refuse such a push before it
lands, turn on GitHub's own "Block command line pushes that expose my email" (Settings, Emails, with "Keep my email addresses private"); set
`git config user.email` to your no-reply address before your first commit here.

`core.hooksPath` makes git run `.githooks/pre-commit`, `.githooks/pre-merge-commit`
and `.githooks/commit-msg` from the repository itself. Open a new shell after
installing gitleaks, so the hook can find it.

## The hooks, and why a commit can be refused

Every commit goes through:

1. **gitleaks** on the staged changes (`gitleaks git --pre-commit --staged --redact`);
2. **the privacy check** on the staged files (`python scripts/privacy_check.py --staged`),
   reading the staged content, not the working copy;
3. **the privacy check** on the commit message (`--message`): every line, git's
   `#` comment lines included (with `-m`, `--cleanup=verbatim` or another
   `core.commentChar` they are committed). Email addresses are allowed in a message
   only on identity trailers in the trailer block: the last paragraph of the message
   (never the subject), every line of it a `Token: value` trailer as
   `git interpret-trailers` reads it, and only on lines `Token: Name <address>` whose
   token is `Co-Authored-By`, `Signed-off-by`, `Reviewed-by`, `Acked-by`, `Tested-by`
   or `Reported-by` (in any case). Anywhere else, a trailer-shaped body line, a
   `Contact:` line and every comment line included, an address is checked as in a
   file. That covers git's own `# Author:` and `# Committer:` template lines (git
   writes them when the author or committer differs from your configured identity):
   the hook is handed the same file whether git wrote that template for an editor or
   `-m` carried a forged copy of it, which git would commit, so the two cannot be
   told apart. If your identity is a real address, commit with `-m` (or `-F`), or
   keep the configured identity equal to the commit's. `git commit -v`
   puts the diff in the message file, removed lines too, so commit without `-v` when
   a commit removes a line the check refuses.

A merge that makes a commit goes through the same: `.githooks/pre-merge-commit` runs
the pre-commit hook's checks on the staged merge result, and git runs the commit-msg
hook on the merge's message. If gitleaks or Python is missing, the commit is
**refused**, with a line saying how to install it: the hooks fail closed. Never
commit with `--no-verify`.

**What the hooks do not see.** `git cherry-pick` and `git rebase` run neither hook,
and a pull request merged on GitHub (a squash's message, its title and body) never
passes through anyone's hooks. CI runs the same checks over every push and pull
request: gitleaks over the whole history, the privacy check over every tracked file, and
the privacy check on each added commit's message and on a pull request's title and body,
by shape alone (CI never holds the private names file). Whoever merges a pull request
with a squash on GitHub still runs `--message FILE` on the squash's message if it differs,
and `python scripts/privacy_check.py --tracked` with the names file on the result.

The privacy check looks for personal data **by shape**, without any list of real
people:

| It refuses | Use instead |
|---|---|
| a real-looking email address, including any GitHub no-reply address and an address on a country domain that is also a file suffix (`.md`, `.sh`, `.py`) | `ada@example.com`, `@example.org`, `@example.net`, or a `.example`, `.invalid`, `.test` or `.localhost` domain |
| a phone number outside the fictional ranges | North American `555-0100` to `555-0199` (`(415) 555-0142`); UK drama numbers, `+44 20 7946 0000` to `+44 20 7946 0999` |
| a public IP address | private ranges, `127.0.0.1`, `100.64.0.0/10`, and the documentation ranges `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`, `2001:db8::/32` |
| a user folder naming a person (`C:\Users\...`, `/home/...`, `/Users/...`, in any case) | `C:\Users\<name>`, `/home/you`, `%USERPROFILE%`, `$HOME` |
| a key or token by its shape (a private key block, cloud and API keys, JWTs) | a placeholder such as `<your-key>`, or build test values at run time |
| a staged `.claude/settings.local*` file, at any depth and in any case (`.claude/settings.local.json`, a `.bak` copy of it) | nothing: that file holds one machine's settings and is never committed |

A file with no NUL byte and no UTF-16 or UTF-32 byte-order mark is read as UTF-8.
Any other file is searched in **every** candidate reading: UTF-8, UTF-16 LE and BE
from byte 0 and from byte 1, and UTF-32 LE and BE from byte 0 to 3. A finding in any
reading counts (it is named with the reading it was found in), so nothing hides in a
part written in another encoding, wherever the switch falls: a short UTF-8 line before
UTF-16 text, a UTF-8 line appended to a UTF-16 file (PowerShell 5.1's `>>` mixes them),
or UTF-8, UTF-16 and UTF-8 again. If the file does not also decode cleanly and wholly
as one UTF-16 or UTF-32 text, with or without a byte-order mark (Windows PowerShell
5.1's `>` writes UTF-16 LE with one), it is **refused** as `file mixes encodings or is
not text`; re-save it as UTF-8. "Cleanly" counts out NULs, control characters other than
tab and line breaks, noncharacters, a byte-order mark after the start, and any UTF-16
character whose two bytes are both ASCII letters or digits (that is UTF-8 read as
UTF-16). **Known limit:** that last rule also refuses most Chinese, Japanese or Korean
text saved as UTF-16; save such a file as UTF-8.

The one exception is an image or font: its suffix is one of `.png`, `.jpg`, `.jpeg`,
`.gif`, `.webp`, `.avif`, `.bmp`, `.ico`, `.woff`, `.woff2`, `.ttf`, `.otf` (not `.pdf`,
which carries text and metadata) **and** it starts with that format's magic bytes (a
text file renamed `notes.png` is refused). Where the tag is short enough for text to
start with it, the header must hold together too: a `.bmp` needs `BM`, a size field
equal to the file's size and a known DIB header size (12, 40, 52, 56, 108 or 124); a
`.ttf` or `.otf` needs its tag (`00 01 00 00`, `OTTO`, `true`, `typ1`, or a `ttcf`
collection) and a table directory of 1 to 64 tables whose records lie inside the file.
Such a file is named in the output (`binary file on the allow list, not checked`), and
the summary then says how many files were not checked instead of "clean". Any other
file that is not one text can pass only if its path is listed, one per line, in the
committed `.privacy-binary-allow` file at the repository's root (in `--staged` mode the
staged copy of that file counts); it is still searched in every reading, and named
(`binary file on the allow list, searched in every reading`). **Known limit:** text inside an
image's or a font's own metadata (a photo's EXIF, a PNG `tEXt` chunk, a font's name
table) is not read, so strip the metadata of an image before committing it. A file
over 5 MB cannot be checked whole, so it is **refused** too, unless its path is listed
in `.privacy-binary-allow` after a review (it is then named as not checked).

**The allow marker.** A line that must keep a pattern on purpose (a public DNS
resolver in a network test, say) can end with a comment holding
`privacy-check: allow`, with a reason. Reviewers read every marker. The marker never
excuses a private term or the local settings file.

**Tests that need a planted value** build it at run time from pieces
(`"dana" + "@" + "mail" + ".com"`), so no real-looking value sits in a committed
file. See `tests/conftest.py`. The hook tests need gitleaks and fail, saying so,
when it is not on PATH; set `PDA_SKIP_GITLEAKS_TESTS=1` to skip them knowingly.

### The private names file (maintainers)

The check reads one more list if the environment variable `PDA_PRIVATE_NAMES` names
a file: plain text, one term per line, `#` comments and blank lines ignored. Keep it
**outside the repository**: it is where a maintainer lists what must never appear
here (their own names, the names of their own systems).

A term matches ignoring case, at subword boundaries: at the start or end of the
text, next to any character that is not a letter or digit (`_` and `-` included),
between a letter and a digit, and at camelCase transitions. So a term `Brindle` is
found in `brindle_pg`, `BrindleClient`, `myBrindle` and `BRINDLE_HOST`, but never
inside a longer lowercase word (`brindled`); a trailing `s` or `es` is allowed
(`Brindles`, `BRINDLES`). A term is cut into pieces at spaces and punctuation, at
letter-digit joins and at camelCase joins, and in the text the pieces may be joined
by any run of non-alphanumerics, a line break included, or by nothing. So a two-word
term `Otter Cove` is found as `Otter-Cove`, `otter_cove`, `OtterCove`, `ottercove`,
`OTTERCOVE`, or `Otter` at the end of one line and `Cove` on the next; `Route 66` as
`Route66`; `R2D2` as `R2-D2` and the other way round; `j.doe` as `jdoe`.

The check says that it read the file and how many terms; it never prints a term,
only `path:line: private term (#n in the names file)`, where `path:line` is where
the match starts and `n` is the line of the names file. If a line is refused for a
private term, reword it. If the variable is unset, the output says the patterns
alone ran; that is the default, for anyone without a names file and for CI.

**The maintainer's setting.** A maintainer who keeps a names file sets, once per
clone:

```sh
git config pda.requireNames true
```

Then the check refuses to run (exit 2, saying why) when `PDA_PRIVATE_NAMES` is not
set, or names a file with no terms, so a shell opened without the variable cannot
commit on the patterns alone. A value git cannot read as true or false (`maybe`) is
refused the same way, set or not.

Run the check yourself:

```sh
python scripts/privacy_check.py --staged          # what the hook runs
python scripts/privacy_check.py --tracked         # every tracked file (what CI runs)
python scripts/privacy_check.py docs README.md    # given files or folders
python scripts/privacy_check.py --message FILE    # a commit message, or a pull request's text
```

### Known limits of the check

The check is a net, not a proof. Reviewers still read every change. It does not
catch:

- **phone numbers written without separators** (`4155550123`): ten bare digits look
  like any other number, so they are not judged;
- **national-format numbers outside North America** (a number written without its
  `+` country code, such as a UK number starting `0`): only North American numbers
  and numbers written with a `+` are judged;
- **a changed check**: the hooks run the working tree's own `scripts/privacy_check.py`
  and gitleaks with the working tree's own configuration (a `.gitleaks.toml`, if one is
  added), so a change to either in the working copy changes what the hook runs.
  Review a change to the check or its configuration as you would a change to the hooks.

## Rules for content

- **Made-up data only**, everywhere: code, tests, fixtures, the demo, docs,
  screenshots and issues. Invented people and places, addresses on the domains
  above, phone numbers in the fictional ranges.
- **Generic terms** in code, logs, the API and docs: data store, source, domain,
  assistant, gateway, caller, contract, level (summary / basics / full),
  placeholder, ticket, approval card, connector, action agent, log; bronze, silver
  and gold for the data store's layers. What the user sees on screen is renamed in
  one file (`names.yaml`, see [docs/names.md](docs/names.md)); code never depends
  on a display name.
- **No absolute paths of your machine**, no host names, ports or accounts of your
  own deployment. Defaults live in the settings file, with example values.
- **Model quality's held-back half stays held back** ([docs/model-quality.md](docs/model-quality.md)):
  tuning a profile, a setting or the scrubber's words reads the tuning half
  (`quality/cases/tuning.yaml`) and its results alone; nobody opens the private
  folder (`quality.private_dir`), and a coding session is never pointed at it. A
  held-back wording found in the tuning half, a profile or the word lists fails
  CI (the lock's tripwires). A case quoted or used in a test, a DR or a fix is a
  tuning-half case, and a review of cases reads the tuning half alone; a report
  that quotes a case is never handed to a later reviewer unless the case is in
  the tuning half (DR-181). The tests' own made-up cases take the reserved
  numbers 900 to 999 (`ask-count-901`), which no author's pool may use, and a
  test fails when a tracked file, a file's name or a commit message names, in
  any spelling, any other case id that is neither in the committed tuning half
  nor retired (`quality/cases/retired-ids.txt`; DR-169, DR-182). The demo's card (`demo/quality/`) is changed only by
  `python -m quality ship CARD`, never by hand; a pull request that changes the
  default model or `HERMES_PIN` marks the shipped card as from an earlier setup
  with `python -m quality ship --earlier`.

## Changes

- One topic per pull request, with tests. Run `pytest` before you push.
- Add a line to [CHANGELOG.md](CHANGELOG.md) under **Unreleased**.
- A change to the contract's meaning is a new contract version: edit
  [docs/contract/CONTRACT.md](docs/contract/CONTRACT.md), bump its version, add an
  entry to [docs/contract/CHANGELOG.md](docs/contract/CHANGELOG.md), and keep the
  requirement numbers (`PDA-n`) stable: a withdrawn requirement keeps its number,
  marked withdrawn.
- A change that touches the connector, the gateway or the action agent's gate says
  in the pull request which threats in the threat model it affects.
- Larger design choices go in [docs/decisions.md](docs/decisions.md).
- The installer's manifests (`pda/install/manifest.py` for the questions, `pda/install/tour.py` for the tour) are
  the install's and the tour's source of truth: a change of a setting, a page or a documented heading changes its
  question or step, with a test. AGENTS.md, `GEMINI.md` and the skill (`.claude/skills/install-ark/`) restate
  neither and carry the manifest's `RULES` word for word (`pda/install/tests/test_guides.py`); a new document
  under `docs/` gets a line in [llms.txt](llms.txt) (`tests/test_llms_txt.py`).

## Licensing of contributions

Code you contribute is under the [Apache License 2.0](LICENSE) (its section 5:
contributions are under the same terms). Documentation and diagrams you contribute
are under CC BY 4.0, as [NOTICE](NOTICE) says.
