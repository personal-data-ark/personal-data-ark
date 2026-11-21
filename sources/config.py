"""What the sources read: the mailboxes and calendars the settings configure, or the demo's own.

A password or a calendar's address is never in the settings file: each is named there by a
secret, looked up here as a file in `sources.secrets_dir` (where Docker puts the secrets a
compose file names) and then as a key of `sources.secrets_file` (a YAML file kept out of git).
Nothing here prints or logs a secret's value; errors name the secret, never what it holds.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from pda.settings import REPO, Settings

# The demo's made-up mailbox on the fake IMAP server (sources/mail_imap/fake_server.py): its
# host name on the compose network, and its own made-up sign-in, which opens nothing real.
DEMO_IMAP_HOST = "fake-imap"
DEMO_IMAP_PORT = 993
DEMO_IMAP_USER = "demo"
DEMO_IMAP_PASSWORD = "made-up-mailbox"  # the fake server's own; not a credential of anything
DEMO_CA_FILE = "/demo-ca/ca.crt"        # the demo's own certificate authority (deploy/demo-certs.sh)
DEMO_ICS_FILE = "/life/calendar.ics"
DEMO_FOLDERS = ("INBOX", "Sent")


class SourceError(ValueError):
    """A source that cannot be read as configured; the message names no secret's value."""


@dataclass(frozen=True)
class MailAccount:
    account: str
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    folders: tuple[str, ...] = ("INBOX",)
    sent_folders: tuple[str, ...] = ()
    addresses: tuple[str, ...] = ()
    ca_file: str | None = None
    # Plaintext IMAP, allowed only to a loopback address. Never read from the settings file:
    # only the fake server's own tests set it, in code.
    insecure_for_tests: bool = False


@dataclass(frozen=True)
class CalendarSource:
    calendar: str
    file: Path | None = None
    url: str | None = field(default=None, repr=False)  # may carry a private token: never printed
    own_events: bool = False   # sources.calendars[].own_events: it holds only events the user made (DR-87)


@dataclass(frozen=True)
class Plan:
    """One run's sources, where they go, and the dates and zone they are read against."""
    mail: tuple[MailAccount, ...]
    calendars: tuple[CalendarSource, ...]
    timezone: str
    days_back: int
    days_ahead: int
    reference_date: dt.date | str | None  # a date, "today", or None (both: the run's own day, DR-245)
    loaded_at: dt.datetime | None         # the stamp for rows written; None: the time of the run
    demo: bool


def _secrets_file(settings: Settings) -> dict:
    name = settings.get("sources.secrets_file")
    if name is None:
        return {}
    path = Path(name) if Path(name).is_absolute() else REPO / name
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        raise SourceError("sources: cannot read the secrets file named by sources.secrets_file") from None
    if not isinstance(data, dict):
        raise SourceError("sources: the secrets file must be a mapping of name: value")
    return data


FORBIDDEN = ("\r", "\n", "\x00")  # never in a secret or a user name: they would end an IMAP command


def _checked(name: str, value: str) -> str:
    if any(ch in value for ch in FORBIDDEN):
        raise SourceError(f"sources: the secret {name!r} holds a line break or a NUL; it must be one line")
    return value


def secret(settings: Settings, name: str, _file_cache: dict | None = None) -> str:
    """The value of the secret `name`: the file `<secrets_dir>/<name>`, else the key in the secrets
    file. Leading and trailing blanks (a file's last line break) are taken off; a line break or
    NUL inside is refused, naming the secret, never its value."""
    folder = settings.get("sources.secrets_dir")
    if folder:
        path = Path(folder) / name
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return _checked(name, value)
    data = _file_cache if _file_cache is not None else _secrets_file(settings)
    value = data.get(name)
    if not isinstance(value, str) or not value.strip():
        raise SourceError(f"sources: the secret {name!r} is not set (a file in sources.secrets_dir, "
                          "or a key of sources.secrets_file)")
    return _checked(name, value.strip())


def configured(settings: Settings) -> tuple[tuple[MailAccount, ...], tuple[CalendarSource, ...]]:
    """The user's own mailboxes and calendars, secrets looked up."""
    boxes, cals = settings.get("sources.mail"), settings.get("sources.calendars")
    cache = _secrets_file(settings) if (boxes or cals) else {}
    for b in boxes:  # the settings refuse these too; a user name ends up inside an IMAP command
        if any(ch in b["username"] for ch in FORBIDDEN):
            raise SourceError(f"sources: the mailbox {b['account']!r} has a user name with a line break or a NUL")
    mail = tuple(MailAccount(
        account=b["account"], host=b["host"], port=b.get("port", 993), username=b["username"],
        password=secret(settings, b["password_secret"], cache), folders=tuple(b.get("folders", ["INBOX"])),
        sent_folders=tuple(b.get("sent_folders", [])), addresses=tuple(a.lower() for a in b.get("addresses", [])),
        ca_file=b.get("ca_file")) for b in boxes)
    calendars = []
    for c in cals:
        if c.get("url_secret"):
            url = secret(settings, c["url_secret"], cache)
            from sources.calendar_ics.pipeline import check_url

            try:
                check_url(url)
            except SourceError as exc:  # the words never repeat the address: it may carry a token
                raise SourceError(f"sources: the calendar {c['calendar']!r} (secret {c['url_secret']!r}): {exc}") from None
            calendars.append(CalendarSource(c["calendar"], url=url, own_events=c.get("own_events") is True))
        else:
            path = Path(c["file"])
            calendars.append(CalendarSource(c["calendar"], file=path if path.is_absolute() else REPO / path,
                                            own_events=c.get("own_events") is True))
    return mail, tuple(calendars)


def demo_sources(account: str, *, imap_host: str = DEMO_IMAP_HOST, imap_port: int = DEMO_IMAP_PORT,
                 ca_file: str | None = DEMO_CA_FILE, ics_file: str | Path = DEMO_ICS_FILE,
                 insecure_for_tests: bool = False) -> tuple[tuple[MailAccount, ...], tuple[CalendarSource, ...]]:
    """The made-up life's mailbox (on the fake IMAP server) and calendar (the generated file)."""
    box = MailAccount(account=account, host=imap_host, port=imap_port, username=DEMO_IMAP_USER,
                      password=DEMO_IMAP_PASSWORD, folders=DEMO_FOLDERS, sent_folders=("Sent",),
                      ca_file=ca_file, insecure_for_tests=insecure_for_tests)
    return (box,), (CalendarSource(account, file=Path(ics_file), own_events=True),)
