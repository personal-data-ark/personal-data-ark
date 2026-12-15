# Gold first: every reader reads gold, and the numbers are code's

**Status:** decided by the user on 2026-11-20, to be built **before the v0.1 tag** ("a critical part of
v0.1"). Written for the Ark's build; meant to be committed as `docs/designs/gold-first.md` and recorded
in `docs/decisions.md`. It names no private system and holds no personal data.

## 1. Why

The Ark's design is bronze, silver, gold: bronze keeps what a source gave, silver cleans it, and **gold
holds the curated shapes that every reader reads**. Bronze and silver are background, read directly only
for a named case (later: a message's body, after gold has named the message). As built on main
(1f456ba) the opposite holds:

| Reader | Reads today |
|---|---|
| `gateway/records.py` (every `get_details`, so every `ask` read and the user's chat) | `silver.mail`; `bronze.calendar_events`, with recurrences worked out on every call; `errands.errands` |
| `gateway/scrub.py` `Directory.load` (on every call) | all of `silver.mail`, `bronze.calendar_events` and the raw headers of `bronze.mail_messages` |
| `gateway/conformance.py` `ready` | `silver.mail`, `bronze.calendar_events` |
| `gold.mail_patterns`, `gold.calendar_days` | built on every run, **read by nothing** |

The gateway's role may read all three layers (`store/initdb/20_roles.sh`). The README's "gold: the
shapes the gateway reads" is not true.

How it was missed, so it does not happen again: the design's data table made gold aggregates alone (a
sender per week, a day), while the levels basics and full need one row per record, which existed only in
silver and bronze; "the gateway reads gold alone" was a phrase (roadmap stage C), never a rule, a grant
or a test; and with all three layers in one Postgres, nothing kept a reader out of the lower ones. The
catalog test proves every table is described, not who reads it.

Second, the numbers. Below summary a result is 20 records a page and a total, with no counts: a question
such as "how many have I not answered this month?" is counted by the model across pages, or from page 1
alone. The user's own chat reads at full, so every number it gives is the model's count. Fixed sampling
does not make the model repeatable (DR-60's first GPU night: a held answer differed from itself 71 times
in 100), so consistency cannot rest on the model's settings: it has to rest on code.

## 2. The principle (for the orientation and the README)

> **Consistent and accurate, not approximate.** Numbers are worked out by code over all of your
> records, never counted by the AI from a sample. Ask the same question twice over the same records and
> you get the same numbers. The AI words the answer; it can't change what the records say, and a number
> it adds that the records don't hold is marked.

Each sentence is made true by a part below: the first by G1 and G2, the second by G2 and G3, the third by
G3.

## 3. Decisions

| # | Decision |
|---|---|
| GF1 | **Every reader of the user's data reads gold.** A writer reads what it writes: the sources their own bronze and silver, the page the errands table it keeps. The gateway's own tables (callers, levels, log, cards, tickets) are its state, not a data layer. Bronze or silver is read by a reader only on a path a decision names (none in v0.1: a message's body too is read from gold, at full alone, DR-390). |
| GF2 | **Gold holds records, not only aggregates**: one curated row per message, per calendar occurrence, per errand, per person, with the rules decided once, at build, by the sources. |
| GF3 | **Summaries are code's count over gold's records for the period** (not sums of pre-made aggregates: a count of distinct correspondents cannot be summed over days). A gold aggregate table is kept only where a reader reads it; the two unread ones are dropped. |
| GF4 | **The wall is a grant.** The gateway's role may select gold alone (and write its own `gateway.*`); it has no privilege on bronze or silver. A test fails if one comes back. |
| GF5 | **The catalog says who reads and where from.** Each entry gains `read_by` (the roles that read it) and, for silver and gold, `from` (the objects it is built from: lineage). The catalog test checks `read_by` against the store's grants and `from` against the objects that exist. |
| GF6 | **Counts at every level.** A basics or full result of mail, calendar or errands begins with the summary's lines for the same records (the period and, where given, the person), worked out exactly as summary works them out. Summary is the lowest level, so this widens nothing. The counts use summary's definitions at every level (mail "no reply yet": the account's answered flag alone, DR-104), so the same question gives the same count whatever the level; full's lines keep their own "replied" (DR-98), and the terms line (GF7) says which is which. |
| GF7 | **The catalog is the semantic layer.** A new `store/catalog/terms.yaml` defines every term a result uses ("no reply yet", "correspondents", "week", "all day", "overdue", "busy minutes"...), each with the gold column it comes from. The gateway reads it at start (from the mounted code, not the database: DR-13 stands) and puts the terms into `get_details`'s description and the assistant's two prompts. A test fails if a layout uses a term `terms.yaml` does not define. |
| GF8 | **Freshness in every footer.** A new footer key `data_as_of`: for mail and calendar, the oldest last good run of the sources the result drew on; errands are live (`data_as_of` = `given_at`). Kept in a new gold table of each source's last try and last good run, written by the runner (DR-20's failures included). |
| GF9 | **Code's figures travel with the AI's words.** An `ask` answer ends with a fixed figures block, written by code: the counts lines of every read the answer used (summary lines: no person, no words of a record, so nothing a level withholds). The chat shows the same under its reply on the page. |
| GF10 | **A number the records don't hold is marked, never refused.** After the answer is placed (PDA-58), the gateway reads the counts in the model's words (the quality judge's reader of counts, `quality/judges.py`, shared, not copied) and checks each against the numbers the reads gave. One not found is marked in fixed words after the answer ("Not in the records: 7."), logged, and counted on the Log page. Dates, times and page numbers are not counts. |
| GF11 | **Fixed sampling on both profiles** (temperature 0 and a seed, DR-60's mechanism) for the live `ask` and chat profiles: cheap, it narrows the spread, and nothing relies on it (GF6, GF9, GF10 carry the consistency). |
| GF12 | **The calendar's window is gold's window.** Occurrences are worked out at build for a window around the run (`sources.calendar_days_back` / `_ahead`, defaults widened to 400 and 400 days). A period reaching past it is answered for the part inside, with a fixed line naming the window. |

## 4. The gold tables

Names are the design's; the builder fixes them, with their catalog entries in the same change.

| Object | Grain | Built from | Holds (besides what silver has) |
|---|---|---|---|
| `gold.mail_messages` | one message (silver's rows) | `silver.mail` | the fields the levels read: direction, folder, sender address and name, recipients, subject, sent time, the answered flag, the thread-derived "replied" and thread size (for full, DR-98), list mail; **whether it is the user's own side** (DR-75, DR-86, DR-88), decided here from the settings' own addresses and the sent folders, so the gateway no longer works it out |
| `gold.calendar_occurrences` | one occurrence in the window | `bronze.calendar_events` | start, end, all day, moved, status, summary, place, description, organiser, attendees, the event's own id pieces (calendar, the VEVENT's SHA-256, RECURRENCE-ID) for the gateway's keyed order (DR-115), whether it is the user's own event |
| `gold.people` | one address seen in mail or calendar | `silver.mail`, `bronze.mail_messages`' headers, `bronze.calendar_events` | display name, the user's own or an outsider, a correspondent the user wrote to or invited (DR-88): what `Directory.load` builds on every call today |
| `gold.errands` | one errand | `errands.errands` | a **view**, so the page's changes show at once; the gateway reads it, the page keeps writing the table |
| `gold.source_runs` | one configured source | the runner | last try, last good run, whether the last try failed (GF8) |

Dropped: `gold.mail_patterns`, `gold.calendar_days` (unread; GF3). `python -m store migrate` adds the new
tables and drops these two: gold is derived, so this amends the "never drop a table" line for gold alone
(a DR). The next sources run fills gold; the CHANGELOG entry says to run migrate.

What stays in the gateway: the levels, the layouts, placing a record's words without the store (DR-96),
placeholders, tickets, the log. The scrubber reads `gold.people` for its directory and `gold.errands` for
the errands' words.

## 5. Parts (all before the v0.1 tag)

**G1: Gold is what's read.** GF1 to GF5, GF12. Schema, sources (the rules of §4 moved in), the gateway's
`records.py`, `scrub.py` and `conformance.py` on gold, the grant narrowed, the catalog's `read_by` and
`from` with their test, migrate. Done when: the gateway's suite and the conformance suite pass
**unchanged** (no expected output moves, but the calendar's window line); a database test shows the
gateway's role cannot select any bronze or silver object; a static test finds no `bronze.` or `silver.`
in `gateway/`; the catalog test checks `read_by` against the grants.

**G2: Counts, terms and freshness.** GF6, GF7, GF8. The contract: §3.2 gains `data_as_of`; §5 says basics
and full begin with the summary's lines; new PDA ids, their rows in the conformance table, and the
conformance suite's checks. Done when: a basics and a full read show the summary's counts for the same
records, a test shows the counts block equal to the summary's for the same request, every footer carries
`data_as_of`, and the terms test passes.

**G3: Numbers the AI can't change.** GF9, GF10, GF11. Done when: the figures block ends every `ask`
answer and shows under the chat's reply; a planted wrong count in a stand-in answer is marked and logged;
a right one is not; the Log page counts marks. Then **one night before and one after** on the held-back
set: Accuracy and Stability with their ranges, and the marks counted (`docs/model-quality.md` says how the
figures block and the marks are scored). The night is the build's to schedule (the GPU is shared).

**Docs, in the part that changes each:** the README (the principle, the store's row: "gold: what every
reader reads"), `docs/architecture.md` (who reads which layer), `store/`, `sources/` and `gateway/`
READMEs, `docs/threat-model.md` (the wall: headers a sender writes never reach the gateway; the
directory built by the sources), `docs/contract/CONTRACT.md` and its CHANGELOG, `docs/roadmap.md` (this
stage before v0.1), `docs/decisions.md` (a DR per part; DR-13 amended: the catalog is read by the gateway
from its files), `CHANGELOG.md` (run migrate).

## 6. What is not in this

- Free SQL for the model: refused. It undoes summary (a `where` on one address turns counts into one
  person's counts: the threat model's "Left over: inference"), and placeholders and DR-96/DR-104 are
  held over fixed shapes.
- Message bodies: v0.1 keeps none. When a later stage keeps them, they are read through gold's key on a
  path of their own (GF1's named case). *Since DR-390* the demo keeps a message's plain-text body as a column of
  `gold.mail_messages`, read at full alone; the protected reader's own path is still the plan.
- Loading the catalog into the database (DR-13 stands: the gateway reads the YAML it ships with).
