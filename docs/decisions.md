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

## DR-15: The mail source reads headers only, through a client that cannot write

The mail source's only connection to a mail server is `sources/mail_imap/client.py`, which
refuses, before sending, every command but CAPABILITY, LOGIN, LIST, EXAMINE, UID SEARCH, UID
FETCH, NOOP and LOGOUT, and every FETCH but two fixed item lists: flags alone, or flags, size,
arrival time and `BODY.PEEK[HEADER]`. A folder whose EXAMINE is not answered `READ-ONLY` is not
read. So the Ark never changes, moves, deletes or marks a message, and the body of a message
never leaves the mail server: v0.1's patterns need only the headers. Bronze's `sha256` is
therefore of the header block (what `BODY[HEADER]` gives), and the made-up life's own bronze
rows were changed to match (generator version 2), so the rows read over IMAP equal the
generator's column for column, which a test holds. TLS is on, with the certificate and host
name checked; plaintext needs `insecure_for_tests`, which only an account built in code can
carry (the settings file has no such key), and only to a loopback address.

## DR-16: The demo reads its mail from a fake IMAP server, over TLS, with its own authority

The demo's mailbox is the generated Maildir, served read-only by `fake-imap`, a standard-library
server in the bare Python image on an internal network of its own, following DR-12's rules
(UID, UIDVALIDITY 1, INTERNALDATE from the Date header, flags from the Maildir flags). It
refuses and records every command that writes and any FETCH without PEEK, so tests can prove
what the client did not send. The demo uses TLS like a real account: `demo-certs` (openssl in
the pinned Python image, no network) makes a demo certificate authority, signs the fake
server's certificate for the name `fake-imap`, and deletes the authority's key; only the demo's
sources container trusts that authority (its CA file). So the plaintext exception stays with
the tests, and the demo runs the same TLS path as a real mailbox. The stage B loader still runs
first and its bronze rows are identical, so the demo's first sources run finds bronze unchanged
and rebuilds silver and gold; `store_demo.sql` is kept as that check.

## DR-17: Time zones are configured, and periods hang on a reference date, not the clock

Days and weeks are counted in one configured IANA zone (`sources.timezone`, UTC in the example;
the demo's `demo.timezone`, `Etc/GMT+7`, the made-up life's fixed offset). ICS times are made
explicit at read time (UTC, a TZID's zone kept in `start_tzid`, a floating time in the
configured zone, an all-day date as midnight UTC), and recurrences are stepped on the event's
own wall clock. The made-up calendar wrote its weekly events in UTC, where RFC 5545 puts an
evening event's BYDAY on the next UTC day (the Thursday choir fell on Wednesdays); the generator
now writes repeating events with the life's TZID and a VTIMEZONE. The calendar's days cover a
window around a **reference date**: the one given, the demo's anchor, `sources.reference_date`,
or the day of the newest message read (the data's own "now"); `today` is accepted only as the
user's explicit choice for their own accounts. So no result depends on the clock: a re-run next
week gives the same rows. `tzdata` is pinned, since Windows ships no zone database.

## DR-18: Bronze is brought in step; silver and gold are rebuilt

"Rebuilt" (DR-13) means rebuilt from the sources, not truncated on every run. Bronze follows
its source row by row: new messages and events added, changed flags or events rewritten,
vanished ones deleted, a renumbered IMAP folder (new UIDVALIDITY) read again, rows of sources
no longer configured deleted; an unchanged row is left alone, `loaded_at` included. That keeps
a large mailbox's runs small (new headers only, then flags) and makes a re-run write nothing.
Silver and gold are derived and small, so they are rebuilt whole from bronze in one transaction
on every run, the same rows for the same bronze. A source that fails keeps its earlier rows and
the run says so. `loaded_at` is the run's time for the user's sources and the anchor's midnight
UTC for the demo (as stage B's rows), the only clock the runner reads.

## DR-19: The sources' image, their schedule, and their one way out

The sources service runs the pipeline runner on an interval (`sources.interval_minutes`) in an
image built from the pinned Python image and `requirements.txt` alone; the code is mounted
read-only, so the image never goes stale against the repository. In the demo it is the
`sources` service of the `demo` profile, on internal networks, writing the demo database only
(by name, never the user's, and only one carrying the demo's mark). The user's own accounts are
read by `sources-real`, defined only in the opt-in override `deploy/compose.real-sources.yaml`:
the base compose file keeps every network internal, and the override adds that one service with
one ordinary network (`sources-egress`), no port, and the user's `settings.yaml` and `secrets/`
folder mounted read-only (never created for them). Secrets are named in the settings and read
from a file per secret (`sources.secrets_dir`, Docker's layout) or a gitignored YAML file;
calendar addresses are secrets too. Messages and errors carry counts and names of secrets,
never a value, a subject or an address.

## DR-20: One source's failure is its own; the user's store carries a mark; stores migrate in place

Part C's review found that one odd calendar or mail server could stop every scheduled run. Now
every step of a run (each mailbox, each calendar, the mail rebuild, the days rebuild) runs in
its own transaction behind one guard: an error of any kind is that step's failure, reported in
the Ark's own words or by the error's kind alone, because an error's text can carry a server's
words, a record's contents or a calendar address's token. Bounds are checked where data enters
(times within the years 1900 to 2200, events and durations of ten years at most, INTERVAL,
COUNT and UNTIL within sane limits), so bad values skip one event at read time instead of
failing later. The calendar fetcher resolves the host itself, refuses non-public addresses and
Docker's names for the host, and connects to the address it checked, so a calendar address (or
its redirect) is not a way into the user's own network.

The user's database now carries a mark of its own (`store.USER_DATABASE_MARK`), put there by the
store's first start beside the demo database's, and the writers of the user's data (the
sources' own run, the page's server) refuse a database without it, as the demo's writers refuse
one without the demo's mark. A store made before the mark gets it from one documented
`comment on database` line. Newer columns reach an existing store through `python -m store
migrate`, which applies the idempotent schema files inside the store's container; the docs
never advise deleting a volume that may hold the user's data.

## DR-21: The page's server reaches the store directly, through one narrow data layer for errands

Errands are the one domain the Ark keeps itself, and the page is where the user keeps them, so
the page's server writes `errands.errands` from stage D on, before the gateway exists (stage E).
It does so directly, as the user's own service on the internal `store` network, through
`web/errands.py`, the only code that writes the table (the made-up life's loader aside, which
writes the demo database alone). A test lists every file that names the table, so a new reader
or writer is added on purpose. The assistant and outside callers never get this route: they
read errands through the gateway's records tool, under the levels, and anything that later adds
an errand for the assistant goes through the gateway too. The server writes one database per
mode: the user's (only when it carries the user's store mark, DR-20) or the made-up life's (only
with the demo's mark, never the user's), and refuses to start otherwise. Once the gateway
exists, the page reads the gateway's own state (cards, levels, the log) through the gateway's
internal API; errands stay on this narrow route unless a later record moves them.

## DR-22: The page's server is the standard library's

The page's server is small (a gate, a JSON API of a few routes, static files) and sits on the
sign-in's boundary, so it is `http.server` with a threading server: no web framework, no new
dependency to pin, review or update, and every header it believes is read in one place
(`web/server.py`). It speaks plain HTTP on the internal network; TLS ends in the sidecar. A
request is refused unless it comes from the sidecar with the owner's login; a write must be JSON
with the page's own header. A later stage that outgrows it (a streaming chat in stage G, say)
may revisit this in its own record.

## DR-23: The page is Svelte, built on this machine, its packages pinned

The page is Svelte 5 built with Vite: small output, no framework runtime to ship, and every
value shown is escaped unless `{@html}` is used, which no component does. The packages are
pinned exactly in `web/app/package.json` and by the committed `package-lock.json`; the built
output (`web/app/dist`) is not committed. The page is built on this machine (`npm ci`, `npm run
build`) rather than in an image, so no container needs a way out to a package registry; the page
server's container mounts the built files read-only. Its tests run in Node with jsdom (no
browser download) against a fake server, and the Python suite runs them once per names theme
with the loader's names (the P9 hook). Every name on screen comes from the names file through
the server; the page's own words (buttons, headings such as "Today") are fixed English, as the
API's are.

