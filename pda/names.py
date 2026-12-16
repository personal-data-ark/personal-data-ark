"""Display names: what the user sees on screen, read from one file (docs/names.md).

This is the one module that reads the display names file. Every other part asks it:

    from pda import names
    shown = names.load()             # the user's names.yaml over the plain default
    shown["assistant.name"]          # 'Assistant' by default
    shown.caller("claude")           # a caller's display name, or its id
    shown.notification()             # the push text, its fields filled in

The rules, from docs/names.md: a key the theme leaves out falls back to the plain default, key
by key; an unknown key is reported (a warning naming it) and ignored; values are plain text, one
line (except the persona), at most 40 characters (12 for app.short_title, 1,000 for the
persona), with no markup; `{assistant}` and `{app}` are the only fields, and only in
notification.text; a bad file fails loudly, naming the key.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from pda.lazy_yaml import yaml

REPO = Path(__file__).resolve().parent.parent
DEFAULT_FILE = REPO / "names.example.yaml"   # the plain default, committed
THEME_FILE = REPO / "names.yaml"             # the user's own theme, gitignored

LINE, PERSONA, SHORT, NOTIFICATION = "line", "persona", "short", "notification"
# Every key a names file may hold, and the kind of text its value must be. `callers` is a
# mapping of caller ids to display names, checked apart.
KEYS: dict[str, dict[str, str]] = {
    "assistant": {"name": LINE, "persona": PERSONA, "greeting": LINE},
    "app": {"title": LINE, "short_title": SHORT},
    "pages": {k: LINE for k in ("approvals", "domains", "errands", "chat", "log", "connector", "quality")},
    "domains": {k: LINE for k in ("mail", "calendar", "errands")},
    "levels": {k: LINE for k in ("none", "summary", "basics", "full")},
    "beyond": {k: LINE for k in ("ask", "never")},
    "cards": {k: LINE for k in ("send_once", "not_this_time")},
    "action_agent": {"label": LINE},
    "notification": {"text": NOTIFICATION},
}
LIMITS = {LINE: 40, SHORT: 12, PERSONA: 1000, NOTIFICATION: 40}
FIELDS = ("{assistant}", "{app}")
_CALLER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_BRACES = re.compile(r"\{[^{}]*\}|[{}]")
_MARKUP = re.compile(r"[<>]")


class NamesError(ValueError):
    """A names file that cannot be used; the message names the key."""


class NamesWarning(UserWarning):
    """An unknown key in a names file, reported and ignored."""


def _text(key: str, value, kind: str, where: str) -> str:
    if not isinstance(value, str):
        raise NamesError(f"names: {where}: {key} must be text")
    text = " ".join(value.split()) if kind == PERSONA else value.strip()
    if not text:
        raise NamesError(f"names: {where}: {key} is empty")
    if kind != PERSONA and ("\n" in text or "\r" in text):
        raise NamesError(f"names: {where}: {key} must be one line")
    if len(text) > LIMITS[kind]:
        raise NamesError(f"names: {where}: {key} is longer than {LIMITS[kind]} characters")
    if _MARKUP.search(text):
        raise NamesError(f"names: {where}: {key} must be plain text, without markup")
    for brace in _BRACES.findall(text):
        if kind != NOTIFICATION or brace not in FIELDS:
            raise NamesError(
                f"names: {where}: {key} holds {brace!r}; only notification.text may hold a field, "
                "and only {assistant} or {app}")
    return text


def _read(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise NamesError(f"names: cannot read {path.name} ({type(exc).__name__})") from None
    except yaml.YAMLError as exc:
        raise NamesError(f"names: {path.name} is not valid YAML ({exc.__class__.__name__})") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise NamesError(f"names: {path.name} must be a mapping of keys")
    return data


def _parse(data: dict, where: str, complete: bool) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """The values, the callers and the warnings of one file. `complete`: every key required
    (the plain default must name everything a theme may leave out)."""
    if data.get("version", 1 if not complete else None) != 1:
        raise NamesError(f"names: {where}: version must be 1")
    values: dict[str, str] = {}
    callers: dict[str, str] = {}
    found: list[str] = []
    for section, value in data.items():
        if section == "version":
            continue
        if section == "callers":
            if value is None:
                continue
            if not isinstance(value, dict):
                raise NamesError(f"names: {where}: callers must be a mapping of caller ids")
            for caller, shown in value.items():
                if not isinstance(caller, str) or not _CALLER.match(caller):
                    raise NamesError(f"names: {where}: callers.{caller} is not a caller id")
                callers[caller] = _text(f"callers.{caller}", shown, LINE, where)
            continue
        if section not in KEYS:
            found.append(f"names: {where}: unknown key {section} (ignored)")
            continue
        if not isinstance(value, dict):
            raise NamesError(f"names: {where}: {section} must be a mapping")
        for key, text in value.items():
            dotted = f"{section}.{key}"
            if key not in KEYS[section]:
                found.append(f"names: {where}: unknown key {dotted} (ignored)")
                continue
            values[dotted] = _text(dotted, text, KEYS[section][key], where)
    if complete:
        missing = [f"{s}.{k}" for s, keys in KEYS.items() for k in keys if f"{s}.{k}" not in values]
        if missing:
            raise NamesError(f"names: {where}: the plain default lacks {', '.join(missing)}")
    return values, callers, found


@dataclass(frozen=True)
class Names:
    values: Mapping[str, str]
    callers: Mapping[str, str]
    source: str                              # the theme's file name, or "the plain default"
    warnings: tuple[str, ...] = field(default=())

    def __getitem__(self, key: str) -> str:
        return self.values[key]

    def caller(self, caller_id: str) -> str:
        """A caller's display name; an unnamed caller shows its id."""
        return self.callers.get(caller_id, caller_id)

    def notification(self) -> str:
        """The push notification's fixed words, with {assistant} and {app} filled in."""
        return (self.values["notification.text"]
                .replace("{assistant}", self.values["assistant.name"])
                .replace("{app}", self.values["app.title"]))


def file_for_compose(settings) -> str:
    """The names file a container mounts (the page's server), as the compose file in deploy/ sees
    it: the settings' paths.names, else the user's own theme at the root if there is one, else
    the plain default. The same choice as `load()`."""
    chosen = settings.data["paths"]["names"]
    if chosen is None:
        theme = THEME_FILE if THEME_FILE.is_file() else DEFAULT_FILE
        return "../" + theme.name
    path = Path(chosen)
    return path.as_posix() if path.is_absolute() else "../" + path.as_posix()


def load(path: str | Path | None = None, *, settings=None) -> Names:
    """The display names: the theme at `path`, else the one the settings name (paths.names),
    else names.yaml at the root if it exists, each over the plain default; else the plain
    default alone. A theme named but missing is an error, not a quiet fallback."""
    default_values, default_callers, _ = _parse(_read(DEFAULT_FILE), DEFAULT_FILE.name, complete=True)
    theme: Path | None
    if path is not None:
        theme = Path(path)
    elif settings is not None and settings.path("names") is not None:
        theme = settings.path("names")
    else:
        theme = THEME_FILE if THEME_FILE.is_file() else None
    if theme is None:
        return Names(MappingProxyType(default_values), MappingProxyType(default_callers), "the plain default")
    if not theme.is_file():
        raise NamesError(f"names: the names file {theme.name} does not exist")
    values, callers, found = _parse(_read(theme), theme.name, complete=False)
    for message in found:
        warnings.warn(message, NamesWarning, stacklevel=2)
    return Names(
        MappingProxyType({**default_values, **values}),
        MappingProxyType({**default_callers, **callers}),
        theme.name,
        tuple(found),
    )
