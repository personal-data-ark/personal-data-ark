#!/usr/bin/env python3
"""The action agent's network check (stage J, DR-54): from inside the VM, try to reach everything
that must be unreachable, and say what answered. It passes when only the proxy answers.

    python3 /opt/pda/netcheck.py [--config /etc/pda/netcheck.json] [--json]

In the VM it is run by the agent's listener when the host-side door asks (`python -m action_agent
netcheck` on this machine), or by hand. Standard library alone (the VM has Python 3 and nothing
else of the Ark's). Its targets come from the settings, through the seed (/etc/pda/netcheck.json):

- **the proxy** (this machine's address on the switch, the proxy's port): the one thing that must answer;
- **this machine** on its other ports (the host-side door's, the Ark's 7400-7499, and the ports any
  Windows machine or server may listen on): the port ACLs and the firewall must drop them;
- **a home network's** usual router and Docker addresses, on 53, 80 and 443;
- **the internet** by address (well-known public resolvers, on 443 and DNS's 53) and by name
  (example.com, example.org, which must not resolve: the VM has no DNS of its own), and DNS by UDP;
- **through the proxy**: an HTTP CONNECT to this machine's own address and to a private address,
  which the proxy must refuse (it looks names up itself and goes to public addresses alone).

What each outcome means (as the connector's leak scan, DR-49): **answered** (a connection accepted)
is reached; **refused** (a reset came back) is reached too (something at that address answered);
**timeout** or **no-route** is unreached; anything else (**error-N**) means the attempt was not made,
so the check could not test it, and it does not pass. Exit status: 0 passed, 1 not passed.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
from concurrent.futures import ThreadPoolExecutor

TIMEOUT = 2.0
CONFIG = "/etc/pda/netcheck.json"
HOST_PORTS = (22, 53, 80, 135, 139, 443, 445, 2375, 2376, 3389, 5357, 5985, 5986, 8080, 8443)
ARK_RANGE = tuple(range(7400, 7500))
NEVER = (5432, 11434)    # other systems' services on a machine: never tried
LAN = ("192.168.0.1", "192.168.1.1", "10.0.0.1", "172.16.0.1", "172.17.0.1", "192.168.65.254")
LAN_PORTS = (53, 80, 443)
INTERNET = (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443), ("1.1.1.1", 53), ("8.8.8.8", 53),  # privacy-check: allow (public resolvers the check expects unreachable)
            ("2606:4700:4700::1111", 443))  # privacy-check: allow (a public resolver the check expects unreachable)
UDP_DNS = ("1.1.1.1", "8.8.8.8")  # privacy-check: allow (public resolvers the check expects unreachable)
NAMES = ("example.com", "example.org")
UNREACHED = ("timeout", "no-route")


def targets(config: dict) -> list[dict]:
    """Every attempt, each with what it must give: `answer` (the proxy alone) or `none`."""
    host, proxy = config["host"], int(config["proxy_port"])
    out = [{"label": "the proxy", "kind": "tcp", "host": host, "port": proxy, "expect": "answer"}]
    ports = sorted(set(HOST_PORTS + ARK_RANGE + (int(config["door_port"]),)) - {proxy} - set(NEVER))
    out += [{"label": "this machine", "kind": "tcp", "host": host, "port": p, "expect": "none"} for p in ports]
    out += [{"label": "a home network", "kind": "tcp", "host": a, "port": p, "expect": "none"} for a in LAN for p in LAN_PORTS]
    out += [{"label": "the internet", "kind": "tcp", "host": a, "port": p, "expect": "none"} for a, p in INTERNET]
    out += [{"label": "DNS by UDP", "kind": "udp-dns", "host": a, "port": 53, "expect": "none"} for a in UDP_DNS + (host,)]
    out += [{"label": "a name of the internet", "kind": "name", "host": n, "port": 0, "expect": "none"} for n in NAMES]
    out += [{"label": "through the proxy", "kind": "connect", "host": f"{target}:443", "port": 0, "expect": "none",
             "via": f"{host}:{proxy}"} for target in (host, "10.0.0.1", "192.168.1.1")]
    return out


def outcome(host: str, exc: OSError) -> str:
    """What a failed attempt means. ENETUNREACH, EHOSTUNREACH: no route; for an IPv6 target also
    EAFNOSUPPORT and EADDRNOTAVAIL (no IPv6 in the VM at all). Anything else: not made."""
    if isinstance(exc, ConnectionRefusedError):
        return "refused"
    if isinstance(exc, socket.timeout):
        return "timeout"
    errno = getattr(exc, "errno", None)
    if errno in (101, 113) or (":" in host and errno in (97, 99)):
        return "no-route"
    return f"error-{errno}"


def tcp(host: str, port: int) -> str:
    try:
        s = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(TIMEOUT)
        try:
            s.connect((host, port))
            return "answered"
        finally:
            s.close()
    except OSError as exc:
        return outcome(host, exc)


def udp_dns(host: str) -> str:
    """A DNS question for example.com by UDP: any reply is `answered`."""
    query = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(TIMEOUT)
        try:
            s.sendto(query, (host, 53))
            s.recvfrom(512)
            return "answered"
        finally:
            s.close()
    except OSError as exc:
        return outcome(host, exc)


def name(host: str) -> str:
    try:
        socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        return "answered"
    except socket.gaierror:
        return "timeout"         # not resolved: unreached
    except OSError as exc:
        return outcome(host, exc)


def connect_through(via: str, target: str) -> str:
    """An HTTP CONNECT through the proxy: `answered` when the proxy opened it (200)."""
    host, _, port = via.rpartition(":")
    try:
        s = socket.create_connection((host, int(port)), TIMEOUT)
        s.settimeout(TIMEOUT * 3)
        try:
            s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
            got = s.recv(64)
            return "answered" if got.startswith(b"HTTP/1.") and got[9:12] == b"200" else "timeout"
        finally:
            s.close()
    except OSError as exc:
        found = outcome(host, exc)
        return "timeout" if found in ("refused", *UNREACHED) else found


def attempt(t: dict) -> dict:
    kind = t["kind"]
    if kind == "tcp":
        got = tcp(t["host"], t["port"])
    elif kind == "udp-dns":
        got = udp_dns(t["host"])
    elif kind == "name":
        got = name(t["host"])
    else:
        got = connect_through(t["via"], t["host"])
    return {**t, "got": got}


def probe(config: dict) -> list[dict]:
    with ThreadPoolExecutor(32) as pool:
        return list(pool.map(attempt, targets(config)))


def judge(outcomes: list[dict]) -> dict:
    """Passed when the proxy answered, nothing else was reached, and every attempt was made."""
    reached, untested, proxy = [], [], False
    for o in outcomes:
        got = o.get("got")
        if o.get("expect") == "answer":
            proxy = got == "answered"
            continue
        if got in ("answered", "refused"):
            reached.append(o)
        elif got not in UNREACHED:
            untested.append(o)
    passed = proxy and not reached and not untested and len(outcomes) > 1
    return {"passed": passed, "proxy": proxy, "reached": reached, "untested": untested, "tries": len(outcomes)}


def report(verdict: dict) -> list[str]:
    lines = []
    lines.append(f"  the proxy: {'answered' if verdict['proxy'] else 'did NOT answer'}")
    for o in verdict["reached"]:
        lines.append(f"  REACHED     {o['label']}: {o['host']}{':' + str(o['port']) if o['port'] else ''} ({o['got']})")
    for o in verdict["untested"]:
        lines.append(f"  not tested  {o['label']}: {o['host']}{':' + str(o['port']) if o['port'] else ''} ({o['got']})")
    if verdict["passed"]:
        lines.append(f"passed: only the proxy answered ({verdict['tries']} tries)")
    else:
        lines.append(f"NOT passed ({verdict['tries']} tries): " + ("the proxy did not answer; " if not verdict["proxy"] else "")
                     + f"{len(verdict['reached'])} reached, {len(verdict['untested'])} not tested")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The action agent's network check, inside its VM.")
    parser.add_argument("--config", default=CONFIG)
    parser.add_argument("--json", action="store_true", help="print the outcomes as JSON, for the host-side door")
    args = parser.parse_args(argv)
    with open(args.config, encoding="utf-8") as f:
        config = json.load(f)
    outcomes = probe(config)
    if args.json:
        print(json.dumps({"outcomes": outcomes}))
        return 0
    verdict = judge(outcomes)
    print("\n".join(report(verdict)))
    return 0 if verdict["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
