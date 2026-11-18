"""A store that holds your own data is marked so, and never takes the example's passwords again (round 4,
infrastructure M1; DR-125). The init script (store/initdb/20_roles.sh) run by `sh` with a stand-in `psql`
that writes what it was asked: no Docker, no Postgres. The last test needs the tests' store (Docker)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from pda import settings as settings_module

SCRIPT = Path(__file__).resolve().parent.parent / "initdb" / "20_roles.sh"
FAKE_PSQL = """#!/bin/sh
printf 'ARGS %s\\n' "$*" >> "$FAKE_PSQL_LOG"
case "$*" in
    *pg_db_role_setting*) printf '%s\\n' "$FAKE_MARKED"; exit 0 ;;
esac
cat >> "$FAKE_PSQL_LOG"
exit 0
"""
EXAMPLE = sorted(settings_module.example_passwords())
OWN = {"sources": "made-up-own-sources", "page": "made-up-own-page", "gateway": "made-up-own-gateway",
       "page_dev": "made-up-own-page-dev"}

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="no sh here")


def _run(tmp_path: Path, *, marked: bool, own: str = "0", passwords: dict | None = None, superuser: str = "",
         demo_list: bool = True, check_only: bool = False) -> tuple[subprocess.CompletedProcess, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    psql = bin_dir / "psql"
    psql.write_text(FAKE_PSQL, encoding="ascii", newline="\n")
    psql.chmod(0o755)
    log = tmp_path / "psql.log"
    log.write_text("", encoding="utf-8")
    passwords = passwords or OWN
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}", "FAKE_PSQL_LOG": str(log),
           "FAKE_MARKED": "t" if marked else "f", "POSTGRES_USER": "pda", "POSTGRES_DB": "store",
           "PDA_DEMO_DATABASE": "store_demo", "PDA_STORE_OWN_DATA": own, "PGOPTIONS": "-c pda.own_data=off"}
    for name in OWN:
        env[f"PDA_STORE_{name.upper()}_USER"] = f"pda_{name}"
        env[f"PDA_STORE_{name.upper()}_PASSWORD"] = passwords[name]
    env["PDA_STORE_SUPERUSER_PASSWORD"] = superuser
    env.pop("PDA_STORE_DEMO_PASSWORDS", None)
    if demo_list:
        env["PDA_STORE_DEMO_PASSWORDS"] = " ".join(EXAMPLE)
    if check_only:
        env["PDA_STORE_CHECK_ONLY"] = "1"
    done = subprocess.run(["sh", SCRIPT.as_posix()], env=env, capture_output=True, text=True, timeout=120)
    return done, log.read_text(encoding="utf-8")


def _changed_a_password(log: str) -> bool:
    return "alter role" in log or "\\getenv pass" in log


def test_the_probes_migrate_on_a_marked_store_changes_no_password(tmp_path):
    """wsr4 infrastructure probe_migrate_example on the store's side: the example's settings (own data not
    said) hand every role its demo password; the store marked as yours refuses before any is set."""
    demo = dict(zip(OWN, EXAMPLE[:4]))
    done, log = _run(tmp_path, marked=True, own="0", passwords=demo, superuser=EXAMPLE[-1])
    assert done.returncode == 1 and "refused: this store holds your own data" in done.stderr, done.stderr
    assert not _changed_a_password(log) and "alter database" not in log


@pytest.mark.parametrize("which", ["sources", "page", "gateway", "page_dev", "superuser"])
def test_any_one_example_password_is_refused_on_a_marked_store(tmp_path, which):
    passwords = dict(OWN)
    superuser = "made-up-own-store"
    if which == "superuser":
        superuser = EXAMPLE[0]
    else:
        passwords[which] = EXAMPLE[1]
    done, log = _run(tmp_path, marked=True, passwords=passwords, superuser=superuser)
    assert done.returncode == 1 and not _changed_a_password(log)


def test_a_marked_store_whose_migrate_hands_no_list_is_refused(tmp_path):
    done, log = _run(tmp_path, marked=True, demo_list=False)
    assert done.returncode == 1 and "handed no list" in done.stderr and not _changed_a_password(log)


def test_settings_that_say_your_own_data_mark_the_store_and_refuse_the_example(tmp_path):
    done, log = _run(tmp_path, marked=False, own="1")
    assert done.returncode == 0, done.stderr
    assert _changed_a_password(log) and "alter database :\"database\" set pda.own_data = 'on'" in log
    assert "marked as holding your own data" in done.stdout
    done, log = _run(tmp_path, marked=False, own="1", passwords={**OWN, "gateway": EXAMPLE[2]})
    assert done.returncode == 1 and not _changed_a_password(log) and "alter database" not in log


def test_the_made_up_life_keeps_the_example_and_is_never_marked(tmp_path):
    done, log = _run(tmp_path, marked=False, own="0", passwords=dict(zip(OWN, EXAMPLE[:4])))
    assert done.returncode == 0, done.stderr
    assert _changed_a_password(log) and "pda.own_data = 'on'" not in log


def test_the_check_alone_changes_nothing_and_the_mark_is_never_cleared(tmp_path):
    done, log = _run(tmp_path, marked=True, check_only=True)
    assert done.returncode == 0 and not _changed_a_password(log)
    script = SCRIPT.read_text(encoding="utf-8")
    assert "reset pda.own_data" not in script and "pda.own_data = 'off'" not in script
    assert "unset PGOPTIONS" in script, "a session's options cannot hide the mark"
    # the mark is read from the database's own setting (pg_db_role_setting), never the session's
    assert "current_setting('pda.own_data'" not in script


def test_a_mark_cannot_be_set_or_cleared_from_outside_the_stores_own_setup(test_store):
    """On the tests' store: no service's role may set or reset the database's mark (only its owner, the
    superuser, which no service connects as); and a marked store refuses the example's passwords."""
    import psycopg
    from psycopg import errors

    from store.__main__ import main

    settings = test_store.settings
    database = settings.get("store.database")
    for role in ("gateway", "sources", "page"):
        with psycopg.connect(host="127.0.0.1", port=settings.get("ports.store_test"), dbname=database,
                             user=settings.get(f"store.roles.{role}.user"),
                             password=settings.get(f"store.roles.{role}.password"), connect_timeout=10,
                             autocommit=True) as conn:
            for sql in (f"alter database \"{database}\" set pda.own_data = 'on'",
                        f"alter database \"{database}\" reset pda.own_data"):
                with pytest.raises(errors.InsufficientPrivilege):
                    conn.execute(sql)
    with test_store.connect("postgres", autocommit=True) as conn:
        conn.execute(f"alter database \"{database}\" set pda.own_data = 'on'")
    try:
        assert main(["migrate", "--test"]) == 1, "the tests' example passwords refused on a marked store"
    finally:
        with test_store.connect("postgres", autocommit=True) as conn:
            conn.execute(f"alter database \"{database}\" reset pda.own_data")
