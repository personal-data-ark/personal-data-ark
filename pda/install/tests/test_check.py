"""INS-9: `check` shows a hand edit without blocking it, and blocks only an invalid one; `adopt` then makes `check`
show no difference and keeps the edit, `restore` puts the render back byte for byte (docs/designs/install.md,
section 10; Part 8.1, DR-256, DR-257)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from pda.install.check import desktop_docker as REAL_DESKTOP_DOCKER
from pda.install.tests.conftest import ALL, agent, codes_of

MODEL = {**ALL, "machine.assistant": "model", "assistant.small_gpu": True}
MARKER = "Zq8Wv3Lp7Mk2Xr9T"        # a made-up store password, valid for pda.settings


def _applied(capsys, answers=MODEL):
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


def test_after_apply_with_every_answer_given_check_passes(clone, capsys):
    _applied(capsys)
    done = agent(capsys, "check")
    assert done["exit"] == 0 and done["ok"], done
    assert "files.hand-edit" not in codes_of(done)


def test_before_apply_check_says_what_is_not_done(clone, capsys):
    done = agent(capsys, "check")
    assert done["exit"] == 1 and "questions.unanswered" in codes_of(done) and "files.not-applied" in codes_of(done)


EDITS = {
    "value": (lambda t: t.replace("small_gpu: true", "small_gpu: false"), ["assistant.small_gpu"]),
    "key": (lambda t: t + "page:\n  today: 2026-10-05\n", ["page.today"]),
    "comment": (lambda t: t + "# a note of mine\n", []),
}


@pytest.mark.parametrize("edit", sorted(EDITS))
def test_a_hand_edit_warns_names_its_keys_and_lines_and_does_not_block(edit, clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    change, keys = EDITS[edit]
    path.write_bytes(change(path.read_text(encoding="utf-8")).encode("utf-8"))
    edited = path.read_bytes()
    done = agent(capsys, "check")
    hand = [f for f in done["findings"] if f["code"] == "files.hand-edit"]
    assert len(hand) == 1 and hand[0]["level"] == "warn"
    assert "adopt" in hand[0]["fix"]["say"] and "restore" in hand[0]["fix"]["say"]
    assert [k["key"] for k in done["data"]["difference"]["keys"]] == keys
    assert done["data"]["difference"]["lines"]["added"], done["data"]["difference"]
    # never blocking: no finding fails; deploy/ behind the edit is "not done yet" (apply writes it), else exit 0
    assert done["ok"] and set(codes_of(done)) & {"settings.invalid", "files.env-stale"} == set()
    behind = [f["message"] for f in done["findings"] if f["code"] == "files.not-applied"]
    assert done["exit"] == (1 if behind else 0) and all("deploy/" in m for m in behind)
    assert (edit == "comment") == (not behind)
    # apply leaves the edited file as it is, and writes the other files from it
    applied = agent(capsys, "apply")
    assert {f["path"]: f["state"] for f in applied["data"]["files"]}["settings.yaml"] == "left: a hand edit"
    assert path.read_bytes() == edited
    assert agent(capsys, "check")["exit"] == 0


def test_a_changed_password_is_shown_as_changed_never_its_value(clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    roles = "".join(f"    {r}:\n      password: {MARKER}{i}\n"
                    for i, r in enumerate(("sources", "page", "gateway", "page_dev")))
    path.write_text(path.read_text(encoding="utf-8") + f"store:\n  password: {MARKER}\n  roles:\n{roles}",
                    encoding="utf-8")
    done = agent(capsys, "check")
    key = next(k for k in done["data"]["difference"]["keys"] if k["key"] == "store.password")
    assert key["now"] == "changed" and done["ok"], done["findings"]
    for argv in (["check"], ["apply"], ["plan"], ["questions"], ["start", "--dry-run"]):
        env = agent(capsys, *argv)
        assert MARKER not in str(env) and MARKER[:6] not in str(env), argv


@pytest.mark.parametrize("bad", ["unknown: 1\n", "gateway:\n  mode: own\npage:\n  mode: own\n"],
                         ids=["fails-validation", "fails-demo-only"])
def test_an_edit_that_fails_validation_or_the_made_up_life_fails_check_and_apply_and_start_refuse(bad, clone,
                                                                                                capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8") + bad, encoding="utf-8")
    done = agent(capsys, "check")
    assert done["exit"] == 1 and not done["ok"]
    assert codes_of(done)[-1] in ("settings.invalid", "demo.not-demo") or \
        {"settings.invalid", "demo.not-demo"} & set(codes_of(done))
    for argv in (["apply"], ["start"], ["start", "--dry-run"]):
        refused = agent(capsys, *argv)
        assert refused["exit"] == 2, (argv, refused)
        assert {"settings.invalid", "demo.not-demo"} & set(codes_of(refused)), argv


def test_an_edited_env_fails_naming_the_file(clone, capsys):
    _applied(capsys)
    env = clone / "deploy" / ".env"
    env.write_text(env.read_text(encoding="utf-8") + "PDA_EXTRA=1\n", encoding="utf-8")
    done = agent(capsys, "check")
    stale = [f for f in done["findings"] if f["code"] == "files.env-stale"]
    assert done["exit"] == 1 and [f["message"] for f in stale] == [
        "deploy/.env is not what env --write would write now"]
    assert agent(capsys, "apply")["exit"] == 0 and agent(capsys, "check")["exit"] == 0


# --- adopt and restore (Part 8.1, DR-256, DR-257) ---------------------------------------------------------------

def _edited(capsys, clone, edit: str) -> tuple[bytes, bytes]:
    """After apply, the edit made: the engine's bytes, and the edit's."""
    _applied(capsys)
    path = clone / "settings.yaml"
    rendered = path.read_bytes()
    change, _ = EDITS[edit]
    path.write_bytes(change(rendered.decode("utf-8")).encode("utf-8"))
    return rendered, path.read_bytes()


@pytest.mark.parametrize("edit", sorted(EDITS))
def test_adopt_makes_check_show_no_difference_and_keeps_the_edit(edit, clone, capsys):
    import yaml

    _, edited = _edited(capsys, clone, edit)
    path = clone / "settings.yaml"
    dry = agent(capsys, "adopt", "--dry-run")
    assert dry["exit"] == 0 and dry["data"]["written"] is False and path.read_bytes() == edited
    done = agent(capsys, "adopt")
    assert done["exit"] == 0 and done["data"]["written"] is True, done["findings"]
    assert "adopt.done" in codes_of(done)
    after = agent(capsys, "check")
    assert after["exit"] == 0 and "files.hand-edit" not in codes_of(after), after["findings"]
    # the edit's settings are kept (every value the example's: no file at all, the engine's form); a comment is not
    # (the engine's form has none), and adopt says so
    from pda import settings

    def made(text):
        return settings.validate(yaml.safe_load(text) or {}, "settings.yaml").data

    assert made(path.read_bytes() if path.exists() else b"") == made(edited)
    assert path.exists() == (edit != "value")
    if edit == "comment":
        assert b"a note of mine" not in path.read_bytes() and "adopt.layout" in codes_of(done)
    if edit == "value":
        assert done["data"]["answers"] == ["assistant.small_gpu"] and done["data"]["kept"] == []
    if edit == "key":
        assert done["data"]["kept"] == ["page.today"]
        assert "page.today" in (clone / "build" / "install" / "draft.yaml").read_text(encoding="utf-8")
    # what was adopted is the engine's now: apply writes nothing more, and a second adopt has nothing to take
    again = agent(capsys, "apply")
    assert all(f["state"] == "unchanged" for f in again["data"]["files"]), again["data"]
    assert codes_of(agent(capsys, "adopt")) == ["adopt.nothing"]


@pytest.mark.parametrize("edit", sorted(EDITS))
def test_restore_puts_the_render_back_byte_for_byte(edit, clone, capsys):
    rendered, edited = _edited(capsys, clone, edit)
    path = clone / "settings.yaml"
    dry = agent(capsys, "restore", "--dry-run")
    assert dry["exit"] == 0 and dry["data"]["written"] is False and path.read_bytes() == edited
    assert dry["data"]["difference"]["lines"]["removed"]
    done = agent(capsys, "restore")
    assert done["exit"] == 0 and "restore.done" in codes_of(done), done["findings"]
    assert path.read_bytes() == rendered
    after = agent(capsys, "check")
    assert after["exit"] == 0 and "files.hand-edit" not in codes_of(after)
    assert codes_of(agent(capsys, "restore")) == ["restore.nothing"]


def test_adopt_never_puts_a_password_in_the_draft_and_restore_takes_it_away(clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    rendered = path.read_bytes()
    roles = "".join(f"    {r}:\n      password: {MARKER}{i}\n"
                    for i, r in enumerate(("sources", "page", "gateway", "page_dev")))
    path.write_text(path.read_text(encoding="utf-8") + f"store:\n  password: {MARKER}\n  roles:\n{roles}",
                    encoding="utf-8")
    edited = path.read_bytes()
    refused = agent(capsys, "adopt")
    assert refused["exit"] == 2 and codes_of(refused) == ["adopt.not-kept"], refused["findings"]
    assert "store.password" in refused["findings"][0]["message"]
    assert path.read_bytes() == edited
    draft = (clone / "build" / "install" / "draft.yaml").read_text(encoding="utf-8")
    # never blocking: check still only warns
    assert agent(capsys, "check")["ok"]
    restored = agent(capsys, "restore")
    assert restored["exit"] == 0 and path.read_bytes() == rendered
    key = next(k for k in restored["data"]["difference"]["keys"] if k["key"] == "store.password")
    assert key["was"] == "changed"
    for env in (refused, restored):
        assert MARKER not in str(env) and MARKER[:6] not in str(env)
    assert MARKER not in draft


@pytest.mark.parametrize("bad", ["unknown: 1\n", "a: [unclosed\n"], ids=["fails-validation", "does-not-parse"])
def test_adopt_refuses_an_invalid_edit_and_restore_is_the_way_out(bad, clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    rendered = path.read_bytes()
    path.write_text(path.read_text(encoding="utf-8") + bad, encoding="utf-8")
    edited = path.read_bytes()
    refused = agent(capsys, "adopt")
    assert refused["exit"] == 2 and "settings.invalid" in codes_of(refused)
    assert path.read_bytes() == edited
    done = agent(capsys, "restore")
    assert done["exit"] == 0 and path.read_bytes() == rendered, done["findings"]
    assert agent(capsys, "check")["exit"] == 0 and agent(capsys, "apply")["exit"] == 0


# --- own data: adopt and restore refuse it, by any sign, from a file that need not parse (install-8 review, H1) ------

OWN_PASSWORDS = "".join(f"    {r}:\n      password: {MARKER}{i}\n" for i, r in enumerate(("sources", "page", "gateway",
                                                                                          "page_dev")))
OWN_FILES = {
    # the review's file: both modes own, and five passwords of the user's own
    "modes-and-passwords": f"gateway:\n  mode: own\npage:\n  mode: own\nstore:\n  password: {MARKER}\n  roles:\n"
                           f"{OWN_PASSWORDS}".encode("utf-8"),
    "one-mode": b"gateway:\n  mode: own\n",
    "a-mode-not-demo": b"page:\n  mode: mine\n",
    "a-mailbox": b"sources:\n  mail:\n  - name: home\n",
    "the-mark": b"# PDA_STORE_OWN_DATA=1\n",
    "a-mode-in-a-file-that-does-not-parse": b"gateway:\n  mode: own\n  [unclosed\n",
    "a-flow-mode-that-does-not-parse": b"gateway: {mode: own\n",
    "a-mailbox-that-does-not-parse": b"sources:\n  mail:\n  - name: home\n  [unclosed\n",
    "a-password-that-does-not-parse": f"store:\n  password: {MARKER}\n  [unclosed\n".encode("utf-8"),
    "not-utf8-with-a-mode": b"\xff\xfe\ngateway:\n  mode: own\n",
    "utf16": "gateway:\n  mode: own\n".encode("utf-16"),
}


@pytest.mark.parametrize("name", sorted(OWN_FILES))
def test_adopt_and_restore_refuse_a_file_that_serves_own_data_and_write_nothing(name, clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    path.write_bytes(OWN_FILES[name])
    before = sorted(p.name for p in clone.iterdir())
    for command in ("restore", "adopt"):
        for argv in ([command], [command, "--dry-run"]):
            env = agent(capsys, *argv)
            assert env["exit"] == 2 and codes_of(env) == ["demo.not-demo"], (argv, env["findings"])
            assert MARKER not in str(env) and "home" not in str(env), argv
            assert path.read_bytes() == OWN_FILES[name], argv
    assert sorted(p.name for p in clone.iterdir()) == before          # no copy either: nothing was replaced


def test_the_store_marked_own_is_refused_by_adopt_and_restore(clone, capsys):
    _, edited = _edited(capsys, clone, "value")
    env_file = clone / "deploy" / ".env"
    env_file.write_text(env_file.read_text(encoding="utf-8").replace("PDA_STORE_OWN_DATA=0", "PDA_STORE_OWN_DATA=1"),
                        encoding="utf-8")
    for command in ("restore", "adopt"):
        env = agent(capsys, command)
        assert env["exit"] == 2 and codes_of(env) == ["demo.store-own"], env["findings"]
    assert (clone / "settings.yaml").read_bytes() == edited


@pytest.mark.parametrize("command", ["restore", "adopt"])
def test_what_adopt_or_restore_replaces_is_kept_beside_it_locked_and_named_alone(command, clone, capsys):
    from pda import secret_files

    _, edited = _edited(capsys, clone, "key")
    done = agent(capsys, command)
    assert done["exit"] == 0, done["findings"]
    copy = done["data"]["copy"]
    assert copy.startswith(f"settings.yaml.before-{command}-") and "/" not in copy and "\\" not in copy
    kept = clone / copy
    assert kept.read_bytes() == edited
    assert secret_files.problems(kept) == [] and secret_files._loose(kept) is None
    said = [f for f in done["findings"] if f["code"] == "files.copy-kept"]
    assert len(said) == 1 and said[0]["message"].endswith(copy)
    assert "2026-10-05" not in said[0]["message"]                     # the path alone, never what it holds
    # gitignored, as settings.yaml is
    import subprocess

    from pda.install.tests.test_output import REPO
    ignored = subprocess.run(["git", "-C", str(REPO), "check-ignore", "-q", "--no-index", copy], check=False)
    assert ignored.returncode == 0


def test_restore_keeps_a_file_that_is_not_utf8_byte_for_byte(clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    path.write_bytes(b"\xff\xfe not text\r\n\x80\n")
    done = agent(capsys, "restore")
    assert done["exit"] == 0 and (clone / done["data"]["copy"]).read_bytes() == b"\xff\xfe not text\r\n\x80\n"


# --- adopt keeps an allow-list alone (install-8 review, M1) ----------------------------------------------------------

WIDENING = {
    "callers.claude": "callers:\n  claude:\n    mail:\n      level: full\n",
    "store.database": "store:\n  database: store_demo\n  demo_database: store\n",
    "store.user": "store:\n  user: pda_otheruser\n",
    "compose.test_project": "compose:\n  test_project: pda-otherproject\n",
    "connector.clients": "connector:\n  clients:\n  - claude.ai\n  - chatgpt\n",
    "demo.seed": "demo:\n  seed: 4271\n",
    "action_agent.cpus": "action_agent:\n  cpus: 3\n",
}


@pytest.mark.parametrize("key", sorted(WIDENING))
def test_adopt_refuses_every_key_that_may_widen_what_is_served_naming_it_alone(key, clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8") + WIDENING[key], encoding="utf-8")
    edited = path.read_bytes()
    for argv in (["adopt", "--dry-run"], ["adopt"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env) == ["adopt.not-kept"], (argv, env["findings"])
        assert key in env["findings"][0]["message"]
        for value in ("full", "store_demo", "pda_otheruser", "pda-otherproject", "chatgpt", "4271"):
            assert value not in env["findings"][0]["message"], value
    assert path.read_bytes() == edited
    assert key not in (clone / "build" / "install" / "draft.yaml").read_text(encoding="utf-8")


def test_the_kept_keys_are_listed_before_the_yes(clone, capsys, monkeypatch):
    import io

    from pda.install import __main__ as main
    from pda.install import check

    _, edited = _edited(capsys, clone, "key")
    dry = agent(capsys, "adopt", "--dry-run")
    assert dry["data"]["kept"] == ["page.today"] and "adopt.kept" in codes_of(dry)
    told = next(f for f in dry["findings"] if f["code"] == "adopt.kept")
    assert told["message"].endswith("page.today") and told["fix"]["by"] == "agent"
    monkeypatch.setattr(check, "interactive", lambda: True)
    monkeypatch.setattr("sys.stdin", io.StringIO("no\n"))
    assert main.main(["adopt"]) == 1
    out = capsys.readouterr().out
    assert 0 <= out.index("Kept as written, by name: page.today") < out.index("Go ahead?")
    assert (clone / "settings.yaml").read_bytes() == edited


def test_a_kept_key_an_older_adopt_wrote_is_dropped_and_never_rendered(clone, capsys):
    import yaml

    _applied(capsys)
    path = clone / "build" / "install" / "draft.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["kept"] = {"callers.claude": {"mail": {"level": "full", "beyond": "ask"}}, "page.today": "2026-10-05"}
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    env = agent(capsys, "restore")
    said = [f["message"] for f in env["findings"] if f["code"] == "draft.migrated"]
    assert said and "callers.claude" in said[0] and "dropped" in said[0]
    from pda.install import engine
    assert engine.read_draft(engine.Clone(clone)).kept == {"page.today": "2026-10-05"}
    written = yaml.safe_load((clone / "settings.yaml").read_text(encoding="utf-8"))
    assert "callers" not in written and str(written["page"]["today"]) == "2026-10-05"


# --- adopt leaves a machine's default unanswered (install-8 review, L4) ------------------------------------------

def test_adopt_leaves_a_value_this_machines_default_gives_unanswered(clone, capsys, monkeypatch):
    from pda.install import check, engine, manifest

    _applied(capsys, {**ALL, "machine.assistant": "model"})            # assistant.small_gpu never answered
    path = clone / "settings.yaml"
    path.write_text((path.read_text(encoding="utf-8") if path.exists() else "") +
                    "assistant:\n  small_gpu: false\n  num_ctx: 131072\n", encoding="utf-8")
    done = agent(capsys, "adopt")
    assert done["exit"] == 0, done["findings"]
    answers = engine.read_draft(engine.Clone(clone)).answers
    assert "assistant.small_gpu" not in answers and answers["assistant.num_ctx"] == 131072
    # on a smaller card the default is true: false is then the user's own choice, and an answer
    monkeypatch.setattr(check, "_FACTS", [manifest.Facts(nvidia=True, memory_mib=4096)])
    path.write_text(path.read_text(encoding="utf-8").replace("assistant:\n", "assistant:\n  small_gpu: false\n"),
                    encoding="utf-8")
    done = agent(capsys, "adopt")
    assert done["exit"] == 0, done["findings"]
    assert engine.read_draft(engine.Clone(clone)).answers["assistant.small_gpu"] is False


def test_restore_puts_back_a_file_that_is_not_utf8(clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    rendered = path.read_bytes()
    path.write_bytes(b"\xff\xfe not text\n")
    done = agent(capsys, "restore")
    assert done["exit"] == 0 and path.read_bytes() == rendered, done["findings"]


def test_adopt_and_restore_with_nothing_edited_say_so_and_write_nothing(clone, capsys):
    _applied(capsys)
    before = (clone / "settings.yaml").read_bytes()
    assert codes_of(agent(capsys, "adopt")) == ["adopt.nothing"]
    assert codes_of(agent(capsys, "restore")) == ["restore.nothing"]
    assert (clone / "settings.yaml").read_bytes() == before


def test_a_person_without_a_terminal_is_asked_nothing_and_nothing_is_written(clone, capsys, monkeypatch):
    import json

    from pda.install import __main__ as main
    from pda.install import check

    monkeypatch.setattr(check, "interactive", lambda: False)          # not the test runner's stdin (L6)
    _, edited = _edited(capsys, clone, "value")
    for fix in ("adopt", "restore"):
        assert main.main([fix]) == 2
        said = capsys.readouterr()
        assert "asks your yes in a terminal" in said.err
        assert (clone / "settings.yaml").read_bytes() == edited
        # --json is not --agent: the yes is still the person's (install-8 review, L2)
        assert main.main(["--json", fix]) == 2
        env = json.loads(capsys.readouterr().out)
        assert [f["code"] for f in env["findings"]][-1] == "refused.yes-in-terminal"
        assert (clone / "settings.yaml").read_bytes() == edited


@pytest.mark.parametrize("fix", ["adopt", "restore"])
def test_with_json_a_person_is_asked_on_stderr_and_stdout_holds_the_envelope(fix, clone, capsys, monkeypatch):
    import io
    import json

    from pda.install import __main__ as main
    from pda.install import check

    _, edited = _edited(capsys, clone, "value")
    monkeypatch.setattr(check, "interactive", lambda: True)
    monkeypatch.setattr("sys.stdin", io.StringIO("no\n"))
    assert main.main(["--json", fix]) == 1
    said = capsys.readouterr()
    env = json.loads(said.out)
    assert f"{fix}.declined" in [f["code"] for f in env["findings"]] and "Go ahead?" in said.err
    assert (clone / "settings.yaml").read_bytes() == edited


@pytest.mark.parametrize("fix", ["adopt", "restore"])
def test_the_input_ending_at_the_yes_is_an_outcome_never_a_traceback(fix, clone, capsys, monkeypatch):
    import io
    import json

    from pda.install import __main__ as main
    from pda.install import check

    _, edited = _edited(capsys, clone, "value")
    monkeypatch.setattr(check, "interactive", lambda: True)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main.main([fix]) == 1
    said = capsys.readouterr()
    assert "Traceback" not in said.out + said.err and "the input ended before your answer" in said.out
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main.main(["--json", fix]) == 1
    env = json.loads(capsys.readouterr().out)
    assert [f["code"] for f in env["findings"]][-1] == f"{fix}.stopped" and env["data"]["written"] is False

    class CtrlC(io.StringIO):
        def readline(self, *a):
            raise KeyboardInterrupt

    monkeypatch.setattr("sys.stdin", CtrlC())
    assert main.main([fix]) == 1
    assert (clone / "settings.yaml").read_bytes() == edited


def test_a_person_in_a_terminal_sees_the_difference_and_says_yes_or_no(clone, capsys, monkeypatch):
    import io

    from pda.install import __main__ as main
    from pda.install import check

    rendered, edited = _edited(capsys, clone, "value")
    monkeypatch.setattr(check, "interactive", lambda: True)
    monkeypatch.setattr("sys.stdin", io.StringIO("no\n"))
    assert main.main(["restore"]) == 1
    out = capsys.readouterr().out
    assert "assistant.small_gpu: no -> yes" in out and "Go ahead?" in out
    assert (clone / "settings.yaml").read_bytes() == edited
    monkeypatch.setattr("sys.stdin", io.StringIO("yes\n"))
    assert main.main(["restore"]) == 0
    assert (clone / "settings.yaml").read_bytes() == rendered


def test_the_draft_refuses_a_kept_key_it_may_not_hold(clone, capsys):
    from pda.install import engine

    path = clone / "build" / "install" / "draft.yaml"
    path.write_text(path.read_text(encoding="utf-8") + f"kept:\n  store.password: {MARKER}\n", encoding="utf-8")
    env = agent(capsys, "check")
    assert env["exit"] == 2 and codes_of(env) == ["draft.unreadable"] and MARKER not in str(env)
    for key, value in (("tunnel.tailnet", "sample-tailnet-q7.ts.net"), ("sources", []), ("page.today", "tskey-abc"),
                       ("no.such.key", 1)):
        assert engine.kept_problem(key, value), key
    assert engine.kept_problem("page.today", "2026-10-05") is None


# --- the platform's status and Docker installed but not on the PATH (DR-326) ----------------------------------------
# The demo's first install, on Windows 10: the preflight said "Windows: the demo runs on Windows 11", though README's
# Platforms table says Windows 10 is untested; and right after Docker Desktop was installed, a terminal opened before
# it could not see `docker`, and the preflight said Docker was missing.

@pytest.mark.parametrize("system,build,named,status", [
    ("Windows", 19045, "Windows 10", "untested: built for it, not yet run on one"),
    ("Windows", 22631, "Windows 11", "tested, with Docker Desktop"),
    ("Linux", None, "Linux", "the core is checked by CI's Linux job"),
    ("Darwin", None, "macOS", "untested"),
    ("FreeBSD", None, "FreeBSD", "not claimed"),
], ids=["windows-10", "windows-11", "linux", "macos", "other"])
def test_the_platform_status_is_readmes(system, build, named, status, monkeypatch):
    from pda.install import check
    monkeypatch.setattr(check, "windows_build", lambda: build)
    got_named, got_status = check.platform_status(system)
    assert got_named == named and got_status.startswith(status) and "README.md, Platforms" in got_status


def test_plan_says_windows_10_is_untested(clone, docker, capsys, monkeypatch):
    from pda.install import check
    monkeypatch.setattr(check.platform, "system", lambda: "Windows")
    monkeypatch.setattr(check, "windows_build", lambda: 19045)
    env = agent(capsys, "plan")
    os_said = next(f for f in env["findings"] if f["code"] == "preflight.os")
    assert os_said["message"] == "Windows 10: untested: built for it, not yet run on one (README.md, Platforms)"


@pytest.mark.parametrize("on_path,installed,expected", [
    (None, True, "preflight.docker-not-on-path"),         # installed, this terminal opened before: a new terminal
    (None, False, "preflight.docker-missing"),            # not installed: the line that installs it
    ("C:/Docker/docker.exe", True, "preflight.docker-missing"),   # on the PATH and still not answering: not running
], ids=["installed-not-on-path", "not-installed", "on-path-not-running"])
def test_docker_installed_but_not_on_this_terminals_path(on_path, installed, expected, clone, docker, capsys,
                                                         monkeypatch, tmp_path):
    from pda.install import check
    exe = tmp_path / "Docker" / "resources" / "bin" / "docker.exe"
    if installed:
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
    monkeypatch.setattr(check.platform, "system", lambda: "Windows")
    monkeypatch.setattr(check, "windows_build", lambda: 22631)
    monkeypatch.setattr(check, "which", lambda name: "git" if name == "git" else (on_path if name == "docker" else None))
    monkeypatch.setattr(check, "DESKTOP_DOCKER", (str(exe),))
    monkeypatch.setattr(check, "desktop_docker", REAL_DESKTOP_DOCKER)    # conftest replaces it for every other test
    docker.set(engine=False)
    env = agent(capsys, "plan")
    found = next(f for f in env["findings"] if f["code"].startswith("preflight.docker"))
    assert found["code"] == expected, env["findings"]
    assert found["fix"]["by"] == "user"
    if expected == "preflight.docker-not-on-path":
        assert str(exe) in found["message"] and "open a new terminal" in found["fix"]["say"]
    else:
        assert "winget install -e --id Docker.DockerDesktop" in found["fix"]["say"]
        assert "then open a new terminal" in found["fix"]["say"]


def test_the_linux_line_installs_docker_engine(monkeypatch):
    from pda.install import check
    code, values = check.docker_down("Linux", OSError("docker info could not run (FileNotFoundError)"))
    assert code == "preflight.docker-missing" and "docs.docker.com/engine/install" in values["install"]
    assert check.docker_down("Linux", OSError("permission denied"))[0] == "preflight.docker-access"


# --- the Node.js versions are web/app/package.json's (DR-343) -------------------------------------------------------

def test_the_node_versions_are_the_pages_own():
    import json
    from pathlib import Path
    from pda.install import check
    engines = json.loads((Path(__file__).resolve().parents[3] / "web" / "app" / "package.json").read_text(
        encoding="utf-8"))["engines"]["node"]
    shown = " || ".join(f"^{a}.{b}.{c}" if top is not None else f">={a}.{b}.{c}" for a, b, c, top in check.NODE)
    assert shown == engines


@pytest.mark.parametrize("version,fits", [
    ("v26.13.1", True), ("v24.15.0", True), ("v24.16.2", True), ("v22.22.2", True), ("v22.23.0", True),
    ("v27.0.0", True), ("v24.14.9", False), ("v22.22.1", False), ("v25.1.0", False), ("v23.4.0", False),
    ("v20.11.0", False), ("not a version", False), ("", False),
])
def test_node_fits_as_package_json_says(version, fits):
    from pda.install import check
    assert check.node_fits(version) is fits


@pytest.mark.skipif(os.name != "nt", reason="%LOCALAPPDATA% is expanded on Windows alone")
def test_a_per_user_docker_desktop_is_found_too(tmp_path, monkeypatch):
    """Docker Desktop installed for one user (`%LOCALAPPDATA%\Programs\DockerDesktop`, as on the first outing's
    computer) is found as the machine-wide install is (DR-326), with the real list of places."""
    from pda.install import check

    exe = tmp_path / "Programs" / "DockerDesktop" / "resources" / "bin" / "docker.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    real = Path(check.DESKTOP_DOCKER[0])
    monkeypatch.setattr(Path, "is_file", lambda self: self != real and Path.exists(self))   # no machine-wide copy
    assert REAL_DESKTOP_DOCKER() == exe
    monkeypatch.delenv("LOCALAPPDATA")
    assert REAL_DESKTOP_DOCKER() is None                    # unexpanded, never looked up as a relative path
