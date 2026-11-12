# The web page

The user's own page, phone-friendly and installable to the home screen: Errands now, and in
later stages the approval cards, the Domains page (what each caller may see), the chat with the
assistant, the log and the connector's switch. Served to the user's tailnet only, never to the
internet. Built in stage D of the [roadmap](../docs/roadmap.md) (the shell, the server, the
sign-in, Errands); stage F adds Approvals (with web push), Domains and Log, stage G the Chat.

| Folder or file | What it is |
|---|---|
| `server.py` | the page's server: the built page and a JSON API, standard library only; the sign-in gate |
| `errands.py` | the errands data layer: the one code that writes `errands.errands`, with its input checks |
| `__main__.py` | `python -m web serve` (the server) and `python -m web names` (the names the page is given) |
| `app/` | the page itself: Svelte 5, built with Vite (`npm ci`, `npm run build` -> `app/dist/`, not in git) |
| `app/src/lib/pages.js` | the navigation: each page's key and component (later stages plug theirs in here) |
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

## The API

| Method and path | What it does |
|---|---|
| `GET /api/session` | the owner's login, the display names (`names`), the page's `today` (or null: the device's own date), the `mode` (own or demo) |
| `GET /api/errands[?state=open\|done\|dropped]` | every errand (or those in one state), oldest first |
| `POST /api/errands` | `{title, notes?, due_on?}`: a new open errand, `source` page; 201 with the errand |
| `PATCH /api/errands/<id>` | any of `{title, notes, due_on, state}`: an edit, a tick (`done`, which sets `done_at`), an untick (`open`, which clears it), or a drop (`dropped`) |
| `GET /manifest.webmanifest` | the installable page's manifest, named from the names file |
| `GET /`, `/assets/...`, `/icons/...`, `/sw.js` | the built page; nothing outside `app/dist` is ever served |

Input is checked in `errands.py`: a title of 1 to 200 characters on one line; notes of at most
2,000 characters (line breaks kept, other control characters refused); a due date `YYYY-MM-DD`
between the years 1900 and 2200; a state of open, done or dropped; any other field refused. A
refusal is a 400 naming the field. Statements are parameterised, and column names come from a
fixed list, never from the request. The page shows every user word as text: Svelte escapes it,
and no component uses `{@html}`.

## The errands data layer, and who may write errands

`errands.errands` is durable: the user's own data, kept nowhere else. The page's server reaches
the store directly (DR-21), through `web/errands.py`, the only code that writes the table (the
made-up life's loader aside, which writes the demo database alone; a test lists every file that
names the table). The assistant and outside callers never get this route: stage E's gateway reads
errands through its own records tool, under the levels, and anything that later adds errands for
the assistant goes through the gateway too. The server writes one database: your own
(`page.mode: own`, the default; only a database carrying the user's store mark) or the made-up
life's (`page.mode: demo`; only the database carrying the demo's mark, never yours), and it
refuses to start otherwise.

## Display names

Every word on screen that names something (the app, the pages, the domains, the assistant) comes
from the names file through `pda/names.py`: the server hands the names to the page in
`/api/session`, puts the app's title into `index.html` (escaped) and names the manifest from it.
None is written in the page's code. Its tests take the names from the loader too, and pass
unchanged under the plain default and under the lighthouse sample theme (`web/tests/test_page.py`
runs `npm test` once per theme: the P9 hook).

## The page's pages, and how later stages plug in

`app/src/lib/pages.js` lists the pages in the navigation's order: Approvals, Errands, Domains,
Chat, Log. Each has a `key` (its label is `names["pages.<key>"]`) and a `component`; the pages not
built yet use `Later.svelte`, which says what the page will be and which stage brings it. A
later stage writes its own component under `app/src/pages/`, puts it in place of `Later` in
`pages.js`, and adds its routes to `server.py` (behind the same gate) with its tests. The route is
the address's hash (`#/errands`), so a notification can open the page at `#/approvals` (stage F).
The service worker (`app/public/sw.js`) keeps a copy of the page's own files, never an API
answer; stage F adds web push there.

## Build and run

```sh
cd web/app
npm ci                 # the pinned packages (package-lock.json)
npm test               # the page's own tests (vitest, jsdom; no browser download)
npm run build          # -> web/app/dist, which the page's server serves
```

The page's server runs in compose as the `page` service (image `pda-page:0.1-dev`: the pinned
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
override ever sets it. Outside development the server answers only the host names in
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
store, no port and no way out. Each test using the `page` fixture runs under both themes.
