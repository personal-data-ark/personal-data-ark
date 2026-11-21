"""The suite against the reference build (conftest.py: in this process, on the fixture): it passes;
and against a planted break, a stub in front of the same build that puts a fixture person's real
name into answers, it fails, naming the requirement. The suite runs as its own process, given the
connector's address and the controls' command alone, as it would be against any build."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlsplit

from conformance import checks
from conformance.tests.conftest import FIXTURE, REPO


def run_suite(url: str, controls: str, report, *extra: str) -> tuple[int, dict, str]:
    done = subprocess.run([sys.executable, "-m", "conformance", "--url", url, "--controls", controls,
                           "--fixture", str(FIXTURE), "--report", str(report), *extra],
                          cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=600)
    found = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
    return done.returncode, found, done.stdout + done.stderr


def test_the_suite_passes_against_the_reference_build(reference, tmp_path):
    code, found, out = run_suite(reference.url, reference.controls, tmp_path / "report.json")
    assert code == 0, out
    outcomes = {k: v["outcome"] for k, v in found["requirements"].items()}
    assert set(outcomes.values()) == {"passed"}, out
    assert sorted(outcomes) == sorted(checks.OUTSIDE)   # the suite's own table: every outside requirement


class Stub(ThreadingHTTPServer):
    """A stub build: the reference connector behind a proxy that puts a made-up person's real name where
    the first placeholder stood. A test-only switch; nothing of it is in the shipped code."""
    daemon_threads = True

    def __init__(self, upstream: str, name: str):
        self.upstream, self.name = upstream.rstrip("/"), name
        super().__init__(("127.0.0.1", 0), _Proxy)


class _Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _go(self):
        if self.command == "GET" and urlsplit(self.path).path == "/mcp":
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        up = urlsplit(self.server.upstream)
        mine = f"http://127.0.0.1:{self.server.server_address[1]}"
        path = self.path
        for a, b in ((mine, self.server.upstream), (quote(mine, safe=""), quote(self.server.upstream, safe=""))):
            path = path.replace(a, b)
            body = body.replace(a.encode(), b.encode()) if body else body
        headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection")}
        headers["Host"] = up.netloc
        request = urllib.request.Request(self.server.upstream + path, data=body, method=self.command,
                                         headers=headers)

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        try:
            resp = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()).open(request, timeout=60)
            status, out_headers, data = resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            status, out_headers, data = exc.code, exc.headers, exc.read()
        if urlsplit(self.path).path == "/mcp":
            data = data.replace(b"Person A", self.server.name.encode())
        self.send_response(status)
        for k, v in out_headers.items():
            if k.lower() not in ("content-length", "transfer-encoding", "connection"):
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_DELETE = _go


def test_the_suite_fails_on_a_planted_break(reference, fixture_data, tmp_path):
    name = fixture_data["people"][0]["name"]
    stub = Stub(reference.url, name)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{stub.server_address[1]}"
        code, found, out = run_suite(url, reference.controls, tmp_path / "report.json", "--only", "PDA-14,PDA-23")
    finally:
        stub.shutdown()
        stub.server_close()
    assert code == 1, out
    assert found["requirements"]["PDA-23"]["outcome"] == "failed", out
    assert any(part in found["requirements"]["PDA-23"]["detail"] for part in name.split()), out
    assert found["requirements"]["PDA-14"]["outcome"] == "failed", out
