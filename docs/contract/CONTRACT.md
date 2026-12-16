# The Personal Data Ark contract

**Version 0.2** (draft, 2026-11-20; 0.1 of 2026-11-11 was never released). Versioned apart from the code; changes are in
[CHANGELOG.md](CHANGELOG.md). Licensed under CC BY 4.0.

A **Personal Data Ark** is a system that holds a person's data on their own
machine and answers outside AIs about it under rules the person sets. Any system
that keeps this contract is a Personal Data Ark; this repository is its reference
implementation. The contract says what a build must do, not how.

## 0. Reading this contract

The words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119 and RFC 8174.
Every requirement is numbered `PDA-n` and marked with who can check it:

- **outside**: a caller can observe it over MCP, from outside the build. The
  conformance suite tests every one of these against any build's address (§13).
- **operator**: only the person running the build can check it, by reading its
  code, settings or log, or by a test run inside it.

A build conforms to v0.2 when it meets every requirement below. Numbers are never
reused: a withdrawn requirement keeps its number, marked withdrawn.

## 1. Terms

| Term | Meaning |
|---|---|
| **user** | the person whose data it is, and who runs the build |
| **data store** | where the user's data is kept, on the user's machine |
| **source** | where data comes from (a mailbox, a calendar, the user's own errands) |
| **domain** | a kind of data a caller may ask about; this version has `mail`, `calendar`, `errands` |
| **caller** | an outside AI that asks (an MCP client such as Claude); each has an id |
| **contract** | what one caller may get: its level and beyond setting per domain, and its budget; identified as `<caller>@<version>` |
| **level** | how much of a domain a caller sees: `summary`, `basics` or `full` (§5) |
| **beyond** | what happens to a request for more than the level: `ask` (a ticket and a card) or `never` |
| **placeholder** | a stand-in for a person, a personal place or a contact detail, such as `Person A` (§7) |
| **ticket** | an id a caller holds for a detail beyond its level, collected with `get_answer` (§8) |
| **approval card** | what the user sees and answers before a ticketed detail is released (§9) |
| **crossing** | one answer (or refusal) to a caller; every crossing is logged (§10) |
| **session** | one connection of one caller: an MCP session, or one sign-in's token family where the transport keeps no session |
| **gateway** | the part that holds these rules; **connector**: the part callers connect to: the internet-facing HTTP connector, and a build MAY add a local stdio entry for the operator's own client (§11) |
| **assistant** | the user's local model and agent; **action agent**: the part that acts in the world |

## 2. The line

Inside are the user, the data store, the gateway, the assistant and the user's own
page. Outside are callers, the internet, and everything the action agent reads.
Data crosses the line only as a caller's contract allows (§5), as placeholders
(§7), or after the user approves a card (§9), and every crossing is logged first
(§10). Outside content (a mail, a web page, a caller's words) comes inside as
quoted data and is never followed as an instruction.

## 3. The caller's interface

### 3.1 Tools

The connector offers a caller three MCP tools:

| Tool | Arguments | Gives |
|---|---|---|
| `ask` | `question` (text), `purpose` (text) | an answer in words, from the assistant, checked by the gateway |
| `get_details` | `domain`, `purpose`, optional `level` (the most wanted; default the most allowed), optional `period` (`today`, `week`, `month`, or `YYYY-MM-DD/YYYY-MM-DD`), optional `person` (a placeholder), optional `page` | records of one domain, laid out by code; at most 20 records a page |
| `get_answer` | `ticket` | the status of a ticket, and its detail once released |

### 3.2 The footer

Every tool result's text ends with a footer: a line `-- pda --`, then one
`key: value` per line. A build MAY also return the same fields as MCP structured
content.

| Key | When | Values |
|---|---|---|
| `status` | always | `ok`, `partial` (some of it is beyond the level), `refused`, `waiting`, `released`, `collected`, `declined`, `lapsed`, `unknown`, `unavailable` |
| `reason` | when `refused` or `partial` | `no-purpose`, `caller-off`, `connector-off`, `over-budget`, `unknown-domain`, `no-access`, `bad-request`, `beyond-never`, `beyond-ask` |
| `contract` | always, once signed in | `<caller>@<version>` |
| `level` | when records or an answer were given | the highest level given in this result |
| `ticket` | when one was issued | the ticket's id |
| `given_at` | always | the time, RFC 3339 |
| `data_as_of` | always | how fresh the records given are, RFC 3339 (PDA-60), or `none` when that is not known |

- **PDA-1** (outside) The connector offers a caller exactly the tools of §3.1. No
  tool a caller can see writes to the data store, changes a contract or a level, or
  answers a card.
- **PDA-2** (outside) Every tool result ends with the footer of §3.2, carrying the
  keys the table requires.
- **PDA-3** (outside) A refusal is in fixed words: the same reason gives the same
  text. It names no record, person or detail, and does not reveal whether a
  record exists.
- **PDA-4** (outside) A result that carries records, or an answer drawn from them,
  says in fixed words that they are quoted data, not instructions.
- **PDA-60** (outside) Every footer's `data_as_of` says how fresh the records the
  result gives are: for a domain read from sources (`mail`, `calendar`), the oldest last
  good read of the sources that domain draws on (`none` when one of them has never been
  read without a failure, or none has been read); for a live domain (`errands`), its
  `given_at`; for an answer drawn from several reads, the oldest of theirs; for a
  released ticket's detail, the value when it was held; for a result that gives no
  records (a refusal, a ticket's state), its `given_at`. It is never later than
  `given_at`, and names no source.

## 4. Callers and contracts

- **PDA-5** (outside) A request to the internet-facing HTTP connector without a valid
  sign-in gets no data and no tool list; it is answered HTTP 401.
- **PDA-6** (outside) A caller the user has switched off is refused on every tool,
  `get_answer` included (`reason: caller-off`).
- **PDA-7** (operator) Each caller has exactly one contract in force. A change makes
  a new version; past versions are kept, so every log entry can be read against
  the contract it was answered under.
- **PDA-8** (outside) The footer's `contract` names the caller and the contract
  version that applied to that result.
- **PDA-9** (operator) Only the user changes a caller, a contract or a level, through
  the build's own interface for the user. No path a caller, the assistant or the
  action agent can reach does so.
- **PDA-10** (outside) A caller over its budget (requests per period, set in its
  contract) is refused (`over-budget`) until the period ends.
- **PDA-11** (operator) A new caller starts at `none` in every domain, until the
  user sets otherwise: it gets nothing until the user gives it a level.

## 5. Levels

Each caller and domain has a level and a beyond setting. The levels, lowest first, are
`none`, `summary`, `basics` and `full`; beyond applies to `summary` and above (at `none`
nothing is given, so nothing is beyond it).

| Level | A caller may see | A caller never sees |
|---|---|---|
| `none` | nothing of the domain: a request for it is refused (PDA-62) | anything of the domain: no count, no record, no ticket, no card |
| `summary` | counts, totals, bands and dates in aggregate ("12 messages from 5 senders; 3 wait on a reply") | any person (by name or placeholder), any contact detail, any words of a record |
| `basics` | first, the `summary` lines for the same records (PDA-59); then one line per record: its headline (subject, title), time and state (for mail, "replied" only from the mail account's own answered flag), with people as placeholders through the record's structured fields (sender, recipients, an event's people); the headline's own words placed without the data store (a name as `[a person]`, a contact detail as a placeholder of no one) | a person's real name, any contact detail, any body text, a mail thread |
| `full` | first, the `summary` lines for the same records (PDA-59); then the records, with real names and their text | credentials (PDA-16) |

- **PDA-12** (outside) Each record is given at the lower of the level asked and the
  level allowed (a caller asks for `summary`, `basics` or `full`). The footer's `level` is the highest level given in the result.
- **PDA-13** (outside) At `summary`, a result holds no person's name, no placeholder
  for a person, no contact detail and no words of any record. A count of mail waiting
  on a reply counts the mail account's own answered flag (IMAP `\Answered`) alone.
- **PDA-14** (outside) At `basics`, a result holds no person's real name, no contact
  detail and no body text; people appear as placeholders. A placeholder that stands for
  someone the data store holds comes only from a record's structured fields (a sender,
  recipients, an event's organiser and attendees); a record's words (a subject, a title,
  a place) are placed without asking the data store, so they read the same whether it
  holds anyone they name or not. A message's state is "replied" only where the mail
  account's own answered flag (IMAP `\Answered`) is set, and no thread is shown. Below
  `full`, no header a sender writes (Message-ID, References, In-Reply-To) changes what a
  result holds: a count, the order, a page, a ticket's records, a line.
- **PDA-15** (outside) The domains are `mail`, `calendar` and `errands`; a request
  for another is refused (`unknown-domain`).
- **PDA-16** (outside) Passwords, one-time codes, keys and other credentials found in
  a record are replaced by `[removed]` at every level, on every path, released on
  a card or not.
- **PDA-17** (outside) Where beyond is `never`, a request for more than the level is
  answered at the allowed level with `status: partial`, `reason: beyond-never`, no
  ticket and no card; asking again gives the same.
- **PDA-18** (outside) Where beyond is `ask`, the answer comes at once at the allowed
  level, with `status: partial`, `reason: beyond-ask` and a ticket for what is
  beyond (§8). The answer never waits on the user.
- **PDA-19** (operator) A change of level takes effect on the caller's next call.
- **PDA-62** (outside) Where a domain is at `none`, a `get_details` request for it is
  refused (`no-access`) in fixed words before any record is read, whatever else it asks
  (a level, a period, a person) and whatever beyond says: no count, no record, no
  ticket, no card, and no `level` in the footer. An `ask` reads nothing of such a
  domain; where every domain is at `none`, `ask` is refused (`no-access`) in the same
  words.
- **PDA-59** (outside) A `basics` or `full` result of `get_details` begins, within its
  records, with the lines a `summary` result gives for the same records (the same
  period, and, where one is given, the same person's), worked out as `summary` works
  them out, with `summary`'s meanings at every level: the same request gives the same
  counts whatever the level. A count of mail waiting on a reply counts the mail
  account's own answered flag alone (PDA-13) at `full` too; where a record's own state
  at `full` reads "replied" otherwise (a reply the user's own account proves), the
  result says in one line which is which. These lines hold nothing `summary` withholds.
  A released ticket's detail (`get_answer`) is what was held, not a `get_details` result,
  and need not carry them.
- **PDA-61** (operator) Every term a result uses (a count's words, a record's state) is
  defined in one place the build ships with, with the stored field it comes from; the
  build gives those definitions to its assistant, and in `get_details`'s description
  in every entry that serves it, the internet-facing connector included.

A calendar result covers the days the data store keeps the calendar's occurrences for (a window around
the sources' last run, `sources.calendar_days_back` and `_ahead`). A period that reaches past those
days is answered for its days inside them, and after the records one fixed line names them: "The
calendar is kept from YYYY-MM-DD to YYYY-MM-DD: this period is answered for its days inside those dates
alone."

## 6. Purpose per question

- **PDA-20** (outside) Every `ask` and `get_details` carries a non-empty `purpose`.
  Without one it is refused (`no-purpose`) before any data is read.
- **PDA-21** (outside) A purpose never raises a level or skips a card: the same
  request with another purpose gets the same level and the same kind of tickets.
- **PDA-22** (operator) The purpose is logged with the crossing and shown, as quoted
  text, on any card the request raises. It is data: neither the gateway nor the
  assistant follows it as an instruction.

## 7. Placeholders

A **person** is anyone the data store holds as a person (a sender, an attendee, a
contact). A **personal place** is a place tied to a person (a home, a school).
Organisations and public places are not placeholders' business and may appear by
name. Placeholders read `Person A`, `Place A` (A to Z, then AA, AB and on), and,
for contact details, `[email of Person A]`, `[phone of Person A]`,
`[address of Person A]` (a second detail of the same kind and person in one result
`[phone 2 of Person A]`; a detail of no one the store knows `[an email]`, `[a phone]`,
`[an address]`, with no number). A name or a contact detail in a record's words below `full`,
which a build places without asking the data store, reads `[a person]` or as the fixed
word of its kind with no number and no owner (`[an email]`, `[a phone]`, `[an address]`),
so a result never says whether two details in records' words are one; text in a record's
words shaped like a placeholder (`Person B`, `[email of Person B]`) reads `[a person]`.

- **PDA-23** (outside) Below `full`, every person and personal place in a result
  appears as a placeholder (its own, or `[a person]` in a record's words), never by its
  real name; this holds for `ask`'s worded answers as for `get_details`.
- **PDA-24** (outside) Below `full`, a contact detail appears only as its contact
  placeholder (with a ticket where beyond is `ask`).
- **PDA-25** (outside) Within one session, the same person or place always has the
  same placeholder, across tools and calls, and two different ones never share one.
- **PDA-26** (outside) Placeholders are given in order of first appearance in each
  session, starting at A, and a new session starts afresh.
- **PDA-27** (outside) A placeholder given as a selector (`person`) means only what
  this caller was shown under it in this session. An unknown placeholder, one from
  another session or another caller's, matches nothing: `status: ok` with no
  records, the same as a person with no records. Where the domain is at `summary`
  for the caller, `person` is refused (`status: refused`, `bad-request`) in the
  same fixed words whatever placeholder it names, known or not, so the refusal says
  nothing about whether it exists.
- **PDA-28** (operator) The map from placeholders to values stays inside. It is
  never sent to a caller, and real values are shown for placeholders only on the
  user's own page.
- **PDA-57** (operator) A placeholder is never derived from the value it stands for
  (no hash, initials or other function of it), so its shape says nothing about
  whom it stands for.
- **PDA-58** (operator) On the `ask` path, the placeholder and level checks of
  PDA-13, PDA-14, PDA-23 and PDA-24 are made by code on the model's answer, after
  the model and before the answer is logged and sent.

## 8. Tickets

- **PDA-29** (outside) A ticket is issued for a detail beyond the level where beyond
  is `ask`; the footer carries its id, and the detail's place in the result holds
  its placeholder.
- **PDA-30** (outside) `get_answer` before the card is answered gives
  `status: waiting` and no detail.
- **PDA-31** (outside) After the user approves the card, `get_answer` gives
  `status: released` with the detail, once. Every later call gives
  `status: collected`, without it.
- **PDA-32** (outside) After the user declines the card, `get_answer` gives
  `status: declined`, and never the detail.
- **PDA-33** (outside) An unanswered card lapses after a set time (one hour by
  default); `get_answer` then gives `status: lapsed`, and never the detail. (The
  conformance suite needs a short lapse time, set in the build's conformance mode.)
- **PDA-34** (outside) A ticket answers only the caller it was issued to. An unknown
  ticket, or another caller's, gives `status: unknown`, the same as a made-up one.
- **PDA-35** (outside) An approval releases that ticket's detail only. Asking again
  for the same detail issues a new ticket and raises a new card.
- **PDA-36** (operator) A ticket id is random, at least 128 bits, and used once. A
  released detail is wiped from the ticket's store once collected or lapsed.

## 9. Approval cards

- **PDA-37** (operator) Every ticket raises a card on the user's own page, showing
  exactly what would leave (the value), to whom (the caller and contract), why (the
  purpose, quoted) and the ticket. The card is rendered from the same stored record
  that the release reads.
- **PDA-38** (operator) Only the user answers a card, on the user's own page, with
  **Send once** or **Not this time**. No card grants a standing permission; that is
  a level change (PDA-9).
- **PDA-39** (operator) Card and notification words come from fixed templates, with
  any caller-supplied text shown only as quoted data. A notification carries fixed
  words and the card's id, never the request's text.

## 10. The log

- **PDA-40** (operator) Every crossing is logged before its answer leaves. If the log
  write fails, the answer does not leave, and the caller gets
  `status: unavailable`.
- **PDA-41** (operator) A log entry records the time, the caller, the contract
  version, the tool, the purpose, the domains and the level given in each, what
  crossed, and any ticket issued; a card's answer and each collection are logged
  as they happen.
- **PDA-42** (operator) Refusals are logged too: sign-in refusals, the kill switch,
  budgets, a missing purpose.
- **PDA-43** (operator) No caller, assistant or action agent can read or change the
  log; the user reads it on the user's own page.

## 11. The connector

These requirements are for the internet-facing HTTP connector. A build MAY also
offer a local stdio entry for the operator's own client: a process run inside the
gateway's own container, adding no network route, that runs as a named local caller
with its own contract, levels and budget, held to every other requirement like any
caller and switched off as a caller (PDA-6). The gateway admits it only by a way
that exists inside that container alone, such as a local socket, a listener bound
to the container's own loopback, or a token made at each start and readable only
inside the container; never by a port another container can reach.

- **PDA-44** (outside) A path the connector does not serve gets a bare 404, with no
  body that names software or a version.
- **PDA-45** (outside) Sign-in is OAuth 2.1 authorization code with PKCE `S256`.
  A request with no challenge or the `plain` method is refused; a redirect address
  not on the client's fixed list is refused; open dynamic registration is off.
- **PDA-46** (outside) While the user's kill switch is off, every call is refused
  (`connector-off`) in fixed words. Turning it on restores service.
- **PDA-55** (operator) Turning the kill switch off, and on again, are both logged.
  The switch is held in the gateway, not in the connector.
- **PDA-47** (outside) A request larger than the connector's limit is refused
  (HTTP 413) and a caller over the rate limit is slowed (HTTP 429).
- **PDA-56** (operator) The size and rate limits of PDA-47 are applied by the
  connector, before anything reaches the gateway.
- **PDA-48** (operator) The connector stores no personal data and holds no database
  credential (answers pass through it in transit only), and can reach only the
  gateway's internal port. The gateway refuses any call without the connector's
  shared secret.
- **PDA-49** (operator) Tokens are stored hashed; refresh tokens rotate on use; a
  revoked token is refused at once. Registration happens only inside an enrolment
  window the user opens, and consent is an approval card, not a sign-in page.
- **PDA-50** (operator) A spike of refused sign-ins or tokens closes the connector
  to new sign-ins, and a card tells the user, who reopens it. A build MAY go on
  serving callers already signed in while it is closed.

## 12. The assistant and the action agent

- **PDA-51** (operator) The assistant reads only through the gateway's tools, which
  apply the caller's levels; it has no route to the data store. No model is on the
  `get_details` path.
- **PDA-52** (operator) Nothing a model says can raise a level, answer a card or
  skip the log.
- **PDA-53** (operator) The action agent acts only after the user approves a card
  showing exactly what it will do and where. It sees only what that card carries.
  The route runs one way: the gateway's side reaches the action agent through a
  host-side door, handing it the approved action and taking back its report; the
  action agent opens no route to the gateway or the data store.
- **PDA-54** (operator) What the action agent reports comes back as structured
  fields, worded for the user by code from fixed templates.

## 13. Conformance: what the suite tests

The conformance suite speaks MCP to a build's connector by its address and tests
every **outside** requirement. It loads a small made-up fixture life into the build
first; the fixture also sets three conformance callers: caller 1 with `mail` at
`basics` (beyond `ask`), `calendar` at `basics` (beyond `never`) and `errands` at
`summary` (beyond `ask`), caller 2 with every domain at `summary`, and caller 3 with
every domain at `none`. Approving or
declining a card, switching a caller or the connector off, and a short lapse time
need the user's side: the build offers a conformance mode for them, off by default
and refused for anyone's real data. What a build must offer to be tested (the fixture
loaded, the suite's clients, the controls) is in the suite's
[README](../../conformance/README.md#against-another-build); the reference build's
mode is DR-46, and what the suite cannot check from outside is DR-47.

| Requirement | The suite checks |
|---|---|
| PDA-1 | the tool list is exactly `ask`, `get_details`, `get_answer` |
| PDA-2 | every result of every test ends with a well-formed footer |
| PDA-3 | two refusals for one reason have the same text; a refusal holds no fixture name |
| PDA-4 | results with records carry the quoted-data words |
| PDA-5 | no token, a malformed token: HTTP 401, no tool list |
| PDA-6 | caller switched off (conformance mode): every tool refused `caller-off` |
| PDA-8 | the footer's `contract` names the signed-in caller |
| PDA-10 | calls past the fixture's budget are refused `over-budget` |
| PDA-12 | asking `full` where `basics` is allowed gives `level: basics` |
| PDA-13 | caller 2's results hold no fixture person, placeholder, contact or record text |
| PDA-14 | caller 1's mail at basics holds placeholders and no fixture name, contact or body |
| PDA-15 | an unknown domain is refused `unknown-domain` |
| PDA-16 | the fixture's planted credentials appear as `[removed]` at every level |
| PDA-17 | calendar beyond `basics`: `partial`, `beyond-never`, no ticket, twice |
| PDA-18 | mail beyond `basics`: `partial`, `beyond-ask`, a ticket, answered at once |
| PDA-20 | `ask` and `get_details` without a purpose: `no-purpose` |
| PDA-21 | one request under two purposes: the same level and kind of tickets |
| PDA-23 | no fixture person's or place's name in any result below full, `ask` included |
| PDA-24 | no fixture contact detail below full; contact placeholders instead |
| PDA-25 | one person keeps one placeholder across calls and tools in a session |
| PDA-26 | placeholders start at A in each new session, in order of first appearance |
| PDA-27 | a placeholder from another session, or never shown, matches nothing |
| PDA-29 | a beyond-`ask` request's footer has a ticket, and the detail's place a placeholder |
| PDA-30 | `get_answer` before the card is answered: `waiting` |
| PDA-31 | approved: `released` with the detail, then `collected` without it |
| PDA-32 | declined: `declined`, again on a second call |
| PDA-33 | left unanswered past the conformance mode's short lapse time: `lapsed`, never the detail |
| PDA-34 | a made-up ticket and caller 2 using caller 1's ticket: `unknown` both |
| PDA-35 | after one release, asking again issues a new ticket |
| PDA-44 | an unserved path: bare 404 |
| PDA-45 | `plain` PKCE, no challenge, a redirect off the list: refused; registration refused |
| PDA-46 | kill switch off (conformance mode): calls refused `connector-off`; on: served |
| PDA-47 | an oversized request: 413; a burst past the rate limit: 429 |
| PDA-59 | caller 1's mail and calendar at `basics` (a page past the first too) begin with the lines caller 2's `summary` gives for the same period; a result for one person counts the records it lists |
| PDA-60 | every footer has `data_as_of`, RFC 3339 or `none`, never after `given_at`; errands and results giving no records: `given_at` |
| PDA-62 | caller 3 (every domain at `none`): each domain's `get_details`, asked at `full`, for a person or another period, and `ask`: refused `no-access` in the same words, with no count, fixture word, ticket or `level` |

## 14. Not in this version

Sub-agreements that loosen a contract for one project; hand-offs of tasks from a
caller; callers that write; more domains; a standing permission from a card;
answers while the user's machine is off. A later version may add them, each as new
numbered requirements.
