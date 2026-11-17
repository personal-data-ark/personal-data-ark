"""The action agent's gate, the gateway's half (stage K, P7, DR-65 to DR-67), over the tests' store: the
assistant's tool only proposes (a card, never an act); the card shows the action exactly as stored, with
its hash; nothing is handed out without the user's approval; an approved card is handed out once; a
declined or lapsed one never; a stored action whose text no longer gives its hash is refused; the report is worded
here from fixed words and the card's values, stored once and logged. End to end without the VM: the
stand-in model's proposal from a chat request through the chat's MCP door, the user's approval, the
act link, the host side, the door, the VM's agent and the made-up test page, all on this machine's
loopback."""

from __future__ import annotations

import asyncio
import datetime as dt
import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from gateway import act_link, actions, api, assistant_api, cards, core, rules, words

from .conftest import ANCHOR, NOW, ZONE

REPO = Path(__file__).resolve().parents[2]
VM = REPO / "action_agent" / "vm"
CANARY = "PAGE-TEXT-CANARY-K1"
FIELDS = {"full_name": "Ada Example", "email": "ada@example.org", "message": "Hello from the made-up life"}


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"pda_vm_{name}_g", VM / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def chat_gateway(connect):
    with connect() as conn:
        rules.seed_assistant(conn)
    return core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: NOW))


def propose(gateway, fields=FIELDS, button="Send", page=None) -> tuple[str, str | None]:
    with gateway.leases.open("chat", rules.ASSISTANT, "chat", "p") as lease:
        said = assistant_api.propose_action_(gateway, fields, button, page)
    return said, (lease.actions[0] if lease.actions else None)


def claim_mine(gateway, card: str, now=NOW) -> dict | None:
    """Claim every approved action there is (other tests' too) and keep this card's."""
    mine = None
    with gateway.config.connect() as conn:
        while (found := actions.claim(conn, now, gateway.config.log)) is not None:
            if found["card"] == card:
                mine = found
    return mine


def view(gateway, card):
    with gateway.config.connect() as conn:
        return cards.view(conn, card)


SHAPED = "ab" * 64      # an approval of its shape (the gateway checks the shape; the door and the VM, the signature)


def answer(gateway, card, send=True, now=NOW, approval=SHAPED):
    with gateway.config.connect() as conn:
        return cards.answer(conn, card, send, now, gateway.config.log, approval=approval if send else None)


def log_of(gateway, card) -> list[str]:
    with gateway.config.connect() as conn:
        return [r[0] for r in conn.execute("select status from gateway.log where tool = 'action' and crossed->>'card' = %s "
                                           "order by log_id", (card,)).fetchall()]


def test_the_assistants_tool_only_proposes_a_card_that_shows_the_action_exactly(chat_gateway):
    said, card = propose(chat_gateway)
    assert said == words.ACTION_PROPOSED and card
    shown = view(chat_gateway, card)
    assert shown["kind"] == "action" and shown["state"] == "waiting" and shown["caller"] == "assistant"
    assert shown["action"] == {"page": actions.TEST_PAGE, "press": "Send",
                               "fields": [{"name": k, "value": v} for k, v in FIELDS.items()],
                               "lapses_at": "2026-10-05T16:10:00Z"}
    with chat_gateway.config.connect() as conn:
        text, hashed = conn.execute("select action, hash from gateway.actions where card_id = %s", (card,)).fetchone()
    assert shown["hash"] == hashed == actions.digest(json.loads(text)) and shown["run"] is None
    assert shown["lapses_at"].startswith("2026-10-05T16:10:00")
    assert claim_mine(chat_gateway, card) is None, "nothing is handed out without the user's approval"
    assert log_of(chat_gateway, card) == ["proposed"]


def test_a_proposal_outside_the_chat_or_of_another_shape_raises_no_card(chat_gateway):
    with chat_gateway.config.connect() as conn:
        before = conn.execute("select count(*) from gateway.cards where kind = 'action'").fetchone()[0]
    assert assistant_api.propose_action_(chat_gateway, FIELDS, "Send", None) == words.NO_QUESTION
    for fields, button, page in (({"password": "two\nlines"}, "Send", None), ({}, "Send", None),
                                 (FIELDS, "Send", "https://example.org/form"), (FIELDS, " Send", None),
                                 ({f"f{i}": "x" for i in range(9)}, "Send", None), ("full_name=Ada", "Send", None)):
        said, card = propose(chat_gateway, fields, button, page)
        assert said.startswith("The action could not be proposed:") and card is None, (fields, button, page)
    with chat_gateway.leases.open("chat", rules.ASSISTANT, "chat", "p") as lease:
        assert assistant_api.propose_action_(chat_gateway, FIELDS, "Send", None) == words.ACTION_PROPOSED
        assert assistant_api.propose_action_(chat_gateway, FIELDS, "Send", None).startswith("The action could not")
    assert len(lease.actions) == 1
    with chat_gateway.config.connect() as conn:
        after = conn.execute("select count(*) from gateway.cards where kind = 'action'").fetchone()[0]
    assert after == before + 1


def test_an_approved_card_is_handed_out_once_and_a_second_answer_is_refused(chat_gateway):
    _, card = propose(chat_gateway)
    approved = answer(chat_gateway, card)
    assert approved["state"] == "approved" and approved["run"] is None
    with pytest.raises(cards.CardError, match="answered"):
        answer(chat_gateway, card)
    with pytest.raises(cards.CardError, match="answered"):
        answer(chat_gateway, card, send=False)
    found = claim_mine(chat_gateway, card)
    assert found["action"]["card"] == card and found["hash"] == actions.digest(found["action"])
    assert claim_mine(chat_gateway, card) is None, "never handed out twice"
    assert view(chat_gateway, card)["run"] == "handed"
    assert log_of(chat_gateway, card) == ["proposed", "handed"]
    with chat_gateway.config.connect() as conn:
        answers = conn.execute("select crossed->>'answer' from gateway.log where tool = 'card' and crossed->>'card' = %s",
                               (card,)).fetchall()
    assert answers == [("do it once",)]


def test_a_declined_card_is_never_handed_out(chat_gateway):
    _, card = propose(chat_gateway)
    assert answer(chat_gateway, card, send=False)["state"] == "declined"
    assert claim_mine(chat_gateway, card) is None and view(chat_gateway, card)["run"] is None


def test_a_card_left_alone_lapses_and_an_approval_too_late_is_not_handed_out(chat_gateway):
    _, card = propose(chat_gateway)
    later = NOW + actions.LAPSE + dt.timedelta(seconds=1)
    with pytest.raises(cards.CardError, match="lapsed"):
        answer(chat_gateway, card, now=later)
    chat_gateway.config.clock = lambda: later
    chat_gateway.sweep()
    shown = view(chat_gateway, card)
    assert shown["state"] == "lapsed" and shown["run"] == "lapsed"
    assert shown["report"] == ["Not done: the card lapsed before the action agent took it. Nothing was typed."]
    chat_gateway.config.clock = lambda: NOW
    _, card = propose(chat_gateway)
    answer(chat_gateway, card)
    assert claim_mine(chat_gateway, card, now=later) is None, "approved, but taken after its lapse: never handed out"
    assert view(chat_gateway, card)["run"] == "lapsed"


def test_an_action_changed_in_the_store_after_approval_is_refused_never_handed_out(chat_gateway):
    _, card = propose(chat_gateway)
    answer(chat_gateway, card)
    with chat_gateway.config.connect() as conn:
        conn.execute("update gateway.actions set action = replace(action, 'Ada Example', 'Eve Example') "
                     "where card_id = %s", (card,))
        conn.commit()
    assert claim_mine(chat_gateway, card) is None
    shown = view(chat_gateway, card)
    assert shown["run"] == "refused" and "differs from the one stored and shown on your card" in shown["report"][0]


def test_the_report_is_worded_here_from_fixed_words_and_the_cards_values_alone(chat_gateway):
    _, card = propose(chat_gateway)
    answer(chat_gateway, card)
    found = claim_mine(chat_gateway, card)
    with chat_gateway.config.connect() as conn:
        assert actions.report(conn, {"card": "c-notHandedOut00000000", "hash": found["hash"], "outcome": "done"},
                              NOW, chat_gateway.config.log) is None
        lines = actions.report(conn, {"card": card, "hash": found["hash"], "outcome": "done", "status": 200,
                                      "sent": list(FIELDS)}, NOW, chat_gateway.config.log)
        assert actions.report(conn, {"card": card, "hash": found["hash"], "outcome": "done", "status": 200,
                                     "sent": list(FIELDS)}, NOW, chat_gateway.config.log) is None, "reported once"
    assert lines[0] == "Done: the action agent opened http://127.0.0.1:7463/form in its VM and filled in the form."
    assert lines[1:4] == [f"Typed into {k}: “{v}”" for k, v in FIELDS.items()]
    assert lines[4:] == ["Pressed “Send”.", "The page took it (HTTP 200)."]
    shown = view(chat_gateway, card)
    assert shown["run"] == "done" and shown["report"] == lines
    assert log_of(chat_gateway, card) == ["proposed", "handed", "done"]


@pytest.mark.parametrize("report", [
    {"outcome": "done", "status": 200, "sent": list(FIELDS), "text": CANARY},
    {"outcome": "done", "status": 200, "sent": ["full_name"]},
    {"outcome": "refused", "why": CANARY},
    {"outcome": CANARY},
    {"outcome": "done", "status": True, "sent": list(FIELDS)},
])
def test_a_report_of_another_shape_is_unknown_and_none_of_it_is_kept(chat_gateway, report):
    _, card = propose(chat_gateway)
    answer(chat_gateway, card)
    found = claim_mine(chat_gateway, card)
    with chat_gateway.config.connect() as conn:
        lines = actions.report(conn, {"card": card, "hash": found["hash"], **report}, NOW, chat_gateway.config.log)
        kept = conn.execute("select report::text from gateway.actions where card_id = %s", (card,)).fetchone()[0]
        logged = conn.execute("select crossed::text from gateway.log where tool = 'action' and crossed->>'card' = %s",
                              (card,)).fetchall()
    assert view(chat_gateway, card)["run"] == "unknown" and "not known" in lines[0]
    assert CANARY not in kept and not any(CANARY in r[0] for r in logged)


def test_an_action_handed_out_and_never_reported_is_unknown_and_never_handed_out_again(chat_gateway):
    _, card = propose(chat_gateway)
    answer(chat_gateway, card)
    assert claim_mine(chat_gateway, card)
    chat_gateway.config.clock = lambda: NOW + dt.timedelta(seconds=actions.REPORT_S + 1)
    chat_gateway.sweep()
    assert view(chat_gateway, card)["run"] == "unknown"
    assert claim_mine(chat_gateway, card) is None


def test_the_act_link_refuses_another_peer_no_token_and_a_wrong_one(chat_gateway):
    server = act_link.LinkServer(act_link.ActLink(chat_gateway), "made-up-link-token", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        import urllib.error
        import urllib.request

        def post(headers, body=b"{}"):
            request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/act-link/next", data=body, method="POST",
                                             headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=30) as r:
                    return r.status
            except urllib.error.HTTPError as exc:
                return exc.code

        assert post({}) == 401
        assert post({act_link.TOKEN_HEADER: "wrong"}) == 403
        assert post({act_link.TOKEN_HEADER: "made-up-link-token"}, b"[") == 400
        with pytest.raises(ValueError, match="loopback"):
            act_link.LinkServer(act_link.ActLink(chat_gateway), "t", port=0, host="0.0.0.0")
    finally:
        server.shutdown()
        server.server_close()


# --- S6 end to end, without the VM ---------------------------------------------------------------------------

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_s6_end_to_end_from_a_chat_request_to_the_report(connect, tmp_path):
    from action_agent import door, gate

    sys.path.insert(0, str(REPO / "assistant" / "tests"))
    import standin

    with connect() as conn:
        rules.seed_assistant(conn)
    gw = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE))      # this machine's own clock
    # The chat's MCP door, and the stand-in model's plan from the user's request.
    port = free_port()
    thread = assistant_api.serve(gw, "chat", "127.0.0.1", port=port, key_dir=tmp_path, peers=("127.0.0.1",))
    for _ in range(100):
        if getattr(thread.server, "started", False):
            break
        time.sleep(0.05)
    token = (tmp_path / "chat" / "mcp.token").read_text(encoding="ascii").strip()
    asked = ("Please fill in the test form with full_name: Ada Example; email: ada@example.org; "
             "message: Hello from the made-up life")

    async def go():
        async with streamablehttp_client(f"http://127.0.0.1:{port}/mcp",
                                         headers={"Authorization": f"Bearer {token}"}) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = [t.name for t in (await session.list_tools()).tools]
                plan = standin.decide([{"role": "user", "content": asked}], names)
                out = await session.call_tool(plan["tool"], plan["arguments"])
                answered = standin.decide([{"role": "user", "content": asked},
                                           {"role": "tool", "content": out.content[0].text}], names)
                return plan, out.content[0].text, answered

    try:
        with gw.leases.open("chat", rules.ASSISTANT, "chat", "p") as lease:
            plan, said, answered = asyncio.run(go())
    finally:
        thread.server.should_exit = True
        thread.join(timeout=10)
    assert plan["tool"] == "propose_action" and said == words.ACTION_PROPOSED
    assert "waits for your approval" in answered["text"]
    (card,) = lease.actions
    shown = view(gw, card)
    assert shown["action"]["fields"] == [{"name": k, "value": v} for k, v in FIELDS.items()]

    # The made-up test page where the VM serves it, the VM's agent on a loopback port, the door.
    testpage, act, vm_agent = load("testpage"), load("act"), load("vm_agent")
    page = testpage.serve()
    threading.Thread(target=page.serve_forever, daemon=True).start()
    key = "ab" * 32
    # The page's approval key (web/approvals.py), its public half pinned on this machine and in the VM.
    from action_agent import approval
    from web import approvals

    (tmp_path / "page-volume").mkdir()
    signer = approvals.load_or_make(tmp_path / "page-volume")
    approval.pin(signer.public_hex, tmp_path / "page-approval.pub")
    (tmp_path / "approval.pub").write_text(signer.public_hex + "\n", encoding="ascii")
    act.APPROVAL_KEY_FILE = str(tmp_path / "approval.pub")
    agent = socket.create_server(("127.0.0.1", 0))
    agent_gate = (act, act.Ran(str(tmp_path / "ran")))
    threading.Thread(target=vm_agent.serve, args=("127.0.0.1", 0, key.encode(), agent_gate, agent), daemon=True).start()
    door_server = door.serve(door.DoorConfig("made-up-door-token", "127.0.0.1", agent.getsockname()[1], {},
                                             key=lambda: key,
                                             approval_key=lambda: approval.pinned_bytes(tmp_path / "page-approval.pub")),
                             0)
    threading.Thread(target=door_server.serve_forever, daemon=True).start()
    # The act link's listener, as the gateway starts it, and its process, as `docker exec` would run it.
    link_token = tmp_path / "act-link.token"
    link_port = free_port()
    link = act_link.start(gw, api.make_token(link_token), link_port)
    script = ("import sys; from pathlib import Path; from gateway import act_link; "
              f"sys.exit(act_link.link_main(token_file=Path({str(link_token)!r}), port={link_port}))")
    procs = []

    def popen(args, **kw):
        assert args[:2] == ["docker", "exec"] and args[-3:] == ["-m", "gateway", "act-link"]
        procs.append(subprocess.Popen([sys.executable, "-c", script], cwd=str(REPO), **kw))
        return procs[-1]

    calls = gate.door_caller(door_server.server_address[1], lambda: "made-up-door-token")
    runner = threading.Thread(target=gate.link_once, args=("pda-test", calls),
                              kwargs={"popen": popen, "find": lambda project: "made-up-container"}, daemon=True)
    try:
        before = page.count
        runner.start()
        time.sleep(3)
        assert view(gw, card)["run"] is None and page.count == before, "nothing before the user's approval"
        # The user: Do it once on the page, which signs the hash it computed from the text it showed.
        shown_card = view(gw, card)
        on_page = {**shown_card, "card": card, "kind": "action", "state": "waiting"}
        approvals.shown(on_page, signer)             # the page computes the hash from the text it shows
        answer(gw, card, now=gw.config.clock(),
               approval=approvals.approve({**shown_card, "card": card}, on_page["hash"], signer))
        for _ in range(120):
            if view(gw, card)["run"] not in (None, "handed"):
                break
            time.sleep(0.5)
        shown = view(gw, card)
        assert shown["run"] == "done", shown
        assert page.count == before + 1
        assert shown["report"][1:4] == [f"Typed into {k}: “{v}”" for k, v in FIELDS.items()]
        assert shown["report"][-1] == "The page took it (HTTP 200)."
        assert log_of(gw, card) == ["proposed", "handed", "done"]
        provenance = view(gw, card)["provenance"]
        assert provenance["via"] == "chat" and provenance["reads"] == [] and provenance["asked"] is None
    finally:
        for p in procs:
            p.terminate()
            p.wait(timeout=10)
        runner.join(timeout=10)
        for s in (link, door_server, page):
            s.shutdown()
            s.server_close()
        agent.close()


def test_an_action_claimed_for_a_link_process_that_went_is_given_back_and_nothing_is_claimed_for_no_one(chat_gateway):
    _, card = propose(chat_gateway)
    answer(chat_gateway, card)
    link = act_link.ActLink(chat_gateway)
    assert link.next(wait=0, gone=lambda: True) is None
    assert view(chat_gateway, card)["run"] is None, "a process already gone claims nothing"
    found = claim_mine(chat_gateway, card)
    link.give_back(found)
    assert view(chat_gateway, card)["run"] is None
    assert claim_mine(chat_gateway, card)["hash"] == found["hash"]
    assert log_of(chat_gateway, card) == ["proposed", "handed", "given-back", "handed"]


# --- stage K's fix round (DR-68) --------------------------------------------------------------------------------

def test_do_it_once_on_an_action_card_must_carry_an_approval_which_is_handed_out_with_it(chat_gateway):
    _, card = propose(chat_gateway)
    for approval in (None, "", "ab" * 63, "AB" * 64, 7):
        with pytest.raises(cards.CardError, match="unsigned"):
            answer(chat_gateway, card, approval=approval)
    assert view(chat_gateway, card)["state"] == "waiting", "an unsigned answer changes nothing"
    answer(chat_gateway, card, approval="cd" * 64)
    found = claim_mine(chat_gateway, card)
    assert found["approval"] == "cd" * 64 and set(found) == {"card", "action", "hash", "approval"}
    _, other = propose(chat_gateway)
    assert answer(chat_gateway, other, send=False)["state"] == "declined", "Not this time needs no signature"


def test_the_card_shows_where_the_proposal_came_from(chat_gateway):
    asked = "Please fill in the test form with full_name: Ada Example " + "x" * 300
    with chat_gateway.leases.open("chat", rules.ASSISTANT, "chat", "p") as lease:
        lease.asked, lease.turn_at = asked, NOW
        lease.reads.extend([{"domain": "calendar", "level": "basics", "status": "ok"},
                            {"domain": "mail", "level": "summary", "status": "ok"},
                            {"domain": "calendar", "level": "basics", "status": "ok"},
                            {"domain": "<b>not a domain</b>", "level": None, "status": "refused"}])
        assert assistant_api.propose_action_(chat_gateway, FIELDS, "Send", None) == words.ACTION_PROPOSED
    shown = view(chat_gateway, lease.actions[0])
    assert shown["provenance"] == {"via": "chat", "turn_at": "2026-10-05T16:00:00Z", "asked": asked[:200],
                                   "reads": ["calendar", "mail"]}
    assert actions.digest(json.loads(shown["text"])) == shown["hash"], "the canonical text the page hashes itself"


def test_an_actions_values_are_wiped_a_lapse_after_it_closed_and_the_log_never_holds_one(chat_gateway):
    values = {"full_name": "Wipe-Me Example", "email": "wipe-me@example.org"}
    with chat_gateway.leases.open("chat", rules.ASSISTANT, "chat", "p") as lease:
        lease.asked, lease.turn_at = "fill in the test form for Wipe-Me", NOW
        assistant_api.propose_action_(chat_gateway, values, "Send", None)
    (done,) = lease.actions
    answer(chat_gateway, done)
    found = claim_mine(chat_gateway, done)
    with chat_gateway.config.connect() as conn:
        actions.report(conn, {"card": done, "hash": found["hash"], "outcome": "done", "status": 200,
                              "sent": list(values)}, NOW, chat_gateway.config.log)
    _, declined = propose(chat_gateway, fields=values)
    answer(chat_gateway, declined, send=False)
    lapse = chat_gateway.config.lapse
    chat_gateway.config.clock = lambda: NOW + lapse - dt.timedelta(seconds=1)
    chat_gateway.sweep()
    assert "Wipe-Me Example" in json.dumps(view(chat_gateway, done)), "kept until a lapse after it closed"
    chat_gateway.config.clock = lambda: NOW + lapse
    chat_gateway.sweep()
    for card in (done, declined):
        shown = view(chat_gateway, card)
        assert "Wipe-Me" not in json.dumps(shown) and "wipe-me" not in json.dumps(shown), shown
        assert shown["action_wiped"] and shown["text"] is None and shown["provenance"] is None
        assert shown["action"]["fields"] == [{"name": "full_name", "value": None}, {"name": "email", "value": None}]
        with chat_gateway.config.connect() as conn:
            row = conn.execute("select action, provenance, hash, fields, run, approval from gateway.actions "
                               "where card_id = %s", (card,)).fetchone()
        assert row[0] is None and row[1] is None and row[3] == list(values)
        # Part K's second fix round, L2: the hash and the page's signature go too (either confirms a guess).
        assert row[2] is None and row[5] is None and shown["hash"] is None
    assert view(chat_gateway, done)["run"] == "done"
    assert view(chat_gateway, done)["report"][1:3] == ["Typed into full_name (the value is wiped).",
                                                       "Typed into email (the value is wiped)."]
    with chat_gateway.config.connect() as conn:
        logged = conn.execute("select crossed::text from gateway.log where crossed->>'card' in (%s, %s)",
                              (done, declined)).fetchall()
    assert logged and not any("Wipe-Me" in r[0] or "wipe-me" in r[0] for r in logged), "the log names fields, never values"
    assert not any(found["hash"] in r[0] or '"hash"' in r[0] for r in logged), "nor the hash, which would confirm a guess"


class _Conn:
    """A store connection that has no approved action (the act link's idle polls)."""

    def __init__(self):
        self.closed = False

    def transaction(self):
        import contextlib

        return contextlib.nullcontext()

    def execute(self, *a, **k):
        return type("Rows", (), {"fetchone": lambda self: None})()

    def close(self):
        self.closed = True


def test_an_idle_act_link_keeps_one_store_connection_and_makes_a_new_one_only_after_an_error():
    import psycopg

    made = []

    def connect():
        made.append(_Conn())
        return made[-1]

    gw = type("Gw", (), {})()
    gw.config = type("Cfg", (), {"connect": staticmethod(connect), "clock": staticmethod(lambda: NOW),
                                 "log": staticmethod(lambda conn, entry: None)})()
    now = [0.0]
    link = act_link.ActLink(gw, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    assert link.next(wait=10) is None
    assert len(made) == 1, "one connection for eleven polls"
    assert link.next(wait=5) is None and len(made) == 1
    calls = [0]

    def broken(*a, **k):
        calls[0] += 1
        raise psycopg.OperationalError("the store went")

    made[0].execute = broken
    assert link.next(wait=0) is None
    assert calls[0] == 1 and made[0].closed and len(made) == 2, "made again once, after the error"


def test_the_act_link_process_exits_when_the_listener_stops_answering_for_good(tmp_path, monkeypatch):
    import io
    import os
    import urllib.error

    token = tmp_path / "t"
    token.write_text("made-up-token", encoding="ascii")
    monkeypatch.setattr(act_link.time, "sleep", lambda s: None)

    def fail(*a, **k):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(act_link, "_post", fail)
    read, write = os.pipe()
    stdin, out, exited = os.fdopen(read, "r"), io.StringIO(), []

    def exit_now(code):
        exited.append(code)
        os.close(write)              # as os._exit closes the process's streams: the main loop ends

    result = {}
    thread = threading.Thread(target=lambda: result.setdefault("rc", act_link.link_main(stdin, out, token, 7481,
                                                                                         exit_now=exit_now)))
    thread.start()
    thread.join(timeout=30)
    assert exited == [3] and not thread.is_alive() and "rc" in result
