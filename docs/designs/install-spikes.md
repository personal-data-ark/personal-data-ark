# The installer's spikes: notes (Part 0)

> **Names since DR-311**: written before the rename. The installer's demo now runs in `ark-demo`, an Ark of your own in `ark`, the tests in `ark-test`; the images are `ark-*` and the command is `python -m ark.install` (docs/designs/ark-rename.md).

Notes for [the installer's design](install.md), section 11, Part 0. Written 2026-11-19 on branch
`install-1`, from the code at `a57a1fa` and from public documents, each read on 2026-11-19 and named
with its address. **Nothing here was tried against a running demo or a real client yet**: every step that
needs Docker, an account or a client's settings is written out for the user or for the build session
(section "What is left to try"). A client is claimed to work only once such a try is noted here.

| Spike | Conclusion now | What decides it |
|---|---|---|
| SP-1, Claude Code over the local entry | the line is known from the code; it needs only `deploy/compose.yaml` | a try on Windows and on Linux (the user's) |
| SP-2, Claude Code through the loopback connector | **(c) unknown until a user's try**; by default it does not fit (a random port), and it fits without loosening only if `--callback-port` holds the port fixed in a client ID metadata document sign-in | the user's try with the recorder |
| SP-3, claude.ai through Funnel | the user's, on a computer that runs no Ark of theirs, once a page can answer the card (Part 3) | the user's run |
| SP-4, ChatGPT | RFC 9207's `iss` fits the SDK without forking it, and is built, on only when a client that needs it is chosen (DR-176); ChatGPT's own caller at the connector door is built; its entry stays for Part 7.2, untested | a sign-in on a throwaway account, after Part 7.2 |
| SP-5, Grok and others | **parked**: xAI publishes no client id, callback or registration method of Grok's own | xAI's documents |

## SP-1: Claude Code over the gateway's local entry

**What the code says.** The local entry is `python -m gateway stdio --caller ID` (`gateway/__main__.py`,
the `stdio` subcommand; `gateway/stdio.py`). It runs **inside the gateway's container**: each tool call
goes to the gateway's local listener on that container's loopback, `http://127.0.0.1:7410/v1/call`
(`--api`; `LOCAL_PORT` in `gateway/__main__.py`), with the bearer token the gateway writes at each
start to `/run/pda-gateway/local.token` (`--token-file`), on a tmpfs only the gateway's user reads
(`deploy/compose.yaml`, the gateway's `tmpfs` and its healthcheck). **From the host there is no route
and no token**: nothing is published, so a host-side client cannot reach the API itself; it reaches it only
by having Docker run the entry in the container (`docker compose exec`), which is why the entry needs no
sign-in (docs/connector.md, its opening). The listener serves callers of kind `local` alone; the example's
`desktop` is one (`settings.example.yaml`, `callers.desktop.kind: local`).

**Which compose files `exec` needs.** `docker compose exec` finds the running container by its project and
service labels (`pda`, `gateway`); the files only have to define the service `gateway`, which
`deploy/compose.yaml` does. The overrides the demo was started with (the connector's, the assistant's)
change the gateway's command and networks, not its name, so they are not needed for `exec`. The project
directory is the first file's (`deploy/`), so compose reads `deploy/.env` for the interpolation, as at the
start. `-T` is required: no terminal, stdin and stdout are the protocol's. So the line is, with the
clone's absolute path (`<clone>`) and the project (`pda` for the installer's demo):

```sh
# Linux (and macOS, unclaimed)
docker compose -p pda -f <clone>/deploy/compose.yaml exec -T gateway python -m gateway stdio --caller desktop
```

```powershell
# Windows: docker.exe is a program of its own, so no `cmd /c` wrapper is needed
docker compose -p pda -f <clone>\deploy\compose.yaml exec -T gateway python -m gateway stdio --caller desktop
```

The design's line (section 4.4) adds `-f <clone>/deploy/compose.connector.yaml`; by the reasoning above it
is not needed, and the try below checks both.

**The user's step in Claude Code** (from Claude Code's MCP page, code.claude.com/docs/en/mcp, read
2026-11-19: `claude mcp add [options] <name> -- <command> [args...]`, everything after `--` passed to the
server untouched; scopes `local`, `project`, `user`). In a terminal in the clone's folder:

```sh
claude mcp add --transport stdio --scope local ark -- docker compose -p pda -f <clone>/deploy/compose.yaml exec -T gateway python -m gateway stdio --caller desktop
```

**The local scope, as DR-175 says**: it keeps the server for this folder alone, in the user's own Claude
Code file, and writes nothing into the clone. Project scope (`--scope project`) would write `.mcp.json` at
the clone's root, which this repository does not ignore today: it would show in `git status` with this
computer's path in it, and Claude Code asks once before it uses a project's server. Part 7.1 may still
choose project scope with a line in `.gitignore` for `.mcp.json`; the user's steps use the local scope.
What to see: `claude mcp list` shows `ark` as connected; in a new session, `/mcp` lists `ark` with three
tools (`ask`, `get_answer`, `get_details`); a question about the week calls `get_details`, answered at
`desktop`'s levels (summary), and the page's Log shows the call as `desktop`. Undo: `claude mcp remove ark`
(with the same `--scope`).

**The SDK script** (for the build session, **not run here**): the MCP Python SDK's own stdio client
launching exactly that line against a demo in the tests' project, listing the tools and making one
`get_details` call. It refuses `pda` by name. Kept with the build's notes as `sp1_stdio_client.py`; its
heart is:

```python
params = StdioServerParameters(command="docker", args=["compose", "-p", "pda-test", "-f",
    f"{clone}/deploy/compose.yaml", "exec", "-T", "gateway", "python", "-m", "gateway", "stdio",
    "--caller", "desktop"])
async with stdio_client(params) as (read, write):
    async with ClientSession(read, write) as session:
        await session.initialize()
        names = sorted(t.name for t in (await session.list_tools()).tools)   # ask, get_answer, get_details
        await session.call_tool("get_details", {"domain": "errands", "purpose": "SP-1 spike"})
```

**(Part 7.1, DR-234, DR-235)** The engine prints this line with `--demo-only` added at its end (the entry then serves a
gateway that says `demo` alone) and the local scope; the by-hand try is written in the design's section 11, Part 7.1
as built.

**Conclusion.** The line above, on both systems; `exec` with `deploy/compose.yaml` alone (to be confirmed by
the try, with and without the connector's file). Done when (section 11): the try on Windows and Linux.

## SP-2: Claude Code through the connector on loopback

**What Claude Code's public documents say** (read 2026-11-19):
- claude.com/docs/connectors/building/authentication: "Claude Code doesn't use [claude.ai's client], and
  instead uses its own Client ID Metadata Document and a loopback redirect". Its document is
  `https://claude.ai/oauth/claude-code-client-metadata`, which "declares `http://localhost/callback` and
  `http://127.0.0.1/callback`", and Claude Code "uses an RFC 8252 loopback redirect on an ephemeral port
  that varies per session" (for example `http://localhost:3118/callback`): servers are asked to "match
  both with the port component ignored". Claude uses a client ID metadata document only when the server
  advertises `client_id_metadata_document_supported: true` and `none` among its token endpoint methods,
  and otherwise falls back to dynamic registration.
- code.claude.com/docs/en/mcp: "By default, Claude Code picks a random available port for the OAuth
  callback. Use `--callback-port` to fix the port so it matches a pre-registered redirect URI of the form
  `http://localhost:PORT/callback`"; v2.1.229 sent `127.0.0.1` in place of `localhost`, v2.1.231 restored
  `localhost`. The page documents `--callback-port` as an option of its own, for a server with dynamic
  client registration too, not only beside `--client-id`; it does not say whether it holds in a client ID
  metadata document sign-in, so that path stays open (the user's try below).
- Neither page says whether Claude Code sends an `Origin` header (a native client's requests usually carry
  none), nor which MCP protocol version it asks for.

**What the connector's code says.** Registration is off and never routed (`connector/oauth.py`,
`register_client`; `connector/app.py`, `ClientRegistrationOptions(enabled=False)`); the metadata advertises
client ID metadata documents and `none` (`connector/app.py`), so Claude Code would take the document path.
Its client id is not on the fixed list (`PROVIDERS`), so `get_client` returns None and the SDK refuses it
before any page. Callbacks are compared whole (`mcp/shared/auth.py`, `validate_redirect_uri`: the
`redirect_uri` must be one of the client's own): there is no port-agnostic loopback rule, and adding one
would loosen DR-40 for every client.

**Conclusion: (c), unknown until a user's try.** By default Claude Code's callback is on a random port,
which cannot be listed: that path is **dropped, not loosened** (decision 3). It would fit as the connector
stands only if all of these hold, which no public document settles: (1) `--callback-port` fixes the port
in a client ID metadata document sign-in, with no `--client-id`; (2) the redirect it then sends is exactly
`http://localhost:<port>/callback` (or `127.0.0.1`: the version note above says it changed once); (3) it
sends no `Origin` the guard refuses, and a protocol version the SDK negotiates. Then Part 7.3 could list a
provider served by the dev connector alone: the client id above and the two exact callbacks on one fixed
port of the Ark's range (7407, say), with the user's line
`claude mcp add --transport http --callback-port 7407 ark-demo http://127.0.0.1:7405/mcp`. Even then it is
a loopback callback any local program could bind; the pairing code and the card on the page still stand
before any code is issued. **The user's try** needs no Ark: a small recorder (`sp2_recorder.py`, standard
library alone, on `127.0.0.1:7499`) plays a server that offers client ID metadata documents alone and
writes down what Claude Code sends, then stops the sign-in; the steps are in the user's batch. Until that
try, `connect.local` stays `stdio` alone, as the manifest has it.

## SP-3: claude.ai through Funnel, on the demo

Wholly the user's (a tailnet, an auth key, a claude.ai account and the consent card). **It cannot be run on
this computer's `pda`**, which is the user's own Ark, nor finished before **Part 3**: the consent card for
claude.ai's sign-in is answered on a page that reaches the gateway, which the demo has only with the demo
page (Part 3) or the page on the tailnet (deploy/README.md, "The page on your phone", with a second auth
key). The conformance mode's controls answer only the fixture's callers' cards (`gateway/conformance.py`,
`consent`), not `claude`'s. So the steps (in the user's batch) are deploy/README.md's "Going live: your
checklist" steps 1 to 10, on a second computer that runs no Ark of the user's, on a throwaway tailnet, with
`tunnel.connector_hostname: demo-mcp`, run once the demo page exists; the engine's own repeat comes at Part
6.1 (section 11). With claude.ai alone the connector sends no `iss` (DR-176): SP-3's first run is
claude.ai's sign-in exactly as before. Its run after Part 7.2, with a client that needs `iss` chosen
(`connector.clients: [claude.ai, chatgpt]`), is claude.ai's first sign-in with it, and its "Done when"
includes that claude.ai signs in as before.

## SP-4: ChatGPT

**What OpenAI's documents say** (developers.openai.com/apps-sdk/build/auth, read 2026-11-19). The client
id is `https://chatgpt.com/oauth/client.json` and the callback
`https://chatgpt.com/connector_platform_oauth_redirect` **for servers that support issuer
identification**; otherwise a per-connection `https://chatgpt.com/oauth/{callback_id}/client.json` and
`https://chatgpt.com/connector/oauth/{callback_id}`, which no fixed list can hold. Issuer identification
means: `authorization_response_iss_parameter_supported: true` in the metadata; the metadata's `issuer`
equal to the protected resource metadata's `authorization_servers` entry exactly; and `iss` in "every
successful and error authorization response", compared by "exact string comparison" (a response without
it, or with another, is refused). PKCE `S256`; `resource` sent on both the authorization and the token
request; for a client ID metadata document, `none` or `private_key_jwt` at the token endpoint. The page
says nothing of an `Origin` header or of a protocol version: those wait for a try.

**Can the connector add `iss` without patching the SDK? Yes** (mcp 1.30.0):
- The code and refusal redirects are the connector's own: `ConnectorProvider.consent_answer` builds them
  with the SDK's `construct_redirect_uri`, which takes any parameter (`mcp/server/auth/provider.py`).
- The SDK's own error redirects (`mcp/server/auth/handlers/authorize.py`, `error_response`: a bad
  request with a known client and callback, an `AuthorizeError` such as the wrong `resource`) come back
  through the connector's `/authorize` route, which already wraps the SDK's handler; it adds `iss` to a
  302 whose address is a listed client's callback, and to nothing else (the pairing form, the wait and the
  shut page are the connector's own pages, not authorization responses).
- The SDK's metadata model (`mcp/shared/auth.py`, `OAuthMetadata`) has no field for the flag; a subclass in
  `connector/app.py` adds it, and the SDK's JSON response serialises it.
- The issuer is `str(metadata.issuer)`, the very string the metadata and the protected resource's
  `authorization_servers` carry (`https://<host>/`, with pydantic's slash: the existing discovery test
  already holds `authorization_servers == [public + "/"]`).

**Does it harm an existing client? No.** RFC 9207, section 2.4: a client that does not support issuer
identification ignores the parameter. The MCP SDK's own OAuth client (`mcp/client/auth/oauth2.py`) takes
`(code, state)` from the app's callback handler and checks the state alone; it never reads `iss`. The
conformance suite reads the code with `parse_qs` (`conformance/wire.py`). claude.ai's sign-in is the one
tested path and is not documented either way, so `iss` is not sent to it until a client that needs it
is chosen; SP-3's run after Part 7.2 is where it first meets `iss` (above).

**Finding 1, settled: `iss` is added, on only when a client that needs it is on** (DR-176, amended by the
install-1 review's M2), built and tested on this branch: `Provider.needs_iss` (ChatGPT's entry will carry
it) turns it on. `connector/tests/test_iss.py` shows, with claude.ai alone, the metadata byte for byte
as before and no response carrying `iss`; and with a made-up client that needs it, the code and refusal
redirects, and the SDK's own error redirects, carrying `iss` equal to the metadata's issuer; the
connector's own pages and the unknown client and callback (no redirect at all) carrying none; the
metadata's flag; and the SDK client reading the code and state alone. Every existing connector test
passes unchanged.

**Finding 2, settled: ChatGPT's own caller at the connector door.** Today the gateway's connector door
accepts `connector.caller` alone (and the conformance fixture's callers in that mode). The smallest change,
built: `pda.settings.CONNECTOR_CLIENTS` maps each provider's name to the caller its sign-in enrols
(`claude.ai`: None, the connector's own; `chatgpt`: `chatgpt`), `connector.clients` chooses among them
(claude.ai always first, an unknown name refused), `Settings.connector_callers()` gives the connector's
caller and each chosen client's own, and the gateway's door is built from it
(`gateway/__main__.py`, `connector_door_callers`). An Ark that chooses no other client accepts exactly
`claude`, as today. `callers.chatgpt` starts at `claude`'s values in `settings.example.yaml`. Tests:
`pda/tests/test_settings_validate.py`. Left to Part 7.2, as designed: `CHATGPT` in `PROVIDERS` (untested,
served only when chosen), `PDA_CONNECTOR_CLIENTS` for the connector, the guard's origins from the served
callbacks, and the page's mark; a test holds `CONNECTOR_CLIENTS` to `PROVIDERS`, with `chatgpt` pending
until then.

**No real decision is left.** The entry stays marked untested until someone signs it in end to end
(decision 4). The user's try (a throwaway ChatGPT account, through the demo's Funnel, after Part 7.2) is in
the batch, with what to note: whether it sends an `Origin`, its protocol version, and whether the sign-in
completes.

## SP-5: Grok and other clients

**Grok.** xAI's own page (docs.x.ai/grok/connectors, read 2026-11-19) says only that a custom connector's
server "must be reachable over the public internet" and to "complete any required authentication": **no
client id, callback or registration method of Grok's own is published there.** X's documents for its own
MCP server (docs.x.com/x-ads-api/mcp, read 2026-11-19) have the user type into Grok a client id registered
at that server, no secret, "none (PKCE only)", with the callback `https://grok.com/connectors-oauth-exchange-code/`;
users' reports elsewhere describe dynamic registration and a `grokbot://` callback. That is X's
instruction for X's server, not xAI's statement of Grok's client, and a client id the user types is one
the server must hold: the connector could only list one it chose itself. **It stays a parked spike**: no
provider entry until xAI publishes Grok's client id (or its rule for a server-chosen one) and its
callbacks.

**Others.** No other client was found with a published client id and callbacks that fit the connector as
it stands (no registration, exact callbacks). Codex shares ChatGPT's sign-in (OpenAI's page above names
both); it gains nothing until ChatGPT's entry does.

## What is left to try

All in the user's steps batch (kept with the build's notes), in order: SP-2's recorder (no Ark needed),
SP-1 in Claude Code on Windows and Linux (a running demo), SP-3 after Part 3 (a second computer, a
throwaway tailnet, claude.ai), the ChatGPT try after Part 7.2. The build session runs the SP-1 script
against a demo in `pda-test` when that project is free. Each result is added here, with the client's
version and the date.
