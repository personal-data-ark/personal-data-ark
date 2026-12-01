"""The mock AI's page (docs/designs/mock-ai-page.md, sections 5 to 7; DR-310), its server against the stand-in
gateway (demo/tests/fake_ark.py), as test_narrate.py drives the window: no Docker, no model, no port of the demo's
(7403, 7405, 7406) bound.

Section 5: each step's script calls sent through the page's API, and each state of its verdicts (`passed`,
`in-progress`, `failed`, steps done out of order, started again), read back as the tour's gate reads them
(`narrate.verdicts_of`) and as the guide does (`--last --json --step`), which runs nothing. Section 6: the 403s
before any route (no key, another key, another `Host`, a missing, `null` or foreign `Origin`), a form's body
refused, the headers on every response; no answer's text in `verdicts.json`, `last.json`, stdout or stderr, and no
token in the API's answers; INS-17's "no made-up name below full" over the page's API; INS-19's "127.0.0.1 alone" for
a whole sign-in through the connector in this process."""

from __future__ import annotations

import http.client
import json
import socket
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from demo import mockai, narrate, script, walkthrough
from demo.tests.fake_ark import BASICS, HEADLINE, SUMMARY, FakeArk
from pda.install import codes, engine

MADE_UP = walkthrough.made_up_people()
RELEASED = next(v for v in MADE_UP if "@" in v)
TOKEN = "mockai-page-marker-K3W9-access"            # made up: never in an answer of the API
KEY = "page-key-made-up-7Q2X"                        # made up: the run's key
CONNECTOR = "http://127.0.0.1:7499"                  # never bound: the stand-in session answers


class Client:
    def __init__(self, port: int):
        self.port = port
        self.origin = f"http://127.0.0.1:{port}"

    def raw(self, method: str, path: str, body=None, *, key: str | None = KEY, host: str | None = None,
            origin: str | None = "", ctype: str = "application/json") -> tuple[int, dict, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if key is not None:
            headers[mockai.KEY_HEADER] = key
        if method == "POST":
            if origin is not None:
                headers["Origin"] = origin or self.origin
            headers["Content-Type"] = ctype
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        try:
            conn.request(method, path, body=data, headers=headers)
            r = conn.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
        finally:
            conn.close()

    def post(self, path: str, body: dict) -> dict:
        status, _, raw = self.raw("POST", path, body)
        assert status == 200, (status, raw)
        return json.loads(raw)

    def send(self, step: str, call: str) -> dict:
        return self.post("/api/send", {"step": step, "call": call})

    def state(self) -> dict:
        status, _, raw = self.raw("GET", "/api/state")
        assert status == 200
        return json.loads(raw)


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The page's server on a port the system picks, against the stand-in: narrate.ready stood in for, signed in."""
    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    monkeypatch.setattr(narrate, "ready", lambda clone: CONNECTOR)
    clone = engine.Clone(root)
    narrate.keep_tokens(clone, {"access_token": TOKEN, "refresh_token": TOKEN + "-r", "expires_in": 3600})
    ark = FakeArk(released=RELEASED)
    monkeypatch.setattr(narrate, "SESSION", ark.session)
    said: list[str] = []
    server, state = mockai.serve(clone, 0, KEY, said.append)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    yield SimpleNamespace(ark=ark, clone=clone, client=Client(server.server_address[1]), said=said, page=state,
                          server=server, root=root)
    server.shutdown()
    server.server_close()


class SimpleNamespace:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _state_of(p, step: str) -> str:
    return narrate.verdicts_of(p.clone, step).state


def _files(root: Path) -> str:
    folder = root / "build" / "install" / "mock-ai"
    return "".join(f.read_text(encoding="utf-8", errors="replace") for f in folder.iterdir()
                   if f.is_file() and f.name != "tokens.json")


# --- section 5: each step's verdicts ---------------------------------------------------------------------------------

def test_levels_passes_once_the_same_question_comes_back_at_another_level(page):
    first = page.client.send("levels", "s2.before")
    assert first["answer"] == SUMMARY["mail"] + first["answer"][len(SUMMARY["mail"]):], "the answer, whole"
    assert first["crossed"]["level"] == "summary" and first["step"]["state"] == "in-progress"
    assert first["said"] == narrate.SAID["summary"] and first["compare"] is None
    assert _state_of(page, "levels") == "in-progress"
    again = page.client.send("levels", "s2.before")            # Ask again, nothing changed on Domains
    assert again["compare"] == "the same as the last answer" and again["step"]["state"] == "in-progress"
    page.ark.levels["mail"] = "basics"                          # the user, on Domains
    after = page.client.send("levels", "s2.before")
    assert after["step"]["state"] == "passed" and "level: summary -> basics" in after["compare"]
    assert "people: 0 -> 2" in after["compare"]
    assert HEADLINE in after["answer"]
    v = narrate.verdicts_of(page.clone, "levels")
    assert v.state == "passed" and v.code == "narrate.passed" and isinstance(v.at, int)
    assert [c for _, c, _ in page.ark.calls] == ["get_details"] * 3
    assert all(a == {"domain": "mail", "purpose": script.PURPOSE} for _, _, a in page.ark.calls), "the script's call"


def test_ticket_passes_beyond_then_released_then_collected_and_the_detail_shows_once(page):
    beyond = page.client.send("ticket", "s1.beyond")
    assert beyond["crossed"]["ticket"] is True and beyond["crossed"]["reason"] == "beyond-ask"
    kinds = [k for _, _, k in beyond["marks"]]
    assert "ticket" in kinds and "contact placeholder" in kinds
    s, e, _ = next(m for m in beyond["marks"] if m[2] == "ticket")
    assert beyond["answer"][s:e] == "t-1", "the mark is placed on the gateway's own text"
    waiting = page.client.send("ticket", "collect")
    assert waiting["crossed"]["status"] == "waiting" and waiting["step"]["state"] == "in-progress"
    page.ark.approve()                                          # Send once, on Approvals
    released = page.client.send("ticket", "collect")
    collected = page.client.send("ticket", "collect")
    assert RELEASED in released["answer"] and RELEASED not in collected["answer"]
    assert collected["crossed"]["status"] == "collected" and collected["step"]["state"] == "passed"
    assert [a.get("ticket") for _, t, a in page.ark.calls if t == "get_answer"] == ["t-1"] * 3
    assert RELEASED not in _files(page.root) and "t-1" not in _files(page.root)


def test_collect_without_a_ticket_asks_nothing(page):
    status, _, raw = page.client.raw("POST", "/api/send", {"step": "ticket", "call": "collect"})
    assert status == 409 and page.ark.calls == []


def test_switch_passes_refused_then_answered_and_an_answer_before_counts_for_nothing(page):
    assert page.client.send("switch", "s5.refused")["step"]["state"] == "in-progress"   # before: answered
    page.ark.switch(False)
    refused = page.client.send("switch", "s5.refused")
    assert refused["crossed"]["reason"] == "connector-off" and refused["said"] == narrate.SAID["connector-off"]
    assert refused["step"]["state"] == "in-progress"
    page.ark.switch(True)
    assert page.client.send("switch", "s5.refused")["step"]["state"] == "passed"
    kept = mockai.read_verdicts(page.clone)["steps"]["switch"]
    assert [c["id"] for c in kept["calls"]] == ["s5.before", "s5.refused", "s5.answered"]


@pytest.mark.parametrize("step,call", [("plate", "s3.plate"), ("ask", "s1.ask")])
def test_plate_and_ask_pass_on_one_answer(page, step, call):
    out = page.client.send(step, call)
    assert out["step"]["state"] == "passed" and _state_of(page, step) == "passed"
    assert out["call"] == narrate.shown_call(*_tool_and_arguments(call))


def _tool_and_arguments(call: str):
    item = script.BY_ID[call]
    return item.tool, item.arguments({})


def test_ins17_a_made_up_name_below_full_fails_the_step_and_start_again_clears_it(page, monkeypatch):
    real = page.ark.answer

    def leaky(caller, tool, arguments):
        return real(caller, tool, arguments).replace("Person A", MADE_UP[0], 1)

    page.ark.levels["mail"] = "basics"
    monkeypatch.setattr(page.ark, "answer", leaky)
    out = page.client.send("levels", "s2.before")
    assert out["step"]["state"] == "failed"
    v = narrate.verdicts_of(page.clone, "levels")
    assert v.state == "failed" and v.code == "narrate.failed" and "below full" in v.values["said"]
    assert page.client.post("/api/start-again", {"step": "levels"}) == {"step": "levels", "state": "none"}
    assert _state_of(page, "levels") == "none"


def test_steps_done_out_of_order_keep_their_own_verdicts(page):
    page.client.send("plate", "s3.plate")
    page.client.send("levels", "s2.before")
    page.client.send("ask", "s1.ask")
    assert [_state_of(page, s) for s in ("plate", "levels", "ask", "switch")] == [
        "passed", "in-progress", "passed", "none"]
    page.client.send("plate", "s3.plate")                      # done twice
    assert _state_of(page, "plate") == "passed"


def test_free_questions_are_counted_never_listed_and_decide_no_step(page):
    out = page.client.post("/api/send", {"tool": "get_details", "domain": "calendar"})
    assert out["answer"].startswith(SUMMARY["calendar"]) and "step" not in out
    typed = "What is on my mind? <script>alert(1)</script>"
    page.client.post("/api/send", {"tool": "ask", "question": typed})
    assert [a["purpose"] for _, _, a in page.ark.calls] == [mockai.FREE_PURPOSE] * 2
    kept = mockai.read_verdicts(page.clone)
    assert kept["free"] == {"count": 2, "levels": {"summary": 2}, "refused": 0} and kept["steps"] == {}
    assert typed not in _files(page.root) and "calendar" not in json.dumps(kept["free"])
    for bad in ({"tool": "get_details", "domain": "kitchen"}, {"tool": "ask", "question": " "},
                {"tool": "ask", "question": "x" * 501}, {"tool": "get_answer"}, {"step": "levels", "call": "s1.ask"}):
        assert page.client.raw("POST", "/api/send", bad)[0] == 400, bad
    assert len(page.ark.calls) == 2


def test_the_guide_reads_a_steps_verdicts_with_step_and_runs_nothing(page, capsys, monkeypatch):
    page.ark.levels["mail"] = "basics"
    page.client.send("levels", "s2.before")
    page.client.send("plate", "s3.plate")
    import socket as _socket

    def no_way_out(*a, **k):
        raise AssertionError("--last --step opened a connection")

    monkeypatch.setattr(_socket, "create_connection", no_way_out)
    monkeypatch.setattr("subprocess.run", no_way_out)
    code = narrate.main(["--last", "--json", "--step", "plate"])
    env = json.loads(capsys.readouterr().out)
    assert code == 0 and env["command"] == "demo.narrate --last --step plate"
    assert [f["code"] for f in env["findings"]] == ["narrate.passed"]
    assert env["data"]["state"] == "passed" and env["data"]["calls"][0]["id"] == "s3.plate"
    code = narrate.main(["--last", "--json", "--step", "levels"])
    env = json.loads(capsys.readouterr().out)
    assert code == 1 and [f["code"] for f in env["findings"]] == ["narrate.on-the-page"]
    assert script.SEEN["level"] in env["findings"][0]["message"]
    code = narrate.main(["--last", "--json", "--step", "switch"])
    env = json.loads(capsys.readouterr().out)
    assert code == 1 and [f["code"] for f in env["findings"]] == ["narrate.no-last"]
    said = json.dumps(env)
    for text in [*SUMMARY.values(), *BASICS.values(), HEADLINE, TOKEN, "Person A"]:
        assert text not in said


def test_last_without_step_says_the_last_thing_the_page_did(page, capsys):
    page.client.send("plate", "s3.plate")
    code = narrate.main(["--last", "--json"])
    env = json.loads(capsys.readouterr().out)
    assert code == 0 and env["data"]["step"] == "plate" and env["data"]["page"] is True


def test_the_page_holds_the_lock_and_a_narrate_step_is_refused_while_it_runs(page, capsys):
    with narrate.one_at_a_time(page.clone, "page"):
        assert narrate.page_state(page.clone) == "running"
        code = narrate.main(["levels", "--json"])
        env = json.loads(capsys.readouterr().out)
        assert code == 2 and env["findings"][0]["code"] == "narrate.running"
        assert "the mock AI's page is running already" in env["findings"][0]["message"]
    assert narrate.page_state(page.clone) == "stopped"


def test_a_refusal_before_a_send_is_said_in_words_and_asks_nothing(page, monkeypatch):
    def down(clone):
        raise engine.Refusal("narrate.demo-down", exit=1, why="compose lists no pda")

    monkeypatch.setattr(narrate, "ready", down)
    out = page.client.send("levels", "s2.before")
    assert out["refused"]["code"] == "narrate.demo-down" and "not running" in out["refused"]["message"]
    assert page.ark.calls == [] and _state_of(page, "levels") == "none"


def test_signed_out_a_send_asks_nothing_and_says_so(page):
    assert page.client.post("/api/sign-out", {}) == {"deleted": True}
    assert not narrate.tokens_path(page.clone).exists()
    out = page.client.send("levels", "s2.before")
    assert out["refused"]["code"] == "narrate.signed-out" and page.ark.calls == []
    assert page.client.state()["sign_in"]["state"] == "signed-out"


def test_stop_ends_the_server(page):
    assert page.client.post("/api/stop", {}) == {"stopping": True}
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", page.client.port), timeout=0.1):
                pass
        except OSError:
            break
        threading.Event().wait(0.05)
    page.server.server_close()


# --- section 6: only this tab drives it ----------------------------------------------------------------------------

def _refused_before_any_route(page, status_wanted: int, **kw) -> None:
    status, headers, body = page.client.raw("POST", "/api/send", kw.pop("body", {"step": "plate", "call": "s3.plate"}),
                                            **kw)
    assert status == status_wanted and body == b"", (status, body)
    assert page.ark.calls == []
    _holds_the_headers(headers)


@pytest.mark.parametrize("kw", [{"key": None}, {"key": "another-key"}, {"key": KEY[:-1]},
                                {"host": "evil.example:7406"}, {"host": "127.0.0.1:7406"}, {"host": "[::1]"},
                                {"origin": None}, {"origin": "null"}, {"origin": "http://evil.example"},
                                {"origin": "http://127.0.0.1:7403"}])
def test_a_request_without_the_key_the_host_or_the_origin_is_a_bare_403(page, kw):
    if kw.get("host") == "127.0.0.1:7406" and page.client.port == 7406:
        pytest.skip("the system picked 7406")
    _refused_before_any_route(page, 403, **kw)


def test_a_forms_body_is_refused(page):
    _refused_before_any_route(page, 415, body=b"step=plate&call=s3.plate", ctype="application/x-www-form-urlencoded")
    _refused_before_any_route(page, 415, body=b"step=plate", ctype="text/plain")


def test_localhost_is_this_address_too(page):
    port = page.client.port
    status, _, _ = page.client.raw("POST", "/api/send", {"step": "plate", "call": "s3.plate"},
                                   host=f"localhost:{port}", origin=f"http://localhost:{port}")
    assert status == 200


def test_the_state_needs_the_key_and_holds_no_token(page):
    assert page.client.raw("GET", "/api/state", key=None)[0] == 403
    assert page.client.raw("GET", "/api/state", key="wrong")[0] == 403
    state = page.client.state()
    assert state["caller"] == "claude" and state["sign_in"]["state"] == "signed-in"
    assert [s["step"] for s in state["steps"]] == list(mockai.PAGE_STEPS)
    assert TOKEN not in json.dumps(state)


def _holds_the_headers(headers: dict) -> None:
    for name, value in mockai.HEADERS.items():
        assert headers.get(name.lower()) == value, name
    assert headers["referrer-policy"] == "same-origin"


@pytest.mark.parametrize("method,path", [("GET", "/api/state"), ("GET", "/nothing"), ("GET", "/api/nothing"),
                                         ("GET", "/ark-demo/callback?state=x&code=y"), ("PUT", "/api/send")])
def test_every_response_carries_the_headers(page, method, path):
    _, headers, _ = page.client.raw(method, path)
    _holds_the_headers(headers)


def test_no_answers_text_on_stdout_stderr_or_in_any_file_it_keeps(page, capsys):
    page.ark.levels["mail"] = "basics"
    texts = [page.client.send("levels", "s2.before")["answer"], page.client.send("ticket", "s1.beyond")["answer"],
             page.client.send("plate", "s3.plate")["answer"], page.client.send("ask", "s1.ask")["answer"]]
    said = capsys.readouterr()
    kept = _files(page.root)
    for text in texts:
        for line in (ln for ln in text.splitlines() if len(ln) > 12 and not ln.startswith(("given_at", "data_as_of"))):
            if any(ch.isalpha() for ch in line) and not line.startswith(("status:", "level:", "reason:", "contract")):
                assert line not in said.out + said.err + "".join(page.said), line
                assert line not in kept, line
    assert TOKEN not in kept


def test_every_code_it_gives_is_registered():
    import inspect
    import re

    found = set(re.findall(r'"((?:narrate|install)\.[a-z-]+)"', inspect.getsource(mockai)))
    assert found and found <= set(codes.REGISTRY)


# --- INS-19: a whole sign-in through the page, 127.0.0.1 alone -----------------------------------------------------

def test_ins19_a_whole_sign_in_through_the_page_reaches_127_0_0_1_alone(tmp_path, monkeypatch):
    """The sign-in for real, against the connector in this process (connector/tests' Running), started from the
    page's API, the browser and the user's taps played by a thread: every host it looks up or connects to is
    127.0.0.1, the connector's redirect comes back to the page's own callback, the tokens are kept and never shown."""
    from connector.oauth import DEMO_MOCK, Provider
    from connector.tests.conftest import Running

    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    clone = engine.Clone(root)
    server, page = mockai.serve(clone, 0, KEY, lambda text: None)
    port = server.server_address[1]
    callback = f"http://127.0.0.1:{port}/ark-demo/callback"
    mock = Provider(name=DEMO_MOCK.name, client_ids=DEMO_MOCK.client_ids, callbacks=(callback,), demo=True)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    client = Client(port)
    hosts = []
    real_getaddrinfo, real_connect = socket.getaddrinfo, socket.socket.connect

    def getaddrinfo(host, *a, **k):
        hosts.append(host)
        return real_getaddrinfo(host, *a, **k)

    def connect(self, address):
        hosts.append(address[0] if isinstance(address, tuple) else address)
        return real_connect(self, address)

    try:
        with Running(tmp_path / "connector", providers=(*__import__("connector.oauth").oauth.PROVIDERS, mock)) as r:
            monkeypatch.setattr(narrate, "ready", lambda clone: r.public)
            monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
            monkeypatch.setattr(socket.socket, "connect", connect)
            address = client.post("/api/sign-in", {})["open"]
            assert client.state()["sign_in"]["state"] == "waiting"
            with httpx.Client(follow_redirects=False, timeout=30, trust_env=False) as b:
                query = {k: v[0] for k, v in parse_qs(urlparse(address).query).items()}
                assert query["redirect_uri"] == callback and query["client_id"] == narrate.CLIENT_ID
                assert "/authorize/pair?" in b.get(address).headers["location"]
                wait = b.post(r.public + "/authorize", data={**query, "pairing": r.link.pairing})
                r.link.cards[r.link.consents[-1]["card"]] = "approved"     # the user's Allow, on the page
                location = wait.headers["location"]
                back = b.get(location if location.startswith("http") else r.public + location)
                landed = b.get(back.headers["location"])
            assert landed.status_code == 200 and b"Signed in as claude" in landed.content
            state = client.state()
            monkeypatch.setattr(socket, "getaddrinfo", real_getaddrinfo)
            monkeypatch.setattr(socket.socket, "connect", real_connect)
            assert state["sign_in"]["state"] == "signed-in" and state["sign_in"]["tools"] == 3
            kept = narrate.read_tokens(clone)
            assert r.store.token(kept["access_token"], "access")["caller"] == "claude"
            assert kept["access_token"] not in json.dumps(state)
            assert narrate.verdicts_of(clone, "sign-in").state == "passed"
            # the callback is the sign-in's once: the same state again, or another, is a 404
            assert client.raw("GET", "/ark-demo/callback?" + urlparse(back.headers["location"]).query)[0] == 404
    finally:
        server.shutdown()
        server.server_close()
    assert hosts and set(hosts) <= {"127.0.0.1"}, set(hosts)


def test_a_refused_sign_in_is_said_and_keeps_nothing(page):
    page.client.post("/api/sign-out", {})
    address = page.client.post("/api/sign-in", {})["open"]
    state = parse_qs(urlparse(address).query)["state"][0]
    status, _, _ = page.client.raw("GET", f"/ark-demo/callback?state={state}&error=access_denied")
    assert status == 200
    sign = page.client.state()["sign_in"]
    assert sign["state"] == "declined" and "access_denied" in sign["said"]
    assert not narrate.tokens_path(page.clone).exists()
    v = narrate.verdicts_of(page.clone, "sign-in")
    assert v.state == "failed" and v.code == "narrate.declined"
