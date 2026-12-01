"""The connector's web application (stage H): Streamable HTTP MCP on one path, OAuth's endpoints,
the sign-in's own two pages, behind the guard. See connector/README.md and docs/connector.md.

    /mcp                                         MCP (streamable HTTP), a signed-in caller alone
    /.well-known/oauth-protected-resource[/mcp]  RFC 9728: this resource and its authorization server
    /.well-known/oauth-authorization-server      RFC 8414: no registration endpoint, S256 alone,
                                                 client ID metadata documents, public clients (and
                                                 RFC 9207's `iss`, only when a listed client needs it)
    /authorize                                   the SDK's handler, over connector/oauth.py
    /authorize/pair                              the form asking for the window's pairing code (DR-42),
                                                 which posts the request back to /authorize with it (the
                                                 code is read from a posted form alone, never a query)
    /authorize/wait, /authorize/shut             the page that waits on the consent card; the fixed page
                                                 (one page and one status, whatever kept the door shut)
    /token                                       the SDK's handler (form-encoded), codes and refresh tokens,
                                                 after the gateway's state is read (every request)

Every tool call goes to the gateway's connector listener as the caller the sign-in enrolled, in
the session of its sign-in (the token's family: placeholders stay the same across refreshes), which
the gateway registered when the user's allowed consent card was turned into a code (the gateway
serves no other session, nor one registered before the user's sign-out: DR-43), and comes back as
the gateway wrote it. The connector sends no progress notifications while `ask`
waits; the transport's own keep-alive holds the call open.
"""

from __future__ import annotations

import contextlib
import html
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlparse

import anyio
from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.json_response import PydanticJSONResponse
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend, RequireAuthMiddleware
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import ProviderTokenVerifier
from mcp.server.auth.routes import build_metadata, build_resource_metadata_url
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import StreamableHTTPASGIApp
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.auth import OAuthMetadata, ProtectedResourceMetadata
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from connector import guard
from connector.link import LinkError
from connector.oauth import (DEFAULT_CLIENTS, PAIRING_MAX, PROVIDERS, REQUEST_FIELDS, REQUEST_NOTE, SCOPES,
                             ConnectorProvider, client_origins, needs_iss, same_url, served)
from connector.store import Store
from pda import tools

PAGE_REFRESH_S = 3
# One page for every shut door (the window shut, the switch off, the gateway unreachable): an outside
# caller cannot tell them apart from it (DR-42).
SHUT = {
    "shut": ("Not open for sign-ins", "This connector takes a new sign-in only while it is switched on and its "
             "owner has opened the window on their own page, for a few minutes. Ask them to open it, then "
             "connect again."),
    "gone": ("This sign-in has ended", "It was not allowed in time, or it was answered already. Connect again."),
}
PAIRING = ("<h1>Enter the pairing code</h1><p>The owner of this connector sees a pairing code on their own "
           "page while sign-ins are open. Type it here to ask for their approval.</p><p>If you are the owner: "
           "type it only if you started this sign-in yourself, moments ago, from your own Claude settings, in "
           "this browser tab. A sign-in link someone sent you would connect their account, not yours.</p>{again}"
           "<form method=post action=/authorize>{fields}<p><input name=pairing inputmode=numeric "
           "autocomplete=off maxlength={most} required autofocus aria-label='Pairing code'> "
           "<button>Ask for approval</button></p></form>")
AGAIN = "<p><strong>That code did not match.</strong> Check it on the owner's page and try again.</p>"
# The owner was left looking for the card on the demo's first install (DR-321): the page now says where it waits. The
# connector cannot know the page's address or the theme's names, so it names the page as the plain names do, and its
# place (the first page).
WAITING = ("<h1>Waiting for approval</h1><p>The owner of this connector approves this sign-in on their own "
           "page. The approval card there shows this code:</p><p class=code>{code}</p><p><strong>If you are the "
           "owner:</strong> now open your Ark's page and go to Approvals (its first page; your theme may name it "
           "otherwise). Check that the card there shows this same code, then allow it there.</p><p>This page goes "
           "on by itself once it is approved.</p>")


def page(title: str, body: str, refresh: str | None = None) -> str:
    head = f'<meta http-equiv="refresh" content="{PAGE_REFRESH_S};url={html.escape(refresh)}">' if refresh else ""
    return (f"<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            f"{head}<title>{html.escape(title)}</title><style>body{{font:16px system-ui;max-width:32em;margin:3em "
            f"auto;padding:0 1em}}.code{{font:700 2em monospace;letter-spacing:.2em}}</style></head>"
            f"<body>{body}</body></html>")


class Metadata(OAuthMetadata):
    """RFC 8414's metadata with RFC 9207's flag, which the SDK's model does not carry (DR-176)."""
    authorization_response_iss_parameter_supported: bool | None = None


@dataclass
class Built:
    app: Starlette
    door: guard.Door
    provider: ConnectorProvider
    store: Store


def who(store: Store, ctx) -> dict | None:
    """The sign-in a tool call carries, read again from its own Authorization header."""
    request = getattr(getattr(ctx, "request_context", None), "request", None)
    auth = request.headers.get("authorization", "") if request is not None else ""
    scheme, _, raw = auth.partition(" ")
    return store.token(raw.strip(), "access") if scheme.lower() == "bearer" and raw.strip() else None


def build_mcp(door: guard.Door) -> FastMCP:
    server = FastMCP(name="personal-data-ark", instructions=tools.INSTRUCTIONS, log_level="WARNING",
                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    async def forward(tool: str, arguments: dict, ctx) -> str:
        found = who(door.store, ctx)
        if found is None:
            return tools.unavailable()
        async with door.calls:
            try:
                return await door.link.call(found["caller"], found["family"], tool, arguments,
                                            started=found["started"])
            except LinkError as exc:
                guard.log({"tool": tool, "outcome": "unavailable", "link": exc.why})
                if exc.why == "signed-out":
                    # The gateway did not register this sign-in, or the user signed every client out
                    # since: it ends here too, so the client's next request is asked to sign in again.
                    door.store.revoke(family=found["family"])
                    await door.follow()
                return tools.unavailable()

    try:
        terms = tools.shipped_terms()    # the catalog's terms, from the copy the code ships with (GF7, DR-261)
    except tools.TermsCopyError as exc:
        raise SystemExit(f"connector: refused: {exc}") from None
    tools.register(server, forward, terms=terms)
    return server


def _loopback_http(public: str) -> bool:
    from urllib.parse import urlparse

    found = urlparse(public)
    return found.scheme == "http" and found.hostname == "127.0.0.1"


def build_app(public: str, caller: str, link, store: Store, *, providers=PROVIDERS, clients=DEFAULT_CLIENTS,
              clock=time.monotonic, wall=time.time, trusted_proxies=()) -> Built:
    """The connector at `public` (its address without /mcp), enrolling sign-ins as `caller`;
    `trusted_proxies` (connector.trusted_proxies) are the proxies whose X-Forwarded-For it believes. Of
    `providers` it serves every tested client and an untested one only when `clients` (connector.clients) names it
    (INS-33, DR-223); the guard's extra origins are the served clients' callbacks' origins (DR-224)."""
    public = public.rstrip("/")
    providers = served(providers, clients)
    if any(getattr(p, "demo", False) for p in providers) and not _loopback_http(public):
        # The demo's mock AI is the dev override's alone (DR-209): never beside an https (Funnel's) address.
        raise ValueError("the demo's mock AI is listed only by a connector on plain http on 127.0.0.1")
    # A client this connector no longer serves (taken off connector.clients, or one only another connector lists)
    # has no sign-in here any more: its enrolment, codes and tokens are deleted at the start, so choosing it again
    # starts from a new window, pairing code and card (DR-238). Its session at the gateway is not reachable without
    # them; "Sign every client out" on the page ends it there too.
    removed = store.forget_clients({c for p in providers for c in p.client_ids})
    if removed:
        guard.log({"event": "clients-removed", "count": len(removed)})
    door = guard.Door(store, link, clock=clock)
    provider = ConnectorProvider(public, caller, store, link, providers=providers, clock=wall)
    resource = public + "/mcp"
    mcp = build_mcp(door)
    mcp.streamable_http_app()           # makes its session manager
    prm_url = build_resource_metadata_url(resource)
    as_meta = build_metadata(public, None, ClientRegistrationOptions(enabled=False), RevocationOptions(enabled=False))
    if needs_iss(providers):
        # RFC 9207, only when a listed client needs it (DR-176): `iss` in every authorization response, exactly
        # the issuer said here (and the protected resource's authorization server, the same address), compared
        # as a string. Otherwise the metadata and every response are what they were before it (claude.ai's).
        as_meta = Metadata.model_validate(as_meta.model_dump())
        as_meta.authorization_response_iss_parameter_supported = True
        provider.issuer = str(as_meta.issuer)
    as_meta.client_id_metadata_document_supported = True
    as_meta.token_endpoint_auth_methods_supported = ["none"]
    as_meta.scopes_supported = SCOPES
    prm = ProtectedResourceMetadata(resource=resource, authorization_servers=[public], scopes_supported=SCOPES)
    token_handler = TokenHandler(provider, ClientAuthenticator(provider))

    async def protected_resource(request: Request) -> Response:
        return PydanticJSONResponse(content=prm, headers={"Cache-Control": "no-store"})

    async def authorization_server(request: Request) -> Response:
        return PydanticJSONResponse(content=as_meta, headers={"Cache-Control": "no-store"})

    async def token(request: Request) -> Response:
        if not (request.headers.get("content-type") or "").lower().startswith("application/x-www-form-urlencoded"):
            return JSONResponse({"error": "invalid_request", "error_description": "the body must be form-encoded"},
                                400)
        form = await request.form()
        sent = form.get("resource")
        if sent is not None and not same_url(str(sent), resource):
            return JSONResponse({"error": "invalid_target", "error_description": "the resource is not this server"},
                                400)
        # Every request, whatever its fields: the gateway's state first. The user's sign-out is
        # applied before any grant is read (a refresh token made before it is refused, even if no
        # MCP request came since), and no token is issued or rotated while the switch is off, the
        # connector closed, or the gateway cannot be asked (fail closed). The SDK's handler then
        # reads the grant its `grant_type` names, and that field alone.
        # A live sign-in's refresh is not shut by a spike close (a code's exchange is): DR-41.
        refreshing = form.get("grant_type") == "refresh_token" and \
            store.known(str(form.get("refresh_token") or ""), "refresh") == "live"
        if guard.shut(await guard.read_state(link, store), signing_in=not refreshing):
            return guard.closed_answer("/token")
        # The PKCE verifier, for the provider to tell a used code's own client replaying it (its
        # sign-in ends) from a leaked code alone (nothing ends).
        verifier = form.get("code_verifier")
        mark = REQUEST_NOTE.set({"verifier": verifier if isinstance(verifier, str) and len(verifier) <= 128 else None})
        try:
            return await token_handler.handle(request)
        finally:
            REQUEST_NOTE.reset(mark)

    authorization_handler = AuthorizationHandler(provider)

    async def authorize(request: Request) -> Response:
        # The request's own fields (a GET's query, or the pairing form's post), for the provider to
        # send back to the form, and the pairing code from the posted form alone: a code in a GET's
        # query is not read (it would sit in the browser's history, a proxy's log or a referrer).
        posted = request.method == "POST"
        given = await request.form() if posted else request.query_params
        note: dict = {"pairing": given.get("pairing") if posted else None,
                      "fields": {k: str(given[k])[:2000] for k in REQUEST_FIELDS if given.get(k) is not None}}
        mark = REQUEST_NOTE.set(note)
        try:
            response = await authorization_handler.handle(request)
        finally:
            REQUEST_NOTE.reset(mark)
        # The SDK's own error redirects to the client's callback get RFC 9207's `iss` here, as the
        # provider's code and refusal redirects do: one place decides, without changing the SDK's handler.
        if provider.issuer and response.status_code in (302, 303) and response.headers.get("location"):
            response.headers["location"] = provider.with_issuer(response.headers["location"])
        if note.get("refused"):
            request.scope["pda.refused"] = note["refused"]     # the guard reports and counts it
        return response

    async def wait(request: Request) -> Response:
        req = request.query_params.get("req") or ""
        state, value = await provider.consent_answer(req)
        if state == "waiting":
            return HTMLResponse(page("Waiting for approval", WAITING.format(code=html.escape(value)),
                                     refresh=f"/authorize/wait?{urlencode({'req': req})}"),
                                headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})
        if state in ("allow", "refuse"):
            return RedirectResponse(value, 302, headers={"Cache-Control": "no-store"})
        if state == "shut":
            return shut_page("shut")
        title, words = SHUT["gone"]
        return HTMLResponse(page(title, f"<h1>{html.escape(title)}</h1><p>{html.escape(words)}</p>"), 400,
                            headers={"Cache-Control": "no-store"})

    async def pair(request: Request) -> Response:
        query = request.query_params
        fields = "".join(f"<input type=hidden name={html.escape(k)} value=\"{html.escape(str(query[k])[:2000])}\">"
                         for k in REQUEST_FIELDS if query.get(k) is not None)
        body = PAIRING.format(again=AGAIN if query.get("again") else "", fields=fields, most=PAIRING_MAX)
        # `same-origin`, not `no-referrer`: under `no-referrer` a browser posts this form with `Origin: null`
        # (the Fetch standard's "append a request Origin header"), which the guard refuses as a foreign
        # origin, so no pairing code ever reached /authorize. `same-origin` keeps the connector's own
        # origin on that post and still sends nothing to any other site.
        return HTMLResponse(page("Enter the pairing code", body),
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                     "Referrer-Policy": "same-origin"})

    def shut_page(kind: str) -> Response:
        title, words = SHUT[kind]
        return HTMLResponse(page(title, f"<h1>{html.escape(title)}</h1><p>{html.escape(words)}</p>"), 403,
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    async def shut(request: Request) -> Response:
        return shut_page("shut")         # whatever its query says: one page, one status

    mcp_app = StreamableHTTPASGIApp(mcp.session_manager)
    routes = [
        Route("/mcp", endpoint=RequireAuthMiddleware(mcp_app, ["pda"], prm_url)),
        Route(urlparse(str(prm_url)).path, protected_resource, methods=["GET"]),
        Route("/.well-known/oauth-protected-resource", protected_resource, methods=["GET"]),
        Route("/.well-known/oauth-authorization-server", authorization_server, methods=["GET"]),
        Route("/authorize", endpoint=authorize, methods=["GET", "POST"]),
        Route("/authorize/pair", pair, methods=["GET"]),
        Route("/authorize/wait", wait, methods=["GET"]),
        Route("/authorize/shut", shut, methods=["GET"]),
        Route("/token", token, methods=["POST"]),
    ]
    routed = tuple(r.path for r in routes)

    async def bare(request, exc):
        return Response(status_code=getattr(exc, "status_code", 404))

    def note(event: str, why: str) -> None:
        guard.log({"event": event, "why": why})

    provider.note = note

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        # The refusals' totals are written by a timer, at most a minute after a refusal, and at shutdown,
        # never only at the next request (round 9 review, DR-163).
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(door.tally.run)
            try:
                async with mcp.session_manager.run():
                    yield
            finally:
                door.tally.flush()
                tasks.cancel_scope.cancel()

    app = Starlette(
        routes=routes,
        middleware=[
            Middleware(guard.Guard, door=door,
                       settings=guard.Settings(public, guard.trusted_networks(trusted_proxies),
                                               client_origins=client_origins(providers)), routes=routed),
            Middleware(AuthenticationMiddleware,
                       backend=BearerAuthBackend(ProviderTokenVerifier(provider), resource_server_url=resource)),
            Middleware(AuthContextMiddleware),
        ],
        exception_handlers={404: bare, 405: bare, 500: bare},
        lifespan=lifespan,
    )
    return Built(app, door, provider, store)
