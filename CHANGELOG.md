# Changelog

All notable changes to this repository are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) once v0.1 is tagged.

The **Personal Data Ark contract** is versioned apart from the code: its own
changes are in [docs/contract/CHANGELOG.md](docs/contract/CHANGELOG.md). An entry
here names the contract version a code release implements.

## [Unreleased]

### Added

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

Implements contract: v0.1 (no code answers a caller yet).
