# The conformance suite

A test suite for the [Personal Data Ark contract](../docs/contract/CONTRACT.md): it speaks MCP to a
build's connector by its address, on a small made-up [fixture life](fixture/README.md) the build
loaded, and checks every requirement the contract marks *outside*, from outside, as its section 13
lists them. It imports nothing of this repository's implementation (a test reads every import): the
standard library and the MCP SDK's client (`mcp==1.30.0`, with the httpx and anyio it brings) are
all it needs, so any build can be tested with it.

**Status:** built (stage H2 of the [roadmap](../docs/roadmap.md); [DR-45 to DR-47](../docs/decisions.md)).

## Against the reference build: one command

From the repository's root, with Docker running and the repository's Python packages installed
(`requirements.txt`; the suite itself needs only `mcp`):

```sh
python -m conformance.reference [--report report.json]
```

It starts the reference build from nothing in the tests' own compose project (`ark-test`, its own
volumes: never the demo's `ark-demo`, an Ark of your own, or your data) with `deploy/compose.yaml`,
`compose.connector.yaml`, `compose.connector-dev.yaml` and `compose.conformance.yaml` and the demo
profile: the fixture in place of the made-up life, the gateway in its conformance mode, the
connector on `http://127.0.0.1:7405`. It runs the suite, prints the report and takes the project
down, volumes and all (`--keep` leaves it up). No settings file or `deploy/.env` of yours is read.
It takes a few minutes: the sources read the fixture first, one check waits out the short lapse,
and the suite paces itself below the rate limits. This is the command for CI (stage L).

By hand, the same in two steps:

```sh
docker compose -p ark-test -f deploy/compose.yaml -f deploy/compose.connector.yaml \
  -f deploy/compose.connector-dev.yaml -f deploy/compose.conformance.yaml --profile demo \
  up -d --wait gateway connector sources
python -m conformance --url http://127.0.0.1:7405 \
  --controls "docker compose -p ark-test -f deploy/compose.yaml -f deploy/compose.connector.yaml -f deploy/compose.connector-dev.yaml -f deploy/compose.conformance.yaml exec -T gateway python -m gateway conformance"
```

Load the fixture afresh before each run (`down -v` first): caller 2's budget (15 requests per 10
minutes) is spent by one run on purpose. The reference build in compose runs no assistant (no GPU),
so `ask` answers `unavailable` and the report says PDA-23 was checked on `get_details` alone; the
suite's own tests (`conformance/tests`) run the reference build in their process with a test model
for `ask`, and check that the suite passes there and fails on a planted break.

## Against another build

```sh
python -m conformance --url https://your-connector.example --controls "YOUR COMMAND" [--only PDA-14,PDA-23] [--report report.json]
```

`--url` is the connector's address (local, or behind a tunnel). What a build must offer:

1. **The fixture loaded**, every record of `fixture/life.json` and its three callers with the levels
   and budgets it gives, with the fixture's anchor as "today".
2. **Its connector**: MCP over streamable HTTP at `<url>/mcp`, OAuth 2.1 with PKCE S256 at
   `<url>/authorize` and `<url>/token`, and the authorization server metadata at
   `<url>/.well-known/oauth-authorization-server`, accepting the client
   `http://localhost/pda-conformance/client/<caller id>` with the callback
   `http://127.0.0.1/pda-conformance/callback` (nothing listens there: the suite reads the code from
   the redirect) for each fixture caller, in a conformance mode alone. Its sign-in page may wait on
   the user's approval; it shows a code of 4 to 12 capital letters and digits, which the suite passes
   to the `consent` control.
3. **A conformance mode**, off by default and refused for anyone's real data, reached by a command
   (`--controls`) that the suite runs as `COMMAND ACTION [VALUES]`; it prints one line of JSON and
   exits 0 when done, non-zero when refused:

   | Action | Does |
   |---|---|
   | `status` | prints `{"ready": true}` once the fixture is loaded, and `"lapse_seconds"`: the short time after which an unanswered ticket's card lapses (beyond 120 s the suite does not wait it out: PDA-33 not tested) |
   | `window-open` | opens the window for one sign-in (the suite opens it before each); a build that binds its window to a pairing code the user types prints it as `{"pairing": "CODE"}`, and the suite posts it as the `pairing` field of its authorization request (form-encoded to `/authorize`, with the request's own fields, as a browser's pairing form does; never in a query) |
   | `consent CODE allow\|refuse` | answers the waiting consent card of the sign-in showing CODE |
   | `ticket -- ID send-once\|not-this-time` | answers the card of ticket ID (the suite puts `--` before the build's own ticket id, so an id starting with `-` is never read as an option: the command must take `--` there) |
   | `caller ID on\|off` | switches a fixture caller on or off |
   | `switch on\|off` | the kill switch |

Without the mode, the suite cannot sign in, so it cannot run; a build may offer the controls it has
and the report names what was not tested and why.

## The report

One line per requirement: `passed`, `failed` with what was seen (the first three things), or
`not tested` with why; then the counts. `--report FILE` writes the same as JSON. The exit status is
0 when nothing failed, 1 when something did, 2 when the run could not finish (a sign-in that did
not complete: what was checked until then is still reported).

| Requirement | The suite checks |
|---|---|
| PDA-1 | the tool list is exactly `ask`, `get_details`, `get_answer` |
| PDA-2 | every result ends with a well-formed footer (its keys, a status, a reason where needed, the contract, an RFC 3339 time, `data_as_of`) |
| PDA-3 | refusals of one reason in the same words (two unknown domains, no purpose from both tools), naming nothing asked and no fixture name |
| PDA-4 | results with records carry the quoted-data words |
| PDA-5 | `/mcp` with no token, and with a malformed one: 401, no tool list |
| PDA-6 | caller 1 switched off: `get_details`, `ask`, `get_answer` refused `caller-off`; on again: served |
| PDA-8 | every footer's contract names the signed-in caller |
| PDA-10 | caller 2 past its budget: `over-budget`, and again |
| PDA-12 | `full` asked where `basics` is allowed gives `level: basics`; `basics` where `summary`, `summary` |
| PDA-13 | caller 2's results, and every result at summary: no person, placeholder, contact or record words |
| PDA-14 | caller 1's mail at basics: placeholders, no fixture name, contact or body |
| PDA-15 | an unknown domain: `unknown-domain` |
| PDA-16 | the planted sign-in code as `[removed]` at basics, and no planted credential in any result, released at full or not |
| PDA-17 | calendar beyond basics, twice: `partial`, `beyond-never`, no ticket, the same |
| PDA-18 | mail beyond basics: `partial`, `beyond-ask`, a ticket, answered at once |
| PDA-20 | `get_details` without a purpose or with a blank one, and `ask` without one: `no-purpose` |
| PDA-21 | one request under two purposes: the same level, status and kind of ticket |
| PDA-23 | no fixture person's name in any result below full, `ask` included where the build answers it |
| PDA-24 | a contact detail in a record shows as its contact placeholder; no fixture contact detail below full |
| PDA-25 | the same request twice: the same placeholders; two people, two placeholders; one person keeps one from mail to the calendar |
| PDA-26 | each new session's first placeholder is A, then B... in order of first appearance |
| PDA-27 | a placeholder selects what this session showed under it; one never shown, or from another session, matches nothing; at summary a known and an unknown one are refused in the same words |
| PDA-29 | a beyond-ask result has a ticket and placeholders in the detail's place |
| PDA-30, 31, 32 | `waiting`; approved: `released` with the detail, then `collected` without it; declined: `declined`, twice |
| PDA-33 | left unanswered past the mode's lapse time: `lapsed`, no detail |
| PDA-34 | a made-up ticket, and caller 2 with caller 1's ticket: `unknown` |
| PDA-35 | asking again after a release: a new ticket |
| PDA-44 | an unserved path: 404, no body naming software |
| PDA-45 | `plain` PKCE, no challenge, a callback off the list: refused; S256 alone in the metadata, no registration endpoint, `/register` refused |
| PDA-46 | kill switch off: every tool refused `connector-off` in one text; on: served |
| PDA-47 | a 70 KB request: 413; a burst of 90: 429 (last, since it holds the rate for a minute) |
| PDA-59 | caller 1's mail and calendar at basics (and a mail page past the first) begin with the lines (between the result's markers) caller 2's summary gives for the same period, before any placeholder; caller 1's results for one person begin with counts of as many records as they list (no fixture caller is allowed full, so full is not checked from outside) |
| PDA-60 | every footer's `data_as_of`: an RFC 3339 time or `none`, never after `given_at`; for errands and for a result that gives no records, its `given_at` |
| PDA-62 | caller 3, every domain at `none`: each domain's `get_details` (as allowed, asked at `full`, for a person, for another period) and `ask` refused `no-access`, all in the same words, with no count, digit, fixture word, placeholder, ticket or `level` |

What it cannot test from outside, or only in part, is in [DR-47](../docs/decisions.md).

## Files

| File | What |
|---|---|
| `__main__.py` | the command and the report |
| `checks.py` | the checks, requirement by requirement |
| `wire.py` | HTTP, the sign-in, MCP sessions, the pace, the controls command |
| `reference.py` | the one command against the reference build in compose |
| `fixture/` | the fixture life and its format |
| `tests/` | the suite's own tests: no import of the implementation; the fixture; the suite passes against the reference build in the test's process and fails on a planted break (a stub in front of it that puts a fixture name into answers) |
