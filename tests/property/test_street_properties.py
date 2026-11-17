"""DR-39 and DR-62 over generated street mentions (R1, M1): a street named without a house number,
in every ordinary form (with a town, lowercase, upper case, possessive, wrapped by a line break,
hyphened, quoted, in brackets, starting a sentence, after a full stop), reads the same whether the
store's words name that street or not, and so do the placeholder letters of every place after it in
the session; the street's own words never cross below full, except a lowercase street whose type
word is an everyday one ("row", "way", "close", "drive": the trade-off DR-62 records). The records'
path (Scrubber.text) and the worded path (ask.place at basics). Made-up streets only."""

from __future__ import annotations

import types

from hypothesis import given
from hypothesis import strategies as st

from gateway import ask
from gateway.placeholders import Session
from gateway.scrub import Directory, Scrubber

NAMES = ["Saltmarsh", "Kestrel", "Old Quarry", "Larkfield", "Gannet", "Upper Fennick", "Brackenwood", "Élan Mill"]
TYPES = ["Lane", "Close", "Road", "Street", "St", "St.", "Rd", "Ln", "Avenue", "Way", "Gardens", "Row", "Drive",
         "Crescent", "Terrace", "Boulevard"]
EVERYDAY = {"Close", "Way", "Row", "Drive"}                  # not caught in lowercase (DR-62)
FORMS = {
    "plain": lambda s: f"Dinner at {s} tonight",
    "town": lambda s: f"Dinner at {s}, Fernhollow",
    "lower": lambda s: f"dinner at {s.lower()} tonight",
    "upper": lambda s: f"DINNER AT {s.upper()}",
    "possessive": lambda s: f"Meet at {s}'s far end",
    "wrapped": lambda s: "Dinner at " + s.replace(" ", "\n", 1) + " tonight",
    "wrapped-wide": lambda s: "Dinner at " + s.replace(" ", " \r\n\t", 1) + " tonight",
    "spaces": lambda s: "Dinner at " + s.replace(" ", "   ") + " tonight",
    "hyphen": lambda s: f"Dinner at {s.replace(' ', '-')}",
    "quoted": lambda s: f'Dinner at "{s}"',
    "bracket": lambda s: f"Dinner ({s})",
    "sentence": lambda s: f"{s} is where we meet",
    "after-dot": lambda s: f"Booked. {s} at 7.",
    # what follows the type word never lets the street through (no phrase is kept out: DR-62)
    "of-business": lambda s: f"Meet me at {s} of business",
    "of-play": lambda s: f"Rain stopped {s} of play",
    "journal": lambda s: f"Read it in the {s} Journal",
}
PHRASES = ["Hard", "Food", "Google", "Test", "Supreme", "Death", "Wall"]
LATER = "Then a walk on Kestrel Lane and tea at Gannet Row"


def _crosses(name: str, kind: str, form: str) -> bool:
    """Whether the street may cross in clear in this form (lowercase with an everyday type word)."""
    return form == "lower" and kind.rstrip(".") in EVERYDAY


def _word(name: str) -> str:
    return name.split()[-1].lower().replace("é", "e")


@given(name=st.sampled_from(NAMES + PHRASES), kind=st.sampled_from(TYPES), form=st.sampled_from(sorted(FORMS)))
def test_a_street_reads_the_same_whether_the_store_names_it_or_not(name, kind, form):
    text = FORMS[form](f"{name} {kind}")
    none_session, known_session = Session(), Session()
    none = Scrubber(Directory({}), none_session)
    known = Scrubber(Directory({}, streets={f"{name} {kind.rstrip('.')}"}), known_session)
    assert none.text(text) == known.text(text)
    assert none.text(LATER) == known.text(LATER)                 # the letters after it stay put
    if not _crosses(name, kind, form):
        assert _word(name) not in none.text(text).lower().replace("é", "e")


CONFIG = types.SimpleNamespace(named_organisations={})


def _place(answer: str, read_text: str) -> str:
    contract = types.SimpleNamespace(levels={"mail": ("basics", "never"), "calendar": ("basics", "never"),
                                             "errands": ("basics", "never")})
    lease = ask.Lease("ask", "c", "s", "p", reads=[{"domain": "calendar", "level": "basics"}],
                      seen=[("basics", read_text)], shown=[])
    return ask.place(None, CONFIG, contract, Session(), answer, lease, "Where is dinner on Friday?")[0]


@given(name=st.sampled_from(NAMES + PHRASES), kind=st.sampled_from(TYPES), form=st.sampled_from(sorted(FORMS)))
def test_on_the_worded_path_a_street_never_crosses_at_basics(name, kind, form):
    text = FORMS[form](f"{name} {kind}")
    said = _place(f"The read says: {text}.", f"1. Dinner, Friday 19:00, {text}")
    if not _crosses(name, kind, form):
        assert _word(name) not in said.lower().replace("é", "e"), said
