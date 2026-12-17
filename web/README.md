# The web page

The user's own page, phone-friendly and installable to the home screen: Errands, the approval
cards (with web push), the Domains page (what each caller may see), the log and the chat with the
assistant; in a later stage the connector's switch. Served to the user's tailnet only, never to the
internet. Built in stage D of the [roadmap](../docs/roadmap.md) (the shell, the server, the
sign-in, Errands), stage F (Approvals with web push, Domains, Log) and stage G (the Chat).

| Folder or file | What it is |
|---|---|
| `server.py` | the page's server: the built page and a JSON API, standard library only; the sign-in gate |
| `errands.py` | the errands data layer: the one code that writes `errands.errands`, with its input checks |
| `gateway_client.py` | the server's way to the gateway's page listener (cards, levels, the log), with the token the gateway left for it |
| `notices.py` | web push on the page's side: this device's subscriptions (push services alone) and the notifier that hands the push sender each new card's id |
| `__main__.py` | `python -m web serve` (the server) and `python -m web names` (the names the page is given) |
| `app/` | the page itself: Svelte 5, built with Vite (`npm ci`, `npm run build` -> `app/dist/`, not in git) |
| `app/src/lib/pages.js` | the navigation: each page's key and component (later stages plug theirs in here) |
| `app/src/pages/` | Errands, Approvals (with `components/Card.svelte`), Domains, Chat, Log; `Later.svelte` for a page a later stage brings |
| `app/src/lib/cards.js`, `push.js` | the cards' fixed words; this device's notifications (subscribe, unsubscribe) |
| `app/public/` | the service worker (`sw.js`) and the icons (drawn by `tools/make_icons.py`) |
| `tests/` | the server's tests (Python); `app/tests/` holds the page's own (Node, jsdom) |

## How the owner signs in

There is no password and no pairing token. The page is reached only through its **sidecar**
(`page-sidecar`, in the opt-in override `deploy/compose.page-tailnet.yaml`), a Tailscale node
running `tailscale serve` (tailnet only; Funnel is off in its configuration). For every request,
`tailscale serve` sets the header `Tailscale-User-Login` to the tailnet user making it, and
**replaces any such header the client sent**, so on a request that comes from the sidecar the
header says who is asking. The page's server admits a request only when all of these hold:

1. it comes from the sidecar: the peer's address is one the name `page-sidecar` resolves to on
   the internal `page` network (the server also sits on the store's network, and a request from
   there, whatever header it carries, is refused);
2. it carries exactly one `Tailscale-User-Login` header (none or an empty one: **401**);
3. that login is `page.owner_login` from the settings (compared without case; any other login,
   two logins, or no owner set: **403**).

A request that changes something (POST, PATCH) must also be JSON and carry the page's own header
`X-Ark-Request: page`, and its `Origin` and `Sec-Fetch-Site`, when the browser sends them, must
say it came from the page itself. The sidecar signs in the *device*, so this is what keeps a
hostile site open in the owner's browser from writing through it (a cross-site form cannot set
the header; a cross-site script would need CORS, which the server never grants). Every answer
carries a strict Content-Security-Policy (scripts, styles and data from the page itself only,
no framing). Refusals use fixed words and never repeat the login given; the server's log names
the method, the path and the refusal's kind, never a login, a header or a body.

**The demo page** (the installer's, `deploy/compose.page-demo.yaml`; DR-191) has no sidecar: it is
published on `http://127.0.0.1:7403` (`ports.page_dev`), loopback of the computer the Ark is installed
on, so only a browser on that same computer can open it. Its server runs with `--demo-local`
(`PDA_PAGE_DEMO_LOCAL=1`): development's rules (the made-up life alone, `--mode own` refused; the `Host`
`127.0.0.1` or `localhost` at its published port alone, against DNS rebinding: DR-196), the demo's gateway required and
its health answering that it serves the made-up life before the store is even asked, and every request to
the gateway marked as a development page's, which a gateway serving your own store refuses (DR-33). A
browser sends no identity header, so a request with none is the demo's fixed owner (`demo-owner`); any
identity header but that one is refused (**403**). A change must be JSON with `X-Ark-Request: page` and
an `Origin` that is one of the page's own: here the `Origin` is required, not only checked when sent. So
web pages open in your browser cannot act through it, but **any program on this computer can act as the
demo's owner** while it runs: answer the made-up life's cards, change its levels, read its log. That is
why it serves the made-up life alone (the threat model, T7). The gateway's name is resolved at each
request and must be on a network the page's container is directly on (DR-193). **Not another machine on
your network** (DR-195): before anything else the server refuses every peer but the one its published
port's connections come from, the gateway of its `page-demo` network, worked out at its start from the
container's route table (**403** `not-the-published-port`; where it cannot be worked out, every peer is
refused, and the start says so); `PDA_PAGE_DEMO_PEER` in the override (or `--demo-peer`) names another
address should a Docker deliver the published port from one. Its approval key is in memory, never the
page's volume (DR-197).

## The API

| Method and path | What it does |
|---|---|
| `GET /api/session` | the owner's login, the display names (`names`), the page's `today` (or null: the device's own date), the `mode` (own or demo) |
| `GET /api/errands[?state=open\|done\|dropped]` | every errand (or those in one state), oldest first |
| `POST /api/errands` | `{title, notes?, due_on?}`: a new open errand, `source` page; 201 with the errand |
| `PATCH /api/errands/<id>` | any of `{title, notes, due_on, state}`: an edit, a tick (`done`, which sets `done_at`), an untick (`open`, which clears it), or a drop (`dropped`) |
| `GET /api/cards[?state=waiting\|answered\|all]` | approval cards, newest first, each read from its ticket's stored detail (the gateway's) |
| `GET /api/cards/<card>` | one card (the page opens at it from a notification) |
| `POST /api/cards/<card>/answer` | `{answer: send-once \| not-this-time, hash?}`: the owner's one answer; 409 `answered` or `lapsed` after that. On an action card, Do it once carries the hash the card showed: the server reads the card again, computes the hash from its stored text, signs `approve\|card\|hash\|lapse` with the page's own Ed25519 key (`web/approvals.py`, kept on the `page-approval-key` volume, made at the first start) and passes the signature to the gateway (DR-68); it signs only a hash this server computed and showed for the card itself, from a text of the one action shape, with a lapse ahead and within ten minutes (DR-70); 409 `changed` when the hash is not one it showed or the text changed, 409 `lapse` when the lapse is past or too far ahead, 503 `no-approval-key` when the page has no key, 400 `unsigned` from the gateway without a hash |
| `GET /api/domains` | each caller: kind, on or off, the contract in force, and per domain its level and what happens beyond it; the connector (stage H): `set_up`, its switch, a spike close, the window's seconds left, its pairing code, its public address (`public_url`, null while it has none; Part J2); the assistant's profile for outside questions (`ask`); each assistant profile's failed deletes of Hermes's sessions since the gateway started, with the sessions left for a later sweep not yet removed (`failed_deletes`, DR-95, DR-99: said on the page when above nought) |
| `GET /api/connector` | the connector alone, as above |
| `PATCH /api/connector` | `{on?, window?: "open" \| "close", reopen?: true, sign_out?: true}`: the owner's controls, passed to the gateway (409 `closed`: no window while it is off or closed) |
| `PATCH /api/callers/<id>` | `{levels?: {domain: {level?, beyond?}}, on?}`: a level change (a new contract version, in force from the caller's next call) or a switch; logged |
| `GET /api/log[?before=N]` | the log, newest first, 50 at a time: who, contract, tool, domain, purpose, status, the rule and the level given, the ticket, what crossed |
| `POST /api/chat` | `{messages: [{role: user \| assistant, text}]}` (20 at most, 2,000 characters each, the last the user's): one turn of the chat, through the gateway, which holds the assistant (stage G): `{text, proposals: [{title, due}], reads}`; 503 `no-assistant` or `assistant-unavailable`, 409 `busy` |
| `GET /api/quality` | model quality's report card (DR-155): the latest tuning and held-back cards' grades with ranges and bands, the breakdown by caller, the trend, the setup, the canary's last verdict, whether the running setup is accepted, files skipped; read from the night's cards mounted read-only (`PDA_QUALITY_DIR`) or, in demo mode, the demo's shipped card. Counts, shares, kinds and versions alone; 503 `quality-unreadable` with fixed words on any failure |
| `GET /api/vm` | the action agent's VM (stage J): `set_up` (its controller asked within a minute), its name, its state (`running`, `off`, `starting`, `stopping`, `saved`, `paused`, `missing`, `other`), an action under way (`busy`), the last outcome (`{action, outcome, why?}`); the VM's SYSTEM tasks (`tasks`: `registered`, `stale` (register again), `none`) and the last result one wrote (`ran`: `{action, result, at, why?}`, Part J3, DR-64); when stale, the files that changed since they were registered (`changed`: any of `vm.ps1`, `common.ps1`, `config.json`) |
| `POST /api/vm` | `{action: start \| stop \| rebuild}`: passed to the VM's controller on this machine (202); 400 for anything else, 409 `busy`, 503 `no-controller` (DR-55) |
| `GET /api/push` | whether notifications are set up here, and the push key (VAPID public key) to subscribe with |
| `POST /api/push/subscribe`, `/api/push/unsubscribe` | `{endpoint, keys: {p256dh, auth}}` or `{endpoint}`: this device's subscription, kept only when the endpoint is on a push service over HTTPS |
| `GET /manifest.webmanifest` | the installable page's manifest, named from the names file |
| `GET /`, `/assets/...`, `/icons/...`, `/sw.js` | the built page; nothing outside `app/dist` is ever served |

Input is checked in `errands.py`: a title of 1 to 200 characters on one line; notes of at most
2,000 characters (line breaks kept, other control characters refused); a due date `YYYY-MM-DD`
between the years 1900 and 2200; a state of open, done or dropped; any other field refused. A
refusal is a 400 naming the field. Statements are parameterised, and column names come from a
fixed list, never from the request. The page shows every user word as text: Svelte escapes it,
and no component uses `{@html}`.

Cards, domains and the log are the gateway's: the server checks the owner (the same gate), a
write's own header and the request's shape, then passes it to the gateway's page listener
(`gateway_client.py`, on the `gateway-page` network the two share alone, with the token the gateway
writes at each start to a volume the two alone mount). No caller can reach that listener, so no
caller can answer a card, change a level or read the log (PDA-9, PDA-38, PDA-43). Without the
gateway these routes answer 503 `no-gateway`. The chat goes the same way: the page never reaches
the assistant itself (the assistant is on no network of the page's). Its connection's deadline
(60 seconds) is extended to five and a half minutes once a chat's request has been read whole, for
the local model's answer alone.

## The errands data layer, and who may write errands

`errands.errands` is durable: the user's own data, kept nowhere else. The page's server reaches
the store directly (DR-21), through `web/errands.py`, the only code that writes the table (the
made-up life's loader aside, which writes the demo database alone; a test lists every file that
names the table). The assistant and outside callers never get this route: stage E's gateway reads
errands through its own records tool, under the levels, and anything that later adds errands for
the assistant goes through the gateway too. The server writes one database: your own
(`page.mode: own`; only a database carrying the user's store mark, and never with one of the
example's passwords) or the made-up life's (`page.mode: demo`, the example's and so a fresh
clone's; only the database carrying the demo's mark, never yours), and it refuses to start
otherwise.

## Display names

Every word on screen that names something (the app, the pages, the domains, the assistant) comes
from the names file through `pda/names.py`: the server hands the names to the page in
`/api/session`, puts the app's title into `index.html` (escaped) and names the manifest from it.
None is written in the page's code. Its tests take the names from the loader too, and pass
unchanged under the plain default and under the lighthouse sample theme (`web/tests/test_page.py`
runs `npm test` once per theme: the P9 hook).

## The page's pages, and how later stages plug in

`app/src/lib/pages.js` lists the pages in the navigation's order: Approvals, Errands, Domains,
Chat, Log. Each has a `key` (its label is `names["pages.<key>"]`) and a `component`; a page a later
stage brings would use `Later.svelte` (what it will be, and which stage brings it) until that stage
writes its own component, puts it in `pages.js` and adds its routes to `server.py` (behind the same
gate) with its tests. The route is the address's hash (`#/errands`); `#/approvals/<card>` opens
Approvals at one card, marked.

- **Approvals**: the waiting cards, then the ones answered lately. A card shows what would leave
  (the value, read from the same stored detail the release reads), to whom (the caller and its
  contract), why (the caller's purpose, as quoted text), the ticket and when it lapses, and two
  buttons: **Send once** and **Not this time** (their words from the names file). An answer is for
  that ticket alone and changes no level. A stage H card about the connector shows its own facts:
  **a new sign-in** (the caller, the client, where answers go and the code its sign-in page shows:
  **Allow** or **Not this time**), or **outside access closed itself** (**Reopen** or **Keep
  closed**). A stage K **action** card (DR-65) shows what the action agent would do in its VM: the
  page's address, each field and the exact value to type (quoted text isolated and left to right; a value
  with anything beyond ASCII has a line of its code points under it), the button, the action's hash as
  this page's server computed it from the stored text, where the proposal came from (the chat turn, your
  message, the domains read) and the fingerprint of the page's approval key; **Do it once** (sent with the
  hash shown, signed by the page's server: DR-68) or **Not this time**. All of it, the lapse too, is what
  the page's server computed from the action's one stored text, the text it signs (DR-70): a card without
  that text shows field names alone, no hash, and Do it once cannot be pressed; once it ran, the report the
  gateway worded, line by line. The chat links to an action card the assistant raised. Below them, this device's notifications: on or off.
- **Domains**: each caller, its contract version and its switch; for Email, Calendar and Errands
  what it may see (none, summary, basics, full) and what happens beyond (ask: a card for you; never).
  At none the caller gets nothing of that domain, so its beyond setting is greyed as not applying
  (DR-391); a new caller starts there, the demo's callers above it.
  A change is saved at once and in force from the caller's next call. **Outside access** (stage H,
  the connector), in this order (DR-397): **Open sign-ins** (the enrolment window, five minutes, which a new sign-in
  needs; it takes one sign-in's card, and answering that card closes it), with **Reopen** above it after the connector
  closed itself on a burst of refused sign-ins; its kill switch (Off refuses every call through it, in fixed words; On
  serves again; both logged); **Sign every outside client out**; and **Connect your actual AI** (Part J2, DR-57),
  greyed out until the connector has a public address, with what is missing said under it. It opens a five-step
  guide, which opens sign-ins itself (that button comes back when you leave it): choose your AI (the one step with Next); line up
  (Open sign-ins alone, nothing to copy yet, or "not on the internet yet"); match the spin (the
  window's real time left, the sign-in tab's question drawn first, the public address with Copy,
  held while the window is shut, its pairing code and the acts to do now, numbered); lock (the card's
  six characters big, then the real consent card, Allow or Not this time); finish in the AI, then
  docked on the user's "… says connected" once the gateway has registered the sign-in (the three
  tools, a question to try, Sign every outside client out). "Didn't work?" on every step (DR-388). Each
  step's header is the docking picture (`components/Dock.svelte`, drawn from `lib/dock.js`). The
  guide makes the page's existing calls alone (`/api/domains`, `/api/connector`, `/api/cards`,
  `/api/log`) and follows the real state: the sign-in's card (by its pairing code), a wrong code
  in the log, the window's end and why, the gateway's `signed-in` entry; a failed sign-in takes it
  back to step 3 with the reason. Without the connector it says so. Below the callers, when the assistant's
  profile for outside questions is not free: answering, paused after a question that was given up
  on, or stuck past its longest run (restart the assistant).
- **Chat** (stage G): you talk with the assistant (its name and greeting from the names file); each
  turn is answered whole (a local model can take a minute), shown as text, never markup. The
  conversation lives in the page alone (the last 20 turns are sent with each one) and is gone when
  you leave the page. When you ask it to add an errand ("pick up dry cleaning, Friday"), it
  proposes one: the page shows its title and day with **Add to Errands** and **Not now**, and only
  your Add posts it to `/api/errands`, through the errands' own rules (DR-37). It cannot add,
  change or send anything itself.
- **Domains, the action agent's VM** (stage J, `components/AgentVm.svelte`): under the callers, the
  VM's state in fixed words, **Start** (when off) or **Shut down** (when running), and **Rebuild...**,
  which asks again before it sends (a fresh install, 15 to 30 minutes); while an action runs, it says
  so and offers nothing; then the outcome ("Rebuilt: a clean VM, and only its proxy answers it", or why
  not, in fixed words). The server passes the action to the controller on this machine through its
  link (`web/vm.py`: the controller runs `python -m web vm-link` in the page's container; a listener on
  the container's loopback with a token made at each start, DR-55). Never in development mode: the
  server refuses `--dev` (or `PDA_PAGE_DEV`) with the VM link, and the dev override turns the link off.
- **Log**: every crossing, newest first: who, under which contract, the tool and domain, the
  purpose (quoted), the status, the rule and the level it was given by, any ticket, and what
  crossed (as text); card answers, level changes and switches too; a read the assistant made for
  a caller's question or for your chat says so; a call through the connector, the connector's own
  events (its switch, the window, a refused sign-in with its address) too. It is read here alone.

Every sentence on a card is a fixed template (`lib/cards.js`); caller text and values are shown
as text, never markup. The service worker (`app/public/sw.js`) keeps a copy of the page's own
files, never an API answer. It shows a push as its fixed words, and a tap on the notification
opens (or brings forward) the page at `/#/approvals/<card>`: it builds that address itself from a
card id of the expected shape, so a push can never send the page elsewhere.

### Notifications

A new card makes the page's server hand its id to the push sender (`push/`, its own container,
`deploy/compose.push.yaml`), which sends fixed words and the card's id to each subscribed device's
push service, signed with the VAPID key (contact: the settings' `push.contact`) and encrypted to
the device. A phone shows the notification; a tap opens the page at the card; you answer there
(a web app's notification on an iPhone has no buttons). On an iPhone this works only in the page
installed to the home screen, and the page asks for permission when you tap **Turn notifications
on** on Approvals. Setting it up: [deploy/README.md](../deploy/README.md#notifications).

## Build and run

```sh
cd web/app
npm ci                 # the pinned packages (package-lock.json)
npm test               # the page's own tests (vitest, jsdom; no browser download)
npm run build          # -> web/app/dist, which the page's server serves
```

The page's server runs in compose as the `page` service (image `ark-page:0.1-dev`: the pinned
Python image and `requirements.txt`; the code and `web/app/dist` are mounted read-only). It
publishes no port; your phone reaches it through the sidecar: see
[deploy/README.md](../deploy/README.md#the-page-on-your-phone).

### Development on this machine (the made-up life only)

To work on the page without a tailnet, fake the identity header yourself. Development mode
trusts any peer on this machine, so **the server refuses it except for the demo's page**
(`--mode demo`, the made-up life's database), and in it answers only requests addressed to
`127.0.0.1` or `localhost` at its own ports (the page's, `ports.page_dev`, and the dev
server's, `ports.page_vite`), so a website cannot rebind its own name to it.

```sh
# The demo's page on 127.0.0.1 (ports.page_dev, 7403), the dev override's store, any peer trusted:
python -m web serve --dev --mode demo --owner you@example.org
# or in compose (the override runs it with --mode demo whatever page.mode says):
#   docker compose -f deploy/compose.yaml -f deploy/compose.page-dev.yaml --profile demo up -d page
curl -H "Tailscale-User-Login: you@example.org" http://127.0.0.1:7403/api/session

# The page's dev server (ports.page_vite, 7404), adding the header on its way to the server:
cd web/app && PDA_DEV_LOGIN=you@example.org npm run dev     # then open http://127.0.0.1:7404
```

`--dev` (or `PDA_PAGE_DEV=1`, which `deploy/compose.page-dev.yaml` sets) makes the server trust
any peer; the owner's login is still required. Neither the default start nor the sidecar's
override ever sets it. In development the server never reaches a gateway serving your own
store (DR-33): the dev override gives the page no gateway, and the server refuses to start with
`--dev` and `--gateway` unless that gateway's health answer says it serves the made-up life
(`gateway serve --mode demo`); it marks each of its requests as a development page's, which a
gateway serving your own store refuses. Outside development the server answers only the host names in
`page.hosts` (by default `<tunnel.page_hostname>.<any tailnet>.ts.net`): the `Host` header must
be on that list, and an `X-Forwarded-Host`, when sent, must be one header and on it too
(`tailscale serve` keeps the browser's `Host` and sets `X-Forwarded-Host` to the same, replacing
any the browser sent); an `Origin`, when sent, must be one of them. Connections have a socket timeout (10 s) and a deadline (60 s), and at most
32 are served at once.

## Tests

```sh
.venv/Scripts/python -m pytest web/tests -q     # needs Docker for the store; the npm part needs npm ci
```

`test_auth.py`: the sign-in gate (no login, another login, two logins, no owner, not from the
sidecar, the sidecar found by name, the dev override, writes not from the page) and the database
marks. `test_gate.py`: the host allow list (rebinding refused), development mode for the demo
alone and loopback names only, logins compared without ASCII case alone, connection bounds. `test_errands_api.py`: the errands scenario's first half (the user adds, sees, ticks
off and edits errands on the page) through the API, unticking and dropping, every
input check, SQL- and HTML-looking text kept as text, errands in the user's store, the one
writer. `test_page.py`: the built page with the names in it, the manifest, nothing outside
`dist` served, and the page's own tests under each theme (they fail without `npm ci` in
`web/app`, unless `PDA_SKIP_NODE_TESTS=1` says to skip them knowingly). `test_compose_page.py`: the server in
its container in the tests' project, with a stand-in sidecar on the `page` network: the owner
admitted, others refused, the owner's login refused from the store's network, errands in the
store, no port and no way out; then the demo page (its override read without Docker, and in the
tests' project beside the demo's gateway: published on 127.0.0.1 alone, the demo's owner with no
header, other logins, hosts and origins refused, its port silent from the store's and the gateway's
networks, another container straight to its address refused, refused beside a gateway serving the tests'
own database). `test_demo_local.py` (no store, no Docker): the demo page's rules in process against a
stand-in gateway, the entry point's refusals before the store, the gateway's name held to the page's own
networks, and the one peer it answers. `test_vm_api.py` (stage J, no store needed): the VM's API and its
refusals (no controller, an action not in the list or of another shape, not the owner, no write
header, one action at a time), the link listener's (no token, a wrong token, another peer, a message
of unknown shape), and the whole chain, page to link to controller, with a made-up script runner.
`test_approvals_api.py`: a card raised by a ticket listed with
its value, caller, purpose and ticket; only the owner answers it, from the page, once; approving
releases the detail once and declining never; [S2](../docs/scenarios.md) (Email from basics to summary through the API,
the next `get_details` at summary, the log showing both answers with their rules); a device's
subscription kept on the push services alone; a new card reaching a fake push service as fixed
words and its id (VAPID signature and encryption checked). The page's own
`app/tests/approvals.test.js`: the cards, Send once and Not this time, a notification's address
opening the page at its card, the Domains page's change, the connector's switch shown read-only,
the log, and the service worker's push and tap. `app/tests/connect.test.js` (Part J2): the guide's
steps, the calls it makes and no other, the countdown from the real window, the card answered,
docked only on the gateway's entry, each failure backing off with its reason, reduced motion;
`app/tests/dock.test.js`: the picture's moments, play, spins, numbers and words as plain functions.
`app/tests/action.test.js` (stage K): the action card shows the page, each field and value (as text,
never markup), the button and the hash; Do it once and Not this time; the report; the chat's link.
`test_page.py` also checks the guide's list of AIs that sign in against the connector's.
`app/tests/chat.test.js`: a chat turn sent with the
page's header, the assistant's words and a proposal's title as text, S3 by chat (the proposal
added only by the user's Add, or not), the assistant missing. `test_approvals_api.py` also runs
S3's chat path through the server and an in-process gateway with a scripted chat profile. Each
test using the `page` or `theme` fixture runs
under both themes (P9).
