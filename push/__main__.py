"""The push sender (DR-30): a small container with a way out to the push services alone.

    python -m push serve [--listen ADDR] [--port N] [--key F] [--subscriptions F] [--names F]
        answers POST /notify {"card": "<card id>"} from the page's server alone, and sends that
        card's notice (fixed words and its id) to each subscribed device
    python -m push keys [--out DIR] [--force]
        makes the VAPID key pair: DIR/vapid_private.pem (the sender's) and DIR/vapid_public.txt
        (the page's); run once at setup, into the gitignored secrets/ folder

The contact for the push services is `PDA_PUSH_CONTACT` (the settings' `push.contact`), required:
a `mailto:` address or `https:` page of your own.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_BODY = 1024
PEER_TTL = 30


class PushServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, sender, trusted_peers=("page",)):
        self.sender, self.trusted_peers = sender, tuple(trusted_peers)
        self._peers: tuple[float, frozenset[str]] = (0.0, frozenset())
        self._lock = threading.Lock()
        super().__init__(address, Handler)

    def trusted(self, peer: str) -> bool:
        peer = str(ipaddress.ip_address(peer.split("%", 1)[0]))
        with self._lock:
            when, known = self._peers
            if time.monotonic() - when > PEER_TTL or peer not in known:
                found = set()
                for name in self.trusted_peers:
                    try:
                        found.update(i[4][0] for i in socket.getaddrinfo(name, None))
                    except OSError:
                        continue
                self._peers = (time.monotonic(), frozenset(found))
                known = self._peers[1]
        return peer in known


class Handler(BaseHTTPRequestHandler):
    server: PushServer
    server_version = "ark-push"
    sys_version = ""
    timeout = 30

    def log_message(self, fmt, *args):  # never a body
        sys.stderr.write(f"push: {self.command} {self.path[:20]} {args[1] if len(args) > 1 else ''}\n")

    def _reply(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.server.trusted(self.client_address[0]):
            return self._reply(403, {"error": "not-the-page"})
        return self._reply(200 if self.path == "/health" else 404, {"ok": self.path == "/health"})

    def do_POST(self):
        if not self.server.trusted(self.client_address[0]):
            return self._reply(403, {"error": "not-the-page"})
        if self.path != "/notify":
            return self._reply(404, {"error": "not-found"})
        try:
            length = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(length)) if 0 < length <= MAX_BODY else None
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict) or set(body) != {"card"} or not isinstance(body["card"], str):
            return self._reply(400, {"error": "bad-request"})
        try:
            return self._reply(200, self.server.sender.send(body["card"]))
        except ValueError:
            return self._reply(400, {"error": "bad-request"})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m push", description="The Ark's push sender.")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--listen", default="0.0.0.0")  # nosec B104  # internal `push` and its own `push-egress`, which the host's bridge reaches (no port published); answers --trusted-peer alone
    s.add_argument("--port", type=int, default=8080)
    s.add_argument("--key", type=Path, default=Path("/run/secrets/vapid_private.pem"))
    s.add_argument("--subscriptions", type=Path, default=Path("/var/lib/pda-push/subscriptions.json"))
    s.add_argument("--names", type=Path, help="the display names file (default: the loader's own choice)")
    s.add_argument("--trusted-peer", action="append", help="the page's server's name (default: page)")
    k = sub.add_parser("keys")
    k.add_argument("--out", type=Path, default=Path("secrets"))
    k.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    # pda.release's one shared check, for every subcommand (DR-130)
    from pda import release

    problem = release.gate("push", args.command, args)
    if problem:
        print(problem, file=sys.stderr)
        return 2

    from push import sender

    if args.command == "keys":
        from pda import secret_files

        try:
            private, public = sender.make_keys(args.out, args.force)
        except (FileExistsError, secret_files.Unsafe) as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"push: made {private} (the push sender's, keep it secret) and {public} (the page's)")
        return 0
    from pda import names

    try:
        # The tests' fake push service (a variable nothing but the tests sets) is the one switch
        # under which a contact at the reserved example domains is taken.
        test_service = os.environ.get("PDA_PUSH_TEST_SERVICE") or None
        made = sender.Sender(args.key, os.environ.get("PDA_PUSH_CONTACT", ""), args.subscriptions,
                             names.load(args.names), test_service, allow_reserved_for_tests=test_service is not None)
    except (ValueError, OSError) as exc:
        print(f"push: refused: {exc}", file=sys.stderr, flush=True)
        return 2
    httpd = PushServer((args.listen, args.port), made, args.trusted_peer or ("page",))
    print(f"push: sending notices for the page on {args.listen}:{args.port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
