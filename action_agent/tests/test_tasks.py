"""The VM's actions through narrow SYSTEM tasks (Part J3, DR-64), the controller's side, without Task
Scheduler: the seed's check (a wrong hash, a wrong size, a non-ISO refused), the staged seed the user's
side renders, asking a task by name and reading the result it wrote, whether the registered copy is the
repository's, and the controller choosing the tasks when they are there. Made-up folders in the test's
own temporary folder; `schtasks` and the ISO maker are replaced by fakes."""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from action_agent import config, controller, tasks

KEY = b"0123456789abcdef" * 4 + b"\n"


def made_up_iso(volume: str = "CIDATA", sectors: int = 19, terminator: bool = True, pvd: bytes = b"\x01CD001\x01") -> bytes:
    """An ISO 9660 image's skeleton: the system area, a primary volume descriptor named `volume`, a set
    terminator, a root folder's sector (enough for the shape the seed's check reads)."""
    data = bytearray(sectors * 2048)
    at = 16 * 2048
    data[at:at + 7] = pvd
    data[at + 40:at + 72] = volume.ljust(32).encode("ascii")
    if terminator:
        data[17 * 2048:17 * 2048 + 7] = b"\xffCD001\x01"
    return bytes(data)


def manifest(iso: bytes, key: bytes = KEY, **over) -> bytes:
    data = {"format": config.SEED_FORMAT, "vm": "made-up-agent-vm", "iso_sha256": hashlib.sha256(iso).hexdigest(),
            "iso_bytes": len(iso), "key_sha256": hashlib.sha256(key).hexdigest(), "made": "2026-11-17T09:00:00Z", **over}
    return json.dumps(data).encode()


def test_a_good_seed_passes_the_check():
    iso = made_up_iso()
    assert tasks.iso_problem(iso) is None
    assert tasks.check_staged(iso, KEY, manifest(iso), "made-up-agent-vm")["iso_bytes"] == len(iso)


BAD_SEEDS = [
    ("wrong hash", made_up_iso(), KEY, manifest(made_up_iso(), iso_sha256="0" * 64)),
    ("wrong size recorded", made_up_iso(), KEY, manifest(made_up_iso(), iso_bytes=19 * 2048 + 2048)),
    ("too small", made_up_iso(sectors=18), KEY, manifest(made_up_iso(sectors=18))),
    ("too large", made_up_iso(sectors=config.SEED_ISO_MAX // 2048 + 1), KEY,
     manifest(made_up_iso(sectors=config.SEED_ISO_MAX // 2048 + 1))),
    ("not whole sectors", made_up_iso() + b"x", KEY, manifest(made_up_iso() + b"x")),
    ("not an ISO", b"MZ" + bytes(19 * 2048 - 2), KEY, manifest(b"MZ" + bytes(19 * 2048 - 2))),
    ("another volume", made_up_iso("UBUNTU"), KEY, manifest(made_up_iso("UBUNTU"))),
    ("no terminator", made_up_iso(terminator=False), KEY, manifest(made_up_iso(terminator=False))),
    ("a key of another form", made_up_iso(), b"not a key\n", manifest(made_up_iso(), b"not a key\n")),
    ("a key with two lines", made_up_iso(), KEY + KEY, manifest(made_up_iso(), KEY + KEY)),
    ("the key's hash", made_up_iso(), KEY, manifest(made_up_iso(), key_sha256="1" * 64)),
    ("another VM", made_up_iso(), KEY, manifest(made_up_iso(), vm="another-vm")),
    ("another format", made_up_iso(), KEY, manifest(made_up_iso(), format="something/else")),
    ("a field more", made_up_iso(), KEY, manifest(made_up_iso(), run="calc.exe")),
    ("not JSON", made_up_iso(), KEY, b"\x00\x01"),
    ("too long a manifest", made_up_iso(), KEY, b" " * (config.SEED_MANIFEST_MAX + 1)),
]


@pytest.mark.parametrize("why,iso,key,text", BAD_SEEDS, ids=[case[0] for case in BAD_SEEDS])
def test_a_seed_that_is_not_the_one_made_is_refused(why, iso, key, text):
    with pytest.raises(tasks.SeedError):
        tasks.check_staged(iso, key, text, "made-up-agent-vm")


@pytest.fixture
def c(made_up, tmp_path):
    _, found = made_up
    return dataclasses.replace(found, vm_dir=str(tmp_path / "vm"))


def fake_iso_maker(calls):
    def run(args, **kwargs):
        calls.append(args)
        folder, iso = Path(args[args.index("-Folder") + 1]), Path(args[args.index("-Iso") + 1])
        assert sorted(p.name for p in folder.iterdir()) == ["meta-data", "user-data"]
        iso.write_bytes(made_up_iso())
        return subprocess.CompletedProcess(args, 0, "", "")
    return run


def test_the_user_side_stages_a_seed_the_task_will_take(c, tmp_path):
    staging = tmp_path / "staging"
    (staging / "files").mkdir(parents=True)
    (staging / "files" / "left-over").write_text("from an earlier try")
    (staging / "seed.iso").write_bytes(b"an old one")
    calls = []
    found = tasks.prepare_seed(c, staging, run=fake_iso_maker(calls))
    (args,) = calls
    assert args[:6] == list(tasks.POWERSHELL) and args[6] == str(tasks.SEED_SCRIPT)
    assert sorted(p.name for p in staging.iterdir()) == ["agent.key", "seed.iso", "seed.json"]   # the rendered files gone
    key, iso = (staging / "agent.key").read_bytes(), (staging / "seed.iso").read_bytes()
    assert tasks.check_staged(iso, key, (staging / "seed.json").read_bytes(), c.vm_name) == found
    assert found["key_sha256"] == hashlib.sha256(key).hexdigest()


def test_a_failed_iso_maker_or_a_staging_link_stages_nothing(c, tmp_path):
    staging = tmp_path / "staging"
    with pytest.raises(tasks.SeedError):
        tasks.prepare_seed(c, staging, run=lambda args, **kw: subprocess.CompletedProcess(args, 1, "", ""))
    assert not (staging / "seed.json").exists() and not (staging / "files").exists()
    if sys.platform == "win32":
        target, link = tmp_path / "elsewhere", tmp_path / "linked"
        target.mkdir()
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
        with pytest.raises(tasks.SeedError, match="link"):
            tasks.prepare_seed(c, link, run=fake_iso_maker([]))
        assert list(target.iterdir()) == []


def _result(folder: Path, action: str, result: str, at: dt.datetime, **more) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    data = {"action": action, "result": result, "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), **more}
    (folder / f"last-{action}.json").write_text(json.dumps(data), encoding="utf-8")


NOW = dt.datetime(2026, 11, 17, 9, 0, 0, tzinfo=dt.timezone.utc)


def _tasks(c, writes=None, code=0, prepare=None, last_run=lambda task: None):
    """The tasks with a fake `schtasks`: each ask is recorded, and `writes` (if given) plays the task.
    Task Scheduler's last run time is `last_run` (none readable, by default)."""
    asked = []
    folder = Path(config.task_dir(c))

    def run(args, **kwargs):
        asked.append(args)
        if writes:
            writes(folder)
        return subprocess.CompletedProcess(args, code, "", "")

    t = tasks.Tasks(c, run=run, now=lambda: NOW, sleep=lambda s: None, every=0,
                    prepare=prepare or (lambda c, staging: None), last_run=last_run)
    return t, asked, folder


def test_an_action_asks_its_task_by_name_and_reads_what_it_wrote(c):
    t, asked, folder = _tasks(c, writes=lambda f: _result(f, "start", "done", NOW, state="Running", message="started"))
    assert t.act("start", 5) == (True, None, "running")
    assert asked == [["schtasks.exe", "/Run", "/TN", "\\pda-action-agent\\made-up-agent-vm-start"]]
    assert t.last() == {"action": "start", "result": "done", "at": "2026-11-17T09:00:00Z", "state": "running"}


@pytest.mark.parametrize("written,expect", [
    ({"result": "failed", "why": "seed-refused"}, (False, "seed-refused", None)),
    ({"result": "failed", "why": "not-ours"}, (False, "task-failed", None)),
    ({"result": "failed", "why": "busy"}, (False, "busy", None)),                # another task's run held the lock
    ({"result": "failed", "why": "a word of its own"}, (False, "task-failed", None)),
])
def test_a_failed_task_is_reported_in_fixed_words(c, written, expect):
    t, _, _ = _tasks(c, writes=lambda f: _result(f, "stop", written["result"], NOW,
                                                  **{k: v for k, v in written.items() if k != "result"}))
    assert t.act("stop", 5) == expect


def test_no_result_an_old_result_or_a_refused_ask_is_never_taken_for_done(c):
    old = NOW - dt.timedelta(minutes=10)
    t, _, folder = _tasks(c)
    _result(folder, "start", "done", old)
    assert t.act("start", 0.05) == (False, "task-silent", None)          # the result from before the ask
    t, _, _ = _tasks(c, writes=lambda f: _result(f, "start", "running", NOW))
    assert t.act("start", 0.05) == (False, "task-silent", None)          # still under way at the end of the wait
    t, asked, _ = _tasks(c, code=1)
    assert t.act("start", 5) == (False, "task-failed", None) and len(asked) == 1


def test_a_rebuild_stages_its_seed_first_and_a_failed_seed_asks_nothing(c):
    order = []

    def prepare(cfg, staging):
        order.append(("seed", staging))

    t, asked, _ = _tasks(c, writes=lambda f: (order.append(("ask",)), _result(f, "rebuild", "done", NOW)), prepare=prepare)
    assert t.act("rebuild", 5)[0] is True
    assert order[0] == ("seed", Path(json.loads(config.as_json(c))["seed_staging"])) and order[1] == ("ask",)

    def broken(cfg, staging):
        raise tasks.SeedError("no ISO")

    t, asked, _ = _tasks(c, prepare=broken)
    assert t.act("rebuild", 5) == (False, "seed-failed", None) and asked == []

    # Part K's third fix round, L-c: a pinned key or a secrets folder another account may change is said
    # in fixed words (`secrets-unlocked`), the task never asked, never an exception the page waits on.
    from action_agent import secret_files

    def unlocked(cfg, staging):
        raise secret_files.Unsafe("made-up: the secrets folder may be changed by another account")

    t, asked, _ = _tasks(c, prepare=unlocked)
    assert t.act("rebuild", 5) == (False, "secrets-unlocked", None) and asked == []
    from action_agent import controller

    assert "secrets-unlocked" in controller.WHY


@pytest.mark.parametrize("text", ['{"action": "start", "result": "done"}', '{"action": "format", "result": "done", '
                                  '"at": "2026-11-17T09:00:00Z"}', '{"action": "start", "result": "maybe", "at": '
                                  '"2026-11-17T09:00:00Z"}', '["start"]', "not json", '{"action": "start", "result": '
                                  '"done", "at": "today"}'])
def test_a_result_file_of_another_shape_is_none(tmp_path, text):
    path = tmp_path / "last-start.json"
    path.write_text(text, encoding="utf-8")
    assert tasks.read_result(path) is None


def _register(c, **files):
    folder = Path(config.task_dir(c))
    folder.mkdir(parents=True, exist_ok=True)
    found = {name: hashlib.sha256((tasks.VM / name).read_bytes()).hexdigest() for name in tasks.COPIED}
    found["config.json"] = hashlib.sha256(config.as_json(c).encode()).hexdigest()
    found.update(files)
    (folder / tasks.REGISTERED).write_text(json.dumps({"format": "personal-data-ark/vm-tasks/1", "files": found}),
                                           encoding="utf-8")


def test_the_page_is_told_to_register_again_when_the_repository_differs(c):
    t = tasks.Tasks(c)
    assert t.status() == "none"
    _register(c)
    assert t.status() == "registered"
    _register(c, **{"vm.ps1": "0" * 64})
    assert t.status() == "stale"
    _register(c, **{"config.json": "0" * 64})                            # the settings changed since
    assert t.status() == "stale"


def test_stale_names_the_files_that_changed(c):
    """The review of J3, M1: "register again" says which file changed since the registration."""
    t = tasks.Tasks(c)
    assert t.changed() == ["vm.ps1", "common.ps1", "config.json"]       # nothing registered
    _register(c)
    assert t.changed() == []
    _register(c, **{"common.ps1": "0" * 64, "config.json": "1" * 64})
    assert t.changed() == ["common.ps1", "config.json"] and t.status() == "stale"


def test_a_result_from_a_run_that_began_before_the_ask_is_not_the_asks(c):
    """The review of J3, L5: a result written within the ask's slack by a run that Task Scheduler says
    began before this ask's run is not taken for it; where the last run time cannot be read, the slack
    alone decides (the window the docs name)."""
    earlier = NOW - dt.timedelta(seconds=2)            # someone's run of the same action, ending as we ask
    t, _, _ = _tasks(c, writes=lambda f: _result(f, "start", "done", earlier, state="Running"),
                     last_run=lambda task: NOW + dt.timedelta(seconds=1))
    assert t.act("start", 0.05) == (False, "task-silent", None)
    looked = []
    t, _, folder = _tasks(c, writes=lambda f: _result(f, "start", "done", earlier, state="Running"),
                          last_run=lambda task: looked.append(task))
    (folder / "last-start.json").unlink()
    assert t.act("start", 0.05) == (True, None, "running")
    assert looked and set(looked) == {"\\pda-action-agent\\made-up-agent-vm-start"}
    t, _, _ = _tasks(c, writes=lambda f: _result(f, "start", "done", NOW + dt.timedelta(seconds=3)),
                     last_run=lambda task: NOW + dt.timedelta(seconds=1))
    assert t.act("start", 5)[0] is True


def test_the_last_run_time_is_read_by_a_fixed_name_alone():
    seen = []

    def run(args, **kwargs):
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, "2026-11-17T09:00:01Z\r\n", "")

    assert tasks.last_run_time("\\pda-action-agent\\made-up-agent-vm-start", run=run) == NOW + dt.timedelta(seconds=1)
    assert "Get-ScheduledTaskInfo -TaskPath '\\pda-action-agent\\' -TaskName 'made-up-agent-vm-start'" in seen[0][-1]
    assert tasks.last_run_time("\\pda-action-agent\\x'; Write-Host y; '-start", run=run) is None
    assert len(seen) == 1
    assert tasks.last_run_time("\\pda-action-agent\\made-up-agent-vm-stop",
                               run=lambda a, **k: subprocess.CompletedProcess(a, 1, "", "denied")) is None


def test_the_words_a_task_never_writes_are_not_passed_on(tmp_path):
    """The review of J3, L4: a run that stops before it trusts its folder writes no result, so its words
    are not among the task's reasons; one found in a file anyway is dropped."""
    assert "folder-not-locked" not in tasks.TASK_WHY and "not-registered-here" not in tasks.TASK_WHY
    path = tmp_path / "last-start.json"
    path.write_text(json.dumps({"action": "start", "result": "failed", "at": "2026-11-17T09:00:00Z",
                                "why": "folder-not-locked"}), encoding="utf-8")
    assert "why" not in tasks.read_result(path)


class FakeTasks:
    def __init__(self, status="registered", result=(True, None, "running"), changed=()):
        self._status, self.result, self.asked, self._changed = status, result, [], list(changed)

    def status(self):
        return self._status

    def changed(self):
        return self._changed

    def last(self):
        return {"action": "start", "result": "done", "at": "2026-11-17T09:00:00Z", "state": "running"}

    def act(self, action, timeout):
        self.asked.append(action)
        return (True, None, "off") if action == "state" else self.result


def test_the_controller_asks_the_tasks_when_they_are_registered_and_tells_the_page(made_up):
    sent, scripts = [], []
    fake = FakeTasks(result=(False, "seed-refused", None))
    ctl = controller.Controller("made-up-agent-vm", sent.append, tasks=fake,
                                runner=lambda args, timeout: scripts.append(args) or (0, '{"state": "Off"}'))
    ctl.hello()
    assert sent[-1] == {"event": "tasks", "tasks": "registered", "changed": [],
                        "ran": {"action": "start", "result": "done", "at": "2026-11-17T09:00:00Z"}}
    stale = controller.Controller("made-up-agent-vm", sent.append, tasks=FakeTasks(status="stale", changed=["vm.ps1"]))
    stale.tell_tasks()
    assert sent[-1]["tasks"] == "stale" and sent[-1]["changed"] == ["vm.ps1"]
    ctl.handle({"id": "r-abcdefgh1", "vm": "made-up-agent-vm", "action": "rebuild"})
    for worker in ctl.threads:
        worker.join(5)
    assert fake.asked == ["rebuild", "state"] and scripts == []
    assert {"id": "r-abcdefgh1", "outcome": "failed", "why": "seed-refused", "state": "off"} in sent
    assert sent[-1]["event"] == "tasks"


MADE_UP_SID = "S-1-5-21-1000000001-1000000002-1000000003-1001"


def test_the_registration_is_prepared_as_the_daily_account(c, tmp_path, monkeypatch):
    """J3's second review, M-a and M-b: register-prepare writes what register.ps1 registers: the settings as
    vm-config gives them (config.json's very text), the account's name and SID, its seed staging folder (its
    own local application data), the SHA-256 of vm.ps1, common.ps1 and config.json; it prints them with the
    git state and the next step, which names that account."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    seen = []
    path, data, lines = tasks.prepare_registration(c, account=lambda: ("MADE-UP\\daily", MADE_UP_SID),
                                                   which=lambda name: seen.append(name) or None)
    assert path == tmp_path / "local" / "pda-action-agent" / "registration.json" == tasks.registration_file()
    assert json.loads(path.read_text(encoding="utf-8")) == data
    assert set(data) == {"format", "prepared", "account", "seed_staging", "files", "config"}
    assert data["format"] == tasks.REGISTRATION_FORMAT and data["account"] == {"name": "MADE-UP\\daily", "sid": MADE_UP_SID}
    assert data["config"] == config.as_json(c) and data["seed_staging"] == str(tmp_path / "local" / "pda-action-agent" / c.vm_name / "seed-staging")
    assert data["files"] == {"vm.ps1": hashlib.sha256((tasks.VM / "vm.ps1").read_bytes()).hexdigest(),
                             "common.ps1": hashlib.sha256((tasks.VM / "common.ps1").read_bytes()).hexdigest(),
                             "config.json": hashlib.sha256(config.as_json(c).encode("utf-8")).hexdigest()}
    assert seen == ["git"] and any(line.startswith("git: not found") for line in lines)
    for name, digest in data["files"].items():
        assert f"SHA-256 of {name}: {digest}" in lines
    assert "register.ps1 -User MADE-UP\\daily -WhatIf" in lines[-1]
    with pytest.raises(tasks.RegistrationError):
        tasks.prepare_registration(c, tmp_path / "x.json", account=lambda: ("NT AUTHORITY\\SYSTEM", "S-1-5-18"), which=lambda n: None)


def test_the_prepare_step_refuses_an_elevated_run_before_it_runs_anything(c, tmp_path):
    """C1 and M-a: git and Python run as the daily account alone; elevated (the token's check replaced), the
    prepare step stops before it asks whoami or git anything, and writes nothing."""
    ran = []
    with pytest.raises(tasks.RegistrationError, match="not elevated"):
        tasks.prepare_registration(c, tmp_path / "registration.json", run=lambda *a, **k: ran.append(a),
                                   elevated=lambda: True, which=lambda name: ran.append(name) or "git")
    assert ran == [] and not (tmp_path / "registration.json").exists()


def test_the_account_is_read_from_whoami_by_its_full_path():
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, f'"made-up\\daily","{MADE_UP_SID}"\r\n', "")
    assert tasks.current_account(run=run) == ("made-up\\daily", MADE_UP_SID)
    assert calls[0][0].lower().endswith("\\system32\\whoami.exe") and calls[0][1:] == ["/user", "/fo", "csv", "/nh"]
    with pytest.raises(tasks.RegistrationError):
        tasks.current_account(run=lambda args, **k: subprocess.CompletedProcess(args, 1, "", ""))


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not here")
def test_the_prepare_steps_git_state_only_reads(tmp_path):
    """The checkout's git state, printed by the prepare step (unelevated): the commit, that no
    remote-tracking branch holds it (a commit made here), the VM scripts changed from it and git diff --stat;
    git status runs without its optional lock, so the index is not rewritten. A made-up checkout."""
    repo = tmp_path / "checkout"
    (repo / "action_agent" / "vm").mkdir(parents=True)
    for name in ("vm.ps1", "common.ps1", "other.py"):
        (repo / "action_agent" / "vm" / name).write_text(f"{name}\n")

    def git(*args):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=made-up", "-c", "user.email=made-up@example.invalid", *args],
                       check=True, capture_output=True)
    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "a made-up commit")
    (repo / "action_agent" / "vm" / "vm.ps1").write_text("changed by someone\n")
    (repo / "action_agent" / "vm" / "other.py").write_text("changed too\n")
    index = repo / ".git" / "index"
    before = index.stat().st_mtime_ns
    lines = tasks.git_state(repo)
    text = "\n".join(lines)
    assert "a made-up commit" in text and "git: NO remote-tracking branch holds that commit" in text
    assert "git: CHANGED from that commit:  M action_agent/vm/vm.ps1" in text and "git: CHANGED from that commit:  M action_agent/vm/other.py" in text
    assert "git diff --stat HEAD" in text and index.stat().st_mtime_ns == before
    assert tasks.git_state(tmp_path / "not-a-checkout")[0].endswith("is not a git checkout git could read, so its state is not shown")


def test_without_tasks_the_controller_runs_the_script_as_before(made_up):
    sent, scripts = [], []
    ctl = controller.Controller("made-up-agent-vm", sent.append, tasks=FakeTasks(status="none"),
                                runner=lambda args, timeout: scripts.append(args) or (0, '{"state": "Running"}'))
    ctl.handle({"id": "r-abcdefgh2", "vm": "made-up-agent-vm", "action": "start"})
    for worker in ctl.threads:
        worker.join(5)
    assert [a[-1] for a in scripts] == ["Start", "State"]
    assert {"id": "r-abcdefgh2", "outcome": "done", "state": "running"} in sent
