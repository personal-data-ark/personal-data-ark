"""The local entry's `--demo-only` (DR-235): the line the demo installer prints serves a gateway that says `demo` alone.
It asks the listener's health when it starts and before each call: a gateway serving the user's own store (or an
unmarked one) is refused at the start, and a call is never forwarded unless the health has just said `demo`. Without
the flag nothing changes. No store here: the stand-in listener answers the health route and records each call."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from gateway import __main__ as gateway_main
from gateway import api, stdio, words

TOKEN = "stand-in-local-token-0123456789"


class Listener:
    """The local listener's two routes, stood in for: `/v1/health` says `mode` (None: no answer), `/v1/call` answers
    with fixed text; every request's path and whether it carried the token are kept."""

    def __init__(self, mode):
        self.mode, self.seen = mode, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, status: int, body: dict) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.seen.append((self.path, self.headers.get("Authorization") == f"Bearer {TOKEN}"))
                if self.path == "/v1/health" and outer.mode is not None:
                    self._answer(200, {"ok": True, "mode": outer.mode})
                else:
                    self._answer(503, {"ok": False})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                outer.seen.append((self.path, self.headers.get("Authorization") == f"Bearer {TOKEN}"))
                outer.calls.append(body)
                self._answer(200, {"text": "forwarded"})

        self.calls: list = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


@pytest.fixture
def listening(tmp_path):
    made = []
    token_file = tmp_path / "run" / "local.token"
    token_file.parent.mkdir()
    token_file.write_text(TOKEN, encoding="ascii")

    def make(mode):
        made.append(Listener(mode))
        return made[-1], token_file

    yield make
    for each in made:
        each.server.shutdown()
        each.server.server_close()


@pytest.mark.parametrize("mode", ["own", "unmarked"])
def test_a_gateway_serving_another_store_is_refused_at_the_start(mode, listening, capsys):
    listener, token_file = listening(mode)
    code = gateway_main.main(["stdio", "--caller", "desktop", "--demo-only", "--api", listener.url,
                              "--token-file", str(token_file)])
    said = capsys.readouterr()
    assert code == 2 and said.out == "", "nothing served: stdout belongs to the protocol, and it never began"
    assert f"serves the {mode} store, not the made-up life" in said.err and TOKEN not in said.err
    assert listener.seen == [("/v1/health", True)] and listener.calls == []


@pytest.mark.parametrize("mode", ["own", "unmarked", None])
def test_a_call_is_never_forwarded_unless_the_health_just_said_demo(mode, listening, capsys):
    listener, token_file = listening(mode)
    forwarder = stdio.Forwarder("desktop", listener.url, token_file, demo_only=True)
    text = forwarder.call("get_details", {"domain": "errands", "purpose": "the week"})
    assert text.startswith(words.UNAVAILABLE) and words.parse_footer(text)["status"] == "unavailable"
    assert listener.calls == [] and [p for p, _ in listener.seen] == ["/v1/health"]
    assert "not the made-up life: the call was not forwarded" in capsys.readouterr().err


def test_beside_a_demo_gateway_each_call_asks_the_health_then_goes_on_as_desktop(listening):
    listener, token_file = listening("demo")
    forwarder = stdio.Forwarder("desktop", listener.url, token_file, demo_only=True)
    assert stdio.refused_at_start(forwarder) is None
    for _ in range(2):
        assert forwarder.call("get_details", {"domain": "errands", "purpose": "the week"}) == "forwarded"
    assert [p for p, _ in listener.seen] == ["/v1/health"] + ["/v1/health", "/v1/call"] * 2
    assert all(ok for _, ok in listener.seen), "the token goes to the container's own listener alone"
    assert [c["caller"] for c in listener.calls] == ["desktop", "desktop"]


def test_the_gateway_turning_own_mid_session_stops_the_next_call(listening):
    listener, token_file = listening("demo")
    forwarder = stdio.Forwarder("desktop", listener.url, token_file, demo_only=True)
    assert forwarder.call("get_details", {"domain": "errands", "purpose": "x"}) == "forwarded"
    listener.mode = "own"
    assert forwarder.call("get_details", {"domain": "errands", "purpose": "x"}).startswith(words.UNAVAILABLE)
    assert len(listener.calls) == 1


def test_a_gateway_that_does_not_answer_yet_is_not_refused_at_the_start(listening):
    listener, token_file = listening(None)
    assert stdio.refused_at_start(stdio.Forwarder("desktop", listener.url, token_file, demo_only=True)) is None


def test_without_the_flag_nothing_changes(listening):
    listener, token_file = listening("own")
    forwarder = stdio.Forwarder("desktop", listener.url, token_file)
    assert stdio.refused_at_start(forwarder) is None
    assert forwarder.call("get_details", {"domain": "errands", "purpose": "x"}) == "forwarded"
    assert [p for p, _ in listener.seen] == ["/v1/call"], "no health asked: the entry as stage E built it"



def test_each_call_with_the_flag_says_demo_only_and_without_it_says_nothing(listening):
    listener, token_file = listening("demo")
    stdio.Forwarder("desktop", listener.url, token_file, demo_only=True).call("get_details", {"purpose": "x"})
    stdio.Forwarder("desktop", listener.url, token_file).call("get_details", {"purpose": "x"})
    assert [c.get("demo_only") for c in listener.calls] == [True, None]
    assert "demo_only" not in listener.calls[1], "the entry without the flag sends the body stage E built"


# --- the listener's own half (DR-253): a call that says demo_only is refused unless the listener serves demo ---------

class _Conn:
    """The callers table, stood in for: every caller asked is local."""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params):
        return self

    def fetchone(self):
        return ("local",)


class _Gateway:
    """The gateway's core, stood in for: each call it is handed is kept and answered with fixed text."""

    def __init__(self):
        self.calls = []

    def call(self, caller, session, tool, arguments):
        self.calls.append((caller, tool))
        return SimpleNamespace(text="answered", fields={"status": "ok"})


@pytest.fixture
def local_listener(tmp_path):
    made = []

    def make(mode):
        token_file = tmp_path / f"{mode}.token"
        server = api.LocalListener(("127.0.0.1", 0), _Gateway(), api.make_token(token_file), _Conn, mode=mode)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        made.append(server)
        return server, token_file

    yield make
    for server in made:
        server.shutdown()
        server.server_close()


def _post(server, token_file, body: dict) -> tuple[int, dict]:
    request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/v1/call",
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {token_file.read_text(encoding='ascii')}"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


CALL = {"caller": "desktop", "session": "s-12345678", "tool": "get_details",
        "arguments": {"domain": "errands", "purpose": "x"}}


@pytest.mark.parametrize("mode", ["own", "unmarked"])
def test_the_listener_refuses_a_demo_only_call_unless_it_serves_demo(mode, local_listener):
    server, token_file = local_listener(mode)
    assert _post(server, token_file, {**CALL, "demo_only": True}) == (409, {"error": "not-demo"})
    assert server.gateway.calls == [], "the gateway's core is never handed the call"
    assert _post(server, token_file, CALL)[0] == 200, "a call that does not say demo_only goes on as before"
    assert _post(server, token_file, {**CALL, "demo_only": False})[0] == 200


def test_the_listener_serving_demo_answers_a_demo_only_call(local_listener):
    server, token_file = local_listener("demo")
    assert _post(server, token_file, {**CALL, "demo_only": True}) == (200, {"text": "answered",
                                                                           "fields": {"status": "ok"}})
    assert server.gateway.calls == [("desktop", "get_details")]


@pytest.mark.parametrize("said", ["yes", 1, None, []])
def test_demo_only_that_is_not_true_or_false_is_a_bad_request(said, local_listener):
    server, token_file = local_listener("demo")
    assert _post(server, token_file, {**CALL, "demo_only": said}) == (400, {"error": "bad-request"})
    assert server.gateway.calls == []


def test_the_entry_with_the_flag_is_refused_by_a_listener_that_turned_own_between_the_health_and_the_call(
        local_listener, capsys):
    """The two halves together: the health said demo, then the listener serves another store; the call itself is
    refused at the listener, and the client is answered as unavailable."""
    server, token_file = local_listener("demo")
    forwarder = stdio.Forwarder("desktop", f"http://127.0.0.1:{server.server_address[1]}", token_file, demo_only=True)
    real = forwarder.mode
    forwarder.mode = lambda: (real(), setattr(server, "mode", "own"))[0]
    text = forwarder.call("get_details", {"domain": "errands", "purpose": "x"})
    assert text.startswith(words.UNAVAILABLE) and server.gateway.calls == []
    assert "the gateway refused the call: it does not serve the made-up life" in capsys.readouterr().err
