"""Correspondents by week, worked out from silver's rows: what gold.mail_patterns held before G1 dropped it (unread,
GF3). Kept here as the tests' own measure of silver: who wrote, how often, and how many wait on a reply by the
server's flag alone (DR-104). Weeks start on Monday in the zone given; a correspondent is a received message's
sender, or each To and Cc address of a sent one that is not the user's own."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo


def week_start(when: dt.datetime, zone: ZoneInfo) -> dt.date:
    day = when.astimezone(zone).date()
    return day - dt.timedelta(days=day.weekday())


def gold_rows(silver: list[dict], own: dict[str, set[str]], zone: ZoneInfo) -> list[dict]:
    groups: dict[tuple, dict] = {}

    def group(account, who, week):
        return groups.setdefault((account, who, week), {
            "account": account, "correspondent": who, "week_start": week, "messages_in": 0, "messages_out": 0,
            "awaiting_reply": 0, "last_in_at": None, "last_out_at": None})

    for r in silver:
        week = week_start(r["sent_at"], zone)
        mine = own.get(r["account"], set())
        if r["direction"] == "in":
            if not r["from_address"] or r["from_address"] in mine:
                continue
            g = group(r["account"], r["from_address"], week)
            g["messages_in"] += 1
            # the server's flag alone, as summary counts (DR-104): no header a sender writes moves it
            g["awaiting_reply"] += 0 if r["answered_flag"] else 1
            g["last_in_at"] = max(filter(None, (g["last_in_at"], r["sent_at"])))
        else:
            for who in dict.fromkeys(r["to_addresses"] + r["cc_addresses"]):
                if who in mine:
                    continue
                g = group(r["account"], who, week)
                g["messages_out"] += 1
                g["last_out_at"] = max(filter(None, (g["last_out_at"], r["sent_at"])))
    return [groups[k] for k in sorted(groups)]
