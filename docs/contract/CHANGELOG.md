# The Personal Data Ark contract: changelog

The contract is versioned apart from the code. A version changes when the meaning
of a requirement changes; wording fixes that change no meaning are noted as such
and keep the version. Requirement numbers are never reused.

## 0.2 (draft, 2026-11-20; the user's decision of 2026-11-20, "gold first": G2, DR-258 to DR-263)

New requirements, so the version changes (0.1 was never released; a build meeting 0.1 does not yet meet 0.2):

- **PDA-59** (outside, §5): a `basics` or `full` result begins with the `summary` lines for the same records,
  worked out as `summary` works them out, with its meanings at every level (mail waiting on a reply: the
  account's answered flag alone, at `full` too); at `full`, where a record's own "replied" reads otherwise,
  one line says which is which. The level table's `basics` and `full` rows say so. Nothing a level may show
  widens: the lines are `summary`'s, which every level may see.
- **PDA-60** (outside, §3.2): a new footer key, `data_as_of`, always present: how fresh the records given are
  (for mail and the calendar, the oldest last good read of their sources, or `none`; for errands, live, and a
  result that gives no records, `given_at`). PDA-2's footer carries it.
- **PDA-61** (operator, §5): every term a result uses is defined in one place the build ships with, with the
  stored field it comes from, and given to the assistant and in `get_details`'s description where the entry
  holds them.

The conformance suite checks PDA-59 and PDA-60 (§13's table), and its footer check (PDA-2) knows `data_as_of`.

Amended in the same draft before release (G2's review, DR-261, DR-263; 0.2 was never released, so the version
stays): PDA-59 speaks of `get_details` results and says a released ticket's detail need not carry the counts;
PDA-61 gives the terms in every entry's `get_details` description, the internet-facing connector's included (it
no longer allows an entry to leave them out); PDA-60's "never later than `given_at`" is unchanged and the reference
build now holds it when its sources' clock runs ahead. §1 and §14 say "this version" for "v0.1".

Amended in the same draft before release (the user's decision of 2026-12-15, DR-391; 0.2 was never released, so
the version stays): a fourth level, `none`, below `summary`. §5's table gives its row and says beyond applies from
`summary` up; **PDA-62** (outside, §5) is new: a domain at `none` is refused (`no-access`, a new reason in §3.2) in
fixed words before any record is read, with no count, record, ticket or card whatever beyond says, and `ask` reads
nothing of it (refused alike where every domain is at `none`). **PDA-11** changes meaning: a new caller starts at
`none` in every domain, not `summary`. PDA-12 says the levels a caller may ask for. §13's fixture adds caller 3,
every domain at `none`, and the suite checks PDA-62 with it; its footer check knows `no-access`.

## 0.1, amended before release (the user's decision of 2026-11-20, "gold first", DR-245)

§5: a calendar result covers the days the data store keeps the calendar's occurrences for; a period
reaching past them is answered for its days inside, with one fixed line after the records naming those
days. Nothing a result may show widens; no requirement's meaning changes, so the version stays 0.1
(draft) and the conformance checks need no change.

## 0.1, amended before release (the user's decision of 2026-11-18, DR-104)

Below `full`, mail shows no thread, and a message is "replied" (and leaves a summary's count of mail
waiting on a reply) only where the mail account's own answered flag (IMAP `\Answered`) is set; no
header a sender writes (Message-ID, References, In-Reply-To) changes a count, the order, a page, a
ticket's records or a line (§5's table, PDA-13, PDA-14). Rounds 3c and 3d of the whole-system review each
found another way for those headers to tell whether the user had corresponded under an id a stranger
guessed. What a result below `full` may show narrows; 0.1 has not been released, so the version stays
0.1 (draft); the conformance checks need no change.

## 0.1, amended before release (round 3 of the whole-system review, 2026-11-17)

§7: a contact detail in a record's words below `full` reads as the fixed word of its kind, with no
number and no owner (`[an email]`, `[a phone]`, `[an address]`, as is a detail of no one the store
knows anywhere below `full`), no longer `[email of someone]` and `[phone 2 of someone]`: a number counted across a result's records told whether a detail one record's
words held equalled another's, so anyone who could put a guess in a record could test it against the
user's own words. Text in a record's words shaped like a placeholder (`Person B`) reads `[a person]`.
PDA-24 still asks a contact placeholder; what it shows narrows. 0.1 has not been released, so the
version stays 0.1 (draft); the conformance checks' contact pattern now takes the fixed words too.

## 0.1, amended before release (the user's decision of 2026-11-17, "item 6")

The wording of `basics` changes: people appear as placeholders through a record's structured fields
(a sender, recipients, an event's people), and a record's words (a subject, a title, a place) are
placed without asking the data store, a name there reading `[a person]` and a contact detail a
contact placeholder of no one (§5's table, PDA-14, §7, PDA-23). Three reviews found that reading a
record's words against the data store let anyone who can put words in a record test whether it holds
a person. PDA-14 and PDA-23 still forbid any real name below `full`; what they allow narrows. 0.1 has
not been released, so the version stays 0.1 (draft); the conformance checks need no change.

## 0.1, amended before release (the security review, 2026-11-13)

PDA-50 said a spike of refused sign-ins or tokens "closes the connector". A spike close that shut
out callers already signed in let anyone with a few addresses lock the user's own client out with
made-up tokens, so the requirement now closes the connector **to new sign-ins** and lets a build go
on serving callers already signed in. This narrows what PDA-50 asks; 0.1 has not been released, so
the version stays 0.1 (draft). No other requirement changes.

## 0.1, a wording note (stage H2, 2026-11-12)

Section 13 now points to what a build must offer the conformance suite (its README) instead of
saying the conformance mode's shape is to be settled; no requirement's meaning changes, and the
version stays 0.1.

## 0.1 (draft, 2026-11-11)

The first version. Requirements PDA-1 to PDA-58:

- The caller's interface: three tools (`ask`, `get_details`, `get_answer`) and the
  footer every result ends with (PDA-1 to PDA-4).
- Callers and contracts, with budgets and a starting level of `summary`
  (PDA-5 to PDA-11).
- Levels `summary`, `basics` and `full`, and what happens beyond them: `ask` or
  `never` (PDA-12 to PDA-19).
- A purpose with every question, which never raises a level (PDA-20 to PDA-22).
- Placeholders, stable within a session and never derived from the value
  (PDA-23 to PDA-28, PDA-57, PDA-58).
- Tickets, released once and only after the user's approval (PDA-29 to PDA-36).
- Approval cards (PDA-37 to PDA-39).
- The log, written before any answer leaves (PDA-40 to PDA-43).
- The connector's sign-in, guards and kill switch (PDA-44 to PDA-50, PDA-55,
  PDA-56).
- The assistant and the action agent (PDA-51 to PDA-54).

Of these, 33 are marked **outside** and are listed for the conformance suite in
section 13; 25 are marked **operator**.

Revised in review, before release (still the draft 0.1):

- Requirements whose clauses a caller cannot observe were split, keeping their
  numbers for the outside part and adding new numbers for the operator part:
  PDA-23's "checked by code after any model" became PDA-58; PDA-26's "never derived
  from the value" became PDA-57; PDA-46's "both are logged" became PDA-55;
  PDA-47's "before anything reaches the gateway" became PDA-56.
- PDA-33 (`lapsed`) is marked **outside**: a caller sees it; the suite needs a
  short lapse time in the build's conformance mode.
- PDA-5 and section 11 are scoped to the internet-facing HTTP connector; a local
  stdio entry, run inside the gateway's own container and signed in as a named
  local caller, is described in section 11. (Wording fixed in a later review: the
  entry runs inside the gateway's container, not merely on its network, and the
  gateway admits it only by a way that exists inside that container; no meaning a
  caller can observe changed.)
- PDA-48 says the connector stores no personal data, which passes through it in
  transit only.
- PDA-53 says the route to the action agent runs one way: the gateway's side
  drives a host-side door; the action agent opens no route inward.
- PDA-27 says what `person` gets where the domain is at `summary` for the caller:
  `bad-request`, in fixed words that are the same whether the placeholder exists
  or not. A clarification: it reveals no more than "no records" did, and no
  meaning a caller relies on changed.
- Section 7 gives the contact placeholders' other forms (`[phone 2 of Person A]`
  for a second detail, `[email of someone]` for an address of no one the store
  knows). Wording only: still a placeholder, never the value.
