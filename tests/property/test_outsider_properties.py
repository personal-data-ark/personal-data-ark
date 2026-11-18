"""DR-75's invariant as a property over generated values: a planted record (a stranger's subject, an
invite the user did not make) reads the same at basics, on the details path and on the worded path,
whether the store holds the person its words guess at or holds a stand-in of the same shape in their
place, whatever the name (accents, apostrophes, particles, one word) and however the planted text
writes it (whole, surname, possessive, address, phone, street). The planted text is identical in both
stores. Made-up names and values only."""

from __future__ import annotations

import datetime as dt
import unicodedata
from types import SimpleNamespace

from hypothesis import given
from hypothesis import strategies as st

from gateway.ask import place
from gateway.layouts import lay
from gateway.placeholders import Session
from gateway.scrub import Directory, Scrubber
from gateway.tests.test_outsider import ME, MINE, NOW, OWN, STRANGER, event, mail

UTC = dt.timezone.utc
GIVEN = ["Élodie", "Zoë", "Søren", "Ann", "May", "Will", "Rose", "Jean-Luc", "D'Arcy", "Iñaki", "Łucja", "Ngozi",
         "Ottilie", "Bo", "Hope"]
FAMILY = ["Ferrandière", "O'Brien", "McTavish", "Ruiz-Banfield", "Dąbrowska", "Smith", "Turner", "Haddad",
          "Nakamura-Ward", "Grünewald", "Kowalski", "Brook", "van der Moor"]
STAND_INS = ("Quentin Oyelaran", "Margarethe Quillby", "Ingrid ter Haven")


def _address(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    return ".".join(w for w in plain.replace("'", "").replace("-", " ").split()) + "@else.example"


PLANTED = {
    "whole": lambda n, a: f"Re: {n}",
    "surname and address": lambda n, a: f"{n.split()[-1]} / {a}",
    "possessive": lambda n, a: f"{n.split()[0]}'s party at 14 Gannet Row",
    "upper": lambda n, a: f"FWD: {n.upper()} - call 555-0142",
    "link": lambda n, a: f"see https://else.example/u/{a.split('@')[0]}",
    "joined": lambda n, a: "".join(n.split()) + " wrote",
}


def _store(person: tuple[str, str], subject: str, summary: str, location: str):
    name, address = person
    planted_mail = mail("m9", STRANGER, "A Stranger", subject, 1)
    planted_invite = event(summary, location, STRANGER, [ME, address], 1)
    mails = [mail("m1", ME, "Me", "hello", 50, to=("pal@else.example",)), mail("m3", address, name, "Plans", 30),
             mail("m4", ME, "Me", "Re: Plans", 20, to=(address,)), planted_mail]
    events = [planted_invite, event(f"Tea with {name.split()[0]}", None, ME, [address], 3, calendar=MINE)]
    directory = Directory.from_rows(mail=mails, headers=[], events=events, own=OWN)
    return sorted(mails, key=lambda r: r["sent_at"], reverse=True), events, directory


def _planted_lines(person, subject, summary, location) -> tuple[str, str]:
    mails, events, directory = _store(person, subject, summary, location)
    scrubber = Scrubber(directory, Session())
    common = dict(period=None, zone=UTC, today=NOW.date(), directory=directory, scrubber=scrubber)
    return lay("mail", "basics", mails, 1, **common).lines[0], lay("calendar", "basics", events, 1, **common).lines[0]


def _worded(line: str) -> str:
    contract = SimpleNamespace(levels={"mail": ("basics", "never"), "calendar": ("basics", "never"),
                                       "errands": ("summary", "never")})
    lease = SimpleNamespace(reads=[{"level": "basics"}], seen=[("basics", line)], shown=[], tickets=[])
    answer = 'It says "' + line.split('"')[1] + '".'
    return place(None, SimpleNamespace(named_organisations={}), contract, Session(), answer, lease,
                 "What does the newest line say?")[0]


@given(first=st.sampled_from(GIVEN), family=st.sampled_from(FAMILY), stand_in=st.sampled_from(STAND_INS),
       how=st.sampled_from(sorted(PLANTED)), where=st.sampled_from(["14 Gannet Row, Pellmore", "Copperfield Cafe"]))
def test_planted_text_reads_alike_held_or_unheld(first, family, stand_in, how, where):
    name = f"{first} {family}"
    held, unheld = (name, _address(name)), (stand_in, _address(stand_in))
    subject = PLANTED[how](name, held[1])
    summary = f"Meeting with {name} ({held[1]})"
    lines = [_planted_lines(person, subject, summary, where) for person in (held, unheld)]
    assert lines[0] == lines[1], lines
    mail_line, calendar_line = lines[0]
    for line in (mail_line, calendar_line):
        assert "Person B" not in line and "Place " not in line, line
    assert _worded(mail_line) == _worded(lines[1][0])
    assert _worded(calendar_line) == _worded(lines[1][1])
