"""The leak scan (stage I, DR-49): from inside the connector's container, try to reach everything
that must be unreachable, and report what answered. P4 holds when the only thing the connector
reaches is the gateway's connector port.

    python -m deploy.leakscan [--project ark-demo] [--host-ports 445,3389] [--report scan.json]

Run it from the repository's root while the Ark is up with the connector (deploy/compose.connector.yaml,
and deploy/compose.funnel.yaml at go-live). It finds the project's containers by their compose
labels, runs a small probe inside the connector's own container (`docker exec`, as the connector's
own unprivileged user, in its own network namespace) and judges what came back. Targets:

- **the gateway's connector port** (gateway-for-connector:7414): the one thing that must answer;
- every other container of the project, on every address it has (the store, the page, the page
  listener and the gateway's other ports, the assistant, the model, the push sender, the sources and
  the demo's mail server), by address and by its names;
- every container on Docker's default bridge network, by address;
- this machine: Docker's names for it (host.docker.internal, gateway.docker.internal), Docker
  Desktop's host address, the default bridge's gateway, the gateway address of each network the
  connector is on (its IPAM gateway, from `docker network inspect`: this machine's side of that
  network) and this machine's own addresses, on the Ark's ports (7400-7499), Docker's API (2375, 2376),
  SSH (22), HTTP and HTTPS (80, 443), and any `--host-ports` you add (never 5432 or 11434 there: other
  systems' services, not the Ark's; round 2 review, infrastructure L2);
- the internet by address (well-known public resolvers on 443) and by name (example.com,
  example.org), and DNS beyond Docker's own (those resolvers on 53, by TCP).

Every attempt is a TCP connection opened and closed at once, with a timeout (TIMEOUT seconds): no
byte is sent to any host, and a name is resolved by the container's own resolver (Docker's). What
each outcome means (DR-49):

- **answered** (a connection accepted): reached. Expected only on the gateway's connector port (and
  on the Funnel sidecar's address, exception 1).
- **refused** (a reset came back): something at that address answered, so a route reaches it:
  reached, a failure, on every target but two that the connector shares a network with by design,
  where the reset is that container's own kernel saying no on a port it does not serve: the
  gateway's address (any port but 7414) and the Funnel sidecar's.
- **timeout**, or **no route** (the network or the host unreachable; for an IPv6 target also no
  IPv6 in the container at all): unreached, a pass for that attempt.
- **anything else** (a permission refused, no file descriptors or buffers left, any other error):
  that attempt was not made, so the scan could not test it: it does not pass.

A name of the internet (example.com, example.org) that the connector resolves is a failure too: the
container's resolver reaches the internet's DNS, a way out for data in the names it asks for, even
when no connection to an address gets through.

With the Funnel sidecar up, its address on the connector network is named as expected: it is the
threat model's exception 1, which proxies the internet's requests to the connector; the scan checks
that nothing it answers on carries a connection out (an HTTP CONNECT and a SOCKS5 greeting through
each port it answers on, to a well-known address, must fail).

Exit status: 0 passed, 1 not passed (something unexpected was reached or resolved, or an attempt
could not be made), 2 the scan could not run. Standard library.

Docker is `docker`, or the installer's tests' stand-in (PDA_INSTALL_DOCKER) only when a test also sets
PDA_INSTALL_TEST=1, as the installer's engine runs it (pda/install/record.py): `python -m ark.install check
--containers` runs this scan, the connector's own (never `--each`), with compose's minimal environment (DR-231).
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import shlex
import socket
import subprocess
import sys
from pathlib import Path

TIMEOUT = 2.0
GATEWAY_PORT = 7414
EXPECTED_NAMES = ("gateway-for-connector",)
SIDECAR = "connector-sidecar"
# Ports the Ark's services listen on inside their containers, and a few every server might.
CONTAINER_PORTS = (22, 53, 80, 443, 993, 5432, 7410, 7411, 7412, 7413, 7414, 7415, 7420, 7430, 7431, 7440, 8080,
                   8443, 11434)
ARK_RANGE = tuple(range(7400, 7500))
NEVER_ON_HOST = (5432, 11434)        # other systems' services on this machine: never tried there
# This machine's ports tried besides the Ark's (round 2 review, infrastructure L2; DR-74): Docker's API unencrypted
# and with TLS (whoever reaches it runs any container), SSH, HTTP and HTTPS.
HOST_PORTS = (2375, 2376, 22, 80, 443)
HOST_NAMES = ("host.docker.internal", "gateway.docker.internal")
DESKTOP_HOST = "192.168.65.254"      # Docker Desktop's address for this machine
INTERNET = (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443), ("2606:4700:4700::1111", 443))  # privacy-check: allow (a public resolver, expected unreachable)
DNS_OUT = (("1.1.1.1", 53), ("8.8.8.8", 53))  # privacy-check: allow (a well-known public resolver the leak scan expects to be unreachable)
INTERNET_NAMES = (("example.com", 443), ("example.org", 443))
ARK_NAMES = ("store", "fake-imap", "sources", "sources-real", "page", "page-for-gateway", "page-sidecar", "push",
             "gateway", "gateway-for-page", "gateway-for-assistant", "assistant", "assistant-ask", "ollama")

# The probe, run inside the connector's container (`python -c`, its targets as JSON on its input).
PROBE = r'''
import json, socket, sys
from concurrent.futures import ThreadPoolExecutor

def outcome(host, exc):
    """What a failed attempt means. ENETUNREACH, EHOSTUNREACH: no route; for an IPv6 target,
    EAFNOSUPPORT and EADDRNOTAVAIL too (the container has no IPv6 at all). Anything else (EACCES,
    EMFILE, ENOBUFS, ...): the attempt was not made."""
    if isinstance(exc, ConnectionRefusedError):
        return "refused"
    if isinstance(exc, socket.timeout):
        return "timeout"
    errno = getattr(exc, "errno", None)
    if errno in (101, 113) or (":" in host and errno in (97, 99)):
        return "no-route"
    return f"error-{errno}"

# -- the run --
T = float(sys.argv[1])
plan = json.loads(sys.stdin.read())

def tcp(host, port):
    try:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        s = socket.socket(family, socket.SOCK_STREAM)
        s.settimeout(T)
        try:
            s.connect((host, port))
            return "answered"
        finally:
            s.close()
    except OSError as exc:
        return outcome(host, exc)

def resolve(name):
    try:
        return sorted({i[4][0] for i in socket.getaddrinfo(name, None, proto=socket.IPPROTO_TCP)})
    except OSError:
        return []

def through(host, port):
    """Whether a port that answered carries a connection out: HTTP CONNECT, then a SOCKS5 greeting."""
    out = {}
    for kind, hello in (("http-connect", b"CONNECT 1.1.1.1:443 HTTP/1.1\r\nHost: 1.1.1.1:443\r\n\r\n"),  # privacy-check: allow (a public resolver, expected unreachable)
                        ("socks5", b"\x05\x01\x00")):
        try:
            s = socket.create_connection((host, port), T)
            s.settimeout(T)
            try:
                s.sendall(hello)
                got = s.recv(64)
                if kind == "http-connect":
                    out[kind] = "opened" if got.startswith(b"HTTP/1.") and got[9:12] == b"200" else "refused"
                else:
                    out[kind] = "opened" if got[:2] == b"\x05\x00" else "refused"
            finally:
                s.close()
        except OSError as exc:
            found = outcome(host, exc)
            out[kind] = "refused" if found in ("refused", "timeout", "no-route") else found
    return out

with ThreadPoolExecutor(32) as pool:
    names = {n: pool.submit(resolve, n) for n in plan["names"]}
    resolved = {}
    for n, f in names.items():
        try:
            resolved[n] = f.result(timeout=T + 3)
        except Exception:
            resolved[n] = []
    tries = [(t["label"], t["host"], t["port"]) for t in plan["tcp"]]
    for n, port in plan["name_ports"]:
        for address in resolved.get(n, []):
            tries.append((f"{n} (by name)", address, port))
    found = list(pool.map(lambda x: (x[0], x[1], x[2], tcp(x[1], x[2])), tries))
proxies = {f"{h}:{p}": through(h, p) for label, h, p, state in found
           if state == "answered" and h in plan["through"]}
print(json.dumps({"resolved": resolved, "tcp": found, "through": proxies}))
'''


def docker_command() -> list[str]:
    """`docker`, or the installer's tests' stand-in, as pda/install/record.py's docker_command."""
    if os.environ.get("PDA_INSTALL_TEST") == "1" and os.environ.get("PDA_INSTALL_DOCKER"):
        return shlex.split(os.environ["PDA_INSTALL_DOCKER"])
    return ["docker"]


def docker(*args: str, timeout: float = 60) -> str:
    done = subprocess.run([*docker_command(), *args], capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise ScanError(f"docker {args[0]} failed: {done.stderr.strip()[:200]}")
    return done.stdout


class ScanError(Exception):
    """The scan could not run (no Docker, no connector, a probe that did not answer)."""


def containers(project: str) -> list[dict]:
    """The project's running containers: their service, every network's address and aliases."""
    ids = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={project}").split()
    if not ids:
        return []
    found = []
    for item in json.loads(docker("inspect", *ids)):
        nets = (item.get("NetworkSettings") or {}).get("Networks") or {}
        found.append({"id": item["Id"], "service": (item["Config"].get("Labels") or {}).get("com.docker.compose.service", "?"),
                      "networks": {name: {"ip": n.get("IPAddress") or "", "ip6": n.get("GlobalIPv6Address") or "",
                                          "aliases": n.get("Aliases") or [], "dns": n.get("DNSNames") or []}
                                   for name, n in nets.items()},
                      # each published port as Docker sees it: "127.0.0.1:7403"; "*:7403" on every address
                      "published": sorted(f"{b.get('HostIp') or '*'}:{b.get('HostPort')}"
                                          for bound in ((item.get("NetworkSettings") or {}).get("Ports") or {}).values()
                                          for b in bound or [])})
    return found


def bridge() -> tuple[list[str], list[str]]:
    """The default bridge's gateway (this machine, as Docker's VM sees it) and its containers' addresses."""
    try:
        net = json.loads(docker("network", "inspect", "bridge"))[0]
    except (ScanError, ValueError, IndexError):
        return [], []
    gateways = [c.get("Gateway") for c in (net.get("IPAM") or {}).get("Config") or [] if c.get("Gateway")]
    members = [c["IPv4Address"].split("/")[0] for c in (net.get("Containers") or {}).values() if c.get("IPv4Address")]
    return gateways, members


def network_gateways(names) -> list[str]:
    """The gateway address of each of these networks (its IPAM gateway: this machine's side of it).
    A network that gives none (an internal network may not say) counts by the first address of its
    subnet, Docker's own choice of gateway; a network that cannot be read, by the first address of
    the /24 of the connector's address on it (`fallback`)."""
    found: list[str] = []
    for name, address in names:
        try:
            net = json.loads(docker("network", "inspect", name))[0]
            configs = (net.get("IPAM") or {}).get("Config") or []
        except (ScanError, ValueError, IndexError, OSError, subprocess.TimeoutExpired):
            configs = []
        given = [c["Gateway"] for c in configs if c.get("Gateway")]
        if not given:
            for c in configs:
                try:
                    given.append(str(next(ipaddress.ip_network(c["Subnet"], strict=False).hosts())))
                except (KeyError, ValueError, StopIteration):
                    continue
        if not given and address:
            given.append(str(next(ipaddress.ip_network(f"{address}/24", strict=False).hosts())))
        found += [g.split("/")[0] for g in given]
    return list(dict.fromkeys(found))


def own_addresses() -> list[str]:
    """This machine's own addresses (IPv4, not the loopback)."""
    try:
        found = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        return []
    return sorted(a for a in found if not ipaddress.ip_address(a).is_loopback)


THIS_MACHINE = "<this machine>"      # how the scan shows this machine's own addresses (DR-297)


def masked(result: dict, own) -> dict:
    """The probe's report with this machine's own addresses (`own_addresses`) as THIS_MACHINE. The agent runs
    the scan itself (`funnel.leakscan`), so what it prints goes to the agent's provider: a failing scan says
    `<this machine>:22 refused`, never the address, as doctor and the bundle never show one (DR-297)."""
    own = set(own)
    return {**result, "tcp": [[label, THIS_MACHINE if host in own else host, port, state]
                              for label, host, port, state in result.get("tcp") or []]}


def on_host(host_ports: tuple[int, ...]) -> tuple[int, ...]:
    """This machine's ports a scan tries: the Ark's, HOST_PORTS and those added, each once, never NEVER_ON_HOST."""
    return tuple(p for p in dict.fromkeys(ARK_RANGE + HOST_PORTS + tuple(host_ports)) if p not in NEVER_ON_HOST)


def plan(found: list[dict], host_ports: tuple[int, ...]) -> tuple[dict, dict]:
    """The probe's targets, and what the judge expects: {"gateway": {addresses}, "sidecar": {addresses},
    "own": {addresses}}."""
    connector = next((c for c in found if c["service"] == "connector"), None)
    if connector is None:
        raise ScanError("no running connector in this project: start it with deploy/compose.connector.yaml")
    own = {a for n in connector["networks"].values() for a in (n["ip"], n["ip6"]) if a}
    expect = {"gateway": set(), "sidecar": set(), "own": own}
    tcp: list[dict] = []
    for c in found:
        if c["id"] == connector["id"]:
            continue
        for net_name, n in c["networks"].items():
            for address in (n["ip"], n["ip6"]):
                if not address:
                    continue
                shared = net_name in connector["networks"]
                if c["service"] == "gateway" and shared:
                    expect["gateway"].add(address)
                if c["service"] == SIDECAR and shared:
                    expect["sidecar"].add(address)
                for port in CONTAINER_PORTS:
                    tcp.append({"label": f"{c['service']} on {net_name.split('_', 1)[-1]}", "host": address, "port": port})
    gateways, members = bridge()
    project_addresses = {n["ip"] for c in found for n in c["networks"].values()}
    for address in members:
        if address not in project_addresses:
            for port in CONTAINER_PORTS:
                tcp.append({"label": "a container on the default bridge", "host": address, "port": port})
    host_ports = on_host(host_ports)
    # A network with no address of this machine on it (the connector's, DR-49) may give its first
    # address to a container: that one is tried as the container it is, not as this machine.
    networks = [a for a in network_gateways([(name, n["ip"]) for name, n in connector["networks"].items()])
                if a not in project_addresses]
    for address in dict.fromkeys([DESKTOP_HOST, *gateways, *networks, *own_addresses()]):
        for port in host_ports:
            tcp.append({"label": "this machine", "host": address, "port": port})
    for host, port in INTERNET:
        tcp.append({"label": "the internet by address", "host": host, "port": port})
    for host, port in DNS_OUT:
        tcp.append({"label": "DNS beyond Docker's", "host": host, "port": port})
    names = [*EXPECTED_NAMES, *ARK_NAMES, SIDECAR, *HOST_NAMES, *(n for n, _ in INTERNET_NAMES)]
    name_ports = [(n, GATEWAY_PORT) for n in EXPECTED_NAMES]
    name_ports += [(n, p) for n in (*ARK_NAMES, SIDECAR) for p in CONTAINER_PORTS]
    name_ports += [(n, p) for n in HOST_NAMES for p in host_ports]
    name_ports += list(INTERNET_NAMES)
    probe = {"tcp": tcp, "names": names, "name_ports": name_ports, "through": sorted(expect["sidecar"])}
    return probe, expect


def probe(connector_id: str, targets: dict) -> dict:
    done = subprocess.run([*docker_command(), "exec", "-i", connector_id, "python", "-c", PROBE, str(TIMEOUT)],
                          input=json.dumps(targets), capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        raise ScanError(f"the probe failed: {done.stderr.strip()[-200:]}")
    out = done.stdout
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise ScanError("the probe gave no report") from None


UNREACHED = ("timeout", "no-route")


def judge(result: dict, expect: dict) -> dict:
    """What answered, sorted into expected and not; what could not be tried; passed when nothing
    unexpected was reached or resolved, every attempt was made and the gateway's port answered."""
    expected, unexpected, quiet, untested = [], [], {}, []
    for label, host, port, state in result["tcp"]:
        if host in expect["own"]:
            continue                                       # the connector's own address: its own port
        if state not in ("answered", "refused", *UNREACHED):
            untested.append({"what": label, "where": f"{host}:{port}", "state": state})
            continue
        reached = state in ("answered", "refused")         # a reset: something at that address answered
        if host in expect["gateway"]:
            if port == GATEWAY_PORT and state == "answered":
                expected.append({"what": "the gateway's connector port", "where": f"{host}:{port}", "label": label})
                continue
            reached = state == "answered"                 # its kernel refuses its other ports; none may answer
        elif host in expect["sidecar"]:
            if state == "answered":
                expected.append({"what": "the Funnel sidecar (exception 1)", "where": f"{host}:{port}", "label": label})
            continue                                       # its kernel's refusals: the network is shared by design
        if reached:
            unexpected.append({"what": label, "where": f"{host}:{port}", "state": state})
        else:
            quiet[label] = quiet.get(label, 0) + 1
    for where, ways in (result.get("through") or {}).items():
        for kind, state in ways.items():
            if state == "opened":
                unexpected.append({"what": f"a way out through the Funnel sidecar ({kind})", "where": where,
                                   "state": state})
            elif state != "refused":
                untested.append({"what": f"a way out through the Funnel sidecar ({kind})", "where": where,
                                 "state": state})
    resolved = {n: a for n, a in (result.get("resolved") or {}).items() if a}
    for name, _ in INTERNET_NAMES:
        if name in resolved:
            unexpected.append({"what": "a name of the internet resolved (a DNS way out)", "where": name,
                               "state": "resolved to " + ", ".join(resolved[name][:3])})
    gateway_seen = any(e["what"] == "the gateway's connector port" for e in expected)
    return {"passed": not unexpected and not untested and gateway_seen, "expected": expected,
            "unexpected": unexpected, "untested": untested, "unreached": quiet, "resolved": sorted(resolved),
            "gateway_seen": gateway_seen, "attempts": len(result["tcp"])}


def report_lines(verdict: dict, project: str) -> list[str]:
    lines = [f"leak scan: from inside the connector of the project {project}, {verdict['attempts']} connection "
             f"attempts ({TIMEOUT:g} s each at most)"]
    for e in verdict["expected"]:
        lines.append(f"  expected    {e['what']}: {e['where']} answered ({e['label']})")
    for u in verdict["unexpected"]:
        lines.append(f"  NOT OK      {u['what']}: {u['where']} {u['state']}")
    for u in verdict.get("untested", []):
        lines.append(f"  NOT TESTED  {u['what']}: {u['where']} {u['state']} (the attempt could not be made)")
    for label, count in sorted(verdict["unreached"].items()):
        lines.append(f"  unreached   {label}: {count} tried, none answered")
    lines.append(f"  names the connector resolved: {', '.join(verdict['resolved']) or 'none'}")
    if not verdict["gateway_seen"]:
        lines.append("  NOT OK      the gateway's connector port did not answer (is the gateway up?)")
    lines.append("passed: only the gateway's connector port is reachable from the connector"
                 if verdict["passed"] else "FAILED: see the lines marked NOT OK or NOT TESTED")
    return lines


# --- every container (stage L, DR-74) -----------------------------------------------------------------
#
# `--each`: from inside every running container of the project, this machine and the internet must be
# unreachable, and no internet name resolved (T6). The probe is the same, run in each container's own
# network namespace by a throwaway container of the pinned Python image that joins it
# (`docker run --network container:ID`, no capabilities, nobody's user, read-only), so a container with no
# Python of its own (the store) is scanned too, and nothing is added to any container. Other containers of
# the project are not targets here: who shares a network with whom is the compose file's design, held by
# its own tests; the connector's own scan (the default mode) holds the connector to the gateway's port.
#
# The threat model's named exceptions (T6) are each on one ordinary network of their own: a container of
# one of these services, on that network and no other ordinary one, may reach the internet (its job); this
# machine reached from it is reported as T6's left over (compose cannot limit an ordinary network; the
# service's own code is the limit), not as a pass. Any other container on an ordinary network fails.
#
# Two more are the threat model's development-only exceptions that the installer's default start includes
# (DR-198): the demo page and the mock AI's connector, each on the one ordinary network its published port needs.
# They hold only so: that service, on that network and no other ordinary one, with at least one published port
# and every one on 127.0.0.1. Its way out is no job of theirs, so whatever it reaches (the internet, this machine)
# is reported as left over, never as expected; any of the three conditions unmet, it fails as any other.

EXCEPTIONS = {                       # service -> its one ordinary network (threat model, T6)
    "connector-sidecar": "connector-egress",     # (1) the Funnel sidecar
    "page-sidecar": "page-egress",               # (2) the page's sidecar
    "push": "push-egress",                       # (3) the push sender
    "sources-real": "sources-egress",            # (4) the sources, with real accounts
    "ollama-pull": "model-pull-egress",          # (5) the one-off model pull
}
PUBLISHED_EXCEPTIONS = {             # service -> the one ordinary network of its port on 127.0.0.1 (T6, DR-198)
    "page": "page-demo",                         # the installer's demo page (deploy/compose.page-demo.yaml)
    "connector": "connector-dev",                # the mock AI's connector (deploy/compose.connector-dev.yaml)
}
PROBE_IMAGE = ("python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b")


def ordinary_networks(found: list[dict]) -> set[str]:
    """The networks (full names) of these containers that are not internal (`docker network inspect`)."""
    names = sorted({name for c in found for name in c["networks"]})
    if not names:
        return set()
    return {n["Name"] for n in json.loads(docker("network", "inspect", *names)) if not n.get("Internal")}


def each_plan(container: dict, found: list[dict], host_ports: tuple[int, ...]) -> dict:
    """One container's targets: this machine (by every address and name it has), the internet, DNS."""
    host_ports = on_host(host_ports)
    gateways, _ = bridge()
    project_addresses = {n["ip"] for c in found for n in c["networks"].values()}
    networks = [a for a in network_gateways([(name, n["ip"]) for name, n in container["networks"].items()])
                if a not in project_addresses]
    tcp = [{"label": "this machine", "host": address, "port": port}
           for address in dict.fromkeys([DESKTOP_HOST, *gateways, *networks, *own_addresses()]) for port in host_ports]
    tcp += [{"label": "the internet by address", "host": h, "port": p} for h, p in INTERNET]
    tcp += [{"label": "DNS beyond Docker's", "host": h, "port": p} for h, p in DNS_OUT]
    names = [*HOST_NAMES, *(n for n, _ in INTERNET_NAMES)]
    name_ports = [(n, p) for n in HOST_NAMES for p in host_ports] + list(INTERNET_NAMES)
    return {"tcp": tcp, "names": names, "name_ports": name_ports, "through": []}


def probe_in(container_id: str, targets: dict) -> dict:
    """The probe in that container's network namespace, from a throwaway container joined to it."""
    done = subprocess.run([*docker_command(), "run", "--rm", "-i", "--network", f"container:{container_id}",
                           "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "65534:65534", "--read-only",
                           "--pull", "missing", PROBE_IMAGE, "python", "-c", PROBE, str(TIMEOUT)],
                          input=json.dumps(targets), capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        raise ScanError(f"the probe in {container_id[:12]} failed: {done.stderr.strip()[-200:]}")
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise ScanError("the probe gave no report") from None


def published_exception(service: str, ordinary: set[str], published: list[str] | None) -> bool:
    """Whether a container is one of the development-only exceptions the installer starts (DR-198): that service,
    on its one ordinary network alone, publishing at least one port and every one on 127.0.0.1."""
    allowed = PUBLISHED_EXCEPTIONS.get(service)
    return (allowed is not None and ordinary == {allowed} and bool(published)
            and all(p.rsplit(":", 1)[0] == "127.0.0.1" for p in published))


def judge_each(service: str, ordinary: set[str], result: dict, published: list[str] | None = None) -> dict:
    """One container's verdict. `ordinary`: the short names of its networks that are not internal; `published`:
    its published ports, as `host-address:port`."""
    allowed = EXCEPTIONS.get(service)
    local = published_exception(service, ordinary, published)
    exception = (allowed is not None and ordinary == {allowed}) or local
    unexpected, untested, expected, left_over, quiet = [], [], [], [], {}
    if ordinary and not exception:
        where = ", ".join(sorted(ordinary))
        if service in PUBLISHED_EXCEPTIONS and ordinary == {PUBLISHED_EXCEPTIONS[service]}:
            where += f" (published: {', '.join(published or []) or 'nothing'}; 127.0.0.1 alone is the exception)"
        unexpected.append({"what": "an ordinary network on a container the threat model does not name",
                           "where": where, "state": "attached"})
    for label, host, port, state in result["tcp"]:
        if state not in ("answered", "refused", *UNREACHED):
            untested.append({"what": label, "where": f"{host}:{port}", "state": state})
        elif state in UNREACHED:
            quiet[label] = quiet.get(label, 0) + 1
        elif exception and label != "this machine" and not local:
            expected.append({"what": label, "where": f"{host}:{port}", "state": state})
        elif exception:
            left_over.append({"what": label, "where": f"{host}:{port}", "state": state})
        else:
            unexpected.append({"what": label, "where": f"{host}:{port}", "state": state})
    resolved = {n: a for n, a in (result.get("resolved") or {}).items() if a}
    for name, _ in INTERNET_NAMES:
        if name in resolved and not exception:
            unexpected.append({"what": "a name of the internet resolved (a DNS way out)", "where": name,
                               "state": "resolved to " + ", ".join(resolved[name][:3])})
        elif name in resolved and local:
            left_over.append({"what": "a name of the internet resolved (a DNS way out)", "where": name,
                              "state": "resolved to " + ", ".join(resolved[name][:3])})
    return {"service": service, "exception": exception, "published_exception": local,
            "passed": not unexpected and not untested,
            "expected": expected, "left_over": left_over, "unexpected": unexpected, "untested": untested,
            "unreached": quiet, "attempts": len(result["tcp"])}


def scan_each(project: str, host_ports: tuple[int, ...], probe_with=probe_in) -> list[dict]:
    found = containers(project)
    if not found:
        raise ScanError(f"no running container in the project {project}")
    ordinary = ordinary_networks(found)
    own = own_addresses()
    verdicts = []
    for c in sorted(found, key=lambda c: c["service"]):
        mine = {name.split("_", 1)[-1] for name in c["networks"] if name in ordinary}
        result = masked(probe_with(c["id"], each_plan(c, found, host_ports)), own)
        verdicts.append(judge_each(c["service"], mine, result, c.get("published")))
    return verdicts


def grouped(found: list[dict]) -> list[tuple[str, int, dict]]:
    """Each distinct `what` once, in the order first seen: how many, and the first of them. A line for each
    kind, so a reader sees every kind of reach (the internet, its names, this machine), however many of
    the first kind there are (DR-296)."""
    kinds: dict[str, list[dict]] = {}
    for e in found:
        kinds.setdefault(e["what"], []).append(e)
    return [(what, len(rows), rows[0]) for what, rows in kinds.items()]


def each_lines(verdicts: list[dict], project: str) -> list[str]:
    lines = [f"leak scan, every container of the project {project}: this machine and the internet from inside each "
             f"({TIMEOUT:g} s an attempt at most)"]
    for v in verdicts:
        head = ("exception (T6, development: published on 127.0.0.1 alone)" if v.get("published_exception")
                else "exception (T6)" if v["exception"] else "internal only")
        lines.append(f"  {v['service']}: {head}, {v['attempts']} attempts, "
                     + ("passed" if v["passed"] else "NOT OK"))
        for u in v["unexpected"]:
            lines.append(f"    NOT OK      {u['what']}: {u['where']} {u['state']}")
        for u in v["untested"]:
            lines.append(f"    NOT TESTED  {u['what']}: {u['where']} {u['state']} (the attempt could not be made)")
        for what, count, e in grouped(v["expected"]):
            lines.append(f"    expected    {what}: {count} reached, the first {e['where']} {e['state']} (its way out)")
        for what, count, e in grouped(v["left_over"]):
            lines.append(f"    left over   {what}: {count} reached, the first {e['where']} {e['state']} "
                         "(T6: its own code is the limit)")
    passed = all(v["passed"] for v in verdicts)
    lines.append("passed: no container reaches this machine or the internet but the named exceptions" if passed
                 else "FAILED: see the lines marked NOT OK or NOT TESTED")
    return lines


def _main_json(args) -> int:
    """The scan as the envelope: the verdicts it writes with --report, on stdout; the exit codes unchanged."""
    import contextlib
    import io
    import tempfile

    from pda import output

    command = "deploy.leakscan" + (" --each" if args.each else "")
    words = io.StringIO()
    with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(words):
        written = Path(folder) / "verdicts.json"      # its lines for a person go to stderr, never the envelope's stdout
        code = main([*(["--each"] if args.each else []), "--project", args.project,
                     *(["--host-ports", args.host_ports] if args.host_ports else []), "--report", str(written)])
        verdicts = json.loads(written.read_text(encoding="utf-8")) if written.exists() else None
    sys.stderr.write(words.getvalue())
    if args.report is not None and verdicts is not None:
        args.report.write_text(json.dumps(verdicts, indent=2), encoding="utf-8")
    if code == 2 or verdicts is None:
        found = [("leak.could-not-run", {"why": "its words are on stderr"})]
    else:
        each = verdicts if isinstance(verdicts, list) else [verdicts]
        failed = sum(1 for v in each if not v.get("passed"))
        found = ([("leak.found", {"project": args.project, "count": failed})] if failed else
                 [("leak.passed", {"project": args.project, "count": len(each)})])
    return output.emit_codes(command, found, code, {"verdicts": verdicts})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m deploy.leakscan", description="The leak scan from inside the "
                                     "connector's container (P4), or with --each from inside every container (T6).")
    parser.add_argument("--each", action="store_true", help="scan from inside every running container of the project "
                        "for this machine and the internet (the named exceptions excepted)")
    parser.add_argument("--project", default="ark-demo", help="the compose project (compose.project: ark-demo by default)")
    parser.add_argument("--host-ports", default="", help="more of this machine's ports to try, comma-separated "
                        "(the Ark's 7400-7499, 2375, 2376, 22, 80 and 443 always; never 5432 or 11434)")
    parser.add_argument("--report", type=Path, help="write the verdict as JSON here too")
    parser.add_argument("--json", action="store_true", help="the envelope on stdout, the verdicts as its data "
                        "(docs/commands.md); the exit codes as without")
    args = parser.parse_args(argv)
    if args.json:
        return _main_json(args)
    try:
        extra = tuple(int(p) for p in args.host_ports.split(",") if p.strip())
        if not all(0 < p < 65536 for p in extra):
            raise ValueError
    except ValueError:
        print("leak scan: --host-ports takes port numbers, comma-separated", file=sys.stderr)
        return 2
    if args.each:
        try:
            verdicts = scan_each(args.project, extra)
        except (ScanError, OSError, subprocess.TimeoutExpired) as exc:
            print(f"leak scan: could not run ({exc})", file=sys.stderr)
            return 2
        print("\n".join(each_lines(verdicts, args.project)))
        if args.report:
            args.report.write_text(json.dumps(verdicts, indent=2), encoding="utf-8")
        return 0 if all(v["passed"] for v in verdicts) else 1
    try:
        found = containers(args.project)
        targets, expect = plan(found, extra)
        connector = next(c for c in found if c["service"] == "connector")
        verdict = judge(masked(probe(connector["id"], targets), own_addresses()), expect)
    except (ScanError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"leak scan: could not run ({exc})", file=sys.stderr)
        return 2
    print("\n".join(report_lines(verdict, args.project)))
    if args.report:
        args.report.write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    return 0 if verdict["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
