"""The configured sources: secrets looked up by name (a Docker secrets folder first, then the
secrets file), never printed, and calendar addresses over https only."""

from __future__ import annotations

import pytest

from pda import settings
from sources import config


def load(tmp_path, extra: str = ""):
    (tmp_path / "secrets").mkdir(exist_ok=True)
    text = (f"sources:\n  secrets_dir: {(tmp_path / 'secrets').as_posix()}\n"
            f"  secrets_file: {(tmp_path / 'secrets.yaml').as_posix()}\n"
            "  mail:\n    - account: home\n      host: imap.example.org\n      username: me@example.org\n"
            "      password_secret: home_mail\n      sent_folders: []\n"
            "  calendars:\n    - calendar: work\n      url_secret: work_cal\n" + extra)
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8")
    return settings.load(path)


def test_secrets_come_from_the_folder_then_the_file(tmp_path):
    (tmp_path / "secrets.yaml").write_text("home_mail: from-the-file\nwork_cal: https://calendar.example.org/a.ics\n",
                                           encoding="utf-8")
    s = load(tmp_path)
    mail, calendars = config.configured(s)
    assert mail[0].password == "from-the-file" and mail[0].folders == ("INBOX",) and mail[0].port == 993
    (tmp_path / "secrets" / "home_mail").write_text("from-the-folder\n", encoding="utf-8")
    mail, calendars = config.configured(s)
    assert mail[0].password == "from-the-folder"
    assert calendars[0].url == "https://calendar.example.org/a.ics"
    assert "from-the-folder" not in repr(mail[0]) and "calendar.example.org" not in repr(calendars[0])
    assert mail[0].insecure_for_tests is False


def test_a_missing_secret_is_named_and_a_plain_address_refused(tmp_path):
    (tmp_path / "secrets.yaml").write_text("work_cal: http://calendar.example.org/a.ics\n", encoding="utf-8")
    s = load(tmp_path)
    with pytest.raises(config.SourceError, match="'home_mail' is not set"):
        config.configured(s)
    (tmp_path / "secrets" / "home_mail").write_text("pw-in-a-file", encoding="utf-8")
    with pytest.raises(config.SourceError, match="https") as caught:
        config.configured(s)
    assert "calendar.example.org" not in str(caught.value)


def test_the_example_configures_nothing_and_the_demo_its_own():
    assert config.configured(settings.load(settings.EXAMPLE_FILE)) == ((), ())
    mail, calendars = config.demo_sources("demo")
    assert (mail[0].host, mail[0].port, mail[0].insecure_for_tests) == ("fake-imap", 993, False)
    assert mail[0].ca_file == config.DEMO_CA_FILE and calendars[0].file.as_posix() == config.DEMO_ICS_FILE
