"""A stand-in for the model server, for the tests (and for CI, stage L): a small OpenAI-compatible
server that answers in Ollama's place with scripted tool calls and answers, so the assistant's
wiring (Hermes, the gateway's doors, the chat page, `ask`) is tested without a GPU or a model.

    python standin.py PORT RECORD_FILE

It plans one tool call from the user's last words: an errand to add ("pick up dry cleaning,
Friday") becomes `propose_errand` with the date worked out from the system's "Today is ..."; mail,
calendar or errand words become `get_details` for that domain; "fill in the test form with name:
value; ..." becomes `propose_action` with those fields (stage K). Given the tool's result it answers
with the records' lines (up to six); a user's last words holding "take your time" make that call
take ten seconds. Every request is kept, one JSON line each, in RECORD_FILE, so
a test can check what the model was shown: the tools offered, and the records as quoted data.
Standard library only.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "qwen3.5:9b"
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
ERRAND = re.compile(r"(?i)^(?:please\s+)?(?:add\s+(?:an\s+errand:?\s*)?|remind me to\s+)?(?P<title>[^,\n]{3,80}?),\s*"
                    r"(?P<day>" + "|".join(DAYS) + r"|today|tomorrow)\b")
FORM = re.compile(r"(?i)\bfill in (?:the )?(?:made-up |test )*form\b.*?\bwith\b(?P<pairs>.+)$", re.S)
PAIR = re.compile(r"(?P<name>[a-z][a-z0-9_]{0,31})\s*[:=]\s*(?P<value>[^;\n]+)")
DOMAIN_WORDS = [("mail", r"mail|message|wrote|inbox|answer|repl"), ("calendar", r"calendar|meeting|event|schedule|thursday"),
                ("errands", r"errand|plate|to-?do|list|due")]
_lock = threading.Lock()
SLOW, SLOW_SECONDS = "take your time", 10   # a user's words that make the first model call slow


def text_of(content) -> str:
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content if isinstance(content, str) else ""


def today_from(messages) -> dt.date:
    for m in messages:
        found = re.search(r"Today is \w+ (\d{4}-\d{2}-\d{2})", text_of(m.get("content")))
        if m.get("role") == "system" and found:
            return dt.date.fromisoformat(found.group(1))
    return dt.date.today()


def due_date(day: str, today: dt.date) -> dt.date:
    day = day.lower()
    if day == "today":
        return today
    if day == "tomorrow":
        return today + dt.timedelta(days=1)
    ahead = (DAYS.index(day) - today.weekday()) % 7
    return today + dt.timedelta(days=ahead or 7)


def tool_named(names: list[str], wanted: str) -> str | None:
    return next((n for n in names if n == wanted or n.endswith("_" + wanted)), None)


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def records_in(text: str) -> list[str]:
    """The record lines of a tool's result, as the agent passes it on (plain, or as JSON inside the
    agent's own wrapper for untrusted results)."""
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            text = "\n".join(_strings(json.loads(text[start:end + 1])))
        except ValueError:
            pass
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("--- records"))
        end = next(i for i, line in enumerate(lines) if line.startswith("--- end of records"))
    except StopIteration:
        return []
    found = [line for line in lines[start + 1:end] if line.strip()]
    # at basics and full the records begin with the summary's counts (GF6): the stand-in quotes the records
    numbered = [line for line in found if re.match(r"\d+\. ", line)]
    if not numbered and "No records." in found:
        return ["No records."]
    return numbered or found


def decide(messages: list[dict], names: list[str]) -> dict:
    """{"text": ...} or {"tool": name, "arguments": {...}}."""
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=None)
    if last_user is None:
        return {"text": "Ready."}
    asked = text_of(messages[last_user].get("content"))
    results = [text_of(m.get("content")) for m in messages[last_user + 1:] if m.get("role") == "tool"]
    if results:
        if any("shown to the user as a card" in r for r in results):
            return {"text": "I proposed it as a card: it waits for your approval on the page, and nothing is done "
                            "until you approve it."}
        if any("could not be proposed" in r for r in results):
            return {"text": "I could not propose that action."}
        if any("shown to the user" in r for r in results):
            return {"text": "I proposed that errand: add it on the page if you want it."}
        lines = [line for r in results for line in records_in(r)][:6]
        if not lines:
            return {"text": "I could not find that in the records."}
        return {"text": "From the records:\n" + "\n".join(lines)}
    question = asked.split("--- question (quoted) ---")[-1].split("--- end of question ---")[0].strip()
    form, act = FORM.search(question), tool_named(names, "propose_action")
    if form and act:
        fields = {m.group("name"): m.group("value").strip() for m in PAIR.finditer(form.group("pairs"))}
        return {"tool": act, "arguments": {"fields": fields, "button": "Send"}}
    errand = ERRAND.match(question)
    propose = tool_named(names, "propose_errand")
    if errand and propose:
        title = errand.group("title").strip()
        return {"tool": propose, "arguments": {"title": title[:1].upper() + title[1:],
                                               "due": due_date(errand.group("day"), today_from(messages)).isoformat()}}
    read = tool_named(names, "get_details")
    for domain, words in DOMAIN_WORDS:
        if read and re.search(words, question, re.IGNORECASE):
            return {"tool": read, "arguments": {"domain": domain, **({"period": "week"} if domain != "errands" else {})}}
    return {"text": "I could not find that in the records."}


class Handler(BaseHTTPRequestHandler):
    server_version = "standin"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _json(self, status: int, data) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/") in ("/v1/models", "/models"):
            return self._json(200, {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "standin"}]})
        if self.path.startswith("/api/tags"):
            return self._json(200, {"models": [{"name": MODEL, "model": MODEL}]})
        if self.path.startswith("/api/version"):
            return self._json(200, {"version": "0.0.0-standin"})
        return self._json(200, {"ok": True})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "bad json"})
        if self.path.startswith("/api/show"):
            return self._json(200, {"model_info": {"general.context_length": 262144}, "capabilities": ["tools"]})
        if self.path.startswith("/api/generate"):      # the night runner's unload (keep_alive 0): nothing is loaded
            with _lock:
                with open(self.server.record, "a", encoding="utf-8") as out:
                    out.write(json.dumps({"generate": body.get("model"), "keep_alive": body.get("keep_alive")}) + "\n")
            return self._json(200, {"model": body.get("model"), "done": True, "done_reason": "unload"})
        if not self.path.rstrip("/").endswith("/chat/completions"):
            return self._json(404, {"error": "not here"})
        messages = body.get("messages") or []
        names = [t.get("function", {}).get("name", "") for t in body.get("tools") or [] if isinstance(t, dict)]
        with _lock:
            with open(self.server.record, "a", encoding="utf-8") as out:
                out.write(json.dumps({"messages": messages, "tools": names, "stream": bool(body.get("stream"))}) + "\n")
        plan = decide(messages, names)
        if SLOW in text_of((messages or [{}])[-1].get("content")).casefold():
            time.sleep(SLOW_SECONDS)   # a model call that takes a while: the run is live meanwhile
        made = int(time.time())
        if "tool" in plan:
            call = {"id": f"call_{made}_{len(messages)}", "type": "function",
                    "function": {"name": plan["tool"], "arguments": json.dumps(plan["arguments"])}}
            message, finish = {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"
        else:
            message, finish = {"role": "assistant", "content": plan["text"]}, "stop"
        usage = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
        if not body.get("stream"):
            return self._json(200, {"id": f"chatcmpl-{made}", "object": "chat.completion", "created": made,
                                    "model": body.get("model") or MODEL,
                                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                                    "usage": usage})
        delta = dict(message)
        if "tool_calls" in delta:
            delta["tool_calls"] = [{"index": 0, **delta["tool_calls"][0]}]
            delta.pop("content")
        chunks = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                  {"choices": [{"index": 0, "delta": {}, "finish_reason": finish}], "usage": usage}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        for chunk in chunks:
            chunk.update(id=f"chatcmpl-{made}", object="chat.completion.chunk", created=made,
                         model=body.get("model") or MODEL)
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")
        self.close_connection = True


def serve(port: int, record: str, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    server.record = record
    return server


if __name__ == "__main__":
    serve(int(sys.argv[1]), sys.argv[2]).serve_forever()
