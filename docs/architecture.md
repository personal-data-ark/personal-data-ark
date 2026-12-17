# Architecture

This page describes the Personal Data Ark's reference implementation: its
components, the networks that wall them apart, and the paths a question takes.
The rules any build must keep are in [the contract](contract/CONTRACT.md); why
the walls stand where they do is in [the threat model](threat-model.md).

## The components

![The Ark's parts and doors: an outside AI comes in through the Funnel sidecar and the connector, your phone through the page sidecar and the page server, both to the gateway; inside, on internal networks with no route out, the data store, the sources, the assistant and the local model behind its door; the gateway's side drives the host-side door into the action agent's own VM](images/architecture.svg)

```
                    OUTSIDE                         |                 INSIDE (your computer)
                                                    |
  caller: Claude on the web or phone                |     you: the web page on your phone
        |                                           |          (tailnet only)
        | MCP over HTTPS, OAuth                     |                 |
        v                                           |                 v
  +-----------+     +-----------------------+       |     +-----------------------+
  | Tailscale |---->| connector             |       |     | page sidecar          |
  | Funnel    |     | (own container, own   |       |     | (tailscale serve)     |
  | sidecar   |     |  internal network,    |       |     +-----------+-----------+
  +-----------+     |  no data at rest)     |       |                 |
                    +-----------+-----------+       |     +-----------v-----------+    +-------------+
                                |                   |     | web page server       |--->| push sender |--> push
                                |                   |     | approvals, domains,   |    | (card id,   |    services
                                |                   |     | errands, chat, log    |    | fixed words)|
                                |                   |     +-----------+-----------+    +-------------+
                                | one internal port |                 | internal API
                                | + shared secret   |     +-----------v------------------------------------------------+
                                +-------------------+---->| gateway                                                    |
                                                    |     | callers, contracts, levels, placeholders (per session),    |
                                                    |     | tickets, approval cards, log                               |
                                                    |     +----+--------------------+--------------------+-------------+
                                                    |          | reads (code only)  | read tools         | the host-side door,
                                                    |          |                    |                    | driven from here:
                                                    |          |                    |                    | approved actions in,
                                                    |          |                    |                    | reports back
                                                    |     +----v-------------+ +----v-------------+ +----v-------------+
                                                    |     | data store       | | assistant        | | action agent     |
                                                    |     | Postgres         | | Hermes Agent     | | own VM; opens no |
                                                    |     | bronze/silver/   | | profile          | | route to the     |
                                                    |     | gold, catalog    | +----+-------------+ | gateway or store |
                                                    |     +----^-------------+      |               +--------+---------+
                                                    |          |                   +v-------+                | its own proxy
                                                    |     +----+-------------+     | Ollama |                v
                                                    |     | sources          |     | local  |             the web
                                                    |     | mail, calendar,  |     | model  |
                                                    |     | errands          |     +--------+
                                                    |     +------------------+
```

The same picture as a Mermaid diagram (it renders on GitHub):

```mermaid
flowchart TB
  caller["Caller: Claude (web, phone)"] -->|"MCP over HTTPS, OAuth"| funnel["Tailscale Funnel sidecar"]
  funnel --> connector["Connector: own container, no data at rest"]
  connector -->|"one internal port + shared secret"| gateway
  you["You: web page on your phone"] -->|tailnet only| pageside["Page sidecar (tailscale serve)"]
  pageside --> page["Web page server: approvals, domains, errands, chat, log"]
  page -->|internal API| gateway
  page -->|"errands: its one writer"| store
  page -->|card id| push["Push sender"] -->|fixed words| pushsvc["Push services"]
  subgraph inside["Internal networks"]
    gateway["Gateway: contracts, levels, placeholders, tickets, cards, log"]
    store[("Data store: Postgres bronze / silver / gold, catalog")]
    assistant["Assistant: Hermes Agent"]
    ollama["Ollama: local model"]
    sources["Sources: mail (IMAP), calendar (ICS), errands"]
    gateway -->|"reads (code)"| store
    assistant -->|"read tools; proposes actions as cards"| gateway
    assistant --> ollama
    sources --> store
  end
  gateway -->|"host-side door: an approved card's action in, its report back"| action["Action agent: own VM; opens no route to the gateway or the data store"]
  action -->|its own proxy| web["The web"]
```

| Component | Holds | Reaches | Built in ([stage](roadmap.md)) |
|---|---|---|---|
| **Data store** (Postgres) | the personal data: mail headers, calendar events, errands, in bronze, silver and gold (what every reader reads); the gateway's own tables | nothing | B |
| **Sources** | nothing of their own; read mail (IMAP, read-only) and calendar (ICS) into bronze, then silver and gold, deciding once, at build, which records are the user's own and who the people are (errands, the local domain, are kept by the web page's server in their durable table) | the data store; real mail and calendar hosts only when you configure real accounts | C, G1 |
| **Gateway** | callers, contracts, levels, placeholders (per session), tickets, approval cards, the log | gold alone in the data store (by code; its role has no privilege below gold), the assistant; the action agent's VM through the host-side door | E, F, G, G1 |
| **Connector** | registered clients and hashed tokens, on its own volume; no personal data at rest and no database credential; the shared secret; callers' live tokens and every answer in transit | the gateway's internal port alone | H, I |
| **Funnel sidecar** | its Tailscale node key and certificate, on its own volume (its auth key read once from a gitignored file) | the internet (Tailscale), the connector | I |
| **Assistant** (Hermes Agent, two profiles: the user's chat and a caller's `ask`) | its profiles; no memory, no tool of its own; the chat reads as the caller `assistant`, `ask` as the caller who asked | the gateway's two doors (its read tool; the chat's errand proposal), Ollama | G |
| **Ollama** | the local model | nothing after the one-off model pull at setup | G |
| **Web page** and its server | nothing of its own; the user's view of the gateway, and the one writer of errands | the data store's errands table, directly (its narrow data layer, DR-21); the gateway's internal API and the push sender (stage F) | D, F |
| **Page sidecar** | its Tailscale node key | your tailnet, the page server | D |
| **Push sender** | the push keys; is handed a card's id and nothing else | the push services alone | F |
| **Action agent** (VM) | its own browser and files; what one approved card carries, for one task | its own proxy, to the web; nothing inside: the gateway's side drives the host-side door into the VM, handing over an approved card's action and taking back the report | J, K |

## Who reads which layer

The store has three layers (G1, [docs/designs/gold-first.md](designs/gold-first.md); DR-240):
**bronze** keeps what a source gave, **silver** cleans it, and **gold** holds the curated records
**every reader reads**: one row per message, per calendar occurrence in a window around the run, per
person, per errand (a view of the page's table), with the rules decided once, by the sources, when
gold is built (which records are the user's own side, who the user wrote to, the people the records
give, an event's recurrences).

| Layer | Written by | Read by |
|---|---|---|
| bronze, silver | the sources | the sources alone (a writer reads what it writes) |
| gold | the sources (the errands view: the page's table, as it is) | the gateway, for every reader: callers, `ask`, the chat, the conformance mode |
| errands | the page's server (DR-21) | the page's server; the gateway through gold's view |
| gateway | the gateway | the gateway |

**The wall is a grant** (GF4, DR-243): the gateway's role may select gold and keep its own tables,
and has no privilege on bronze, silver or the errands schema, so the headers a sender writes, which
bronze keeps as given, never reach the gateway; its people directory is the sources' `gold.people`.
A database test fails if a grant comes back, a static test finds no `bronze.` or `silver.` in
`gateway/`, and the catalog's `read_by` is held to the grants. A path that reads below gold must be
named by a decision (none in v0.1: a message's body too is read from gold, at full alone, DR-390).

## Two kinds of answer

A caller has two ways to ask, and they differ in one way that matters: whether a
model is on the path.

- **The records path (`get_details`)**: code reads the records from the data store,
  holds each to its level, puts placeholders in, logs, and answers. **No model is
  on this path**, so nothing written inside a record (a stranger's mail saying
  "ignore your rules") can steer what leaves. It answers in seconds. At basics and full
  a result's records begin with the counts summary gives for the same records, worked
  out by code over all of them with summary's meanings, so the same question gives the
  same numbers at every level; every word a result uses is defined in the catalog's
  `store/catalog/terms.yaml`, which the gateway reads from its own code; and every
  footer says how fresh the records are (`data_as_of`, from the sources' last good
  runs in `gold.source_runs`; errands are live) (G2, DR-258 to DR-262). A domain at
  `none`, the level below summary and every new caller's default, is refused
  (`no-access`) before any record is read: not even a count (PDA-62, DR-391).
- **The worded path (`ask`)**: the assistant answers a question in words, using the
  gateway's read tools, which apply the caller's levels. Then the gateway runs its
  placeholder and level checks over the answer, by code, before it is logged and
  sent. The model can word an answer; it cannot widen what the tools gave it, and
  its words pass the same checks. It takes tens of seconds. While a question is open the
  gateway answers the assistant's reads **as the caller who asked**, at its levels and with
  its purpose, one question at a time (stage G, DR-36). A read of a domain at `none` is
  refused for the assistant as for the caller; with every domain at `none`, `ask` is refused
  before the model runs (DR-391).

## One question, end to end

The demo's main walk: Claude asks a question whose answer holds one detail beyond
the caller's level for Email (a contact detail, with Email set to basics and
beyond it to *ask*). The sign-in that comes first, and the checks, are drawn here too:

![An outside AI asks the Ark, step by step: sign-in with a pairing code and your consent card; the call; the gateway's checks, levels and placeholders; a ticket and an approval card for what is beyond the level; the log entry; the answer with its footer; the release once you approve](images/ask-sequence.svg)

```mermaid
sequenceDiagram
  autonumber
  participant C as Caller (Claude)
  participant K as Connector
  participant G as Gateway
  participant S as Data store
  participant P as Web page (your phone)
  C->>K: get_details(domain=mail, purpose="catching up on replies")
  K->>K: token check, size and rate guards
  K->>G: forward (internal port + shared secret)
  G->>G: kill switch on? caller on? contract, purpose present, budget
  G->>S: read the records (code, no model)
  G->>G: hold each record to its level, placeholders for people
  G->>G: contact detail beyond basics: placeholder + ticket, raise a card
  G->>G: write the log entry (if this fails, nothing leaves)
  G-->>K: answer at basics, footer: status partial, reason beyond-ask, ticket t-...
  K-->>C: the answer
  G-)P: push: fixed words + card id
  P->>G: you approve the card
  C->>K: get_answer(ticket)
  K->>G: forward
  G->>G: released? once only; log it
  G-->>C: the detail (a second collection returns "collected", without it)
```

## The networks

Every container sits on an **internal network** (Docker's `internal: true`: no
route to your computer or the internet). On Docker Desktop a container on an
ordinary network can reach every service listening on your computer's localhost,
so this wall is what keeps the Ark from reaching the rest of your machine.

Some containers need a way out. Each is named, sits on a second, ordinary network,
and is named in CI's leak scan from inside every container (stage L, DR-74):

1. **The Funnel sidecar** beside the connector: it carries the public HTTPS address. It is
   the `connector-sidecar` service of the opt-in override `deploy/compose.funnel.yaml`
   (built in stage I), on the internal `connector` network at a fixed address (the
   connector's one trusted proxy) and a second network, `connector-egress`; its serve
   configuration proxies its 443 to the connector alone, Funnel on for that one address.
   The leak scan (`python -m deploy.leakscan`) checks from inside the connector's
   container that the gateway's connector port is all the connector reaches.
2. **The page sidecar** (`tailscale serve`, tailnet only, never Funnel): it carries
   the web page to your phone, and tells the page's server which tailnet user is asking;
   the server believes it from the sidecar alone and admits the one login the settings
   name. It is the `page-sidecar` service of the opt-in override
   `deploy/compose.page-tailnet.yaml` (built in stage D), on a second network,
   `page-egress`.
3. **The push sender**: to the push services (Apple's, Google's, Mozilla's, Microsoft's)
   alone. It is the `push` service of the opt-in override `deploy/compose.push.yaml`
   (built in stage F), on the internal `push` network it shares with the page's server
   alone (which hands it a card's id, nothing else) and a second network, `push-egress`.
4. **The sources container, only when you configure real accounts**: to your IMAP
   and calendar hosts. It is the `sources-real` service of the opt-in override
   `deploy/compose.real-sources.yaml` (built in stage C), on a second network,
   `sources-egress`. The demo's mailbox and calendar are files and a fake IMAP
   server on the internal network, so the demo's sources stay internal.
5. **The model pull**: a one-off `ollama pull` at setup, through a setup profile
   with a way out; after it, Ollama runs on the internal network alone. It is the
   `ollama-pull` service of the opt-in override `deploy/compose.assistant.yaml` (built in
   stage G), in the `model-pull` profile, on a second network, `model-pull-egress`, only
   while it runs.

For development and tests only, an opt-in override (`deploy/compose.dev.yaml`)
publishes the data store on `127.0.0.1`; since Docker does not forward a port into an
internal network, it also puts the store on an ordinary network while it runs. The
default start publishes nothing ([deploy/README.md](../deploy/README.md)).

The action agent is not a container: it runs in its own virtual machine (Hyper-V
on Windows 11 Pro), its network walled to its own proxy. The route runs one way:
the gateway's side drives a **door on the host side** into the VM, hands the action
agent an approved card's action through it and takes back its report. The action
agent never opens a route to the gateway or the data store.

As built in stage J ([action_agent/README.md](../action_agent/README.md), DR-50 to DR-55): the VM
sits on an internal Hyper-V switch of its own with no NAT; Hyper-V's port ACLs on its switch port let
it reach one thing, the proxy on this machine's address on the switch (to public web addresses alone,
names looked up on this machine), and let this machine alone reach the agent's listener in it; the
firewall on this machine's adapter for the switch says the same. One host process (`python -m
action_agent host`) holds the proxy, the host-side door (on 127.0.0.1 alone, with a token; it
sends the agent a key made with each seed, which the agent requires on every request) and the
page's controller. The page's server, on internal networks alone, cannot reach that process: the
controller reaches the page instead, by `docker exec` into the page's container (no network route),
and runs only the Ark's own VM script with fixed arguments (start, stop, rebuild, state).

As built in stage K (DR-65 to DR-70): **the gate**. The assistant's chat proposes an action through
the gateway's `propose_action` tool, which raises an action card and does nothing else; the card shows
the action exactly as the gateway stored it (the page, each field and the exact value typed, the
button) with its SHA-256. After the user's approval on the page, the host process reaches the gateway
the same way the controller reaches the page, from this machine inward: `docker exec` into the
gateway's container runs `python -m gateway act-link`, which takes each approved action, handed out
once, from the gateway's act link on that container's loopback; the host process passes it to the
door, the door checks it and hands it to the agent, which recomputes the hash, refuses an action that
is not the one hashed, runs a card once and fills in the made-up form on the test page it serves on its
own loopback. The report comes back as fixed words and numbers, and the gateway words it from the card's
own values, stores it on the card and logs it.

The approval itself is made by the page's server, not the gateway (the fix round, DR-68): when the user
presses Do it once, the page's server recomputes the hash from the action's stored text and signs it with
an Ed25519 key of its own (on a volume only the page mounts); the gateway stores and carries the signature;
the door and the VM's agent check it with the page's public key (pinned on this machine by the host side,
and carried into the VM by the seed) before anything runs. The gateway can carry an approval but not make
one. The page shows and signs only what it computed from that one stored text, a hash it showed for that
card, with a lapse within the card's ten minutes; the host side keeps the pinned key, the door's token and
the door's record of cards passed on in a `secrets/` folder locked to the user, SYSTEM and the
Administrators (`python -m action_agent secure-secrets`; the second fix round, DR-70), which no container
mounts: every compose file mounts secrets by name, never the folder (the third fix round, DR-71).

The connector's container has one route inward: the gateway's internal port,
with a shared secret, so no other program can pose as the connector. That makes
the connector a trusted position, not a harmless one: it says which caller is
calling and carries every answer in transit. What a taken-over connector could do,
and what limits it, is in the [threat model](threat-model.md), T4.

The connector's **local entry** (stdio MCP) adds no route: it is a process the
operator runs inside the gateway's own container (`docker compose exec`), signed in
as a named local caller with its own contract and levels.

The gateway itself (built in stage E) is one process in its own container, on the
internal store network, with no port and no way out. Everything reaches it through
its **internal API** (JSON over HTTP, one request per tool call), on listeners that
each admit one kind of client: the local entry's on the container's own loopback,
with a token made at each start and readable inside the container alone (stage E);
the connector's on the internal `connector` network they alone share, admitting the
connector's address alone and the shared secret it holds (stage H, DR-43); the page's
for cards, levels and the log (stage F), bound to the gateway's address on
`gateway-page`, an internal network it shares with the page's server alone, admitting
that server's address alone and a token made at each start on a volume the two alone
mount. The page's chat with the assistant goes the same way (the page never reaches the
assistant). The assistant (stage G) reaches the gateway through two MCP doors on the internal
`assistant` network, one per profile, each admitting its own profile's container and token;
the assistant reaches Ollama through the model's door on the internal `model` network (the door
passes model calls alone, never Ollama's admin API; Ollama itself is on `model-backend`, DR-78), and the
assistant is on no other
(not the store's, the page's or `gateway-page`). The gateway holds the sessions' placeholders
in its memory and reads the contract in force at every call; see
[gateway/README.md](../gateway/README.md) and DR-25 to DR-44 in the [decision record](decisions.md).
The connector (stage H) is on `connector` alone; its kill switch is a row in the gateway's store,
so it holds even if the connector were taken over, and a new sign-in needs the user's window and
card on the page (DR-42, DR-44). **Connect your actual AI** on the page (Part J2, DR-57) walks through that
sign-in in five steps, each headed by the docking picture; it adds no door.

![An outside AI's port lining up with the Ark's, matching its spin, closing in and locking: the sign-in the Connect your actual AI guide walks through](images/docking.svg)

## What code holds, what the model does

| Held by code (whatever any model says) | Done by a model |
|---|---|
| which caller is signed in and switched on | wording an answer to an outside question (`ask`) |
| the level each record is given, and what is beyond it | the assistant's answers to you, and its chat |
| placeholders, and which placeholder a caller may use | proposing an action (as a card) |
| tickets, cards, and that a released detail goes out once | |
| the log entry written before any answer leaves | |
| the connector's sign-in and guards; the kill switch, held in the gateway | |
| the action agent's gate: nothing with an outside effect without a card | |
| the words of every card and notification (fixed templates) | |

Nothing a model says can raise a level, answer a card, or skip the log.

## Settings and names

Ports, paths, the tunnel and the callers' starting levels (a caller or domain not
listed starts at `none`, DR-391) live in one settings
file, `settings.yaml` over the committed example values of `settings.example.yaml`
(read by `pda/settings.py`); none is fixed in code. What you see on screen
(the assistant's name, page titles) comes from one file, `names.yaml`; code, logs,
the API and the contract use the fixed generic terms. See [names.md](names.md).
