"""Connecting to the data store from this machine, for development and tests.

The default start publishes no port, so this needs the dev override (deploy/compose.dev.yaml),
which publishes the store on 127.0.0.1 alone. It connects to the loopback address only, and only
to the two databases the settings name: the user's own and the demo's.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from pathlib import Path

from pda import addresses
from pda import settings as settings_module
from pda.settings import Settings

LOOPBACK = "127.0.0.1"
HOST_VARIABLE = "PDA_STORE_HOST"
# Names and addresses that reach this machine (its loopback, or Docker Desktop's way to the host),
# never the compose network's store: PDA_STORE_HOST may not name them.
NOT_A_STORE_HOST = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0", "::", "host.docker.internal",  # nosec B104  # a list of hosts refused, not a bind
                              "gateway.docker.internal", "host-gateway", "docker.for.win.localhost",
                              "docker.for.mac.localhost", "kubernetes.docker.internal"})


ROUTES = Path("/proc/net/route")        # Linux: the IPv4 networks this container is directly on
ROUTES6_NAME = "ipv6_route"             # and the IPv6 ones, beside it
SERVICE_NAME = "store"                  # the compose service's name
# The only networks a compose network's store can be on: RFC 1918 (the rule the settings' store.subnet
# follows too) and IPv6 unique local addresses.
STORE_NETWORKS = (*settings_module.RFC1918, ipaddress.ip_network("fc00::/7"))


class StoreRefused(ValueError):
    """A connection this module will not open."""


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, 5432, type=socket.SOCK_STREAM)]


def _own_addresses() -> list[str]:
    """This machine's own addresses, as its host name resolves (in a container: its addresses on
    its networks)."""
    try:
        return [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None)]
    except OSError:
        return []


def connected_networks(routes: Path = ROUTES, routes6: Path | None = None) -> list | None:
    """The networks this machine is directly on (the routes with no gateway), IPv4 and IPv6, from
    Linux's route tables (the IPv6 one beside the IPv4 one by default); None where neither table
    can be read."""
    routes6 = routes6 or routes.with_name(ROUTES6_NAME)
    found, read = [], False
    try:
        lines = routes.read_text(encoding="ascii").splitlines()[1:]
        read = True
    except OSError:
        lines = []
    for line in lines:
        fields = line.split()
        if len(fields) < 8 or int(fields[2], 16) != 0:  # a route through a gateway: not a network we are on
            continue
        dest = ipaddress.IPv4Address(bytes.fromhex(fields[1])[::-1])
        mask = ipaddress.IPv4Address(bytes.fromhex(fields[7])[::-1])
        if int(mask) == 0:
            continue
        found.append(ipaddress.IPv4Network(f"{dest}/{mask}", strict=False))
    try:
        lines6 = routes6.read_text(encoding="ascii").splitlines()
        read = True
    except OSError:
        lines6 = []
    for line in lines6:
        fields = line.split()
        if len(fields) < 10:
            continue
        length, hop, flags = int(fields[1], 16), int(fields[4], 16), int(fields[8], 16)
        if hop != 0 or flags & 0x2 or not 0 < length < 128:  # through a gateway, the default, or one address
            continue
        net = ipaddress.IPv6Network((int(fields[0], 16), length), strict=False)
        if net.is_link_local or net.is_multicast:
            continue
        found.append(net)
    return found if read else None


def _near(ip, own: list[str]) -> bool:
    """Whether an address shares its network with one of this machine's own (a /16 for IPv4, a
    /64 for IPv6): the guess where no route table can be read."""
    for text in own:
        mine = addresses.parse(text.split("%", 1)[0])
        if mine is None or mine.version != ip.version or addresses.reaches_this_machine(mine):
            continue
        if ip in ipaddress.ip_network(f"{mine}/{16 if ip.version == 4 else 64}", strict=False) and ip != mine:
            return True
    return False


def vetted_store_host(host: str, *, resolver=_resolve, routes: Path = ROUTES, routes6: Path | None = None,
                      own=_own_addresses) -> str:
    """The address to reach the compose network's store at, after checking what PDA_STORE_HOST
    names: never this machine (loopback, unspecified, link-local, Docker's names for the host, in
    any spelling: decimal, octal, IPv4-mapped...), only an RFC 1918 or IPv6 unique local address,
    an address of a network this container is directly on and not that network's first address
    (a bridge's own address: this machine's, where a network gives it one; on `store`, kept as the
    network's gateway and given to no one, DR-63, so every address left there is one of the Ark's
    containers). Where no route table can be read, it fails closed: only the compose service name
    `store`, resolving next to this container's own addresses, passes."""
    name = host.lower().strip().strip("[]").rstrip(".")
    if not name or name in NOT_A_STORE_HOST or name.endswith((".localhost", ".internal")):
        raise StoreRefused(f"store: {HOST_VARIABLE} names this machine; it is for the compose network only")
    given = addresses.parse(name)
    try:
        found = [given] if given is not None else [addresses.parse(a) for a in resolver(name)]
    except (OSError, UnicodeError):
        raise StoreRefused(f"store: {HOST_VARIABLE} does not resolve") from None
    if not found or any(ip is None for ip in found):
        raise StoreRefused(f"store: {HOST_VARIABLE} does not resolve to an address")
    networks = connected_networks(routes, routes6)
    mine = None if networks is not None else own()
    for ip in found:
        if addresses.reaches_this_machine(ip) or ip.is_multicast:
            raise StoreRefused(f"store: {HOST_VARIABLE} names this machine; it is for the compose network only")
        reached = addresses.embedded(ip)[-1]
        if not any(reached in n for n in STORE_NETWORKS if n.version == reached.version):
            raise StoreRefused(f"store: {HOST_VARIABLE} names an address off the compose network")
        if networks is None:
            if name != SERVICE_NAME or not _near(reached, mine):
                raise StoreRefused(f"store: {HOST_VARIABLE} cannot be checked against this container's networks")
            continue
        home = [n for n in networks if n.version == reached.version and reached in n]
        if not home or any(reached == n.network_address + 1 for n in home):
            raise StoreRefused(f"store: {HOST_VARIABLE} names an address off the compose network")
    return str(found[0])


def connect(settings: Settings, database: str, *, test: bool = False, **kwargs):
    """A psycopg connection to `database` (the settings' store or demo database) on the port
    the dev override publishes (`test`: the tests' project's port)."""
    allowed = (settings.get("store.database"), settings.get("store.demo_database"))
    if database not in allowed:
        raise StoreRefused(f"store: {database!r} is not one of the Ark's databases {allowed}")
    import psycopg

    port = settings.get("ports.store_test" if test else "ports.store_dev")
    return psycopg.connect(host=LOOPBACK, port=port, dbname=database,
                           user=settings.get("store.user"), password=settings.get("store.password"),
                           connect_timeout=10, **kwargs)


TESTS_SETTING = "pda.tests"    # set on the tests' project's own database alone (store/testing.py)


def own_store_refusal(conn, settings: Settings, service: str) -> str | None:
    """Fixed words when a service is about to serve the user's own store with a password every
    clone shares (one of the example's, whichever role it was the example's for), else None. The
    tests' own project, whose "own" database holds made-up rows alone, is marked by its superuser
    (TESTS_SETTING) and keeps the example's passwords."""
    from pda.settings import example_passwords

    inside = os.environ.get(HOST_VARIABLE)        # as connect_service: the service's own role's, in compose
    password = (os.environ.get("PDA_STORE_PASSWORD") if inside else None) or settings.get("store.password")
    if password not in example_passwords():
        return None
    if conn.execute("select current_setting(%s, true)", (TESTS_SETTING,)).fetchone()[0] == "on":
        return None
    return (f"{service}: refused: it would serve your own store (mode own) with one of the example's demo "
            "passwords, which every clone shares. For the made-up life, set gateway.mode and page.mode to demo "
            "(the example's); for your own data, give the store and each role in settings.yaml a password of "
            "your own, then `python -m pda.settings env --write` and `python -m store migrate` "
            "(deploy/README.md, Settings)")


def connect_service(settings: Settings, database: str, *, test: bool = False):
    """The store as a service sees it: inside compose, the host PDA_STORE_HOST names (the `store`
    service on its internal network, never this machine); on this machine, `connect()` above.
    The session's time zone is UTC."""
    host = os.environ.get(HOST_VARIABLE)
    if host:
        address = vetted_store_host(host)
        import psycopg

        # Connect to the vetted address itself, so the name cannot resolve elsewhere in between.
        conn = psycopg.connect(host=address, port=5432, dbname=database,
                               user=os.environ.get("PDA_STORE_USER") or settings.get("store.user"),
                               password=os.environ.get("PDA_STORE_PASSWORD") or settings.get("store.password"),
                               connect_timeout=10)
    else:
        conn = connect(settings, database, test=test)
    conn.execute("set time zone 'UTC'")
    conn.commit()
    return conn
