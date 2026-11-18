"""Every wait on the assistant's path, in one place: each outer wait is longer than the worst the
work inside it can take (pda/tests/test_deadlines.py compares them).

    Hermes (the profile, assistant/profile.py)   one model call, one attempt; one tool call
    the gateway (gateway/ask.py, the client)    a question waits for its profile, then for its answer
    the gateway's callers                        the stdio entry; the page's server for a chat

A run Hermes is still in after the gateway stopped waiting keeps its profile closed until Hermes
says the run is over (DR-36, gateway/ask.py `Leases`): the caller is not kept waiting for that.
"""

from __future__ import annotations

# --- Hermes, as each profile sets it: what bounds one run, whatever the model does ------------
MODEL_CALL = 180         # one call to the model (the request's timeout), one attempt, no automatic recovery
TOOL_CALL = 60           # one call to a gateway tool (the gateway answers in well under a second)
TURNS = {"ask": 8, "chat": 10}   # the most model calls in one run (max_turns)
RUN_START = 120          # the run's own start (its MCP connection, the agent) before the first call


def run_cap(profile: str) -> int:
    """The longest one Hermes run can last by its profile's limits."""
    return RUN_START + TURNS[profile] * (MODEL_CALL + TOOL_CALL)


QUIET = MODEL_CALL + TOOL_CALL + 30   # with no word from Hermes: no read for this long after the cap
IDLE_POLL = 2            # seconds between two looks at whether Hermes still runs anything

# --- the gateway ---------------------------------------------------------------------------------
LEASE_WAIT = 60          # a question (or a chat turn) waits this long for its profile to be free
CHECK = 10               # the lock-down check before each use (GET /v1/toolsets)
ANSWER = 270             # the assistant's answer, the check and a redraft included; then `unavailable`
FORGET = 5               # after the answer, Hermes deletes the turn's sessions before the turn returns (DR-94)
GATEWAY_WORK = 30        # the checks before, and placing and logging the answer after
ASK_WORST = LEASE_WAIT + ANSWER + FORGET + GATEWAY_WORK   # the longest an `ask` or a chat turn is in the gateway

# --- the gateway's callers -------------------------------------------------------------------------
STDIO_WAIT = ASK_WORST + 30          # the local stdio entry waits for the gateway's answer
CONNECTOR_WAIT = ASK_WORST + 30      # the connector waits for the gateway's answer to a tool call
CONNECTOR_DEADLINE = CONNECTOR_WAIT + 15   # a call through the connector, from its request to its answer
PAGE_CHAT_WAIT = ASK_WORST + 15      # the page's server waits for the gateway's chat answer
PAGE_CHAT_DEADLINE = PAGE_CHAT_WAIT + 15   # the page's connection for a chat, once its request is read
CHAT_SLOTS = 2           # chats served at once by the page listener, apart from its other requests
