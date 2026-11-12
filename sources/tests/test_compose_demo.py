"""The demo's compose profile, end to end, in the tests' own project: the made-up life generated, its
certificates made, the fake IMAP server up over TLS, and the sources service filling silver and
gold of the demo database on its schedule; the same run by hand through the containers loads
bronze from nothing; and the sources container has no way out."""

from __future__ import annotations

import time

import pytest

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
    while count(demo_up, "gold.calendar_days") == 0 and time.monotonic() < deadline:
        time.sleep(2)
    assert count(demo_up, "silver.mail") == 302 and count(demo_up, "gold.mail_patterns") > 0
    assert count(demo_up, "gold.calendar_days") == 82
    logs = demo_up.compose("--profile", "demo", "logs", "sources").stdout
    assert "FAILED" not in logs and "reference date 2026-10-05" in logs
    with demo_up.connect(demo_up.settings.get("store.database")) as conn:
        assert conn.execute("select count(*) from silver.mail").fetchone()[0] == 0, "the user's database untouched"


def test_a_run_through_the_containers_loads_bronze_from_nothing_over_tls(demo_up):
    with demo_up.connect(demo_up.settings.get("store.demo_database"), autocommit=True) as conn:
        conn.execute("truncate bronze.mail_messages, bronze.calendar_events, silver.mail, gold.mail_patterns, "
                     "gold.calendar_days")
    out = demo_up.compose("--profile", "demo", "run", "--rm", "--no-deps", "sources", "python", "-m", "sources",
                          "run", *ARGS, timeout=180).stdout
    assert "mail demo: new 302" in out and "calendar demo: new 32" in out
    assert count(demo_up, "bronze.mail_messages") == 302 and count(demo_up, "silver.mail") == 302
    again = demo_up.compose("--profile", "demo", "run", "--rm", "--no-deps", "sources", "python", "-m", "sources",
                            "run", *ARGS, timeout=180).stdout
    assert "mail demo: new 0, flags_changed 0, gone 0" in again


def test_the_demos_sources_container_has_no_way_out(demo_up):
    probe = ("import socket\n"
             "for host in ('example.org', 'host.docker.internal'):\n"
             "    try:\n"
             "        socket.create_connection((host, 443), 3).close(); print('reached', host)\n"
             "    except OSError:\n"
             "        print('no route to', host)\n")
    out = demo_up.compose("--profile", "demo", "run", "--rm", "--no-deps", "--entrypoint", "python", "sources",
                          "-c", probe, timeout=120).stdout
    assert "reached" not in out and out.count("no route to") == 2
