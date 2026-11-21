"""The pipeline runner against the tests' data store: the made-up life loads end to end through the
fake IMAP server and the calendar file, its bronze rows equal the generator's own, a re-run changes
nothing, changes in the mailbox are followed, and it writes no database but the one it is for."""

from __future__ import annotations

import dataclasses
import datetime as dt
import shutil
import ssl

import pytest

from demo import files
from sources import runner
from sources.__main__ import main
from sources.mail_imap.fake_server import FakeImapServer
from sources.tests.conftest import ANCHOR, LOADED_AT, ZONE, demo_plan
from store import USER_DATABASE_MARK

REBUILT = runner.TABLES          # bronze, silver, and gold's tables the sources write (G1)
# What a run builds from bronze, row for row the same whenever bronze is (gold.source_runs records each try)
BUILT = tuple(t for t in REBUILT if t != "gold.source_runs")
UTC = dt.timezone.utc


@pytest.fixture
def demo_db(test_store):
    """The demo database with its rebuilt tables empty and one durable errand of the user's in it."""
    with test_store.connect(test_store.settings.get("store.demo_database"), autocommit=True) as conn:
        conn.execute("set time zone 'UTC'")
        conn.execute(f"truncate {', '.join(REBUILT)}")
        conn.execute("truncate errands.errands restart identity")
        conn.execute("insert into errands.errands (title, source, created_at, updated_at) values "
                     "('Water the plants', 'page', '2026-10-01T10:00:00Z', '2026-10-01T10:00:00Z')")
        yield conn


def check(conn):
    runner.check_target(conn, demo=True, database="store_demo", user_database="store")


def rows(conn, table, order):
    cur = conn.execute(f"select * from {table} order by {order}")
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def test_the_made_up_life_loads_end_to_end(demo_db, fake, life_dir, made, rendered, manifest):
    check(demo_db)
    report = runner.run(demo_db, demo_plan(life_dir, fake.port))
    assert report.ok, report.failed
    assert report.reference_date == ANCHOR
    counts = manifest["counts"]
    got = dict(demo_db.execute("select folder, count(*) from bronze.mail_messages group by folder").fetchall())
    assert got == {"INBOX": counts["inbox"], "Sent": counts["sent"]}
    assert demo_db.execute("select count(*) from bronze.calendar_events").fetchone()[0] == counts["events"]
    assert demo_db.execute("select count(*) from silver.mail").fetchone()[0] == counts["messages"]
    assert demo_db.execute("select count(*) filter (where direction = 'in'), count(*) filter (where direction = 'in' "
                           "and not answered_flag) from gold.mail_messages").fetchone() == (
        counts["inbox"], sum(m.folder == "INBOX" and not m.answered for m in made.messages))
    assert demo_db.execute("select count(*) from gold.mail_messages").fetchone()[0] == counts["messages"]
    # every sent message is the user's own side; the user is in the directory gold.people holds (G1)
    assert demo_db.execute("select bool_and(own_side) from gold.mail_messages where direction = 'out'").fetchone()[0]
    assert demo_db.execute("select is_self, in_directory from gold.people where address = %s",
                           (made.me.email,)).fetchone() == (True, True)
    # each source's run, and the window gold's occurrences were worked out for (GF8, GF12)
    assert rows(demo_db, "gold.source_runs", "kind, source") == [
        {"kind": "calendar", "source": "demo", "last_try": LOADED_AT, "last_good": LOADED_AT, "failed": False},
        {"kind": "mail", "source": "demo", "last_try": LOADED_AT, "last_good": LOADED_AT, "failed": False}]
    assert demo_db.execute("select first_day, last_day, events from gold.calendar_window").fetchone() == (
        ANCHOR - dt.timedelta(days=70), ANCHOR + dt.timedelta(days=35), counts["events"])
    # DR-87 as main's gateway applied it before G1 (`_made_by`): the demo's one calendar is its user's own events,
    # but an invite organised by someone else (the dentist's, a colleague's) is not the user's, there as here. Each
    # occurrence is own exactly when it has no organiser or the made-up user's own; both kinds are in the life.
    assert demo_db.execute(
        "select bool_and(own_event = (coalesce(organizer, '') in ('', %s))), bool_or(own_event), bool_or(not own_event) "
        "from gold.calendar_occurrences", (made.me.email.lower(),)).fetchone() == (True, True, True)
    # The bronze rows read over IMAP are the generator's own, column for column.
    direct = sorted(files.mail_rows(made, rendered, LOADED_AT), key=lambda r: (r["folder"], r["uid"]))
    assert rows(demo_db, "bronze.mail_messages", "folder, uid") == direct
    _ics, raw = files.calendar_bytes(made)
    events = {(r["uid"], r["recurrence_id"]): r for r in files.event_rows(made, raw, LOADED_AT)}
    for r in rows(demo_db, "bronze.calendar_events", "uid, recurrence_id"):
        assert {k: r[k] for k in events[(r["uid"], r["recurrence_id"])]} == events[(r["uid"], r["recurrence_id"])]
    # A day worked by hand (Thursday after the anchor: five events, none all day; test_calendar.py), its
    # midnights in the life's zone (UTC-7: 07:00 UTC).
    assert demo_db.execute("select count(*), count(*) filter (where all_day) from gold.calendar_occurrences "
                           "where starts_at < '2026-10-09T07:00Z' and ends_at > '2026-10-08T07:00Z'").fetchone() == (5, 0)
    # The planted friend: three messages that week, three replies owed (test_patterns.py).
    friend = next(m for m in made.messages if m.planted == "three-unanswered").sender.email
    assert demo_db.execute("select count(*) from gold.mail_messages where from_address = %s and not answered_flag "
                           "and sent_at >= '2026-09-28T07:00Z' and sent_at < '2026-10-05T07:00Z'",
                           (friend,)).fetchone()[0] == 3
    # Only reading was asked of the server.
    assert fake.refused == []
    assert {c.split()[0] if not c.startswith("UID") else " ".join(c.split()[:2]) for c in fake.commands} <= {
        "CAPABILITY", "LOGIN", "EXAMINE", "UID SEARCH", "UID FETCH", "LOGOUT"}


def test_a_rerun_changes_nothing(demo_db, fake, life_dir):
    check(demo_db)
    plan = demo_plan(life_dir, fake.port)
    runner.run(demo_db, plan)
    before = runner.checksums(demo_db)
    fake.commands.clear()
    report = runner.run(demo_db, plan)
    assert runner.checksums(demo_db) == before, "row counts and checksums, every table, durable ones too"
    assert before["errands.errands"][0] == 1
    assert all(s.get("new", 0) == 0 and s.get("changed", 0) == 0 and s.get("flags_changed", 0) == 0
               and s.get("gone", 0) == 0 for s in report.sources.values()), report.sources
    assert not any("BODY.PEEK" in c for c in fake.commands), "nothing new, so no header was fetched again"


def test_changes_in_the_mailbox_are_followed(demo_db, life_dir, tmp_path):
    copy = tmp_path / "life"
    shutil.copytree(life_dir, copy)
    inbox = copy / "mail" / "INBOX" / "cur"
    with FakeImapServer(copy / "mail") as server:
        check(demo_db)
        plan = demo_plan(copy, server.port)
        runner.run(demo_db, plan)
        unread = next(p for p in sorted(inbox.iterdir()) if not p.name.endswith("S"))
        uid = sorted(p.name for p in inbox.iterdir()).index(unread.name) + 1
        unread.rename(unread.with_name(unread.name + "S"))           # read elsewhere: \Seen now
        newest = sorted(inbox.iterdir())[-1]
        (inbox / "9999999999.M9999.demo!2,").write_bytes(newest.read_bytes().replace(b"Message-ID: <", b"Message-ID: <new-"))
        server.uidvalidity["Sent"] = 2                               # the server renumbered Sent
        later = dataclasses.replace(plan, loaded_at=LOADED_AT + dt.timedelta(days=1))
        report = runner.run(demo_db, later)
    stats = report.sources["mail demo"]
    sent = sum(1 for _ in (copy / "mail" / "Sent" / "cur").iterdir())
    assert (stats["new"], stats["flags_changed"], stats["gone"]) == (1 + sent, 1, sent)
    changed = demo_db.execute("select flags, loaded_at from bronze.mail_messages where folder = 'INBOX' and uid = %s",
                              (uid,)).fetchone()
    assert "\\Seen" in changed[0] and changed[1] == later.loaded_at
    assert demo_db.execute("select count(*) from bronze.mail_messages where folder = 'INBOX' and loaded_at = %s",
                           (later.loaded_at,)).fetchone()[0] == 2, "only the changed and the new row were written"
    assert demo_db.execute("select distinct uidvalidity from bronze.mail_messages where folder = 'Sent'").fetchall() == [(2,)]


def test_a_failing_source_keeps_its_rows_and_the_rest_goes_on(demo_db, fake, life_dir):
    check(demo_db)
    runner.run(demo_db, demo_plan(life_dir, fake.port))
    before = runner.checksums(demo_db, BUILT)
    fake.stop()
    report = runner.run(demo_db, demo_plan(life_dir, fake.port))
    assert set(report.failed) == {"mail demo"} and "calendar demo" in report.sources
    assert report.failed["mail demo"].startswith("mail demo: could not reach the server")
    # Bronze keeps what it held, and silver and gold, rebuilt from it, come out row for row the same.
    assert runner.checksums(demo_db, BUILT) == before
    assert before["silver.mail"][0] == 302 and before["gold.mail_messages"][0] == 302
    # the failed try is recorded, its last good run kept (GF8)
    assert demo_db.execute("select failed, last_good from gold.source_runs where kind = 'mail'").fetchone() == (
        True, LOADED_AT)


def test_sources_no_longer_configured_leave_bronze(demo_db, fake, life_dir):
    check(demo_db)
    plan = demo_plan(life_dir, fake.port)
    runner.run(demo_db, plan)
    runner.run(demo_db, dataclasses.replace(plan, mail=(), calendars=()))
    for table in REBUILT:
        if table != "gold.calendar_window":   # the window is still the window: it holds no record
            assert demo_db.execute(f"select count(*) from {table}").fetchone()[0] == 0, table


def test_the_reference_date_is_the_runs_own_day_unless_given(demo_db, fake, life_dir, made):
    """M1, L3 (DR-245): with no reference date set, the window is centred on the run's own day in the zone (the
    day of `loaded_at`), never on a message's; the window gold names is that day less and plus the settings' days."""
    check(demo_db)
    report = runner.run(demo_db, demo_plan(life_dir, fake.port, reference_date=None, demo=False))
    assert report.reference_date == LOADED_AT.astimezone(runner.ZoneInfo(ZONE)).date() == dt.date(2026, 10, 4)
    assert demo_db.execute("select first_day, last_day from gold.calendar_window").fetchone() == (
        dt.date(2026, 10, 4) - dt.timedelta(days=70), dt.date(2026, 10, 4) + dt.timedelta(days=35))
    assert runner.run(demo_db, demo_plan(life_dir, fake.port), reference_date=dt.date(2026, 9, 1)).reference_date \
        == dt.date(2026, 9, 1)
    assert demo_db.execute("select last_day from gold.calendar_window").fetchone()[0] == dt.date(2026, 10, 6)
    assert demo_db.execute("select max(starts_at) from gold.calendar_occurrences").fetchone()[0] < \
        dt.datetime(2026, 10, 7, 7, tzinfo=UTC)


@pytest.mark.parametrize("mailbox", ["none", "failing"])
def test_the_calendar_is_built_and_answered_with_no_mail_ever_read(demo_db, fake, life_dir, made, mailbox):
    """G1's review, M1: a calendar-only setup, or a first run whose mailbox fails, with `reference_date: null`: no
    message is in bronze, yet gold's occurrences are built (around the run's day) and the gateway's read answers the
    calendar; the calendar's record says good, the mailbox's (when there is one) failed."""
    from gateway import records
    from gateway.periods import Period

    check(demo_db)
    plan = demo_plan(life_dir, fake.port, reference_date=None, demo=False)
    if mailbox == "none":
        plan = dataclasses.replace(plan, mail=())
    else:
        fake.stop()
    report = runner.run(demo_db, plan)
    assert set(report.failed) == (set() if mailbox == "none" else {"mail demo"})
    assert demo_db.execute("select count(*) from bronze.mail_messages").fetchone()[0] == 0
    assert demo_db.execute("select count(*) from gold.calendar_occurrences").fetchone()[0] > 0
    week = Period(dt.date(2026, 10, 5), dt.date(2026, 10, 11), "the week after the anchor")
    answered = records.calendar(demo_db, week, runner.ZoneInfo(ZONE), bytes(32))
    assert answered and all(r["calendar"] == "demo" for r in answered)
    runs = dict(((k, s), (f, g)) for k, s, f, g in demo_db.execute(
        "select kind, source, failed, last_good from gold.source_runs").fetchall())
    assert runs[("calendar", "demo")] == (False, LOADED_AT)
    if mailbox == "failing":
        assert runs[("mail", "demo")] == (True, None)


def test_the_demo_never_writes_the_users_database_and_the_user_never_the_demos(test_store):
    with test_store.connect(test_store.settings.get("store.database")) as conn:
        with pytest.raises(runner.TargetRefused):
            runner.check_target(conn, demo=True, database="store", user_database="store")
        with pytest.raises(runner.TargetRefused, match="mark"):
            runner.check_target(conn, demo=True, database="store", user_database="other")
        runner.check_target(conn, demo=False, database="store", user_database="store")
        conn.commit()
        conn.autocommit = True
        conn.execute("comment on database store is null")  # a database without the user's store mark
        try:
            with pytest.raises(runner.TargetRefused, match="user's store mark"):
                runner.check_target(conn, demo=False, database="store", user_database="store")
        finally:
            conn.execute("comment on database store is '" + USER_DATABASE_MARK.replace("'", "''") + "'")
        runner.check_target(conn, demo=False, database="store", user_database="store")
    with test_store.connect(test_store.settings.get("store.demo_database")) as conn:
        with pytest.raises(runner.TargetRefused, match="demo's database"):
            runner.check_target(conn, demo=False, database="store_demo", user_database="store_demo")
        with pytest.raises(runner.TargetRefused, match="connected to"):
            runner.check_target(conn, demo=True, database="store_x", user_database="store")


def test_the_command_line_refuses_the_users_database_for_the_demo(capsys):
    assert main(["run", "--demo", "--test", "--database", "store", "--user-database", "store"]) == 2
    assert "refused" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="--demo only"):
        main(["run", "--test", "--database", "store_demo"])


def test_the_command_line_runs_the_demo_over_tls_and_twice_changes_nothing(demo_db, certs, life_dir, capsys):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certs / "tls" / "server.crt", certs / "tls" / "server.key")
    with FakeImapServer(life_dir / "mail", context=context) as server:
        argv = ["run", "--demo", "--test", "--imap-host", "localhost", "--imap-port", str(server.port),
                "--ca-file", str(certs / "ca" / "ca.crt"), "--ics-file", str(life_dir / "calendar.ics")]
        assert main(argv) == 0
        first = capsys.readouterr().out
        assert main(["checksums", "--demo", "--test"]) == 0
        sums = capsys.readouterr().out
        assert main(argv) == 0
        second = capsys.readouterr().out
        assert main(["checksums", "--demo", "--test"]) == 0
        assert capsys.readouterr().out == sums
    assert "mail demo: new 302" in first and "new 0" in second and "reference date 2026-10-05" in first
    for name in ("Prize Desk", "@", "made-up-mailbox"):  # no person, address or password is printed
        assert name not in first + second


def test_your_own_run_refuses_a_password_every_clone_shares(monkeypatch):
    """`sources-real` (your own accounts into your own store) stops on one of the example's
    passwords, as the gateway and the page do; the tests' own project (marked) is let through."""
    from pda import settings as settings_module
    from sources import __main__ as entry
    from store import db

    class Conn:
        def __init__(self, tests):
            self.tests = tests

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, args=()):
            return type("R", (), {"fetchone": lambda _: ("on" if self.tests else None,)})()

    checked = []
    monkeypatch.setattr(entry, "connect", lambda *a, **k: Conn(False))
    monkeypatch.setenv(db.HOST_VARIABLE, "store")
    monkeypatch.setenv("PDA_STORE_PASSWORD", sorted(settings_module.example_passwords())[0])
    from sources import runner
    monkeypatch.setattr(runner, "check_target", lambda *a, **k: checked.append(1))
    with pytest.raises(SystemExit, match="sources: refused: it would serve your own store"):
        entry.main(["run", "--test"])
    assert checked == [], "nothing is read before the refusal"
    monkeypatch.setattr(entry, "connect", lambda *a, **k: Conn(True))
    monkeypatch.setattr(runner, "run", lambda conn, plan, reference_date=None: type(
        "Report", (), {"ok": True, "lines": lambda self: []})())
    assert entry.main(["run", "--test"]) == 0 and checked == [1]
