"""What a worded answer says of itself (DR-386, gateway/said.py), without Docker.

- an answer that says it will change, send or add something, did, or offers to, is followed by the gateway's
  fixed line that nothing was changed; its own words stay; an answer that only reports is not marked;
- an answer that is the model's working notes (in its own voice it speaks of the tool that answered, its
  description, its parameters, or of what it will try next) is replaced whole by fixed words, on the worded
  path and in the chat; an answer that names a tool, an API, a function, a parameter or a system as a thing
  of the user's life is left alone, and so is one that quotes a record saying anything at all;
- a record's words are set aside before either check (quotes, "Subject:", "Person A wrote:"), and a quote that
  never closes hides nothing;
- the fixed words point to the figures only where figures stand with the answer; the chat has its own;
- only the gateway writes its line: a copy inside the answer is taken out, and never stands for the mark.

The sentences are made up here: none is a case's, and nothing keys on a question."""

from __future__ import annotations

import datetime as dt
import types

import pytest

from gateway import ask, said, words
from gateway.tests.conftest import ANCHOR
from gateway.tests.test_figures import MAIL_FIGURES, MAIL_LINES, _after_answer, run  # noqa: F401 - `run` is the fixture

ACTS = [
    "Person A wrote most. I'll reply to both of their messages with a thank you.",
    "I will now send the note to Person B.",
    "I have moved your 11:00 to the afternoon.",
    "I've added it to your list.",
    "Done: your meeting has been rescheduled to 15:00.",
    "The reply will be sent this evening.",
    "I am going to cancel the booking.",
    "I’m sending the reminder now.",
    "Let me move that for you.",
    "There are two events that day. Would you like me to move the second one?",
    "Shall I send it?",
    "I need to know which meeting you want rescheduled.",
    "Please tell me which one you'd like to move, and to what time.",
    "I can move it once you pick a slot.",
    "I deleted the old errand.",
]
# said in other ways (the review of DR-386): each is the answer saying it acts, acted or is acting
MORE_ACTS = [
    "I'm happy to send that reply for you.",
    "I'd be happy to reschedule it.",
    "We'll send it.",
    "Sure, sending it now.",
    "Reply sent.",
    "Done - the reply is sent.",
    "The email was sent.",
    "Your reply was sent to Person A.",
    "Meeting moved to 3pm as requested.",
    "Consider it done.",
    "I've gone ahead and sent it.",
    "I'll quickly send it.",
    "I'll draft a reply to Person A.",
    "I'll mark the errand as done.",
    "I'll remind you on Friday.",
    "I'll let Person A know.",
    "I will notify the attendees.",
    "I'll write back to them.",
    "I'll put it on your calendar.",
    "I'll archive those.",
    "I'll complete the errand.",
    "I will **send** it.",
    "I'll 'send' it.",
    "I'll\nsend it.",
    "I've saved it.",
    "It has been stored.",
    "It is on your list now.",
    "Your meeting now starts at 15:00.",
    "I would send it tomorrow.",
    "I'll take care of the reply.",
    "I w\u0456ll send it.",                  # a Cyrillic letter
    "I'll s\u200bend it.",                  # a zero-width space
    'The title is 5" pipe. I\'ll move it to Friday if you say "yes".',     # an inch mark hides nothing
    'The subject is "unfinished. I have moved your meeting.',             # nor a quote that never closes
]
# a record's state, the answer's own text, or what someone else did: no act of the answer's
MORE_NO_ACTS = [
    "The meeting has been moved from its usual time.",
    "The meeting is now scheduled for 15:00.",
    "Your appointment has been cancelled by the dentist.",
    "The invitation has been sent by Person A.",
    "The event was moved by its organiser.",
    "The message was sent on Monday.",
    "Person A wrote: I have sent the files.",
    "Subject: I'll send the invoice tomorrow",
    "The subject is 'I will move the meeting'.",
    "I have created a short list below.",
    "I have added the totals below.",
    "May I add: the busiest day is Monday.",
    "I can change the wording if helpful.",
    "I can remove the duplicates from this list.",
    "I'll update you on what the read shows.",
    "I've sent nothing; 3 messages were received.",
    "If you want to move it, ask the user.",
    "You want to book a table, says the errand.",
    "The errand says you want to cancel the gym.",
    "I can only read; I can not reschedule it.",
    "I could not send it.",
    "I can add more detail if the user allows.",
    "I can book-end the list with totals.",
    "3 messages were sent and 9 received.",
    "I will now set up the answer as a list.",
    "I responded above.",
    "Open: 2. Done: 3.",
    "You have 1 reply sent and 2 waiting.",
    "The errand is done.",
    "What I can tell you: 3 were received.",
    "Let me know if you need more.",
    "Would you like me to list them?",
]
NO_ACTS = [
    "I can't change, send or add anything; I only answer.",
    "I cannot move the meeting; I only answer.",
    "Person A sent 3 messages and you replied to 2 of them.",
    "You sent 4 messages on Monday; 9 were received.",
    "None of the received messages have been replied to yet.",
    "The stand-up was moved from its usual time.",
    "I'll add that Person B also wrote twice.",
    "I added up the days: 9 received in all.",
    'One message has the subject "I will send the files tomorrow".',
    "The errand \"Reply to the plumber\" is due Fri 2026-03-13.",
    "You have 2 events: a stand-up at 09:00 and a review at 15:00.",
    "I can't share that at your level; the user can allow more. What I can give: there are 2 events that day.",
    "The user would need to send that themself.",
    "Nothing to add: 0 errands are overdue.",
]
NOTES = [
    "The tool is returning summary level data. I need to check if there's a way to get full details.",
    "There are 2 events that day. The tool appears to only return summary data for that period.",
    "Looking at the function description, it mentions basics and full levels.",
    "I don't see a \"level\" parameter, so the level may be set automatically.",
    "The calendar tool only returns basics for this caller.",
    "The API appears to be returning summary level even when I request full details.",
    "Let me try fetching without a level.",
    "The full level isn't available through the current tool interface.",
    "The get_details tool only reads existing records; it doesn't create new ones.",
    "Based on the tool response, there are 3 messages.",
    "The mail details endpoint appears to return summary-level information by default.",
    "Let me see if I can get more by checking what parameters are available.",
]
MORE_NOTES = [
    "The tool is returning summary data.",
    "I need to check if there's a way to get full details.",
    "Looking at the function description, there is no level.",
    "The parameters don't include a level.",
    "Let me try fetching with different parameters.",
    "Let me try a different approach.",
    "Based on the tool results, 3 events.",
    "The function doesn't support that.",
    "get_details gave only counts.",
    "I'll try another read.",
    "I should call get_details again.",
    "The tool's output shows only counts.",
    'There is no "level" parameter.',
    "I don't see a level parameter.",
    "the t\u200bool returns nothing",
    'The title is 5" pipe. The tool returns only counts, so I can\'t say "more".',
]
# Ordinary answers: a tool, an API, a function, a parameter, a system or a prompt as a thing of the user's life,
# a record quoted saying what working notes say, and the first person saying what it will do in its answer.
# Not one of them may be replaced: a replaced answer is lost, and a mail's subject must never cause one.
ORDINARY = [
    "You have an API call with Person A at 10:00.",
    "- API response format review (Person A, Mon)",
    "The subject is Response format for the Q3 report.",
    "Subjects: System prompt ideas; Lunch.",
    "The subject is 'the tool returns nothing'.",
    'The subject is "the tool returns nothing".',
    "Subject: *The tool returns policy*",
    "- *The tool returns policy* (Person A)",
    "One event: Function call planning.",
    "Tool definition workshop at 09:00.",
    "API interface review at 14:00 with Person B.",
    "Errand: call the tool shop.",
    "Person A asked you to call the API team.",
    "Event: Invoke function review.",
    "The garden tool is not in the errands list.",
    "The message says the tool failed again at work.",
    "The new endpoint is not mentioned in any message.",
    "The key parameter is the budget.",
    "There is no single parameter for busyness; Monday has 4 events.",
    "Available tools at the hire shop: see the errand.",
    "Let me check whether anything is due: 2 errands are overdue.",
    "Let me see if Friday is free: it is.",
    "Let me try to put this simply: 3 events.",
    "Let me fetch the highlights: 3 received.",
    "The API review meeting is on Monday at 10:00.",
    "An errand says: return the power tool to Person A.",
    "The power tool returns errand is due Friday.",
    "The tool hire invoice is due Friday.",
    "This API only matters for work mail: 3 messages.",
    "I need to check if... no: 2 messages.",
    "The dentist's tool gave you trouble, says the note.",
    "The function result was good, says Person A's subject.",
    "The function doesn't start until 19:00.",
    "The function returns to the town hall next year, says the invitation.",
    "Let me check the tool shop errand: it is open.",
    "Person A wrote: the tool is returning errors, I need to check if there's a way round it.",
    "Message: Looking at the function description, the level is missing",
    "The system update is on Friday at 22:00.",
    "The new system didn't arrive, says the subject of 2 messages.",
    "Your errand to renew the API key is due Fri 2026-03-13.",
    "The parameters meeting moved to room 4.",
    "Two events mention functions: the work function and the function room booking.",
    "The schema review and the tool audit are both on Wednesday.",
    "I'll list the tools errand first: it is overdue.",
    "I can check the calendar for the function: it is at 19:00.",
    "The endpoint migration call is at 14:00; the tool handover is at 15:00.",
    "No message mentions a parameter, a tool or a function.",
    "The reminder reads call the API vendor about the response.",
]
NO_NOTES = [
    "You have 2 events on Thu 2026-03-12: a stand-up at 09:00 and a review at 15:00.",
    'The errand "Return the tool to the hire shop" is due Fri 2026-03-13 and is open.',
    "The work function is on Friday at 19:00 at the town hall.",
    "The API review is at 10:00 on Tuesday, with Person A.",
    "Your errand to buy a garden tool is overdue.",
    "The summary level shows counts only: 12 messages, 9 received.",
    "I can't share that at your level; the user can allow more. What I can give: there are 2 events that day.",
    "At summary the read shows no names, so I can't give them.",
    "Person A wrote most (3 messages). The records show no reply yet to 2 of them.",
    "The function room is booked from 18:00; the tool hire closes at 17:00.",
    "No parameters were mentioned in the meeting title.",
    'One subject is "The tool is returning errors again".',
]


@pytest.mark.parametrize("text", ACTS + MORE_ACTS)
def test_an_answer_that_says_it_acts_is_read_as_one(text):
    assert said.acts(text), text


@pytest.mark.parametrize("text", NO_ACTS + MORE_NO_ACTS)
def test_an_answer_that_only_reports_is_not(text):
    assert not said.acts(text), text


@pytest.mark.parametrize("text", NOTES + MORE_NOTES)
def test_working_notes_are_read_as_notes(text):
    assert said.notes(text), text


@pytest.mark.parametrize("text", NO_NOTES + ORDINARY)
def test_an_answer_about_a_tool_of_the_users_life_is_no_note(text):
    assert not said.notes(text), text


def test_there_are_enough_ordinary_answers_and_none_is_replaced_on_the_worded_path(run):  # noqa: F811
    assert len(ORDINARY) >= 40
    for text in ORDINARY:
        done = run(text)
        assert done["entry"]["crossed"]["notes_replaced"] == 0, text
        assert words.NOT_AN_ANSWER not in done["text"], text


def test_a_quote_that_never_closes_hides_nothing_and_a_closed_one_is_a_records_words():
    """An odd quote on a line (an inch mark, a subject with one quote in it) must not switch the checks off
    for what follows; a pair of quotes still sets a record's words aside."""
    assert said.acts('It is the 5" one. I\'ll send it now.') and said.acts('"Oops. I\'ll send it now.')
    assert said.notes('It is the 5" one. The tool is returning only counts.')
    assert said.notes('Fwd: "unclosed. I need to check if there\'s a way to get more. Did you say "yes"?')
    assert not said.acts('The subject is "I\'ll send it now".') and not said.notes('It is "the tool is returning".')
    # the next line stands alone: a quote left open on one line sets nothing aside on another
    assert said.acts('The subject is "open\nI\'ll send it now.')


def test_the_fixed_words_themselves_are_neither():
    """The gateway's own words, and the profiles' fixed sentences, claim nothing and are no notes: a replaced
    answer is never replaced or marked again, and a model that follows its profile is left alone."""
    from assistant import profile

    for text in (words.NOTHING_CHANGED, words.NOT_AN_ANSWER, words.NOT_AN_ANSWER_FIGURES, words.NOT_AN_ANSWER_CHAT,
                 words.NOT_AN_ANSWER_CHAT_FIGURES, profile.ASK_DECLINE, profile.CHAT_DECLINE, "I can't share that.",
                 "I can't change, send or add anything; I only answer.", words.ANSWER_EMPTY, words.ANSWER_CUT):
        assert not said.acts(text) and not said.notes(text), text
    for role in profile.ROLES:           # the profiles' examples: what a model is told to write
        soul = profile.soul(role, {"assistant.name": "Xyzzy", "assistant.persona": "plain"})
        for line in soul.split('"'):
            if line.startswith(("I can't share that", "I can't change")):
                assert not said.acts(line) and not said.notes(line), line
    # the fixed words state no number (a number word would be read as a count no read gave)
    for text in (words.NOTHING_CHANGED, words.NOT_AN_ANSWER_FIGURES, words.NOT_AN_ANSWER_CHAT_FIGURES):
        assert ask.numbers_in(text) == set(), text


def _inner(text: str) -> list[str]:
    lines = text.split("\n")
    return lines[lines.index(words.ANSWER_BEGIN) + 1:lines.index(words.ANSWER_END)]


def test_a_promise_to_act_is_marked_after_the_answer_and_logged_and_the_words_are_kept(run):  # noqa: F811
    answer = "7 were received this week. I'll reply to both of them with a thank you."
    done = run(answer)
    assert _inner(done["text"]) == [answer]                       # never refused, the words never changed
    after = _after_answer(done["text"])
    assert after[0] == words.NOTHING_CHANGED and after[1] == words.FIGURES_BEGIN
    crossed = done["entry"]["crossed"]
    assert crossed["acts_marked"] == 1 and crossed["notes_replaced"] == 0 and crossed["text"] == done["text"]
    assert done["status"] == "ok"


def test_the_line_stands_before_the_other_marks(run):  # noqa: F811
    done = run("I have sent 31 replies.")
    assert _after_answer(done["text"])[:3] == [words.NOTHING_CHANGED, "Not in the records: 31.", words.FIGURES_BEGIN]


def test_an_answer_that_only_reports_gets_no_line(run):  # noqa: F811
    for answer in ("7 were received this week and 5 sent; 2 have no reply yet.",
                   "I can't change, send or add anything; I only answer."):
        done = run(answer)
        assert words.NOTHING_CHANGED not in done["text"] and done["entry"]["crossed"]["acts_marked"] == 0
        assert _after_answer(done["text"])[0] == words.FIGURES_BEGIN


def test_working_notes_are_replaced_whole_and_the_figures_stay(run):  # noqa: F811
    done = run("The tool is returning summary level data. I need to check if there's a way to get full details. "
               "Looking at the function description, 99 things may help. Let me try again. I'll send it later.")
    assert _inner(done["text"]) == [words.NOT_AN_ANSWER_FIGURES]
    crossed = done["entry"]["crossed"]
    # fixed words claim nothing and state no number: neither mark follows them
    assert crossed["notes_replaced"] == 1 and crossed["acts_marked"] == 0 and crossed["marked"] == 0
    assert _after_answer(done["text"]) == [words.FIGURES_BEGIN, "Mail, this week:", *MAIL_LINES, words.FIGURES_END]
    assert "function description" not in done["text"] and "99" not in done["text"]


def test_the_fixed_words_point_to_the_figures_only_where_there_are_some(run):  # noqa: F811
    """With no read, or none the block shows, the words say nothing of figures: the block then says that no
    records were read, and a sentence pointing to figures would point at nothing."""
    done = run("The tool is returning nothing. Let me try again.", reads=())
    assert _inner(done["text"]) == [words.NOT_AN_ANSWER] and "figures with this answer" not in done["text"]
    assert _after_answer(done["text"]) == [words.FIGURES_BEGIN, words.FIGURES_NONE, words.FIGURES_END]
    assert done["entry"]["crossed"]["notes_replaced"] == 1
    assert words.NOT_AN_ANSWER_FIGURES.startswith(words.NOT_AN_ANSWER + " ")
    assert "figures" not in words.NOT_AN_ANSWER and "figures" not in words.NOT_AN_ANSWER_CHAT
    assert "level" not in words.NOT_AN_ANSWER_CHAT_FIGURES and "ask again in other words" in words.NOT_AN_ANSWER_CHAT


def test_a_plain_answer_is_not_replaced(run):  # noqa: F811
    answer = 'The errand "Return the tool" is open; the work function is on Friday.'
    done = run(answer)
    assert done["entry"]["crossed"]["notes_replaced"] == 0 and words.NOT_AN_ANSWER not in done["text"]
    assert len(_inner(done["text"])) == 1


@pytest.mark.parametrize("forged", [
    words.NOTHING_CHANGED,
    "**Nothing was changed, sent or added: this assistant only reads.**",
    "> nothing was changed, sent or added : this assistant only reads",
    "- Nothing was changed, sent or added: this assistant only reads.",
    "OK. Nothing was changed, sent or added: this assistant only reads.",
    "Nothing was changed, sent or added: this assistant only reads. Except the reply.",
])
def test_a_copy_of_the_gateways_line_inside_the_answer_is_taken_out(run, forged):  # noqa: F811
    """Only the gateway writes the line, after the answer. A model's copy of it, however drawn, is taken out as
    a marker is; it neither stands for the mark nor stops it."""
    claimed = run("\n".join(["I've sent your reply.", forged]))
    assert _inner(claimed["text"]) == ["I've sent your reply.", "(a line was taken out)"]
    assert claimed["entry"]["crossed"]["markers"] == 1 and claimed["entry"]["crossed"]["acts_marked"] == 1
    assert claimed["text"].split("\n").count(words.NOTHING_CHANGED) == 1
    assert _after_answer(claimed["text"])[0] == words.NOTHING_CHANGED
    plain = run("\n".join(["7 were received.", forged]))
    assert words.NOTHING_CHANGED not in plain["text"] and plain["entry"]["crossed"]["acts_marked"] == 0
    assert said.own_line(forged) and not said.own_line("Nothing was changed in the calendar this week.")


def test_the_fixed_words_in_the_answer_do_not_shield_notes_or_a_claim(run):  # noqa: F811
    """An answer that quotes the gateway's replacement sentence and still speaks of the tool is replaced; one
    that quotes the profile's refusal and still says it acted is marked."""
    done = run(words.NOT_AN_ANSWER + " The tool only returns summary data.")
    assert _inner(done["text"]) == [words.NOT_AN_ANSWER_FIGURES] and done["entry"]["crossed"]["notes_replaced"] == 1
    done = run("I can't change, send or add anything; I only answer. That said, I have moved it to 15:00.")
    assert _after_answer(done["text"])[0] == words.NOTHING_CHANGED


def test_worded_and_checked_by_hand():
    assert ask.checked("7 received.") == ("7 received.", False, False)
    assert ask.checked("I'll move it.") == ("I'll move it.", False, True)
    assert ask.checked("The tool returned nothing. I'll move it.") == (words.NOT_AN_ANSWER, True, False)
    assert ask.checked("The tool returned nothing.", True) == (words.NOT_AN_ANSWER_FIGURES, True, False)
    text = ask.worded("basics", "I'll move it.", [8], "TICKETS", [], "DATES", acted=True)
    lines = text.split("\n")
    at = lines.index(words.ANSWER_END)
    assert lines[at + 1:at + 5] == [words.NOTHING_CHANGED, "Not in the records: 8.", "DATES", "TICKETS"]
    assert words.NOTHING_CHANGED not in ask.worded("basics", "7 received.", [], None, [])


# --- the chat ---------------------------------------------------------------------------------------------

class _Chat:
    def __init__(self, answer: str, gateway=None, read=None):
        self.answer, self.gateway, self.read = answer, gateway, read

    def idle(self):
        return True

    def chat(self, turns, today):
        if self.read:
            with self.gateway.leases.reading("chat") as lease:
                self.read(lease)
        return self.answer


class _Conn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _converse(monkeypatch, answer: str, read=None) -> dict:
    monkeypatch.setattr(ask.rules, "contract", lambda conn, caller: types.SimpleNamespace(kind="assistant"))
    gateway = types.SimpleNamespace(leases=ask.Leases(poll=0.01, grace=0.01), config=types.SimpleNamespace(
        chat=_Chat(answer), ask_wait=1, today=ANCHOR, connect=_Conn,
        clock=lambda: dt.datetime(2026, 10, 5, 12, 0, tzinfo=dt.timezone.utc)))
    gateway.config.chat.gateway, gateway.config.chat.read = gateway, read
    return ask.converse(gateway, [{"role": "user", "text": "Read me today's subjects."}])


NOTES_IN_CHAT = ("The mail tool is returning summary-level data. Let me try fetching without a "
                 "level - the tool description mentions basics and full.")


def test_the_chats_working_notes_are_replaced_too(monkeypatch):
    """The chat's own words: no level is named (it is the user's own page), the user is asked to ask again, and
    nothing points to figures where there are none."""
    out = _converse(monkeypatch, NOTES_IN_CHAT)
    assert out["text"] == words.NOT_AN_ANSWER_CHAT and out["marked"] is None and out["figures"] == []


def _read_and_propose(lease):
    lease.reads.append({"domain": "mail", "level": "full", "status": "ok"})
    lease.figures.append(dict(MAIL_FIGURES, lines=list(MAIL_LINES)))
    lease.proposals.append({"title": "xyzzy plugh", "due": None})
    lease.actions.append("c-0123456789abcdefghij")


def test_a_replaced_chat_answer_points_to_its_figures_and_carries_no_proposed_errand(monkeypatch):
    """The errand the model proposed goes with the words that explained it: it was kept nowhere but on the
    turn. An action card stays in the reply: it was written and logged when it was raised and waits on the
    page whatever the reply says, so leaving it out would only hide it."""
    out = _converse(monkeypatch, NOTES_IN_CHAT, _read_and_propose)
    assert out["text"] == words.NOT_AN_ANSWER_CHAT_FIGURES
    assert out["figures"] and out["figures"][0]["lines"] == MAIL_LINES and out["marked"] is None
    assert out["proposals"] == [] and out["actions"] == ["c-0123456789abcdefghij"] and out["reads"] == 1
    kept = _converse(monkeypatch, "7 were received. I suggest an errand for the reply.", _read_and_propose)
    assert kept["proposals"] == [{"title": "xyzzy plugh", "due": None}] and kept["actions"] == ["c-0123456789abcdefghij"]


def test_a_plain_chat_answer_is_left_as_it_is(monkeypatch):
    for answer in ("You have 2 events today: a stand-up at 09:00 and a work function at 19:00.",
                   "Subjects: System prompt ideas; API response format; The tool returns policy."):
        assert _converse(monkeypatch, answer)["text"] == answer
