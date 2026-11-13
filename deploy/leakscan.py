"""The leak scan (stage I, DR-49): from inside the connector's container, try to reach everything
that must be unreachable, and report what answered. P4 holds when the only thing the connector
reaches is the gateway's connector port.

    python -m deploy.leakscan [--project pda] [--host-ports 22,80,443] [--report scan.json]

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
  network) and this machine's own addresses, on the Ark's ports (7400-7499) and any `--host-ports`
  you add (never 5432 or 11434 there: other systems' services, not the Ark's);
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
"""

from __future__ import annotations

import argparse
import ipaddress
import json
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


def docker(*args: str, timeout: float = 60) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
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
                                   for name, n in nets.items()}})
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
    host_ports = tuple(p for p in dict.fromkeys(ARK_RANGE + tuple(host_ports)) if p not in NEVER_ON_HOST)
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
    done = subprocess.run(["docker", "exec", "-i", connector_id, "python", "-c", PROBE, str(TIMEOUT)],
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m deploy.leakscan", description="The leak scan from inside the "
                                     "connector's container (P4).")
    parser.add_argument("--project", default="pda", help="the compose project (compose.project: pda by default)")
    parser.add_argument("--host-ports", default="", help="more of this machine's ports to try, comma-separated "
                        "(the Ark's 7400-7499 always; never 5432 or 11434)")
    parser.add_argument("--report", type=Path, help="write the verdict as JSON here too")
    args = parser.parse_args(argv)
    try:
        extra = tuple(int(p) for p in args.host_ports.split(",") if p.strip())
        if not all(0 < p < 65536 for p in extra):
            raise ValueError
    except ValueError:
        print("leak scan: --host-ports takes port numbers, comma-separated", file=sys.stderr)
        return 2
    try:
        found = containers(args.project)
        targets, expect = plan(found, extra)
        connector = next(c for c in found if c["service"] == "connector")
        verdict = judge(probe(connector["id"], targets), expect)
    except (ScanError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"leak scan: could not run ({exc})", file=sys.stderr)
        return 2
    print("\n".join(report_lines(verdict, args.project)))
    if args.report:
        args.report.write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    return 0 if verdict["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
