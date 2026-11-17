"""Errands: the user's to-do list in `errands.errands`, the one durable table the Ark keeps for
the user's own day. This module is the only code that writes it (the made-up life's loader
aside, which writes the demo database alone); a test holds that. The page's server calls it;
the assistant and outside callers never do: stage E's gateway reads errands through its own
records tool, under the levels.

Input is checked here, whatever the caller: a title of 1 to 200 characters on one line, notes of
at most 2,000 characters, a due date between the years 1900 and 2200, a state of open, done or
dropped; no control character anywhere but a line break in the notes. Every statement is
parameterised; column names come from the fixed list below, never from the input.
"""

from __future__ import annotations

import datetime as dt
import re

TITLE_MAX = 200
NOTES_MAX = 2000
STATES = ("open", "done", "dropped")
FIELDS = ("title", "notes", "due_on", "state")
COLUMNS = ("errand_id", "title", "notes", "due_on", "state", "done_at", "source", "created_at", "updated_at")
YEARS = (1900, 2200)
_CONTROL_LINE = re.compile(r"[\x00-\x1f\x7f  ]")      # nothing invisible in a title
_CONTROL_TEXT = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")         # notes keep line breaks (\n) and tabs
# Text that cannot be stored (a lone surrogate, from a JSON escape) or that shows other than it
# reads: bidirectional overrides, embeddings, isolates and marks, and, in a title, zero-width
# characters (the joiners too: a title is a plain line).
_SURROGATE = re.compile(r"[\ud800-\udfff]")
_BIDI = re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_ZERO_WIDTH = re.compile(r"[\u180e\u200b-\u200d\u2060\ufeff]")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Invalid(ValueError):
    """Input that cannot be kept; `field` names what was wrong, the words say why."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def clean_title(value) -> str:
    if not isinstance(value, str):
        raise Invalid("title", "the title must be text")
    text = value.strip()
    if not text:
        raise Invalid("title", "the title is empty")
    if _CONTROL_LINE.search(text):
        raise Invalid("title", "the title must be one line, without control characters")
    if _SURROGATE.search(text):
        raise Invalid("title", "the title holds a character that is not text")
    if _BIDI.search(text) or _ZERO_WIDTH.search(text):
        raise Invalid("title", "the title holds an invisible or direction-changing character")
    if len(text) > TITLE_MAX:
        raise Invalid("title", f"the title is longer than {TITLE_MAX} characters")
    return text


def clean_notes(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Invalid("notes", "the notes must be text")
    text = value.replace("\r\n", "\n").strip()
    if _CONTROL_TEXT.search(text) or "\r" in text:
        raise Invalid("notes", "the notes hold a control character")
    if _SURROGATE.search(text):
        raise Invalid("notes", "the notes hold a character that is not text")
    if _BIDI.search(text):
        raise Invalid("notes", "the notes hold a direction-changing character")
    if len(text) > NOTES_MAX:
        raise Invalid("notes", f"the notes are longer than {NOTES_MAX} characters")
    return text or None


def clean_due(value) -> dt.date | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _DATE.match(value):
        raise Invalid("due_on", "the due date must be a date, YYYY-MM-DD")
    try:
        day = dt.date.fromisoformat(value)
    except ValueError:
        raise Invalid("due_on", "the due date is not a real date") from None
    if not YEARS[0] <= day.year <= YEARS[1]:
        raise Invalid("due_on", f"the due date must fall between the years {YEARS[0]} and {YEARS[1]}")
    return day


def clean_state(value) -> str:
    if value not in STATES:
        raise Invalid("state", f"the state must be one of {', '.join(STATES)}")
    return value


CLEAN = {"title": clean_title, "notes": clean_notes, "due_on": clean_due, "state": clean_state}


def checked(fields: dict, *, new: bool) -> dict:
    """The fields, each checked; unknown ones refused. A new errand needs a title and is open."""
    if not isinstance(fields, dict):
        raise Invalid("body", "the request must be a JSON object")
    unknown = sorted(set(fields) - set(FIELDS))
    if unknown:
        raise Invalid(unknown[0], f"unknown field {unknown[0]!r}")
    if new and "title" not in fields:
        raise Invalid("title", "a new errand needs a title")
    if new and fields.get("state", "open") != "open":
        raise Invalid("state", "a new errand is open")
    if not new and not fields:
        raise Invalid("body", "nothing to change")
    return {k: CLEAN[k](v) for k, v in fields.items()}


def as_json(row) -> dict:
    """One errand as the API gives it: dates as ISO text."""
    out = dict(zip(COLUMNS, row))
    for key in ("due_on", "done_at", "created_at", "updated_at"):
        if out[key] is not None:
            out[key] = out[key].isoformat()
    return out


def list_errands(conn, state: str | None = None) -> list[dict]:
    """Every errand, or those in one state, oldest first (the page sorts and groups them)."""
    sql = f"select {', '.join(COLUMNS)} from errands.errands"
    if state is None:
        rows = conn.execute(sql + " order by errand_id").fetchall()
    else:
        rows = conn.execute(sql + " where state = %s order by errand_id", (clean_state(state),)).fetchall()
    return [as_json(r) for r in rows]


def get(conn, errand_id: int) -> dict | None:
    row = conn.execute(f"select {', '.join(COLUMNS)} from errands.errands where errand_id = %s",  # nosec B608  # the column list is the module's own constant; every value is a bound parameter
                       (errand_id,)).fetchone()
    return as_json(row) if row else None


def add(conn, fields: dict) -> dict:
    """A new open errand from the page; the checked errand as stored."""
    values = checked(fields, new=True)
    row = conn.execute(
        f"insert into errands.errands (title, notes, due_on, state, source) values (%s, %s, %s, 'open', 'page') "  # nosec B608  # the column list is the module's own constant; every value is a bound parameter
        f"returning {', '.join(COLUMNS)}",
        (values["title"], values.get("notes"), values.get("due_on"))).fetchone()
    return as_json(row)


def update(conn, errand_id: int, fields: dict) -> dict | None:
    """Change an errand's title, notes, due date or state (ticking it off sets done_at, and
    unticking clears it); None when there is no such errand."""
    values = checked(fields, new=False)
    sets, params = [], []
    for key in FIELDS:  # the fixed list: no column name ever comes from the input
        if key in values:
            sets.append(f"{key} = %s")
            params.append(values[key])
    if "state" in values:
        sets.append("done_at = case when %s = 'done' then coalesce(done_at, now()) else null end")
        params.append(values["state"])
    sets.append("updated_at = now()")
    row = conn.execute(
        f"update errands.errands set {', '.join(sets)} where errand_id = %s returning {', '.join(COLUMNS)}",  # nosec B608  # the set clauses are fixed column names; every value is a bound parameter
        (*params, errand_id)).fetchone()
    return as_json(row) if row else None
