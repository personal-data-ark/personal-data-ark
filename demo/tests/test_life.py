"""The made-up life: deterministic from its seed and anchor, the size the design asks, made-up
values only, and files a mail server and a calendar reader can take as they are."""

from __future__ import annotations

import datetime as dt
import email
import importlib.util
import json
import os
import re
import subprocess
import sys
from email import policy
from pathlib import Path

import pytest

from demo import files, life

ANCHOR = dt.date(2026, 10, 5)
REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def made():
    return life.make_life(7, ANCHOR)


@pytest.fixture(scope="module")
def rendered(made):
    return files.render(made)


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix() + ("/" if p.is_dir() else ""): (b"" if p.is_dir() else p.read_bytes())
            for p in sorted(root.rglob("*"))}


def test_two_runs_with_one_seed_write_identical_files(tmp_path):
    for name in ("a", "b"):
        files.write(files.render(life.make_life(7, ANCHOR)), tmp_path / name)
    a, b = tree(tmp_path / "a"), tree(tmp_path / "b")
    assert a == b
    assert len([n for n in a if "/cur/" in n]) >= 290


def test_the_command_line_writes_the_same_bytes(tmp_path):
    from demo.__main__ import main

    for name in ("a", "b"):
        assert main(["generate", "--seed", "7", "--anchor", "2026-10-05", "--out", str(tmp_path / name),
                     "--account", "demo", "--database", "store_demo"]) == 0
    assert tree(tmp_path / "a") == tree(tmp_path / "b")
    assert tree(tmp_path / "a")["store_demo.sql"] == files.render(life.make_life(7, ANCHOR))["store_demo.sql"]


def test_separate_processes_with_different_hash_seeds_write_the_same_bytes(tmp_path):
    # Each generation in its own Python, with its own PYTHONHASHSEED, so set and dict order
    # that hangs on string hashing cannot hide behind one process's luck.
    args = ["generate", "--seed", "7", "--anchor", "2026-10-05", "--account", "demo",
            "--database", "store_demo", "--user-database", "store"]
    for name, hash_seed in (("a", "1"), ("b", "2024")):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        result = subprocess.run([sys.executable, "-m", "demo", *args, "--out", str(tmp_path / name)],
                                cwd=REPO, env=env, capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr
    files.write(files.render(life.make_life(7, ANCHOR)), tmp_path / "c")
    assert tree(tmp_path / "a") == tree(tmp_path / "b") == tree(tmp_path / "c")


def test_day_and_month_names_do_not_follow_the_locale():
    for path in sorted((REPO / "demo").rglob("*.py")):
        if "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"strftime\([^)]*%[aAbBcxXp]", text), path.name
    assert life.DAYS[ANCHOR.weekday()] == "Monday" and life.MONTHS[ANCHOR.month - 1] == "October"


def test_another_seed_gives_another_life():
    assert files.render(life.make_life(8, ANCHOR))["people.json"] != files.render(life.make_life(7, ANCHOR))["people.json"]


def test_nothing_reads_the_clock():
    for path in sorted((REPO / "demo").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b(today|now|utcnow)\(|time\.time\(|random\.(random|choice|seed)\(", text), path.name


def test_the_generator_needs_only_the_standard_library():
    for name in ("life", "files"):
        text = (REPO / "demo" / f"{name}.py").read_text(encoding="utf-8")
        imported = set(re.findall(r"^(?:from|import) ([a-z_]+)", text, re.M))
        assert imported <= {"__future__", "datetime", "random", "dataclasses", "hashlib", "json", "email",
                            "os", "re", "pathlib", "demo"}, name


def test_the_size_of_the_life(made, rendered):
    assert len(made.people) == 40
    assert 290 <= len(made.messages) <= 320
    assert len(made.errands) == 12
    assert len(made.events) >= 25
    manifest = json.loads(rendered["manifest.json"])
    assert manifest["counts"]["messages"] == len(made.messages)
    assert manifest["anchor"] == "2026-10-05" and manifest["seed"] == 7


def test_the_dates_hang_on_the_anchor(made):
    start = dt.datetime.combine(ANCHOR - dt.timedelta(weeks=8), dt.time(), life.TZ)
    end = dt.datetime.combine(ANCHOR, dt.time(9), life.TZ)
    assert all(start <= m.sent < end for m in made.messages)
    weeks = {(m.sent.date() - start.date()).days // 7 for m in made.messages}
    assert set(range(8)) <= weeks <= set(range(9)), "mail in each of the eight weeks (and the anchor's morning)"
    later = life.make_life(7, ANCHOR + dt.timedelta(days=7))
    assert [m.sent - dt.timedelta(days=7) for m in later.messages] == [m.sent for m in made.messages]


def test_only_made_up_addresses_and_phones(made):
    spec = importlib.util.spec_from_file_location("pc_for_demo", REPO / "scripts" / "privacy_check.py")
    pc = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = pc  # its dataclasses look their module up there
    spec.loader.exec_module(pc)
    for p in [made.me, *made.people]:
        assert pc.email_allowed(p.email.split("@", 1)[1]), p.email
        if p.phone:
            assert re.fullmatch(r"555-01\d\d", p.phone), p.phone
    for m in made.messages:
        for addr in re.findall(r"[\w.+-]+@[\w.-]+", m.body):
            assert pc.email_allowed(addr.split("@", 1)[1].rstrip(".")), addr


def test_the_mailbox_is_maildir_of_rfc5322_messages(made, rendered):
    names = [n for n in rendered if n.startswith("mail/")]
    for folder in ("INBOX", "Sent"):
        assert f"mail/{folder}/new/" in names and f"mail/{folder}/tmp/" in names
    cur = [n for n in names if "/cur/" in n]
    assert len(cur) == len(made.messages)
    for name in cur:
        assert re.fullmatch(r"mail/(INBOX|Sent)/cur/\d{10}\.M\d{4}\.demo!2,R?S?", name), name
        data = rendered[name]
        assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
        msg = email.message_from_bytes(data, policy=policy.default)
        for header in ("From", "To", "Subject", "Date", "Message-ID"):
            assert msg[header], (name, header)
    sent = [n for n in cur if n.startswith("mail/Sent/")]
    assert sent and all(n.endswith("S") for n in sent)


def test_replies_are_threaded(made):
    by_id = {m.message_id: m for m in made.messages}
    replies = [m for m in made.messages if m.in_reply_to]
    assert len(replies) > 50
    for m in replies:
        assert m.subject.startswith("Re: ")
        if m.in_reply_to in by_id:
            assert by_id[m.in_reply_to].sent < m.sent


def test_the_planted_cases(made, rendered):
    planted = json.loads(rendered["manifest.json"])["planted"]
    assert set(planted) == set(life.PLANTED)
    assert len(planted["three-unanswered"]["files"]) == 3
    week = [m for m in made.messages if m.planted == "three-unanswered"]
    assert all(not m.answered and ANCHOR - dt.timedelta(days=7) <= m.sent.date() < ANCHOR for m in week)
    detail = next(m for m in made.messages if m.planted == "contact-detail")
    assert detail.sender.phone in detail.body and detail.sender.address in detail.body
    encoded = rendered[planted["non-ascii-subject"]["files"][0]]
    assert b"=?utf-8?" in encoded


def test_the_calendar_is_valid_ics(made, rendered):
    data = rendered["calendar.ics"]
    lines = data.split(b"\r\n")
    assert lines[0] == b"BEGIN:VCALENDAR" and lines[-2] == b"END:VCALENDAR" and lines[-1] == b""
    assert all(len(line) <= 75 for line in lines)
    assert data.count(b"BEGIN:VEVENT") == data.count(b"END:VEVENT") == len(made.events)
    assert b"RRULE:FREQ=WEEKLY" in data and b"RECURRENCE-ID:" in data and b"STATUS:CANCELLED" in data
    assert b"DTSTART;VALUE=DATE:" in data
    thursday = ANCHOR + dt.timedelta(days=3)
    on_thursday = [e for e in made.events if isinstance(e.start, dt.datetime) and e.start.date() == thursday]
    assert len(on_thursday) >= 2


def test_the_errands(made):
    states = [e.state for e in made.errands]
    assert states.count("done") == 2 and states.count("dropped") == 1
    assert sum(1 for e in made.errands if e.state == "open" and e.due_on == ANCHOR) == 1
    assert all((e.state == "done") == (e.done_at is not None) for e in made.errands)


def test_the_sql_refuses_other_databases_and_replaces_rows(rendered):
    sql = rendered["store_demo.sql"].decode()
    assert "if current_database() <> 'store_demo' or current_database() = 'store' then" in sql
    assert f"'pg_database'), '') <> '{files.DEMO_DATABASE_MARK.replace(chr(39), chr(39) * 2)}' then" in sql
    assert sql.index("raise exception") < sql.index("truncate") < sql.index("insert into")
    assert sql.count("insert into bronze.mail_messages") == json.loads(rendered["manifest.json"])["counts"]["messages"]


def test_the_sql_is_pinned_to_the_names_it_was_made_for(made):
    sql = files.render(made, "life_demo", "mine")["store_demo.sql"].decode()
    assert "if current_database() <> 'life_demo' or current_database() = 'mine' then" in sql


@pytest.mark.parametrize("demo_db,user_db", [
    ("store", "store"), ("mine", "mine"), ("store_demo; drop", "store"), ("Store_Demo", "store"),
    ("store_demo", "my-store"), ("postgres", "store"), ("store_demo", "template1"), ("", "store"),
])
def test_render_refuses_bad_or_equal_database_names(made, demo_db, user_db):
    with pytest.raises(files.DatabaseRefused):
        files.render(made, demo_db, user_db)


def test_the_init_script_marks_the_demo_database_with_the_sqls_mark():
    script = (REPO / "store" / "initdb" / "10_create.sh").read_text(encoding="utf-8")
    assert f"comment on database \\\"$demo\\\" is '{files.DEMO_DATABASE_MARK.replace(chr(39), chr(39) * 2)}'" in script


def test_write_refuses_a_folder_of_something_else(tmp_path):
    (tmp_path / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(FileExistsError):
        files.write({"manifest.json": b"{}"}, tmp_path)
    assert (tmp_path / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_write_refuses_a_folder_with_a_stray_manifest(tmp_path, rendered):
    (tmp_path / "manifest.json").write_text('{"name": "my web app", "version": 3}\n', encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.js").write_text("mine", encoding="utf-8")
    with pytest.raises(files.FolderRefused):
        files.write(rendered, tmp_path)
    assert (tmp_path / "src" / "app.js").read_text(encoding="utf-8") == "mine"
    assert "my web app" in (tmp_path / "manifest.json").read_text(encoding="utf-8")


def test_write_replaces_its_own_output(tmp_path, rendered):
    files.write(files.render(life.make_life(8, ANCHOR)), tmp_path)
    files.write(rendered, tmp_path)
    assert tree(tmp_path) == {**{n: d for n, d in rendered.items()},
                              **{f: b"" for f in json.loads(rendered["manifest.json"])["folders"]}}


def test_write_refuses_its_own_output_with_something_added_or_changed(tmp_path, rendered):
    files.write(rendered, tmp_path)
    (tmp_path / "mail" / "INBOX" / "cur" / "mine.eml").write_text("mine", encoding="utf-8")
    with pytest.raises(files.FolderRefused):
        files.write(rendered, tmp_path)
    assert (tmp_path / "mail" / "INBOX" / "cur" / "mine.eml").exists()
    (tmp_path / "mail" / "INBOX" / "cur" / "mine.eml").unlink()
    (tmp_path / "errands.json").write_text("[]\n", encoding="utf-8")
    with pytest.raises(files.FolderRefused, match="changed after the generator wrote it"):
        files.write(rendered, tmp_path)
    assert (tmp_path / "errands.json").read_text(encoding="utf-8") == "[]\n"


@pytest.mark.parametrize("listed", ["../outside.txt", "/etc/passwd", "C:/x.txt", "a/../../b", "a\\b"])
def test_write_refuses_a_manifest_that_lists_paths_outside_the_folder(tmp_path, listed):
    out = tmp_path / "out"
    out.mkdir()
    (tmp_path / "outside.txt").write_text("mine", encoding="utf-8")
    (out / "manifest.json").write_text(json.dumps({"schema": files.MANIFEST_SCHEMA, "folders": [],
                                                    "sha256": {listed: "0" * 64}}), encoding="ascii")
    with pytest.raises(files.FolderRefused):
        files.write({"manifest.json": b"{}"}, out)
    assert (tmp_path / "outside.txt").exists() and (out / "manifest.json").exists()


def test_the_command_line_refuses_the_users_database(tmp_path, capsys):
    from demo.__main__ import main

    out = tmp_path / "life"
    assert main(["generate", "--seed", "7", "--anchor", "2026-10-05", "--out", str(out), "--account", "demo",
                 "--database", "store", "--user-database", "store"]) == 2
    assert main(["generate", "--out", str(out), "--database", "store"]) == 2  # the user's, from the settings
    assert "must not be the user's own database" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize("given", [["--database", "{user}"], ["--database", "elsewhere"],
                                   ["--user-database", "{demo}"]])
def test_load_refuses_any_database_but_the_settings_demo_before_connecting(tmp_path, monkeypatch, capsys, given):
    from demo.__main__ import main
    from pda import settings
    from store import db

    def no_connection(*args, **kwargs):
        raise AssertionError("a connection was opened")

    # The example settings, never this machine's settings.yaml.
    monkeypatch.setenv(settings.PATH_VARIABLE, str(settings.EXAMPLE_FILE))
    example = settings.load(settings.EXAMPLE_FILE)
    demo_db, user_db = example.get("store.demo_database"), example.get("store.database")
    monkeypatch.setattr(db, "connect", no_connection)
    out = tmp_path / "life"
    given = [g.format(user=user_db, demo=demo_db) for g in given]
    assert main(["load", "--test", "--out", str(out), *given]) == 2
    assert f"refused: load writes only the settings' demo database ({demo_db})" in capsys.readouterr().err
    assert not out.exists()
