"""The user's own side and the people the store holds, decided once, at build, by the sources (G1, DR-241).

Every reader reads gold (docs/designs/gold-first.md, GF1, GF2): which message is the user's own, which event the
user made, who the user is, who the user wrote to or invited, and the people the store's records name are worked
out here, from silver and bronze, when gold is built, and kept in `gold.mail_messages.own_side`,
`gold.calendar_occurrences.own_event` and `gold.people`. The gateway reads them there and works none of them out.
The rules are the ones the gateway's scrubber applied on every call before (DR-75, DR-86, DR-87, DR-88, DR-97),
moved here unchanged:

- **Who the user is** (DR-86): the addresses the settings give for each mailbox (`sources.mail[].addresses`) and
  the sender of each sent folder's own copy, never a header of a copy kept anywhere else.
- **A message the user sent**: the importer's `out` (the copy in a folder the settings name as sent), never a
  copy kept in the inbox.
- **An event the user made** (DR-87): one of a calendar the settings mark as holding only the user's own events
  (`sources.calendars[].own_events`; every calendar of the demo's store), with no organiser or one of the user's
  own addresses. ORGANIZER is the sender's to write: it can only make an event an invite.
- **A correspondent** (DR-88): an exact address the user wrote to (To or Cc of a sent message) or invited (an
  attendee of an event the user made), not the user's own, not a role (`noreply@`, `info@`...) nor a list's own
  address.
- **The user's own side of the mail** (DR-75, DR-88): a message the user sent, or one from a correspondent that no
  list or bulk sender sent (bronze's `list_mail`; unknown is list mail).
- **The people** (`people_rows`): everyone the own side's records give, with the names their headers give (and a
  name read from an address's local part, `first.last@`); the names an outsider's record gives for an address are
  kept apart (no one's: the gateway shows them as `[a name]`). A name the user's own addresses carry is the user's,
  whoever else it was read for; an address whose local part is a role is an organisation.

Standard library only: the sources' container mounts no gateway code, and the gateway imports these rules from
here (`gateway.scrub`), so they exist once.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from email.utils import getaddresses, parseaddr

from sources.mail_imap.bronze import read_sender

# Invisible letters that are not format characters (Unicode Cf) but show nothing: fillers, the
# braille blank, the combining grapheme joiner.
_INVISIBLE = frozenset("\u115f\u1160\u3164\uffa0\u2800\u034f")


def normalise(text: str | None) -> str:
    """NFKC, without format characters (zero-width, bidi marks, soft hyphens) or invisible fillers."""
    text = unicodedata.normalize("NFKC", text or "")
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf" and ch not in _INVISIBLE)


ROLE_WORDS = frozenset({
    "accounts", "admin", "alerts", "appointments", "bills", "billing", "bookings", "contact", "customercare",
    "donotreply", "do-not-reply", "enquiries", "events", "hello", "help", "info", "invoices", "mail",
    "mailer-daemon", "marketing", "news", "newsletter", "no-reply", "noreply", "notices", "notifications",
    "office", "offers", "orders", "postmaster", "receipts", "reception", "reservations", "sales", "service",
    "shop", "statements", "support", "team", "tickets", "updates"})
NAME_PART = re.compile(r"^[A-Za-z][A-Za-z'-]+$")
# The local parts of a list's own addresses (its owner, its requests, its bounces): never a correspondent.
_LIST_LOCAL = re.compile(r"^(?:owner-.+|.+-(?:owner|request|bounces?|admin))$")


def name_from_local(address: str) -> str | None:
    """`briony.ashdown@...` -> "Briony Ashdown"; a local part that is not two or more name-like
    parts gives nothing."""
    local = address.split("@", 1)[0]
    parts = [p for p in re.split(r"[._-]+", local) if p]
    if len(parts) < 2 or not all(NAME_PART.match(p) and len(p) > 1 for p in parts):
        return None
    return " ".join(p[:1].upper() + p[1:] for p in parts)


def plain_name(name: str | None) -> str | None:
    if not name:
        return None
    name = " ".join(normalise(name).replace('"', " ").split())
    if not name or "@" in name or not any(c.isalpha() for c in name):
        return None
    return name


def is_role(address: str) -> bool:
    local = address.split("@", 1)[0].strip().lower()
    return local in ROLE_WORDS or local.startswith(("noreply", "no-reply"))


def correspondent_address(address: str) -> bool:
    """Whether an address the user wrote to can be a correspondent (DR-88): not a role (`noreply@`,
    `info@`, `support@`, `notifications@`, `mailer-daemon@`...) nor a list's own address."""
    local = address.split("@", 1)[0]
    return "@" in address and not is_role(address) and not _LIST_LOCAL.match(local)


def address_key(value: str | None) -> str:
    """An address as the directory keys it: lower case, no `mailto:`."""
    value = (value or "").strip().lower()
    return value[7:] if value.startswith("mailto:") else value


@dataclass(frozen=True)
class Own:
    """What the user's own account says is the user's (DR-86, DR-87), from the settings, never from
    a header: the user's addresses (`sources.mail[].addresses`), and the calendars marked as holding
    only events the user made (`sources.calendars[].own_events`; `every_calendar` for the demo's
    store, whose one calendar the generator wrote as its made-up user's)."""
    addresses: frozenset = frozenset()
    calendars: frozenset = frozenset()
    every_calendar: bool = False


def sent(m: dict) -> bool:
    """A message the user sent: the importer's `out`, which it gives only to the copy in a folder the
    settings name as sent (DR-86), and never a copy kept in the inbox (an outsider can write the
    user's own address as the sender, or a Message-ID the user sent)."""
    return m["direction"] == "out" and (m.get("folder") or "").upper() != "INBOX"


def own_mail(m: dict, correspondents) -> bool:
    """Whether a message's words are the user's side's (DR-75): one the user sent, or one from an address the user
    wrote to or invited that no list or bulk sender sent (DR-88)."""
    if m["direction"] == "out":
        return sent(m)
    # A list's or a bulk sender's message is an outsider's, whatever its From (DR-88): those headers
    # can only make it less trusted.
    return not m.get("list_mail") and address_key(m["from_address"]) in correspondents


def made_by(e: dict, selves, own: Own) -> bool:
    """An event the user made (DR-87): one of a calendar the settings mark as the user's own events,
    with no organiser or one of the user's own addresses. ORGANIZER is the sender's to write: it
    can only make an event an invite, never the user's."""
    if not (own.every_calendar or e.get("calendar") in own.calendars):
        return False
    organizer = e.get("organizer")
    if not organizer:
        return True
    name, address = parseaddr(organizer)
    return address_key(address or organizer) in selves


@dataclass(frozen=True)
class Side:
    """The user's own side of the store, decided once: who the user is (`selves`), whom the user wrote to or invited
    (`correspondents`), and the settings' own calendars (`own`)."""
    selves: frozenset
    correspondents: frozenset
    own: Own

    def mail(self, m: dict) -> bool:
        return own_mail(m, self.correspondents)

    def event(self, e: dict) -> bool:
        return made_by(e, self.selves, self.own)


def side_of(mail: list[dict], events: list[dict], own: Own = Own()) -> Side:
    """The user's side from silver's messages (`direction`, `folder`, `from_address`, `to_addresses`,
    `cc_addresses`) and the calendar's events (`calendar`, `organizer`, `attendees`), with the settings' `own`."""
    mine = [m for m in mail if sent(m)]
    selves = ({address_key(m["from_address"]) for m in mine} | {address_key(a) for a in own.addresses}) - {""}
    made = [e for e in events if made_by(e, selves, own)]
    correspondents = {address_key(a) for m in mine for a in (m["to_addresses"] or []) + (m["cc_addresses"] or [])}
    correspondents |= {address_key(a) for e in made for a in e.get("attendees") or []}
    correspondents = {a for a in correspondents - selves if correspondent_address(a)}
    return Side(frozenset(selves), frozenset(correspondents), own)


@dataclass
class Person:
    key: str                                  # the gateway's handle: the person's address
    names: set[str] = field(default_factory=set)
    is_self: bool = False
    is_org: bool = False


def settle(people: dict) -> None:
    """Organisations by their address; a name the user's own addresses carry is the user's, whoever
    else it was read for. (`people`: address -> an object with `names`, `is_self`, `is_org`.)"""
    selves = {k for k, p in people.items() if p.is_self}
    for key, person in people.items():
        person.is_org = not person.is_self and is_role(key)
        if not person.is_self and any(person.names & people[s].names for s in selves):
            person.names -= set().union(*(people[s].names for s in selves))


PEOPLE = ("address", "ordinal", "names", "is_self", "is_org", "in_directory", "correspondent", "outsider_names")


def people_rows(mail: list[dict], headers: list[dict], events: list[dict], own: Own = Own(),
                side: Side | None = None) -> list[dict]:
    """`gold.people`: one row per address the records give (DR-75). The people of the records the user's side wrote
    (`in_directory`, in the order met: the user's own addresses, sorted, then the mail, the headers, the events),
    with their names (`settle`d), whether each is the user (`is_self`) or an organisation (`is_org`), and whether
    the user wrote to or invited them (`correspondent`); and for every address, the names an outsider's record gives
    for it (`outsider_names`: no one's). An outsider's name given with no address is kept under the address ''.
    `mail`: silver's rows (with `account`, `subject`, `from_name`, `list_mail`); `headers`: bronze's (`account`,
    `folder`, `header_from`, `header_to`, `header_cc`, `list_mail`); `events`: the calendar's (`calendar`,
    `organizer`, `attendees`)."""
    side = side or side_of(mail, events, own)
    selves, correspondents = side.selves, side.correspondents
    people: dict[str, Person] = {}
    shadow: dict[str, set[str]] = {}
    sent_folders = {(m.get("account"), m.get("folder")) for m in mail if sent(m)}

    def add(address: str | None, name: str | None = None, *, is_self: bool = False) -> None:
        if not address or "@" not in address:
            return
        key = address.strip().lower()
        person = people.setdefault(key, Person(key))
        person.is_self = person.is_self or is_self
        for each in (plain_name(name), name_from_local(key)):
            if each and each.lower() != key:
                person.names.add(each)

    def outsider(address: str | None, name: str | None = None) -> None:
        key = (address or "").strip().lower()
        for each in (plain_name(name), name_from_local(key)):
            if each:
                shadow.setdefault(key, set()).add(each)

    for address in sorted(selves):
        add(address, is_self=True)
    for m in mail:
        if side.mail(m):
            add(m["from_address"], m["from_name"], is_self=sent(m))
            for a in (m["to_addresses"] or []) + (m["cc_addresses"] or []):
                add(a)
        else:
            outsider(m["from_address"], m["from_name"])
    for h in headers:
        pairs = [pair for header in ("header_from", "header_to", "header_cc")
                 for pair in getaddresses([h.get(header) or ""])]
        # the one address of a well-formed From, else no one (DR-97: the same parser the importer reads it with)
        sender = read_sender(h.get("header_from"))[1] or ""
        # the user's own headers only in a sent folder; a correspondent's only where no list sent them
        if sender in selves:
            mine = ((h.get("account"), h.get("folder")) in sent_folders
                    and (h.get("folder") or "").upper() != "INBOX")
        else:
            # unknown (null: a row read before the column was kept) is list mail, as silver counts it
            mine = sender in correspondents and h.get("list_mail") is False
        for name, address in pairs:
            (add if mine else outsider)(address, name)
    for e in events:
        mine = side.event(e)
        for a in [e.get("organizer"), *(e.get("attendees") or [])]:
            name, address = parseaddr(a or "")
            (add if mine else outsider)(address or a, name)
    settle(people)
    keys = list(people) + sorted((set(shadow) | correspondents) - set(people))
    return [{"address": key, "ordinal": i, "names": sorted(people[key].names) if key in people else [],
             "is_self": key in people and people[key].is_self, "is_org": key in people and people[key].is_org,
             "in_directory": key in people, "correspondent": key in correspondents,
             "outsider_names": sorted(shadow.get(key, ()))}
            for i, key in enumerate(keys)]
