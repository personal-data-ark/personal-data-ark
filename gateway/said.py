"""What a worded answer says of itself, read by code after it is placed (DR-386). Two things a small model
does that no level or placeholder catches, since neither leaks a record:

    acts(text)    the answer says it will change something, did, or offers to ("I'll reply to both", "Your
                  meeting has been moved", "Would you like me to move it?", "which one you want rescheduled").
                  Nothing on the worded path can add, change, send or delete: the gateway says so after the
                  answer in fixed words (`words.NOTHING_CHANGED`), and the answer's own words stay as they are.
    notes(text)   the answer is the model's working notes: it speaks, in its own voice, of the machinery that
                  answered ("The tool appears to only return summary data", "Looking at the function
                  description", "I don't see a level parameter", "Let me try a different approach"). Such a text
                  answers nothing, so it is replaced whole by fixed words (`words.NOT_AN_ANSWER`).

Both read the answer's own words and nothing else: no record, no question, no case. A record's words are set
aside first (`_own_words`): what stands between quotes, what follows "Subject:", "Event:", "Errand:" or
"Person A wrote:" on a line, and what a subject or a message is said to say. A subject that reads "I sent the
files" claims nothing, and one that reads "the tool returns nothing" is no working note.

A mark that fires where it need not adds one true line. A replacement that fires where it need not loses an
answer, and a mail's subject must never be able to cause one. So `notes` needs a frame, never a word: the
assistant's own tool as the subject of a verb of returning ("the tool is returning", "the function doesn't
support"), its description or result looked at ("based on the tool results"), or the first person working
aloud on its next read ("let me try fetching with different parameters", "I need to check if there's a
way"). "An API call at 10:00", "Tool definition workshop", "the garden tool", "the key parameter is the
budget" and "let me check whether anything is due" are an answer's words about the user's life."""

from __future__ import annotations

import re

from gateway import words
from gateway.scrub import fold, normalise, skeleton

_AP = "'"                    # every apostrophe is read as this one (`_own_words`)

# --- the answer's own words -------------------------------------------------------------------------------

_CURLY = re.compile(r"“[^”\n]{0,300}”")
_SINGLE = re.compile(r"(?<![\w'])'(?=\S)([^'\n]{0,300}?)(?<=\S)'(?![\w'])")
_EMPHASIS = re.compile(r"(?<![\w*_])(\*{1,3}|_{1,3})(?=\S)([^*_\n]{1,300}?)(?<=\S)\1(?![\w*_])")
_MARKS = re.compile(r"[*`]+|(?<!\w)_+|_+(?!\w)")
# a line that gives a record's words after a colon: all that follows on the line is the record's
_LEAD = re.compile(r"(?i)(?:^|(?<=[\s(>*_-]))(?:subjects?|titles?|events?|errands?|messages?|e-?mails?|mails?|"
                   r"meetings?|reminders?)[*_]*\s*:[^\n]*"
                   r"|\b(?:wrote|writes|says?|said|reads?|asks?|asked|titled|called|named|replied|answered)[*_]*\s*:"
                   r"[^\n]*")
# a record said to say something: the rest of the sentence is the record's
_REPORTED = re.compile(r"(?i)\b(?:(?:subjects?|titles?|headings?)(?:\s+lines?)?\s+(?:is|are|was|were|says?|said|reads?)"
                       r"|(?:messages?|e-?mails?|mails?|errands?|events?|notes?|reminders?|invites?|invitations?|he|she|"
                       r"they|person\s+[a-z]{1,3})\s+(?:says?|said|reads|wrote|writes|asks?|asked|mentions?|mentioned))\b"
                       r"[^.!?;\n]*")


def _straight(line: str) -> str:
    """A line with what stands between straight double quotes set aside. A quote opens after a space and
    closes after a word; where a line's quotes do not pair up (an inch mark, a quote never closed), nothing
    on it is set aside: an odd quote must not hide the rest of the answer from the checks."""
    spans, opened = [], None
    for m in re.finditer('"', line):
        at = m.start()
        opens = (at == 0 or not (line[at - 1].isalnum() or line[at - 1] == "_")) and at + 1 < len(line) \
            and not line[at + 1].isspace()
        closes = at > 0 and not line[at - 1].isspace() and not (at + 1 < len(line) and line[at + 1].isalnum())
        if opened is None and opens:
            opened = at
        elif opened is not None and closes:
            spans.append((opened, at + 1))
            opened = None
        else:
            return line
    if opened is not None:
        return line
    for first, last in reversed(spans):
        line = line[:first] + ' "" ' + line[last:]
    return line


def _own_words(text: str, emphasis: bool = False) -> str:
    """The answer's own words: a record's words set aside (the module's words say which). One quoted word is
    kept ('a "level" parameter' reads as `""`, "a 'level' parameter" as the word). `emphasis`: whether words
    in Markdown's emphasis are a record's too (a title in a list, for `notes`); otherwise only the marks go
    ("I will **send** it" says what it says)."""
    plain = fold(normalise(text or "")).replace("’", "'").replace("‘", "'").replace("`", "'")
    out = []
    for line in plain.split("\n"):
        line = _LEAD.sub(" ", line)
        line = _straight(_CURLY.sub(' "" ', line))
        line = _SINGLE.sub(lambda m: ' "" ' if re.search(r"\s", m.group(1)) else m.group(1), line)
        if emphasis:
            line = _EMPHASIS.sub(lambda m: ' "" ' if re.search(r"\s", m.group(2)) else m.group(2), line)
        line = _REPORTED.sub(" ", _MARKS.sub("", line))
        out.append(line)
    return "\n".join(out)


# --- acts --------------------------------------------------------------------------------------------------

_END = r"(?![-\w])"
# what is done to the answer's own text is no act: "I can change the wording", "I have created a short list"
_TEXT = (r"(?!\s+(?:(?:the|this|that|a|an|my|more|some|any|extra|further|these|those|short|brief|quick)\s+)*"
         r"(?:[\w-]+\s+)?(?:wording|phrasing|answer|lists?|details?|summary|duplicates|format|order|totals?|counts?|"
         r"context|explanation|table|overview|breakdown)\b)")
_OBJECT = r"(?:(?:it|that|this|them|you|him|her|everyone|person\s+\w+|(?:the|your|a|an)\s+[\w-]+)\s+)"
# What can be done to a record, a message or the calendar: none of it on the worded path.
_DO = (rf"(?:(?:change|add(?!\s*[:,]|\s+(?:that|up|here)\b)|remove|create|update(?!\s+you\b)|set\s+up|delete|rename|save)"
       rf"{_END}{_TEXT}"
       r"|(?:send|resend|reply|respond|write\s+back|move|reschedule|cancel|book|schedule|forward|email|postpone|draft|"
       r"archive|notify|remind(?!\s+you\s+that\b)|store|invite|(?:tell|inform)(?=\s+(?:him|her|them|everyone|person\s+\w+)\b)|take\s+care\s+of|"
       r"complete(?=\s+(?:the|your|that|this|it)\b)"
       rf"|mark\s+{_OBJECT}{{1,2}}?as|let\s+{_OBJECT}{{1,2}}?know|put\s+{_OBJECT}{{1,2}}?(?:on|in|into)\s+(?:your|the))"
       rf"{_END})")
_PAST_TEXT = r"changed|added(?!\s+up\b)|removed|created|updated(?!\s+you\b)|set\s+up|deleted|renamed|saved"
_PAST_REST = (r"sent|resent|replied|responded|written\s+back|wrote\s+back|moved|rescheduled|cancelled|canceled|booked|"
              r"scheduled|forwarded|emailed|postponed|drafted|archived|notified|reminded|stored|invited|taken\s+care\s+of|"
              rf"completed|marked\s+{_OBJECT}{{1,2}}?as|let\s+{_OBJECT}{{1,2}}?know|"
              rf"put\s+{_OBJECT}{{1,2}}?(?:on|in|into)\s+(?:your|the)")
# said of the answer's own text ("below", "above"), or of nothing ("I've sent nothing")
_NOT_DONE = r"(?!\s+(?:nothing|none|no|not)\b)(?![^.!?\n]*\b(?:below|above)\b)"
_DONE = rf"(?:(?:{_PAST_TEXT}){_END}{_TEXT}|(?:{_PAST_REST}){_END})"
_SOFT = (r"(?:(?:now|just|also|then|already|go\s+ahead\s+and|gone\s+ahead\s+and|went\s+ahead\s+and|(?!reply\b)[a-z]+ly)"
         r"\s+)*")
_THING = (r"(?:it|that|this|they|(?:the|your|a|an|both|these|those)\s+(?:[\w:-]+\s+){0,2}?(?:reply|replies|answer|message|"
          r"messages|email|emails|mail|errand|errands|meeting|meetings|event|events|appointment|appointments|invite|"
          r"invitation|change|changes|request|reminder|note|booking|draft))")
_STARTS = r"(?:^|(?<=[.!?:;\n-])\s*|(?<=[.!?:;\n-]\s))"
_ACTS = re.compile(
    r"(?i)"
    # it will: "I'll reply to both", "I will now send", "I am going to move", "let me add", "I can move it",
    # "I'd be happy to reschedule it", "we'll send it"
    rf"\b(?:I{_AP}?ll|we{_AP}ll|I\s+will|we\s+will|I\s+shall|I{_AP}d|I\s+would(?!n)|I{_AP}m\s+going\s+to|"
    rf"I\s+am\s+going\s+to|we\s+can(?!{_AP}t|not)|I\s+can(?!{_AP}t|not|\s+only)|I\s+could(?!n)|let\s+me|"
    rf"I(?:{_AP}m|\s+am|{_AP}d\s+be|\s+would\s+be)\s+(?:happy|glad|able|ready|pleased)\s+to)(?!\s+(?:not|never)\b)\s+"
    rf"{_SOFT}{_DO}"
    # it did: "I've sent", "I have moved", "I replied", "I've gone ahead and sent it"
    rf"|\b(?:I|we)(?:{_AP}ve|\s+have|\s+had)?\s+{_SOFT}{_DONE}{_NOT_DONE}"
    # it is doing it: "I am sending", "Sure, sending it now"
    rf"|\b(?:I{_AP}m|I\s+am|we{_AP}re|we\s+are)\s+{_SOFT}(?:sending|replying|moving|rescheduling|changing|adding|"
    rf"deleting|removing|cancelling|canceling|booking|scheduling|updating|creating|forwarding|emailing|postponing|"
    rf"archiving|saving|drafting)\b{_TEXT}"
    r"|\b(?:sending|replying|moving|rescheduling|cancelling|canceling|forwarding|booking|adding|deleting|removing|"
    r"updating|archiving|saving)\s+(?:it|that|this|them|(?:the|your)\s+[\w-]+)\s+(?:now|right\s+away|right\s+now|"
    r"straight\s+away|for\s+you)\b"
    # it is done, or will be: "your meeting has been moved", "the reply will be sent". A record's state is no
    # act of the answer's: never "replied" ("none of the messages have been replied to"), never with who did it
    # ("cancelled by the dentist") or what it was before ("moved from its usual time")
    rf"|\b{_THING}\s+(?:(?:has|have)\s+{_SOFT}been|will\s+{_SOFT}be)\s+(?!repl|respon){_DONE}(?!\s+from\b)"
    r"(?![^.!?\n]*\bby\b)"
    # "is now moved", "the reply is sent", "the email was sent": only where the sentence says no when, where
    # from or by whom, which a record's state would; "is scheduled", "is cancelled" are a record's state
    rf"|\b{_THING}\s+(?:is|are)\s+now\s+(?!scheduled|booked|set\b|repl|respon|completed|saved|stored|marked)"
    rf"{_DONE}(?!\s+from\b)(?![^.!?\n]*\bby\b)"
    rf"|\b{_THING}\s+(?:is|are|was|were)\s+(?:sent|forwarded|rescheduled|moved|deleted|updated|added|created)\b"
    r"(?![^.!?\n]*\b(?:by|on|at|in|last|yesterday|today|ago|before|after|during|since|from)\b)"
    # "Reply sent.", "Sent.", "Done.", "Consider it done.", "Meeting moved to 3pm as requested."
    rf"|{_STARTS}(?:(?:the\s+|your\s+)?(?:reply|replies|message|email|invite|invitation|reminder|response|errand|"
    r"event|meeting|draft)\s+)?(?:sent|added|created|saved|stored|moved|rescheduled|cancelled|canceled|deleted|"
    r"updated|forwarded|booked)(?=\s*(?:[.!]|\Z|\n))"
    rf"|{_STARTS}(?:all\s+)?done\s*(?:[.!]|\s-\s|,)|\bconsider\s+(?:it|that)\s+done\b"
    r"|\b(?:sent|moved|rescheduled|cancelled|canceled|added|deleted|updated|forwarded|booked|created)\b[^.!?\n]*"
    r"\bas\s+(?:you\s+)?(?:requested|asked)\b"
    # what it left behind: "it is on your list now", "your meeting now starts at 15:00"
    r"|\bon\s+your\s+(?:list|calendar)\s+now\b|\bnow\s+on\s+your\s+(?:list|calendar)\b"
    r"|\bnow\s+(?:starts|begins|ends)\s+(?:at|on)\b"
    # it offers to, or asks how: "would you like me to move it", "shall I send", "which one you want rescheduled"
    rf"|\b(?:would\s+you\s+like|do\s+you\s+want|did\s+you\s+want|want|shall|should|can|could|may)\s+(?:me|I)\s+(?:to\s+)?"
    rf"{_SOFT}{_DO}"
    rf"|\byou(?:{_AP}d|\s+would)?\s+(?:like|want|wish|prefer|need)\s+me\s+to\s+{_SOFT}{_DO}"
    rf"|\byou(?:{_AP}d|\s+would)?\s+(?:like|want|wish|prefer)\s+(?:(?:it|this|that|them|one)\s+)?(?:{_PAST_TEXT}|{_PAST_REST})"
    rf"{_END}"
    rf"|\b(?:would|do|did)\s+you\s+(?:like|want|wish)\s+to\s+{_DO}"
    rf"|\bwhich\s+(?:[\w-]+\s+){{0,2}}?you(?:{_AP}d|\s+would)?\s+(?:like|want|wish)\s+(?:me\s+)?to\s+{_DO}")


def acts(text: str) -> bool:
    """Whether the answer says it will change, send, add or delete something, did, or offers to."""
    return bool(_ACTS.search(_own_words(text)))


# --- notes -------------------------------------------------------------------------------------------------

# The assistant's own tool, named as a model names it: bare, or by what it reads. "The garden tool", "the
# power tool", "the new endpoint" are things of the user's life.
_KIND = r"(?:(?:mail|calendar|errands?|details|get_details|read|current|same|underlying|available)\s+){0,2}"
_TOOL = rf"\b(?:the|this|that|my)\s+{_KIND}(?:tool|endpoint|api)\b(?:{_AP}s)?"
_FUNCTION = rf"\b(?:the|this|that|my)\s+{_KIND}function\b(?:{_AP}s)?"
_GIVE = r"(?:return|give|show|provide|support|allow|accept|include|expose|offer)"
_ONLY = r"(?:(?:only|just|still|currently|always|also|not)\s+)*"
_I = (rf"\b(?:I{_AP}?ll|I\s+will|I\s+should|I\s+need\s+to|I\s+have\s+to|I\s+must|I\s+can|I\s+could|I\s+might|"
      rf"I{_AP}m\s+going\s+to|I\s+am\s+going\s+to|let\s+me|let{_AP}s)\s+(?:(?:now|just|also|then|first)\s+)*")
_PART = (r"(?:description|signature|response|responses|output|outputs|results?|schema|definition|parameters?|"
         r"documentation|docs)")
_NAMED = rf"(?:\"\"|{_AP}?[\w-]+{_AP}?)"
_NOTES = re.compile(
    r"(?i)"
    # the tool as what answered: "the tool is returning", "the calendar tool only returns", "get_details gave
    # only counts", "the API appears to be returning". Never "the tool returns to Person A"
    rf"(?:{_TOOL}|\bget_details)\s+{_ONLY}(?:is\s+{_ONLY}(?:returning|giving|showing|providing|limited|restricted)\b"
    rf"|(?:appears?|seems?)\s+to\s+{_ONLY}(?:{_GIVE}|be\s+(?:returning|giving|showing|limited|restricted)|default|"
    rf"have\s+no)\b"
    rf"|(?:returns?|returned)\b(?!\s+to\b)|(?:gives?|gave|shows?|showed|provides?|provided)\s+(?:me\s+)?(?:only|just|"
    rf"no|back|nothing|an?\s+error)\b|supports?\b|reads?\s+(?:only|just)\b|only\s+reads?\b"
    rf"|(?:doesn{_AP}t|does\s+not|didn{_AP}t|did\s+not|won{_AP}t|will\s+not|can{_AP}t|cannot|can\s+only|may\s+not|"
    rf"might\s+not)\s+{_GIVE}\b|has\s+no\s+(?:[\w\"{_AP}-]+\s+)?(?:parameter|option|argument|way)\b|defaults?\s+to\b"
    r"|refused\b|rejected\b|responded\s+with\b)"
    # "the function" is also an evening at the town hall: only with a verb of returning or supporting
    rf"|{_FUNCTION}\s+{_ONLY}(?:is\s+{_ONLY}returning\b|(?:returns?|returned)\b(?!\s+to\b)"
    rf"|(?:doesn{_AP}t|does\s+not|didn{_AP}t|did\s+not)\s+(?:return|support)\b"
    rf"|(?:appears?|seems?)\s+to\s+{_ONLY}(?:return|support|be\s+returning)\b)"
    # its description or its result, looked at or as what says something
    rf"|\b(?:looking\s+at|based\s+on|according\s+to|from|checking|reviewing)\s+(?:the|this|my)\s+{_KIND}"
    rf"(?:tool|function|api|endpoint)(?:{_AP}s)?\s+{_PART}\b"
    rf"|\b(?:the|this|my)\s+{_KIND}(?:tool|function|api|endpoint)(?:{_AP}s)?\s+(?:{_PART}|interface)\s+(?:shows?|says?|"
    rf"mentions?|lists?|includes?|indicates?|only|just|doesn{_AP}t|does\s+not|didn{_AP}t|did\s+not|has\s+no|gives?|"
    r"contains?|returned|returns?|is\s+(?:empty|limited|only))\b"
    rf"|\b(?:isn{_AP}t|is\s+not|not|aren{_AP}t|are\s+not)\s+available\s+(?:through|via|from|in|with)\s+(?:the|this)\s+"
    rf"{_KIND}(?:tool|function|api|endpoint)\b"
    # the first person working aloud on its next read: never an answer
    rf"|{_I}(?:try|retry)\s+(?:again|once\s+more|another|a\s+different|a\s+new|different|other|with|without|fetching|"
    r"reading|calling|querying|requesting|getting|using|checking|passing|setting)\b"
    rf"|{_I}(?:check|see|find\s+out)\s+(?:if|whether)\s+(?:I\s+can|there{_AP}s\s+a|there\s+is\s+a|there\s+are\s+other|"
    r"the\s+(?:tool|function|api)\b|it\s+(?:supports?|accepts?|allows?|is\s+possible)|another|a\s+different)"
    rf"|{_I}(?:call|use|invoke|query|run|try|re-?read\s+with)\s+(?:[\w-]+\s+){{0,3}}?(?:(?:the\s+(?:tool|function|"
    r"api|endpoint)|get_details)(?=\s*(?:[.!?)]|$|again\b|with\b|once\b|directly\b|differently\b))"
    r"|(?:different|other|more|the\s+same)\s+parameters\b)"
    # its parameters
    rf"|\bI\s+(?:don{_AP}t|do\s+not|can{_AP}t|cannot|didn{_AP}t|did\s+not)\s+(?:see|find)\s+(?:a|an|any|the)\s+"
    rf"(?:{_NAMED}\s+)?(?:parameter|argument|option)\b"
    rf"|\bthere\s*(?:is|{_AP}s|isn{_AP}t|are)\s+no(?:t)?\s+(?:a\s+|an\s+|any\s+)?(?:\"\"|level|detail|period|page|"
    r"domain|person|full|basics|summary)\s+(?:parameter|argument|option)\b"
    rf"|\bthe\s+(?:available\s+)?parameters?\s+(?:don{_AP}t|do\s+not|doesn{_AP}t|does\s+not)\s+(?:include|allow|support|"
    r"have|accept)\b|\b(?:what|which)\s+parameters\s+(?:are|is)\s+available\b")


def notes(text: str) -> bool:
    """Whether the answer is the model's working notes: in its own voice it speaks of the tool that answered,
    of that tool's description or parameters, or of what it will try next."""
    return bool(_NOTES.search(_own_words(text, emphasis=True)))


def _letters(line: str) -> str:
    """A line by its letters and digits alone, as a reader sees its shape (`scrub.skeleton`: HTML, Markdown and
    a list bullet off, look-alikes folded, lower case), whatever its punctuation and spacing."""
    return "".join(c for c in skeleton(line) if c.isalnum())


_OWN = frozenset(_letters(line) for line in (words.NOTHING_CHANGED,))


def own_line(line: str) -> bool:
    """Whether a line of the model's answer holds the gateway's own line that nothing was changed, however it
    is drawn and whatever stands before or after it on the line: only the gateway writes it, after the answer,
    so a reader can rely on where it stands."""
    letters = _letters(line)
    return any(own in letters for own in _OWN)
