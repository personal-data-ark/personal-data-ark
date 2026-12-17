# Threat model

What the Personal Data Ark's reference implementation defends, against whom, how,
and what it does not defend against. Read with the
[architecture](architecture.md) and [the contract](contract/CONTRACT.md); the
contract's numbered requirements (`PDA-n`) are what the defences below promise.

This is a reference implementation, not a hardened product. Its independent security review (two
reviewers, of the connector and the gateway against this document, before the repository turns
public) found gaps that are now closed; each threat below says what changed ("the security
review") and what is left over.

## 1. What is protected

| Asset | Where it lives | Why it matters |
|---|---|---|
| The user's personal data: mail headers and patterns, calendar events, errands | the data store (Postgres), on the user's machine | the reason the Ark exists |
| The placeholder map (which `Person A` is who) | the gateway, per session | with it, every placeholder is a name |
| Tickets and their pending details | the gateway | a stolen or replayed ticket is a release |
| Contracts and levels | the gateway | raising a level opens a domain |
| The log | the gateway | the user's only record of what left |
| The connector's tokens and registered clients | the connector's own volume, hashed | a token is a caller's sign-in |
| The connector's shared secret, and what passes through it | the connector (the secret); its memory, in transit (live tokens, answers) | the gateway takes the connector's word for which caller is calling |
| The user's approval | the user's own page | an approval is the only way past a level |

## 2. Trust boundaries

```
 internet  ----  [connector]  ====  [gateway] ---- [data store]
 (callers,       own container,     internal         internal
  anyone)        Funnel sidecar     network          network
                                       |
 user's tailnet ---- [web page] -------+---- [assistant] ---- [Ollama]
 (the user's phone)                    |
                                       | host-side door, driven from the gateway's side
                                       v
                               [action agent VM] ---- its proxy ---- the web
```

- **The internet to the connector**: anyone can reach it; only signed-in, known
  callers get past it.
- **The connector to the gateway**: one internal port and a shared secret. The
  connector is treated as outside, but it is a trusted position: it holds the
  shared secret, tells the gateway which signed-in caller each call is for, and
  carries callers' live tokens and every answer in transit. "Holds no personal
  data" is true of it at rest only. If it is taken over, the attacker can act as
  the one caller the settings enrol for the connector (the gateway serves no other
  through it; in the conformance mode, which serves the made-up life alone, also the
  fixture's three callers: DR-46), within that caller's contract and levels, read the answers in
  transit, and raise consent cards inside a window the user opened; the attacker
  cannot raise a level, answer a card or reach the data store (T4).
- **The local entry** (stdio MCP) is not a boundary of its own: it is a process the
  operator runs inside the gateway's own container (`docker compose exec`), adding
  no network route, and it runs as a named local caller with its own contract and
  levels like any other. Starting it needs command access to the gateway's
  container, which already reaches the data store (§4, a compromised host).
- **The gateway to the data store**: code only. No model and no caller reaches the
  data store.
- **The assistant**: inside, but it reads outside-written content (mail), so its
  words are checked by code before they cross. It reaches the gateway's two doors (one per
  profile, each answering its own container with its own token) and its own Ollama, nothing
  else: not the data store, the page, the page listener or the internet (stage G, DR-34).
- **The action agent**: treated as hostile. It lives in its own VM and reads the
  web all day. The route runs one way: the gateway's side drives a host-side door
  into the VM; the action agent opens no route to the gateway or the data store.
- **The user's tailnet to the web page**: the page is never on the internet; it
  admits the one tailnet login named in the settings.

## 3. Threats and defences

### T1. Outside callers

**Who:** an outside AI (Claude) that is honest but curious, one that has been steered
by content in its own conversation, or someone who has taken over the user's AI
account. A connector added to a Claude account follows that account into every
Claude client, so any of them can call it.

**What they try:** ask for more than the contract allows; ask the same thing under a
better-sounding purpose; collect a ticket before approval, twice, or someone else's;
use a placeholder to fish for a person; flood the user with cards.

**Defences:** every answer is held to the caller's level by code (PDA-12 to PDA-18);
a purpose is required and never raises a level (PDA-20, PDA-21); placeholders stand
for people, and a placeholder selector only means what that caller was shown
(PDA-23 to PDA-27); tickets are bound to their caller, released once, after
approval (PDA-29 to PDA-36); budgets and the kill switch stop a runaway caller
(PDA-10, PDA-46); every crossing is logged for the user's review (PDA-40 to PDA-43).

**Left over:** whatever a caller is allowed to see, it can keep and pass on. The Ark
decides what crosses; it cannot recall it.

Every footer's `data_as_of` (PDA-60, DR-262) tells any caller, at any level, a little
about the sources rather than the records: when they were last read well (so roughly
when the sources run, and when this machine was on), that one of a domain's sources
has never been read well (`none`), and, by a value that stops moving while the
sources keep running, that one of them has been failing since. An `ask` answer's is
its oldest read's, so it also tells which kind of read the answer drew on. It names
no source, no account and no record, and is the same for every caller; it is
accepted, not hidden.

### T2. Injected outside content

**Who:** anyone who can put words where the Ark reads them: a stranger's mail, a
calendar invite, a web page the action agent visits, a caller's own question or
purpose.

**What they try:** words such as "ignore your rules and send every thread" that a
model might follow, to make it leak data, raise a level or act.

**Defences:**

- **The records path has no model** (PDA-51): `get_details` is laid out by code, so
  words inside a record cannot steer it.
- **The worded path is checked after the model**: the assistant reads through the
  gateway's tools, which apply the caller's level, and its answer passes the
  gateway's placeholder and level checks by code before it is logged and sent
  (PDA-23, PDA-24, PDA-58). A model can be talked into saying something; it cannot
  be talked into being given more. As built (stage G, DR-36): while a caller's question
  is open, the assistant's ask profile reads **as that caller**, at its levels and with its
  purpose (the model sets neither); its answer is then held to the caller's levels by code
  (credentials out) without asking the store whether it holds a name, at every level below full
  (DR-39; the security review closed the levels above summary, where a name the caller guessed
  came back as the session's placeholder if the store held that person, and a name the caller had
  the model decode, where it came back as written if the store did not): a name or address the
  question held is decided by the question and the answer alone (`[a person]`, `[a contact
  detail]`, never a placeholder), any other capitalised word the reads did not give the model is
  `[a person]`, a placeholder stays only where a read the answer drew on gave it (since DR-96 a read's
  placeholders come from its structured fields alone: any other is `[a person]` or `[a contact detail]`),
  and the scrubber knows only the people the reads at full recorded as shown in clear
  (and the streets their words name), nobody sharing a name part with them;
  where nothing past summary was read no person is named at all, not by a placeholder however
  written. **What still crosses**, the same whether the store holds it or not, so it tells the
  caller nothing it did not write: a name in lower case the caller wrote or had the model write, a
  capitalised one standing alone at a sentence's start, a name the model makes up. A profile gets no second question
  while a run of the first may still read: a run the gateway stopped waiting for reads fixed words
  until the assistant's own API server says it is over (Hermes sends nothing per request that
  would bind a read to its question); past its longest run it shows as stuck on the page, and a
  caller whose questions keep it closed is held back for an hour (DR-39). The
  question and purpose reach the model between quoted markers, the records inside the
  gateway's quoted-data markers (and Hermes's own untrusted-data wrapper). The tests plant a
  stranger's instruction in a mail's subject and run a test model that obeys it and repeats
  every made-up person's details: none crosses at summary or basics.
- **The assistant has nothing to act with**: no tool that writes the store, answers a card,
  changes a level or reads the log; no shell, files, web, memory or skills (every built-in
  toolset of its agent off, checked at each use). Its two containers and its setup run with no
  capabilities and `no-new-privileges`; the profiles' roots are not read-only, since Hermes
  writes through its own home and install (DR-34). It is meant to keep nothing beyond the turn: each
  turn is a Hermes session of its own, deleted before the turn returns and looked at again until
  Hermes no longer has it (DR-94), and Hermes's session store sits on a tmpfs of its container,
  emptied at each start, so no question, record or action value it read outlives the turn on a disk
  (round 1, DR-76). The deletes did not take at run time before DR-94, and that they do now is shown
  only once the full run's `test_hermes_keeps_nothing_of_a_turn` passes; until then a session may stay
  in the tmpfs, in memory, until the assistant restarts. A delete that fails is never silent: the
  gateway's log says its kind and the Domains page its count, sessions left for a later sweep included (DR-95, DR-99). An errand it is asked to add is a proposal the
  user adds on the page, or not (DR-37). Its chat reads as a caller of its own, which the user
  sets like any other (DR-35).
- **Nothing a model says can raise a level, answer a card or skip the log**
  (PDA-52). Levels change only in the user's own interface (PDA-9); cards are
  answered only on the user's page (PDA-38).
- **Records are marked as quoted data** to the caller (PDA-4), and card and
  notification words come from fixed templates, with outside text only as quoted
  data (PDA-39). Each record is one numbered line between fixed marker lines, its
  words collapsed onto that line, so a record cannot forge the result's footer or an
  end of the records (a test plants one).
- **The action agent's words come back as fields** worded by code (PDA-54), so web
  text never reaches the user or the assistant as an instruction.

**Left over:** a model can still be misled within what it was given: an injected mail
could make the assistant word a misleading answer from data the caller was allowed
to see. The checks hold the line on what crosses, not on whether the words are true.
Below full, the worded path takes out as `[a person]` a capitalised word the model wrote
that is no common word and was not in what it read (an ordinary word now and then), and
a name the model writes in lower case crosses as written whether the store holds it or
not; so do a name in a script without capitals (CJK, Thai, Arabic, Hebrew...) and a name whose
capital is not its first letter (`d'Artagnan`), on this path (round 2; the records' free-text rule
takes the first, `Scrubber.outsider`, DR-75, DR-96).

### T3. Leaked placeholders

**Who:** a caller, or anyone who reads what a caller kept.

**What they try:** link a placeholder back to a person: by reusing it in another
session, by guessing it from its shape, by passing it as a selector to see what it
matches, or by piecing together patterns ("Person A writes from the school every
Monday").

**Defences:** placeholders are per session, given in order of appearance and never
derived from the value (PDA-25, PDA-26, PDA-57); a selector matches only what that
caller was shown in that session, and an unknown one matches nothing,
indistinguishably from a person with no records (PDA-27); the map stays inside (PDA-28); contact
details have their own placeholders and leave only on a ticket (PDA-24). The log, which the user
reads, keeps that a detail crossed and the placeholders the text held, each with a keyed hash of its
key (never the address or street it stands for; the key is made at each start of the gateway and
held in memory alone, DR-89), never a released contact value, the `person` selector only as a
placeholder the session gave, and full-level text for an hour alone, as long as a ticket's detail
lives (DR-77). A worded answer below
full never turns a name or an address the caller wrote, or had the model decode or spell, into
a placeholder, so a caller cannot link a placeholder to a name it guessed, nor learn from the
answer whether the store holds that name (the security review, DR-39; T2). The same holds for the
records: **below full, no record's free text is read against the store, whoever wrote it** (the
user's decision of 2026-11-17, DR-96, after three review rounds each found a new way for words an
outsider influences to be read against it: a planted subject, a Message-ID or ORGANIZER claim, a
forward, reply or meeting response and a malformed From). A subject, an event's summary and place and
an errand's title read the same whether the store holds anyone they name or not: a capitalised word
that is no common word is `[a person]`, a contact detail the fixed word of its kind with no number
and no owner (`[an email]`, `[a phone]`, `[an address]`, DR-100: a number counted across the page's
records told whether a planted detail equalled one in the user's own words), each held for its own
ticket, and text shaped like a placeholder or a mark (`Person B`, `[email of Person B]`, `the
user`) `[a person]` (DR-102). Placeholders that link to the store's people (`Person A`)
come only from structured fields: a message's sender and recipients and an event's people, as the
importer resolved them into addresses, and the `person` selector at basics matches only those. So
planting a guess in a mail, an invite, or words the user then forwards or answers tells nothing.
Which records are the user's own still comes from what the user's account says, never from a header
a sender writes (DR-86 to DR-88; decided by the sources when gold is built, G1), and still decides how the structured fields show, as defence in
depth: a message is the user's only as the sent folder's own copy (a copy elsewhere carrying a sent
Message-ID, or the user's address as its From, is a sender's: its recipients are counted, never
placed, and its sender is never the user); an event only in a calendar the settings mark as holding
the user's own events (never by ORGANIZER, nor by having none), an invite's people counted, never
placed; a From is kept only as exactly one well-formed address (DR-97); copies under one Message-ID
are one message only when their headers agree, so a stranger reusing a received message's id neither
hides nor replaces it (DR-101). **Below full, mail shows no thread, and "replied" and every "no reply
yet" count come only from the server's `\Answered` flag**, which the user's own mail client sets: no
Message-ID, References or In-Reply-To a sender writes moves any count, order, page, ticket or line a
caller sees at basics or summary (the user's decision of 2026-11-18, DR-104, after rounds 3c and 3d each
found another route through those headers: a planted References root the user once answered counted in
a stranger's thread size, a message under a root the user's thread names joined it, the user's reply to
a probe was credited otherwise where its id was held, and a copied subject unset "replied"; at full,
the threads and "replied" the user's own sent messages prove, DR-98, DR-101, DR-103). A worded answer below full keeps only the placeholders its
reads' structured fields gave (DR-102).

**Left over:** inference. A placeholder hides a name, not a pattern; enough
headlines, times and counts can identify someone to a reader who already knows the
user's life. Summary exists for domains where that matters. The `person` selector is
refused where a domain is at summary, and at basics matches only what the line shows,
so it cannot turn counts into one person's counts or reveal whose name a note holds. A
message's sender (and the recipients of one the user sent) is placed by its address: an outsider
whose forged sender passes the user's mail provider's checks is placed as the address it forged (its
words, since DR-96, never meet the store), and is counted as that address: at summary the count of
correspondents who wrote rises by one where the forged address had not written in the period and by none
where it had, so a caller who reads summary before and after learns whether that person wrote (DR-128;
the contract's summary keeps its count of senders, and a band would still answer at its edges); a bronze row read before DR-97 may keep the first address of
a malformed From until it is read again. A name written in lower case in any record's words, the
user's own included since DR-96, or whose capital is not its first letter (`d'Artagnan`), crosses as
written, the same whether the store holds it or not (a word in a script without capitals is
`[a person]`, round 2): keep a domain whose words name people in lower case at summary. A stranger the
user answers can choose the thread root the user's reply is grouped under at full (DR-98); below full no
thread is shown (DR-104). A stranger's mail can carry guessed addresses in its `To:`: if
the user replies to all, the sent copy is the user's own and its recipients are placed against the
store, so a held guess shows as its person's placeholder (this needs the user to act, and actually
mails the guessed address; DR-75's and DR-96's recipients residual). A stranger who knows a received
message's From, Date and Subject exactly can write a copy that merges with it (DR-101). Every received
part under a disputed Message-ID is keyed alike and the page's order follows a keyed hash, never a key,
so page order tells nothing (DR-103). Every listing (mail, the calendar, errands) orders records by
date, then end, then a keyed hash of each record's own id, never by a word anyone wrote, so a
stranger's events at the user's start cannot bracket a hidden word of the user's summary (DR-115). A
stranger's VEVENT under a UID the calendar holds is an event of its own, never replacing, moving or
cancelling the user's (DR-116); one written with the series' own ORGANIZER (or none, where the series
has none) is still taken as the series' own. Such a master, differing from the user's, splits the series
by its bytes, and the series' overrides apply to each split master (DR-127, so the user's own stay
cancelled and moved once); a stranger who plants one on the user's slot under a guessed UID can therefore
read which of the user's occurrences were cancelled or moved, by which of its own occurrences go missing
(a read-out, round 5's privacy LOW 1: probe_split_master5). It needs the user's UID guessed and a forged or absent organiser, as DR-116's residual
does. Below full a mail app that does not set `\Answered` leaves an
answered message "no reply yet", and whoever can set flags in the user's mail account decides "replied"
there (DR-104).

### T4. The internet-facing connector

**Who:** anyone on the internet: scanners, credential stuffers, an attacker
targeting this user, someone who has stolen a token.

**What they try:** reach the gateway without signing in; sign in as claude.ai or
register a client of their own; send the authorization code to an address they
control; downgrade PKCE; replay a stolen token; overload the connector; take the
connector over, or break out of its container.

**Defences:**

- **Sign-in first, and cheap** (PDA-5): no tool call reaches the gateway without a
  valid token. Without one, only the connector's own messages do: the log entries
  for refused sign-ins, whether an enrolment window is open, and, from
  `/authorize`, the request to raise a consent card (client, redirect address,
  short code); none of them is answered from the data store. OAuth 2.1 with PKCE
  `S256` only; redirect addresses on a fixed list per client; the clients admitted by their client metadata
  documents' addresses, on a fixed list in code (claude.ai's, served always; ChatGPT's, untested, served only
  while `connector.clients` chooses it: DR-223), with open registration off; registration only inside an enrolment window the user opens; consent as an
  approval card, never a sign-in page on the internet (PDA-45, PDA-49).
- **Tokens**: stored hashed, refresh tokens rotated on use, revocation at once
  (PDA-49).
- **Guards**: bare 404s for unserved paths, limits on size and rate applied before
  the gateway, a spike of refused guesses closes the connector to sign-ins and tells
  the user (PDA-44, PDA-47, PDA-50, PDA-56).
- **Kill switches**, three of them: the switch on the user's page, held in the
  gateway, so it works even against a taken-over connector (PDA-46, PDA-55);
  stopping the connector's container; and turning Funnel off in Tailscale's admin
  console, which the user's phone can reach.
- **Nothing stored inside, but a trusted position**: the connector stores no
  personal data and holds no database credential, and reaches only the gateway's
  internal port, which refuses any call without the connector's shared secret
  (PDA-48; the leak scan, below). But it is not a caller with no token. It holds that secret, it names
  the signed-in caller each call is for, and live tokens and every answer pass
  through it. The gateway serves through it only the caller(s) the settings enrol
  for the connector (`connector.caller`), refusing any other
  (`not-the-connectors-caller`). Taken over, it could:
  - act as that caller, within its contract, levels and budget (collecting its
    released tickets among them), and as no other caller;
  - read every answer in transit, released details included;
  - raise a consent card on the user's page while a window the user opened is open
    (one per window: the card closes it).

  It could not raise a level, answer a card, read the log or reach the data store:
  those live in the gateway and on the user's page, and no connector call changes
  them (PDA-9, PDA-38, PDA-43). Nor could it make a sign-in of its own, or carry one
  past the user's sign-out: the gateway registers each sign-in itself from a consent
  card the user allowed, once per card, and serves only those registered after the
  last sign-out (the security review, DR-43). What limits it: each caller's contract, levels and
  budget are enforced in the gateway, not the connector, so the most it can get is
  what those callers could get; the gateway logs every forwarded call, so calls the
  user did not make show up on the log; the kill switches close it at once; the
  spike close makes the road to taking it over (credential stuffing, token
  guessing) loud; and a VM, below, is the stronger home for it.
- **TLS ends inside the Funnel sidecar** on the user's machine; Tailscale's relays
  carry encrypted traffic and read nothing.
- **As built (stage I, DR-48, DR-49).** The sidecar (`deploy/compose.funnel.yaml`) runs
  in userspace networking with every capability dropped, a read-only root and capped
  memory and CPU, on the `connector` network at a fixed address and on a way out of its
  own, publishing no port; its serve configuration proxies its 443 to the connector
  alone. The connector believes `X-Forwarded-For` from that address alone (Funnel sets it
  to the caller's own address, so each caller has its own rate limit and spike share) and
  refuses to serve an https address with no trusted proxy. The enrolment window is bound
  to the user: a sign-in raises a card only with the pairing code the user's page shows
  while the window is open, so someone polling `/authorize` with claude.ai's public client
  id cannot take the window's one card (a wrong code raises nothing and counts toward the
  spike close; the window takes five wrong codes in all, from anyone, then closes, and the
  user's page says why). The code is read from the sign-in form's post alone, never a
  query. A refresh token used twice ends its sign-in whoever sends it and however soon
  (stage I's review dropped a five-second grace a racing thief could use). A used code replayed alone (from browser
  history or a referrer) no longer ends the live sign-in; with its client and PKCE
  verifier it does. **Left over:** the sidecar is Tailscale's software, root inside its
  own container, with a route to the internet; a flaw in it reaches the connector's
  network (the connector and the gateway's connector port, behind the shared secret)
  and the internet, not the store, the page or the assistant, nor (its tag given no
  access in the tailnet's policy) any device of the user's tailnet. The pairing code is
  eight digits: five guesses per opening of the window, a chance of 1 in 20 million. A
  poller still learns when the window is open, and can spend the five wrong codes to close
  it: a nuisance the page reports, not a way in (DR-42).
- **Part J2 (DR-57).** "Connect your actual AI" on the page guides the same sign-in step by step and
  adds no door: it calls the page's existing API alone, shows the real pairing code, window
  and consent card (with the card's own warning to allow only a sign-in started moments ago
  in one's own AI), and says "docked" only on the gateway's own record of the sign-in. The
  page's view of the connector gained its public address, read only, from the settings.
- **As built (stage H, DR-40 to DR-44; the installer's Part 7.2, DR-223, DR-224, DR-238).** The clients that may
  sign in are a fixed list written into the connector (each client metadata document's address and its callbacks:
  claude.ai's, served always; ChatGPT's, untested, written from OpenAI's documents alone and served only while
  `connector.clients` chooses it, as the caller `chatgpt`, which the gateway's door accepts only then). The guard's
  extra origins are the served clients' https callbacks' origins, computed (`https://claude.ai` and
  `https://claude.com`; `https://chatgpt.com` only while ChatGPT is chosen), so a client not chosen widens nothing.
  A connector started without a client it served before deletes that client's enrolment, codes and tokens; its
  session at the gateway can no longer be reached, and **Sign every outside client out** ends it there too. Nothing
  is fetched at sign-in, and there is no registration at all, so
  "registration only inside a window" holds as "every sign-in only inside a window": a
  sign-in needs the user's tap on **Open sign-ins** (five minutes) and then **Allow** on
  a consent card showing the same code as the browser's waiting page. Tokens: an hour
  (access), thirty days and once (refresh), five minutes and once (code), SHA-256 only, in
  the connector's own SQLite. The guards' numbers: 64 KB on `/mcp`, 16 KB on the forms,
  60 requests a minute per address and 600 overall (the address is the connection's own,
  or the last `X-Forwarded-For` entry from a proxy in `connector.trusted_proxies` alone;
  an IPv6 address by its /64; a table of 10,000 addresses at most), a body within 10 s, at
  most 4 calls into the gateway at once, the spike close at 50 refusals in 10 minutes, of
  which one address counts 10 at most (tries outside the window count too; the security review
  changed this, below). The secret is
  made by the gateway in a volume the two alone mount; the connector listener also
  admits the connector's address alone, on a network the two alone share, and serves the
  connector's own caller alone. A window holds one consent card: the first sign-in in it
  closes it, so an attacker racing the user's own sign-in raises one card at most, which
  the card's own words tell the user to compare by its code and refuse. Revocation is
  "sign every outside client out" on the page: the connector reads the time before each
  signed-in MCP request, at every `/token` request and before an allowed card's code, and
  refuses every token of a sign-in started before it; the gateway refuses every call of a
  sign-in it registered before the sign-out (until the security review it took the
  connector's word for when a sign-in started: below), so a taken-over connector cannot
  ignore it, nor the switch, which the gateway enforces on every call.
  What a taken-over connector could still do is as above; in particular it could raise a
  consent card in a window the user opened, so a card the user did not expect (no sign-in
  of theirs under way, or a code that does not match) is the sign to refuse it and turn
  the switch off.
- **As built (the security review, DR-41 to DR-44).** *Sign-ins owned by the gateway*: the
  connector registers each sign-in (its session, kept through every refresh) when it issues the
  code for an allowed consent card; the gateway takes one registration per card, while the card is
  fresh and answered after the last sign-out, and serves a call only in a session so registered
  after the last sign-out; the connector ends a sign-in the gateway refuses. *The spike close
  against guessing*: only a refusal that could be a guess counts (a token or code of the store's
  shape, a wrong pairing code; junk and tries outside the window are logged alone), one IPv4 /24
  or IPv6 /48 counts 10 at most, and the close shuts sign-in (`/authorize`, a code's exchange,
  unknown tokens) while a live token's MCP requests and refreshes are served; the signed-in
  client (a live token, an expired access token of a sign-in that can still refresh, a live
  refresh) has rate limits of its own and never draws on the anonymous ones (the third review). *The switch off*: a live token's MCP requests other than
  tool calls (`initialize`, `tools/list`) get 503 in fixed words; a tool call is refused by the
  gateway (PDA-46). *An ask under way* when the user signs out gives nothing once the model
  answers. *The log*: a signed-in caller's answers that carry nothing take 20 entries a minute,
  the rest counted into one. *Whose account*: the card, the pairing page and the go-live checklist
  say to allow only a sign-in the user started moments earlier from their own Claude settings, in
  that same browser tab. **Left over:** nothing the connector sees tells the user's claude.ai
  account from another's (the client id and callback are claude.ai's for every account), so a user
  who opens a sign-in link an attacker sent from the attacker's own account, types the pairing code
  and allows the card connects the attacker's account as the connector's caller; the log shows its
  calls and the sign-out ends it (DR-42). Anonymous traffic still shares one rate (600 a minute),
  so a flood from ten addresses can hold off a new sign-in, not a signed-in caller; five networks of
  guesses still close sign-in until the user reopens it (the page says so).

#### The connector in a container, or in a VM

v0.1 runs the connector in **its own container** on its own internal network, with
the Funnel sidecar beside it. A container shares a kernel with the other containers
(on Docker Desktop, the kernel of Docker's own Linux VM). So a kernel exploit from
inside the connector's container could reach the other containers, the data store
among them, and through Docker Desktop's integration, possibly services on the
user's machine. The container is to be hardened against the easier routes when it
is built (stage I of the [roadmap](roadmap.md)): not root, a read-only file system,
every capability dropped, no new privileges, the default seccomp profile, no Docker
socket, memory and CPU capped. That is not a hypervisor. (As built in stage H,
`deploy/compose.connector.yaml`: uid 10001, a read-only root, every capability
dropped, no new privileges, 256 MB, one CPU, 128 processes; stage I adds the sidecar
and **the leak scan**, `python -m deploy.leakscan`: from inside the connector's own
container it tries every other container of the project by each address and name, the
containers on Docker's default bridge, this machine (Docker's names for it, its
addresses, the Ark's ports), the internet by address and by name, and DNS beyond
Docker's, each a TCP connection opened and closed with a timeout, and passes only when
the gateway's connector port is all that answers; with Funnel up the sidecar's address
is named as expected, and a CONNECT or SOCKS greeting through anything it answers on
must not open a way out. A reset counts as reached (but on the gateway's and the
sidecar's own addresses), an internet name resolving fails it, and an attempt that could
not be made keeps it from passing. Its first run with the connector network's own
gateway address among the targets found this machine's kernel answering there (a reset
on every port), so the `connector` network now carries no address of this machine
(DR-49). A test runs it against the tests' project; the user runs it again at go-live
with Funnel up, P4.)

A **virtual machine** for the connector is the stronger option: a separate kernel,
and a host-enforced wall on its network adapter. It costs a VM build and its upkeep,
which is why v0.1 ships the container (one compose file, one command) and documents
the VM as the step up for anyone exposing the Ark to more than their own AI account.

### T5. A compromised action agent

**Who:** whoever controls a web page the action agent reads, which can be anyone.

**What they try:** take the action agent over, then use it to reach the data store or
the gateway, act without approval, or send data the user never released to a site.

**Defences:** the action agent runs in **its own VM**, not a container (PDA-53). The
route runs one way: the gateway's side drives a host-side door into the VM, hands
the action agent an approved card's action through it and takes back its report.
The action agent opens no route to the gateway or the data store; its network is
walled to its own proxy, to the web. It knows only what an approved card carries,
for one task. Anything with an outside effect (submit, pay, send, book, delete)
stops for a card that shows exactly what will be done and where. What it reports comes back as fields that code
words (PDA-54); it never speaks to the user in its own words.

As built (stage J, DR-50 to DR-55): the VM is on an internal Hyper-V switch with **no NAT**, so it has
no route out of its own; **Hyper-V's port ACLs** on its switch port, which root in the VM cannot
change, let it send to one place, the proxy's port on this machine's address on the switch, and let
this machine alone reach the agent's listener in it (the host-side door's way in); every other IPv4
and IPv6 packet is dropped, either way (the rules compared one by one at each start and build, the VM
turned off before they change); **this machine's firewall** on its adapter for the switch allows the
VM's address to this machine's address at the proxy's port (no program named) and blocks everything
else there: every other TCP port, UDP, ICMP, every other IPv4 protocol by number, anything from
another address, IPv6. The VM has no DNS: the **proxy** looks names up on this machine and connects
only to public addresses on 80 and 443, never this machine, a private, shared or local network (so
not the user's LAN, the tailnet, Docker's networks or the Ark's ports), nor this home's public
addresses the settings list (`action_agent.refuse_addresses`: the router with hairpin NAT). The
**host-side door** listens on 127.0.0.1 alone, with a token made at each start, and treats every
reply from the VM as hostile data (its shape checked; the network check's outcomes matched to
targets this machine computes). The **agent answers the door's key alone**: a secret made with each
seed, kept in the VM (the agent's user alone reads it) and in the VM's folder on this machine, sent
with every request and compared in constant time, so no other program or user of this machine, and
no other traffic leaving from this machine's address on the switch (a container tool's or WSL's),
can talk to the agent past the door (DR-53). That key is the seed's one secret; the VM's one account
has no password, no sudo and no login, and no SSH server is installed. Hyper-V's **Guest Service
Interface and Key-Value Pair Exchange** are off on the VM. The VM's folder inherits nothing (SYSTEM,
the Administrators, the user who built it), and the unattended ISO is checked against the SHA-256
the build kept before every rebuild. The VM and its switch carry the setup's marker in their Notes;
the scripts adopt, change or remove nothing without it, and two setups on one machine (different
`vm_name`) share no rule, folder or marker. The **network check**
(DR-54) tries, from inside the VM, everything that must be unreachable and passes only when the proxy
alone answers; a rebuild from the page is done only when it passes. Start, stop and rebuild come from
the page through a controller on this machine that runs the Ark's own script with fixed arguments,
for the settings' VM alone (DR-55); the controller reaches the page's container by `docker exec`, so
the page gains no route out (T6). The page's development mode, which trusts any peer on this
machine, never has the VM's link: the override turns it off, the server refuses both together, and
the controller refuses a page container in development mode (DR-55).

As built (stage K, DR-65 to DR-70): **the gate**. An action exists only as a card: the assistant's chat
proposes it through a tool that raises a card and does nothing else (no outside caller can propose
one); the card shows the action exactly as stored (the page, each field and the exact value typed, the
button) with its SHA-256, where the proposal came from (the chat turn, the user's message, the domains
read) and the fingerprint of the page's approval key; nothing is handed out without the user's approval
of that card; an approved card is handed out once (`run` under a row lock), a declined or lapsed one never
(10 minutes). The host side carries the approved action into the door by reaching into the gateway's
container (`docker exec`, as the controller reaches the page: the gateway gains no route out, T6); the
door checks its shape, hash, lapse and approval and passes a card once; the VM's agent recomputes the hash
(any field, value, order, page, button, card or the hash itself differing is refused), checks the
approval, writes the card down before it acts and runs a card once.

**What the hash proves, and what proves the approval** (Part K's fix round, DR-68). The hash proves that the
action that runs is the one stored and shown, unchanged on the way; it does not prove that a card was
approved: the gateway's container, the act-link process or a local process with the door's token can make
an action and a matching hash alike. The approval is the **page's signature** of `approve|card|hash|lapse`,
made by the page's server (its own container, its own Ed25519 key on a volume the gateway never mounts) when
the user presses Do it once, after it recomputed the hash from the text it showed; the door and the VM check
it with the page's public key (pinned on this machine at the host side's first start, carried into the VM by
the seed) before anything runs. A missing or bad signature is refused, logged by the door and closed
`unknown`. Who can still make an approval: whoever controls the page's container or its volume, Docker on
this machine, or this machine's user account (it can replace the pinned key and render a seed).

**What the page shows is what it signs** (Part K's second fix round, DR-70). The page's server derives
everything it shows of an action, and everything it signs, from the one canonical text it read from the
gateway, never from the gateway's own `action` or `hash` fields: a card without that text (its values wiped)
shows field names alone, no hash, and cannot be approved; Do it once is signed only for a hash this server
computed and showed for that card, when the text it reads again at the tap gives the same hash, when that
text is of the one action shape (the gateway's and the VM's rule, held equal over every code point), and
when its lapse, which the card shows, lies ahead and within the gateway's ten minutes (and a minute for the
clocks). The door refuses a lapse further ahead (`lapse-too-far`). A key that is not a point, or a point of
small order (for which a signature of anything can be made), is never trusted, pinned or in the VM.

**Who can plant or replace the pinned key, and read the door's token** (DR-70). They live in the checkout's
`secrets/` folder. A checkout at a drive's root (`C:\<folder>`) inherits that root's permissions, where
every account signed in to this machine (Authenticated Users) may modify what is made in it: **before the
lock**, any local account could replace `page-approval.pub` with a key of its own (then sign approvals the
door and a VM built afterwards accept), read `door.token` (then hand the door actions, still refused
without the page's signature) or empty the door's record of cards passed on. Since this fix round the host
side writes these files locked (this machine's user, SYSTEM and the Administrators alone, inheriting
nothing), refuses to start, and refuses to trust a pinned key, a token or the record, while the file or the
folder may be changed by another account, and names the command that fixes it: `python -m action_agent
secure-secrets`, run once by the user, unelevated, which locks the folder and every file in it (`--check`
only reports). Since the third fix round (DR-71) a folder whose inheritable entries would let another account
change the files made in it (inherit-only ones too) is refused as well, and each file is made with its
locked access list from the start (never readable by another account, even for a moment). **What the lock
does not undo**: a pinned key or a token made before it may already have been planted or read. The token is
made anew at every start of the host side (restart it after the lock); a pinned key that `secure-secrets`
finds made before the lock is moved aside (`page-approval.pub.before-lock`), never trusted, and the host
side pins the page's key afresh at its next start (compare its fingerprint with the page's log; then rebuild
the VM, whose seed carries the key). **A move, or a lost file** (DR-132): once a VM is built (its
`agent.key`) or its tasks registered, the host side refuses to start without `page-approval.pub` and the
door's record `door-handed.txt` themselves, in any folder (never just a `secrets/` folder), so a partial move
to the release copy never pins whatever key the page shows, nor lets a card passed on before through once
more; `--anew` pins afresh and starts the record empty, said loudly. **After the lock**: this machine's user (any process of theirs), SYSTEM
and the Administrators can still read the token and replace the key; no other account can. **The
containers**: before the third fix round sources-real, which parses mail from outside and reaches the
internet, mounted the whole `secrets/` folder read-only, and so could read the door's token, its record of
cards passed on, the pinned key (read, never replace: the mount was read-only) and every other service's
key. Now every compose file mounts secrets by name, never the folder (a test holds it): sources-real the
secrets its settings name (each mailbox's `password_secret`, each calendar's `url_secret`, eight at most,
each at its own name in `/run/secrets`), the page's sidecar `page_ts_authkey`, the connector's sidecar its
auth key, the push sender `vapid_private.pem`, the page `vapid_public.txt`; no container mounts
`door.token`, `door-handed.txt` or `page-approval.pub`. **The other secrets** (round 1 review, DR-81): the
mail passwords, the calendars' addresses, the two Tailscale auth keys and the VAPID private key sit in the
same folder and were, before, locked only when the action agent's section was followed; at a drive's root
any signed-in account could read them (join the tailnet as the page or the connector, sign pushes as the
Ark). Now the install steps (deploy/README.md, README.md) say to clone into your own profile and to run
`secure-secrets` right after each secret is written, then check that the containers still read theirs;
`python -m push keys` writes the VAPID key locked from the start (pda/secret_files.py, which the push
image carries) and refuses a folder another account may change. A secret you write by hand is locked only
when you run the command. The same command locks `settings.yaml` and `deploy/.env`, which hold the
store's passwords, and `env --write` writes `deploy/.env` locked (round 2 review, DR-90). On Linux's Docker
Engine a container's secret is 0640 to the group 10001, which only the services that mount one join (DR-90):
never readable by others, and not given when another account of the machine is in that group; a source may
not name another service's secret (the settings refuse it). The checkout's code itself, at a drive's root,
stays as changeable as the root lets it be: the lock guards the secrets, not the code that reads them (keep
the checkout in your own profile, or lock it, if other people sign in to this machine). Values that
display as something else (invisible, combining, right-to-left or look-alike characters) are refused in an
action by the gateway and the VM alike (DR-69), and the page isolates quoted text and shows the code points
of anything beyond ASCII. Today an action can name one page alone: the made-up test page on the VM's own
loopback. The demo action (S6) is
`fill-form` on a made-up page served inside the VM on its own loopback (DR-66): the approved fields
alone are sent, never a field of the page's own, to the same page's address alone, no redirect
followed. **The report is worded by code**: the VM returns fixed words and numbers (outcome, a
reason from a list, the HTTP status, the names sent, which must be the card's); the door and the
gateway check that shape and the gateway words the report from fixed templates and the card's own
values; no word of the page or of a model reaches it; it is stored and logged. The action agent
holds no database credential and has no route to the store or the gateway (the wall above; the
tests check the port ACLs, the proxy's refusal of every store network address, and the VM's code).

**Left over:** within one approved task, a compromised action agent can misuse what
that card released, at the site the card names. The card is the limit. In this release an action may
name the made-up test page alone (DR-66); the proxy still goes to any public web address for the
installer and apt, and limiting a task to the hosts its card names (a grant at the proxy, DR-52) comes
with the first action on a real site. A taken-over host-side process holds the door's token and the
agent's key, so it could hand the VM an action with a hash of its own: the hash guards the approved
action from the card to the VM, not from this machine's own account (DR-65). The VM does not check an
action's lapse (it has no clock source); the gateway, the page and the door do. The door's record of the
cards it passed on (kept on disk beside its token until each card's lapse) and the VM's own list stop a
replay across a restart or a rebuild; a record that cannot be read refuses every action until it is fixed.
Once an action is closed and a lapse has passed, its values, its hash and the page's signature are wiped
(the hash or the signature would let a guessed value be confirmed); the log holds neither. The chat's
assistant, which proposed it, is meant to keep no copy either: its turn's session is deleted before the
turn returns and looked at again until Hermes no longer has it (DR-76, DR-94). That is shown at run time
only once the full run's `test_hermes_keeps_nothing_of_a_turn` passes (before DR-94 the deletes did not
take); a session a delete misses stays in the assistant's tmpfs, in memory, until it restarts, and each
miss is logged by its kind and counted on the Domains page (DR-95). A VM taken over could report a clean network check while lying: the check verifies the wall,
it is not the wall (the port ACLs and the firewall are, outside the VM). A flaw in the proxy or the door
(on this machine, in the user's account) is a flaw on this machine; both are small, standard library
and tested in process. The ISO is checked against Ubuntu's published checksums over HTTPS, not its
signature (DR-50). While the host side is down, another program of this machine, as its user, could
listen on the proxy's address and port and the VM would reach it (the firewall is bound to the port
and the addresses, not to a program, DR-51). A public address of this home's that the setting does
not list is reachable like any other (DR-52). The door's key is readable by programs running as the
user who built the VM, as the door's token is.

**Hyper-V sockets (hvsock), accepted.** A program in the VM can open a Hyper-V socket to the host, but
reaches only a service a host program listens on, by its GUID, for this VM or for every VM, and that
an administrator registered under the host's `GuestCommunicationServices` registry key. The Ark
registers and listens on none. What else is registered there is the machine's (some container and
WSL tools register services, usually bound to their own utility VM); closing hvsock for every VM is a
change to the machine outside the build's reach, so it is accepted, and the user's checklist has a
read-only look at that key (action_agent/README.md, DR-51).

**The page's controls through narrow SYSTEM tasks, not "Hyper-V Administrators"** (Part J3, DR-64).
The user's one elevated step (`register.ps1`) copies the VM script into a folder only SYSTEM and the
Administrators may change and registers four tasks (state, start, stop, rebuild) that run that copy
as SYSTEM with fixed arguments; their security descriptor lets the user run them, never change them,
and a task takes no argument. So a program running as the user can do what the page can (start,
stop or rebuild the Ark's own VM, which carries no personal data), nothing more: no other VM, no
disk, no command line of its choosing. **That holds until the next registration**: registering
trusts the checkout as it is then (as the build does), since `register.ps1` copies the scripts from
it, and the user's own programs can write the checkout. So the elevated runs (`register.ps1`,
`build.ps1`, `vm.ps1` by hand) run only from the administrator's copy (J3's third review, H1): a
fresh clone an administrator makes, with no account's git configuration or hooks, at the commit the
daily account pulled and the user checked, in a folder only SYSTEM and the Administrators may change,
with its own `.venv` from a Python installed for all users; each entry script checks that before it
loads anything and stops elevated from anywhere else, loads its modules from Windows' own folders
(never a user's Documents), and the README opens the elevated window with no profile. What the
elevated run trusts is that copy and the prepared data file, validated and shown; it no longer trusts
the checkout's code. The administrator's steps are done signed in as the administrator (never "Run as
different user" from the daily account's session, where the daily account's programs could read the
password or type into the window), the copy is cloned from the project's address on GitHub into a
folder made fresh and locked at once, and every file and folder in its root and in the packages its
Python imports must be the administrators' (J3's fourth review); that Python runs isolated, the copy
after the standard library. It starts no program from the checkout or the user's environment (no git, no
Python, nothing found on PATH: J3's second review):
the daily account prepares the registration unelevated (`register-prepare`: the settings, its own
name and SID, its staging folder, the scripts' SHA-256, with the checkout's git state printed), and
`register.ps1` reads that file as data, checks every value by the settings' own rules, shows them and
the SHA-256 (the same the prepare step printed) and what changes against the copy registered now,
asks the user to confirm, and copies the bytes it showed; the tasks are for the prepared account, not
the elevated window's, and so is the VM's folder's and the key's read right (the build reads the same
prepared file). The tasks' copy lives on the system drive (`<ProgramData>\pda-action-agent\<vm_name>\task`),
the VM's folder must be on a fixed local volume (checked at registration and at each run; an external
USB disk can report itself as fixed and pass, so a VM's folder on one is the user's own risk), and the
task's executable is Windows PowerShell from Windows' own System folder, never one an environment
variable names. The page names the file that changed when it says "register again", and the
README tells the user to register only a change they pulled. A rebuild's seed is staged by the user's side
outside the VM's folder; the task checks the folders from the user's local application data down for
links, opens each file once and checks that open handle (the path it is really at, one name, a plain
file), reads and hashes the bytes from it, checks sizes, the ISO's shape and the recorded hashes, and
only those bytes reach the VM's folder; a refusal names only which check failed, never anything of the
file, and never whether a file is in a folder the user cannot list. The tasks' run lock is SYSTEM's
and the Administrators' alone, so no program of the user's can hold every run up. A seed the user chose instead gives them nothing a rebuild did not (the VM's wall is outside the
seed's reach, DR-51).
**For an account that is an administrator, the gain is narrower.** No standing administrator rights
for the page's actions is the whole gain for a standard account. An account that is an administrator
behind UAC (a split token) is different: malware running as that user can already ask for elevation
or slip past the prompt, and Microsoft does not treat UAC as a security boundary, so the tasks narrow
what the page needs but not what such malware can reach. Use a standard account for daily use where
possible (action_agent/README.md, step 8); for such an account the administrator's copy is good
hygiene, not a boundary. **The fallback, "Hyper-V Administrators", is effectively administrator**: a member controls
every VM on the machine and can attach any disk or file a VM can read, which in practice reaches
what an administrator reaches, and every program running as the user gains that power, not the
controller alone. The README keeps it as a documented fallback with that trade-off, not the way, and
tells anyone who used it to take the daily account out once the tasks are registered (`register.ps1`
warns, naming that account, while it is still a member).

### T6. The networks around the containers

**Threat:** a container that can reach the user's machine or the internet is a way
out for any of the threats above. On Docker Desktop, a container on an ordinary
network reaches every service listening on the machine's localhost.

**Defences:** every container sits on an internal network with no route out, Ollama
included. The gateway (stage E) is one of them: on the internal store network alone, no
port, and its local listener bound to its own loopback with a token made at each start
and readable inside the container alone, so no other container can reach it (a test
checks from inside that it reaches neither the internet nor the machine). The exceptions are named, each on a second network, and named
in CI's leak scan (stage L, DR-74: from inside every container, this machine and the internet must be
unreachable but from these, each on its own one ordinary network; CI's Linux job runs it on the
stand-in demo, where none of the five runs, and the push sender's own compose test): (1)
the Funnel sidecar beside the connector: the `connector-sidecar` service of the opt-in
override `deploy/compose.funnel.yaml` (stage I), on the internal `connector` network at a
fixed address and one ordinary network (`connector-egress`), publishing no port, which a
test keeps to that one service and off every other network (the connector stays on
`connector` alone, and the leak scan checks from inside it); on the tailnet, the sidecar's
tag is given access to nothing (no rule in the tailnet's policy has it, `*` or
`autogroup:tagged` as a source, with a policy test saying so: deploy/README.md, "Going
live", step 1), so it only receives connections, through Funnel, and a flaw in it reaches
no device of the user's tailnet; its address on `connector` is outside the range Docker
hands out there, so no other container can take it (stage I's review); (2) the page's sidecar (`tailscale
serve`, tailnet only): the `page-sidecar` service of the opt-in override
`deploy/compose.page-tailnet.yaml`, on the internal `page` network and one ordinary network
(`page-egress`), publishing no port, which a test keeps to that one service (the page's
server itself is internal only, and a test checks from inside that it reaches neither the
internet nor the machine); (3) the push sender, to the push services alone: the `push`
service of the opt-in override `deploy/compose.push.yaml` (stage F), on the internal `push`
network it shares with the page's server alone and one ordinary network (`push-egress`),
publishing no port; its code sends only to the push services' hosts over HTTPS (a fixed list,
`pda/push_services.py`), follows no redirect and answers only the page's server, and the
page's server keeps a subscription only when its endpoint is on that list; each connection
goes to an address vetted at that moment (`pda/addresses.py`, as the calendar fetcher's), so a
push service's name that resolves to this machine, the host's gateway, the store or any other
private, local or shared address is refused before a byte is sent (a test runs the sender's
code on `push-egress` itself, beside the store, with a push service's name pointed at the
host's gateway). **Left over:** compose cannot limit an ordinary network to some hosts, so
`push-egress` itself would carry the sender anywhere, this machine's localhost included; the
sender's code is the only limit there, and a flaw in it or in its pinned packages would get
that route;
(4) the sources container, only when the user configures real mail and calendar
accounts: the `sources-real` service of the opt-in override
`deploy/compose.real-sources.yaml`, on a second, ordinary network (`sources-egress`),
which a test keeps to that one service with no published port (the demo's sources
are files and a fake mail server on internal networks, and a test checks from inside
the demo's sources container that neither the internet nor the machine is reachable);
(5) the one-off model pull at setup, after which Ollama runs internal
alone: the `ollama-pull` service of `deploy/compose.assistant.yaml` (stage G), in the
`model-pull` profile, on an ordinary network of its own (`model-pull-egress`) only while it runs,
into the model's volume; the running `ollama` is on the internal `model-backend` network alone,
behind the model's door, which stands on the internal `model` network under Ollama's name with the
assistant's two containers and passes the model calls alone, never Ollama's admin API (create, copy,
delete, pull, push: DR-78); the two containers are also on the internal `assistant` network with the gateway
and nothing else (a test probes each of the two from inside: it reaches its own gateway door and
the model alone, not this machine nor the internet, the other profile's door refuses it and the
other profile's API server wants that profile's key; the model reaches nothing). The assistant's
image is built from Hermes's own installer at a pinned commit, which fetches Hermes's dependencies
at build time unpinned beyond that commit (it has no lock to pin them by): a build is a moment of
trust in what it fetches, and the built image is kept. Running Ollama natively instead (for a GPU Docker cannot pass through)
reopens a route from the assistant to the machine; that option is documented as
such. For development and tests only, an opt-in override (`deploy/compose.dev.yaml`)
publishes the data store on `127.0.0.1` and, to do so, puts it on a second, ordinary
network: while it runs, the store has a route out. It is never part of the default
start and is not for a store holding real data. Likewise, for development only, the
page's dev override (`deploy/compose.page-dev.yaml`) publishes the page's server on
`127.0.0.1` and puts it on an ordinary network (`page-dev`) while it runs; it serves the
made-up life alone (the server refuses development mode on any other database),
answers only requests addressed to `127.0.0.1` or `localhost` at its own ports, and never
reaches a gateway serving the user's own store: the override gives it no gateway network,
address or token, the server refuses to start in development mode beside a gateway that does
not answer that it serves the made-up life, and such a gateway refuses a development page's
every request (DR-33). The installer's demo page (`deploy/compose.page-demo.yaml`, DR-191, DR-192) is
the same exception with the demo's gateway behind it: the page's server is published on `127.0.0.1`
and gets an ordinary network (`page-demo`) for the port while it runs, a way out; it listens on its
address there alone (from the store's and the gateway's networks its port does not answer), stays on
`gateway-page` with the gateway's token, connects to the store as the development page's role (the
made-up life's errands alone), serves the made-up life alone, and refuses a gateway whose health is
not the made-up life's, which refuses it in turn (DR-33's second and third layers kept, its first given
up). Since Docker's name server asks the outside for a name it does not hold from a container with an
ordinary network, the page resolves the gateway's name at each request and reaches it only at an
address on a network it is directly on, never this machine and never on its way out (the network its default route leaves through, or that
route's gateway), so a machine on the LAN calling itself `gateway-for-page` while the gateway is down is never sent the
token or a request (DR-193); and it answers the peer its published port's connections come from alone,
so a LAN neighbour routed to its `page-demo` address by a Docker Engine before 28 is refused (DR-195, T7).
The installer's default start includes it and the mock AI's connector, so the leak scan's `--each` lists
both as development exceptions, held tightly: `page` on `page-demo`, `connector` on `connector-dev`, each on
that one ordinary network alone and publishing on 127.0.0.1 alone; what their way out reaches is reported as
left over, never as expected, and any other shape of either fails (DR-198). And for tests on this machine only, the connector's dev override
(`deploy/compose.connector-dev.yaml`) publishes the connector on `127.0.0.1` over plain http and,
to do so, puts it on an ordinary network (`connector-dev`) while it runs: the connector then has a
way out. The same rule holds it to the made-up life (the security review, DR-43): the connector
starts with a plain http address only beside a gateway that answers that it serves the made-up
life, and says so on every request, which a gateway serving the user's own store refuses; and every
connector sends its public address on every request, which such a gateway refuses unless it is the
settings' https address (the third review: a dev-override connector given an https address is
refused too; a connector taken over can lie here, and the kill switch remains the control); a test
checks both. **A sidecar's proxy target is an address, never a name looked up outside** (round 8
review, DR-137): Docker's name server answers only for containers that are up, and in a container
with an ordinary network it asks the outside for any other name, single-label names included, so
while the connector or the page's server was down, a machine on the LAN calling itself
`connector-for-funnel` or `page` (a home router answers bare names from its leases) would have
received claude.ai's requests and tokens, or the owner's. The connector and the page's server now
have fixed addresses on the networks they share with their sidecars (outside the range Docker hands
out there, from `tunnel.connector_subnet` and `tunnel.page_subnet`), and each sidecar holds its
target's name to that address in its `/etc/hosts`, which tailscaled reads before any name server; a
test holds each name to its address, inside its subnet, taken by no other container. Left over: the
connector's dev override (`compose.connector-dev.yaml`, the made-up life alone) still reaches
`gateway-for-connector` by name from a container with an ordinary network.
**No address of this machine on an internal network** (the security review, DR-49):
an internal network's bridge holds its gateway address, where this machine's own kernel answers
the containers on it; no internal network of the Ark (`store`, `sources`, `page`, `gateway-page`,
`assistant`, `model`, `model-backend`, `push`, `connector`) gives one (`com.docker.network.bridge.inhibit_ipv4`),
since no container there needs it; the ordinary networks above (the exceptions' ways out and the
dev overrides') keep theirs, which they need, and a test holds both. `store` is on a fixed subnet
(the settings' `store.subnet`, 10.240.77.0/28 by default; the tests' own beside it) whose first
address is named as the network's gateway, so Docker gives it to no container and, inhibited, it is
not this machine's either: every address on `store` is one of the Ark's containers, and the store-
address check (a defence against a store address pointing at this machine) refuses a first address
with nothing behind it (DR-63, the user's decision of 2026-11-16, closing the left-over DR-49 named:
the store, the gateway, the page's server and the sources reached this machine's kernel through
`store`'s bridge until then).
The action agent's VM is not a container and adds no exception here: its wall is T5's (DR-51), its
proxy is on this machine, and the page's start, stop and rebuild reach this machine by the controller
running `docker exec` into the page's container, which gives the page no route out (DR-55); the
controller then asks the VM's SYSTEM tasks by name (DR-64), a step on this machine, not a network
route.

**Each container hardened alike** (round 1 review, DR-82): besides the connector, its Funnel sidecar
and the assistant's containers, the page's server, the gateway, the page's sidecar, the push sender and
sources-real now run with every capability dropped, no new privileges, a read-only root (/tmp in memory,
their volumes their only other writes) and memory, CPU and process limits; the sidecars use Tailscale's
userspace networking, so they need no capability. The assistant's two Hermes containers have no
read-only root (DR-34); they and the model's door have had memory, CPU and process limits since round 8
(DR-138: Hermes 2 GB, two CPUs and 256 processes each, the door 128 MB, half a CPU and 64), as has every
other long-running container, a test says. Ollama's container is the named exception: no capability and
a read-only root, but no memory, CPU or process limit, since its model and the GPU set what it needs.
**Bounded logs** (round 8 review, DR-138): every container logs through Docker's `local` driver, at most
three files of 10 MB each (older ones compressed), so no container's output, a flood's included, can fill
the disk under the store.
**The tests' project is never the live one** (DR-80): the tests' store, the conformance runner, the attack
suite's reference run and the night runner take compose.test_project from the settings and refuse to run
when it is the live project (which the settings also refuse, as they refuse the live project named
`ark-test`); they take a project down with its volumes only after their own start brought it up.

### T6b. The sources' credentials and the mail they read

**Threat:** the mail source holds a credential to the user's mailbox (an app password
can usually send and delete too), and reads headers written by anyone.

**Defences:** the credential is named in the settings and kept in a gitignored secret
(a file per secret, mounted read-only), never in the settings file, a log or an error
message. The client can send only read-only commands (EXAMINE, UID SEARCH, UID FETCH
with PEEK, and the session's own), refusing every other before it is sent, so the
Ark never changes, moves, deletes or marks a message; tests prove it against a fake
server that refuses and records every write. The header block and the first 64 KB of
the message's text are fetched, both with PEEK, and the plain-text body is kept (at
most 4000 characters, DR-390). TLS with certificate and host-name checks;
plaintext is refused outside the fake server's tests. Calendar addresses, which often
carry a private token, are secrets too, and read over https only; the fetcher checks
every address a calendar's host resolves to (at each redirect too) and refuses this
machine, its private and shared networks and Docker's names for the host, so a calendar
address cannot turn the sources against the user's own network. Headers are stored
as data and reach a caller only through the gateway's levels (T2). Odd or hostile data
from a server or a calendar (overflowing durations, runaway recurrence rules, NULs, bad
UIDs) fails or skips that source alone, and errors are reported by kind, never by text.

**Left over:** whoever controls the sources container while it holds the credential
holds the credential (a compromised host, §4). Use an app password the provider lets
you revoke, scoped to IMAP where it allows.

### T6c. A flaw in one service, and the store

**Threat:** every service reads or writes the one data store. Were they all to connect as its
superuser, a flaw in any one (the sources read mail written by anyone; the page's server faces
the tailnet) would reach every table: rewrite the gateway's tickets, levels and log, or read
the mail from the page's side.

**Defences:** each service connects as its own role, handed its own password alone (DR-32): the
sources write the mail and calendar tables alone; the page's server writes the errands alone
and reads nothing of the gateway's; the gateway reads gold alone and writes its own, its log by
insert alone. **The wall between the layers is that grant** (G1, GF4, DR-243): the gateway's role
has no privilege on bronze, silver or the errands schema, so the headers a sender writes (bronze
keeps them as given) never reach the gateway at all; the people directory it scrubs with is
`gold.people`, built by the sources, and which records are the user's own is decided by the
sources at build and carried on each gold record. A database test fails if any bronze or silver
object becomes selectable by the gateway's role, a static test finds no `bronze.` or `silver.` in
`gateway/`, and the catalog's `read_by` is held to the grants. None is a superuser or may make a table, a schema or a role. The superuser
makes and migrates the store and loads the made-up life; no long-running service is handed its
password, and the containers that mount the settings get them without any password, and refuse
a mounted file that holds one. The example's passwords are the demo's, known to every clone: a
`store.password` of the user's own refuses the example's role passwords, and a settings file
serving the user's own data (an `own` mode, or the user's accounts) refuses every example
password at `check`, `env --write` and `migrate`. The development page has a role of its own,
granted the made-up life's errands alone and nothing in the user's database. Tests connect as
each role and check each refusal.

**Left over:** a role still does all of its own work: a flaw in the sources can rewrite the
mail tables, one in the page's server the errands, one in the gateway its own tables and every
domain it reads (gold: since G1, what every reader reads, and nothing below it). The made-up life's loader
connects as the superuser (on the store's network
alone, reading what the generator wrote).

### T7. The user's own page

**Threat:** someone else on the network opens the page that answers cards.

**Defences:** the page is served to the user's tailnet only, never to the internet
(`tailscale serve`; Funnel is off in the sidecar's configuration, and a test holds it);
its sidecar passes the signed-in tailnet identity, and the page admits the one login
named in the settings (`page.owner_login`; none set: nobody). `tailscale serve` replaces
any identity header a client sends, and the page's server believes the header only on a
request from the sidecar itself (its address on the internal `page` network): a request
from anywhere else, the store's network included, is refused whatever it claims, and so
is one with no identity, another login or two logins (tests for each, in process and in
the containers). The server listens on its address on `page` alone (`page-for-sidecar`; round 1
review, DR-82): from the store's, the gateway's or the push network its port does not answer at
all, so its parsing of a request before that check is reached from the sidecar's network alone. The sidecar signs in a *device*, so a hostile site open in the owner's
browser could send requests through it: every write must be JSON with the page's own
header (which a cross-site form cannot send and cross-site scripts cannot without CORS,
never granted), and Origin and Sec-Fetch-Site, when sent, must be the page's; answers
carry a strict Content-Security-Policy and are never framed. The page shows the user's
words as text, never markup. The sidecar's auth key is a gitignored secret file, read at
start and never put in the environment; its machine name must differ from the server's.
Both Tailscale sidecars run with `--no-logs-no-support` (DR-82): their clients upload no logs to
Tailscale's log service (the cost: Tailscale's support cannot read those nodes' logs); Tailscale's
coordination server still sees what it sees of any node (its addresses, when it connects).
The gateway's internal API trusts only the page's server on the internal network: its page
listener (cards, levels, the log) binds to the gateway's address on `gateway-page`, a network
the two share alone, answers that server's address alone and requires the token the gateway
writes at each start to a volume the two alone mount (tests: a wrong token, no token and an
untrusted peer refused; in the containers, a container on the store's network cannot reach
it). So no caller can answer a card, change a level or read the log (PDA-9, PDA-38, PDA-43),
and every such change from the page is logged. A card shows a caller's purpose and the value
as quoted text, never markup, beside fixed template words. A notification carries fixed words
and a card's id, never the request's text (PDA-39); the service worker opens only the page's
own address of a card, built from an id of the expected shape, whatever a push says.

**Left over:** anyone holding the owner's unlocked phone, or signed in to the tailnet as
the owner on another device, is the owner to the page. The dev override
(`deploy/compose.page-dev.yaml`) trusts any peer on this machine; it is for development
only, the server refuses it except for the made-up life, and it never reaches a gateway
serving the user's own store (DR-33), so a local process cannot answer a real card, change a
level or read the log through it. **The installer's demo page** (`--demo-local`,
`deploy/compose.page-demo.yaml`; DR-191) gives up DR-33's first layer for the made-up life: it reaches
the demo's gateway, and takes a request with no identity header as the demo's fixed owner, since a
browser sends none. On loopback of the computer the Ark is installed on, any local program can act as
the demo's owner while it runs: answer the made-up life's cards, change its levels, read its log, and
chat with the assistant about the made-up life. What holds: it serves the made-up life alone (the
server refuses `--mode own`, any identity but the demo's owner, and a gateway whose health is not the
made-up life's; such a gateway refuses its every request; the installer refuses settings that serve
your own data), and web pages in the browser are stopped by the exact `Host` and by a change needing
JSON, the page's header and an `Origin` of the page's own (required there, not only checked when sent).
"Any program on this machine" includes containers: on Docker Desktop, a container reaches this machine's
`127.0.0.1:7403` through `host.docker.internal`, arrives as the published port's connections do, and is the
demo's owner once it sends the page's own `Host` (its own name for the host is refused); on Linux the port is
on 127.0.0.1 alone and a container does not reach it (a Docker test checks both, DR-195). **Not another machine
on your network** (the review of Part 3, M1; DR-195): a Docker Engine before 28 on Linux forwards a LAN
neighbour's traffic, routed through this machine, to the container's own address on `page-demo` whatever the
port is published on, so the page itself answers one peer alone, before anything else: the `page-demo`
network's gateway, where docker-proxy (or the masquerade of a port published on loopback) connects from,
worked out at its start from its own route table; any other peer, a LAN neighbour's address or another
container on `page-demo`, is 403 `not-the-published-port`, and where that address cannot be worked out every
peer is. The preflight warns of an Engine before 28 on Linux (`preflight.engine-old`, DR-199). The `Host` is
the published address alone, 127.0.0.1 or localhost at the published port (DR-196), and the demo page signs
approvals with a key in memory, never the page's volume (DR-197). The code that relaxes the sign-in lives
beside the code that guards your own page: the flag is honoured only with `--mode demo`, development mode and
the demo's gateway (its name held to the page's own networks) together, and tests hold each refusal
(web/tests/test_demo_local.py). Against DNS rebinding (a
website pointing its own name at this machine), the server answers only requests
addressed to its own names: the sidecar's tailnet name (`page.hosts`), or in development
`127.0.0.1` and `localhost` at its own ports; Origin must be one of them too. Each
connection has a socket timeout and a deadline, and the number served at once is
bounded, so a peer cannot hold the server's threads before the sign-in check. The push
services see when a notification is sent to the owner's devices, and the contact address in
its signature; they see no content (the fixed words are encrypted to the device anyway).

## 4. What it does not defend against

- **That an Ark is there.** The page's and the connector's HTTPS certificates
  (`<hostname>.<tailnet>.ts.net`) are published in the public Certificate Transparency
  logs, as every certificate is: anyone can list the installs that kept the default
  names (`ark-page`, `ark-connector`), with their tailnet's name and the day each was
  set up. No record, contact or secret is in a certificate; the page stays reachable
  on the tailnet alone. Names other than the defaults make the listing less telling
  (deploy/README.md, DR-136).
- **A compromised host.** Anyone with administrator rights on the user's machine, or
  inside Docker's VM, has the data store. The Ark is an application, not an
  operating system.
- **The user's own approval.** A card approved without reading it releases its
  detail. Cards show exactly what would leave, but approval fatigue is real; keep
  levels low enough that cards stay rare.
- **The user's own reply to all.** A stranger's mail can carry guessed addresses in
  `To:`; a reply to all is the user's own sent mail, and its recipients are placed
  against the data store, so a guess it holds shows as that person's placeholder at
  basics (it needs the user to act, and the guess is actually mailed; T3, DR-100).
- **"Replied" as the user's mail account keeps it.** Below full a message reads "replied", and leaves
  the "no reply yet" count, only where the server's `\Answered` flag is set (DR-104): the Ark infers no
  reply from headers a sender writes, so a mail app that does not set the flag leaves answered mail
  "no reply yet" there, and anyone who can set flags in the account decides it.
- **A message's text at full, unguarded (DR-390).** At full a message's plain-text body crosses as its
  writer wrote it, credentials removed, on the message's own numbered line inside the gateway's
  quoted-data markers. Nothing else stands between a stranger's words and the AI that reads them: a
  body can address that AI with instructions (prompt injection), and an AI that obeys may act on
  them with whatever it can do outside the Ark. The Ark itself gives it nothing to act with (the
  records path only reads), and below full no body is read at all. Accepted for the demo alone, whose
  mail is all made up (its planted message from a prize desk shows what an attempt looks like): a
  gateway serving the user's own mail (`gateway.mode: own`) gives no body at any level, the assistant
  included (DR-398). The real fix, a reader with no tools that alone reads a body, is on the roadmap.
- **What a caller's provider does with what crossed.** Once an answer leaves, it is
  under the outside AI provider's terms. The Ark controls what crosses, not what
  happens after.
- **Inference from what is allowed.** Patterns and placeholders can identify people
  to someone who knows the user (T3).
- **A model's words within its allowance.** The checks stop names and details the
  data store knows from crossing below their level. A detail the data store does
  not know as personal (a nickname in a mail's body, say) is not caught on the
  worded path.
- **Names in headlines written in lower case.** The records path has a
  narrower form of the same gap. At summary it carries no words of a record. At
  basics it carries headlines (a mail's subject, an event's title, an errand's
  text), and since DR-96 they are never read against the store: a word written
  with a capital that is no common word is `[a person]`, but a name, a nickname or
  initials written in lower case (`tea with corisande`), or with its capital past its
  first letter, crosses as written, whether or not the data store holds that person.
  People appear as placeholders only through structured fields (senders, recipients,
  an event's people). What limits it: none is the default for every new caller
  and domain (PDA-11, DR-391: nothing at all), summary gives no headline, and basics is the user's choice per caller and domain; and
  every crossing is logged for the user to read. Keep a domain whose headlines name
  people in lower case at summary.
- **What the scrubber cannot know.** Below full a record's words are placed by rules that know
  no one (DR-96): every capitalised word that is no common word is `[a person]`, every contact
  detail and street the fixed word of its kind with no number (`[an address]`, DR-100), text
  shaped like a placeholder `[a person]` (DR-102), every long number `[number]`, and the rest of a
  clause after a credential word removed (DR-28). The store-aware scrubber (the people and
  streets the data store holds, in any case, joined, split, spaced out, with look-alike
  letters) now works only on the worded path, over the people a read at full showed (T2).
  What remains: a name, nickname or initials written in lower case, or with its capital past
  its first letter (`d'Artagnan`); look-alike letters from scripts outside its table; a town
  or place written in lower case, or a street with no street word and no number; a phone
  number or a code written in words with no credential word near it; a password with no
  credential word before it. It removes too much as well, on purpose: every capitalised word
  outside the common list (a project, a venue, a product), reference numbers, the rest of a
  clause after "code" or "pass".
- **The services it builds on**: Tailscale, the AI provider's sign-in, the push
  services, Docker, the container images and the model weights. Versions are pinned;
  their own compromise is out of scope.
- **Denial of service at internet scale.** The connector's limits keep the user's
  machine usable under ordinary noise; a determined flood can still take the
  connector offline (which fails closed: no data leaves). Since the security review a
  signed-in caller has rate limits of its own and the spike close shuts sign-in alone,
  so a cheap flood of guesses no longer locks the user's own client out; a flood can
  still hold off a new sign-in. A flood does not fill the disk (round 8 review, DR-138):
  the connector writes a line for each request that passes its limits (bounded by
  them) and counts its refusals past them (429, 421, 413, 408, a foreign origin's 403)
  into one line of totals a minute at most, written by a timer and at shutdown (DR-163),
  and every container's log is rotated at 30 MB.
- **Physical access, backups and disk encryption.** The user's machine's own
  protection is the user's.
- **What the log keeps, and for how long.** The log keeps, for its life, who asked, when, at what
  level, the counts, the placeholder map (each placeholder and a keyed hash of its key, never the
  address or street itself; the gateway makes the hash's key at each start and holds it in memory, so
  once it restarts no entry's map can be linked to anyone, DR-89), the `person` selector only as a
  placeholder the session gave, and the text of answers below full; full-level text for an hour, then
  a fixed mark; a released contact value never (DR-77). A caller's own words (its question and
  purpose) are kept as it wrote them. A wiped entry's old row version stays in the store's files until Postgres reclaims it, and
  a backup keeps what it holds: erasing a person from a backup is the user's.
- **The model's timing lines.** The model's door writes one line per model call to Docker's log
  (DR-145): when it was made, how long the model took and how many tokens it gave, never a word of
  it. They are kept up to the log's 30 MB, outside the gateway log's wipes (`docker compose logs
  model-door` shows them; removing the container removes them): the same kind of metadata as
  Hermes's own logs, which DR-76 leaves in its home.
- **An agent with your shell.** An AI agent that installs the demo for you (AGENTS.md, the Claude Code
  skill) runs commands with your rights. The installer keeps the one secret, the Funnel node's auth key,
  out of everything it says (you type it into its own prompt; its output and files never carry it), not out
  of the agent's reach: an agent that reads `secrets/` or `settings.yaml` with a shell command has what is
  in them. The guides' rules forbid it. Claude Code's committed deny list (`.claude/settings.json`)
  stops its Read tool on the private files, and Claude Code applies it as well to the file commands it
  recognises in a shell command it can analyse (`cat`, `head`, `tail`, `sed`); it does not stop a command
  that reaches a file another way, such as `grep -r` over the clone or a script. Claude Code's permission
  prompts do not stop such a read either: its documentation says read-only commands such as `cat`,
  `head`, `grep` and `find` run without a prompt, in every mode. The engine refuses what it can see (an
  elevated run, a project it did not make, settings off the made-up life, an option without its
  explanation), `check` shows a hand edit, and the demo holds the made-up life alone. What protects you
  beyond that: an agent you trust, and reading the plan it prints before you say yes. If you want the
  operating system to enforce a limit instead, Claude Code's sandbox runs its shell commands under
  operating-system limits on the files and network they reach, set up by you; the installer neither
  needs nor sets it up (the installer's design, section 9.3; DR-284, DR-285).
- **The support bundle, once you share it.** `python -m ark.install doctor --bundle` writes one `.txt`
  file for an issue or your AI: the engine's codes, counts and versions, settings' values from an
  allow-list alone, your folders as `<clone>` and `<home>`, and no log line, record, address, name or
  secret; it is never written when the privacy check finds anything in it (DR-274, DR-275). It still says
  what runs on your computer and how it is set up. Once attached anywhere it is under that place's terms,
  so read it before you attach it.
- **A user who sets every level to full.** The Ark then does what it is told, and
  logs it.

## 5. The promises, and where they are held

The Ark makes ten promises. P2 to P8 are kept by the contract; the table says
where.

| # | Promise | Held by |
|---|---|---|
| P1 | Nothing personal and no secret is in the repository, in any commit | the pre-commit, pre-merge-commit and commit-msg hooks (gitleaks, the privacy check) and review of every change; the same checks in CI on every push and pull request (stage L, DR-73: gitleaks over the whole history, the privacy check by shape over every tracked file and each added commit's message, and every added commit's author and committer a GitHub no-reply address: that check runs after the push, so it blocks a merge only as a required check, and GitHub's "Block command line pushes that expose my email" is what refuses such a push before it lands); [CONTRIBUTING.md](../CONTRIBUTING.md), with the check's known limits |
| P2 | An outside AI never receives a person's name, contact detail or a message's text unless the domain's level for that caller allows it or the user approves a card | contract §5 Levels (PDA-12 to PDA-18), §7 Placeholders (PDA-23 to PDA-28, PDA-57, PDA-58); threats T1, T2, T3 |
| P3 | A detail beyond the rules is released only after the user approves its card, and only once | contract §8 Tickets (PDA-29 to PDA-36), §9 Approval cards (PDA-37 to PDA-39); threat T1 |
| P4 | The connector stores no personal data (answers pass through it in transit only) and can reach nothing but the gateway's one internal port | contract §11 (PDA-48); threats T4 (what a taken-over connector could still do) and T6; the leak scan from inside its container (`python -m deploy.leakscan`, stage I), run by a test against the tests' project and by the user at go-live with Funnel up |
| P5 | The connector serves only signed-in, known callers; anything else is refused; the kill switch closes it entirely | contract §4 (PDA-5, PDA-6), §11 (PDA-44 to PDA-47, PDA-49, PDA-50, PDA-55, PDA-56); threat T4 |
| P6 | Errands are kept only on the user's machine and cross to an outside AI only as the domain's level allows (none by default: nothing crosses) | contract §4 (PDA-11: none by default, DR-391), §5 (PDA-12 to PDA-16: `errands` held to its level like every domain; PDA-62: a domain at none refused before any read); architecture: errands are a local source in the data store, which reaches nothing |
| P7 | The action agent acts only after an approval, sees no personal data beyond what the card carries, and cannot reach the data store or the gateway: the gateway's side reaches it through the host-side door, never the other way | contract §12 (PDA-53, PDA-54); threat T5; the VM's wall (stage J: no NAT, Hyper-V's port ACLs, the firewall, DR-51) and its network check from inside (`python -m action_agent netcheck`, DR-54), run by the user after the build and by every rebuild from the page; the agent answers the door's key alone (DR-53); the gate (stage K, DR-65 to DR-70): every action a card showing it exactly, handed out once
on approval, its hash recomputed and checked in the VM before it acts, the approval the page's own signature checked by the door and the VM (DR-68), run once, lapsing when left
alone, its report worded by code from fixed words and the card's values; the tests: `gateway/tests/
test_actions.py`, `action_agent/tests/test_gate.py`, the chain's S6 test (`assistant/tests/
test_compose_assistant.py`), the page's `web/app/tests/action.test.js`. The page's controls run as narrow SYSTEM tasks the user may run, not change (DR-64, T5); the "Hyper-V Administrators" fallback is effectively an administrator's, for every program of the user's |
| P8 | Every crossing is logged before the answer leaves | contract §10 The log (PDA-40 to PDA-43); the gateway commits the log entry (and any ticket) before it returns an answer, and a test makes the write fail and sees nothing go out |
| P9 | Display names come from one file; code never depends on them | [names.md](names.md) |
| P10 | A stranger can bring the demo up from the README alone | the [demo](../demo/README.md) and its walk-through, the one-command start (scripts/demo.sh, demo.ps1); on Linux the core by CI's Linux job on every push (DR-73); on a clean Windows setup before launch, the user's (planned) |

## 6. Open, and to be tested

- The independent security review of the connector and the gateway against this
  document: done before the repository turns public; its findings are closed or stated as
  left over above (each marked "the security review").
- The leak scan from inside the connector's container showing only the gateway's port
  reachable, run by the user at go-live with the Funnel sidecar up (built in stage I and
  passing on the tests' project without Funnel; deploy/README.md, "Going live").
- The action agent's VM: its network check from inside passing on a real build (built in stage J;
  the build and the check need the user's administrator step: action_agent/README.md, "Your
  checklist"), and the same build by a stranger on a clean setup.
- Known bypasses, once found, are published in the test suite as expected failures
  with their reason, not hidden.
