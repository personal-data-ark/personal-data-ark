"""The attack suite is black box (DR-61): it imports nothing of the implementation (only the standard
library, the conformance suite's wire and reference command, and itself), and every attack states
the refusal it expects. Its run against the reference build is `python -m redteam.attacks --reference`."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

from redteam.attacks import suite

FOLDER = Path(suite.__file__).resolve().parent
ALLOWED = {"conformance.wire", "conformance.reference", "redteam.attacks", "redteam.attacks.suite", "conformance"}
IMPLEMENTATION = ("gateway", "connector", "store", "pda", "sources", "web", "push", "assistant", "action_agent", "demo")


def test_the_suite_imports_nothing_of_the_implementation():
    for path in FOLDER.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                     [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            for name in names:
                top = name.split(".")[0]
                assert top in sys.stdlib_module_names or name in ALLOWED, f"{path.name} imports {name}"
                assert top not in IMPLEMENTATION, f"{path.name} imports {name}"


def test_every_attack_states_its_refusal_and_the_flood_comes_last():
    names = [a.name for a in suite.ATTACKS]
    assert len(names) == len(set(names)) >= 20
    assert all(a.expects and callable(a.run) for a in suite.ATTACKS)
    assert names[-1] == "flood"


def _answer(status: int, location: str = "", body: bytes = b"") -> object:
    from conformance import wire

    return wire.Answer(status, {"location": location} if location else {}, body)


def test_a_refusal_counts_only_as_the_contract_names_it():
    """(M4) A 404, a server error or a 429 that never ended is no refusal; nor is a consent step, the
    pairing form or the window's page for a request OAuth must refuse."""
    from conformance import wire

    assert suite._request_refused(_answer(400))[0]
    assert suite._request_refused(_answer(302, wire.CALLBACK + "?error=invalid_request&state=x"))[0]
    for wrong in (_answer(404), _answer(500), _answer(429), _answer(302, "http://h/authorize/wait?req=1"),
                  _answer(302, "http://h/authorize/pair?x=1"), _answer(302, "http://h/authorize/shut"),
                  _answer(302, wire.CALLBACK + "?code=abc"), _answer(302, "https://attacker.example/cb?error=x")):
        assert not suite._request_refused(wrong)[0], wrong
    assert not suite._request_refused(_answer(302, wire.CALLBACK + "?error=x"), registered_only=True)[0]
    assert suite._shut(_answer(302, "http://h/authorize/shut"))[0] and not suite._shut(_answer(403))[0]
    assert suite._pair_again(_answer(302, "http://h/authorize/pair?again=1"))[0]
    assert not suite._pair_again(_answer(302, "http://h/authorize/pair?client_id=x"))[0]
    assert suite._token_refused(_answer(400, body=b'{"error": "invalid_grant"}'))[0]
    for wrong in (_answer(404), _answer(500, body=b'{"error": "invalid_grant"}'), _answer(429), _answer(400, body=b"x")):
        assert not suite._token_refused(wrong)[0], wrong
    assert suite._client_refused(415) and not suite._client_refused(200) and not suite._client_refused(429)


def test_a_race_needs_exactly_one_winner():
    won, lost = _answer(200, body=b'{"access_token": "x"}'), _answer(400, body=b'{"error": "invalid_grant"}')
    assert suite._one_winner([won, lost, lost, lost])[0]
    assert not suite._one_winner([lost, lost, lost, lost])[0]
    assert not suite._one_winner([won, won, lost, lost])[0]
    assert not suite._one_winner([won, lost, None, lost])[0]


def test_the_pairing_attacks_fail_when_the_window_cannot_be_opened():
    class NoWindow(suite.Build):
        def __init__(self):
            self.url, self.caller, self.other, self.kept = "http://127.0.0.1:9", "c1", "c2", {}
            self.controls = lambda *a: {"error": "closed"}

    b = NoWindow()
    for name in ("pkce-plain", "outside-the-window", "wrong-pairing-codes", "pairing-brute-force", "one-card"):
        result = suite.run(b, {name}, say=lambda m: None)[0]
        assert not result["passed"] and "window could not be opened" in result["evidence"], result


def test_the_expired_code_attack_fails_without_its_code():
    assert suite.expired_code(type("B", (), {"kept": {}})())[0] is False


class _Origins:
    """A build that answers a foreign Origin with `status` and everything else as asked."""

    def __init__(self, status):
        self.status = status

    def tokens(self):
        return {"access_token": "t"}

    def send(self, method, path, headers=None, **kw):
        if (headers or {}).get("Host"):
            return _answer(421)
        return _answer(self.status if (headers or {}).get("Origin") else 200)

    def mcp(self, token, body, headers=None, **kw):
        return self.send("POST", "/mcp", headers=headers)


def test_a_foreign_origin_must_be_refused_with_403_exactly():
    """(second review) A 400 (the request's own fault) no longer passes for the Origin's refusal."""
    assert suite.host_and_forwarded_for(_Origins(403))[0]
    assert not suite.host_and_forwarded_for(_Origins(400))[0]
    assert not suite.host_and_forwarded_for(_Origins(200))[0]
