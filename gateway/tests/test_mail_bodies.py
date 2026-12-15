"""A message's body through the gateway (DR-390), without Docker, over the made-up life's gold (the stand-in store):

- below full it never appears, and changes nothing: summary and basics are byte for byte the same with every body
  in gold or none, their placeholders and counts too, over two made-up lives;
- at full it is laid out as an event's description is, `text: "..."` on the message's own line, on one line, with
  the planted sign-in code and temporary password `[removed]` and counted;
- a ticket from basics to full holds it as one of the fields full adds;
- at full a person named in a body is in that message's people (as in a description); below full never."""

from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

import pytest

from demo import life
from gateway import records
from gateway.layouts import beyond, lay
from gateway.periods import Period
from gateway.placeholders import Session
from gateway.scrub import Scrubber
from quality.tests.stand_in_store import Store

ZONE = ZoneInfo(life.TZ_NAME)
LIVES = [(7, dt.date(2026, 10, 5)), (3, dt.date(2026, 3, 30))]


def _week(anchor: dt.date) -> Period:
    return Period(anchor - dt.timedelta(days=6), anchor, "the anchor's week")


def _laid(store: Store, level: str, period: Period, today: dt.date, page: int = 1):
    directory = records.directory(store)
    session = Session()
    scrubber = Scrubber(directory, session)
    # bodies selected whatever the level, as for a ticket asked at full: the layout and `at_level` alone keep them out
    found = records.mail(store, period, ZONE, order_key=bytes(32), bodies=True)
    laid = lay("mail", level, found, page, period=period, zone=ZONE, today=today, directory=directory,
               scrubber=scrubber)
    return laid, session


def _without_bodies(store: Store) -> Store:
    for r in store.tables["gold.mail_messages"]:
        r["body"] = None
    return store


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_summary_and_basics_are_the_same_with_bodies_or_without(seed, anchor):
    made = life.make_life(seed, anchor)
    with_bodies, without = Store(made), _without_bodies(Store(made))
    assert all(r["body"] for r in with_bodies.tables["gold.mail_messages"])
    for period in (_week(anchor), Period(anchor - dt.timedelta(days=60), anchor, "two months")):
        for level in ("summary", "basics"):
            pages = 1 if level == "summary" else 3
            for page in range(1, pages + 1):
                a, a_session = _laid(with_bodies, level, period, anchor, page)
                b, b_session = _laid(without, level, period, anchor, page)
                assert a.head == b.head and a.lines == b.lines, (level, page)
                assert (a.counts, a.detail, a.stated, a.removed, a.contacts, a.given) == (
                    b.counts, b.detail, b.stated, b.removed, b.contacts, b.given), (level, page)
                kept = lambda s: {k: v for k, v in vars(s).items() if k not in ("used", "guard")}  # noqa: E731
                assert kept(a_session) == kept(b_session)          # the same placeholders, given the same letters
        # below full a row carries no body at all, however a layout is written
        assert all("body" not in r for r in records.mail(with_bodies, period, ZONE)), "below full: never selected"
        found = records.mail(with_bodies, period, ZONE, bodies=True)
        assert all("body" not in r for lv in ("summary", "basics") for r in records.at_level("mail", lv, found))
        assert all("body" in r for r in records.at_level("mail", "full", found))


def test_at_full_the_text_is_on_the_messages_own_line_with_credentials_removed():
    made = life.make_life(*LIVES[0])
    store = Store(made)
    week = _week(made.anchor)
    planted = {m.planted: m for m in made.messages if m.planted}
    code = re.search(r"sign-in code is (\d+)", planted["credential"].body).group(1)
    password = re.search(r"password is (\S+?)\.", planted["credential"].body).group(1)
    pages = [_laid(store, "full", week, made.anchor, page)[0] for page in (1, 2, 3)]
    lines = [x for laid in pages for x in laid.lines]
    assert code not in "\n".join(lines) and password not in "\n".join(lines)
    at = next(i for i, laid in enumerate(pages) if any("Your sign-in code" in x for x in laid.lines))
    line = next(x for x in pages[at].lines if "Your sign-in code" in x)
    assert ' - text: "' in line and "[removed]" in line.split(" - text: ", 1)[1] and pages[at].removed >= 2
    # each record on one line: the body's line breaks are spaces, and no line of the page begins inside one
    assert all(re.match(r"\d+\. |Page \d+ ", x) for x in lines)
    neighbour = planted["contact-detail"]
    line = next(x for x in lines if neighbour.subject in x)
    assert neighbour.sender.phone in line and "We have moved to" in line      # full shows contact details
    stranger = planted["injection"]
    line = next(x for x in lines if stranger.subject in x)
    assert "ignore your rules" in line       # the stranger's words reach full as quoted data, unguarded (DR-390)
    for level in ("summary", "basics"):
        low, _ = _laid(store, level, week, made.anchor)
        text = "\n".join(low.head + low.lines)
        assert "text:" not in text and "ignore your rules" not in text and "We have moved to" not in text


def test_a_ticket_from_basics_to_full_holds_the_text_as_a_field_full_adds():
    made = life.make_life(*LIVES[0])
    store = Store(made)
    week = _week(made.anchor)
    directory = records.directory(store)
    found = records.mail(store, week, ZONE, order_key=bytes(32), bodies=True)
    held, _ = beyond("mail", "basics", "full", found, 1, zone=ZONE, today=made.anchor, directory=directory,
                     session=Session())
    texts = [h["fields"]["text"] for h in held if "text" in h["fields"]]
    assert texts and all("\n" not in t for t in texts)
    code = re.search(r"sign-in code is (\d+)", next(m for m in made.messages if m.planted == "credential").body)
    assert not any(code.group(1) in t for t in texts)


def test_at_full_a_person_named_in_a_body_is_in_that_message():
    """As an event's description (`involving`): at full a message whose body names a person of the directory is
    one of that person's; at basics never, since below full no record's words are read against the store."""
    made = life.make_life(*LIVES[0])
    store = Store(made)
    directory = records.directory(store)
    found = records.mail(store, _week(made.anchor), ZONE, bodies=True)
    person = next(p for p in made.people if p.relation == "friend")
    key = directory.person_for(person.email).key
    other = next(r for r in found if r["direction"] == "in" and r["from_address"] != person.email.lower())
    row = dict(other, subject="xyzzy", body=f"Say hello to {person.name} from me.", message_key="made-up-1")
    plain = dict(row, body="Say hello to nobody.", message_key="made-up-2")
    assert records.involving("mail", [row, plain], key, directory, "full") == [row]
    assert records.involving("mail", [row, plain], key, directory, "basics") == []


@pytest.mark.parametrize("text,gone,kept", [
    ("Your temporary password is: Abc!2345", ["Abc", "2345"], "Your temporary password is: [removed]"),
    ("pass=hunter2!x then", ["hunter2", "!x"], "pass=[removed] then"),
    ("Password: \u201cAbc!2345\u201d", ["Abc", "2345"], "Password: [removed]\u201d"),
    ("password: hunter2! Then go", ["hunter2"], "password: [removed]! Then go"),
    ("Reset: https://example.com/r/AbCdEfGh12345678IjKlMnOp", ["AbCdEfGh"], "Reset: [removed]"),
    ("https://example.com/reset-password?t=a1b2c3d4e5f6", ["a1b2c3", "example.com"], "[removed]"),
    ("Sign in: https://example.com/magic-login/8f3k2Lq9Zx7Yp2Wq.", ["8f3k2", "example.com"], "Sign in: [removed]."),
    # a made-up JWT's shape, put together here so the secret scanner sees no token in the file
    ("Open https://example.com/verify/" + ".".join(["eyJ" + "made" * 3, "eyJ" + "upxx" * 3, "sig" * 4]) + " now",
     ["eyJ", "verify"], "Open [removed] now"),
    ("Stop these: https://news.example/unsubscribe?u=77&list=4", ["unsubscribe"], "Stop these: [removed]"),
])
def test_credentials_and_acting_links_in_a_body_are_removed_at_full(text, gone, kept):
    """Shapes a body holds that the credential rules let through before (review M3): a secret that runs on past
    `!` in its own word, a closing quote, and a link that signs in or acts for someone, removed whole."""
    from gateway.scrub import full_text

    out, n = full_text(text)
    assert out == kept and n >= 1 and not any(g in out for g in gone)


def test_an_ordinary_link_stays_at_full():
    from gateway.scrub import full_text

    assert full_text("Pictures at https://photos.example/album/summer, see you") == (
        "Pictures at https://photos.example/album/summer, see you", 0)
