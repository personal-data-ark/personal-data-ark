"""Round 1: the act link's and the VM link's posts to the loopback inside their containers never go
through a proxy the environment names (HTTP_PROXY, http_proxy): a proxy would see the token and could
answer in the other side's place. A fake proxy and a fake loopback service, in process; no store."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gateway import act_link
from web import vm


def _serve(answer: dict, seen: list):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            seen.append((self.path, dict(self.headers)))
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.mark.parametrize("post", [act_link._post, vm._post], ids=["act-link", "vm-link"])
def test_a_post_to_the_loopback_never_goes_through_a_proxy(post, monkeypatch):
    through_proxy, direct = [], []
    proxy = _serve({"forged": True}, through_proxy)
    service = _serve({"action": None}, direct)
    try:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.server_address[1]}")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        assert post(service.server_address[1], "made-up-token", "/v1/next", {}, 5) == {"action": None}
        assert through_proxy == [], "the proxy saw nothing"
        assert [path for path, _ in direct] == ["/v1/next"]
    finally:
        for server in (proxy, service):
            server.shutdown()
            server.server_close()
