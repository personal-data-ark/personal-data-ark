"""One bad source never stops a run: an event that would overflow, spin or hold a NUL is skipped
or cleaned at read time, an error of any kind while reading or rebuilding is that source's
failure (named by its kind, never its words), the calendar fetcher refuses this machine and its
networks, bounds its download and repeats no address, and odd mail server data is refused."""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import email.errors
import http.client
import ipaddress
import time
import urllib.request

import pytest

from pda import addresses as addresses_module
from pda import settings
from sources import config, gold, people, runner
from sources.__main__ import main
from sources.calendar_ics import ics, pipeline, recur
from sources.mail_imap import client
from sources.tests.conftest import LOADED_AT

UTC = dt.timezone.utc
TOKEN = "aaaabbbbccccdddd"  # a made-up, low-entropy calendar token


def event(*lines: str, uid: str = "u1", start: str = "DTSTART:20261005T090000Z") -> bytes:
    body = "\r\n".join(["BEGIN:VEVENT", f"UID:{uid}", start, *lines, "END:VEVENT"])
    return f"BEGIN:VCALENDAR\r\n{body}\r\nEND:VCALENDAR\r\n".encode()


def parse(data: bytes) -> ics.Parsed:
    return ics.parse(data, "c", "UTC", LOADED_AT)


# --- events that would overflow, spin or break the insert ---------------------------------------

@pytest.mark.parametrize("line", [
    "DURATION:P999999999W",          # once an OverflowError
    "DURATION:P9999999W",            # within the pattern, longer than any event read
    "DURATION:PT99999999999999S",
    "DTEND:99991231T235959Z",         # a time outside the years read
])
def test_a_time_or_duration_out_of_bounds_skips_the_event(line):
    out = parse(event(line))
    assert out.rows == [] and len(out.warnings) == 1 and "skipped" in out.warnings[0]


def test_a_start_at_the_end_of_time_with_a_duration_does_not_overflow():
    out = parse(event("DURATION:P1D", start="DTSTART;VALUE=DATE:99991231"))
    assert out.rows == [] and out.warnings


@pytest.mark.parametrize("rule", [
    "FREQ=YEARLY;INTERVAL=99999",
    "FREQ=DAILY;INTERVAL=999999999",
    "FREQ=DAILY;INTERVAL=0",
    "FREQ=DAILY;COUNT=abc",
    "FREQ=DAILY;COUNT=99999999999",
    "FREQ=WEEKLY;UNTIL=99999999T999999Z",
    "FREQ=WEEKLY;UNTIL=junk",
    "FREQ=WEEKLY;UNTIL=20261301T000000Z",   # no 13th month
])
def test_a_rule_with_values_out_of_bounds_skips_the_event_at_read_time(rule):
    out = parse(event(f"RRULE:{rule}"))
    assert out.rows == [] and out.warnings == ["an event whose recurrence rule is out of bounds is skipped"]
    with pytest.raises(recur.Unsupported):  # and were one stored before this check, it counts once
        recur.parse_rule(rule)


def test_rules_within_bounds_are_still_read():
    out = parse(event("RRULE:FREQ=DAILY;INTERVAL=1000;COUNT=10000"))
    assert len(out.rows) == 1 and out.rows[0]["rrule"] == "FREQ=DAILY;INTERVAL=1000;COUNT=10000"


def test_nul_and_control_characters_are_taken_out_of_text():
    out = parse(event("SUMMARY:Tea\x00 with\x07 cake\\nand\tmore", "LOCATION:Hall\x1b", uid="u\x002"))
    (row,) = out.rows
    assert row["summary"] == "Tea with cake\nand\tmore" and row["location"] == "Hall" and row["uid"] == "u2"


def test_one_event_whose_days_cannot_be_worked_out_leaves_the_others(monkeypatch):
    rows = parse(event(uid="good") + event(uid="bad", start="DTSTART:20261006T090000Z")).rows
    real = recur.occurrences

    def failing(start, rrule, zone, window_end, window_start=None):
        if start.day == 6:
            raise OverflowError("made-up")
        return real(start, rrule, zone, window_end, window_start)

    monkeypatch.setattr(recur, "occurrences", failing)
    warnings, failed = [], set()
    occ = pipeline.occurrences(rows, dt.datetime(2027, 1, 1, tzinfo=UTC), warnings, None, failed)
    assert [o[0].day for o in occ] == [5] and failed == {"c"}
    assert warnings == ["an event's days could not be worked out (OverflowError): left out"]


def test_a_decades_long_daily_event_costs_only_the_windows_days():
    """A daily event since 1950 with no end, and one occurrence lasting nine years: both cost the
    window's days, not every day since they began."""
    rows = parse(event("RRULE:FREQ=DAILY", "DTEND:19500101T100000Z", uid="daily", start="DTSTART:19500101T090000Z")
                 + event("DTEND:20300101T000000Z", uid="long", start="DTSTART:20210101T000000Z")).rows
    first, last = dt.date(2026, 7, 27), dt.date(2026, 11, 9)
    events = [dict(r, exdates=list(r["exdates"] or []), attendees=list(r["attendees"] or [])) for r in rows]
    began = time.monotonic()
    occ = list(gold.occurrence_rows(events, people.side_of([], events), "UTC", dt.datetime(2026, 7, 27, tzinfo=UTC),
                                    dt.datetime(2026, 11, 10, tzinfo=UTC), [], set()))
    assert time.monotonic() - began < 2
    daily = sorted(o["starts_at"].date() for o in occ if o["uid"] == "daily")
    assert daily == [first + dt.timedelta(days=n) for n in range((last - first).days + 1)]
    assert [o["uid"] for o in occ if o["uid"] == "long"] == ["long"], "the nine-year occurrence is one row"


# --- a failure of any kind is that source's alone ------------------------------------------------

class _Conn:
    """Enough of a connection for the runner's per-step guard."""

    @contextlib.contextmanager
    def transaction(self):
        yield


@pytest.mark.parametrize("error", [
    OverflowError("made-up"), ValueError("made-up"), http.client.IncompleteRead(b"made-up"),
    http.client.BadStatusLine("made-up"), http.client.InvalidURL(f"https://cal.example.org/x y?t={TOKEN}"),
    email.errors.HeaderParseError("made-up"), KeyError("made-up"),
])
def test_any_error_in_a_step_is_its_failure_by_kind_alone(error):
    report = runner.Report(reference_date=dt.date(2026, 10, 5))

    def step():
        raise error

    assert runner._guarded(report, "calendar c", step, _Conn()) is None
    assert report.failed == {"calendar c": f"failed ({type(error).__name__}); nothing of this run was kept for it"}
    assert TOKEN not in "\n".join(report.lines()) and "made-up" not in "\n".join(report.lines())


def test_the_runner_goes_on_past_a_failing_calendar_and_a_failing_rebuild(monkeypatch):
    plan = config.Plan(mail=(), calendars=(config.CalendarSource("one", file=None), config.CalendarSource("two")),
                       timezone="UTC", days_back=1, days_ahead=1, reference_date=dt.date(2026, 10, 5),
                       loaded_at=LOADED_AT, demo=True)
    calls = []

    def load(conn, source, timezone, loaded_at):
        calls.append(source.calendar)
        if source.calendar == "one":
            raise OverflowError("made-up")
        return {"new": 1}

    class Cur:
        def execute(self, *a):
            pass

    recorded = []

    class Conn(_Conn):
        autocommit = True

        def cursor(self):
            return Cur()

        def execute(self, sql, params=()):
            recorded.append(params)

    monkeypatch.setattr(pipeline, "load_calendar", load)
    monkeypatch.setattr(runner.patterns, "rebuild", lambda *a: {"silver.mail": 0})
    monkeypatch.setattr(runner.gold, "rebuild_mail", lambda *a: {"gold.mail_messages": 0, "gold.people": 0})
    monkeypatch.setattr(runner.gold, "rebuild_calendar", lambda *a: {"gold.calendar_occurrences": 3, "failed": ["two"]})
    report = runner.run(Conn(), plan)
    assert calls == ["one", "two"] and report.sources == {"calendar two": {"new": 1}}
    assert set(report.failed) == {"calendar one", "calendar two"}
    assert report.rebuilt == {"silver.mail": 0, "gold.mail_messages": 0, "gold.people": 0, "gold.calendar_occurrences": 3}
    # each source's try in gold.source_runs (GF8): the failed one keeps its last good run, and so does the one whose
    # occurrences failed in part (G1's review, L5; DR-247): its bronze step alone succeeded
    assert recorded == [("calendar", "one", LOADED_AT, None, True), ("calendar", "two", LOADED_AT, None, True)]


class _Recording(_Conn):
    """A connection whose every statement is a no-op and whose `execute` keeps its parameters."""
    autocommit = True

    def __init__(self):
        self.recorded = []

    def cursor(self):
        return type("Cur", (), {"execute": lambda *a: None})()

    def execute(self, sql, params=()):
        self.recorded.append(params)


def _two_sources_plan(**changes) -> config.Plan:
    box = config.MailAccount(account="box", host="imap.example.org", port=993, username="me", password="made-up")
    values = dict(mail=(box,), calendars=(config.CalendarSource("cal"),), timezone="Etc/GMT+7", days_back=1,
                  days_ahead=1, reference_date=None, loaded_at=LOADED_AT, demo=False)
    return config.Plan(**{**values, **changes})


@pytest.mark.parametrize("broken,mail_good,calendar_good", [
    (None, True, True),
    ("rebuild of the mail", False, True),
    ("rebuild of gold's mail and people", False, True),
    ("rebuild of the calendar's occurrences", True, False),
])
def test_a_sources_last_good_run_moves_only_when_its_bronze_silver_and_gold_steps_all_did(monkeypatch, broken,
                                                                                           mail_good, calendar_good):
    """G1's review, L5 (DR-247): `gold.source_runs.last_good` (G2's `data_as_of`) moves for a mailbox only when its
    read, silver and gold's messages all succeeded, for a calendar only when its read and its occurrences did."""
    def step(name, result):
        def run(*a, **k):
            if name == broken:
                raise ValueError("made-up")
            return result
        return run

    monkeypatch.setattr(runner.mail_bronze, "sync_account", lambda *a, **k: {"new": 0})
    monkeypatch.setattr(pipeline, "load_calendar", lambda *a: {"new": 0})
    monkeypatch.setattr(runner.patterns, "rebuild", step("rebuild of the mail", {"silver.mail": 0}))
    monkeypatch.setattr(runner.gold, "rebuild_mail", step("rebuild of gold's mail and people", {"gold.people": 0}))
    monkeypatch.setattr(runner.gold, "rebuild_calendar", step("rebuild of the calendar's occurrences",
                                                              {"gold.calendar_occurrences": 0, "failed": []}))
    conn = _Recording()
    report = runner.run(conn, _two_sources_plan())
    assert set(report.failed) == ({broken} if broken else set())
    assert conn.recorded == [("mail", "box", LOADED_AT, LOADED_AT if mail_good else None, not mail_good),
                             ("calendar", "cal", LOADED_AT, LOADED_AT if calendar_good else None, not calendar_good)]


@pytest.mark.parametrize("mailbox", ["none", "failing"])
def test_the_calendars_gold_never_waits_on_mail(monkeypatch, mailbox):
    """G1's review, M1 (DR-245): with `reference_date: null` and no message ever read (no mailbox, or one that
    fails on the first run), the calendar's occurrences are still built, around the run's own day in the settings'
    zone (here 2026-10-04 at UTC-7), and its record says good; nothing reads the store for the window's centre."""
    def failing(*a, **k):
        raise config.SourceError("mail box: could not reach the server")

    built = []
    monkeypatch.setattr(runner.mail_bronze, "sync_account", failing)
    monkeypatch.setattr(pipeline, "load_calendar", lambda *a: {"new": 3})
    monkeypatch.setattr(runner.patterns, "rebuild", lambda *a: {"silver.mail": 0})
    monkeypatch.setattr(runner.gold, "rebuild_mail", lambda *a: {"gold.people": 0})
    monkeypatch.setattr(runner.gold, "rebuild_calendar", lambda conn, own, zone, reference, back, ahead: built.append(
        (zone, reference, back, ahead)) or {"gold.calendar_occurrences": 9, "failed": []})
    conn = _Recording()
    plan = _two_sources_plan(**({"mail": ()} if mailbox == "none" else {}))
    report = runner.run(conn, plan)
    assert built == [("Etc/GMT+7", dt.date(2026, 10, 4), 1, 1)] and report.reference_date == dt.date(2026, 10, 4)
    assert set(report.failed) == (set() if mailbox == "none" else {"mail box"})
    assert report.rebuilt["gold.calendar_occurrences"] == 9
    assert ("calendar", "cal", LOADED_AT, LOADED_AT, False) in conn.recorded


def test_the_reference_date_is_given_or_set_else_the_runs_own_day():
    """M1 (DR-245): `--reference-date`, then a date in the settings (the demo's anchor), else the run's day in the
    settings' zone, for null and `today` alike; the newest message's day is no longer read (L3: so the window the
    gateway names past it carries no record's date)."""
    plan = _two_sources_plan()
    late = dt.datetime(2026, 10, 5, 6, 59, tzinfo=UTC)          # 23:59 on the 4th at UTC-7
    assert runner.resolve_reference(plan, None, late) == dt.date(2026, 10, 4)
    assert runner.resolve_reference(plan, None, late + dt.timedelta(minutes=1)) == dt.date(2026, 10, 5)
    today = dataclasses.replace(plan, reference_date="today")
    assert runner.resolve_reference(today, None, late) == dt.date(2026, 10, 4)
    fixed = dataclasses.replace(plan, reference_date=dt.date(2026, 3, 30))
    assert runner.resolve_reference(fixed, None, late) == dt.date(2026, 3, 30)
    assert runner.resolve_reference(fixed, dt.date(2026, 9, 1), late) == dt.date(2026, 9, 1)


# --- the calendar fetcher ------------------------------------------------------------------------

PUBLIC = "203.0.113.14"  # a documentation address (RFC 5737), taken as public in these tests alone
DOCUMENTATION = ipaddress.ip_network("203.0.113.0/24")


@pytest.fixture(autouse=True)
def documentation_is_public(monkeypatch):
    """The fetcher refuses non-public addresses; a documentation address stands for a public one
    here, judged as the fetcher judges any (through the v4 address an IPv6 form carries)."""
    real = addresses_module.is_public

    def is_public(ip):
        if all(each in DOCUMENTATION for each in addresses_module.embedded(ip)[1:] or [ip]) \
                and not (ip.version == 6 and ip in addresses_module.NAT64_LOCAL):
            return True
        return real(ip)

    monkeypatch.setattr(addresses_module, "is_public", is_public)


def resolver_of(*addresses):
    return lambda host, port: list(addresses)


@pytest.mark.parametrize("address", ["10.1.2.3", "192.168.65.254", "172.17.0.1", "127.0.0.1", "169.254.1.1",
                                     "100.64.0.1", "100.100.100.100", "0.0.0.0", "::1", "fe80::1", "fd00::1",
                                     "::ffff:10.0.0.1",
                                     # NAT64 and IPv4-compatible forms carrying a non-public v4 address
                                     "64:ff9b::7f00:1", "64:ff9b::a00:1", "64:ff9b::c0a8:4101", "64:ff9b:1::5db8:d70e",
                                     "::127.0.0.1", "::10.0.0.1", "::7f00:1", "2002:7f00:1::1",
                                     "2001:0:4136:e378:8000:63bf:80ff:fffe"])
def test_an_address_resolving_to_this_machine_or_its_networks_is_refused(address):
    with pytest.raises(config.SourceError, match="private, local or shared"):
        pipeline.vetted_address("calendar.example.org", 443, resolver_of(PUBLIC, address))


@pytest.mark.parametrize("host", ["host.docker.internal", "gateway.docker.internal", "host-gateway", "localhost",
                                  "store.internal", "x.localhost", ""])
def test_names_of_this_machine_are_refused_before_resolving(host):
    def never(*a):
        raise AssertionError("resolved")

    with pytest.raises(config.SourceError, match="this machine"):
        pipeline.vetted_address(host, 443, never)


def test_a_public_address_is_allowed_and_connected_to_as_vetted():
    assert pipeline.vetted_address("calendar.example.org", 443, resolver_of(PUBLIC)) == PUBLIC
    # A public v4 address reached through the well-known NAT64 prefix is still public.
    nat64 = "64:ff9b::cb00:710e"  # 64:ff9b::203.0.113.14
    assert pipeline.vetted_address("calendar.example.org", 443, resolver_of(nat64)) == nat64


def test_the_connection_checks_the_address_before_any_socket(monkeypatch):
    monkeypatch.setattr(pipeline.socket, "create_connection",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("connected")))
    conn = pipeline._connection_class(resolver_of("10.0.0.7"), pipeline.Deadline(60), pipeline.vetted_address)(
        "calendar.example.org", 443)
    with pytest.raises(config.SourceError):
        conn.connect()


def test_redirects_away_from_https_are_refused():
    req = urllib.request.Request("https://calendar.example.org/a.ics")
    with pytest.raises(config.SourceError, match="away from https"):
        pipeline._HttpsOnly().redirect_request(req, None, 302, "Found", {}, "http://calendar.example.org/a.ics")


class _Response:
    def __init__(self, chunk: bytes, times: int):
        self.chunk, self.times = chunk, times

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        if self.times == 0:
            return b""
        self.times -= 1
        return self.chunk


class _Opener:
    def __init__(self, response=None, error=None):
        self.response, self.error = response, error

    def open(self, request, timeout):
        assert request.full_url.startswith("https://") and timeout == pipeline.TIMEOUT
        if self.error:
            raise self.error
        return self.response


SOURCE = config.CalendarSource("work", url=f"https://calendar.example.org/feed.ics?t={TOKEN}")


def test_the_whole_download_has_a_deadline():
    ticks = iter(range(0, 10_000, 10))
    with pytest.raises(config.SourceError, match="longer than") as caught:
        pipeline.read_source(SOURCE, opener=_Opener(_Response(b"x" * 1024, 10_000)), clock=lambda: next(ticks))
    assert TOKEN not in str(caught.value)


def test_the_download_has_a_size_cap(monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_BYTES", 100_000)
    with pytest.raises(config.SourceError, match="more than 100000 bytes"):
        pipeline.read_source(SOURCE, opener=_Opener(_Response(b"x" * 65_536, 5)))
    assert pipeline.read_source(SOURCE, opener=_Opener(_Response(b"BEGIN", 1))) == b"BEGIN"


@pytest.mark.parametrize("error", [http.client.IncompleteRead(b"x"), http.client.BadStatusLine(TOKEN),
                                   http.client.InvalidURL(SOURCE.url), OSError(TOKEN), ValueError(TOKEN)])
def test_http_errors_become_the_calendars_failure_without_the_address(error):
    with pytest.raises(config.SourceError) as caught:
        pipeline.read_source(SOURCE, opener=_Opener(error=error))
    assert str(caught.value) == f"calendar work: could not read its address ({type(error).__name__})"


@pytest.mark.parametrize("url", [f"https://calendar.example.org/a b.ics?t={TOKEN}",
                                 f"https://calendar.example.org/a.ics?t={TOKEN}\x00",
                                 f"https://calendar.example.org/a.ics?t={TOKEN}\n",
                                 f"http://calendar.example.org/a.ics?t={TOKEN}",
                                 f"https:///a.ics?t={TOKEN}",
                                 f"https://calendar.example.org:99999/a.ics?t={TOKEN}"])
def test_a_bad_address_is_refused_before_any_connection_without_repeating_it(url):
    with pytest.raises(config.SourceError) as caught:
        pipeline.read_source(config.CalendarSource("work", url=url), opener=_Opener(error=AssertionError("opened")))
    assert TOKEN not in str(caught.value) and "calendar.example.org" not in str(caught.value)


def test_a_token_bearing_bad_address_appears_in_no_output(tmp_path, monkeypatch, capsys):
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "work_cal").write_text(f"https://calendar.example.org/my feed.ics?t={TOKEN}\n",
                                                  encoding="utf-8")
    path = tmp_path / "settings.yaml"
    path.write_text(f"sources:\n  secrets_dir: {(tmp_path / 'secrets').as_posix()}\n"
                    "  calendars:\n    - calendar: work\n      url_secret: work_cal\n", encoding="utf-8")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(path))
    assert main(["run", "--once", "--test"]) == 2
    out = capsys.readouterr()
    assert "space or a control character" in out.err and "work_cal" in out.err
    assert TOKEN not in out.out + out.err and "calendar.example.org" not in out.out + out.err


# --- mail: the sign-in and odd server data -------------------------------------------------------

def test_a_line_break_or_nul_in_the_user_name_or_password_is_refused(tmp_path):
    base = ("sources:\n  secrets_dir: {d}\n  mail:\n    - account: home\n      host: imap.example.org\n"
            "      username: {u}\n      password_secret: home_mail\n")
    (tmp_path / "s").mkdir()
    path = tmp_path / "settings.yaml"
    path.write_text(base.format(d=(tmp_path / "s").as_posix(), u='"me\\r\\nA1 DELETE INBOX"'), encoding="utf-8")
    with pytest.raises(settings.SettingsError, match="username"):
        settings.load(path)
    path.write_text(base.format(d=(tmp_path / "s").as_posix(), u="me@example.org"), encoding="utf-8")
    (tmp_path / "s" / "home_mail").write_text("pw\r\nA1 DELETE INBOX\n", encoding="utf-8")
    with pytest.raises(config.SourceError, match="'home_mail' holds a line break") as caught:
        config.configured(settings.load(path))
    assert "DELETE" not in str(caught.value)
    mail, _ = config.demo_sources("demo", imap_host="127.0.0.1", imap_port=1, ca_file=None, insecure_for_tests=True)
    for change in ({"username": "me\x00"}, {"password": "pw\nA2 LOGOUT"}):
        with pytest.raises(client.MailError, match="nothing was sent"):
            client.ReadOnlyMailbox(dataclasses.replace(mail[0], **change), timeout=2)


def test_the_user_name_is_quoted_in_login(life_dir):
    from sources.mail_imap.fake_server import FakeImapServer

    with FakeImapServer(life_dir / "mail", user='de mo "x"', password="made-up-mailbox") as server:
        mail, _ = config.demo_sources("demo", imap_host="127.0.0.1", imap_port=server.port, ca_file=None,
                                      insecure_for_tests=True)
        with client.ReadOnlyMailbox(dataclasses.replace(mail[0], username='de mo "x"'), timeout=5) as box:
            assert box.examine("INBOX") == 1
    assert server.refused == []


class _Imap:
    def __init__(self, search):
        self.search = search

    def uid(self, *args):
        return "OK", self.search


def _box(search) -> client.ReadOnlyMailbox:
    box = client.ReadOnlyMailbox.__new__(client.ReadOnlyMailbox)
    box.account, box._imap = config.demo_sources("demo")[0][0], _Imap(search)
    return box


@pytest.mark.parametrize("search", [[b"1 2 x3"], [b"1 99999999999999999999"], [b"1 4294967296"], [b"0"]])
def test_odd_search_answers_are_refused(search):
    with pytest.raises(client.MailError, match="32-bit"):
        _box(search).uids()


def test_a_fetch_with_an_overlong_uid_is_refused():
    assert [f.uid for f in client.parse_fetch([b"1 (UID 7 FLAGS (\\Seen))"])] == [7]
    with pytest.raises(client.MailError):
        client.parse_fetch([b"1 (UID 123456789012345678901234567890 FLAGS ())"])
    assert _box([b"3 1 2", None]).uids() == [1, 2, 3]


# --- the store's host, and the demo's certificate ------------------------------------------------

@pytest.mark.parametrize("host", ["gateway.docker.internal", "host-gateway", "host.docker.internal", "localhost",
                                  "127.0.0.2", "[::1]", "Gateway.Docker.Internal."])
def test_the_store_host_never_names_this_machine(monkeypatch, host):
    from sources.__main__ import connect

    monkeypatch.setenv("PDA_STORE_HOST", host)
    with pytest.raises(SystemExit, match="compose network only"):
        connect(settings.load(settings.EXAMPLE_FILE), "store")


def test_the_demo_certificate_is_made_again_before_it_expires(tmp_path):
    import shutil
    import subprocess

    from sources.tests.conftest import DEPLOY, SH_ENV

    if not (shutil.which("sh") and shutil.which("openssl")):
        pytest.skip("sh and openssl are needed to make the demo's certificates here")

    def make(**env):
        return subprocess.run(["sh", str(DEPLOY / "demo-certs.sh"), str(tmp_path / "ca"), str(tmp_path / "tls")],
                              check=True, capture_output=True, text=True, timeout=120, env={**SH_ENV, **env}).stdout

    assert "made the demo's authority" in make(PDA_DEMO_CERT_DAYS="1")  # a certificate with a day to live
    short = (tmp_path / "tls" / "server.crt").read_bytes()
    out = make()
    assert "expires within 30 days" in out and "made the demo's authority" in out
    renewed = (tmp_path / "tls" / "server.crt").read_bytes()
    assert renewed != short
    assert subprocess.run(["openssl", "x509", "-checkend", str(800 * 86400), "-noout", "-in",
                           str(tmp_path / "tls" / "server.crt")], capture_output=True, env=SH_ENV).returncode == 0
    assert "already made" in make() and (tmp_path / "tls" / "server.crt").read_bytes() == renewed


# --- round 8 (DR-135): one stranger's odd mail or event never stops a source's run ----------------------------

MALFORMED = [b'Cc: "', b"Cc: =?utf-8?b??=", b"Cc: ann@[", b"To: yb@[ ", b"Message-ID: <abc@["]


@pytest.mark.parametrize("line", MALFORMED)
def test_a_header_the_parser_cannot_model_is_kept_as_written(line):
    """CPython's header parser raises inside some malformed address headers (an IndexError, an
    AttributeError, an UnboundLocalError), and `get_all` runs the same parser: the row is made, the header
    kept as written, never the run stopped."""
    from sources.mail_imap import bronze

    header = b"From: Ann <ann@example.invalid>\r\nSubject: hi\r\n" + line + b"\r\n\r\n"
    row = bronze.header_row("a", "INBOX", 1, client.Fetched(uid=7, flags=[], header=header), LOADED_AT)
    name, _, written = line.decode().partition(":")
    column = {"Cc": "header_cc", "To": "header_to", "Message-ID": "message_id"}[name]
    assert row[column] == written.strip() or row[column] == written.lstrip(), row[column]
    assert row["uid"] == 7 and row["subject"] == "hi"


def test_a_from_the_parser_cannot_model_is_list_mail_never_a_failure():
    from sources.mail_imap import bronze

    header = b"From: ann@[\r\nSubject: hi\r\n\r\n"
    row = bronze.header_row("a", "INBOX", 1, client.Fetched(uid=1, flags=[], header=header), LOADED_AT)
    assert row["header_from"] is None and row["list_mail"] in (True, False)


def test_one_message_that_still_cannot_be_read_is_skipped_and_counted(monkeypatch):
    """Whatever one message raises, the mailbox's run goes on: that message is counted as unreadable and
    tried again next run; the others are kept."""
    from sources.mail_imap import bronze

    good = [client.Fetched(uid=u, flags=[], header=b"From: a@example.invalid\r\nSubject: s\r\n\r\n") for u in (1, 2, 3)]
    bad = client.Fetched(uid=4, flags=[], header=b"From: b@example.invalid\r\n\r\n")
    real = bronze.header_row

    def row(account, folder, uidvalidity, f, loaded_at):
        if f.uid == 4:
            raise IndexError("a parser fault")
        return real(account, folder, uidvalidity, f, loaded_at)

    monkeypatch.setattr(bronze, "header_row", row)

    class Box:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def examine(self, folder):
            return 1

        def uids(self):
            return [1, 2, 3, 4]

        def flags(self, uids):
            return []

        def messages(self, uids):
            return [[f for f in [*good, bad] if f.uid in uids]]

    class Cursor:
        rowcount = 0
        inserted: list = []

        def execute(self, sql, args=None):
            self.rows = []

        def fetchall(self):
            return []

        def executemany(self, sql, rows):
            Cursor.inserted.extend(rows)

    class Conn:
        def cursor(self):
            return Cursor()

    account = config.MailAccount(account="a", host="h", port=993, username="u", password="made-up")
    stats = bronze.sync_account(Conn(), account, LOADED_AT, opener=lambda acc: Box())
    assert stats["new"] == 3 and stats["unreadable"] == 1, stats
    assert sorted(r[3] for r in Cursor.inserted) == [1, 2, 3]


@pytest.mark.parametrize("tzid", ["Europe", "America/Argentina", "A" * 300])
def test_a_zone_that_names_a_folder_or_is_too_long_is_an_unknown_zone(tzid):
    """`ZoneInfo("Europe")` opens a folder of tzdata (IsADirectoryError, or PermissionError on Windows); a
    name over 255 characters is an OSError: the event is read in the default zone with a warning, never the
    calendar's run stopped."""
    parsed = parse(event(start=f"DTSTART;TZID={tzid}:20261121T090000"))
    assert [r["uid"] for r in parsed.rows] == ["u1"], parsed.warnings


# --- round 9 (DR-161, DR-162): nothing a sender writes fails a mailbox's batch, or stalls its run ------------

class _Box:
    def __init__(self, fetched):
        self.fetched = fetched

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def examine(self, folder):
        return 1

    def uids(self):
        return [f.uid for f in self.fetched]

    def flags(self, uids):
        return []

    def messages(self, uids):
        return [[f for f in self.fetched if f.uid in uids]]


class _AdaptingCursor:
    """A cursor that adapts each row's values the way psycopg does on the client side, before anything
    reaches a server (its Transformer: a str is encoded as UTF-8, strictly), and refuses a NUL as Postgres
    does."""
    rowcount = 0

    def __init__(self, inserted):
        self.inserted = inserted

    def execute(self, sql, args=None):
        pass

    def fetchall(self):
        return []

    def executemany(self, sql, rows):
        from psycopg.adapt import PyFormat, Transformer

        t = Transformer()
        for r in rows:
            t.dump_sequence(r, [PyFormat.AUTO] * len(r))
            assert not any(isinstance(v, str) and "\x00" in v for v in r), "Postgres refuses a NUL in text"
        self.inserted.extend(rows)


class _Conn:
    def __init__(self):
        self.inserted = []

    def cursor(self):
        return _AdaptingCursor(self.inserted)

    def transaction(self):
        return contextlib.nullcontext()


GOOD = [client.Fetched(uid=u, flags=[], header=b"From: a@example.invalid\r\nSubject: s\r\n\r\n") for u in (1, 2, 3)]
ACCOUNT = config.MailAccount(account="a", host="h", port=993, username="u", password="made-up")


@pytest.mark.parametrize("line", [b"To: J\xc3\xa9r\xc3\xb4me <j@[", b"Message-ID: <caf\xc3\xa9@[", b"Cc: ann\xff@[",
                                  b"To: \xe9yb@[ ", b"Subject: a\x00b", b"Cc: ann\x00@["])
def test_an_8bit_byte_or_a_nul_in_a_header_never_fails_the_folders_batch(line):
    """Round 9, attacker MEDIUM 1 (DR-161): a header the parser cannot model, read as written, kept its 8-bit
    bytes as lone surrogates; psycopg refused the folder's batch while adapting it (UnicodeEncodeError), and
    the account's run was rolled back on every run. The bytes are now decoded as UTF-8 (U+FFFD for the rest)
    and NUL taken out; the three good mails and the stranger's are kept, and the run never fails."""
    from sources.mail_imap import bronze

    bad = client.Fetched(uid=4, flags=[], header=b"From: b@example.invalid\r\n" + line + b"\r\nSubject: hi\r\n\r\n")
    conn = _Conn()
    report = runner.Report()
    runner._guarded(report, "mail a", lambda: bronze.sync_account(conn, ACCOUNT, LOADED_AT,
                                                                  opener=lambda a: _Box([*GOOD, bad])), conn)
    assert report.failed == {}, report.failed
    stats = report.sources["mail a"]
    assert stats["new"] == 4 and "unreadable" not in stats, stats
    assert sorted(r[3] for r in conn.inserted) == [1, 2, 3, 4]
    kept = next(dict(zip(bronze.COLUMNS, r)) for r in conn.inserted if r[3] == 4)
    texts = [v for v in kept.values() if isinstance(v, str)]
    assert all("\x00" not in v for v in texts), kept
    if b"\xe9y" in line or b"\xff" in line:
        assert any("�" in v for v in texts), kept
    if b"\xc3\xa9" in line:
        assert any("é" in v for v in texts), kept


def test_a_row_postgres_would_refuse_is_counted_unreadable_never_the_batch(monkeypatch):
    """The per-message guard's second line (DR-161): whatever made a value Postgres refuses (a lone surrogate,
    a NUL, a size past its integer), that message is counted unreadable and the others kept."""
    from sources.mail_imap import bronze

    real = bronze.header_row
    odd = {4: {"subject": "\udce9"}, 5: {"header_to": "a\x00b"}, 6: {"size_bytes": 2**31}, 7: {"flags": ["\ud800"]}}

    def row(account, folder, uidvalidity, f, loaded_at):
        made = real(account, folder, uidvalidity, f, loaded_at)
        made.update(odd.get(f.uid, {}))
        return made

    monkeypatch.setattr(bronze, "header_row", row)
    more = [client.Fetched(uid=u, flags=[], header=b"From: b@example.invalid\r\n\r\n") for u in odd]
    conn = _Conn()
    stats = bronze.sync_account(conn, ACCOUNT, LOADED_AT, opener=lambda a: _Box([*GOOD, *more]))
    assert stats["new"] == 3 and stats["unreadable"] == 4, stats
    assert sorted(r[3] for r in conn.inserted) == [1, 2, 3]


@pytest.mark.parametrize("name, unit, times", [("To", b"\\", 100_000), ("Cc", b"\\", 100_000),
                                               ("From", b"\\", 100_000), ("Cc", b"=?utf-8?q?a?= ", 32_000)])
def test_a_header_past_the_cap_is_unknown_and_never_parsed(name, unit, times):
    """Round 9, attacker LOW-to-MEDIUM 2 (DR-162): CPython's address parser is quadratic in a header's defects
    (100 KB of backslashes in a From took minutes). A field past HEADER_MAX is emptied before the parser sees
    it and its column is unknown; the message is read in well under a second."""
    import hashlib

    from sources.mail_imap import bronze

    base = b"" if name == "From" else b"From: Ann <ann@example.invalid>\r\n"
    header = base + b"Subject: hi\r\n" + name.encode() + b": " + unit * times + b"\r\nList-Id: " + b"x" * 20_000 + b"\r\n\r\n"
    started = time.perf_counter()
    row = bronze.header_row("a", "INBOX", 1, client.Fetched(uid=1, flags=[], header=header), LOADED_AT)
    assert time.perf_counter() - started < 1.0
    column = {"To": "header_to", "Cc": "header_cc", "From": "header_from"}[name]
    assert row[column] is None and row["subject"] == "hi"
    assert row["list_mail"] is True, "a List-* header past the cap still marks list mail"
    assert row["sha256"] == hashlib.sha256(header).hexdigest(), "the hash is of the header as it came"


def test_a_long_real_header_under_the_cap_is_kept():
    from sources.mail_imap import bronze

    to = ", ".join(f"Person {i} <p{i}@example.invalid>" for i in range(150)).encode()
    header = b"From: Ann <ann@example.invalid>\r\nTo: " + to + b"\r\n\r\n"
    assert len(to) < bronze.HEADER_MAX
    row = bronze.header_row("a", "INBOX", 1, client.Fetched(uid=1, flags=[], header=header), LOADED_AT)
    assert row["header_to"].count("@example.invalid") == 150 and row["header_from"] == "Ann <ann@example.invalid>"



def test_r10_the_from_has_a_cap_of_its_own_and_is_parsed_once(monkeypatch):
    """Round 10, attacker LOW 2 (DR-162 amended): the From was parsed twice (its address, and is_list's display
    name), and a From of 16 KB of `""` took seconds. It is parsed once for both, and a From past FROM_MAX (2 KB:
    one address) is emptied and unknown, as a field past HEADER_MAX is; a real From under it is kept, its
    display name still marking list mail."""
    from email.message import Message

    from sources.mail_imap import bronze

    assert bronze.FROM_MAX == 2_048 < bronze.HEADER_MAX
    payload = (b'""' * bronze.FROM_MAX)[:bronze.FROM_MAX]
    header = b"From: " + payload + b"\r\nSubject: hi\r\nTo: Ann <ann@example.invalid>\r\n\r\n"
    started = time.perf_counter()
    row = bronze.header_row("a", "INBOX", 1, client.Fetched(uid=1, flags=[], header=header), LOADED_AT)
    assert time.perf_counter() - started < 1.0
    assert row["header_from"] is None and row["subject"] == "hi" and row["header_to"] == "Ann <ann@example.invalid>"
    real = Message.__getitem__
    fetched = []

    def counted(self, name):
        if str(name).lower() == "from":
            fetched.append(name)
        return real(self, name)

    monkeypatch.setattr(Message, "__getitem__", counted)
    header = b"From: Ann via Garden Club <ann@example.invalid>\r\nSubject: hi\r\n\r\n"
    row = bronze.header_row("a", "INBOX", 1, client.Fetched(uid=1, flags=[], header=header), LOADED_AT)
    assert row["header_from"] == "Ann via Garden Club <ann@example.invalid>" and row["list_mail"] is True
    assert len(fetched) == 1, "the From parsed once for the row"
