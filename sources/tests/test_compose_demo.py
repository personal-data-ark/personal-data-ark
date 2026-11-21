"""The demo's compose profile, end to end, in the tests' own project: the made-up life generated, its
certificates made, the fake IMAP server up over TLS, and the sources service filling silver and
gold of the demo database on its schedule; the same run by hand through the containers loads
bronze from nothing; and the sources container has no way out."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

PROBE_FILE = Path(__file__).with_name("probe.compose.yaml")
ARGS = ["--demo", "--once", "--database", "store_demo", "--user-database", "store", "--anchor", "2026-10-05",
        "--account", "demo", "--timezone", "Etc/GMT+7"]


@pytest.fixture(scope="module")
def demo_up(test_store):
    test_store.compose("--profile", "demo", "build", "sources", timeout=230)
    test_store.compose("--profile", "demo", "up", "-d", "--wait", "sources", timeout=230)
    yield test_store
    test_store.compose("--profile", "demo", "rm", "-s", "-f", "sources", "fake-imap", timeout=120)


def count(store, table):
    with store.connect(store.settings.get("store.demo_database")) as conn:
        return conn.execute(f"select count(*) from {table}").fetchone()[0]


def test_the_sources_service_fills_silver_and_gold_on_its_schedule(demo_up):
    deadline = time.monotonic() + 120
    while count(demo_up, "gold.calendar_window") == 0 and time.monotonic() < deadline:
        time.sleep(2)
    assert count(demo_up, "silver.mail") == 302 and count(demo_up, "gold.mail_messages") == 302
    assert count(demo_up, "gold.people") > 0 and count(demo_up, "gold.calendar_occurrences") > 0
    assert count(demo_up, "gold.source_runs") == 2
    with demo_up.connect(demo_up.settings.get("store.demo_database")) as conn:
        # the settings' default window (G1, GF12): 400 days each side of the anchor
        assert conn.execute("select last_day - first_day from gold.calendar_window").fetchone()[0] == 800
    logs = demo_up.compose("--profile", "demo", "logs", "sources").stdout
    assert "FAILED" not in logs and "reference date 2026-10-05" in logs
    with demo_up.connect(demo_up.settings.get("store.database")) as conn:
        assert conn.execute("select count(*) from silver.mail").fetchone()[0] == 0, "the user's database untouched"


def test_a_run_through_the_containers_loads_bronze_from_nothing_over_tls(demo_up):
    with demo_up.connect(demo_up.settings.get("store.demo_database"), autocommit=True) as conn:
        conn.execute("truncate bronze.mail_messages, bronze.calendar_events, silver.mail, gold.mail_messages, "
                     "gold.calendar_occurrences, gold.calendar_window, gold.people, gold.source_runs")
    out = demo_up.compose("--profile", "demo", "run", "--rm", "--no-deps", "sources", "python", "-m", "sources",
                          "run", *ARGS, timeout=180).stdout
    assert "mail demo: new 302" in out and "calendar demo: new 32" in out
    assert count(demo_up, "bronze.mail_messages") == 302 and count(demo_up, "silver.mail") == 302
    again = demo_up.compose("--profile", "demo", "run", "--rm", "--no-deps", "sources", "python", "-m", "sources",
                            "run", *ARGS, timeout=180).stdout
    assert "mail demo: new 0, flags_changed 0, gone 0" in again


def probe(*targets: tuple[str, int]) -> str:
    """Python that tries a TCP connection to each target (a connection attempt only: nothing is
    sent, no sign-in) and says whether it got one."""
    return ("import socket\n"
            f"for host, port in {list(targets)!r}:\n"
            "    try:\n"
            "        socket.create_connection((host, port), 3).close(); print('reached', host, port)\n"
            "    except OSError:\n"
            "        print('no route to', host, port)\n")


def test_the_demos_sources_container_has_no_way_out(demo_up):
    # The internet, Docker Desktop's names for this machine (its web port, and the standard
    # database port, where another system's database may listen: an attempt to connect, never
    # a sign-in), and the host gateway.
    targets = [("example.org", 443), ("example.org", 80), ("host.docker.internal", 443),
               ("host.docker.internal", 5432), ("gateway.docker.internal", 443)]
    out = demo_up.compose("--profile", "demo", "run", "--rm", "--no-deps", "--entrypoint", "python", "sources",
                          "-c", probe(*targets), timeout=120).stdout
    assert "reached" not in out and out.count("no route to") == len(targets), out


def test_the_fake_mail_server_is_out_of_reach_from_outside_its_network(demo_up):
    out = demo_up.compose("-f", str(PROBE_FILE), "--profile", "demo", "--profile", "probe", "run", "--rm",
                          "--no-deps", "--entrypoint", "python", "probe-store-only", "-c",
                          probe(("fake-imap", 993), ("store", 5432)), timeout=120).stdout
    # The probe is on the store's network: the store answers, the fake mail server does not.
    assert "no route to fake-imap 993" in out and "reached store 5432" in out, out
