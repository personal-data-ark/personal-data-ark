"""The model's door (round 1 of the whole-system review, DR-78): a small reverse proxy in front of the
Ark's one Ollama, which both assistant profiles share. It passes the calls a profile makes to use the
model (chat and generate, OpenAI-style and Ollama's own, the model list and a model's details) and
answers every other one 403 without passing it on: Ollama's own API also creates, copies, deletes,
pulls and pushes models, unauthenticated, and a profile taken over (the ask profile reads outside
callers' words) must not replace the chat's model in the shared volume.

Run as `python model_door.py LISTEN_PORT UPSTREAM_HOST UPSTREAM_PORT` (deploy/compose.assistant.yaml:
the `model-door` service, on `model` as `ollama`, and on `model-backend` beside Ollama). Standard
library alone; nothing is logged.
"""

from __future__ import annotations

import http.client
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# (method, path): what a profile may ask of the model. Paths are compared whole, without the query.
ALLOWED = frozenset({
    ("POST", "/v1/chat/completions"), ("POST", "/v1/completions"), ("POST", "/v1/embeddings"),
    ("GET", "/v1/models"),
    ("POST", "/api/chat"), ("POST", "/api/generate"), ("POST", "/api/embed"), ("POST", "/api/show"),
    ("GET", "/api/tags"), ("GET", "/api/ps"), ("GET", "/api/version"),
    ("GET", "/"), ("HEAD", "/"),
})
MODEL_PATH = re.compile(r"/v1/models/[A-Za-z0-9._:/-]{1,200}")     # GET one model's details
MOST_BODY = 16 * 1024 * 1024
UPSTREAM_TIMEOUT = 900          # seconds: longer than any one model call the profiles allow
HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
                 "transfer-encoding", "upgrade", "content-length", "host"})


def allowed(method: str, target: str) -> bool:
    """Whether a request may pass: its method and its path (the query aside) on the list."""
    path = target.split("?", 1)[0]
    if "%" in path or "\\" in path or "/../" in path + "/" or "//" in path:
        return False
    return (method, path) in ALLOWED or (method == "GET" and MODEL_PATH.fullmatch(path) is not None
                                         and ".." not in path)


def handler(upstream: tuple[str, int]):
    class Door(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "model-door"
        sys_version = ""

        def log_message(self, *args):
            pass

        def _refuse(self, status: int, words: str) -> None:
            body = json.dumps({"error": words}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def _pass(self) -> None:
            if not allowed(self.command, self.path):
                return self._refuse(403, "not a model call this door passes")
            if self.headers.get("Transfer-Encoding"):
                return self._refuse(411, "a body with a length, please")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._refuse(400, "a bad length")
            if not 0 <= length <= MOST_BODY:
                return self._refuse(413, "too large")
            body = self.rfile.read(length) if length else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            conn = http.client.HTTPConnection(*upstream, timeout=UPSTREAM_TIMEOUT)
            started = False
            try:
                conn.request(self.command, self.path, body=body, headers=headers)
                answer = conn.getresponse()
                started = True
                self.send_response(answer.status, answer.reason)
                for key, value in answer.getheaders():
                    if key.lower() not in HOP:
                        self.send_header(key, value)
                sized = answer.getheader("Content-Length")
                if self.command == "HEAD":
                    self.send_header("Content-Length", sized or "0")
                    self.end_headers()
                    return
                if sized is not None:
                    self.send_header("Content-Length", sized)
                    self.end_headers()
                    self.wfile.write(answer.read())
                    return
                # A streamed answer (the model's tokens as they come): passed on chunk by chunk.
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                while True:
                    chunk = answer.read1(65536)
                    if not chunk:
                        break
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
            except (OSError, http.client.HTTPException):
                self.close_connection = True
                if not started:
                    try:
                        self._refuse(502, "the model server did not answer")
                    except OSError:
                        pass
            finally:
                conn.close()

        do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _pass

    return Door


def serve(port: int, upstream: tuple[str, int], host: str = "0.0.0.0") -> ThreadingHTTPServer:  # nosec B104  # inside its container, on the internal `model` and `model-backend` networks alone (DR-78)
    server = ThreadingHTTPServer((host, port), handler(upstream))
    server.daemon_threads = True
    return server


def main(argv: list[str]) -> int:
    if len(argv) != 3 or not argv[0].isdigit() or not argv[2].isdigit():
        print("usage: model_door.py LISTEN_PORT UPSTREAM_HOST UPSTREAM_PORT", file=sys.stderr)
        return 2
    serve(int(argv[0]), (argv[1], int(argv[2]))).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
