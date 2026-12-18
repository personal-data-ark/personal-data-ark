"""The settings file: the example values, a user's file over them key by key, and loud refusals
naming the key."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pda import settings

REPO = Path(__file__).resolve().parents[2]


def user_file(tmp_path, text):
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_example_values_load():
    s = settings.load(settings.EXAMPLE_FILE)
    assert s.get("compose.project") == "ark-demo"
    assert s.get("store.demo_database") == "store_demo"
    assert s.get("demo.anchor") == dt.date(2026, 10, 5)
    assert s.path("names") is None
    assert s.path("demo_life") == REPO / "demo" / "life"


OWN_ROLES = ("  roles:\n    sources: {user: ark_sources, password: my-own-sources-1}\n"
             "    page: {user: ark_page, password: my-own-page-1}\n"
             "    gateway: {user: ark_gateway, password: my-own-gateway-1}\n"
             "    page_dev: {user: ark_page_dev, password: my-own-page-dev-1}\n")
DEMO_MODES = "gateway:\n  mode: demo\npage:\n  mode: demo\n"
OWN_MODES = "gateway:\n  mode: own\npage:\n  mode: own\n"


def test_a_users_file_overrides_key_by_key(tmp_path):
    s = settings.load(user_file(tmp_path, "store:\n  password: my-own-password-1\n" + OWN_ROLES
                                + "ports:\n  store_dev: 7450\n"))
    assert s.get("store.password") == "my-own-password-1"
    assert s.get("store.user") == "ark"                      # left out: the example's
    assert s.get("ports.store_dev") == 7450 and s.get("ports.store_test") == 7402
    assert s.source == "settings.yaml"
    assert s.compose_env()["PDA_STORE_PORT"] == "7450"
    assert s.compose_env(test=True)["PDA_STORE_PORT"] == "7402"


def test_the_variable_names_another_file(tmp_path, monkeypatch):
    monkeypatch.setenv(settings.PATH_VARIABLE, str(user_file(tmp_path, "demo:\n  seed: 11\n")))
    assert settings.load().get("demo.seed") == 11


def test_named_organisations_map_a_domain_to_its_label(tmp_path):
    s = settings.load(user_file(tmp_path, "gateway:\n  named_organisations:\n    lamps.example: Harbour Lamps\n"))
    assert s.get("gateway.named_organisations") == {"lamps.example": "Harbour Lamps"}
    earlier = settings.load(user_file(tmp_path, "gateway:\n  named_organisations: [lamps.example]\n"))
    assert earlier.get("gateway.named_organisations") == {"lamps.example": "lamps.example"}
    assert settings.load(settings.EXAMPLE_FILE).get("gateway.named_organisations") == {}


def test_callers_starting_levels(tmp_path):
    s = settings.load(user_file(tmp_path, "callers:\n  scout:\n    mail: {level: basics, beyond: never}\n"))
    assert s.start_level("scout", "mail") == {"level": "basics", "beyond": "never"}
    assert s.start_level("scout", "errands") == {"level": "none", "beyond": "ask"}   # DR-391: a domain left out starts at none
    assert s.start_level("unknown", "calendar") == {"level": "none", "beyond": "ask"}
    example = settings.load(settings.EXAMPLE_FILE)
    for domain in settings.DOMAINS:
        assert example.start_level("claude", domain) == {"level": "summary", "beyond": "ask"}


@pytest.mark.parametrize("text,key", [
    ("colour: blue\n", "colour"),
    ("store:\n  port: 1\n", "store.port"),
    ("version: 2\n", "version"),
    ("ports:\n  store_dev: 80\n", "ports.store_dev"),
    ("ports:\n  store_dev: 7402\n", "ports"),
    ("ports:\n  store_dev: \"7401\"\n", "ports.store_dev"),
    ("store:\n  database: store_demo\n", "store.demo_database"),
    ("store:\n  demo_database: store\n", "store.demo_database"),
    ("store:\n  demo_database: postgres\n", "store.demo_database"),
    ("store:\n  database: template1\n", "store.database"),
    ("store:\n  demo_database: Store-Demo\n", "store.demo_database"),
    ("store:\n  user: \"Robert'); drop\"\n", "store.user"),
    ("store:\n  password: short\n", "store.password"),
    ("store:\n  password: \"has space in it\"\n", "store.password"),
    ("compose:\n  test_project: pda\n", "compose.test_project"),
    # (Round 1 review, infrastructure M2) the live project never takes the tests' default name, which the
    # tests' runners take down with its volumes, nor the tests' project the live one's default
    ("compose:\n  project: ark-test\n  test_project: pda-tests\n", "compose.project"),
    ("compose:\n  project: my-ark\n  test_project: pda\n", "compose.test_project"),
    ("compose:\n  project: my-ark\n  test_project: my-ark\n", "compose.test_project"),
    ("tunnel:\n  page_hostname: ark-connector\n", "tunnel.page_hostname"),
    ("connector:\n  trusted_proxies: [not-an-address]\n", "connector.trusted_proxies"),
    ("connector:\n  trusted_proxies: 172.30.0.5\n", "connector.trusted_proxies"),
    ("callers:\n  claude:\n    mail: {level: everything}\n", "callers.claude.mail.level"),
    ("callers:\n  claude:\n    mail: {beyond: maybe}\n", "callers.claude.mail.beyond"),
    ("callers:\n  claude:\n    photos: {level: full}\n", "callers.claude.photos"),
    ("callers:\n  Claude AI:\n    mail: {level: full}\n", "callers.Claude AI"),
    ("demo:\n  anchor: someday\n", "demo.anchor"),
    ("demo:\n  seed: -1\n", "demo.seed"),
    ("store: plain\n", "store"),
    ("store:\n  roles:\n    page: {user: ark, password: my-own-page-password}\n", "store.roles"),
    ("store:\n  roles:\n    page: {user: ark_sources, password: my-own-page-password}\n", "store.roles"),
    ("store:\n  roles:\n    page: {user: ark_page, password: ark-demo-only}\n", "store.roles"),
    ("store:\n  roles:\n    gateway: {user: ark_gateway, password: ark-page-demo-only}\n", "store.roles"),
    ("store:\n  roles:\n    page: {user: Page, password: my-own-page-password}\n", "store.roles.page.user"),
    ("store:\n  roles:\n    page: {user: ark_page, password: short}\n", "store.roles.page.password"),
    ("store:\n  roles:\n    push: {user: pda_push, password: my-own-push-password}\n", "store.roles.push"),
    ("gateway:\n  named_organisations:\n    Not A Domain: Lamps\n", "gateway.named_organisations"),
    ("gateway:\n  named_organisations:\n    lamps.example: \"\"\n", "gateway.named_organisations"),
])
def test_a_bad_value_is_refused_naming_the_key(tmp_path, text, key):
    with pytest.raises(settings.SettingsError) as caught:
        settings.load(user_file(tmp_path, text))
    assert key in str(caught.value)


@pytest.mark.parametrize("key", ["store_dev", "store_test"])
def test_the_standard_postgres_port_is_refused(tmp_path, key):
    with pytest.raises(settings.SettingsError) as caught:
        settings.load(user_file(tmp_path, f"ports:\n  {key}: 5432\n"))
    message = str(caught.value)
    assert f"ports.{key}" in message and "5432, the standard Postgres port" in message


def test_a_named_file_that_is_missing_is_an_error(tmp_path):
    with pytest.raises(settings.SettingsError, match="does not exist"):
        settings.load(tmp_path / "nope.yaml")


def test_env_text_is_what_compose_reads():
    text = settings.env_text(settings.load(settings.EXAMPLE_FILE))
    assert "PDA_STORE_PORT=7401\n" in text and "PDA_DEMO_ANCHOR=2026-10-05\n" in text
    assert text.startswith("# Written by")


def test_the_command_line_checks(tmp_path):
    env = {**os.environ, "PDA_SETTINGS": str(user_file(tmp_path, "demo:\n  seed: 3\n" + DEMO_MODES))}
    result = subprocess.run([sys.executable, "-m", "pda.settings", "check"], cwd=REPO, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0 and "read settings.yaml; valid" in result.stdout
    user_file(tmp_path, "demo:\n  seed: 3\n" + OWN_MODES)   # your own store, the example's passwords
    for command in ("check", "env --write"):
        result = subprocess.run([sys.executable, "-m", "pda.settings", *command.split()], cwd=REPO, env=env,
                                capture_output=True, text=True)
        assert result.returncode == 2 and "store.roles.gateway.password" in result.stderr, command
    user_file(tmp_path, "demo:\n  seed: x\n")
    result = subprocess.run([sys.executable, "-m", "pda.settings", "env"], cwd=REPO, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 2 and "demo.seed" in result.stderr


GOOD_BOX = ("sources:\n  mail:\n    - account: home\n      host: imap.example.org\n      username: me@example.org\n"
            "      password_secret: home_mail\n      folders: [INBOX, Sent]\n      sent_folders: [Sent]\n")


def test_the_calendars_old_defaults_are_read_as_the_new_ones(tmp_path, monkeypatch, capsys):
    """G1's review, M2 (DR-246): a settings file copied from the example before G1 (70 and 35, both) gets the new
    window (400 and 400), and says so; any other value, or one of the two alone, is kept as given. Migrate names the
    window in use."""
    old = settings.load(user_file(tmp_path, "sources:\n  calendar_days_back: 70\n  calendar_days_ahead: 35\n"))
    assert (old.get("sources.calendar_days_back"), old.get("sources.calendar_days_ahead")) == (400, 400)
    assert old.old_calendar_window and "70 and 35" in settings.calendar_window_line(old)
    assert "from 400 days before" in settings.calendar_window_line(old)
    for text, expected in (("  calendar_days_back: 70\n", (70, 400)), ("  calendar_days_ahead: 35\n", (400, 35)),
                           ("  calendar_days_back: 70\n  calendar_days_ahead: 36\n", (70, 36)),
                           ("  calendar_days_back: 10\n  calendar_days_ahead: 5\n", (10, 5))):
        s = settings.load(user_file(tmp_path, "sources:\n" + text))
        assert (s.get("sources.calendar_days_back"), s.get("sources.calendar_days_ahead")) == expected, text
        assert not s.old_calendar_window and "old defaults" not in settings.calendar_window_line(s)
    assert settings.validate({"sources": {"calendar_days_back": 70, "calendar_days_ahead": 35}}).old_calendar_window
    assert settings.validate({"sources": {"calendar_days_back": 70, "calendar_days_ahead": 35}}).get(
        "sources.calendar_days_back") == 400
    # migrate (the store's command, and so the upgrade's step 5) names the window in use once it has applied
    import subprocess

    from store import __main__ as store_main

    monkeypatch.setenv(settings.PATH_VARIABLE, str(user_file(tmp_path, "sources:\n  calendar_days_back: 70\n"
                                                                       "  calendar_days_ahead: 35\n")))
    monkeypatch.setattr(store_main.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "applied\n", ""))
    from pda import release

    monkeypatch.setattr(release, "gate", lambda *a, **k: None)
    assert store_main.main(["migrate", "--test"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == settings.calendar_window_line(old) and "70 and 35" in out


def test_sources_take_mailboxes_and_calendars_by_secret_name(tmp_path):
    s = settings.load(user_file(tmp_path, GOOD_BOX + "  calendars:\n    - calendar: work\n      url_secret: work_cal\n"
                                "  reference_date: 2026-10-05\n  timezone: Europe/Paris\n"))
    assert s.get("sources.mail")[0]["account"] == "home"
    assert s.get("sources.reference_date") == dt.date(2026, 10, 5)
    assert settings.load(user_file(tmp_path, "sources:\n  reference_date: today\n")).get("sources.reference_date") == "today"
    example = settings.load(settings.EXAMPLE_FILE)
    assert example.get("sources.mail") == [] and example.get("sources.calendars") == []
    own = settings.load(user_file(tmp_path, "sources:\n  calendars:\n    - calendar: mine\n      file: a.ics\n"
                                "      own_events: true\n"))
    assert own.get("sources.calendars")[0]["own_events"] is True
    assert example.compose_env()["PDA_SOURCES_INTERVAL"] == "30"
    assert example.compose_env()["PDA_DEMO_TIMEZONE"] == "Etc/GMT+7"


def test_the_demos_zone_is_the_made_up_lifes_offset():
    import zoneinfo

    from demo import life

    zone = zoneinfo.ZoneInfo(settings.load(settings.EXAMPLE_FILE).get("demo.timezone"))
    assert zone.utcoffset(dt.datetime(2026, 1, 1)) == zone.utcoffset(dt.datetime(2026, 7, 1)) == life.TZ.utcoffset(None)
    assert life.TZ_NAME == settings.load(settings.EXAMPLE_FILE).get("demo.timezone")


@pytest.mark.parametrize("text,key", [
    (GOOD_BOX.replace("password_secret: home_mail", "password: hunter-two-x"), "sources.mail[0]"),
    (GOOD_BOX + "      insecure_for_tests: true\n", "sources.mail[0]"),
    (GOOD_BOX.replace("sent_folders: [Sent]", "sent_folders: [Outbox]"), "sources.mail[0].sent_folders"),
    (GOOD_BOX.replace("home_mail", "Home Mail"), "sources.mail[0].password_secret"),
    (GOOD_BOX.replace("[INBOX, Sent]", "[]"), "sources.mail[0].folders"),
    (GOOD_BOX.replace("imap.example.org", "imap example"), "sources.mail[0].host"),
    (GOOD_BOX + "  calendars:\n    - calendar: home\n      file: a.ics\n", "sources.calendars[0].calendar"),
    ("sources:\n  calendars:\n    - calendar: c\n      url: https://calendar.example.org/x.ics\n", "sources.calendars[0]"),
    ("sources:\n  calendars:\n    - calendar: c\n", "sources.calendars[0]"),
    ("sources:\n  calendars:\n    - calendar: c\n      file: a.ics\n      own_events: yes please\n",
     "sources.calendars[0].own_events"),
    ("sources:\n  timezone: Mars/Olympus\n", "sources.timezone"),
    ("demo:\n  timezone: UTC+7\n", "demo.timezone"),
    ("sources:\n  reference_date: tomorrow\n", "sources.reference_date"),
    ("sources:\n  interval_minutes: 0\n", "sources.interval_minutes"),
    ("sources:\n  calendar_days_back: -1\n", "sources.calendar_days_back"),
    ("sources:\n  mail: {}\n", "sources.mail"),
])
def test_bad_sources_are_refused_naming_the_key(tmp_path, text, key):
    with pytest.raises(settings.SettingsError) as caught:
        settings.load(user_file(tmp_path, text))
    assert key in str(caught.value)
    assert "hunter" not in str(caught.value)


def test_the_page_settings_and_what_compose_reads_of_them(tmp_path):
    s = settings.load(settings.EXAMPLE_FILE)
    assert (s.get("page.owner_login"), s.get("page.mode"), s.get("page.today")) == (None, "demo", None)
    assert s.compose_env()["PDA_PAGE_OWNER"] == "" and s.compose_env()["PDA_PAGE_TODAY"] == ""
    s = settings.load(user_file(tmp_path, "page:\n  owner_login: Me@Example.org\n  mode: demo\n  today: 2026-10-05\n"
                                          "paths:\n  names: themes/mine.yaml\n"))
    env = s.compose_env()
    assert (env["PDA_PAGE_OWNER"], env["PDA_PAGE_MODE"], env["PDA_PAGE_TODAY"]) == ("Me@Example.org", "demo", "2026-10-05")
    assert env["PDA_NAMES_FILE"] == "../themes/mine.yaml" and env["PDA_PAGE_HOSTNAME"] == "ark-page"
    assert settings.load(user_file(tmp_path, "page:\n  owner_login: someone@github\n")).get("page.owner_login")


@pytest.mark.parametrize("text,key", [
    ("page:\n  owner_login: not-a-login\n", "page.owner_login"),
    ("page:\n  owner_login: 'a@b, c@d'\n", "page.owner_login"),
    ("page:\n  owner_login: \"a@b\nc\"\n", "page.owner_login"),
    ("page:\n  owner_login: 42\n", "page.owner_login"),
    ("page:\n  owner_login: \"\\u212aim@example.org\"\n", "page.owner_login"),   # not ASCII (a Kelvin sign)
    ("page:\n  hosts: ark-page.example.ts.net\n", "page.hosts"),
    ("page:\n  hosts: ['Rebound Example']\n", "page.hosts"),
    ("page:\n  hosts: ['a..b']\n", "page.hosts"),
    ("page:\n  mode: mine\n", "page.mode"),
    ("page:\n  today: tomorrow\n", "page.today"),
    ("page:\n  colour: teal\n", "page.colour"),
    ("tunnel:\n  page_hostname: page\n", "tunnel.page_hostname"),
    ("ports:\n  page_dev: 7401\n", "ports"),
])
def test_bad_page_settings_are_refused_naming_the_key(tmp_path, text, key):
    with pytest.raises(settings.SettingsError, match=key.replace(".", r"\.")):
        settings.load(user_file(tmp_path, text))


def test_the_push_contact_is_unset_by_default_and_given_to_compose(tmp_path, monkeypatch):
    from pda import push_services

    assert settings.load(settings.EXAMPLE_FILE).compose_env()["PDA_PUSH_CONTACT"] == ""
    # example.org stands for a domain of the user's here: no test names a domain someone may own.
    monkeypatch.setattr(push_services, "NOT_REAL", tuple(d for d in push_services.NOT_REAL if d != "example.org"))
    s = settings.load(user_file(tmp_path, "push:\n  contact: https://push.example.org\n"))
    assert s.compose_env()["PDA_PUSH_CONTACT"] == "https://push.example.org"


@pytest.mark.parametrize("value", ["mailto:me@localhost", "mailto:me@example.com", "https://localhost",
                                   "https://push.example.org/contact", "someone", "42"])
def test_a_push_contact_the_push_services_would_refuse_is_refused(tmp_path, value):
    with pytest.raises(settings.SettingsError, match=r"push\.contact"):
        settings.load(user_file(tmp_path, f"push:\n  contact: '{value}'\n"))


def test_the_services_are_handed_the_settings_without_a_password(tmp_path):
    """DR-32: the gateway and sources-real mount the settings; never the superuser's password or a
    role's (each service gets its own role's in its environment alone)."""
    path = user_file(tmp_path, "store:\n  password: my-own-superuser-pw\n  database: mine\n  roles:\n"
                               "    page: {user: my_page, password: my-own-page-pw}\n"
                               "    gateway: {password: my-own-gateway-pw}\n"
                               "    sources: {password: my-own-sources-pw}\n"
                               "    page_dev: {password: my-own-page-dev-pw}\n"
                               "callers:\n  scout:\n    mail: {level: basics}\n")
    s = settings.load(path)
    text = settings.service_settings_text(s)
    for secret in ("my-own-superuser-pw", "my-own-page-pw", "my-own-gateway-pw", "password:"):
        assert secret not in text
    (tmp_path / "handed").mkdir()
    handed = settings.load(user_file(tmp_path / "handed", text))
    assert handed.get("store.database") == "mine" and handed.get("store.roles.page.user") == "my_page"
    assert handed.start_level("scout", "mail")["level"] == "basics"
    assert s.file_for_compose() == "./services.local.yaml"
    assert settings.load(settings.EXAMPLE_FILE).file_for_compose() == "../settings.example.yaml"
    env = s.compose_env()
    assert env["PDA_STORE_PAGE_USER"] == "my_page" and env["PDA_STORE_PAGE_PASSWORD"] == "my-own-page-pw"
    assert env["PDA_STORE_SOURCES_USER"] == "ark_sources"


def test_a_store_password_of_your_own_refuses_the_example_role_passwords(tmp_path):
    """Changing the store's password alone used to leave every role at the example's, which any
    clone knows: now each role left at its example password is refused by name."""
    for role in ("sources", "page", "gateway", "page_dev"):
        word = role.replace("_", "-")
        kept = OWN_ROLES.replace(f"password: my-own-{word}-1", f"password: ark-{word}-demo-only")
        assert kept != OWN_ROLES
        with pytest.raises(settings.SettingsError, match=f"store[.]roles[.]{role}[.]password is still the example"):
            settings.load(user_file(tmp_path, "store:\n  password: my-own-password-1\n" + kept))
    settings.load(user_file(tmp_path, "store:\n  password: my-own-password-1\n" + OWN_ROLES))


def test_the_example_passwords_serve_the_made_up_life_alone(tmp_path):
    example = settings.load(settings.EXAMPLE_FILE)
    assert (example.get("gateway.mode"), example.get("page.mode")) == ("demo", "demo"), "a fresh clone: the made-up life"
    assert settings.demo_password_problem(example) is None
    # No file of the user's is no exemption: the example's own values set to serve your own store.
    example.data["gateway"]["mode"] = "own"
    assert "gateway.mode" in settings.demo_password_problem(example)
    own = settings.load(user_file(tmp_path, "page:\n  owner_login: someone@example.org\n  mode: own\n"))
    problem = settings.demo_password_problem(own)
    assert problem and "store.password" in problem and "store.roles.page.password" in problem
    assert "while page.mode serve your own data" in problem
    assert settings.demo_password_problem(settings.load(user_file(tmp_path, DEMO_MODES))) is None
    real = DEMO_MODES + "sources:\n  calendars:\n    - {calendar: home, file: /data/home.ics}\n"
    assert "your own accounts" in settings.demo_password_problem(settings.load(user_file(tmp_path, real)))
    mine = settings.load(user_file(tmp_path, "store:\n  password: my-own-password-1\n" + OWN_ROLES + OWN_MODES))
    assert settings.demo_password_problem(mine) is None


def test_demo_only_says_whether_the_settings_serve_the_made_up_life_alone(tmp_path, monkeypatch, capsys):
    """scripts/demo.sh --down --wipe asks this before removing any volume (Part L's fix round)."""
    real = DEMO_MODES + "sources:\n  calendars:\n    - {calendar: home, file: /data/home.ics}\n"
    for text, own in (("version: 1\n", []), (DEMO_MODES, []), ("gateway:\n  mode: own\n", ["gateway.mode"]),
                      (OWN_MODES, ["gateway.mode", "page.mode"]), (real, ["sources (your own accounts)"])):
        path = user_file(tmp_path, text)
        assert settings.own_data(settings.load(path)) == own, text
        monkeypatch.setenv(settings.PATH_VARIABLE, str(path))
        assert settings.main(["demo-only"]) == (1 if own else 0), text
    out = capsys.readouterr()
    assert "the made-up life alone" in out.out and "holds your own data" in out.err
    monkeypatch.setenv(settings.PATH_VARIABLE, str(user_file(tmp_path, "gateway:\n  mode: mine\n")))
    assert settings.main(["demo-only"]) == 2, "settings that cannot be read are no yes"


def test_the_example_passwords_swapped_between_roles_are_still_the_examples(tmp_path):
    swapped = ("store:\n  password: my-own-store-pass-1\n  roles:\n"
               "    sources: {password: ark-page-demo-only}\n    page: {password: ark-gateway-demo-only}\n"
               "    gateway: {password: ark-page-dev-demo-only}\n    page_dev: {password: ark-sources-demo-only}\n")
    with pytest.raises(settings.SettingsError, match="still the example"):
        settings.load(user_file(tmp_path, swapped))
    one = ("store:\n  password: ark-gateway-demo-only\n  roles:\n    gateway: {password: ark-demo-only}\n"
           + OWN_MODES)
    problem = settings.demo_password_problem(settings.load(user_file(tmp_path, one)))
    assert "store.password" in problem and "store.roles.gateway.password" in problem
    assert settings.example_passwords() == {"ark-demo-only", "ark-sources-demo-only", "ark-page-demo-only",
                                            "ark-gateway-demo-only", "ark-page-dev-demo-only"}


def test_a_service_refuses_your_own_store_with_an_example_password(monkeypatch):
    from store import db

    class Conn:
        def __init__(self, tests):
            self.tests = tests

        def execute(self, sql, args):
            assert args == (db.TESTS_SETTING,)
            return type("R", (), {"fetchone": lambda _: ("on" if self.tests else None,)})()

    example = settings.load(settings.EXAMPLE_FILE)
    monkeypatch.setenv(db.HOST_VARIABLE, "store")
    for password in sorted(settings.example_passwords()):
        monkeypatch.setenv("PDA_STORE_PASSWORD", password)
        refusal = db.own_store_refusal(Conn(False), example, "gateway")
        assert refusal.startswith("gateway: refused:") and "demo" in refusal and password not in refusal
        assert db.own_store_refusal(Conn(True), example, "gateway") is None, "the tests' own project"
    monkeypatch.setenv("PDA_STORE_PASSWORD", "my-own-gateway-1")
    assert db.own_store_refusal(Conn(False), example, "gateway") is None


def test_a_service_refuses_a_mounted_file_holding_a_password(tmp_path, monkeypatch):
    monkeypatch.setenv(settings.SERVICE_VARIABLE, "1")
    with pytest.raises(settings.SettingsError, match="holds a password"):
        settings.load(user_file(tmp_path, "store:\n  password: my-own-password-1\n" + OWN_ROLES))
    with pytest.raises(settings.SettingsError, match="holds a password"):
        settings.load(user_file(tmp_path, "store:\n  roles:\n    page: {password: my-own-page-1}\n"))
    assert settings.load(user_file(tmp_path, "store:\n  database: mine\n")).get("store.database") == "mine"
    assert settings.load(settings.EXAMPLE_FILE).source == settings.EXAMPLE_FILE.name   # the demo's own values
    monkeypatch.delenv(settings.SERVICE_VARIABLE)
    settings.load(user_file(tmp_path, "store:\n  password: my-own-password-1\n" + OWN_ROLES))


@pytest.mark.parametrize("out, code, refused", [
    ("2.24.3\n", 0, True), ("2.24.4\n", 0, False), ("v2.30.1-desktop.1\n", 0, False), ("5.6.1\n", 0, False),
    ("1.29.2\n", 0, True), ("", 1, False), ("not a version", 0, False),
])
def test_an_old_docker_compose_is_refused(out, code, refused):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args, code, stdout=out, stderr="")
    assert (settings.compose_problem(run) is not None) is refused


def test_no_docker_compose_to_ask_is_no_refusal():
    def run(*args, **kwargs):
        raise FileNotFoundError("docker")
    assert settings.compose_problem(run) is None


def test_the_assistants_model_and_its_reserved_caller(tmp_path):
    example = settings.load(settings.EXAMPLE_FILE)
    assert example.get("assistant.model") == "qwen3.5:9b"
    assert example.compose_env()["PDA_ASSISTANT_MODEL"] == "qwen3.5:9b"
    assert settings.load(user_file(tmp_path, "assistant:\n  model: llama3.3:70b-instruct\n")).get(
        "assistant.model") == "llama3.3:70b-instruct"
    for bad in ("Qwen 9B", "qwen;rm", "", "a:b:c"):
        with pytest.raises(settings.SettingsError, match=r"assistant\.model"):
            settings.load(user_file(tmp_path, f"assistant:\n  model: '{bad}'\n"))
    with pytest.raises(settings.SettingsError, match=r"callers\.assistant"):
        settings.load(user_file(tmp_path, "callers:\n  assistant:\n    mail: {level: full}\n"))


def test_where_the_overrides_are_about_to_be_used_a_compose_that_cannot_be_asked_is_said(monkeypatch, capsys,
                                                                                         tmp_path):
    def missing(*args, **kwargs):
        raise FileNotFoundError("docker")

    assert settings.compose_problem(missing, unread=settings.COMPOSE_UNREAD) == settings.COMPOSE_UNREAD
    asked = []
    real = settings.compose_problem

    def counted(run=missing, **kwargs):
        asked.append(kwargs)
        return real(missing, **kwargs)

    monkeypatch.setattr(settings, "compose_problem", counted)
    monkeypatch.setenv(settings.PATH_VARIABLE, str(user_file(tmp_path, DEMO_MODES)))
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(settings, "SERVICE_SETTINGS_FILE", tmp_path / "services.local.yaml")
    for command in (["check"], ["env", "--write"]):
        assert settings.main(command) == 0, command
        assert "did not say its version" in capsys.readouterr().err, command
    assert len(asked) == 2 and (tmp_path / ".env").is_file()

    def old(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, stdout="2.20.0\n", stderr="")

    monkeypatch.setattr(settings, "compose_problem", lambda run=old, **kwargs: real(old, **kwargs))
    (tmp_path / ".env").unlink()
    assert settings.main(["env", "--write"]) == 2 and not (tmp_path / ".env").exists()
    assert "older than 2.24.4" in capsys.readouterr().err


def test_the_connectors_trusted_proxies_are_none_by_default_and_reach_compose(tmp_path):
    """connector.trusted_proxies (stage I's sidecar): empty by default, so no X-Forwarded-For is
    believed; addresses or networks go to the connector's container comma-separated."""
    assert settings.load(settings.EXAMPLE_FILE).compose_env()["PDA_CONNECTOR_TRUSTED_PROXIES"] == ""
    s = settings.load(user_file(tmp_path, "connector:\n  trusted_proxies: [172.30.0.5, 'fd00:1::/64']\n"))
    assert s.compose_env()["PDA_CONNECTOR_TRUSTED_PROXIES"] == "172.30.0.5,fd00:1::/64"


def test_the_store_network_subnets_and_their_env(tmp_path):
    """DR-63: the live project's `store` subnet and the tests' (a /28 each, the first address kept as
    the network's gateway), written to deploy/.env for the one and to the tests' environment for the
    other."""
    s = settings.load(settings.EXAMPLE_FILE)
    assert (s.get("store.subnet"), s.get("store.test_subnet")) == ("10.240.77.0/28", "10.240.77.16/28")
    live, test = s.compose_env(), s.compose_env(test=True)
    assert (live["PDA_STORE_SUBNET"], live["PDA_STORE_GATEWAY"]) == ("10.240.77.0/28", "10.240.77.1")
    assert (test["PDA_STORE_SUBNET"], test["PDA_STORE_GATEWAY"]) == ("10.240.77.16/28", "10.240.77.17")
    mine = settings.load(user_file(tmp_path, "store:\n  subnet: 10.231.40.0/27\n  test_subnet: 10.231.41.0/24\n"))
    assert mine.compose_env()["PDA_STORE_GATEWAY"] == "10.231.40.1"
    assert mine.compose_env(test=True)["PDA_STORE_SUBNET"] == "10.231.41.0/24"


@pytest.mark.parametrize("text,key", [
    ("store:\n  subnet: 10.240.76.0/28\n", "store.subnet"),                      # the action agent VM's switch
    ("action_agent:\n  subnet: 10.240.77.0/29\n", "store.subnet"),               # the same, the other way
    ("store:\n  test_subnet: 10.240.76.0/28\n", "store.test_subnet"),
    ("store:\n  subnet: 10.240.74.0/28\n", "store.subnet"),                      # the connector's network
    ("store:\n  test_subnet: 10.240.74.0/27\n", "store.test_subnet"),
    ("store:\n  test_subnet: 10.240.77.0/28\n", "store.test_subnet"),            # the live project's
    ("store:\n  subnet: 10.240.77.0/27\n", "store.test_subnet"),                 # holds the tests'
    ("store:\n  subnet: 192.168.1.0/24\n", "store.subnet"),                      # a home network
    ("store:\n  subnet: 172.21.112.0/20\n", "store.subnet"),                     # Docker's and Hyper-V's pools
    ("store:\n  test_subnet: 100.64.9.0/28\n", "store.test_subnet"),             # shared (a tailnet's)
    ("store:\n  subnet: 10.0.0.0/28\n", "store.subnet"),                         # a typical router's
    ("store:\n  subnet: 10.240.77.0/29\n", "store.subnet"),                      # too small for the services
    ("store:\n  subnet: 10.240.0.0/15\n", "store.subnet"),                       # too wide
    ("store:\n  subnet: 10.240.77.1/28\n", "store.subnet"),                      # not a network's own address
    ("store:\n  subnet: fd00:77::/64\n", "store.subnet"),                        # IPv6
    ("store:\n  subnet: 7\n", "store.subnet"),
    # The review of J3, L2: private to Python, not RFC 1918 (the rule the store's address is held to).
    ("store:\n  subnet: 127.0.0.0/28\n", "store.subnet"),                       # loopback
    ("store:\n  subnet: 169.254.0.0/28\n", "store.subnet"),                     # link-local
    ("store:\n  subnet: 0.0.0.0/28\n", "store.subnet"),                         # "this network"
    ("store:\n  test_subnet: 240.0.0.0/28\n", "store.test_subnet"),             # reserved
    ("store:\n  subnet: 198.18.0.0/28\n", "store.subnet"),                      # benchmarking
    ("store:\n  test_subnet: 192.0.2.0/28\n", "store.test_subnet"),             # documentation
])
def test_a_store_subnet_that_collides_is_refused(tmp_path, text, key):
    with pytest.raises(settings.SettingsError, match=key.replace(".", r"\.")):
        settings.load(user_file(tmp_path, text))


def test_the_compose_projects_are_read_and_checked_apart_from_the_rest(tmp_path, monkeypatch):
    """The runners' own read (round 1 review, infrastructure M2): the compose rules alone, so another
    key's problem does not hide them, and a file that cannot be used is refused, never the example's."""
    monkeypatch.delenv(settings.PATH_VARIABLE, raising=False)
    assert settings.compose_projects(settings.EXAMPLE_FILE) == ("ark-demo", "ark-test")
    other = user_file(tmp_path, "compose:\n  project: my-ark\n  test_project: my-ark-tests\nports:\n  store_dev: 80\n")
    assert settings.compose_projects(other) == ("my-ark", "my-ark-tests")
    assert settings.test_project(other) == "my-ark-tests"
    for text in ("compose:\n  project: ark-test\n  test_project: pda-tests\n",
                 "compose:\n  project: ark-test\n", "compose: [pda]\n", "compose:\n  other: x\n", "[unclosed\n"):
        with pytest.raises(settings.SettingsError):
            settings.test_project(user_file(tmp_path, text))
    with pytest.raises(settings.SettingsError):
        settings.test_project(tmp_path / "missing.yaml")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(user_file(tmp_path, "compose:\n  project: ark-test\n")))
    with pytest.raises(settings.SettingsError):
        settings.test_project()


def test_the_projects_command_prints_both_or_refuses(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != settings.PATH_VARIABLE}
    run = lambda path: subprocess.run([sys.executable, "-m", "pda.settings", "projects"], cwd=REPO,  # noqa: E731
                                      capture_output=True, text=True, timeout=60,
                                      env={**env, settings.PATH_VARIABLE: str(path)})
    done = run(user_file(tmp_path, "compose:\n  project: my-ark\n  test_project: my-ark-tests\n"))
    assert done.returncode == 0 and done.stdout.splitlines() == ["project=my-ark", "test_project=my-ark-tests"]
    done = run(user_file(tmp_path, "compose:\n  project: ark-test\n  test_project: pda-tests\n"))
    assert done.returncode == 2 and done.stdout == "" and "compose.project" in done.stderr


def _quality(tmp_path, cards: Path, private: Path | str) -> Path:
    text = f"quality:\n  cards_dir: '{Path(cards).as_posix()}'\n  private_dir: '{Path(private).as_posix() if private else ''}'\n"
    return user_file(tmp_path, text)


def test_the_cards_folder_is_apart_from_the_private_folder(tmp_path):
    """The review's L2: quality.cards_dir (mounted into the page) is never quality.private_dir, inside it or
    holding it: nothing of the held-back half may reach the page's mount."""
    private = tmp_path / "private"
    for cards in (private, private / "cards", tmp_path):
        with pytest.raises(settings.SettingsError, match="quality.cards_dir.*apart from quality.private_dir"):
            settings.load(_quality(tmp_path, cards, private))
    found = settings.load(_quality(tmp_path, tmp_path / "cards", private))
    assert found.cards_folder() == tmp_path / "cards"
    # Empty: the default private folder, in the home folder
    home = settings.quality_folder(str(settings.QUALITY_PRIVATE_DEFAULT))
    with pytest.raises(settings.SettingsError, match="apart from"):
        settings.load(_quality(tmp_path, home / "cards", ""))
    # Relative: from the checkout's root, as compose reads it from deploy/
    assert settings.load(settings.EXAMPLE_FILE).cards_folder() == settings.REPO / "build" / "model-quality"
    from quality import split

    assert settings.QUALITY_PRIVATE_DEFAULT == split.DEFAULT_PRIVATE


def test_env_write_makes_the_cards_folder_as_its_own(monkeypatch, tmp_path, capsys):
    """The review's L2: `env --write` makes a missing cards' folder, as the user who runs it (Docker would make a
    bind mount's missing source as root on Linux); one that cannot be made is said, never fatal."""
    monkeypatch.setattr(settings, "compose_problem", lambda *args, **kwargs: None)
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(settings, "SERVICE_SETTINGS_FILE", tmp_path / "services.local.yaml")
    cards = tmp_path / "made" / "cards"
    monkeypatch.setenv(settings.PATH_VARIABLE, str(_quality(tmp_path, cards, tmp_path / "private")))
    assert settings.main(["env", "--write"]) == 0 and cards.is_dir()
    assert f"PDA_QUALITY_DIR={cards.as_posix()}" in (tmp_path / ".env").read_text(encoding="utf-8")
    capsys.readouterr()
    (tmp_path / "file").write_text("x", encoding="utf-8")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(_quality(tmp_path, tmp_path / "file" / "cards", tmp_path / "p")))
    assert settings.main(["env", "--write"]) == 0
    assert "the cards' folder (quality.cards_dir) could not be made" in capsys.readouterr().err



# --- round 10: quality.cards_dir can never hold the stack's secrets -------------------------------------------------

# Every value the three reviewers tried (attacker, infrastructure, privacy), and a few of the same kinds
REFUSED_CARDS_DIRS = [
    (".", "repository's root"), ("./", "repository's root"), ("..", "repository's root"), ("../..", "repository's root"),
    ("deploy", "under the repository's build/"), ("./deploy", "under the repository's build/"),
    ("secrets", "under the repository's build/"), ("./secrets", "under the repository's build/"),
    ("store", "under the repository's build/"), ("./quality", "under the repository's build/"),
    ("./build", "under the repository's build/"),
    ("~", "quality.cards_dir"), ("~/.ssh", "hidden folder"), ("~/.docker/x", "hidden folder"),
    ("/etc", "system folder"), ("/var/run", "system folder"), ("/run/x", "system folder"),
    ("/var/run/docker.sock", "never a device"), ("//./pipe/docker_engine", "never a device"),
    ("\\\\.\\pipe\\docker_engine", "backslash"),
    ("./build #x", "#"), ("build/x #comment", "#"), ("./build/'x'", "quote"), ("./build/`x`", "quote"),
    (" ./build/x", "space at either end"), ("./build/x ", "space at either end"), ("./a:/etc", "no :"),
]


def _cards(tmp_path, value: str) -> Path:
    import yaml

    return user_file(tmp_path, yaml.safe_dump({"quality": {"cards_dir": value}}))


@pytest.mark.parametrize("value, words", REFUSED_CARDS_DIRS, ids=[v for v, _ in REFUSED_CARDS_DIRS])
def test_r10_a_cards_dir_that_could_hold_the_stacks_secrets_is_refused(tmp_path, value, words):
    with pytest.raises(settings.SettingsError, match="quality.cards_dir") as caught:
        settings.load(_cards(tmp_path, value))
    assert words in str(caught.value), str(caught.value)


def test_r10_a_cards_dir_that_holds_the_home_folder_or_is_no_folder_is_refused(tmp_path):
    home = Path.home()
    for value in (home.as_posix(), home.parent.as_posix(), Path(home.anchor).as_posix()):
        with pytest.raises(settings.SettingsError, match="quality.cards_dir"):
            settings.load(_cards(tmp_path, value))
    (tmp_path / "a-file").write_text("x", encoding="utf-8")
    with pytest.raises(settings.SettingsError, match="exists and is not a folder"):
        settings.load(_cards(tmp_path, (tmp_path / "a-file").as_posix()))
    with pytest.raises(settings.SettingsError, match="quality.cards_dir"):
        settings.load(_cards(tmp_path, "./build/x\nPDA_STORE_PASSWORD=x"))        # a newline: never printable


@pytest.mark.parametrize("value", ["./build/model-quality", "build/model-quality", "./build/cards/x"])
def test_r10_the_default_and_folders_under_build_are_accepted(tmp_path, value):
    found = settings.load(_cards(tmp_path, value))
    assert found.cards_folder().is_relative_to(settings.REPO / "build")
    assert "#" not in found.compose_env()["PDA_QUALITY_DIR"]


def test_r10_a_folder_outside_the_repository_and_the_home_folders_secrets_is_accepted(tmp_path):
    """A folder of its own outside every checkout (the release copy's case: docs/model-quality.md), and one in
    the home folder that is not hidden (a folder of its own in ~/Documents: the page reads cards/, canary/ and
    history.jsonl alone, never following a link). ~/Documents itself is refused since round 12."""
    assert settings.load(_cards(tmp_path, (tmp_path / "cards").as_posix())).cards_folder() == tmp_path / "cards"
    assert settings.cards_dir_problem("~/Documents/ark-quality") is None
    assert settings.cards_dir_problem("~/ark-quality") is None


def test_r10_a_cards_dir_is_checked_where_its_links_lead(tmp_path):
    repo, home = tmp_path / "repo", tmp_path / "home"
    (repo / "secrets").mkdir(parents=True)
    home.mkdir()
    link = tmp_path / "cards"
    try:
        os.symlink(repo / "secrets", link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this account cannot make a symbolic link")
    assert "under the repository's build/" in settings.cards_dir_problem(link.as_posix(), repo=repo, home=home)



def test_r10_the_pages_folder_is_what_compose_mounts_and_is_made_as_the_user(tmp_path, monkeypatch):
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    assert settings.page_mount(deploy=deploy, environ={}) == tmp_path / "build" / "model-quality"   # compose's default
    (deploy / ".env").write_text("PDA_STORE_PASSWORD=x\nPDA_QUALITY_DIR=../build/cards\n", encoding="utf-8")
    assert settings.page_mount(deploy=deploy, environ={}) == tmp_path / "build" / "cards"
    own = tmp_path / "elsewhere"
    assert settings.page_mount(deploy=deploy, environ={"PDA_QUALITY_DIR": own.as_posix()}) == own   # compose prefers it
    night = tmp_path / "night.env"
    night.write_text("PDA_QUALITY_LIFE_DIR=x\n", encoding="utf-8")
    assert settings.page_mount(night, environ={}, deploy=deploy) == tmp_path / "build" / "model-quality"
    assert settings.page_mount_made(deploy=deploy, environ={}) is None
    assert (tmp_path / "build" / "cards").is_dir()
    (tmp_path / "a-file").write_text("x", encoding="utf-8")
    assert "could not be made" in settings.page_mount_made(deploy=deploy,
                                                           environ={"PDA_QUALITY_DIR": (tmp_path / "a-file" / "x").as_posix()})
    monkeypatch.setattr(settings, "REPO", tmp_path)
    monkeypatch.delenv("PDA_QUALITY_DIR", raising=False)
    (deploy / ".env").unlink()
    assert settings.main(["page-folder", "--env-file", str(night)]) == 0
    assert (tmp_path / "build" / "model-quality").is_dir()


# --- round 11: quality.cards_dir refuses another checkout, Windows' system folders, /var/lib, /mnt, /c/... --------

ROUND_11_SYSTEM = ["C:/Windows/System32", "C:/Windows", "c:/windows/temp", "C:/Program Files/x", "C:/Program Files (x86)/y",
                   "C:/ProgramData/x", "C:/ProgramData/DockerDesktop", "C:/ProgramData/Docker",
                   "C:/Users/someone/AppData/Roaming", "C:/Users/someone/AppData/Roaming/Claude",
                   "C:/Users/someone/AppData/Local/Docker", "/var/lib/tailscale", "/var/lib/postgresql",
                   "/var/lib/containerd", "/var/lib/docker/volumes", "/var/snap/docker", "/mnt/c", "/mnt/wsl",
                   "/mnt/host/c/repo/secrets", "/mnt/c/Users"]


@pytest.mark.parametrize("value", ROUND_11_SYSTEM)
def test_r11_windows_system_folders_var_lib_var_snap_and_mnt_are_refused(tmp_path, value):
    assert settings.cards_dir_problem(value, windows=False) == "must not be a system folder", value
    with pytest.raises(settings.SettingsError, match="system folder"):
        settings.load(_cards(tmp_path, value))


@pytest.mark.skipif(os.name != "nt", reason="the home folder's AppData is Windows'")
def test_r11_the_home_folders_appdata_is_refused():
    assert settings.cards_dir_problem("~/AppData/Roaming/Claude") == "must not be a system folder"


@pytest.mark.parametrize("value", ["/c/repo/secrets", "/c", "/C/srv/cards", "/d/ark-quality"])
def test_r11_a_drive_written_as_a_folder_is_refused_on_windows(value):
    assert "never /c/..." in settings.cards_dir_problem(value, windows=True)


@pytest.mark.parametrize("value", ["~root", "~root/x", "~nosuchuser", "~user/x"])
def test_r11_another_users_home_is_a_settings_error_never_a_traceback(tmp_path, value):
    assert "another user's home" in settings.cards_dir_problem(value)
    with pytest.raises(settings.SettingsError, match="another user's home"):
        settings.load(_cards(tmp_path, value))
    import yaml

    with pytest.raises(settings.SettingsError, match="quality.private_dir"):
        settings.load(user_file(tmp_path, yaml.safe_dump({"quality": {"private_dir": value}})))


def _two_checkouts(tmp_path) -> tuple[Path, Path, Path]:
    """A development checkout with a worktree inside it, its release copy beside it, and a home folder: the
    files each is known by (made up, and empty)."""
    base = tmp_path / "drive"
    dev, live, home = base / "Ark", base / "Ark-live", tmp_path / "home"
    for folder in (dev, live, dev / ".claude" / "worktrees" / "mine", dev / ".claude" / "worktrees" / "other"):
        (folder / "pda").mkdir(parents=True)
        (folder / "pda" / "settings.py").write_text("", encoding="utf-8")
        (folder / "build").mkdir()
    for folder in (dev, live):
        (folder / "secrets").mkdir()
        (folder / "deploy").mkdir()
    home.mkdir()
    return base, dev / ".claude" / "worktrees" / "mine", home


def test_r11_another_checkout_or_the_release_copy_is_refused_held_or_inside(tmp_path, monkeypatch):
    """Round 11 (crypto-auth, attacker, infrastructure and privacy Lows): `cards_dir` refused this checkout's
    folders alone, so another checkout's or the release copy's secrets/, deploy/ or root were accepted."""
    base, repo, home = _two_checkouts(tmp_path)
    monkeypatch.setattr(settings, "REPO", repo)                 # a relative value is read from the checkout
    words = "another Ark checkout or a release copy"
    refused = [base / "Ark-live", base / "Ark-live" / "secrets", base / "Ark-live" / "deploy",
               base / "Ark-live" / "build" / "model-quality",            # another checkout's build/ too
               base / "Ark" / "secrets", base / "Ark" / "deploy",          # a worktree's view of its main checkout
               base / "Ark" / ".claude" / "worktrees" / "other" / "secrets", base / "Ark" / "build" / "x"]
    for path in refused:
        assert words in (settings.cards_dir_problem(path.as_posix(), repo=repo, home=home) or ""), path
    for value in ("../other/secrets", "../../../../Ark-live/secrets", "../../../../Ark-live"):
        assert words in (settings.cards_dir_problem(value, repo=repo, home=home) or ""), value
    holder = tmp_path / "projects"
    (holder / "src").mkdir(parents=True)
    (holder / "src" / "copy").mkdir()
    (holder / "src" / "copy" / "deploy").mkdir()
    (holder / "src" / "copy" / "deploy" / "compose.yaml").write_text("", encoding="utf-8")
    (holder / "src" / "copy" / "secrets").mkdir()
    assert words in settings.cards_dir_problem(holder.as_posix(), repo=repo, home=home)   # a copy two folders down
    assert words in settings.cards_dir_problem(base.as_posix(), repo=repo, home=home) or \
        "holding it" in settings.cards_dir_problem(base.as_posix(), repo=repo, home=home)
    assert settings.cards_dir_problem((repo / "build" / "model-quality").as_posix(), repo=repo, home=home) is None
    assert settings.cards_dir_problem((tmp_path / "cards").as_posix(), repo=repo, home=home) is None


def test_r11_a_release_copy_pda_release_finds_is_refused_by_its_place(tmp_path, monkeypatch):
    base, repo, home = _two_checkouts(tmp_path)
    copy = tmp_path / "elsewhere" / "live"
    (copy / "build").mkdir(parents=True)                      # no file it is known by: found by pda.release alone
    monkeypatch.setenv("PDA_RELEASE_DIR", copy.as_posix())
    assert "release copy" in settings.cards_dir_problem((copy / "build" / "cards").as_posix(), repo=repo, home=home)
    assert "release copy" in settings.cards_dir_problem((tmp_path / "elsewhere").as_posix(), repo=repo, home=home)


def test_r11_deploy_env_gets_the_resolved_folder_never_the_value_typed(tmp_path):
    (tmp_path / "a").mkdir()
    found = settings.load(_cards(tmp_path, (tmp_path / "a" / ".." / "cards").as_posix()))
    assert found.compose_env()["PDA_QUALITY_DIR"] == Path(os.path.realpath(tmp_path / "cards")).as_posix()
    # A folder in this checkout is written relative to deploy/, as compose's own default (the example settings
    # give the compose defaults: store/tests/test_compose.py); it is still the resolved folder.
    example = settings.load(settings.EXAMPLE_FILE).compose_env()["PDA_QUALITY_DIR"]
    assert example == "../build/model-quality"
    inside = settings.load(_cards(tmp_path, "./build/../build/model-quality")).compose_env()["PDA_QUALITY_DIR"]
    assert inside == "../build/model-quality" and "\\" not in inside


@pytest.mark.skipif(os.name != "nt", reason="a drive's path is Windows'")
def test_r11_a_checkouts_own_build_is_accepted_wherever_the_checkout_lies():
    """A copy of the checkout in a temporary folder (AppData on Windows) keeps its default cards folder: the
    system folders are refused outside the checkout's own build/ alone."""
    repo = Path("C:/Users/someone/AppData/Local/Temp/ark-live")
    assert settings.cards_dir_problem((repo / "build" / "model-quality").as_posix(), repo=repo,
                                      home=Path("C:/Users/someone"), windows=True) is None
    assert settings.cards_dir_problem((repo.parent / "cards").as_posix(), repo=repo, home=Path("C:/Users/someone"),
                                      windows=True) == "must not be a system folder"


# --- round 12: the cards folder in the containers, its resolved path, personal and root folders -------------------

def _as_a_linux_container(monkeypatch, service: bool):
    """pda.settings as the gateway's or sources-real's Linux container runs it: REPO /src, POSIX paths, the
    service flag compose sets (or not, standing for a host-side reader on Linux)."""
    import pathlib
    import posixpath
    import types

    class P(pathlib.PurePosixPath):
        def expanduser(self):
            return self

        def exists(self):
            return False

        def is_dir(self):
            return False

        def is_file(self):
            return False

        def iterdir(self):
            raise FileNotFoundError(str(self))

        @classmethod
        def home(cls):
            return cls("/root")

    environ = {settings.SERVICE_VARIABLE: "1"} if service else {}
    monkeypatch.setattr(settings, "Path", P)
    monkeypatch.setattr(settings, "os", types.SimpleNamespace(
        path=types.SimpleNamespace(realpath=posixpath.normpath, abspath=posixpath.normpath, ismount=lambda p: False),
        name="posix", environ=environ))
    monkeypatch.setattr(settings, "REPO", P("/src"))
    monkeypatch.setattr(settings, "QUALITY_PRIVATE_DEFAULT", P("/root/.personal-data-ark/model-quality"))
    monkeypatch.setattr(settings, "_release_copies", lambda repo: [])


@pytest.mark.parametrize("value", ["D:/ark-quality", "C:/Users/me/ark-quality", "./build/model-quality",
                                   "/srv/ark-quality"])
def test_r12_a_service_in_its_container_never_refuses_the_hosts_cards_dir(monkeypatch, value):
    """Round 12's attacker MEDIUM: the documented Windows value (`D:/ark-quality`, docs/model-quality.md) read in
    the gateway's Linux container became /src/D:/ark-quality, inside the repository, so `gateway serve` and
    `sources run` stopped. A service (PDA_SETTINGS_SERVICE=1, set by compose) never judges the host's folder."""
    _as_a_linux_container(monkeypatch, service=True)
    settings.validate_quality({"private_dir": "", "cards_dir": value})


@pytest.mark.parametrize("value", ["D:/ark-quality", "C:/Users/me/ark-quality"])
def test_r12_the_host_side_still_judges_the_same_value(monkeypatch, value):
    """Without the service flag the same POSIX reader refuses as before: only the services skip the check, and
    the host side (`pda.settings env --write`, the night) still runs it whole."""
    _as_a_linux_container(monkeypatch, service=False)
    with pytest.raises(settings.SettingsError, match="quality.cards_dir"):
        settings.validate_quality({"private_dir": "", "cards_dir": value})


def test_r12_deploy_env_is_judged_on_the_host_even_with_the_service_flag(tmp_path, monkeypatch):
    """The flag skips the check where the settings are read in a container; deploy/.env, written on the host,
    is refused whatever the flag says."""
    monkeypatch.setenv(settings.SERVICE_VARIABLE, "1")
    found = settings.load(_cards(tmp_path, (settings.REPO / "secrets").as_posix()))      # loads: a service's view
    with pytest.raises(settings.SettingsError, match="quality.cards_dir"):
        found.compose_env()
    monkeypatch.delenv(settings.SERVICE_VARIABLE)
    with pytest.raises(settings.SettingsError, match="quality.cards_dir"):
        settings.load(_cards(tmp_path, (settings.REPO / "secrets").as_posix()))


def _link(link: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("this account cannot make a symbolic link")
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


@pytest.mark.parametrize("name", ["odd #x", "cost$HOME", "o'brien", "x${PDA_STORE_PASSWORD}y", "end "])
def test_r12_the_resolved_folder_is_checked_as_the_typed_value_is(tmp_path, name):
    """Round 12's attacker LOW 1 and infrastructure LOW 2: a link to a folder named `odd #x` passed, and its
    resolved name went into deploy/.env, which compose cuts at ` #` (or interpolates `$`)."""
    if name.endswith(" ") and os.name == "nt":
        pytest.skip("Windows strips a folder name's end space")
    _link(tmp_path / "link", tmp_path / name)
    # an end space is at the end of the resolved path only when the link itself is the folder
    value = (tmp_path / "link" / ("" if name.endswith(" ") else "cards")).as_posix().rstrip("/")
    assert "resolves" in (settings.cards_dir_problem(value) or ""), value
    with pytest.raises(settings.SettingsError, match="resolves"):
        settings.load(_cards(tmp_path, value))
    with pytest.raises(settings.SettingsError, match="resolves"):
        settings._compose_path(value)


def test_r12_a_network_path_or_an_unprintable_one_is_refused_where_it_is_written():
    assert "network path" in settings._written_problem("//server/share/cards")
    assert "network path" in settings._written_problem("\\\\server\\share\\cards")
    assert "printable" in settings._written_problem("D:/ark\nPDA_STORE_PASSWORD=x")
    assert "no :" in settings._written_problem("D:/ark:/etc")
    assert settings._written_problem("D:/ark-quality") is None
    assert settings._written_problem("../build/model-quality") is None


ROUND_12_PERSONAL = ["/var/mail", "/var/mail/someone", "/var/spool", "/var/spool/mail", "/var/log", "/var/log/x",
                     "/var/backups"]


@pytest.mark.parametrize("value", ROUND_12_PERSONAL)
def test_r12_mail_spools_logs_and_backups_are_refused(tmp_path, value):
    assert settings.cards_dir_problem(value, windows=False) == "must not be a system folder", value
    with pytest.raises(settings.SettingsError, match="system folder"):
        settings.load(_cards(tmp_path, value))


_WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="a drive's path is a relative one off Windows")


@pytest.mark.parametrize("value", ["/home/someone", "/home/someone/cards", "/Users/someone/cards",
                                   *(pytest.param(v, marks=_WINDOWS_ONLY)
                                     for v in ("C:/Users/someone", "C:/Users/someone/cards", "c:/users/Public/x"))])
def test_r12_another_users_home_is_refused(tmp_path, value):
    home = tmp_path / "me"
    home.mkdir()
    assert "another user's home" in (settings.cards_dir_problem(value, home=home, windows=False) or ""), value


def test_r12_your_own_homes_folders_stay_but_documents_desktop_and_onedrive(tmp_path):
    home = tmp_path / "home" / "me"
    home.mkdir(parents=True)
    for name in ("Documents", "Desktop", "OneDrive", "onedrive - Example Org"):
        assert "Documents, Desktop or OneDrive" in settings.cards_dir_problem((home / name).as_posix(), home=home), name
    for name in ("ark-quality", "Documents/ark-quality", "projects/cards"):
        assert settings.cards_dir_problem((home / name).as_posix(), home=home) is None, name


def test_r12_a_drive_root_slash_or_a_mount_point_is_refused(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    mounted = tmp_path / "disk"
    mounted.mkdir()
    real = os.path.ismount
    monkeypatch.setattr(settings.os.path, "ismount", lambda p: Path(p) == mounted or real(p))
    assert "mount point" in settings.cards_dir_problem(mounted.as_posix(), home=home)
    assert settings.cards_dir_problem((mounted / "cards").as_posix(), home=home) is None
    for root in (Path(tmp_path.anchor).as_posix(), "Z:/" if os.name == "nt" else "/"):
        assert "root" in settings.cards_dir_problem(root, home=home), root
