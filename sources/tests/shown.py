"""What a caller is shown of silver.mail's rows, without a store: the rows as `gateway.records.mail` reads
them (each with its thread's size in the store, newest first), laid by the gateway at a level. For the
checks that no header a sender writes moves anything below full (DR-104). Made-up data only."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter

from gateway.layouts import lay
from gateway.periods import Period
from gateway.placeholders import Session
from gateway.records import in_mail_order
from gateway.scrub import Directory, Own, Scrubber

UTC = dt.timezone.utc
KEY = bytes(32)                      # the order's key, fixed so two runs compare (DR-103's is made at each start)


def records(silver: list[dict]) -> list[dict]:
    """silver's rows as `records.mail` gives them: each with its thread's size in the store."""
    sizes = Counter(r["thread_key"] for r in silver)
    return in_mail_order([dict(r, thread_size=sizes[r["thread_key"]]) for r in silver], KEY)


def shown(silver: list[dict], level: str) -> list[str]:
    """The page (or the summary) a caller is shown of these rows at `level`, in one new session."""
    rows = records(silver)
    days = [r["sent_at"].astimezone(UTC).date() for r in rows] or [dt.date(2026, 11, 17)]
    period = Period(min(days), max(days), "the rows' days")
    directory = Directory.from_rows(mail=rows, headers=[], events=[], texts=[], own=Own())
    return lay("mail", level, rows, 1, period=period, zone=UTC, today=period.last, directory=directory,
               scrubber=Scrubber(directory, Session())).lines


def counts(silver: list[dict]) -> list[int]:
    """The summary's two count lines as numbers: messages, received, sent; correspondents, no reply yet."""
    return [int(n) for line in shown(silver, "summary")[:2] for n in re.findall(r"\d+", line)]
