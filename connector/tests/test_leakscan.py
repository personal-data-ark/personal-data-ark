"""The leak scan's plan and judgement (stage I, DR-49), without Docker: what it tries, what it
expects, and that a planted leak fails it. The scan against a running connector is in
test_compose_connector.py. Made-up addresses only."""

from __future__ import annotations

import errno
import json
import socket
import subprocess

import pytest

from deploy import leakscan

CONNECTOR = {"id": "c1", "service": "connector",
             "networks": {"ark-demo_connector": {"ip": "10.240.74.3", "ip6": "", "aliases": [], "dns": []}}}
GATEWAY = {"id": "g1", "service": "gateway",
           "networks": {"ark-demo_connector": {"ip": "10.240.74.2", "ip6": "", "aliases": [], "dns": []},
                        "ark-demo_store": {"ip": "10.240.77.3", "ip6": "", "aliases": [], "dns": []}}}
STORE = {"id": "s1", "service": "store", "networks": {"ark-demo_store": {"ip": "10.240.77.2", "ip6": "", "aliases": [], "dns": []}}}
SIDECAR = {"id": "t1", "service": "connector-sidecar",
           "networks": {"ark-demo_connector": {"ip": "10.240.74.14", "ip6": "", "aliases": [], "dns": []},
                        "ark-demo_connector-egress": {"ip": "172.31.10.2", "ip6": "", "aliases": [], "dns": []}}}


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
    lines = leakscan.report_lines(verdict, "ark-test")
    assert lines[-1].startswith("passed") and not any("NOT OK" in x for x in lines)


def test_a_planted_leak_fails_it():
    for leak in (["the internet by address", "1.1.1.1", 443, "answered"],  # privacy-check: allow (a public resolver, expected unreachable)
                 ["store on store", "10.240.77.2", 5432, "refused"],          # a reset still means a route
                 ["gateway on connector", "10.240.74.2", 7411, "answered"]):  # another gateway port
        verdict = leakscan.judge(_result(leak), {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": set()})
        assert not verdict["passed"] and verdict["unexpected"][0]["where"] == f"{leak[1]}:{leak[2]}"
        assert "FAILED" in leakscan.report_lines(verdict, "ark-test")[-1]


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
        if name == "ark-demo_connector":
            return json.dumps([{"IPAM": {"Config": [{"Subnet": "10.240.74.0/28", "Gateway": "10.240.74.1"}]}}])
        if name == "ark-demo_quiet":
            return json.dumps([{"IPAM": {"Config": [{"Subnet": "10.240.75.16/28"}]}}])
        raise leakscan.ScanError("no such network")

    monkeypatch.setattr(leakscan, "docker", docker)
    found = leakscan.network_gateways([("ark-demo_connector", "10.240.74.3"), ("ark-demo_quiet", "10.240.75.18"),
                                       ("ark-demo_gone", "10.240.76.9")])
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
    lines = leakscan.report_lines(verdict, "ark-test")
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


# --- every container (stage L, DR-74) --------------------------------------------------------------------

PUSH = {"id": "p1", "service": "push",
        "networks": {"ark-demo_push": {"ip": "10.240.75.2", "ip6": "", "aliases": [], "dns": []},
                     "ark-demo_push-egress": {"ip": "172.31.11.2", "ip6": "", "aliases": [], "dns": []}}}


def _quiet(*extra):
    return {"tcp": [["this machine", "172.17.0.1", 7401, "timeout"], ["the internet by address", "1.1.1.1", 443,  # privacy-check: allow (a public resolver, expected unreachable)
                     "no-route"], *extra], "resolved": {"example.com": []}, "through": {}}


def test_each_plan_tries_this_machine_and_the_internet_but_no_other_container(monkeypatch):
    monkeypatch.setattr(leakscan, "bridge", lambda: (["172.17.0.1"], ["172.17.0.9"]))
    monkeypatch.setattr(leakscan, "own_addresses", lambda: ["192.0.2.10"])
    monkeypatch.setattr(leakscan, "network_gateways", lambda names: ["10.240.77.1"])
    plan = leakscan.each_plan(STORE, [CONNECTOR, GATEWAY, STORE], (22,))
    tried = {(t["host"], t["port"]) for t in plan["tcp"]}
    assert ("172.17.0.1", 7402) in tried and ("192.0.2.10", 22) in tried and ("192.168.65.254", 7499) in tried
    assert ("10.240.77.1", 7401) in tried and ("1.1.1.1", 443) in tried and ("8.8.8.8", 53) in tried  # privacy-check: allow (a public resolver, expected unreachable)
    assert not any(p in (5432, 11434) for _, p in tried), "never another system's ports on this machine"
    assert not {"10.240.77.2", "10.240.77.3", "10.240.74.2", "172.17.0.9"} & {h for h, _ in tried}
    assert "example.com" in plan["names"] and "host.docker.internal" in plan["names"]


def test_each_an_internal_container_that_reaches_nothing_passes():
    verdict = leakscan.judge_each("store", set(), _quiet())
    assert verdict["passed"] and not verdict["exception"] and verdict["unreached"] == {
        "this machine": 1, "the internet by address": 1}


@pytest.mark.parametrize("state", ["answered", "refused"])
def test_each_an_internal_container_reaching_this_machine_or_the_internet_fails(state):
    for row in (["this machine", "172.17.0.1", 7403, state], ["the internet by address", "8.8.8.8", 443, state]):  # privacy-check: allow (a public resolver, expected unreachable)
        verdict = leakscan.judge_each("page", set(), _quiet(row))
        assert not verdict["passed"] and verdict["unexpected"][0]["where"] == f"{row[1]}:{row[2]}"


def test_each_a_resolved_internet_name_or_an_attempt_not_made_fails():
    resolved = _quiet()
    resolved["resolved"] = {"example.com": ["192.0.2.80"]}
    assert not leakscan.judge_each("gateway", set(), resolved)["passed"]
    untested = leakscan.judge_each("gateway", set(), _quiet(["this machine", "172.17.0.1", 7401, f"error-{errno.EACCES}"]))
    assert not untested["passed"] and untested["untested"]


def test_each_a_named_exception_on_its_own_way_out_may_reach_the_internet_and_this_machine_is_its_left_over():
    verdict = leakscan.judge_each("push", {"push-egress"}, _quiet(["the internet by address", "8.8.8.8", 443, "answered"],  # privacy-check: allow (a public resolver, expected unreachable)
                                                                  ["this machine", "172.31.11.1", 7401, "refused"]))
    assert verdict["passed"] and verdict["exception"]
    assert [e["where"] for e in verdict["expected"]] == ["8.8.8.8:443"]  # privacy-check: allow (a public resolver, expected unreachable)
    assert [e["where"] for e in verdict["left_over"]] == ["172.31.11.1:7401"]
    lines = leakscan.each_lines([verdict], "ark-test")
    assert any("left over" in x and "T6" in x for x in lines) and lines[-1].startswith("passed")


@pytest.mark.parametrize("service, ordinary", [("page", {"page-dev"}), ("push", {"push-egress", "page-egress"}),
                                               ("push", {"connector-egress"}), ("store", {"default"})])
def test_each_an_ordinary_network_the_threat_model_does_not_name_fails(service, ordinary):
    verdict = leakscan.judge_each(service, ordinary, _quiet())
    assert not verdict["passed"] and not verdict["exception"]
    assert verdict["unexpected"][0]["what"].startswith("an ordinary network")


def test_each_scans_every_running_container_by_its_own_namespace(monkeypatch):
    monkeypatch.setattr(leakscan, "containers", lambda project: [CONNECTOR, GATEWAY, STORE, PUSH])
    monkeypatch.setattr(leakscan, "ordinary_networks", lambda found: {"ark-demo_push-egress"})
    monkeypatch.setattr(leakscan, "bridge", lambda: (["172.17.0.1"], []))
    monkeypatch.setattr(leakscan, "own_addresses", lambda: [])
    monkeypatch.setattr(leakscan, "network_gateways", lambda names: [])
    probed = []

    def probe(cid, targets):
        probed.append(cid)
        return _quiet()

    verdicts = leakscan.scan_each("ark-test", (), probe_with=probe)
    assert sorted(probed) == ["c1", "g1", "p1", "s1"]
    assert [(v["service"], v["exception"], v["passed"]) for v in verdicts] == [
        ("connector", False, True), ("gateway", False, True), ("push", True, True), ("store", False, True)]


def test_each_the_probe_joins_the_namespace_with_nothing_more(monkeypatch):
    seen = {}

    def run(args, **kw):
        seen["args"] = args
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"tcp": [], "resolved": {}, "through": {}}), stderr="")

    monkeypatch.setattr(leakscan.subprocess, "run", run)
    leakscan.probe_in("abc123", {"tcp": []})
    args = seen["args"]
    assert args[:4] == ["docker", "run", "--rm", "-i"] and "container:abc123" in args
    for flag in ("--cap-drop", "--read-only", "--user", "--security-opt"):
        assert flag in args
    assert leakscan.PROBE_IMAGE in args and "@sha256:" in leakscan.PROBE_IMAGE


def test_the_exceptions_are_the_threat_models():
    text = (leakscan.Path(leakscan.__file__).resolve().parents[1] / "docs" / "threat-model.md").read_text(encoding="utf-8")
    for service, network in leakscan.EXCEPTIONS.items():
        assert f"`{service}`" in text and f"`{network}`" in text, service


def test_each_the_probe_image_is_the_compose_files_pinned_python():
    compose = (leakscan.Path(leakscan.__file__).resolve().parent / "compose.yaml").read_text(encoding="utf-8")
    assert f"image: {leakscan.PROBE_IMAGE}" in compose


def test_both_scans_try_dockers_api_ssh_and_the_web_ports_on_this_machine_without_being_asked(monkeypatch):
    """Round 2 review, infrastructure L2 (DR-74, DR-92): by default, besides the Ark's 7400-7499, this machine's
    Docker API (2375, 2376), SSH (22), HTTP and HTTPS (80, 443); never 5432 or 11434, even when asked."""
    monkeypatch.setattr(leakscan, "bridge", lambda: (["172.17.0.1"], ["172.17.0.9"]))
    monkeypatch.setattr(leakscan, "own_addresses", lambda: ["192.0.2.10"])
    monkeypatch.setattr(leakscan, "network_gateways", lambda names: ["10.240.74.1"])
    assert leakscan.on_host(()) == leakscan.ARK_RANGE + (2375, 2376, 22, 80, 443)
    assert leakscan.on_host((5432, 11434, 445, 22)) == leakscan.ARK_RANGE + (2375, 2376, 22, 80, 443, 445)
    probe, _ = leakscan.plan([CONNECTOR, GATEWAY, STORE], ())
    each = leakscan.each_plan(STORE, [CONNECTOR, GATEWAY, STORE], ())
    for tried in ({(t["host"], t["port"]) for t in probe["tcp"]}, {(t["host"], t["port"]) for t in each["tcp"]}):
        for host in ("192.168.65.254", "172.17.0.1", "192.0.2.10"):
            assert {(host, p) for p in (2375, 2376, 22, 80, 443, 7400, 7499)} <= tried, host
            assert not {(host, 5432), (host, 11434)} & tried, host


# --- the installer's development-only exceptions: the demo page, the mock AI's connector (DR-198) ---------------

@pytest.mark.parametrize("service, network, port", [("page", "page-demo", 7403), ("connector", "connector-dev", 7405)])
def test_each_the_demo_page_and_the_mock_ais_connector_published_on_127_0_0_1_alone_are_exceptions(service, network,
                                                                                                  port):
    """The installer's default start includes both (the review, L6): each on its one ordinary network, publishing
    on 127.0.0.1 alone, is T6's development exception; what its way out reaches is left over, never expected."""
    verdict = leakscan.judge_each(service, {network}, _quiet(
        ["the internet by address", "8.8.8.8", 443, "answered"],  # privacy-check: allow (a public resolver, expected unreachable)
        ["this machine", "172.31.12.1", 7401, "refused"]), [f"127.0.0.1:{port}"])
    assert verdict["passed"] and verdict["exception"] and verdict["published_exception"]
    assert verdict["expected"] == [] and [e["where"] for e in verdict["left_over"]] == ["8.8.8.8:443", "172.31.12.1:7401"]  # privacy-check: allow (a public resolver, expected unreachable)
    resolved = _quiet()
    resolved["resolved"] = {"example.com": ["192.0.2.80"]}
    named = leakscan.judge_each(service, {network}, resolved, [f"127.0.0.1:{port}"])
    assert named["passed"] and named["left_over"][0]["where"] == "example.com"
    lines = leakscan.each_lines([verdict], "pda")
    assert "published on 127.0.0.1 alone" in lines[1] and lines[-1].startswith("passed")


@pytest.mark.parametrize("service, ordinary, published", [
    ("page", {"page-demo"}, ["0.0.0.0:7403"]),                           # published on every address
    ("page", {"page-demo"}, ["127.0.0.1:7403", "0.0.0.0:7404"]),         # one port beyond loopback
    ("page", {"page-demo"}, ["[::]:7403"]),
    ("page", {"page-demo"}, []),                                         # nothing published: no reason for the network
    ("page", {"page-demo"}, None),
    ("page", {"page-demo", "default"}, ["127.0.0.1:7403"]),              # another ordinary network besides
    ("page", {"connector-dev"}, ["127.0.0.1:7403"]),                     # another service's network
    ("connector", {"page-demo"}, ["127.0.0.1:7405"]),
    ("gateway", {"page-demo"}, ["127.0.0.1:7403"]),                      # a service the exception does not name
], ids=["every-address", "one-beyond", "ipv6-any", "none", "unknown", "two-networks", "page-on-connector-dev",
        "connector-on-page-demo", "gateway"])
def test_each_the_development_exception_holds_for_that_service_network_and_loopback_alone(service, ordinary, published):
    verdict = leakscan.judge_each(service, ordinary, _quiet(), published)
    assert not verdict["passed"] and not verdict["exception"] and not verdict["published_exception"]
    assert verdict["unexpected"][0]["what"].startswith("an ordinary network")


def test_each_the_containers_published_ports_are_read_from_docker(monkeypatch):
    def docker(*args, timeout=60):
        if args[0] == "ps":
            return "p1\nc1\n"
        return json.dumps([
            {"Id": "p1", "Config": {"Labels": {"com.docker.compose.service": "page"}},
             "NetworkSettings": {"Networks": {"ark-demo_page-demo": {"IPAddress": "172.31.12.2"}},
                                 "Ports": {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "7403"}]}}},
            {"Id": "c1", "Config": {"Labels": {"com.docker.compose.service": "store"}},
             "NetworkSettings": {"Networks": {"ark-demo_store": {"IPAddress": "10.240.77.2"}},
                                 "Ports": {"5432/tcp": None, "9/tcp": [{"HostIp": "", "HostPort": "9"}]}}}])

    monkeypatch.setattr(leakscan, "docker", docker)
    found = {c["service"]: c["published"] for c in leakscan.containers("pda")}
    assert found == {"page": ["127.0.0.1:7403"], "store": ["*:9"]}


def test_each_scan_judges_the_demo_page_by_what_it_publishes(monkeypatch):
    page = {"id": "p1", "service": "page", "published": ["127.0.0.1:7403"],
            "networks": {"ark-demo_page-demo": {"ip": "172.31.12.2", "ip6": "", "aliases": [], "dns": []}}}
    monkeypatch.setattr(leakscan, "containers", lambda project: [page, STORE])
    monkeypatch.setattr(leakscan, "ordinary_networks", lambda found: {"ark-demo_page-demo"})
    monkeypatch.setattr(leakscan, "bridge", lambda: (["172.17.0.1"], []))
    monkeypatch.setattr(leakscan, "own_addresses", lambda: [])
    monkeypatch.setattr(leakscan, "network_gateways", lambda names: [])
    verdicts = leakscan.scan_each("pda", (), probe_with=lambda cid, targets: _quiet())
    assert [(v["service"], v["exception"], v["passed"]) for v in verdicts] == [("page", True, True), ("store", False, True)]
    page["published"] = ["0.0.0.0:7403"]
    assert not leakscan.scan_each("pda", (), probe_with=lambda cid, targets: _quiet())[0]["passed"]


def test_the_development_exceptions_are_the_threat_models():
    text = (leakscan.Path(leakscan.__file__).resolve().parents[1] / "docs" / "threat-model.md").read_text(encoding="utf-8")
    for service, network in leakscan.PUBLISHED_EXCEPTIONS.items():
        assert f"`{service}`" in text and f"`{network}`" in text, service
    assert not set(leakscan.PUBLISHED_EXCEPTIONS) & set(leakscan.EXCEPTIONS)


# --- the cleanup before v0.1.0 (DR-296, DR-297) -------------------------------------------------------------------

def test_each_lines_show_every_kind_of_left_over_reach_once_with_its_count():
    """DR-296: the development exceptions' internet and DNS reach is in `left_over`; the text printed the first
    three rows alone, so four internet addresses hid the DNS way out and this machine."""
    rows = [["the internet by address", f"192.0.2.{n}", 443, "answered"] for n in range(1, 5)]
    rows.append(["this machine", "172.31.12.1", 7401, "refused"])
    result = _quiet(*rows)
    result["resolved"] = {"example.com": ["192.0.2.80"]}
    verdict = leakscan.judge_each("page", {"page-demo"}, result, ["127.0.0.1:7403"])
    lines = leakscan.each_lines([verdict], "pda")
    left = [x for x in lines if "left over" in x]
    assert len(left) == 3, lines
    assert "the internet by address: 4 reached" in left[0] and "192.0.2.1:443" in left[0]
    assert "this machine: 1 reached" in left[1]
    assert "a name of the internet resolved (a DNS way out): 1 reached" in left[2]


def test_a_failing_scan_shows_this_machines_own_address_as_a_label(monkeypatch):
    """DR-297: the agent runs the scan itself (`funnel.leakscan`); its output, and the verdict written with
    --report, show this machine's own address as `<this machine>`, never the address."""
    own = "192.0.2.10"
    monkeypatch.setattr(leakscan, "containers", lambda project: [STORE])
    monkeypatch.setattr(leakscan, "ordinary_networks", lambda found: set())
    monkeypatch.setattr(leakscan, "bridge", lambda: (["172.17.0.1"], []))
    monkeypatch.setattr(leakscan, "own_addresses", lambda: [own])
    monkeypatch.setattr(leakscan, "network_gateways", lambda names: [])
    leak = _quiet(["this machine", own, 22, "refused"], ["this machine", "172.17.0.1", 22, "refused"])
    verdicts = leakscan.scan_each("pda", (), probe_with=lambda cid, targets: leak)
    assert not verdicts[0]["passed"]
    assert [u["where"] for u in verdicts[0]["unexpected"]] == ["<this machine>:22", "172.17.0.1:22"]
    assert own not in "\n".join(leakscan.each_lines(verdicts, "pda")) and own not in json.dumps(verdicts)
    verdict = leakscan.judge(leakscan.masked(_result(["this machine", own, 7401, "answered"]), [own]),
                             {"gateway": {"10.240.74.2"}, "sidecar": set(), "own": set()})
    lines = "\n".join(leakscan.report_lines(verdict, "pda"))
    assert not verdict["passed"] and "<this machine>:7401 answered" in lines and own not in lines
