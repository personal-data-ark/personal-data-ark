# The sources

Mail over IMAP (read-only) and calendars from ICS, read into the data store's bronze layer,
and the pipeline runner that turns bronze into clean records (silver) and the shapes the
gateway reads (gold). Built in stage C of the [roadmap](../docs/roadmap.md); errands, the one
domain the Ark owns, come in stage D. The design is in the [README](../README.md) and the
[architecture](../docs/architecture.md); every table and column is in the
[catalog](../store/catalog/).

| Folder or file | What it is |
|---|---|
| `mail_imap/client.py` | the only code that talks to a mail server: read-only, headers only, TLS checked |
| `mail_imap/bronze.py` | a mailbox into `bronze.mail_messages`, incrementally |
| `mail_imap/patterns.py` | `silver.mail` and `gold.mail_patterns` from bronze: threads, replies owed |
| `mail_imap/fake_server.py` | a fake IMAP server over a Maildir, read-only: the demo's mailbox and the tests' |
| `calendar_ics/ics.py`, `recur.py` | an ICS file into `bronze.calendar_events`; recurrence rules worked out |
| `calendar_ics/pipeline.py` | a calendar into bronze; every calendar's days into `gold.calendar_days` |
| `config.py` | the configured mailboxes and calendars, secrets looked up by name |
| `runner.py`, `__main__.py` | the pipeline runner and its commands |

## Run it

```sh
python -m sources run                  # your own sources, once, into your own database
python -m sources run --every 30       # ... every 30 minutes (what the compose services do)
python -m sources run --demo           # the made-up life, into the demo database only
python -m sources checksums [--demo]   # each table's row count and checksum
python -m sources fake-imap --maildir demo/life/mail   # the fake server, on 127.0.0.1:1143
```

On this machine the runner reaches the store through the dev override's port
(`deploy/compose.dev.yaml`; `--test` for the tests' project). Inside compose it reaches the
`store` service on the internal network. **The demo** runs in compose with no setup:

```sh
docker compose -f deploy/compose.yaml --profile demo up -d
```

That makes the demo's certificates (`demo-certs`, no network), starts the fake IMAP server over
TLS on the generated Maildir (`fake-imap`, on the internal `sources` network alone) and the
`sources` service, which reads the mailbox over IMAPS (the certificate checked against the
demo's own authority) and the calendar file, into `store_demo`, every
`sources.interval_minutes`. The stage B loader (`demo-load`) has already put the same bronze
rows there, so the first run finds bronze unchanged and rebuilds silver and gold; a test proves
the same run fills bronze from nothing, row for row equal to the generator's.

**Your own accounts** (never needed for the demo): list them in `settings.yaml` under
`sources.mail` and `sources.calendars` (see [settings.example.yaml](../settings.example.yaml)),
put each password and calendar address in a secret, and start the opt-in override:

```sh
mkdir secrets                                   # gitignored; one file per secret
printf '%s' 'your app password' > secrets/home_mail
docker compose -f deploy/compose.yaml -f deploy/compose.real-sources.yaml up -d
```

Secrets are named in the settings, never written there: a secret is the file
`<sources.secrets_dir>/<name>` (the compose override mounts each secret the settings name there,
by its name, never the folder whole: run `python -m pda.settings env --write` after adding one), or a key of the
YAML file `sources.secrets_file` (for runs on this machine; `secrets.yaml` is gitignored).
Nothing prints or logs a secret, a subject or an address: the runner reports counts.

## What is read, and what is never written

- **Mail**: each configured folder is opened with `EXAMINE` (read-only; a server that does not
  answer `READ-ONLY` is not read), its UIDs listed, and for new messages only the flags, the
  size, the arrival time and `BODY.PEEK[HEADER]`: the header block, with `PEEK`, so nothing is
  marked read and **the body never leaves the mail server**. `client.py` can send CAPABILITY,
  LOGIN, LIST, EXAMINE, UID SEARCH, UID FETCH, NOOP and LOGOUT, and refuses everything else
  before a byte is sent: **never** SELECT, STORE, EXPUNGE, APPEND, COPY, MOVE, CREATE, DELETE,
  RENAME or CLOSE, and no FETCH without PEEK. Tests run a full read against the fake server,
  which refuses and records every write, and prove the client sent none.
- **TLS**: IMAPS (993) with the system's certificate store, or the CA file an account names, and
  the host name checked; TLS 1.2 at least. Plaintext is refused. Only an account built in code
  with `insecure_for_tests` may speak plaintext, and only to a loopback address: the settings
  file has no such key, and only the fake server's tests set it.
- **Calendars**: a file, or an address over https (certificate checked, no redirect away from
  https, 20 MB at most, two minutes at most for the whole download, no proxy from the
  environment). Before connecting, every address the host name resolves to is checked, at each
  redirect too: a private, loopback, link-local, shared (CGNAT) or otherwise non-public address
  is refused, and so are Docker's names for this machine (`host.docker.internal`,
  `gateway.docker.internal`, `host-gateway`), so a calendar address cannot point the sources at
  this machine or its networks. The connection goes to the address that was checked. The address
  is a secret, since calendar links often carry a private token: it is checked when the settings
  are loaded (no space or control character, https, a host), and no message ever repeats it.
  Nothing is ever written back.

## The rules

**Bronze** is brought in step, not replaced: new messages added, changed flags rewritten,
vanished messages deleted (a changed UIDVALIDITY reads the folder again); calendar events
added, changed or deleted one by one. Unchanged rows are left alone, `loaded_at` included, so
an unchanged source writes nothing. Rows of a mailbox, folder or calendar no longer configured
are deleted. A source that fails keeps its earlier rows; the run goes on and says so (exit 1).
**Any** error while reading one source or rebuilding one table, of whatever kind, is that step's
failure: the run names the source and the error's kind (or the Ark's own words, which name no
secret, subject or address), never the error's text, and the other sources and rebuilds still
run. Odd data cannot stall or break a run either: control characters (NUL included) are taken
out of text; a UID or SEARCH answer that is not a 32-bit number fails that mailbox; an event with
a time outside the years 1900 to 2200, a duration over ten years, or a recurrence rule with
values out of bounds (INTERVAL 1 to 1,000, COUNT 1 to 10,000, UNTIL a real date) is skipped and
counted; an event whose days cannot be worked out is left out and its calendar marked failed;
occurrences are stepped from close to the window and clipped to it before their days are walked.
A user name or secret holding a line break or NUL is refused, and the user name is quoted in
LOGIN. A header's 8-bit bytes are read as UTF-8 (U+FFFD for what is not), a header field longer
than 16 KB is kept as unknown and never parsed (CPython's address parser is slow on crafted ones),
and a message whose row Postgres would still refuse is skipped and counted `unreadable`, never the
folder's batch (DR-161, DR-162).

**Silver and gold** are rebuilt from bronze in one transaction on every run, the same rows for
the same bronze. The mail rules (message key, direction, thread, answered, correspondents) are
written once in `mail_imap/patterns.py` and in the catalog. A message is `out` only as the copy in
a folder the settings name in `sent_folders`, and that copy's headers are kept whatever another
copy under the same Message-ID says (DR-86); whether a message came through a list or a bulk sender
is kept as `list_mail` (DR-88). Mark a calendar `own_events: true` only when it holds events you
made yourself, which invitations never reach: below full, only such a calendar's events are read
as yours (DR-87). A week starts on Monday and a day
is counted in **the configured time zone**: `sources.timezone` for your own data, `demo.timezone`
(`Etc/GMT+7`, the made-up life's fixed offset) for the demo.

**Time zones are explicit**: an ICS time ending in `Z` is UTC; one with a TZID is read in that
IANA zone, and its recurrences are stepped on that zone's wall clock (a weekly 09:00 stays 09:00
across a daylight saving change); a floating time is read in the configured zone; an all-day
date is midnight UTC of that date. A TZID that is not an IANA name is read in the configured
zone and reported. Recurrence: DAILY, WEEKLY (with plain BYDAY), MONTHLY and YEARLY, with
INTERVAL, COUNT, UNTIL and WKST; RECURRENCE-ID overrides and EXDATE are applied. A rule beyond
that counts once, at its start, and the run reports it.

**The reference date** is what the calendar's window is counted from (`gold.calendar_days`
holds the days from `sources.calendar_days_back` before it to `sources.calendar_days_ahead`
after it). It is, in order: `--reference-date`; in the demo, the made-up life's anchor
(`demo.anchor`); `sources.reference_date` when it is a date, or today's date in the configured
zone when you set it to `today` (your choice for your own accounts; never the demo's or the
tests'); else the day of the newest message read, the data's own "now". So no result depends on
the clock unless you ask for `today`; a user's run stamps `loaded_at` with the time it ran, the
demo with the anchor's midnight UTC (as the made-up life's own rows do).

**Where it writes**: the demo writes the demo database only, by name (never the user's) and only
when the database carries the mark the store's first start puts on the demo database alone.
Your own run writes `store.database` only, and only when it carries the user's store mark (the
store's first start puts it there; an older store gets it from the one line in
[store/README.md](../store/README.md)); it refuses the demo's. `PDA_STORE_HOST` may not name
this machine (loopback, `host.docker.internal`, `gateway.docker.internal`, `host-gateway`). Durable tables (errands,
gateway) are never touched; a re-run's checksums prove it.

## Tests

```sh
.venv/Scripts/python -m pytest sources/tests -q
```

The fake server and the client need nothing; the runner's tests use the tests' data store
(`pda-test`, port 7402, made and torn down by `store/testing.py`); the compose test builds the
sources image, brings the `demo` profile up in `pda-test` and checks that the sources container
has no way out. The TLS tests make the demo's certificates with `sh` and `openssl` (skipped
without them).
