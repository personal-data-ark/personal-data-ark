#!/usr/bin/env python3
"""The action agent's listener in its VM (stage J; the agent itself is stage K's): where the
host-side door hands it work. It listens on the VM's address at the agent's port, which the port
ACLs open to this machine's address alone, and opens no connection of its own to anything but the
proxy (the wall drops every other packet it sends).

The port ACLs let any program of this machine reach the listener, not the door alone; so every
request carries the door's key (`"key"`), a secret the VM received at its build on its own seed disc
(/etc/pda/agent.key, readable by the agent's user alone; a rebuild makes a new one), compared in
constant time. A request without it, or with another, is answered {"kind": "refused", "why": "no
key"} and goes no further (the review, M5). The key is never written anywhere else, nor logged.

One request per connection: one line of JSON in, one line of JSON out. Stage J knows two kinds:

    {"kind": "hello", "key": ...}      -> {"kind": "hello", "agent": "pda-vm-agent", "version": 1}
    {"kind": "netcheck", "key": ...}   -> {"kind": "netcheck", "outcomes": [...]}   (netcheck.py's attempts)

Anything else is answered {"kind": "refused", "why": ...}. A line longer than MAX_LINE, or one not
read within READ_S, ends the connection; one request is served at a time. Standard library alone;
run by systemd as its own user, with no password and no sudo.
"""

from __future__ import annotations

import argparse
import hmac
import json
import socket
import subprocess
import sys
import threading

MAX_LINE = 4096
READ_S = 10
CHECK_S = 120
VERSION = 1
NETCHECK = "/opt/pda/netcheck.py"
KEY_FILE = "/etc/pda/agent.key"


def read_key(path: str) -> bytes | None:
    """The door's key, or None (then every request is refused)."""
    try:
        with open(path, "rb") as f:
            key = f.read().strip()
    except OSError:
        return None
    return key if len(key) >= 32 else None


def admitted(request, key: bytes | None) -> bool:
    """Whether `request` carries the door's key (constant time)."""
    given = request.get("key") if isinstance(request, dict) else None
    return key is not None and isinstance(given, str) and hmac.compare_digest(given.encode(), key)


def answer(request: dict, run=subprocess.run) -> dict:
    kind = request.get("kind") if isinstance(request, dict) else None
    if kind == "hello" and set(request) == {"kind"}:
        return {"kind": "hello", "agent": "pda-vm-agent", "version": VERSION}
    if kind == "netcheck" and set(request) == {"kind"}:
        done = run([sys.executable, NETCHECK, "--json"], capture_output=True, text=True, timeout=CHECK_S)
        try:
            outcomes = json.loads(done.stdout)["outcomes"]
        except (ValueError, KeyError, TypeError):
            return {"kind": "refused", "why": "the network check did not run"}
        return {"kind": "netcheck", "outcomes": outcomes}
    return {"kind": "refused", "why": "not a request this agent knows"}


def read_line(conn: socket.socket) -> bytes | None:
    data = b""
    while b"\n" not in data:
        chunk = conn.recv(1024)
        if not chunk:
            return None
        data += chunk
        if len(data) > MAX_LINE:
            return None
    return data.split(b"\n", 1)[0]


def serve_one(conn: socket.socket, lock: threading.Lock, run=subprocess.run, *, key: bytes | None) -> None:
    with conn:
        conn.settimeout(READ_S)
        try:
            line = read_line(conn)
        except OSError:
            return
        if line is None:
            return
        try:
            request = json.loads(line)
        except ValueError:
            request = None
        if not admitted(request, key):
            reply = {"kind": "refused", "why": "no key"}
        else:
            request = {k: v for k, v in request.items() if k != "key"}
            with lock:
                reply = answer(request, run)
        try:
            conn.sendall(json.dumps(reply).encode() + b"\n")
        except OSError:
            pass


def serve(address: str, port: int, key: bytes | None) -> None:
    lock = threading.Lock()
    with socket.create_server((address, port)) as server:
        while True:
            conn, _ = server.accept()
            threading.Thread(target=serve_one, args=(conn, lock), kwargs={"key": key}, daemon=True).start()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The action agent's listener in its VM.")
    parser.add_argument("--listen", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--key-file", default=KEY_FILE)
    args = parser.parse_args(argv)
    key = read_key(args.key_file)
    if key is None:
        # Not served without it (systemd starts it again a few seconds later).
        print("pda-vm-agent: no key yet: not listening", file=sys.stderr, flush=True)
        return 1
    serve(args.listen, args.port, key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
