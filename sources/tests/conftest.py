"""The sources' tests: the made-up life written once into a temporary folder, a fake IMAP server
over its Maildir (plaintext on 127.0.0.1, the one place `insecure_for_tests` is set), and the
data store's test project shared with the other parts (store/testing.py)."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from demo import files, life
from sources import config
from sources.mail_imap.fake_server import FakeImapServer
from store import testing

ANCHOR = dt.date(2026, 10, 5)
LOADED_AT = dt.datetime(2026, 10, 5, tzinfo=dt.timezone.utc)
ZONE = "Etc/GMT+7"
DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
# On Windows, Git's sh would turn openssl's "/CN=..." into a path; elsewhere this does nothing.
SH_ENV = {**os.environ, "MSYS2_ARG_CONV_EXCL": "/CN"}


@pytest.fixture(scope="session")
def test_store():
    yield from testing.session_store()


@pytest.fixture(scope="session")
def made():
    return life.make_life(7, ANCHOR)


@pytest.fixture(scope="session")
def rendered(made):
    return files.render(made)


@pytest.fixture(scope="session")
def life_dir(tmp_path_factory, rendered):
    out = tmp_path_factory.mktemp("life") / "life"
    files.write(rendered, out)
    return out


@pytest.fixture(scope="session")
def manifest(rendered):
    return json.loads(rendered["manifest.json"])


@pytest.fixture
def fake(life_dir):
    with FakeImapServer(life_dir / "mail") as server:
        yield server


def demo_plan(life_dir, port: int, **changes) -> config.Plan:
    mail, calendars = config.demo_sources("demo", imap_host="127.0.0.1", imap_port=port, ca_file=None,
                                          ics_file=life_dir / "calendar.ics", insecure_for_tests=True)
    values = dict(mail=mail, calendars=calendars, timezone=ZONE, days_back=70, days_ahead=35,
                  reference_date=ANCHOR, loaded_at=LOADED_AT, demo=True)
    values.update(changes)
    return config.Plan(**values)


@pytest.fixture(scope="session")
def certs(tmp_path_factory):
    if not (shutil.which("sh") and shutil.which("openssl")):
        pytest.skip("sh and openssl are needed to make the demo's certificates here")
    root = tmp_path_factory.mktemp("certs")
    subprocess.run(["sh", str(DEPLOY / "demo-certs.sh"), str(root / "ca"), str(root / "tls"), "localhost"],
                   check=True, capture_output=True, timeout=120, env=SH_ENV)
    return root
