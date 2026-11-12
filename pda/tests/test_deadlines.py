"""Each wait on the assistant's path is longer than the worst the work inside it can take
(pda/deadlines.py): the stdio entry and the page's server outwait the gateway, the gateway's wait
for the assistant covers the check and a redraft, Hermes's own limits are the profile's, and the
page listener answers its other pages while chats run."""

from __future__ import annotations

import inspect

from assistant import client, profile
from gateway import ask, core, page_api, stdio
from pda import deadlines
from web import server


def test_each_outer_wait_is_longer_than_the_worst_inside_it():
    inside = deadlines.LEASE_WAIT + deadlines.ANSWER + deadlines.GATEWAY_WORK
    assert deadlines.ASK_WORST == inside
    assert inspect.signature(stdio.Forwarder).parameters["timeout"].default == deadlines.STDIO_WAIT > inside
    assert server.CHAT_TIMEOUT == deadlines.PAGE_CHAT_WAIT > inside
    assert server.CHAT_DEADLINE == deadlines.PAGE_CHAT_DEADLINE > server.CHAT_TIMEOUT
    assert core.Config.__dataclass_fields__["ask_wait"].default == ask.ASK_WAIT == deadlines.LEASE_WAIT


def test_the_assistants_answer_is_one_deadline_the_check_and_a_redraft_included():
    made = client.HermesClient("http://assistant:7420", "unused")
    assert made.timeout == deadlines.ANSWER and deadlines.CHECK < deadlines.ANSWER
    source = inspect.getsource(client.HermesClient.complete)
    assert "end = time.monotonic() + self.timeout" in source and "timeout=left" in source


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


def test_chats_cannot_take_the_page_listeners_every_slot():
    assert page_api.CHAT_SLOTS == deadlines.CHAT_SLOTS < page_api.MAX_CONNECTIONS
    source = inspect.getsource(page_api.PageListener.__init__)
    assert "BoundedSemaphore(MAX_CONNECTIONS + CHAT_SLOTS)" in source and "BoundedSemaphore(CHAT_SLOTS)" in source
