"""DR-78 (round 1, infrastructure LOW 3): the model's door passes a profile's model calls to Ollama and
refuses Ollama's admin API (create, copy, delete, pull, push, blobs) and anything else without
passing it on. A fake Ollama behind it, in process; no Docker."""

from __future__ import annotations

import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from assistant import model_door


class FakeOllama(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: list = []

    def log_message(self, *args):
        pass

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        type(self).seen.append((self.command, self.path, body))
        if self.path == "/api/chat":          # streamed, as Ollama streams tokens
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for part in (b'{"message":{"content":"Thr"}}\n', b'{"message":{"content":"ee."},"done":true}\n'):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.wfile.write(b"0\r\n\r\n")
            return
        out = json.dumps({"path": self.path, "got": body.decode()}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(out)

    do_GET = do_POST = do_DELETE = do_HEAD = _answer


@pytest.fixture
def door():
    FakeOllama.seen = []
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    front = model_door.serve(0, ("127.0.0.1", upstream.server_address[1]), host="127.0.0.1")
    for server in (upstream, front):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield front.server_address[1]
    for server in (front, upstream):
        server.shutdown()
        server.server_close()


def call(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = json.dumps(body).encode() if body is not None else None
    conn.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
    resp = conn.getresponse()
    out = resp.status, resp.read()
    conn.close()
    return out


@pytest.mark.parametrize("method, path", [
    ("POST", "/v1/chat/completions"), ("GET", "/v1/models"), ("GET", "/v1/models/qwen3.5:9b"),
    ("POST", "/api/generate"), ("POST", "/api/show"), ("GET", "/api/tags"), ("GET", "/api/version"),
    ("GET", "/"), ("POST", "/v1/chat/completions?x=1"),
])
def test_a_model_call_passes(door, method, path):
    status, body = call(door, method, path, {"model": "qwen3.5:9b"} if method == "POST" else None)
    assert status == 200 and json.loads(body)["path"] == path
    assert [(m, p) for m, p, _ in FakeOllama.seen] == [(method, path)]


def test_a_streamed_answer_passes_whole(door):
    status, body = call(door, "POST", "/api/chat", {"model": "m", "messages": []})
    assert status == 200 and body.decode().count("\n") == 2 and '"done":true' in body.decode()


@pytest.mark.parametrize("method, path", [
    ("POST", "/api/create"), ("POST", "/api/copy"), ("DELETE", "/api/delete"), ("POST", "/api/pull"),
    ("POST", "/api/push"), ("POST", "/api/blobs/sha256:00"), ("HEAD", "/api/blobs/sha256:00"),
    ("GET", "/api/create"), ("POST", "/v1/models"), ("DELETE", "/v1/models/m"), ("POST", "/api/chat/../create"),
    ("POST", "/api/%63reate"), ("POST", "//api/create"), ("GET", "/v1/models/../../api/delete"),
    ("PUT", "/api/generate"), ("POST", "/admin"),
])
def test_the_admin_api_and_anything_else_is_refused_and_never_passed_on(door, method, path):
    status, _ = call(door, method, path, {"name": "m", "from": "evil"} if method in ("POST", "DELETE") else None)
    assert status == 403 and FakeOllama.seen == []


def test_a_body_without_a_length_or_too_large_is_refused(door):
    conn = http.client.HTTPConnection("127.0.0.1", door, timeout=10)
    conn.putrequest("POST", "/api/generate")
    conn.putheader("Transfer-Encoding", "chunked")
    conn.endheaders()
    conn.send(b"0\r\n\r\n")
    assert conn.getresponse().status == 411
    conn.close()
    conn = http.client.HTTPConnection("127.0.0.1", door, timeout=10)
    conn.putrequest("POST", "/api/generate")
    conn.putheader("Content-Length", str(model_door.MOST_BODY + 1))
    conn.endheaders()
    assert conn.getresponse().status == 413
    conn.close()
    assert FakeOllama.seen == []


def test_no_model_server_is_a_502():
    front = model_door.serve(0, ("127.0.0.1", 9), host="127.0.0.1")
    threading.Thread(target=front.serve_forever, daemon=True).start()
    try:
        assert call(front.server_address[1], "GET", "/api/tags")[0] == 502
    finally:
        front.shutdown()
        front.server_close()
