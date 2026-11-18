"""Each wait on the assistant's path is longer than the worst the work inside it can take
(pda/deadlines.py), tested by what each part does: the stdio entry and the page's server outwait
the gateway, the assistant's answer is one deadline in all (a redraft and a server that sends a
byte now and then included), Hermes's own limits are the profile's, and the page listener answers
its other pages while chats hold every chat slot."""

from __future__ import annotations

import http.client
import inspect
import json
import threading
import time
from types import SimpleNamespace

import pytest

from assistant import client, profile
from assistant.client import AssistantError
from gateway import ask, core, page_api, stdio
from pda import deadlines
from web import server


def test_each_outer_wait_is_longer_than_the_worst_inside_it():
    inside = deadlines.LEASE_WAIT + deadlines.ANSWER + deadlines.FORGET + deadlines.GATEWAY_WORK
    assert deadlines.ASK_WORST == inside
    assert inspect.signature(stdio.Forwarder).parameters["timeout"].default == deadlines.STDIO_WAIT > inside
    assert server.CHAT_TIMEOUT == deadlines.PAGE_CHAT_WAIT > inside
    assert server.CHAT_DEADLINE == deadlines.PAGE_CHAT_DEADLINE > server.CHAT_TIMEOUT
    assert core.Config.__dataclass_fields__["ask_wait"].default == ask.ASK_WAIT == deadlines.LEASE_WAIT


class SlowHermes:
    """An opener standing in for Hermes's API server: the lock-down check answers at once; each
    answer comes after `delay` seconds (ignoring the socket's timeout, as a server that sends a byte
    now and then makes urllib do), the first `reasoning` of them in reasoning alone."""

    def __init__(self, delay: float, reasoning: int = 0):
        self.delay, self.reasoning, self.asked = delay, reasoning, 0

    def open(self, request, timeout):
        if request.full_url.endswith("/v1/toolsets"):
            return self._answer({"data": []})
        if "/api/sessions" in request.full_url:      # Hermes's list and its deletes answer at once
            return self._answer({"data": []} if request.get_method() == "GET" else {"deleted": True})
        self.asked += 1
        time.sleep(self.delay)
        if self.asked <= self.reasoning:
            message = {"content": "thinking about it", "reasoning_content": "thinking about it"}
        else:
            message = {"content": "Two messages wait on a reply."}
        return self._answer({"choices": [{"message": message}]})

    @staticmethod
    def _answer(doc):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, most):
                return json.dumps(doc).encode()

        return Response()


@pytest.fixture
def key(tmp_path):
    path = tmp_path / "api.key"
    path.write_text("made-up-key", encoding="ascii")
    return path


def test_the_assistants_answer_is_one_deadline_the_check_and_a_redraft_included(key):
    assert client.HermesClient("http://assistant:7420", key).timeout == deadlines.ANSWER > deadlines.CHECK
    # A redraft fits in what is left of the one deadline, never a deadline of its own.
    made = client.HermesClient("http://assistant:7420", key, timeout=1.0, opener=SlowHermes(0.6, reasoning=1))
    started = time.monotonic()
    with pytest.raises(AssistantError) as raised:
        made.complete([{"role": "user", "content": "hello"}])
    assert time.monotonic() - started < 1.6 and raised.value.outstanding
    # A server that answers in a trickle (urllib's timeout is per socket operation) is given up on.
    made = client.HermesClient("http://assistant:7420", key, timeout=0.5, opener=SlowHermes(5.0))
    started = time.monotonic()
    with pytest.raises(AssistantError, match="TimeoutError"):
        made.complete([{"role": "user", "content": "hello"}])
    assert time.monotonic() - started < 1.2
    # In time, the answer.
    made = client.HermesClient("http://assistant:7420", key, timeout=2.0, opener=SlowHermes(0.1, reasoning=1))
    assert made.complete([{"role": "user", "content": "hello"}]) == "Two messages wait on a reply."


def test_hermes_runs_within_its_profiles_limits_and_the_drain_outlasts_them():
    for role in profile.ROLES:
        config = profile.config(role, "qwen3.5:9b")
        assert config["agent"]["max_turns"] == deadlines.TURNS[role]
        assert config["agent"]["api_max_retries"] == 1 and config["agent"]["auto_recovery_cycles"] == 0
        timeouts = config["providers"]["custom"]
        assert timeouts["request_timeout_seconds"] == timeouts["stale_timeout_seconds"] == deadlines.MODEL_CALL
        assert config["mcp_servers"]["ark"]["timeout"] == deadlines.TOOL_CALL
        assert set(config["timeouts"]["tools"].values()) == {deadlines.TOOL_CALL}
        assert deadlines.run_cap(role) >= deadlines.TURNS[role] * (deadlines.MODEL_CALL + deadlines.TOOL_CALL)
        assert ask.Leases().cap[role] == deadlines.run_cap(role)
    assert deadlines.QUIET > deadlines.MODEL_CALL + deadlines.TOOL_CALL


TOKEN = "made-up-page-token-for-tests"


def _call(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = json.dumps(body).encode() if body is not None else None
    conn.request(method, path, body=data, headers={"Authorization": f"Bearer {TOKEN}",
                                                   "Content-Type": "application/json"})
    resp = conn.getresponse()
    out = resp.status, json.loads(resp.read() or b"null")
    conn.close()
    return out


def test_chats_cannot_take_the_page_listeners_every_slot(monkeypatch):
    """With every chat slot held by a chat that is still answering, a further chat is refused 409
    busy and the other pages are still answered."""
    assert page_api.CHAT_SLOTS == deadlines.CHAT_SLOTS < page_api.MAX_CONNECTIONS
    release, started = threading.Event(), threading.Semaphore(0)

    def converse(gateway, messages):
        started.release()
        release.wait(10)
        return {"text": "done", "proposals": [], "reads": []}

    monkeypatch.setattr(page_api.ask, "converse", converse)
    gateway = SimpleNamespace(config=SimpleNamespace(clock=lambda: None, log=None))
    listener = page_api.PageListener(("127.0.0.1", 0), gateway, TOKEN, trusted_peers=("127.0.0.1",))
    threading.Thread(target=listener.serve_forever, daemon=True).start()
    port = listener.server_address[1]
    chats = [threading.Thread(target=_call, args=(port, "POST", "/v1/page/chat",
                                                  {"messages": [{"role": "user", "text": "hi"}]}), daemon=True)
             for _ in range(page_api.CHAT_SLOTS)]
    try:
        for each in chats:
            each.start()
        for _ in chats:
            assert started.acquire(timeout=5)
        assert _call(port, "POST", "/v1/page/chat", {"messages": [{"role": "user", "text": "hi"}]}) == (
            409, {"error": "busy"})
        for _ in range(page_api.MAX_CONNECTIONS + 2):
            assert _call(port, "GET", "/v1/health") == (200, {"ok": True, "mode": "own"})
    finally:
        release.set()
        for each in chats:
            each.join(5)
        listener.shutdown()
        listener.server_close()
