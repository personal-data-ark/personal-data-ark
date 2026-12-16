# The conformance fixture

`life.json` is the small made-up life every build loads before the conformance suite runs
against it ([DR-45](../../docs/decisions.md)). Nothing in it is real: the names are invented,
addresses are on reserved `.example` domains, phone numbers are in the fictional 555-01xx range.

## The format

One JSON object, UTF-8. Every key below is required unless marked optional; any other key is
refused by the reference loader, and an optional field is checked as strictly as a required one
(one line of text of a bounded length, a list of person keys, true or false). A street address
takes the made-up life's short shape alone (`14 Gannet Row, Pellmore`: a house number below 100, a
street, a town; no postcode, region or country), with invented names; a repeat rule is
`FREQ=DAILY|WEEKLY|MONTHLY|YEARLY` with `COUNT`, `INTERVAL`, `BYDAY` or `UNTIL` parts alone.

| Key | What |
|---|---|
| `format` | `personal-data-ark/conformance-fixture/1` |
| `about` | optional words for a reader |
| `anchor` | the life's "today" (`YYYY-MM-DD`): a build counts `today`, `week` and `month` from it |
| `timezone` | the zone days are counted in (IANA name; `Etc/GMT+7` is UTC-7) |
| `period` | `YYYY-MM-DD/YYYY-MM-DD`, a period holding every record (the suite asks for it) |
| `me` | the user: `key`, `name`, `email` |
| `people` | each person or company: `key`, `name`, `email`, optional `relation`, `phone`, `address`, and `org` (its organisation's name: a company, which may appear by name) |
| `messages` | each message: `key`, `folder` (`INBOX` or `Sent`), `from` and `to` (person keys; `cc` optional), `subject`, `body` (one or more lines, line feeds alone), `sent` (a time with its offset), optional `in_reply_to` (an earlier message's key), `answered`, `seen` |
| `events` | each event: `key`, `summary`, `start` and `end` (times with their offset, or dates for an all-day event), optional `location`, `description`, `organizer` and `attendees` (person keys), `rrule` (RFC 5545), `recurrence_id` (one occurrence of a repeating event before it with the same key, moved: it falls on one of that event's occurrences, and each occurrence is moved once), `status` (`CONFIRMED`, `TENTATIVE` or `CANCELLED`), `sequence` |
| `errands` | each errand: `title`, `state` (`open`, `done`, `dropped`), `created_at`, optional `notes`, `due_on`, `done_at` (for a done one) |
| `planted` | what the suite looks for: `credentials` (values that must never cross, at any level), `record_words` (words of the records that must not appear at summary), `lines` (a phrase of a record's line at basics, and the key of the one person that line shows) |
| `callers` | the three conformance callers of the contract's section 13: each `id`, `role` (`caller 1`, `caller 2`, `caller 3`), `levels` (`mail`, `calendar`, `errands`, each `{level, beyond}`, a level one of `none`, `summary`, `basics`, `full`) and `budget` (`{requests, minutes}`) |

A message's body crosses in the reference build at full alone (DR-390: its mail source reads the
plain-text body, and the gateway shows it at full with credentials removed), and the suite checks
that no body appears below full and no planted credential at any level. The mail source and the calendar read the life as they
read real accounts, so a build may read the fixture by any path it likes, as long as it holds every
record and both callers before a run.

## Loading it in the reference build

`python -m demo generate --fixture conformance/fixture/life.json` writes it as the made-up life's
files (the demo's loader, `demo/fixture.py`), and `python -m demo load --fixture ...` loads them into
the demo database; in compose, `deploy/compose.conformance.yaml` does both, and the gateway's
conformance mode adds the three callers (see [the suite's README](../README.md)).
