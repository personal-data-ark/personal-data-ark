# Decision record

Choices made while building this repository that a reader might otherwise wonder
about. Numbered `DR-n`; a later decision that changes one says so and the old one
stays, marked. Requirements of the contract are numbered `PDA-n` in
[the contract](contract/CONTRACT.md), not here.

## DR-1: The repository's layout

```
README.md  LICENSE  NOTICE  SECURITY.md  CONTRIBUTING.md  CODE_OF_CONDUCT.md  CHANGELOG.md
names.example.yaml              display names and persona: the plain default
names.lighthouse.example.yaml   the same keys: a sample theme
requirements-dev.txt            pinned test dependencies for the repository's own tooling
.githooks/                      pre-commit, pre-merge-commit and commit-msg hooks (core.hooksPath)
scripts/                        repository tooling: privacy_check.py
docs/                           architecture, threat model, connector, names spec, this record
docs/contract/                  the Personal Data Ark contract and its own changelog
conformance/                    the contract's test suite and fixture life; imports nothing below
store/                          schemas (bronze / silver / gold), catalog, pipeline runner
sources/                        mail_imap/, calendar_ics/, errands/
gateway/                        callers, contracts, levels, placeholders, tickets, cards, log, MCP tools
connector/                      remote MCP, OAuth, guards; local stdio MCP
assistant/                      Hermes Agent profile, chat API
action_agent/                   VM build, gate
web/                            the web page
demo/                           made-up life generator, walk-through
deploy/                         compose file, sidecars, push sender, settings example, platform notes
tests/                          the repository's own tooling tests and cross-part tests
```

Refinements to the first sketch of the layout:

- **`scripts/` and `.githooks/`** hold the repository's tooling, apart from the parts.
- **Tests sit with their part** (`gateway/tests/`, `connector/tests/` and so on), so
  a part can be read and run on its own. The top-level `tests/` holds the tooling's
  tests (the hooks, the privacy check) and tests that cross parts.
- **The contract has its own folder**, `docs/contract/`, with its own version and
  changelog, so it can be read, cited and versioned apart from the code.
- **Display names**: `names.example.yaml` (the plain default) and
  `names.lighthouse.example.yaml` (the sample theme) are committed; the user's own
  `names.yaml` is gitignored, since a user's chosen names may be personal.
- Each part's folder holds a short README until its part is built, so the layout
  can be read before the code exists. Sub-folders (such as `sources/mail_imap/`)
  are made by the part that fills them.

## DR-2: Licences

Code under the Apache License 2.0. Documentation and diagrams under CC BY 4.0, so
they can be quoted and adapted with credit; code samples inside the docs may also
be used under Apache 2.0, so they can be pasted into code. NOTICE says so. The code
of conduct adopts the Contributor Covenant 2.1 by reference and link.

## DR-3: The privacy check is corpus-free

`scripts/privacy_check.py` looks for personal data by shape (addresses, phone
numbers, public IP addresses, user folders, key shapes) and holds no list of real
people. What is particular to one maintainer's machine lives in a file outside the
repository, named by `PDA_PRIVATE_NAMES`; the check never prints its path or its
terms, and withholds any match or file path that contains one. A line may keep a
pattern on purpose with `privacy-check: allow`; that marker never excuses a private
term. Standard library only, one script, three modes (staged, tracked, given paths)
plus a commit-message mode. It complements gitleaks, which knows far more secret
formats.

## DR-4: The hooks fail closed, and the message is checked too (amended by DR-7)

A missing gitleaks or Python refuses the commit instead of skipping the check:
a check that silently does not run is worse than none, because it is trusted.
A commit-msg hook runs the privacy check on the message too (every check but email
addresses, which commit trailers carry), since a message is as permanent as a
file. Both are installed with `git config core.hooksPath .githooks`.

## DR-5: The caller's tools are fixed by the contract

The contract names the three MCP tools every Personal Data Ark offers a caller,
`ask`, `get_details` and `get_answer`, and the footer every answer ends with
(status, contract, level, ticket, time). Fixing them is what lets one conformance
suite test any build from outside. A build may offer more tools only if the
contract allows them (v0.1 allows none).

## DR-6: How the conformance suite answers approval cards (open, for the suite's part)

Some outside-visible requirements need a card answered (a ticket released once,
a denied ticket). A caller can never answer a card, by design, so the suite needs
the operator's side. Proposed: a build under test offers a conformance mode with a
test-only way to approve or deny a card by its ticket, off by default and refused
outside that mode. The suite's part settles the details and records them here.

## DR-7: The hooks see merges, every line of a message, and terms inside identifiers (amended by DR-8)

Amends DR-4 after review. The commit-msg hook checks **every line** of a message,
git's comment lines included, since `-m`, `--cleanup=verbatim` or another
`core.commentChar` commits them; email addresses are allowed only on trailer lines
(`Co-Authored-By: Name <address>`), not across the whole message. A
`pre-merge-commit` hook runs the pre-commit checks on a merge. Private terms match at
subword boundaries (`term_pg`, `TermClient`, a two-word term split by `_` or a line
break), never inside a longer lowercase word. UTF-16 and UTF-32 files are read as
text. A maintainer's clone can require the names file (`git config pda.requireNames
true`), while strangers and CI keep the patterns-alone default. What the hooks
cannot see (cherry-pick, rebase, a pull request merged on GitHub) is left to CI,
which will run the same checks; until it exists, the person who merges runs them.
The hook tests fail, rather than skip, when gitleaks is missing.

## DR-8: The check refuses what it cannot read, and reads joined forms of a term (amended by DR-14)

Amends DR-7 after the second review. **Commit messages**: an email address is allowed
only on an identity trailer (`Co-Authored-By`, `Signed-off-by`, `Reviewed-by`,
`Acked-by`, `Tested-by`, `Reported-by`) in the trailer block, the last paragraph of
the message whose every line is a trailer, as `git interpret-trailers` reads it; and
on git's `# Author:`/`# Committer:` lines only inside git's template comment block. A
line's shape anywhere else no longer excuses an address. **Binary files**: a file the
check cannot read is a finding, unless it is an image or font by its suffix or its
path is listed in the committed `.privacy-binary-allow`; such files are named, and the
summary never says "clean" over something it did not check. PDFs are not on the list:
they carry text and metadata. **Joined forms**: a term's pieces (its words, and the
parts either side of a letter-digit join or of `.`, `-`, `_`) may be joined by nothing
in the text, and a trailing `s`/`es` is allowed, while the rule that a term never
matches inside a longer lowercase word stays. **The maintainer's setting**: a
`pda.requireNames` value git cannot read as a boolean, or a names file with no terms
while it is required, refuses (exit 2) instead of falling back to the patterns alone.
BOM-less UTF-32 is recognised by its NUL pattern, as BOM-less UTF-16 was.

## DR-9: Shared code in `pda/`; Python packages; pinned requirements

Refines DR-1. The settings file and the display names are read by every part, so their
loaders live in a small shared package, `pda/` (`settings.py`, `names.py`, tests in
`pda/tests/`). `store/`, `demo/` and `pda/` are Python packages run from the repository's
root (`python -m demo`), and each test folder is a package, so tests of the same name in
two parts never collide. Runtime dependencies are pinned in `requirements.txt`
(`psycopg[binary]`, `PyYAML`), test ones in `requirements-dev.txt`; stage L moves them into
per-part pyproject files. The made-up life's generator uses the standard library alone.

## DR-10: One settings file, and the compose file's defaults mirror it

`settings.yaml` (gitignored) over `settings.example.yaml` (committed), read by
`pda/settings.py`: a key left out takes the example's value; an unknown key or a bad value
stops the start-up naming the key. Compose cannot read YAML, so
`python -m pda.settings env --write` writes the values it needs to `deploy/.env`
(gitignored); without it, the compose file's own defaults apply, and a test keeps them equal
to the example values. The example's store password is a fixed made-up one, marked as the
demo's, so a fresh clone starts with no setup step; the docs say to change it before real
data. Default ports are in 7400-7499.

## DR-11: The dev override and the tests' own project

The default start publishes no port. Development and tests reach the store through an
opt-in override, `deploy/compose.dev.yaml`, publishing it on `127.0.0.1` alone. Docker
does not forward a published port into an `internal: true` network, so the override also
attaches the store to an ordinary network; the threat model and `deploy/README.md` say that
the store then has a route out, and that the override is never for real data. Tests run
the same files under their own project name (`pda-test`) with their own volumes and port,
from nothing (`down -v`) and torn down afterwards; they never touch the `pda` project.

## DR-12: The made-up life's files are the demo's path

The generator writes the mailbox as Maildir folders of RFC 5322 messages and the calendar
as an ICS file, so the sources (stage C) read the demo through the same code as real
accounts (a fake IMAP server for the mail). Its `store_demo.sql` loads the same data's
bronze rows directly, as stage B's stand-in until those sources exist. Rules the fake IMAP
server should keep so its rows match: a message's UID is its 1-based place in its folder's
sorted file names, UIDVALIDITY is 1, INTERNALDATE is the Date header. Maildir's `:` is
written `!`, which Windows file names allow. The life hangs on a fixed anchor date, never
today's: a re-run next week is identical, and a later stage that wants the demo to feel
current shifts the dates at load time, not in the generator. Day and month names are the
generator's own English ones, never the locale's.

**The loader writes only the demo database** (`store_demo`), held three ways. The settings
refuse a demo database equal to the user's own (`store.database`), names that are not plain
lower-case identifiers, and Postgres's own databases; the generator refuses the same, so the
compose path, which reads `PDA_DEMO_DATABASE` and `PDA_STORE_DATABASE` from the environment
with no settings file, refuses them too; `python -m demo load` takes no database but the
settings' demo one and refuses any other `--database` before it writes or connects. The
generated SQL names both databases and, before it truncates anything, refuses unless the
database it runs in is the demo's by name, is not the user's by name, and carries the demo
database's mark: a comment the store's init script puts on the demo database alone when the
volume is first made (the init script also refuses a demo database named like the user's).
So SQL made from stale or mistyped names still cannot replace the user's errands. A store
made before the mark existed gets it with the one `comment on database` statement that
`demo/README.md` gives, run on the demo database only; never `down -v`, which would delete
the `store-data` volume and the user's own database with it (`down -v` is only for the
tests' own project). Known limits: SQL generated before this fix carries none of these
guards, so it must be generated again before it is loaded. And the init script runs once,
so on an existing volume a later change of `store.database` or `store.demo_database`
(names swapped, say) neither renames nor re-marks any database there.

**The output folder** is replaced only when it is the generator's own: its `manifest.json`
carries the generator's schema id and lists every folder and file with its SHA-256, and the
folder holds nothing else, each file unchanged. Only the listed files and folders are then
removed; anything else (a stray `manifest.json`, an added or edited file) is refused before
a file is touched. The manifest is written last, so a run cut short leaves a folder the next
run refuses rather than empties.

## DR-13: The catalog is checked, not yet loaded

The catalog is YAML in `store/catalog/`, one file per group of tables (mail, calendar,
errands, gateway). Every table and view must have an entry and every entry an object,
column for column; a schema decides an entry's lifecycle (bronze, silver and gold are
rebuilt; errands and gateway durable). v0.1 does not load the catalog into the database:
nothing reads it there yet. A later stage that needs it inside (the assistant, say) adds
its tables, with their own entries.

## DR-14: The check trusts no suffix, no first 8 KB, no first 5 MB and no template

Amends DR-8 after Part B's review. **Commit messages**: git's `# Author:`/`# Committer:`
template lines are no longer excused. The commit-msg hook is given the same file whether git
wrote the template for an editor or `-m` carried a forged copy (which git commits, comment
lines and all), so an address is allowed only on an identity trailer in the trailer block; a
maintainer whose identity is a real address commits with `-m`. **Binary files**: an image or
font passes unchecked only when its suffix and its format's magic bytes agree, and for the
short tags text could start with, the header behind them too: a `.bmp` needs `BM`, a size
field equal to the file's size and a known DIB header size; a `.ttf` or `.otf` needs its tag
and a table directory of 1 to 64 tables whose records point inside the file. Text inside an
image's or font's own metadata is a known limit, written in CONTRIBUTING. **Encodings**: no
guess from a sample decides how a file is read. A file with no NUL byte and no UTF-16 or
UTF-32 byte-order mark is read as UTF-8; any other file (but an asset as above) is searched
in every candidate reading (UTF-8; UTF-16 LE and BE from byte 0 and 1; UTF-32 LE and BE from
byte 0 to 3), and a finding in any of them counts, so a UTF-8 part cannot hide behind a UTF-16
one or the other way round, wherever the switch falls. A file that does not also decode
cleanly and wholly as one UTF-16 or UTF-32 text (with or without a mark) is a finding of its
own (`file mixes encodings or is not text`), unless `.privacy-binary-allow` lists it. "Cleanly"
counts out NULs, control characters, noncharacters, a mark after the start, and any UTF-16
character whose two bytes are both ASCII letters or digits (UTF-8 read as UTF-16); that last
rule also refuses most CJK text saved as UTF-16, a known limit (save it as UTF-8).
**Addresses**: an address is found first and judged after, so text joined to its end
(`.com_old`, `.com-x`, `.com.2024`) no longer hides it. **Size**: a file over 5 MB is refused unless `.privacy-binary-allow` names it, rather than
checked at its start. **Addresses**: one right after `-`, `+` or `_` is found. The same review
made the settings refuse port 5432 for every `ports.*` value (the standard Postgres port, very
likely another database on the machine) and added a `rule` column to `gateway.log`.
