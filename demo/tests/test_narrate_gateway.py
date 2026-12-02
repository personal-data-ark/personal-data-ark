"""INS-17 against the gateway itself (docs/designs/install.md, section 10; the installer's Part 5.3, DR-212): the
mock AI's steps narrated over the gateway's own answers for the demo's made-up life (the tests' demo database, the
gateway's fixtures in gateway/tests/conftest.py): every answer's text is in the narration byte for byte, and at
`summary` and `basics` the narration holds no name, address or number of `walkthrough.made_up_people()`. The
user's change on the Domains page is played by the stand-in session answering as a caller at `basics` from then on.
Needs Docker (the tests' store): marked `docker` by the root conftest, run in `ark-test`."""

from __future__ import annotations

import contextlib

import pytest

from demo import narrate, walkthrough
from demo.tests.fake_ark import Answer
from gateway.tests.conftest import caller, connect, gateway, life_store, made, test_store  # noqa: F401 (fixtures)

LEVELS = ("summary", "ask")


class GatewaySession:
    """The mock AI's MCP session, answered by the gateway in this process as the caller named."""

    def __init__(self, gateway, name: str, then: str | None = None, after: int = 2):
        self.gateway, self.name, self.then, self.after = gateway, name, then, after
        self.texts: list[str] = []

    def __call__(self, base, token, caller, name, pace, kept):
        return self

    @contextlib.asynccontextmanager
    async def open(self):
        yield self

    async def call(self, tool: str, **arguments) -> Answer:
        if self.then and len(self.texts) == self.after:      # the user raised Email to basics on the page
            self.name = self.then
        text = self.gateway.call(self.name, "s-narrate", tool, arguments).text
        self.texts.append(text)
        return Answer(self.name, tool, arguments, text)


@pytest.fixture
def narrated(tmp_path, monkeypatch):
    from pda.install import engine

    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    monkeypatch.setattr(narrate, "ready", lambda clone: "http://127.0.0.1:7499")
    monkeypatch.setattr(narrate, "POLL_S", 0)
    narrate.keep_tokens(engine.Clone(root), {"access_token": "made-up-token", "expires_in": 3600})


def _held(out: str, texts: list[str]) -> None:
    assert texts and all(t in out for t in texts), "every answer of the gateway, byte for byte"
    named = [v for v in walkthrough.made_up_people() if v.casefold() in out.casefold()]
    assert not named, f"{len(named)} made-up names or contacts at summary or basics"


def test_levels_from_summary_to_basics_narrates_the_gateways_answers_and_no_made_up_name(gateway, caller, narrated,  # noqa: F811
                                                                                        monkeypatch, capsys):
    session = GatewaySession(gateway, caller(mail=LEVELS), then=caller(mail=("basics", "ask")))
    monkeypatch.setattr(narrate, "SESSION", session)
    assert narrate.main(["levels"]) == 0
    out = capsys.readouterr().out
    _held(out, session.texts)
    assert "level: summary" in out and "level: basics" in out


def test_the_plate_is_counts_of_the_gateways_own(gateway, caller, narrated, monkeypatch, capsys):  # noqa: F811
    session = GatewaySession(gateway, caller(errands=LEVELS))
    monkeypatch.setattr(narrate, "SESSION", session)
    assert narrate.main(["plate"]) == 0
    _held(capsys.readouterr().out, session.texts)


def test_a_detail_beyond_basics_is_a_placeholder_and_a_ticket_until_the_card_is_answered(gateway, caller, narrated,  # noqa: F811
                                                                                        monkeypatch, capsys):
    session = GatewaySession(gateway, caller(mail=("basics", "ask")))
    monkeypatch.setattr(narrate, "SESSION", session)
    ticks = iter(range(0, 10_000, 400))
    monkeypatch.setattr(narrate, "clock", lambda: next(ticks))     # nobody answers the card: the wait ends
    assert narrate.main(["ticket"]) == 1
    out = capsys.readouterr().out
    _held(out, session.texts)
    assert "status: partial" in out and "reason: beyond-ask" in out and "status: waiting" in out


def test_the_guides_read_of_the_windows_verdicts_holds_none_of_the_gateways_words(gateway, caller, narrated,  # noqa: F811
                                                                                monkeypatch, capsys):
    """DR-214: after the window's step, `--last --json` (what the guide runs) gives its verdicts, and none of the
    gateway's answers' lines is in it."""
    import json

    session = GatewaySession(gateway, caller(mail=LEVELS), then=caller(mail=("basics", "ask")))
    monkeypatch.setattr(narrate, "SESSION", session)
    assert narrate.main(["levels"]) == 0
    capsys.readouterr()
    assert narrate.main(["--last", "--json"]) == 0
    said = capsys.readouterr()
    env = json.loads(said.out)
    assert [f["code"] for f in env["findings"]] == ["narrate.passed"] and env["data"]["step"] == "levels"
    from gateway.words import FOOTER_LINE

    bodies = [text.rpartition("\n" + FOOTER_LINE + "\n")[0] or text for text in session.texts]
    words = [line.strip() for body in bodies for line in body.splitlines() if len(line.strip()) > 12]
    assert words and not [w for w in words if w in said.out + said.err]
