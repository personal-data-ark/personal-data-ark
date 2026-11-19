"""The model's door (round 1 of the whole-system review, DR-78): a small reverse proxy in front of the
Ark's one Ollama, which both assistant profiles share. It passes the calls a profile makes to use the
model (chat and generate, OpenAI-style and Ollama's own, the model list and a model's details) and
answers every other one 403 without passing it on: Ollama's own API also creates, copies, deletes,
pulls and pushes models, unauthenticated, and a profile taken over (the ask profile reads outside
callers' words) must not replace the chat's model in the shared volume.

Run as `python model_door.py LISTEN_PORT UPSTREAM_HOST UPSTREAM_PORT` (deploy/compose.assistant.yaml:
the `model-door` service, on `model` as `ollama`, and on `model-backend` beside Ollama). Standard
library alone. Bodies pass as they came, the model's tag and any window (`num_ctx`) a call names
included (DR-144).

Nothing of a call is logged but its timing (DR-145): after each answered chat or generate call, one
line on the door's own output, numbers alone, never a word of the question or the answer:

    model-door: timing load_s=2.41 first_token_s=3.10 tokens_per_s=21.40 tokens=118 total_s=8.62

From Ollama's own figures when its answer carries them (`load_duration`, `prompt_eval_duration`,
`eval_count`, `eval_duration`: its own API); else, as on the OpenAI-style path Hermes uses, from the
door's clock (the first streamed piece, the end) and the answer's `usage`, or its streamed pieces
counted. `python model_door.py time` makes one short timed call through the door (the demo's, with
the settings' model and window from the environment) and prints the same line.
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import os
import re
import sys
import time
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
TIMED = frozenset({"/v1/chat/completions", "/v1/completions", "/api/chat", "/api/generate"})
TAIL = 64 * 1024                # bytes of a streamed answer kept for its last figures, never logged
NANO = 1e9
TIME_PROMPT = "Reply with the one word: ready."   # the demo's timed call: made-up, its answer not shown
HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
                 "transfer-encoding", "upgrade", "content-length", "host"})


def allowed(method: str, target: str) -> bool:
    """Whether a request may pass: its method and its path (the query aside) on the list."""
    path = target.split("?", 1)[0]
    if "%" in path or "\\" in path or "/../" in path + "/" or "//" in path:
        return False
    return (method, path) in ALLOWED or (method == "GET" and MODEL_PATH.fullmatch(path) is not None
                                         and ".." not in path)


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)          # an int past a float's range raises here, not in isfinite
    except OverflowError:
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _last_figures(body: bytes) -> dict:
    """The last JSON object of an answer (one object, Ollama's lines, or OpenAI-style events) that holds
    figures: Ollama's durations and counts, or `usage`. Its numbers alone are read."""
    for line in reversed(body.splitlines() or [body]):
        line = line.strip()
        if line.startswith(b"data:"):
            line = line[5:].strip()
        if not line.startswith(b"{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and ({"eval_count", "load_duration", "eval_duration"} & obj.keys() or
                                      isinstance(obj.get("usage"), dict)):
            return obj
    return {}


def timing(body: bytes, *, started: float, ended: float, first: float | None = None,
           pieces: int = 0) -> dict[str, float]:
    """A call's timing in seconds and tokens (DR-145): `body` the answer (or its tail), `started` when the
    call was passed on, `first` when its first streamed piece came (None: not streamed), `ended` when it
    ended, `pieces` the streamed events counted. Numbers alone; what cannot be told is left out."""
    obj = _last_figures(body)
    out: dict[str, float] = {}
    load = _number(obj.get("load_duration"))
    prompt = _number(obj.get("prompt_eval_duration"))
    count = _number(obj.get("eval_count"))
    spent = _number(obj.get("eval_duration"))
    if load is not None:
        out["load_s"] = load / NANO
        if prompt is not None:
            out["first_token_s"] = (load + prompt) / NANO
    if "first_token_s" not in out and first is not None:
        out["first_token_s"] = max(first - started, 0.0)
    if count is not None and spent:
        out["tokens"] = count
        seconds = spent / NANO
        if seconds > 0:            # a subnormal duration is 0.0 s here: tokens a second left out (round 9 review)
            out["tokens_per_s"] = count / seconds
    else:
        usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
        tokens = _number(usage.get("completion_tokens"))
        if tokens is None and first is not None and pieces:
            tokens = float(pieces)
        span = ended - (first if first is not None else started)
        if tokens is not None:
            out["tokens"] = tokens
            if span > 0:
                out["tokens_per_s"] = tokens / span
    out["total_s"] = max(ended - started, 0.0)
    return {key: value for key, value in out.items() if math.isfinite(value)}     # finite alone (DR-145)


def timing_line(figures: dict[str, float]) -> str:
    """The one line printed: fixed words and numbers, nothing of a call's words."""
    parts = [f"{key}={int(value)}" if key == "tokens" else f"{key}={value:.2f}"
             for key in ("load_s", "first_token_s", "tokens_per_s", "tokens", "total_s")
             if (value := figures.get(key)) is not None]
    return "model-door: timing " + " ".join(parts)


def _say_timing(figures: dict[str, float]) -> None:
    try:
        print(timing_line(figures), file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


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
            timed = self.command == "POST" and self.path.split("?", 1)[0] in TIMED
            clock = time.monotonic()
            try:
                conn.request(self.command, self.path, body=body, headers=headers)
                answer = conn.getresponse()
                started = True
                timed = timed and answer.status == 200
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
                    whole = answer.read()
                    self.wfile.write(whole)
                    if timed:
                        _say_timing(timing(whole, started=clock, ended=time.monotonic()))
                    return
                # A streamed answer (the model's tokens as they come): passed on chunk by chunk.
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                first, tail, pieces = None, b"", 0
                while True:
                    chunk = answer.read1(65536)
                    if not chunk:
                        break
                    if timed:
                        first = time.monotonic() if first is None else first
                        joined = tail[-8:] + chunk         # an event's mark split across two reads still counts
                        pieces += joined.count(b"data: {") - tail[-8:].count(b"data: {")
                        tail = (tail + chunk)[-TAIL:]
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                if timed:
                    _say_timing(timing(tail, started=clock, ended=time.monotonic(), first=first, pieces=pieces))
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


def time_call(model: str, num_ctx: int, at: tuple[str, int] = ("127.0.0.1", 7430)) -> int:
    """One short timed call through the door (the demo's, DR-145): Ollama's own generate API, which
    carries its figures, with the settings' model and window. The timing line alone is printed."""
    body = json.dumps({"model": model, "prompt": TIME_PROMPT, "stream": False,
                       "options": {"num_ctx": num_ctx}}).encode()
    conn = http.client.HTTPConnection(*at, timeout=UPSTREAM_TIMEOUT)
    clock = time.monotonic()
    try:
        conn.request("POST", "/api/generate", body=body, headers={"Content-Type": "application/json"})
        answer = conn.getresponse()
        whole = answer.read()
    except (OSError, http.client.HTTPException) as exc:
        print(f"model-door: the timed call did not get an answer ({type(exc).__name__})", file=sys.stderr)
        return 1
    finally:
        conn.close()
    if answer.status != 200:
        print(f"model-door: the timed call was answered {answer.status}", file=sys.stderr)
        return 1
    print(timing_line(timing(whole, started=clock, ended=time.monotonic())), flush=True)
    return 0


def _time_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="model_door.py time", description="one short timed call through the door")
    parser.add_argument("--model", default=os.environ.get("PDA_ASSISTANT_MODEL", ""))
    parser.add_argument("--num-ctx", type=int, default=int(os.environ.get("PDA_ASSISTANT_NUM_CTX") or 65536))
    parser.add_argument("--port", type=int, default=7430)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9][a-z0-9._:-]{0,128}", args.model):
        print("model-door: the timed call needs the model's tag (PDA_ASSISTANT_MODEL)", file=sys.stderr)
        return 2
    return time_call(args.model, args.num_ctx, ("127.0.0.1", args.port))


def main(argv: list[str]) -> int:
    if argv[:1] == ["time"]:
        return _time_main(argv[1:])
    if len(argv) != 3 or not argv[0].isdigit() or not argv[2].isdigit():
        print("usage: model_door.py LISTEN_PORT UPSTREAM_HOST UPSTREAM_PORT | model_door.py time [--model TAG] "
              "[--num-ctx N]", file=sys.stderr)
        return 2
    serve(int(argv[0]), (argv[1], int(argv[2]))).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
