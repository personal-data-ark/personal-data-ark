"""The `period` of a `get_details` call, counted from the gateway's reference date ("today"),
never from the clock: `today`; `week`, Monday to Sunday around today; `month`, today's calendar
month; or `YYYY-MM-DD/YYYY-MM-DD`, both days included, a year at most."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

RANGE = re.compile(r"^(\d{4}-\d{2}-\d{2})/(\d{4}-\d{2}-\d{2})$")
MAX_DAYS = 366
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class BadPeriod(ValueError):
    pass


@dataclass(frozen=True)
class Period:
    first: dt.date
    last: dt.date
    label: str

    def bounds(self, zone: ZoneInfo) -> tuple[dt.datetime, dt.datetime]:
        """The period as [start, end) instants, its days counted in `zone`."""
        start = dt.datetime.combine(self.first, dt.time(), zone)
        end = dt.datetime.combine(self.last + dt.timedelta(days=1), dt.time(), zone)
        return start.astimezone(dt.timezone.utc), end.astimezone(dt.timezone.utc)

    def days(self) -> int:
        return (self.last - self.first).days + 1


def parse(value, today: dt.date) -> Period:
    if value is None or value == "":
        value = "week"
    if not isinstance(value, str):
        raise BadPeriod("period")
    value = value.strip().lower()
    if value == "today":
        return Period(today, today, f"today ({today.isoformat()})")
    if value == "week":
        first = today - dt.timedelta(days=today.weekday())
        last = first + dt.timedelta(days=6)
        return Period(first, last, f"the week of {first.isoformat()} to {last.isoformat()}")
    if value == "month":
        first = today.replace(day=1)
        last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
        return Period(first, last, f"{first.isoformat()} to {last.isoformat()}")
    m = RANGE.match(value)
    if not m:
        raise BadPeriod("period")
    try:
        first, last = dt.date.fromisoformat(m.group(1)), dt.date.fromisoformat(m.group(2))
    except ValueError:
        raise BadPeriod("period") from None
    if last < first or (last - first).days + 1 > MAX_DAYS or not (1900 <= first.year and last.year <= 2200):
        raise BadPeriod("period")
    return Period(first, last, f"{first.isoformat()} to {last.isoformat()}")


def day(when: dt.datetime | dt.date, zone: ZoneInfo) -> str:
    """`Tue 2026-11-10`, in `zone` for an instant."""
    d = when.astimezone(zone).date() if isinstance(when, dt.datetime) else when
    return f"{DAYS[d.weekday()]} {d.isoformat()}"


def moment(when: dt.datetime, zone: ZoneInfo) -> str:
    """`Tue 2026-11-10 09:12`, in `zone`."""
    local = when.astimezone(zone)
    return f"{DAYS[local.weekday()]} {local.date().isoformat()} {local:%H:%M}"
