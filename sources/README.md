# The sources

Mail over IMAP (read-only) and calendars from ICS, read into the data store's bronze layer,
and the pipeline runner that turns bronze into clean records (silver) and the curated records
every reader reads (gold: G1, DR-240), deciding there, once, which records are the user's own
side and who the people are, so no reader works it out again. Built in stage C of the [roadmap](../docs/roadmap.md); errands, the one
domain the Ark owns, come in stage D. The design is in the [README](../README.md) and the
[architecture](../docs/architecture.md); every table and column is in the
[catalog](../store/catalog/).

| Folder or file | What it is |
|---|---|
| `mail_imap/client.py` | the only code that talks to a mail server: read-only, headers and the start of the text with PEEK, TLS checked |
| `mail_imap/bronze.py` | a mailbox into `bronze.mail_messages`, incrementally |
| `mail_imap/patterns.py` | `silver.mail` from bronze: message keys, direction, threads, replies |
| `people.py` | the user's own side (who the user is, whom the user wrote to or invited, which message and event are the user's) and the people the records give, decided once (DR-75, DR-86 to DR-88, DR-241) |
| `gold.py` | gold from silver and bronze: `gold.mail_messages`, `gold.people`, `gold.calendar_occurrences` for the window, `gold.calendar_window` |
| `mail_imap/fake_server.py` | a fake IMAP server over a Maildir, read-only: the demo's mailbox and the tests' |
| `calendar_ics/ics.py`, `recur.py` | an ICS file into `bronze.calendar_events`; recurrence rules worked out |
| `calendar_ics/pipeline.py` | a calendar into bronze; every calendar's occurrences in a window, and the one overlap rule the gateway reads a period with |
| `config.py` | the configured mailboxes and calendars, secrets looked up by name |
| `runner.py`, `__main__.py` | the pipeline runner and its commands; each source's try recorded in `gold.source_runs` |
| `testing.py` | for the gateway's tests: made-up rows planted in silver and bronze, and gold built again over them |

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
  size, the arrival time, `BODY.PEEK[HEADER]` and `BODY.PEEK[TEXT]<0.65536>`: the header block
  and the first 64 KB of the message's text, both with `PEEK`, so **nothing is marked read**.
  Bronze keeps the plain-text body (the first text/plain part, decoded; HTML alone, its text
  untagged; at most 4000 characters) and the header block's SHA-256 (DR-390). `client.py` can send CAPABILITY,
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
counted; an event whose occurrences cannot be worked out is left out and its calendar marked failed;
occurrences are stepped from close to the window and clipped to it.
A user name or secret holding a line break or NUL is refused, and the user name is quoted in
LOGIN. A header's 8-bit bytes are read as UTF-8 (U+FFFD for what is not), a header field longer
than 16 KB is kept as unknown and never parsed (CPython's address parser is slow on crafted ones),
and a message whose row Postgres would still refuse is skipped and counted `unreadable`, never the
folder's batch (DR-161, DR-162).

**Silver and gold** are rebuilt on every run, the same rows for the same bronze: silver.mail
from bronze in one transaction, gold's messages and people in another, gold's calendar occurrences
in a third (`gold.py`; G1). The mail rules (message key, direction, thread, answered) are written
once in `mail_imap/patterns.py`, the rules of the user's own side and the people once in
`people.py`, and all of them in the catalog. Which message is the user's own side
(`gold.mail_messages.own_side`), which event the user made (`gold.calendar_occurrences.own_event`)
and the people directory (`gold.people`) are decided there from your settings' own addresses
(`sources.mail[].addresses`), the sent folders and the calendars marked `own_events`, never from a
header a sender writes; the gateway reads them from gold. Each source's try is recorded in
`gold.source_runs`: its last try, its last good run, and whether this one failed. A message is `out` only as the copy in
a folder the settings name in `sent_folders`, and that copy's headers are kept whatever another
copy under the same Message-ID says (DR-86); whether a message came through a list or a bulk sender
is kept as `list_mail` (DR-88). Mark a calendar `own_events: true` only when it holds events you
made yourself, which invitations never reach: below full, only such a calendar's events are read
as yours (DR-87). The window's days are counted in **the configured time zone**: `sources.timezone` for your own data, `demo.timezone`
(`Etc/GMT+7`, the made-up life's fixed offset) for the demo.

**Time zones are explicit**: an ICS time ending in `Z` is UTC; one with a TZID is read in that
IANA zone, and its recurrences are stepped on that zone's wall clock (a weekly 09:00 stays 09:00
across a daylight saving change); a floating time is read in the configured zone; an all-day
date is midnight UTC of that date. A TZID that is not an IANA name is read in the configured
zone and reported. Recurrence: DAILY, WEEKLY (with plain BYDAY), MONTHLY and YEARLY, with
INTERVAL, COUNT, UNTIL and WKST; RECURRENCE-ID overrides and EXDATE are applied. A rule beyond
that counts once, at its start, and the run reports it.

**The reference date** is what the calendar's window is counted from (`gold.calendar_occurrences`
holds the occurrences from `sources.calendar_days_back` days before it to `sources.calendar_days_ahead`
days after it, 400 and 400 by default, and `gold.calendar_window` names those days: a period the
gateway is asked for that reaches past them is answered for the part inside, with one fixed line
naming them, GF12). It is, in order: `--reference-date`; in the demo, the made-up life's anchor
(`demo.anchor`); `sources.reference_date` when it is a date; else (null, the example's, or
`today`) the run's own day in the configured zone (the day of its `loaded_at` stamp). It never
waits on mail: a calendar alone, or a first run whose mailbox fails, still gets its occurrences,
and the window's dates, which the gateway names past them, are the run's day and your settings',
never a record's (DR-245). A user's run stamps `loaded_at` with the time it ran, the demo with the
anchor's midnight UTC (as the made-up life's own rows do). The defaults before G1, 70 and 35
together, are read as 400 and 400 (DR-246); `python -m store migrate` names the window in use.

**A settings change is the next run's** (DR-246): the scheduled service reads its settings file again
at the start of each run. Its file is the copy `python -m pda.settings env --write` makes of yours
(`deploy/services.local.yaml`), so after a changed address, `own_events` calendar or window, run that,
and the next run (or `python -m sources run --once`) takes it, with no restart; until then, gold keeps
the user's own side as the last run decided it. A mailbox or calendar added or removed also needs its
secret mounted: after `env --write`, `docker compose up -d` recreates the service.

**A source's record** (`gold.source_runs`, GF8): each run records each source's try; its last good run
moves only when its read and the rebuilds it feeds all succeeded (a calendar: its occurrences, every
one of them; a mailbox: silver and gold's messages). A calendar with an event left out, or past the
run's cap of occurrences, is that run's failure (DR-247).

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
(`ark-test`, port 7402, made and torn down by `store/testing.py`); the compose test builds the
sources image, brings the `demo` profile up in `ark-test` and checks that the sources container
has no way out. The TLS tests make the demo's certificates with `sh` and `openssl` (skipped
without them).
