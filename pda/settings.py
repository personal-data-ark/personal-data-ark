"""The settings file: ports, paths, the tunnel, the callers' starting levels and the demo.

One file, `settings.yaml` at the repository's root (gitignored), over the committed example
values of `settings.example.yaml`: a key the user leaves out takes the example's value, an
unknown key or a bad value stops the start-up with a message naming the key. The environment
variable PDA_SETTINGS may name another file.

    python -m pda.settings check                  validate, and say which file was read; refuse the
                                                  example's passwords for your own data, and a
                                                  Docker Compose older than 2.24.4
    python -m pda.settings env [--test]           the values the compose file reads, KEY=VALUE
    python -m pda.settings env --write            the same, into deploy/.env (gitignored), and the
                                                  settings without a password into deploy/services.local.yaml
    python -m pda.settings demo-only              exit 0 when no setting says the Ark serves or reads your
                                                  own data (own mode, your accounts); 1 when one does, or
                                                  when this is a checkout while a release copy is in use
    python -m pda.settings projects               the live and the tests' compose projects (project=,
                                                  test_project=), checked: what the tests' runners use
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import ipaddress
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pda.lazy_yaml import yaml

from pda import release

REPO = Path(__file__).resolve().parent.parent
EXAMPLE_FILE = REPO / "settings.example.yaml"
USER_FILE = REPO / "settings.yaml"
ENV_FILE = REPO / "deploy" / ".env"
PATH_VARIABLE = "PDA_SETTINGS"

DOMAINS = ("mail", "calendar", "errands")
LEVELS = ("none", "summary", "basics", "full")   # none: nothing of the domain (DR-391)
BEYOND = ("ask", "never")
START = {"level": "none", "beyond": "ask"}     # PDA-11: a caller not listed, or a domain left out, starts here
CALLER_KINDS = ("outside", "local")             # the assistant (stage G) is the gateway's own, not set here
RESERVED_CALLERS = ("assistant",)               # the gateway's own caller for the user's chat (DR-35)
MODEL_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}(?::[a-z0-9][a-z0-9._-]{0,63})?$")
# The assistant's model and its window (DR-38, DR-144): `assistant.model` null takes the default, or the
# small GPU's with `assistant.small_gpu`; `assistant.num_ctx` null takes the window Hermes needs at least
# (it refuses a smaller one), up to the demo model's own longest.
DEFAULT_MODEL = "qwen3.5:9b"
SMALL_GPU_MODEL = "qwen3.5:4b"
NUM_CTX_LEAST = 65536
NUM_CTX_MOST = 262144
KV_CACHE = {False: "q8_0", True: "q4_0"}       # Ollama's cache of the window: 8-bit, or 4-bit on a small GPU
BUDGET = {"requests": 500, "minutes": 1440}     # a caller's budget unless set: 500 requests a day
GATEWAY_MODES = ("own", "demo")
# Model quality's private folder when `quality.private_dir` is empty (quality/split.py's DEFAULT_PRIVATE, kept
# equal by pda/tests/test_settings.py)
QUALITY_PRIVATE_DEFAULT = Path("~") / ".personal-data-ark" / "model-quality"
POSTGRES_PORT = 5432  # refused for every ports.* value: it is very likely another database's
RESERVED_DATABASES = ("postgres", "template0", "template1")

_PROJECT = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
# The example's two project names: the live project may never take the tests' (the tests' runners take
# their project down with its volumes), nor the tests' project the live one's default (round 1 review,
# infrastructure M2). The example's project is the demo's, `ark-demo`; an Ark of your own runs in `ark`
# (deploy/README.md), or in the `pda` it was made in before the rename (DR-311, DR-360).
DEFAULT_PROJECT = "ark-demo"
DEFAULT_TEST_PROJECT = "ark-test"
OWN_PROJECT = "ark"
LIVE_PROJECTS = (DEFAULT_PROJECT, OWN_PROJECT, "pda")     # never the tests' project, which the tests take down
TEST_PROJECTS = (DEFAULT_TEST_PROJECT, "pda-test")        # never a live one
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_HOST = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_CALLER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
ROLES = ("sources", "page", "gateway", "page_dev")         # each service's own role in the store (DR-32)
SERVICE_SETTINGS_FILE = REPO / "deploy" / "services.local.yaml"  # settings.yaml without a password (gitignored)
_PASSWORD = re.compile(r"^[A-Za-z0-9._~+=-]{8,128}$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")         # a mailbox's, calendar's or secret's short name
_IMAP_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$")
_FOLDER = re.compile(r"^[ -~]{1,200}$")                    # printable ASCII (no modified UTF-7 in v0.1)
_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+$")
_LOGIN = re.compile(r"^[^@\s,;<>\"']{1,200}@[^@\s,;<>\"']{1,200}$")  # a Tailscale login
_DOMAIN = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$")
_PAGE_HOST = re.compile(r"^(?:(?:[a-z0-9][a-z0-9-]{0,62}|\*)\.)*[a-z0-9][a-z0-9-]{0,62}(?::[0-9]{1,5})?$")
PAGE_MODES = ("own", "demo")
PAGE_SERVICES = ("page",)  # the page server's compose service name, which its sidecar's must differ from
# The clients the connector may serve, by their provider's name in connector/oauth.py (`PROVIDERS`, but the
# conformance suite's and the mock AI's), each with the caller its sign-in enrols: None, the connector's own
# (connector.caller). `connector.clients` chooses among these; it never adds one (DR-40, DR-176). A test holds
# the names and callers to connector/oauth.py (the installer's Part 7.2 added ChatGPT's, untested: DR-223). The
# connector and the gateway's door both read the choice from PDA_CONNECTOR_CLIENTS, which `env --write` writes from
# these settings and deploy/compose.connector.yaml passes to both (`with_connector_clients`, DR-238).
CONNECTOR_CLIENTS = {"claude.ai": None, "chatgpt": "chatgpt"}
CONNECTOR_CLIENT_FIRST = "claude.ai"   # the client the connector was built and checked for: always first
# The connector's own names on its networks, which the Funnel sidecar's machine name must differ from
# (in a container named like its proxy target, the target's name would point at the sidecar itself).
CONNECTOR_SERVICES = ("connector", "connector-for-gateway", "connector-for-funnel", "gateway", "gateway-for-connector")
_TAILNET = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$")
MAIL_KEYS = ("account", "host", "port", "username", "password_secret", "folders", "sent_folders",
             "addresses", "ca_file")
CALENDAR_KEYS = ("calendar", "url_secret", "file", "own_events")
# The places in deploy/compose.real-sources.yaml for the sources' secrets, each mounted by its own name
# (PDA_SOURCES_SECRET_A to _H and their _FILE), never the secrets folder whole (Part K's third fix round).
SOURCE_SECRET_SLOTS = "ABCDEFGH"
NO_SECRET_FILE = "./no-secret.txt"     # deploy/no-secret.txt: what a place not used mounts
# The other services' secrets in the same folder (round 2 review, crypto-auth L2; DR-90): a source naming one
# would have it mounted into sources-real, which parses outside mail and reaches the internet. A test holds
# this list to every name the compose files mount for another service and the host side's own files (the
# installer's file of the user's own values among them: DR-290).
OTHER_SECRETS = ("page_ts_authkey", "connector_ts_authkey", "vapid_private.pem", "vapid_public.txt",
                 "door.token", "door-handed.txt", "page-approval.pub", "install-personal.yaml")
# The settings that are the user's own without being secret (docs/designs/install.md, section 6.3): who they are,
# their tailnet and its machines' names, their addresses, the organisations they name, their folders and their
# own accounts. An output that shows settings to an agent (the installer's `check`, DR-186) shows these as
# `changed`, never their values. A name ending in "." stands for every key under it.
PERSONAL_KEYS = ("tunnel.tailnet", "tunnel.connector_hostname", "tunnel.page_hostname", "tunnel.connector_authkey_file",
                 "page.owner_login", "page.hosts", "push.contact", "connector.public_url", "connector.trusted_proxies",
                 "gateway.named_organisations", "paths.", "sources.", "action_agent.vm_dir",
                 "action_agent.refuse_addresses", "quality.private_dir", "quality.cards_dir")


def _funnel_subnet(text: str):
    """A sidecar's network (the connector network when the Funnel sidecar is up; the page network with
    the page's sidecar): its subnet, the Funnel sidecar's address (the last host; left free on the page
    network), the range Docker hands out to the other containers there (the subnet's lower half, so the
    fixed addresses are never given to another container), and the address of the sidecar's proxy target
    (the host before the last: the connector's, the page server's; DR-137): (network, address, range,
    target), or None when it is not a private IPv4 /24 to /29."""
    try:
        net = ipaddress.ip_network(text, strict=True)
    except (TypeError, ValueError):
        return None
    if net.version != 4 or not net.is_private or not 24 <= net.prefixlen <= 29:
        return None
    return (str(net), str(net.broadcast_address - 1), str(next(net.subnets(prefixlen_diff=1))),
            str(net.broadcast_address - 2))


def _network(text: str) -> bool:
    """An IP address or network (`172.30.0.5`, `172.30.0.0/28`, `fd00::/64`)."""
    import ipaddress

    try:
        ipaddress.ip_network(text, strict=False)
    except ValueError:
        return False
    return True


class SettingsError(ValueError):
    """A settings file that cannot be used; the message names the key."""


def _read(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:     # a file that is not UTF-8 is refused like any other (R1)
        raise SettingsError(f"settings: cannot read {path.name} ({type(exc).__name__})") from None
    except yaml.YAMLError as exc:
        raise SettingsError(f"settings: {path.name} is not valid YAML ({exc.__class__.__name__})") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise SettingsError(f"settings: {path.name} must be a mapping of keys")
    return data


def _merge(base: dict, over: dict, where: str = "") -> dict:
    """`over` on top of `base`, key by key; a key `base` does not have is an error, except
    under `callers`, where any caller id may be added, and `gateway.named_organisations`, which
    the user's mapping replaces whole."""
    out = dict(base)
    for key, value in over.items():
        name = f"{where}{key}"
        if where == "callers." or name == "gateway.named_organisations":
            out[key] = value
        elif key not in base:
            raise SettingsError(f"settings: unknown key {name}")
        elif isinstance(base[key], dict) and key != "callers":
            if not isinstance(value, dict):
                raise SettingsError(f"settings: {name} must be a mapping")
            out[key] = _merge(base[key], value, name + ".")
        elif key == "callers":
            if value is None:
                value = {}
            if not isinstance(value, dict):
                raise SettingsError("settings: callers must be a mapping of caller ids")
            out[key] = _merge({}, value, "callers.")
        else:
            out[key] = value
    return out


def _example_store() -> dict:
    return _read(EXAMPLE_FILE)["store"]


def example_passwords() -> frozenset[str]:
    """Every password the example holds (the store's and each role's): the same in every clone."""
    example = _example_store()
    return frozenset([example["password"], *(example["roles"][name]["password"] for name in ROLES)])


def own_data(settings: "Settings") -> list[str]:
    """The settings that say the Ark serves or reads your own data (empty: the made-up life alone)."""
    own = [key for key in ("gateway.mode", "page.mode") if settings.get(key) == "own"]
    if settings.get("sources.mail") or settings.get("sources.calendars"):
        own.append("sources (your own accounts)")
    return own


def demo_password_problem(settings: "Settings") -> str | None:
    """Why these settings must not run with the example's demo passwords, or None. They are the
    same in every clone, so they are for the made-up life alone: settings that serve your own store
    (gateway.mode or page.mode `own`) or read your own accounts, from a file of yours or not, must
    give the store and every role a password of its own: none may be any of the example's (a role
    given another role's example password is no better)."""
    st, examples = settings.data["store"], example_passwords()
    own = own_data(settings)
    if not own:
        return None
    kept = (["store.password"] if st["password"] in examples else []) + [
        f"store.roles.{name}.password" for name in ROLES if st["roles"][name]["password"] in examples]
    if not kept:
        return None
    return (f"settings: {', '.join(kept)} still hold the example's demo passwords, which every clone shares, while "
            f"{', '.join(own)} serve your own data: set a password of your own for each (8 to 128 of "
            "letters, digits and ._~+=-), then `python -m store migrate`; for the made-up life alone, set "
            "gateway.mode and page.mode to demo")


NO_PUBLIC_URL = "https://ark-connector.invalid"   # connector.public_url null: an address no one reaches

SERVICE_VARIABLE = "PDA_SETTINGS_SERVICE"  # set by compose for a container that mounts the settings


def _holds_a_password(data) -> bool:
    if isinstance(data, dict):
        return any(key == "password" or _holds_a_password(value) for key, value in data.items())
    if isinstance(data, list):
        return any(_holds_a_password(value) for value in data)
    return False


def _need(cond: bool, key: str, why: str) -> None:
    if not cond:
        raise SettingsError(f"settings: {key} {why}")


def _validate_compose(c: dict) -> None:
    """The two compose projects: the tests' runners and fixtures take the tests' project down with its
    volumes (`down -v`), so the live project can never be it, by name or by the tests' default."""
    for key in ("project", "test_project"):
        _need(isinstance(c[key], str) and bool(_PROJECT.match(c[key])), f"compose.{key}",
              "must be lower-case letters, digits, '-' or '_'")
    _need(c["project"] != c["test_project"], "compose.test_project", "must differ from compose.project")
    _need(c["project"] not in TEST_PROJECTS, "compose.project",
          f"must not be {c['project']}, the tests' project's default name: the tests take it down with "
          "its volumes")
    _need(c["test_project"] not in LIVE_PROJECTS, "compose.test_project",
          f"must not be {c['test_project']}, a live project's name (the demo's {DEFAULT_PROJECT}, an Ark of your "
          f"own's {OWN_PROJECT}, or pda before the rename)")


def compose_projects(path: str | os.PathLike | None = None) -> tuple[str, str]:
    """(compose.project, compose.test_project) from the settings file `load` would read, checked by the
    compose rules alone (another key's problem does not hide them; a file that cannot be read is
    refused, never taken as the example's): SettingsError otherwise. For the runners that bring the
    tests' project up and take it down with its volumes."""
    base = _read(EXAMPLE_FILE)
    chosen = path or os.environ.get(PATH_VARIABLE) or (USER_FILE if USER_FILE.is_file() else None)
    raw = {}
    if chosen is not None:
        if not Path(chosen).is_file():
            raise SettingsError(f"settings: the settings file {Path(chosen).name} does not exist")
        raw = _read(Path(chosen))
    given = raw.get("compose", {})
    if not isinstance(given, dict) or set(given) - set(base["compose"]):
        raise SettingsError("settings: compose holds keys other than project and test_project")
    c = {**base["compose"], **given}
    _validate_compose(c)
    return c["project"], c["test_project"]


def test_project(path: str | os.PathLike | None = None) -> str:
    """The tests' compose project (compose.test_project), refused (SettingsError) when it is the live one."""
    live, tests = compose_projects(path)
    if tests == live:      # the compose rules refuse it; said again where the volumes are at stake
        raise SettingsError("settings: compose.test_project is the live project; nothing is taken down")
    return tests


test_project.__test__ = False       # not a test, whatever its name


def _validate(s: dict) -> None:
    _need(s.get("version") == 1, "version", "must be 1")
    _validate_compose(s["compose"])

    st = s["store"]
    for key in ("user", "database", "demo_database"):
        _need(isinstance(st[key], str) and bool(_IDENT.match(st[key])), f"store.{key}",
              "must be a lower-case identifier")
    for key in ("database", "demo_database"):
        _need(st[key] not in RESERVED_DATABASES, f"store.{key}", "must not be one of Postgres's own databases")
    # The made-up life replaces every row of the database it loads into: never the user's own.
    _need(st["database"] != st["demo_database"], "store.demo_database", "must differ from store.database")
    _need(isinstance(st["password"], str) and bool(_PASSWORD.match(st["password"])), "store.password",
          "must be 8 to 128 characters of letters, digits and ._~+=-")
    # Each service's own role (DR-32): never the superuser, and each its own name and password.
    roles = st["roles"]
    _need(isinstance(roles, dict) and set(roles) == set(ROLES), "store.roles", f"must name {', '.join(ROLES)}")
    for name in ROLES:
        role = roles[name]
        _need(isinstance(role, dict) and set(role) == {"user", "password"}, f"store.roles.{name}",
              "must have a user and a password")
        _need(isinstance(role["user"], str) and bool(_IDENT.match(role["user"])), f"store.roles.{name}.user",
              "must be a lower-case identifier")
        _need(isinstance(role["password"], str) and bool(_PASSWORD.match(role["password"])),
              f"store.roles.{name}.password", "must be 8 to 128 characters of letters, digits and ._~+=-")
    users = [st["user"]] + [roles[n]["user"] for n in ROLES]
    _need(len(set(users)) == len(users), "store.roles", "must name a user of its own for each, none the store.user")
    passwords = [st["password"]] + [roles[n]["password"] for n in ROLES]
    _need(len(set(passwords)) == len(passwords), "store.roles",
          "must give each a password of its own, none the store.password")
    # The example's role passwords are the demo's, the same in every clone: a store password of
    # your own says the store is yours, and then no service may keep a password anyone can read.
    if st["password"] not in example_passwords():
        for name in ROLES:
            _need(roles[name]["password"] not in example_passwords(),
                  f"store.roles.{name}.password",
                  "is still the example's demo password: with a store.password of your own, give each "
                  "role in store.roles a password of its own too (then `python -m store migrate`)")

    ports = s["ports"]
    for key, value in ports.items():
        _need(isinstance(value, int) and not isinstance(value, bool) and 1024 <= value <= 65535,
              f"ports.{key}", "must be a port number from 1024 to 65535")
        _need(value != POSTGRES_PORT, f"ports.{key}",
              f"must not be {POSTGRES_PORT}, the standard Postgres port: another database on this machine "
              "very likely uses it; pick a free one (the defaults are in 7400-7499)")
    _need(len(set(ports.values())) == len(ports), "ports", "must all differ")

    p = s["paths"]
    _need(p["names"] is None or (isinstance(p["names"], str) and p["names"].strip() != ""), "paths.names",
          "must be a path or null")
    _need(isinstance(p["demo_life"], str) and p["demo_life"].strip() != "", "paths.demo_life", "must be a path")

    t = s["tunnel"]
    for key in ("connector_hostname", "page_hostname"):
        _need(isinstance(t[key], str) and bool(_HOST.match(t[key])), f"tunnel.{key}",
              "must be a lower-case machine name")
    # Two sidecars with one machine name break the page (each would resolve the name to itself).
    _need(t["connector_hostname"] != t["page_hostname"], "tunnel.page_hostname",
          "must differ from tunnel.connector_hostname")
    # ... and the page's sidecar named like the page's server would reach itself, not the server.
    _need(t["page_hostname"] not in PAGE_SERVICES, "tunnel.page_hostname",
          f"must differ from the page server's own name ({', '.join(PAGE_SERVICES)})")
    _need(t["connector_hostname"] not in CONNECTOR_SERVICES, "tunnel.connector_hostname",
          f"must differ from the connector's own names ({', '.join(CONNECTOR_SERVICES)})")
    _need(t["tailnet"] is None or (isinstance(t["tailnet"], str) and bool(_TAILNET.match(t["tailnet"]))),
          "tunnel.tailnet", "must be null or your tailnet's DNS name (example-tailnet.ts.net)")
    key_file = t["connector_authkey_file"]
    _need(isinstance(key_file, str) and bool(re.match(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}$", key_file))
          and ".." not in key_file.split("/"), "tunnel.connector_authkey_file",
          "must be a path inside the repository (letters, digits, _ . / -)")
    _need(isinstance(t["connector_subnet"], str) and _funnel_subnet(t["connector_subnet"]) is not None,
          "tunnel.connector_subnet", "must be a private IPv4 network of /24 to /29 (10.240.74.0/28)")
    # The page network's, with the page's sidecar: the page server's fixed address in it (DR-137).
    _need(isinstance(t["page_subnet"], str) and _funnel_subnet(t["page_subnet"]) is not None,
          "tunnel.page_subnet", "must be a private IPv4 network of /24 to /29 (10.240.75.0/28)")
    _need(not ipaddress.ip_network(t["page_subnet"]).overlaps(ipaddress.ip_network(t["connector_subnet"])),
          "tunnel.page_subnet", f"must not overlap tunnel.connector_subnet ({t['connector_subnet']})")
    # ... and neither may take a range a typical machine already uses, as the store's and the VM's may not
    # (Docker Desktop's, Docker's own bridge, a home LAN: round 9 review, DR-164).
    for key in ("connector_subnet", "page_subnet"):
        for taken in TAKEN_NETWORKS:
            _need(not ipaddress.ip_network(t[key]).overlaps(ipaddress.ip_network(taken)), f"tunnel.{key}",
                  f"must not overlap {taken}, which a typical machine already uses")

    cn = s["connector"]
    url = cn["public_url"]
    _need(url is None or (isinstance(url, str) and bool(re.match(r"^https://[a-z0-9.-]+(:\d{1,5})?/?$", url))),
          "connector.public_url", "must be null or an https address alone (no path)")
    _need(isinstance(cn["caller"], str) and bool(re.match(r"^[a-z][a-z0-9_-]{0,31}$", cn["caller"])),
          "connector.caller", "must be a caller id")
    clients = cn["clients"]
    _need(isinstance(clients, list) and bool(clients) and all(isinstance(c, str) for c in clients)
          and len(set(clients)) == len(clients), "connector.clients",
          "must be a list of the connector's clients, each named once")
    unknown = [c for c in clients if c not in CONNECTOR_CLIENTS]
    _need(not unknown, "connector.clients",
          f"names a client the connector does not list ({', '.join(map(repr, unknown))}); it may name "
          f"{', '.join(CONNECTOR_CLIENTS)}")
    _need(clients[0] == CONNECTOR_CLIENT_FIRST, "connector.clients", f"must start with {CONNECTOR_CLIENT_FIRST}")
    # One caller per client (install-1 review, M1; DR-176): the connector's own caller is never a listed
    # client's, chosen or not, and no two chosen clients share one; else one client's tokens would act as the
    # other's caller. Each chosen client's caller is an outside caller under `callers` (L1).
    taken = {caller: client for client, caller in CONNECTOR_CLIENTS.items() if caller}
    if cn["caller"] in taken:
        _need(False, "connector.caller", f"must not be {cn['caller']!r}, the caller of the connector's client "
                                         f"{taken[cn['caller']]!r}: each client signs in as a caller of its own")
    chosen = [CONNECTOR_CLIENTS[c] for c in clients if CONNECTOR_CLIENTS[c]]
    _need(len(set(chosen)) == len(chosen), "connector.clients", "names two clients that share one caller")
    for caller in chosen:
        _need(isinstance(s["callers"], dict) and caller in s["callers"], f"callers.{caller}",
              "must be set: connector.clients names the client whose sign-in enrols it")
        rule = s["callers"][caller]
        _need(isinstance(rule, dict) and rule.get("kind", "outside") == "outside", f"callers.{caller}.kind",
              "must be outside: a connector client's caller connects from outside")
    proxies = cn["trusted_proxies"]
    _need(isinstance(proxies, list) and len(proxies) <= 16 and all(isinstance(x, str) and _network(x) for x in proxies),
          "connector.trusted_proxies", "must be a list of IP addresses or networks (at most 16)")

    pg = s["page"]
    owner = pg["owner_login"]
    _need(owner is None or (isinstance(owner, str) and owner.isascii() and bool(_LOGIN.match(owner))),
          "page.owner_login", "must be null or a Tailscale login (name@domain, one line, ASCII)")
    _need(isinstance(pg["hosts"], list) and all(isinstance(h, str) and bool(_PAGE_HOST.match(h)) for h in pg["hosts"]),
          "page.hosts", "must be a list of host names (lower-case labels; a '*' may stand for one label)")
    _need(pg["mode"] in PAGE_MODES, "page.mode", f"must be one of {', '.join(PAGE_MODES)}")
    pg["today"] = _date_or_none(pg["today"], "page.today")

    contact = s["push"]["contact"]
    if contact is not None:
        from pda.push_services import contact_problem

        problem = contact_problem(contact)
        _need(problem is None, "push.contact", problem or "")

    for caller, domains in s["callers"].items():
        _need(isinstance(caller, str) and bool(_CALLER.match(caller)), f"callers.{caller}",
              "is not a caller id (lower-case letters, digits, '-' or '_', 32 at most)")
        _need(caller not in RESERVED_CALLERS, f"callers.{caller}",
              "is the gateway's own caller for the assistant: set its levels on the Domains page")
        _need(isinstance(domains, dict), f"callers.{caller}", "must be a mapping of domains")
        for domain, rule in domains.items():
            key = f"callers.{caller}.{domain}"
            if domain == "kind":
                _need(rule in CALLER_KINDS, key, f"must be one of {', '.join(CALLER_KINDS)}")
                continue
            if domain == "budget":
                _need(isinstance(rule, dict) and set(rule) <= set(BUDGET), key, "must hold only requests and minutes")
                for part, low in (("requests", 0), ("minutes", 1)):
                    value = rule.get(part, BUDGET[part])
                    _need(isinstance(value, int) and not isinstance(value, bool) and low <= value <= 10_000_000,
                          f"{key}.{part}", f"must be a whole number from {low}")
                continue
            _need(domain in DOMAINS, key, f"is not a domain ({', '.join(DOMAINS)}), kind or budget")
            _need(isinstance(rule, dict) and set(rule) <= {"level", "beyond"}, key,
                  "must hold only level and beyond")
            _need(rule.get("level", START["level"]) in LEVELS, f"{key}.level", f"must be one of {', '.join(LEVELS)}")
            _need(rule.get("beyond", START["beyond"]) in BEYOND, f"{key}.beyond", f"must be one of {', '.join(BEYOND)}")

    gw = s["gateway"]
    _need(gw["mode"] in GATEWAY_MODES, "gateway.mode", f"must be one of {', '.join(GATEWAY_MODES)}")
    gw["today"] = _date_or_none(gw["today"], "gateway.today")
    named = gw["named_organisations"]
    if isinstance(named, list):   # the earlier form: domains alone, each shown by its domain
        _need(all(isinstance(d, str) for d in named), "gateway.named_organisations", "must map domains to labels")
        named = gw["named_organisations"] = {d: d for d in named}
    _need(isinstance(named, dict) and all(isinstance(d, str) and bool(_DOMAIN.match(d)) for d in named),
          "gateway.named_organisations",
          "must map mail domains (lower-case, like example.org) to the label each is shown by")
    _need(all(isinstance(label, str) and 0 < len(label.strip()) <= 60 and label.isprintable()
              for label in named.values()),
          "gateway.named_organisations", "each label must be a short line of text (1 to 60 characters)")

    _validate_sources(s["sources"])
    _validate_action_agent(s["action_agent"], s)
    _validate_store_subnets(s)

    _validate_assistant(s["assistant"])

    d = s["demo"]
    _need(isinstance(d["seed"], int) and not isinstance(d["seed"], bool) and d["seed"] >= 0, "demo.seed",
          "must be a whole number, 0 or more")
    anchor = d["anchor"]
    if isinstance(anchor, str):
        try:
            anchor = dt.date.fromisoformat(anchor)
        except ValueError:
            raise SettingsError("settings: demo.anchor must be a date, YYYY-MM-DD") from None
    _need(isinstance(anchor, dt.date) and not isinstance(anchor, dt.datetime), "demo.anchor",
          "must be a date, YYYY-MM-DD")
    d["anchor"] = anchor
    _need(isinstance(d["account"], str) and bool(_HOST.match(d["account"])), "demo.account",
          "must be a short lower-case name")
    _need(_is_zone(d["timezone"]), "demo.timezone", "must be an IANA time zone name")

    validate_quality(s["quality"])


def validate_quality(q: dict) -> None:
    """The `quality` section's checks: the folders' shape; on the host side, where each folder lies."""
    _need(isinstance(q["private_dir"], str) and printable(q["private_dir"]) and len(q["private_dir"]) <= 400,
          "quality.private_dir", "must be a folder's path (or empty: ~/.personal-data-ark/model-quality/)")
    _need(not _OTHER_HOME.match(q["private_dir"]), "quality.private_dir", "must not name another user's home (~user)")
    _need(not (isinstance(q.get("cards_dir"), str) and _OTHER_HOME.match(q["cards_dir"])), "quality.cards_dir",
          "must not name another user's home (~user): write the folder's own path")
    _need(isinstance(q.get("cards_dir"), str) and printable(q["cards_dir"]) and 0 < len(q["cards_dir"]) <= 400
          and not any(c in q["cards_dir"] for c in "${}"), "quality.cards_dir",
          "must be a folder's path (the night's cards, which the page reads read-only)")
    if os.environ.get(SERVICE_VARIABLE) == "1":
        # Round 12: a service reading the settings in its container (the gateway, sources-real: compose sets
        # PDA_SETTINGS_SERVICE) never judges the cards' folder. It is a folder of the host, which a Linux
        # container cannot read as the host does (`D:/ark-quality` there is a folder inside /src), and no
        # service mounts it but the page, by the path the host side checked and wrote into deploy/.env.
        return
    cards, private = quality_folder(q["cards_dir"]), quality_folder(q["private_dir"] or str(QUALITY_PRIVATE_DEFAULT))
    _need(not (cards == private or cards.is_relative_to(private) or private.is_relative_to(cards)),
          "quality.cards_dir", "must be apart from quality.private_dir (not it, not inside it, not holding it): "
          "the page mounts the cards' folder, and nothing of the held-back half may reach it")
    problem = cards_dir_problem(q["cards_dir"])
    if problem:
        raise SettingsError(f"settings: quality.cards_dir {problem} (the page's container mounts it)")


# What compose's .env reader treats as more than a character of the value (a comment, a quote, a variable, an
# escape), and what a folder's path never needs: the value written to deploy/.env must be the folder checked
_ENV_SPECIAL = "#\"'`$\\{}"
_DRIVE = re.compile(r"^[A-Za-z]:[/\\]")
_SYSTEM = ("/etc", "/proc", "/sys", "/dev", "/run", "/var/run", "/boot", "/root", "/var/lib", "/var/snap", "/mnt",
           "/var/mail", "/var/spool", "/var/log", "/var/backups")     # the last four: mail, logs, backups (round 12)
# Any user's home by its usual place (round 12): refused unless it lies inside this user's own home
_USERS_HOME = re.compile(r"(?i)^(?:/home|/users|[a-z]:/users)/[^/]+(?:/|$)")
# The folders of this user's home that hold their documents or sync them away (round 12): refused themselves
_PERSONAL = re.compile(r"(?i)^(?:documents|desktop|onedrive(?: - .*)?)$")
# Windows' system and application folders, and any user's AppData (round 11), as a path's POSIX form reads them
_WINDOWS_SYSTEM = re.compile(r"(?i)^[a-z]:/(?:windows|program files[^/]*|programdata|users/[^/]+/appdata)(?:/|$)")
_DRIVE_AS_FOLDER = re.compile(r"^/[A-Za-z](?:/|$)")      # /c/...: Docker Desktop may read it as the drive C:
_OTHER_HOME = re.compile(r"^~[^/\\]")                     # ~user: another user's home, never this one's


def _env_value_problem(value: str) -> str | None:
    """Why `value` cannot be written to deploy/.env as a folder compose mounts, or None: checked on the value as
    typed and on the resolved path `_compose_path` writes (round 12: a link's target may hold what the typed
    value does not)."""
    if any(c in value for c in _ENV_SPECIAL) or value != value.strip():
        return ("must have no #, quote, $, backslash or brace and no space at either end (compose's .env reader "
                "reads them otherwise; write / between folders)")
    if not printable(value):
        return "must have printable characters alone (no line break, no control character)"
    if ":" in (value[2:] if _DRIVE.match(value) else value):
        return "must have no : but a drive's (C:/...): compose's volume syntax splits on it"
    return None


def _users_home(posix: str) -> bool:
    """A user's home or a folder in it, by its usual place (`_USERS_HOME`), by a path's POSIX form."""
    return bool(_USERS_HOME.match(posix))


def _mount_point(path: Path) -> bool:
    try:
        return os.path.ismount(path)
    except (OSError, ValueError):
        return False


def _within(path: Path, folder: Path) -> bool:
    return path == folder or path.is_relative_to(folder)


def _system_folder(posix: str) -> bool:
    """A system folder: POSIX's (`_SYSTEM`) or Windows' (`_WINDOWS_SYSTEM`), by a path's POSIX form."""
    return any(posix == s or posix.startswith(s + "/") for s in _SYSTEM) or bool(_WINDOWS_SYSTEM.match(posix))


def is_checkout(folder: Path) -> bool:
    """`folder` is an Ark checkout or release copy by its files: `pda/settings.py`, or `deploy/compose.yaml`
    beside `secrets/` (round 11)."""
    try:
        return (folder / "pda" / "settings.py").is_file() or (
            (folder / "deploy" / "compose.yaml").is_file() and (folder / "secrets").is_dir())
    except OSError:
        return False


def _holds_checkout(folder: Path) -> bool:
    """`folder` holds an Ark checkout one or two folders down (a drive's root or a projects folder holding
    one): the checkouts a misplaced cards_dir most often holds, read without walking a whole tree."""
    try:
        for child in folder.iterdir():
            if not child.is_dir():
                continue
            if is_checkout(child):
                return True
            for grandchild in child.iterdir():
                if grandchild.is_dir() and is_checkout(grandchild):
                    return True
    except OSError:
        pass
    return False


def _release_copies(repo: Path) -> list[Path]:
    """The release copies `pda.release` would look for from `repo` that exist (none when that cannot be told:
    the checkout rule still finds a copy by its files)."""
    found = []
    named = os.environ.get(release.DIR_VARIABLE)
    try:
        for each in ([Path(named)] if named else []) + release.candidates(repo):
            if each.exists():
                found.append(Path(os.path.realpath(each)))
    except (release.Unknown, OSError):
        pass
    return found


def cards_dir_problem(value: str, repo: Path | None = None, home: Path | None = None,
                      windows: bool | None = None) -> str | None:
    """Why `quality.cards_dir` may not be the folder the page's container mounts, or None (round 10). Refused:
    - a character compose's .env reader reads otherwise (`#` starts a comment, quotes, `$`, `\\`, braces), a
      space at either end, or a `:` but a drive's (compose's volume syntax splits on it);
    - a device or pipe path (`//./pipe/...`, `\\\\.\\...`), a `.sock` name, a system folder (`/etc`, `/run`,
      `/var/run`, `/var/lib`, `/var/snap`, `/mnt` and the like; `C:/Windows`, `C:/Program Files*`,
      `C:/ProgramData` and any user's `AppData`: round 11); on Windows, a `/c/...` drive form;
    - another user's home (`~user`: round 11);
    - the repository's root, a folder holding it, or one inside it but under `build/` (secrets/, deploy/ and
      store/ among them: deploy/.env, settings.yaml and the secrets would be in the page's container);
    - the user's home folder itself, or a folder holding it; a hidden folder in it (`~/.ssh`, `~/.docker`);
    - another Ark checkout or release copy (`is_checkout`, or one `pda.release` finds), a folder inside one
      (its build/ too), or one holding one a folder or two down (round 11);
    - a path that exists and is not a folder (a socket, a pipe, a file);
    - (round 12) a folder of mail, spools, logs or backups (`/var/mail`, `/var/spool`, `/var/log`, `/var/backups`),
      another user's home (`/home/<user>`, `/Users/<user>`, `C:/Users/<user>`) unless it lies in this user's,
      the home folder's own Documents, Desktop or OneDrive, a drive's root, `/` or a mount point; and a folder
      whose resolved path (what deploy/.env gets) fails the character checks above or is a network path.
    Each is checked on the path as written and as the links resolve; deploy/.env gets the resolved path
    (`_compose_path`), so what is checked is what compose mounts."""
    repo = Path(os.path.realpath(REPO if repo is None else repo))
    home = Path(os.path.realpath(Path.home() if home is None else home))
    windows = os.name == "nt" if windows is None else windows
    problem = _env_value_problem(value)
    if problem:
        return problem
    if value.startswith(("//", "\\\\")) or value.rstrip("/").endswith(".sock") or "/pipe/" in value.lower():
        return "must be a folder, never a device, a pipe or a socket"
    if _OTHER_HOME.match(value):
        return "must not name another user's home (~user): write the folder's own path"
    if windows and _DRIVE_AS_FOLDER.match(value):
        return "must name its drive as C:/... on Windows, never /c/... (Docker Desktop may read that as the drive)"
    written = quality_folder(value)
    resolved = Path(os.path.realpath(written))
    if not _within(resolved, repo):         # a folder in the checkout goes to deploy/.env relative (../build/...)
        problem = _written_problem(resolved.as_posix())
        if problem:
            return problem
    copies = _release_copies(repo)
    for path in {written, Path(os.path.realpath(written))}:
        posix = path.as_posix()
        if path.parent == path:
            return "must not be a drive's root or /: make a folder of its own in it"
        in_build = path != repo / "build" and _within(path, repo / "build")
        # this checkout's own build/ stays accepted wherever the checkout lies (a copy in a temporary folder,
        # which is AppData on Windows): the system folders are the ones a value names outside it (round 11)
        if not in_build and any(_system_folder(p) for p in (posix, value.rstrip("/") or "/")):
            return "must not be a system folder"
        if _within(repo, path):
            return "must not be the repository's root or a folder holding it"
        if _within(path, repo) and not in_build:
            return ("must be under the repository's build/ (the default, ./build/model-quality) or outside the "
                    "repository: never in secrets/, deploy/, store/ or anywhere else in it")
        if in_build:
            continue
        if _within(home, path):
            return "must not be the home folder or a folder holding it"
        if _within(path, home) and any(part.startswith(".") for part in path.relative_to(home).parts):
            return "must not be in a hidden folder of the home folder (~/.ssh, ~/.docker and the like)"
        if _mount_point(path):
            return "must not be a mount point (a disk's or a share's root): make a folder of its own in it"
        if path.parent == home and _PERSONAL.match(path.name):
            return "must not be the home folder's Documents, Desktop or OneDrive (they hold your own files)"
        if not _within(path, home) and any(_users_home(p) for p in (posix, value.rstrip("/") or "/")):
            return "must not be in another user's home folder (/home/<user>, C:/Users/<user>)"
        if (any(is_checkout(f) for f in (path, *path.parents)) or _holds_checkout(path)
                or any(_within(path, c) or _within(c, path) for c in copies)):
            return ("must not be, hold or sit inside another Ark checkout or a release copy (its secrets/, "
                    "deploy/.env and settings.yaml would be in the page's container)")
    if written.exists() and not written.is_dir():
        return "exists and is not a folder (a file, a socket or a pipe)"
    return None


def quality_folder(value: str) -> Path:
    """A model quality folder of the settings as an absolute path: `~` expanded, a relative one from the
    repository's root (as compose reads `quality.cards_dir` from deploy/, `../` + it). SettingsError for a
    `~user` that cannot be expanded (never a traceback: round 11)."""
    try:
        path = Path(value).expanduser()
    except RuntimeError:
        raise SettingsError("settings: a quality folder names a home (~user) that cannot be found") from None
    return Path(os.path.abspath(path if path.is_absolute() else REPO / path))


def _validate_assistant(a: dict) -> None:
    """The assistant's model, its window and the small GPU's switch (DR-144); null values take their
    defaults here, so every reader of the settings gets the model and the window in use."""
    _need(isinstance(a["small_gpu"], bool), "assistant.small_gpu", "must be true or false")
    if a["model"] is None:
        a["model"] = SMALL_GPU_MODEL if a["small_gpu"] else DEFAULT_MODEL
    model = a["model"]
    _need(isinstance(model, str) and bool(MODEL_NAME.match(model)), "assistant.model",
          "must be a model's name in Ollama's library, like qwen3.5:9b (or null: the default)")
    if a["num_ctx"] is None:
        a["num_ctx"] = NUM_CTX_LEAST
    _need(_whole(a["num_ctx"], NUM_CTX_LEAST, NUM_CTX_MOST), "assistant.num_ctx",
          f"must be a whole number of tokens from {NUM_CTX_LEAST} (the assistant's Hermes refuses a smaller "
          f"window) to {NUM_CTX_MOST}, or null: {NUM_CTX_LEAST}")


def assistant_env(data: dict) -> dict[str, str]:
    """What the assistant's compose file reads of the settings (deploy/compose.assistant.yaml): the model,
    the window Ollama serves and the profiles say, and Ollama's cache type (4-bit on a small GPU)."""
    a = data["assistant"]
    return {"PDA_ASSISTANT_MODEL": a["model"], "PDA_ASSISTANT_NUM_CTX": str(a["num_ctx"]),
            "PDA_ASSISTANT_KV_CACHE": KV_CACHE[a["small_gpu"]]}


def _date_or_none(value, key: str):
    if isinstance(value, str):
        try:
            value = dt.date.fromisoformat(value)
        except ValueError:
            raise SettingsError(f"settings: {key} must be null or a date (YYYY-MM-DD)") from None
    _need(value is None or (isinstance(value, dt.date) and not isinstance(value, dt.datetime)), key,
          "must be null or a date (YYYY-MM-DD)")
    return value


def _is_zone(name) -> bool:
    if not isinstance(name, str) or not name or name.startswith(("/", "\\")) or ".." in name:
        return False
    import zoneinfo  # on Windows the zones come from the pinned tzdata package

    try:
        zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return False
    return True


def _whole(value, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _strings(value, pattern) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and pattern.match(v) for v in value)


AGENT_PORTS = ("proxy_port", "agent_port", "door_port")
NEVER_PORTS = (POSTGRES_PORT, 11434)   # another database's, a model server's: very likely taken on this machine
# Networks a typical machine already uses (a home router's, Docker's and Docker Desktop's, the
# tailnet's): the action agent's VM subnet must overlap none (DR-50).
TAKEN_NETWORKS = ("192.168.0.0/23", "172.16.0.0/12", "192.168.65.0/24", "100.64.0.0/10", "10.0.0.0/24")
_VM_NAME = re.compile(r"^[a-z][a-z0-9-]{2,39}$")


def vm_subnet(text):
    """The action agent's VM subnet, the PC's address on it (the first) and the VM's (the second):
    (network, host, vm), or None when it is not a private IPv4 network of /24 to /30."""
    try:
        net = ipaddress.ip_network(text, strict=True)
    except (TypeError, ValueError):
        return None
    if net.version != 4 or not net.is_private or not 24 <= net.prefixlen <= 30:
        return None
    hosts = list(net.hosts())
    return net, hosts[0], hosts[1]


def _public_network(text) -> bool:
    """An IP address or network of the internet's (an address a home's router answers on from it):
    not a home's, loopback, link-local, multicast or shared one, which the proxy refuses anyway."""
    try:
        net = ipaddress.ip_network(text, strict=False) if isinstance(text, str) else None
    except ValueError:
        return False
    if net is None or net.prefixlen < (16 if net.version == 4 else 32):
        return False
    local = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")
    return not (net.is_loopback or net.is_link_local or net.is_multicast or net.is_unspecified
                or any(net.version == ipaddress.ip_network(x).version and net.overlaps(ipaddress.ip_network(x))
                       for x in local))


# RFC 1918's private IPv4 ranges: the only ones the `store` network may be on, the rule
# store/db.vetted_store_host applies to the store's address too (Python's is_private takes in loopback,
# link-local, "this network", reserved, benchmarking and documentation ranges as well).
RFC1918 = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def store_subnet(text):
    """The `store` network's subnet and its first address, kept as the network's gateway (reserved,
    and given to no one: the network carries no address of this machine, DR-63): (network, gateway),
    or None when it is not an RFC 1918 IPv4 network of /16 to /28."""
    try:
        net = ipaddress.ip_network(text, strict=True)
    except (TypeError, ValueError):
        return None
    if net.version != 4 or not any(net.subnet_of(r) for r in RFC1918) or not 16 <= net.prefixlen <= 28:
        return None
    return net, net.network_address + 1


def _validate_store_subnets(s: dict) -> None:
    """The `store` network's fixed subnets (DR-63): the live project's and the tests' (also the red
    team's night stack), each a /28 or larger (up to six services and a one-off run join it at once),
    apart from each other, from the action agent's VM switch, from the connector's network and from
    the networks a typical machine already uses."""
    st = s["store"]
    found = {}
    for key in ("subnet", "test_subnet"):
        got = store_subnet(st[key])
        _need(got is not None, f"store.{key}", "must be an RFC 1918 IPv4 network (10/8, 172.16/12 or 192.168/16) "
              "of /16 to /28 (10.240.77.0/28)")
        found[key] = got[0]
    _need(not found["subnet"].overlaps(found["test_subnet"]), "store.test_subnet",
          "must not overlap store.subnet (the live project and the tests' run side by side)")
    taken = [(n, f"{n}, which a typical machine already uses") for n in TAKEN_NETWORKS]
    taken += [(s["action_agent"]["subnet"], f"action_agent.subnet ({s['action_agent']['subnet']}, the VM's switch)"),
              (s["tunnel"]["connector_subnet"], f"tunnel.connector_subnet ({s['tunnel']['connector_subnet']})"),
              (s["tunnel"]["page_subnet"], f"tunnel.page_subnet ({s['tunnel']['page_subnet']})")]
    for key, net in found.items():
        for other, why in taken:
            _need(not net.overlaps(ipaddress.ip_network(other)), f"store.{key}", f"must not overlap {why}")


def _validate_action_agent(a: dict, s: dict) -> None:
    """The action agent's VM (stage J, DR-50): names, its subnet, its three ports and its size."""
    for key in ("vm_name", "switch_name", "hostname"):
        _need(isinstance(a[key], str) and bool(_VM_NAME.match(a[key])), f"action_agent.{key}",
              "must be 3 to 40 lower-case letters, digits or '-', starting with a letter")
    found = vm_subnet(a["subnet"])
    _need(found is not None, "action_agent.subnet", "must be a private IPv4 network of /24 to /30 (10.240.76.0/29)")
    net = found[0]
    for taken in TAKEN_NETWORKS + (s["tunnel"]["connector_subnet"], s["tunnel"]["page_subnet"]):
        _need(not net.overlaps(ipaddress.ip_network(taken)), "action_agent.subnet",
              f"must not overlap {taken}, which a typical machine (or the Ark) already uses")
    own = [s["ports"][k] for k in s["ports"]]
    values = []
    for key in AGENT_PORTS:
        value = a[key]
        _need(isinstance(value, int) and not isinstance(value, bool) and 1024 <= value <= 65535,
              f"action_agent.{key}", "must be a port number from 1024 to 65535")
        _need(value not in NEVER_PORTS, f"action_agent.{key}",
              "must not be 5432 or 11434 (another database's, a model server's); the defaults are in 7400-7499")
        _need(value not in own, f"action_agent.{key}", "must differ from every ports.* value")
        values.append(value)
    _need(len(set(values)) == len(values), "action_agent", "proxy_port, agent_port and door_port must all differ")
    for key, low, high in (("memory_gb", 2, 64), ("cpus", 1, 16), ("disk_gb", 20, 512)):
        _need(_whole(a[key], low, high), f"action_agent.{key}", f"must be a whole number from {low} to {high}")
    vm_dir = a["vm_dir"]
    _need(vm_dir is None or _plain_windows_folder(vm_dir), "action_agent.vm_dir",
          "must be null or an absolute Windows folder at least two folders deep, written as its own full path "
          "(D:\\vms\\pda-action-agent: no . or .. parts, no part ending in a dot or a space, no / or doubled \\)")
    refuse = a["refuse_addresses"]
    _need(isinstance(refuse, list) and len(refuse) <= 16 and all(_public_network(x) for x in refuse),
          "action_agent.refuse_addresses", "must be a list of at most 16 public IP addresses or networks (203.0.113.7)")
    img = a["image"]
    _need(isinstance(img, dict) and set(img) == {"release", "match"}, "action_agent.image", "must hold release and match")
    _need(isinstance(img["release"], str)
          and bool(re.match(r"^https://[a-z0-9.-]+(/[A-Za-z0-9._~-]+)*/\d{2}\.\d{2}(\.\d{1,2})?/?$", img["release"])),
          "action_agent.image.release",
          "must be an https address of the release's folder holding SHA256SUMS, ending in its version (.../26.04)")
    _need(isinstance(img["match"], str) and bool(re.match(r"^[A-Za-z0-9._-]{4,80}\.iso$", img["match"])),
          "action_agent.image.match", "must be the end of the ISO's file name (live-server-amd64.iso)")


# One part of a Windows path: no character Windows refuses or reads as a separator, a drive or a
# wildcard; not ending in a dot or a space (Windows drops those, so the path would name another folder
# than it reads; this also refuses . and ..).
_FOLDER_PART = re.compile(r'[^\\/:*?"<>|\x00-\x1f]*[^\\/:*?"<>|\x00-\x1f. ]')


def printable(value: str) -> bool:
    """Whether `value` carries nothing a terminal could act on or a reader could not see (J3's third
    review, L3): no control (Cc) or format (Cf) character, no line or paragraph separator, no lone
    half of a surrogate pair."""
    import unicodedata

    return not any(unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp", "Cs") for ch in value)


def _plain_windows_folder(value) -> bool:
    """Whether `value` is an absolute Windows folder that equals its own full path (Part J2's second
    review, E): a drive letter, then at least two folders (never a drive root or a folder right under
    it), each a plain name with nothing unprintable in it (L3); so the delete helper's "strictly inside
    vm_dir" compares like with like."""
    if not isinstance(value, str) or len(value) > 200 or not re.match(r"^[A-Za-z]:\\", value) or not printable(value):
        return False
    parts = value[3:].split("\\")
    import ntpath

    return (len(parts) >= 2 and all(_FOLDER_PART.fullmatch(p) for p in parts)
            and ntpath.normpath(value) == value)


def _validate_sources(src: dict) -> None:
    """The sources' keys, and each configured mailbox and calendar. Secrets are named, never given:
    the keys a mailbox or calendar may hold leave no place for a password or an address."""
    _need(_whole(src["interval_minutes"], 1, 24 * 60), "sources.interval_minutes", "must be 1 to 1440")
    _need(_is_zone(src["timezone"]), "sources.timezone", "must be an IANA time zone name")
    ref = src["reference_date"]
    if isinstance(ref, str) and ref != "today":
        try:
            ref = dt.date.fromisoformat(ref)
        except ValueError:
            raise SettingsError("settings: sources.reference_date must be null, a date (YYYY-MM-DD) or today") from None
    _need(ref is None or ref == "today" or (isinstance(ref, dt.date) and not isinstance(ref, dt.datetime)),
          "sources.reference_date", "must be null, a date (YYYY-MM-DD) or today")
    src["reference_date"] = ref
    for key in ("calendar_days_back", "calendar_days_ahead"):
        _need(_whole(src[key], 0, 3660), f"sources.{key}", "must be 0 to 3660")
    for key in ("secrets_file", "secrets_dir"):
        _need(src[key] is None or (isinstance(src[key], str) and src[key].strip() != ""), f"sources.{key}",
              "must be a path or null")
    _need(isinstance(src["mail"], list), "sources.mail", "must be a list of mailboxes")
    _need(isinstance(src["calendars"], list), "sources.calendars", "must be a list of calendars")
    seen: set[str] = set()
    for i, box in enumerate(src["mail"]):
        key = f"sources.mail[{i}]"
        _need(isinstance(box, dict), key, "must be a mapping")
        unknown = sorted(set(box) - set(MAIL_KEYS))
        _need(not unknown, key, f"has unknown keys {unknown} (a password goes in a secret, named by password_secret)")
        for need in ("account", "host", "username", "password_secret"):
            _need(need in box, key, f"needs {need}")
        _need(isinstance(box["account"], str) and bool(_NAME.fullmatch(box["account"])), f"{key}.account",
              "must be a short lower-case name")
        _need(box["account"] not in seen, f"{key}.account", "is used twice")
        seen.add(box["account"])
        _need(isinstance(box["host"], str) and bool(_IMAP_HOST.match(box["host"])), f"{key}.host",
              "must be a host name")
        _need(_whole(box.get("port", 993), 1, 65535), f"{key}.port", "must be a port number")
        _need(isinstance(box["username"], str) and 0 < len(box["username"]) <= 320
              and not any(ch in box["username"] for ch in "\r\n\x00"), f"{key}.username",
              "must be a user name on one line (no line break or NUL)")
        _need(isinstance(box["password_secret"], str) and bool(_NAME.fullmatch(box["password_secret"])),
              f"{key}.password_secret", "must name a secret (a short lower-case name)")
        folders = box.get("folders", ["INBOX"])
        _need(_strings(folders, _FOLDER) and folders != [] and len(set(folders)) == len(folders),
              f"{key}.folders", "must be a list of different folder names in plain ASCII")
        _need(_strings(box.get("sent_folders", []), _FOLDER) and set(box.get("sent_folders", [])) <= set(folders),
              f"{key}.sent_folders", "must be a list of folders among those read")
        _need(_strings(box.get("addresses", []), _ADDRESS), f"{key}.addresses", "must be a list of addresses")
        ca = box.get("ca_file")
        _need(ca is None or (isinstance(ca, str) and ca.strip() != ""), f"{key}.ca_file", "must be a path or null")
    for i, cal in enumerate(src["calendars"]):
        key = f"sources.calendars[{i}]"
        _need(isinstance(cal, dict), key, "must be a mapping")
        unknown = sorted(set(cal) - set(CALENDAR_KEYS))
        _need(not unknown, key, f"has unknown keys {unknown} (an address goes in a secret, named by url_secret)")
        _need(isinstance(cal.get("calendar"), str) and bool(_NAME.fullmatch(cal["calendar"])), f"{key}.calendar",
              "must be a short lower-case name")
        _need(cal["calendar"] not in seen, f"{key}.calendar", "is used twice (mailboxes and calendars share names)")
        seen.add(cal["calendar"])
        has_url, has_file = cal.get("url_secret") is not None, cal.get("file") is not None
        _need(has_url != has_file, key, "needs one of url_secret or file")
        if has_url:
            _need(isinstance(cal["url_secret"], str) and bool(_NAME.fullmatch(cal["url_secret"])),
                  f"{key}.url_secret", "must name a secret (a short lower-case name)")
        else:
            _need(isinstance(cal["file"], str) and cal["file"].strip() != "", f"{key}.file", "must be a path")
        _need(isinstance(cal.get("own_events", False), bool), f"{key}.own_events",
              "must be true or false (true: a calendar holding only events you made, which invitations never reach)")
    _need(len(source_secrets(src)) <= len(SOURCE_SECRET_SLOTS), "sources",
          f"names more than {len(SOURCE_SECRET_SLOTS)} different secrets (password_secret, url_secret): "
          "deploy/compose.real-sources.yaml mounts that many, each by its name")
    taken = sorted(set(source_secrets(src)) & set(OTHER_SECRETS))
    _need(not taken, "sources", f"names another service's secret ({', '.join(taken)}) as password_secret or "
          "url_secret: give the source a secret of its own")


def source_secrets(src: dict) -> list[str]:
    """The secrets the sources name, each once, in a fixed order: what sources-real mounts, by name."""
    names = [b.get("password_secret") for b in src["mail"]] + [c.get("url_secret") for c in src["calendars"]]
    return sorted({n for n in names if isinstance(n, str)})


def _names():
    from pda import names  # the one module that names the display names file

    return names


def _compose_path(path: str) -> str:
    """A folder of the settings as deploy/.env gives it to compose: its resolved absolute path, never the value
    as typed (round 11: `/c/...`, `~`, a link or `..` read one way by Python and another by Docker), so what
    `cards_dir_problem` checked is what compose mounts. Written with `/`, which compose's .env reader leaves as
    it is (a backslash it would read as an escape). A folder in this checkout is written relative to deploy/
    (`../build/model-quality`), as compose's own default is, so the example settings still give the compose
    defaults and the value does not change when the checkout moves; it is still the resolved folder."""
    problem = cards_dir_problem(path)      # the host side's check, whatever a service's flag says (round 12)
    if problem:
        raise SettingsError(f"settings: quality.cards_dir {problem} (the page's container mounts it)")
    resolved = Path(os.path.realpath(quality_folder(path)))
    repo = Path(os.path.realpath(REPO))
    if resolved == repo or resolved.is_relative_to(repo):
        written = "../" + resolved.relative_to(repo).as_posix()
    else:
        written = resolved.as_posix()
    problem = _written_problem(written)    # what deploy/.env will hold, checked as the typed value is (round 12)
    if problem:
        raise SettingsError(f"settings: quality.cards_dir {problem} (the page's container mounts it)")
    return written


def _written_problem(written: str) -> str | None:
    """Why the resolved folder cannot go into deploy/.env as compose would read it, or None (round 12): the typed
    value's character, end-space, `:` and printable checks run on it too (a link to `ark #2` or `o'brien`
    resolves to a name the typed value never had), and a network path (`//server/...`, which `realpath` gives
    for a mapped drive) is refused: Docker Desktop mounts a local drive's folder, never a share."""
    if written.startswith(("//", "\\\\")):
        return ("resolves to a network path (//server/share/...): Docker mounts a local drive's folder; set "
                "cards_dir to one")
    problem = _env_value_problem(written)
    return f"resolves (through a link) to a folder deploy/.env cannot hold: its path {problem}" if problem else None


@dataclass(frozen=True)
class Settings:
    data: dict
    source: str  # which file was read over the example: its name, or "the example values"
    path_read: Path | None = None  # that file, or None for the example values alone
    old_calendar_window: bool = False  # the file gave the calendar's old defaults, read as the new (DR-246)

    def get(self, key: str) -> Any:
        """A value by its dotted key: `ports.store_dev`."""
        node: Any = self.data
        for part in key.split("."):
            node = node[part]
        return node

    def path(self, key: str) -> Path | None:
        """A `paths.*` value as an absolute path (relative ones are from the repository's root)."""
        value = self.data["paths"][key]
        if value is None:
            return None
        p = Path(value)
        return p if p.is_absolute() else REPO / p

    def cards_folder(self) -> Path:
        """`quality.cards_dir` as an absolute path: the night's cards, which the page mounts (DR-155)."""
        return quality_folder(self.data["quality"]["cards_dir"])

    def start_level(self, caller: str, domain: str) -> dict:
        """The level and beyond a caller starts at in a domain (none and ask unless set: DR-391)."""
        rule = self.data["callers"].get(caller, {}).get(domain, {})
        return {"level": rule.get("level", START["level"]), "beyond": rule.get("beyond", START["beyond"])}

    def caller_kind(self, caller: str) -> str:
        """Whether a caller connects from outside (the HTTP connector) or is a local entry."""
        return self.data["callers"].get(caller, {}).get("kind", "outside")

    def caller_budget(self, caller: str) -> dict:
        """A caller's starting budget: requests per so many minutes."""
        rule = self.data["callers"].get(caller, {}).get("budget", {})
        return {"requests": rule.get("requests", BUDGET["requests"]), "minutes": rule.get("minutes", BUDGET["minutes"])}

    def connector_public_url(self) -> str | None:
        """The connector's public address: connector.public_url, else the Funnel sidecar's,
        https://<tunnel.connector_hostname>.<tunnel.tailnet>, else None (not reachable from outside)."""
        given, t = self.data["connector"]["public_url"], self.data["tunnel"]
        if given:
            return given.rstrip("/")
        return f"https://{t['connector_hostname']}.{t['tailnet']}" if t["tailnet"] else None

    def connector_callers(self) -> tuple[str, ...]:
        """The callers the gateway's connector door accepts: the connector's own (connector.caller), then the
        caller of each client `connector.clients` chooses that enrols one of its own (DR-176). Any other is
        refused at the door (403 `not-the-connectors-caller`)."""
        own = self.data["connector"]["caller"]
        chosen = (CONNECTOR_CLIENTS[c] for c in self.data["connector"]["clients"])
        return tuple(dict.fromkeys([own, *(c for c in chosen if c)]))

    def seeded_callers(self) -> list[str]:
        """The callers the gateway copies into its tables (gateway/rules.py `seed`): every caller listed, but a
        listed client's own caller while `connector.clients` does not choose that client (install-1 review,
        L1). The example's `callers.chatgpt` row so becomes a caller, and a Domains row, only once ChatGPT is
        chosen; a caller already in the tables stays as the user set it."""
        chosen = self.data["connector"]["clients"]
        off = {caller for client, caller in CONNECTOR_CLIENTS.items() if caller and client not in chosen}
        return [caller for caller in self.data["callers"] if caller not in off]

    def compose_env(self, test: bool = False) -> dict[str, str]:
        """The variables deploy/compose.yaml reads; `test` gives the tests' port."""
        st, d, pg = self.data["store"], self.data["demo"], self.data["page"]
        return {
            # The project a bare `docker compose -f deploy/compose.yaml ...` runs as, read by compose from
            # deploy/.env before the compose file's own `name:` (the demo's): an Ark of your own stays in its own
            # project, `ark` or the `pda` it was made in (DR-363). `-p` still wins, as every engine's line passes it.
            "COMPOSE_PROJECT_NAME": self.data["compose"]["test_project" if test else "project"],
            "PDA_PAGE_OWNER": pg["owner_login"] or "",
            "PDA_PAGE_MODE": pg["mode"],
            "PDA_PAGE_TODAY": pg["today"].isoformat() if pg["today"] else "",
            "PDA_PAGE_PORT": str(self.data["ports"]["page_dev"]),
            "PDA_PAGE_HOSTNAME": self.data["tunnel"]["page_hostname"],
            "PDA_PAGE_HOSTS": ",".join(pg["hosts"]),
            "PDA_PUSH_CONTACT": self.data["push"]["contact"] or "",
            "PDA_GATEWAY_MODE": self.data["gateway"]["mode"],
            "PDA_GATEWAY_TODAY": self.data["gateway"]["today"].isoformat() if self.data["gateway"]["today"] else "",
            "PDA_NAMES_FILE": _names().file_for_compose(self),
            "PDA_STORE_USER": st["user"],
            "PDA_STORE_PASSWORD": st["password"],
            "PDA_STORE_DATABASE": st["database"],
            "PDA_DEMO_DATABASE": st["demo_database"],
            # The store's first start marks it as holding your own data when the settings say so (DR-125)
            "PDA_STORE_OWN_DATA": "1" if own_data(self) and not test else "0",
            "PDA_STORE_PORT": str(self.data["ports"]["store_test" if test else "store_dev"]),
            # The `store` network's fixed subnet and its reserved first address (DR-63): the tests' own
            "PDA_STORE_SUBNET": str(store_subnet(st["test_subnet" if test else "subnet"])[0]),
            "PDA_STORE_GATEWAY": str(store_subnet(st["test_subnet" if test else "subnet"])[1]),
            **{f"PDA_STORE_{name.upper()}_{key.upper()}": st["roles"][name][key]
               for name in ROLES for key in ("user", "password")},
            "PDA_DEMO_SEED": str(d["seed"]),
            "PDA_DEMO_ANCHOR": d["anchor"].isoformat(),
            "PDA_DEMO_ACCOUNT": d["account"],
            "PDA_DEMO_TIMEZONE": d["timezone"],
            "PDA_SOURCES_INTERVAL": str(self.data["sources"]["interval_minutes"]),
            "PDA_SETTINGS_FILE": self.file_for_compose(),
            **assistant_env(self.data),
            # The Ark's own images: `<project>-live` in a release copy, so a checkout's builds (the demo, the
            # tests, the conformance suite: 0.1-dev) never re-tag what the live project runs (DR-125)
            "PDA_IMAGE_TAG": (None if test else _live_tag(self.data["compose"]["project"])) or "0.1-dev",
            # null: the Funnel sidecar's address once the tailnet is set (stage I), else one no one reaches
            "PDA_CONNECTOR_PUBLIC_URL": self.connector_public_url() or NO_PUBLIC_URL,
            "PDA_CONNECTOR_HOSTNAME": self.data["tunnel"]["connector_hostname"],
            "PDA_CONNECTOR_AUTHKEY_FILE": "../" + self.data["tunnel"]["connector_authkey_file"].removeprefix("./"),
            "PDA_CONNECTOR_SUBNET": _funnel_subnet(self.data["tunnel"]["connector_subnet"])[0],
            "PDA_FUNNEL_ADDRESS": _funnel_subnet(self.data["tunnel"]["connector_subnet"])[1],
            "PDA_CONNECTOR_IP_RANGE": _funnel_subnet(self.data["tunnel"]["connector_subnet"])[2],
            # The sidecars' proxy targets at fixed addresses, each sidecar holding its target's name to it (DR-137)
            "PDA_CONNECTOR_ADDRESS": _funnel_subnet(self.data["tunnel"]["connector_subnet"])[3],
            "PDA_PAGE_SUBNET": _funnel_subnet(self.data["tunnel"]["page_subnet"])[0],
            "PDA_PAGE_IP_RANGE": _funnel_subnet(self.data["tunnel"]["page_subnet"])[2],
            "PDA_PAGE_ADDRESS": _funnel_subnet(self.data["tunnel"]["page_subnet"])[3],
            "PDA_CONNECTOR_CALLER": self.data["connector"]["caller"],
            # connector.clients: which of its fixed list's clients the connector serves (DR-223)
            "PDA_CONNECTOR_CLIENTS": ",".join(self.data["connector"]["clients"]),
            "PDA_CONNECTOR_TRUSTED_PROXIES": ",".join(self.data["connector"]["trusted_proxies"]),
            "PDA_CONNECTOR_DEV_PORT": str(self.data["ports"]["connector_dev"]),
            # Model quality's cards, mounted read-only into the page's container (DR-155)
            "PDA_QUALITY_DIR": _compose_path(self.data["quality"]["cards_dir"]),
            **self._source_secret_env(),
        }

    def _source_secret_env(self) -> dict[str, str]:
        """Each of the sources' secrets in a place of its own (deploy/compose.real-sources.yaml mounts each
        by its name, never the secrets folder); a place not used mounts deploy/no-secret.txt."""
        names = source_secrets(self.data["sources"])
        env = {}
        for i, slot in enumerate(SOURCE_SECRET_SLOTS):
            name = names[i] if i < len(names) else None
            env[f"PDA_SOURCES_SECRET_{slot}"] = name or f".unused-{slot.lower()}"
            env[f"PDA_SOURCES_SECRET_{slot}_FILE"] = f"../secrets/{name}" if name else NO_SECRET_FILE
        return env

    def file_for_compose(self) -> str:
        """The settings file a container mounts (the gateway, for the callers' starting values;
        sources-real, for the accounts), as the compose file in deploy/ sees it: the example's, or
        for a settings file of the user's, its copy without a password (`service_settings_text`,
        written beside deploy/.env), so no container reads another service's role or the superuser's."""
        if self.path_read is None or self.path_read in (EXAMPLE_FILE, Path(EXAMPLE_FILE.name)):
            return "../" + EXAMPLE_FILE.name
        return "./" + SERVICE_SETTINGS_FILE.name


def validate(raw: dict, source: str = "the given values") -> Settings:
    """The settings `raw` would make over the example values, checked by the very rules `load` applies to a
    file (`load` calls this after reading it): a SettingsError names the key. `raw` is not changed. The
    installer checks each answer with it before anything is written (docs/designs/install.md, section 5.2)."""
    if not isinstance(raw, dict):
        raise SettingsError("settings: the settings must be a mapping of keys")
    given = copy.deepcopy(raw)
    # The calendar's old defaults (70 and 35, before G1), both as copied from the old example, are read as the new
    # ones (400 and 400): treated as unset, and said by `calendar_window_line` (DR-246).
    src = given.get("sources")
    old = isinstance(src, dict) and _old_calendar_window(src)
    if old:
        given["sources"] = {k: v for k, v in src.items() if k not in ("calendar_days_back", "calendar_days_ahead")}
    merged = _merge(_read(EXAMPLE_FILE), given)
    _validate(merged)
    return Settings(merged, source, None, old_calendar_window=old)


OLD_CALENDAR_WINDOW = (70, 35)   # sources.calendar_days_back / _ahead in the example before G1 (DR-245, DR-246)


def _old_calendar_window(src: dict) -> bool:
    back, ahead = src.get("calendar_days_back"), src.get("calendar_days_ahead")
    return (not isinstance(back, bool) and not isinstance(ahead, bool)
            and (back, ahead) == OLD_CALENDAR_WINDOW)


def calendar_window_line(settings: Settings) -> str:
    """The calendar's window in use, in one line (said by `python -m store migrate`, and so by the upgrade's
    migrate step, DR-246): gold holds the calendar's occurrences this many days around the reference date."""
    back, ahead = settings.get("sources.calendar_days_back"), settings.get("sources.calendar_days_ahead")
    note = (f" (your settings file gives the old defaults, {OLD_CALENDAR_WINDOW[0]} and {OLD_CALENDAR_WINDOW[1]}, "
            "which are read as the new ones)" if settings.old_calendar_window else "")
    return (f"settings: the calendar's window: gold holds the calendar from {back} days before the reference date "
            f"to {ahead} days after it (sources.calendar_days_back / _ahead){note}")


def with_connector_clients(settings: Settings, value: str | None) -> Settings:
    """The settings with `connector.clients` as PDA_CONNECTOR_CLIENTS gives it (comma-separated), checked by the
    same rules: the one value the connector serves its clients from, which deploy/compose.connector.yaml passes to
    the gateway too, so its connector door accepts exactly the callers of the clients the connector serves, whatever
    a stale deploy/services.local.yaml says (DR-238). Unset or empty: the settings as they are (a gateway without the
    connector). A value the rules refuse (a name the list does not hold; a client whose caller `callers` does not
    set) is a SettingsError: the gateway does not start."""
    if value is None or not value.strip():
        return settings
    data = copy.deepcopy(settings.data)
    data["connector"]["clients"] = [x.strip() for x in value.split(",") if x.strip()]
    _validate(data)
    return Settings(data, settings.source, settings.path_read, settings.old_calendar_window)


def load(path: str | os.PathLike | None = None) -> Settings:
    """The settings: `path`, else the file PDA_SETTINGS names, else settings.yaml if it exists,
    each over the example values; else the example values alone."""
    base = _read(EXAMPLE_FILE)
    chosen = path or os.environ.get(PATH_VARIABLE) or (USER_FILE if USER_FILE.is_file() else None)
    if chosen is None:
        checked = validate({}, "the example values")
    else:
        chosen = Path(chosen)
        if not chosen.is_file():
            raise SettingsError(f"settings: the settings file {chosen.name} does not exist")
        raw = _read(chosen)
        # A service is handed the settings without any password (deploy/services.local.yaml): a
        # mounted file that holds one (a stale .env naming settings.yaml itself) stops it here.
        if os.environ.get(SERVICE_VARIABLE) == "1" and _holds_a_password(raw) and raw != base:
            raise SettingsError(f"settings: the mounted settings file holds a password; a service mounts only "
                                f"deploy/{SERVICE_SETTINGS_FILE.name} (run `python -m pda.settings env --write`, "
                                "which also sets PDA_SETTINGS_FILE in deploy/.env)")
        checked = validate(raw, chosen.name)
    read = None if chosen is None else read_as(chosen)
    return Settings(checked.data, checked.source, read, checked.old_calendar_window)


def read_as(path: str | os.PathLike) -> Path:
    """How `load` names the file it read (`Settings.path_read`): this repository's own by its name, any other by its
    full path. The installer's dry run names a file it has not written yet the same way (DR-342)."""
    resolved = Path(path).resolve()
    return resolved if resolved.parent != REPO else Path(resolved.name)


def cards_folder_made(settings: Settings) -> str | None:
    """The cards' folder (`quality.cards_dir`) made when missing, by whoever writes deploy/.env, so it is the
    user's own: a bind mount's missing source is made by Docker, on Linux as root (DR-155). What could not be
    made is said (the page then shows no card yet), never fatal."""
    try:
        settings.cards_folder().mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return (f"settings: the cards' folder (quality.cards_dir) could not be made ({type(exc).__name__}): make it "
                "yourself, or Docker makes it as its own user when the page starts")
    return None


PAGE_MOUNT_DEFAULT = "../build/model-quality"     # deploy/compose.yaml's default for the page's /quality


def page_mount(env_file: Path | None = None, environ: dict | None = None, deploy: Path | None = None) -> Path:
    """The folder the page's container mounts at /quality, as compose reads it from `deploy` (deploy/):
    PDA_QUALITY_DIR from `environ` (the process's environment by default: compose prefers it), else from the
    env file compose reads (`env_file`, by default deploy/.env), else compose's own default."""
    deploy = REPO / "deploy" if deploy is None else Path(deploy)
    value = (os.environ if environ is None else environ).get("PDA_QUALITY_DIR")
    if not value:
        try:
            for line in Path(deploy / ".env" if env_file is None else env_file).read_text(encoding="utf-8").splitlines():
                if line.startswith("PDA_QUALITY_DIR="):
                    value = line.split("=", 1)[1].strip()
        except (OSError, UnicodeDecodeError):
            pass
    found = Path(value or PAGE_MOUNT_DEFAULT).expanduser()
    return Path(os.path.abspath(found if found.is_absolute() else deploy / found))


def page_mount_made(env_file: Path | None = None, environ: dict | None = None, deploy: Path | None = None) -> str | None:
    """The folder the page mounts (`page_mount`) made when missing, by whoever is about to start the page, so it
    and build/ are the user's own: a bind mount's missing source is made by Docker, on rootful Linux as root,
    and then the nights could not write their cards or the red team its report (round 10). What could not be
    made is said, never fatal."""
    try:
        page_mount(env_file, environ, deploy).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return (f"settings: the folder the page mounts (quality.cards_dir) could not be made ({type(exc).__name__}): "
                "make it yourself, or Docker makes it as its own user when the page starts")
    return None


def env_text(settings: Settings, test: bool = False) -> str:
    lines = ["# Written by `python -m pda.settings env --write` from the settings file; edit that, not this."]
    lines += [f"{k}={v}" for k, v in settings.compose_env(test).items()]
    return "\n".join(lines) + "\n"


def service_settings_text(settings: Settings, raw: dict | None = None) -> str:
    """The user's settings file as the services read it: every store password taken out (each
    service is handed its own role's in its environment alone, DR-32). `raw`: the file's values when it is not
    written yet (the installer's dry run, DR-342), else read from the file."""
    if raw is None:
        path = settings.path_read
        if path is not None and not path.is_absolute():
            path = REPO / path
        raw = _read(path) if path is not None else {}
    raw = copy.deepcopy(raw)
    store = raw.get("store")
    if isinstance(store, dict):
        store.pop("password", None)
        for role in (store.get("roles") or {}).values():
            if isinstance(role, dict):
                role.pop("password", None)
    header = ("# Written by `python -m pda.settings env --write` from the settings file, without its passwords:\n"
              "# what the gateway and sources-real are handed. Edit the settings file, not this.\n")
    return header + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True)


COMPOSE_AT_LEAST = (2, 24, 4)   # the override files replace a list with `!override`, which older compose ignores


COMPOSE_UNREAD = ("settings: Docker Compose did not say its version, so whether it can run the override files "
                  "(2.24.4 or later, for `!override`) is not known: check `docker compose version` before using them")


def _live_tag(project: str) -> str | None:
    """The live images' tag in a release copy (release.image_tag); SettingsError when whether this folder is
    the copy cannot be told: never the checkout's tag for what may be the copy (DR-129)."""
    try:
        return release.image_tag(REPO, project)
    except release.Unknown as exc:
        raise SettingsError(f"settings: the images' tag cannot be told: {exc}") from None


def compose_problem(run=subprocess.run, *, unread: str | None = None) -> str | None:
    """Why this machine's Docker Compose cannot run the override files, or None. Older than
    2.24.4 it reads `!override` as a plain list and ADDS it to the base file's: a development page
    would keep the gateway's network and token. With no compose to ask, or no version in its
    answer: `unread` (None: no refusal)."""
    try:
        out = run(["docker", "compose", "version", "--short"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return unread
    found = re.match(r"v?(\d+)\.(\d+)\.(\d+)", (out.stdout or "").strip())
    if out.returncode != 0 or not found:
        return unread
    version = tuple(int(part) for part in found.groups())
    if version < COMPOSE_AT_LEAST:
        return (f"settings: Docker Compose {'.'.join(map(str, version))} is older than "
                f"{'.'.join(map(str, COMPOSE_AT_LEAST))}, which the override files need (`!override`): update Docker")
    return None


def _main_json(args) -> int:
    """`check --json` and `demo-only --json`: the same checks and exit codes as without, said as the envelope
    (docs/commands.md); nothing else on stdout."""
    from pda import output

    command = f"pda.settings {args.command}"
    refused = 1 if args.command == "demo-only" else 2
    moved = release.gate("pda.settings", args.command, args, what=f"settings: {args.command}")
    if moved:
        return output.emit_codes(command, [("settings.refused", {"error": moved})], refused)
    try:
        settings = load()
    except SettingsError as exc:
        return output.emit_codes(command, [("settings.refused", {"error": str(exc)})], refused)
    if args.command == "demo-only":
        own = own_data(settings)
        if own:
            return output.emit_codes(command, [("settings.own-data", {"keys": ", ".join(own),
                                                                       "source": settings.source})], 1)
        return output.emit_codes(command, [("settings.made-up-life", {"source": settings.source})], 0)
    found = []
    problem = demo_password_problem(settings)
    if problem:
        return output.emit_codes(command, [("settings.refused", {"error": problem})], 2)
    compose = compose_problem(unread=COMPOSE_UNREAD)
    if compose == COMPOSE_UNREAD:
        found.append(("settings.compose-unread", {"said": compose}))
    elif compose:
        return output.emit_codes(command, [("settings.refused", {"error": compose})], 2)
    found.append(("settings.valid", {"source": settings.source}))
    return output.emit_codes(command, found, 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pda.settings", description="The Ark's settings file.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate the settings file").add_argument(
        "--json", action="store_true", help="the envelope on stdout (docs/commands.md)")
    env = sub.add_parser("env", help="print the values the compose file reads")
    env.add_argument("--test", action="store_true", help="the tests' port instead of the dev port")
    env.add_argument("--write", action="store_true", help="write them to deploy/.env")
    sub.add_parser("demo-only", help="exit 0 when the settings serve the made-up life alone (scripts/demo.sh --wipe)"
                   ).add_argument("--json", action="store_true", help="the envelope on stdout (docs/commands.md)")
    sub.add_parser("projects", help="print the live and the tests' compose projects (project=, test_project=)")
    page = sub.add_parser("page-folder", help="make the folder the page mounts (before a start: the user's, never "
                                              "Docker's)")
    page.add_argument("--env-file", type=Path, help="the env file compose is given (default: deploy/.env)")
    args = parser.parse_args(argv)
    if getattr(args, "json", False):
        return _main_json(args)
    # pda.release's one shared check, for every subcommand (DR-130): `env` prints or writes what a compose
    # call of the live project reads (--test without --write, the tests' values, is the exemption it names);
    # demo-only is asked before the demo's --wipe
    moved = release.gate("pda.settings", args.command, args, what=f"settings: {args.command}")
    if moved:
        print(moved, file=sys.stderr)
        return 1 if args.command == "demo-only" else 2
    if args.command == "page-folder":
        problem = page_mount_made(args.env_file)
        if problem:
            print(problem, file=sys.stderr)
        return 0
    if args.command == "projects":
        try:
            live, tests = compose_projects()
        except SettingsError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"project={live}\ntest_project={tests}")
        return 0
    try:
        settings = load()
    except SettingsError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.command == "demo-only":
        own = own_data(settings)
        if own:
            print(f"settings: this Ark holds your own data ({', '.join(own)}), not the made-up life alone "
                  f"({settings.source})", file=sys.stderr)
            return 1
        print(f"settings: the made-up life alone ({settings.source})")
        return 0
    problem = demo_password_problem(settings) if args.command == "check" or args.write else None
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if args.command == "check" or args.write:
        # The compose file and its overrides are about to be used: an old compose stops here; one
        # that cannot be asked is said, not passed over.
        compose = compose_problem(unread=COMPOSE_UNREAD)
        if compose == COMPOSE_UNREAD:
            print(compose, file=sys.stderr)
        elif compose:
            print(compose, file=sys.stderr)
            return 2
    if args.command == "check":
        print(f"settings: read {settings.source}; valid")
        return 0
    try:
        text = env_text(settings, args.test)
    except SettingsError as exc:          # the images' tag cannot be told (DR-129): nothing written
        print(exc, file=sys.stderr)
        return 2
    if args.write:
        # deploy/.env holds the store's passwords: written locked, as a secret is (crypto-auth L1, DR-90).
        from pda import secret_files

        secret_files.write(ENV_FILE, text, own_folder=False, encoding="utf-8")
        SERVICE_SETTINGS_FILE.write_text(service_settings_text(settings), encoding="utf-8", newline="\n")
        print(f"settings: wrote deploy/.env and deploy/{SERVICE_SETTINGS_FILE.name} from {settings.source}")
        made = cards_folder_made(settings)
        if made:
            print(made, file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
