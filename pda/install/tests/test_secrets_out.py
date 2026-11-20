"""INS-5, without the key's prompt (Part 6.1 adds it): no secret value reaches the engine's output in agent mode
(docs/designs/install.md, section 10); with the refusals of section 5.6: a secret is never an answer, never in
the draft, and its value is never repeated; an option that needs its explanation's ack is refused without it
(INS-21's answer half; Parts 6.1 and 7.1 prove it for their options)."""

from __future__ import annotations

import hashlib

import pytest

from pda.install import engine
from pda.install.__main__ import ack_of
from pda.install.manifest import BY_ID
from pda.install.tests.conftest import ALL, agent, codes_of
from pda.install.tests.test_refusals import _argv, _subcommands

KEY = "tskey-madeup7Qx2Wz9Lp4Nv8"                 # a made-up value of a Tailscale key's prefix (not its whole shape)
PASSWORD = "made.up.store.word"                      # a made-up store password, valid for pda.settings
MARKERS = (KEY, PASSWORD)


def _leaks(text: str) -> list[str]:
    found = []
    for marker in MARKERS:
        for shown in (marker, marker[:6] if not marker.startswith("tskey") else marker[6:12],
                      hashlib.sha256(marker.encode()).hexdigest(), f'"length": {len(marker)}',
                      f"{len(marker)} characters"):
            if shown in text:
                found.append(shown)
    return found


@pytest.fixture
def secrets_set(clone, capsys):
    """The key in its file (as Part 6.1's prompt would write it), and the store's passwords hand-edited in."""
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in ALL.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    (clone / "secrets").mkdir()
    (clone / "secrets" / "connector_ts_authkey").write_text(KEY, encoding="ascii")
    roles = "".join(f"    {r}:\n      password: {PASSWORD}{i}\n"
                    for i, r in enumerate(("sources", "page", "gateway", "page_dev")))
    path = clone / "settings.yaml"
    path.write_text((path.read_text(encoding="utf-8") if path.exists() else "")
                    + f"store:\n  password: {PASSWORD}\n  roles:\n{roles}", encoding="utf-8")
    return clone


@pytest.mark.parametrize("name", sorted(_subcommands()))
def test_no_subcommand_says_a_secret(name, secrets_set, docker, capsys):
    docker.set(health="demo")
    env = agent(capsys, *_argv(name))
    assert _leaks(str(env)) == [], name


def test_a_whole_run_leaves_no_secret_in_what_it_says_or_in_build_install(secrets_set, docker, capsys):
    docker.set(health="demo", up_volumes=["pda_store-data"])
    said = []
    for argv in (["plan"], ["questions", "--stage", "connect"], ["explain", "connect.funnel"], ["apply"],
                 ["check", "--containers"], ["start", "--dry-run"], ["start"], ["check", "--containers"]):
        said.append(str(agent(capsys, *argv)))
    assert _leaks("\n".join(said)) == []
    for path in (secrets_set / "build" / "install").rglob("*"):
        if path.is_file() and "mock-ai" not in path.parts:
            assert _leaks(path.read_text(encoding="utf-8")) == [], path


@pytest.mark.parametrize("pair", [f"connector_ts_authkey={KEY}", f"tunnel.tailnet={KEY}", f"connect.funnel={KEY}",
                                  f"connect.clients=claude.ai,{KEY}", f"{KEY}=true"])
def test_a_secret_as_an_answer_is_refused_whole_and_never_repeated(pair, clone, capsys):
    env = agent(capsys, "answer", "demo.page=true", pair)
    assert env["exit"] == 2 and codes_of(env) == ["refused.secret-answer"]
    assert "python -m pda.install secrets" in env["findings"][0]["message"]
    assert _leaks(str(env)) == [] and engine.read_draft(engine.Clone(clone)).answers == {}
    assert _leaks((clone / "build" / "install" / "draft.yaml").read_text(encoding="utf-8")) == []


def test_a_secret_in_an_answers_file_is_refused_too(clone, capsys, tmp_path):
    answers = tmp_path / "answers.json"
    answers.write_text('{"demo.page": true, "connector_ts_authkey": "%s"}' % KEY, encoding="utf-8")
    env = agent(capsys, "answer", "--json", str(answers))
    assert env["exit"] == 2 and codes_of(env) == ["refused.secret-answer"] and _leaks(str(env)) == []


def test_a_draft_holding_a_secret_is_never_read_nor_written(clone, capsys):
    draft = clone / "build" / "install" / "draft.yaml"
    draft.parent.mkdir(parents=True, exist_ok=True)
    for text in (f"format: {engine.DRAFT_FORMAT}\nmanifest: 1\nanswers:\n  connector_ts_authkey: x\n",
                 f"format: {engine.DRAFT_FORMAT}\nmanifest: 1\nanswers:\n  tunnel.tailnet: {KEY}\n"):
        draft.write_text(text, encoding="utf-8")
        for argv in (["questions"], ["answer", "demo.page=true"], ["apply"], ["plan"]):
            env = agent(capsys, *argv)
            assert env["exit"] == 2 and codes_of(env)[-1] == "draft.unreadable", (argv, env["findings"])
            assert _leaks(str(env)) == []
        assert draft.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("qid,value", [("connect.local", "stdio"), ("connect.funnel", "true")])
def test_an_option_without_its_explanations_ack_is_refused(qid, value, clone, capsys):
    for ack in ([], ["--ack", "0" * 16], ["--ack", ack_of(BY_ID["demo.page"])]):
        env = agent(capsys, "answer", f"{qid}={value}", *ack)
        assert env["exit"] == 2 and codes_of(env) == ["refused.needs-ack"], ack
    given = agent(capsys, "explain", qid)["data"]["ack"]
    assert agent(capsys, "answer", f"{qid}={value}", "--ack", given)["exit"] == 0
    # turning it back off needs no ack
    off = "none" if qid == "connect.local" else "false"
    assert agent(capsys, "answer", f"{qid}={off}")["exit"] == 0


# --- check's difference is default-deny (DR-186; the review of Part 2, HIGH 1) ------------------------------------

MADE_UP = "Zq8Wv3Lp7Mk2Xr9T"                       # a made-up store password
WHO = "madeup.owner@example.invalid"              # a made-up login and contact
BOX = "imap.madeup-mail.example.invalid"          # a made-up mail host
FORMS = {
    "quoted-key": (f'store:\n  "password": {MADE_UP}\n', MADE_UP, "store.password"),
    "value-on-the-next-line": (f"store:\n  password:\n    {MADE_UP}\n", MADE_UP, "store.password"),
    "block-scalar": (f"store:\n  password: >-\n    {MADE_UP}\n", MADE_UP, "store.password"),
    "block-scalar-of-a-shown-key": (f"gateway:\n  today: |\n    mode: {MADE_UP}\n", MADE_UP, "gateway.today"),
    "personal-owner-login": (f"page:\n  owner_login: {WHO}\n", WHO, "page.owner_login"),
    "personal-push-contact": (f"push:\n  contact: mailto:{WHO}\n", WHO, "push.contact"),
    "personal-tailnet": ("tunnel:\n  tailnet: madeup-tailnet.ts.net\n", "madeup-tailnet", "tunnel.tailnet"),
    "sources-mail-list": (f"sources:\n  mail:\n    - account: madeupbox\n      host: {BOX}\n      username: {WHO}\n"
                          f"      password_secret: madeupbox\n", BOX, "sources.mail"),
    "flow-mapping": (f"store: {{password: {MADE_UP}}}\n", MADE_UP, "store.password"),
    "a-comment": (f"# {MADE_UP}\n", MADE_UP, None),
    "unknown-key": (f"{MADE_UP.lower()}: 1\n", MADE_UP.lower(), "(a key settings.example.yaml does not have)"),
    "an-organisation-named": (f"gateway:\n  named_organisations:\n    {MADE_UP}: bank\n", MADE_UP,
                              "gateway.named_organisations"),
    "does-not-parse": (f"store:\n  password: {MADE_UP}\n   bad: [\n", MADE_UP, None),
}


@pytest.mark.parametrize("form", sorted(FORMS))
def test_checks_difference_never_shows_a_secret_or_a_personal_value(form, clone, capsys):
    text, marker, key = FORMS[form]
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in ALL.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    (clone / "settings.yaml").write_text(text, encoding="utf-8")
    env = agent(capsys, "check")
    assert marker not in str(env) and marker[:6] not in str(env), (form, env)
    assert "files.hand-edit" in codes_of(env)
    diff = env["data"]["difference"]
    assert diff["lines"]["added"] and set(diff["lines"]["added"]) == {engine.LINE_NOT_SHOWN}, diff
    if key:
        entry = next(k for k in diff["keys"] if k["key"] == key)
        assert entry["now"] == "changed" and entry["was"] is None, entry
    if form == "sources-mail-list":
        assert codes_of(env)[-1] == "demo.not-demo"          # the same rule where the file fails the made-up life
    # apply and the preflight say the same keys, and nothing more
    for argv in (["apply"], ["plan"], ["start", "--dry-run"]):
        assert marker not in str(agent(capsys, *argv)), argv


def test_checks_difference_shows_a_plain_value_of_a_key_known_to_be_neither_secret_nor_personal(clone, capsys):
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in ALL.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    (clone / "settings.yaml").write_text("page:\n  today: 2026-10-05\nsources:\n  timezone: Europe/Paris\n",
                                         encoding="utf-8")
    diff = agent(capsys, "check")["data"]["difference"]
    assert {k["key"]: k["now"] for k in diff["keys"]} == {"page.today": "2026-10-05", "sources.timezone": "changed"}
    assert diff["lines"]["added"] == [engine.LINE_NOT_SHOWN, "  today: 2026-10-05", engine.LINE_NOT_SHOWN,
                                      engine.LINE_NOT_SHOWN]


def test_questions_says_a_personal_answer_is_given_never_its_value(clone, capsys):
    from pda.install.tests.test_start import _applied

    tailnet = "madeup-tailnet.ts.net"
    _applied(capsys, {**ALL, "connect.funnel": True, "tunnel.tailnet": tailnet},
             "--ack", ack_of(BY_ID["connect.funnel"]))
    for argv in (["questions", "--stage", "connect"], ["questions", "--stage", "connect", "--advanced"]):
        env = agent(capsys, *argv)
        shown = {q["id"]: q for q in env["data"]["questions"]}
        assert shown["tunnel.tailnet"]["current"] == "given" and shown["tunnel.tailnet"]["personal"] is True
        assert "madeup-tailnet" not in str(env), env
    # nor in check, plan or apply
    for argv in (["check"], ["plan"], ["apply"]):
        assert "madeup-tailnet" not in str(agent(capsys, *argv)), argv
