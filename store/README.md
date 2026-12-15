# The data store

Postgres, in five schemas: three layers rebuilt from the sources, and two that hold the
user's own data and are never rebuilt. Built in stage B of the [roadmap](../docs/roadmap.md);
stage C's pipeline runner (`python -m sources run`, [sources/README.md](../sources/README.md))
brings bronze in step with each source and rebuilds silver and gold from it.

| Schema | Lifecycle | Tables | What it holds |
|---|---|---|---|
| `bronze` | rebuilt | `mail_messages`, `calendar_events` | what a source gave, as given: a message's headers and its plain-text body (DR-390), a calendar's events |
| `silver` | rebuilt | `mail` | clean records: one message, its thread, whether it was answered |
| `gold` | rebuilt | `mail_messages`, `calendar_occurrences`, `calendar_window`, `people`, `source_runs`; the view `errands` | what every reader reads (G1, DR-240): one curated row per message, per calendar occurrence in the window, per person, per errand (a view of the page's table), with the user's own side decided by the sources at build; each source's last run |
| `errands` | durable | `errands` | the user's own to-do list (stage D builds its page) |
| `gateway` | durable | `callers`, `contracts`, `levels`, `log`, `tickets`, `cards` | the gateway's own tables (stages E and F give them their behaviour); the log is append-only |

**Who reads which layer** (G1, docs/designs/gold-first.md; DR-240, DR-243): every reader of your data reads
gold. A writer reads what it writes: the sources their own bronze and silver (and gold, which they build), the page
its errands table. The gateway's role may select gold and keep its own `gateway.*`, and has **no privilege on
bronze, silver or the errands schema**: the wall between the layers is a grant, and a database test fails if one
comes back (`store/tests/test_roles.py`). The catalog's `read_by` says the same, object by object, and its test
holds it to the grants.

Durable tables never reference rebuilt ones by foreign key, so a rebuild can never break
them. The connector's clients and hashed tokens are not here: they live in the connector's
own file on its own volume.

## What is here

- `schema/*.sql`: the schemas and tables, idempotent (`create ... if not exists`), applied
  in file order. Applying them again to an existing store is safe and brings it up to date:
  a column added after stores were made comes with its own `alter table ... add column if
  not exists` (as `gateway.log.rule` does), since `create table if not exists` leaves an
  existing table as it is.
- `initdb/10_create.sh`: runs once, when the store's volume is first made: creates the demo
  database `store_demo` beside `store`, marks it as the demo's (a database comment the made-up
  life's SQL checks before it replaces any row; no other database carries it), marks `store` as
  the user's own (the comment `USER_DATABASE_MARK` in `store/__init__.py`: the sources' own run
  and the page's server write only a database carrying it), and applies the schemas to both. It
  refuses a demo database named like the user's own.
- `initdb/20_roles.sh`: each service's own role (DR-32), made at the first start and again by
  `python -m store migrate`: `sources` (the mail and calendar tables alone), `page`
  (`errands.errands` alone, nothing of the gateway's), `gateway` (reads gold alone, writes
  `gateway.*`, its log by insert alone; no privilege on bronze, silver or errands), in both
  databases, and `page_dev` (the
  development page's: `errands.errands` in the made-up life's database alone; it cannot even
  connect to the user's own), none a superuser or able to make a table; no one connects to
  either database by default (CONNECT is revoked from PUBLIC and granted to the roles that work
  there); each database's grants in one transaction. Their names and passwords come from the settings (`store.roles`); it makes a
  missing role, sets each password to the settings', and grants each its tables again, never
  dropping a role, a table or a row. The superuser makes and migrates the store and loads the
  made-up life; no other service connects as it.
- `__main__.py`: `python -m store migrate`, which applies the schema files again to a running
  store (below).
- `catalog/*.yaml`: **a catalog entry for every table**, column by column: its grain,
  whether it is rebuilt or durable, what each column means, what a null means, which columns
  hold personal text; who reads it (`read_by`: the services' roles that may select it) and, for
  silver and gold, what it is built from (`from`, its lineage; GF5, DR-244). The gateway reads
  the files it ships with, never a copy in the database (DR-13). `catalog/__init__.py` loads and
  checks it.
- `catalog/terms.yaml`: **the semantic layer** (G2, GF7, DR-260): every term a result uses ("no reply
  yet", "correspondents", "overdue"...), what it means and the gold columns it comes from; no table.
  `catalog/terms.py` reads and checks it (`store/tests/test_terms.py` holds each column to the
  catalog); the gateway reads it at start and gives the terms to callers and the assistant. After an
  edit, `python -m store.catalog.terms` writes `pda/terms.json` again: the copy the connector reads
  without PyYAML (DR-261); the gateway does not start while the two differ.
- `db.py`: a connection from this machine (development and tests), to the loopback address
  and the Ark's two databases only.
- `testing.py`: the tests' own compose project (see below).

## Run it

```sh
docker compose -f deploy/compose.yaml up -d          # the store, empty, on an internal network
docker compose -f deploy/compose.yaml exec store psql -U ark -d store
docker compose -f deploy/compose.yaml down           # stop (add -v to delete the data too)
```

### A store made by an earlier stage

**Never delete the store's volume (`down -v`) to bring a store up to date**: it may hold your
own data (errands live nowhere else). Two non-destructive steps instead, each safe to run again:

```sh
# 1. Add what newer stages added to the schemas (columns, tables), and drop a derived column or
#    gold table a newer stage no longer keeps (DR-104's thread_proven; G1's gold.mail_patterns and
#    gold.calendar_days, DR-242), and the services' roles (DR-32) with the passwords of your settings:
python -m store migrate                 # runs the schema files and the roles' script inside the store's own container
#    (from the release copy once your live stack runs from one: a checkout is refused then, DR-125)
# 2. A store made before stage D lacks the user's store mark; give it once (one line, no data touched):
docker compose -f deploy/compose.yaml exec store psql -U ark -d postgres -c "comment on database store is 'personal-data-ark: the user''s own database'"
```

**A store that holds your own data is marked so** (DR-125): its database's setting `pda.own_data`, set by
the init script alone, at the first start or the first migrate whose settings say your own data (an
existing store: its next migrate from the release copy), and never reset; only the superuser may change
it. On a marked store, migrate refuses every one of the example's demo passwords, whatever settings it
reads, before it applies anything.

`migrate` applies `store/schema/*.sql` to both databases with `docker compose exec` (no port
needed); the schema files are idempotent and add a column that came later with `alter table
... add column if not exists` (stage C's `start_tzid` and `exdates`, for instance), and drop a
derived column no stage reads any more with `drop column if exists` (silver alone, made again
from bronze at each sources' run: DR-104's `thread_proven`) and a derived **gold** table no reader
reads with `drop table if exists` (G1: `gold.mail_patterns` and `gold.calendar_days`, DR-242; gold is
built again from silver and bronze at the sources' next run, which fills the new gold tables); they
never drop a row, or a table or column of bronze, errands or the gateway. **Run it once after every pull whose CHANGELOG entry
says so** (the upgrade command runs it for you: deploy/README.md, DR-118). A test drops
those columns in the tests' store, migrates, and finds them back with an errand untouched; another
drops the page's role, migrates, and finds it made again, refused the gateway's cards. Until
step 2, your own sources' run and the page's server refuse the database, saying why; use your
own names if you changed `store.user` or `store.database` in the settings.

The default start publishes no port. To reach the store from this machine (development,
tests, a database tool), add the dev override, which publishes it on `127.0.0.1` only; see
[deploy/README.md](../deploy/README.md). Its port and the password come from the
[settings file](../settings.example.yaml).

## The catalog test

`store/tests/test_catalog.py` brings the tests' project up from nothing (`down -v`, then
`up`) and compares the catalog with both databases: every table and view in the store has
an entry, every entry names an object that exists, the columns match one for one, and no
durable table references a rebuilt one (a planted reference is shown to be caught). Each
entry's `read_by` is exactly the roles the store lets select it (usage on its schema and the
select privilege), each `from` names an object that exists, and the gateway's role reads gold
and its own tables alone (a planted grant on silver is shown to be caught). Adding a table means
adding its entry in the same change, or the test fails.

```sh
.venv/Scripts/python -m pytest store/tests -q        # needs Docker; skipped, saying why, without it
```

The tests use the compose project `ark-test` (settings `compose.test_project`) with its own
volumes and port (`ports.store_test`, 7402 by default), and tear it down at the end
(`PDA_KEEP_TEST_STORE=1` keeps it up for a look). They never touch the demo's `ark-demo` or an Ark of your own.
