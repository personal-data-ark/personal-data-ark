"""The secrets the containers read, on POSIX (round 2 of the whole-system review, infrastructure M1;
DR-90), and the files beside the secrets folder that hold the store's passwords (crypto-auth L1). The
POSIX decisions are tested as data and with the system calls stood in for: this suite runs on Windows
too, and never asks Docker. Tests on pytest's own folders alone."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from pda import secret_files as sf
from pda import settings


def test_every_file_but_the_host_sides_own_is_a_containers_secret():
    for name in ("vapid_private.pem", "vapid_public.txt", "page_ts_authkey", "connector_ts_authkey", "home_mail"):
        assert sf.for_a_container(name), name
    for name in ("door.token", "door-handed.txt", "page-approval.pub", "page-approval.pub.before-lock",
                 "page-approval.pub.before-lock-2", "vapid_private.pem.new", ".hidden"):
        assert not sf.for_a_container(name), name


def test_a_containers_secret_is_0640_to_the_readers_group_and_nothing_is_ever_readable_by_others():
    assert sf.READER_GID == 10001
    assert sf.wanted_mode(sf.READER_GID, shared=True) == 0o640
    assert sf.wanted_mode(1000, shared=True) == 0o600, "its group not the readers': no group read"
    assert sf.wanted_mode(sf.READER_GID, shared=False) == 0o600, "the host side's own: 0600 whatever its group"
    assert sf.wanted_mode(sf.READER_GID, shared=True, group_ok=False) == 0o600, "the group is someone's: 0600"
    for gid in (0, 1000, sf.READER_GID):
        for shared in (True, False):
            for ok in (True, False):
                assert sf.wanted_mode(gid, shared, ok) & 0o037 == 0


def _accounts(*entries):
    return SimpleNamespace(getpwall=lambda: [SimpleNamespace(pw_name=n, pw_gid=g) for n, g in entries],
                           getpwuid=lambda uid: SimpleNamespace(pw_name="me"))


def _groups(members=None):
    def getgrgid(gid):
        if members is None or gid != sf.READER_GID:
            raise KeyError(gid)
        return SimpleNamespace(gr_name="pda-secrets", gr_mem=members)
    return SimpleNamespace(getgrgid=getgrgid)


def test_the_readers_group_is_not_used_when_this_machine_gives_it_to_another_account():
    assert sf.reader_group_problem(_groups(None), _accounts(("me", 1000)), me="me") is None, "no such group: the containers'"
    assert sf.reader_group_problem(_groups(["me"]), _accounts(("me", 1000)), me="me") is None, "you alone"
    said = sf.reader_group_problem(_groups(["me", "guest"]), _accounts(("me", 1000)), me="me")
    assert said and "guest" in said and "10001" in said
    said = sf.reader_group_problem(_groups([]), _accounts(("me", 1000), ("builder", sf.READER_GID)), me="me")
    assert said and "builder" in said, "an account whose own group it is"


class _FakePosix:
    """os.chown, os.chmod and os.lstat stood in for: a file's group and mode, and whether this account may
    give it the readers' group (you are in that group)."""

    def __init__(self, monkeypatch, gid=1000, mode=0o644, may_chgrp=True, group_problem=None):
        self.gid, self.mode, self.may = gid, mode, may_chgrp
        monkeypatch.setattr(sf, "WINDOWS", False)
        monkeypatch.setattr(sf, "reader_group_problem", lambda: group_problem)
        monkeypatch.setattr(sf.os, "chown", self.chown, raising=False)
        monkeypatch.setattr(sf.os, "chmod", self.chmod)
        monkeypatch.setattr(sf.os, "lstat", self.lstat)
        monkeypatch.setattr(Path, "is_dir", lambda self: False)

    def chown(self, path, uid, gid):
        assert uid == -1, "the owner is never changed"
        if not self.may:
            raise PermissionError(1, "Operation not permitted")
        self.gid = gid

    def chmod(self, path, mode):
        self.mode = mode

    def lstat(self, path):
        return SimpleNamespace(st_gid=self.gid, st_mode=stat.S_IFREG | self.mode, st_uid=1000)


def test_lock_gives_a_containers_secret_the_readers_group_where_it_may(monkeypatch, tmp_path):
    fake = _FakePosix(monkeypatch)
    sf.lock(tmp_path / "page_ts_authkey", shared=True)
    assert (fake.gid, fake.mode) == (sf.READER_GID, 0o640)
    assert sf.unreadable(tmp_path / "page_ts_authkey") is None
    assert sf._loose(tmp_path / "page_ts_authkey", shared=True) is None


def test_lock_keeps_a_secret_0600_when_the_group_cannot_be_given_and_says_what_to_do(monkeypatch, tmp_path):
    fake = _FakePosix(monkeypatch, may_chgrp=False)
    sf.lock(tmp_path / "vapid_private.pem", shared=True)
    assert (fake.gid, fake.mode) == (1000, 0o600)
    said = sf.unreadable(tmp_path / "vapid_private.pem")
    assert said and "sudo chgrp 10001 vapid_private.pem" in said and "groupadd -g 10001" in said
    assert "Never make it readable by others" in said
    # A group that is another account's too: not given, 0600, though this account could.
    fake = _FakePosix(monkeypatch, group_problem="the group 10001 is someone's")
    sf.lock(tmp_path / "home_mail", shared=True)
    assert (fake.gid, fake.mode) == (1000, 0o600)


def test_lock_keeps_the_host_sides_own_files_and_a_group_read_of_the_wrong_group_loose(monkeypatch, tmp_path):
    fake = _FakePosix(monkeypatch, gid=sf.READER_GID, mode=0o640)
    assert sf._loose(tmp_path / "door.token", shared=False), "the host side's own: the group may not read it"
    sf.lock(tmp_path / "door.token")
    assert (fake.gid, fake.mode) == (sf.READER_GID, 0o600)
    fake = _FakePosix(monkeypatch, gid=1000, mode=0o640)
    assert "0640" in sf._loose(tmp_path / "home_mail", shared=True), "your own group may not read it"
    fake = _FakePosix(monkeypatch, gid=sf.READER_GID, mode=0o644)
    assert sf._loose(tmp_path / "home_mail", shared=True), "others may read it"


def test_secure_secrets_gives_each_containers_secret_its_group_and_says_when_it_cannot(monkeypatch, tmp_path):
    """The command's decisions on POSIX, the files' groups and modes stood in for (a dict by name)."""
    folder = tmp_path / "secrets"
    folder.mkdir()
    for name in ("page_ts_authkey", "door.token"):
        (folder / name).write_text("made-up\n", encoding="ascii")
    state = {folder: [1000, 0o700], folder / "page_ts_authkey": [1000, 0o644], folder / "door.token": [1000, 0o644]}
    may = {"chgrp": False}

    def lstat(path):
        gid, mode = state[Path(path)]
        return SimpleNamespace(st_gid=gid, st_uid=1000, st_mode=(stat.S_IFDIR if Path(path) == folder else stat.S_IFREG) | mode)

    def chown(path, uid, gid):
        if not may["chgrp"]:
            raise PermissionError(1, "Operation not permitted")
        state[Path(path)][0] = gid

    def chmod(path, mode):
        state[Path(path)][1] = mode

    monkeypatch.setattr(sf, "WINDOWS", False)
    monkeypatch.setattr(sf, "reader_group_problem", lambda: None)
    monkeypatch.setattr(sf, "_is_link", lambda path: False)
    monkeypatch.setattr(sf.os, "lstat", lstat)
    monkeypatch.setattr(sf.os, "chown", chown, raising=False)
    monkeypatch.setattr(sf.os, "chmod", chmod)
    monkeypatch.setattr(sf.os, "getuid", lambda: 1000, raising=False)
    lines, ok = sf.secure(folder)
    assert ok and state[folder / "door.token"] == [1000, 0o600] and state[folder / "page_ts_authkey"] == [1000, 0o600]
    assert any("page_ts_authkey: on Linux's Docker Engine the container that mounts it cannot read it" in line
               for line in lines)
    assert not any("door.token: on Linux" in line for line in lines), "the host side's own is no container's"
    may["chgrp"] = True                                 # you joined the group: run it again
    lines, ok = sf.secure(folder)
    assert ok and state[folder / "page_ts_authkey"] == [sf.READER_GID, 0o640]
    assert state[folder / "door.token"] == [1000, 0o600]
    assert not any("cannot read it" in line for line in lines)
    lines, ok = sf.secure(folder, only_check=True)
    assert ok and sum("locked already" in line for line in lines) == 3


def test_secure_secrets_also_locks_settings_and_the_env_file(tmp_path, capsys):
    """Crypto-auth L1: settings.yaml and deploy/.env hold the store's passwords; the same command locks
    them beside the secrets folder (here pytest's own files), and leaves alone what is not there."""
    folder = tmp_path / "secrets"
    mine, env, missing = tmp_path / "settings.yaml", tmp_path / ".env", tmp_path / "absent.yaml"
    mine.write_text("store:\n  superuser_password: made-up-password\n", encoding="utf-8")
    env.write_text("PDA_STORE_PASSWORD=made-up-password\n", encoding="utf-8")
    if not sf.WINDOWS:
        os.chmod(mine, 0o644)
        os.chmod(env, 0o644)
    assert sf.main(folder, only_check=True, also=(mine, env, missing)) == 0
    said = capsys.readouterr().out
    assert str(mine) in said and str(env) in said and str(missing) not in said
    assert sf.main(folder, also=(mine, env, missing)) == 0
    said = capsys.readouterr().out
    assert said.count("locked to you, SYSTEM and the Administrators") == 2
    for each in (mine, env):
        assert sf.problems(each) == [] and sf._loose(each) is None, each
        if not sf.WINDOWS:
            assert stat.S_IMODE(os.stat(each).st_mode) == 0o600
    assert sf.main(folder, only_check=True, also=(mine, env)) == 0
    assert capsys.readouterr().out.count("locked already") == 2
    assert sf.ALSO == (sf.REPO / "settings.yaml", sf.REPO / "deploy" / ".env")
    assert sf.ALSO[0] == settings.USER_FILE and sf.ALSO[1] == settings.ENV_FILE


def test_the_command_locks_the_checkouts_settings_and_env_and_the_tests_folder_alone(monkeypatch, tmp_path):
    from action_agent import __main__ as main_module

    asked = []
    monkeypatch.setattr(sf, "main", lambda folder, only_check=False, also=(): asked.append((folder, also)) or 0)
    assert main_module.main(["secure-secrets", "--check"]) == 0
    assert main_module.main(["secure-secrets", "--folder", str(tmp_path)]) == 0
    assert asked == [(sf.SECRETS, sf.ALSO), (tmp_path, ())]


def test_the_env_file_is_written_locked(monkeypatch, tmp_path):
    """Crypto-auth L1: `python -m pda.settings env --write` writes deploy/.env through the secrets module,
    locked from the start (the folder is the checkout's own, not checked), over one written before."""
    monkeypatch.setattr(settings, "compose_problem", lambda *args, **kwargs: None)
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(settings, "SERVICE_SETTINGS_FILE", tmp_path / "services.local.yaml")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(settings.EXAMPLE_FILE))
    (tmp_path / ".env").write_text("old\n", encoding="utf-8")
    if not sf.WINDOWS:
        os.chmod(tmp_path / ".env", 0o644)
    written = []
    real = sf.write
    monkeypatch.setattr(sf, "write", lambda path, text, **kw: written.append((Path(path), kw)) or real(path, text, **kw))
    assert settings.main(["env", "--write"]) == 0
    assert written == [(tmp_path / ".env", {"own_folder": False, "encoding": "utf-8"})]
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert text.startswith("# Written by") and "PDA_" in text
    assert sf.problems(tmp_path / ".env") == [] and sf._loose(tmp_path / ".env") is None
    assert not (tmp_path / ".env.new").exists()
    if not sf.WINDOWS:
        assert stat.S_IMODE(os.stat(tmp_path / ".env").st_mode) == 0o600


@pytest.mark.skipif(os.name != "nt", reason="Windows access lists")
def test_on_windows_a_containers_secret_is_locked_like_the_rest(tmp_path):
    """Docker Desktop presents a bind mount readable whatever the access list: nothing changes there."""
    folder = tmp_path / "secrets"
    sf.write(folder / "page_ts_authkey", "made-up\n")
    assert sf.unreadable(folder / "page_ts_authkey") is None
    assert sf.problems(folder / "page_ts_authkey") == [] and sf._loose(folder / "page_ts_authkey", shared=True) is None
