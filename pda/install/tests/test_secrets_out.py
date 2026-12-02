"""INS-5: no secret value reaches the engine's output in agent mode (docs/designs/install.md, section 10), with the
key in its file and, since Part 6.1, typed into its own prompt (test_ins5_with_the_key_typed_into_its_prompt); with
the refusals of section 5.6: a secret is never an answer, never in the draft, and its value is never repeated; an
option that needs its explanation's ack is refused without it (INS-21's answer half; test_connect.py proves INS-21
whole for connect.funnel and connect.local)."""

from __future__ import annotations

import base64
import hashlib

import pytest

from pda.install import engine
from pda.install.tests.conftest import ALL, ack, agent, codes_of
from pda.install.tests.test_refusals import _argv, _subcommands

KEY = "tskey-madeup7Qx2Wz9Lp4Nv8"                 # a made-up value of a Tailscale key's prefix (not its whole shape)
PASSWORD = "made.up.store.word"                      # a made-up store password, valid for pda.settings
MARKERS = (KEY, PASSWORD)
MADE_UP_WORD = "madeup"     # every made-up fixture's word, shared with others: not a part of the key's random part
DIGESTS = ("md5", "sha1", "sha224", "sha256", "sha384", "sha512", "blake2b", "blake2s", "sha3_256")


def _forms(marker: str) -> set[str]:
    """Every form of a marker the engine could print (INS-5): the marker; with a key, every six characters of its
    random part (after `tskey-` and the fixtures' shared word), else its first six; each digest the standard library
    makes, in hex, whole and as its first 16 characters (an ack's length), of the marker and of what is written to
    its file (the marker and a line end); its base64 and hex; and its length said."""
    random = marker.removeprefix("tskey-").removeprefix(MADE_UP_WORD) if marker.startswith("tskey-") else None
    out = {marker, *([random[i:i + 6] for i in range(len(random) - 5)] if random else [marker[:6]])}
    for text in (marker, marker + "\n"):
        data = text.encode("utf-8")
        for name in DIGESTS:
            digest = hashlib.new(name, data).hexdigest()
            out |= {digest, digest[:16]}
        out |= {base64.b64encode(data).decode(), base64.urlsafe_b64encode(data).decode().rstrip("="), data.hex()}
        out |= {f'"length": {len(text)}', f"{len(text)} characters", f"length {len(text)}"}
    return out


MARKER_FORMS = {marker: _forms(marker) for marker in MARKERS}


def _leaks(text: str) -> list[str]:
    return sorted({shown for marker in MARKERS for shown in MARKER_FORMS[marker] if shown in text})


def _files_leak(folder, kept=()) -> dict[str, list[str]]:
    """Every file under `folder` (the test's own temporary folder: the clone, the stand-in docker's log and world,
    any other) but `kept` (the key's own file), read as text whatever it holds: those where a form of a marker is."""
    out = {}
    skip = {k.resolve() for k in kept}
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.resolve() not in skip:
            found = _leaks(path.read_bytes().decode("utf-8", errors="replace"))
            if found:
                out[str(path.relative_to(folder))] = found
    return out


def test_the_forms_searched_are_the_keys_own():
    """The key's random part is searched six characters at a time, the fixtures' shared word left out; the digests of
    the file's contents are among the forms."""
    forms = MARKER_FORMS[KEY]
    assert "7Qx2Wz" in forms and "Lp4Nv8" in forms and MADE_UP_WORD not in forms
    assert hashlib.sha256((KEY + "\n").encode()).hexdigest() in forms
    assert hashlib.sha256(KEY.encode()).hexdigest()[:16] in forms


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
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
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
    for given in ([], ["--ack", "0" * 16], ["--ack", "1" * 16]):
        env = agent(capsys, "answer", f"{qid}={value}", *given)
        assert env["exit"] == 2 and codes_of(env) == ["refused.needs-ack"], given
    assert agent(capsys, "answer", f"{qid}={value}", "--ack", ack(capsys, qid))["exit"] == 0
    # turning it back off needs no ack
    off = "none" if qid == "connect.local" else "false"
    assert agent(capsys, "answer", f"{qid}={off}")["exit"] == 0


def test_ins5_with_the_key_typed_into_its_prompt(clone, docker, capsys, monkeypatch, tmp_path):
    """Part 6.1: the key typed into its own prompt (a stand-in for getpass), then every agent subcommand and a whole
    Funnel run, up, started again and off again, each step's exit held: no form of the key (_forms: the key, every
    six characters of its random part, its length, its base64 and hex, and every digest of it and of what its file
    holds) in anything the engine says, on stdout or stderr, in agent mode or a person's, nor in any file under the
    test's temporary folder (the clone, the draft and build/install/, the settings and deploy/ files, the stand-in
    docker's log of every call it was given); only the key's own file holds it."""
    import json

    from pda import secret_files
    from pda.install import __main__ as main
    from pda.install import check
    from pda.install.tests.test_secrets import FUNNEL, funnel_applied, type_key

    monkeypatch.setattr(secret_files, "unreadable", lambda path: None)
    monkeypatch.setattr(check, "leakscan", lambda root, env: (0, check.LEAK_PASSED))
    funnel_applied(capsys, FUNNEL)
    code, said, _ = type_key(monkeypatch, capsys, KEY)
    assert code == 0 and _leaks(said) == [], said
    docker.set(health="demo", up_volumes=["ark-demo_store-data", "ark-demo_connector-tailscale"])
    seen = [said]
    steps = [(["secrets"], 0), (["plan"], 0), (["questions", "--stage", "connect"], 0),
             (["explain", "connect.funnel"], 0), (["apply"], 0), (["check"], 0), (["start", "--dry-run"], 0),
             (["start"], 0), (["check", "--containers"], 0), (["tour"], 0), (["tour", "--end"], 0),
             (["secrets", "--replace", "connector_ts_authkey"], 1)]
    # change is the wizard's (an agent is refused); adopt and restore find no hand edit (Part 8.1)
    expected = {"change": 2, "doctor": 0, "stop": 1, "remove": 1, "reset": 1}   # a removal waits on --yes (DR-280)
    steps += [(_argv(n), expected.get(n, 0)) for n in sorted(_subcommands()) if n != "connect"]
    steps += [(["start"], 0), (["check", "--containers"], 0)]                    # Funnel on again, and running
    steps += [(["doctor", "--containers"], 0), (["doctor", "--bundle"], 0)]       # Part 9: the bundle too (INS-25)
    # and with a hand edit: shown, adopted, edited again and restored (Part 8.1)
    steps += [("edit", 0), (["check"], 0), (["adopt", "--dry-run"], 0), (["adopt"], 0), ("edit", 0),
              (["restore", "--dry-run"], 0), (["restore"], 0)]
    for argv, code in steps:
        if argv == "edit":
            path = clone / "settings.yaml"
            path.write_text(path.read_text(encoding="utf-8") + "# a note of mine\n", encoding="utf-8")
            continue
        env = agent(capsys, *argv)
        assert env["exit"] == code, (argv, [(f["code"], f["message"]) for f in env["findings"] if f["level"] == "fail"])
        seen.append(json.dumps(env))
    # a person's words too, stdout and stderr
    for argv in (["plan"], ["questions", "--stage", "connect"], ["explain", "connect.funnel"], ["check"],
                 ["check", "--containers"], ["secrets"], ["tour"]):
        assert main.main(argv) in (0, 1), argv
        words = capsys.readouterr()
        seen += [words.out, words.err]
    # the trailing off: Funnel is on and its node runs here, so it is really turned off
    assert "connector-sidecar" in docker.world["last_up"]["services"]
    off = agent(capsys, "connect", "--off", "funnel")
    assert off["exit"] == 0 and "connect.funnel-off" in codes_of(off), off["findings"]
    assert off["data"]["stopped"] == ["connector-sidecar"]
    seen.append(json.dumps(off))
    after = agent(capsys, "secrets")
    assert after["exit"] == 0 and codes_of(after) == ["secrets.not-needed"]
    seen.append(json.dumps(after))
    assert _leaks("\n".join(seen)) == []
    key_file = clone / "secrets" / "connector_ts_authkey"
    assert _files_leak(tmp_path, kept=[key_file]) == {}
    assert docker.log.exists() and docker.calls()                      # the stand-in's log was among them
    assert key_file.read_text(encoding="ascii") == KEY + "\n"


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
    _applied(capsys, {**ALL, "connect.funnel": True, "tunnel.tailnet": tailnet}, "--ack", ack(capsys, "connect.funnel"))
    for argv in (["questions", "--stage", "connect"], ["questions", "--stage", "connect", "--advanced"]):
        env = agent(capsys, *argv)
        shown = {q["id"]: q for q in env["data"]["questions"]}
        assert shown["tunnel.tailnet"]["current"] == "given" and shown["tunnel.tailnet"]["personal"] is True
        assert "madeup-tailnet" not in str(env), env
    # nor in check, plan or apply
    for argv in (["check"], ["plan"], ["apply"]):
        assert "madeup-tailnet" not in str(agent(capsys, *argv)), argv
