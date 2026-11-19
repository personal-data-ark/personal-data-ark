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


# --- a smaller GPU: the tag and the window pass through, and each call's timing (DR-144, DR-145) -------------

def test_the_model_tag_and_the_window_pass_as_they_came(door):
    sent = {"model": "qwen3.5:4b", "prompt": "made-up", "options": {"num_ctx": 98304}, "num_ctx": 98304}
    status, _ = call(door, "POST", "/api/generate", sent)
    assert status == 200 and json.loads(FakeOllama.seen[0][2]) == sent


# What Ollama's own API answers (the figures in nanoseconds), and the OpenAI-style answer Hermes gets.
NATIVE = {"model": "qwen3.5:4b", "response": "SECRET-WORDS of an answer", "done": True,
          "load_duration": 2_500_000_000, "prompt_eval_count": 40, "prompt_eval_duration": 500_000_000,
          "eval_count": 120, "eval_duration": 6_000_000_000, "total_duration": 9_100_000_000}


def test_timing_from_ollamas_own_figures():
    figures = model_door.timing(json.dumps(NATIVE).encode(), started=10.0, ended=19.5)
    assert figures == {"load_s": 2.5, "first_token_s": 3.0, "tokens_per_s": 20.0, "tokens": 120, "total_s": 9.5}
    assert model_door.timing_line(figures) == \
        "model-door: timing load_s=2.50 first_token_s=3.00 tokens_per_s=20.00 tokens=120 total_s=9.50"


def test_timing_of_a_stream_reads_its_last_figures():
    lines = b'{"message":{"content":"SECRET"},"done":false}\n' + json.dumps(NATIVE).encode() + b"\n"
    figures = model_door.timing(lines, started=0.0, first=1.0, ended=9.0)
    assert figures["load_s"] == 2.5 and figures["tokens_per_s"] == 20.0 and figures["first_token_s"] == 3.0


def test_timing_of_an_openai_style_stream_from_the_doors_clock():
    events = (b'data: {"choices":[{"delta":{"content":"SECRET"}}]}\n\n'
              b'data: {"choices":[],"usage":{"prompt_tokens":40,"completion_tokens":50}}\n\ndata: [DONE]\n\n')
    figures = model_door.timing(events, started=0.0, first=2.0, ended=7.0, pieces=51)
    assert figures == {"first_token_s": 2.0, "tokens": 50, "tokens_per_s": 10.0, "total_s": 7.0}
    no_usage = model_door.timing(b'data: {"choices":[{"delta":{"content":"x"}}]}\n\ndata: [DONE]\n\n',
                                 started=0.0, first=1.0, ended=5.0, pieces=8)
    assert no_usage == {"first_token_s": 1.0, "tokens": 8, "tokens_per_s": 2.0, "total_s": 5.0}


@pytest.mark.parametrize("body", [b"", b"not json", b'{"load_duration":"2s","eval_count":true}',
                                  b'{"load_duration":-5,"eval_duration":0,"eval_count":3}', b"[1,2]"])
def test_timing_reads_numbers_alone_and_never_fails(body):
    figures = model_door.timing(body, started=0.0, ended=1.0)
    assert figures == {"total_s": 1.0} or set(figures) <= {"total_s", "tokens"}
    assert set(model_door.timing_line(figures).split(" ", 2)[2].replace("=", " ").split()) <= {
        "total_s", "tokens", "1.00", "3"}


class TimedOllama(FakeOllama):
    """Answers like Ollama: its own API with its figures, the OpenAI-style one streamed with usage."""

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        type(self).seen.append((self.command, self.path, body))
        if self.path == "/v1/chat/completions":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for part in (b'data: {"choices":[{"delta":{"content":"SECRET"}}]}\n\n',
                         b'data: {"choices":[],"usage":{"completion_tokens":2}}\n\n', b"data: [DONE]\n\n"):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.wfile.write(b"0\r\n\r\n")
            return
        out = json.dumps(NATIVE).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = _answer


@pytest.fixture
def timed_door():
    TimedOllama.seen = []
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), TimedOllama)
    front = model_door.serve(0, ("127.0.0.1", upstream.server_address[1]), host="127.0.0.1")
    for server in (upstream, front):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield front.server_address[1]
    for server in (front, upstream):
        server.shutdown()
        server.server_close()


def test_the_door_prints_each_calls_timing_as_numbers_alone(timed_door, capsys):
    assert call(timed_door, "POST", "/api/generate", {"model": "m", "prompt": "SECRET question"})[0] == 200
    status, body = call(timed_door, "POST", "/v1/chat/completions", {"model": "m", "stream": True, "messages": []})
    assert status == 200 and b"SECRET" in body           # the caller gets the answer whole
    assert call(timed_door, "GET", "/api/tags")[0] == 200  # not a model's answer: no timing
    said = capsys.readouterr()
    lines = [line for line in said.err.splitlines() if line]
    assert len(lines) == 2 and all(line.startswith("model-door: timing ") for line in lines), lines
    assert lines[0].startswith("model-door: timing load_s=2.50 first_token_s=3.00 tokens_per_s=20.00 tokens=120 ")
    assert " tokens=2 " in lines[1] and "first_token_s=" in lines[1]
    assert "SECRET" not in said.err + said.out and "question" not in said.err
    for line in lines:
        assert all(part.split("=")[1].replace(".", "").isdigit() for part in line.split(" ")[2:]), line


def test_the_demos_timed_call_through_the_door(timed_door, capsys, monkeypatch):
    """`python model_door.py time`: the settings' model and window from the environment, Ollama's own API,
    one line of numbers on the console; the door's own line on its log."""
    monkeypatch.setenv("PDA_ASSISTANT_MODEL", "qwen3.5:4b")
    monkeypatch.setenv("PDA_ASSISTANT_NUM_CTX", "65536")
    assert model_door.main(["time", "--port", str(timed_door)]) == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("model-door: timing load_s=2.50 first_token_s=3.00 tokens_per_s=20.00 tokens=120 total_s=")
    method, path, sent = TimedOllama.seen[0]
    sent = json.loads(sent)
    assert (method, path) == ("POST", "/api/generate") and sent["model"] == "qwen3.5:4b"
    assert sent["options"] == {"num_ctx": 65536} and sent["stream"] is False and "SECRET" not in out


def test_the_timed_call_says_a_failure_in_its_kind():
    assert model_door.time_call("qwen3.5:4b", 65536, ("127.0.0.1", 9)) == 1
    assert model_door.main(["time", "--model", "Bad Tag;"]) == 2


def test_a_figure_past_a_floats_range_is_left_out_never_a_traceback():
    """The small-GPU review's L3: an int above about 1e308 raised OverflowError in math.isfinite, and two large
    figures could add up to infinity; such a figure is left out and the line stays finite."""
    from assistant import model_door

    assert model_door._number(10 ** 400) is None
    figures = model_door.timing(b'{"load_duration": 1e308, "prompt_eval_duration": 1e308, "eval_count": 5, '
                                b'"eval_duration": 1000000000}', started=0.0, ended=1.0)
    assert all(v != float("inf") for v in figures.values()), figures
    assert "inf" not in model_door.timing_line(figures)


@pytest.mark.parametrize("spent", ["5e-324", "1e-320", "0", "-0.0", "1e-12"])
def test_a_subnormal_or_zero_eval_duration_never_raises(spent):
    """Round 9, privacy's nit: a subnormal `eval_duration` divided by 1e9 is 0.0, and the rate raised
    ZeroDivisionError after the answer was sent; tokens a second are left out, the rest is said."""
    from assistant import model_door

    figures = model_door.timing(b'{"eval_count": 7, "eval_duration": ' + spent.encode() + b"}", started=0.0, ended=1.0)
    assert "tokens_per_s" not in figures or figures["tokens_per_s"] > 0
    assert figures["total_s"] == 1.0 and "inf" not in model_door.timing_line(figures)
