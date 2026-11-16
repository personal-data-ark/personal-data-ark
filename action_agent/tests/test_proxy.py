"""The proxy (DR-52), in process on this machine's loopback, with a made-up resolver: the VM's
web requests to public addresses go through (by the address vetted, never resolved again); this
machine, private, shared and local networks, other ports, and anyone but the VM are refused."""

from __future__ import annotations

import asyncio
import ipaddress

import pytest

from action_agent import proxy
from pda import addresses

PUBLIC = f"{93}.{184}.{215}.{14}"            # a public address, built at run time
OTHER_PUBLIC = f"{151}.{101}.{1}.{69}"
NAMES = {
    "site.example": [PUBLIC],
    "private.example": ["10.0.0.5"],
    "loop.example": ["127.0.0.1"],
    "mixed.example": [PUBLIC, "192.168.1.20"],
    "linklocal.example": ["169.254.169.254"],
    "tailnet.example": ["100.101.102.103"],
    "mapped.example": ["::ffff:10.0.0.5"],
    "mine.example": [OTHER_PUBLIC],
}


def resolver(host, port):
    if addresses.parse(host) is not None:     # an address resolves to itself, as the system's resolver does
        return [host]
    if host not in NAMES:
        raise OSError("not found")
    return NAMES[host]


async def exchange(request: bytes, *, peer_ok=True, then: bytes = b"") -> tuple[bytes, list, bytes]:
    """Send `request` (and `then` once answered) through a proxy; what came back, where it
    connected, and what the upstream server received."""
    received = bytearray()

    async def upstream(reader, writer):
        data = await reader.read(65536)
        received.extend(data)
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok" if data.startswith(b"GET") else b"echo:" + data)
        await writer.drain()
        writer.close()

    up = await asyncio.start_server(upstream, "127.0.0.1", 0)
    up_port = up.sockets[0].getsockname()[1]
    connected = []

    async def fake_open(address, port):
        connected.append((address, port))
        return await asyncio.open_connection("127.0.0.1", up_port)

    p = proxy.Proxy(peers=frozenset({"127.0.0.1"} if peer_ok else {"10.231.9.10"}), resolver=resolver,
                    own=lambda: frozenset({OTHER_PUBLIC}), open_connection=fake_open)
    server = await proxy.start(p, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    await writer.drain()
    got = b""
    try:
        got = await asyncio.wait_for(reader.read(65536), 5)
        if then and got.startswith(b"HTTP/1.1 200"):
            writer.write(then)
            await writer.drain()
            got += await asyncio.wait_for(reader.read(65536), 5)
    except (ConnectionError, asyncio.TimeoutError):
        pass
    writer.close()
    server.close()
    up.close()
    p_refused = list(p.refused)
    return got, connected, bytes(received) + ("|".join(p_refused)).encode()


def run(coro):
    return asyncio.run(coro)


def test_a_tunnel_to_a_public_site_goes_to_the_vetted_address():
    got, connected, received = run(exchange(b"CONNECT site.example:443 HTTP/1.1\r\nHost: site.example:443\r\n\r\n",
                                            then=b"hello"))
    assert got.startswith(b"HTTP/1.1 200 Connection established") and got.endswith(b"echo:hello")
    assert connected == [(PUBLIC, 443)]


def test_a_plain_request_is_passed_on_without_the_proxys_headers():
    request = (b"GET http://site.example/a/page?q=1 HTTP/1.1\r\nHost: site.example\r\nProxy-Authorization: x\r\n"
               b"Proxy-Connection: keep-alive\r\nAccept: */*\r\n\r\n")
    got, connected, received = run(exchange(request))
    assert got.startswith(b"HTTP/1.1 200 OK") and connected == [(PUBLIC, 80)]
    assert received.startswith(b"GET /a/page?q=1 HTTP/1.1\r\n")
    assert b"Proxy-" not in received and b"Connection: close" in received and b"Accept: */*" in received


@pytest.mark.parametrize("target,why", [
    ("private.example:443", "private, local or shared"),
    ("loop.example:443", "private, local or shared"),
    ("mixed.example:443", "private, local or shared"),       # every address must be public
    ("linklocal.example:443", "private, local or shared"),
    ("tailnet.example:443", "private, local or shared"),
    ("mapped.example:443", "private, local or shared"),
    ("mine.example:443", "this machine"),
    ("10.231.9.9:443", "private, local or shared"),          # this machine on the switch, by address
    ("[fd00::1]:443", "private, local or shared"),
    ("unknown.example:443", "did not resolve"),
    ("site.example:22", "port not allowed"),
    ("site.example:8080", "port not allowed"),
])
def test_anything_but_the_public_web_is_refused(target, why):
    got, connected, _ = run(exchange(f"CONNECT {target} HTTP/1.1\r\n\r\n".encode()))
    assert got.startswith(b"HTTP/1.1 403") and why.encode() in got
    assert connected == []


@pytest.mark.parametrize("request_line,code", [
    (b"GET /relative HTTP/1.1\r\n\r\n", b"400"),
    (b"GET https://site.example/ HTTP/1.1\r\n\r\n", b"400"),
    (b"CONNECT site.example:https HTTP/1.1\r\n\r\n", b"400"),
    (b"NONSENSE\r\n\r\n", b"400"),
])
def test_a_request_it_does_not_know_is_refused(request_line, code):
    got, connected, _ = run(exchange(request_line))
    assert got.startswith(b"HTTP/1.1 " + code) and connected == []


def test_anyone_but_the_vm_is_closed_unanswered():
    got, connected, refused = run(exchange(b"CONNECT site.example:443 HTTP/1.1\r\n\r\n", peer_ok=False))
    assert got == b"" and connected == [] and refused.endswith(b"not the VM")


def test_the_name_is_looked_up_once():
    calls = []

    def counting(host, port):
        calls.append(host)
        return resolver(host, port)

    p = proxy.Proxy(peers=frozenset(), resolver=counting, own=frozenset)
    assert p.vet("site.example", 443) == PUBLIC and calls == ["site.example"]


def test_this_homes_public_address_from_the_settings_is_refused():
    """(the review, L3) The router answers on the home's public address (hairpin NAT): the proxy
    refuses every address the settings list (an address or a network), whichever a name gives."""
    net = f"{81}.{2}.{69}"                   # public, built at run time
    names = {**NAMES, "router.example": [f"{net}.7"], "both.example": [PUBLIC, f"{net}.200"]}
    p = proxy.Proxy(peers=frozenset(), resolver=lambda h, port: names[h] if h in names else [h], own=frozenset,
                    refuse=(f"{net}.0/24", OTHER_PUBLIC))
    for host in ("router.example", "both.example", f"{net}.7", OTHER_PUBLIC):
        with pytest.raises(addresses.NotPublic, match="this home's own public address"):
            p.vet(host, 443)
    assert p.vet("site.example", 443) == PUBLIC


def test_a_v4_mapped_answer_of_this_homes_address_is_refused_too():
    """(Part J's second review, e) A name answering ::ffff:a.b.c.d for the home's address is refused
    like a.b.c.d."""
    net = f"{81}.{2}.{69}"
    names = {**NAMES, "mapped.example": [f"::ffff:{net}.7"], "mixed.example": [PUBLIC, f"::ffff:{net}.9"]}
    p = proxy.Proxy(peers=frozenset(), resolver=lambda h, port: names[h] if h in names else [h], own=frozenset,
                    refuse=(f"{net}.0/24",))
    for host in ("mapped.example", "mixed.example"):
        with pytest.raises(addresses.NotPublic):
            p.vet(host, 443)
    assert p.vet("site.example", 443) == PUBLIC


def _forms(v4: str) -> dict[str, str]:
    """An IPv4 address as each IPv6 form that carries it."""
    n = int(ipaddress.IPv4Address(v4))
    server = int(ipaddress.IPv4Address(PUBLIC))
    return {"mapped": f"::ffff:{v4}", "nat64": str(ipaddress.IPv6Address(int(ipaddress.IPv6Address("64:ff9b::")) | n)),
            "6to4": str(ipaddress.IPv6Address((0x2002 << 112) | (n << 80) | 1)),
            "teredo": str(ipaddress.IPv6Address((0x20010000 << 96) | (server << 64) | (0xFFFF << 32) | (n ^ 0xFFFFFFFF)))}


@pytest.mark.parametrize("form", ["mapped", "nat64", "6to4", "teredo"])
def test_this_homes_address_is_refused_in_every_form_that_carries_it(form):
    """(Part J2's review, 3) Each IPv6 form carrying the home's address is the home's address; the
    same form carrying another public address is not. A name answering the NAT64 form is refused by
    vet (6to4 and Teredo answers are refused before, as not public)."""
    net = f"{81}.{2}.{69}"
    p = proxy.Proxy(peers=frozenset(), resolver=lambda h, port: [h], own=frozenset, refuse=(f"{net}.0/24",))
    assert p.is_home(_forms(f"{net}.7")[form]) and not p.is_home(_forms(PUBLIC)[form])
    answer = _forms(f"{net}.7")[form]
    named = proxy.Proxy(peers=frozenset(), resolver=lambda h, port: [answer] if h == "home.example" else [h], own=frozenset,
                        refuse=(f"{net}.0/24",))
    with pytest.raises(addresses.NotPublic):
        named.vet("home.example", 443)
    if form == "nat64":
        with pytest.raises(addresses.NotPublic, match="this home's own public address"):
            named.vet("home.example", 443)
