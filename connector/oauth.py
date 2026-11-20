"""Sign-in (DR-40, DR-42): OAuth 2.1 through the MCP SDK's authorization support (`mcp<2`), to the
rules claude.ai keeps for a custom connector.

- **Who may sign in**: the client ids on a fixed list, each a client ID metadata document's
  address, with its callbacks written in here (`PROVIDERS`, claude.ai's first). Nothing is fetched
  at sign-in: a client id not on the list is unknown. Open registration is off: there is no
  `/register`, and the metadata names none.
- **S256 PKCE alone** (the SDK refuses a request with no challenge or another method); a callback
  not on the client's list is refused before anything is shown; RFC 8707's `resource`, when sent,
  must be this connector's MCP address.
- **The enrolment window and the consent card**: `/authorize` asks the gateway whether the user
  opened the window on the page. Outside it (or while the switch is off, or the gateway cannot be
  asked), the same fixed page with the same status, and no card; a try outside the window is
  reported to the gateway's log and counts toward the spike close. Inside it, the sign-in page asks
  for the **pairing code** the user's page shows while the window is open (`/authorize/pair`, a form
  that posts the request back to `/authorize` with `pairing`; a code in a GET's query is not read);
  a missing code shows that form and raises nothing; a wrong one raises nothing either, is reported
  and counts toward the spike close, and the window stays open for the user until the gateway has
  counted five (PAIRING_WRONG_MAX) wrong codes in it, from anyone (it closes then, and the user's
  page says why: DR-42). With the right code, the gateway raises one consent card (the client, its
  callback, the pairing code, a short code) and closes the window to any other sign-in, and the
  browser waits on a page showing the same short code; once the user allows it on the page, the
  gateway's state is read again (the switch, the sign-out) and the browser goes on to the callback
  with a code; refused, with `access_denied`.
- **The conformance mode** (stage H2, DR-46): `--conformance-caller ID` adds one client per fixture
  caller to the list, its id `CONFORMANCE_CLIENT/<ID>` and its one callback on the loopback
  (`CONFORMANCE_CALLBACK`, where nothing need listen: the suite reads the code from the redirect),
  each enrolling its own caller. Such a client is shut out unless the gateway says its conformance
  mode is on, which it refuses for anything but the made-up life; the gateway serves those callers
  only then.
- **The demo's mock AI** (`DEMO_MOCK`, the installer's Part 5.1, DR-209): the repository's own client, which
  plays an outside AI against the demo (`python -m demo.narrate`), its id `DEMO_MOCK_CLIENT` and its one
  callback on the loopback (`DEMO_MOCK_CALLBACK`, `127.0.0.1:7406`, where the mock AI listens for one sign-in). It is
  listed only by the dev override's connector (plain http on 127.0.0.1, `connector.__main__.providers_for`),
  which starts only beside a gateway serving the made-up life and is refused by any other (DR-33's rule);
  an https connector never lists it, and `build_app` refuses it beside an https address. It signs in as the
  connector's own caller, through the same window, pairing code and card as claude.ai.
- **Untested clients** (the installer's Part 7.2, decision 4, DR-223): an entry written from its vendor's public
  documents alone, which no one has signed in to an Ark end to end, is marked `tested=False` (ChatGPT's, `CHATGPT`).
  The list stays fixed in code; a connector serves such an entry only when `connector.clients` names it
  (`PDA_CONNECTOR_CLIENTS`, `served`): never by default, never by a setting that adds one. Each enrols a caller of
  its own (`Provider.caller`), and the guard's extra origins are the served entries' callbacks' origins
  (`client_origins`), so a client not chosen adds none. Taken off, its sign-ins are deleted at the connector's start
  (`Store.forget_clients`, from `build_app`), so choosing it again needs a new pairing code and card (DR-238).
- **Issuer identification** (RFC 9207, DR-176): only when a served client needs it (its entry's
  `needs_iss`: ChatGPT's, while `connector.clients` names it) does every authorization response the connector sends
  a client, a code or an error, carry `iss`, this connector's issuer exactly as its metadata then says
  it (`authorization_response_iss_parameter_supported`). With claude.ai alone, the default, neither is
  there: its responses and metadata are what they were before (claude.ai first meets `iss` in spike
  SP-3). The connector's own pages (the pairing form, the wait, the shut page) are not authorization
  responses and never carry it. A client that does not expect `iss` ignores it (RFC 9207, section 2.4).
- **Codes and tokens** are the store's (connector/store.py): hashed, short-lived, rotated; a code
  used twice with its client and PKCE verifier ends the sign-in it was exchanged for, and so does a
  refresh token used twice, by anyone, at any time (no grace: claude.ai's client id is public).
"""

from __future__ import annotations

import secrets
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlencode, urlsplit

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from connector import guard
from connector.link import LinkError
from connector.store import ACCESS_S, Store

SCOPES = ["pda", "offline_access"]
WAIT_S = 600                 # a sign-in page waits this long on its consent card (the card lapses then too)
SHORT = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
WINDOW_REFUSAL = "authorize-window"   # a sign-in tried outside the enrolment window: reported, counted
PAIRING_REFUSAL = "authorize-pairing" # a sign-in with a missing or wrong pairing code: reported, counted
PAIRING_MAX = 32                      # characters of a typed pairing code ("123 456")
# The authorization request's own fields, carried through the pairing form (nothing else is).
REQUEST_FIELDS = ("response_type", "client_id", "redirect_uri", "state", "code_challenge", "code_challenge_method",
                  "scope", "resource")

# The request being answered, for what the guard reports after it (a sign-in outside the window):
# the route puts a fresh dict here, the provider writes into it (connector/app.py).
REQUEST_NOTE: ContextVar = ContextVar("pda_request_note", default=None)


def note_refusal(why: str) -> None:
    found = REQUEST_NOTE.get()
    if isinstance(found, dict):
        found["refused"] = why


def noted(key: str):
    found = REQUEST_NOTE.get()
    return found.get(key) if isinstance(found, dict) else None


@dataclass(frozen=True)
class Provider:
    """One client that may sign in: its client ids (the exact addresses of its client metadata
    documents) and the callbacks a code may go to (exact)."""
    name: str
    client_ids: tuple[str, ...]
    callbacks: tuple[str, ...]
    caller: str | None = None        # the caller it enrols; None: the connector's own (connector.caller)
    conformance: bool = False        # served only while the gateway's conformance mode is on
    needs_iss: bool = False          # it needs RFC 9207's `iss`: listed, the connector sends it to every client
    demo: bool = False               # the demo's own client: listed by the dev override's connector alone (DR-209)
    # Signed in to an Ark end to end by someone. False: written from its vendor's public documents alone, served
    # only while `connector.clients` names it, and marked untested wherever it is shown (INS-33, DR-223).
    tested: bool = True

    @property
    def origins(self) -> tuple[str, ...]:
        """The web origins of its callbacks, computed (never a second list): the pages that may send the connector
        an `Origin`. Only https callbacks give one; a loopback callback (the conformance suite's, the mock AI's) is a
        native program's listener, not a page of another site, and adds none (DR-224)."""
        found = []
        for callback in self.callbacks:
            parts = urlsplit(callback)
            if parts.scheme == "https" and parts.netloc:
                found.append(f"https://{parts.netloc.lower()}")
        return tuple(dict.fromkeys(found))


def client_origins(providers) -> tuple[str, ...]:
    """The guard's extra origins: the served clients' callbacks' origins, in order, each once (DR-224)."""
    return tuple(dict.fromkeys(o for p in providers for o in p.origins))


def needs_iss(providers) -> bool:
    """Whether the connector sends RFC 9207's `iss` and says so: only when a listed client needs it (DR-176)."""
    return any(p.needs_iss for p in providers)


# claude.ai's client id (the address of the client metadata document it signs in with) and its
# published callbacks, on claude.ai and claude.com.
CLAUDE_AI = Provider(
    name="claude.ai",
    client_ids=("https://claude.ai/oauth/mcp-oauth-client-metadata",),
    callbacks=("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback"))

# ChatGPT, UNTESTED (the installer's Part 7.2, decision 4, DR-223): written from OpenAI's Apps SDK documentation
# alone, "Authentication", https://developers.openai.com/apps-sdk/build/auth, read 2026-11-19. Its client id and
# its callback are these fixed addresses only for a server that supports issuer identification (RFC 9207), hence
# `needs_iss`; otherwise both carry a per-connection id no fixed list can hold. No one has signed it in to an Ark:
# served only while `connector.clients` names it, as the caller `chatgpt`, never `claude`.
CHATGPT = Provider(
    name="chatgpt",
    client_ids=("https://chatgpt.com/oauth/client.json",),
    callbacks=("https://chatgpt.com/connector_platform_oauth_redirect",),
    caller="chatgpt", needs_iss=True, tested=False)

# The fixed list (DR-40): claude.ai's first. `connector.clients` chooses among these, never adds one.
PROVIDERS = (CLAUDE_AI, CHATGPT)
DEFAULT_CLIENTS = (CLAUDE_AI.name,)      # connector.clients' default: claude.ai alone


def served(providers=PROVIDERS, clients=DEFAULT_CLIENTS) -> tuple[Provider, ...]:
    """The clients a connector serves, from the list it is given: every tested one, and an untested one only when
    `clients` (connector.clients, PDA_CONNECTOR_CLIENTS) names it (INS-33, DR-223). A name that is no listed
    client's is refused: the setting chooses among the list, it never adds to it."""
    names = {p.name for p in (*PROVIDERS, *providers)}
    unknown = [c for c in clients if c not in names]
    if unknown:
        raise ValueError(f"connector.clients names a client the connector does not list: {', '.join(unknown)}")
    return tuple(p for p in providers if p.tested or p.name in clients)

# The conformance suite's clients (stage H2), one per fixture caller, only with --conformance-caller.
CONFORMANCE_CLIENT = "http://localhost/pda-conformance/client"
CONFORMANCE_CALLBACK = "http://127.0.0.1/pda-conformance/callback"


# The demo's mock AI (the installer's Part 5.1, DR-209): the repository's own client, listed by the dev override's
# connector alone (plain http on 127.0.0.1, beside the made-up life); its one callback is where demo/narrate.py
# listens, once, on the loopback.
DEMO_MOCK_CLIENT = "http://localhost/ark-demo/mock-ai"
DEMO_MOCK_CALLBACK = "http://127.0.0.1:7406/ark-demo/callback"
DEMO_MOCK = Provider(name="the demo's mock AI", client_ids=(DEMO_MOCK_CLIENT,), callbacks=(DEMO_MOCK_CALLBACK,),
                     demo=True)


def conformance_providers(callers) -> tuple[Provider, ...]:
    return tuple(Provider(name=f"the conformance suite ({c})", client_ids=(f"{CONFORMANCE_CLIENT}/{c}",),
                          callbacks=(CONFORMANCE_CALLBACK,), caller=c, conformance=True) for c in callers)


def same_url(a: str, b: str) -> bool:
    return a.strip().rstrip("/").lower() == b.strip().rstrip("/").lower()


def short_code() -> str:
    return "".join(secrets.choice(SHORT) for _ in range(6))


class Client(OAuthClientInformationFull):
    """A listed client. A scope it asks for that the connector does not know is left out, not refused."""

    def validate_scope(self, requested_scope: str | None) -> list[str] | None:
        if requested_scope is None:
            return list(SCOPES)
        return [s for s in requested_scope.split(" ") if s in SCOPES]


@dataclass
class Pending:
    client: OAuthClientInformationFull
    params: AuthorizationParams
    card: str
    code: str
    expires: float
    caller: str


@dataclass
class ConnectorProvider:
    """The SDK's OAuthAuthorizationServerProvider, over the fixed list, the store and the gateway."""
    public: str                       # the connector's address, without /mcp
    caller: str                       # the caller a sign-in enrols (one for every surface of one AI account)
    store: Store
    link: object                      # connector.link.GatewayLink
    providers: tuple = served()       # what it serves: claude.ai alone unless built with a choice (build_app)
    clock: object = time.time
    note: object = None               # (event, why) for the connector's own log and the spike count
    issuer: str | None = None         # RFC 9207's `iss`, the metadata's issuer exactly; None: not sent (app.py)
    pending: dict = field(default_factory=dict)
    # A code's look-up, take and the tokens it is exchanged for, one exchange at a time: a second
    # exchange of the same code finds it taken, after the first one's tokens exist (round 1 review,
    # crypto-auth L3).
    exchanging: object = field(default_factory=threading.Lock)

    @property
    def resource(self) -> str:
        return self.public + "/mcp"

    def _note(self, event: str, why: str) -> None:
        if self.note:
            self.note(event, why)

    # -- clients -----------------------------------------------------------------------------------

    def provider_of(self, client_id: str | None) -> Provider | None:
        return next((p for p in self.providers if isinstance(client_id, str) and client_id in p.client_ids), None)

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        found = self.provider_of(client_id)
        if found is None:
            self._note("sign-in", "unknown-client")
            return None
        return Client(client_id=client_id, redirect_uris=list(found.callbacks), client_name=found.name,
                      token_endpoint_auth_method="none", grant_types=["authorization_code", "refresh_token"],
                      response_types=["code"], scope=" ".join(SCOPES))

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        raise RegistrationError("invalid_client_metadata", "open registration is off")   # never routed

    # -- authorize: the window and the consent card --------------------------------------------------

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource is not None and not same_url(params.resource, self.resource):
            self._note("sign-in", "wrong-resource")
            raise AuthorizeError("invalid_request", "the resource is not this server")
        # The same fixed page, with the same status, whether the window is shut, the switch off or
        # the gateway unreachable: an outside caller learns nothing more from it (DR-42).
        shut = f"{self.public}/authorize/shut"
        try:
            state = await self.link.state()
        except LinkError:
            return shut
        if not state.get("on") or state.get("closed"):
            return shut
        found = self.provider_of(client.client_id)
        caller = (found.caller if found else None) or self.caller
        if found is not None and found.conformance and not state.get("conformance"):
            self._note("sign-in", "not-conformance")
            return shut                                                  # the conformance mode is off
        if not state.get("window"):
            self._note("sign-in", "window-shut")
            note_refusal(WINDOW_REFUSAL)
            return shut                                                  # a fixed page, and no card
        # The pairing code the user's page shows (DR-42): asked for before any card is raised, so an
        # outside poller cannot take the window's one card. None: not asked yet (the form, nothing
        # counted); anything else is checked by the gateway, which holds the code.
        pairing = noted("pairing")
        if pairing is None:
            return self.pair_page(again=False)
        if not isinstance(pairing, str) or not pairing.strip() or len(pairing) > PAIRING_MAX:
            return self._wrong_pairing()
        self._purge()
        code = short_code()
        try:
            card = await self.link.consent(caller, client.client_id, str(params.redirect_uri), code, pairing)
        except LinkError as exc:
            if exc.why == "wrong-pairing":   # nothing raised; the window stays open for the user
                return self._wrong_pairing()
            if exc.why == "window-shut":   # another sign-in took this window's one card first
                self._note("sign-in", "window-shut")
                note_refusal(WINDOW_REFUSAL)
            return shut
        req = secrets.token_urlsafe(24)
        self.pending[req] = Pending(client, params, card, code, self.clock() + WAIT_S, caller)
        return f"{self.public}/authorize/wait?{urlencode({'req': req})}"

    def pair_page(self, again: bool) -> str:
        """The form asking for the pairing code, carrying the authorization request's own fields."""
        fields = {k: v for k, v in (noted("fields") or {}).items() if k in REQUEST_FIELDS}
        if again:
            fields["again"] = "1"
        return f"{self.public}/authorize/pair?{urlencode(fields)}"

    def _wrong_pairing(self) -> str:
        self._note("sign-in", "wrong-pairing")
        note_refusal(PAIRING_REFUSAL)
        return self.pair_page(again=True)

    async def consent_answer(self, req: str) -> tuple[str, object]:
        """("waiting", code), ("allow", the callback with a code), ("refuse", the callback with
        access_denied), ("shut", None) when the card was allowed but the switch is off, the connector
        closed or the gateway cannot be asked now, or ("gone", None)."""
        found = self.pending.get(req)
        if found is None or found.expires < self.clock():
            self.pending.pop(req, None)
            return "gone", None
        try:
            state = await self.link.consent_state(found.card)
        except LinkError:
            return "waiting", found.code
        if state == "waiting":
            return "waiting", found.code
        if state == "approved":
            if self.pending.pop(req, None) is None:      # another request for this page took it
                return "gone", None
            # Read again before a code is issued: the switch, a spike close, the user's sign-out.
            if guard.shut(await guard.read_state(self.link, self.store)):
                self._note("sign-in", "shut")
                return "shut", None
            # The sign-in's session, registered with the gateway before the code is issued: the
            # gateway serves only a session it registered from a card the user allowed, once per
            # card (DR-43), so this connector cannot make a sign-in of its own.
            family = secrets.token_urlsafe(18)
            try:
                await self.link.sign_in(found.card, family, found.caller)
            except LinkError:
                self._note("sign-in", "not-registered")
                return "shut", None
            code = secrets.token_urlsafe(32)
            self.store.enrol(found.client.client_id, found.caller)
            self.store.put_code(code, client_id=found.client.client_id, caller=found.caller,
                                scopes=found.params.scopes or [], challenge=found.params.code_challenge,
                                redirect_uri=str(found.params.redirect_uri),
                                explicit=found.params.redirect_uri_provided_explicitly, family=family)
            return "allow", construct_redirect_uri(str(found.params.redirect_uri), code=code,
                                                   state=found.params.state, iss=self.issuer)
        self.pending.pop(req, None)
        if state == "declined":
            return "refuse", construct_redirect_uri(str(found.params.redirect_uri), error="access_denied",
                                                    state=found.params.state, iss=self.issuer)
        return "gone", None

    def with_issuer(self, location: str) -> str:
        """`location` with `iss` added when it is an authorization response: a redirect to a listed client's
        callback (the SDK's own error redirects among them), never to one of the connector's own pages."""
        base = urlsplit(location)._replace(query="", fragment="").geturl()
        if not self.issuer or base not in {c for p in self.providers for c in p.callbacks}:
            return location
        if "iss" in parse_qs(urlsplit(location).query):
            return location
        return construct_redirect_uri(location, iss=self.issuer)

    def _purge(self) -> None:
        now = self.clock()
        for key in [k for k, v in self.pending.items() if v.expires < now]:
            del self.pending[key]
        self.store.purge()

    # -- codes and tokens ----------------------------------------------------------------------------

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        found = self.store.code(authorization_code)
        if found is None or found["client_id"] != client.client_id:
            if found is None and self.store.code_reused(authorization_code, client.client_id, noted("verifier")):
                self._note("token", "code-reused")       # the sign-in it was exchanged for has ended
            else:
                self._note("token", "bad-code")
            return None
        return AuthorizationCode(code=authorization_code, scopes=found["scopes"], expires_at=found["expires"],
                                 client_id=found["client_id"], code_challenge=found["challenge"],
                                 redirect_uri=found["redirect_uri"], redirect_uri_provided_explicitly=found["explicit"],
                                 resource=self.resource)

    async def exchange_authorization_code(self, client, authorization_code: AuthorizationCode) -> OAuthToken:
        with self.exchanging:
            found = self.store.code(authorization_code.code)
            # The session the gateway registered when the code was issued (a code from before that, none).
            family = (found or {}).get("family") or secrets.token_urlsafe(18)
            if found is None or not self.store.take_code(authorization_code.code, family):
                # Not live, or taken a moment ago by another exchange of the same code (a race, whatever
                # this one read first): a reuse either way, so the sign-in it was exchanged for ends
                # (RFC 6749 section 4.1.2; with the client and the verifier, as code_reused asks).
                self.store.code_reused(authorization_code.code, client.client_id, noted("verifier"))
                raise TokenError("invalid_grant", "authorization code does not exist")
            # The sign-in started when its code was issued (the user's approval): a sign-out after it
            # and before this exchange still ends it.
            access, refresh, _ = self.store.issue(client.client_id, found["caller"], authorization_code.scopes,
                                                  family=family, started=found["made"])
        return OAuthToken(access_token=access, expires_in=ACCESS_S, refresh_token=refresh,
                          scope=" ".join(authorization_code.scopes) or None)

    async def load_refresh_token(self, client, refresh_token: str):
        found = self.store.token(refresh_token, "refresh")
        if found is None or found["client_id"] != client.client_id:
            if self.store.known(refresh_token, "refresh") == "ended":
                # A used one back: its whole family ends (the thief's new pair with it).
                self.store.use_refresh(refresh_token, client.client_id)
            self._note("token", "bad-refresh")
            return None
        return RefreshToken(token=refresh_token, client_id=found["client_id"], scopes=found["scopes"],
                            expires_at=int(found["expires"]), resource=self.resource, subject=found["family"])

    async def exchange_refresh_token(self, client, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        found = self.store.token(refresh_token.token, "refresh")
        # Spent first, whatever else: a refresh token already used (or used by a request racing this
        # one) ends its whole sign-in.
        if not self.store.use_refresh(refresh_token.token, client.client_id) or found is None:
            raise TokenError("invalid_grant", "refresh token does not exist")
        kept = [s for s in (scopes or found["scopes"]) if s in found["scopes"]]
        access, refresh, _ = self.store.issue(client.client_id, found["caller"], kept, family=found["family"],
                                              started=found["started"])
        return OAuthToken(access_token=access, expires_in=ACCESS_S, refresh_token=refresh, scope=" ".join(kept) or None)

    async def load_access_token(self, token: str) -> AccessToken | None:
        found = self.store.token(token, "access")
        if found is None or self.provider_of(found["client_id"]) is None:
            # Unknown, or of a client this connector no longer lists (the mock AI's beside an https address,
            # a client taken off the list): refused (DR-216). Such tokens are deleted at the start (DR-238); this
            # holds for any written since.
            return None
        return AccessToken(token=token, client_id=found["client_id"], scopes=found["scopes"],
                           expires_at=int(found["expires"]), resource=self.resource, subject=found["family"])

    async def revoke_token(self, token) -> None:    # revocation is the user's, on the page (sign every client out)
        return None
