# The connector

The internet-facing door: remote MCP over streamable HTTP, OAuth sign-in with your approval on the
page, the guards, and the one internal port to the gateway with its shared secret. It stores no
personal data and holds no database credential; answers pass through it in transit. The design is
[docs/connector.md](../docs/connector.md); the decisions are DR-40 to DR-44 in the
[decision record](../docs/decisions.md). The local stdio entry for a client on your own machine is
the gateway's (`python -m gateway stdio`, stage E).

**Status:** built in stage H (this folder, the gateway's connector listener, the page's controls).
Its public address is the Funnel sidecar beside it (stage I, `deploy/compose.funnel.yaml`:
[deploy/README.md](../deploy/README.md#the-connector-on-the-internet), with the go-live checklist);
without it, it is reachable from your own machine alone, through the test override.

## What it serves

| Path | What |
|---|---|
| `/mcp` | MCP, streamable HTTP: the tools `ask`, `get_details`, `get_answer` (PDA-1), for a signed-in caller alone; 401 with the metadata's address otherwise (PDA-5) |
| `/.well-known/oauth-protected-resource` (and `/mcp` after it) | RFC 9728: this resource and its authorization server |
| `/.well-known/oauth-authorization-server` | RFC 8414: no registration endpoint, `S256` alone, public clients, client ID metadata documents |
| `/authorize` | sign-in: inside the enrolment window and with the window's pairing code, raises the window's one consent card on your page (and closes the window to any other sign-in) |
| `/authorize/pair` | the form asking for the pairing code your page shows (no script); it posts the request back to `/authorize` with the code (a code in a GET's query is not read) |
| `/authorize/wait`, `/authorize/shut` | the page that waits on the card, showing its code; the fixed page (one page and one status whether the window is shut, the switch off or the gateway unreachable) |
| `/token` | codes and refresh tokens (form-encoded), after the gateway's state is read (every request) |
| anything else | a bare 404 (PDA-44) |

## Signing a client in (claude.ai)

1. On your page, **Domains, Outside access: Open sign-ins** (five minutes): the page shows a
   eight-digit **pairing code** (shown as two groups of four; type it with or without the space).
2. In Claude, add the connector by its address (`https://<tunnel.connector_hostname>.<your
   tailnet>/mcp`) and connect. Your browser shows the connector's form asking for the pairing code:
   type it. Without it (or with a wrong one) no card is raised, the try counts toward the spike
   close, and the window stays open for you; so someone polling the sign-in cannot take your
   window. Five wrong codes, from anyone, close the window, and your page says so: open it again
   (a new code) when you are ready. Then the browser shows a waiting page with a six-letter code.
3. On your page, **Approvals**: the card "A new sign-in for ..." shows the pairing code it carried,
   the same six-letter code, the client and where answers go. Compare the codes; **Allow** only if
   they match and it is you, and refuse a card you did not start. The waiting page goes on by itself to Claude.
   The window takes one card: answering it closes the window, so open it again for another sign-in.

From then on Claude asks as the settings' `connector.caller` (`claude` by default), under that
caller's contract, levels and budget. An access token lasts an hour and is refreshed by Claude; a
refresh token is good once (used twice, by anyone, however soon, it ends the sign-in; a code used
twice ends it only when it comes back with its client and PKCE verifier: a leaked code alone ends
nothing). **Sign every outside client out** on the Domains page ends every sign-in at once: the
connector reads it at every `/token` request and before each signed-in MCP request, and the gateway
refuses a call of a sign-in begun before it.

## The guards and the switch

Size and rate limits, the Host and Origin checks and the spike close (50 refused sign-ins or tokens,
or tries outside the window, in ten minutes close it until you reopen it on the page; one address
counts ten at most) are in `guard.py` (DR-41). The rates count the connection's own address: an
`X-Forwarded-For` is believed only from a proxy in the settings' `connector.trusted_proxies`
(`--trusted-proxy`, or `PDA_CONNECTOR_TRUSTED_PROXIES`; empty by default; the Funnel override sets
its sidecar's fixed address, and Funnel sets the header to the caller's own address), and an IPv6
address counts by its /64. The connector refuses to start with an https address and no trusted
proxy (DR-41). The kill switch
is held in the gateway: **Off** on the Domains page refuses every call through the connector in
fixed words (`connector-off`), and no sign-in is taken; **On** serves again; both are in the log
(DR-44).

## The conformance suite's clients (stage H2)

Only with `--conformance-caller ID` (set by `deploy/compose.conformance.yaml` alone), the fixed list
gains one client per fixture caller, `http://localhost/pda-conformance/client/<ID>`, with one callback
on the loopback (`http://127.0.0.1/pda-conformance/callback`; the suite reads the code from the
redirect), each enrolling its own caller. Such a client is shut out (the fixed page, no card) unless
the gateway says its conformance mode is on, which it refuses for anything but the made-up life
(DR-46). The sign-in is otherwise the same: the window, the consent card, S256, the state read
before every code and token. The suite itself is [conformance/](../conformance/README.md).

## Files

| File | What |
|---|---|
| `app.py` | the web application: routes, the SDK's handlers, the MCP server, the sign-in's pages |
| `oauth.py` | the fixed client list, the authorization provider, the window and the consent card |
| `store.py` | its own SQLite: enrolled clients, hashed codes and tokens, the spike close |
| `guard.py` | the guards, the spike close, following the gateway's sign-out |
| `link.py` | its one way out: the gateway's connector listener, with the secret |
| `__main__.py` | `python -m connector serve --public-url ...` (`--conformance-caller ID`: the conformance suite's client for a fixture caller, stage H2) |
| `requirements.txt` | its own pinned packages (the MCP SDK below 2, uvicorn) |

Run in compose (deploy/README.md, "The connector"):

```
docker compose -f deploy/compose.yaml -f deploy/compose.connector.yaml up -d
```

## Tests

`connector/tests/test_oauth.py` (P5: no token, a malformed or made-up token, an expired token, a
signed-out token, an unknown client, a callback off the list, `plain` or no PKCE, registration:
refused; a signed-in caller gets the three tools as the caller it enrolled; rotation; a refresh
after the sign-out with no MCP request between, a code from before it, a stale store the gateway
catches; no token while off whatever the form carries; no code from an allowed card while shut; a
reused code, a refresh race and a duplicate refresh seconds apart ending the sign-in, the `pda`
scope), `test_guard.py` (404s, Host and Origin, 413, 429,
trusted proxies and IPv6 /64s, the capped table, the spike close and one address's share,
`/authorize` outside the window: one page whatever shut it, reported, no card; one card per window), `test_pairing.py` (the pairing
code: none, the form; wrong, nothing raised and counted; an outside poller takes nothing; the form
escapes what it carries; a code in a GET's query is not read; the fifth wrong code shuts the
window), `test_funnel.py` (the Funnel sidecar's compose shape, its address outside the range Docker
hands out, the key read without a carriage return, its serve configuration, the settings, the
refusal without a trusted proxy), `test_leakscan.py` (the leak scan's plan and judgement, a planted
leak, a reset from this machine, an attempt that could not be made, a resolved internet name, the
networks' gateways), `test_compose_connector.py` (P4 in the tests' compose
project, the leak scan run against it; the
conformance override sets the mode and publishes no control), `test_conformance_clients.py` (the
conformance clients: listed only with the flag, shut out unless the gateway's mode is on, each its own caller). S5 end to end, with
the real gateway: `gateway/tests/test_connector.py`.
