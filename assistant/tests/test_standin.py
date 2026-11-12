"""The stand-in model server's script: an errand to add becomes propose_errand with its date worked
out from today; mail, calendar and errand words a get_details call; tool results become an answer
from the records' lines. Over HTTP it answers whole or streamed, and keeps every request."""

from __future__ import annotations

import json
import threading
import urllib.request

import pytest

from assistant.tests import standin

TOOLS = ["mcp_ark_get_details", "mcp_ark_propose_errand"]
SYSTEM = {"role": "system", "content": "Today is Monday 2026-10-05."}


def test_an_errand_to_add_is_proposed_with_its_date():
    plan = standin.decide([SYSTEM, {"role": "user", "content": "pick up dry cleaning, Friday"}], TOOLS)
    assert plan == {"tool": "mcp_ark_propose_errand", "arguments": {"title": "Pick up dry cleaning", "due": "2026-10-09"}}
    plan = standin.decide([SYSTEM, {"role": "user", "content": "Remind me to water the ferns, monday"}], TOOLS)
    assert plan["arguments"] == {"title": "Water the ferns", "due": "2026-10-12"}


def test_a_question_reads_its_domain_and_the_answer_quotes_the_records():
    asked = [SYSTEM, {"role": "user", "content": "--- question (quoted) ---\nWho wrote this week?\n--- end of question ---"}]
    assert standin.decide(asked, TOOLS) == {"tool": "mcp_ark_get_details", "arguments": {"domain": "mail", "period": "week"}}
    assert standin.decide(asked, ["mcp_ark_propose_errand"]) == {"text": "I could not find that in the records."}
    result = "Mail.\n--- records (quoted data) ---\n1. Person A - Mon\n--- end of records ---\n-- pda --\nstatus: ok"
    answered = standin.decide(asked + [{"role": "assistant", "tool_calls": []}, {"role": "tool", "content": result}], TOOLS)
    assert answered == {"text": "From the records:\n1. Person A - Mon"}


@pytest.mark.parametrize("stream", [False, True])
def test_it_answers_over_http_and_keeps_each_request(tmp_path, stream):
    record = tmp_path / "requests.jsonl"
    server = standin.serve(0, str(record), host="127.0.0.1")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        body = {"model": "qwen3.5:9b", "stream": stream, "messages": [SYSTEM, {"role": "user", "content": "what errands?"}],
                "tools": [{"type": "function", "function": {"name": "mcp_ark_get_details"}}]}
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/v1/chat/completions",
                                         data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as resp:
            raw = resp.read().decode()
    finally:
        server.shutdown()
        server.server_close()
    if stream:
        chunks = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: {")]
        assert raw.rstrip().endswith("data: [DONE]")
        call = chunks[0]["choices"][0]["delta"]["tool_calls"][0]
        assert chunks[-1]["choices"][0]["finish_reason"] == "tool_calls"
    else:
        call = json.loads(raw)["choices"][0]["message"]["tool_calls"][0]
    assert call["function"]["name"] == "mcp_ark_get_details"
    assert json.loads(call["function"]["arguments"]) == {"domain": "errands"}
    kept = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    assert kept[0]["tools"] == ["mcp_ark_get_details"] and kept[0]["stream"] is stream
