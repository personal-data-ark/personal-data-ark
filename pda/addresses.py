"""Vetting IP addresses before a connection: shared by the calendar fetcher and the push sender
(only public addresses, vetted again at each connect: `public_address`) and the store's connection
inside compose (only the compose network's own addresses).

An IPv6 address can carry an IPv4 one inside it (IPv4-mapped `::ffff:a.b.c.d`, IPv4-compatible
`::a.b.c.d`, NAT64 `64:ff9b::a.b.c.d`, 6to4 `2002:aabb:ccdd::`, Teredo), and an IPv4 address can be
written in decimal, octal or hex (`2130706433`, `0177.0.0.1`, `0x7f.1`): each is judged by the
address it reaches, never by its spelling.
"""

from __future__ import annotations

import ipaddress
import socket

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

NAT64 = ipaddress.ip_network("64:ff9b::/96")              # the well-known prefix: carries a v4 address
NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")      # local-use NAT64: a private translator
IPV4_COMPATIBLE = ipaddress.ip_network("::/96")           # deprecated ::a.b.c.d


def parse(text: str) -> IPAddress | None:
    """The address `text` spells, in any form the system's resolver would accept for IPv4
    (decimal, octal, hex, shortened), or None when it is a name."""
    text = str(text).strip().strip("[]").split("%", 1)[0]
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        pass
    if text and all(c in "0123456789abcdefxABCDEFX." for c in text):
        try:
            return ipaddress.IPv4Address(socket.inet_aton(text))
        except OSError:
            return None
    return None


def embedded(ip: IPAddress) -> list[IPAddress]:
    """The address itself and every IPv4 address it carries."""
    found: list[IPAddress] = [ip]
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            found.append(ip.ipv4_mapped)
        if ip in NAT64 or (ip in IPV4_COMPATIBLE and int(ip) > 1):
            found.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
        if ip.sixtofour:
            found.append(ip.sixtofour)
        if ip.teredo:
            found.extend(ip.teredo)
    return found


def is_public(ip: IPAddress) -> bool:
    """Whether every address this one reaches is a public one (not this machine, a private,
    shared, link-local, reserved or local-use network)."""
    if isinstance(ip, ipaddress.IPv6Address) and ip in NAT64_LOCAL:
        return False
    # An IPv6 form that carries a v4 address is judged by that address too (embedded() adds it).
    return all(each.is_global and not each.is_multicast and not (each.version == 4 and each.is_reserved)
               for each in embedded(ip))


def reaches_this_machine(ip: IPAddress) -> bool:
    """Loopback, unspecified or link-local, in any of its spellings."""
    return any(e.is_loopback or e.is_unspecified or e.is_link_local for e in embedded(ip))


class NotPublic(ValueError):
    """A host name that resolves to nothing, or to any address that is not a public one."""


def resolve(host: str, port: int) -> list[str]:
    """Every address a host name gives (tests and callers may pass another resolver)."""
    return [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def public_address(host: str | None, port: int, resolver=resolve) -> str:
    """The one address to connect to, after vetting every address the name gives at this moment
    (so a name that resolved to a public address once cannot point elsewhere at connect time):
    a private, loopback, link-local, shared (CGNAT) or otherwise non-public address is refused
    with NotPublic, in words that never quote the name or the address."""
    name = (host or "").strip("[]").lower().rstrip(".")
    if not name:
        raise NotPublic("no host")
    try:
        found = resolver(name, port)
    except (OSError, UnicodeError):
        raise NotPublic("the host name did not resolve") from None
    if not found:
        raise NotPublic("the host name did not resolve")
    for text in found:
        ip = parse(text)
        if ip is None or not is_public(ip):
            raise NotPublic("the host name resolves to a private, local or shared network")
    return str(found[0]).split("%", 1)[0]
