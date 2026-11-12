"""The settings file: ports, paths, the tunnel, the callers' starting levels and the demo.

One file, `settings.yaml` at the repository's root (gitignored), over the committed example
values of `settings.example.yaml`: a key the user leaves out takes the example's value, an
unknown key or a bad value stops the start-up with a message naming the key. The environment
variable PDA_SETTINGS may name another file.

    python -m pda.settings check                  validate, and say which file was read
    python -m pda.settings env [--test]           the values the compose file reads, KEY=VALUE
    python -m pda.settings env --write            the same, into deploy/.env (gitignored)
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parent.parent
EXAMPLE_FILE = REPO / "settings.example.yaml"
USER_FILE = REPO / "settings.yaml"
ENV_FILE = REPO / "deploy" / ".env"
PATH_VARIABLE = "PDA_SETTINGS"

DOMAINS = ("mail", "calendar", "errands")
LEVELS = ("summary", "basics", "full")
BEYOND = ("ask", "never")
START = {"level": "summary", "beyond": "ask"}  # PDA-11: a caller not listed starts here
POSTGRES_PORT = 5432  # refused for every ports.* value: it is very likely another database's
RESERVED_DATABASES = ("postgres", "template0", "template1")

_PROJECT = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_HOST = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_CALLER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_PASSWORD = re.compile(r"^[A-Za-z0-9._~+=-]{8,128}$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")         # a mailbox's, calendar's or secret's short name
_IMAP_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$")
_FOLDER = re.compile(r"^[ -~]{1,200}$")                    # printable ASCII (no modified UTF-7 in v0.1)
_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+$")
_LOGIN = re.compile(r"^[^@\s,;<>\"']{1,200}@[^@\s,;<>\"']{1,200}$")  # a Tailscale login
PAGE_MODES = ("own", "demo")
PAGE_SERVICES = ("page",)  # the page server's compose service name, which its sidecar's must differ from
MAIL_KEYS = ("account", "host", "port", "username", "password_secret", "folders", "sent_folders",
             "addresses", "ca_file")
CALENDAR_KEYS = ("calendar", "url_secret", "file")


class SettingsError(ValueError):
    """A settings file that cannot be used; the message names the key."""


def _read(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SettingsError(f"settings: cannot read {path.name} ({type(exc).__name__})") from None
    except yaml.YAMLError as exc:
        raise SettingsError(f"settings: {path.name} is not valid YAML ({exc.__class__.__name__})") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise SettingsError(f"settings: {path.name} must be a mapping of keys")
    return data


def _merge(base: dict, over: dict, where: str = "") -> dict:
    """`over` on top of `base`, key by key; a key `base` does not have is an error, except
    under `callers`, where any caller id may be added."""
    out = dict(base)
    for key, value in over.items():
        name = f"{where}{key}"
        if where == "callers.":
            out[key] = value
        elif key not in base:
            raise SettingsError(f"settings: unknown key {name}")
        elif isinstance(base[key], dict) and key != "callers":
            if not isinstance(value, dict):
                raise SettingsError(f"settings: {name} must be a mapping")
            out[key] = _merge(base[key], value, name + ".")
        elif key == "callers":
            if value is None:
                value = {}
            if not isinstance(value, dict):
                raise SettingsError("settings: callers must be a mapping of caller ids")
            out[key] = _merge({}, value, "callers.")
        else:
            out[key] = value
    return out


def _need(cond: bool, key: str, why: str) -> None:
    if not cond:
        raise SettingsError(f"settings: {key} {why}")


def _validate(s: dict) -> None:
    _need(s.get("version") == 1, "version", "must be 1")
    c = s["compose"]
    for key in ("project", "test_project"):
        _need(isinstance(c[key], str) and bool(_PROJECT.match(c[key])), f"compose.{key}",
              "must be lower-case letters, digits, '-' or '_'")
    _need(c["project"] != c["test_project"], "compose.test_project", "must differ from compose.project")

    st = s["store"]
    for key in ("user", "database", "demo_database"):
        _need(isinstance(st[key], str) and bool(_IDENT.match(st[key])), f"store.{key}",
              "must be a lower-case identifier")
    for key in ("database", "demo_database"):
        _need(st[key] not in RESERVED_DATABASES, f"store.{key}", "must not be one of Postgres's own databases")
    # The made-up life replaces every row of the database it loads into: never the user's own.
    _need(st["database"] != st["demo_database"], "store.demo_database", "must differ from store.database")
    _need(isinstance(st["password"], str) and bool(_PASSWORD.match(st["password"])), "store.password",
          "must be 8 to 128 characters of letters, digits and ._~+=-")

    ports = s["ports"]
    for key, value in ports.items():
        _need(isinstance(value, int) and not isinstance(value, bool) and 1024 <= value <= 65535,
              f"ports.{key}", "must be a port number from 1024 to 65535")
        _need(value != POSTGRES_PORT, f"ports.{key}",
              f"must not be {POSTGRES_PORT}, the standard Postgres port: another database on this machine "
              "very likely uses it; pick a free one (the defaults are in 7400-7499)")
    _need(len(set(ports.values())) == len(ports), "ports", "must all differ")

    p = s["paths"]
    _need(p["names"] is None or (isinstance(p["names"], str) and p["names"].strip() != ""), "paths.names",
          "must be a path or null")
    _need(isinstance(p["demo_life"], str) and p["demo_life"].strip() != "", "paths.demo_life", "must be a path")

    t = s["tunnel"]
    for key in ("connector_hostname", "page_hostname"):
        _need(isinstance(t[key], str) and bool(_HOST.match(t[key])), f"tunnel.{key}",
              "must be a lower-case machine name")
    # Two sidecars with one machine name break the page (each would resolve the name to itself).
    _need(t["connector_hostname"] != t["page_hostname"], "tunnel.page_hostname",
          "must differ from tunnel.connector_hostname")
    # ... and the page's sidecar named like the page's server would reach itself, not the server.
    _need(t["page_hostname"] not in PAGE_SERVICES, "tunnel.page_hostname",
          f"must differ from the page server's own name ({', '.join(PAGE_SERVICES)})")

    pg = s["page"]
    owner = pg["owner_login"]
    _need(owner is None or (isinstance(owner, str) and bool(_LOGIN.match(owner))), "page.owner_login",
          "must be null or a Tailscale login (name@domain, one line)")
    _need(pg["mode"] in PAGE_MODES, "page.mode", f"must be one of {', '.join(PAGE_MODES)}")
    pg["today"] = _date_or_none(pg["today"], "page.today")

    for caller, domains in s["callers"].items():
        _need(isinstance(caller, str) and bool(_CALLER.match(caller)), f"callers.{caller}",
              "is not a caller id (lower-case letters, digits, '-' or '_', 32 at most)")
        _need(isinstance(domains, dict), f"callers.{caller}", "must be a mapping of domains")
        for domain, rule in domains.items():
            key = f"callers.{caller}.{domain}"
            _need(domain in DOMAINS, key, f"is not a domain ({', '.join(DOMAINS)})")
            _need(isinstance(rule, dict) and set(rule) <= {"level", "beyond"}, key,
                  "must hold only level and beyond")
            _need(rule.get("level", START["level"]) in LEVELS, f"{key}.level", f"must be one of {', '.join(LEVELS)}")
            _need(rule.get("beyond", START["beyond"]) in BEYOND, f"{key}.beyond", f"must be one of {', '.join(BEYOND)}")

    _validate_sources(s["sources"])

    d = s["demo"]
    _need(isinstance(d["seed"], int) and not isinstance(d["seed"], bool) and d["seed"] >= 0, "demo.seed",
          "must be a whole number, 0 or more")
    anchor = d["anchor"]
    if isinstance(anchor, str):
        try:
            anchor = dt.date.fromisoformat(anchor)
        except ValueError:
            raise SettingsError("settings: demo.anchor must be a date, YYYY-MM-DD") from None
    _need(isinstance(anchor, dt.date) and not isinstance(anchor, dt.datetime), "demo.anchor",
          "must be a date, YYYY-MM-DD")
    d["anchor"] = anchor
    _need(isinstance(d["account"], str) and bool(_HOST.match(d["account"])), "demo.account",
          "must be a short lower-case name")
    _need(_is_zone(d["timezone"]), "demo.timezone", "must be an IANA time zone name")


def _date_or_none(value, key: str):
    if isinstance(value, str):
        try:
            value = dt.date.fromisoformat(value)
        except ValueError:
            raise SettingsError(f"settings: {key} must be null or a date (YYYY-MM-DD)") from None
    _need(value is None or (isinstance(value, dt.date) and not isinstance(value, dt.datetime)), key,
          "must be null or a date (YYYY-MM-DD)")
    return value


def _is_zone(name) -> bool:
    if not isinstance(name, str) or not name or name.startswith(("/", "\\")) or ".." in name:
        return False
    import zoneinfo  # on Windows the zones come from the pinned tzdata package

    try:
        zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return False
    return True


def _whole(value, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _strings(value, pattern) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and pattern.match(v) for v in value)


def _validate_sources(src: dict) -> None:
    """The sources' keys, and each configured mailbox and calendar. Secrets are named, never given:
    the keys a mailbox or calendar may hold leave no place for a password or an address."""
    _need(_whole(src["interval_minutes"], 1, 24 * 60), "sources.interval_minutes", "must be 1 to 1440")
    _need(_is_zone(src["timezone"]), "sources.timezone", "must be an IANA time zone name")
    ref = src["reference_date"]
    if isinstance(ref, str) and ref != "today":
        try:
            ref = dt.date.fromisoformat(ref)
        except ValueError:
            raise SettingsError("settings: sources.reference_date must be null, a date (YYYY-MM-DD) or today") from None
    _need(ref is None or ref == "today" or (isinstance(ref, dt.date) and not isinstance(ref, dt.datetime)),
          "sources.reference_date", "must be null, a date (YYYY-MM-DD) or today")
    src["reference_date"] = ref
    for key in ("calendar_days_back", "calendar_days_ahead"):
        _need(_whole(src[key], 0, 3660), f"sources.{key}", "must be 0 to 3660")
    for key in ("secrets_file", "secrets_dir"):
        _need(src[key] is None or (isinstance(src[key], str) and src[key].strip() != ""), f"sources.{key}",
              "must be a path or null")
    _need(isinstance(src["mail"], list), "sources.mail", "must be a list of mailboxes")
    _need(isinstance(src["calendars"], list), "sources.calendars", "must be a list of calendars")
    seen: set[str] = set()
    for i, box in enumerate(src["mail"]):
        key = f"sources.mail[{i}]"
        _need(isinstance(box, dict), key, "must be a mapping")
        unknown = sorted(set(box) - set(MAIL_KEYS))
        _need(not unknown, key, f"has unknown keys {unknown} (a password goes in a secret, named by password_secret)")
        for need in ("account", "host", "username", "password_secret"):
            _need(need in box, key, f"needs {need}")
        _need(isinstance(box["account"], str) and bool(_NAME.match(box["account"])), f"{key}.account",
              "must be a short lower-case name")
        _need(box["account"] not in seen, f"{key}.account", "is used twice")
        seen.add(box["account"])
        _need(isinstance(box["host"], str) and bool(_IMAP_HOST.match(box["host"])), f"{key}.host",
              "must be a host name")
        _need(_whole(box.get("port", 993), 1, 65535), f"{key}.port", "must be a port number")
        _need(isinstance(box["username"], str) and 0 < len(box["username"]) <= 320
              and not any(ch in box["username"] for ch in "\r\n\x00"), f"{key}.username",
              "must be a user name on one line (no line break or NUL)")
        _need(isinstance(box["password_secret"], str) and bool(_NAME.match(box["password_secret"])),
              f"{key}.password_secret", "must name a secret (a short lower-case name)")
        folders = box.get("folders", ["INBOX"])
        _need(_strings(folders, _FOLDER) and folders != [] and len(set(folders)) == len(folders),
              f"{key}.folders", "must be a list of different folder names in plain ASCII")
        _need(_strings(box.get("sent_folders", []), _FOLDER) and set(box.get("sent_folders", [])) <= set(folders),
              f"{key}.sent_folders", "must be a list of folders among those read")
        _need(_strings(box.get("addresses", []), _ADDRESS), f"{key}.addresses", "must be a list of addresses")
        ca = box.get("ca_file")
        _need(ca is None or (isinstance(ca, str) and ca.strip() != ""), f"{key}.ca_file", "must be a path or null")
    for i, cal in enumerate(src["calendars"]):
        key = f"sources.calendars[{i}]"
        _need(isinstance(cal, dict), key, "must be a mapping")
        unknown = sorted(set(cal) - set(CALENDAR_KEYS))
        _need(not unknown, key, f"has unknown keys {unknown} (an address goes in a secret, named by url_secret)")
        _need(isinstance(cal.get("calendar"), str) and bool(_NAME.match(cal["calendar"])), f"{key}.calendar",
              "must be a short lower-case name")
        _need(cal["calendar"] not in seen, f"{key}.calendar", "is used twice (mailboxes and calendars share names)")
        seen.add(cal["calendar"])
        has_url, has_file = cal.get("url_secret") is not None, cal.get("file") is not None
        _need(has_url != has_file, key, "needs one of url_secret or file")
        if has_url:
            _need(isinstance(cal["url_secret"], str) and bool(_NAME.match(cal["url_secret"])),
                  f"{key}.url_secret", "must name a secret (a short lower-case name)")
        else:
            _need(isinstance(cal["file"], str) and cal["file"].strip() != "", f"{key}.file", "must be a path")


def _names():
    from pda import names  # the one module that names the display names file

    return names


@dataclass(frozen=True)
class Settings:
    data: dict
    source: str  # which file was read over the example: its name, or "the example values"

    def get(self, key: str) -> Any:
        """A value by its dotted key: `ports.store_dev`."""
        node: Any = self.data
        for part in key.split("."):
            node = node[part]
        return node

    def path(self, key: str) -> Path | None:
        """A `paths.*` value as an absolute path (relative ones are from the repository's root)."""
        value = self.data["paths"][key]
        if value is None:
            return None
        p = Path(value)
        return p if p.is_absolute() else REPO / p

    def start_level(self, caller: str, domain: str) -> dict:
        """The level and beyond a caller starts at in a domain (summary and ask unless set)."""
        rule = self.data["callers"].get(caller, {}).get(domain, {})
        return {"level": rule.get("level", START["level"]), "beyond": rule.get("beyond", START["beyond"])}

    def compose_env(self, test: bool = False) -> dict[str, str]:
        """The variables deploy/compose.yaml reads; `test` gives the tests' port."""
        st, d, pg = self.data["store"], self.data["demo"], self.data["page"]
        return {
            "PDA_PAGE_OWNER": pg["owner_login"] or "",
            "PDA_PAGE_MODE": pg["mode"],
            "PDA_PAGE_TODAY": pg["today"].isoformat() if pg["today"] else "",
            "PDA_PAGE_PORT": str(self.data["ports"]["page_dev"]),
            "PDA_PAGE_HOSTNAME": self.data["tunnel"]["page_hostname"],
            "PDA_NAMES_FILE": _names().file_for_compose(self),
            "PDA_STORE_USER": st["user"],
            "PDA_STORE_PASSWORD": st["password"],
            "PDA_STORE_DATABASE": st["database"],
            "PDA_DEMO_DATABASE": st["demo_database"],
            "PDA_STORE_PORT": str(self.data["ports"]["store_test" if test else "store_dev"]),
            "PDA_DEMO_SEED": str(d["seed"]),
            "PDA_DEMO_ANCHOR": d["anchor"].isoformat(),
            "PDA_DEMO_ACCOUNT": d["account"],
            "PDA_DEMO_TIMEZONE": d["timezone"],
            "PDA_SOURCES_INTERVAL": str(self.data["sources"]["interval_minutes"]),
        }


def load(path: str | os.PathLike | None = None) -> Settings:
    """The settings: `path`, else the file PDA_SETTINGS names, else settings.yaml if it exists,
    each over the example values; else the example values alone."""
    base = _read(EXAMPLE_FILE)
    chosen = path or os.environ.get(PATH_VARIABLE) or (USER_FILE if USER_FILE.is_file() else None)
    if chosen is None:
        merged, source = _merge(base, {}), "the example values"
    else:
        chosen = Path(chosen)
        if not chosen.is_file():
            raise SettingsError(f"settings: the settings file {chosen.name} does not exist")
        merged, source = _merge(base, _read(chosen)), chosen.name
    _validate(merged)
    return Settings(merged, source)


def env_text(settings: Settings, test: bool = False) -> str:
    lines = ["# Written by `python -m pda.settings env --write` from the settings file; edit that, not this."]
    lines += [f"{k}={v}" for k, v in settings.compose_env(test).items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pda.settings", description="The Ark's settings file.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate the settings file")
    env = sub.add_parser("env", help="print the values the compose file reads")
    env.add_argument("--test", action="store_true", help="the tests' port instead of the dev port")
    env.add_argument("--write", action="store_true", help="write them to deploy/.env")
    args = parser.parse_args(argv)
    try:
        settings = load()
    except SettingsError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.command == "check":
        print(f"settings: read {settings.source}; valid")
    elif args.write:
        ENV_FILE.write_text(env_text(settings, args.test), encoding="utf-8", newline="\n")
        print(f"settings: wrote deploy/.env from {settings.source}")
    else:
        sys.stdout.write(env_text(settings, args.test))
    return 0


if __name__ == "__main__":
    sys.exit(main())
