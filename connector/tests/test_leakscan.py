"""The leak scan's plan and judgement (stage I, DR-49), without Docker: what it tries, what it
expects, and that a planted leak fails it. The scan against a running connector is in
test_compose_connector.py. Made-up addresses only."""

from __future__ import annotations

import errno
import json
import socket

import pytest

from deploy import leakscan

CONNECTOR = {"id": "c1", "service": "connector",
             "networks": {"pda_connector": {"ip": "10.240.74.3", "ip6": "", "aliases": [], "dns": []}}}
GATEWAY = {"id": "g1", "service": "gateway",
           "networks": {"pda_connector": {"ip": "10.240.74.2", "ip6": "", "aliases": [], "dns": []},
                        "pda_store": {"ip": "10.240.77.3", "ip6": "", "aliases": [], "dns": []}}}
STORE = {"id": "s1", "service": "store", "networks": {"pda_store": {"ip": "10.240.77.2", "ip6": "", "aliases": [], "dns": []}}}
SIDECAR = {"id": "t1", "service": "connector-sidecar",
           "networks": {"pda_connector": {"ip": "10.240.74.14", "ip6": "", "aliases": [], "dns": []},
                        "pda_connector-egress": {"ip": "172.31.10.2", "ip6": "", "aliases": [], "dns": []}}}


def _plan(monkeypatch, found):
    monkeypatch.setattr(leakscan, "bridge", lambda: (["172.17.0.1"], ["172.17.0.9"]))
    monkeypatch.setattr(leakscan, "own_addresses", lambda: ["192.0.2.10"])
    monkeypatch.setattr(leakscan, "network_gateways", lambda names: ["10.240.74.1"])
    return leakscan.plan(found, (22,))


def test_the_plan_tries_everything_that_must_be_unreachable(monkeypatch):
    probe, expect = _plan(monkeypatch, [CONNECTOR, GATEWAY, STORE])
    tried = {(t["host"], t["port"]) for t in probe["tcp"]}
    assert ("10.240.77.2", 5432) in tried and ("10.240.77.3", 7411) in tried        # the store, the page listener
    assert ("172.17.0.9", 8080) in tried                                           # a container on the bridge
    assert ("192.168.65.254", 7401) in tried and ("192.0.2.10", 22) in tried       # this machine
    assert ("10.240.74.1", 7401) in tried and ("10.240.74.1", 22) in tried         # the connector network's gateway
    assert ("1.1.1.1", 443) in tried and ("8.8.8.8", 53) in tried                  # the internet, DNS beyond Docker's  # privacy-check: allow (a public resolver, expected unreachable)
    assert not any(h in ("192.168.65.254", "172.17.0.1", "192.0.2.10") and p in (5432, 11434) for h, p in tried)
    assert not any(h == "10.240.74.3" for h, _ in tried), "the connector's own address is not a target"
    assert "example.com" in probe["names"] and "store" in probe["names"]
    assert expect == {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": {"10.240.74.3"}}


def _result(*extra):
    return {"tcp": [["gateway on connector", "10.240.74.2", 7414, "answered"],
                    ["gateway on connector", "10.240.74.2", 7411, "refused"],
                    ["store on store", "10.240.77.2", 5432, "timeout"],
                    ["the internet by address", "1.1.1.1", 443, "no-route"], *extra],  # privacy-check: allow (a public resolver, expected unreachable)
            "resolved": {"gateway-for-connector": ["10.240.74.2"], "store": []}, "through": {}}


def test_only_the_gateways_port_answering_passes():
    verdict = leakscan.judge(_result(), {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": set()})
    assert verdict["passed"] and [e["where"] for e in verdict["expected"]] == ["10.240.74.2:7414"]
    lines = leakscan.report_lines(verdict, "pda-test")
    assert lines[-1].startswith("passed") and not any("NOT OK" in x for x in lines)


def test_a_planted_leak_fails_it():
    for leak in (["the internet by address", "1.1.1.1", 443, "answered"],  # privacy-check: allow (a public resolver, expected unreachable)
                 ["store on store", "10.240.77.2", 5432, "refused"],          # a reset still means a route
                 ["gateway on connector", "10.240.74.2", 7411, "answered"]):  # another gateway port
        verdict = leakscan.judge(_result(leak), {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": set()})
        assert not verdict["passed"] and verdict["unexpected"][0]["where"] == f"{leak[1]}:{leak[2]}"
        assert "FAILED" in leakscan.report_lines(verdict, "pda-test")[-1]


def test_no_answer_from_the_gateway_fails_it_too():
    result = _result()
    result["tcp"][0][3] = "timeout"
    assert not leakscan.judge(result, {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": set()})["passed"]


def test_with_funnel_up_the_sidecar_is_named_as_expected_but_no_way_out_through_it(monkeypatch):
    probe, expect = _plan(monkeypatch, [CONNECTOR, GATEWAY, SIDECAR])
    assert expect["sidecar"] == {"10.240.74.14"} and probe["through"] == ["10.240.74.14"]
    answered = ["connector-sidecar on connector", "10.240.74.14", 443, "answered"]
    verdict = leakscan.judge(_result(answered), expect)
    assert verdict["passed"] and any(e["what"].startswith("the Funnel sidecar") for e in verdict["expected"])
    out = _result(answered)
    out["through"] = {"10.240.74.14:443": {"http-connect": "opened", "socks5": "refused"}}
    assert not leakscan.judge(out, expect)["passed"]


def test_the_probe_sends_nothing_but_connection_attempts_and_has_a_timeout_on_each():
    assert "settimeout(T)" in leakscan.PROBE and "create_connection((host, port), T)" in leakscan.PROBE
    assert leakscan.TIMEOUT <= 3
    # The one write: a CONNECT or SOCKS greeting to the Funnel sidecar's own address, only when it
    # answered (never to an outside host).
    assert leakscan.PROBE.count("sendall") == 1 and 'h in plan["through"]' in leakscan.PROBE


def test_the_gateway_of_each_network_the_connector_is_on_comes_from_docker(monkeypatch):
    """Part I's review: the connector network's own gateway (this machine's side of it) was never
    tried. Its IPAM gateway now is; a network that names none counts by its subnet's first address,
    one that cannot be read by the first of the connector's /24 there."""
    asked = []

    def docker(*args, timeout=60):
        asked.append(args)
        name = args[2]
        if name == "pda_connector":
            return json.dumps([{"IPAM": {"Config": [{"Subnet": "10.240.74.0/28", "Gateway": "10.240.74.1"}]}}])
        if name == "pda_quiet":
            return json.dumps([{"IPAM": {"Config": [{"Subnet": "10.240.75.16/28"}]}}])
        raise leakscan.ScanError("no such network")

    monkeypatch.setattr(leakscan, "docker", docker)
    found = leakscan.network_gateways([("pda_connector", "10.240.74.3"), ("pda_quiet", "10.240.75.18"),
                                       ("pda_gone", "10.240.76.9")])
    assert found == ["10.240.74.1", "10.240.75.17", "10.240.76.1"]
    assert all(a[:2] == ("network", "inspect") for a in asked)


def test_a_reset_from_the_networks_gateway_or_any_unshared_host_fails_it():
    """A refused connection means something at that address answered: reached, except on the two
    addresses the connector shares a network with by design (the gateway's, the sidecar's)."""
    expect = {"gateway": {"10.240.74.2"}, "sidecar": {"10.240.74.14"}, "own": set()}
    for leak in (["this machine", "10.240.74.1", 7401, "refused"],
                 ["this machine", "192.168.65.254", 7402, "refused"],
                 ["DNS beyond Docker's", "8.8.8.8", 53, "refused"]):  # privacy-check: allow (a public resolver, expected unreachable)
        verdict = leakscan.judge(_result(leak), expect)
        assert not verdict["passed"] and verdict["unexpected"] == [{"what": leak[0], "where": f"{leak[1]}:{leak[2]}",
                                                                    "state": "refused"}]
    fine = leakscan.judge(_result(["connector-sidecar on connector", "10.240.74.14", 22, "refused"]), expect)
    assert fine["passed"]


@pytest.mark.parametrize("state", ["error-13", "error-24", "error-105", "error-None"])
def test_an_attempt_that_could_not_be_made_does_not_pass(state):
    """Part I's review: EACCES, EMFILE, ENOBUFS (any errno but no route) counted as unreached."""
    verdict = leakscan.judge(_result(["the internet by address", "9.9.9.9", 443, state]),  # privacy-check: allow (a public resolver, expected unreachable)
                             {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": set()})
    assert not verdict["passed"] and not verdict["unexpected"]
    assert verdict["untested"] == [{"what": "the internet by address", "where": "9.9.9.9:443", "state": state}]  # privacy-check: allow (a public resolver, expected unreachable)
    lines = leakscan.report_lines(verdict, "pda-test")
    assert any(x.startswith("  NOT TESTED") for x in lines) and lines[-1].startswith("FAILED")


def test_a_name_of_the_internet_the_connector_resolves_fails_it():
    """Part I's review: a resolved internet name was only reported. It is a DNS way out."""
    result = _result()
    result["resolved"]["example.com"] = ["192.0.2.80"]
    verdict = leakscan.judge(result, {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": set()})
    assert not verdict["passed"]
    assert verdict["unexpected"][0]["where"] == "example.com" and "DNS" in verdict["unexpected"][0]["what"]
    # The Ark's own names resolving on the connector's network (the gateway's) are only reported.
    assert leakscan.judge(_result(), {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": set()})["passed"]


def _outcome():
    """The probe's own reading of a failed attempt, from its source (the part before the run)."""
    head = leakscan.PROBE.split("# -- the run --")[0]
    space: dict = {}
    exec(compile(head, "leakscan-probe", "exec"), space)  # noqa: S102 - the scan's own probe source
    return space["outcome"]


def test_the_probe_counts_only_a_timeout_or_no_route_as_unreached():
    outcome = _outcome()
    assert outcome("10.240.74.9", ConnectionRefusedError(errno.ECONNREFUSED, "refused")) == "refused"
    assert outcome("10.240.74.9", socket.timeout("timed out")) == "timeout"
    assert outcome("10.240.74.9", OSError(101, "network unreachable")) == "no-route"
    assert outcome("10.240.74.9", OSError(113, "no route to host")) == "no-route"
    assert outcome("2001:db8::1", OSError(97, "address family not supported")) == "no-route"
    assert outcome("2001:db8::1", OSError(99, "cannot assign requested address")) == "no-route"
    for number in (13, 24, 105, 99, 97):                 # EACCES, EMFILE, ENOBUFS; 99 and 97 by IPv4
        assert outcome("10.240.74.9", OSError(number, "x")) == f"error-{number}"


def test_a_networks_first_address_held_by_a_container_is_not_tried_as_this_machine(monkeypatch):
    """The connector network has no address of this machine (DR-49): Docker may give its first
    address to the gateway's container, which is then tried as the gateway, not as this machine."""
    monkeypatch.setattr(leakscan, "bridge", lambda: ([], []))
    monkeypatch.setattr(leakscan, "own_addresses", lambda: [])
    monkeypatch.setattr(leakscan, "network_gateways", lambda names: ["10.240.74.2", "10.240.74.1"])
    probe, _ = leakscan.plan([CONNECTOR, GATEWAY], ())
    machine = {t["host"] for t in probe["tcp"] if t["label"] == "this machine"}
    assert "10.240.74.1" in machine and "10.240.74.2" not in machine
