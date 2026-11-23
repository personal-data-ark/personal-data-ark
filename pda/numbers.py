"""The reader of counts: the numbers a text states as counts, shared by the quality judge (quality/judges.py, its
Accuracy) and the gateway's marking of numbers (gateway/ask.py, GF10 of docs/designs/gold-first.md), so both read
a model's numbers alike (DR-265). It holds no data and imports nothing of the gateway or the judges.

Counts written in digits or as the words zero to twenty ("none" is zero), the tens, hundreds and dozens in words
read whole; dates, times, ratios and labels ("1:1", "2-for-1", "24/7") and "Person A"'s letter set aside (DR-122,
amended; round 11), and so are decimals, European thousands and thousands or more in words: a wrong number is
worse than none (DR-298). A caller may set more aside before reading (the gateway sets aside page numbers and
years: `gateway.ask.numbers_in`)."""

from __future__ import annotations

import re

# the months, as the made-up life names them (demo.life.MONTHS): written here, since the admin copy carries pda
# alone and its packages import none of the repository's others (action_agent/tests/test_admin_copy.py)
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")

NUMBER_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve "
                                           "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
NUMBER_WORDS["none"] = 0
PRONOUN_ONE = re.compile(r"(?i)\b(?:no|any|some|every|the|this|that|which|each)[ -]?one\b|\bone another\b")
_WORD_NUMBER = "|".join(NUMBER_WORDS)
# A ratio or a label that holds numbers and counts nothing: "1:1", "16:9", "24/7", "2-for-1", "one-on-one"
# (times and dates are set aside before it: DR-122, amended). No space after the separator: "Oct 4: 9 emails" and
# "Total 13: 9 received" are a label and a count, never a ratio (round 11).
LABEL = re.compile(rf"(?i)(?<![\w:/.])\d+\s?[:/]\d+(?![\d:/])|"
                   rf"\b(?:\d+|{_WORD_NUMBER})-(?:for|on|to|in|by|of)-(?:\d+|{_WORD_NUMBER})\b")
# Tens in words, alone or with a unit ("thirty", "thirty-one", "twenty one"): read whole, never as the unit alone
# (the G3 review's Low 1: "Thirty-one" was read as 1, a wrong number, which is worse than none).
TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_TENS = re.compile(r"(?i)\b(" + "|".join(TENS) + r")(?:[- ](one|two|three|four|five|six|seven|eight|nine))?\b")
# Digits grouped in thousands ("1,234", "12,500"): one number, never "1" and "234" (the G3 review's Low 1); read
# whatever its size, the grouping saying it is one number (DR-298: "12,500" was none).
_THOUSANDS = re.compile(r"(?<![\w.,])\d{1,3}(?:,\d{3})+(?![\w,]|\.\d)")
# A number in words or digits before a thousand, a million or more, or an ordinal of them ("twenty thousand",
# "1.5 million", "one hundredth"): set aside whole, never read as its first word (DR-298).
_NUMBER_TOKEN = r"(?:\d[\d.,]*|a|and|hundred|" + "|".join(NUMBER_WORDS) + ")"
_BIG = re.compile(rf"(?i)\b(?:{_NUMBER_TOKEN}[\s-]+)*(?:hundredths?|thousandths?|thousands?|millions?|billions?|"
                  r"trillions?)\b")
# Hundreds and dozens, read whole ("one hundred and twelve" is 112, "a dozen" 12, never 1); "half a dozen" is set
# aside (DR-298). A hundred's rest is a number to nineteen, in words or digits (the tens are digits by then).
_UNITS = "|".join(w for w in NUMBER_WORDS if w not in ("zero", "none"))
_HUNDRED = re.compile(rf"(?i)\b(a|{_UNITS}|\d{{1,2}})\s+hundred"
                      rf"(?:\s+(?:and\s+)?(\d{{1,2}}(?![:/.,]\d)|{_UNITS})\b)?\b")
_DOZEN = re.compile(rf"(?i)\b(?:a\s+)?half\s+(?:a\s+)?dozen\b|\b(a|{_UNITS}|\d{{1,2}})\s+dozen\b")
MONTH = {m.lower(): i + 1 for i, m in enumerate(MONTHS)}
MONTH_SHORT = ("jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec")   # "Oct 4"


def counts(text: str) -> set[int]:
    """Counts written in digits (thousands grouped by commas as one, whatever its size) or as the words one to
    twenty, the tens ("thirty-one"), hundreds ("one hundred and twelve") and dozens; dates, times, ratios and labels
    ("1:1", "2-for-1", "24/7"), decimals and European thousands ("2.5", "1,5", "1.234") set aside."""
    grouped = {int(m.group(0).replace(",", "")) for m in _THOUSANDS.finditer(text)}
    plain = _THOUSANDS.sub(" ", text)
    plain = _TENS.sub(lambda m: str(TENS[m.group(1).lower()] + (NUMBER_WORDS[m.group(2).lower()] if m.group(2) else 0)),
                      plain)
    plain = _BIG.sub(" ", plain)                        # "twenty thousand", "1.5 million": none, never 20 or 1
    plain = _HUNDRED.sub(lambda m: str(100 * _small(m.group(1)) + (_small(m.group(2)) if m.group(2) else 0)), plain)
    plain = _DOZEN.sub(lambda m: str(12 * _small(m.group(1))) if m.group(1) else " ", plain)
    plain = re.sub(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?", " ", plain)
    # a time, never the start of a longer number ("1.234" is no "1.23" and a 4: DR-298)
    plain = re.sub(r"(?i)\b\d{1,2}[:.]\d{2}(?!\d)\s*(?:[ap]\.?m\b)?|\b\d{1,2}\s*[ap]\.?m\b", " ", plain)
    months = "|".join([*MONTH, *(rf"{m}\.?" for m in MONTH_SHORT)])
    plain = re.sub(rf"(?i)\b\d{{1,2}}(?:st|nd|rd|th)? (?:of )?(?:{months})(?!\w)|\b(?:{months}) \d{{1,2}}(?:st|nd|rd|th)?\b",
                   " ", plain)
    # an abbreviated weekday and its day before a colon, a comma or a dash ("Sun 4: 9 emails"): a date (round 11)
    plain = re.sub(r"(?i)\b(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\.? \d{1,2}(?:st|nd|rd|th)?\b"
                   r"(?=\s*(?:[:,;)–-]|$))", " ", plain)
    plain = re.sub(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\bPerson [A-Z]{1,2}\b", " ", plain)
    plain = LABEL.sub(" ", plain)                       # "1:1 with Nerys", "24/7", "2-for-1": no count
    plain = PRONOUN_ONE.sub(" ", plain)                 # "no one", "anyone", "the one": no count
    # three numbers or more joined by commas are a list ("1,2,3"); two are a European decimal as well ("3,5"), and
    # nothing is read of it, nor of any decimal or European thousands form ("2.5", "1,5", "1.234": none, DR-298)
    plain = re.sub(r"(?<![\w.,])\d{1,4}(?:,\d{1,4}){2,}(?![\w,]|\.\d)", lambda m: m.group(0).replace(",", " "), plain)
    found = {int(n) for n in re.findall(r"(?<!\w)(?<!\d[.,])\d{1,4}(?!\w|[.,]\d)", plain)}
    found |= {NUMBER_WORDS[w.lower()] for w in re.findall(r"[A-Za-z]+", plain) if w.lower() in NUMBER_WORDS}
    return found | grouped


def _small(word: str) -> int:
    """A hundred's or a dozen's multiplier, or a hundred's rest: "a" is one, digits as they are."""
    word = word.lower()
    return 1 if word == "a" else int(word) if word.isdigit() else NUMBER_WORDS[word]
