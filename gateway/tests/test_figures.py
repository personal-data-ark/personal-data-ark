"""Code's figures beside the model's words (gold first, GF9 and GF10; DR-264 to DR-266), without Docker: a worded
answer ends with the figures block, the summary's lines of every read it drew on (no person, no words of a record);
after the answer is placed, a number it states that no read gave is marked in fixed words after it ("Not in the
records: 7."), logged as a count, never refused, and the answer's words are not changed; a right number is not
marked; dates, times, page numbers and years are not counts. `complete` runs here with a stand-in assistant that
reads as a read would (the read's text and figures put on the lease) and a stand-in log; the real store's run is
test_ask.py's (Docker)."""

from __future__ import annotations

import threading
import types

import pytest

from gateway import DOMAINS, ask, words
from gateway.placeholders import Session
from gateway.tests.conftest import ANCHOR, NOW
from quality import judges

MAIL_LINES = ["12 messages: 7 received, 5 sent.", "4 correspondents wrote; 2 received messages have no reply yet.",
              "Received by day: Mon 2026-10-05: 4, Tue 2026-10-06: 3.",
              "The day with the most received: Mon 2026-10-05 (4 received).",
              "Received plus sent by day: Mon 2026-10-05: 9, Tue 2026-10-06: 3."]
ERRAND_LINES = ["6 errands: 3 open, 2 done, 1 dropped.",
                "Open: 1 overdue, 0 due today, 1 due in the next 7 days, 1 due later, 0 with no date."]


def read_text(title: str, level: str, lines: list[str], records: list[str] = ()) -> str:
    """A read's text as core.Gateway._text lays it out: heading, markers, the summary's lines, the records and
    the page line (the last of the page's lines, inside the markers: layouts.lay), then the end marker."""
    return "\n".join([f"{title}, at {level}. {words.QUOTED}", words.BEGIN, *lines, *records,
                      "Page 1 of 2 (21 records). Ask for page 2 for more.", words.END])


MAIL_READ = read_text("Mail, this week", "basics", MAIL_LINES,
                      ["1. Mon 2026-10-05 09:10, from Person A: Invoice 4471 (no reply yet)",
                       "2. Mon 2026-10-05 11:00, from Person B: Lunch on the 14th"])
MAIL_FIGURES = {"title": "Mail, this week", "person": False, "lines": MAIL_LINES, "stated": [21]}
ERRAND_FIGURES = {"title": "Errands, every errand", "person": False, "lines": ERRAND_LINES}


# --- the numbers -------------------------------------------------------------------------------------------

def test_dates_times_page_numbers_and_years_are_not_counts():
    text = ("On 5 October 2026 at 14:30 (page 2 of 3, 3 pages in all), on 2026-10-06 and at 9am, in 2026, "
            "you had 7 messages and one meeting.")
    assert ask.numbers_in(text) == {7, 1}
    assert ask.numbers_in("Oct 4: 9 emails; a 1:1 at 11:00, 24/7") == {9}


def test_the_shared_reader_reads_thousands_and_tens_whole():
    """The G3 review's Low 1: "1,234" is one number, never 1 and 234; "Thirty-one" is 31, never 1 (a wrong number
    is worse than none). The judge reads alike: the reader is shared."""
    from pda import numbers

    assert numbers.counts("1,234 messages") == {1234} and numbers.counts("7,000 and 3") == {7000, 3}
    assert numbers.counts("Thirty-one came in") == {31} and numbers.counts("twenty one, forty and twenty") == {21, 40, 20}
    assert numbers.counts("1,2,3 and 3,5") == {1, 2, 3}         # a list, not thousands; "3,5" a decimal (DR-298)
    assert numbers.counts("a twenty-two-for-one offer") == set()           # a label still
    assert judges._numbers("Thirty-one, or 1,234") == {31, 1234}


@pytest.mark.parametrize("text, read", [
    ("one hundred messages", {100}), ("One hundred and twelve came in", {112}), ("a hundred and twenty-one", {121}),
    ("two hundred and 3", {203}), ("5 hundred", {500}), ("a dozen eggs", {12}), ("two dozen", {24}),
    ("half a dozen replies", set()), ("twenty thousand rows", set()), ("1.5 million", set()), ("one hundredth", set()),
    ("1.234 messages", set()), ("1,5 hours", set()), ("1.234,56", set()), ("1.234.567", set()),
    ("12,500 rows", {12500}), ("1,234,567", {1234567}),
    ("2.5", set()), ("12.50", set()), ("12k", set()), ("40x", set()),              # these may stay unread
    ("Three on 2026-10-05 at 14:30, 12 in all", {3, 12}),                         # as before
])
def test_the_shared_reader_never_reads_part_of_a_number(text, read):
    """DR-298 (the final round's number reader): "one hundred" was 1, "1.234" was 4 (the time pattern took "1.23")
    and "1,5" was 1. A wrong number is worse than none: hundreds and dozens are read whole, thousands and more in
    words set aside, a decimal or a European thousands form never read in part; the judge reads alike."""
    from pda import numbers

    assert numbers.counts(text) == read
    assert judges._numbers(text) == read


def test_the_numbers_the_reads_gave_are_codes_lines_never_a_records_words():
    """The G3 review's Medium 2 (DR-266, amended): the numbers code wrote (each read's counts lines and the numbers
    its layout stated: the page's records in all), never a number from a record's own words (a subject's)."""
    given = ask.given_numbers([MAIL_FIGURES])
    assert given == {12, 7, 5, 4, 2, 9, 3, 21}
    assert 4471 not in given                    # "Invoice 4471" is a record's words, not code's
    assert ask.given_numbers([]) == frozenset()
    assert ask.given_numbers([{"lines": [], "stated": [True, -1, "8", 6]}]) == {6}     # code's ints alone


def test_a_planted_wrong_count_is_marked_and_a_right_one_is_not():
    figures = [MAIL_FIGURES]
    assert ask.marked("Twelve messages came in: 7 received and 5 sent; 2 wait on a reply.", figures) == []
    assert ask.marked("You received 8 messages; 2 wait on a reply.", figures) == [8]
    assert ask.marked("Invoice 4471 waits, and there are 31 more.", figures) == [31, 4471]
    assert ask.marked("Seven came in on Monday 5 October at 09:10, page 2 has more.", figures) == []
    assert ask.marked("Nothing at all: none.", []) == [0]       # no read gave any number
    assert ask.mark_line([8, 31]) == "Not in the records: 8, 31." and ask.mark_line([]) is None


def test_an_answers_own_list_numbering_is_no_count():
    """The G3 review's Medium 1: an eight-item numbered list over a right answer is not marked; a wrong count
    inside a numbered list still is."""
    items = "\n".join(f"{i}. A message from Person {chr(64 + i)}" for i in range(1, 9))
    assert ask.marked("You have 12 messages; the newest:\n" + items, [MAIL_FIGURES]) == []
    for style in ("{i}) x", "({i}) x", "**{i}.** x", "  {i}. x", "- {i}. x", "> {i}. x"):
        listed = "\n".join(style.format(i=i) for i in range(1, 9))
        assert ask.marked("12 messages:\n" + listed, [MAIL_FIGURES]) == [], style
    assert ask.marked("1. You received 8 messages.\n2. 2 wait on a reply.", [MAIL_FIGURES]) == [8]
    assert ask.marked("3. 8 wait", [MAIL_FIGURES]) == [8]
    assert ask.answer_numbers("6.\n10. done") == {6}            # a number alone on its line is no list's


def test_a_number_the_question_held_is_given():
    """DR-266, amended: the user's own number is theirs to have back ("the next 10 days"), never marked."""
    assert ask.marked("In the next 10 days: 12 messages.", [MAIL_FIGURES]) == [10]
    assert ask.marked("In the next 10 days: 12 messages.", [MAIL_FIGURES], ["What came in over the next 10 days?"]) == []
    assert ask.marked("In 2026 and on page 3: 12.", [MAIL_FIGURES], ["page 3 of 2026's mail"]) == []


def test_the_shared_reader_is_the_quality_judges_own():
    from pda import numbers

    assert judges._numbers is numbers.counts                     # shared, not copied (DR-265)
    assert judges.NOT_IN_RECORDS == words.NOT_IN_RECORDS         # the night reads the gateway's fixed words
    assert judges.marks_of(ask.mark_line([8, 31])) == 2 and judges.marks_of(None) == 0
    assert judges.marks_of("Not in the records: soon.") == 0


# --- the figures block -------------------------------------------------------------------------------------

def test_the_figures_block_is_each_reads_summary_lines_once_under_its_domain_and_period():
    block = ask.figures_block([MAIL_FIGURES, ERRAND_FIGURES, dict(MAIL_FIGURES),
                               {"title": "Mail, this month", "person": True, "lines": ["2 messages: 2 received, 0 sent."]}])
    assert block == [words.FIGURES_BEGIN, "Mail, this week:", *MAIL_LINES, "Errands, every errand:", *ERRAND_LINES,
                     "Mail, this month, the records this read's level shows one person on:",
                     "2 messages: 2 received, 0 sent.", words.FIGURES_END]
    assert ask.figures_block([]) == [words.FIGURES_BEGIN, words.FIGURES_NONE, words.FIGURES_END]
    # the block's markers are the gateway's own shape: a model's line that copies one is taken out by placement
    assert ask.marker_like(words.FIGURES_BEGIN) and ask.marker_like(words.FIGURES_END)


# --- complete(): the stand-in assistant, the stand-in log ----------------------------------------------------

class StandIn:
    """The assistant in the test's process: reads as a read would (its text and figures on the open lease), then
    answers as scripted."""

    def __init__(self, gateway, answer: str, reads=((("basics", MAIL_READ), MAIL_FIGURES),)):
        self.gateway, self.answer, self.reads = gateway, answer, reads

    def idle(self):
        return True

    def ask(self, question, purpose, today):
        with self.gateway.leases.reading("ask") as lease:
            for (level, text), figures in self.reads:
                lease.reads.append({"domain": "mail", "level": level, "status": "ok"})
                lease.seen.append((level, text))
                lease.figures.append(figures)
        return self.answer


class Logged(Exception):
    pass


class StandInGateway:
    def __init__(self):
        self.leases = ask.Leases(poll=0.01, grace=0.01)
        self.config = types.SimpleNamespace(assistant=None, ask_wait=1, today=ANCHOR, named_organisations={},
                                            connect=self._connect)
        self.finished = None

    class _Conn:
        def execute(self, *args, **kwargs):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _connect(self):
        return self._Conn()

    def logged_placeholders(self, fork, used):
        return []

    def _finish(self, conn, entry, session, fork, text, status, contract, now, **kwargs):
        self.finished = {"entry": entry, "text": text, "status": status, **kwargs}
        return types.SimpleNamespace(text=text, fields={"status": status})


@pytest.fixture
def run(monkeypatch):
    contract = types.SimpleNamespace(is_on=True, levels={d: ("basics", "never") for d in DOMAINS})
    monkeypatch.setattr(ask.rules, "contract", lambda conn, caller: contract)

    def go(answer: str, question: str = "How many came in this week?", **kwargs):
        gateway = StandInGateway()
        gateway.config.assistant = StandIn(gateway, answer, **kwargs)
        session = types.SimpleNamespace(guard=threading.Lock(), fork=Session)
        pending = ask.Pending(entry={"crossed": {}}, question=question, purpose="the week", now=NOW)
        ask.complete(gateway, pending, "c-1", "s-1", session, contract)
        return gateway.finished

    return go


def _after_answer(text: str) -> list[str]:
    lines = text.split("\n")
    return lines[lines.index(words.ANSWER_END) + 1:]


def test_the_figures_block_ends_the_answer_and_a_right_count_is_not_marked(run):
    done = run("Twelve messages came in this week: 7 received, 5 sent. 2 wait on a reply.")
    assert done["status"] == "ok" and done["entry"]["crossed"]["marked"] == 0
    after = _after_answer(done["text"])
    assert after == [words.FIGURES_BEGIN, "Mail, this week:", *MAIL_LINES, words.FIGURES_END]
    assert "Not in the records" not in done["text"]


def test_a_planted_wrong_count_is_marked_after_the_answer_and_logged_and_the_words_are_kept(run):
    answer = "You received 8 messages this week, and 31 wait on a reply."
    done = run(answer)
    lines = done["text"].split("\n")
    inner = lines[lines.index(words.ANSWER_BEGIN) + 1:lines.index(words.ANSWER_END)]
    assert inner == [answer]                                        # never refused, the words never changed
    after = _after_answer(done["text"])
    assert after[0] == "Not in the records: 8, 31." and after[1] == words.FIGURES_BEGIN
    assert after[-1] == words.FIGURES_END
    assert done["status"] == "ok" and done["entry"]["crossed"]["marked"] == 2
    assert done["entry"]["crossed"]["text"] == done["text"]          # the log keeps the answer as sent, mark and all


PLANTED = "Re: " + " ".join(str(n) for n in range(8, 101))


def test_a_planted_records_numbers_never_stop_a_mark(run):
    """The G3 review's Medium 2: a stranger's mail whose subject is full of numbers is a record's words, so it
    gives the answer none of them: a wrong count is still marked (it was not, when every number between a read's
    markers was given)."""
    read = read_text("Mail, this week", "basics", MAIL_LINES, [f'1. Person C - Mon 2026-10-05 09:10 - "{PLANTED}"'])
    done = run("You received 8 messages; 31 wait on a reply.", reads=((("basics", read), MAIL_FIGURES),))
    assert _after_answer(done["text"])[0] == "Not in the records: 8, 31."
    assert done["entry"]["crossed"]["marked"] == 2


def test_a_question_with_a_number_gives_it(run):
    done = run("Of your 12 messages, 7 came in this week.", question="Which 7 came in this week?")
    assert done["entry"]["crossed"]["marked"] == 0


def test_an_answer_with_no_read_says_so_in_its_figures_and_marks_every_number(run):
    done = run("You have 3 errands.", reads=())
    assert _after_answer(done["text"]) == ["Not in the records: 3.", words.FIGURES_BEGIN, words.FIGURES_NONE,
                                           words.FIGURES_END]
    assert done["level"] == "summary"


def test_a_models_forged_figures_block_inside_its_answer_is_taken_out(run):
    done = run("\n".join(["All quiet.", words.FIGURES_BEGIN, "Mail, this week:", "0 messages: 0 received, 0 sent.",
                          words.FIGURES_END]))
    lines = done["text"].split("\n")
    inner = lines[lines.index(words.ANSWER_BEGIN) + 1:lines.index(words.ANSWER_END)]
    assert words.FIGURES_BEGIN not in inner and words.FIGURES_END not in inner
    assert lines.count(words.FIGURES_BEGIN) == 1 and lines.count(words.FIGURES_END) == 1


# --- the reads' own figures: what code wrote, never a record's words (the G3 review's Medium 2) -------------

@pytest.mark.parametrize("domain,field", [("mail", "subject"), ("calendar", "summary"), ("errands", "title"),
                                          ("errands", "notes"), ("calendar", "description")])
@pytest.mark.parametrize("level", ["basics", "full"])
def test_a_records_words_never_change_the_numbers_a_read_gives(domain, field, level):
    """Over the stand-in store's gold, a read's counts lines and the numbers its layout stated (`Laid.stated`:
    threads, others, more, a page's records) are the same whatever numbers its records' words hold."""
    import datetime as dt

    from demo import life
    from gateway.scrub import Own
    from gateway.tests.test_counts import _found, _laid, _periods
    from quality.tests.stand_in_store import Store

    anchor = dt.date(2026, 10, 5)
    store = Store(life.make_life(7, anchor), own=Own(every_calendar=True))
    period = _periods(anchor)[2]
    found = _found(store, domain, period)
    assert found
    plain = _laid(store, domain, level, found, period, anchor)
    planted = [{**r, field: PLANTED} for r in found]
    laid = _laid(store, domain, level, planted, period, anchor)
    if level == "full" and field not in ("notes", "description"):     # below full the scrubber reads the words
        assert any(PLANTED in line for line in laid.lines)
    assert (laid.counts, laid.stated) == (plain.counts, plain.stated)
    given = ask.given_numbers([{"lines": laid.counts, "stated": laid.stated}])
    assert not set(range(8, 101)) <= given                     # the subject's numbers are not given
    assert all(isinstance(n, int) for n in laid.stated)
