"""PDA_STORE_HOST names the compose network's store, never this machine: the name is resolved and
every address it gives is judged by what it reaches, in any spelling."""

from __future__ import annotations

import pytest

from store import db

ROUTE_HEADER = "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"


def _hex(address: str) -> str:
    return bytes(int(p) for p in address.split("."))[::-1].hex().upper()


DOCUMENTATION = "203.0.113.14"   # a documentation address (RFC 5737): never a compose network's


def _route6(network: str, length: int, iface: str = "eth0", hop: str = "0" * 32, flags: str = "00000001") -> str:
    import ipaddress
    dest = f"{int(ipaddress.IPv6Address(network)):032x}"
    return f"{dest} {length:02x} {'0' * 32} 00 {hop} 00000100 00000001 00000000 {flags} {iface}\n"


@pytest.fixture
def routes(tmp_path):
    """Route tables like a container's on an internal compose network: 172.20.0.0/16 and the
    unique local fd00:20::/64, no way out."""
    path = tmp_path / "route"
    path.write_text(ROUTE_HEADER + f"eth0\t{_hex('172.20.0.0')}\t00000000\t0001\t0\t0\t0\t{_hex('255.255.0.0')}"
                    "\t0\t0\t0\n", encoding="ascii")
    path6 = tmp_path / "ipv6_route"
    path6.write_text(_route6("fd00:20::", 64) + _route6("fe80::", 64) + _route6("::", 0, hop="f" * 32, flags="00000003")
                     + _route6("fd00:20::2", 128, iface="lo"), encoding="ascii")
    return path


def resolver_of(*addresses):
    return lambda name: list(addresses)


def test_the_compose_service_name_passes(routes):
    assert db.vetted_store_host("store", resolver=resolver_of("172.20.0.2"), routes=routes) == "172.20.0.2"


def test_a_unique_local_ipv6_store_is_checked_against_the_ipv6_routes(routes):
    assert db.vetted_store_host("store", resolver=resolver_of("fd00:20::3"), routes=routes) == "fd00:20::3"
    for off in ("fd00:21::3", "fd00:20::1", "2001:db8::3", "fe80::3"):
        with pytest.raises(db.StoreRefused):
            db.vetted_store_host("store", resolver=resolver_of(off), routes=routes)


def test_with_no_route_table_it_fails_closed_but_for_the_service_name_next_to_its_own_address(tmp_path):
    missing, missing6 = tmp_path / "none", tmp_path / "none6"

    def vet(host, resolved, own):
        return db.vetted_store_host(host, resolver=resolver_of(resolved), routes=missing, routes6=missing6,
                                    own=lambda: own)

    assert vet("store", "172.20.0.2", ["172.20.0.5"]) == "172.20.0.2"
    with pytest.raises(db.StoreRefused, match="cannot be checked"):
        vet("store", "172.20.0.2", [])                      # its own address unknown
    with pytest.raises(db.StoreRefused, match="cannot be checked"):
        vet("store", "10.9.0.2", ["172.20.0.5"])            # not next to its own address
    with pytest.raises(db.StoreRefused, match="cannot be checked"):
        vet("db.example", "172.20.0.2", ["172.20.0.5"])     # another name
    with pytest.raises(db.StoreRefused, match="off the compose network"):
        vet("store", DOCUMENTATION, ["203.0.113.5"])


@pytest.mark.parametrize("host", ["localhost", "LOCALHOST.", "host.docker.internal", "gateway.docker.internal",
                                  "host-gateway", "anything.localhost", "metadata.internal", "[::1]",
                                  "127.0.0.1", "127.1", "2130706433", "0177.0.0.1", "0x7f.1", "0x7f000001",
                                  "0.0.0.0", "0", "::", "::ffff:127.0.0.1", "::127.0.0.1", "169.254.169.254"])
def test_this_machine_in_any_spelling_is_refused(routes, host):
    with pytest.raises(db.StoreRefused):
        db.vetted_store_host(host, resolver=resolver_of("172.20.0.2"), routes=routes)


@pytest.mark.parametrize("resolved", ["127.0.0.1", "::1", "::ffff:127.0.0.1", "169.254.1.1", "0.0.0.0",
                                      "192.168.65.254",      # Docker Desktop's host: not a network we are on
                                      "172.20.0.1",          # the compose network's first address: the bridge
                                      "10.0.0.5",            # another private network
                                      DOCUMENTATION, "2001:db8::14", "100.64.0.2"])
def test_a_name_resolving_off_the_compose_network_is_refused(routes, resolved):
    with pytest.raises(db.StoreRefused):
        db.vetted_store_host("store", resolver=resolver_of(resolved), routes=routes)


def test_every_address_a_name_gives_is_checked(routes):
    with pytest.raises(db.StoreRefused):
        db.vetted_store_host("store", resolver=resolver_of("172.20.0.2", "127.0.0.1"), routes=routes)


def test_a_name_that_does_not_resolve_is_refused(routes):
    def fails(name):
        raise OSError("no such name")
    with pytest.raises(db.StoreRefused, match="does not resolve"):
        db.vetted_store_host("store", resolver=fails, routes=routes)


def test_the_connection_refuses_before_connecting(monkeypatch, test_store):
    monkeypatch.setenv(db.HOST_VARIABLE, "2130706433")
    with pytest.raises(db.StoreRefused):
        db.connect_service(test_store.settings, test_store.settings.get("store.database"))
