"""The one secret (docs/designs/install.md, section 6; Part 6.1, DR-218, DR-219): `secrets` in agent mode says names,
states and the user's command alone and never takes a key; in a terminal of the user's own it asks without echo,
checks the shape, writes the key locked and runs secure-secrets; the Linux group step is named, never run; on
Windows `--open-window` opens a console whose handles are its own. Every key here is made up, typed by a stand-in
for getpass: no key is read from anywhere real, no window is opened and no terminal asked."""

from __future__ import annotations

from fnmatch import fnmatch

import pytest
import yaml

from pda import secret_files
from pda.install import __main__ as main
from pda.install import engine, manifest, secrets
from pda.install.tests.conftest import ALL, ack, agent, codes_of
from pda.install.tests.test_secrets_out import KEY, _leaks

TAILNET = "sample-tailnet-q7.ts.net"          # holds no part of the made-up key
FUNNEL = {**ALL, "connect.funnel": True, "tunnel.tailnet": TAILNET, "tunnel.connector_hostname": "demo-mcp",
          "connect.clients": "claude.ai"}      # every question of the connect stage answered
ANOTHER = "tskey-madeupR3n8Vb6Hq1Jw"            # a second made-up value of the same prefix


def _pairs(answers: dict) -> list[str]:
    return [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]


def funnel_applied(capsys, answers: dict = FUNNEL) -> None:
    assert agent(capsys, "answer", *_pairs(answers), "--ack", ack(capsys, "connect.funnel"))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


class Typed:
    """A stand-in for getpass: what the user types, and every prompt it was given."""

    def __init__(self, *said: str):
        self.said, self.prompts = list(said), []

    def __call__(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        if not self.said:
            raise AssertionError("asked for a key when none should be asked")
        return self.said.pop(0)


def type_key(monkeypatch, capsys, *typed: str, argv=("secrets",), personal: str = "",
             hostname: str = "") -> tuple[int, str, Typed]:
    """`python -m pda.install secrets` in the user's own terminal, the key typed into its prompt; `personal`, the
    tailnet, and `hostname`, the connector's machine name, typed where their prompts ask (Enter elsewhere)."""
    getpass = Typed(*typed)
    monkeypatch.setattr(secrets, "interactive", lambda: True)
    monkeypatch.setattr(secrets, "getpass", getpass)
    answers = {secrets.ASK_PERSONAL["tunnel.tailnet"]: personal,
               secrets.ASK_PERSONAL["tunnel.connector_hostname"]: hostname}
    monkeypatch.setattr(secrets, "ask", lambda prompt="": answers.get(prompt, ""))
    code = main.main(list(argv))
    said = capsys.readouterr()
    return code, said.out + said.err, getpass


@pytest.fixture(autouse=True)
def node_reads(monkeypatch):
    """The node's group can read the key (Linux's Docker Engine); test_the_group_step... says otherwise."""
    monkeypatch.setattr(secret_files, "unreadable", lambda path: None)


# --- agent mode: names and states alone, the user's command, never a key ----------------------------------------

def test_without_funnel_no_secret_is_needed(clone, capsys):
    assert agent(capsys, "answer", *_pairs(ALL))["exit"] == 0
    env = agent(capsys, "secrets")
    assert env["exit"] == 0 and codes_of(env) == ["secrets.not-needed"] and env["data"]["secrets"] == []


def test_a_missing_key_is_the_users_step_with_the_command_for_their_own_window(clone, capsys):
    funnel_applied(capsys)
    env = agent(capsys, "secrets")
    assert env["exit"] == 1 and codes_of(env) == ["secrets.missing"]
    (step,) = env["user_steps"]
    assert step["run"] == secrets.command() and step["run"].endswith("-m pda.install secrets")
    assert "terminal window of your own (not the agent's)" in step["say"] and "without showing" in step["say"]
    assert env["data"]["secrets"] == [{"name": "connector_ts_authkey", "for": "the demo's Funnel node",
                                       "state": "missing", "locked": None, "shape": None, "readable": None}]
    assert env["data"]["personal"] == [{"id": "tunnel.tailnet", "state": "given"},
                                       {"id": "tunnel.connector_hostname", "state": "given"}]


def test_agent_mode_has_no_way_to_hand_the_engine_a_key(clone, capsys):
    """No option takes a key's value: --replace takes the name of a secret the installer asks for, and a key given
    there is refused without being repeated; nothing is read from stdin (the agent helper fails any read)."""
    funnel_applied(capsys)
    takes = {a.dest for a in main.parser()._subparsers._group_actions[0].choices["secrets"]._actions
             if a.nargs != 0 and a.option_strings}
    assert takes == {"replace"}
    for argv in (["secrets", "--replace", KEY], ["secrets", KEY]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env) == ["refused.bad-argument"] and _leaks(str(env)) == []
    assert not (clone / "secrets" / "connector_ts_authkey").exists()


def test_a_person_outside_a_terminal_is_refused_and_nothing_is_read(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    monkeypatch.setattr(secrets, "interactive", lambda: False)
    monkeypatch.setattr(secrets, "getpass", Typed())
    assert main.main(["secrets"]) == 2
    said = capsys.readouterr()
    assert "terminal window of your own" in said.err
    # nothing was written there: the folder holds the answers' own values alone (DR-290)
    assert sorted(p.name for p in (clone / "secrets").iterdir()) == [engine.PERSONAL_FILE]


# --- the prompt, in the user's own terminal -------------------------------------------------------------------------

def test_the_prompt_writes_the_key_locked_and_never_says_it(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    code, said, typed = type_key(monkeypatch, capsys, KEY)
    assert code == 0, said
    assert typed.prompts == ["connector_ts_authkey (not shown as you type): "]
    path = clone / "secrets" / "connector_ts_authkey"
    assert path.read_text(encoding="ascii") == KEY + "\n"
    assert secret_files.problems(path) == [] and secret_files.problems(path.parent) == []
    assert secrets.state(path) == {"name": "connector_ts_authkey", "for": "the demo's Funnel node", "state": "set",
                                   "locked": True, "shape": True, "readable": True}
    assert "connector_ts_authkey: set, locked" in said and "secure-secrets:" in said
    assert _leaks(said) == [] and KEY not in said
    assert not path.with_name(path.name + ".new").exists()
    env = agent(capsys, "secrets")                         # and the agent, asking again, sees set
    assert env["exit"] == 0 and codes_of(env) == ["secrets.set"] and _leaks(str(env)) == []


def test_one_trailing_line_end_is_stripped(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    assert type_key(monkeypatch, capsys, KEY + "\r\n")[0] == 0
    assert (clone / "secrets" / "connector_ts_authkey").read_text(encoding="ascii") == KEY + "\n"


@pytest.mark.parametrize("typed", ["", "not-a-key-at-all", "tskey-", "tskey-has a space", KEY + "\n\n",
                                   "tskey-madeupéLp4Nv8Q2"])
def test_a_key_of_another_shape_is_never_written_nor_repeated(typed, clone, capsys, monkeypatch):
    funnel_applied(capsys)
    code, said, _ = type_key(monkeypatch, capsys, typed)
    assert code == 1 and "nothing was written" in said
    assert not (clone / "secrets" / "connector_ts_authkey").exists()
    if len(typed.strip()) > len("tskey-"):
        assert typed.strip() not in said


def test_a_key_that_is_set_is_not_asked_again_unless_replaced(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    assert type_key(monkeypatch, capsys, KEY)[0] == 0
    code, said, typed = type_key(monkeypatch, capsys)          # a getpass that fails if asked
    assert code == 0 and typed.prompts == [] and "connector_ts_authkey: set" in said
    env = agent(capsys, "secrets", "--replace", "connector_ts_authkey")
    assert env["exit"] == 1 and codes_of(env) == ["secrets.replace"]
    assert env["user_steps"][0]["run"] == secrets.command("connector_ts_authkey")
    assert type_key(monkeypatch, capsys, ANOTHER, argv=("secrets", "--replace", "connector_ts_authkey"))[0] == 0
    assert (clone / "secrets" / "connector_ts_authkey").read_text(encoding="ascii") == ANOTHER + "\n"


def test_the_tailnet_may_be_typed_into_the_prompt_instead_of_the_chat(clone, capsys, monkeypatch):
    funnel_applied(capsys, {**ALL, "connect.funnel": True})
    assert agent(capsys, "secrets")["data"]["personal"] == [{"id": "tunnel.tailnet", "state": "missing"},
                                                            {"id": "tunnel.connector_hostname", "state": "missing"}]
    code, said, _ = type_key(monkeypatch, capsys, KEY, personal=TAILNET)
    assert code == 0, said
    assert engine.read_draft(engine.Clone(clone)).answers["tunnel.tailnet"] == TAILNET
    assert TAILNET in (clone / "settings.yaml").read_text(encoding="utf-8")       # written by the engine's apply
    env = agent(capsys, "secrets")
    assert env["data"]["personal"][0] == {"id": "tunnel.tailnet", "state": "given"} and TAILNET not in str(env)


def test_the_connectors_machine_name_may_be_typed_into_the_prompt_and_is_never_echoed(clone, capsys, monkeypatch):
    """install-6 review, L7: section 6.3's personal values are both taken by the prompt; what is typed there is
    written to the draft and the settings, and never said back, there or to the agent."""
    name = "quiet-node-k4"                         # a made-up machine name
    funnel_applied(capsys, {**ALL, "connect.funnel": True})
    code, said, _ = type_key(monkeypatch, capsys, KEY, personal=TAILNET, hostname=name)
    assert code == 0, said
    assert name not in said and TAILNET not in said
    assert engine.read_draft(engine.Clone(clone)).answers["tunnel.connector_hostname"] == name
    assert name in (clone / "settings.yaml").read_text(encoding="utf-8")
    for argv in (["secrets"], ["questions", "--stage", "connect"], ["check"], ["plan"], ["apply"]):
        env = agent(capsys, *argv)
        assert name not in str(env), argv
    env = agent(capsys, "secrets")
    assert env["data"]["personal"] == [{"id": "tunnel.tailnet", "state": "given"},
                                       {"id": "tunnel.connector_hostname", "state": "given"}]
    shown = {q["id"]: q for q in agent(capsys, "questions", "--stage", "connect")["data"]["questions"]}
    assert shown["tunnel.connector_hostname"]["current"] == "given" and shown["tunnel.connector_hostname"]["personal"]


# --- a write that failed (install-6 review, L3) --------------------------------------------------------------------

def test_a_write_that_fails_after_the_file_beside_it_was_made_leaves_no_key_there(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    real = secret_files.lock

    def lock(path, shared=False):
        if str(path).endswith(".new"):
            raise OSError("a forced failure of the lock")
        return real(path, shared)

    monkeypatch.setattr(secret_files, "lock", lock)
    code, said, _ = type_key(monkeypatch, capsys, KEY)
    assert code == 1 and "nothing was written" in said and _leaks(said) == []
    folder = clone / "secrets"
    assert not (folder / "connector_ts_authkey").exists() and not (folder / "connector_ts_authkey.new").exists()
    assert [p.name for p in folder.iterdir()] == [engine.PERSONAL_FILE]     # the answers' own values (DR-290)
    env = agent(capsys, "secrets")
    assert codes_of(env) == ["secrets.missing"]


def test_a_half_written_key_is_its_own_state_and_never_shown(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    (clone / "secrets").mkdir(exist_ok=True)
    (clone / "secrets" / "connector_ts_authkey.new").write_text(KEY + "\n", encoding="ascii")   # a crash's leftover
    env = agent(capsys, "secrets")
    assert env["exit"] == 1 and codes_of(env) == ["secrets.partial"], env["findings"]
    assert env["data"]["secrets"][0]["state"] == "partial" and env["user_steps"][0]["run"] == secrets.command()
    assert _leaks(str(env)) == []
    # start waits for it as for a missing key; the prompt replaces it
    assert codes_of(agent(capsys, "start"))[-1] == "secrets.partial"
    assert type_key(monkeypatch, capsys, ANOTHER)[0] == 0
    assert not (clone / "secrets" / "connector_ts_authkey.new").exists()
    assert codes_of(agent(capsys, "secrets")) == ["secrets.set"]


def test_a_tailnet_that_is_not_one_is_refused_as_an_answer_is(clone, capsys, monkeypatch):
    funnel_applied(capsys, {**ALL, "connect.funnel": True})
    code, said, _ = type_key(monkeypatch, capsys, KEY, personal="not a tailnet")
    assert code == 1 and "tunnel.tailnet" in said
    assert "tunnel.tailnet" not in engine.read_draft(engine.Clone(clone)).answers


# --- the group step, a key not locked, another file ----------------------------------------------------------------

def test_the_group_step_is_the_users_named_and_never_run(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    assert type_key(monkeypatch, capsys, KEY)[0] == 0
    monkeypatch.setattr(secret_files, "unreadable", lambda path: "its group is not the readers' (a stand-in)")
    env = agent(capsys, "secrets")
    assert env["exit"] == 1 and codes_of(env) == ["secrets.group"]
    finding = env["findings"][0]
    assert finding["fix"]["by"] == "user" and "sudo groupadd -g 10001 pda-secrets" in finding["fix"]["say"]
    assert "sudo usermod -aG pda-secrets" in env["user_steps"][0]["say"]
    assert env["data"]["secrets"][0]["readable"] is False


def test_a_key_not_locked_or_of_another_shape_is_said_never_shown(clone, capsys):
    funnel_applied(capsys)
    (clone / "secrets").mkdir(exist_ok=True)
    path = clone / "secrets" / "connector_ts_authkey"
    path.write_text("madeup-not-a-key-Zq8Wv3\n", encoding="ascii")        # by hand: unlocked, another shape
    env = agent(capsys, "secrets")
    assert env["exit"] == 1 and set(codes_of(env)) == {"secrets.unlocked", "secrets.shape"}
    assert "madeup-not-a-key" not in str(env)
    assert env["data"]["secrets"][0]["locked"] is False and env["data"]["secrets"][0]["shape"] is False


def test_a_settings_file_naming_another_key_file_is_refused(clone, capsys):
    funnel_applied(capsys)
    import yaml
    path = clone / "settings.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["tunnel"]["connector_authkey_file"] = "elsewhere/the-key"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    env = agent(capsys, "secrets")
    assert env["exit"] == 2 and codes_of(env)[-1] == "secrets.elsewhere", env["findings"]
    assert "elsewhere/the-key" not in str(env)


def test_apply_with_the_key_in_place_runs_secure_secrets_and_shows_no_folder(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    assert type_key(monkeypatch, capsys, KEY)[0] == 0
    env = agent(capsys, "apply")
    said = [f["message"] for f in env["findings"] if f["code"] == "secrets.secured"]
    assert said and all("<clone>" in s for s in said)
    assert str(clone) not in str(env) and str(clone.resolve()) not in str(env)


# --- Windows: a window of its own ---------------------------------------------------------------------------------

def test_open_window_opens_a_console_of_its_own_on_windows_alone(clone, capsys, monkeypatch):
    funnel_applied(capsys)
    opened = []
    monkeypatch.setattr(secrets, "open_window", lambda c, replace: opened.append(replace))
    monkeypatch.setattr(secrets, "windows", lambda: False)
    env = agent(capsys, "secrets", "--open-window")
    assert env["exit"] == 2 and codes_of(env) == ["refused.bad-argument"] and opened == []
    monkeypatch.setattr(secrets, "windows", lambda: True)
    env = agent(capsys, "secrets", "--open-window")
    assert env["exit"] == 1 and codes_of(env) == ["secrets.window"] and opened == [None]
    assert env["user_steps"] == [] and env["findings"][0]["fix"]["by"] == "user"


def test_the_window_gets_no_handle_of_the_agents(clone, monkeypatch):
    seen = {}

    class Popen:
        def __init__(self, argv, **kw):
            seen.update(kw, argv=argv)

    monkeypatch.setattr(secrets.subprocess, "Popen", Popen)
    secrets.open_window(engine.Clone(clone), None)
    assert seen["argv"][1:] == ["-m", "pda.install", "secrets", "--in-window"]
    assert not {"stdin", "stdout", "stderr", "shell"} & set(seen) and seen["close_fds"] is True
    assert seen["creationflags"] == getattr(secrets.subprocess, "CREATE_NEW_CONSOLE", 0)


# --- the user's own values are never the draft's (install-10 review, M1; DR-290) ---------------------------------------

PRIVATE = tuple(p.rstrip("/") for p in manifest.PRIVATE_FILES)


def _private(rel: str) -> bool:
    """Whether a path of the clone is one of rule 4's private files (the guides never read them; the deny list covers
    them)."""
    return any(rel == p or rel.startswith(p + "/") or fnmatch(rel, p) for p in PRIVATE)


def _files_holding(root, value: str) -> list[str]:
    """Every file under the test's folder (the clone, the stand-in docker's log and world, a bundle) where `value` is,
    but the clone's private files."""
    out = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel.startswith("clone/") and _private(rel[len("clone/"):]):
            continue
        if value in path.read_bytes().decode("utf-8", errors="replace"):
            out.append(rel)
    return out


def test_a_tailnet_typed_into_the_prompt_is_in_no_file_but_the_private_ones_and_in_no_output(clone, capsys,
                                                                                              monkeypatch, docker):
    from pda.install import check

    monkeypatch.setattr(check, "leakscan", lambda root, env: (0, check.LEAK_PASSED))     # never the real one
    name = "quiet-node-k4"
    funnel_applied(capsys, {**ALL, "connect.funnel": True})
    code, said, _ = type_key(monkeypatch, capsys, KEY, personal=TAILNET, hostname=name)
    assert code == 0 and TAILNET not in said and name not in said
    # the render still writes them, through the engine: settings.yaml (and deploy/.env) are rule 4's
    settings = (clone / "settings.yaml").read_text(encoding="utf-8")
    assert TAILNET in settings and name in settings
    private = clone / "secrets" / engine.PERSONAL_FILE
    assert TAILNET in private.read_text(encoding="utf-8") and secret_files.problems(private) == []
    draft = (clone / "build" / "install" / "draft.yaml").read_text(encoding="utf-8")
    assert TAILNET not in draft and name not in draft
    assert "tunnel.tailnet: given" in draft and "tunnel.connector_hostname: given" in draft
    loaded = engine.read_draft(engine.Clone(clone))
    assert loaded.answers["tunnel.tailnet"] == TAILNET and loaded.applied["tunnel.connector_hostname"] == name
    docker.set(health="demo")
    for argv in (["plan"], ["questions", "--stage", "connect"], ["explain", "tunnel.tailnet"],
                 ["explain", "connect.funnel"], ["secrets"], ["apply", "--dry-run"], ["apply"], ["check"],
                 ["check", "--containers"], ["start", "--dry-run"], ["doctor"], ["doctor", "--bundle"],
                 ["stop", "--dry-run"], ["remove", "--dry-run"], ["reset", "--dry-run"],
                 ["remove", "--everything", "--dry-run"], ["tour", "--list"], ["answer", "demo.page=true"]):
        env = agent(capsys, *argv)
        assert TAILNET not in str(env) and name not in str(env), argv
    assert any(f.name.startswith("pda-support-") for f in (clone / "build" / "install").iterdir()), \
        "the bundle was written, and is searched with the rest"
    assert _files_holding(clone.parent, TAILNET) == [] and _files_holding(clone.parent, name) == []


def test_an_old_draft_holding_the_values_in_plain_text_has_them_moved_on_its_next_write(clone, capsys):
    funnel_applied(capsys)
    path = clone / "build" / "install" / "draft.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    given = data.pop("personal")
    assert set(given) == {"tunnel.tailnet", "tunnel.connector_hostname"}
    data["answers"].update({"tunnel.tailnet": TAILNET, "tunnel.connector_hostname": "demo-mcp"})
    data["applied"].update({"tunnel.tailnet": TAILNET, "tunnel.connector_hostname": "demo-mcp"})
    (clone / "secrets" / engine.PERSONAL_FILE).unlink()
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")       # as Part 10.1 wrote it
    before = engine.read_draft(engine.Clone(clone))
    assert before.answers["tunnel.tailnet"] == TAILNET and before.applied["tunnel.tailnet"] == TAILNET
    assert agent(capsys, "answer", "demo.page=false")["exit"] == 0                 # its next write
    assert TAILNET not in path.read_text(encoding="utf-8")
    assert not path.with_name("draft.yaml.new").exists()
    assert TAILNET in (clone / "secrets" / engine.PERSONAL_FILE).read_text(encoding="utf-8")
    after = engine.read_draft(engine.Clone(clone))
    assert after.answers == {**before.answers, "demo.page": False} and after.applied == before.applied
    assert "files.hand-edit" not in codes_of(agent(capsys, "check"))


def test_a_draft_whose_private_file_is_gone_or_not_the_engines_is_refused(clone, capsys):
    funnel_applied(capsys)
    private = clone / "secrets" / engine.PERSONAL_FILE
    held = private.read_text(encoding="utf-8")
    private.unlink()
    env = agent(capsys, "plan")
    assert codes_of(env)[-1] == "draft.unreadable" and f"secrets/{engine.PERSONAL_FILE}" in str(env)
    secret_files.write(private, held.replace("tunnel.tailnet:", "connect.funnel:"), encoding="utf-8", shared=False)
    env = agent(capsys, "plan")
    assert codes_of(env)[-1] == "draft.unreadable" and TAILNET not in str(env)


def test_the_private_file_goes_when_no_value_of_the_users_is_given(clone, capsys):
    funnel_applied(capsys)
    private = clone / "secrets" / engine.PERSONAL_FILE
    assert private.is_file()
    draft = engine.read_draft(engine.Clone(clone))
    draft.answers = {k: v for k, v in draft.answers.items() if k not in engine.personal_ids()}
    draft.applied = {k: v for k, v in draft.applied.items() if k not in engine.personal_ids()}
    engine.write_draft(engine.Clone(clone), draft)
    assert not private.exists()
    assert "\npersonal:" not in (clone / "build" / "install" / "draft.yaml").read_text(encoding="utf-8")


def test_the_personal_ids_are_the_prompts_and_the_manifests():
    """Every value the prompt asks for (ASK_PERSONAL) and every answer the manifest marks personal is kept out of the
    draft; the file is the host side's own (0600 on POSIX, never a container's) and a source may not name it."""
    from pda import settings

    marked = {q.id for q in manifest.QUESTIONS if q.personal}
    assert set(secrets.ASK_PERSONAL) <= engine.personal_ids() and marked <= engine.personal_ids()
    assert engine.PERSONAL_FILE in secret_files.HOST_ONLY and engine.PERSONAL_FILE in settings.OTHER_SECRETS
    assert not secret_files.for_a_container(engine.PERSONAL_FILE)
